"""The Android transport: Bluetooth Low Energy through a small Java bridge.

``BleBridge`` (Java, in the vendored Briefcase template under ``android/template``)
subclasses Android's abstract scan and GATT callbacks and forwards every event to
``IBleListener``, a Java interface this module implements with a Chaquopy dynamic
proxy. Every event hops onto the Toga event loop before any state is touched, so
the transport runs single-threaded like the CoreBluetooth one. The bridge and the
permission plumbing are injected, so the desktop suite tests this module against
fakes without Java.
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Callable, Iterable
from functools import partial
from uuid import UUID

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
from pyscribble.constants import CONNECT_TIMEOUT
from pyscribble.protocol.filetransfer import (
    TRANSFER_CHARACTERISTIC,
    VERSION_CHARACTERISTIC,
)

log = logging.getLogger(__name__)

PERMISSIONS = (
    "android.permission.BLUETOOTH_SCAN",
    "android.permission.BLUETOOTH_CONNECT",
)
"""Asked for at runtime as "Nearby devices"; the manifest entries come from Briefcase."""

MTU_REQUEST = 517
"""Asked for at connect so the board's 512-byte notifications arrive whole."""

# The smallest write-without-response payload BLE guarantees, and the largest
# attribute value ATT allows.
_MIN_WRITE_LENGTH = 20
_MAX_WRITE_LENGTH = 512
_PERMISSION_GRANTED = 0  # PackageManager.PERMISSION_GRANTED
_STATE_ON = 12  # BluetoothAdapter.STATE_ON
_BOND_NONE = 10  # BluetoothDevice.BOND_NONE
_BOND_BONDED = 12  # BluetoothDevice.BOND_BONDED
_GATT_SUCCESS = 0
# GATT_INSUFFICIENT_AUTHENTICATION, GATT_INSUFFICIENT_ENCRYPTION, GATT_AUTH_FAIL:
# the pairing step did not complete, or a bond one side kept is gone.
_PAIRING_STATUSES = frozenset({5, 15, 137})
# What BluetoothAdapter.checkBluetoothAddress accepts: upper-case hex pairs.
_ADDRESS = re.compile(r"[0-9A-F]{2}(:[0-9A-F]{2}){5}\Z")


def _resolve(future: asyncio.Future | None, value) -> None:
    if future is not None and not future.done():
        future.set_result(value)


def _fail(future: asyncio.Future | None, error: Exception) -> None:
    if future is not None and not future.done():
        future.set_exception(error)


def _consume(future: asyncio.Future) -> None:
    """Retrieve a future's exception so asyncio never reports it as unretrieved."""
    if not future.cancelled():
        future.exception()


def _to_bytes(value) -> bytes:
    # A Java byte[] arrives as a Chaquopy array of signed bytes; a failed read on
    # Android 12 and 12L carries none at all.
    if value is None:
        return b""
    try:
        return bytes(value)
    except TypeError, ValueError:
        return bytes(b & 0xFF for b in value)


# --- the Java side ----------------------------------------------------------------


def _activity():
    from java import jclass

    return jclass("org.beeware.android.MainActivity").singletonThis


class _Permissions:
    """Android's runtime permissions; a fake replaces this in the desktop suite."""

    def check(self, permission: str) -> bool:
        from java import jclass

        ContextCompat = jclass("androidx.core.content.ContextCompat")
        status = ContextCompat.checkSelfPermission(_activity(), permission)
        return int(status) == _PERMISSION_GRANTED

    def request(self, permissions: Iterable[str], on_complete) -> None:
        import toga

        app = toga.App.app
        if app is None:
            # Briefcase's test mode: no Toga app routes the answer back to us.
            raise BluetoothUnauthorized(
                "run the app once and allow Nearby devices before the tests"
            )
        app._impl.request_permissions(list(permissions), on_complete)


