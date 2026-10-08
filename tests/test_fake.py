import asyncio

import pytest

from pyscribble.ble.fake import FakeBoard, FakeTransport
from pyscribble.ble.transport import (
    BluetoothOff,
    BluetoothUnauthorized,
    ConnectTimeout,
    Device,
    Disconnected,
    PairingFailed,
)
from pyscribble.protocol.client import FileTransferClient
from pyscribble.protocol.filetransfer import (
    DIRECTORY_FLAG,
    SERVICE_UUID,
    TRANSFER_CHARACTERISTIC,
    VERSION_CHARACTERISTIC,
    DeleteRequest,
    DeleteResponse,
    ListdirRequest,
    ReadContinuation,
    ReadRequest,
    ReadResponse,
    Status,
    WriteData,
    WriteRequest,
    WriteResponse,
)
from pyscribble.protocol.serial import TX_CHARACTERISTIC

FILES = {
    "/code.py": b"print('hi')\n",
    "/boot_out.txt": b"Adafruit CircuitPython 10.0.0 on 2026-09-01; Circuit Playground Bluefruit\n",
    "/settings.toml": b'CIRCUITPY_BLE_NAME="CIRCUITPY"\n',
    "/lib/neopixel.mpy": b"\x00\x01",
}


def board(**kwargs):
    return FakeBoard(FILES, directories=["/lib"], **kwargs)


async def settle():
    for _ in range(5):
        await asyncio.sleep(0)


# --- server semantics, through handle() -----------------------------------------


def test_listdir_root_lists_children_sorted_with_a_final_packet():
    replies = board().handle(ListdirRequest("/"))
    names = [r.name for r in replies]
    assert names == ["boot_out.txt", "code.py", "lib", "settings.toml", ""]
    assert all(r.status == Status.OK for r in replies)
    assert [r.entry_number for r in replies] == [0, 1, 2, 3, 4]
    assert all(r.total_entries == 4 for r in replies)
    by_name = {r.name: r for r in replies}
    assert by_name["lib"].flags == DIRECTORY_FLAG
    assert by_name["code.py"].flags == 0
    assert by_name["code.py"].size == len(FILES["/code.py"])
    assert replies[-1].is_final


def test_listdir_subdirectory_and_missing_directory():
    replies = board().handle(ListdirRequest("/lib"))
    assert [r.name for r in replies] == ["neopixel.mpy", ""]
    (reply,) = board().handle(ListdirRequest("/nope"))
    assert reply.status == Status.ERROR and reply.total_entries == 0


def test_listdir_empty_directory_is_only_the_final_packet():
    b = FakeBoard({}, directories=["/empty"])
    (reply,) = b.handle(ListdirRequest("/empty"))
    assert reply.is_final and reply.status == Status.OK


def test_read_returns_a_chunk_and_honours_the_board_cap():
    b = board(max_read_chunk=4)
    (reply,) = b.handle(ReadRequest("/code.py", offset=0, chunk_size=512))
    assert reply == ReadResponse(Status.OK, 0, len(FILES["/code.py"]), b"prin")
    (reply,) = b.handle(ReadContinuation(offset=4, chunk_size=512))
    assert reply.data == b"t('h" and reply.offset == 4


def test_read_missing_file_reports_error():
    (reply,) = board().handle(ReadRequest("/nope.py", offset=0, chunk_size=512))
    assert reply.status == Status.ERROR and reply.data == b""


def test_write_paces_data_with_free_space_and_truncates():
    b = board(free_space=5)
    (reply,) = b.handle(WriteRequest("/code.py", offset=0, mtime_ns=7, total_size=8))
    assert reply == WriteResponse(Status.OK, 0, 7, 5)
    (reply,) = b.handle(WriteData(offset=0, data=b"abcde"))
    assert reply == WriteResponse(Status.OK, 5, 7, 3)
    (reply,) = b.handle(WriteData(offset=5, data=b"fgh"))
    assert reply == WriteResponse(Status.OK, 8, 7, 0)
    assert b.files["/code.py"] == b"abcdefgh"


def test_write_zero_bytes_completes_in_one_reply():
    b = board()
    (reply,) = b.handle(WriteRequest("/code.py", offset=0, mtime_ns=1, total_size=0))
    assert reply == WriteResponse(Status.OK, 0, 1, 0)
    assert b.files["/code.py"] == b""


