import struct

import pytest

from pyscribble.protocol.filetransfer import (
    DIRECTORY_FLAG,
    PROTOCOL_VERSION,
    REQUEST_PACKETS,
    RESPONSE_PACKETS,
    SERVICE_UUID,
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


def u16(n):
    return n.to_bytes(2, "little")


def u32(n):
    return n.to_bytes(4, "little")


def u64(n):
    return n.to_bytes(8, "little")


def test_identifiers_match_the_spec():
    assert PROTOCOL_VERSION == 4
    assert str(SERVICE_UUID) == "0000febb-0000-1000-8000-00805f9b34fb"
    assert str(VERSION_CHARACTERISTIC) == "adaf0100-4669-6c65-5472-616e73666572"
    assert str(TRANSFER_CHARACTERISTIC) == "adaf0200-4669-6c65-5472-616e73666572"
    assert DIRECTORY_FLAG == 1
    assert Status.OK == 1 and Status.ERROR == 2 and Status.READ_ONLY == 5


# --- request layouts, byte-exact -------------------------------------------------


def test_listdir_request_bytes():
    assert ListdirRequest("/").pack() == b"\x50\x00" + u16(1) + b"/"


def test_read_request_bytes():
    packet = ReadRequest("/code.py", offset=0, chunk_size=512)
    assert packet.pack() == b"\x10\x00" + u16(8) + u32(0) + u32(512) + b"/code.py"


def test_read_continuation_bytes():
    packet = ReadContinuation(offset=512, chunk_size=512)
    assert packet.pack() == b"\x12\x01\x00\x00" + u32(512) + u32(512)


def test_write_request_bytes():
    packet = WriteRequest("/code.py", offset=0, mtime_ns=2, total_size=11)
    assert (
        packet.pack() == b"\x20\x00" + u16(8) + u32(0) + u64(2) + u32(11) + b"/code.py"
    )


def test_write_data_bytes():
    packet = WriteData(offset=0, data=b"print(1)\n")
    assert packet.pack() == b"\x22\x01\x00\x00" + u32(0) + u32(9) + b"print(1)\n"


def test_delete_request_bytes():
    packet = DeleteRequest("/pyscribble_test.py")
    assert packet.pack() == b"\x30\x00" + u16(19) + b"/pyscribble_test.py"


def test_paths_must_be_absolute():
    with pytest.raises(ValueError):
        ListdirRequest("code.py").pack()


def test_non_ascii_path_length_counts_bytes():
    packet = ListdirRequest("/é")
    assert packet.pack() == b"\x50\x00" + u16(3) + "/é".encode()


# --- response layouts, byte-exact ------------------------------------------------


def test_read_response_unpack():
    raw = b"\x11\x01\x00\x00" + u32(0) + u32(5) + u32(5) + b"hello"
    packet = ReadResponse.unpack(raw)
    assert packet == ReadResponse(status=1, offset=0, total_length=5, data=b"hello")
    assert packet.pack() == raw


def test_write_response_unpack():
    raw = b"\x21\x01\x00\x00" + u32(0) + u64(2) + u32(64)
    packet = WriteResponse.unpack(raw)
    assert packet == WriteResponse(
        status=1, offset=0, truncated_time_ns=2, free_space=64
    )
    assert packet.pack() == raw


def test_listdir_entry_unpack():
    raw = (
        b"\x51\x01"
        + u16(7)
        + u32(0)
        + u32(2)
        + u32(DIRECTORY_FLAG)
        + u64(1_700_000_000_000_000_000)
        + u32(42)
        + b"code.py"
    )
    packet = ListdirEntry.unpack(raw)
    assert packet == ListdirEntry(
        status=1,
        entry_number=0,
        total_entries=2,
        flags=DIRECTORY_FLAG,
        mtime_ns=1_700_000_000_000_000_000,
        size=42,
        name="code.py",
    )
    assert packet.pack() == raw


def test_listdir_final_entry_has_no_name():
    raw = b"\x51\x01" + u16(0) + u32(2) + u32(2) + u32(0) + u64(0) + u32(0)
    packet = ListdirEntry.unpack(raw)
    assert packet.name == ""
    assert packet.entry_number == packet.total_entries == 2


def test_delete_response_unpack():
    assert DeleteResponse.unpack(b"\x31\x05") == DeleteResponse(status=Status.READ_ONLY)


# --- every packet survives a round trip -----------------------------------------


@pytest.mark.parametrize(
    "packet",
    [
        ReadRequest("/boot.py", offset=1024, chunk_size=256),
        ReadResponse(status=1, offset=1024, total_length=2000, data=b"x" * 256),
        ReadContinuation(offset=1280, chunk_size=256),
        WriteRequest(
            "/code.py", offset=0, mtime_ns=1_700_000_000_123_456_789, total_size=3
        ),
        WriteResponse(
            status=1,
            offset=3,
            truncated_time_ns=1_700_000_000_000_000_000,
            free_space=0,
        ),
        WriteData(offset=0, data=b"abc"),
        DeleteRequest("/pyscribble_test.py"),
        DeleteResponse(status=2),
        ListdirRequest("/lib"),
        ListdirEntry(
            status=1,
            entry_number=1,
            total_entries=3,
            flags=0,
            mtime_ns=0,
            size=10,
            name="x.py",
        ),
    ],
)
def test_round_trip(packet):
    assert type(packet).unpack(packet.pack()) == packet


def test_request_and_response_tables_cover_every_command_once():
    commands = [p.COMMAND for p in REQUEST_PACKETS + RESPONSE_PACKETS]
    assert sorted(commands) == [
        0x10,
        0x11,
        0x12,
        0x20,
        0x21,
        0x22,
        0x30,
        0x31,
        0x50,
        0x51,
    ]


# --- the stream parser ----------------------------------------------------------

REPLIES = [
    ReadResponse(status=1, offset=0, total_length=5, data=b"hello"),
    WriteResponse(status=1, offset=0, truncated_time_ns=2, free_space=64),
    ListdirEntry(
        status=1,
        entry_number=0,
        total_entries=1,
        flags=0,
        mtime_ns=0,
        size=5,
        name="a.py",
    ),
    ListdirEntry(
        status=1, entry_number=1, total_entries=1, flags=0, mtime_ns=0, size=0, name=""
    ),
    DeleteResponse(status=1),
]


def test_parser_yields_packets_from_one_feed():
    parser = StreamParser(RESPONSE_PACKETS)
    assert parser.feed(b"".join(p.pack() for p in REPLIES)) == REPLIES


@pytest.mark.parametrize("size", [1, 2, 3, 7, 16, 1000])
def test_parser_reassembles_any_split(size):
    stream = b"".join(p.pack() for p in REPLIES)
    parser = StreamParser(RESPONSE_PACKETS)
    received = []
    for start in range(0, len(stream), size):
        received.extend(parser.feed(stream[start : start + size]))
    assert received == REPLIES


def test_parser_waits_for_a_partial_header():
    parser = StreamParser(RESPONSE_PACKETS)
    assert parser.feed(b"\x11\x01") == []
    assert parser.feed(b"\x00\x00" + u32(0) + u32(0) + u32(0)) == [
        ReadResponse(status=1, offset=0, total_length=0, data=b"")
    ]


def test_parser_rejects_an_unknown_command():
    parser = StreamParser(RESPONSE_PACKETS)
    with pytest.raises(ProtocolError):
        parser.feed(b"\x99")


def test_parser_can_parse_requests_for_the_fake_board():
    parser = StreamParser(REQUEST_PACKETS)
    packet = ReadRequest("/code.py", offset=0, chunk_size=512)
    assert parser.feed(packet.pack()) == [packet]


def test_header_struct_sizes():
    assert ReadRequest.HEADER.size == 12
    assert ReadResponse.HEADER.size == 16
    assert ReadContinuation.HEADER.size == 12
    assert WriteRequest.HEADER.size == 20
    assert WriteResponse.HEADER.size == 20
    assert WriteData.HEADER.size == 12
    assert DeleteRequest.HEADER.size == 4
    assert DeleteResponse.HEADER.size == 2
    assert ListdirRequest.HEADER.size == 4
    assert ListdirEntry.HEADER.size == 28
    assert struct.calcsize("<BBHIIIQI") == 28


def test_protocol_error_is_a_file_transfer_error():
    assert issubclass(ProtocolError, FileTransferError)


def test_undecodable_name_is_a_protocol_error():
    raw = ListdirEntry.HEADER.pack(0x51, 1, 2, 0, 1, 0, 0, 3) + b"\xff\xfe"
    with pytest.raises(ProtocolError):
        ListdirEntry.unpack(raw)
