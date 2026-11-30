"""The caerulea transport, against caerulea's fake backend.

caerulea's own tests cover the platform backends. These cover what the transport
adds: the transport's errors, split writes, callbacks, and names kept from scans.
"""

import asyncio

import caerulea
import pytest
from caerulea import AttErrorCode, GattError, Properties
from caerulea.backends.fake import FakeBackend, FakePeripheral

from pyscribble.ble.caerulea_transport import CaeruleaTransport
from pyscribble.ble.transport import (
    BluetoothOff,
    BluetoothUnauthorized,
    BondLost,
    Device,
    Disconnected,
    PairingFailed,
    ServiceNotFound,
)
from pyscribble.constants import PAIRING_TIMEOUT
from pyscribble.protocol import filetransfer

ADDRESS = "AA:BB:CC:DD:EE:FF"
NAME = "CIRCUITPY1234"


def fake_board(**kwargs) -> FakePeripheral:
    board = FakePeripheral(
        ADDRESS, name=NAME, service_uuids=[filetransfer.SERVICE_UUID], **kwargs
    )
    service = board.add_service(filetransfer.SERVICE_UUID)
    service.add_characteristic(
        filetransfer.VERSION_CHARACTERISTIC, Properties.READ, (4).to_bytes(4, "little")
    )
    service.add_characteristic(
        filetransfer.TRANSFER_CHARACTERISTIC,
        Properties.WRITE_WITHOUT_RESPONSE | Properties.NOTIFY,
    )
    return board


@pytest.fixture
async def fake_transport():
    made = []

    def factory(*boards, **backend_kwargs):
        transport = CaeruleaTransport(lambda: FakeBackend(boards, **backend_kwargs))
        made.append(transport)
        return transport

    yield factory
    for transport in made:
        await transport.close()


async def test_writes_are_split_at_the_write_length(fake_transport):
    board = fake_board(mtu=23)
    connection = await fake_transport(board).reconnect(ADDRESS, 1)
    await connection.write(filetransfer.TRANSFER_CHARACTERISTIC, bytes(45))
    writes = board.characteristic(filetransfer.TRANSFER_CHARACTERISTIC).writes
    assert [len(chunk) for chunk in writes] == [20, 20, 5]


async def test_notifications_reach_the_callback(fake_transport):
    board = fake_board()
    connection = await fake_transport(board).reconnect(ADDRESS, 1)
    received = asyncio.Queue()
    await connection.subscribe(
        filetransfer.TRANSFER_CHARACTERISTIC, received.put_nowait
    )
    board.notify(filetransfer.TRANSFER_CHARACTERISTIC, b"reply")
    assert await asyncio.wait_for(received.get(), 1) == b"reply"


@pytest.mark.parametrize(
    ("reason", "reported"),
    [
        (caerulea.ConnectionFailed("out of range"), Disconnected),
        (caerulea.BondLost("the board forgot its pairing"), BondLost),
    ],
)
async def test_a_drop_reports_why_once(fake_transport, reason, reported):
    board = fake_board()
    connection = await fake_transport(board).reconnect(ADDRESS, 1)
    errors = asyncio.Queue()
    connection.on_disconnect = errors.put_nowait
    board.disconnect(reason)
    assert type(await asyncio.wait_for(errors.get(), 1)) is reported
    with pytest.raises(reported):
        await connection.read(filetransfer.VERSION_CHARACTERISTIC)
    assert errors.empty()


async def test_a_requested_disconnect_reports_none(fake_transport):
    board = fake_board()
    connection = await fake_transport(board).reconnect(ADDRESS, 1)
    errors = []
    connection.on_disconnect = errors.append
    await connection.disconnect()
    assert errors == [None]


async def test_a_refused_pairing_status_is_pairing_failed(fake_transport):
    def refuse():
        raise GattError("Read failed", AttErrorCode.INSUFFICIENT_ENCRYPTION)

    board = fake_board()
    board.characteristic(filetransfer.VERSION_CHARACTERISTIC).on_read = refuse
    connection = await fake_transport(board).reconnect(ADDRESS, 1)
    with pytest.raises(PairingFailed):
        await connection.read(filetransfer.VERSION_CHARACTERISTIC)


async def test_a_board_without_the_file_transfer_service_is_refused(fake_transport):
    board = FakePeripheral(ADDRESS, name=NAME)
    with pytest.raises(ServiceNotFound):
        await fake_transport(board).reconnect(ADDRESS, 1)
    assert not board.connected


@pytest.mark.parametrize(
    ("backend_kwargs", "raised"),
    [
        ({"unavailable": "Bluetooth is turned off"}, BluetoothOff),
        ({"permission_denied": True}, BluetoothUnauthorized),
    ],
)
async def test_an_unusable_adapter_is_reported(fake_transport, backend_kwargs, raised):
    with pytest.raises(raised):
        await fake_transport(**backend_kwargs).wait_ready()


async def test_scan_results_keep_a_name_seen_earlier(fake_transport):
    board = fake_board()
    transport = fake_transport(board)
    found = asyncio.Queue()
    transport.start_scan(found.put_nowait)
    await asyncio.wait_for(found.get(), 1)
    board.name = None  # an advertisement without its scan response
    await asyncio.sleep(0.05)  # past any advertisement sent before the change
    while not found.empty():
        found.get_nowait()
    device = await asyncio.wait_for(found.get(), 1)
    transport.stop_scan()
    assert device == Device(
        id=ADDRESS,
        name=NAME,
        rssi=-60,
        services=frozenset({filetransfer.SERVICE_UUID}),
    )


class SlowBackend(FakeBackend):
    """Takes a loop turn to open, and records being closed."""

    closed = False

    async def open(self):
        await asyncio.sleep(0.01)
        await super().open()

    async def close(self):
        self.closed = True


async def test_a_scan_started_while_the_adapter_opens_shares_it():
    made = []
    transport = CaeruleaTransport(lambda: made.append(SlowBackend()) or made[-1])
    transport.start_scan(lambda device: None)
    await transport.wait_ready()
    await asyncio.sleep(0.05)
    await transport.close()
    assert len(made) == 1


async def test_an_adapter_that_fails_to_open_is_released():
    backend = SlowBackend(unavailable="Bluetooth is turned off")
    with pytest.raises(BluetoothOff):
        await CaeruleaTransport(lambda: backend).wait_ready()
    assert backend.closed


async def test_a_subscribe_waits_as_long_as_pairing_may_take(
    fake_transport, monkeypatch
):
    connection = await fake_transport(fake_board()).reconnect(ADDRESS, 1)
    timeouts = []
    subscribe = caerulea.Connection.subscribe

    def spy(self, characteristic, **kwargs):
        timeouts.append(kwargs.get("timeout"))
        return subscribe(self, characteristic, **kwargs)

    monkeypatch.setattr(caerulea.Connection, "subscribe", spy)
    await connection.subscribe(filetransfer.TRANSFER_CHARACTERISTIC, lambda data: None)
    assert timeouts == [PAIRING_TIMEOUT]


async def test_a_scan_ended_by_bluetooth_turning_off_is_reported():
    backend = FakeBackend([fake_board()])
    transport = CaeruleaTransport(lambda: backend)
    found, errors = asyncio.Queue(), asyncio.Queue()
    transport.start_scan(found.put_nowait, errors.put_nowait)
    await asyncio.wait_for(found.get(), 1)  # the scan is running
    backend.emit_scan_error(caerulea.AdapterUnavailable("Bluetooth was turned off"))
    assert isinstance(await asyncio.wait_for(errors.get(), 1), BluetoothOff)
    await transport.close()
