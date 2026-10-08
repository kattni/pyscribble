import asyncio

import pytest

from pyscribble.ble.fake import FakeBoard, FakeConnection, FakeTransport
from pyscribble.ble.transport import (
    BluetoothOff,
    ConnectTimeout,
    Device,
    Disconnected,
    PairingFailed,
)
from pyscribble.preferences import RememberedBoard, load, save
from pyscribble.protocol.client import (
    ReadOnlyFilesystem,
    TransferTimeout,
    UnsupportedVersion,
)
from pyscribble.protocol.filetransfer import SERVICE_UUID, WriteRequest
from pyscribble.session import (
    BoardSession,
    ConsoleReader,
    DroppedConnection,
    NotTextFile,
    SessionState,
)

FILES = {
    "/code.py": b"print('hi')\n",
    "/boot.py": b"# boot\n",
    "/main.py": b"# main\n",
    "/settings.toml": b'CIRCUITPY_BLE_NAME="CIRCUITPY"\n',
    "/boot_out.txt": b"Adafruit CircuitPython 10.0.0\n",
    "/data.txt": b"1,2,3\n",
    "/latin1.py": b"# caf\xe9\n",
    "/lib/neopixel.mpy": b"\x00",
}


class FakeSleep:
    """A sleep that only returns when the test says so."""

    def __init__(self):
        self.requests: list[float] = []
        self._waiters: list[asyncio.Future] = []

    async def __call__(self, seconds):
        self.requests.append(seconds)
        future = asyncio.get_running_loop().create_future()
        self._waiters.append(future)
        await future

    def fire(self):
        waiters, self._waiters = self._waiters, []
        for future in waiters:
            if not future.done():
                future.set_result(None)


async def settle(turns=10):
    for _ in range(turns):
        await asyncio.sleep(0)


def make(tmp_path, board=None, **kwargs):
    board = board or FakeBoard(FILES, **kwargs)
    sleep = FakeSleep()
    session = BoardSession(
        FakeTransport(board),
        tmp_path / "last_board.json",
        sleep=sleep,
        now_ns=lambda: 1234,
        packet_timeout=0.2,
    )
    events = []
    session.subscribe(lambda event, payload: events.append((event, payload)))
    return board, session, sleep, events


async def connected(tmp_path, **kwargs):
    board, session, sleep, events = make(tmp_path, **kwargs)
    await session.connect(board.device)
    return board, session, sleep, events


def states(events):
    return [payload for event, payload in events if event == "state_changed"]


# --- launch ---------------------------------------------------------------------


async def test_start_without_a_remembered_board_scans(tmp_path):
    board, session, _, events = make(tmp_path)
    await session.start()
    await settle()
    assert session.state is SessionState.SCANNING
    assert [device.id for device in session.boards] == [board.device.id]
    assert any(
        event == "boards_changed" and [d.id for d in payload] == [board.device.id]
        for event, payload in events
    )


async def test_start_with_a_remembered_board_reconnects_quietly(tmp_path):
    save(
        tmp_path / "last_board.json",
        RememberedBoard(id="fake-board-0001", name="CIRCUITPY"),
    )
    board, session, _, events = make(tmp_path)
    await session.start()
    assert session.state is SessionState.CONNECTED
    assert session.transport.scan_count == 0
    assert [entry.name for entry in session.files] == [
        "code.py",
        "boot.py",
        "latin1.py",
        "main.py",
        "settings.toml",
    ]
    assert states(events)[0] is SessionState.CONNECTING


async def test_unreachable_remembered_board_falls_back_to_scanning(tmp_path):
    save(tmp_path / "last_board.json", RememberedBoard(id="gone", name="OLD"))
    board, session, _, events = make(tmp_path)
    await session.start()
    await settle()
    assert states(events)[:3] == [
        SessionState.CONNECTING,
        SessionState.DISCONNECTED,
        SessionState.SCANNING,
    ]
    assert session.state is SessionState.SCANNING


async def test_start_reports_bluetooth_off(tmp_path):
    board, session, _, _ = make(tmp_path, bluetooth_state="off")
    with pytest.raises(BluetoothOff):
        await session.start()
    assert session.state is SessionState.DISCONNECTED


