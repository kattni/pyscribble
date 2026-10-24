import asyncio

import pytest
from toga.style.pack import NONE, PACK

from pyscribble.app import PyScribBLE
from pyscribble.ble.fake import FakeBoard
from pyscribble.preferences import RememberedBoard, save
from pyscribble.session import SessionState
from pyscribble.ui import messages


def plain(text):
    return text.replace("\n", " ")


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
    assert plain(app.connect_screen.status.text) == "Tap your board to connect."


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
    assert plain(app.connect_screen.status.text) == "Reconnecting to CIRCUITPY…"
    app.connect_screen.choose._impl.simulate_press()
    await task
    await settled()
    assert app.session.state is SessionState.SCANNING
    assert titles(app.connect_screen.boards) == ["CIRCUITPY"]


async def test_bluetooth_off_replaces_the_list_with_one_sentence(make_app, settled):
    board, app = make_app(bluetooth_state="off")
    await app.start_session()
    assert plain(app.connect_screen.status.text) == messages.BLUETOOTH_OFF
    board.bluetooth_state = "on"
    app.connect_screen.retry._impl.simulate_press()
    await settled()
    assert app.session.state is SessionState.SCANNING


async def test_bluetooth_unauthorized_sentence(make_app):
    board, app = make_app(bluetooth_state="unauthorized")
    await app.start_session()
    assert plain(app.connect_screen.status.text) == messages.BLUETOOTH_UNAUTHORIZED


async def test_pairing_refusal_explains_and_keeps_the_list(make_app, settled):
    board, app = make_app(refuse_pairing=True)
    await app.start_session()
    await settled()
    app.connect_screen.boards._impl.simulate_selection(0)
    await settled()
    assert app.main_window.content is app.connect_screen.widget
    assert plain(app.connect_screen.status.text) == messages.PAIRING_FAILED
    assert app.session.state is SessionState.SCANNING  # scanning resumed: no dead end
    assert app.connect_screen.boards in app.connect_screen.body.children
    board.refuse_pairing = False
    app.connect_screen.boards._impl.simulate_selection(0)  # tapping again is the retry
    await settled()
    assert app.main_window.content is app.files_screen.widget


async def test_old_firmware_sentence(make_app, settled):
    board, app = make_app(version=3)
    await app.start_session()
    await settled()
    app.connect_screen.boards._impl.simulate_selection(0)
    await settled()
    assert plain(app.connect_screen.status.text) == messages.OLD_FIRMWARE


async def test_no_boards_promotes_the_pairing_instructions(
    make_app, settled, monkeypatch
):
    monkeypatch.setattr("pyscribble.ui.connect.SCAN_HINT_SECONDS", 0)
    board, app = make_app(advertises=False)
    await app.start_session()
    await settled(20)
    assert plain(app.connect_screen.status.text) == messages.NO_BOARDS_YET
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
    assert plain(app.files_screen.status.text) == "latin1.py isn't a text file."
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
    assert plain(app.files_screen.status.text) == "boot.py is no longer on the board."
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
        plain(app.connect_screen.status.text)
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
    from pyscribble.ble.transport import BluetoothError, ServiceNotFound
    from pyscribble.protocol.client import FileTransferError

    assert messages.describe(ServiceNotFound("no service")) == messages.OLD_FIRMWARE
    assert messages.describe(BluetoothError("odd")) == messages.CONNECT_FAILED
    assert (
        messages.describe(FileTransferError("status 0x02")) == messages.SOMETHING_WRONG
    )
    assert messages.wrap("a" * 60) == "a" * 60  # a long name is never split mid-word


async def open_code_py(make_app, settled, **board_kwargs):
    board, app = make_app(**board_kwargs)
    await app.start_session()
    await settled()
    app.connect_screen.boards._impl.simulate_selection(0)
    await settled()
    app.files_screen.files._impl.simulate_selection(0)
    await settled()
    return board, app


def type_text(app, text):
    app.editor_screen.editor.value = text
    app.editor_screen.editor._impl.simulate_change()


async def test_opening_a_file_shows_the_editor_with_highlighting(make_app, settled):
    board, app = await open_code_py(make_app, settled)
    assert app.main_window.content is app.editor_screen.widget
    assert app.editor_screen.editor.value == "print('hi')\n"
    assert app.editor_screen.editor.language == "python"
    assert app.editor_screen.editor.show_line_numbers is True
    assert app.editor_screen.bar.title.text == "code.py"
    assert app.editor_screen.save_button.enabled is False
    assert plain(app.editor_screen.status.text) == ""


