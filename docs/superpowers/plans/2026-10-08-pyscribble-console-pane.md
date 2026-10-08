# PyScribBLE Console Pane Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Show the board's serial output inside PyScribBLE: the session subscribes to the CircuitPython service's TX characteristic and hands the bytes to the app as a stream reader, and the editor screen gains a summoned console pane built on the `toga-console` widget.

**Architecture:** `BoardSession` subscribes to TX right after the file transfer client starts, feeds the notifications into a `ConsoleReader` (an `asyncio.StreamReader` that ignores bytes after its end), announces it with a `console_attached` event, and ends it when the link drops or closes; an unrequested drop also emits `link_lost`. A `ConsolePane` owns the one `Console` widget per app, attaches each reader on stream `board`, writes the app's markers on stream `app`, and shows or hides itself under the editor through a toggle in the editor's top bar. The fake board gains a console emitter and a reload banner so every path is tested on the dummy backend; a tenth hardware test proves the real board's banner arrives.

**Tech Stack:** Python 3.14, Toga 0.5.7 (dummy backend for tests, Cocoa on macOS), `toga-console` from `packages/toga-console` (installed editable in the venv and through Briefcase `requires`), pytest 9 with pytest-asyncio in auto mode, ruff.

**Spec:** `docs/superpowers/specs/2026-10-07-toga-console-design.md`, section 7 ("PyScribBLE integration") and section 8's app and hardware paragraphs. The widget itself is built and reviewed; this plan only consumes it.

## Global Constraints

- Verbatim copy from the spec: the toggle reads `Console` when hidden with nothing new, `Console •` when hidden with output since it was last shown, `Hide console` when shown. The pane header's label reads `Console` and its button `Clear`. The console's placeholder reads `Nothing from the board yet.` The markers are `Connection lost.` and `Reconnected.`, each on its own line, on stream `app` drawn in `gray`. The board's bytes go on stream `board`.
- Layout from the spec: the pane sits between the code editor and the status line; the editor has flex 3 and the pane flex 2 (`EDITOR_FLEX = 3`, `CONSOLE_FLEX = 2` in `constants.py`); the pane starts with `display = none` and toggles to `pack`. Whether the pane is shown is kept for the session; the scrollback is kept across files and reconnects and cleared when a different board connects.
- Session order from the spec: subscribe to TX right after the file transfer client starts and before the first listing. The console is best effort: a board without the CircuitPython service (the subscription raises) still connects and edits, with a warning in the log and no `console_attached` event.
- UUIDs, verbatim from the firmware: service `adaf0001-4369-7263-7569-74507974686e`, RX `adaf0002-…`, TX `adaf0003-…`, version `adaf0100-…`, all on the same base.
- The `toga-console` API used here, and nothing beyond it: `Console(flex=, placeholder=, styles=, on_change=)`, `write(data, stream=)`, `attach(reader, stream=)`, `clear()`, `flush()`, `value`, `_impl.shadow` (dummy backend only, in tests), and `Style(color=)`. The widget coalesces display updates; tests call `flush()` before reading the shadow.
- Tests: `.venv/bin/pytest -q -p no:cacheprovider` from the repository root is the suite; it starts at `202 passed, 9 skipped` and each task's expected count is given. Lint: `.venv/bin/ruff check . && .venv/bin/ruff format --check .` must be clean before every commit.
- Commits name their files explicitly. Never `git add -A`, `git add .`, or `git add tools`. Nothing in this plan runs Bluetooth from the session that executes it; the hardware test and the board steps are the owner's, run from Terminal.

## Review Focus

1. **A board whose firmware lacks the CircuitPython serial service**: the app connects and edits as before, the pane shows its placeholder, and nothing is logged above a warning. Pinned by `test_a_board_without_a_console_still_connects` (Task 2) and `test_a_board_without_a_console_shows_the_placeholder` (Task 3).
2. **A marker written while the board's last line is unfinished**: the marker starts on its own line, never glued to the board's text. Pinned by `test_lost_and_reconnected_markers` (Task 4), whose last board text has no newline.
3. **Output arriving while the files screen is showing**: the toggle carries the dot when the editor is next shown. Pinned by `test_output_while_on_the_files_screen_marks_the_toggle` (Task 3).
4. **A notification that trails the disconnect**: ignored without an exception. Pinned by `test_late_bytes_after_the_end_are_ignored` (Task 2).
5. **The reload banner after a save while the pane is shown**: it appears, and the toggle shows no dot because the pane is visible. Pinned by `test_reload_banner_appears_after_save` (Task 4).

