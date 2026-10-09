"""The Android transport against a fake bridge and fake permissions.

The real bridge is a Java class; the fake records every call and lets a test
answer it by firing the listener's events, on the loop or from another thread.
"""

import asyncio
import gc
import threading
from functools import partial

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
    BondLost,
    ConnectTimeout,
    Device,
    Disconnected,
    PairingFailed,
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


class FakeEvents:
    """The listener's events as Android raises them for the bridge's current GATT:
    every GATT event is stamped with the attempt's number, as the Java bridge does,
    and an event for a GATT the bridge has let go is dropped, as the bridge drops it.
    ``bridge.listener`` bypasses both, for a test that needs a stale event."""

    def __init__(self, bridge):
        self._bridge = bridge

    @property
    def _listener(self):
        return self._bridge.listener

    def _gatt(self, deliver, *args):
        if self._bridge.live:
            deliver(self._bridge.attempt, *args)

    def connected(self):
        self._bridge.connected = True  # Android's connectedSeen, set before delivery
        self._gatt(self._listener.connected)

    def disconnected(self, status):
        live, self._bridge.live = self._bridge.live, False  # let go before delivery
        self._bridge.connected = False
        if live:
            self._listener.disconnected(self._bridge.attempt, status)

    def services_discovered(self, status):
        self._gatt(self._listener.services_discovered, status)

    def characteristic_read(self, uuid, value, status):
        self._gatt(self._listener.characteristic_read, uuid, value, status)

    def characteristic_written(self, uuid, status):
        self._gatt(self._listener.characteristic_written, uuid, status)

    def characteristic_changed(self, uuid, value):
        self._gatt(self._listener.characteristic_changed, uuid, value)

    def descriptor_written(self, uuid, status):
        self._gatt(self._listener.descriptor_written, uuid, status)

    def mtu_changed(self, mtu, status):
        self._gatt(self._listener.mtu_changed, mtu, status)

    # Scan results and broadcasts belong to no attempt.

    def scan_result(self, address, name, rssi, service_uuids):
        self._listener.scan_result(address, name, rssi, service_uuids)

    def scan_failed(self, error_code):
        self._listener.scan_failed(error_code)

    def adapter_state_changed(self, state):
        self._listener.adapter_state_changed(state)

    def bond_state_changed(self, address, state, previous):
        self._listener.bond_state_changed(address, state, previous)


class FakeBridge:
    """Stands in for the Java BleBridge: records calls and answers nothing on its own."""

    def __init__(self, events):
        self.listener = events  # the transport's listener, as the Java side sees it
        self.events = FakeEvents(self)  # fires events for the current attempt
        self.calls: list[tuple] = []
        self.enabled = True
        self.bonded: set[str] = set()
        self.characteristics = [
            str(VERSION_CHARACTERISTIC),
            str(TRANSFER_CHARACTERISTIC),
            str(TX_CHARACTERISTIC),
        ]
        self.refuse: set[str] = set()  # bridge methods that return False
        self.attempt = 0  # the number connect() gave the current GATT
        self.live = False  # the bridge still owns a GATT for that attempt
        self.connected = False  # Android has reported the link up (connectedSeen)
        self.silent_disconnect = False  # True: never report the disconnect back

    def isEnabled(self):
        return self.enabled

    def startScan(self):
        self.calls.append(("startScan",))
        return "startScan" not in self.refuse

    def stopScan(self):
        self.calls.append(("stopScan",))

    def connect(self, address):
        self.calls.append(("connect", address))
        if "connect" in self.refuse:
            return 0
        self.attempt += 1
        self.live = True
        self.connected = False
        return self.attempt

    def disconnect(self):
        self.calls.append(("disconnect",))
        if not self.live:
            return False  # nothing to close
        if not self.connected:
            self.live = False  # a connect that never completed: closed here, no report
            return False
        if not self.silent_disconnect:
            # Android reports the close on a later turn, as the real bridge does;
            # the GATT stays the bridge's until that report.
            asyncio.get_running_loop().call_soon(self.events.disconnected, 0)
        return True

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
        self.live = False
        self.connected = False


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
    bridge_class = kwargs.pop("bridge_class", FakeBridge)

    def factory(events):
        bridges.append(bridge_class(events))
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