async def test_the_editor_file_name_sits_above_its_buttons(make_app, settled):
    board, app = await open_code_py(make_app, settled)
    bar = app.editor_screen.bar
    assert bar.widget.children == [bar.title, bar.controls]
    # Nothing between the buttons, so every gap between them is the same.
    assert bar.controls.children == [
        app.editor_screen.back,
        app.console_pane.toggle,
        app.editor_screen.reload_button,
        app.editor_screen.save_button,
    ]


async def test_settings_toml_gets_the_toml_language(make_app, settled):
    board, app = make_app()
    await app.start_session()
    await settled()
    app.connect_screen.boards._impl.simulate_selection(0)
    await settled()
    app.files_screen.files._impl.simulate_selection(
        index_of(app.files_screen.files, "settings.toml")
    )
    await settled()
    assert app.editor_screen.editor.language == "toml"


async def test_typing_marks_dirty_and_enables_save(make_app, settled):
    board, app = await open_code_py(make_app, settled)
    type_text(app, "print('edited')\n")
    assert app.session.document.dirty is True
    assert app.editor_screen.bar.title.text == "code.py •"
    assert app.editor_screen.save_button.enabled is True
    assert plain(app.editor_screen.status.text) == "Unsaved changes"


async def test_save_button_writes_and_reports_saved(make_app, settled):
    board, app = await open_code_py(make_app, settled)
    type_text(app, "print('edited')\n")
    app.editor_screen.save_button._impl.simulate_press()
    await settled()
    assert board.files["/code.py"] == b"print('edited')\n"
    assert plain(app.editor_screen.status.text) == "Saved"
    assert app.editor_screen.save_button.enabled is False
    assert app.editor_screen.bar.title.text == "code.py"


async def test_save_command_has_the_standard_shortcut(make_app, settled):
    import toga

    board, app = await open_code_py(make_app, settled)
    type_text(app, "x = 1\n")
    command = next(
        c for c in app.commands if isinstance(c, toga.Command) and c.text == "Save"
    )
    assert command.shortcut == toga.Key.MOD_1 + "s"
    command.action()
    await settled()
    assert board.files["/code.py"] == b"x = 1\n"


async def test_reload_with_a_dirty_document_asks_first(make_app, settled):
    board, app = await open_code_py(make_app, settled)
    type_text(app, "mine\n")
    board.files["/code.py"] = b"theirs\n"
    app.main_window._impl.dialog_responses = {"ConfirmDialog": [False, True]}
    app.editor_screen.reload_button._impl.simulate_press()
    await settled()
    assert app.editor_screen.editor.value == "mine\n"
    app.editor_screen.reload_button._impl.simulate_press()
    await settled()
    assert app.editor_screen.editor.value == "theirs\n"
    assert app.session.document.dirty is False


async def test_back_keeps_the_document_and_marks_it_in_the_list(make_app, settled):
    board, app = await open_code_py(make_app, settled)
    type_text(app, "kept\n")
    app.editor_screen.back._impl.simulate_press()
    await settled()
    assert app.main_window.content is app.files_screen.widget
    assert subtitles(app.files_screen.files)[0] == "Unsaved changes"
    app.files_screen.files._impl.simulate_selection(0)
    await settled()
    assert app.main_window.content is app.editor_screen.widget
    assert app.editor_screen.editor.value == "kept\n"  # not re-read from the board


async def test_opening_another_file_asks_to_save(make_app, settled):
    board, app = await open_code_py(make_app, settled)
    type_text(app, "saved on the way out\n")
    app.editor_screen.back._impl.simulate_press()
    app.main_window._impl.dialog_responses = {"QuestionDialog": [True]}
    app.files_screen.files._impl.simulate_selection(
        index_of(app.files_screen.files, "boot.py")
    )
    await settled()
    assert board.files["/code.py"] == b"saved on the way out\n"
    assert app.session.document.name == "boot.py"
    assert app.editor_screen.editor.value == "# boot\n"


