"""An in-memory board for tests.

``FakeBoard`` is the server side of the file transfer protocol over a dictionary
filesystem. ``FakeTransport`` and ``FakeConnection`` implement the transport
interface over it, delivering replies as notifications split at a configurable
size so the client's stream reassembly is exercised. Knobs on the board inject the
failures the app must handle.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from uuid import UUID

from pyscribble.ble.transport import (
    BluetoothError,
    BluetoothOff,
    BluetoothUnauthorized,
    ConnectTimeout,
    Device,
    Disconnected,
    PairingFailed,
)
from pyscribble.protocol.filetransfer import (
    DIRECTORY_FLAG,
    PROTOCOL_VERSION,
    REQUEST_PACKETS,
    SERVICE_UUID,
    TRANSFER_CHARACTERISTIC,
    VERSION_CHARACTERISTIC,
    DeleteRequest,
    DeleteResponse,
    ListdirEntry,
    ListdirRequest,
    ReadContinuation,
    ReadRequest,
    ReadResponse,
    Status,
    StreamParser,
    WriteData,
    WriteRequest,
    WriteResponse,
)
from pyscribble.protocol.serial import TX_CHARACTERISTIC as CONSOLE_TX

FAKE_RSSI = -50


def _normalize(path: str) -> str:
    return path if path == "/" else path.rstrip("/")


def _parent(path: str) -> str:
    head = path.rsplit("/", 1)[0]
    return head or "/"


class FakeBoard:
    def __init__(
        self,
        files: dict[str, bytes] | None = None,
        *,
        directories=(),
        name: str | None = "CIRCUITPY",
        device_id: str = "fake-board-0001",
        version: int = PROTOCOL_VERSION,
        notification_size: int = 20,
        free_space: int = 64,
        max_read_chunk: int | None = None,
        read_only: bool = False,
        refuse_pairing: bool = False,
        bluetooth_state: str = "on",
        advertises: bool = True,
        advertises_service: bool = True,  # False models a bonded board: name only
        silent: bool = False,
        drop_after_requests: int | None = None,
        serial: bool = True,  # False models a board without the CircuitPython service
        reload_banner: bytes | None = None,  # sent after every completed write
    ):
        self.files: dict[str, bytes] = dict(files or {})
        self.directories: set[str] = {"/"} | {_normalize(d) for d in directories}
        for path in self.files:
            self.directories.add(_parent(path))
        self.device = Device(id=device_id, name=name, rssi=FAKE_RSSI)
        self.version = version
        self.notification_size = notification_size
        self.free_space = free_space
        self.max_read_chunk = max_read_chunk
        self.read_only = read_only
        self.refuse_pairing = refuse_pairing
        self.bluetooth_state = bluetooth_state
        self.advertises = advertises
        self.advertises_service = advertises_service
        self.silent = silent
        self.drop_after_requests = drop_after_requests
        self.serial = serial
        self.reload_banner = reload_banner
        self.reload_pending = False
        self.console_subscribed_at: int | None = None
        self.requests: list = []
        self.connections: list[FakeConnection] = []
        self._writing: tuple[str, int, int] | None = None  # path, total size, mtime
        self._reading: str | None = None

    # --- the server side of the protocol ---

    def handle(self, request) -> list:
        self.requests.append(request)
        match request:
            case ListdirRequest(path=path):
                return self._listdir(_normalize(path))
            case ReadRequest(path=path, offset=offset, chunk_size=chunk_size):
                self._reading = path
                return self._read(path, offset, chunk_size)
            case ReadContinuation(offset=offset, chunk_size=chunk_size):
                if self._reading is None:
                    return [ReadResponse(Status.ERROR, 0, 0, b"")]
                return self._read(self._reading, offset, chunk_size)
            case WriteRequest(
                path=path, offset=offset, mtime_ns=mtime, total_size=total
            ):
                return self._write_start(path, offset, mtime, total)
            case WriteData(offset=offset, data=data):
                return self._write_data(offset, data)
            case DeleteRequest(path=path):
                return self._delete(path)
        raise TypeError(f"the fake board cannot handle {request!r}")

    def _listdir(self, path: str) -> list:
        if path not in self.directories:
            return [ListdirEntry(Status.ERROR, 0, 0, 0, 0, 0, "")]
        prefix = "/" if path == "/" else path + "/"
        children: dict[str, tuple[int, int]] = {}  # name -> (flags, size)
        for file_path, data in self.files.items():
            if file_path.startswith(prefix) and "/" not in file_path[len(prefix) :]:
                children[file_path[len(prefix) :]] = (0, len(data))
        for directory in self.directories:
            if directory == path:
                continue
            if directory.startswith(prefix) and "/" not in directory[len(prefix) :]:
                children[directory[len(prefix) :]] = (DIRECTORY_FLAG, 0)
        names = sorted(children)
        total = len(names)
        replies = [
            ListdirEntry(
                Status.OK, number, total, children[name][0], 0, children[name][1], name
            )
            for number, name in enumerate(names)
        ]
        replies.append(ListdirEntry(Status.OK, total, total, 0, 0, 0, ""))
        return replies

    def _read(self, path: str, offset: int, chunk_size: int) -> list:
        if path not in self.files:
            return [ReadResponse(Status.ERROR, 0, 0, b"")]
        data = self.files[path]
        size = (
            chunk_size
            if self.max_read_chunk is None
            else min(chunk_size, self.max_read_chunk)
        )
        return [
            ReadResponse(Status.OK, offset, len(data), data[offset : offset + size])
        ]

    def _write_start(self, path: str, offset: int, mtime: int, total: int) -> list:
        if self.read_only:
            return [WriteResponse(Status.READ_ONLY, offset, mtime, 0)]
        if _parent(path) not in self.directories:
            return [WriteResponse(Status.ERROR, offset, mtime, 0)]
        existing = self.files.get(path, b"")
        self.files[path] = existing[:total].ljust(total, b"\0")
        self._writing = (path, total, mtime)
        if total == 0:
            self.reload_pending = True  # a zero-byte write completes in this reply
        return [
            WriteResponse(
                Status.OK, offset, mtime, min(self.free_space, total - offset)
            )
        ]

    def _write_data(self, offset: int, data: bytes) -> list:
        if self._writing is None:
            return [WriteResponse(Status.ERROR, offset, 0, 0)]
        path, total, mtime = self._writing
        if offset + len(data) > total:
            return [WriteResponse(Status.ERROR, offset, mtime, 0)]
        current = bytearray(self.files[path])
        current[offset : offset + len(data)] = data
        self.files[path] = bytes(current)
        next_offset = offset + len(data)
        if next_offset >= total:
            self._writing = None
            self.reload_pending = True  # a completed write makes the board auto-reload
        return [
            WriteResponse(
                Status.OK, next_offset, mtime, min(self.free_space, total - next_offset)
            )
        ]

    def _delete(self, path: str) -> list:
        if self.read_only:
            return [DeleteResponse(Status.READ_ONLY)]
        if path in self.files:
            del self.files[path]
            return [DeleteResponse(Status.OK)]
        if path in self.directories and path != "/":
            self.directories.discard(path)
            for file_path in [p for p in self.files if p.startswith(path + "/")]:
                del self.files[file_path]
            return [DeleteResponse(Status.OK)]
        return [DeleteResponse(Status.ERROR)]

    # --- failure injection ---

    def drop(self) -> None:
        """Drop every live connection, as if the board reset or walked out of range."""
        for connection in list(self.connections):
            connection._close(expected=False)

    # --- the serial console ---

    @property
    def console_subscribed(self) -> bool:
        return any(connection._console is not None for connection in self.connections)

    def console(self, data: bytes) -> None:
        """Send bytes from the board's serial console to every subscribed link."""
        for connection in list(self.connections):
            connection._deliver_console(data)