async def test_events_from_another_thread_reach_the_loop_on_its_thread():
    # Debug mode makes a plain call_soon from another thread raise, so this test
    # can only pass through call_soon_threadsafe; the thread check pins that the
    # callback itself runs on the loop's thread, not inline on Android's.
    asyncio.get_running_loop().set_debug(True)
    transport, bridge, _ = make()
    found = []
    transport.start_scan(
        lambda device: found.append((device.id, threading.get_ident()))
    )
    thread = threading.Thread(
        target=bridge.events.scan_result, args=(ADDRESS, "CIRCUITPY5919", -60, [])
    )
    thread.start()
    thread.join()
    await settle()
    assert found == [(ADDRESS, threading.get_ident())]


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
    # The failed attempt is released on Android's side too, so a GATT that
    # connects after all never ends up with no Python owner.
    assert bridge.calls[-1] == ("disconnect",)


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
    assert connection._mtu is None  # no future waits for an answer never asked for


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
    assert "scan failed: Android error 2" in caplog.text


async def test_close_releases_the_bridge():
    transport, bridge, _ = make()
    transport.close()
    assert bridge.calls == [("close",)]


async def test_a_refused_scan_start_is_logged(caplog):
    transport, bridge, _ = make()
    with caplog.at_level("WARNING", logger="pyscribble.ble.android"):
        transport.start_scan(lambda device: None)
        assert caplog.text == ""  # a scan that started is not news
        bridge.refuse.add("startScan")  # Bluetooth went off: Android has no scanner
        transport.start_scan(lambda device: None)
    assert "scan not started" in caplog.text
    assert "Bluetooth is off" in caplog.text


async def test_a_refused_scan_reissue_is_logged_too(caplog):
    transport, bridge, _ = make()
    transport.start_scan(lambda device: None)
    bridge.refuse.add("startScan")
    with caplog.at_level("WARNING", logger="pyscribble.ble.android"):
        bridge.events.adapter_state_changed(12)  # back on: the scan is re-issued
        await settle()
    assert bridge.calls == [("startScan",), ("startScan",)]
    assert "scan not started" in caplog.text


async def test_events_from_an_earlier_attempt_are_dropped():
    transport, bridge, _ = make()
    first = asyncio.ensure_future(transport.reconnect(ADDRESS, 5))
    await settle()
    # Android saw the first link come up (its report is still on its way) as the
    # user chose another board: the abandon asks the bridge to drop it, and the
    # bridge answers that a disconnect report will follow.
    bridge.connected = True
    first.cancel()
    with pytest.raises(asyncio.CancelledError):
        await first
    second = asyncio.ensure_future(transport.reconnect(ADDRESS, 5))
    await settle()
    assert bridge.attempt == 2
    # Both of the first attempt's reports land now, each carrying its number.
    bridge.listener.connected(1)
    bridge.listener.disconnected(1, 133)
    await settle()
    assert not second.done()
    assert not transport._connection._connected.done()
    bridge.events.connected()
    await settle()
    bridge.events.services_discovered(0)
    await settle()
    bridge.events.mtu_changed(247, 0)
    connection = await second
    assert connection._attempt == 2 and not connection._closed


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


# --- reads, writes, notifications ------------------------------------------------


async def test_read_returns_the_value():
    transport, bridge, connection = await connected()
    value = await drive(
        connection.read(VERSION_CHARACTERISTIC),
        lambda: bridge.events.characteristic_read(
            str(VERSION_CHARACTERISTIC), b"\x04\x00\x00\x00", 0
        ),
    )
    assert value == b"\x04\x00\x00\x00"
    assert bridge.calls[-1] == ("read", str(VERSION_CHARACTERISTIC))


async def test_read_failure_status_is_a_bluetooth_error():
    transport, bridge, connection = await connected()
    with pytest.raises(BluetoothError, match="GATT status 2"):
        await drive(
            connection.read(VERSION_CHARACTERISTIC),
            lambda: bridge.events.characteristic_read(
                str(VERSION_CHARACTERISTIC), b"", 2
            ),
        )


async def test_write_splits_at_the_write_length_and_waits_for_each_completion():
    transport, bridge, connection = await connected()
    connection.max_write_length = 4

    def fire():
        bridge.events.characteristic_written(str(TRANSFER_CHARACTERISTIC), 0)

    await drive(
        connection.write(TRANSFER_CHARACTERISTIC, b"abcdefghij"), fire, fire, fire
    )
    writes = [call for call in bridge.calls if call[0] == "write"]
    assert writes == [
        ("write", str(TRANSFER_CHARACTERISTIC), b"abcd"),
        ("write", str(TRANSFER_CHARACTERISTIC), b"efgh"),
        ("write", str(TRANSFER_CHARACTERISTIC), b"ij"),
    ]


