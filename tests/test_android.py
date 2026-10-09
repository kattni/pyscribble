"""The Android transport against a fake bridge and fake permissions.

The real bridge is a Java class; the fake records every call and lets a test
answer it by firing the listener's events, on the loop or from another thread.
"""

import asyncio
import threading

import pytest

from pyscribble.ble.android import (
    MTU_REQUEST,
    PERMISSIONS,
    AndroidTransport,
)
from pyscribble.ble.transport import (
    BluetoothError,
    BluetoothOff,
    BluetoothUnauthorized,
    ConnectTimeout,
    Device,
    ServiceNotFound,
)
from pyscribble.protocol.filetransfer import (
    TRANSFER_CHARACTERISTIC,
    VERSION_CHARACTERISTIC,
)
from pyscribble.protocol.serial import TX_CHARACTERISTIC

ADDRESS = "DE:64:38:40:59:19"
GRANTED = 0
DENIED = -1


class FakeBridge:
    """Stands in for the Java BleBridge: records calls and answers nothing on its own."""

    def __init__(self, events):
        self.events = events
        self.calls: list[tuple] = []
        self.enabled = True
        self.bonded: set[str] = set()
        self.characteristics = [
            str(VERSION_CHARACTERISTIC),
            str(TRANSFER_CHARACTERISTIC),
            str(TX_CHARACTERISTIC),
        ]
        self.refuse: set[str] = set()  # bridge methods that return False
        self.connected = False
        self.silent_disconnect = False  # True: never report the disconnect back

    def isEnabled(self):
        return self.enabled

    def startScan(self):
        self.calls.append(("startScan",))

    def stopScan(self):
        self.calls.append(("stopScan",))

    def connect(self, address):
        self.calls.append(("connect", address))
        if "connect" in self.refuse:
            return False
        self.connected = True
        return True

    def disconnect(self):
        self.calls.append(("disconnect",))
        was_connected, self.connected = self.connected, False
        if was_connected and not self.silent_disconnect:
            # Android reports the close on a later turn, as the real bridge does.
            asyncio.get_running_loop().call_soon(self.events.disconnected, 0)
        return was_connected

    def discoverServices(self):
        self.calls.append(("discoverServices",))
        return "discoverServices" not in self.refuse

    def characteristicUuids(self):
        return list(self.characteristics)

    def requestMtu(self, mtu):
        self.calls.append(("requestMtu", mtu))
        return "requestMtu" not in self.refuse

    def read(self, uuid):
        self.calls.append(("read", uuid))
        return "read" not in self.refuse

    def writeNoResponse(self, uuid, value):
        self.calls.append(("write", uuid, bytes(value)))
        return "write" not in self.refuse

    def setNotify(self, uuid, enabled):
        self.calls.append(("setNotify", uuid, enabled))
        return "setNotify" not in self.refuse

    def isBonded(self, address):
        return address in self.bonded

    def close(self):
        self.calls.append(("close",))


class FakePermissions:
    def __init__(self, granted=True, answers=None):
        self.granted = set(PERMISSIONS) if granted else set()
        self.answers = list(answers or [])  # per request: a list of results, or None
        self.requests: list[list[str]] = []

    def check(self, permission):
        return permission in self.granted

    def request(self, permissions, on_complete):
        permissions = list(permissions)
        self.requests.append(permissions)
        results = self.answers.pop(0) if self.answers else [GRANTED] * len(permissions)
        if results is None:
            results = []  # Android hands back empty arrays when a request is interrupted
        for permission, result in zip(permissions, results, strict=False):
            if result == GRANTED:
                self.granted.add(permission)
        on_complete(permissions, results)


def make(**kwargs):
    loop = asyncio.get_running_loop()
    bridges = []

    def factory(events):
        bridges.append(FakeBridge(events))
        return bridges[-1]

    permissions = kwargs.pop("permissions", FakePermissions())
    transport = AndroidTransport(loop, bridge_factory=factory, permissions=permissions)
    return transport, bridges[0], permissions


async def settle(turns=5):
    for _ in range(turns):
        await asyncio.sleep(0)


async def drive(coro, *fires):
    """Run a transport coroutine while firing bridge events between loop turns."""
    task = asyncio.ensure_future(coro)
    for fire in fires:
        await settle()
        fire()
    return await task


async def connected(**kwargs):
    """A transport with an open, set-up connection: connected, discovered, MTU 247."""
    transport, bridge, permissions = make(**kwargs)
    events = bridge.events
    connection = await drive(
        transport.connect(Device(id=ADDRESS, name="CIRCUITPY5919", rssi=-60), 1),
        events.connected,
        lambda: events.services_discovered(0),
        lambda: events.mtu_changed(247, 0),
    )
    return transport, bridge, connection


