"""Async client for the file transfer protocol, driven over a Connection.

The client speaks bytes only. Text decoding belongs to the document layer. One
command runs at a time; replies arrive as notifications, are reassembled by the
stream parser, and are consumed from a queue by the command that is waiting.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass

from pyscribble.ble.transport import Connection, Disconnected
from pyscribble.constants import PACKET_TIMEOUT, READ_CHUNK_SIZE
from pyscribble.protocol.filetransfer import (
    PROTOCOL_VERSION,
    RESPONSE_PACKETS,
    TRANSFER_CHARACTERISTIC,
    VERSION_CHARACTERISTIC,
    DeleteRequest,
    DeleteResponse,
    ListdirEntry,
    ListdirRequest,
    ProtocolError,
    ReadContinuation,
    ReadRequest,
    ReadResponse,
    Status,
    StreamParser,
    WriteData,
    WriteRequest,
    WriteResponse,
)

__all__ = [
    "Entry",
    "FileNotFound",
    "FileTransferClient",
    "FileTransferError",
    "ProtocolError",
    "ReadOnlyFilesystem",
    "TransferTimeout",
    "UnsupportedVersion",
]

log = logging.getLogger(__name__)


class FileTransferError(Exception):
    """Base class for errors the board reports or the client detects."""


class FileNotFound(FileTransferError):
    """The path does not exist on the board."""


class ReadOnlyFilesystem(FileTransferError):
    """The board's filesystem is read-only to the workflow right now."""


class TransferTimeout(FileTransferError):
    """The board did not reply within PACKET_TIMEOUT."""


class UnsupportedVersion(FileTransferError):
    """The board speaks a protocol version older than 4."""


@dataclass(frozen=True)
class Entry:
    name: str
    is_dir: bool
    size: int
    mtime_ns: int


_DISCONNECTED = object()


class FileTransferClient:
    def __init__(
        self,
        connection: Connection,
        *,
        packet_timeout: float = PACKET_TIMEOUT,
        read_chunk_size: int = READ_CHUNK_SIZE,
    ):
        self._connection = connection
        self._packet_timeout = packet_timeout
        self._read_chunk_size = read_chunk_size
        self._parser = StreamParser(RESPONSE_PACKETS)
        self._queue: asyncio.Queue = asyncio.Queue()
        self._lock = asyncio.Lock()
        self.version: int | None = None
        self._chained_on_disconnect = connection.on_disconnect
        connection.on_disconnect = self._on_disconnect

    async def start(self) -> None:
        """Check the protocol version and subscribe to replies.

        On a first connection this is where the system pairing prompt appears, so the
        caller gives this call PAIRING_TIMEOUT rather than PACKET_TIMEOUT.
        """
        raw = await self._connection.read(VERSION_CHARACTERISTIC)
        self.version = int.from_bytes(raw[:4], "little")
        log.info("board speaks file transfer protocol version %d", self.version)
        if self.version < PROTOCOL_VERSION:
            raise UnsupportedVersion(self.version)
        await self._connection.subscribe(TRANSFER_CHARACTERISTIC, self._on_notify)

    async def listdir(self, path: str) -> list[Entry]:
        async with self._lock:
            self._drain()
            await self._send(ListdirRequest(path))
            entries: list[Entry] = []
            while True:
                packet = await self._expect(ListdirEntry)
                if packet.status != Status.OK:
                    raise FileNotFound(path)
                if packet.is_final:
                    return entries
                entries.append(
                    Entry(packet.name, packet.is_dir, packet.size, packet.mtime_ns)
                )

    async def read_file(self, path: str) -> bytes:
        async with self._lock:
            self._drain()
            await self._send(
                ReadRequest(path, offset=0, chunk_size=self._read_chunk_size)
            )
            packet = await self._expect(ReadResponse)
            if packet.status != Status.OK:
                raise FileNotFound(path)
            data = bytearray(packet.data)
            total = packet.total_length
            while len(data) < total:
                await self._send(
                    ReadContinuation(offset=len(data), chunk_size=self._read_chunk_size)
                )
                packet = await self._expect(ReadResponse)
                if packet.status != Status.OK:
                    raise FileTransferError(
                        f"reading {path} failed with status {packet.status:#x}"
                    )
                if packet.offset != len(data) or not packet.data:
                    raise ProtocolError(f"reading {path} stalled at offset {len(data)}")
                data += packet.data
            return bytes(data)

    async def write_file(self, path: str, data: bytes, mtime_ns: int) -> None:
        async with self._lock:
            self._drain()
            await self._send(
                WriteRequest(path, offset=0, mtime_ns=mtime_ns, total_size=len(data))
            )
            offset = 0
            while True:
                packet = await self._expect(WriteResponse)
                if packet.status == Status.READ_ONLY:
                    raise ReadOnlyFilesystem(path)
                if packet.status != Status.OK:
                    raise FileTransferError(
                        f"writing {path} failed with status {packet.status:#x}"
                    )
                if packet.offset != offset:
                    raise ProtocolError(
                        f"board is at offset {packet.offset}, client at {offset}"
                    )
                if offset >= len(data):
                    return
                if packet.free_space == 0:
                    raise ProtocolError(
                        "board offered no space before the file was complete"
                    )
                chunk = data[offset : offset + packet.free_space]
                await self._send(WriteData(offset=offset, data=chunk))
                offset += len(chunk)

    async def delete_file(self, path: str) -> None:
        """Used by the hardware tests to remove their scratch file. The app never calls it."""
        async with self._lock:
            self._drain()
            await self._send(DeleteRequest(path))
            packet = await self._expect(DeleteResponse)
            if packet.status == Status.READ_ONLY:
                raise ReadOnlyFilesystem(path)
            if packet.status != Status.OK:
                raise FileNotFound(path)

    # --- plumbing ---

    async def _send(self, packet) -> None:
        log.debug("-> %s", type(packet).__name__)
        await self._connection.write(TRANSFER_CHARACTERISTIC, packet.pack())

    def _on_notify(self, data: bytes) -> None:
        log.debug("<- %d bytes", len(data))
        try:
            for packet in self._parser.feed(data):
                self._queue.put_nowait(packet)
        except ProtocolError as exc:
            self._queue.put_nowait(exc)

    def _on_disconnect(self, error: Exception | None) -> None:
        self._queue.put_nowait(_DISCONNECTED)
        self._chained_on_disconnect(error)

    def _drain(self) -> None:
        """Discard replies left over from a command that timed out."""
        while not self._queue.empty():
            item = self._queue.get_nowait()
            if item is _DISCONNECTED:
                self._queue.put_nowait(item)
                return

    async def _expect(self, packet_type):
        try:
            item = await asyncio.wait_for(self._queue.get(), self._packet_timeout)
        except TimeoutError:
            raise TransferTimeout(
                f"no {packet_type.__name__} within {self._packet_timeout} s"
            ) from None
        if item is _DISCONNECTED:
            self._queue.put_nowait(item)  # every later command fails fast too
            raise Disconnected("the connection dropped during a transfer")
        if isinstance(item, Exception):
            raise item
        if not isinstance(item, packet_type):
            raise ProtocolError(
                f"expected {packet_type.__name__}, got {type(item).__name__}"
            )
        return item