---

## File structure

```
src/pyscribble/protocol/serial.py      new: the CircuitPython service's four UUIDs
src/pyscribble/ble/fake.py             FakeBoard: serial knob, console(data), reload_banner; FakeConnection: TX subscription
src/pyscribble/session.py              ConsoleReader, console_reader, console_attached and link_lost events, connected_board_id
src/pyscribble/constants.py            EDITOR_FLEX, CONSOLE_FLEX
src/pyscribble/ui/messages.py          the console sentences
src/pyscribble/ui/console_pane.py      new: ConsolePane (the one Console widget, toggle, header, dot, markers)
src/pyscribble/ui/editor.py            embeds the pane and its toggle
src/pyscribble/app.py                  creates the pane before the editor screen
tests/test_fake.py, tests/test_session.py, tests/test_app.py, tests/hardware/test_board.py
docs/manual-checks.md                  the console steps
```

---

### Task 1: The serial UUIDs and the fake board's console

**Files:**
- Create: `src/pyscribble/protocol/serial.py`
- Modify: `src/pyscribble/ble/fake.py`
- Test: `tests/test_fake.py`

**Interfaces:**
- Consumes: `FakeBoard`, `FakeTransport`, `FakeConnection`, `FileTransferClient` as they exist.
- Produces: `pyscribble.protocol.serial.SERVICE_UUID`, `RX_CHARACTERISTIC`, `TX_CHARACTERISTIC`, `VERSION_CHARACTERISTIC` (all `uuid.UUID`); `FakeBoard(..., serial: bool = True, reload_banner: bytes | None = None)` with `console(data: bytes) -> None`, `console_subscribed: bool`, `console_subscribed_at: int | None` (the number of requests the board had handled when TX was subscribed), and `reload_pending: bool`; `FakeConnection.subscribe` accepting `TX_CHARACTERISTIC` (raising `KeyError` when the board has no serial service, `PairingFailed` when it refuses pairing).

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_fake.py` (its imports already include `pytest`, `FakeBoard`, `FakeTransport`, and the `board()` and `settle()` helpers; add the two new imports at the top of the file, in the existing import blocks, sorted):

```python
from pyscribble.protocol.client import FileTransferClient
from pyscribble.protocol.serial import TX_CHARACTERISTIC
```

```python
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
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `cd /Users/kattni/Development/pyscribble && .venv/bin/pytest -q -p no:cacheprovider tests/test_fake.py`
Expected: FAIL at collection with `ModuleNotFoundError: No module named 'pyscribble.protocol.serial'`.

- [ ] **Step 3: Write the UUID module**

`src/pyscribble/protocol/serial.py`:

```python
"""The CircuitPython service: the board's serial console over BLE.

The UUIDs come from CircuitPython's ``supervisor/shared/bluetooth/serial.c`` on its
base UUID ``ADAF0000-4369-7263-7569-74507974686E``. TX carries the console output as
notifications of up to 512 bytes, and only while a client is subscribed. RX takes
input, which this app does not send yet. The version characteristic holds the
CircuitPython version string and needs no pairing to read.
"""

from __future__ import annotations

from uuid import UUID

SERVICE_UUID = UUID("adaf0001-4369-7263-7569-74507974686e")
RX_CHARACTERISTIC = UUID("adaf0002-4369-7263-7569-74507974686e")
TX_CHARACTERISTIC = UUID("adaf0003-4369-7263-7569-74507974686e")
VERSION_CHARACTERISTIC = UUID("adaf0100-4369-7263-7569-74507974686e")
```

- [ ] **Step 4: Run the tests to verify they fail on the fake now**

Run: `cd /Users/kattni/Development/pyscribble && .venv/bin/pytest -q -p no:cacheprovider tests/test_fake.py`
Expected: three failures and the rest passing: the first new test fails with `KeyError` from `subscribe` (the fake only knows the transfer characteristic), the second with `TypeError: FakeBoard.__init__() got an unexpected keyword argument 'serial'`, the third with the same for `'reload_banner'`.

- [ ] **Step 5: Teach the fake board its console**

In `src/pyscribble/ble/fake.py`, make these edits.

Add the import after the `from pyscribble.protocol.filetransfer import (...)` block:

```python
from pyscribble.protocol.serial import TX_CHARACTERISTIC as CONSOLE_TX
```

In `FakeBoard.__init__`, add two parameters at the end of the signature, after `drop_after_requests: int | None = None,`:

```python
        serial: bool = True,  # False models a board without the CircuitPython service
        reload_banner: bytes | None = None,  # sent after every completed write
```

and, in the body after `self.drop_after_requests = drop_after_requests`:

```python
        self.serial = serial
        self.reload_banner = reload_banner
        self.reload_pending = False
        self.console_subscribed_at: int | None = None
```

In `FakeBoard._write_data`, replace:

```python
        if next_offset >= total:
            self._writing = None
```

with:

```python
        if next_offset >= total:
            self._writing = None
            self.reload_pending = True  # a completed write makes the board auto-reload
```

Add to `FakeBoard`, after the `drop` method:

```python
    # --- the serial console ---

    @property
    def console_subscribed(self) -> bool:
        return any(connection._console is not None for connection in self.connections)

    def console(self, data: bytes) -> None:
        """Send bytes from the board's serial console to every subscribed link."""
        for connection in list(self.connections):
            connection._deliver_console(data)
```

In `FakeConnection.__init__`, after `self._notify: Callable[[bytes], None] | None = None`:

```python
        self._console: Callable[[bytes], None] | None = None
```

Replace `FakeConnection.subscribe` with:

```python
    async def subscribe(
        self, characteristic: UUID, on_notify: Callable[[bytes], None]
    ) -> None:
        self._check_open()
        if characteristic == CONSOLE_TX:
            if not self.board.serial:
                raise KeyError(characteristic)  # no CircuitPython service here
            if self.board.refuse_pairing:
                raise PairingFailed()
            self._console = on_notify
            self.board.console_subscribed_at = len(self.board.requests)
            return
        if characteristic != TRANSFER_CHARACTERISTIC:
            raise KeyError(characteristic)
        if self.board.refuse_pairing:
            raise PairingFailed()
        self._notify = on_notify
```

In `FakeConnection._serve`, after the `for start in range(0, len(stream), size):` loop (the last statement of the method), add:

```python
        if self.board.reload_pending:
            self.board.reload_pending = False
            if self.board.reload_banner is not None:
                self._deliver_console(self.board.reload_banner)
```

Add to `FakeConnection`, after `_deliver`:

```python
    def _deliver_console(self, data: bytes) -> None:
        loop = asyncio.get_running_loop()
        size = self.board.notification_size
        for start in range(0, len(data), size):
            loop.call_soon(self._deliver_console_piece, data[start : start + size])

    def _deliver_console_piece(self, piece: bytes) -> None:
        if not self.closed and self._console is not None:
            self._console(piece)
```

- [ ] **Step 6: Run the tests to verify they pass**

Run: `cd /Users/kattni/Development/pyscribble && .venv/bin/pytest -q -p no:cacheprovider tests/test_fake.py`
Expected: all pass (the file had 21 tests; now 24).

Run: `cd /Users/kattni/Development/pyscribble && .venv/bin/pytest -q -p no:cacheprovider 2>&1 | tail -1`
Expected: `205 passed, 9 skipped`.

Run: `cd /Users/kattni/Development/pyscribble && .venv/bin/ruff check . && .venv/bin/ruff format --check .`
Expected: `All checks passed!` and no file listed. Format with `.venv/bin/ruff format src tests` if needed and re-run the suite.

- [ ] **Step 7: Commit**

```bash
cd /Users/kattni/Development/pyscribble && git add src/pyscribble/protocol/serial.py src/pyscribble/ble/fake.py tests/test_fake.py && git commit -m "Name the CircuitPython serial service and give the fake board a console"
```

---

### Task 2: The session's console reader

**Files:**
- Modify: `src/pyscribble/session.py`
- Test: `tests/test_session.py`

**Interfaces:**
- Consumes: `TX_CHARACTERISTIC` from Task 1; `FakeBoard(serial=False)`, `console()`, `console_subscribed`, `console_subscribed_at` from Task 1.
- Produces: `pyscribble.session.ConsoleReader(asyncio.StreamReader)` with `feed(data: bytes)` and `end()`; `BoardSession.console_reader: ConsoleReader | None`; `BoardSession.connected_board_id: str | None` (property); events `console_attached` (payload: the reader, emitted after `files_changed` on every successful attach that subscribed) and `link_lost` (payload: the error or `None`, emitted when a link ends without a request: a drop, or an abandoned untrusted link).

