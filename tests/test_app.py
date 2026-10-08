from pyscribble.preferences import RememberedBoard, save
from pyscribble.session import SessionState
from pyscribble.ui import messages


def titles(detailed_list):
    return [row.title for row in detailed_list.data]


def subtitles(detailed_list):
    return [row.subtitle for row in detailed_list.data]


def index_of(detailed_list, title):
    return next(i for i, row in enumerate(detailed_list.data) if row.title == title)


async def test_startup_shows_the_connect_screen_and_scans(make_app, settled):
    board, app = make_app()
    assert app.main_window.content is app.connect_screen.widget
    await app.start_session()
    await settled()
    assert app.session.state is SessionState.SCANNING
    assert titles(app.connect_screen.boards) == ["CIRCUITPY"]
    assert app.connect_screen.status.text == "Tap your board to connect."


async def test_selecting_a_board_connects_and_shows_the_files(make_app, settled):
    board, app = make_app()
    await app.start_session()
    await settled()
    app.connect_screen.boards._impl.simulate_selection(0)
    await settled()
    assert app.session.state is SessionState.CONNECTED
    assert app.main_window.content is app.files_screen.widget
    assert titles(app.files_screen.files) == [
        "code.py",
        "boot.py",
        "latin1.py",
        "settings.toml",
    ]
    assert subtitles(app.files_screen.files)[0] == "12 B"
    assert app.files_screen.bar.title.text == "CIRCUITPY"


async def test_remembered_board_is_marked_in_the_list(make_app, settled, tmp_path):
    save(
        tmp_path / "last_board.json",
        RememberedBoard(id="fake-board-0001", name="CIRCUITPY"),
    )
    board, app = make_app(advertises=True)
    app.session.transport.reconnect = _refuse
    await app.start_session()
    await settled()
    assert subtitles(app.connect_screen.boards) == ["Last used"]


async def _refuse(device_id, timeout):
    from pyscribble.ble.transport import ConnectTimeout

    raise ConnectTimeout(device_id)


async def test_remembered_board_reconnects_quietly(make_app, settled, tmp_path):
    save(
        tmp_path / "last_board.json",
        RememberedBoard(id="fake-board-0001", name="CIRCUITPY"),
    )
    board, app = make_app()
    await app.start_session()
    await settled()
    assert app.main_window.content is app.files_screen.widget
    assert app.session.transport.scan_count == 0


async def test_choose_a_different_board_cancels_the_quiet_reconnect(
    make_app, settled, tmp_path
):
    save(
        tmp_path / "last_board.json",
        RememberedBoard(id="fake-board-0001", name="CIRCUITPY"),
    )
    board, app = make_app()

    async def slow(device_id, timeout):
        import asyncio

        await asyncio.sleep(3600)

    app.session.transport.reconnect = slow
    task = app.loop.create_task(app.start_session())
    await settled()
    assert app.connect_screen.status.text == "Reconnecting to CIRCUITPY…"
    app.connect_screen.choose._impl.simulate_press()
    await task
    await settled()
    assert app.session.state is SessionState.SCANNING
    assert titles(app.connect_screen.boards) == ["CIRCUITPY"]


async def test_bluetooth_off_replaces_the_list_with_one_sentence(make_app, settled):
    board, app = make_app(bluetooth_state="off")
    await app.start_session()
    assert app.connect_screen.status.text == messages.BLUETOOTH_OFF
    board.bluetooth_state = "on"
    app.connect_screen.retry._impl.simulate_press()
    await settled()
    assert app.session.state is SessionState.SCANNING


async def test_bluetooth_unauthorized_sentence(make_app):
    board, app = make_app(bluetooth_state="unauthorized")
    await app.start_session()
    assert app.connect_screen.status.text == messages.BLUETOOTH_UNAUTHORIZED


async def test_pairing_refusal_shows_instructions_and_retry_works(make_app, settled):
    board, app = make_app(refuse_pairing=True)
    await app.start_session()
    await settled()
    app.connect_screen.boards._impl.simulate_selection(0)
    await settled()
    assert app.main_window.content is app.connect_screen.widget
    assert app.connect_screen.status.text == messages.PAIRING_FAILED
    board.refuse_pairing = False
    app.connect_screen.retry._impl.simulate_press()
    await settled()
    assert app.main_window.content is app.files_screen.widget


async def test_old_firmware_sentence(make_app, settled):
    board, app = make_app(version=3)
    await app.start_session()
    await settled()
    app.connect_screen.boards._impl.simulate_selection(0)
    await settled()
    assert app.connect_screen.status.text == messages.OLD_FIRMWARE


async def test_no_boards_promotes_the_pairing_instructions(
    make_app, settled, monkeypatch
):
    monkeypatch.setattr("pyscribble.ui.connect.SCAN_HINT_SECONDS", 0)
    board, app = make_app(advertises=False)
    await app.start_session()
    await settled(20)
    assert app.connect_screen.status.text == messages.NO_BOARDS_YET
    assert app.connect_screen.instructions in app.connect_screen.body.children