async def test_opening_another_file_can_discard(make_app, settled):
    board, app = await open_code_py(make_app, settled)
    type_text(app, "thrown away\n")
    app.editor_screen.back._impl.simulate_press()
    app.main_window._impl.dialog_responses = {"QuestionDialog": [False]}
    app.files_screen.files._impl.simulate_selection(
        index_of(app.files_screen.files, "boot.py")
    )
    await settled()
    assert board.files["/code.py"] == b"print('hi')\n"
    assert app.session.document.name == "boot.py"


async def test_disconnect_with_a_dirty_document_asks_to_save(make_app, settled):
    board, app = await open_code_py(make_app, settled)
    type_text(app, "before leaving\n")
    app.editor_screen.back._impl.simulate_press()
    app.main_window._impl.dialog_responses = {"QuestionDialog": [True]}
    app.files_screen.disconnect_button._impl.simulate_press()
    await settled()
    assert board.files["/code.py"] == b"before leaving\n"
    assert app.main_window.content is app.connect_screen.widget
    assert app.session.document is None


async def test_quitting_clean_needs_no_prompt(make_app, settled):
    board, app = await open_code_py(make_app, settled)
    assert await PyScribBLE.on_exit(app) is True


async def test_quitting_dirty_asks_and_saves(make_app, settled):
    board, app = await open_code_py(make_app, settled)
    type_text(app, "last words\n")
    app.main_window._impl.dialog_responses = {"QuestionDialog": [True]}
    assert await PyScribBLE.on_exit(app) is True
    assert board.files["/code.py"] == b"last words\n"


async def test_quitting_dirty_can_discard(make_app, settled):
    board, app = await open_code_py(make_app, settled)
    type_text(app, "gone\n")
    app.main_window._impl.dialog_responses = {"QuestionDialog": [False]}
    assert await PyScribBLE.on_exit(app) is True
    assert board.files["/code.py"] == b"print('hi')\n"


async def test_quitting_dirty_while_disconnected_offers_discard_only(make_app, settled):
    board, app = await open_code_py(make_app, settled)
    type_text(app, "offline\n")
    app.session.transport.reconnect = _refuse
    board.drop()
    await settled()
    app.main_window._impl.dialog_responses = {"ConfirmDialog": [False, True]}
    assert await PyScribBLE.on_exit(app) is False
    assert await PyScribBLE.on_exit(app) is True


async def test_failed_save_on_quit_keeps_the_app_open(make_app, settled):
    board, app = await open_code_py(make_app, settled)
    type_text(app, "cannot write\n")
    board.read_only = True
    app.main_window._impl.dialog_responses = {"QuestionDialog": [True]}
    assert await PyScribBLE.on_exit(app) is False
    assert plain(app.editor_screen.status.text) == messages.READ_ONLY


async def test_read_only_save_keeps_dirty_and_explains(make_app, settled):
    board, app = await open_code_py(make_app, settled, read_only=True)
    type_text(app, "nope\n")
    app.editor_screen.save_button._impl.simulate_press()
    await settled()
    assert plain(app.editor_screen.status.text) == messages.READ_ONLY
    assert app.session.document.dirty is True
    assert app.editor_screen.save_button.enabled is True


async def test_drop_while_editing_shows_reconnecting_then_recovers(make_app, settled):
    board, app = await open_code_py(make_app, settled)
    type_text(app, "mid-edit\n")
    seen = []
    original = app.editor_screen.render

    def spy():
        original()
        seen.append(app.editor_screen.status.text)

    app.editor_screen.render = spy
    board.drop()
    await settled()
    assert "Reconnecting to CIRCUITPY…" in seen
    assert app.main_window.content is app.editor_screen.widget
    assert plain(app.editor_screen.status.text) == "Unsaved changes"
    assert app.editor_screen.save_button.enabled is True


async def test_lost_connection_keeps_edits_through_a_manual_reconnect(
    make_app, settled
):
    board, app = await open_code_py(make_app, settled)
    type_text(app, "survives\n")
    real_reconnect = app.session.transport.reconnect
    app.session.transport.reconnect = _refuse
    board.drop()
    await settled()
    assert app.main_window.content is app.connect_screen.widget
    app.session.transport.reconnect = real_reconnect
    app.connect_screen.boards._impl.simulate_selection(0)
    await settled()
    assert app.main_window.content is app.files_screen.widget
    assert subtitles(app.files_screen.files)[0] == "Unsaved changes"
    app.files_screen.files._impl.simulate_selection(0)
    await settled()
    assert app.editor_screen.editor.value == "survives\n"
    app.editor_screen.save_button._impl.simulate_press()
    await settled()
    assert board.files["/code.py"] == b"survives\n"


