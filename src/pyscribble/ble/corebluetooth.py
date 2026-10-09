"""CoreBluetooth transport for macOS and iOS, through Rubicon-ObjC.

The central manager runs on a private serial dispatch queue, so delegate callbacks
arrive on a background thread. Each callback converts what it needs into plain
Python values and hops onto the asyncio loop with ``call_soon_threadsafe`` before
touching any state. That keeps this module independent of the main run loop, which
Toga drives in the app but pytest does not drive in the hardware tests.

Four things decide whether this works, and each is named where it happens:
readiness, retention, flow control, and pairing.
"""

from __future__ import annotations

import asyncio
import ctypes
import ctypes.util
import logging
from collections.abc import Callable
from uuid import UUID

from rubicon.objc import (
    NSArray,
    NSObject,
    ObjCClass,
    ObjCInstance,
    ObjCProtocol,
    objc_method,
    py_from_ns,
)
from rubicon.objc.runtime import load_library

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

load_library("CoreBluetooth")
CBCentralManager = ObjCClass("CBCentralManager")
CBUUID = ObjCClass("CBUUID")
NSUUID = ObjCClass("NSUUID")
NSData = ObjCClass("NSData")
CBCentralManagerDelegate = ObjCProtocol("CBCentralManagerDelegate")
CBPeripheralDelegate = ObjCProtocol("CBPeripheralDelegate")

# CBManagerState
_STATE_UNAUTHORIZED = 3
_STATE_POWERED_ON = 5
# CBCharacteristicWriteType
_WRITE_WITHOUT_RESPONSE = 1
# CBPeripheralState
_PERIPHERAL_DISCONNECTED = 0
# The smallest write-without-response payload BLE guarantees
_MIN_WRITE_LENGTH = 20
# NSError codes that mean the OS pairing step did not complete:
# CBATTError insufficientAuthentication, insufficientAuthorization, insufficientEncryption
_ATT_AUTHENTICATION_CODES = {5, 8, 15}
# CBError peerRemovedPairingInformation
_CB_PEER_REMOVED_PAIRING = 14
_BLUETOOTH_BASE_SUFFIX = "-0000-1000-8000-00805F9B34FB"

_libsystem = ctypes.CDLL(ctypes.util.find_library("System"))
_libsystem.dispatch_queue_create.restype = ctypes.c_void_p
_libsystem.dispatch_queue_create.argtypes = [ctypes.c_char_p, ctypes.c_void_p]


def _make_queue(label: str) -> ObjCInstance:
    """A private serial dispatch queue, wrapped as the ObjC object it is."""
    return ObjCInstance(
        ctypes.c_void_p(_libsystem.dispatch_queue_create(label.encode(), None))
    )


def _uuid_from_cb(cbuuid) -> UUID:
    """CoreBluetooth shortens Bluetooth-base UUIDs to 16 or 32 bits; expand them back."""
    text = str(cbuuid.UUIDString)
    if len(text) == 4:
        text = f"0000{text}{_BLUETOOTH_BASE_SUFFIX}"
    elif len(text) == 8:
        text = f"{text}{_BLUETOOTH_BASE_SUFFIX}"
    return UUID(text)


def _cbuuid(uuid: UUID):
    return CBUUID.UUIDWithString(str(uuid).upper())


def _describe(error) -> str | None:
    return None if error is None else str(error.localizedDescription)


def _translate(error) -> BluetoothError:
    """Map an NSError from CoreBluetooth onto the transport's errors."""
    domain = str(error.domain)
    code = int(error.code)
    text = str(error.localizedDescription)
    if domain == "CBErrorDomain" and code == _CB_PEER_REMOVED_PAIRING:
        return BondLost(text)
    if domain == "CBATTErrorDomain" and code in _ATT_AUTHENTICATION_CODES:
        return PairingFailed(text)
    return BluetoothError(text)


