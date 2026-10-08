"""Sans-I/O codec for the CircuitPython BLE file transfer protocol, version 4.

Spec: https://github.com/adafruit/Adafruit_CircuitPython_BLE_File_Transfer

Every packet is a frozen dataclass with ``pack()`` and ``unpack()``. Nothing here
performs I/O, so the same classes serve the client and the fake board in tests.
All integers are little-endian. Paths are UTF-8, absolute, and unterminated; their
byte length travels in the header.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from enum import IntEnum
from typing import ClassVar
from uuid import UUID

PROTOCOL_VERSION = 4

SERVICE_UUID = UUID("0000febb-0000-1000-8000-00805f9b34fb")
VERSION_CHARACTERISTIC = UUID("adaf0100-4669-6c65-5472-616e73666572")
TRANSFER_CHARACTERISTIC = UUID("adaf0200-4669-6c65-5472-616e73666572")

DIRECTORY_FLAG = 0x01


class Command(IntEnum):
    READ = 0x10
    READ_DATA = 0x11
    READ_CONTINUE = 0x12
    WRITE = 0x20
    WRITE_PACING = 0x21
    WRITE_DATA = 0x22
    DELETE = 0x30
    DELETE_STATUS = 0x31
    LISTDIR = 0x50
    LISTDIR_ENTRY = 0x51


class Status(IntEnum):
    OK = 0x01
    ERROR = 0x02
    READ_ONLY = 0x05


class FileTransferError(Exception):
    """Base class for errors the board reports or the client detects."""


class ProtocolError(FileTransferError):
    """The byte stream does not follow the protocol."""


def _encode_path(path: str) -> bytes:
    if not path.startswith("/"):
        raise ValueError(f"paths must be absolute: {path!r}")
    return path.encode("utf-8")


def _slice(raw: bytes, start: int, length: int) -> bytes:
    tail = raw[start : start + length]
    if len(tail) != length:
        raise ProtocolError(f"packet is {length - len(tail)} bytes short")
    return tail


def _decode_path(raw: bytes, start: int, length: int) -> str:
    try:
        return _slice(raw, start, length).decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ProtocolError(f"path is not UTF-8: {exc}") from exc


@dataclass(frozen=True)
class ReadRequest:
    path: str
    offset: int
    chunk_size: int

    COMMAND: ClassVar[int] = Command.READ
    HEADER: ClassVar[struct.Struct] = struct.Struct("<BBHII")

    @classmethod
    def tail_length(cls, header: bytes) -> int:
        return cls.HEADER.unpack(header)[2]

    def pack(self) -> bytes:
        path = _encode_path(self.path)
        return (
            self.HEADER.pack(self.COMMAND, 0, len(path), self.offset, self.chunk_size)
            + path
        )

    @classmethod
    def unpack(cls, raw: bytes) -> ReadRequest:
        _, _, path_length, offset, chunk_size = cls.HEADER.unpack_from(raw)
        path = _decode_path(raw, cls.HEADER.size, path_length)
        return cls(path, offset, chunk_size)


@dataclass(frozen=True)
class ReadResponse:
    status: int
    offset: int
    total_length: int
    data: bytes

    COMMAND: ClassVar[int] = Command.READ_DATA
    HEADER: ClassVar[struct.Struct] = struct.Struct("<BBHIII")

    @classmethod
    def tail_length(cls, header: bytes) -> int:
        return cls.HEADER.unpack(header)[5]

    def pack(self) -> bytes:
        return (
            self.HEADER.pack(
                self.COMMAND,
                self.status,
                0,
                self.offset,
                self.total_length,
                len(self.data),
            )
            + self.data
        )

    @classmethod
    def unpack(cls, raw: bytes) -> ReadResponse:
        _, status, _, offset, total_length, chunk_length = cls.HEADER.unpack_from(raw)
        return cls(
            status, offset, total_length, _slice(raw, cls.HEADER.size, chunk_length)
        )


@dataclass(frozen=True)
class ReadContinuation:
    offset: int
    chunk_size: int

    COMMAND: ClassVar[int] = Command.READ_CONTINUE
    HEADER: ClassVar[struct.Struct] = struct.Struct("<BBHII")

    @classmethod
    def tail_length(cls, header: bytes) -> int:
        return 0

    def pack(self) -> bytes:
        return self.HEADER.pack(
            self.COMMAND, Status.OK, 0, self.offset, self.chunk_size
        )

    @classmethod
    def unpack(cls, raw: bytes) -> ReadContinuation:
        _, _, _, offset, chunk_size = cls.HEADER.unpack_from(raw)
        return cls(offset, chunk_size)


@dataclass(frozen=True)
class WriteRequest:
    path: str
    offset: int
    mtime_ns: int
    total_size: int

    COMMAND: ClassVar[int] = Command.WRITE
    HEADER: ClassVar[struct.Struct] = struct.Struct("<BBHIQI")

    @classmethod
    def tail_length(cls, header: bytes) -> int:
        return cls.HEADER.unpack(header)[2]

    def pack(self) -> bytes:
        path = _encode_path(self.path)
        return (
            self.HEADER.pack(
                self.COMMAND, 0, len(path), self.offset, self.mtime_ns, self.total_size
            )
            + path
        )

    @classmethod
    def unpack(cls, raw: bytes) -> WriteRequest:
        _, _, path_length, offset, mtime_ns, total_size = cls.HEADER.unpack_from(raw)
        path = _decode_path(raw, cls.HEADER.size, path_length)
        return cls(path, offset, mtime_ns, total_size)


@dataclass(frozen=True)
class WriteResponse:
    status: int
    offset: int
    truncated_time_ns: int
    free_space: int

    COMMAND: ClassVar[int] = Command.WRITE_PACING
    HEADER: ClassVar[struct.Struct] = struct.Struct("<BBHIQI")

    @classmethod
    def tail_length(cls, header: bytes) -> int:
        return 0

    def pack(self) -> bytes:
        return self.HEADER.pack(
            self.COMMAND,
            self.status,
            0,
            self.offset,
            self.truncated_time_ns,
            self.free_space,
        )

    @classmethod
    def unpack(cls, raw: bytes) -> WriteResponse:
        _, status, _, offset, truncated_time_ns, free_space = cls.HEADER.unpack_from(
            raw
        )
        return cls(status, offset, truncated_time_ns, free_space)


@dataclass(frozen=True)
class WriteData:
    offset: int
    data: bytes

    COMMAND: ClassVar[int] = Command.WRITE_DATA
    HEADER: ClassVar[struct.Struct] = struct.Struct("<BBHII")

    @classmethod
    def tail_length(cls, header: bytes) -> int:
        return cls.HEADER.unpack(header)[4]

    def pack(self) -> bytes:
        return (
            self.HEADER.pack(self.COMMAND, Status.OK, 0, self.offset, len(self.data))
            + self.data
        )

    @classmethod
    def unpack(cls, raw: bytes) -> WriteData:
        _, _, _, offset, size = cls.HEADER.unpack_from(raw)
        return cls(offset, _slice(raw, cls.HEADER.size, size))


@dataclass(frozen=True)
class DeleteRequest:
    path: str

    COMMAND: ClassVar[int] = Command.DELETE
    HEADER: ClassVar[struct.Struct] = struct.Struct("<BBH")

    @classmethod
    def tail_length(cls, header: bytes) -> int:
        return cls.HEADER.unpack(header)[2]

    def pack(self) -> bytes:
        path = _encode_path(self.path)
        return self.HEADER.pack(self.COMMAND, 0, len(path)) + path

    @classmethod
    def unpack(cls, raw: bytes) -> DeleteRequest:
        _, _, path_length = cls.HEADER.unpack_from(raw)
        return cls(_decode_path(raw, cls.HEADER.size, path_length))


@dataclass(frozen=True)
class DeleteResponse:
    status: int

    COMMAND: ClassVar[int] = Command.DELETE_STATUS
    HEADER: ClassVar[struct.Struct] = struct.Struct("<BB")

    @classmethod
    def tail_length(cls, header: bytes) -> int:
        return 0

    def pack(self) -> bytes:
        return self.HEADER.pack(self.COMMAND, self.status)

    @classmethod
    def unpack(cls, raw: bytes) -> DeleteResponse:
        _, status = cls.HEADER.unpack_from(raw)
        return cls(status)


@dataclass(frozen=True)
class ListdirRequest:
    path: str

    COMMAND: ClassVar[int] = Command.LISTDIR
    HEADER: ClassVar[struct.Struct] = struct.Struct("<BBH")

    @classmethod
    def tail_length(cls, header: bytes) -> int:
        return cls.HEADER.unpack(header)[2]

    def pack(self) -> bytes:
        path = _encode_path(self.path)
        return self.HEADER.pack(self.COMMAND, 0, len(path)) + path

    @classmethod
    def unpack(cls, raw: bytes) -> ListdirRequest:
        _, _, path_length = cls.HEADER.unpack_from(raw)
        return cls(_decode_path(raw, cls.HEADER.size, path_length))


@dataclass(frozen=True)
class ListdirEntry:
    status: int
    entry_number: int
    total_entries: int
    flags: int
    mtime_ns: int
    size: int
    name: str

    COMMAND: ClassVar[int] = Command.LISTDIR_ENTRY
    HEADER: ClassVar[struct.Struct] = struct.Struct("<BBHIIIQI")

    @property
    def is_dir(self) -> bool:
        return bool(self.flags & DIRECTORY_FLAG)

    @property
    def is_final(self) -> bool:
        return self.entry_number >= self.total_entries

    @classmethod
    def tail_length(cls, header: bytes) -> int:
        return cls.HEADER.unpack(header)[2]

    def pack(self) -> bytes:
        name = self.name.encode("utf-8")
        return (
            self.HEADER.pack(
                self.COMMAND,
                self.status,
                len(name),
                self.entry_number,
                self.total_entries,
                self.flags,
                self.mtime_ns,
                self.size,
            )
            + name
        )

    @classmethod
    def unpack(cls, raw: bytes) -> ListdirEntry:
        (
            _,
            status,
            name_length,
            entry_number,
            total_entries,
            flags,
            mtime_ns,
            size,
        ) = cls.HEADER.unpack_from(raw)
        name = _decode_path(raw, cls.HEADER.size, name_length)
        return cls(status, entry_number, total_entries, flags, mtime_ns, size, name)


REQUEST_PACKETS = (
    ReadRequest,
    ReadContinuation,
    WriteRequest,
    WriteData,
    DeleteRequest,
    ListdirRequest,
)
"""Packets a client sends. The fake board parses these."""

RESPONSE_PACKETS = (ReadResponse, WriteResponse, DeleteResponse, ListdirEntry)
"""Packets a board sends. The client parses these."""


class StreamParser:
    """Turns a byte stream, delivered in arbitrary pieces, into packets.

    The board sends each reply as a run of MTU-sized notifications, so packet
    boundaries never line up with notification boundaries. Each packet declares its
    own length: a fixed header, then a tail whose length one header field gives.
    """

    def __init__(self, packet_types):
        self._by_command = {
            packet_type.COMMAND: packet_type for packet_type in packet_types
        }
        self._buffer = bytearray()

    def feed(self, data: bytes) -> list:
        self._buffer += data
        packets = []
        while (packet := self._next_packet()) is not None:
            packets.append(packet)
        return packets

    def _next_packet(self):
        if not self._buffer:
            return None
        command = self._buffer[0]
        packet_type = self._by_command.get(command)
        if packet_type is None:
            raise ProtocolError(f"unknown command byte 0x{command:02x}")
        header_size = packet_type.HEADER.size
        if len(self._buffer) < header_size:
            return None
        header = bytes(self._buffer[:header_size])
        total = header_size + packet_type.tail_length(header)
        if len(self._buffer) < total:
            return None
        raw = bytes(self._buffer[:total])
        del self._buffer[:total]
        return packet_type.unpack(raw)