- [ ] **Step 1: Write the failing tests**

Add `ConsoleReader` to the `from pyscribble.session import (...)` block at the top of `tests/test_session.py`, then append:

```python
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
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `cd /Users/kattni/Development/pyscribble && .venv/bin/pytest -q -p no:cacheprovider tests/test_session.py`
Expected: FAIL at collection with `ImportError: cannot import name 'ConsoleReader' from 'pyscribble.session'`.

- [ ] **Step 3: Implement the reader and the subscription**

In `src/pyscribble/session.py`:

Add the import after `from pyscribble.protocol.filetransfer import SERVICE_UUID`:

```python
from pyscribble.protocol.serial import TX_CHARACTERISTIC
```

Add after the `DroppedConnection` class:

```python
class ConsoleReader(asyncio.StreamReader):
    """The board's serial output as a stream.

    Bytes after ``end()`` are ignored: a notification can trail the disconnect that
    closed the link, and a plain StreamReader would raise on it.
    """

    def __init__(self) -> None:
        super().__init__()
        self.ended = False

    def feed(self, data: bytes) -> None:
        if not self.ended:
            self.feed_data(data)

    def end(self) -> None:
        if not self.ended:
            self.ended = True
            self.feed_eof()
```

In `BoardSession.__init__`, after `self.client: FileTransferClient | None = None`:

```python
        self.console_reader: ConsoleReader | None = None
```

Add after the `board_name` property:

```python
    @property
    def connected_board_id(self) -> str | None:
        return self._connected_device.id if self._connected_device else None
```

In `_attach`, replace:

```python
            entries = await client.listdir("/")
        except BaseException:
```

with:

```python
            reader = await self._subscribe_console(connection)
            entries = await client.listdir("/")
        except BaseException:
```

and replace the tail of `_attach`:

```python
        self.files = _editable(entries)
        self._set_state(SessionState.CONNECTED)
        self._emit("files_changed", self.files)
```

with:

```python
        self.files = _editable(entries)
        self.console_reader = reader
        self._set_state(SessionState.CONNECTED)
        self._emit("files_changed", self.files)
        if reader is not None:
            self._emit("console_attached", reader)
```

Add after `_attach`:

```python
    async def _subscribe_console(self, connection: Connection) -> ConsoleReader | None:
        """Subscribe to the board's serial output. Best effort: a board without the
        CircuitPython service still connects and edits."""
        reader = ConsoleReader()
        try:
            await connection.subscribe(TX_CHARACTERISTIC, reader.feed)
        except Exception as exc:
            log.warning("no serial console from this board: %s", exc)
            return None
        return reader

    def _end_console(self) -> None:
        reader, self.console_reader = self.console_reader, None
        if reader is not None:
            reader.end()
```

In `disconnect`, replace:

```python
        connection, self.connection, self.client = self.connection, None, None
        self._connected_device = None
```

with:

```python
        connection, self.connection, self.client = self.connection, None, None
        self._end_console()
        self._connected_device = None
```

In `_on_disconnect`, replace:

```python
        self.connection = None
        self.client = None
        self._finish_save()
```

with:

```python
        self.connection = None
        self.client = None
        self._end_console()
        self._emit("link_lost", error)
        self._finish_save()
```

In `_abandon_link`, replace:

```python
        connection, self.connection, self.client = self.connection, None, None
        self._finish_save()
```

with:

```python
        connection, self.connection, self.client = self.connection, None, None
        self._end_console()
        self._emit("link_lost", None)
        self._finish_save()
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `cd /Users/kattni/Development/pyscribble && .venv/bin/pytest -q -p no:cacheprovider tests/test_session.py`
Expected: all pass, six new.

Run: `cd /Users/kattni/Development/pyscribble && .venv/bin/pytest -q -p no:cacheprovider 2>&1 | tail -1`
Expected: `211 passed, 9 skipped`.

Run: `cd /Users/kattni/Development/pyscribble && .venv/bin/ruff check . && .venv/bin/ruff format --check .`
Expected: clean; format if needed and re-run.

- [ ] **Step 5: Commit**

