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

from pyscribble.ble.corebluetooth import (  # noqa: E402
    CoreBluetoothConnection,
    CoreBluetoothTransport,
)
from pyscribble.ble.transport import BluetoothOff, Device, Disconnected  # noqa: E402


class StubPeripheral:
    """Just enough of CBPeripheral for the connection's bookkeeping."""

    def __init__(self, write_length=0, state=2):
        self.write_length = write_length
        self.state = (
            state  # CBPeripheralState: 0 disconnected, 1 connecting, 2 connected
        )
        self.identifier = SimpleNamespace(UUIDString="x")
        self.name = "CIRCUITPY"
        self.delegate = None
        self.cancelled = 0
        self.discoveries = 0
        self.services_asked = 0

    def discoverServices(self, services):
        self.discoveries += 1

    @property
    def services(self):
        self.services_asked += 1
        return []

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


async def test_a_lost_bond_on_the_disconnect_path_reports_pairing_failed():
    peripheral = StubPeripheral(state=2)
    connection = make_connection(peripheral)
    seen = []
    connection.on_disconnect = seen.append
    read = asyncio.get_running_loop().create_future()
    connection._reads[UUID("adaf0100-4669-6c65-5472-616e73666572")] = read
    connection._handle_disconnect(PairingFailed("peer removed pairing information"))
    assert isinstance(seen[0], PairingFailed)
    with pytest.raises(PairingFailed):
        await read


async def test_a_second_disconnect_report_is_ignored():
    peripheral = StubPeripheral(state=2)
    connection = make_connection(peripheral)
    seen = []
    connection.on_disconnect = seen.append
    connection._handle_disconnect(None)
    connection._handle_disconnect(None)
    assert len(seen) == 1


class StubManager:
    """Just enough of CBCentralManager to count scan and connection requests."""

    def __init__(self):
        self.scans = 0
        self.connects = 0
        self.cancelled = 0

    def scanForPeripheralsWithServices(self, services, options=None):
        self.scans += 1

    def stopScan(self):
        pass

    def connectPeripheral(self, peripheral, options=None):
        self.connects += 1

    def cancelPeripheralConnection(self, peripheral):
        self.cancelled += 1


def make_transport():
    """A transport around a stub manager: the real one needs Bluetooth access."""
    transport = CoreBluetoothTransport.__new__(CoreBluetoothTransport)
    transport._loop = asyncio.get_running_loop()
    transport._state = None
    transport._state_waiters = []
    transport._peripherals = {}
    transport._names = {}
    transport._connect_futures = {}
    transport._connections = {}
    transport._on_found = None
    transport._manager = StubManager()
    return transport


async def test_power_off_drops_live_connections_and_power_on_resumes_the_scan():
    transport = make_transport()
    transport._state_changed(5)
    transport.start_scan(lambda device: None)
    assert transport._manager.scans == 1
    peripheral = StubPeripheral(state=2)
    connection = CoreBluetoothConnection(
        transport, peripheral, Device(id="x", name="CIRCUITPY", rssi=0)
    )
    transport._connections["x"] = connection
    transport._peripherals["x"] = peripheral
    seen = []
    connection.on_disconnect = seen.append
    connecting = asyncio.get_running_loop().create_future()
    transport._connect_futures["y"] = connecting

    transport._state_changed(4)  # powered off: every peripheral is invalid now
    assert isinstance(seen[0], Disconnected)
    assert transport._connections == {} and transport._peripherals == {}
    with pytest.raises(BluetoothOff):
        await connecting
    with pytest.raises(BluetoothOff):
        await transport.wait_ready()

    transport._state_changed(5)  # back on: the scan requested while off was dropped
    assert transport._manager.scans == 2


def test_a_removed_bond_is_reported_as_bond_lost():
    from pyscribble.ble.transport import BondLost

    error = SimpleNamespace(
        domain="CBErrorDomain",
        code=14,
        localizedDescription="Peer removed pairing information.",
    )
    assert isinstance(_translate(error), BondLost)


# --- the connect path against the stub manager: cancellation and power-off -------


async def settle():
    for _ in range(5):
        await asyncio.sleep(0)


async def test_cancelling_a_connect_before_the_link_is_up_cancels_it_with_corebluetooth():
    transport = make_transport()
    transport._state_changed(5)
    peripheral = StubPeripheral(state=1)
    task = asyncio.ensure_future(transport._connect_peripheral(peripheral, 5))
    await settle()
    assert transport._manager.connects == 1
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    # CoreBluetooth keeps a connect request alive until it is cancelled: without
    # this, the board links up later with nobody to own the link.
    assert transport._manager.cancelled == 1
    assert transport._connect_futures == {}


async def test_cancelling_a_connect_during_discovery_closes_the_link():
    transport = make_transport()
    transport._state_changed(5)
    peripheral = StubPeripheral(state=2)
    task = asyncio.ensure_future(transport._connect_peripheral(peripheral, 5))
    await settle()
    transport._connected(peripheral)
    await settle()
    assert peripheral.discoveries == 1
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert transport._manager.cancelled == 1
    assert transport._connections == {}  # the link is not left up with no owner
    # A discovery report already on its way lands on the abandoned connection,
    # which must not go back to the dropped peripheral for its services.
    connection = peripheral.delegate.connection
    connection._services_discovered(None)
    assert peripheral.services_asked == 0


async def test_a_revoked_permission_during_discovery_raises_unauthorized():
    from pyscribble.ble.transport import BluetoothUnauthorized

    transport = make_transport()
    transport._state_changed(5)
    peripheral = StubPeripheral(state=2)
    task = asyncio.ensure_future(transport._connect_peripheral(peripheral, 5))
    await settle()
    transport._connected(peripheral)
    await settle()
    transport._state_changed(3)  # unauthorized: "allow Bluetooth", not "turn it on"
    with pytest.raises(BluetoothUnauthorized):
        await task


async def test_power_off_during_discovery_raises_bluetooth_off():
    transport = make_transport()
    transport._state_changed(5)
    peripheral = StubPeripheral(state=2)
    task = asyncio.ensure_future(transport._connect_peripheral(peripheral, 5))
    await settle()
    transport._connected(peripheral)
    await settle()
    transport._state_changed(4)  # powered off while services are being discovered
    with pytest.raises(BluetoothOff):  # "turn on Bluetooth", not "couldn't connect"
        await task