class FakeTransport:
    def __init__(self, board: FakeBoard):
        self.board = board
        self.scanning = False
        self.scan_count = 0
        self.connect_count = 0
        #: The latest scan's error callback, for tests to end the scan with.
        self.on_scan_error: Callable[[BluetoothError], None] | None = None

    async def wait_ready(self) -> None:
        self._check_power()

    def start_scan(
        self,
        on_found: Callable[[Device], None],
        on_error: Callable[[BluetoothError], None] | None = None,
    ) -> None:
        self.scanning = True
        self.scan_count += 1
        self.on_scan_error = on_error
        if self.board.bluetooth_state != "on":
            if on_error is not None:  # the real transport can't scan either
                asyncio.get_running_loop().call_soon(on_error, BluetoothOff())
            return
        if self.board.advertises:
            services = (
                frozenset({SERVICE_UUID})
                if self.board.advertises_service
                else frozenset()
            )
            advertised = Device(
                id=self.board.device.id,
                name=self.board.device.name,
                rssi=self.board.device.rssi,
                services=services,
            )
            asyncio.get_running_loop().call_soon(on_found, advertised)

    def stop_scan(self) -> None:
        self.scanning = False

    async def connect(self, device: Device, timeout: float) -> FakeConnection:
        return await self.reconnect(device.id, timeout)

    async def reconnect(self, device_id: str, timeout: float) -> FakeConnection:
        self._check_power()
        self.connect_count += 1
        if device_id != self.board.device.id:
            raise ConnectTimeout(device_id)
        connection = FakeConnection(self.board)
        self.board.connections.append(connection)
        return connection

    def _check_power(self) -> None:
        if self.board.bluetooth_state == "off":
            raise BluetoothOff()
        if self.board.bluetooth_state == "unauthorized":
            raise BluetoothUnauthorized()