async def test_the_next_chunk_waits_for_the_previous_completion():
    transport, bridge, connection = await connected()
    connection.max_write_length = 4
    task = asyncio.ensure_future(connection.write(TRANSFER_CHARACTERISTIC, b"abcdefgh"))
    await settle()
    assert [call for call in bridge.calls if call[0] == "write"] == [
        ("write", str(TRANSFER_CHARACTERISTIC), b"abcd")
    ]
    bridge.events.characteristic_written(str(TRANSFER_CHARACTERISTIC), 0)
    await settle()
    assert len([call for call in bridge.calls if call[0] == "write"]) == 2
    bridge.events.characteristic_written(str(TRANSFER_CHARACTERISTIC), 0)
    await task


async def test_write_failure_status_is_a_bluetooth_error():
    transport, bridge, connection = await connected()
    with pytest.raises(BluetoothError, match="GATT status 13"):
        await drive(
            connection.write(TRANSFER_CHARACTERISTIC, b"abc"),
            lambda: bridge.events.characteristic_written(
                str(TRANSFER_CHARACTERISTIC), 13
            ),
        )


async def test_subscribe_enables_notifications_and_delivers_changes():
    transport, bridge, connection = await connected()
    received = []
    await drive(
        connection.subscribe(TRANSFER_CHARACTERISTIC, received.append),
        lambda: bridge.events.descriptor_written(str(TRANSFER_CHARACTERISTIC), 0),
    )
    assert bridge.calls[-1] == ("setNotify", str(TRANSFER_CHARACTERISTIC), True)
    bridge.events.characteristic_changed(str(TRANSFER_CHARACTERISTIC), b"\x10\x00")
    bridge.events.characteristic_changed(str(TX_CHARACTERISTIC), b"not subscribed")
    await settle()
    assert received == [b"\x10\x00"]


@pytest.mark.parametrize("status", [5, 15, 137])
async def test_pairing_statuses_are_pairing_failed_without_a_bond(status):
    transport, bridge, connection = await connected()
    with pytest.raises(PairingFailed) as info:
        await drive(
            connection.subscribe(TRANSFER_CHARACTERISTIC, lambda data: None),
            lambda: bridge.events.descriptor_written(
                str(TRANSFER_CHARACTERISTIC), status
            ),
        )
    assert not isinstance(info.value, BondLost)


@pytest.mark.parametrize("status", [5, 15, 137])
async def test_pairing_statuses_are_bond_lost_with_a_bond(status):
    transport, bridge, _ = make()
    bridge.bonded.add(ADDRESS)
    connection = await drive(
        transport.connect(Device(id=ADDRESS, name=None, rssi=0), 1),
        bridge.events.connected,
        lambda: bridge.events.services_discovered(0),
        lambda: bridge.events.mtu_changed(247, 0),
    )
    with pytest.raises(BondLost):
        await drive(
            connection.subscribe(TRANSFER_CHARACTERISTIC, lambda data: None),
            lambda: bridge.events.descriptor_written(
                str(TRANSFER_CHARACTERISTIC), status
            ),
        )


async def test_a_refused_operation_raises_instead_of_hanging():
    transport, bridge, connection = await connected()
    bridge.refuse.update({"read", "write", "setNotify"})
    with pytest.raises(BluetoothError, match="refused"):
        await asyncio.wait_for(connection.read(VERSION_CHARACTERISTIC), 1)
    with pytest.raises(BluetoothError, match="refused"):
        await asyncio.wait_for(connection.write(TRANSFER_CHARACTERISTIC, b"x"), 1)
    with pytest.raises(BluetoothError, match="refused"):
        await asyncio.wait_for(
            connection.subscribe(TRANSFER_CHARACTERISTIC, lambda data: None), 1
        )


# --- disconnects and the adapter -------------------------------------------------


async def test_a_drop_fires_on_disconnect_once_and_fails_pending_futures():
    transport, bridge, connection = await connected()
    events = []
    connection.on_disconnect = events.append
    pending = asyncio.ensure_future(connection.read(VERSION_CHARACTERISTIC))
    await settle()
    assert bridge.calls[-1] == ("read", str(VERSION_CHARACTERISTIC))
    bridge.events.disconnected(8)
    bridge.events.disconnected(8)
    await settle()
    with pytest.raises(Disconnected):
        await asyncio.wait_for(pending, 1)
    assert len(events) == 1 and isinstance(events[0], Disconnected)
    with pytest.raises(Disconnected):
        await connection.read(VERSION_CHARACTERISTIC)