async def test_refresh_relists_the_board(make_app, settled):
    board, app = make_app()
    await app.start_session()
    await settled()
    app.connect_screen.boards._impl.simulate_selection(0)
    await settled()
    board.files["/new.py"] = b"# new\n"
    app.files_screen.refresh_button._impl.simulate_press()
    await settled()
    assert "new.py" in titles(app.files_screen.files)


async def test_disconnect_returns_to_the_connect_screen(make_app, settled):
    board, app = make_app()
    await app.start_session()
    await settled()
    app.connect_screen.boards._impl.simulate_selection(0)
    await settled()
    app.files_screen.disconnect_button._impl.simulate_press()
    await settled()
    assert app.main_window.content is app.connect_screen.widget
    assert app.session.state is SessionState.SCANNING


async def test_tapping_a_file_opens_it_in_the_session(make_app, settled):
    board, app = make_app()
    await app.start_session()
    await settled()
    app.connect_screen.boards._impl.simulate_selection(0)
    await settled()
    app.files_screen.files._impl.simulate_selection(0)
    await settled()
    assert app.session.document is not None and app.session.document.name == "code.py"


async def test_tapping_a_non_text_file_reports_it(make_app, settled):
    board, app = make_app()
    await app.start_session()
    await settled()
    app.connect_screen.boards._impl.simulate_selection(0)
    await settled()
    app.files_screen.files._impl.simulate_selection(
        index_of(app.files_screen.files, "latin1.py")
    )
    await settled()
    assert app.files_screen.status.text == "latin1.py isn't a text file."
    assert app.session.document is None


async def test_missing_file_refreshes_the_list(make_app, settled):
    board, app = make_app()
    await app.start_session()
    await settled()
    app.connect_screen.boards._impl.simulate_selection(0)
    await settled()
    del board.files["/boot.py"]
    app.files_screen.files._impl.simulate_selection(
        index_of(app.files_screen.files, "boot.py")
    )
    await settled()
    assert app.files_screen.status.text == "boot.py is no longer on the board."
    assert "boot.py" not in titles(app.files_screen.files)


async def test_dropped_connection_reconnects_quietly_and_stays_on_files(
    make_app, settled
):
    board, app = make_app()
    await app.start_session()
    await settled()
    app.connect_screen.boards._impl.simulate_selection(0)
    await settled()
    board.drop()
    await settled()
    assert app.session.state is SessionState.CONNECTED
    assert app.main_window.content is app.files_screen.widget


async def test_lost_connection_returns_to_connect_with_the_sentence(make_app, settled):
    board, app = make_app()
    await app.start_session()
    await settled()
    app.connect_screen.boards._impl.simulate_selection(0)
    await settled()
    app.session.transport.reconnect = _refuse
    board.drop()
    await settled()
    assert app.main_window.content is app.connect_screen.widget
    assert (
        app.connect_screen.status.text
        == "Connection to CIRCUITPY was lost. Your changes are kept."
    )
    assert app.session.state is SessionState.SCANNING


def test_describe_maps_every_error_to_its_sentence():
    from pyscribble.ble.transport import (
        BluetoothOff,
        BluetoothUnauthorized,
        ConnectTimeout,
        Disconnected,
        PairingFailed,
    )
    from pyscribble.protocol.client import (
        FileNotFound,
        ProtocolError,
        ReadOnlyFilesystem,
        TransferTimeout,
        UnsupportedVersion,
    )
    from pyscribble.session import DroppedConnection, NotTextFile

    assert messages.describe(BluetoothOff()) == messages.BLUETOOTH_OFF
    assert messages.describe(BluetoothUnauthorized()) == messages.BLUETOOTH_UNAUTHORIZED
    assert messages.describe(ConnectTimeout("x")) == messages.CONNECT_FAILED
    assert messages.describe(PairingFailed()) == messages.PAIRING_FAILED
    assert messages.describe(UnsupportedVersion(3)) == messages.OLD_FIRMWARE
    assert messages.describe(ReadOnlyFilesystem("/code.py")) == messages.READ_ONLY
    assert (
        messages.describe(FileNotFound("/x"), name="x.py")
        == "x.py is no longer on the board."
    )
    assert messages.describe(NotTextFile("x.py")) == "x.py isn't a text file."
    assert messages.describe(TransferTimeout("t")) == messages.SOMETHING_WRONG
    assert messages.describe(ProtocolError("p")) == messages.SOMETHING_WRONG
    assert messages.describe(Disconnected()) == messages.DISCONNECTED_CHANGES_KEPT
    assert (
        messages.describe(DroppedConnection("CIRCUITPY"))
        == "Connection to CIRCUITPY was lost. Your changes are kept."
    )
    assert messages.describe(RuntimeError("boom")) == "boom"
    assert messages.is_known(ReadOnlyFilesystem("/code.py")) is True
    assert messages.is_known(ProtocolError("p")) is True
    assert messages.is_known(RuntimeError("boom")) is False
