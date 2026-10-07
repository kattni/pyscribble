# PyScribBLE Version 1 Implementation Plan: macOS end to end

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build PyScribBLE on macOS end to end: connect to a Circuit Playground Bluefruit over Bluetooth Low Energy, list its Python files and settings.toml, edit one with syntax highlighting, and save it back, with every layer tested.

**Architecture:** Four layers, `ui → session → protocol → ble`, each depending only on the one below. The protocol codec is sans-I/O; an async client drives it over a small `Transport` interface; a fake transport that behaves like a board carries every test that needs no hardware; a Rubicon-ObjC CoreBluetooth transport is the real one on macOS and later iOS.

**Tech Stack:** Python 3.14, Toga 0.5.7, Briefcase 0.4.5, toga-code-editor (git, commit `f8c7343`), rubicon-objc 0.5.7, pytest 9 with pytest-asyncio 1.4, uv, ruff. bleak 3 only for the dev-only probe transport.

**Spec:** `docs/superpowers/specs/2026-10-04-pyscribble-v1-design.md`

**Scope of this plan:** build-order steps 1 to 5 of the spec, through "end to end on macOS with the real board". iOS on a device (step 6), Android (step 7), and the console (step 8) each get their own plan afterwards, because each produces working software on its own and carries its own risks.

## Global Constraints

- Python `>= 3.14`. Toga `>= 0.5.7`. rubicon-objc `>= 0.5.7`. toga-code-editor pinned to commit `f8c7343` by direct reference until it is on PyPI.
- Names: formal name `PyScribBLE`, app name `pyscribble`, module `pyscribble`, bundle `com.kattni`, description `A mobile Bluetooth CircuitPython editor.`, license `BSD-3-Clause`.
- Permission line, verbatim: `permission.bluetooth = "PyScribBLE connects to your CircuitPython board over Bluetooth."`
- Every tunable number lives in `src/pyscribble/constants.py` with the spec's initial values: `READ_CHUNK_SIZE = 512`, `PACKET_TIMEOUT = 10`, `PAIRING_TIMEOUT = 60`, `CONNECT_TIMEOUT = 15`, `RECONNECT_TIMEOUT = 10`, `SCAN_HINT_SECONDS = 10`, `IDLE_AUTOSAVE_SECONDS = 60`, `WINDOW_SIZE = (400, 760)`.
- Nothing above `ble/` imports Rubicon or inspects the platform. Only `app.py` chooses a transport.
- The app never deletes a file. `delete_file` exists for test cleanup only.
- Hardware tests write only `/pyscribble_test.py` and delete it. They never touch any other file on the board.
- User-facing sentences are the spec's error table wording, verbatim.
- `bleak` is dev-only, in the `probe` dependency group, never in the app's requirements.
- One file open at a time. Dirty means `text != board_text`, never a flag.
- Every commit passes `ruff check .`, `ruff format --check .`, and `pytest`. The ruff rule set is pinned with `select`; `E501` is ignored because the formatter wraps code, and `ASYNC109` because the transport interface takes timeouts by design.

## Review Focus

1. **A file that is not valid UTF-8** (a `.py` saved in Latin-1): the user sees "NAME isn't a text file.", nothing opens, no crash. Pinned by `test_open_file_rejects_non_utf8` in Task 8.
2. **A file whose length is an exact multiple of the read chunk size**, delivered one byte per notification: the read completes with no extra continuation and no infinite loop. Pinned by `test_read_file_exact_multiple_of_chunk` in Task 4 and the one-byte split sizes in Task 2.
3. **The connection drops mid-save**: the document stays dirty, the session reports the drop, and no exception escapes the idle task. Pinned by `test_drop_during_save_keeps_document_dirty` in Task 8.
4. **The user keeps typing during a save**: the document is still dirty afterward and the idle timer still fires. Pinned by `test_typing_during_save_keeps_dirty` in Task 8.
5. **Empty files**: reading a zero-byte file returns `b""` and saving an empty editor completes with one reply. Pinned by `test_read_empty_file` and `test_write_empty_file` in Task 4.

---

## File Structure

```
pyproject.toml                       Briefcase + PEP 621 metadata, dependency groups, pytest, ruff
.gitignore
.github/workflows/ci.yml             ruff + pytest on a macOS runner
src/pyscribble/
  __init__.py
  __main__.py                        Briefcase entry point
  app.py                             PyScribBLE(toga.App): window, transport choice, session, screen switching, commands, on_exit
  constants.py                       the tunables
  preferences.py                     RememberedBoard, load(), save() for last_board.json
  document.py                        Document dataclass
  session.py                         BoardSession: state machine, file list, document, idle auto-save, drop recovery
  protocol/__init__.py
  protocol/filetransfer.py           packet dataclasses, StreamParser, UUIDs, Status, Command, ProtocolError
  protocol/client.py                 FileTransferClient and its errors
  ble/__init__.py
  ble/transport.py                   Transport/Connection protocols, Device, errors
  ble/fake.py                        FakeBoard, FakeTransport, FakeConnection
  ble/corebluetooth.py               CoreBluetoothTransport, CoreBluetoothConnection (Rubicon)
  ui/__init__.py
  ui/messages.py                     every user-facing sentence, describe(), is_known()
  ui/topbar.py                       TopBar helper
  ui/connect.py                      ConnectScreen
  ui/files.py                        FilesScreen
  ui/editor.py                       EditorScreen
tools/__init__.py
tools/bleak_probe.py                 BleakTransport (dev only) and a small CLI
tests/__init__.py
tests/conftest.py                    TOGA_BACKEND, --board/--transport options, hardware skip, app fixtures
tests/pyscribble.py                  Briefcase test runner (template)
tests/test_constants.py
tests/test_filetransfer.py
tests/test_fake.py
tests/test_client.py
tests/test_document.py
tests/test_preferences.py
tests/test_session.py
tests/test_app.py                    screen tests on the dummy backend
tests/hardware/__init__.py
tests/hardware/test_board.py         opt-in tests against the real board
docs/manual-checks.md                the manual checklist
```

---

### Task 1: Project scaffold, tooling, and CI

**Files:**
- Create: `pyproject.toml`, `.gitignore`, `.github/workflows/ci.yml`
- Create: `src/pyscribble/__init__.py`, `src/pyscribble/__main__.py`, `src/pyscribble/app.py`, `src/pyscribble/constants.py`
- Create: `tests/__init__.py`, `tests/conftest.py`, `tests/pyscribble.py`, `tests/test_constants.py`

**Interfaces:**
- Consumes: nothing.
- Produces: `pyscribble.constants` with the names in Global Constraints; a `PyScribBLE(toga.App)` placeholder that Task 9 replaces; a venv at `.venv` with the `dev` group installed; `pytest` and `ruff` runnable from the repo root.

- [ ] **Step 1: Write `pyproject.toml`**

```toml
[project]
name = "pyscribble"
version = "0.1.0"
description = "A mobile Bluetooth CircuitPython editor."
readme = "README.md"
requires-python = ">= 3.14"
license = "BSD-3-Clause"
license-files = ["LICENSE"]
authors = [{name = "Kattni", email = "hello@kattni.com"}]
dependencies = [
    # Pinned to a commit until the package is on PyPI.
    "toga-code-editor @ git+https://github.com/kattni/toga-code-editor.git@f8c7343",
]

[project.urls]
homepage = "https://github.com/kattni/pyscribble"

[dependency-groups]
test = [
    "pytest >= 9",
    "pytest-asyncio >= 1.4",
    "toga-dummy >= 0.5.7",
]
dev = [
    {include-group = "test"},
    "toga-core >= 0.5.7",
    "rubicon-objc >= 0.5.7",
    "toga-code-editor @ git+https://github.com/kattni/toga-code-editor.git@f8c7343",
    "briefcase >= 0.4.5",
    "ruff",
]
probe = [
    # Dev-only transport used to validate the codec against a real board (tools/bleak_probe.py).
    "bleak >= 3",
]

[tool.briefcase]
project_name = "PyScribBLE"
bundle = "com.kattni"
version = "0.1.0"
url = "https://github.com/kattni/pyscribble"
license = "BSD-3-Clause"
license-files = ["LICENSE"]
author = "Kattni"
author_email = "hello@kattni.com"

[tool.briefcase.app.pyscribble]
formal_name = "PyScribBLE"
description = "A mobile Bluetooth CircuitPython editor."
long_description = """Edit the Python files on a CircuitPython board over Bluetooth Low Energy.
"""
sources = [
    "src/pyscribble",
]
test_sources = [
    "tests",
]
requires = []
test_requires = [
    "pytest",
    "pytest-asyncio",
    "toga-dummy",
]
permission.bluetooth = "PyScribBLE connects to your CircuitPython board over Bluetooth."

[tool.briefcase.app.pyscribble.macOS]
universal_build = true
requires = [
    "toga-cocoa ~= 0.5.7",
    "std-nslog ~= 2.0.0",
    "rubicon-objc >= 0.5.7",
]

[tool.briefcase.app.pyscribble.iOS]
requires = [
    "toga-iOS ~= 0.5.7",
    "std-nslog ~= 2.0.0",
    "rubicon-objc >= 0.5.7",
]

[tool.pytest.ini_options]
asyncio_mode = "auto"
asyncio_default_fixture_loop_scope = "function"
testpaths = ["tests"]
pythonpath = ["src", "."]
markers = [
    "hardware: needs a bonded CircuitPython board; run with --board NAME",
]

[tool.ruff]
line-length = 88
target-version = "py314"
extend-exclude = ["build", "dist"]

[tool.ruff.lint]
select = ["E", "W", "F", "UP", "B", "ASYNC", "C4", "I"]
# E501: the formatter wraps code; long strings and asserts stay readable.
# ASYNC109: the transport interface takes timeouts by design.
ignore = ["E501", "ASYNC109"]

[tool.ruff.lint.isort]
known-first-party = ["pyscribble"]
```

- [ ] **Step 2: Write `.gitignore`**

```
.venv/
build/
dist/
logs/
__pycache__/
*.pyc
.pytest_cache/
.ruff_cache/
*.egg-info/
.DS_Store
```

- [ ] **Step 3: Write the package skeleton**

`src/pyscribble/__init__.py`:

```python
"""PyScribBLE: a mobile Bluetooth CircuitPython editor."""
```

`src/pyscribble/__main__.py`:

```python
from pyscribble.app import main

if __name__ == "__main__":
    main().main_loop()
```

`src/pyscribble/app.py` (placeholder; Task 9 replaces it):

```python
"""PyScribBLE application. This placeholder shows a window; Task 9 builds the real app."""

import toga

from pyscribble.constants import WINDOW_SIZE


class PyScribBLE(toga.App):
    def startup(self):
        self.main_window = toga.MainWindow(title=self.formal_name, size=WINDOW_SIZE)
        self.main_window.content = toga.Box(
            children=[toga.Label("PyScribBLE", margin=10)]
        )
        self.main_window.show()


def main():
    return PyScribBLE()
```

`tests/__init__.py`: empty file.

`tests/conftest.py`:

```python
"""Test configuration. Toga's dummy backend is selected before toga is imported anywhere."""

import os

os.environ.setdefault("TOGA_BACKEND", "toga_dummy")
```