async def test_connecting_to_a_different_board_with_edits_asks_to_discard(
    make_app, settled
):
    from pyscribble.ble.fake import FakeBoard, FakeTransport

    board, app = await open_code_py(make_app, settled)
    type_text(app, "edits\n")
    app.session.transport.reconnect = _refuse
    board.drop()
    await settled()
    other = FakeBoard(
        {"/code.py": b"other board\n"}, name="OTHER", device_id="fake-board-0002"
    )
    app.session.transport = FakeTransport(other)
    app.session.start_scanning()
    await settled()
    app.main_window._impl.dialog_responses = {"ConfirmDialog": [False, True]}
    app.connect_screen.boards._impl.simulate_selection(0)
    await settled()
    assert app.session.document is not None  # cancelled: edits kept
    app.connect_screen.boards._impl.simulate_selection(0)
    await settled()
    assert app.session.document is None
    assert app.session.state is SessionState.CONNECTED


async def test_tapping_the_same_name_on_another_board_reads_that_board(
    make_app, settled
):
    from pyscribble.ble.fake import FakeBoard, FakeTransport

    board, app = await open_code_py(make_app, settled)
    app.session.transport.reconnect = _refuse
    board.drop()
    await settled()
    other = FakeBoard(
        {"/code.py": b"other board\n"}, name="OTHER", device_id="fake-board-0002"
    )
    app.session.transport = FakeTransport(other)
    app.session.start_scanning()
    await settled()
    app.connect_screen.boards._impl.simulate_selection(0)
    await settled()
    assert app.main_window.content is app.files_screen.widget
    app.files_screen.files._impl.simulate_selection(0)
    await settled()
    assert app.editor_screen.editor.value == "other board\n"
    assert board.files["/code.py"] == b"print('hi')\n"


async def test_quitting_with_a_save_in_flight_waits_for_it(make_app, settled):
    board, app = await open_code_py(make_app, settled, free_space=4)
    type_text(app, "long enough to take several packets\n")
    app.loop.create_task(app.editor_screen.save())
    await asyncio.sleep(0)
    assert app.session.saving is True
    app.main_window._impl.dialog_responses = {"QuestionDialog": [True]}
    assert await PyScribBLE.on_exit(app) is True
    assert app.session.saving is False
    assert board.files["/code.py"] == b"long enough to take several packets\n"


async def test_failed_save_on_quit_from_the_files_screen_shows_the_editor(
    make_app, settled
):
    board, app = await open_code_py(make_app, settled)
    type_text(app, "cannot write\n")
    app.editor_screen.back._impl.simulate_press()
    board.read_only = True
    app.main_window._impl.dialog_responses = {"QuestionDialog": [True]}
    assert await PyScribBLE.on_exit(app) is False
    assert app.main_window.content is app.editor_screen.widget
    assert plain(app.editor_screen.status.text) == messages.READ_ONLY


async def test_save_command_on_a_clean_document_writes_nothing(make_app, settled):
    import toga

    board, app = await open_code_py(make_app, settled)
    before = len(board.requests)
    command = next(
        c for c in app.commands if isinstance(c, toga.Command) and c.text == "Save"
    )
    command.action()
    await settled()
    assert len(board.requests) == before


async def test_discard_prompt_while_disconnected_closes_the_document(make_app, settled):
    board, app = await open_code_py(make_app, settled)
    type_text(app, "edited\n")
    app.session.transport.reconnect = _refuse
    board.drop()
    await settled()
    app.main_window._impl.dialog_responses = {"ConfirmDialog": [True]}
    assert await app.resolve_unsaved_changes() is True
    assert app.session.document is None


async def test_unexpected_connect_error_shows_a_dialog_and_resumes_scanning(
    make_app, settled
):
    board, app = make_app()
    await app.start_session()
    await settled()

    async def broken(device, timeout):
        raise RuntimeError("boom")

    app.session.transport.connect = broken
    app.main_window._impl.dialog_responses = {"ErrorDialog": [None]}
    app.connect_screen.boards._impl.simulate_selection(0)
    await settled()
    assert app.session.state is SessionState.SCANNING
    assert app.connect_screen.boards in app.connect_screen.body.children
    assert app.main_window._impl.dialog_responses == {
        "ErrorDialog": []
    }  # the dialog was shown