async def test_cancel_connect_during_quiet_reconnect_starts_scanning(tmp_path):
    save(
        tmp_path / "last_board.json",
        RememberedBoard(id="fake-board-0001", name="CIRCUITPY"),
    )
    board, session, _, _ = make(tmp_path)

    async def slow_reconnect(device_id, timeout):
        await asyncio.sleep(3600)

    session.transport.reconnect = slow_reconnect
    task = asyncio.get_running_loop().create_task(session.start())
    await settle()
    assert session.state is SessionState.CONNECTING and session.reconnecting
    session.cancel_connect()
    await task
    assert session.state is SessionState.SCANNING


# --- connecting -----------------------------------------------------------------


async def test_connect_lists_editable_files_with_code_py_first(tmp_path):
    board, session, _, events = await connected(tmp_path)
    assert session.state is SessionState.CONNECTED
    assert [entry.name for entry in session.files] == [
        "code.py",
        "boot.py",
        "latin1.py",
        "main.py",
        "settings.toml",
    ]
    assert ("progress", "connecting") in events and ("progress", "pairing") in events


async def test_connect_remembers_the_board(tmp_path):
    board, session, _, _ = await connected(tmp_path)
    assert load(tmp_path / "last_board.json") == RememberedBoard(
        id="fake-board-0001", name="CIRCUITPY"
    )
    assert session.board_name == "CIRCUITPY"


async def test_connect_failure_returns_to_disconnected(tmp_path):
    board, session, _, _ = make(tmp_path)
    with pytest.raises(ConnectTimeout):
        await session.connect(Device(id="someone-else", name="X", rssi=0))
    assert session.state is SessionState.DISCONNECTED
    assert isinstance(session.last_error, ConnectTimeout)


async def test_pairing_refusal_closes_the_connection(tmp_path):
    board, session, _, _ = make(tmp_path, refuse_pairing=True)
    with pytest.raises(PairingFailed):
        await session.connect(board.device)
    await settle()
    assert session.state is SessionState.DISCONNECTED
    assert board.connections == []


async def test_old_firmware_is_reported(tmp_path):
    board, session, _, _ = make(tmp_path, version=3)
    with pytest.raises(UnsupportedVersion):
        await session.connect(board.device)
    assert session.state is SessionState.DISCONNECTED


async def test_scanning_updates_a_known_board_in_place(tmp_path):
    board, session, _, _ = make(tmp_path)
    session.start_scanning()
    await settle()
    session._on_found(Device(id="fake-board-0001", name="CIRCUITPY", rssi=-30))
    assert session.boards == [Device(id="fake-board-0001", name="CIRCUITPY", rssi=-30)]


# --- documents ------------------------------------------------------------------


async def test_open_file_and_dirty_tracking(tmp_path):
    board, session, sleep, events = await connected(tmp_path)
    document = await session.open_file("code.py")
    assert document.text == "print('hi')\n" and document.dirty is False
    session.update_text("print('hi')\n")
    await settle()
    assert document.dirty is False and sleep.requests == []
    session.update_text("print('bye')\n")
    await settle()
    assert document.dirty is True and sleep.requests == [60]
    assert ("document_changed", document) in events


async def test_open_file_rejects_non_utf8(tmp_path):
    board, session, _, _ = await connected(tmp_path)
    with pytest.raises(NotTextFile) as info:
        await session.open_file("latin1.py")
    assert info.value.name == "latin1.py"
    assert session.document is None


async def test_save_writes_a_snapshot_and_cleans(tmp_path):
    board, session, _, events = await connected(tmp_path)
    await session.open_file("code.py")
    session.update_text("print('bye')\n")
    await session.save()
    assert board.files["/code.py"] == b"print('bye')\n"
    assert session.document.dirty is False and session.saving is False
    request = next(r for r in board.requests if isinstance(r, WriteRequest))
    assert request.mtime_ns == 1234
    names = [event for event, _ in events]
    assert names.index("save_started") < names.index("save_finished")


async def test_typing_during_save_keeps_dirty(tmp_path):
    board, session, sleep, _ = await connected(tmp_path, free_space=4)
    await session.open_file("code.py")
    session.update_text("first version\n")
    task = asyncio.get_running_loop().create_task(session.save())
    await asyncio.sleep(0)
    assert session.saving is True
    session.update_text("second version\n")
    await task
    assert board.files["/code.py"] == b"first version\n"
    assert session.document.dirty is True
    assert sleep.requests[-1] == 60  # the idle timer runs again for the newer text


async def test_idle_autosave_fires_after_the_interval(tmp_path):
    board, session, sleep, _ = await connected(tmp_path)
    await session.open_file("code.py")
    session.update_text("later\n")
    await settle()
    assert sleep.requests == [60]
    sleep.fire()
    await settle()
    assert board.files["/code.py"] == b"later\n"
    assert session.document.dirty is False


