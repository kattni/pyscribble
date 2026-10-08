"""Async client for the file transfer protocol, driven over a Connection.

The client speaks bytes only. Text decoding belongs to the document layer. One
command runs at a time; replies arrive as notifications, are reassembled by the
stream parser, and are consumed from a queue by the command that is waiting.

Set ``connection.on_disconnect`` before constructing the client: the client
chains the handler it finds there, so a drop reaches both the client, which
fails the waiting command, and the earlier handler.

A timeout or a garbled reply leaves the byte stream in an unknown state. The
protocol has no request ids, so a late reply would be taken for the next
command's answer. After either, the client refuses every later command with
``ClientUnusable``; the session closes the link and reconnects.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Coroutine
from dataclasses import dataclass
from typing import Any

from pyscribble.ble.transport import Connection, Disconnected
from pyscribble.constants import PACKET_TIMEOUT, READ_CHUNK_SIZE
from pyscribble.protocol.filetransfer import (
    PROTOCOL_VERSION,
    RESPONSE_PACKETS,
    TRANSFER_CHARACTERISTIC,
    VERSION_CHARACTERISTIC,
    DeleteRequest,
    DeleteResponse,
    FileTransferError,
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
    "ClientUnusable",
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


class FileNotFound(FileTransferError):
    """The path does not exist on the board."""


class ReadOnlyFilesystem(FileTransferError):
    """The board's filesystem is read-only to the workflow right now."""


class TransferTimeout(FileTransferError):
    """The board did not reply within PACKET_TIMEOUT."""


class UnsupportedVersion(FileTransferError):
    """The board speaks a protocol version older than 4."""


class ClientUnusable(FileTransferError):
    """A timeout or a garbled reply left the stream in an unknown state; reconnect."""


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
        self._queue: asyncio.Queue[Any] = asyncio.Queue()
        self._lock = asyncio.Lock()
        self._broken: Exception | None = None
        self.version: int | None = None
        self._chained_on_disconnect = connection.on_disconnect
        connection.on_disconnect = self._on_disconnect

    @property
    def broken(self) -> bool:
        """True once a timeout or a garbled reply has made this stream untrustworthy."""
        return self._broken is not None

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

    # --- commands ---

    async def listdir(self, path: str) -> list[Entry]:
        async with self._lock:
            return await self._run(self._listdir(path))

    async def read_file(self, path: str) -> bytes:
        async with self._lock:
            return await self._run(self._read_file(path))

    async def write_file(self, path: str, data: bytes, mtime_ns: int) -> None:
        async with self._lock:
            await self._run(self._write_file(path, data, mtime_ns))

    async def delete_file(self, path: str) -> None:
        """Used by the hardware tests to remove their scratch file. The app never calls it."""
        async with self._lock:
            await self._run(self._delete_file(path))

    async def _listdir(self, path: str) -> list[Entry]:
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

    async def _read_file(self, path: str) -> bytes:
        await self._send(ReadRequest(path, offset=0, chunk_size=self._read_chunk_size))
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

    async def _write_file(self, path: str, data: bytes, mtime_ns: int) -> None:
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

    async def _delete_file(self, path: str) -> None:
        await self._send(DeleteRequest(path))
        packet = await self._expect(DeleteResponse)
        if packet.status == Status.READ_ONLY:
            raise ReadOnlyFilesystem(path)
        if packet.status != Status.OK:
            raise FileNotFound(path)

    # --- plumbing ---

    async def _run(self, command: Coroutine[Any, Any, Any]) -> Any:
        """Run one command on a stream we still trust, and latch if it proves otherwise."""
        if self._broken is not None:
            command.close()
            raise ClientUnusable(
                "the connection needs to be re-established"
            ) from self._broken
        self._drain()
        try:
            return await command
        except (TransferTimeout, ProtocolError) as error:
            self._break(error)
            raise

    def _break(self, error: Exception) -> None:
        if self._broken is None:
            log.warning("stream no longer trusted: %s", error)
            self._broken = error

    async def _send(self, packet) -> None:
        log.debug("-> %s", type(packet).__name__)
        await self._connection.write(TRANSFER_CHARACTERISTIC, packet.pack())

    def _on_notify(self, data: bytes) -> None:
        log.debug("<- %d bytes", len(data))
        try:
            for packet in self._parser.feed(data):
                self._queue.put_nowait(packet)
        except Exception as exc:  # a callback into the transport must never raise
            if isinstance(exc, ProtocolError):
                error = exc
            else:
                error = ProtocolError(f"undecodable reply: {exc}")
                error.__cause__ = exc
            self._break(error)
            self._queue.put_nowait(error)

    def _on_disconnect(self, error: Exception | None) -> None:
        self._queue.put_nowait(_DISCONNECTED)
        self._chained_on_disconnect(error)

    def _drain(self) -> None:
        """Discard replies left over from an earlier command."""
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