class _CentralDelegate(NSObject, protocols=[CBCentralManagerDelegate]):
    transport = None  # set right after init; Rubicon objects accept Python attributes

    @objc_method
    def centralManagerDidUpdateState_(self, central) -> None:
        self.transport._post(self.transport._state_changed, int(central.state))

    @objc_method
    def centralManager_didDiscoverPeripheral_advertisementData_RSSI_(
        self, central, peripheral, advertisementData, rssi
    ) -> None:
        local_name = advertisementData.objectForKey("kCBAdvDataLocalName")
        name = None if local_name is None else str(local_name)
        advertised = advertisementData.objectForKey("kCBAdvDataServiceUUIDs")
        services = frozenset(_uuid_from_cb(cbuuid) for cbuuid in advertised or [])
        self.transport._post(
            self.transport._discovered, peripheral, name, int(rssi.intValue), services
        )

    @objc_method
    def centralManager_didConnectPeripheral_(self, central, peripheral) -> None:
        self.transport._post(self.transport._connected, peripheral)

    @objc_method
    def centralManager_didFailToConnectPeripheral_error_(
        self, central, peripheral, error
    ) -> None:
        self.transport._post(
            self.transport._connect_failed, peripheral, _describe(error)
        )

    @objc_method
    def centralManager_didDisconnectPeripheral_error_(
        self, central, peripheral, error
    ) -> None:
        self.transport._post(
            self.transport._disconnected,
            peripheral,
            None if error is None else _translate(error),
        )


class _PeripheralDelegate(NSObject, protocols=[CBPeripheralDelegate]):
    connection = None  # set right after init

    @objc_method
    def peripheral_didDiscoverServices_(self, peripheral, error) -> None:
        self.connection._post(self.connection._services_discovered, _describe(error))

    @objc_method
    def peripheral_didDiscoverCharacteristicsForService_error_(
        self, peripheral, service, error
    ) -> None:
        self.connection._post(
            self.connection._characteristics_discovered, service, _describe(error)
        )

    @objc_method
    def peripheral_didUpdateValueForCharacteristic_error_(
        self, peripheral, characteristic, error
    ) -> None:
        key = _uuid_from_cb(characteristic.UUID)
        if error is not None:
            self.connection._post(self.connection._value_failed, key, _translate(error))
            return
        value = characteristic.value
        data = b"" if value is None else bytes(py_from_ns(value))
        self.connection._post(self.connection._value_updated, key, data)

    @objc_method
    def peripheral_didUpdateNotificationStateForCharacteristic_error_(
        self, peripheral, characteristic, error
    ) -> None:
        key = _uuid_from_cb(characteristic.UUID)
        failure = None if error is None else _translate(error)
        self.connection._post(self.connection._notify_state_updated, key, failure)

    @objc_method
    def peripheralIsReadyToSendWriteWithoutResponse_(self, peripheral) -> None:
        self.connection._post(self.connection._ready_to_write)