async def test_bluetooth_off_during_connect_keeps_retry(make_app, settled):
    from pyscribble.ble.transport import BluetoothOff

    board, app = make_app()
    await app.start_session()
    await settled()

    async def off(device, timeout):
        raise BluetoothOff()

    app.session.transport.connect = off
    app.connect_screen.boards._impl.simulate_selection(0)
    await settled()
    assert plain(app.connect_screen.status.text) == messages.BLUETOOTH_OFF
    assert app.connect_screen.retry in app.connect_screen.body.children
    assert app.session.state is SessionState.DISCONNECTED


async def test_unexpected_refresh_error_shows_a_dialog(make_app, settled):
    board, app = await open_code_py(make_app, settled)
    app.editor_screen.back._impl.simulate_press()

    async def broken():
        raise RuntimeError("boom")

    app.session.refresh_files = broken
    app.main_window._impl.dialog_responses = {"ErrorDialog": [None]}
    app.files_screen.refresh_button._impl.simulate_press()
    await settled()
    assert app.main_window._impl.dialog_responses == {"ErrorDialog": []}


async def test_unexpected_start_error_shows_a_dialog(make_app, settled):
    board, app = make_app()

    async def broken():
        raise RuntimeError("boom")

    app.session.start = broken
    app.main_window._impl.dialog_responses = {"ErrorDialog": [None]}
    await app.start_session()
    await settled()
    assert app.main_window._impl.dialog_responses == {"ErrorDialog": []}


async def test_quit_after_no_waits_for_a_save_started_during_the_prompt(
    make_app, settled
):
    board, app = await open_code_py(make_app, settled, free_space=4)
    type_text(app, "written while the prompt was open\n")

    async def dialog_that_sees_an_autosave_start(dialog):
        app.loop.create_task(
            app.session.save()
        )  # the idle timer fires under the prompt
        await asyncio.sleep(0)
        assert app.session.saving is True
        return False  # the user answers No

    app.main_window.dialog = dialog_that_sees_an_autosave_start
    assert await PyScribBLE.on_exit(app) is True
    assert app.session.saving is False
    assert (
        board.files["/code.py"] == b"written while the prompt was open\n"
    )  # never half-written


async def test_save_command_while_reconnecting_does_nothing(make_app, settled):
    board, app = await open_code_py(make_app, settled)
    type_text(app, "edited\n")

    async def slow(device_id, timeout):
        await asyncio.sleep(3600)

    app.session.transport.reconnect = slow
    board.drop()
    await settled()
    assert app.session.reconnecting is True
    import toga

    command = next(
        c for c in app.commands if isinstance(c, toga.Command) and c.text == "Save"
    )
    command.action()
    await settled()
    assert app.editor_screen.note == ""  # no "Disconnected" note left behind for later
    assert plain(app.editor_screen.status.text) == "Reconnecting to CIRCUITPY…"
    app.session.cancel_connect()
    await settled()


async def test_reload_prompt_holds_the_idle_autosave(make_app, settled):
    board, app = await open_code_py(make_app, settled)
    type_text(app, "about to be discarded\n")
    await settled()
    assert app.session.idle_autosave_armed is True
    seen = {}

    async def confirm_discard(dialog):
        seen["armed_under_prompt"] = app.session.idle_autosave_armed
        return True

    app.main_window.dialog = confirm_discard
    app.editor_screen.reload_button._impl.simulate_press()
    await settled()
    assert (
        seen["armed_under_prompt"] is False
    )  # the timer cannot write the edits being discarded
    assert app.editor_screen.editor.value == "print('hi')\n"
    assert board.files["/code.py"] == b"print('hi')\n"


async def test_disconnected_quit_prompt_holds_the_idle_autosave(make_app, settled):
    board, app = await open_code_py(make_app, settled)

    async def slow(device_id, timeout):
        await asyncio.sleep(3600)

    app.session.transport.reconnect = slow
    board.drop()
    await settled()
    type_text(app, "typed during the quiet reconnect\n")  # arms the idle timer
    await settled()
    assert app.session.idle_autosave_armed is True
    seen = {}

    async def confirm_quit(dialog):
        seen["armed_under_prompt"] = app.session.idle_autosave_armed
        return True

    app.main_window.dialog = confirm_quit
    assert await PyScribBLE.on_exit(app) is True
    assert seen["armed_under_prompt"] is False
    assert app.session.saving is False
    app.session.cancel_connect()
    await settled()