```bash
cd /Users/kattni/Development/pyscribble && git add src/pyscribble/session.py tests/test_session.py && git commit -m "Subscribe to the board's serial console at attach and hand it to the app as a stream"
```

---

### Task 3: The console pane

**Files:**
- Create: `src/pyscribble/ui/console_pane.py`
- Modify: `src/pyscribble/constants.py`, `src/pyscribble/ui/messages.py`, `src/pyscribble/ui/editor.py`, `src/pyscribble/app.py`
- Test: `tests/test_app.py`

**Interfaces:**
- Consumes: `BoardSession.console_reader`, the `console_attached` event, and `FakeBoard(serial=False)`/`console()` from Tasks 1 and 2; `toga_console.Console` and `Style`.
- Produces: `pyscribble.constants.EDITOR_FLEX = 3`, `CONSOLE_FLEX = 2`; the sentences in `messages.py`; `pyscribble.ui.console_pane.ConsolePane(session)` with `console` (the `Console` widget), `toggle` (a `toga.Button`), `clear_button`, `widget` (the pane `Box`), `shown: bool`, `unseen: bool`, `render()`, `on_toggle`, `on_clear`, `on_output`, `on_session_event`; `PyScribBLE.console_pane`; `EditorScreen(app, session, pane)`.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_app.py` (add `from toga.style.pack import NONE, PACK` to the imports at the top):

```python
# --- the console pane -----------------------------------------------------------


async def test_console_pane_is_hidden_until_summoned(make_app, settled):
    board, app = await open_code_py(make_app, settled)
    pane = app.console_pane
    assert pane.widget.style.display == NONE
    assert pane.toggle.text == "Console"
    assert pane.toggle in app.editor_screen.bar.widget.children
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
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `cd /Users/kattni/Development/pyscribble && .venv/bin/pytest -q -p no:cacheprovider tests/test_app.py -k console`
Expected: 7 failures, each with `AttributeError: 'PyScribBLE' object has no attribute 'console_pane'`.

- [ ] **Step 3: Add the constants and the sentences**

Append to `src/pyscribble/constants.py`:

```python
EDITOR_FLEX = 3
"""The code editor's share of the editor screen when the console pane is shown."""

CONSOLE_FLEX = 2
"""The console pane's share: about twelve monospace lines on a phone."""
```

In `src/pyscribble/ui/messages.py`, after the `PAIRING_INSTRUCTIONS` constant:

```python
CONSOLE = "Console"
CONSOLE_NEW = "Console •"
HIDE_CONSOLE = "Hide console"
CONSOLE_TITLE = "Console"
CLEAR = "Clear"
CONSOLE_PLACEHOLDER = "Nothing from the board yet."
CONNECTION_LOST_MARKER = "Connection lost."
RECONNECTED_MARKER = "Reconnected."
```

- [ ] **Step 4: Write the pane**

`src/pyscribble/ui/console_pane.py`:

```python
"""The console pane: the board's serial output, summoned under the editor.

One Console widget lives for the whole app, so the scrollback survives a change of
file and a reconnect. The pane is hidden until its toggle is pressed; output that
arrives while it is hidden puts a dot on the toggle.
"""

from __future__ import annotations

import toga
from toga.constants import COLUMN, ROW
from toga.style.pack import NONE, PACK
from toga_console import Console, Style

from pyscribble.constants import CONSOLE_FLEX
from pyscribble.session import BoardSession
from pyscribble.ui import messages

BOARD_STREAM = "board"
APP_STREAM = "app"


class ConsolePane:
    def __init__(self, session: BoardSession):
        self.session = session
        self.console = Console(
            flex=1,
            placeholder=messages.CONSOLE_PLACEHOLDER,
            styles={APP_STREAM: Style(color="gray")},
            on_change=self.on_output,
        )
        self.toggle = toga.Button(messages.CONSOLE, on_press=self.on_toggle)
        self.clear_button = toga.Button(messages.CLEAR, on_press=self.on_clear)
        header = toga.Box(
            children=[
                toga.Label(
                    messages.CONSOLE_TITLE, flex=1, font_weight="bold", margin=(0, 8)
                ),
                self.clear_button,
            ],
            direction=ROW,
            align_items="center",
            margin=(4, 8),
            gap=8,
        )
        self.widget = toga.Box(
            children=[header, self.console], direction=COLUMN, flex=CONSOLE_FLEX
        )
        self.widget.style.display = NONE
        self.shown = False
        self.unseen = False
        session.subscribe(self.on_session_event)

    # --- rendering ---

    def render(self) -> None:
        if self.shown:
            self.toggle.text = messages.HIDE_CONSOLE
        elif self.unseen:
            self.toggle.text = messages.CONSOLE_NEW
        else:
            self.toggle.text = messages.CONSOLE

    # --- events ---

    def on_output(self, widget, **kwargs) -> None:
        if not self.shown:
            self.unseen = True
            self.render()

    def on_session_event(self, event: str, payload) -> None:
        if event == "console_attached":
            self.console.attach(payload, stream=BOARD_STREAM)

    # --- user actions ---

    def on_toggle(self, widget, **kwargs) -> None:
        self.shown = not self.shown
        self.widget.style.display = PACK if self.shown else NONE
        if self.shown:
            self.unseen = False
        self.render()

    def on_clear(self, widget, **kwargs) -> None:
        self.console.clear()
```

