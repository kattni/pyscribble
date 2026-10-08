import asyncio

import pytest

from pyscribble.ble.fake import FakeBoard, FakeTransport
from pyscribble.ble.transport import Disconnected
from pyscribble.protocol.client import (
    Entry,
    FileNotFound,
    FileTransferClient,
    ProtocolError,
    ReadOnlyFilesystem,
    TransferTimeout,
    UnsupportedVersion,
)
from pyscribble.protocol.filetransfer import (
    DeleteResponse,
    ListdirRequest,
    ReadRequest,
    Status,
)

FILES = {
    "/code.py": b"print('hi')\n",
    "/boot_out.txt": b"Adafruit CircuitPython 10.0.0\n",
    "/settings.toml": b'CIRCUITPY_BLE_NAME="CIRCUITPY"\n',
    "/empty.py": b"",
    "/lib/neopixel.mpy": b"\x00\x01",
}


async def connected(**kwargs):
    board = FakeBoard(FILES, **kwargs)
    connection = await FakeTransport(board).connect(board.device, timeout=1)
    client = FileTransferClient(connection, packet_timeout=0.2, read_chunk_size=100)
    await client.start()
    return board, connection, client


async def test_start_reads_version_and_subscribes():
    board, connection, client = await connected()
    assert client.version == 4
    assert connection._notify is not None


async def test_start_rejects_old_firmware():
    board = FakeBoard(FILES, version=3)
    connection = await FakeTransport(board).connect(board.device, timeout=1)
    with pytest.raises(UnsupportedVersion):
        await FileTransferClient(connection).start()


async def test_listdir_root():
    board, _, client = await connected()
    entries = await client.listdir("/")
    assert entries == [
        Entry("boot_out.txt", False, len(FILES["/boot_out.txt"]), 0),
        Entry("code.py", False, len(FILES["/code.py"]), 0),
        Entry("empty.py", False, 0, 0),
        Entry("lib", True, 0, 0),
        Entry("settings.toml", False, len(FILES["/settings.toml"]), 0),
    ]


async def test_listdir_empty_directory():
    board = FakeBoard({}, directories=["/empty"])
    connection = await FakeTransport(board).connect(board.device, timeout=1)
    client = FileTransferClient(connection, packet_timeout=0.2)
    await client.start()
    assert await client.listdir("/empty") == []


async def test_listdir_missing_directory():
    _, _, client = await connected()
    with pytest.raises(FileNotFound):
        await client.listdir("/nope")


async def test_read_file_small():
    _, _, client = await connected()
    assert await client.read_file("/code.py") == FILES["/code.py"]


@pytest.mark.parametrize("notification_size", [1, 7, 20, 512])
async def test_read_file_spanning_many_chunks(notification_size):
    big = bytes(range(256)) * 10  # 2560 bytes
    board = FakeBoard(
        {"/big.bin": big}, max_read_chunk=37, notification_size=notification_size
    )
    connection = await FakeTransport(board).connect(board.device, timeout=1)
    client = FileTransferClient(connection, packet_timeout=0.2, read_chunk_size=100)
    await client.start()
    assert await client.read_file("/big.bin") == big


async def test_read_file_exact_multiple_of_chunk():
    data = b"x" * 300  # three chunks of 100, no partial tail
    board = FakeBoard({"/x.py": data}, notification_size=1)
    connection = await FakeTransport(board).connect(board.device, timeout=1)
    client = FileTransferClient(connection, packet_timeout=0.2, read_chunk_size=100)
    await client.start()
    assert await client.read_file("/x.py") == data
    reads = [r for r in board.requests if isinstance(r, ReadRequest)]
    assert len(reads) == 1
    assert len(board.requests) == 1 + 2  # one request plus exactly two continuations


async def test_read_empty_file():
    _, _, client = await connected()
    assert await client.read_file("/empty.py") == b""


async def test_read_missing_file():
    _, _, client = await connected()
    with pytest.raises(FileNotFound):
        await client.read_file("/nope.py")


async def test_write_file_paced_by_free_space():
    board, _, client = await connected(free_space=16)
    payload = bytes(range(100))
    await client.write_file("/code.py", payload, mtime_ns=123)
    assert board.files["/code.py"] == payload
    data_packets = [r for r in board.requests if type(r).__name__ == "WriteData"]
    assert len(data_packets) == 7  # 6 x 16 bytes + 4 bytes


async def test_write_empty_file():
    board, _, client = await connected()
    await client.write_file("/code.py", b"", mtime_ns=1)
    assert board.files["/code.py"] == b""


async def test_write_shorter_file_truncates():
    board, _, client = await connected()
    await client.write_file("/code.py", b"ab", mtime_ns=1)
    assert board.files["/code.py"] == b"ab"


async def test_write_read_only_filesystem():
    board, _, client = await connected(read_only=True)
    with pytest.raises(ReadOnlyFilesystem):
        await client.write_file("/code.py", b"x", mtime_ns=1)
    assert board.files["/code.py"] == FILES["/code.py"]


async def test_delete_file():
    board, _, client = await connected()
    await client.delete_file("/code.py")
    assert "/code.py" not in board.files
    with pytest.raises(FileNotFound):
        await client.delete_file("/code.py")


async def test_delete_read_only():
    _, _, client = await connected(read_only=True)
    with pytest.raises(ReadOnlyFilesystem):
        await client.delete_file("/code.py")


async def test_timeout_when_the_board_is_silent():
    board, _, client = await connected()
    board.silent = True
    with pytest.raises(TransferTimeout):
        await client.listdir("/")


async def test_disconnect_mid_write_raises_disconnected():
    board, _, client = await connected(drop_after_requests=2, free_space=4)
    with pytest.raises(Disconnected):
        await client.write_file("/code.py", b"0123456789", mtime_ns=1)
    with pytest.raises(Disconnected):
        await client.listdir("/")


async def test_unexpected_reply_is_a_protocol_error():
    board, _, client = await connected()
    board.handle = lambda request: [DeleteResponse(Status.OK)]
    with pytest.raises(ProtocolError):
        await client.listdir("/")


async def test_stale_replies_are_discarded_before_a_command():
    board, connection, client = await connected()
    connection._notify(DeleteResponse(Status.OK).pack())  # a late reply from nowhere
    assert [e.name for e in await client.listdir("/")][:2] == [
        "boot_out.txt",
        "code.py",
    ]


async def test_on_disconnect_chain_calls_the_earlier_handler():
    board = FakeBoard(FILES)
    connection = await FakeTransport(board).connect(board.device, timeout=1)
    seen = []
    connection.on_disconnect = seen.append
    client = FileTransferClient(connection, packet_timeout=0.2)
    await client.start()
    board.drop()
    for _ in range(5):
        await asyncio.sleep(0)
    assert len(seen) == 1 and isinstance(seen[0], Disconnected)
    with pytest.raises(Disconnected):
        await client.listdir("/")


async def test_commands_are_serialized():
    board, _, client = await connected()
    results = await asyncio.gather(client.listdir("/"), client.read_file("/code.py"))
    assert [e.name for e in results[0]][:1] == ["boot_out.txt"]
    assert results[1] == FILES["/code.py"]
    assert board.requests[0] == ListdirRequest("/")