# --- readiness -------------------------------------------------------------------


async def test_wait_ready_requests_missing_permissions_and_returns_when_granted():
    transport, bridge, permissions = make(permissions=FakePermissions(granted=False))
    await transport.wait_ready()
    assert permissions.requests == [list(PERMISSIONS)]


async def test_wait_ready_skips_the_request_when_already_granted():
    transport, bridge, permissions = make()
    await transport.wait_ready()
    assert permissions.requests == []


async def test_wait_ready_raises_unauthorized_when_a_permission_is_refused():
    permissions = FakePermissions(granted=False, answers=[[GRANTED, DENIED]])
    transport, bridge, _ = make(permissions=permissions)
    with pytest.raises(BluetoothUnauthorized):
        await transport.wait_ready()


async def test_wait_ready_asks_again_after_a_refusal():
    permissions = FakePermissions(granted=False, answers=[[DENIED, DENIED]])
    transport, bridge, _ = make(permissions=permissions)
    with pytest.raises(BluetoothUnauthorized):
        await transport.wait_ready()
    await transport.wait_ready()  # the second answer is a grant
    assert len(permissions.requests) == 2


async def test_an_interrupted_permission_request_is_a_refusal():
    permissions = FakePermissions(granted=False, answers=[None])
    transport, bridge, _ = make(permissions=permissions)
    with pytest.raises(BluetoothUnauthorized):
        await transport.wait_ready()


async def test_wait_ready_raises_bluetooth_off_when_the_adapter_is_off():
    transport, bridge, _ = make()
    bridge.enabled = False
    with pytest.raises(BluetoothOff):
        await transport.wait_ready()


# --- scanning --------------------------------------------------------------------


async def test_scan_results_become_devices():
    transport, bridge, _ = make()
    found = []
    transport.start_scan(found.append)
    bridge.events.scan_result(
        ADDRESS, "CIRCUITPY5919", -60, [str(TRANSFER_CHARACTERISTIC)]
    )
    await settle()
    assert found == [
        Device(
            id=ADDRESS,
            name="CIRCUITPY5919",
            rssi=-60,
            services=frozenset({TRANSFER_CHARACTERISTIC}),
        )
    ]
    assert bridge.calls == [("startScan",)]


async def test_scan_result_without_name_or_services():
    transport, bridge, _ = make()
    found = []
    transport.start_scan(found.append)
    bridge.events.scan_result(ADDRESS, None, -70, None)
    await settle()
    assert found == [Device(id=ADDRESS, name=None, rssi=-70, services=frozenset())]


async def test_stop_scan_stops_forwarding():
    transport, bridge, _ = make()
    found = []
    transport.start_scan(found.append)
    transport.stop_scan()
    bridge.events.scan_result(ADDRESS, "CIRCUITPY5919", -60, [])
    await settle()
    assert found == []
    assert bridge.calls == [("startScan",), ("stopScan",)]


async def test_events_from_another_thread_reach_the_loop():
    # Debug mode makes a plain call_soon from another thread raise, so this test
    # can only pass through call_soon_threadsafe.
    asyncio.get_running_loop().set_debug(True)
    transport, bridge, _ = make()
    found = []
    transport.start_scan(found.append)
    thread = threading.Thread(
        target=bridge.events.scan_result, args=(ADDRESS, "CIRCUITPY5919", -60, [])
    )
    thread.start()
    thread.join()
    await settle()
    assert [device.id for device in found] == [ADDRESS]


# --- connecting ------------------------------------------------------------------


async def test_connect_discovers_requests_mtu_and_sets_the_write_length():
    transport, bridge, connection = await connected()
    assert bridge.calls == [
        ("connect", ADDRESS),
        ("discoverServices",),
        ("requestMtu", MTU_REQUEST),
    ]
    assert connection.device == Device(id=ADDRESS, name="CIRCUITPY5919", rssi=0)
    assert connection.max_write_length == 244


async def test_connect_times_out_and_abandons_the_attempt():
    transport, bridge, _ = make()
    with pytest.raises(ConnectTimeout):
        await transport.connect(Device(id=ADDRESS, name=None, rssi=0), 0.05)
    assert bridge.calls == [("connect", ADDRESS), ("disconnect",)]


async def test_a_drop_during_connect_is_a_connect_timeout():
    transport, bridge, _ = make()
    with pytest.raises(ConnectTimeout, match="133"):
        await drive(
            transport.connect(Device(id=ADDRESS, name=None, rssi=0), 1),
            lambda: bridge.events.disconnected(133),
        )