- [ ] **Step 5: Embed the pane in the editor screen and create it in the app**

In `src/pyscribble/ui/editor.py`:

Add `from pyscribble.constants import EDITOR_FLEX` to the imports (after the `pyscribble.document` import, keeping the block sorted) and `from pyscribble.ui.console_pane import ConsolePane` after the `pyscribble.session` import.

Replace the constructor's signature and the two statements that build the bar and the widget:

```python
    def __init__(self, app, session: BoardSession, pane: ConsolePane):
        self.app = app
        self.session = session
        self.pane = pane
        self.back = toga.Button("Back", on_press=self.on_back)
        self.reload_button = toga.Button("Reload", on_press=self.on_reload)
        self.save_button = toga.Button("Save", on_press=self.on_save)
        self.bar = TopBar(
            "",
            left=self.back,
            right=[pane.toggle, self.reload_button, self.save_button],
        )
        self.editor = CodeEditor(
            on_change=self.on_change, show_line_numbers=True, flex=EDITOR_FLEX
        )
        self.status = toga.Label("", margin=(6, 12))
        self.widget = toga.Box(
            children=[self.bar.widget, self.editor, pane.widget, self.status],
            direction=COLUMN,
            flex=1,
        )
```

(the rest of `__init__`, from `self.note: str = ""`, is unchanged).

In `src/pyscribble/app.py`, add `from pyscribble.ui.console_pane import ConsolePane` after the `pyscribble.ui.connect` import, and in `startup` replace:

```python
        self.editor_screen = EditorScreen(self, self.session)
```

with:

```python
        self.console_pane = ConsolePane(self.session)
        self.editor_screen = EditorScreen(self, self.session, self.console_pane)
```

- [ ] **Step 6: Run the tests to verify they pass**

Run: `cd /Users/kattni/Development/pyscribble && .venv/bin/pytest -q -p no:cacheprovider tests/test_app.py`
Expected: all pass, seven new.

Run: `cd /Users/kattni/Development/pyscribble && .venv/bin/pytest -q -p no:cacheprovider 2>&1 | tail -1`
Expected: `218 passed, 9 skipped`.

Run: `cd /Users/kattni/Development/pyscribble && .venv/bin/ruff check . && .venv/bin/ruff format --check .`
Expected: clean; format if needed and re-run.

- [ ] **Step 7: Commit**

```bash
cd /Users/kattni/Development/pyscribble && git add src/pyscribble/constants.py src/pyscribble/ui/messages.py src/pyscribble/ui/console_pane.py src/pyscribble/ui/editor.py src/pyscribble/app.py tests/test_app.py && git commit -m "Add the console pane under the editor, summoned by a toggle with a dot for unseen output"
```

---

### Task 4: Markers, a change of board, and the reload banner

**Files:**
- Modify: `src/pyscribble/ui/console_pane.py`
- Test: `tests/test_app.py`