def _default_bridge_factory(events: _Events):
    """Build the Java bridge around the activity, with ``events`` as its listener."""
    from java import dynamic_proxy, jclass

    IBleListener = jclass("org.beeware.android.IBleListener")

    class Listener(dynamic_proxy(IBleListener)):
        def onScanResult(self, address, name, rssi, serviceUuids):
            events.scan_result(address, name, rssi, serviceUuids)

        def onScanFailed(self, errorCode):
            events.scan_failed(errorCode)

        def onConnected(self, attempt):
            events.connected(attempt)

        def onDisconnected(self, attempt, status):
            events.disconnected(attempt, status)

        def onServicesDiscovered(self, attempt, status):
            events.services_discovered(attempt, status)

        def onCharacteristicRead(self, attempt, uuid, value, status):
            events.characteristic_read(attempt, uuid, value, status)

        def onCharacteristicWrite(self, attempt, uuid, status):
            events.characteristic_written(attempt, uuid, status)

        def onCharacteristicChanged(self, attempt, uuid, value):
            events.characteristic_changed(attempt, uuid, value)

        def onDescriptorWrite(self, attempt, uuid, status):
            events.descriptor_written(attempt, uuid, status)

        def onMtuChanged(self, attempt, mtu, status):
            events.mtu_changed(attempt, mtu, status)

        def onAdapterStateChanged(self, state):
            events.adapter_state_changed(state)

        def onBondStateChanged(self, address, state, previousState):
            events.bond_state_changed(address, state, previousState)

    BleBridge = jclass("org.beeware.android.BleBridge")
    return BleBridge(_activity(), Listener())


class _Events:
    """The listener's events in Python terms: convert the arguments, then hop onto
    the loop. Called on Android's threads; touches no transport state itself.

    Every GATT event names the connect attempt it belongs to, the number the
    bridge's ``connect`` returned; the transport drops events about an attempt
    it has given up on."""

    def __init__(self, transport: AndroidTransport):
        self._transport = transport

    def _post(self, callback, *args) -> None:
        self._transport._loop.call_soon_threadsafe(callback, *args)

    def scan_result(self, address, name, rssi, service_uuids) -> None:
        services = frozenset(UUID(str(u)) for u in (service_uuids or []))
        self._post(
            self._transport._scan_result,
            str(address),
            None if name is None else str(name),
            int(rssi),
            services,
        )

    def scan_failed(self, error_code) -> None:
        self._post(self._transport._scan_failed, int(error_code))

    def _post_connection_event(self, attempt, name: str, *args) -> None:
        self._post(self._transport._connection_event, int(attempt), name, *args)

    def connected(self, attempt) -> None:
        self._post_connection_event(attempt, "_connected_now")

    def disconnected(self, attempt, status) -> None:
        self._post_connection_event(attempt, "_disconnected", int(status))

    def services_discovered(self, attempt, status) -> None:
        self._post_connection_event(attempt, "_services_discovered", int(status))

    def characteristic_read(self, attempt, uuid, value, status) -> None:
        self._post_connection_event(
            attempt,
            "_characteristic_read",
            UUID(str(uuid)),
            _to_bytes(value),
            int(status),
        )

    def characteristic_written(self, attempt, uuid, status) -> None:
        self._post_connection_event(
            attempt, "_characteristic_written", UUID(str(uuid)), int(status)
        )

    def characteristic_changed(self, attempt, uuid, value) -> None:
        self._post_connection_event(
            attempt, "_characteristic_changed", UUID(str(uuid)), _to_bytes(value)
        )

    def descriptor_written(self, attempt, uuid, status) -> None:
        self._post_connection_event(
            attempt, "_descriptor_written", UUID(str(uuid)), int(status)
        )

    def mtu_changed(self, attempt, mtu, status) -> None:
        self._post_connection_event(attempt, "_mtu_changed", int(mtu), int(status))

    def adapter_state_changed(self, state) -> None:
        self._post(self._transport._adapter_state_changed, int(state))

    def bond_state_changed(self, address, state, previous) -> None:
        self._post(
            self._transport._bond_state_changed, str(address), int(state), int(previous)
        )


# --- the transport ----------------------------------------------------------------


