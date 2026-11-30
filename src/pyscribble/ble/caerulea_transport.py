"""The Bluetooth transport, on caerulea.

caerulea (https://github.com/kattni/caerulea) has the platform code: CoreBluetooth
on iOS and macOS, and Android's Bluetooth API on Android. This module fits its API
to the transport interface: callbacks instead of async iterators, the transport's
errors instead of caerulea's, and writes split at the connection's write length.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from uuid import UUID

import caerulea
from caerulea.backends import Backend

from pyscribble.ble.transport import (
    BluetoothError,
    BluetoothOff,
    BluetoothUnauthorized,
    BondLost,
    ConnectTimeout,
    Device,
    DisconnectCallback,
    Disconnected,
    FoundCallback,
    NotifyCallback,
    PairingFailed,
    ScanErrorCallback,
    ServiceNotFound,
)
from pyscribble.constants import PAIRING_TIMEOUT
from pyscribble.protocol import filetransfer, serial

log = logging.getLogger(__name__)

# The smallest write-without-response payload BLE guarantees, and the largest
# attribute value ATT allows.
_MIN_WRITE_LENGTH = 20
_MAX_WRITE_LENGTH = 512
# GATT statuses that mean the system pairing step did not complete: ATT's
# insufficient authentication (5), authorization (8) and encryption (15), and
# Android's GATT_AUTH_FAIL (137).
_PAIRING_STATUSES = frozenset({5, 8, 15, 137})
# Discovering only these is quicker on Apple platforms.
_SERVICES = (filetransfer.SERVICE_UUID, serial.SERVICE_UUID)


def _translate(error: caerulea.BluetoothError) -> BluetoothError:
    """caerulea's exception as the transport's."""
    text = str(error)
    match error:
        case caerulea.BondLost():
            return BondLost(text)
        case caerulea.PairingFailed():
            return PairingFailed(text)
        case caerulea.GattError() if error.status in _PAIRING_STATUSES:
            return PairingFailed(text)
        case caerulea.AdapterUnavailable():
            return BluetoothOff(text)
        case caerulea.PermissionDenied():
            return BluetoothUnauthorized(text)
        case caerulea.NotConnected():
            # A lost bond says so rather than "disconnected".
            if isinstance(error.__cause__, caerulea.PairingFailed):
                return _translate(error.__cause__)
            return Disconnected(text)
        case caerulea.AttributeNotFound():
            return ServiceNotFound(text)
    return BluetoothError(text)


class CaeruleaTransport:
    def __init__(self, backend_factory: Callable[[], Backend] | None = None):
        # None lets caerulea pick the platform's backend; the tests pass a fake.
        self._backend_factory = backend_factory
        self._central: caerulea.Central | None = None
        # Held while a Central opens, so two callers never open one each.
        self._opening = asyncio.Lock()
        self._scan_task: asyncio.Task | None = None
        # The latest advertised name of each device: not every advertisement
        # carries one, and the reconnect has none to go on.
        self._names: dict[str, str] = {}

    async def wait_ready(self) -> None:
        async with self._opening:
            await self._open()

    async def _ready_central(self) -> caerulea.Central:
        async with self._opening:
            if self._central is None:
                await self._open()
            return self._central

    async def _open(self) -> None:
        central = self._central
        if central is not None and central.connections:
            return  # a live link proves the adapter
        # caerulea checks the adapter and the permission only as a Central opens,
        # and the session asks again after Bluetooth may have gone off, so each
        # call opens a fresh one.
        self._central = None
        if central is not None:
            await central.close()
        backend = self._backend_factory() if self._backend_factory else None
        central = caerulea.Central(backend)
        try:
            await central.open()
        except caerulea.BluetoothError as exc:
            # Central.close() skips a Central that never opened, so release
            # what the backend made on the way, such as CoreBluetooth's manager.
            await central.backend.close()
            raise _translate(exc) from exc
        self._central = central

    async def close(self) -> None:
        """Stop scanning and close every link. The hardware tests call this."""
        self.stop_scan()
        central, self._central = self._central, None
        if central is not None:
            await central.close()

    # --- scanning ---

    def start_scan(
        self, on_found: FoundCallback, on_error: ScanErrorCallback | None = None
    ) -> None:
        self.stop_scan()
        self._scan_task = asyncio.get_running_loop().create_task(
            self._scan(on_found, on_error)
        )

    def stop_scan(self) -> None:
        task, self._scan_task = self._scan_task, None
        if task is not None:
            task.cancel()

    async def _scan(
        self, on_found: FoundCallback, on_error: ScanErrorCallback | None
    ) -> None:
        try:
            central = await self._ready_central()
            # Unfiltered on purpose: a bonded CircuitPython board advertises its
            # name only, with no service UUIDs, so a service filter would never
            # see it.
            async with central.scan() as scanner:
                async for advertisement in scanner:
                    try:
                        on_found(self._device(advertisement))
                    except Exception:
                        log.exception("a scan result handler failed")
        except (caerulea.BluetoothError, BluetoothError) as exc:
            # Turning Bluetooth off ends the scan, and it doesn't resume.
            log.warning("scanning stopped: %s", exc)
            if on_error is not None:
                if isinstance(exc, caerulea.BluetoothError):
                    exc = _translate(exc)
                on_error(exc)

    def _device(self, advertisement: caerulea.Advertisement) -> Device:
        identifier = advertisement.identifier
        if advertisement.name is not None:
            self._names[identifier] = advertisement.name
        return Device(
            id=identifier,
            name=self._names.get(identifier),
            rssi=advertisement.rssi if advertisement.rssi is not None else 0,
            services=frozenset(advertisement.service_uuids),
        )

    # --- connecting ---

    async def connect(self, device: Device, timeout: float) -> CaeruleaConnection:
        if device.name is not None:
            self._names[device.id] = device.name
        return await self.reconnect(device.id, timeout)

    async def reconnect(self, device_id: str, timeout: float) -> CaeruleaConnection:
        """caerulea scans for a board the OS doesn't know yet, within ``timeout``."""
        central = await self._ready_central()
        name = self._names.get(device_id)
        try:
            link = await central.connect(device_id, timeout=timeout, services=_SERVICES)
        except TimeoutError:
            raise ConnectTimeout(
                f"no answer from {name or device_id} in {timeout:.0f} s"
            ) from None
        except (caerulea.DeviceNotFound, caerulea.ConnectionFailed) as exc:
            raise ConnectTimeout(str(exc)) from exc
        except caerulea.BluetoothError as exc:
            raise _translate(exc) from exc
        connection = CaeruleaConnection(
            link, Device(id=device_id, name=link.name or name, rssi=0)
        )
        try:
            link.characteristic(filetransfer.VERSION_CHARACTERISTIC)
            link.characteristic(filetransfer.TRANSFER_CHARACTERISTIC)
        except caerulea.AttributeNotFound:
            await connection.disconnect()
            raise ServiceNotFound(
                "the board does not offer the file transfer service"
            ) from None
        return connection