async def test_idle_timer_restarts_on_each_edit(tmp_path):
    board, session, sleep, _ = await connected(tmp_path)
    await session.open_file("code.py")
    session.update_text("a\n")
    await settle()
    session.update_text("ab\n")
    await settle()
    assert sleep.requests == [60, 60]
    sleep.fire()
    await settle()
    assert board.files["/code.py"] == b"ab\n"
    assert len([r for r in board.requests if isinstance(r, WriteRequest)]) == 1


async def test_idle_autosave_skips_when_clean_or_disconnected(tmp_path):
    board, session, sleep, _ = await connected(tmp_path)
    await session.open_file("code.py")
    session.update_text("x\n")
    session.update_text("print('hi')\n")  # back to the board's text: clean again
    sleep.fire()
    await settle()
    assert not any(isinstance(r, WriteRequest) for r in board.requests)


async def test_reload_replaces_text_with_the_boards(tmp_path):
    board, session, _, _ = await connected(tmp_path)
    await session.open_file("code.py")
    session.update_text("edited\n")
    board.files["/code.py"] = b"changed on the board\n"
    await session.reload()
    assert session.document.text == "changed on the board\n"
    assert session.document.dirty is False


async def test_save_on_read_only_board_keeps_dirty(tmp_path):
    board, session, _, events = await connected(tmp_path, read_only=True)
    await session.open_file("code.py")
    session.update_text("x\n")
    with pytest.raises(ReadOnlyFilesystem):
        await session.save()
    assert session.document.dirty is True and session.saving is False
    assert any(event == "save_failed" for event, _ in events)


# --- disconnects ----------------------------------------------------------------


async def test_drop_during_save_keeps_document_dirty(tmp_path):
    board, session, _, events = await connected(
        tmp_path, free_space=4, drop_after_requests=3
    )
    await session.open_file("code.py")
    session.update_text("0123456789\n")
    with pytest.raises(Disconnected):
        await session.save()
    await settle()
    assert session.document.dirty is True and session.saving is False
    assert (
        session.state is SessionState.CONNECTED
    )  # the fake board accepted the quiet reconnect
    assert session.document.text == "0123456789\n"
    assert SessionState.CONNECTING in states(events)


async def test_drop_with_an_unreachable_board_ends_in_scanning_with_an_error(tmp_path):
    board, session, _, events = await connected(tmp_path)
    await session.open_file("code.py")
    session.update_text("kept\n")

    async def failing_reconnect(device_id, timeout):
        raise ConnectTimeout(device_id)

    session.transport.reconnect = failing_reconnect
    board.drop()
    await settle()
    assert session.state is SessionState.SCANNING
    error = next(payload for event, payload in events if event == "error")
    assert isinstance(error, DroppedConnection) and error.name == "CIRCUITPY"
    assert session.document.text == "kept\n"


async def test_reconnect_to_the_same_board_restores_the_document(tmp_path):
    board, session, _, _ = await connected(tmp_path)
    await session.open_file("code.py")
    session.update_text("kept\n")
    board.drop()
    await settle()
    assert session.state is SessionState.CONNECTED
    assert session.document.text == "kept\n" and session.document.dirty
    await session.save()
    assert board.files["/code.py"] == b"kept\n"


async def test_explicit_disconnect_closes_the_document_and_does_not_reconnect(tmp_path):
    board, session, _, _ = await connected(tmp_path)
    await session.open_file("code.py")
    connects = session.transport.connect_count
    await session.disconnect()
    await settle()
    assert session.state is SessionState.DISCONNECTED
    assert session.document is None
    assert board.connections == []
    assert session.transport.connect_count == connects


async def test_stop_scanning_returns_to_disconnected(tmp_path):
    board, session, _, _ = make(tmp_path)
    session.start_scanning()
    session.stop_scanning()
    assert session.state is SessionState.DISCONNECTED
    assert session.transport.scanning is False


async def test_timeout_abandons_the_link_and_reconnects(tmp_path):
    board, session, _, events = await connected(tmp_path)
    await session.open_file("code.py")
    session.update_text("kept through a timeout\n")
    board.silent = True
    with pytest.raises(TransferTimeout):
        await session.save()
    board.silent = False
    await settle(20)
    assert session.state is SessionState.CONNECTED
    assert (
        session.document.text == "kept through a timeout\n" and session.document.dirty
    )
    assert SessionState.CONNECTING in states(events)
    assert (
        len(board.connections) == 1
    )  # the untrusted link was closed, a fresh one opened
    await session.save()
    assert board.files["/code.py"] == b"kept through a timeout\n"