class CoreBluetoothTransport:
    def __init__(self, loop: asyncio.AbstractEventLoop):
        self._loop = loop
        self._queue = _make_queue("com.kattni.pyscribble.ble")
        self._delegate = _CentralDelegate.alloc().init()
        self._delegate.transport = self
        self._state: int | None = None
        self._state_waiters: list[asyncio.Future] = []
        # Retention: CoreBluetooth drops a CBPeripheral nobody holds. Everything
        # discovered or retrieved lives in this dictionary until the transport dies.
        self._peripherals: dict[str, ObjCInstance] = {}
        self._names: dict[str, str | None] = {}
        self._connect_futures: dict[str, asyncio.Future] = {}
        self._connections: dict[str, CoreBluetoothConnection] = {}
        self._on_found: Callable[[Device], None] | None = None
        self._manager = CBCentralManager.alloc().initWithDelegate(
            self._delegate, queue=self._queue
        )

    def _post(self, callback, *args) -> None:
        self._loop.call_soon_threadsafe(callback, *args)

    # --- readiness ---

    async def wait_ready(self) -> None:
        if self._state is None:
            future = self._loop.create_future()
            self._state_waiters.append(future)
            await future
        self._raise_unless_on()

    def _raise_unless_on(self) -> None:
        if self._state == _STATE_POWERED_ON:
            return
        if self._state == _STATE_UNAUTHORIZED:
            raise BluetoothUnauthorized()
        raise BluetoothOff()

    def _state_changed(self, state: int) -> None:
        log.info("CoreBluetooth state is now %d", state)
        self._state = state
        waiters, self._state_waiters = self._state_waiters, []
        for future in waiters:
            if not future.done():
                future.set_result(None)
        if state == _STATE_POWERED_ON:
            if self._on_found is not None:
                # CoreBluetooth discards a scan requested while it was off.
                self._manager.scanForPeripheralsWithServices(None, options=None)
            return
        # Below powered on, every peripheral this manager handed out is invalid.
        # The error names the cause, so a connect caught by it tells the user
        # to allow Bluetooth or to turn it on, whichever applies.
        error = (
            BluetoothUnauthorized("Bluetooth permission was revoked")
            if state == _STATE_UNAUTHORIZED
            else BluetoothOff("Bluetooth is off")
        )
        connections, self._connections = self._connections, {}
        for connection in connections.values():
            connection._handle_disconnect(error)
        futures, self._connect_futures = self._connect_futures, {}
        for future in futures.values():
            if not future.done():
                future.set_exception(error)
        self._peripherals.clear()
        self._names.clear()

    # --- scanning ---

    def start_scan(self, on_found: Callable[[Device], None]) -> None:
        # Unfiltered on purpose: a bonded CircuitPython board advertises its name
        # only, with no service UUIDs, so a service filter would never see it.
        self._on_found = on_found
        self._manager.scanForPeripheralsWithServices(None, options=None)

    def stop_scan(self) -> None:
        self._on_found = None
        self._manager.stopScan()

    def _discovered(
        self, peripheral, name: str | None, rssi: int, services: frozenset[UUID]
    ) -> None:
        identifier = str(peripheral.identifier.UUIDString)
        self._peripherals[identifier] = peripheral
        if name is None and peripheral.name is not None:
            name = str(peripheral.name)
        self._names[identifier] = name
        if self._on_found is not None:
            self._on_found(
                Device(id=identifier, name=name, rssi=rssi, services=services)
            )

    # --- connecting ---

    async def connect(self, device: Device, timeout: float) -> CoreBluetoothConnection:
        peripheral = self._peripherals.get(device.id)
        if peripheral is None:
            return await self.reconnect(device.id, timeout)
        return await self._connect_peripheral(peripheral, timeout)

    async def reconnect(
        self, device_id: str, timeout: float
    ) -> CoreBluetoothConnection:
        await self.wait_ready()
        try:
            UUID(device_id)
        except ValueError:
            raise ConnectTimeout(
                f"{device_id!r} is not a CoreBluetooth identifier"
            ) from None
        identifiers = NSArray.arrayWithObject(
            NSUUID.alloc().initWithUUIDString(device_id)
        )
        known = self._manager.retrievePeripheralsWithIdentifiers(identifiers)
        if len(known) == 0:
            raise ConnectTimeout(
                f"this Mac does not know a board with identifier {device_id}"
            )
        peripheral = known[0]
        self._peripherals[device_id] = peripheral
        if peripheral.name is not None:
            self._names[device_id] = str(peripheral.name)
        return await self._connect_peripheral(peripheral, timeout)

    async def _connect_peripheral(
        self, peripheral, timeout: float
    ) -> CoreBluetoothConnection:
        await self.wait_ready()
        identifier = str(peripheral.identifier.UUIDString)
        future = self._loop.create_future()
        self._connect_futures[identifier] = future
        self._manager.connectPeripheral(peripheral, options=None)
        try:
            await asyncio.wait_for(future, timeout)
        except TimeoutError:
            self._manager.cancelPeripheralConnection(peripheral)
            raise ConnectTimeout(
                f"no answer from {self._names.get(identifier) or identifier} in {timeout:.0f} s"
            ) from None
        except asyncio.CancelledError:
            # The session cancels a connect when the user chooses another board.
            # CoreBluetooth keeps the request alive until it is cancelled, and a
            # board that answered later would have a link with no owner.
            self._manager.cancelPeripheralConnection(peripheral)
            raise
        finally:
            self._connect_futures.pop(identifier, None)
        connection = CoreBluetoothConnection(
            self,
            peripheral,
            Device(id=identifier, name=self._names.get(identifier), rssi=0),
        )
        self._connections[identifier] = connection
        try:
            await asyncio.wait_for(connection._discover(), timeout)
        except TimeoutError:
            await connection.disconnect()
            raise ConnectTimeout("service discovery timed out") from None
        except BluetoothError:
            await connection.disconnect()
            raise
        except asyncio.CancelledError:
            self._connections.pop(identifier, None)
            connection._abandon()
            raise
        return connection

    def _connected(self, peripheral) -> None:
        future = self._connect_futures.get(str(peripheral.identifier.UUIDString))
        if future is not None and not future.done():
            future.set_result(None)

    def _connect_failed(self, peripheral, description: str | None) -> None:
        future = self._connect_futures.get(str(peripheral.identifier.UUIDString))
        if future is not None and not future.done():
            future.set_exception(ConnectTimeout(description or "connection failed"))

    def _disconnected(self, peripheral, error: BluetoothError | None) -> None:
        connection = self._connections.pop(str(peripheral.identifier.UUIDString), None)
        if connection is not None:
            connection._handle_disconnect(error)