async def test_a_requested_disconnect_fires_none():
    transport, bridge, connection = await connected()
    events = []
    connection.on_disconnect = events.append
    # The fake reports the close on the next turn; the bound keeps the fallback
    # that gives up after CONNECT_TIMEOUT from passing this test instead.
    await asyncio.wait_for(connection.disconnect(), 1)
    assert events == [None]
    assert bridge.calls[-1] == ("disconnect",)


async def test_disconnect_when_android_has_nothing_to_close_returns_at_once():
    transport, bridge, connection = await connected()
    bridge.connected = False  # the bridge will answer False: no callback is coming
    events = []
    connection.on_disconnect = events.append
    await asyncio.wait_for(connection.disconnect(), 1)
    assert events == [None]


async def test_disconnect_without_a_callback_gives_up_after_the_timeout(monkeypatch):
    import pyscribble.ble.android as module

    monkeypatch.setattr(module, "CONNECT_TIMEOUT", 0.05)
    transport, bridge, connection = await connected()
    bridge.silent_disconnect = True  # Android never reports the close
    events = []
    connection.on_disconnect = events.append
    await connection.disconnect()
    assert events == [None]
    assert connection._closed


async def test_adapter_off_ends_the_connection_once():
    transport, bridge, connection = await connected()
    events = []
    connection.on_disconnect = events.append
    bridge.events.adapter_state_changed(13)  # STATE_TURNING_OFF
    bridge.events.adapter_state_changed(10)  # STATE_OFF
    await settle()
    assert len(events) == 1 and isinstance(events[0], Disconnected)
    assert "Bluetooth is off" in str(events[0])


async def test_adapter_off_fails_a_connect_in_flight():
    transport, bridge, _ = make()
    with pytest.raises(BluetoothOff):
        await drive(
            transport.connect(Device(id=ADDRESS, name=None, rssi=0), 1),
            lambda: bridge.events.adapter_state_changed(10),
        )


async def test_adapter_back_on_reissues_a_requested_scan():
    transport, bridge, _ = make()
    transport.start_scan(lambda device: None)
    bridge.events.adapter_state_changed(10)
    bridge.events.adapter_state_changed(12)
    await settle()
    assert bridge.calls == [("startScan",), ("startScan",)]


async def test_a_second_connect_closes_the_first_link():
    transport, bridge, first = await connected()
    second = await drive(
        transport.connect(Device(id=ADDRESS, name=None, rssi=0), 1),
        bridge.events.connected,
        lambda: bridge.events.services_discovered(0),
        lambda: bridge.events.mtu_changed(247, 0),
    )
    assert first._closed and not second._closed


async def test_bond_state_changes_are_logged(caplog):
    transport, bridge, _ = make()
    with caplog.at_level("INFO", logger="pyscribble.ble.android"):
        bridge.events.bond_state_changed(ADDRESS, 12, 11)
        await settle()
    assert f"bond with {ADDRESS} changed from 11 to 12" in caplog.text


# --- carried from the bridge review: one GATT operation at a time ----------------


async def test_gatt_operations_are_serialized():
    transport, bridge, connection = await connected()
    first = asyncio.ensure_future(connection.read(VERSION_CHARACTERISTIC))
    second = asyncio.ensure_future(connection.read(TRANSFER_CHARACTERISTIC))
    await settle()
    reads = [call for call in bridge.calls if call[0] == "read"]
    assert reads == [("read", str(VERSION_CHARACTERISTIC))]  # the second waits
    bridge.events.characteristic_read(
        str(VERSION_CHARACTERISTIC), b"\x04\x00\x00\x00", 0
    )
    await settle()
    reads = [call for call in bridge.calls if call[0] == "read"]
    assert reads[1] == ("read", str(TRANSFER_CHARACTERISTIC))
    bridge.events.characteristic_read(str(TRANSFER_CHARACTERISTIC), b"x", 0)
    assert await first == b"\x04\x00\x00\x00"
    assert await second == b"x"


async def test_a_failed_read_without_a_value_still_fails_the_read():
    transport, bridge, connection = await connected()
    with pytest.raises(BluetoothError, match="GATT status 2"):
        await drive(
            connection.read(VERSION_CHARACTERISTIC),
            lambda: bridge.events.characteristic_read(
                str(VERSION_CHARACTERISTIC), None, 2
            ),
        )


# --- from the whole-plan review: Bluetooth off at connect, and a dropped bond -----


async def test_connect_while_bluetooth_is_off_raises_bluetooth_off():
    transport, bridge, _ = make()
    bridge.enabled = False
    with pytest.raises(BluetoothOff):
        await transport.connect(Device(id=ADDRESS, name=None, rssi=0), 1)
    assert bridge.calls == []  # not even an attempt Android would refuse