`tests/pyscribble.py` (Briefcase's test runner, so `briefcase dev --test` works):

```python
import os
import sys
import tempfile
from pathlib import Path

import pytest


def run_tests():
    project_path = Path(__file__).parent.parent
    os.chdir(project_path)

    args = sys.argv[1:]
    if len(args) == 0:
        args = ["tests"]

    returncode = pytest.main(
        [
            "-vv",
            "--color=no",
            "-o",
            f"cache_dir={tempfile.gettempdir()}/.pytest_cache",
            *args,
        ]
    )

    print(f">>>>>>>>>> EXIT {returncode} <<<<<<<<<<")


if __name__ == "__main__":
    run_tests()
```

- [ ] **Step 4: Create the development environment**

Run from the repo root:

```bash
uv venv --python 3.14 && uv pip install --group dev && uv pip install --group probe
```

Expected: `.venv` exists; `uv pip list` shows `toga-core 0.5.7`, `toga-dummy 0.5.7`, `toga-code-editor 0.1.0.dev0`, `pytest`, `pytest-asyncio`, `ruff`, `briefcase`, `rubicon-objc`, `bleak`. Every later `pytest`, `ruff`, and `briefcase` command in this plan means `.venv/bin/pytest`, `.venv/bin/ruff`, and `.venv/bin/briefcase`.

- [ ] **Step 5: Write the failing constants test**

`tests/test_constants.py`:

```python
from pyscribble import constants


def test_constants_match_the_spec_table():
    assert constants.READ_CHUNK_SIZE == 512
    assert constants.PACKET_TIMEOUT == 10
    assert constants.PAIRING_TIMEOUT == 60
    assert constants.CONNECT_TIMEOUT == 15
    assert constants.RECONNECT_TIMEOUT == 10
    assert constants.SCAN_HINT_SECONDS == 10
    assert constants.IDLE_AUTOSAVE_SECONDS == 60
    assert constants.WINDOW_SIZE == (400, 760)
```

- [ ] **Step 6: Run it to verify it fails**

Run: `pytest tests/test_constants.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'pyscribble.constants'`

- [ ] **Step 7: Write `src/pyscribble/constants.py`**

```python
"""Every tunable number, in one place.

These are the spec's starting values, not promises. Tune them here and nowhere else.
"""

READ_CHUNK_SIZE = 512
"""Bytes requested per read packet."""

PACKET_TIMEOUT = 10.0
"""Seconds for one packet exchange on the transfer characteristic."""

PAIRING_TIMEOUT = 60.0
"""Seconds for the client's start step, which may wait on the system pairing prompt."""

CONNECT_TIMEOUT = 15.0
"""Seconds for a connect attempt the user asked for."""

RECONNECT_TIMEOUT = 10.0
"""Seconds for the quiet reconnect on launch and after a dropped connection."""

SCAN_HINT_SECONDS = 10.0
"""Seconds of scanning with no board before the pairing instructions take over."""

IDLE_AUTOSAVE_SECONDS = 60.0
"""Seconds of no typing, with unsaved changes, before the session saves on its own."""

WINDOW_SIZE = (400, 760)
"""The macOS window, phone-shaped, so the Mac shows the mobile layout."""
```

- [ ] **Step 8: Run the test to verify it passes**

Run: `pytest tests/test_constants.py -v`
Expected: PASS

- [ ] **Step 9: Lint and format**

Run: `ruff check --fix . && ruff format .`
Expected: `All checks passed!` and files reformatted if needed. The `--fix` wraps long import lines; CI runs the check without it, on the committed result. Re-run `pytest` afterwards; expected PASS.

- [ ] **Step 10: Smoke-test Briefcase with Python 3.14 and the git dependency**

Run: `briefcase dev`
Expected: Briefcase builds its dev environment, installs `toga-cocoa`, `std-nslog`, `rubicon-objc`, and `toga-code-editor` from git, and a window titled "PyScribBLE" opens showing the label. Close the window. If Briefcase reports that no Python 3.14 support package exists for macOS, stop and report it: that changes the Python floor and is the user's call.

- [ ] **Step 11: Write the CI workflow**

`.github/workflows/ci.yml`:

```yaml
name: CI

on:
  push:
  pull_request:

jobs:
  test:
    runs-on: macos-latest
    steps:
      - uses: actions/checkout@v4
      - uses: astral-sh/setup-uv@v6
        with:
          python-version: "3.14"
      - name: Install
        run: |
          uv venv --python 3.14
          uv pip install --group dev
      - name: Lint
        run: |
          .venv/bin/ruff check .
          .venv/bin/ruff format --check .
      - name: Test
        run: .venv/bin/pytest
```

- [ ] **Step 12: Commit**

```bash
git add pyproject.toml .gitignore .github/workflows/ci.yml src/pyscribble tests
git commit -m "Scaffold the Briefcase project, test tooling, and CI"
```

---

### Task 2: Protocol codec and stream parser

**Files:**
- Create: `src/pyscribble/protocol/__init__.py`, `src/pyscribble/protocol/filetransfer.py`
- Test: `tests/test_filetransfer.py`

**Interfaces:**
- Consumes: nothing.
- Produces, in `pyscribble.protocol.filetransfer`:
  - `PROTOCOL_VERSION = 4`, `SERVICE_UUID: UUID`, `VERSION_CHARACTERISTIC: UUID`, `TRANSFER_CHARACTERISTIC: UUID`, `DIRECTORY_FLAG = 0x01`
  - `class Command(IntEnum)`, `class Status(IntEnum)` with `OK = 0x01`, `ERROR = 0x02`, `READ_ONLY = 0x05`
  - `class ProtocolError(Exception)`
  - Frozen dataclasses, each with `COMMAND`, `HEADER`, `tail_length(header: bytes) -> int`, `pack() -> bytes`, `unpack(raw: bytes)`:
    `ReadRequest(path, offset, chunk_size)`, `ReadResponse(status, offset, total_length, data)`, `ReadContinuation(offset, chunk_size)`,
    `WriteRequest(path, offset, mtime_ns, total_size)`, `WriteResponse(status, offset, truncated_time_ns, free_space)`, `WriteData(offset, data)`,
    `DeleteRequest(path)`, `DeleteResponse(status)`, `ListdirRequest(path)`, `ListdirEntry(status, entry_number, total_entries, flags, mtime_ns, size, name)`
  - `REQUEST_PACKETS` and `RESPONSE_PACKETS` tuples of those classes
  - `class StreamParser` with `__init__(packet_types)` and `feed(data: bytes) -> list`

The byte layouts come from the spec's section 3 and the protocol README. All integers are little-endian. Paths are UTF-8, absolute, unterminated.

- [ ] **Step 1: Write the failing tests**

`tests/test_filetransfer.py`:

```python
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
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `pytest tests/test_filetransfer.py -v`
Expected: FAIL at import with `ModuleNotFoundError: No module named 'pyscribble.protocol'`

- [ ] **Step 3: Write the codec**

`src/pyscribble/protocol/__init__.py`:

```python
"""The CircuitPython BLE file transfer protocol: a sans-I/O codec and an async client."""
```

`src/pyscribble/protocol/filetransfer.py`:

```python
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


class ProtocolError(Exception):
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
        path = _slice(raw, cls.HEADER.size, path_length).decode("utf-8")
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
        path = _slice(raw, cls.HEADER.size, path_length).decode("utf-8")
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
        return cls(_slice(raw, cls.HEADER.size, path_length).decode("utf-8"))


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
        return cls(_slice(raw, cls.HEADER.size, path_length).decode("utf-8"))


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
        name = _slice(raw, cls.HEADER.size, name_length).decode("utf-8")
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
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `pytest tests/test_filetransfer.py -v`
Expected: all PASS (36 tests).

- [ ] **Step 5: Lint, format, and commit**

Run: `ruff check --fix . && ruff format . && pytest`
Expected: clean and PASS.

```bash
git add src/pyscribble/protocol tests/test_filetransfer.py
git commit -m "Add the sans-I/O file transfer codec and stream parser"
```

---

### Task 3: Transport interface and the fake board

**Files:**
- Create: `src/pyscribble/ble/__init__.py`, `src/pyscribble/ble/transport.py`, `src/pyscribble/ble/fake.py`
- Test: `tests/test_fake.py`

**Interfaces:**
- Consumes: the codec from Task 2.
- Produces, in `pyscribble.ble.transport`: `Device(id: str, name: str | None, rssi: int)`; errors `BluetoothError`, `BluetoothOff`, `BluetoothUnauthorized`, `ConnectTimeout`, `PairingFailed`, `ServiceNotFound`, `Disconnected`; protocols `Transport` and `Connection` exactly as in the spec's section 5, plus `ServiceNotFound`, which the spec's text implies for a board without the file transfer service.
- Produces, in `pyscribble.ble.fake`: `FakeBoard(files=None, *, directories=(), name="CIRCUITPY", device_id="fake-board-0001", version=4, notification_size=20, free_space=64, max_read_chunk=None, read_only=False, refuse_pairing=False, bluetooth_state="on", advertises=True, silent=False, drop_after_requests=None)` with `files: dict[str, bytes]`, `requests: list`, `connections: list`, `device: Device`, `handle(request) -> list`, `drop()`; `FakeTransport(board)` implementing `Transport`; `FakeConnection` implementing `Connection`.

The fake board is the server side of the protocol. It reuses the codec's packet classes, which is why Task 2 gave every request packet an `unpack()` too.

- [ ] **Step 1: Write the failing tests**

`tests/test_fake.py`:

```python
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


async def test_scan_finds_the_board_only_for_its_service():
    b = board()
    transport = FakeTransport(b)
    found = []
    transport.start_scan(SERVICE_UUID, found.append)
    await settle()
    assert found == [Device(id="fake-board-0001", name="CIRCUITPY", rssi=-50)]
    transport.stop_scan()
    assert transport.scanning is False
    quiet = FakeTransport(board(advertises=False))
    found.clear()
    quiet.start_scan(SERVICE_UUID, found.append)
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
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `pytest tests/test_fake.py -v`
Expected: FAIL at import with `ModuleNotFoundError: No module named 'pyscribble.ble'`

- [ ] **Step 3: Write the transport interface**

`src/pyscribble/ble/__init__.py`:

```python
"""Bluetooth transports. Only app.py chooses one; everything else sees the interface."""
```

`src/pyscribble/ble/transport.py`:

```python
"""The Bluetooth transport interface.

A transport scans and connects. A connection reads, writes, and subscribes by
characteristic UUID. Nothing above this module knows which platform it runs on.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol
from uuid import UUID


@dataclass(frozen=True)
class Device:
    id: str
    """Platform identifier: the CBPeripheral identifier on Apple platforms."""
    name: str | None
    rssi: int


class BluetoothError(Exception):
    """Base class for transport failures."""


class BluetoothOff(BluetoothError):
    """Bluetooth is powered off or unavailable."""


class BluetoothUnauthorized(BluetoothError):
    """The app is not allowed to use Bluetooth."""


class ConnectTimeout(BluetoothError):
    """The board did not accept a connection in time, or could not be found."""


class PairingFailed(BluetoothError):
    """The system pairing step did not complete."""


class ServiceNotFound(BluetoothError):
    """The board does not offer the file transfer service."""


class Disconnected(BluetoothError):
    """The connection dropped, or was closed, with work in flight."""


NotifyCallback = Callable[[bytes], None]
DisconnectCallback = Callable[[Exception | None], None]
FoundCallback = Callable[[Device], None]


class Connection(Protocol):
    device: Device
    max_write_length: int
    on_disconnect: DisconnectCallback
    """Called once when the link closes: ``None`` for a requested close, else the error."""

    async def read(self, characteristic: UUID) -> bytes: ...

    async def write(self, characteristic: UUID, data: bytes) -> None:
        """Write without response. Splits at ``max_write_length`` and awaits flow control."""
        ...

    async def subscribe(
        self, characteristic: UUID, on_notify: NotifyCallback
    ) -> None: ...

    async def disconnect(self) -> None: ...


class Transport(Protocol):
    async def wait_ready(self) -> None:
        """Return once Bluetooth is on and authorized; raise BluetoothOff or BluetoothUnauthorized."""
        ...

    def start_scan(self, service: UUID, on_found: FoundCallback) -> None: ...

    def stop_scan(self) -> None: ...

    async def connect(self, device: Device, timeout: float) -> Connection: ...

    async def reconnect(self, device_id: str, timeout: float) -> Connection:
        """Connect to a remembered board by identifier, without scanning."""
        ...
```

- [ ] **Step 4: Write the fake board**

`src/pyscribble/ble/fake.py`:

```python
"""An in-memory board for tests.

``FakeBoard`` is the server side of the file transfer protocol over a dictionary
filesystem. ``FakeTransport`` and ``FakeConnection`` implement the transport
interface over it, delivering replies as notifications split at a configurable
size so the client's stream reassembly is exercised. Knobs on the board inject the
failures the app must handle.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from uuid import UUID

from pyscribble.ble.transport import (
    BluetoothOff,
    BluetoothUnauthorized,
    ConnectTimeout,
    Device,
    Disconnected,
    PairingFailed,
)
from pyscribble.protocol.filetransfer import (
    DIRECTORY_FLAG,
    PROTOCOL_VERSION,
    REQUEST_PACKETS,
    SERVICE_UUID,
    TRANSFER_CHARACTERISTIC,
    VERSION_CHARACTERISTIC,
    DeleteRequest,
    DeleteResponse,
    ListdirEntry,
    ListdirRequest,
    ReadContinuation,
    ReadRequest,
    ReadResponse,
    Status,
    StreamParser,
    WriteData,
    WriteRequest,
    WriteResponse,
)

FAKE_RSSI = -50


def _normalize(path: str) -> str:
    return path if path == "/" else path.rstrip("/")


def _parent(path: str) -> str:
    head = path.rsplit("/", 1)[0]
    return head or "/"


class FakeBoard:
    def __init__(
        self,
        files: dict[str, bytes] | None = None,
        *,
        directories=(),
        name: str | None = "CIRCUITPY",
        device_id: str = "fake-board-0001",
        version: int = PROTOCOL_VERSION,
        notification_size: int = 20,
        free_space: int = 64,
        max_read_chunk: int | None = None,
        read_only: bool = False,
        refuse_pairing: bool = False,
        bluetooth_state: str = "on",
        advertises: bool = True,
        silent: bool = False,
        drop_after_requests: int | None = None,
    ):
        self.files: dict[str, bytes] = dict(files or {})
        self.directories: set[str] = {"/"} | {_normalize(d) for d in directories}
        for path in self.files:
            self.directories.add(_parent(path))
        self.device = Device(id=device_id, name=name, rssi=FAKE_RSSI)
        self.version = version
        self.notification_size = notification_size
        self.free_space = free_space
        self.max_read_chunk = max_read_chunk
        self.read_only = read_only
        self.refuse_pairing = refuse_pairing
        self.bluetooth_state = bluetooth_state
        self.advertises = advertises
        self.silent = silent
        self.drop_after_requests = drop_after_requests
        self.requests: list = []
        self.connections: list[FakeConnection] = []
        self._writing: tuple[str, int, int] | None = None  # path, total size, mtime
        self._reading: str | None = None

    # --- the server side of the protocol ---

    def handle(self, request) -> list:
        self.requests.append(request)
        match request:
            case ListdirRequest(path=path):
                return self._listdir(_normalize(path))
            case ReadRequest(path=path, offset=offset, chunk_size=chunk_size):
                self._reading = path
                return self._read(path, offset, chunk_size)
            case ReadContinuation(offset=offset, chunk_size=chunk_size):
                if self._reading is None:
                    return [ReadResponse(Status.ERROR, 0, 0, b"")]
                return self._read(self._reading, offset, chunk_size)
            case WriteRequest(
                path=path, offset=offset, mtime_ns=mtime, total_size=total
            ):
                return self._write_start(path, offset, mtime, total)
            case WriteData(offset=offset, data=data):
                return self._write_data(offset, data)
            case DeleteRequest(path=path):
                return self._delete(path)
        raise TypeError(f"the fake board cannot handle {request!r}")

    def _listdir(self, path: str) -> list:
        if path not in self.directories:
            return [ListdirEntry(Status.ERROR, 0, 0, 0, 0, 0, "")]
        prefix = "/" if path == "/" else path + "/"
        children: dict[str, tuple[int, int]] = {}  # name -> (flags, size)
        for file_path, data in self.files.items():
            if file_path.startswith(prefix) and "/" not in file_path[len(prefix) :]:
                children[file_path[len(prefix) :]] = (0, len(data))
        for directory in self.directories:
            if directory == path:
                continue
            if directory.startswith(prefix) and "/" not in directory[len(prefix) :]:
                children[directory[len(prefix) :]] = (DIRECTORY_FLAG, 0)
        names = sorted(children)
        total = len(names)
        replies = [
            ListdirEntry(
                Status.OK, number, total, children[name][0], 0, children[name][1], name
            )
            for number, name in enumerate(names)
        ]
        replies.append(ListdirEntry(Status.OK, total, total, 0, 0, 0, ""))
        return replies

    def _read(self, path: str, offset: int, chunk_size: int) -> list:
        if path not in self.files:
            return [ReadResponse(Status.ERROR, 0, 0, b"")]
        data = self.files[path]
        size = (
            chunk_size
            if self.max_read_chunk is None
            else min(chunk_size, self.max_read_chunk)
        )
        return [
            ReadResponse(Status.OK, offset, len(data), data[offset : offset + size])
        ]

    def _write_start(self, path: str, offset: int, mtime: int, total: int) -> list:
        if self.read_only:
            return [WriteResponse(Status.READ_ONLY, offset, mtime, 0)]
        if _parent(path) not in self.directories:
            return [WriteResponse(Status.ERROR, offset, mtime, 0)]
        existing = self.files.get(path, b"")
        self.files[path] = existing[:total].ljust(total, b"\0")
        self._writing = (path, total, mtime)
        return [
            WriteResponse(
                Status.OK, offset, mtime, min(self.free_space, total - offset)
            )
        ]

    def _write_data(self, offset: int, data: bytes) -> list:
        if self._writing is None:
            return [WriteResponse(Status.ERROR, offset, 0, 0)]
        path, total, mtime = self._writing
        if offset + len(data) > total:
            return [WriteResponse(Status.ERROR, offset, mtime, 0)]
        current = bytearray(self.files[path])
        current[offset : offset + len(data)] = data
        self.files[path] = bytes(current)
        next_offset = offset + len(data)
        if next_offset >= total:
            self._writing = None
        return [
            WriteResponse(
                Status.OK, next_offset, mtime, min(self.free_space, total - next_offset)
            )
        ]

    def _delete(self, path: str) -> list:
        if self.read_only:
            return [DeleteResponse(Status.READ_ONLY)]
        if path in self.files:
            del self.files[path]
            return [DeleteResponse(Status.OK)]
        if path in self.directories and path != "/":
            self.directories.discard(path)
            for file_path in [p for p in self.files if p.startswith(path + "/")]:
                del self.files[file_path]
            return [DeleteResponse(Status.OK)]
        return [DeleteResponse(Status.ERROR)]

    # --- failure injection ---

    def drop(self) -> None:
        """Drop every live connection, as if the board reset or walked out of range."""
        for connection in list(self.connections):
            connection._close(expected=False)


class FakeTransport:
    def __init__(self, board: FakeBoard):
        self.board = board
        self.scanning = False
        self.scan_count = 0
        self.connect_count = 0

    async def wait_ready(self) -> None:
        self._check_power()

    def start_scan(self, service: UUID, on_found: Callable[[Device], None]) -> None:
        self.scanning = True
        self.scan_count += 1
        if self.board.advertises and service == SERVICE_UUID:
            asyncio.get_running_loop().call_soon(on_found, self.board.device)

    def stop_scan(self) -> None:
        self.scanning = False

    async def connect(self, device: Device, timeout: float) -> FakeConnection:
        return await self.reconnect(device.id, timeout)

    async def reconnect(self, device_id: str, timeout: float) -> FakeConnection:
        self._check_power()
        self.connect_count += 1
        if device_id != self.board.device.id:
            raise ConnectTimeout(device_id)
        connection = FakeConnection(self.board)
        self.board.connections.append(connection)
        return connection

    def _check_power(self) -> None:
        if self.board.bluetooth_state == "off":
            raise BluetoothOff()
        if self.board.bluetooth_state == "unauthorized":
            raise BluetoothUnauthorized()


class FakeConnection:
    def __init__(self, board: FakeBoard):
        self.board = board
        self.device = board.device
        self.max_write_length = 512
        self.on_disconnect: Callable[[Exception | None], None] = lambda exc: None
        self.closed = False
        self._parser = StreamParser(REQUEST_PACKETS)
        self._notify: Callable[[bytes], None] | None = None
        self._served = 0

    async def read(self, characteristic: UUID) -> bytes:
        self._check_open()
        if characteristic != VERSION_CHARACTERISTIC:
            raise KeyError(characteristic)
        if self.board.refuse_pairing:
            raise PairingFailed()
        return self.board.version.to_bytes(4, "little")

    async def write(self, characteristic: UUID, data: bytes) -> None:
        self._check_open()
        if characteristic != TRANSFER_CHARACTERISTIC:
            raise KeyError(characteristic)
        for request in self._parser.feed(data):
            self._serve(request)

    async def subscribe(
        self, characteristic: UUID, on_notify: Callable[[bytes], None]
    ) -> None:
        self._check_open()
        if characteristic != TRANSFER_CHARACTERISTIC:
            raise KeyError(characteristic)
        if self.board.refuse_pairing:
            raise PairingFailed()
        self._notify = on_notify

    async def disconnect(self) -> None:
        self._close(expected=True)

    # --- internals ---

    def _serve(self, request) -> None:
        replies = self.board.handle(request)
        self._served += 1
        if (
            self.board.drop_after_requests is not None
            and self._served >= self.board.drop_after_requests
        ):
            self._close(expected=False)
            return
        if self.board.silent:
            return
        stream = b"".join(reply.pack() for reply in replies)
        loop = asyncio.get_running_loop()
        size = self.board.notification_size
        for start in range(0, len(stream), size):
            loop.call_soon(self._deliver, stream[start : start + size])

    def _deliver(self, piece: bytes) -> None:
        if not self.closed and self._notify is not None:
            self._notify(piece)

    def _check_open(self) -> None:
        if self.closed:
            raise Disconnected("the fake board is not connected")

    def _close(self, *, expected: bool) -> None:
        if self.closed:
            return
        self.closed = True
        if self in self.board.connections:
            self.board.connections.remove(self)
        error = (
            None if expected else Disconnected("the fake board dropped the connection")
        )
        asyncio.get_running_loop().call_soon(self.on_disconnect, error)
```

- [ ] **Step 5: Run the tests to verify they pass**

Run: `pytest tests/test_fake.py -v`
Expected: all PASS (19 tests).

- [ ] **Step 6: Lint, format, and commit**

Run: `ruff check --fix . && ruff format . && pytest`
Expected: clean and PASS.

```bash
git add src/pyscribble/ble tests/test_fake.py
git commit -m "Add the transport interface and an in-memory fake board"
```

---

### Task 4: The file transfer client

**Files:**
- Create: `src/pyscribble/protocol/client.py`
- Test: `tests/test_client.py`

**Interfaces:**
- Consumes: `Connection`, `Disconnected` from Task 3; the codec from Task 2; `PACKET_TIMEOUT`, `READ_CHUNK_SIZE` from Task 1.
- Produces, in `pyscribble.protocol.client`:
  - `Entry(name: str, is_dir: bool, size: int, mtime_ns: int)` (frozen dataclass)
  - errors `FileTransferError`, `FileNotFound`, `ReadOnlyFilesystem`, `TransferTimeout`, `UnsupportedVersion`; `ProtocolError` re-exported from the codec
  - `FileTransferClient(connection, *, packet_timeout=PACKET_TIMEOUT, read_chunk_size=READ_CHUNK_SIZE)` with `version: int | None`, `async start()`, `async listdir(path) -> list[Entry]`, `async read_file(path) -> bytes`, `async write_file(path, data, mtime_ns) -> None`, `async delete_file(path) -> None`
  - The client chains `connection.on_disconnect`: it stores the handler already set on the connection, installs its own, and calls the stored one afterwards. The session therefore sets its handler **before** constructing the client.

- [ ] **Step 1: Write the failing tests**

`tests/test_client.py`:

```python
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
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `pytest tests/test_client.py -v`
Expected: FAIL at import with `ModuleNotFoundError: No module named 'pyscribble.protocol.client'`

- [ ] **Step 3: Write the client**

`src/pyscribble/protocol/client.py`:

```python
"""Async client for the file transfer protocol, driven over a Connection.

The client speaks bytes only. Text decoding belongs to the document layer. One
command runs at a time; replies arrive as notifications, are reassembled by the
stream parser, and are consumed from a queue by the command that is waiting.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass

from pyscribble.ble.transport import Connection, Disconnected
from pyscribble.constants import PACKET_TIMEOUT, READ_CHUNK_SIZE
from pyscribble.protocol.filetransfer import (
    PROTOCOL_VERSION,
    RESPONSE_PACKETS,
    TRANSFER_CHARACTERISTIC,
    VERSION_CHARACTERISTIC,
    DeleteRequest,
    DeleteResponse,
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


class FileTransferError(Exception):
    """Base class for errors the board reports or the client detects."""


class FileNotFound(FileTransferError):
    """The path does not exist on the board."""


class ReadOnlyFilesystem(FileTransferError):
    """The board's filesystem is read-only to the workflow right now."""


class TransferTimeout(FileTransferError):
    """The board did not reply within PACKET_TIMEOUT."""


class UnsupportedVersion(FileTransferError):
    """The board speaks a protocol version older than 4."""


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
        self._queue: asyncio.Queue = asyncio.Queue()
        self._lock = asyncio.Lock()
        self.version: int | None = None
        self._chained_on_disconnect = connection.on_disconnect
        connection.on_disconnect = self._on_disconnect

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

    async def listdir(self, path: str) -> list[Entry]:
        async with self._lock:
            self._drain()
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

    async def read_file(self, path: str) -> bytes:
        async with self._lock:
            self._drain()
            await self._send(
                ReadRequest(path, offset=0, chunk_size=self._read_chunk_size)
            )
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

    async def write_file(self, path: str, data: bytes, mtime_ns: int) -> None:
        async with self._lock:
            self._drain()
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

    async def delete_file(self, path: str) -> None:
        """Used by the hardware tests to remove their scratch file. The app never calls it."""
        async with self._lock:
            self._drain()
            await self._send(DeleteRequest(path))
            packet = await self._expect(DeleteResponse)
            if packet.status == Status.READ_ONLY:
                raise ReadOnlyFilesystem(path)
            if packet.status != Status.OK:
                raise FileNotFound(path)

    # --- plumbing ---

    async def _send(self, packet) -> None:
        log.debug("-> %s", type(packet).__name__)
        await self._connection.write(TRANSFER_CHARACTERISTIC, packet.pack())

    def _on_notify(self, data: bytes) -> None:
        log.debug("<- %d bytes", len(data))
        try:
            for packet in self._parser.feed(data):
                self._queue.put_nowait(packet)
        except ProtocolError as exc:
            self._queue.put_nowait(exc)

    def _on_disconnect(self, error: Exception | None) -> None:
        self._queue.put_nowait(_DISCONNECTED)
        self._chained_on_disconnect(error)

    def _drain(self) -> None:
        """Discard replies left over from a command that timed out."""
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
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `pytest tests/test_client.py -v`
Expected: all PASS (25 tests).

- [ ] **Step 5: Lint, format, and commit**

Run: `ruff check --fix . && ruff format . && pytest`
Expected: clean and PASS.

```bash
git add src/pyscribble/protocol/client.py tests/test_client.py
git commit -m "Add the async file transfer client"
```

---

### Task 5: Hardware test harness and the bleak probe transport

This task needs the Circuit Playground Bluefruit on the desk for its last two steps. Everything before that runs without it. If you are a subagent without the board, do every step up to and including the "skipped by default" check, commit, and report that the hardware runs are outstanding.

**Files:**
- Create: `tools/__init__.py`, `tools/bleak_probe.py`
- Create: `tests/hardware/__init__.py`, `tests/hardware/test_board.py`
- Modify: `tests/conftest.py`

**Interfaces:**
- Consumes: `Transport`, `Connection`, `Device`, errors from Task 3; `FileTransferClient`, `FileNotFound` from Task 4; `SERVICE_UUID` from Task 2; `CONNECT_TIMEOUT`, `PAIRING_TIMEOUT` from Task 1.
- Produces: pytest options `--board NAME` and `--transport {corebluetooth,bleak}`; a `make_transport` fixture returning `Callable[[asyncio.AbstractEventLoop], Transport]`; `tools.bleak_probe.BleakTransport`, a dev-only `Transport`. Task 6 reuses the harness unchanged by running it with the default `--transport corebluetooth`.

- [ ] **Step 1: Add the options and the skip rule to `tests/conftest.py`**

Replace the file with:

```python
"""Test configuration.

Toga's dummy backend is selected before toga is imported anywhere. The hardware
tests are skipped unless ``--board NAME`` names a bonded CircuitPython board.
"""

import os

os.environ.setdefault("TOGA_BACKEND", "toga_dummy")

import pytest  # noqa: E402


def pytest_addoption(parser):
    parser.addoption(
        "--board",
        action="store",
        default=None,
        metavar="NAME",
        help="advertised name of a bonded CircuitPython board; enables the hardware tests",
    )
    parser.addoption(
        "--transport",
        action="store",
        default="corebluetooth",
        choices=["corebluetooth", "bleak"],
        help="which transport the hardware tests drive (bleak is the dev-only probe)",
    )


def pytest_collection_modifyitems(config, items):
    if config.getoption("--board"):
        return
    skip = pytest.mark.skip(reason="hardware tests need --board NAME")
    for item in items:
        if "hardware" in item.keywords:
            item.add_marker(skip)


@pytest.fixture
def board_name(request):
    return request.config.getoption("--board")


@pytest.fixture
def make_transport(request):
    """A factory taking the running loop and returning the transport under test."""
    kind = request.config.getoption("--transport")

    def factory(loop):
        if kind == "bleak":
            from tools.bleak_probe import BleakTransport

            return BleakTransport()
        from pyscribble.ble.corebluetooth import CoreBluetoothTransport

        return CoreBluetoothTransport(loop)

    return factory
```

- [ ] **Step 2: Write the bleak transport and probe**

`tools/__init__.py`:

```python
"""Development tools. Nothing in this package ships inside the app."""
```

`tools/bleak_probe.py`:

```python
"""A dev-only Bluetooth transport over bleak, plus a small probe command.

This exists to validate the codec and client against a real board before the
Rubicon transport exists, and it stays useful for debugging afterwards. It is never
packaged into the app: bleak has no iOS backend and its Android backend needs
python-for-android.

Run the probe from the repo root:

    PYTHONPATH=src .venv/bin/python -m tools.bleak_probe --board CIRCUITPY
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from collections.abc import Callable
from uuid import UUID

from bleak import BleakClient, BleakScanner
from bleak.exc import BleakError

from pyscribble.ble.transport import ConnectTimeout, Device, Disconnected, PairingFailed
from pyscribble.constants import CONNECT_TIMEOUT, PAIRING_TIMEOUT
from pyscribble.protocol.client import FileTransferClient
from pyscribble.protocol.filetransfer import SERVICE_UUID

SCAN_TIMEOUT = 15.0


class BleakTransport:
    def __init__(self):
        self._scanner: BleakScanner | None = None
        self._tasks: set[asyncio.Task] = set()
        self._devices: dict[str, object] = {}

    async def wait_ready(self) -> None:
        return  # bleak raises from start_scan or connect if the adapter is unusable

    def start_scan(self, service: UUID, on_found: Callable[[Device], None]) -> None:
        def detected(ble_device, advertisement):
            self._devices[ble_device.address] = ble_device
            on_found(
                Device(
                    id=ble_device.address,
                    name=advertisement.local_name or ble_device.name,
                    rssi=advertisement.rssi,
                )
            )

        self._scanner = BleakScanner(detected, service_uuids=[str(service)])
        self._spawn(self._scanner.start())

    def stop_scan(self) -> None:
        if self._scanner is not None:
            self._spawn(self._scanner.stop())
            self._scanner = None

    async def connect(self, device: Device, timeout: float) -> BleakConnection:
        target = self._devices.get(device.id, device.id)
        return await BleakConnection.open(target, device, timeout)

    async def reconnect(self, device_id: str, timeout: float) -> BleakConnection:
        return await BleakConnection.open(
            device_id, Device(id=device_id, name=None, rssi=0), timeout
        )

    def _spawn(self, coroutine) -> None:
        task = asyncio.get_running_loop().create_task(coroutine)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)


class BleakConnection:
    def __init__(self, device: Device):
        self.device = device
        self.max_write_length = 20
        self.on_disconnect: Callable[[Exception | None], None] = lambda error: None
        self._client: BleakClient | None = None
        self._expected_close = False

    @classmethod
    async def open(cls, target, device: Device, timeout: float) -> BleakConnection:
        self = cls(device)
        self._client = BleakClient(
            target, disconnected_callback=self._disconnected, timeout=timeout
        )
        try:
            await self._client.connect()
        except (BleakError, TimeoutError, OSError) as exc:
            raise ConnectTimeout(str(exc)) from exc
        self.max_write_length = max(20, self._client.mtu_size - 3)
        return self

    async def read(self, characteristic: UUID) -> bytes:
        try:
            return bytes(await self._client.read_gatt_char(str(characteristic)))
        except BleakError as exc:
            raise _translate(exc) from exc

    async def write(self, characteristic: UUID, data: bytes) -> None:
        for start in range(0, len(data), self.max_write_length):
            chunk = data[start : start + self.max_write_length]
            try:
                await self._client.write_gatt_char(
                    str(characteristic), chunk, response=False
                )
            except BleakError as exc:
                raise _translate(exc) from exc

    async def subscribe(
        self, characteristic: UUID, on_notify: Callable[[bytes], None]
    ) -> None:
        try:
            await self._client.start_notify(
                str(characteristic),
                lambda _characteristic, data: on_notify(bytes(data)),
            )
        except BleakError as exc:
            raise _translate(exc) from exc

    async def disconnect(self) -> None:
        self._expected_close = True
        await self._client.disconnect()

    def _disconnected(self, _client) -> None:
        error = (
            None
            if self._expected_close
            else Disconnected("bleak reported a disconnect")
        )
        self.on_disconnect(error)


def _translate(exc: BleakError) -> Exception:
    text = str(exc).lower()
    if "authentic" in text or "encrypt" in text or "pair" in text:
        return PairingFailed(str(exc))
    if "not connected" in text or "disconnected" in text:
        return Disconnected(str(exc))
    return exc


async def find_board(transport, name: str, timeout: float = SCAN_TIMEOUT) -> Device:
    loop = asyncio.get_running_loop()
    found = loop.create_future()

    def on_found(device: Device) -> None:
        if device.name == name and not found.done():
            found.set_result(device)

    transport.start_scan(SERVICE_UUID, on_found)
    try:
        return await asyncio.wait_for(found, timeout)
    finally:
        transport.stop_scan()


async def probe(name: str) -> None:
    transport = BleakTransport()
    await transport.wait_ready()
    print(f"scanning for {name!r}...")
    device = await find_board(transport, name)
    print(f"found {device.name} ({device.id}), connecting...")
    connection = await transport.connect(device, CONNECT_TIMEOUT)
    client = FileTransferClient(connection)
    await asyncio.wait_for(client.start(), PAIRING_TIMEOUT)
    print(f"file transfer protocol version {client.version}")
    for entry in await client.listdir("/"):
        kind = "dir " if entry.is_dir else "file"
        print(f"  {kind} {entry.size:>7}  {entry.name}")
    print((await client.read_file("/boot_out.txt")).decode("utf-8", errors="replace"))
    await connection.disconnect()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Talk to a CircuitPython board over bleak."
    )
    parser.add_argument("--board", required=True, help="the board's advertised name")
    args = parser.parse_args(argv)
    try:
        asyncio.run(probe(args.board))
    except TimeoutError:
        print(
            f"no board named {args.board!r} seen within {SCAN_TIMEOUT:.0f} s",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
```

- [ ] **Step 3: Write the hardware tests**

`tests/hardware/__init__.py`: empty file.

`tests/hardware/test_board.py`:

```python
"""Opt-in tests against a real CircuitPython board.

Run them with the board bonded to this Mac and nearby:

    pytest -m hardware --board CIRCUITPY -v -s

They write only ``/pyscribble_test.py`` and delete it afterwards. They never touch
code.py, settings.toml, or anything else on the board. The first run on a Mac asks
for Bluetooth permission for the Python process; allow it and run again.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass

import pytest

from pyscribble.ble.transport import Disconnected
from pyscribble.constants import CONNECT_TIMEOUT, PAIRING_TIMEOUT
from pyscribble.protocol.client import FileNotFound, FileTransferClient
from pyscribble.protocol.filetransfer import SERVICE_UUID

pytestmark = pytest.mark.hardware

SCRATCH = "/pyscribble_test.py"
SCAN_TIMEOUT = 15.0
RELOAD_SETTLE_SECONDS = 2.0


def scratch_payload(size: int) -> bytes:
    header = b"# PyScribBLE hardware test scratch file\n"
    body = bytes(range(256)) * (size // 256 + 1)
    return (header + body)[:size]


async def find_board(transport, name: str):
    loop = asyncio.get_running_loop()
    found = loop.create_future()

    def on_found(device):
        if device.name == name and not found.done():
            found.set_result(device)

    transport.start_scan(SERVICE_UUID, on_found)
    try:
        return await asyncio.wait_for(found, SCAN_TIMEOUT)
    except TimeoutError:
        pytest.fail(
            f"no board named {name!r} seen within {SCAN_TIMEOUT:.0f} s. "
            "Is it powered, bonded with this Mac, and nearby?"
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
    await transport.wait_ready()
    device = await find_board(transport, board_name)
    connection = await transport.connect(device, CONNECT_TIMEOUT)
    client = FileTransferClient(connection)
    await asyncio.wait_for(client.start(), PAIRING_TIMEOUT)
    handle = Board(transport, device, connection, client)
    yield handle
    try:
        await handle.client.delete_file(SCRATCH)
    except FileNotFound, Disconnected:
        pass
    try:
        await handle.connection.disconnect()
    except Disconnected:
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
    connection = await board.transport.reconnect(board.device.id, CONNECT_TIMEOUT)
    client = FileTransferClient(connection)
    await asyncio.wait_for(client.start(), PAIRING_TIMEOUT)
    assert client.version >= 4
    board.connection = connection  # the fixture cleans up through these
    board.client = client
```

- [ ] **Step 4: Check that the hardware tests are skipped by default**

Run: `pytest -v`
Expected: every earlier test passes; the nine tests in `tests/hardware/test_board.py` show as SKIPPED with reason "hardware tests need --board NAME".

- [ ] **Step 5: Lint, format, and commit the harness**

Run: `ruff check --fix . && ruff format . && pytest`
Expected: clean and PASS.

```bash
git add tests/conftest.py tests/hardware tools
git commit -m "Add the hardware test harness and the bleak probe transport"
```

- [ ] **Step 6: Bond the board and run the probe** *(needs the board)*

With the Circuit Playground Bluefruit on the latest CircuitPython and powered:

1. Press reset. After the startup blinks, when the status light blinks blue quickly, press reset again. The board now accepts a new bond, at reduced power, so keep it close to the Mac.
2. Run: `PYTHONPATH=src .venv/bin/python -m tools.bleak_probe --board CIRCUITPY`
3. On the first run macOS asks whether Python may use Bluetooth. Allow it and run the command again if the first run timed out.
4. When the probe first touches the encrypted characteristic, macOS shows a pairing request from CIRCUITPY. Click Connect.

Expected output: the protocol version (4), a root listing including `boot_out.txt` and `code.py`, and the contents of `boot_out.txt` naming CircuitPython and the board.

- [ ] **Step 7: Run the hardware tests over bleak** *(needs the board)*

Run: `pytest -m hardware --board CIRCUITPY --transport bleak -v -s`
Expected: tests 1 through 7 and 9 PASS, with a throughput line printed by test 7. Test 8 is the open question from the spec's risk table: if it fails every time, the board's auto-reload drops the link. In that case add `@pytest.mark.xfail(reason="auto-reload drops the connection; the session reconnects", strict=True)` to test 8, note the finding in the commit message, and carry on. The session's quiet reconnect in Task 8 covers it either way.

If a test fails for another reason, the codec or client has a bug the fake did not model. Fix it in `protocol/`, add the case to the fake and its tests, and rerun. Commit with a message naming what the board taught us:

```bash
git add -A
git commit -m "Validate the codec and client against the Circuit Playground Bluefruit"
```

---

### Task 6: The CoreBluetooth transport

**Files:**
- Create: `src/pyscribble/ble/corebluetooth.py`
- Test: `tests/test_corebluetooth.py` (helpers only; the transport itself is verified by the hardware tests)

**Interfaces:**
- Consumes: `Transport`, `Connection`, `Device`, errors from Task 3; `SERVICE_UUID`, `VERSION_CHARACTERISTIC`, `TRANSFER_CHARACTERISTIC` from Task 2.
- Produces: `CoreBluetoothTransport(loop: asyncio.AbstractEventLoop)` implementing `Transport`; `CoreBluetoothConnection` implementing `Connection`; helpers `_uuid_from_cb(cbuuid) -> UUID` and `_translate(nserror) -> BluetoothError`.

**One design refinement over the spec's section 4.** The central manager runs on a private serial dispatch queue instead of the main queue, and every delegate callback hops onto the asyncio loop with `call_soon_threadsafe`. The main queue only drains when the main run loop runs, which Toga does in the app but pytest does not in the hardware tests. A private queue works in both places, and the Android transport will need the same hop. The spec is updated to say so.

- [ ] **Step 1: Write the failing helper tests**

`tests/test_corebluetooth.py`:

```python
import sys
from types import SimpleNamespace
from uuid import UUID

import pytest

if sys.platform != "darwin":
    pytest.skip("CoreBluetooth exists only on Apple platforms", allow_module_level=True)

from pyscribble.ble.corebluetooth import _translate, _uuid_from_cb  # noqa: E402
from pyscribble.ble.transport import BluetoothError, PairingFailed  # noqa: E402


def test_short_cbuuids_expand_to_the_bluetooth_base():
    assert _uuid_from_cb(SimpleNamespace(UUIDString="FEBB")) == UUID(
        "0000febb-0000-1000-8000-00805f9b34fb"
    )
    assert _uuid_from_cb(
        SimpleNamespace(UUIDString="ADAF0200-4669-6C65-5472-616E73666572")
    ) == UUID("adaf0200-4669-6c65-5472-616e73666572")


@pytest.mark.parametrize(
    "domain,code",
    [
        ("CBATTErrorDomain", 5),
        ("CBATTErrorDomain", 8),
        ("CBATTErrorDomain", 15),
        ("CBErrorDomain", 14),
    ],
)
def test_authentication_errors_become_pairing_failed(domain, code):
    error = SimpleNamespace(
        domain=domain, code=code, localizedDescription="Authentication is insufficient."
    )
    assert isinstance(_translate(error), PairingFailed)


def test_other_errors_stay_generic():
    error = SimpleNamespace(
        domain="CBErrorDomain", code=7, localizedDescription="The connection timed out."
    )
    translated = _translate(error)
    assert type(translated) is BluetoothError
    assert "timed out" in str(translated)
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `pytest tests/test_corebluetooth.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'pyscribble.ble.corebluetooth'`

- [ ] **Step 3: Write the transport**

`src/pyscribble/ble/corebluetooth.py`:

```python
"""CoreBluetooth transport for macOS and iOS, through Rubicon-ObjC.

The central manager runs on a private serial dispatch queue, so delegate callbacks
arrive on a background thread. Each callback converts what it needs into plain
Python values and hops onto the asyncio loop with ``call_soon_threadsafe`` before
touching any state. That keeps this module independent of the main run loop, which
Toga drives in the app but pytest does not drive in the hardware tests.

Four things decide whether this works, and each is named where it happens:
readiness, retention, flow control, and pairing.
"""

from __future__ import annotations

import asyncio
import ctypes
import ctypes.util
import logging
from collections.abc import Callable
from uuid import UUID

from rubicon.objc import (
    NSArray,
    NSObject,
    ObjCClass,
    ObjCInstance,
    ObjCProtocol,
    objc_method,
    py_from_ns,
)
from rubicon.objc.runtime import load_library

from pyscribble.ble.transport import (
    BluetoothError,
    BluetoothOff,
    BluetoothUnauthorized,
    ConnectTimeout,
    Device,
    Disconnected,
    PairingFailed,
    ServiceNotFound,
)
from pyscribble.protocol.filetransfer import (
    TRANSFER_CHARACTERISTIC,
    VERSION_CHARACTERISTIC,
)

log = logging.getLogger(__name__)

load_library("CoreBluetooth")
CBCentralManager = ObjCClass("CBCentralManager")
CBUUID = ObjCClass("CBUUID")
NSUUID = ObjCClass("NSUUID")
NSData = ObjCClass("NSData")
CBCentralManagerDelegate = ObjCProtocol("CBCentralManagerDelegate")
CBPeripheralDelegate = ObjCProtocol("CBPeripheralDelegate")

# CBManagerState
_STATE_UNAUTHORIZED = 3
_STATE_POWERED_ON = 5
# CBCharacteristicWriteType
_WRITE_WITHOUT_RESPONSE = 1
# NSError codes that mean the OS pairing step did not complete:
# CBATTError insufficientAuthentication, insufficientAuthorization, insufficientEncryption
_ATT_AUTHENTICATION_CODES = {5, 8, 15}
# CBError peerRemovedPairingInformation
_CB_PEER_REMOVED_PAIRING = 14
_BLUETOOTH_BASE_SUFFIX = "-0000-1000-8000-00805F9B34FB"

_libsystem = ctypes.CDLL(ctypes.util.find_library("System"))
_libsystem.dispatch_queue_create.restype = ctypes.c_void_p
_libsystem.dispatch_queue_create.argtypes = [ctypes.c_char_p, ctypes.c_void_p]


def _make_queue(label: str) -> ObjCInstance:
    """A private serial dispatch queue, wrapped as the ObjC object it is."""
    return ObjCInstance(
        ctypes.c_void_p(_libsystem.dispatch_queue_create(label.encode(), None))
    )


def _uuid_from_cb(cbuuid) -> UUID:
    """CoreBluetooth shortens Bluetooth-base UUIDs to 16 or 32 bits; expand them back."""
    text = str(cbuuid.UUIDString)
    if len(text) == 4:
        text = f"0000{text}{_BLUETOOTH_BASE_SUFFIX}"
    elif len(text) == 8:
        text = f"{text}{_BLUETOOTH_BASE_SUFFIX}"
    return UUID(text)


def _cbuuid(uuid: UUID):
    return CBUUID.UUIDWithString(str(uuid).upper())


def _describe(error) -> str | None:
    return None if error is None else str(error.localizedDescription)


def _translate(error) -> BluetoothError:
    """Map an NSError from CoreBluetooth onto the transport's errors."""
    domain = str(error.domain)
    code = int(error.code)
    text = str(error.localizedDescription)
    if (domain == "CBATTErrorDomain" and code in _ATT_AUTHENTICATION_CODES) or (
        domain == "CBErrorDomain" and code == _CB_PEER_REMOVED_PAIRING
    ):
        return PairingFailed(text)
    return BluetoothError(text)


class _CentralDelegate(NSObject, protocols=[CBCentralManagerDelegate]):
    transport = None  # set right after init; Rubicon objects accept Python attributes

    @objc_method
    def centralManagerDidUpdateState_(self, central) -> None:
        self.transport._post(self.transport._state_changed, int(central.state))

    @objc_method
    def centralManager_didDiscoverPeripheral_advertisementData_RSSI_(
        self, central, peripheral, advertisementData, rssi
    ) -> None:
        local_name = advertisementData.objectForKey("kCBAdvDataLocalName")
        name = None if local_name is None else str(local_name)
        self.transport._post(
            self.transport._discovered, peripheral, name, int(rssi.intValue)
        )

    @objc_method
    def centralManager_didConnectPeripheral_(self, central, peripheral) -> None:
        self.transport._post(self.transport._connected, peripheral)

    @objc_method
    def centralManager_didFailToConnectPeripheral_error_(
        self, central, peripheral, error
    ) -> None:
        self.transport._post(
            self.transport._connect_failed, peripheral, _describe(error)
        )

    @objc_method
    def centralManager_didDisconnectPeripheral_error_(
        self, central, peripheral, error
    ) -> None:
        self.transport._post(self.transport._disconnected, peripheral, _describe(error))


class _PeripheralDelegate(NSObject, protocols=[CBPeripheralDelegate]):
    connection = None  # set right after init

    @objc_method
    def peripheral_didDiscoverServices_(self, peripheral, error) -> None:
        self.connection._post(self.connection._services_discovered, _describe(error))

    @objc_method
    def peripheral_didDiscoverCharacteristicsForService_error_(
        self, peripheral, service, error
    ) -> None:
        self.connection._post(
            self.connection._characteristics_discovered, service, _describe(error)
        )

    @objc_method
    def peripheral_didUpdateValueForCharacteristic_error_(
        self, peripheral, characteristic, error
    ) -> None:
        key = _uuid_from_cb(characteristic.UUID)
        if error is not None:
            self.connection._post(self.connection._value_failed, key, _translate(error))
            return
        value = characteristic.value
        data = b"" if value is None else bytes(py_from_ns(value))
        self.connection._post(self.connection._value_updated, key, data)

    @objc_method
    def peripheral_didUpdateNotificationStateForCharacteristic_error_(
        self, peripheral, characteristic, error
    ) -> None:
        key = _uuid_from_cb(characteristic.UUID)
        failure = None if error is None else _translate(error)
        self.connection._post(self.connection._notify_state_updated, key, failure)

    @objc_method
    def peripheralIsReadyToSendWriteWithoutResponse_(self, peripheral) -> None:
        self.connection._post(self.connection._ready_to_write)


class CoreBluetoothTransport:
    def __init__(self, loop: asyncio.AbstractEventLoop):
        self._loop = loop
        self._queue = _make_queue("com.kattni.pyscribble.ble")
        self._delegate = _CentralDelegate.alloc().init()
        self._delegate.transport = self
        self._state: int | None = None
        self._state_waiters: list[asyncio.Future] = []
        # Retention: CoreBluetooth drops a CBPeripheral nobody holds. Everything
        # discovered or retrieved lives in this dictionary until the transport dies.
        self._peripherals: dict[str, ObjCInstance] = {}
        self._names: dict[str, str | None] = {}
        self._connect_futures: dict[str, asyncio.Future] = {}
        self._connections: dict[str, CoreBluetoothConnection] = {}
        self._on_found: Callable[[Device], None] | None = None
        self._manager = CBCentralManager.alloc().initWithDelegate(
            self._delegate, queue=self._queue
        )

    def _post(self, callback, *args) -> None:
        self._loop.call_soon_threadsafe(callback, *args)

    # --- readiness ---

    async def wait_ready(self) -> None:
        if self._state is None:
            future = self._loop.create_future()
            self._state_waiters.append(future)
            await future
        self._raise_unless_on()

    def _raise_unless_on(self) -> None:
        if self._state == _STATE_POWERED_ON:
            return
        if self._state == _STATE_UNAUTHORIZED:
            raise BluetoothUnauthorized()
        raise BluetoothOff()

    def _state_changed(self, state: int) -> None:
        log.info("CoreBluetooth state is now %d", state)
        self._state = state
        waiters, self._state_waiters = self._state_waiters, []
        for future in waiters:
            if not future.done():
                future.set_result(None)

    # --- scanning ---

    def start_scan(self, service: UUID, on_found: Callable[[Device], None]) -> None:
        self._on_found = on_found
        self._manager.scanForPeripheralsWithServices(
            NSArray.arrayWithObject(_cbuuid(service)), options=None
        )

    def stop_scan(self) -> None:
        self._on_found = None
        self._manager.stopScan()

    def _discovered(self, peripheral, name: str | None, rssi: int) -> None:
        identifier = str(peripheral.identifier.UUIDString)
        self._peripherals[identifier] = peripheral
        if name is None and peripheral.name is not None:
            name = str(peripheral.name)
        self._names[identifier] = name
        if self._on_found is not None:
            self._on_found(Device(id=identifier, name=name, rssi=rssi))

    # --- connecting ---

    async def connect(self, device: Device, timeout: float) -> CoreBluetoothConnection:
        peripheral = self._peripherals.get(device.id)
        if peripheral is None:
            return await self.reconnect(device.id, timeout)
        return await self._connect_peripheral(peripheral, timeout)

    async def reconnect(
        self, device_id: str, timeout: float
    ) -> CoreBluetoothConnection:
        await self.wait_ready()
        try:
            UUID(device_id)
        except ValueError:
            raise ConnectTimeout(
                f"{device_id!r} is not a CoreBluetooth identifier"
            ) from None
        identifiers = NSArray.arrayWithObject(
            NSUUID.alloc().initWithUUIDString(device_id)
        )
        known = self._manager.retrievePeripheralsWithIdentifiers(identifiers)
        if len(known) == 0:
            raise ConnectTimeout(
                f"this Mac does not know a board with identifier {device_id}"
            )
        peripheral = known[0]
        self._peripherals[device_id] = peripheral
        if peripheral.name is not None:
            self._names[device_id] = str(peripheral.name)
        return await self._connect_peripheral(peripheral, timeout)

    async def _connect_peripheral(
        self, peripheral, timeout: float
    ) -> CoreBluetoothConnection:
        await self.wait_ready()
        identifier = str(peripheral.identifier.UUIDString)
        future = self._loop.create_future()
        self._connect_futures[identifier] = future
        self._manager.connectPeripheral(peripheral, options=None)
        try:
            await asyncio.wait_for(future, timeout)
        except TimeoutError:
            self._manager.cancelPeripheralConnection(peripheral)
            raise ConnectTimeout(
                f"no answer from {self._names.get(identifier) or identifier} in {timeout:.0f} s"
            ) from None
        finally:
            self._connect_futures.pop(identifier, None)
        connection = CoreBluetoothConnection(
            self,
            peripheral,
            Device(id=identifier, name=self._names.get(identifier), rssi=0),
        )
        self._connections[identifier] = connection
        try:
            await asyncio.wait_for(connection._discover(), timeout)
        except TimeoutError:
            await connection.disconnect()
            raise ConnectTimeout("service discovery timed out") from None
        except BluetoothError:
            await connection.disconnect()
            raise
        return connection

    def _connected(self, peripheral) -> None:
        future = self._connect_futures.get(str(peripheral.identifier.UUIDString))
        if future is not None and not future.done():
            future.set_result(None)

    def _connect_failed(self, peripheral, description: str | None) -> None:
        future = self._connect_futures.get(str(peripheral.identifier.UUIDString))
        if future is not None and not future.done():
            future.set_exception(ConnectTimeout(description or "connection failed"))

    def _disconnected(self, peripheral, description: str | None) -> None:
        connection = self._connections.pop(str(peripheral.identifier.UUIDString), None)
        if connection is not None:
            connection._handle_disconnect(description)


class CoreBluetoothConnection:
    def __init__(self, transport: CoreBluetoothTransport, peripheral, device: Device):
        self._transport = transport
        self._loop = transport._loop
        self._peripheral = peripheral
        self.device = device
        self._delegate = _PeripheralDelegate.alloc().init()
        self._delegate.connection = self
        peripheral.delegate = self._delegate
        self.max_write_length = int(
            peripheral.maximumWriteValueLengthForType(_WRITE_WITHOUT_RESPONSE)
        )
        self.on_disconnect: Callable[[Exception | None], None] = lambda error: None
        self._characteristics: dict[UUID, ObjCInstance] = {}
        self._discovery: asyncio.Future | None = None
        self._pending_services = 0
        self._reads: dict[UUID, asyncio.Future] = {}
        self._notify_requests: dict[UUID, asyncio.Future] = {}
        self._subscribers: dict[UUID, Callable[[bytes], None]] = {}
        self._write_ready: asyncio.Future | None = None
        self._close_future: asyncio.Future | None = None
        self._closed = False

    def _post(self, callback, *args) -> None:
        self._loop.call_soon_threadsafe(callback, *args)

    # --- discovery ---

    async def _discover(self) -> None:
        self._discovery = self._loop.create_future()
        self._peripheral.discoverServices(None)
        await self._discovery
        if (
            VERSION_CHARACTERISTIC not in self._characteristics
            or TRANSFER_CHARACTERISTIC not in self._characteristics
        ):
            raise ServiceNotFound("the board does not offer the file transfer service")

    def _services_discovered(self, description: str | None) -> None:
        if description is not None:
            self._fail_discovery(BluetoothError(description))
            return
        services = list(self._peripheral.services or [])
        if not services:
            self._fail_discovery(ServiceNotFound("the board offers no services"))
            return
        self._pending_services = len(services)
        for service in services:
            self._peripheral.discoverCharacteristics(None, forService=service)

    def _characteristics_discovered(self, service, description: str | None) -> None:
        if description is not None:
            self._fail_discovery(BluetoothError(description))
            return
        for characteristic in service.characteristics or []:
            self._characteristics[_uuid_from_cb(characteristic.UUID)] = characteristic
        self._pending_services -= 1
        if (
            self._pending_services == 0
            and self._discovery is not None
            and not self._discovery.done()
        ):
            self._discovery.set_result(None)

    def _fail_discovery(self, error: Exception) -> None:
        if self._discovery is not None and not self._discovery.done():
            self._discovery.set_exception(error)

    def _characteristic(self, uuid: UUID):
        try:
            return self._characteristics[uuid]
        except KeyError:
            raise KeyError(
                f"characteristic {uuid} was not discovered on this board"
            ) from None

    # --- the Connection interface ---

    async def read(self, characteristic: UUID) -> bytes:
        self._check_open()
        native = self._characteristic(characteristic)
        future = self._loop.create_future()
        self._reads[characteristic] = future
        self._peripheral.readValueForCharacteristic(native)
        return await future

    async def subscribe(
        self, characteristic: UUID, on_notify: Callable[[bytes], None]
    ) -> None:
        # Pairing: the transfer characteristic is encrypted, so on a first connection
        # this call is where macOS shows its pairing prompt. A refusal arrives as an
        # authentication error, which _translate turns into PairingFailed.
        self._check_open()
        native = self._characteristic(characteristic)
        self._subscribers[characteristic] = on_notify
        future = self._loop.create_future()
        self._notify_requests[characteristic] = future
        self._peripheral.setNotifyValue(True, forCharacteristic=native)
        await future

    async def write(self, characteristic: UUID, data: bytes) -> None:
        native = self._characteristic(characteristic)
        for start in range(0, len(data), self.max_write_length):
            chunk = data[start : start + self.max_write_length]
            await self._wait_writable()
            self._peripheral.writeValue(
                NSData.dataWithBytes(chunk, length=len(chunk)),
                forCharacteristic=native,
                type=_WRITE_WITHOUT_RESPONSE,
            )

    async def _wait_writable(self) -> None:
        # Flow control: write-without-response drops bytes when the stack is busy.
        self._check_open()
        if self._peripheral.canSendWriteWithoutResponse:
            return
        future = self._loop.create_future()
        self._write_ready = future
        await future
        self._check_open()

    async def disconnect(self) -> None:
        if self._closed:
            return
        self._close_future = self._loop.create_future()
        self._transport._manager.cancelPeripheralConnection(self._peripheral)
        await self._close_future

    # --- callbacks, already on the loop ---

    def _value_updated(self, key: UUID, data: bytes) -> None:
        future = self._reads.pop(key, None)
        if future is not None:
            if not future.done():
                future.set_result(data)
            return
        callback = self._subscribers.get(key)
        if callback is not None:
            callback(data)

    def _value_failed(self, key: UUID, error: Exception) -> None:
        future = self._reads.pop(key, None)
        if future is not None and not future.done():
            future.set_exception(error)
        else:
            log.warning("characteristic %s reported %s", key, error)

    def _notify_state_updated(self, key: UUID, error: Exception | None) -> None:
        future = self._notify_requests.pop(key, None)
        if future is None or future.done():
            return
        if error is None:
            future.set_result(None)
        else:
            future.set_exception(error)

    def _ready_to_write(self) -> None:
        future, self._write_ready = self._write_ready, None
        if future is not None and not future.done():
            future.set_result(None)

    def _handle_disconnect(self, description: str | None) -> None:
        self._closed = True
        expected = self._close_future is not None
        error = (
            None if expected else Disconnected(description or "the board disconnected")
        )
        pending = [*self._reads.values(), *self._notify_requests.values()]
        if self._write_ready is not None:
            pending.append(self._write_ready)
        if self._discovery is not None:
            pending.append(self._discovery)
        for future in pending:
            if not future.done():
                future.set_exception(error or Disconnected("the connection was closed"))
        self._reads.clear()
        self._notify_requests.clear()
        self._write_ready = None
        if self._close_future is not None and not self._close_future.done():
            self._close_future.set_result(None)
        self.on_disconnect(error)

    def _check_open(self) -> None:
        if self._closed:
            raise Disconnected("the board is not connected")
```

- [ ] **Step 4: Run the helper tests**

Run: `pytest tests/test_corebluetooth.py -v`
Expected: PASS (6 tests). Importing the module loads CoreBluetooth classes but creates no manager, so no permission prompt appears.

- [ ] **Step 5: Update the spec's concurrency paragraph**

In `docs/superpowers/specs/2026-10-04-pyscribble-v1-design.md`, section 4, replace the sentence beginning "The CoreBluetooth central manager is created with the main dispatch queue" with:

> The CoreBluetooth central manager runs on a private serial dispatch queue, and every delegate callback hops onto the asyncio loop with `call_soon_threadsafe` before touching state. That keeps the transport independent of the main run loop, which Toga drives in the app but pytest does not drive in the hardware tests.

- [ ] **Step 6: Lint, format, and commit**

Run: `ruff check --fix . && ruff format . && pytest`
Expected: clean and PASS (hardware tests skipped).

```bash
git add src/pyscribble/ble/corebluetooth.py tests/test_corebluetooth.py docs/superpowers/specs/2026-10-04-pyscribble-v1-design.md
git commit -m "Add the CoreBluetooth transport over Rubicon-ObjC"
```

- [ ] **Step 7: Run the hardware tests over CoreBluetooth** *(needs the board)*

Run: `pytest -m hardware --board CIRCUITPY -v -s`
Expected: the same results as Task 5's bleak run, including a throughput line. The first run asks for Bluetooth permission for Python if the bleak run did not already get it; allow and rerun. If a test passes over bleak and fails over CoreBluetooth, the difference is in this module: read the failing test's name, find the matching section above (readiness, scanning, connecting, discovery, read, subscribe, write, disconnect), and fix it. Commit the fix with a message naming the callback or call that was wrong.

---

### Task 7: Document and preferences

**Files:**
- Create: `src/pyscribble/document.py`, `src/pyscribble/preferences.py`
- Test: `tests/test_document.py`, `tests/test_preferences.py`

**Interfaces:**
- Consumes: nothing.
- Produces: `Document(path: str, board_text: str, text: str, mtime_ns: int = 0)` with properties `name` and `dirty`; `RememberedBoard(id: str, name: str | None)` (frozen); `load(path: Path) -> RememberedBoard | None`; `save(path: Path, board: RememberedBoard) -> None`.

- [ ] **Step 1: Write the failing tests**

`tests/test_document.py`:

```python
from pyscribble.document import Document


def test_name_is_the_last_path_component():
    assert Document("/code.py", "a", "a").name == "code.py"
    assert Document("/settings.toml", "", "").name == "settings.toml"


def test_dirty_is_a_comparison_not_a_flag():
    document = Document("/code.py", "print(1)\n", "print(1)\n")
    assert document.dirty is False
    document.text = "print(2)\n"
    assert document.dirty is True
    document.text = "print(1)\n"
    assert document.dirty is False


def test_recording_a_saved_snapshot_cleans_only_that_snapshot():
    document = Document("/code.py", "a", "b")
    document.board_text = "b"
    assert document.dirty is False
    document.text = "c"
    assert document.dirty is True
```

`tests/test_preferences.py`:

```python
import json

from pyscribble.preferences import RememberedBoard, load, save


def test_load_returns_none_when_nothing_is_stored(tmp_path):
    assert load(tmp_path / "last_board.json") is None


def test_save_then_load_round_trips(tmp_path):
    path = tmp_path / "config" / "last_board.json"
    save(path, RememberedBoard(id="ABC-123", name="CIRCUITPY"))
    assert load(path) == RememberedBoard(id="ABC-123", name="CIRCUITPY")
    assert json.loads(path.read_text()) == {"id": "ABC-123", "name": "CIRCUITPY"}


def test_save_overwrites_the_previous_board(tmp_path):
    path = tmp_path / "last_board.json"
    save(path, RememberedBoard(id="one", name="A"))
    save(path, RememberedBoard(id="two", name=None))
    assert load(path) == RememberedBoard(id="two", name=None)


def test_corrupt_or_wrong_shaped_files_are_ignored(tmp_path):
    path = tmp_path / "last_board.json"
    path.write_text("{not json")
    assert load(path) is None
    path.write_text(json.dumps({"name": "no id here"}))
    assert load(path) is None
    path.write_text(json.dumps({"id": 42, "name": "x"}))
    assert load(path) is None
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `pytest tests/test_document.py tests/test_preferences.py -v`
Expected: FAIL at import with `ModuleNotFoundError`.

- [ ] **Step 3: Write the modules**

`src/pyscribble/document.py`:

```python
"""One open file."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Document:
    path: str
    board_text: str
    """The text as last read from, or written to, the board."""
    text: str
    """The text as it is in the editor now."""
    mtime_ns: int = 0
    """Modification time from the board's listing, kept for later conflict checks."""

    @property
    def name(self) -> str:
        return self.path.rsplit("/", 1)[-1]

    @property
    def dirty(self) -> bool:
        return self.text != self.board_text
```

`src/pyscribble/preferences.py`:

```python
"""The one thing the app remembers between launches: the last board."""

from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass
from pathlib import Path

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class RememberedBoard:
    id: str
    name: str | None


def load(path: Path) -> RememberedBoard | None:
    """The remembered board, or None if the file is missing or unusable."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as exc:
        log.warning("ignoring unreadable %s: %s", path, exc)
        return None
    if not isinstance(raw, dict) or not isinstance(raw.get("id"), str):
        log.warning("ignoring %s: not a remembered board", path)
        return None
    name = raw.get("name")
    return RememberedBoard(id=raw["id"], name=name if isinstance(name, str) else None)


def save(path: Path, board: RememberedBoard) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(asdict(board)), encoding="utf-8")
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `pytest tests/test_document.py tests/test_preferences.py -v`
Expected: PASS (7 tests).

- [ ] **Step 5: Lint, format, and commit**

Run: `ruff check --fix . && ruff format . && pytest`
Expected: clean and PASS.

```bash
git add src/pyscribble/document.py src/pyscribble/preferences.py tests/test_document.py tests/test_preferences.py
git commit -m "Add the document model and the remembered-board preference"
```

---

### Task 8: The board session

**Files:**
- Create: `src/pyscribble/session.py`
- Test: `tests/test_session.py`

**Interfaces:**
- Consumes: `Transport`, `Connection`, `Device`, errors from Task 3; `FileTransferClient`, `Entry`, `FileTransferError` from Task 4; `Document` and `preferences` from Task 7; `SERVICE_UUID` from Task 2; constants from Task 1.
- Produces, in `pyscribble.session`:
  - `class SessionState(StrEnum)`: `DISCONNECTED`, `SCANNING`, `CONNECTING`, `CONNECTED`
  - `class NotTextFile(Exception)` with `.name`; `class DroppedConnection(Exception)` with `.name`
  - `BoardSession(transport, preferences_path, *, sleep=asyncio.sleep, now_ns=time.time_ns)` with attributes `state`, `reconnecting: bool`, `boards: list[Device]`, `files: list[Entry]`, `document: Document | None`, `remembered: RememberedBoard | None`, `saving: bool`, `last_error: Exception | None`, property `board_name: str`, and methods `subscribe(listener)`, `async start()`, `start_scanning()`, `stop_scanning()`, `cancel_connect()`, `async connect(device)`, `async disconnect()`, `async refresh_files()`, `async open_file(name) -> Document`, `update_text(text)`, `async save()`, `async reload()`, `close_document()`.
  - Events, delivered as `listener(event: str, payload)`: `state_changed` (SessionState), `progress` (`"connecting"` or `"pairing"`), `boards_changed` (list), `files_changed` (list), `document_changed` (Document or None), `save_started` (Document), `save_finished` (Document), `save_failed` (Exception), `error` (DroppedConnection).
  - `save()`, `reload()`, `open_file()`, and `connect()` raise on failure after emitting; screens catch and render.

The spec's "injected clock" for the idle timer is realized as an injectable `sleep` coroutine function, which is simpler to control from a test.

- [ ] **Step 1: Write the failing tests**

`tests/test_session.py`:

```python
import asyncio

import pytest

from pyscribble.ble.fake import FakeBoard, FakeTransport
from pyscribble.ble.transport import (
    BluetoothOff,
    ConnectTimeout,
    Device,
    Disconnected,
    PairingFailed,
)
from pyscribble.preferences import RememberedBoard, load, save
from pyscribble.protocol.client import ReadOnlyFilesystem, UnsupportedVersion
from pyscribble.protocol.filetransfer import WriteRequest
from pyscribble.session import (
    BoardSession,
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
    assert session.boards == [board.device]
    assert ("boards_changed", [board.device]) in events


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
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `pytest tests/test_session.py -v`
Expected: FAIL at import with `ModuleNotFoundError: No module named 'pyscribble.session'`

- [ ] **Step 3: Write the session**

`src/pyscribble/session.py`:

```python
"""The board session: the one object that owns the connection, the file list, and
the open document. Screens call its methods and listen to its events.
"""

from __future__ import annotations

import asyncio
import functools
import logging
import time
from collections.abc import Callable
from enum import StrEnum
from pathlib import Path

from pyscribble import preferences
from pyscribble.ble.transport import (
    BluetoothError,
    Connection,
    Device,
    PairingFailed,
    Transport,
)
from pyscribble.constants import (
    CONNECT_TIMEOUT,
    IDLE_AUTOSAVE_SECONDS,
    PAIRING_TIMEOUT,
    RECONNECT_TIMEOUT,
)
from pyscribble.document import Document
from pyscribble.preferences import RememberedBoard
from pyscribble.protocol.client import Entry, FileTransferClient, FileTransferError
from pyscribble.protocol.filetransfer import SERVICE_UUID

log = logging.getLogger(__name__)

Listener = Callable[[str, object], None]


class SessionState(StrEnum):
    DISCONNECTED = "disconnected"
    SCANNING = "scanning"
    CONNECTING = "connecting"
    CONNECTED = "connected"


class NotTextFile(Exception):
    """The file is not UTF-8 text, so the editor cannot show it."""

    def __init__(self, name: str):
        super().__init__(name)
        self.name = name


class DroppedConnection(Exception):
    """The link dropped and the quiet reconnect did not repair it."""

    def __init__(self, name: str):
        super().__init__(name)
        self.name = name


def is_editable(entry: Entry) -> bool:
    return not entry.is_dir and (
        entry.name.endswith(".py") or entry.name == "settings.toml"
    )


def _file_order(entry: Entry) -> tuple[bool, str]:
    return (entry.name != "code.py", entry.name)


class BoardSession:
    def __init__(
        self,
        transport: Transport,
        preferences_path: Path,
        *,
        sleep=asyncio.sleep,
        now_ns=time.time_ns,
    ):
        self.transport = transport
        self._preferences_path = Path(preferences_path)
        self._sleep = sleep
        self._now_ns = now_ns
        self.state = SessionState.DISCONNECTED
        self.reconnecting = False
        self.boards: list[Device] = []
        self.files: list[Entry] = []
        self.document: Document | None = None
        self.remembered: RememberedBoard | None = preferences.load(
            self._preferences_path
        )
        self.saving = False
        self.last_error: Exception | None = None
        self.connection: Connection | None = None
        self.client: FileTransferClient | None = None
        self._connected_device: Device | None = None
        self._listeners: list[Listener] = []
        self._idle_task: asyncio.Task | None = None
        self._connect_task: asyncio.Task | None = None
        self._closed_on_purpose: set[int] = set()

    # --- events ---

    def subscribe(self, listener: Listener) -> None:
        self._listeners.append(listener)

    def _emit(self, event: str, payload=None) -> None:
        for listener in list(self._listeners):
            listener(event, payload)

    def _set_state(self, state: SessionState, *, reconnecting: bool = False) -> None:
        self.state = state
        self.reconnecting = reconnecting
        self._emit("state_changed", state)

    @property
    def board_name(self) -> str:
        if self._connected_device is not None and self._connected_device.name:
            return self._connected_device.name
        if self.remembered is not None and self.remembered.name:
            return self.remembered.name
        return "your board"

    # --- launch and scanning ---

    async def start(self) -> None:
        """Wait for Bluetooth, try the remembered board quietly, else scan."""
        await self.transport.wait_ready()
        if self.remembered is not None:
            self._connect_task = asyncio.current_task()
            try:
                if await self._try_reconnect(self.remembered.id, self.remembered.name):
                    return
            except asyncio.CancelledError:
                asyncio.current_task().uncancel()
                self._set_state(SessionState.DISCONNECTED)
            finally:
                self._connect_task = None
        self.start_scanning()

    def cancel_connect(self) -> None:
        """Abandon a quiet reconnect; the session falls back to scanning."""
        if self._connect_task is not None:
            self._connect_task.cancel()

    def start_scanning(self) -> None:
        self.boards = []
        self._set_state(SessionState.SCANNING)
        self._emit("boards_changed", self.boards)
        self.transport.start_scan(SERVICE_UUID, self._on_found)

    def stop_scanning(self) -> None:
        if self.state is SessionState.SCANNING:
            self.transport.stop_scan()
            self._set_state(SessionState.DISCONNECTED)

    def _on_found(self, device: Device) -> None:
        for index, known in enumerate(self.boards):
            if known.id == device.id:
                self.boards[index] = device
                break
        else:
            self.boards.append(device)
        self._emit("boards_changed", self.boards)

    # --- connecting ---

    async def connect(self, device: Device) -> None:
        """Connect to a board the user chose. Raises on failure after returning to disconnected."""
        if self.state is SessionState.SCANNING:
            self.transport.stop_scan()
        self._set_state(SessionState.CONNECTING)
        self._emit("progress", "connecting")
        try:
            connection = await self.transport.connect(device, CONNECT_TIMEOUT)
            await self._attach(connection, device)
        except Exception as exc:
            self.last_error = exc
            self._set_state(SessionState.DISCONNECTED)
            raise

    async def _try_reconnect(self, device_id: str, name: str | None) -> bool:
        self._set_state(SessionState.CONNECTING, reconnecting=True)
        try:
            connection = await self.transport.reconnect(device_id, RECONNECT_TIMEOUT)
            await self._attach(connection, Device(id=device_id, name=name, rssi=0))
            return True
        except (BluetoothError, FileTransferError, TimeoutError) as exc:
            log.info("quiet reconnect to %s failed: %s", device_id, exc)
            self.last_error = exc
            self._set_state(SessionState.DISCONNECTED)
            return False

    async def _attach(self, connection: Connection, device: Device) -> None:
        # The session's handler goes on first; the client chains it.
        connection.on_disconnect = functools.partial(self._on_disconnect, connection)
        client = FileTransferClient(connection)
        self._emit("progress", "pairing")
        try:
            await asyncio.wait_for(client.start(), PAIRING_TIMEOUT)
        except TimeoutError:
            await self._close(connection)
            raise PairingFailed("no answer to the pairing request in time") from None
        except Exception:
            await self._close(connection)
            raise
        if connection.device.name:
            device = connection.device
        self.connection = connection
        self.client = client
        self._connected_device = device
        self.remembered = RememberedBoard(id=device.id, name=device.name)
        preferences.save(self._preferences_path, self.remembered)
        self._set_state(SessionState.CONNECTED)
        await self.refresh_files()

    async def _close(self, connection: Connection) -> None:
        self._closed_on_purpose.add(id(connection))
        await connection.disconnect()

    async def disconnect(self) -> None:
        """An explicit disconnect. The caller has resolved unsaved changes first."""
        self.close_document()
        connection, self.connection, self.client = self.connection, None, None
        self._connected_device = None
        if connection is not None:
            await self._close(connection)
        self._set_state(SessionState.DISCONNECTED)

    # --- dropped connections ---

    def _on_disconnect(self, connection: Connection, error: Exception | None) -> None:
        if id(connection) in self._closed_on_purpose:
            self._closed_on_purpose.discard(id(connection))
            return
        if connection is not self.connection:
            return
        log.warning("connection dropped: %s", error)
        self.connection = None
        self.client = None
        self.saving = False
        self._cancel_idle_timer()
        self._connect_task = asyncio.get_running_loop().create_task(self._recover())

    async def _recover(self) -> None:
        device = self._connected_device
        try:
            if device is not None and await self._try_reconnect(device.id, device.name):
                return
        except asyncio.CancelledError:
            asyncio.current_task().uncancel()
            self._set_state(SessionState.DISCONNECTED)
        finally:
            self._connect_task = None
        self.last_error = DroppedConnection(self.board_name)
        self._emit("error", self.last_error)
        self.start_scanning()

    # --- the file list ---

    async def refresh_files(self) -> None:
        entries = await self.client.listdir("/")
        self.files = sorted(
            (entry for entry in entries if is_editable(entry)), key=_file_order
        )
        self._emit("files_changed", self.files)

    # --- the document ---

    async def open_file(self, name: str) -> Document:
        path = "/" + name
        data = await self.client.read_file(path)
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            raise NotTextFile(name) from None
        mtime = next((entry.mtime_ns for entry in self.files if entry.name == name), 0)
        self._cancel_idle_timer()
        self.document = Document(path, text, text, mtime)
        self._emit("document_changed", self.document)
        return self.document

    def update_text(self, text: str) -> None:
        """The editor's text changed. Dirty is a comparison, so a no-op edit is harmless."""
        if self.document is None:
            return
        self.document.text = text
        if self.document.dirty:
            self._restart_idle_timer()
        else:
            self._cancel_idle_timer()
        self._emit("document_changed", self.document)

    async def save(self) -> None:
        document = self.document
        if document is None or self.saving or self.state is not SessionState.CONNECTED:
            return
        self.saving = True
        self._cancel_idle_timer()
        self._emit("save_started", document)
        snapshot = document.text
        try:
            await self.client.write_file(
                document.path, snapshot.encode("utf-8"), self._now_ns()
            )
        except Exception as exc:
            self.saving = False
            self.last_error = exc
            self._emit("save_failed", exc)
            raise
        document.board_text = snapshot
        self.saving = False
        self._emit("save_finished", document)
        if document.dirty:  # the user typed during the save
            self._restart_idle_timer()

    async def reload(self) -> None:
        document = self.document
        if document is None:
            return
        data = await self.client.read_file(document.path)
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            raise NotTextFile(document.name) from None
        self._cancel_idle_timer()
        document.board_text = text
        document.text = text
        self._emit("document_changed", document)

    def close_document(self) -> None:
        self._cancel_idle_timer()
        if self.document is not None:
            self.document = None
            self._emit("document_changed", None)

    # --- idle auto-save ---

    def _restart_idle_timer(self) -> None:
        self._cancel_idle_timer()
        self._idle_task = asyncio.get_running_loop().create_task(self._idle_autosave())

    def _cancel_idle_timer(self) -> None:
        if self._idle_task is not None:
            self._idle_task.cancel()
            self._idle_task = None

    async def _idle_autosave(self) -> None:
        await self._sleep(IDLE_AUTOSAVE_SECONDS)
        self._idle_task = None  # before save(), which would otherwise cancel this task
        if (
            self.document is not None
            and self.document.dirty
            and self.state is SessionState.CONNECTED
            and not self.saving
        ):
            try:
                await self.save()
            except Exception as exc:
                log.warning("idle auto-save failed: %s", exc)
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `pytest tests/test_session.py -v`
Expected: all PASS (25 tests).

- [ ] **Step 5: Lint, format, and commit**

Run: `ruff check --fix . && ruff format . && pytest`
Expected: clean and PASS.

```bash
git add src/pyscribble/session.py tests/test_session.py
git commit -m "Add the board session with idle auto-save and drop recovery"
```

---

### Task 9: App shell, top bar, connect screen, and files screen

**Files:**
- Create: `src/pyscribble/ui/__init__.py`, `src/pyscribble/ui/messages.py`, `src/pyscribble/ui/topbar.py`, `src/pyscribble/ui/connect.py`, `src/pyscribble/ui/files.py`
- Modify: `src/pyscribble/app.py` (replace the Task 1 placeholder)
- Modify: `tests/conftest.py` (app fixtures)
- Test: `tests/test_app.py`

**Interfaces:**
- Consumes: `BoardSession`, `SessionState`, `NotTextFile`, `DroppedConnection` from Task 8; transport errors from Task 3; client errors from Task 4; `WINDOW_SIZE`, `SCAN_HINT_SECONDS` from Task 1.
- Produces:
  - `pyscribble.ui.messages`: the user-facing sentences as constants and `describe(exc, name="") -> str`
  - `pyscribble.ui.topbar.TopBar(title, *, left=None, right=())` with `.widget` and `.title` (a Label)
  - `pyscribble.ui.connect.ConnectScreen(app, session)` with `.widget`, `.render()`, `.boards` (DetailedList), `.status` (Label), `.retry`, `.choose`, `.message`, `async show_problem(exc)`
  - `pyscribble.ui.files.FilesScreen(app, session)` with `.widget`, `.render()`, `.files` (DetailedList), `.status`, `.refresh_button`, `.disconnect_button`
  - `pyscribble.app.PyScribBLE(*args, transport_factory=None, preferences_path=None, logs_path=None, **kwargs)` with `session`, `connect_screen`, `files_screen`, `current_screen`, `show_screen(screen)`, `spawn(coroutine) -> Task` (runs a screen action started from a synchronous handler and logs anything it raises), `async start_session()` (guarded so overlapping starts are ignored), `async open_file(name)`, `async disconnect()`, `async report_unexpected(exc)`; `default_transport(loop)`; `main()`
  - List selection handlers are synchronous: they read `widget.selection` at once and hand the work to `spawn`. See the dummy-backend notes below.
  - Task 10 adds `editor_screen` and extends `open_file`, `disconnect`, and the event router.

Every screen has a `render()` that rebuilds its widgets from session state. Screens never keep state of their own beyond widgets and the last message to show.

**Three facts about Toga's dummy backend shape the tests and two design details:**

- Toga schedules `on_running` with `call_soon_threadsafe` as soon as the app is constructed, so in a test the session starts on its own once the loop runs. The tests still call `start_session()` explicitly, and the app's guard makes the second start a no-op.
- `DetailedList.selection` is `data[index]`, so `simulate_selection` takes an index. Replacing a list's data re-fires `on_select` with the previous index, which on a re-render after a refresh or a disconnect would "tap" a different row. The selection handlers are therefore synchronous, read the selection immediately, and are ignored while `render()` replaces the data. `render()` also leaves the data alone when the rows have not changed.
- `simulate_press` calls the handler even when the button is disabled, so handlers check session state themselves and the tests assert `enabled` separately.

- [ ] **Step 1: Add app fixtures to `tests/conftest.py`**

Append to the file:

```python
import asyncio  # noqa: E402


@pytest.fixture
def board_files():
    return {
        "/code.py": b"print('hi')\n",
        "/boot.py": b"# boot\n",
        "/settings.toml": b'CIRCUITPY_BLE_NAME="CIRCUITPY"\n',
        "/boot_out.txt": b"Adafruit CircuitPython 10.0.0\n",
        "/latin1.py": b"# caf\xe9\n",
        "/lib/neopixel.mpy": b"\x00",
    }


@pytest.fixture
def make_app(tmp_path, board_files):
    """Build the real app on the dummy backend around a fake board."""
    from pyscribble.app import PyScribBLE
    from pyscribble.ble.fake import FakeBoard, FakeTransport

    def factory(board=None, **board_kwargs):
        board = board or FakeBoard(board_files, **board_kwargs)
        app = PyScribBLE(
            "PyScribBLE",
            "com.kattni.pyscribble",
            transport_factory=lambda loop: FakeTransport(board),
            preferences_path=tmp_path / "last_board.json",
            logs_path=tmp_path / "logs",
        )
        app.main_window._impl.dialog_responses = {}
        return board, app

    return factory


async def settle(turns=10):
    for _ in range(turns):
        await asyncio.sleep(0)


@pytest.fixture
def settled():
    return settle
```

- [ ] **Step 2: Write the failing tests**

`tests/test_app.py`:

```python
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
```

- [ ] **Step 3: Run the tests to verify they fail**

Run: `pytest tests/test_app.py -v`
Expected: FAIL at import with `ModuleNotFoundError: No module named 'pyscribble.ui'`

- [ ] **Step 4: Write the messages module and the top bar**

`src/pyscribble/ui/__init__.py`:

```python
"""The screens. Each has a .widget and a render() that rebuilds it from session state."""
```

`src/pyscribble/ui/messages.py`:

```python
"""Every sentence the user can read, in one place, in the spec's words."""

from __future__ import annotations

from pyscribble.ble.transport import (
    BluetoothError,
    BluetoothOff,
    BluetoothUnauthorized,
    ConnectTimeout,
    Disconnected,
    PairingFailed,
)
from pyscribble.protocol.client import (
    FileNotFound,
    FileTransferError,
    ProtocolError,
    ReadOnlyFilesystem,
    TransferTimeout,
    UnsupportedVersion,
)
from pyscribble.session import DroppedConnection, NotTextFile

BLUETOOTH_OFF = "Turn on Bluetooth to find your board."
BLUETOOTH_UNAUTHORIZED = "Allow Bluetooth for PyScribBLE in System Settings."
CONNECT_FAILED = "Couldn't connect. Move closer and try again."
PAIRING_FAILED = (
    "Pairing didn't finish. Press reset on the board, wait for the fast blue blink, "
    "press reset again, then retry."
)
OLD_FIRMWARE = "Update CircuitPython on your board to use PyScribBLE."
READ_ONLY = (
    "The board is read-only right now. If your code calls storage.remount, remove it. "
    "Otherwise press reset and try again."
)
SOMETHING_WRONG = "Something went wrong talking to the board."
DISCONNECTED_CHANGES_KEPT = "Disconnected, changes kept"
LOOKING = "Looking for boards…"
TAP_TO_CONNECT = "Tap your board to connect."
NO_BOARDS_YET = "No boards found yet. Put your board into pairing mode:"
CONNECTING = "Connecting…"
PAIRING = "If asked, accept the pairing request."
PAIRING_INSTRUCTIONS = (
    "Press reset on the board. After the startup blinks, when the light blinks blue "
    "quickly, press reset again. Keep the board close."
)


def lost(name: str) -> str:
    return f"Connection to {name} was lost. Your changes are kept."


def missing(name: str) -> str:
    return f"{name} is no longer on the board."


def not_text(name: str) -> str:
    return f"{name} isn't a text file."


def reconnecting(name: str) -> str:
    return f"Reconnecting to {name}…"


KNOWN_ERRORS = (
    BluetoothError,
    FileTransferError,
    ProtocolError,
    NotTextFile,
    DroppedConnection,
)


def is_known(exc: BaseException) -> bool:
    """True for errors the spec's table names. Anything else gets an error dialog."""
    return isinstance(exc, KNOWN_ERRORS)


def describe(exc: BaseException, *, name: str = "") -> str:
    """The sentence for an error. Anything unexpected shows its own message."""
    match exc:
        case BluetoothOff():
            return BLUETOOTH_OFF
        case BluetoothUnauthorized():
            return BLUETOOTH_UNAUTHORIZED
        case PairingFailed():
            return PAIRING_FAILED
        case ConnectTimeout():
            return CONNECT_FAILED
        case UnsupportedVersion():
            return OLD_FIRMWARE
        case ReadOnlyFilesystem():
            return READ_ONLY
        case FileNotFound():
            return missing(name)
        case NotTextFile():
            return not_text(exc.name)
        case DroppedConnection():
            return lost(exc.name)
        case Disconnected():
            return DISCONNECTED_CHANGES_KEPT
        case TransferTimeout() | ProtocolError():
            return SOMETHING_WRONG
    return str(exc) or type(exc).__name__
```

`src/pyscribble/ui/topbar.py`:

```python
"""The slim bar at the top of every screen: an optional left control, a title, and
right-hand controls. Toga has no navigation bar on mobile, and one layout that
behaves the same on every platform beats two.
"""

from __future__ import annotations

from collections.abc import Sequence

import toga
from toga.constants import ROW


class TopBar:
    def __init__(
        self,
        title: str,
        *,
        left: toga.Widget | None = None,
        right: Sequence[toga.Widget] = (),
    ):
        self.title = toga.Label(title, flex=1, font_weight="bold", margin=(0, 8))
        children: list[toga.Widget] = []
        if left is not None:
            children.append(left)
        children.append(self.title)
        children.extend(right)
        self.widget = toga.Box(
            children=children, direction=ROW, align_items="center", margin=8, gap=8
        )
```

- [ ] **Step 5: Write the connect screen**

`src/pyscribble/ui/connect.py`:

```python
"""The connect screen: boards found, pairing guidance, and every Bluetooth problem."""

from __future__ import annotations

import asyncio
import logging

import toga
from toga.constants import COLUMN

from pyscribble.ble.transport import Device
from pyscribble.constants import SCAN_HINT_SECONDS
from pyscribble.session import BoardSession, DroppedConnection, SessionState
from pyscribble.ui import messages
from pyscribble.ui.topbar import TopBar

log = logging.getLogger(__name__)


class ConnectScreen:
    def __init__(self, app, session: BoardSession):
        self.app = app
        self.session = session
        self.bar = TopBar("PyScribBLE")
        self.status = toga.Label("", margin=(8, 12))
        self.progress = toga.ProgressBar(max=None, margin=(0, 12))
        self.boards = toga.DetailedList(data=[], on_select=self.on_select, flex=1)
        self.retry = toga.Button("Retry", on_press=self.on_retry, margin=12)
        self.choose = toga.Button(
            "Choose a different board", on_press=self.on_choose, margin=12
        )
        self.instructions = toga.Label(messages.PAIRING_INSTRUCTIONS, margin=12)
        self.body = toga.Box(direction=COLUMN, flex=1)
        self.footer = toga.Box(direction=COLUMN)
        self.widget = toga.Box(
            children=[self.bar.widget, self.body, self.footer], direction=COLUMN, flex=1
        )
        self.message: str | None = None
        self.progress_text = messages.CONNECTING
        self.hint_due = False
        self._devices: list[Device] = []
        self._rows: list[dict] = []
        self._refreshing = False
        self._last_device: Device | None = None
        self._hint_task: asyncio.Task | None = None
        session.subscribe(self.on_session_event)
        self.render()

    # --- rendering ---

    def render(self) -> None:
        self.body.clear()
        self.footer.clear()
        self.progress.stop()
        state = self.session.state
        if state is SessionState.CONNECTING and self.session.reconnecting:
            self.status.text = messages.reconnecting(self.session.board_name)
            self.body.add(self.status, self.progress, self.choose)
            self.progress.start()
            return
        if state is SessionState.CONNECTING:
            self.status.text = self.progress_text
            self.body.add(self.status, self.progress)
            self.progress.start()
            return
        self._devices = list(self.session.boards)
        remembered = self.session.remembered.id if self.session.remembered else None
        rows = [
            {
                "title": device.name or "Unnamed board",
                "subtitle": "Last used" if device.id == remembered else "",
                "icon": None,
            }
            for device in self._devices
        ]
        if rows != self._rows:
            # Replacing the data can fire on_select with a stale selection; ignore it.
            self._rows = rows
            self._refreshing = True
            try:
                self.boards.data = rows
            finally:
                self._refreshing = False
        if self.message is not None:
            # A problem to explain. While scanning, the list stays so a tap can retry.
            self.status.text = self.message
            self.body.add(self.status)
            self.body.add(self.boards if state is SessionState.SCANNING else self.retry)
            self.footer.add(self.instructions)
        elif self._devices:
            self.status.text = messages.TAP_TO_CONNECT
            self.body.add(self.status, self.boards)
            self.footer.add(self.instructions)
        elif self.hint_due:
            self.status.text = messages.NO_BOARDS_YET
            self.body.add(self.status, self.instructions)
        else:
            self.status.text = messages.LOOKING
            self.body.add(self.status, self.boards)
            self.footer.add(self.instructions)

    async def show_problem(self, exc: BaseException) -> None:
        self.message = messages.describe(exc)
        self.render()

    # --- session events ---

    def on_session_event(self, event: str, payload) -> None:
        if event == "state_changed":
            if payload is SessionState.SCANNING:
                self._start_hint_timer()
            else:
                self._cancel_hint_timer()
            self.render()
        elif event == "boards_changed":
            if payload:
                self._cancel_hint_timer()
                self.hint_due = False
            self.render()
        elif event == "progress":
            self.progress_text = (
                messages.PAIRING if payload == "pairing" else messages.CONNECTING
            )
            self.render()
        elif event == "error" and isinstance(payload, DroppedConnection):
            self.message = messages.describe(payload)
            self.render()

    def _start_hint_timer(self) -> None:
        self._cancel_hint_timer()
        self.hint_due = False
        self._hint_task = self.app.loop.create_task(self._hint_after_delay())

    def _cancel_hint_timer(self) -> None:
        if self._hint_task is not None:
            self._hint_task.cancel()
            self._hint_task = None

    async def _hint_after_delay(self) -> None:
        await asyncio.sleep(SCAN_HINT_SECONDS)
        self._hint_task = None
        if self.session.state is SessionState.SCANNING and not self.session.boards:
            self.hint_due = True
            self.render()

    # --- user actions ---

    def on_select(self, widget, **kwargs) -> None:
        # Synchronous on purpose: the selection is read before anything else can change it.
        row = widget.selection
        if (
            row is None
            or self._refreshing
            or self.session.state is not SessionState.SCANNING
        ):
            return
        device = self._devices[widget.data.index(row)]
        self.app.spawn(self.connect_to(device))

    async def connect_to(self, device: Device) -> None:
        document = self.session.document
        if (
            document is not None
            and document.dirty
            and device.id
            != (self.session.remembered.id if self.session.remembered else None)
        ):
            discard = await self.app.main_window.dialog(
                toga.ConfirmDialog(
                    "Unsaved changes",
                    f"Discard unsaved changes to {document.name} and connect to "
                    f"{device.name or 'this board'}?",
                )
            )
            if not discard:
                return
            self.session.close_document()
        self.message = None
        self._last_device = device
        try:
            await self.session.connect(device)
        except Exception as exc:
            log.warning("connect to %s failed: %s", device.id, exc)
            self.message = messages.describe(exc)
        self.render()

    async def on_retry(self, widget, **kwargs) -> None:
        self.message = None
        if (
            self._last_device is not None
            and self.session.state is SessionState.DISCONNECTED
        ):
            await self.connect_to(self._last_device)
            return
        self.render()
        await self.app.start_session()

    def on_choose(self, widget, **kwargs) -> None:
        self.session.cancel_connect()
```

- [ ] **Step 6: Write the files screen**

`src/pyscribble/ui/files.py`:

```python
"""The files screen: the board's Python files and settings.toml."""

from __future__ import annotations

import toga
from toga.constants import COLUMN

from pyscribble.session import BoardSession, SessionState
from pyscribble.ui import messages
from pyscribble.ui.topbar import TopBar


def format_size(size: int) -> str:
    if size < 1024:
        return f"{size} B"
    return f"{size / 1024:.1f} KB"


class FilesScreen:
    def __init__(self, app, session: BoardSession):
        self.app = app
        self.session = session
        self.refresh_button = toga.Button("Refresh", on_press=self.on_refresh)
        self.disconnect_button = toga.Button("Disconnect", on_press=self.on_disconnect)
        self.bar = TopBar("", right=[self.refresh_button, self.disconnect_button])
        self.status = toga.Label("", margin=(4, 12))
        self.files = toga.DetailedList(data=[], on_select=self.on_select, flex=1)
        self.widget = toga.Box(
            children=[self.bar.widget, self.status, self.files],
            direction=COLUMN,
            flex=1,
        )
        self.note: str = ""
        self._rows: list[dict] = []
        self._refreshing = False
        session.subscribe(self.on_session_event)
        self.render()

    def render(self) -> None:
        self.bar.title.text = self.session.board_name
        document = self.session.document
        rows = [
            {
                "title": entry.name,
                "subtitle": (
                    "Unsaved changes"
                    if document is not None
                    and document.name == entry.name
                    and document.dirty
                    else format_size(entry.size)
                ),
                "icon": None,
            }
            for entry in self.session.files
        ]
        if rows != self._rows:
            # Replacing the data can fire on_select with a stale selection; ignore it.
            self._rows = rows
            self._refreshing = True
            try:
                self.files.data = rows
            finally:
                self._refreshing = False
        busy = self.session.state is not SessionState.CONNECTED
        self.refresh_button.enabled = not busy
        self.disconnect_button.enabled = not busy
        if self.session.state is SessionState.CONNECTING and self.session.reconnecting:
            self.status.text = messages.reconnecting(self.session.board_name)
        else:
            self.status.text = self.note

    def on_session_event(self, event: str, payload) -> None:
        if event in (
            "state_changed",
            "files_changed",
            "document_changed",
            "save_finished",
        ):
            self.render()

    def on_select(self, widget, **kwargs) -> None:
        # Synchronous on purpose: the selection is read before anything else can change it.
        row = widget.selection
        if (
            row is None
            or self._refreshing
            or self.session.state is not SessionState.CONNECTED
        ):
            return
        self.note = ""
        self.app.spawn(self.app.open_file(row.title))

    async def on_refresh(self, widget, **kwargs) -> None:
        self.note = ""
        try:
            await self.session.refresh_files()
        except Exception as exc:
            self.note = messages.describe(exc)
            self.render()

    async def on_disconnect(self, widget, **kwargs) -> None:
        await self.app.disconnect()

    def show_problem(self, exc: BaseException, *, name: str = "") -> None:
        self.note = messages.describe(exc, name=name)
        self.render()
```

- [ ] **Step 7: Replace `src/pyscribble/app.py`**

```python
"""PyScribBLE: window, transport choice, session, screens, and the event router."""

from __future__ import annotations

import asyncio
import logging
import logging.handlers
from collections.abc import Callable
from pathlib import Path

import toga
import toga.platform

from pyscribble.ble.transport import BluetoothError, Transport
from pyscribble.constants import WINDOW_SIZE
from pyscribble.protocol.client import FileNotFound
from pyscribble.session import BoardSession, SessionState
from pyscribble.ui import messages
from pyscribble.ui.connect import ConnectScreen
from pyscribble.ui.files import FilesScreen

log = logging.getLogger(__name__)

TransportFactory = Callable[[asyncio.AbstractEventLoop], Transport]


def default_transport(loop: asyncio.AbstractEventLoop) -> Transport:
    """The one place that knows which platform this is."""
    platform = toga.platform.current_platform
    if platform in {"macOS", "iOS"}:
        from pyscribble.ble.corebluetooth import CoreBluetoothTransport

        return CoreBluetoothTransport(loop)
    raise RuntimeError(f"PyScribBLE has no Bluetooth transport for {platform} yet")


def configure_logging(logs_path: Path) -> None:
    logs_path.mkdir(parents=True, exist_ok=True)
    handler = logging.handlers.RotatingFileHandler(
        logs_path / "pyscribble.log",
        maxBytes=1_000_000,
        backupCount=3,
        encoding="utf-8",
    )
    handler.setFormatter(
        logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    )
    package_logger = logging.getLogger("pyscribble")
    package_logger.setLevel(logging.DEBUG)
    package_logger.addHandler(handler)


class PyScribBLE(toga.App):
    def __init__(
        self,
        *args,
        transport_factory: TransportFactory | None = None,
        preferences_path: Path | None = None,
        logs_path: Path | None = None,
        **kwargs,
    ):
        self._transport_factory = transport_factory or default_transport
        self._preferences_path = preferences_path
        self._logs_path = logs_path
        self._starting = False
        self._tasks: set[asyncio.Task] = set()
        super().__init__(*args, **kwargs)

    def startup(self) -> None:
        configure_logging(self._logs_path or self.paths.logs)
        transport = self._transport_factory(self.loop)
        self.session = BoardSession(
            transport, self._preferences_path or self.paths.config / "last_board.json"
        )
        self.main_window = toga.MainWindow(title=self.formal_name, size=WINDOW_SIZE)
        self.connect_screen = ConnectScreen(self, self.session)
        self.files_screen = FilesScreen(self, self.session)
        self.current_screen = None
        self.show_screen(self.connect_screen)
        self.session.subscribe(self._route)
        self.main_window.show()

    async def on_running(self) -> None:
        await self.start_session()

    # --- background actions ---

    def spawn(self, coroutine) -> asyncio.Task:
        """Run a screen action started from a synchronous handler; log anything it raises."""
        task = self.loop.create_task(coroutine)
        self._tasks.add(task)
        task.add_done_callback(self._task_done)
        return task

    def _task_done(self, task: asyncio.Task) -> None:
        self._tasks.discard(task)
        if not task.cancelled() and task.exception() is not None:
            log.error("background action failed", exc_info=task.exception())

    # --- screens ---

    def show_screen(self, screen) -> None:
        self.current_screen = screen
        screen.render()
        self.main_window.content = screen.widget

    def _route(self, event: str, payload) -> None:
        if event != "state_changed":
            return
        if (
            payload is SessionState.CONNECTED
            and self.current_screen is self.connect_screen
        ):
            self.show_screen(self.files_screen)
        elif payload in (SessionState.DISCONNECTED, SessionState.SCANNING):
            if (
                self.current_screen is not self.connect_screen
                and not self.session.reconnecting
            ):
                self.show_screen(self.connect_screen)

    # --- session actions shared by screens ---

    async def start_session(self) -> None:
        """Start the session once. Toga calls on_running as soon as the loop runs, and the
        connect screen's Retry calls this too, so overlapping starts are ignored."""
        if self._starting:
            return
        self._starting = True
        try:
            await self.session.start()
        except BluetoothError as exc:
            log.warning("Bluetooth is not usable: %s", exc)
            await self.connect_screen.show_problem(exc)
        finally:
            self._starting = False

    async def open_file(self, name: str) -> None:
        try:
            await self.session.open_file(name)
        except FileNotFound as exc:
            self.files_screen.show_problem(exc, name=name)
            await self.session.refresh_files()
        except Exception as exc:
            if not messages.is_known(exc):
                await self.report_unexpected(exc)
                return
            log.warning("opening %s failed: %s", name, exc)
            self.files_screen.show_problem(exc, name=name)

    async def disconnect(self) -> None:
        await self.session.disconnect()
        self.session.start_scanning()

    async def report_unexpected(self, exc: BaseException) -> None:
        """The spec's last row: anything unexpected goes to an error dialog, and the log."""
        log.error("unexpected error", exc_info=exc)
        await self.main_window.dialog(
            toga.ErrorDialog("Something went wrong", str(exc) or type(exc).__name__)
        )


def main():
    return PyScribBLE()
```

- [ ] **Step 8: Run the tests to verify they pass**

Run: `pytest tests/test_app.py -v`
Expected: all PASS (18 tests). If `test_no_boards_promotes_the_pairing_instructions` is flaky, raise `settled(20)` to `settled(50)`: the hint task needs one extra loop turn after `asyncio.sleep(0)` resolves.

- [ ] **Step 9: Run the app on the Mac with the real board** *(needs the board; otherwise skip and report)*

Run: `briefcase dev`
Expected: the window shows "Looking for boards…", then the board's name. On the first launch macOS asks whether Python may use Bluetooth; allow it. Tapping the board connects, pairing asks for confirmation if the bond is new, and the files screen lists `code.py` first. Refresh and Disconnect work. Tapping a file does nothing visible yet; the editor arrives in Task 10.

- [ ] **Step 10: Lint, format, and commit**

Run: `ruff check --fix . && ruff format . && pytest`
Expected: clean and PASS.

```bash
git add src/pyscribble/app.py src/pyscribble/ui tests/conftest.py tests/test_app.py
git commit -m "Add the app shell with the connect and files screens"
```

---

### Task 10: The editor screen, prompts, shortcuts, and quitting

**Files:**
- Create: `src/pyscribble/ui/editor.py`
- Modify: `src/pyscribble/app.py` (editor screen, prompts, commands, `on_exit`, event routing)
- Test: `tests/test_app.py` (append)

**Interfaces:**
- Consumes: `CodeEditor` and `language_for_filename` from toga-code-editor; `BoardSession` from Task 8; screens from Task 9.
- Produces: `pyscribble.ui.editor.EditorScreen(app, session)` with `.widget`, `.render()`, `.load(document)`, `.editor` (a `CodeEditor`), `.bar`, `.back`, `.reload_button`, `.save_button`, `.status`, `async save()`, `async reload()`; on the app, `editor_screen`, `async open_file(name)` with the unsaved-changes prompt and the switch to the editor, `async disconnect()` with its prompt, `async resolve_unsaved_changes() -> bool`, `async on_exit() -> bool`, and `Save` and `Reload` commands with the standard shortcuts.
- Toga wraps `on_exit` on the instance at construction, so the tests call the method through the class, `PyScribBLE.on_exit(app)`.

**Prompt rules, from the spec.** Back never prompts. Opening a different file, disconnecting, or quitting with a dirty document asks "Save changes to NAME?": yes saves and proceeds, no discards and proceeds, and a failed save reports the error and stays put. When the session is not connected, saving is impossible, so quitting asks "Discard unsaved changes to NAME and quit?" instead. Reload with a dirty document asks "Discard your changes and reload NAME from the board?". Opening the file that is already open never re-reads the board, so edits survive a reconnect.

- [ ] **Step 1: Write the failing tests**

Add `from pyscribble.app import PyScribBLE` to the imports at the top of `tests/test_app.py`; the quit tests call `on_exit` through the class because Toga wraps the instance attribute. Then append to the file.

Append to `tests/test_app.py`:

```python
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
    assert app.editor_screen.status.text == ""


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
    assert app.editor_screen.status.text == "Unsaved changes"


async def test_save_button_writes_and_reports_saved(make_app, settled):
    board, app = await open_code_py(make_app, settled)
    type_text(app, "print('edited')\n")
    app.editor_screen.save_button._impl.simulate_press()
    await settled()
    assert board.files["/code.py"] == b"print('edited')\n"
    assert app.editor_screen.status.text == "Saved"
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
    assert app.editor_screen.status.text == messages.READ_ONLY


async def test_read_only_save_keeps_dirty_and_explains(make_app, settled):
    board, app = await open_code_py(make_app, settled, read_only=True)
    type_text(app, "nope\n")
    app.editor_screen.save_button._impl.simulate_press()
    await settled()
    assert app.editor_screen.status.text == messages.READ_ONLY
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
    assert app.editor_screen.status.text == "Unsaved changes"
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
```

- [ ] **Step 2: Run the new tests to verify they fail**

Run: `pytest tests/test_app.py -v -k "editor or settings_toml or typing or save or reload or back or another_file or disconnect_with or quitting or read_only or drop_while or lost_connection_keeps or different_board"`
Expected: FAIL with `AttributeError: 'PyScribBLE' object has no attribute 'editor_screen'` and similar. The nineteen new tests fail; the eighteen from Task 9 still pass.

- [ ] **Step 3: Write the editor screen**

`src/pyscribble/ui/editor.py`:

```python
"""The editor screen: one file, syntax highlighted, with Save and Reload."""

from __future__ import annotations

import logging

import toga
from toga.constants import COLUMN
from toga_code_editor import CodeEditor, language_for_filename

from pyscribble.document import Document
from pyscribble.session import BoardSession, SessionState
from pyscribble.ui import messages
from pyscribble.ui.topbar import TopBar

log = logging.getLogger(__name__)


class EditorScreen:
    def __init__(self, app, session: BoardSession):
        self.app = app
        self.session = session
        self.back = toga.Button("Back", on_press=self.on_back)
        self.reload_button = toga.Button("Reload", on_press=self.on_reload)
        self.save_button = toga.Button("Save", on_press=self.on_save)
        self.bar = TopBar(
            "", left=self.back, right=[self.reload_button, self.save_button]
        )
        self.editor = CodeEditor(
            on_change=self.on_change, show_line_numbers=True, flex=1
        )
        self.status = toga.Label("", margin=(6, 12))
        self.widget = toga.Box(
            children=[self.bar.widget, self.editor, self.status],
            direction=COLUMN,
            flex=1,
        )
        self.note: str = ""
        self._loading = False
        session.subscribe(self.on_session_event)

    # --- loading and rendering ---

    def load(self, document: Document) -> None:
        """Put a document's text into the editor without treating it as an edit."""
        self._loading = True
        try:
            self.editor.language = language_for_filename(document.name)
            self.editor.value = document.text
        finally:
            self._loading = False
        self.note = ""
        self.render()

    def render(self) -> None:
        document = self.session.document
        if document is None:
            self.bar.title.text = ""
            self.status.text = ""
            self.save_button.enabled = False
            self.reload_button.enabled = False
            return
        connected = self.session.state is SessionState.CONNECTED
        self.bar.title.text = f"{document.name} •" if document.dirty else document.name
        self.save_button.enabled = (
            document.dirty and connected and not self.session.saving
        )
        self.reload_button.enabled = connected and not self.session.saving
        self.status.text = self._status_text(document, connected)

    def _status_text(self, document: Document, connected: bool) -> str:
        if self.session.saving:
            return "Saving…"
        if self.session.state is SessionState.CONNECTING and self.session.reconnecting:
            return messages.reconnecting(self.session.board_name)
        if not connected:
            return messages.DISCONNECTED_CHANGES_KEPT
        if self.note:
            return self.note
        return "Unsaved changes" if document.dirty else ""

    # --- events ---

    def on_change(self, widget, **kwargs) -> None:
        if self._loading or self.session.document is None:
            return
        self.note = ""
        self.session.update_text(self.editor.value)

    def on_session_event(self, event: str, payload) -> None:
        if event == "save_finished":
            self.note = "Saved"
        elif event == "save_failed":
            self.note = messages.describe(payload)
        elif (
            event == "document_changed"
            and payload is not None
            and payload.text != self.editor.value
        ):
            self.load(payload)  # reload(), or a document opened elsewhere
            return
        if event in (
            "state_changed",
            "document_changed",
            "save_started",
            "save_finished",
            "save_failed",
        ):
            self.render()

    # --- user actions ---

    async def on_save(self, widget, **kwargs) -> None:
        await self.save()

    async def save(self) -> bool:
        """Save the document. Returns True on success; on failure the status explains."""
        try:
            await self.session.save()
        except Exception as exc:
            log.warning("save failed: %s", exc)
            if not messages.is_known(exc):
                await self.app.report_unexpected(exc)
            return False
        return True

    async def on_reload(self, widget, **kwargs) -> None:
        await self.reload()

    async def reload(self) -> None:
        document = self.session.document
        if document is None:
            return
        if document.dirty:
            confirmed = await self.app.main_window.dialog(
                toga.ConfirmDialog(
                    "Reload from the board",
                    f"Discard your changes and reload {document.name} from the board?",
                )
            )
            if not confirmed:
                return
        try:
            await self.session.reload()
        except Exception as exc:
            log.warning("reload failed: %s", exc)
            self.note = messages.describe(exc, name=document.name)
            self.render()

    def on_back(self, widget, **kwargs) -> None:
        self.app.show_screen(self.app.files_screen)
```

- [ ] **Step 4: Replace `src/pyscribble/app.py`**

The file grows by the editor screen, the Save and Reload commands, the unsaved-changes prompts, and `on_exit`. Everything from Task 9 stays.

`src/pyscribble/app.py`:

```python
"""PyScribBLE: window, transport choice, session, screens, and the event router."""

from __future__ import annotations

import asyncio
import logging
import logging.handlers
from collections.abc import Callable
from pathlib import Path

import toga
import toga.platform

from pyscribble.ble.transport import BluetoothError, Transport
from pyscribble.constants import WINDOW_SIZE
from pyscribble.protocol.client import FileNotFound
from pyscribble.session import BoardSession, SessionState
from pyscribble.ui import messages
from pyscribble.ui.connect import ConnectScreen
from pyscribble.ui.editor import EditorScreen
from pyscribble.ui.files import FilesScreen

log = logging.getLogger(__name__)

TransportFactory = Callable[[asyncio.AbstractEventLoop], Transport]


def default_transport(loop: asyncio.AbstractEventLoop) -> Transport:
    """The one place that knows which platform this is."""
    platform = toga.platform.current_platform
    if platform in {"macOS", "iOS"}:
        from pyscribble.ble.corebluetooth import CoreBluetoothTransport

        return CoreBluetoothTransport(loop)
    raise RuntimeError(f"PyScribBLE has no Bluetooth transport for {platform} yet")


def configure_logging(logs_path: Path) -> None:
    logs_path.mkdir(parents=True, exist_ok=True)
    handler = logging.handlers.RotatingFileHandler(
        logs_path / "pyscribble.log",
        maxBytes=1_000_000,
        backupCount=3,
        encoding="utf-8",
    )
    handler.setFormatter(
        logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    )
    package_logger = logging.getLogger("pyscribble")
    package_logger.setLevel(logging.DEBUG)
    package_logger.addHandler(handler)


class PyScribBLE(toga.App):
    def __init__(
        self,
        *args,
        transport_factory: TransportFactory | None = None,
        preferences_path: Path | None = None,
        logs_path: Path | None = None,
        **kwargs,
    ):
        self._transport_factory = transport_factory or default_transport
        self._preferences_path = preferences_path
        self._logs_path = logs_path
        self._starting = False
        self._tasks: set[asyncio.Task] = set()
        super().__init__(*args, **kwargs)

    def startup(self) -> None:
        configure_logging(self._logs_path or self.paths.logs)
        transport = self._transport_factory(self.loop)
        self.session = BoardSession(
            transport, self._preferences_path or self.paths.config / "last_board.json"
        )
        self.main_window = toga.MainWindow(title=self.formal_name, size=WINDOW_SIZE)
        self.connect_screen = ConnectScreen(self, self.session)
        self.files_screen = FilesScreen(self, self.session)
        self.editor_screen = EditorScreen(self, self.session)
        self.commands.add(
            toga.Command(
                self.on_save_command,
                text="Save",
                shortcut=toga.Key.MOD_1 + "s",
                group=toga.Group.FILE,
                order=10,
            ),
            toga.Command(
                self.on_reload_command,
                text="Reload from Board",
                shortcut=toga.Key.MOD_1 + "r",
                group=toga.Group.FILE,
                order=20,
            ),
        )
        self.current_screen = None
        self.show_screen(self.connect_screen)
        self.session.subscribe(self._route)
        self.main_window.show()

    async def on_running(self) -> None:
        await self.start_session()

    # --- background actions ---

    def spawn(self, coroutine) -> asyncio.Task:
        """Run a screen action started from a synchronous handler; log anything it raises."""
        task = self.loop.create_task(coroutine)
        self._tasks.add(task)
        task.add_done_callback(self._task_done)
        return task

    def _task_done(self, task: asyncio.Task) -> None:
        self._tasks.discard(task)
        if not task.cancelled() and task.exception() is not None:
            log.error("background action failed", exc_info=task.exception())

    # --- screens ---

    def show_screen(self, screen) -> None:
        self.current_screen = screen
        screen.render()
        self.main_window.content = screen.widget

    def _route(self, event: str, payload) -> None:
        if event != "state_changed":
            return
        if (
            payload is SessionState.CONNECTED
            and self.current_screen is self.connect_screen
        ):
            self.show_screen(self.files_screen)
        elif payload in (SessionState.DISCONNECTED, SessionState.SCANNING):
            if (
                self.current_screen is not self.connect_screen
                and not self.session.reconnecting
            ):
                self.show_screen(self.connect_screen)

    # --- session actions shared by screens ---

    async def start_session(self) -> None:
        """Start the session once. Toga calls on_running as soon as the loop runs, and the
        connect screen's Retry calls this too, so overlapping starts are ignored."""
        if self._starting:
            return
        self._starting = True
        try:
            await self.session.start()
        except BluetoothError as exc:
            log.warning("Bluetooth is not usable: %s", exc)
            await self.connect_screen.show_problem(exc)
        finally:
            self._starting = False

    async def open_file(self, name: str) -> None:
        document = self.session.document
        if document is not None and document.name == name:
            self.show_screen(self.editor_screen)  # never re-read an open file
            return
        if not await self.resolve_unsaved_changes():
            return
        try:
            await self.session.open_file(name)
        except FileNotFound as exc:
            self.files_screen.show_problem(exc, name=name)
            await self.session.refresh_files()
            return
        except Exception as exc:
            if not messages.is_known(exc):
                await self.report_unexpected(exc)
                return
            log.warning("opening %s failed: %s", name, exc)
            self.files_screen.show_problem(exc, name=name)
            return
        self.editor_screen.load(self.session.document)
        self.show_screen(self.editor_screen)

    async def disconnect(self) -> None:
        if not await self.resolve_unsaved_changes():
            return
        await self.session.disconnect()
        self.session.start_scanning()

    async def resolve_unsaved_changes(self) -> bool:
        """Ask about a dirty document. True means proceed; False means stay put."""
        document = self.session.document
        if document is None or not document.dirty:
            return True
        if self.session.state is not SessionState.CONNECTED:
            return await self.main_window.dialog(
                toga.ConfirmDialog(
                    "Unsaved changes",
                    f"Discard unsaved changes to {document.name}? The board is not connected.",
                )
            )
        wants_save = await self.main_window.dialog(
            toga.QuestionDialog("Unsaved changes", f"Save changes to {document.name}?")
        )
        if not wants_save:
            self.session.close_document()
            return True
        if not await self.editor_screen.save():
            self.show_screen(self.editor_screen)
            return False
        return True

    async def on_exit(self) -> bool:
        document = self.session.document
        if document is None or not document.dirty:
            return True
        if self.session.state is not SessionState.CONNECTED:
            return await self.main_window.dialog(
                toga.ConfirmDialog(
                    "Unsaved changes",
                    f"Discard unsaved changes to {document.name} and quit?",
                )
            )
        wants_save = await self.main_window.dialog(
            toga.QuestionDialog("Unsaved changes", f"Save changes to {document.name}?")
        )
        if not wants_save:
            return True
        return await self.editor_screen.save()

    async def report_unexpected(self, exc: BaseException) -> None:
        """The spec's last row: anything unexpected goes to an error dialog, and the log."""
        log.error("unexpected error", exc_info=exc)
        await self.main_window.dialog(
            toga.ErrorDialog("Something went wrong", str(exc) or type(exc).__name__)
        )

    async def on_save_command(self, command, **kwargs) -> None:
        if self.current_screen is self.editor_screen:
            await self.editor_screen.save()

    async def on_reload_command(self, command, **kwargs) -> None:
        if self.current_screen is self.editor_screen:
            await self.editor_screen.reload()


def main():
    return PyScribBLE()
```

- [ ] **Step 5: Run the whole test file**

Run: `pytest tests/test_app.py -v`
Expected: all PASS (37 tests). The dummy backend's `simulate_press` calls a handler even when the button is disabled, which is why the handlers check session state themselves and the tests assert `enabled` separately.

- [ ] **Step 6: Lint, format, and commit**

Run: `ruff check --fix . && ruff format . && pytest`
Expected: clean and PASS.

```bash
git add src/pyscribble/ui/editor.py src/pyscribble/app.py tests/test_app.py
git commit -m "Add the editor screen with prompts, shortcuts, and the quit check"
```

---

### Task 11: End to end on macOS, the manual checklist, and the README

This task needs the board. If you are a subagent without it, write the two documents, commit, and report that the end-to-end run is outstanding.

**Files:**
- Create: `docs/manual-checks.md`
- Modify: `README.md`

**Interfaces:**
- Consumes: everything.
- Produces: a documented, exercised version 1 on macOS.

- [ ] **Step 1: Write the manual checklist**

`docs/manual-checks.md`:

```markdown
# Manual checks

The automated suites cover everything a fake board can model. These checks need a
person, a Mac, and a Circuit Playground Bluefruit. Run them before a release and
after any change to `ble/`, `session.py`, or the screens.

Setup: latest CircuitPython on the board, `briefcase dev` on the Mac, the board
within a metre.

## Pairing

- [ ] With the board never bonded to this Mac: the connect screen shows "Looking
      for boards…" and the pairing instructions. Press reset; after the startup
      blinks, press reset again during the fast blue blink. The board appears.
- [ ] Tap it. "Connecting…" then "If asked, accept the pairing request." macOS
      shows a pairing request from CIRCUITPY. Click Connect. The files screen
      appears with code.py first.
- [ ] Repeat the first two steps but click Cancel on the pairing request. The
      connect screen shows the pairing sentence with Retry. Retry, accept, and the
      files screen appears.

## Bluetooth state

- [ ] Turn Bluetooth off in Control Centre and launch the app: the connect screen
      shows "Turn on Bluetooth to find your board." Turn it on and tap Retry.
- [ ] Remove the app's Bluetooth permission in System Settings, Privacy & Security,
      Bluetooth, and relaunch: the screen shows "Allow Bluetooth for PyScribBLE in
      System Settings." Restore it.

## Editing

- [ ] Open code.py. Keywords, strings, and comments are coloured; line numbers show.
- [ ] Edit, then Save. The status reads "Saving…" then "Saved". The board's status
      light shows a reload and the new code runs (put a `print` in code.py and watch
      the serial console over USB, or blink a NeoPixel).
- [ ] Edit and wait a minute without typing. The file saves on its own and the board
      reloads once.
- [ ] Edit, press Back, open settings.toml: "Save changes to code.py?" Yes saves and
      opens settings.toml with TOML colouring. Repeat with No: the edit is gone.
- [ ] Edit, then Reload: the confirm dialog appears; OK restores the board's text.

## Dropped connections

- [ ] While editing, unplug the board's power for two seconds and plug it back in.
      The status reads "Reconnecting to CIRCUITPY…", then returns to "Unsaved
      changes" with Save enabled, and Save writes the edit.
- [ ] While editing, move the board out of range for a minute. The connect screen
      shows "Connection to CIRCUITPY was lost. Your changes are kept." Bring it
      back, tap it, open code.py: the edit is still there.
- [ ] Quit with an unsaved edit: "Save changes to code.py?" Yes saves and quits.

## Launch

- [ ] Quit and relaunch with the board powered: "Reconnecting to CIRCUITPY…" then
      the files screen, with no tap needed.
- [ ] Relaunch with the board off: after about ten seconds the connect screen falls
      back to scanning.
```

- [ ] **Step 2: Update `README.md`**

Replace the file with:

````markdown
# PyScribBLE

A mobile Bluetooth CircuitPython editor. PyScribBLE connects to a CircuitPython
board over Bluetooth Low Energy, lists the Python files on it, and lets you edit
and save them with syntax highlighting. It is built with BeeWare: Toga for the
interface, Briefcase for packaging, and
[toga-code-editor](https://github.com/kattni/toga-code-editor) for the editor.

Version 1 runs on macOS and is headed for iOS and Android. The design is in
`docs/superpowers/specs/`.

## Setup

```console
uv venv --python 3.14
uv pip install --group dev
uv pip install --group probe   # optional: the bleak-based dev probe
```

## Run

```console
.venv/bin/briefcase dev
```

The first launch asks for Bluetooth permission. To pair a new board, press its
reset button, and press it again when the light blinks blue quickly.

## Test

```console
.venv/bin/ruff check . && .venv/bin/ruff format --check .
.venv/bin/pytest
```

With a bonded board nearby, the opt-in hardware tests check the transport and
protocol against the real thing. They write one scratch file and delete it:

```console
.venv/bin/pytest -m hardware --board CIRCUITPY -v -s
```

`docs/manual-checks.md` lists the checks that need a person.
````

- [ ] **Step 3: Commit the documents**

```bash
git add docs/manual-checks.md README.md
git commit -m "Add the manual checklist and the README"
```

- [ ] **Step 4: Run the manual checklist end to end** *(needs the board)*

Run: `briefcase dev`
Work through every box in `docs/manual-checks.md`. For each failure, write a failing test that reproduces it where a fake can (session or screen), fix the code, and commit with a message naming the check. Record anything that cannot be reproduced with a fake as a note at the bottom of the checklist.

- [ ] **Step 5: Confirm the packaged app**

Run: `briefcase create macOS && briefcase build macOS && briefcase run macOS`
Expected: the packaged app launches, asks for Bluetooth permission once under the PyScribBLE name, and connects to the board. This is the first run where the Info.plist usage string and entitlement from `permission.bluetooth` matter.

- [ ] **Step 6: Final commit**

Run: `ruff check . && ruff format --check . && pytest`
Expected: clean and PASS.

```bash
git add -A
git commit -m "Verify version 1 end to end on macOS"
```

---

## Follow-on plans

Each of these produces working software on its own and gets its own plan once this one is done:

1. **iOS on a device.** `briefcase create iOS`, `briefcase open iOS`, run on a phone from Xcode with Developer Mode on. Check the home-screen name fits, the pairing prompt, the keyboard over the editor, and the hardware checklist on the phone. No new code is expected beyond layout fixes; the CoreBluetooth transport is the same.
2. **Android.** A short spike on subclassing `ScanCallback` and `BluetoothGattCallback` under Chaquopy, choosing between its static proxy generator and a Java shim added through `build_gradle_extra_content`. Then `ble/android.py` behind the same `Transport` interface, with the hardware tests run on a phone, and `default_transport` extended.
3. **The console.** The stretch goal: a console widget for Toga and a console screen over the board's REPL characteristics, through the same `Connection` interface.