async def test_save_waits_for_the_save_in_flight_then_saves_the_newest_text(tmp_path):
    board, session, _, _ = await connected(tmp_path, free_space=4)
    await session.open_file("code.py")
    session.update_text("first\n")
    first = asyncio.get_running_loop().create_task(session.save())
    await asyncio.sleep(0)
    assert session.saving is True
    session.update_text("second\n")
    await session.save()  # must wait for the first save, then write the newer text
    await first
    assert board.files["/code.py"] == b"second\n"
    assert session.document.dirty is False and session.saving is False


async def test_save_raises_when_not_connected(tmp_path):
    board, session, _, _ = await connected(tmp_path)
    await session.open_file("code.py")
    session.update_text("edited while connected\n")

    async def failing_reconnect(device_id, timeout):
        raise ConnectTimeout(device_id)

    session.transport.reconnect = failing_reconnect
    board.drop()
    await settle()
    assert session.state is SessionState.SCANNING
    with pytest.raises(Disconnected):
        await session.save()
    assert session.document.text == "edited while connected\n"


async def test_save_on_a_clean_document_writes_nothing(tmp_path):
    board, session, _, _ = await connected(tmp_path)
    await session.open_file("code.py")
    before = len(board.requests)
    await session.save()
    assert len(board.requests) == before


async def test_connecting_to_a_different_board_closes_a_clean_document(tmp_path):
    board, session, _, _ = await connected(tmp_path)
    await session.open_file("code.py")

    async def failing_reconnect(device_id, timeout):
        raise ConnectTimeout(device_id)

    session.transport.reconnect = failing_reconnect
    board.drop()
    await settle()
    other = FakeBoard(
        {"/code.py": b"other board\n"}, name="OTHER", device_id="fake-board-0002"
    )
    session.transport = FakeTransport(other)
    await session.connect(other.device)
    assert (
        session.document is None
    )  # a clean file from board A must not be shown as board B's


async def test_settle_save_returns_once_no_save_is_in_flight(tmp_path):
    board, session, _, _ = await connected(tmp_path, free_space=4)
    await session.open_file("code.py")
    session.update_text("slow\n")
    task = asyncio.get_running_loop().create_task(session.save())
    await asyncio.sleep(0)
    assert session.saving is True
    await session.settle_save()
    assert session.saving is False
    await task


async def test_cancel_during_pairing_closes_the_link(tmp_path, monkeypatch):
    save(
        tmp_path / "last_board.json",
        RememberedBoard(id="fake-board-0001", name="CIRCUITPY"),
    )
    board, session, _, _ = make(tmp_path)

    async def hang(self, characteristic):
        await asyncio.sleep(3600)

    monkeypatch.setattr(FakeConnection, "read", hang)  # the version read never answers
    task = asyncio.get_running_loop().create_task(session.start())
    await settle()
    assert session.state is SessionState.CONNECTING and board.connections
    session.cancel_connect()
    await task
    await settle()
    assert session.state is SessionState.SCANNING
    assert board.connections == []  # the half-open link was closed, not leaked


async def test_timeout_during_the_first_listing_fails_the_connect_cleanly(tmp_path):
    board, session, _, _ = make(tmp_path, silent=True)
    with pytest.raises(TransferTimeout):
        await session.connect(board.device)
    await settle()
    assert session.state is SessionState.DISCONNECTED
    assert session.connection is None and session.client is None
    assert board.connections == []
    assert session.transport.connect_count == 1  # no recovery was started


async def test_drop_during_the_first_listing_is_handled_once(tmp_path):
    board, session, _, events = make(tmp_path, drop_after_requests=1)
    with pytest.raises(Disconnected):
        await session.connect(board.device)
    await settle()
    assert session.state is SessionState.DISCONNECTED
    assert session.transport.connect_count == 1
    assert not any(event == "error" for event, _ in events)


async def test_disconnect_waits_for_a_running_save(tmp_path):
    board, session, _, _ = await connected(tmp_path, free_space=4)
    await session.open_file("code.py")
    session.update_text("written in several packets\n")
    task = asyncio.get_running_loop().create_task(session.save())
    await asyncio.sleep(0)
    assert session.saving is True
    await session.disconnect()
    await task
    assert board.files["/code.py"] == b"written in several packets\n"
    assert board.connections == []