async def test_adapter_off_during_set_up_raises_bluetooth_off():
    transport, bridge, _ = make()
    with pytest.raises(BluetoothOff):
        await drive(
            transport.connect(Device(id=ADDRESS, name=None, rssi=0), 1),
            bridge.events.connected,
            lambda: bridge.events.adapter_state_changed(10),
        )


async def test_a_bond_android_drops_mid_link_is_reported_as_lost():
    transport, bridge, _ = make()
    bridge.bonded.add(ADDRESS)
    connection = await drive(
        transport.connect(Device(id=ADDRESS, name=None, rssi=0), 1),
        bridge.events.connected,
        lambda: bridge.events.services_discovered(0),
        lambda: bridge.events.mtu_changed(247, 0),
    )
    events = []
    connection.on_disconnect = events.append
    pending = asyncio.ensure_future(
        connection.subscribe(TRANSFER_CHARACTERISTIC, lambda data: None)
    )
    await settle()
    bridge.events.bond_state_changed(ADDRESS, 10, 12)  # BONDED -> NONE
    bridge.events.disconnected(19)  # the board hung up on the stale key
    await settle()
    with pytest.raises(BondLost):
        await asyncio.wait_for(pending, 1)
    assert len(events) == 1 and isinstance(events[0], BondLost)


async def test_a_dropped_bond_turns_a_refused_status_into_bond_lost():
    transport, bridge, connection = await connected()
    bridge.events.bond_state_changed(ADDRESS, 10, 12)
    await settle()
    with pytest.raises(BondLost):
        await drive(
            connection.subscribe(TRANSFER_CHARACTERISTIC, lambda data: None),
            lambda: bridge.events.descriptor_written(str(TRANSFER_CHARACTERISTIC), 133),
        )


# --- polish: close, early events, the address, pending-attempt disconnects, cancelled operations ---


async def test_close_ends_an_open_connection_and_the_scan():
    transport, bridge, connection = await connected()
    events = []
    connection.on_disconnect = events.append
    found = []
    transport.start_scan(found.append)
    pending = asyncio.ensure_future(connection.read(VERSION_CHARACTERISTIC))
    await settle()
    transport.close()
    assert events == [None]  # a close the app asked for, like disconnect()
    with pytest.raises(Disconnected):
        await pending
    assert bridge.calls[-1] == ("close",)
    bridge.events.scan_result(ADDRESS, "CIRCUITPY5919", -60, [])
    await settle()
    assert found == []  # nothing listens after close


async def test_a_services_discovered_before_set_up_is_ignored():
    transport, bridge, _ = make()
    errors = []
    asyncio.get_running_loop().set_exception_handler(
        lambda loop, context: errors.append(context)
    )
    task = asyncio.ensure_future(transport.reconnect(ADDRESS, 1))
    await settle()
    # Both land on the same turn: the link is up, and a discovery report arrives
    # before set-up has asked for one.
    bridge.events.connected()
    bridge.events.services_discovered(0)
    await settle()
    assert errors == []
    bridge.events.services_discovered(0)  # the answer to set-up's own request
    await settle()
    bridge.events.mtu_changed(247, 0)
    connection = await task
    assert connection.max_write_length == 244


async def test_a_malformed_address_is_a_connect_timeout():
    transport, bridge, _ = make()
    with pytest.raises(ConnectTimeout, match="not a Bluetooth address"):
        await transport.reconnect("de:64:38:40:59:19", 1)  # Android wants upper case
    assert bridge.calls == []  # never handed to Android, whose getRemoteDevice throws
    assert transport._connection is None


async def test_disconnecting_a_pending_attempt_the_bridge_saw_connected_returns_when_the_report_lands():
    transport, bridge, _ = make()
    task = asyncio.ensure_future(transport.reconnect(ADDRESS, 5))
    await settle()
    # Android has seen the link come up, but its report has not reached the loop:
    # the bridge answers True and a disconnect report will follow.
    bridge.connected = True
    connection = transport._connection
    await asyncio.wait_for(connection.disconnect(), 1)
    with pytest.raises(ConnectTimeout):
        await task
    assert connection._closed


