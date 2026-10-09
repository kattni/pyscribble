"""Opt-in tests against a real CircuitPython board.

Run them with the board bonded to this device (a Mac, or a phone through
``briefcase run android --test``) and nearby:

    pytest -m hardware --board CIRCUITPY -v -s

They write only ``/pyscribble_test.py`` and delete it afterwards. They never touch
code.py, settings.toml, or anything else on the board. The first run on a Mac asks
for Bluetooth permission for the Python process; allow it and run again.
"""

from __future__ import annotations

import asyncio
import time
import warnings
from dataclasses import dataclass

import pytest

from pyscribble.ble.transport import Disconnected
from pyscribble.constants import CONNECT_TIMEOUT, PAIRING_TIMEOUT
from pyscribble.protocol.client import FileNotFound, FileTransferClient
from pyscribble.protocol.serial import TX_CHARACTERISTIC

pytestmark = pytest.mark.hardware

SCRATCH = "/pyscribble_test.py"
SCAN_TIMEOUT = 15.0
RELOAD_SETTLE_SECONDS = 2.0
CONSOLE_BANNER_SECONDS = 15.0
"""How long the reload banner may take to arrive over the serial console."""


def scratch_payload(size: int) -> bytes:
    header = b"# PyScribBLE hardware test scratch file\n"
    body = bytes(range(256)) * (size // 256 + 1)
    return (header + body)[:size]


KNOWN_BOARDS: dict[str, object] = {}
"""Boards found by name this session, so later tests reconnect instead of scanning:
Android blocks an app's sixth scan start within 30 seconds."""


async def locate_board(transport, name: str):
    device = KNOWN_BOARDS.get(name)
    if device is None:
        device = await find_board(transport, name)
        KNOWN_BOARDS[name] = device
    return device


async def find_board(transport, name: str):
    loop = asyncio.get_running_loop()
    found = loop.create_future()

    def on_found(device):
        if device.name == name and not found.done():
            found.set_result(device)

    transport.start_scan(on_found)
    try:
        return await asyncio.wait_for(found, SCAN_TIMEOUT)
    except TimeoutError:
        pytest.fail(
            f"no board named {name!r} seen within {SCAN_TIMEOUT:.0f} s. "
            "Is it powered, bonded with this device, and nearby?"
        )
    finally:
        transport.stop_scan()


@dataclass
class Board:
    transport: object
    device: object
    connection: object
    client: FileTransferClient


@pytest.fixture
async def board(board_name, make_transport):
    transport = make_transport(asyncio.get_running_loop())
    handle = None
    try:
        await transport.wait_ready()
        device = await locate_board(transport, board_name)
        connection = await transport.connect(device, CONNECT_TIMEOUT)
        client = FileTransferClient(connection)
        try:
            await asyncio.wait_for(client.start(), PAIRING_TIMEOUT)
        except BaseException:
            await _close_quietly(connection)  # never leave a half-open link behind
            raise
        handle = Board(transport, device, connection, client)
        yield handle
    finally:
        if handle is not None:
            await _remove_scratch(handle)
            await _close_quietly(handle.connection)
        close = getattr(transport, "close", None)
        if close is not None:
            # The Android transport holds a receiver and a GATT per test; release
            # them whether or not set-up got as far as a link.
            close()


async def _remove_scratch(handle: Board) -> None:
    """Delete the scratch file, reconnecting once if the link dropped. Never raises."""
    try:
        await handle.client.delete_file(SCRATCH)
        return
    except FileNotFound:
        return
    except Disconnected:
        pass
    except Exception as exc:
        warnings.warn(f"could not remove {SCRATCH} from the board: {exc}", stacklevel=1)
        return
    try:
        handle.connection = await handle.transport.reconnect(
            handle.device.id, CONNECT_TIMEOUT
        )
        handle.client = FileTransferClient(handle.connection)
        await asyncio.wait_for(handle.client.start(), PAIRING_TIMEOUT)
        await handle.client.delete_file(SCRATCH)
    except FileNotFound:
        pass
    except Exception as exc:
        warnings.warn(
            f"could not remove {SCRATCH} after the link dropped: {exc}", stacklevel=1
        )


async def _close_quietly(connection) -> None:
    try:
        await connection.disconnect()
    except Exception:
        pass


async def test_1_version_is_four_or_newer(board):
    assert board.client.version >= 4


async def test_2_root_listing_is_sane(board):
    entries = await board.client.listdir("/")
    names = {entry.name for entry in entries}
    assert "boot_out.txt" in names
    assert "code.py" in names
    for entry in entries:
        assert entry.name and "/" not in entry.name
        assert entry.size >= 0


async def test_3_boot_out_is_text_about_circuitpython(board):
    text = (await board.client.read_file("/boot_out.txt")).decode("utf-8")
    assert "CircuitPython" in text


async def test_4_write_then_read_back_is_byte_exact(board):
    payload = scratch_payload(3000)
    await board.client.write_file(SCRATCH, payload, time.time_ns())
    assert await board.client.read_file(SCRATCH) == payload


async def test_5_shorter_overwrite_shrinks_the_file(board):
    await board.client.write_file(SCRATCH, scratch_payload(3000), time.time_ns())
    short = scratch_payload(100)
    await board.client.write_file(SCRATCH, short, time.time_ns())
    assert await board.client.read_file(SCRATCH) == short


async def test_6_listing_shows_the_scratch_file_size(board):
    await board.client.write_file(SCRATCH, scratch_payload(1234), time.time_ns())
    entries = await board.client.listdir("/")
    entry = next(e for e in entries if e.name == SCRATCH[1:])
    assert entry.size == 1234
    assert entry.is_dir is False


async def test_7_twenty_kilobyte_write_and_read(board):
    payload = scratch_payload(20_000)
    started = time.monotonic()
    await board.client.write_file(SCRATCH, payload, time.time_ns())
    written = time.monotonic()
    data = await board.client.read_file(SCRATCH)
    finished = time.monotonic()
    assert data == payload
    print(
        f"\nthroughput: write {len(payload) / (written - started) / 1024:.1f} KB/s, "
        f"read {len(payload) / (finished - written) / 1024:.1f} KB/s"
    )


async def test_8_connection_survives_the_boards_auto_reload(board):
    await board.client.write_file(SCRATCH, scratch_payload(64), time.time_ns())
    await asyncio.sleep(RELOAD_SETTLE_SECONDS)
    names = {entry.name for entry in await board.client.listdir("/")}
    assert SCRATCH[1:] in names


async def test_9_reconnect_by_remembered_identifier(board):
    await board.connection.disconnect()
    board.connection = await board.transport.reconnect(board.device.id, CONNECT_TIMEOUT)
    board.client = FileTransferClient(
        board.connection
    )  # the fixture cleans up through these
    await asyncio.wait_for(board.client.start(), PAIRING_TIMEOUT)
    assert board.client.version >= 4


async def test_10_serial_console_shows_the_reload_banner(board):
    """Subscribing to TX and triggering an auto-reload shows the banner the new run
    prints, which also proves the subscription survives the reload."""
    received = bytearray()
    banner = asyncio.Event()

    def on_notify(data: bytes) -> None:
        received.extend(data)
        if b"soft reboot" in received:
            banner.set()

    await board.connection.subscribe(TX_CHARACTERISTIC, on_notify)
    await board.client.write_file(SCRATCH, scratch_payload(64), time.time_ns())
    await asyncio.wait_for(banner.wait(), CONSOLE_BANNER_SECONDS)
    assert b"soft reboot" in received