async def test_cancel_idle_autosave_stops_the_pending_write(tmp_path):
    board, session, sleep, _ = await connected(tmp_path)
    await session.open_file("code.py")
    session.update_text("declined later\n")
    await settle()
    assert sleep.requests == [60]
    session.cancel_idle_autosave()
    sleep.fire()
    await settle()
    assert board.files["/code.py"] == b"print('hi')\n"


async def test_scanning_keeps_circuitpython_boards_and_drops_the_rest(tmp_path):
    save(
        tmp_path / "last_board.json",
        RememberedBoard(id="remembered-id", name="Renamed"),
    )
    board, session, _, _ = make(tmp_path, advertises=False)
    session.start_scanning()
    await settle()
    session._on_found(
        Device(id="a", name="Anything", rssi=-40, services=frozenset({SERVICE_UUID}))
    )
    session._on_found(
        Device(id="b", name="CIRCUITPY5919", rssi=-40, services=frozenset())
    )
    session._on_found(
        Device(id="remembered-id", name="Renamed", rssi=-40, services=frozenset())
    )
    session._on_found(Device(id="c", name="Keyboard", rssi=-40, services=frozenset()))
    session._on_found(Device(id="d", name=None, rssi=-40, services=frozenset()))
    assert [device.id for device in session.boards] == ["a", "b", "remembered-id"]


async def test_drop_while_bluetooth_is_off_ends_disconnected_without_scanning(tmp_path):
    board, session, _, events = await connected(tmp_path)
    await session.open_file("code.py")
    session.update_text("kept\n")
    scans = session.transport.scan_count
    board.bluetooth_state = "off"
    board.drop()
    await settle()
    assert session.state is SessionState.DISCONNECTED
    error = next(payload for event, payload in events if event == "error")
    assert isinstance(error, BluetoothOff)
    assert isinstance(session.last_error, BluetoothOff)
    assert session.transport.scan_count == scans  # scanning cannot help while it is off
    assert session.document.text == "kept\n"


# --- the serial console ---------------------------------------------------------


async def test_attach_subscribes_to_the_console_before_the_listing(tmp_path):
    board, session, _, events = await connected(tmp_path)
    assert board.console_subscribed
    assert board.console_subscribed_at == 0  # before the first request, the listing
    reader = next(payload for event, payload in events if event == "console_attached")
    assert reader is session.console_reader
    assert isinstance(reader, asyncio.StreamReader)
    board.console(b"hi\n")
    await settle()
    assert await reader.read(10) == b"hi\n"


async def test_a_drop_ends_the_console_reader_and_the_reconnect_brings_a_new_one(
    tmp_path,
):
    board, session, _, events = await connected(tmp_path)
    reader = session.console_reader
    board.drop()
    await settle()
    assert await asyncio.wait_for(reader.read(), 1) == b""
    assert session.state is SessionState.CONNECTED
    assert session.console_reader is not None
    assert session.console_reader is not reader
    assert sum(1 for event, _ in events if event == "console_attached") == 2
    assert any(event == "link_lost" for event, _ in events)


async def test_disconnect_ends_the_console_reader_without_a_lost_event(tmp_path):
    board, session, _, events = await connected(tmp_path)
    reader = session.console_reader
    await session.disconnect()
    assert await asyncio.wait_for(reader.read(), 1) == b""
    assert session.console_reader is None
    assert not any(event == "link_lost" for event, _ in events)


async def test_a_board_without_a_console_still_connects(tmp_path):
    board, session, _, events = make(tmp_path, serial=False)
    await session.connect(board.device)
    assert session.state is SessionState.CONNECTED
    assert [entry.name for entry in session.files][0] == "code.py"
    assert session.console_reader is None
    assert not any(event == "console_attached" for event, _ in events)


async def test_late_bytes_after_the_end_are_ignored(tmp_path):
    reader = ConsoleReader()
    reader.feed(b"early")
    reader.end()
    reader.feed(b"late")  # a notification can trail the disconnect that ended the link
    assert await reader.read(100) == b"early"
    assert await reader.read(100) == b""


async def test_connected_board_id_follows_the_link(tmp_path):
    board, session, _, _ = make(tmp_path)
    assert session.connected_board_id is None
    await session.connect(board.device)
    assert session.connected_board_id == board.device.id
    await session.disconnect()
    assert session.connected_board_id is None