async def test_a_cancelled_read_does_not_hand_its_late_answer_to_the_next_read():
    transport, bridge, connection = await connected()
    first = asyncio.ensure_future(connection.read(VERSION_CHARACTERISTIC))
    await settle()
    first.cancel()
    with pytest.raises(asyncio.CancelledError):
        await first
    second = asyncio.ensure_future(connection.read(VERSION_CHARACTERISTIC))
    await settle()
    reads = [call for call in bridge.calls if call[0] == "read"]
    assert len(reads) == 1  # Android still owes the first answer; the second waits
    bridge.events.characteristic_read(str(VERSION_CHARACTERISTIC), b"old", 0)
    await settle()
    assert len([call for call in bridge.calls if call[0] == "read"]) == 2
    assert not second.done()
    bridge.events.characteristic_read(str(VERSION_CHARACTERISTIC), b"new", 0)
    assert await second == b"new"


async def test_the_wait_for_a_cancelled_ones_answer_ends_with_the_link():
    transport, bridge, connection = await connected()
    first = asyncio.ensure_future(connection.read(VERSION_CHARACTERISTIC))
    await settle()
    first.cancel()
    with pytest.raises(asyncio.CancelledError):
        await first
    second = asyncio.ensure_future(connection.read(TRANSFER_CHARACTERISTIC))
    await settle()
    assert len([call for call in bridge.calls if call[0] == "read"]) == 1
    bridge.events.disconnected(8)  # Android never answered; the link went instead
    with pytest.raises(Disconnected):
        await asyncio.wait_for(second, 1)


async def test_a_cancel_while_waiting_for_the_answer_keeps_the_debt():
    transport, bridge, connection = await connected()
    first = asyncio.ensure_future(connection.read(VERSION_CHARACTERISTIC))
    await settle()
    first.cancel()
    with pytest.raises(asyncio.CancelledError):
        await first
    second = asyncio.ensure_future(connection.read(VERSION_CHARACTERISTIC))
    await settle()
    second.cancel()  # cancelled while waiting for the first's answer
    with pytest.raises(asyncio.CancelledError):
        await second
    third = asyncio.ensure_future(connection.read(VERSION_CHARACTERISTIC))
    await settle()
    assert len([call for call in bridge.calls if call[0] == "read"]) == 1  # still owed
    bridge.events.characteristic_read(str(VERSION_CHARACTERISTIC), b"old", 0)
    await settle()
    assert len([call for call in bridge.calls if call[0] == "read"]) == 2
    bridge.events.characteristic_read(str(VERSION_CHARACTERISTIC), b"new", 0)
    assert await third == b"new"


async def test_a_cancelled_write_chunk_does_not_hand_its_answer_to_the_next_write():
    transport, bridge, connection = await connected()
    first = asyncio.ensure_future(connection.write(TRANSFER_CHARACTERISTIC, b"a"))
    await settle()
    first.cancel()
    with pytest.raises(asyncio.CancelledError):
        await first
    second = asyncio.ensure_future(connection.write(TRANSFER_CHARACTERISTIC, b"b"))
    await settle()
    writes = [call for call in bridge.calls if call[0] == "write"]
    assert writes == [("write", str(TRANSFER_CHARACTERISTIC), b"a")]  # b waits
    bridge.events.characteristic_written(str(TRANSFER_CHARACTERISTIC), 13)
    await settle()
    writes = [call for call in bridge.calls if call[0] == "write"]
    assert writes[-1] == ("write", str(TRANSFER_CHARACTERISTIC), b"b")
    assert not second.done()  # the first's failure is not the second's
    bridge.events.characteristic_written(str(TRANSFER_CHARACTERISTIC), 0)
    await asyncio.wait_for(second, 1)


async def test_a_cancelled_subscribes_late_failure_leaves_the_next_subscriber_in_place():
    transport, bridge, connection = await connected()
    first = asyncio.ensure_future(
        connection.subscribe(TRANSFER_CHARACTERISTIC, lambda data: None)
    )
    await settle()
    first.cancel()
    with pytest.raises(asyncio.CancelledError):
        await first
    got = []
    second = asyncio.ensure_future(
        connection.subscribe(TRANSFER_CHARACTERISTIC, got.append)
    )
    await settle()
    bridge.events.descriptor_written(str(TRANSFER_CHARACTERISTIC), 5)  # the first's
    await settle()
    bridge.events.descriptor_written(str(TRANSFER_CHARACTERISTIC), 0)  # the second's
    await asyncio.wait_for(second, 1)
    bridge.events.characteristic_changed(str(TRANSFER_CHARACTERISTIC), b"\x10")
    await settle()
    assert got == [b"\x10"]