def test_write_read_only_and_missing_parent():
    (reply,) = board(read_only=True).handle(
        WriteRequest("/code.py", offset=0, mtime_ns=1, total_size=3)
    )
    assert reply.status == Status.READ_ONLY
    (reply,) = board().handle(
        WriteRequest("/nodir/x.py", offset=0, mtime_ns=1, total_size=3)
    )
    assert reply.status == Status.ERROR


def test_delete_statuses():
    b = board()
    assert b.handle(DeleteRequest("/code.py")) == [DeleteResponse(Status.OK)]
    assert "/code.py" not in b.files
    assert b.handle(DeleteRequest("/code.py")) == [DeleteResponse(Status.ERROR)]
    assert board(read_only=True).handle(DeleteRequest("/code.py")) == [
        DeleteResponse(Status.READ_ONLY)
    ]


# --- transport semantics --------------------------------------------------------


async def test_wait_ready_reports_bluetooth_state():
    await FakeTransport(board()).wait_ready()
    with pytest.raises(BluetoothOff):
        await FakeTransport(board(bluetooth_state="off")).wait_ready()
    with pytest.raises(BluetoothUnauthorized):
        await FakeTransport(board(bluetooth_state="unauthorized")).wait_ready()


async def test_scan_reports_the_board_with_its_advertised_services():
    b = board()
    transport = FakeTransport(b)
    found = []
    transport.start_scan(found.append)
    await settle()
    assert found == [
        Device(
            id="fake-board-0001",
            name="CIRCUITPY",
            rssi=-50,
            services=frozenset({SERVICE_UUID}),
        )
    ]
    transport.stop_scan()
    assert transport.scanning is False


async def test_a_bonded_board_advertises_its_name_but_no_services():
    quiet = FakeTransport(board(advertises_service=False))
    found = []
    quiet.start_scan(found.append)
    await settle()
    assert found == [
        Device(id="fake-board-0001", name="CIRCUITPY", rssi=-50, services=frozenset())
    ]


async def test_a_silent_board_is_not_found():
    found = []
    FakeTransport(board(advertises=False)).start_scan(found.append)
    await settle()
    assert found == []


async def test_connect_and_reconnect_by_id():
    b = board()
    transport = FakeTransport(b)
    connection = await transport.connect(b.device, timeout=1)
    assert connection.device == b.device
    assert b.connections == [connection]
    await connection.disconnect()
    await settle()
    assert b.connections == []
    again = await transport.reconnect("fake-board-0001", timeout=1)
    assert again.device.id == "fake-board-0001"
    with pytest.raises(ConnectTimeout):
        await transport.reconnect("someone-else", timeout=1)


async def test_version_read_subscribe_and_write_round_trip():
    b = board(notification_size=3)
    connection = await FakeTransport(b).connect(b.device, timeout=1)
    assert await connection.read(VERSION_CHARACTERISTIC) == (4).to_bytes(4, "little")
    received = []
    await connection.subscribe(TRANSFER_CHARACTERISTIC, received.append)
    await connection.write(TRANSFER_CHARACTERISTIC, DeleteRequest("/nope").pack())
    await settle()
    assert b.requests == [DeleteRequest("/nope")]
    assert b"".join(received) == DeleteResponse(Status.ERROR).pack()
    assert all(len(piece) <= 3 for piece in received)


async def test_a_request_split_across_writes_is_reassembled():
    b = board()
    connection = await FakeTransport(b).connect(b.device, timeout=1)
    received = []
    await connection.subscribe(TRANSFER_CHARACTERISTIC, received.append)
    raw = ListdirRequest("/lib").pack()
    await connection.write(TRANSFER_CHARACTERISTIC, raw[:2])
    await connection.write(TRANSFER_CHARACTERISTIC, raw[2:])
    await settle()
    assert b.requests == [ListdirRequest("/lib")]
    assert received  # replies arrived


async def test_refused_pairing_surfaces_on_first_access():
    b = board(refuse_pairing=True)
    connection = await FakeTransport(b).connect(b.device, timeout=1)
    with pytest.raises(PairingFailed):
        await connection.read(VERSION_CHARACTERISTIC)
    with pytest.raises(PairingFailed):
        await connection.subscribe(TRANSFER_CHARACTERISTIC, lambda data: None)


async def test_drop_notifies_and_closes():
    b = board()
    connection = await FakeTransport(b).connect(b.device, timeout=1)
    events = []
    connection.on_disconnect = events.append
    b.drop()
    await settle()
    assert len(events) == 1 and isinstance(events[0], Disconnected)
    with pytest.raises(Disconnected):
        await connection.write(TRANSFER_CHARACTERISTIC, b"\x50\x00\x01\x00/")
    with pytest.raises(Disconnected):
        await connection.read(VERSION_CHARACTERISTIC)