class FakeConnection:
    def __init__(self, board: FakeBoard):
        self.board = board
        self.device = board.device
        self.max_write_length = 512
        self.on_disconnect: Callable[[Exception | None], None] = lambda exc: None
        self.closed = False
        self._parser = StreamParser(REQUEST_PACKETS)
        self._notify: Callable[[bytes], None] | None = None
        self._console: Callable[[bytes], None] | None = None
        self._served = 0

    async def read(self, characteristic: UUID) -> bytes:
        self._check_open()
        if characteristic != VERSION_CHARACTERISTIC:
            raise KeyError(characteristic)
        if self.board.refuse_pairing:
            raise PairingFailed()
        return self.board.version.to_bytes(4, "little")

    async def write(self, characteristic: UUID, data: bytes) -> None:
        self._check_open()
        if characteristic != TRANSFER_CHARACTERISTIC:
            raise KeyError(characteristic)
        for request in self._parser.feed(data):
            self._serve(request)

    async def subscribe(
        self, characteristic: UUID, on_notify: Callable[[bytes], None]
    ) -> None:
        self._check_open()
        if characteristic == CONSOLE_TX:
            if not self.board.serial:
                raise KeyError(characteristic)  # no CircuitPython service here
            if self.board.refuse_pairing:
                raise PairingFailed()
            self._console = on_notify
            self.board.console_subscribed_at = len(self.board.requests)
            return
        if characteristic != TRANSFER_CHARACTERISTIC:
            raise KeyError(characteristic)
        if self.board.refuse_pairing:
            raise PairingFailed()
        self._notify = on_notify

    async def disconnect(self) -> None:
        self._close(expected=True)

    # --- internals ---

    def _serve(self, request) -> None:
        replies = self.board.handle(request)
        # Consume the flag on every path: a reload while the link drops or the
        # board is silent must not surface as a banner on a later request.
        reloading, self.board.reload_pending = self.board.reload_pending, False
        self._served += 1
        if (
            self.board.drop_after_requests is not None
            and self._served >= self.board.drop_after_requests
        ):
            self._close(expected=False)
            return
        if self.board.silent:
            return
        stream = b"".join(reply.pack() for reply in replies)
        loop = asyncio.get_running_loop()
        size = self.board.notification_size
        for start in range(0, len(stream), size):
            loop.call_soon(self._deliver, stream[start : start + size])
        if reloading and self.board.reload_banner is not None:
            self._deliver_console(self.board.reload_banner)

    def _deliver(self, piece: bytes) -> None:
        if not self.closed and self._notify is not None:
            self._notify(piece)

    def _deliver_console(self, data: bytes) -> None:
        loop = asyncio.get_running_loop()
        size = self.board.notification_size
        for start in range(0, len(data), size):
            loop.call_soon(self._deliver_console_piece, data[start : start + size])

    def _deliver_console_piece(self, piece: bytes) -> None:
        if not self.closed and self._console is not None:
            self._console(piece)

    def _check_open(self) -> None:
        if self.closed:
            raise Disconnected("the fake board is not connected")

    def _close(self, *, expected: bool) -> None:
        if self.closed:
            return
        self.closed = True
        if self in self.board.connections:
            self.board.connections.remove(self)
        error = (
            None if expected else Disconnected("the fake board dropped the connection")
        )
        asyncio.get_running_loop().call_soon(self.on_disconnect, error)