async def test_a_cancelled_operations_failed_answer_is_not_left_unretrieved():
    # The session's pairing timeout cancels the subscribe, then closes the link:
    # the answer Android still owed must not become an asyncio error at collection.
    transport, bridge, connection = await connected()
    errors = []
    asyncio.get_running_loop().set_exception_handler(
        lambda loop, context: errors.append(context["message"])
    )
    with pytest.raises(TimeoutError):
        await asyncio.wait_for(
            connection.subscribe(TRANSFER_CHARACTERISTIC, lambda data: None), 0.05
        )
    await asyncio.wait_for(connection.disconnect(), 1)
    del transport, bridge, connection
    gc.collect()
    assert errors == []


# --- polish: pins for paths the earlier tests left open ----------------------------


async def test_a_refused_discovery_fails_the_connect_and_releases_the_link():
    transport, bridge, _ = make()
    bridge.refuse.add("discoverServices")
    with pytest.raises(BluetoothError, match="discovery was refused"):
        await drive(
            transport.connect(Device(id=ADDRESS, name=None, rssi=0), 1),
            bridge.events.connected,
        )
    assert bridge.calls[-1] == ("disconnect",)
    assert transport._connection._closed
    # A refusal must leave no future behind: the close would fail it, and asyncio
    # reports an exception nobody retrieves when the future is collected.
    assert transport._connection._discovery is None


async def test_adapter_off_forgets_the_names_seen_while_scanning():
    transport, bridge, _ = make()
    transport.start_scan(lambda device: None)
    bridge.events.scan_result(ADDRESS, "CIRCUITPY5919", -60, [])
    await settle()
    transport.stop_scan()
    assert transport._names[ADDRESS] == "CIRCUITPY5919"  # remembered until now
    bridge.events.adapter_state_changed(10)
    bridge.events.adapter_state_changed(12)
    await settle()
    connection = await drive(
        transport.reconnect(ADDRESS, 1),
        bridge.events.connected,
        lambda: bridge.events.services_discovered(0),
        lambda: bridge.events.mtu_changed(247, 0),
    )
    assert connection.device.name is None  # every device handed out before is stale


async def test_a_late_report_after_an_abandoned_set_up_is_dropped():
    transport, bridge, _ = make()
    task = asyncio.ensure_future(transport.reconnect(ADDRESS, 5))
    await settle()
    bridge.events.connected()
    await settle()
    connection = transport._connection
    events = []
    connection.on_disconnect = events.append
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert bridge.calls[-1] == ("disconnect",)
    bridge.listener.disconnected(bridge.attempt, 0)  # Android's report for the drop
    await settle()
    assert events == []  # the guard stops it: nobody owns that link any more
    assert connection._closed


async def test_a_drop_fails_a_pending_write_chunk():
    transport, bridge, connection = await connected()
    pending = asyncio.ensure_future(connection.write(TRANSFER_CHARACTERISTIC, b"abc"))
    await settle()
    assert bridge.calls[-1] == ("write", str(TRANSFER_CHARACTERISTIC), b"abc")
    bridge.events.disconnected(8)
    with pytest.raises(Disconnected):
        await asyncio.wait_for(pending, 1)


async def test_a_drop_fails_a_pending_subscribe():
    transport, bridge, connection = await connected()
    pending = asyncio.ensure_future(
        connection.subscribe(TRANSFER_CHARACTERISTIC, lambda data: None)
    )
    await settle()
    assert bridge.calls[-1] == ("setNotify", str(TRANSFER_CHARACTERISTIC), True)
    bridge.events.disconnected(8)
    with pytest.raises(Disconnected):
        await asyncio.wait_for(pending, 1)
    assert TRANSFER_CHARACTERISTIC not in connection._subscribers


async def test_a_write_waits_for_a_pending_read():
    transport, bridge, connection = await connected()
    read = asyncio.ensure_future(connection.read(VERSION_CHARACTERISTIC))
    write = asyncio.ensure_future(connection.write(TRANSFER_CHARACTERISTIC, b"x"))
    await settle()
    assert not [call for call in bridge.calls if call[0] == "write"]  # it waits
    bridge.events.characteristic_read(str(VERSION_CHARACTERISTIC), b"v", 0)
    await settle()
    assert bridge.calls[-1] == ("write", str(TRANSFER_CHARACTERISTIC), b"x")
    bridge.events.characteristic_written(str(TRANSFER_CHARACTERISTIC), 0)
    assert await asyncio.wait_for(read, 1) == b"v"
    await asyncio.wait_for(write, 1)