async def test_a_board_without_the_file_transfer_service_is_refused():
    transport, bridge, _ = make()
    bridge.characteristics = [str(TX_CHARACTERISTIC)]
    with pytest.raises(ServiceNotFound):
        await drive(
            transport.connect(Device(id=ADDRESS, name=None, rssi=0), 1),
            bridge.events.connected,
            lambda: bridge.events.services_discovered(0),
        )
    assert bridge.calls[-1] == ("disconnect",)


async def test_discovery_failure_status_is_a_bluetooth_error():
    transport, bridge, _ = make()
    with pytest.raises(BluetoothError, match="129"):
        await drive(
            transport.connect(Device(id=ADDRESS, name=None, rssi=0), 1),
            bridge.events.connected,
            lambda: bridge.events.services_discovered(129),
        )


async def test_a_failed_mtu_request_keeps_the_minimum_write_length():
    transport, bridge, _ = make()
    connection = await drive(
        transport.connect(Device(id=ADDRESS, name=None, rssi=0), 1),
        bridge.events.connected,
        lambda: bridge.events.services_discovered(0),
        lambda: bridge.events.mtu_changed(23, 4),
    )
    assert connection.max_write_length == 20


async def test_a_refused_mtu_request_keeps_the_minimum_write_length():
    transport, bridge, _ = make()
    bridge.refuse.add("requestMtu")
    connection = await drive(
        transport.connect(Device(id=ADDRESS, name=None, rssi=0), 1),
        bridge.events.connected,
        lambda: bridge.events.services_discovered(0),
    )
    assert connection.max_write_length == 20


async def test_reconnect_uses_the_remembered_address_without_scanning():
    transport, bridge, _ = make()
    connection = await drive(
        transport.reconnect(ADDRESS, 1),
        bridge.events.connected,
        lambda: bridge.events.services_discovered(0),
        lambda: bridge.events.mtu_changed(247, 0),
    )
    assert connection.device.id == ADDRESS
    assert ("startScan",) not in bridge.calls


async def test_a_name_seen_while_scanning_is_kept_for_the_reconnect():
    transport, bridge, _ = make()
    transport.start_scan(lambda device: None)
    bridge.events.scan_result(ADDRESS, "CIRCUITPY5919", -60, [])
    await settle()
    transport.stop_scan()
    connection = await drive(
        transport.reconnect(ADDRESS, 1),
        bridge.events.connected,
        lambda: bridge.events.services_discovered(0),
        lambda: bridge.events.mtu_changed(247, 0),
    )
    assert connection.device.name == "CIRCUITPY5919"


# --- carried from the bridge review: refusals, the ATT limit, scan failures, close ---


async def test_a_refused_connect_raises_at_once():
    transport, bridge, _ = make()
    bridge.refuse.add("connect")
    with pytest.raises(ConnectTimeout, match="refused"):
        await asyncio.wait_for(
            transport.connect(Device(id=ADDRESS, name=None, rssi=0), 5), 1
        )
    assert bridge.calls == [("connect", ADDRESS)]


async def test_the_write_length_never_exceeds_the_att_limit():
    transport, bridge, _ = make()
    connection = await drive(
        transport.connect(Device(id=ADDRESS, name=None, rssi=0), 1),
        bridge.events.connected,
        lambda: bridge.events.services_discovered(0),
        lambda: bridge.events.mtu_changed(517, 0),
    )
    assert connection.max_write_length == 512


async def test_a_scan_failure_is_logged(caplog):
    transport, bridge, _ = make()
    with caplog.at_level("WARNING", logger="pyscribble.ble.android"):
        bridge.events.scan_failed(2)
        await settle()
    assert "scan failed" in caplog.text
    assert "2" in caplog.text


async def test_close_releases_the_bridge():
    transport, bridge, _ = make()
    transport.close()
    assert bridge.calls == [("close",)]


# --- from the Task 3 review: cancellation and a null value -----------------------


async def test_cancelling_a_connect_before_the_link_is_up_abandons_it():
    transport, bridge, _ = make()
    task = asyncio.ensure_future(transport.reconnect(ADDRESS, 5))
    await settle()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert bridge.calls == [("connect", ADDRESS), ("disconnect",)]
    assert transport._connection._closed


async def test_cancelling_a_connect_during_set_up_closes_the_link():
    transport, bridge, _ = make()
    task = asyncio.ensure_future(transport.reconnect(ADDRESS, 5))
    await settle()
    bridge.events.connected()
    await settle()
    assert bridge.calls[-1] == ("discoverServices",)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert bridge.calls[-1] == ("disconnect",)
    assert transport._connection._closed


def test_a_null_value_from_the_bridge_becomes_empty_bytes():
    from pyscribble.ble.android import _to_bytes

    assert _to_bytes(None) == b""  # a failed read on Android 12 carries no value
    assert _to_bytes([-1, 2]) == b"\xff\x02"  # a Java byte[] arrives signed