class CoreBluetoothConnection:
    def __init__(self, transport: CoreBluetoothTransport, peripheral, device: Device):
        self._transport = transport
        self._loop = transport._loop
        self._peripheral = peripheral
        self.device = device
        self._delegate = _PeripheralDelegate.alloc().init()
        self._delegate.connection = self
        peripheral.delegate = self._delegate
        self.on_disconnect: Callable[[Exception | None], None] = lambda error: None
        self._characteristics: dict[UUID, ObjCInstance] = {}
        self._discovery: asyncio.Future | None = None
        self._pending_services = 0
        self._reads: dict[UUID, asyncio.Future] = {}
        self._notify_requests: dict[UUID, asyncio.Future] = {}
        self._subscribers: dict[UUID, Callable[[bytes], None]] = {}
        self._write_ready: asyncio.Future | None = None
        self._close_future: asyncio.Future | None = None
        self._closed = False

    def _post(self, callback, *args) -> None:
        self._loop.call_soon_threadsafe(callback, *args)

    @property
    def max_write_length(self) -> int:
        # Read on demand: at didConnect, before MTU negotiation, CoreBluetooth reports
        # a provisional value. Floored at the BLE minimum so chunking never stalls.
        reported = int(
            self._peripheral.maximumWriteValueLengthForType(_WRITE_WITHOUT_RESPONSE)
        )
        return max(_MIN_WRITE_LENGTH, reported)

    # --- discovery ---

    async def _discover(self) -> None:
        self._discovery = self._loop.create_future()
        self._peripheral.discoverServices(None)
        await self._discovery
        if (
            VERSION_CHARACTERISTIC not in self._characteristics
            or TRANSFER_CHARACTERISTIC not in self._characteristics
        ):
            raise ServiceNotFound("the board does not offer the file transfer service")

    def _services_discovered(self, description: str | None) -> None:
        if self._closed:
            return  # an abandoned connect: the peripheral is no longer ours to ask
        if description is not None:
            self._fail_discovery(BluetoothError(description))
            return
        services = list(self._peripheral.services or [])
        if not services:
            self._fail_discovery(ServiceNotFound("the board offers no services"))
            return
        self._pending_services = len(services)
        for service in services:
            self._peripheral.discoverCharacteristics(None, forService=service)

    def _characteristics_discovered(self, service, description: str | None) -> None:
        if self._closed:
            return
        if description is not None:
            self._fail_discovery(BluetoothError(description))
            return
        for characteristic in service.characteristics or []:
            self._characteristics[_uuid_from_cb(characteristic.UUID)] = characteristic
        self._pending_services -= 1
        if (
            self._pending_services == 0
            and self._discovery is not None
            and not self._discovery.done()
        ):
            self._discovery.set_result(None)

    def _fail_discovery(self, error: Exception) -> None:
        if self._discovery is not None and not self._discovery.done():
            self._discovery.set_exception(error)

    def _abandon(self) -> None:
        """Give up on a connect cancelled during discovery: the link is up, so ask
        CoreBluetooth to drop it. The transport has already forgotten this
        connection, so the drop's report finds nothing; the flag keeps a discovery
        report already on its way from asking the dropped peripheral anything."""
        self._closed = True
        self._transport._manager.cancelPeripheralConnection(self._peripheral)

    def _characteristic(self, uuid: UUID):
        try:
            return self._characteristics[uuid]
        except KeyError:
            raise KeyError(
                f"characteristic {uuid} was not discovered on this board"
            ) from None

    # --- the Connection interface ---

    async def read(self, characteristic: UUID) -> bytes:
        self._check_open()
        native = self._characteristic(characteristic)
        future = self._loop.create_future()
        self._reads[characteristic] = future
        self._peripheral.readValueForCharacteristic(native)
        return await future

    async def subscribe(
        self, characteristic: UUID, on_notify: Callable[[bytes], None]
    ) -> None:
        # Pairing: the transfer characteristic is encrypted, so on a first connection
        # this call is where macOS shows its pairing prompt. A refusal arrives as an
        # authentication error, which _translate turns into PairingFailed.
        self._check_open()
        native = self._characteristic(characteristic)
        self._subscribers[characteristic] = on_notify
        future = self._loop.create_future()
        self._notify_requests[characteristic] = future
        self._peripheral.setNotifyValue(True, forCharacteristic=native)
        await future

    async def write(self, characteristic: UUID, data: bytes) -> None:
        native = self._characteristic(characteristic)
        for start in range(0, len(data), self.max_write_length):
            chunk = data[start : start + self.max_write_length]
            await self._wait_writable()
            self._peripheral.writeValue(
                NSData.dataWithBytes(chunk, length=len(chunk)),
                forCharacteristic=native,
                type=_WRITE_WITHOUT_RESPONSE,
            )

    async def _wait_writable(self) -> None:
        # Flow control: write-without-response drops bytes when the stack is busy.
        self._check_open()
        if self._peripheral.canSendWriteWithoutResponse:
            return
        future = self._loop.create_future()
        self._write_ready = future
        await future
        self._check_open()

    async def disconnect(self) -> None:
        if self._closed:
            return
        if self._close_future is None:
            self._close_future = self._loop.create_future()
            if int(self._peripheral.state) == _PERIPHERAL_DISCONNECTED:
                # Already gone: CoreBluetooth would never answer a cancel.
                self._handle_disconnect(None)
                return
            self._transport._manager.cancelPeripheralConnection(self._peripheral)
        try:
            await asyncio.wait_for(asyncio.shield(self._close_future), CONNECT_TIMEOUT)
        except TimeoutError:
            log.warning(
                "no disconnect callback from CoreBluetooth; treating the link as closed"
            )
            self._handle_disconnect(None)

    # --- callbacks, already on the loop ---

    def _value_updated(self, key: UUID, data: bytes) -> None:
        future = self._reads.pop(key, None)
        if future is not None:
            if not future.done():
                future.set_result(data)
            return
        callback = self._subscribers.get(key)
        if callback is not None:
            callback(data)

    def _value_failed(self, key: UUID, error: Exception) -> None:
        future = self._reads.pop(key, None)
        if future is not None and not future.done():
            future.set_exception(error)
        else:
            log.warning("characteristic %s reported %s", key, error)

    def _notify_state_updated(self, key: UUID, error: Exception | None) -> None:
        future = self._notify_requests.pop(key, None)
        if future is None or future.done():
            return
        if error is None:
            future.set_result(None)
        else:
            future.set_exception(error)

    def _ready_to_write(self) -> None:
        future, self._write_ready = self._write_ready, None
        if future is not None and not future.done():
            future.set_result(None)

    def _handle_disconnect(self, error: BluetoothError | None) -> None:
        if self._closed:
            return  # already reported: by CoreBluetooth, by a power-off, or by a timeout
        self._closed = True
        if self._close_future is not None:
            failure = None  # the close was requested
        elif isinstance(error, PairingFailed):
            failure = error  # the bond is gone; say so rather than "disconnected"
        else:
            failure = Disconnected(str(error) if error else "the board disconnected")
        pending = [*self._reads.values(), *self._notify_requests.values()]
        if self._write_ready is not None:
            pending.append(self._write_ready)
        for future in pending:
            if not future.done():
                future.set_exception(
                    failure or Disconnected("the connection was closed")
                )
        # Discovery still running: the connect itself fails, with the adapter's
        # own error when that is the cause, so the app says "turn on Bluetooth"
        # or "allow Bluetooth" rather than "couldn't connect".
        setup_failure = (
            error
            if isinstance(error, (BluetoothOff, BluetoothUnauthorized))
            else failure
        )
        self._fail_discovery(setup_failure or Disconnected("the connection was closed"))
        self._reads.clear()
        self._notify_requests.clear()
        self._write_ready = None
        if self._close_future is not None and not self._close_future.done():
            self._close_future.set_result(None)
        self.on_disconnect(failure)

    def _check_open(self) -> None:
        if self._closed:
            raise Disconnected("the board is not connected")