async def test_explicit_disconnect_reports_none():
    b = board()
    connection = await FakeTransport(b).connect(b.device, timeout=1)
    events = []
    connection.on_disconnect = events.append
    await connection.disconnect()
    await settle()
    assert events == [None]


async def test_silent_board_sends_nothing():
    b = board(silent=True)
    connection = await FakeTransport(b).connect(b.device, timeout=1)
    received = []
    await connection.subscribe(TRANSFER_CHARACTERISTIC, received.append)
    await connection.write(TRANSFER_CHARACTERISTIC, ListdirRequest("/").pack())
    await settle()
    assert b.requests == [ListdirRequest("/")] and received == []


async def test_drop_after_requests_drops_mid_transfer():
    b = board(drop_after_requests=2)
    connection = await FakeTransport(b).connect(b.device, timeout=1)
    events = []
    connection.on_disconnect = events.append
    received = []
    await connection.subscribe(TRANSFER_CHARACTERISTIC, received.append)
    await connection.write(TRANSFER_CHARACTERISTIC, ListdirRequest("/").pack())
    await settle()
    assert received and events == []
    await connection.write(TRANSFER_CHARACTERISTIC, ListdirRequest("/").pack())
    await settle()
    assert len(events) == 1 and isinstance(events[0], Disconnected)


async def test_scan_finds_nothing_while_bluetooth_is_off():
    transport = FakeTransport(board(bluetooth_state="off"))
    found = []
    transport.start_scan(found.append)
    await settle()
    assert found == []
    assert transport.scan_count == 1


async def test_console_bytes_reach_a_subscriber_in_notification_sized_pieces():
    transport = FakeTransport(board(notification_size=4))
    connection = await transport.connect(transport.board.device, 1)
    pieces = []
    await connection.subscribe(TX_CHARACTERISTIC, pieces.append)
    assert transport.board.console_subscribed
    transport.board.console(b"abcdefgh")
    await settle()
    assert pieces == [b"abcd", b"efgh"]


async def test_a_board_without_the_serial_service_refuses_the_subscription():
    transport = FakeTransport(board(serial=False))
    connection = await transport.connect(transport.board.device, 1)
    with pytest.raises(KeyError):
        await connection.subscribe(TX_CHARACTERISTIC, lambda data: None)
    assert not transport.board.console_subscribed


async def test_the_reload_banner_follows_a_completed_write():
    transport = FakeTransport(
        board(reload_banner=b"soft reboot\r\n", notification_size=100)
    )
    connection = await transport.connect(transport.board.device, 1)
    received = bytearray()
    await connection.subscribe(TX_CHARACTERISTIC, received.extend)
    client = FileTransferClient(connection)
    await client.start()
    await client.write_file("/code.py", b"print(1)\n", 1)
    await settle()
    assert bytes(received) == b"soft reboot\r\n"


async def test_the_reload_banner_follows_a_zero_byte_write():
    transport = FakeTransport(
        board(reload_banner=b"soft reboot\r\n", notification_size=100)
    )
    connection = await transport.connect(transport.board.device, 1)
    received = bytearray()
    await connection.subscribe(TX_CHARACTERISTIC, received.extend)
    client = FileTransferClient(connection)
    await client.start()
    await client.write_file("/code.py", b"", 1)  # completes in one reply
    await settle()
    assert bytes(received) == b"soft reboot\r\n"


async def test_a_write_completing_on_a_dropped_link_leaves_no_banner_behind():
    transport = FakeTransport(
        board(
            reload_banner=b"soft reboot\r\n",
            notification_size=100,
            drop_after_requests=2,
        )
    )
    connection = await transport.connect(transport.board.device, 1)
    await connection.subscribe(TX_CHARACTERISTIC, lambda data: None)
    client = FileTransferClient(connection)
    await client.start()
    with pytest.raises(Disconnected):  # the link drops as the write completes
        await client.write_file("/code.py", b"print(1)\n", 1)
    assert transport.board.files["/code.py"] == b"print(1)\n"
    connection = await transport.connect(transport.board.device, 1)
    received = bytearray()
    await connection.subscribe(TX_CHARACTERISTIC, received.extend)
    client = FileTransferClient(connection)
    await client.start()
    await client.listdir("/")
    await settle()
    assert bytes(received) == b""  # the reload happened while nothing was linked