async def test_bluetooth_off_while_editing_shows_the_sentence_with_retry(
    make_app, settled
):
    board, app = await open_code_py(make_app, settled)
    type_text(app, "kept\n")
    board.bluetooth_state = "off"
    board.drop()
    await settled()
    assert app.main_window.content is app.connect_screen.widget
    assert plain(app.connect_screen.status.text) == messages.BLUETOOTH_OFF
    assert app.connect_screen.retry in app.connect_screen.body.children
    assert app.session.document is not None
    assert app.session.document.text == "kept\n"

    board.bluetooth_state = "on"
    app.connect_screen.retry._impl.simulate_press()
    await settled()
    assert app.session.state is SessionState.CONNECTED
    assert app.main_window.content is app.files_screen.widget
    assert app.session.document.text == "kept\n"


async def test_drop_during_connect_shows_the_connect_failed_sentence(make_app, settled):
    board, app = make_app(drop_after_requests=1)
    await app.start_session()
    await settled()
    app.connect_screen.boards._impl.simulate_selection(0)
    await settled()
    assert plain(app.connect_screen.status.text) == messages.CONNECT_FAILED
    assert app.session.state is SessionState.SCANNING
    assert app.connect_screen.boards in app.connect_screen.body.children


def test_describe_names_the_remedy_for_a_lost_bond():
    from pyscribble.ble.transport import BondLost, PairingFailed

    assert messages.describe(BondLost()) == messages.BOND_LOST
    assert messages.describe(PairingFailed()) == messages.PAIRING_FAILED


# --- the console pane -----------------------------------------------------------


async def test_console_pane_is_hidden_until_summoned(make_app, settled):
    board, app = await open_code_py(make_app, settled)
    pane = app.console_pane
    assert pane.widget.style.display == NONE
    assert pane.toggle.text == "Console"
    assert pane.toggle in app.editor_screen.bar.controls.children
    assert pane.widget in app.editor_screen.widget.children
    assert pane.console.placeholder == "Nothing from the board yet."
    pane.toggle._impl.simulate_press()
    assert pane.widget.style.display == PACK
    assert pane.toggle.text == "Hide console"
    pane.toggle._impl.simulate_press()
    assert pane.widget.style.display == NONE
    assert pane.toggle.text == "Console"


async def test_board_output_marks_the_toggle_while_hidden(make_app, settled):
    board, app = await open_code_py(make_app, settled)
    pane = app.console_pane
    board.console(b"hello from code.py\r\n")
    await settled()
    pane.console.flush()
    assert pane.console.value == "hello from code.py\n"
    assert pane.toggle.text == "Console •"
    pane.toggle._impl.simulate_press()
    assert pane.toggle.text == "Hide console"
    assert pane.console._impl.shadow == "hello from code.py\n"
    pane.toggle._impl.simulate_press()
    assert pane.toggle.text == "Console"  # seen: no dot


async def test_output_while_shown_leaves_no_dot(make_app, settled):
    board, app = await open_code_py(make_app, settled)
    pane = app.console_pane
    pane.toggle._impl.simulate_press()
    board.console(b"visible\n")
    await settled()
    pane.console.flush()
    assert pane.toggle.text == "Hide console"
    pane.toggle._impl.simulate_press()
    assert pane.toggle.text == "Console"


async def test_clear_button_empties_the_console(make_app, settled):
    board, app = await open_code_py(make_app, settled)
    pane = app.console_pane
    board.console(b"gone soon\n")
    await settled()
    pane.console.flush()
    pane.clear_button._impl.simulate_press()
    assert pane.console.value == ""
    assert pane.console._impl.shadow == ""
    board.console(b"still works\n")
    await settled()
    pane.console.flush()
    assert pane.console.value == "still works\n"


async def test_scrollback_and_visibility_survive_a_change_of_file(make_app, settled):
    board, app = await open_code_py(make_app, settled)
    pane = app.console_pane
    pane.toggle._impl.simulate_press()
    board.console(b"kept\n")
    await settled()
    pane.console.flush()
    app.editor_screen.back._impl.simulate_press()
    await settled()
    app.files_screen.files._impl.simulate_selection(
        index_of(app.files_screen.files, "settings.toml")
    )
    await settled()
    assert app.main_window.content is app.editor_screen.widget
    assert pane.console.value == "kept\n"
    assert pane.widget.style.display == PACK
    assert pane.toggle.text == "Hide console"