class CaeruleaConnection:
    def __init__(self, link: caerulea.Connection, device: Device):
        self._link = link
        self.device = device
        self.on_disconnect: DisconnectCallback = lambda error: None
        self._closing = False
        self._reported = False
        loop = asyncio.get_running_loop()
        self._tasks = {loop.create_task(self._watch())}

    @property
    def max_write_length(self) -> int:
        return min(max(_MIN_WRITE_LENGTH, self._link.mtu - 3), _MAX_WRITE_LENGTH)

    async def read(self, characteristic: UUID) -> bytes:
        # No timeout here: the client and the session time their own steps, and
        # on a first connection a read may wait on the system pairing prompt.
        try:
            return await self._link.read(characteristic, timeout=None)
        except caerulea.BluetoothError as exc:
            raise self._failure(exc) from exc

    async def write(self, characteristic: UUID, data: bytes) -> None:
        """Write without response, split at ``max_write_length``. caerulea waits
        until the platform can take each piece."""
        try:
            size = self.max_write_length
            for start in range(0, len(data), size):
                await self._link.write(
                    characteristic,
                    data[start : start + size],
                    response=False,
                    timeout=None,
                )
        except caerulea.BluetoothError as exc:
            raise self._failure(exc) from exc

    async def subscribe(self, characteristic: UUID, on_notify: NotifyCallback) -> None:
        # Pairing: the transfer characteristic is encrypted, so on a first
        # connection this is where the system shows its pairing prompt.
        # The user gets as long to accept it as the session's pairing step.
        try:
            subscription = self._link.subscribe(characteristic, timeout=PAIRING_TIMEOUT)
            await subscription.__aenter__()
        except TimeoutError:
            raise PairingFailed("no answer to the pairing request in time") from None
        except caerulea.BluetoothError as exc:
            raise self._failure(exc) from exc
        task = asyncio.get_running_loop().create_task(
            self._deliver(subscription, on_notify)
        )
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def disconnect(self) -> None:
        if self._link.is_connected:
            self._closing = True
        try:
            await self._link.disconnect()
        except caerulea.BluetoothError as exc:
            log.warning("disconnecting failed: %s", exc)
        self._report_disconnect()

    # --- plumbing ---

    async def _deliver(
        self, subscription: caerulea.Subscription, on_notify: NotifyCallback
    ) -> None:
        """Hand each notification to the callback, until the link closes."""
        async for data in subscription:
            try:
                on_notify(data)
            except Exception:
                log.exception("a notification handler failed")

    async def _watch(self) -> None:
        await self._link.wait_disconnected()
        self._report_disconnect()

    def _failure(self, error: caerulea.BluetoothError) -> BluetoothError:
        if isinstance(error, caerulea.NotConnected):
            # The link is gone: let the listener hear it before the caller sees
            # this failure, as it would from the drop itself.
            self._report_disconnect()
        return _translate(error)

    def _report_disconnect(self) -> None:
        """Call ``on_disconnect`` once: ``None`` for a requested close, else why."""
        if self._reported:
            return
        self._reported = True
        reason = self._link.disconnect_error
        if self._closing:
            error = None
        elif isinstance(reason, caerulea.PairingFailed):
            error = _translate(reason)  # the bond is gone; say so
        else:
            error = Disconnected(str(reason) if reason else "the board disconnected")
        self.on_disconnect(error)