class AndroidTransport:
    def __init__(
        self,
        loop: asyncio.AbstractEventLoop,
        *,
        bridge_factory: Callable[[_Events], object] | None = None,
        permissions=None,
    ):
        self._loop = loop
        self._events = _Events(self)
        self._bridge = (bridge_factory or _default_bridge_factory)(self._events)
        self._permissions = permissions or _Permissions()
        self._on_found: Callable[[Device], None] | None = None
        self._names: dict[str, str | None] = {}
        self._connection: AndroidConnection | None = None

    # --- readiness ---

    async def wait_ready(self) -> None:
        if any(not self._permissions.check(p) for p in PERMISSIONS):
            future = self._loop.create_future()

            def complete(permissions, results) -> None:
                results = list(results)
                granted = bool(results) and all(
                    int(result) == _PERMISSION_GRANTED for result in results
                )
                self._loop.call_soon_threadsafe(_resolve, future, granted)

            self._permissions.request(PERMISSIONS, complete)
            if not await future:
                raise BluetoothUnauthorized()
        if not self._bridge.isEnabled():
            raise BluetoothOff()

    # --- scanning ---

    def start_scan(self, on_found: Callable[[Device], None]) -> None:
        self._on_found = on_found
        self._start_bridge_scan()

    def _start_bridge_scan(self) -> None:
        # Unfiltered on purpose: a bonded CircuitPython board advertises its name
        # only, with no service UUIDs, so a service filter would never see it.
        if not self._bridge.startScan():
            # Android has no scanner to offer while Bluetooth is off (it went off
            # since wait_ready, or has not come back yet); the scan starts when the
            # adapter is back (_adapter_state_changed). A closed bridge refuses too.
            log.warning(
                "scan not started: Bluetooth is off, or the transport is closed"
            )

    def stop_scan(self) -> None:
        self._on_found = None
        self._bridge.stopScan()

    # --- connecting ---

    async def connect(self, device: Device, timeout: float) -> AndroidConnection:
        if device.name is not None:
            self._names[device.id] = device.name
        return await self._connect(device.id, timeout)

    async def reconnect(self, device_id: str, timeout: float) -> AndroidConnection:
        return await self._connect(device_id, timeout)

    async def _connect(self, address: str, timeout: float) -> AndroidConnection:
        if not _ADDRESS.match(address):
            # Only a hand-edited preferences file gets here. The bridge would
            # refuse it too; checking here names the cause and makes no Java call.
            raise ConnectTimeout(f"{address!r} is not a Bluetooth address")
        if not self._bridge.isEnabled():
            raise BluetoothOff()  # the sibling checks readiness first too
        if self._connection is not None and not self._connection._closed:
            await self._connection.disconnect()
        connection = AndroidConnection(
            self, address, Device(id=address, name=self._names.get(address), rssi=0)
        )
        self._connection = connection
        attempt = int(self._bridge.connect(address))
        if not attempt:
            # Nothing was started (the adapter is off or going off, or the bridge
            # is closed): no callback will follow, so do not wait for one.
            connection._closed = True
            self._connection = None
            if not self._bridge.isEnabled():
                raise BluetoothOff()
            raise ConnectTimeout("Android refused the connection request")
        # Events are posted to later loop turns, so none can arrive before the
        # attempt is numbered here.
        connection._attempt = attempt
        try:
            await asyncio.wait_for(asyncio.shield(connection._connected), timeout)
        except TimeoutError:
            connection._abandon()
            raise ConnectTimeout(
                f"no answer from {self._names.get(address) or address} in {timeout:.0f} s"
            ) from None
        except asyncio.CancelledError:
            # The session cancels a connect when the user chooses another board:
            # the attempt or the link must not stay alive with no owner.
            connection._abandon()
            raise
        except BluetoothError:
            # A drop or the adapter going off before the link came up: release
            # the attempt, or a GATT that connects after all has no owner.
            connection._abandon()
            raise
        try:
            await asyncio.wait_for(connection._setup(), timeout)
        except TimeoutError:
            await connection.disconnect()
            raise ConnectTimeout("service discovery timed out") from None
        except BluetoothError:
            await connection.disconnect()
            raise
        except asyncio.CancelledError:
            connection._abandon()
            raise
        return connection

    # --- events, already on the loop ---

    def _scan_result(
        self, address: str, name: str | None, rssi: int, services: frozenset[UUID]
    ) -> None:
        if name is not None or address not in self._names:
            self._names[address] = name
        if self._on_found is not None:
            self._on_found(Device(id=address, name=name, rssi=rssi, services=services))

    def _scan_failed(self, code: int) -> None:
        log.warning("scan failed: Android error %d", code)

    def close(self) -> None:
        """Release everything: the scan, an open link (a requested close, so its
        listener hears ``None`` and its pending work fails as Disconnected), and
        the bridge with its broadcast receiver. The transport is dead afterwards."""
        self._on_found = None
        connection, self._connection = self._connection, None
        if connection is not None and not connection._closed:
            if connection._close_future is None:
                connection._close_future = self._loop.create_future()
            connection._handle_disconnect(None)
        self._bridge.close()

    def _connection_event(self, attempt: int, name: str, *args) -> None:
        connection = self._connection
        if connection is None or connection._attempt != attempt:
            # About an attempt this transport gave up on: the bridge lets a GATT
            # go before it delivers the event, so one can still be on its way when
            # the next attempt starts.
            return
        getattr(connection, name)(*args)

    def _adapter_state_changed(self, state: int) -> None:
        log.info("Bluetooth adapter state is now %d", state)
        if state == _STATE_ON:
            if self._on_found is not None:
                # Android forgets a scan requested while it was off.
                self._start_bridge_scan()
            return
        # Below on, the link and anything pending on it are gone.
        connection = self._connection
        if connection is not None:
            connection._handle_disconnect(BluetoothOff("Bluetooth is off"))
        self._names.clear()

    def _bond_state_changed(self, address: str, state: int, previous: int) -> None:
        log.info("bond with %s changed from %d to %d", address, previous, state)
        connection = self._connection
        if (
            state == _BOND_NONE
            and previous == _BOND_BONDED
            and connection is not None
            and not connection._closed
            and connection._address == address
        ):
            # Android dropped the bond under a live link: the board refused the
            # key this phone kept. Whatever fails next is the lost bond.
            connection._bond_lost = True