async def test_output_while_on_the_files_screen_marks_the_toggle(make_app, settled):
    board, app = await open_code_py(make_app, settled)
    pane = app.console_pane
    app.editor_screen.back._impl.simulate_press()
    await settled()
    board.console(b"while away\n")
    await settled()
    pane.console.flush()
    assert pane.toggle.text == "Console •"
    app.files_screen.files._impl.simulate_selection(0)
    await settled()
    assert app.main_window.content is app.editor_screen.widget
    assert pane.toggle.text == "Console •"


async def test_a_board_without_a_console_shows_the_placeholder(make_app, settled):
    board, app = await open_code_py(make_app, settled, serial=False)
    pane = app.console_pane
    assert app.session.state is SessionState.CONNECTED
    assert app.session.console_reader is None
    assert pane.console.value == ""
    assert pane.console.placeholder == "Nothing from the board yet."
    assert pane.toggle.text == "Console"


async def test_lost_and_reconnected_markers(make_app, settled):
    board, app = await open_code_py(make_app, settled)
    pane = app.console_pane
    board.console(b"before")  # an unfinished line: the marker must start a new one
    await settled()
    board.drop()
    await settled()
    assert app.session.state is SessionState.CONNECTED
    board.console(b"after\n")
    await settled()
    pane.console.flush()
    assert pane.console.value == "before\nConnection lost.\nReconnected.\nafter\n"
    assert pane.console._impl.shadow == pane.console.value


async def test_an_explicit_disconnect_writes_no_marker(make_app, settled):
    board, app = await open_code_py(make_app, settled)
    pane = app.console_pane
    board.console(b"quiet\n")
    await settled()
    app.editor_screen.back._impl.simulate_press()
    await settled()
    app.files_screen.disconnect_button._impl.simulate_press()
    await settled()
    assert app.session.state is SessionState.SCANNING
    pane.console.flush()
    assert pane.console.value == "quiet\n"


async def test_connecting_to_a_different_board_clears_the_console(make_app, settled):
    board, app = await open_code_py(make_app, settled)
    pane = app.console_pane
    board.console(b"from the first board\n")
    await settled()
    pane.console.flush()
    assert pane.toggle.text == "Console •"  # hidden, with the first board's line unseen
    other = FakeBoard(dict(board.files), device_id="fake-board-0002", name="OTHER")
    app.editor_screen.back._impl.simulate_press()
    await settled()
    app.session.transport.board = other  # the next scan finds the other board
    app.files_screen.disconnect_button._impl.simulate_press()
    await settled()
    assert titles(app.connect_screen.boards) == ["OTHER"]
    app.connect_screen.boards._impl.simulate_selection(0)
    await settled()
    assert app.session.state is SessionState.CONNECTED
    assert app.session.connected_board_id == "fake-board-0002"
    assert pane.console.value == ""
    assert pane.console._impl.shadow == ""
    assert pane.toggle.text == "Console"  # nothing left to see: no dot
    other.console(b"from the other board\n")
    await settled()
    pane.console.flush()
    assert pane.console.value == "from the other board\n"
    assert pane.toggle.text == "Console •"


async def test_reload_banner_appears_after_save(make_app, settled):
    board, app = await open_code_py(
        make_app, settled, reload_banner=b"\r\nsoft reboot\r\ncode.py output:\r\n"
    )
    pane = app.console_pane
    pane.toggle._impl.simulate_press()
    type_text(app, "print('new')\n")
    app.editor_screen.save_button._impl.simulate_press()
    await settled()
    assert board.files["/code.py"] == b"print('new')\n"
    pane.console.flush()
    assert pane.console.value == "\nsoft reboot\ncode.py output:\n"
    assert pane.toggle.text == "Hide console"  # shown while it arrived: no dot


async def test_a_notification_sharing_the_drops_turn_lands_before_the_marker(
    make_app, settled
):
    board, app = await open_code_py(make_app, settled)
    pane = app.console_pane
    pane.toggle._impl.simulate_press()
    # The transport hands each notification to the loop, and the last one can share
    # a turn with the disconnect: its bytes sit unread in the reader as the link ends.
    asyncio.get_running_loop().call_soon(app.session.console_reader.feed, b"last words")
    board.drop()
    await settled()
    assert app.session.state is SessionState.CONNECTED
    pane.console.flush()
    assert pane.console.value == "last words\nConnection lost.\nReconnected.\n"
    assert pane.widget.style.display == PACK  # shown survives the reconnect
    assert pane.toggle.text == "Hide console"