**Interfaces:**
- Consumes: the `link_lost` and `state_changed` events and `connected_board_id` from Task 2; `FakeBoard(reload_banner=...)` from Task 1; the pane from Task 3.
- Produces: the markers and the clear-on-another-board rule inside `ConsolePane` (`_marker(text)`, `_on_connected()`); no new public surface.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_app.py` (add `from pyscribble.ble.fake import FakeBoard` to the imports if it is not there):

```python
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
    other.console(b"from the other board\n")
    await settled()
    pane.console.flush()
    assert pane.console.value == "from the other board\n"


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
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `cd /Users/kattni/Development/pyscribble && .venv/bin/pytest -q -p no:cacheprovider tests/test_app.py -k "markers or different_board or reload_banner or explicit_disconnect"`
Expected: `test_lost_and_reconnected_markers` fails with the value `"beforeafter\n"` (no markers), `test_connecting_to_a_different_board_clears_the_console` fails because the value still holds the first board's line, `test_reload_banner_appears_after_save` passes already (the fake delivers the banner and the pane is shown; it is the regression guard for Review Focus 5), and `test_an_explicit_disconnect_writes_no_marker` passes already (there are no markers yet). Say so in the report: two RED, two guards.

- [ ] **Step 3: Implement the markers and the board rule**

In `src/pyscribble/ui/console_pane.py`:

Add `from pyscribble.session import BoardSession, SessionState` (replacing the `BoardSession`-only import).

In `__init__`, after `self.unseen = False`:

```python
        self._board_id: str | None = None  # the board the scrollback came from
        self._lost = False  # a "Connection lost." marker awaits its "Reconnected."
```

Replace `on_session_event` with:

```python
    def on_session_event(self, event: str, payload) -> None:
        if event == "console_attached":
            self.console.attach(payload, stream=BOARD_STREAM)
        elif event == "link_lost":
            self._lost = True
            self._marker(messages.CONNECTION_LOST_MARKER)
        elif event == "state_changed" and payload is SessionState.CONNECTED:
            self._on_connected()

    def _on_connected(self) -> None:
        board_id = self.session.connected_board_id
        if self._board_id is not None and board_id != self._board_id:
            # Output from another board must not pose as this board's.
            self.console.clear()
            self._lost = False
        elif self._lost:
            self._lost = False
            self._marker(messages.RECONNECTED_MARKER)
        self._board_id = board_id

    def _marker(self, text: str) -> None:
        """Write one of the app's own lines, starting a fresh line if the board's
        last one is unfinished."""
        value = self.console.value
        prefix = "" if not value or value.endswith("\n") else "\n"
        self.console.write(f"{prefix}{text}\n", stream=APP_STREAM)
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `cd /Users/kattni/Development/pyscribble && .venv/bin/pytest -q -p no:cacheprovider tests/test_app.py`
Expected: all pass, four new.

Run: `cd /Users/kattni/Development/pyscribble && .venv/bin/pytest -q -p no:cacheprovider 2>&1 | tail -1`
Expected: `222 passed, 9 skipped`.

Run: `cd /Users/kattni/Development/pyscribble && .venv/bin/ruff check . && .venv/bin/ruff format --check .`
Expected: clean; format if needed and re-run.

- [ ] **Step 5: Commit**

```bash
cd /Users/kattni/Development/pyscribble && git add src/pyscribble/ui/console_pane.py tests/test_app.py && git commit -m "Mark lost and regained links in the console and clear it for a different board"
```

---

### Task 5: The hardware test, the manual checks, and the dev venv

**Files:**
- Modify: `tests/hardware/test_board.py`, `docs/manual-checks.md`

**Interfaces:**
- Consumes: `TX_CHARACTERISTIC` from Task 1; the hardware `board` fixture, `SCRATCH`, and `scratch_payload` as they exist.
- Produces: hardware test 10; the console steps in the manual checklist; the app's Briefcase dev venv holding `toga-console`.

- [ ] **Step 1: Write the hardware test**

In `tests/hardware/test_board.py`, add `from pyscribble.protocol.serial import TX_CHARACTERISTIC` to the imports (after the `pyscribble.protocol.client` import), add after `RELOAD_SETTLE_SECONDS = 2.0`:

```python
CONSOLE_BANNER_SECONDS = 15.0
"""How long the reload banner may take to arrive over the serial console."""
```

and append:

```python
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
```

- [ ] **Step 2: Confirm the test collects and skips without a board**

Run: `cd /Users/kattni/Development/pyscribble && .venv/bin/pytest -q -p no:cacheprovider 2>&1 | tail -1`
Expected: `222 passed, 10 skipped`.

Run: `cd /Users/kattni/Development/pyscribble && .venv/bin/ruff check . && .venv/bin/ruff format --check .`
Expected: clean.

- [ ] **Step 3: Add the console steps to the manual checklist**

In `docs/manual-checks.md`, append to the Editing section, after the Reload line:

```markdown
- [ ] Open code.py, add a line that raises (`1 / 0`), Save, then press Console. The
      pane opens under the code with the reload banner and the traceback naming the
      line. Hide it, fix the line, Save: the button reads "Console •" until you
      open it again.