class AndroidConnection:
    def __init__(self, transport: AndroidTransport, address: str, device: Device):
        self._transport = transport
        self._bridge = transport._bridge
        self._loop = transport._loop
        self._address = address
        self._attempt = 0  # the number the bridge gave this link's connect
        self.device = device
        self.on_disconnect: Callable[[Exception | None], None] = lambda error: None
        self.max_write_length = _MIN_WRITE_LENGTH
        self._connected: asyncio.Future = self._loop.create_future()
        self._discovery: asyncio.Future | None = None
        self._mtu: asyncio.Future | None = None
        self._bonded_at_connect = False
        self._bond_lost = False  # Android dropped the bond while this link was up
        self._reads: dict[UUID, asyncio.Future] = {}
        self._writes: dict[UUID, asyncio.Future] = {}
        self._notify_requests: dict[UUID, asyncio.Future] = {}
        self._subscribers: dict[UUID, Callable[[bytes], None]] = {}
        self._close_future: asyncio.Future | None = None
        self._closed = False
        # Android allows one outstanding GATT operation per connection, across
        # characteristics: every read, write chunk, and subscribe holds this
        # while it waits out the previous operation's debt, then from its own
        # request until its callback arrives.
        self._gatt_lock = asyncio.Lock()
        # The callback of a cancelled operation, which Android still owes and
        # which the next operation waits for before issuing its own.
        self._owed: asyncio.Future | None = None

    # --- set-up, awaited by the transport right after the link is up ---

    async def _setup(self) -> None:
        self._bonded_at_connect = bool(self._bridge.isBonded(self._address))
        # Each future is created only once its request is accepted: a refused
        # request gets no answer, and a future left waiting for one would be
        # failed by the close with an exception nobody retrieves. The answer
        # cannot overtake the future: events land on later loop turns.
        if not self._bridge.discoverServices():
            raise BluetoothError("service discovery was refused")
        self._discovery = self._loop.create_future()
        await self._discovery
        found = {UUID(str(uuid)) for uuid in self._bridge.characteristicUuids()}
        if VERSION_CHARACTERISTIC not in found or TRANSFER_CHARACTERISTIC not in found:
            raise ServiceNotFound("the board does not offer the file transfer service")
        if self._bridge.requestMtu(MTU_REQUEST):
            self._mtu = self._loop.create_future()
            mtu = await self._mtu
            if mtu is not None:
                self.max_write_length = min(
                    max(_MIN_WRITE_LENGTH, mtu - 3), _MAX_WRITE_LENGTH
                )

    def _abandon(self) -> None:
        """Give up on a connect attempt: mark it closed, and ask Android to drop
        whatever it has. Any report that still arrives (none for a link that never
        came up; a disconnect for one that did) stops at the closed guard."""
        self._closed = True
        # A disconnect() waiting on this attempt's report would wait out the
        # fallback otherwise: the report stops at the closed guard from here on.
        _resolve(self._close_future, None)
        if self._transport._connection is self:
            # A newer attempt owns the bridge's GATT once it has replaced this one;
            # that attempt's own clean-up, not this one's, may let it go.
            self._bridge.disconnect()

    # --- the Connection interface ---

    async def read(self, characteristic: UUID) -> bytes:
        return await self._operation(
            self._reads,
            characteristic,
            partial(self._bridge.read, str(characteristic)),
            f"the read of {characteristic}",
        )

    async def write(self, characteristic: UUID, data: bytes) -> None:
        key = str(characteristic)
        for start in range(0, len(data), self.max_write_length):
            chunk = data[start : start + self.max_write_length]
            # Flow control, one chunk at a time: the next write goes out only
            # after Android reports this one, so write-without-response never
            # overruns the stack. Two writers would interleave by chunk; the
            # client runs one command at a time.
            await self._operation(
                self._writes,
                characteristic,
                partial(self._bridge.writeNoResponse, key, chunk),
                f"the write to {characteristic}",
            )

    async def subscribe(
        self, characteristic: UUID, on_notify: Callable[[bytes], None]
    ) -> None:
        # Pairing: the transfer characteristic is encrypted, so on a first
        # connection this call is where Android shows its pairing dialog. A
        # pairing that fails arrives as the descriptor write's GATT status, which
        # _error turns into PairingFailed; a request Android declines to send at
        # all is refused like any other operation.
        def issue() -> bool:
            # Registered only now, under the lock and after the previous request's
            # late answer has landed, so a failure of that one cannot remove this.
            self._subscribers[characteristic] = on_notify
            return self._bridge.setNotify(str(characteristic), True)

        try:
            await self._operation(
                self._notify_requests,
                characteristic,
                issue,
                f"the subscription to {characteristic}",
            )
        except BaseException:
            if self._subscribers.get(characteristic) is on_notify:
                # Only this request's callback: a cancel while still queued for
                # the lock registered nothing, and an earlier subscriber stays.
                del self._subscribers[characteristic]
            raise

    async def _operation(
        self,
        table: dict[UUID, asyncio.Future],
        key: UUID,
        issue: Callable[[], bool],
        what: str,
    ):
        """Issue one GATT operation and await its callback, holding the lock from
        the request until the answer; ``issue`` returning False is a refusal."""
        async with self._gatt_lock:
            await self._settle_owed()
            self._check_open()
            future = self._loop.create_future()
            table[key] = future
            if not issue():
                del table[key]
                raise BluetoothError(f"{what} was refused")
            try:
                return await future
            except asyncio.CancelledError:
                # Android still owes the callback, and refuses the next operation
                # until it lands: leave a future in the cancelled one's place for
                # the answer, and make the next operation wait for it first.
                if table.get(key) is future:
                    owed = self._loop.create_future()
                    # Nobody awaits the answer itself (a failure there belongs to
                    # the cancelled caller), so retrieve it as it lands.
                    owed.add_done_callback(_consume)
                    table[key] = owed
                    self._owed = owed
                raise

    async def _settle_owed(self) -> None:
        owed = self._owed
        if owed is None:
            return
        if not owed.done():
            # Android answers every request it accepted, or the link ends and the
            # answer fails with it (a pairing dialog can hold it for a while), so
            # the wait is bounded by the link's own life. asyncio.wait leaves the
            # future alone if this waiter is cancelled: the debt stays.
            await asyncio.wait({owed})
        self._owed = None

    async def disconnect(self) -> None:
        if self._closed:
            return
        if self._close_future is None:
            self._close_future = self._loop.create_future()
            if not self._bridge.disconnect():
                # Nothing to close on Android's side: no callback will come.
                self._handle_disconnect(None)
                return
        try:
            await asyncio.wait_for(asyncio.shield(self._close_future), CONNECT_TIMEOUT)
        except TimeoutError:
            log.warning(
                "no disconnect callback from Android; treating the link as closed"
            )
            self._handle_disconnect(None)

    # --- events, already on the loop ---

    def _connected_now(self) -> None:
        _resolve(self._connected, None)

    def _services_discovered(self, status: int) -> None:
        if status == _GATT_SUCCESS:
            _resolve(self._discovery, None)
        else:
            _fail(
                self._discovery,
                BluetoothError(f"service discovery failed: GATT status {status}"),
            )

    def _mtu_changed(self, mtu: int, status: int) -> None:
        if status != _GATT_SUCCESS:
            log.warning("MTU request failed: GATT status %d", status)
            mtu = None
        if self._mtu is not None:
            _resolve(self._mtu, mtu)

    def _characteristic_read(self, uuid: UUID, value: bytes, status: int) -> None:
        future = self._reads.pop(uuid, None)
        if future is None or future.done():
            return
        if status == _GATT_SUCCESS:
            future.set_result(value)
        else:
            future.set_exception(self._error(status, f"the read of {uuid}"))

    def _characteristic_written(self, uuid: UUID, status: int) -> None:
        future = self._writes.pop(uuid, None)
        if future is None or future.done():
            return
        if status == _GATT_SUCCESS:
            future.set_result(None)
        else:
            future.set_exception(self._error(status, f"the write to {uuid}"))

    def _characteristic_changed(self, uuid: UUID, value: bytes) -> None:
        callback = self._subscribers.get(uuid)
        if callback is not None:
            callback(value)

    def _descriptor_written(self, uuid: UUID, status: int) -> None:
        future = self._notify_requests.pop(uuid, None)
        if future is None or future.done():
            return
        if status == _GATT_SUCCESS:
            future.set_result(None)
        else:
            self._subscribers.pop(uuid, None)
            future.set_exception(self._error(status, f"notifications on {uuid}"))

    def _error(self, status: int, what: str) -> BluetoothError:
        """Map a GATT status onto the transport's errors."""
        if self._bond_lost:
            return BondLost(
                f"{what}: Android dropped its bond with the board (GATT status {status})"
            )
        if status in _PAIRING_STATUSES:
            text = f"{what}: the pairing step did not complete (GATT status {status})"
            # Bonded here but refused there: the board no longer has the key.
            return BondLost(text) if self._bonded_at_connect else PairingFailed(text)
        return BluetoothError(f"{what} failed: GATT status {status}")

    def _disconnected(self, status: int) -> None:
        error = (
            None
            if status == _GATT_SUCCESS
            else BluetoothError(f"the link closed: GATT status {status}")
        )
        self._handle_disconnect(error)

    def _handle_disconnect(self, error: BluetoothError | None) -> None:
        if self._closed:
            # Already reported (by Android, by the adapter going off, by a
            # timeout, or by close), or abandoned: nobody listens any more.
            return
        self._closed = True
        if not self._connected.done():
            # The link never came up: the connect attempt fails; nobody listens yet.
            failure = (
                error
                if isinstance(error, BluetoothOff)
                else ConnectTimeout(
                    str(error) if error else "the board closed the link"
                )
            )
            self._connected.set_exception(failure)
            # A disconnect() on the attempt is waiting for this report too.
            _resolve(self._close_future, None)
            return
        if self._close_future is not None:
            failure = None  # the close was requested
        elif isinstance(error, PairingFailed):
            failure = error  # the bond is gone; say so rather than "disconnected"
        elif self._bond_lost:
            failure = BondLost(
                "Android dropped its bond with the board"
                + (f": {error}" if error else "")
            )
        else:
            failure = Disconnected(str(error) if error else "the board disconnected")
        pending = [
            *self._reads.values(),
            *self._writes.values(),
            *self._notify_requests.values(),
        ]
        for future in pending:
            _fail(future, failure or Disconnected("the connection was closed"))
        # Set-up was still running: the connect itself fails, with the adapter's
        # own error when that is the cause, so the app says "turn on Bluetooth".
        setup_failure = error if isinstance(error, BluetoothOff) else failure
        for future in (self._discovery, self._mtu):
            _fail(future, setup_failure or Disconnected("the connection was closed"))
        self._reads.clear()
        self._writes.clear()
        self._notify_requests.clear()
        if self._close_future is not None:
            _resolve(self._close_future, None)
        self.on_disconnect(failure)

    def _check_open(self) -> None:
        if self._closed:
            raise Disconnected("the board is not connected")