# --- the platform switch and the phone's test entry -------------------------------


def test_default_transport_picks_the_android_transport(monkeypatch):
    import toga.platform

    from pyscribble.app import default_transport
    from pyscribble.ble import android

    monkeypatch.setattr(toga.platform, "current_platform", "android")
    built = []
    monkeypatch.setattr(
        android,
        "_default_bridge_factory",
        lambda events: built.append(events) or object(),
    )
    monkeypatch.setattr(android, "_Permissions", lambda: object())
    loop = asyncio.new_event_loop()
    try:
        transport = default_transport(loop)
    finally:
        loop.close()
    assert isinstance(transport, android.AndroidTransport)
    assert len(built) == 1


def test_the_test_entry_runs_pytest_off_the_main_thread_on_android(monkeypatch):
    import sys
    import threading

    from tests import pyscribble as entry

    ran_on = []
    released = threading.Event()  # set by the test once main() has returned
    finished = threading.Event()

    def fake_run_tests():
        ran_on.append(threading.current_thread())
        released.wait(2)  # a main() that joined its thread would sit here
        finished.set()

    monkeypatch.setattr(entry, "run_tests", fake_run_tests)
    monkeypatch.setattr(sys, "getandroidapilevel", lambda: 35, raising=False)
    entry.main()  # on Android the activity's onCreate is waiting for this to return
    assert not finished.is_set()  # main() came back while the suite still runs
    released.set()
    assert finished.wait(5)
    assert ran_on[0] is not threading.main_thread()
    monkeypatch.delattr(sys, "getandroidapilevel")
    ran_on.clear()
    entry.main()  # elsewhere pytest runs in place, on whatever thread called it
    assert ran_on == [threading.current_thread()]


@pytest.mark.parametrize(
    "failure",
    [RuntimeError("collection exploded"), SystemExit("pytest bailed out")],
    ids=["exception", "system-exit"],
)
def test_the_test_entry_prints_a_failure_marker_when_pytest_itself_raises(
    failure, monkeypatch, capsys
):
    # Briefcase reads the phone's log until the exit marker: an exception before
    # it would leave the run waiting forever, so the entry reports it as a failure.
    # SystemExit matters most: a thread drops it silently.
    import sys

    from tests import pyscribble as entry

    def broken_main(args):
        raise failure

    monkeypatch.setattr(entry.pytest, "main", broken_main)
    monkeypatch.setattr(entry.os, "chdir", lambda path: None)  # leave the cwd alone
    monkeypatch.setattr(sys, "argv", ["pyscribble"])
    entry.run_tests()
    captured = capsys.readouterr()
    assert ">>>>>>>>>> EXIT 1 <<<<<<<<<<" in captured.out
    assert str(failure) in captured.err


def test_the_test_entry_prints_a_failure_marker_when_its_own_set_up_raises(
    monkeypatch, capsys
):
    from tests import pyscribble as entry

    def no_chdir(path):
        raise OSError("the project directory is gone")

    monkeypatch.setattr(entry.os, "chdir", no_chdir)
    entry.run_tests()
    assert ">>>>>>>>>> EXIT 1 <<<<<<<<<<" in capsys.readouterr().out


def test_the_test_entry_forces_auto_asyncio_mode(monkeypatch, capsys):
    # The phone bundles no pyproject.toml, so the suite's asyncio_mode must travel
    # with the entry or every async test errors at setup on the device.
    import sys

    from tests import pyscribble as entry

    seen = []
    monkeypatch.setattr(entry.pytest, "main", lambda args: seen.append(args) or 0)
    monkeypatch.setattr(entry.os, "chdir", lambda path: None)  # leave the cwd alone
    monkeypatch.setattr(sys, "argv", ["pyscribble"])  # the entry appends argv[1:]
    entry.run_tests()
    # Consumed before any assert: a failure must not replay the exit marker into
    # the phone's log, where Briefcase would read it as a pass.
    out = capsys.readouterr().out
    assert "asyncio_mode=auto" in seen[0]
    assert seen[0][seen[0].index("asyncio_mode=auto") - 1] == "-o"
    assert ">>>>>>>>>> EXIT 0 <<<<<<<<<<" in out
