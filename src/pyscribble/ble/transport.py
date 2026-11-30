"""The Bluetooth transport interface.

A transport scans and connects. A connection reads, writes, and subscribes by
characteristic UUID. Nothing above this module knows which platform it runs on.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol
from uuid import UUID


@dataclass(frozen=True)
class Device:
    id: str
    """Platform identifier: the CBPeripheral identifier on Apple platforms, the
    Bluetooth address on Android."""
    name: str | None
    rssi: int
    services: frozenset[UUID] = frozenset()
    """Service UUIDs in the advertisement. A bonded CircuitPython board advertises none."""


class BluetoothError(Exception):
    """Base class for transport failures."""


class BluetoothOff(BluetoothError):
    """Bluetooth is powered off or unavailable."""


class BluetoothUnauthorized(BluetoothError):
    """The app is not allowed to use Bluetooth."""


class ConnectTimeout(BluetoothError):
    """The board did not accept a connection in time, or could not be found."""


class PairingFailed(BluetoothError):
    """The system pairing step did not complete."""


class BondLost(PairingFailed):
    """This device keeps a bond the board no longer has; the user must forget it."""


class ServiceNotFound(BluetoothError):
    """The board does not offer the file transfer service."""


class Disconnected(BluetoothError):
    """The connection dropped, or was closed, with work in flight."""


NotifyCallback = Callable[[bytes], None]
DisconnectCallback = Callable[[Exception | None], None]
FoundCallback = Callable[[Device], None]
ScanErrorCallback = Callable[[BluetoothError], None]


class Connection(Protocol):
    device: Device
    max_write_length: int
    on_disconnect: DisconnectCallback
    """Called once when the link closes: ``None`` for a requested close, else the error."""

    async def read(self, characteristic: UUID) -> bytes: ...

    async def write(self, characteristic: UUID, data: bytes) -> None:
        """Write without response. Splits at ``max_write_length`` and awaits flow control."""
        ...

    async def subscribe(
        self, characteristic: UUID, on_notify: NotifyCallback
    ) -> None: ...

    async def disconnect(self) -> None: ...


class Transport(Protocol):
    async def wait_ready(self) -> None:
        """Return once Bluetooth is on and authorized; raise BluetoothOff or BluetoothUnauthorized."""
        ...

    def start_scan(
        self, on_found: FoundCallback, on_error: ScanErrorCallback | None = None
    ) -> None:
        """Report every advertising device; the caller decides which are boards.
        If the scan ends on its own, as when Bluetooth is turned off, call
        ``on_error`` with why."""
        ...

    def stop_scan(self) -> None: ...

    async def connect(self, device: Device, timeout: float) -> Connection: ...

    async def reconnect(self, device_id: str, timeout: float) -> Connection:
        """Connect to a remembered board by identifier. If the OS doesn't know the
        board yet, the transport may scan for it, within ``timeout``."""
        ...