```

and add a new section before "## Dropped connections":

```markdown
## Console

- [ ] With the pane shown, press Clear: it empties and shows "Nothing from the
      board yet." until the next output.
- [ ] Press Back, open settings.toml: the pane is still shown with the same
      scrollback.
- [ ] Unplug the board for two seconds and plug it back in: the pane shows
      "Connection lost." then "Reconnected." on their own lines, and output after
      the reconnect keeps arriving.
- [ ] Connect to a different board: the pane is empty.
```

- [ ] **Step 4: Put the console package into the app's dev venv**

The app's `briefcase dev` venv predates the package. Install it without running the app (the app needs Bluetooth, which the owner runs from Terminal):

```bash
cd /Users/kattni/Development/pyscribble && .venv/bin/briefcase dev --no-run -r 2>&1 | tail -3
```

Expected: Briefcase reports the requirements installed, including `toga-console` from `./packages/toga-console`, and does not start the app.

- [ ] **Step 5: Commit**

```bash
cd /Users/kattni/Development/pyscribble && git add tests/hardware/test_board.py docs/manual-checks.md && git commit -m "Add the serial console hardware test and the console steps to the manual checks"
```

- [ ] **Step 6: The owner's board steps (not a gate for this plan)**

When the board is available, from Terminal, in this order:

1. The console probe, which records the real banner bytes: `open -g -a Terminal /Users/kattni/Development/pyscribble/.superpowers/sdd/2026-10-07-pyscribble-v1-macos/hw/console-probe.command`; read `hw/console-probe.log`. If the banner's text differs from `soft reboot`, change the substring in test 10 and the fake's banner in `tests/test_app.py` to match.
2. Hardware test 10: `.venv/bin/pytest -m hardware --board CIRCUITPY5919 -v -s -p no:cacheprovider -k test_10` from a Terminal `.command` script, as the earlier hardware runs were.
3. `briefcase dev` from Terminal (`hw/dev.command`), then the Editing console step and the Console section of `docs/manual-checks.md`.

---

## Done when

The five tasks are committed; the suite is at `225 passed, 10 skipped` (see the execution notes); lint is clean; the app's dev venv holds `toga-console`; and the three board steps are recorded as the owner's, with the real banner text folded into test 10 and the fake once the probe has run.

## Execution notes (2026-10-08)

Executed inline with a fresh reviewer per task and a whole-plan review at the end. The code deviates from the task text in these places, each ruled during execution:

- **Task 1.** The fake's `reload_pending` is consumed in `_serve` right after `handle()` on every path (so a reload that coincides with a drop or a silent board never surfaces as a banner on a later request), and `_write_start` sets it when `total == 0` (a zero-byte write completes in one reply). Two tests pin this: `test_the_reload_banner_follows_a_zero_byte_write` and `test_a_write_completing_on_a_dropped_link_leaves_no_banner_behind`. Counts from here on are +2.
- **Task 3.** The Step 2 filter `-k console` selects only three of the seven new tests; run the whole file. Imports follow the repository's isort config: `EDITOR_FLEX` before the `pyscribble.document` import, and `toga_console` in the first-party block.
- **Task 4.** `link_lost` schedules the `Connection lost.` marker with `call_soon` instead of writing it at once: the transport hands each notification to the loop, and the last one can share a turn with the disconnect, so the widget's pump needs that turn to drain the reader first (`test_a_notification_sharing_the_drops_turn_lands_before_the_marker`, +1). The different-board clear also resets `unseen` and re-renders, because `Console.clear()` fires no `on_change`.
- **Task 5.** The suite ends at `225 passed, 10 skipped`. `briefcase dev --no-run -r` can fail recreating its venv when Finder writes `.DS_Store` into the emptying directory; remove `.briefcase/pyscribble/venv-dev.cpython-314-darwin` and rerun.
- **Final fix wave.** README Setup installs the console widget (`uv pip install -e packages/toga-console`, as CI does), since the app now imports it at load. The Console checklist gains the top-bar width check (settings.toml dirty, pane toggled: the window keeps its width and Save stays visible) and the first-show scroll check.