async def test_abandoning_a_superseded_attempt_leaves_the_new_one_alone():
    transport, bridge, _ = make()
    first = asyncio.ensure_future(transport.reconnect(ADDRESS, 5))
    await settle()
    # A second connect while the first is still pending closes the first; the
    # first's own clean-up must not then take the second's GATT down with it.
    second = asyncio.ensure_future(transport.reconnect(ADDRESS, 5))
    with pytest.raises(ConnectTimeout):
        await first
    await settle()
    assert bridge.live and bridge.attempt == 2
    bridge.events.connected()
    await settle()
    bridge.events.services_discovered(0)
    await settle()
    bridge.events.mtu_changed(247, 0)
    connection = await asyncio.wait_for(second, 1)
    assert connection._attempt == 2


async def test_a_refused_mtu_request_leaves_no_unretrieved_exception_behind():
    # The symptom the set-up order fixes: a future waiting for an answer never
    # asked for would be failed by the close, and asyncio reports that at collection.
    transport, bridge, _ = make()
    bridge.refuse.add("requestMtu")
    events = bridge.events
    connection = await drive(
        transport.connect(Device(id=ADDRESS, name=None, rssi=0), 1),
        events.connected,
        partial(events.services_discovered, 0),
    )
    errors = []
    asyncio.get_running_loop().set_exception_handler(
        lambda loop, context: errors.append(context["message"])
    )
    await asyncio.wait_for(connection.disconnect(), 1)
    del transport, bridge, connection, events  # nothing else holds the link now
    gc.collect()
    assert errors == []


class EagerBridge(FakeBridge):
    """Answers each set-up request from another thread before the call returns,
    as Android may: the answer must still find the future set-up creates next."""

    def _fire(self, deliver, *args):
        thread = threading.Thread(target=deliver, args=args)
        thread.start()
        thread.join()

    def discoverServices(self):
        accepted = super().discoverServices()
        self._fire(self.events.services_discovered, 0)
        return accepted

    def requestMtu(self, mtu):
        accepted = super().requestMtu(mtu)
        self._fire(self.events.mtu_changed, 247, 0)
        return accepted


async def test_an_answer_fired_before_the_request_returns_still_lands():
    transport, bridge, _ = make(bridge_class=EagerBridge)
    connection = await drive(transport.reconnect(ADDRESS, 1), bridge.events.connected)
    assert connection.max_write_length == 244


async def test_an_answer_and_a_cancel_on_the_same_turn_leave_nothing_unretrieved():
    transport, bridge, connection = await connected()
    errors = []
    asyncio.get_running_loop().set_exception_handler(
        lambda loop, context: errors.append(context["message"])
    )
    task = asyncio.ensure_future(connection.read(VERSION_CHARACTERISTIC))
    await settle()
    bridge.events.characteristic_read(str(VERSION_CHARACTERISTIC), b"", 2)
    await asyncio.sleep(0)  # the failing answer lands; the read has not resumed yet
    task.cancel()  # a timeout on the same turn: the answer is nobody's now
    try:
        await task
    except asyncio.CancelledError:
        pass
    del transport, bridge, connection, task
    gc.collect()
    assert errors == []


async def test_abandoning_an_attempt_releases_a_disconnect_waiting_on_it():
    transport, bridge, _ = make()
    task = asyncio.ensure_future(transport.reconnect(ADDRESS, 5))
    await settle()
    bridge.connected = True  # Android saw the link; its report is still on its way
    waiter = asyncio.ensure_future(transport._connection.disconnect())
    task.cancel()  # runs right after the disconnect has asked the bridge, before the report
    with pytest.raises(asyncio.CancelledError):
        await task  # abandoned under the waiter: the report then stops at the guard
    await asyncio.wait_for(waiter, 1)  # not CONNECT_TIMEOUT later through the fallback


async def test_a_subscribe_cancelled_in_the_queue_leaves_an_earlier_subscriber_alone():
    transport, bridge, connection = await connected()
    got = []
    await drive(
        connection.subscribe(TRANSFER_CHARACTERISTIC, got.append),
        lambda: bridge.events.descriptor_written(str(TRANSFER_CHARACTERISTIC), 0),
    )
    holder = asyncio.ensure_future(connection.read(VERSION_CHARACTERISTIC))
    await settle()
    second = asyncio.ensure_future(
        connection.subscribe(TRANSFER_CHARACTERISTIC, lambda data: None)
    )
    await settle()  # queued behind the read, nothing registered yet
    second.cancel()
    with pytest.raises(asyncio.CancelledError):
        await second
    bridge.events.characteristic_read(str(VERSION_CHARACTERISTIC), b"v", 0)
    await asyncio.wait_for(holder, 1)
    bridge.events.characteristic_changed(str(TRANSFER_CHARACTERISTIC), b"\x10")
    await settle()
    assert got == [b"\x10"]  # the first subscription is still in place
