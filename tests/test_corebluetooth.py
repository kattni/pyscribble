import sys
from types import SimpleNamespace
from uuid import UUID

import pytest

if sys.platform != "darwin":
    pytest.skip("CoreBluetooth exists only on Apple platforms", allow_module_level=True)

from pyscribble.ble.corebluetooth import _translate, _uuid_from_cb  # noqa: E402
from pyscribble.ble.transport import BluetoothError, PairingFailed  # noqa: E402


def test_short_cbuuids_expand_to_the_bluetooth_base():
    assert _uuid_from_cb(SimpleNamespace(UUIDString="FEBB")) == UUID(
        "0000febb-0000-1000-8000-00805f9b34fb"
    )
    assert _uuid_from_cb(
        SimpleNamespace(UUIDString="ADAF0200-4669-6C65-5472-616E73666572")
    ) == UUID("adaf0200-4669-6c65-5472-616e73666572")


@pytest.mark.parametrize(
    "domain,code",
    [
        ("CBATTErrorDomain", 5),
        ("CBATTErrorDomain", 8),
        ("CBATTErrorDomain", 15),
        ("CBErrorDomain", 14),
    ],
)
def test_authentication_errors_become_pairing_failed(domain, code):
    error = SimpleNamespace(
        domain=domain, code=code, localizedDescription="Authentication is insufficient."
    )
    assert isinstance(_translate(error), PairingFailed)


def test_other_errors_stay_generic():
    error = SimpleNamespace(
        domain="CBErrorDomain", code=7, localizedDescription="The connection timed out."
    )
    translated = _translate(error)
    assert type(translated) is BluetoothError
    assert "timed out" in str(translated)


import asyncio  # noqa: E402

from pyscribble.ble.corebluetooth import CoreBluetoothConnection  # noqa: E402
from pyscribble.ble.transport import Device  # noqa: E402


class StubPeripheral:
    """Just enough of CBPeripheral for the connection's bookkeeping."""

    def __init__(self, write_length=0, state=2):
        self.write_length = write_length
        self.state = (
            state  # CBPeripheralState: 0 disconnected, 1 connecting, 2 connected
        )
        self.delegate = None
        self.cancelled = 0

    def maximumWriteValueLengthForType(self, kind):
        return self.write_length

    @property
    def canSendWriteWithoutResponse(self):
        return True


def make_connection(peripheral):
    def cancel(target):
        target.cancelled += 1

    manager = SimpleNamespace(cancelPeripheralConnection=cancel)
    transport = SimpleNamespace(_loop=asyncio.get_running_loop(), _manager=manager)
    return CoreBluetoothConnection(
        transport, peripheral, Device(id="x", name="CIRCUITPY", rssi=0)
    )


async def test_write_length_is_read_on_demand_with_a_floor():
    peripheral = StubPeripheral(
        write_length=0
    )  # what didConnect reports before negotiation
    connection = make_connection(peripheral)
    assert connection.max_write_length == 20
    peripheral.write_length = 244  # after MTU negotiation
    assert connection.max_write_length == 244


async def test_concurrent_disconnects_both_finish_on_one_callback():
    peripheral = StubPeripheral(state=2)
    connection = make_connection(peripheral)
    first = asyncio.create_task(connection.disconnect())
    second = asyncio.create_task(connection.disconnect())
    await asyncio.sleep(0)
    assert peripheral.cancelled == 1
    connection._handle_disconnect(None)  # CoreBluetooth answers once
    await asyncio.wait_for(asyncio.gather(first, second), 1)


async def test_disconnect_on_an_already_dropped_peripheral_returns_at_once():
    peripheral = StubPeripheral(state=0)
    connection = make_connection(peripheral)
    await asyncio.wait_for(connection.disconnect(), 1)
    assert peripheral.cancelled == 0
