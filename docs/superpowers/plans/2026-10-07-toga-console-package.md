# toga-console Package Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build `toga-console`, a Toga widget that behaves like a console for any pipe-like source, with native backends for macOS, iOS, and Android, as its own installable package inside this repository.

**Architecture:** A pure-Python model (streams with incremental decoding and escape stripping, a scrollback with a cursor) feeds a flush protocol of three backend calls: `trim_lines`, `replace_tail`, and `clear`. The `Console` interface subclasses `toga.MultilineTextInput` and finds its backend through the entry point group `toga_console.backend.<toga backend>`, exactly as toga-code-editor does. Sources are pump tasks owned by an `Attachment`. A demo app with a self-test exercises each native backend.

**Tech Stack:** Python >= 3.11 for the package (this repository's venv is 3.14), toga-core 0.5.7, toga-dummy for tests, rubicon-objc for Cocoa and iOS, Chaquopy's `java`/`android` modules for Android, Briefcase 0.4 for the demo app, pytest 9 with pytest-asyncio in auto mode, ruff.

**Spec:** `docs/superpowers/specs/2026-10-07-toga-console-design.md`. The PyScribBLE integration (session subscription, the editor pane, the hardware test) is a second plan and is not in this one.

## Global Constraints

- Package `toga-console`, module `toga_console`, widget class `Console`, entry point group `toga_console.backend.<toga backend>` for `toga_dummy`, `toga_cocoa`, `toga_iOS`, `toga_android`. No `togax_` prefix. The `factory` property suppresses only the `"Unrecognized official Toga interface"` RuntimeWarning around `get_factory("toga_console")`.
- The package depends only on `toga-core >= 0.5.7` and declares `requires-python = ">= 3.11"`; its code uses no syntax newer than 3.11.
- The widget is always read-only and always selectable; monospace unless a font family is given; `readonly` is not a constructor parameter.
- Constants, verbatim from the spec: `FLUSH_INTERVAL = 0.05`, `DEFAULT_MAX_LINES = 2000`, `MAX_LINE_LENGTH = 4096`, `MAX_SEQUENCE_LENGTH = 256`, `READ_CHUNK = 4096`. Default styles: `{"stderr": Style(color="red")}`.
- Console semantics, verbatim from spec section 5: `\n` commits, `\r` moves to column 0 and later text overwrites, `\b` moves back one column not below 0, `\t` is kept, CSI and OSC and other escape sequences are consumed, other C0 characters and DEL are dropped, a sequence reaching 256 characters is abandoned, a line reaching 4096 cells is committed.
- Package tests run with `filterwarnings = ["error"]` on the dummy backend: `cd packages/toga-console && ../../.venv/bin/pytest -q -p no:cacheprovider`. The root suite must stay at 202 passed, 9 skipped: `.venv/bin/pytest -q -p no:cacheprovider`.
- Commits name their files explicitly. Never `git add -A`, `git add .`, or `git add tools`. Never commit `circuitplayground_nrf52840_bootloader-*`, `firmware/`, or `tools/flash_cpb.py`; they belong to someone else and are not git-ignored on purpose.
- Nothing in this plan touches Bluetooth or the board. Running `briefcase dev` and `briefcase run` for the demo app from this session is fine.

## Review Focus

1. **CRLF split across two chunks** (`\r` ends one, `\n` starts the next): one line break, not two. Pinned by `test_crlf_split_across_puts_is_one_line_break` in Task 2.
2. **An OSC terminator split across chunks** (`ESC` ends one chunk, `\` starts the next): the title sequence is consumed whole and the text after it shows. Pinned by `test_an_escape_sequence_split_across_chunks` in Task 1.
3. **One write larger than the scrollback** (50 lines into a 5-line console): the display shows the last 5 lines, rebuilt from a clear rather than a trim. Pinned by `test_a_burst_larger_than_max_lines_rebuilds_the_display` in Task 3.
4. **A source that ends without a trailing newline**: the partial last line is shown. Pinned by `test_a_real_subprocess_on_both_streams` in Task 4.
5. **Clearing while a source is still streaming**: output after the clear appears and the display matches the model. Pinned by `test_clear_during_streaming_keeps_later_output` in Task 4.

---

## File structure

```
packages/toga-console/
  pyproject.toml                       package metadata, entry points, pytest and ruff config
  LICENSE                              BSD-3-Clause, copied from the repository root
  README.md                            usage and API (Task 8)
  src/toga_console/__init__.py         exports Attachment, Console, Style, __version__
  src/toga_console/model.py            Style, Stream (decoder + escape parser), Scrollback, Flush
  src/toga_console/console.py          the Console widget interface and the flush scheduling
  src/toga_console/sources.py          Attachment and the pumps behind Console.attach
  src/toga_console/dummy_console.py    dummy backend with a shadow string
  src/toga_console/cocoa_console.py    macOS backend on NSTextStorage
  src/toga_console/iOS_console.py      iOS backend on UITextView's NSTextStorage
  src/toga_console/android_console.py  Android backend on EditText's Editable
  tests/conftest.py                    dummy backend, event log reset, app fixture
  tests/test_package.py                version
  tests/test_model.py                  streams and scrollback
  tests/test_console.py                the widget on the dummy backend
  tests/test_sources.py                attach: reader, async iterable, pipe, subprocess
  examples/console_demo/pyproject.toml Briefcase demo app
  examples/console_demo/LICENSE
  examples/console_demo/src/console_demo/__init__.py
  examples/console_demo/src/console_demo/__main__.py
  examples/console_demo/src/console_demo/app.py
```

Repository files touched: `pyproject.toml` (editor pin, Briefcase `requires`, isort), `.github/workflows/ci.yml` (install and test the package), `docs/superpowers/specs/2026-10-07-toga-console-design.md` (two wording amendments, Task 1).

---

### Task 1: Package skeleton, repository wiring, and streams

**Files:**
- Create: `packages/toga-console/pyproject.toml`, `packages/toga-console/LICENSE`, `packages/toga-console/README.md`, `packages/toga-console/src/toga_console/__init__.py`, `packages/toga-console/src/toga_console/model.py`, `packages/toga-console/tests/conftest.py`, `packages/toga-console/tests/test_package.py`, `packages/toga-console/tests/test_model.py`
- Modify: `pyproject.toml` (root), `.github/workflows/ci.yml`, `docs/superpowers/specs/2026-10-07-toga-console-design.md`

**Interfaces:**
- Consumes: nothing.
- Produces: `toga_console.model.Style(color: str | None = None, bold: bool = False, italic: bool = False)` (frozen dataclass), `toga_console.model.PLAIN = Style()`, `toga_console.model.MAX_SEQUENCE_LENGTH = 256`, `toga_console.model.Stream(name: str, encoding: str = "utf-8", errors: str = "replace")` with `decode(data: bytes) -> str` and `filter(text: str) -> str`, `toga_console.__version__`.

- [ ] **Step 1: Write the package metadata, licence, and README stub**

`packages/toga-console/pyproject.toml`:

```toml
[build-system]
requires = ["setuptools >= 77"]
build-backend = "setuptools.build_meta"

[project]
name = "toga-console"
version = "0.1.0.dev0"
description = "A Toga widget that behaves like a console, showing the output of any pipe-like source."
readme = "README.md"
requires-python = ">= 3.11"
license = "BSD-3-Clause"
license-files = ["LICENSE"]
authors = [{name = "Kattni", email = "hello@kattni.com"}]
# A coming Toga release recognises official external widgets by this entry; the
# warning suppression in console.py stays until that release ships.
maintainers = [{name = "BeeWare Team", email = "team@beeware.org"}]
keywords = ["gui", "widget", "toga", "console", "terminal", "subprocess"]
classifiers = [
    "Development Status :: 3 - Alpha",
    "Intended Audience :: Developers",
    "Programming Language :: Python :: 3",
    "Programming Language :: Python :: 3 :: Only",
    "Topic :: Software Development :: User Interfaces",
    "Topic :: Software Development :: Widget Sets",
]
dependencies = [
    "toga-core >= 0.5.7",
]

[project.entry-points."toga_console.backend.toga_dummy"]
Console = "toga_console.dummy_console:Console"

[project.entry-points."toga_console.backend.toga_cocoa"]
Console = "toga_console.cocoa_console:Console"

[project.entry-points."toga_console.backend.toga_iOS"]
Console = "toga_console.iOS_console:Console"

[project.entry-points."toga_console.backend.toga_android"]
Console = "toga_console.android_console:Console"

[dependency-groups]
test = [
    "pytest >= 9",
    "pytest-asyncio >= 1.4",
    "toga-dummy >= 0.5.7",
]
dev = [
    {include-group = "test"},
    "briefcase >= 0.4.5",
    "ruff",
]

[tool.setuptools.packages.find]
where = ["src"]

[tool.ruff]
line-length = 88
target-version = "py311"

[tool.ruff.lint]
select = ["E", "W", "F", "UP", "B", "ASYNC", "C4", "I"]
# E501: the formatter wraps code; long strings and asserts stay readable.
ignore = ["E501"]

[tool.ruff.lint.isort]
known-first-party = ["toga_console"]

[tool.pytest.ini_options]
asyncio_mode = "auto"
asyncio_default_fixture_loop_scope = "function"
filterwarnings = ["error"]
testpaths = ["tests"]
```

Copy the licence and write the stub:

```bash
cd /Users/kattni/Development/pyscribble && mkdir -p packages/toga-console/src/toga_console packages/toga-console/tests && cp LICENSE packages/toga-console/LICENSE && printf '# toga-console\n\nA Toga widget that behaves like a console. Documentation arrives with the package.\n' > packages/toga-console/README.md
```

`packages/toga-console/src/toga_console/__init__.py` (Step 6 adds the `Style` export once `model.py` exists):

```python
from importlib.metadata import version

__version__ = version("toga-console")

__all__ = ["__version__"]
```

`packages/toga-console/tests/conftest.py`:

```python
import os

import pytest
import toga
from toga_dummy.utils import EventLog


def pytest_configure(config):
    # Run against the dummy backend even when a real backend is installed in the venv
    # (for example after running the demo app with Briefcase).
    os.environ.setdefault("TOGA_BACKEND", "toga_dummy")


@pytest.fixture(autouse=True)
def reset_event_log():
    EventLog.reset()


@pytest.fixture
async def app(tmp_path, monkeypatch):
    # Keep any paths the dummy backend generates inside the test's temp directory.
    monkeypatch.setenv("TOGA_DUMMY_HOME", str(tmp_path / "toga-dummy"))
    # The fixture is async so the app's event loop is the running pytest-asyncio loop.
    return toga.App(formal_name="Test App", app_id="org.beeware.toga_console.test")
```

`packages/toga-console/tests/test_package.py`:

```python
import toga_console


def test_version():
    assert toga_console.__version__ == "0.1.0.dev0"
```

- [ ] **Step 2: Run the version test to verify it fails**

Run: `cd /Users/kattni/Development/pyscribble/packages/toga-console && ../../.venv/bin/pytest -q -p no:cacheprovider tests/test_package.py`
Expected: FAIL with `ModuleNotFoundError: No module named 'toga_console'` during collection (the package is not installed yet). If it instead fails with `No module named 'toga_console.model'` the stub import order is wrong; fix the file.

- [ ] **Step 3: Install the package editable into the repository venv, then run again**

```bash
cd /Users/kattni/Development/pyscribble && uv pip install -e packages/toga-console
```

Expected: `Installed 1 package` ending with `toga-console==0.1.0.dev0 (from file:///Users/kattni/Development/pyscribble/packages/toga-console)`.

Run: `cd /Users/kattni/Development/pyscribble/packages/toga-console && ../../.venv/bin/pytest -q -p no:cacheprovider tests/test_package.py`
Expected: `1 passed`.

- [ ] **Step 4: Write the failing stream tests**

`packages/toga-console/tests/test_model.py`:

```python
import pytest

from toga_console.model import MAX_SEQUENCE_LENGTH, Stream, Style


def make_stream(encoding="utf-8", errors="replace"):
    return Stream("stdout", encoding, errors)


def test_style_is_a_frozen_value():
    style = Style()
    assert (style.color, style.bold, style.italic) == (None, False, False)
    assert Style(color="red") == Style(color="red")
    assert {Style(bold=True)} == {Style(bold=True)}
    with pytest.raises(AttributeError):
        style.bold = True


def test_decodes_a_multibyte_character_split_across_chunks():
    stream = make_stream()
    snake = "🐍".encode()
    assert stream.decode(snake[:2]) == ""
    assert stream.decode(snake[2:]) == "🐍"


def test_undecodable_bytes_follow_the_errors_policy():
    # The byte after 0xE9 proves it was not the start of a sequence; a trailing
    # 0xE9 alone is held back, as the split-character test requires.
    assert make_stream().decode(b"caf\xe9s") == "caf�s"
    assert make_stream(encoding="latin-1").decode(b"caf\xe9s") == "cafés"


@pytest.mark.parametrize(
    "sequence",
    [
        "\x1b[31m",  # SGR colour
        "\x1b[0K",  # erase to end of line
        "\x1b[2J",  # clear screen
        "\x1b[?25l",  # hide cursor, private parameter
        "\x1b]0;Done | 10.3.1\x07",  # OSC title, BEL terminator
        "\x1b]0;Done | 10.3.1\x1b\\",  # OSC title, ST terminator
        "\x1b(B",  # charset designation, intermediate + final
        "\x1b7",  # save cursor
        "\x1bM",  # reverse index
        "\x1b=",  # keypad mode
    ],
)
def test_escape_sequences_are_stripped(sequence):
    assert make_stream().filter(f"a{sequence}b") == "ab"


def test_an_escape_sequence_split_across_chunks():
    stream = make_stream()
    assert stream.filter("a\x1b]0;tit") == "a"
    assert stream.filter("le\x1b") == ""
    assert stream.filter("\\b") == "b"


def test_a_csi_sequence_split_across_chunks():
    stream = make_stream()
    assert stream.filter("x\x1b[3") == "x"
    assert stream.filter("1my") == "y"


def test_an_escape_inside_an_osc_starts_a_new_sequence():
    # ESC that is not followed by a backslash abandons the OSC and opens a new sequence.
    assert make_stream().filter("a\x1b]0;title\x1b[31mb") == "ab"


def test_an_escape_followed_by_a_control_character_is_text():
    assert make_stream().filter("a\x1b\nb") == "a\nb"


def test_an_endless_sequence_is_abandoned_at_the_bound():
    stream = make_stream()
    assert stream.filter("\x1b]" + "x" * (MAX_SEQUENCE_LENGTH - 2)) == ""
    assert stream.filter("after") == "after"
    assert stream.filter("\x1b]" + "x" * (MAX_SEQUENCE_LENGTH - 2) + "tail") == "tail"


def test_streams_keep_their_own_parser_state():
    one, two = make_stream(), make_stream()
    assert one.filter("\x1b[") == ""
    assert two.filter("plain") == "plain"
    assert one.filter("mdone") == "done"
```

- [ ] **Step 5: Run the stream tests to verify they fail**

Run: `cd /Users/kattni/Development/pyscribble/packages/toga-console && ../../.venv/bin/pytest -q -p no:cacheprovider tests/test_model.py`
Expected: FAIL at collection with `ImportError: cannot import name 'MAX_SEQUENCE_LENGTH' from 'toga_console.model'`.

- [ ] **Step 6: Implement `Style` and `Stream`**

`packages/toga-console/src/toga_console/model.py`:

```python
"""The console model: streams, escape stripping, and the scrollback.

Nothing here imports Toga. The widget feeds text through a :class:`Stream` into a
:class:`Scrollback`, then asks the scrollback what the display must do.
"""

from __future__ import annotations

import codecs
from dataclasses import dataclass

MAX_SEQUENCE_LENGTH = 256
"""An escape sequence this long without its terminator is abandoned and dropped."""


@dataclass(frozen=True)
class Style:
    """How a stream's text is drawn.

    ``color`` is any Toga colour value, or ``None`` for the widget's own text colour.
    """

    color: str | None = None
    bold: bool = False
    italic: bool = False


PLAIN = Style()

_ESC = "\x1b"
_BEL = "\x07"
# Escape-parser states.
_GROUND, _ESCAPE, _CSI, _OSC, _OSC_ESCAPE, _INTERMEDIATE = range(6)


class Stream:
    """One named channel.

    The decoder and the escape-parser state persist across chunks, so a multibyte
    character or a control sequence split between two chunks is handled whole.
    """

    def __init__(self, name: str, encoding: str = "utf-8", errors: str = "replace"):
        self.name = name
        self._decoder = codecs.getincrementaldecoder(encoding)(errors)
        self._state = _GROUND
        self._length = 0

    def decode(self, data: bytes) -> str:
        return self._decoder.decode(data)

    def filter(self, text: str) -> str:
        """Return ``text`` without escape sequences, remembering one left open."""
        out: list[str] = []
        for ch in text:
            while True:
                if self._state == _GROUND:
                    if ch == _ESC:
                        self._state, self._length = _ESCAPE, 1
                    else:
                        out.append(ch)
                    break
                self._length += 1
                if self._length >= MAX_SEQUENCE_LENGTH:
                    self._state = _GROUND
                    break
                if self._state == _ESCAPE:
                    if ch == "[":
                        self._state = _CSI
                    elif ch == "]":
                        self._state = _OSC
                    elif "\x20" <= ch <= "\x2f":
                        self._state = _INTERMEDIATE
                    elif "\x30" <= ch <= "\x7e":
                        self._state = _GROUND  # a two-character sequence, complete
                    else:
                        # Not a sequence after all; the character is text.
                        self._state = _GROUND
                        continue
                elif self._state == _CSI:
                    if "\x40" <= ch <= "\x7e":
                        self._state = _GROUND
                elif self._state == _OSC:
                    if ch == _BEL:
                        self._state = _GROUND
                    elif ch == _ESC:
                        self._state = _OSC_ESCAPE
                elif self._state == _OSC_ESCAPE:
                    if ch == "\\":
                        self._state = _GROUND
                    else:
                        # The ESC opened a new sequence instead of ending the OSC.
                        self._state, self._length = _ESCAPE, 1
                        continue
                else:  # _INTERMEDIATE
                    if "\x30" <= ch <= "\x7e":
                        self._state = _GROUND
                break
        return "".join(out)
```

Then make `packages/toga-console/src/toga_console/__init__.py` export the style:

```python
from importlib.metadata import version

from .model import Style

__version__ = version("toga-console")

__all__ = ["Style", "__version__"]
```

- [ ] **Step 7: Run the stream tests to verify they pass**

Run: `cd /Users/kattni/Development/pyscribble/packages/toga-console && ../../.venv/bin/pytest -q -p no:cacheprovider`
Expected: `20 passed` (one version test, eighteen stream tests of which ten are the parametrized cases, plus the frozen-style test).

- [ ] **Step 8: Wire the repository to the package**

In the root `pyproject.toml`, make these four edits:

1. Both editor pins, in `[project] dependencies` and in the `dev` group, change `@f8c7343` to `@c1cb8aa`:

```toml
    "toga-code-editor @ git+https://github.com/kattni/toga-code-editor.git@c1cb8aa",
```

2. In `[tool.briefcase.app.pyscribble]`, replace `requires = []` with:

```toml
requires = [
    # The console widget is developed in this repository; Briefcase makes the path
    # absolute at build time. The Android build must use a wheel instead (see
    # packages/toga-console/examples/console_demo/pyproject.toml for why).
    "./packages/toga-console",
]
```

3. In `[tool.ruff.lint.isort]`:

```toml
known-first-party = ["pyscribble", "toga_console"]
```

4. Nothing else changes; the `dev` and `test` groups do not list the package. A dependency group cannot carry a relative path under `uv pip install --group`, so the editable install is an explicit command, below and in CI.

`.github/workflows/ci.yml`, replace the Install and Test steps:

```yaml
      - name: Install
        run: |
          uv venv --python 3.14
          uv pip install --group dev
          uv pip install -e packages/toga-console
      - name: Lint
        run: |
          .venv/bin/ruff check .
          .venv/bin/ruff format --check .
      - name: Test
        run: |
          .venv/bin/pytest
          cd packages/toga-console && ../../.venv/bin/pytest
```

Amend the spec in two places so it matches what this plan builds. In section 2, replace the uv bullet with:

```markdown
- uv: the development venv installs the package editable with `uv pip install -e packages/toga-console`, an explicit command in the README and CI, because a dependency group cannot carry a relative path under `uv pip install --group`.
```

In section 6, under "The flush protocol", replace the first sentence with:

```markdown
A write updates the model and schedules a flush: a task that sleeps `FLUSH_INTERVAL` and then applies the changes, unless one is pending. A task rather than a bare `call_later`, because Toga's Android loop only wakes reliably for tasks (the editor's debounce learned this). When no loop is running, the write applies at once.
```

Then refresh the editor and check the root suite:

```bash
cd /Users/kattni/Development/pyscribble && uv pip install --group dev && .venv/bin/pytest -q -p no:cacheprovider 2>&1 | tail -2
```

Expected: uv reports the editor updated to the `c1cb8aa` commit; pytest ends with `202 passed, 9 skipped`.

Run: `cd /Users/kattni/Development/pyscribble && .venv/bin/ruff check . && .venv/bin/ruff format --check .`
Expected: `All checks passed!` and `N files already formatted` with no files listed as needing formatting. If `ruff format --check` lists a package file, run `.venv/bin/ruff format packages/toga-console` and re-run the package tests.

- [ ] **Step 9: Commit**

```bash
cd /Users/kattni/Development/pyscribble && git add pyproject.toml .github/workflows/ci.yml docs/superpowers/specs/2026-10-07-toga-console-design.md packages/toga-console/pyproject.toml packages/toga-console/LICENSE packages/toga-console/README.md packages/toga-console/src/toga_console/__init__.py packages/toga-console/src/toga_console/model.py packages/toga-console/tests/conftest.py packages/toga-console/tests/test_package.py packages/toga-console/tests/test_model.py && git commit -m "Start the toga-console package: streams with incremental decoding and escape stripping"
```

---

### Task 2: The scrollback and the flush bookkeeping

**Files:**
- Modify: `packages/toga-console/src/toga_console/model.py`
- Test: `packages/toga-console/tests/test_model.py`

**Interfaces:**
- Consumes: `Style`, `PLAIN` from Task 1.
- Produces: `DEFAULT_MAX_LINES = 2000`, `MAX_LINE_LENGTH = 4096`, `Run = tuple[str, Style]`, `Flush(clear: bool, trim: int, runs: list[Run] | None)`, `Scrollback(max_lines: int)` with `max_lines` (settable, trims at once), `lines: deque[list[Run]]`, `text: str`, `put(text: str, style: Style) -> None`, `current_runs() -> list[Run]`, `clear() -> None`, `take_flush() -> Flush | None`.

- [ ] **Step 1: Write the failing scrollback tests**

Append to `packages/toga-console/tests/test_model.py`:

```python
from toga_console.model import MAX_LINE_LENGTH, PLAIN, Scrollback  # noqa: E402

RED = Style(color="red")


def test_newline_commits_a_line():
    scrollback = Scrollback(max_lines=10)
    scrollback.put("hello\nwor", PLAIN)
    assert scrollback.text == "hello\nwor"
    assert len(scrollback.lines) == 1


def test_carriage_return_overwrites_from_the_start_of_the_line():
    scrollback = Scrollback(10)
    scrollback.put("Progress: 10%\rProgress: 100%\n", PLAIN)
    assert scrollback.text == "Progress: 100%\n"
    scrollback.put("abcdef\rXY", PLAIN)
    assert scrollback.text == "Progress: 100%\nXYcdef"


def test_crlf_split_across_puts_is_one_line_break():
    scrollback = Scrollback(10)
    scrollback.put("one\r", PLAIN)
    scrollback.put("\ntwo\r\n", PLAIN)
    assert scrollback.text == "one\ntwo\n"


def test_backspace_moves_back_one_column_but_not_past_the_start():
    scrollback = Scrollback(10)
    scrollback.put("abc\b\bX", PLAIN)
    assert scrollback.text == "aXc"
    scrollback.put("\b\b\b\b\bY", PLAIN)
    assert scrollback.text == "YXc"


def test_other_control_characters_are_dropped_and_tabs_kept():
    scrollback = Scrollback(10)
    scrollback.put("a\x00b\x07c\td\x7fe", PLAIN)
    assert scrollback.text == "abc\tde"


def test_a_line_at_the_length_limit_is_committed():
    scrollback = Scrollback(10)
    scrollback.put("x" * (MAX_LINE_LENGTH + 1), PLAIN)
    assert len(scrollback.lines) == 1
    assert scrollback.text == "x" * MAX_LINE_LENGTH + "\nx"


def test_oldest_lines_drop_past_max_lines():
    scrollback = Scrollback(2)
    scrollback.put("1\n2\n3\n", PLAIN)
    assert scrollback.text == "2\n3\n"
    scrollback.max_lines = 1
    assert scrollback.text == "3\n"


def test_styles_form_runs_per_line():
    scrollback = Scrollback(10)
    scrollback.put("ab", PLAIN)
    scrollback.put("cd", RED)
    scrollback.put("e\n", RED)
    assert scrollback.lines[0] == [("ab", PLAIN), ("cde", RED)]
    scrollback.put("x", PLAIN)
    scrollback.put("\rY", RED)
    assert scrollback.current_runs() == [("Y", RED)]


def test_text_ends_with_a_newline_only_after_a_newline():
    scrollback = Scrollback(10)
    scrollback.put("a\n", PLAIN)
    assert scrollback.text == "a\n"
    scrollback.put("b", PLAIN)
    assert scrollback.text == "a\nb"


def test_first_flush_replaces_the_tail_with_everything():
    scrollback = Scrollback(10)
    scrollback.put("a\nb", PLAIN)
    flush = scrollback.take_flush()
    assert (flush.clear, flush.trim, flush.runs) == (False, 0, [("a\nb", PLAIN)])
    assert scrollback.take_flush() is None


def test_flush_carries_the_old_tail_new_lines_and_the_new_tail():
    scrollback = Scrollback(10)
    scrollback.put("a", PLAIN)
    scrollback.take_flush()
    scrollback.put("b\nc\nd", RED)
    flush = scrollback.take_flush()
    assert (flush.clear, flush.trim) == (False, 0)
    assert flush.runs == [("a", PLAIN), ("b\nc\nd", RED)]


def test_trim_within_the_displayed_lines():
    scrollback = Scrollback(3)
    scrollback.put("1\n2\n3\n", PLAIN)
    scrollback.take_flush()
    scrollback.put("4\n", PLAIN)
    flush = scrollback.take_flush()
    assert (flush.clear, flush.trim, flush.runs) == (False, 1, [("4\n", PLAIN)])


def test_trim_beyond_the_displayed_lines_clears_and_rebuilds():
    scrollback = Scrollback(3)
    scrollback.put("1\n", PLAIN)
    scrollback.take_flush()
    scrollback.put("2\n3\n4\n5\n", PLAIN)  # drops lines 1 and 2: more than was displayed
    flush = scrollback.take_flush()
    assert (flush.clear, flush.trim, flush.runs) == (True, 0, [("3\n4\n5\n", PLAIN)])


def test_a_trim_only_flush_leaves_the_tail_alone():
    scrollback = Scrollback(3)
    scrollback.put("1\n2\n3\n", PLAIN)
    scrollback.take_flush()
    scrollback.max_lines = 2
    flush = scrollback.take_flush()
    assert (flush.clear, flush.trim, flush.runs) == (False, 1, None)


def test_cursor_moves_alone_do_not_dirty_the_tail():
    scrollback = Scrollback(3)
    scrollback.put("abc", PLAIN)
    scrollback.take_flush()
    scrollback.put("\r\b", PLAIN)
    assert scrollback.take_flush() is None


def test_clear_resets_everything():
    scrollback = Scrollback(3)
    scrollback.put("1\n2", PLAIN)
    scrollback.take_flush()
    scrollback.clear()
    assert scrollback.text == ""
    assert scrollback.take_flush() is None
    scrollback.put("x", PLAIN)
    assert scrollback.take_flush().runs == [("x", PLAIN)]
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `cd /Users/kattni/Development/pyscribble/packages/toga-console && ../../.venv/bin/pytest -q -p no:cacheprovider tests/test_model.py`
Expected: FAIL at collection with `ImportError: cannot import name 'MAX_LINE_LENGTH' from 'toga_console.model'`.

- [ ] **Step 3: Implement the scrollback**

Append to `packages/toga-console/src/toga_console/model.py` (after `Stream`), and add `from collections import deque` to the imports at the top:

```python
DEFAULT_MAX_LINES = 2000
"""Committed lines kept; the oldest drop past this."""

MAX_LINE_LENGTH = 4096
"""A line reaching this many cells is committed as if a newline had arrived."""

Run = tuple[str, Style]
"""A stretch of text drawn in one style."""


@dataclass
class Flush:
    """What one display update must do, in order.

    ``clear`` empties the display first; otherwise ``trim`` lines are removed from the
    top. Then ``runs`` replace everything after the display's last newline; ``None``
    means the tail did not change.
    """

    clear: bool
    trim: int
    runs: list[Run] | None


def _extend(runs: list[Run], text: str, style: Style) -> None:
    """Append text to ``runs``, merging it into the last run when the style matches."""
    if runs and runs[-1][1] == style:
        runs[-1] = (runs[-1][0] + text, style)
    else:
        runs.append((text, style))


def _runs(cells: list[str], styles: list[Style]) -> list[Run]:
    runs: list[Run] = []
    for ch, style in zip(cells, styles, strict=True):
        _extend(runs, ch, style)
    return runs


class Scrollback:
    """Committed lines plus the current line with a cursor, and the flush counters.

    The display shows the committed lines as of the last flush followed by the current
    line as of that flush. ``take_flush`` turns what changed since into one
    :class:`Flush`.
    """

    def __init__(self, max_lines: int):
        self._max_lines = max_lines
        self.lines: deque[list[Run]] = deque()
        self._cells: list[str] = []
        self._styles: list[Style] = []
        self._cursor = 0
        self._displayed = 0  # committed lines the display showed after the last flush
        self._committed = 0  # lines committed since
        self._dropped = 0  # lines dropped from the top since
        self._tail_dirty = False

    @property
    def max_lines(self) -> int:
        return self._max_lines

    @max_lines.setter
    def max_lines(self, value: int) -> None:
        self._max_lines = value
        self._trim()

    @property
    def text(self) -> str:
        parts = ["".join(text for text, _ in line) + "\n" for line in self.lines]
        parts.append("".join(self._cells))
        return "".join(parts)

    def current_runs(self) -> list[Run]:
        return _runs(self._cells, self._styles)

    def put(self, text: str, style: Style) -> None:
        for ch in text:
            if ch == "\n":
                self._commit()
            elif ch == "\r":
                self._cursor = 0
            elif ch == "\b":
                self._cursor = max(0, self._cursor - 1)
            elif ch == "\t" or (ch >= " " and ch != "\x7f"):
                if self._cursor < len(self._cells):
                    self._cells[self._cursor] = ch
                    self._styles[self._cursor] = style
                else:
                    self._cells.append(ch)
                    self._styles.append(style)
                self._cursor += 1
                self._tail_dirty = True
                if len(self._cells) >= MAX_LINE_LENGTH:
                    self._commit()
            # Every other control character is dropped.

    def clear(self) -> None:
        self.lines.clear()
        self._cells, self._styles, self._cursor = [], [], 0
        self._displayed = self._committed = self._dropped = 0
        self._tail_dirty = False

    def take_flush(self) -> Flush | None:
        committed, dropped, dirty = self._committed, self._dropped, self._tail_dirty
        if not (committed or dropped or dirty):
            return None
        clear = dropped > self._displayed
        runs: list[Run] | None = None
        if committed or dirty or clear:
            runs = []
            if clear:
                new_lines = list(self.lines)
            elif committed:
                new_lines = list(self.lines)[-committed:]
            else:
                new_lines = []
            for line in new_lines:
                for text, style in line:
                    _extend(runs, text, style)
                _extend(runs, "\n", runs[-1][1] if runs else PLAIN)
            for text, style in self.current_runs():
                _extend(runs, text, style)
        self._displayed = len(self.lines)
        self._committed = self._dropped = 0
        self._tail_dirty = False
        return Flush(clear=clear, trim=0 if clear else dropped, runs=runs)

    def _commit(self) -> None:
        self.lines.append(self.current_runs())
        self._cells, self._styles, self._cursor = [], [], 0
        self._committed += 1
        self._tail_dirty = True
        self._trim()

    def _trim(self) -> None:
        while len(self.lines) > self._max_lines:
            self.lines.popleft()
            self._dropped += 1
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `cd /Users/kattni/Development/pyscribble/packages/toga-console && ../../.venv/bin/pytest -q -p no:cacheprovider`
Expected: `36 passed`.

Run: `cd /Users/kattni/Development/pyscribble && .venv/bin/ruff check packages/toga-console && .venv/bin/ruff format --check packages/toga-console`
Expected: `All checks passed!` and no file listed. Format if needed and re-run the tests.

- [ ] **Step 5: Commit**

```bash
cd /Users/kattni/Development/pyscribble && git add packages/toga-console/src/toga_console/model.py packages/toga-console/tests/test_model.py && git commit -m "Add the console scrollback: cursor semantics, trimming, and flush bookkeeping"
```

---

### Task 3: The Console widget and the dummy backend

**Files:**
- Create: `packages/toga-console/src/toga_console/console.py`, `packages/toga-console/src/toga_console/dummy_console.py`, `packages/toga-console/tests/test_console.py`
- Modify: `packages/toga-console/src/toga_console/__init__.py`

**Interfaces:**
- Consumes: `Scrollback`, `Stream`, `Style`, `PLAIN`, `DEFAULT_MAX_LINES`, `Flush` from Tasks 1 and 2.
- Produces: `toga_console.Console(id=None, style=None, *, max_lines=2000, encoding="utf-8", errors="replace", follow=True, styles=None, placeholder=None, on_change=None, **kwargs)` with `write(data: bytes | str, *, stream: str = "stdout") -> None`, `clear() -> None`, `flush() -> None`, properties `value: str`, `max_lines: int`, `follow: bool`, `styles: dict[str, Style]`; `toga_console.console.FLUSH_INTERVAL = 0.05`, `toga_console.console.DEFAULT_STYLES`. The backend contract every backend implements: `replace_tail(runs: list[tuple[str, Style]])`, `trim_lines(count: int)`, `clear()`, plus the inherited `scroll_to_bottom()`. The dummy backend exposes `shadow: str` and `get_value()` returning it.

- [ ] **Step 1: Write the failing widget tests**

`packages/toga-console/tests/test_console.py`:

```python
import asyncio
import random
import warnings

import pytest
from toga.fonts import MONOSPACE, SERIF
from toga.platform import get_factory
from toga.style import Pack
from toga_dummy.utils import EventLog, assert_action_performed, attribute_value

from toga_console import Console, Style
from toga_console.console import FLUSH_INTERVAL

RED = Style(color="red")


def actions(widget, name):
    """The recorded calls of one backend action, oldest first; [] when none."""
    try:
        return EventLog.performed_actions(widget, name)
    except AttributeError:
        return []


def test_defaults(app):
    console = Console()

    assert_action_performed(console, "create Console")
    assert console.value == ""
    assert console.max_lines == 2000
    assert console.follow is True
    assert console.readonly is True
    assert console.style.font_family == [MONOSPACE]
    assert console.styles == {"stderr": RED}
    assert attribute_value(console, "readonly") is True
    assert actions(console, "replace tail") == []
    assert actions(console, "clear") == []


@pytest.mark.parametrize(
    "kwargs, expected",
    [
        ({"font_family": SERIF}, [SERIF]),
        ({"style": Pack(font_family=SERIF)}, [SERIF]),
        ({"style": Pack(flex=1)}, [MONOSPACE]),
    ],
)
def test_font_family(app, kwargs, expected):
    """Monospace is the default unless the caller chose a font family."""
    assert Console(**kwargs).style.font_family == expected


def test_placeholder_passes_through(app):
    assert attribute_value(Console(placeholder="Nothing yet"), "placeholder") == "Nothing yet"


def test_constructor_validation(app):
    with pytest.raises(ValueError, match="max_lines"):
        Console(max_lines=0)
    with pytest.raises(LookupError):
        Console(encoding="no-such-codec")


def test_readonly_cannot_be_turned_off(app):
    console = Console()
    assert console.readonly is True
    with pytest.raises(ValueError, match="always read-only"):
        console.readonly = False
    assert attribute_value(console, "readonly") is True


def test_no_interface_warning(app):
    get_factory.cache_clear()
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        Console()


async def test_write_shows_after_a_flush(app):
    console = Console()
    console.write(b"hello\n")
    assert console.value == "hello\n"
    assert console._impl.shadow == ""
    console.flush()
    assert console._impl.shadow == "hello\n"
    assert actions(console, "replace tail") == [
        {"action": "replace tail", "runs": [("hello\n", Style())]}
    ]


def test_write_without_a_running_loop_shows_at_once(app):
    console = Console()
    console.write("now")
    assert console._impl.shadow == "now"


async def test_writes_coalesce_into_one_flush(app):
    console = Console()
    console.write("a")
    console.write("b")
    assert actions(console, "replace tail") == []
    await asyncio.sleep(FLUSH_INTERVAL * 3)
    assert [call["runs"] for call in actions(console, "replace tail")] == [[("ab", Style())]]
    assert console._impl.shadow == "ab"


async def test_flush_now_cancels_the_pending_flush(app):
    console = Console()
    console.write("a")
    console.flush()
    await asyncio.sleep(FLUSH_INTERVAL * 3)
    assert len(actions(console, "replace tail")) == 1


async def test_on_change_fires_once_per_changed_flush(app):
    changes = []
    console = Console(on_change=lambda widget, **kwargs: changes.append(widget.value))
    console.write("a")
    console.write("b")
    await asyncio.sleep(FLUSH_INTERVAL * 3)
    assert changes == ["ab"]
    console.write("\r\b")  # cursor moves only: the display does not change
    console.flush()
    assert changes == ["ab"]
    console.flush()  # nothing pending
    assert changes == ["ab"]


def test_streams_keep_their_own_decoder_and_style(app):
    console = Console()
    snake = "🐍".encode()
    console.write(snake[:2], stream="stderr")
    console.write(b"out", stream="stdout")
    console.write(snake[2:] + b"\n", stream="stderr")
    assert console.value == "out🐍\n"
    assert actions(console, "replace tail")[-1]["runs"] == [("out", Style()), ("🐍\n", RED)]


def test_styles_apply_to_later_writes(app):
    console = Console(styles={"log": Style(bold=True)})
    console.write("a", stream="log")
    console.styles["log"] = Style(italic=True)
    console.write("b", stream="log")
    assert actions(console, "replace tail")[-1]["runs"] == [
        ("a", Style(bold=True)),
        ("b", Style(italic=True)),
    ]


def test_write_rejects_other_types(app):
    with pytest.raises(TypeError, match="bytes or str"):
        Console().write(42)


def test_escape_sequences_and_carriage_returns(app):
    console = Console()
    console.write(
        b"\x1b]0;status\x1b\\Progress: 1%\rProgress: 100%\r\n\x1b[31mred\x1b[0m\n"
    )
    assert console.value == "Progress: 100%\nred\n"
    assert console._impl.shadow == console.value


def test_value_assignment_clears_then_writes(app):
    console = Console()
    console.write("old")
    console.value = "new\n"
    assert console.value == "new\n"
    assert console._impl.shadow == "new\n"
    assert len(actions(console, "clear")) == 1
    console.value = None
    assert console.value == ""
    assert console._impl.shadow == ""


def test_clear(app):
    console = Console()
    console.write("a\nb")
    console.clear()
    assert console.value == ""
    assert console._impl.shadow == ""
    console.write("c")
    assert console._impl.shadow == "c"


def test_max_lines_trims_at_once(app):
    console = Console(max_lines=3)
    console.write("1\n2\n3\n4\n")
    assert console._impl.shadow == "2\n3\n4\n"
    console.max_lines = 1
    assert console.value == "4\n"
    assert console._impl.shadow == "4\n"
    assert actions(console, "trim lines")[-1]["count"] == 2
    with pytest.raises(ValueError, match="max_lines"):
        console.max_lines = 0


def test_a_burst_larger_than_max_lines_rebuilds_the_display(app):
    console = Console(max_lines=5)
    console.write("seed\n")
    console.write("".join(f"{i}\n" for i in range(50)))
    assert console._impl.shadow == "45\n46\n47\n48\n49\n"
    assert len(actions(console, "clear")) == 1
    assert actions(console, "trim lines") == []


def test_follow_scrolls_after_each_changed_flush(app):
    console = Console()
    console.write("a")
    assert len(actions(console, "scroll to bottom")) == 1
    console.follow = False
    console.write("b")
    assert len(actions(console, "scroll to bottom")) == 1
    console.follow = True  # turning it on scrolls at once
    assert len(actions(console, "scroll to bottom")) == 2


def test_random_writes_keep_the_display_equal_to_the_model(app):
    rng = random.Random(20261007)
    pieces = [
        "a", "b", "é", "🐍", "\n", "\r", "\b", "\t", "\x1b[31m", "\x1b]0;t\x07",
        "x\ny\nz\n", "\x00", "Progress: 50%\r",
    ]
    console = Console(max_lines=4)
    for step in range(600):
        roll = rng.random()
        if roll < 0.8:
            text = "".join(rng.choice(pieces) for _ in range(rng.randint(1, 6)))
            stream = rng.choice(["stdout", "stderr"])
            console.write(text.encode() if rng.random() < 0.5 else text, stream=stream)
        elif roll < 0.9:
            console.max_lines = rng.randint(1, 6)
        else:
            console.clear()
        assert console._impl.shadow == console.value, f"step {step}"
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `cd /Users/kattni/Development/pyscribble/packages/toga-console && ../../.venv/bin/pytest -q -p no:cacheprovider tests/test_console.py`
Expected: FAIL at collection with `ImportError: cannot import name 'Console' from 'toga_console'`.

- [ ] **Step 3: Implement the widget and the dummy backend**

`packages/toga-console/src/toga_console/console.py`:

```python
"""The Console widget: a read-only, scrolling view fed by ``write``."""

from __future__ import annotations

import asyncio
import codecs
import warnings
from collections.abc import Mapping
from functools import cached_property
from typing import Any

import toga
from toga.fonts import MONOSPACE
from toga.platform import get_factory
from toga.widgets.base import StyleT
from toga.widgets.multilinetextinput import OnChangeHandler

from .model import DEFAULT_MAX_LINES, PLAIN, Scrollback, Stream, Style

FLUSH_INTERVAL = 0.05
"""Seconds between a write and the display update that shows it."""

DEFAULT_STYLES: Mapping[str, Style] = {"stderr": Style(color="red")}


class Console(toga.MultilineTextInput):
    def __init__(
        self,
        id: str | None = None,
        style: StyleT | None = None,
        *,
        max_lines: int = DEFAULT_MAX_LINES,
        encoding: str = "utf-8",
        errors: str = "replace",
        follow: bool = True,
        styles: Mapping[str, Style] | None = None,
        placeholder: str | None = None,
        on_change: OnChangeHandler | None = None,
        **kwargs,
    ):
        """Create a new console.

        :param id: The ID for the widget.
        :param style: A style object. If no style is provided, a default style will
            be applied to the widget.
        :param max_lines: Committed lines kept in the scrollback; the oldest drop.
        :param encoding: The encoding used to decode bytes written to any stream.
        :param errors: The decoding error policy, as for :func:`codecs.lookup`.
        :param follow: Keep the newest output in view after each update.
        :param styles: A mapping from stream name to :class:`Style`, merged over the
            default, which draws ``stderr`` in red.
        :param placeholder: The content to display when the console is empty.
        :param on_change: A handler invoked once per display update that changed
            what is shown.
        :param kwargs: Initial style properties. Unless a font family is given here or
            on ``style``, the console uses a monospace font.
        """
        if max_lines < 1:
            raise ValueError("max_lines must be at least 1")
        codecs.lookup(encoding)  # LookupError for an unknown encoding, before anything is built
        if "font_family" not in kwargs and (
            style is None or "font_family" not in style
        ):
            kwargs["font_family"] = MONOSPACE

        # State the inherited value setter needs before super().__init__() runs.
        self._encoding = encoding
        self._errors = errors
        self._scrollback = Scrollback(max_lines)
        self._streams: dict[str, Stream] = {}
        self._styles: dict[str, Style] = dict(DEFAULT_STYLES)
        if styles is not None:
            self._styles.update(styles)
        self._follow = follow
        self._pending_flush: asyncio.Task | None = None

        super().__init__(
            id=id,
            style=style,
            value=None,
            readonly=True,
            placeholder=placeholder,
            on_change=on_change,
            **kwargs,
        )

    @cached_property
    def factory(self):
        # This is an official BeeWare external widget, so its interface group uses the
        # "toga_" prefix. Toga currently warns about any "toga_" interface it does not
        # know. Until Toga provides a way to register external widgets, swallow that
        # one warning here rather than letting every app print it at startup.
        with warnings.catch_warnings():
            warnings.filterwarnings(
                "ignore",
                message="Unrecognized official Toga interface",
                category=RuntimeWarning,
            )
            return get_factory("toga_console")

    def _create(self) -> Any:
        return self.factory.Console(interface=self)

    # Content

    @property
    def value(self) -> str:
        """The scrollback text.

        Assigning clears the console, then writes the text on stream ``"stdout"``.
        """
        return self._scrollback.text

    @value.setter
    def value(self, value: object) -> None:
        if self._scrollback.text or self._pending_flush is not None:
            self.clear()
        text = "" if value is None else str(value)
        if text:
            self.write(text)

    def write(self, data: bytes | str, *, stream: str = "stdout") -> None:
        """Append ``data`` to the console on the named stream.

        Bytes are decoded with the stream's own decoder, so a multibyte character may
        span two calls. Escape sequences are stripped. The display updates shortly
        afterwards; see :meth:`flush`.
        """
        channel = self._stream(stream)
        if isinstance(data, str):
            text = data
        elif isinstance(data, (bytes, bytearray, memoryview)):
            text = channel.decode(bytes(data))
        else:
            raise TypeError(f"write() takes bytes or str, not {type(data).__name__}")
        text = channel.filter(text)
        if text:
            self._scrollback.put(text, self._styles.get(stream, PLAIN))
            self._schedule_flush()

    def clear(self) -> None:
        """Empty the scrollback and the display at once."""
        self._cancel_pending_flush()
        self._scrollback.clear()
        self._impl.clear()

    def flush(self) -> None:
        """Apply pending output to the display now instead of after the interval."""
        self._cancel_pending_flush()
        self._apply_flush()

    @property
    def max_lines(self) -> int:
        """Committed lines kept; assigning a smaller value trims at once."""
        return self._scrollback.max_lines

    @max_lines.setter
    def max_lines(self, value: int) -> None:
        if value < 1:
            raise ValueError("max_lines must be at least 1")
        self._scrollback.max_lines = value
        self.flush()

    @property
    def follow(self) -> bool:
        """Whether each display update scrolls to the newest output."""
        return self._follow

    @follow.setter
    def follow(self, value: object) -> None:
        self._follow = bool(value)
        if self._follow:
            self._impl.scroll_to_bottom()

    @property
    def styles(self) -> dict[str, Style]:
        """Stream name to style. A change applies to text written afterwards."""
        return self._styles

    @property
    def readonly(self) -> bool:
        """A console is always read-only."""
        return True

    @readonly.setter
    def readonly(self, value: object) -> None:
        # toga-core's __init__ assigns True here, which makes the native view read-only.
        if not value:
            raise ValueError("a Console is always read-only")
        self._impl.set_readonly(True)

    # Internals

    def _stream(self, name: str) -> Stream:
        try:
            return self._streams[name]
        except KeyError:
            channel = self._streams[name] = Stream(name, self._encoding, self._errors)
            return channel

    def _schedule_flush(self) -> None:
        if self._pending_flush is not None:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            self._apply_flush()  # no loop to wait on: show it now
            return
        # A task, not a bare call_later: Toga's Android loop only wakes for the former.
        self._pending_flush = loop.create_task(self._flush_later())

    async def _flush_later(self) -> None:
        await asyncio.sleep(FLUSH_INTERVAL)
        self._pending_flush = None
        self._apply_flush()

    def _cancel_pending_flush(self) -> None:
        task, self._pending_flush = self._pending_flush, None
        if task is not None:
            task.cancel()

    def _apply_flush(self) -> None:
        flush = self._scrollback.take_flush()
        if flush is None:
            return
        if flush.clear:
            self._impl.clear()
        elif flush.trim:
            self._impl.trim_lines(flush.trim)
        if flush.runs is not None:
            self._impl.replace_tail(flush.runs)
        if self._follow:
            self._impl.scroll_to_bottom()
        self.on_change()
```

`packages/toga-console/src/toga_console/dummy_console.py`:

```python
from toga_dummy.widgets.multilinetextinput import MultilineTextInput


class Console(MultilineTextInput):
    """Records the backend calls and mirrors them on a shadow string.

    The shadow lets the tests check that the calls the widget issues reproduce the
    model's text, which is the contract every native backend meets.
    """

    def create(self):
        self._action("create Console")
        self.shadow = ""

    def get_value(self):
        return self.shadow

    # Console backend contract

    def replace_tail(self, runs):
        self._action("replace tail", runs=runs)
        head, newline, _tail = self.shadow.rpartition("\n")
        kept = head + newline if newline else ""
        self.shadow = kept + "".join(text for text, _style in runs)

    def trim_lines(self, count):
        self._action("trim lines", count=count)
        for _ in range(count):
            _line, _newline, self.shadow = self.shadow.partition("\n")

    def clear(self):
        self._action("clear")
        self.shadow = ""
```

`packages/toga-console/src/toga_console/__init__.py` becomes:

```python
from importlib.metadata import version

from .console import Console
from .model import Style

__version__ = version("toga-console")

__all__ = ["Console", "Style", "__version__"]
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `cd /Users/kattni/Development/pyscribble/packages/toga-console && ../../.venv/bin/pytest -q -p no:cacheprovider`
Expected: `59 passed` (36 before, plus 23 new: `test_font_family` collects three). A `RuntimeWarning: Unrecognized official Toga interface` turned into an error means the `factory` filter is missing or misspelled.

Run: `cd /Users/kattni/Development/pyscribble && .venv/bin/ruff check packages/toga-console && .venv/bin/ruff format --check packages/toga-console`
Expected: `All checks passed!` and no file listed. Format if needed and re-run the tests.

- [ ] **Step 5: Commit**

```bash
cd /Users/kattni/Development/pyscribble && git add packages/toga-console/src/toga_console/__init__.py packages/toga-console/src/toga_console/console.py packages/toga-console/src/toga_console/dummy_console.py packages/toga-console/tests/test_console.py && git commit -m "Add the Console widget with its flush protocol and the dummy backend"
```

---

### Task 4: Sources and attachments

**Files:**
- Create: `packages/toga-console/src/toga_console/sources.py`, `packages/toga-console/tests/test_sources.py`
- Modify: `packages/toga-console/src/toga_console/console.py`, `packages/toga-console/src/toga_console/__init__.py`

**Interfaces:**
- Consumes: `Console.write` from Task 3.
- Produces: `toga_console.Attachment` with `stream: str`, `done: bool`, `error: BaseException | None`, `cancel() -> None`, `async wait() -> None`; `toga_console.sources.start_pump(source, sink: Callable[[bytes | str], None], stream: str) -> Attachment`; `toga_console.sources.READ_CHUNK = 4096`; `Console.attach(source, *, stream: str = "stdout") -> Attachment`.

- [ ] **Step 1: Write the failing source tests**

`packages/toga-console/tests/test_sources.py`:

```python
import asyncio
import os
import sys

import pytest
from toga_dummy.utils import EventLog

from toga_console import Attachment, Console, Style


async def until(predicate, timeout=2.0):  # noqa: ASYNC109
    """Wait for ``predicate()`` to become true; fail loudly if it does not."""
    for _ in range(int(timeout / 0.01)):
        if predicate():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("condition never became true")


async def test_stream_reader_source(app):
    console = Console()
    reader = asyncio.StreamReader()
    attachment = console.attach(reader, stream="stderr")
    assert isinstance(attachment, Attachment)
    assert attachment.stream == "stderr"
    assert not attachment.done

    reader.feed_data(b"one\ntw")
    await until(lambda: console.value == "one\ntw")
    reader.feed_data(b"o\n")
    reader.feed_eof()
    await attachment.wait()
    console.flush()
    assert console.value == "one\ntwo\n"
    assert attachment.done and attachment.error is None


async def test_async_iterable_source(app):
    async def chunks():
        yield b"a"
        yield "b"
        yield b"c\n"

    console = Console()
    attachment = console.attach(chunks())
    await attachment.wait()
    console.flush()
    assert console.value == "abc\n"


async def test_file_descriptor_source(app):
    read_end, write_end = os.pipe()
    console = Console()
    attachment = console.attach(read_end)
    os.write(write_end, b"piped\n")
    await until(lambda: console.value == "piped\n")
    os.close(write_end)
    await attachment.wait()
    os.close(read_end)
    assert attachment.done and attachment.error is None


async def test_file_object_source(app):
    read_end, write_end = os.pipe()
    console = Console()
    with os.fdopen(read_end, "rb", buffering=0) as reader:
        attachment = console.attach(reader)
        os.write(write_end, b"x")
        os.close(write_end)
        await attachment.wait()
    console.flush()
    assert console.value == "x"


async def test_a_real_subprocess_on_both_streams(app):
    script = (
        "import sys, time\n"
        "print('out'); sys.stdout.flush(); time.sleep(0.1)\n"
        "print('err', file=sys.stderr); sys.stderr.flush(); time.sleep(0.1)\n"
        "sys.stdout.write('tail')\n"
    )
    console = Console()
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-c",
        script,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    out = console.attach(process.stdout)
    err = console.attach(process.stderr, stream="stderr")
    await asyncio.gather(out.wait(), err.wait(), process.wait())
    console.flush()
    assert console.value == "out\nerr\ntail"  # the partial last line shows
    assert console._impl.shadow == console.value
    runs = [
        run
        for call in EventLog.performed_actions(console, "replace tail")
        for run in call["runs"]
    ]
    assert ("err\n", Style(color="red")) in runs


async def test_cancel_stops_the_pump(app):
    console = Console()
    reader = asyncio.StreamReader()
    attachment = console.attach(reader)
    attachment.cancel()
    await attachment.wait()
    reader.feed_data(b"late")
    await asyncio.sleep(0.05)
    console.flush()
    assert console.value == ""
    assert attachment.done and attachment.error is None
    attachment.cancel()  # idempotent


async def test_cancel_removes_a_file_descriptor_reader(app):
    read_end, write_end = os.pipe()
    console = Console()
    attachment = console.attach(read_end)
    attachment.cancel()
    await attachment.wait()
    os.write(write_end, b"late")
    await asyncio.sleep(0.05)
    console.flush()
    assert console.value == ""
    os.close(write_end)
    os.close(read_end)


async def test_source_errors_are_kept_on_the_attachment(app):
    async def broken():
        yield b"before"
        raise OSError("gone")

    console = Console()
    attachment = console.attach(broken())
    with pytest.raises(OSError, match="gone"):
        await attachment.wait()
    console.flush()
    assert console.value == "before"
    assert isinstance(attachment.error, OSError)
    assert attachment.done


async def test_clear_during_streaming_keeps_later_output(app):
    console = Console()
    reader = asyncio.StreamReader()
    attachment = console.attach(reader)
    reader.feed_data(b"old\n")
    await until(lambda: console.value == "old\n")
    console.flush()
    console.clear()
    reader.feed_data(b"new\n")
    reader.feed_eof()
    await attachment.wait()
    console.flush()
    assert console.value == "new\n"
    assert console._impl.shadow == "new\n"


async def test_regular_file_source_ends_at_the_current_end(app, tmp_path):
    # A selector cannot see the end of a regular file, so one is read in a task.
    log = tmp_path / "log.txt"
    log.write_bytes(b"line 1\nline 2\n")
    console = Console()
    with log.open("rb", buffering=0) as reader:
        attachment = console.attach(reader)
        await asyncio.wait_for(attachment.wait(), 2)
    console.flush()
    assert console.value == "line 1\nline 2\n"
    assert attachment.done and attachment.error is None

    # An empty file ends at once and adds nothing.
    shown = console.value
    empty = tmp_path / "empty.txt"
    empty.write_bytes(b"")
    with empty.open("rb", buffering=0) as reader:
        attachment = console.attach(reader)
        await asyncio.wait_for(attachment.wait(), 2)
    console.flush()
    assert console.value == shown
    assert attachment.done and attachment.error is None


async def test_a_failing_sink_ends_a_descriptor_attachment(app):
    console = Console(errors="strict")
    read_end, write_end = os.pipe()
    attachment = console.attach(read_end)
    os.write(write_end, b"\xff")
    with pytest.raises(UnicodeDecodeError):
        await asyncio.wait_for(attachment.wait(), 2)
    assert asyncio.get_running_loop().remove_reader(read_end) is False
    os.close(write_end)
    os.close(read_end)


async def test_attach_rejects_other_sources(app):
    # Async so a loop is running: the type check is what fails, not the loop check.
    with pytest.raises(TypeError, match="StreamReader"):
        Console().attach("not a source")


def test_attach_needs_a_running_loop(app):
    async def chunks():
        yield b"x"

    with pytest.raises(RuntimeError):
        Console().attach(chunks())
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `cd /Users/kattni/Development/pyscribble/packages/toga-console && ../../.venv/bin/pytest -q -p no:cacheprovider tests/test_sources.py`
Expected: FAIL at collection with `ImportError: cannot import name 'Attachment' from 'toga_console'`.

- [ ] **Step 3: Implement the sources and `Console.attach`**

`packages/toga-console/src/toga_console/sources.py`:

```python
"""The pumps behind ``Console.attach``: one task, reader hook, or thread per source."""

from __future__ import annotations

import asyncio
import contextlib
import os
import select
import stat
import sys
import threading
from collections.abc import Callable

READ_CHUNK = 4096
"""Bytes read from a source per call."""

Sink = Callable[[bytes | str], None]


class Attachment:
    """A running source. ``cancel`` stops it; ``wait`` returns when it is over."""

    def __init__(self, stream: str):
        self.stream = stream
        self.error: BaseException | None = None
        self._done = asyncio.Event()
        self._task: asyncio.Task | None = None
        self._cleanup: Callable[[], None] | None = None

    @property
    def done(self) -> bool:
        return self._done.is_set()

    def cancel(self) -> None:
        """Stop the source. Safe to call more than once, or after it ended."""
        if self._task is not None and not self._task.done():
            self._task.cancel()
        self._finish()

    async def wait(self) -> None:
        """Return at EOF or after ``cancel``; raise the error the source raised."""
        await self._done.wait()
        if self.error is not None:
            raise self.error

    def _finish(self, error: BaseException | None = None) -> None:
        if self._done.is_set():
            return
        if self._cleanup is not None:
            self._cleanup()
            self._cleanup = None
        self.error = error
        self._done.set()


def start_pump(source, sink: Sink, stream: str) -> Attachment:
    """Start reading ``source`` into ``sink`` on the running loop.

    ``source`` is an :class:`asyncio.StreamReader`, an async iterable of bytes or
    text, an object with ``fileno()``, or a file descriptor. A regular file is read
    to its current end; it is not followed. Anything else raises ``TypeError``.
    Needs a running event loop.
    """
    loop = asyncio.get_running_loop()
    attachment = Attachment(stream)
    if isinstance(source, asyncio.StreamReader):
        pump = _pump_reader
    elif hasattr(source, "__aiter__"):
        pump = _pump_async_iterable
    elif isinstance(source, int) or hasattr(source, "fileno"):
        fd = source if isinstance(source, int) else source.fileno()
        if stat.S_ISREG(os.fstat(fd).st_mode):
            # A selector cannot see the end of a regular file: kqueue stops reporting
            # it readable there, and epoll refuses it. Read it to its end in a task.
            attachment._task = loop.create_task(_run(_pump_file, fd, sink, attachment))
        elif hasattr(sys, "getandroidapilevel"):
            _pump_fd_thread(loop, fd, sink, attachment)
        else:
            _pump_fd(loop, fd, sink, attachment)
        return attachment
    else:
        raise TypeError(
            f"cannot attach {type(source).__name__}: expected a StreamReader, "
            "an async iterable, a file-like object, or a file descriptor"
        )
    attachment._task = loop.create_task(_run(pump, source, sink, attachment))
    return attachment


async def _run(pump, source, sink: Sink, attachment: Attachment) -> None:
    # The pump is called here, inside the task: a task cancelled before its first
    # step never runs this body, and a coroutine built earlier would go unawaited.
    try:
        await pump(source, sink)
    except asyncio.CancelledError:
        attachment._finish()
        raise
    except Exception as exc:
        attachment._finish(exc)
    else:
        attachment._finish()


async def _pump_reader(reader: asyncio.StreamReader, sink: Sink) -> None:
    while True:
        chunk = await reader.read(READ_CHUNK)
        if not chunk:
            return
        sink(chunk)


async def _pump_async_iterable(source, sink: Sink) -> None:
    async for chunk in source:
        sink(chunk)


async def _pump_file(fd: int, sink: Sink) -> None:
    while True:
        chunk = os.read(fd, READ_CHUNK)
        if not chunk:
            return
        sink(chunk)
        await asyncio.sleep(0)  # let the loop run between the chunks of a large file


def _pump_fd(loop, fd: int, sink: Sink, attachment: Attachment) -> None:
    os.set_blocking(fd, False)

    def on_readable() -> None:
        try:
            chunk = os.read(fd, READ_CHUNK)
        except BlockingIOError:
            return
        except OSError as exc:
            attachment._finish(exc)
            return
        if not chunk:
            attachment._finish()
            return
        try:
            sink(chunk)
        except Exception as exc:
            attachment._finish(exc)

    attachment._cleanup = lambda: loop.remove_reader(fd)
    loop.add_reader(fd, on_readable)


def _pump_fd_thread(loop, fd: int, sink: Sink, attachment: Attachment) -> None:
    """Read a descriptor on a daemon thread, for Android.

    Toga's Android selector passes on only read and write readiness, and Android
    reports a pipe whose writer has closed as a hang-up alone, so a reader added with
    ``add_reader`` never sees the EOF. This thread waits in ``poll()`` instead, which
    always reports a hang-up, and the read that follows returns the EOF. It also
    polls a private wake pipe. The attachment's cleanup writes a byte to the wake
    pipe and closes its write end, so ``cancel`` ends the thread without another
    read, and whatever arrives later stays in the descriptor for its owner. The
    thread closes the wake pipe's read end as it exits. The descriptor's blocking
    mode is left as it is; a read that would block is retried.
    """
    wake_r, wake_w = os.pipe()

    def deliver(chunk: bytes) -> None:
        if attachment.done:
            return
        try:
            sink(chunk)
        except Exception as exc:
            attachment._finish(exc)

    def wake() -> None:
        # Attachment._finish calls this once, on the loop. The thread may already
        # have closed its end, so the write can fail.
        with contextlib.suppress(OSError):
            os.write(wake_w, b"\0")
        with contextlib.suppress(OSError):
            os.close(wake_w)

    def read() -> None:
        poller = select.poll()
        poller.register(fd, select.POLLIN | select.POLLHUP | select.POLLERR)
        poller.register(wake_r, select.POLLIN)
        try:
            while True:
                if any(ready == wake_r for ready, _events in poller.poll()):
                    break
                try:
                    chunk = os.read(fd, READ_CHUNK)
                except BlockingIOError:
                    continue
                except OSError as exc:
                    loop.call_soon_threadsafe(attachment._finish, exc)
                    break
                if not chunk:
                    loop.call_soon_threadsafe(attachment._finish)
                    break
                loop.call_soon_threadsafe(deliver, chunk)
        finally:
            os.close(wake_r)

    attachment._cleanup = wake
    threading.Thread(target=read, daemon=True).start()
```

In `packages/toga-console/src/toga_console/console.py`, add the import after the `.model` import:

```python
from .sources import Attachment, start_pump
```

and add this method after `write`:

```python
    def attach(self, source, *, stream: str = "stdout") -> Attachment:
        """Read a source into the console until it ends.

        ``source`` is an :class:`asyncio.StreamReader` (a subprocess pipe, for
        example), an async iterable of bytes or text, a file-like object with
        ``fileno()``, or a file descriptor. A regular file is read to its current
        end, not followed. Returns the :class:`Attachment`, which can cancel the
        source or be awaited for its end.
        """
        return start_pump(source, lambda data: self.write(data, stream=stream), stream)
```

`packages/toga-console/src/toga_console/__init__.py` becomes:

```python
from importlib.metadata import version

from .console import Console
from .model import Style
from .sources import Attachment

__version__ = version("toga-console")

__all__ = ["Attachment", "Console", "Style", "__version__"]
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `cd /Users/kattni/Development/pyscribble/packages/toga-console && ../../.venv/bin/pytest -q -p no:cacheprovider`
Expected: `72 passed`. If `test_a_real_subprocess_on_both_streams` is the only failure and its value has the three pieces in another order, the child's sleeps were too short for the machine: raise both `time.sleep` values in the script to `0.3` and run again.

Run: `cd /Users/kattni/Development/pyscribble && .venv/bin/ruff check packages/toga-console && .venv/bin/ruff format --check packages/toga-console`
Expected: `All checks passed!` and no file listed. Format if needed and re-run the tests.

- [ ] **Step 5: Commit**

```bash
cd /Users/kattni/Development/pyscribble && git add packages/toga-console/src/toga_console/__init__.py packages/toga-console/src/toga_console/console.py packages/toga-console/src/toga_console/sources.py packages/toga-console/tests/test_sources.py && git commit -m "Add Console.attach: stream readers, async iterables, pipes, and subprocess output"
```

---

### Task 5: The Cocoa backend and the demo app on macOS

**Files:**
- Create: `packages/toga-console/src/toga_console/cocoa_console.py`, `packages/toga-console/examples/console_demo/pyproject.toml`, `packages/toga-console/examples/console_demo/LICENSE`, `packages/toga-console/examples/console_demo/src/console_demo/__init__.py`, `packages/toga-console/examples/console_demo/src/console_demo/__main__.py`, `packages/toga-console/examples/console_demo/src/console_demo/app.py`

**Interfaces:**
- Consumes: the backend contract from Task 3 (`replace_tail(runs)`, `trim_lines(count)`, `clear()`, inherited `scroll_to_bottom()`), `Style` from Task 1, `Console.attach` from Task 4.
- Produces: `toga_console.cocoa_console.Console`, registered by the entry point written in Task 1; the demo app whose startup self-test prints `SELFTEST OK` or `SELFTEST FAIL` and, when `CONSOLE_DEMO_EXIT` is set, exits.

The native backends cannot run under pytest. The test for each is the demo app's self-test: it feeds the burst through `write()` and again through a pipe, then compares the native view's text, the model's text, and the expected text, and prints the verdict. Tasks 6 and 7 run the same self-test on the simulator and the emulator.

- [ ] **Step 1: Write the demo app**

`packages/toga-console/examples/console_demo/pyproject.toml`:

```toml
[build-system]
requires = ["briefcase"]

[project]
name = "console_demo"
version = "0.0.1"

[tool.briefcase]
project_name = "Console Demo"
bundle = "org.beeware.examples"
version = "0.0.1"
url = "https://beeware.org"
license = "BSD-3-Clause"
license-files = ["LICENSE"]
author = "Kattni"
author_email = "hello@kattni.com"
description = "A demo of the toga-console widget."
# macOS and iOS install the widget from this repository; Android installs it from a
# built wheel (run `uv build` in packages/toga-console first), because Gradle rejects
# a path requirement whose directory contains the Android build tree.
requires = []

[tool.briefcase.app.console_demo]
formal_name = "Console Demo"
sources = ["src/console_demo"]

[tool.briefcase.app.console_demo.macOS]
requires = [
    "../..",
    "toga-cocoa ~= 0.5.7",
    "std-nslog >= 1.0.0",
]

[tool.briefcase.app.console_demo.iOS]
requires = [
    "../..",
    "toga-iOS ~= 0.5.7",
    "std-nslog >= 1.0.0",
]

[tool.briefcase.app.console_demo.android]
requires = [
    "../../dist/toga_console-0.1.0.dev0-py3-none-any.whl",
    "toga-android ~= 0.5.7",
]
base_theme = "Theme.MaterialComponents.Light.DarkActionBar"
build_gradle_dependencies = [
    "com.google.android.material:material:1.12.0",
]
```

```bash
cd /Users/kattni/Development/pyscribble && mkdir -p packages/toga-console/examples/console_demo/src/console_demo && cp LICENSE packages/toga-console/examples/console_demo/LICENSE && : > packages/toga-console/examples/console_demo/src/console_demo/__init__.py
```

`packages/toga-console/examples/console_demo/src/console_demo/__main__.py`:

```python
from console_demo.app import main

if __name__ == "__main__":
    main().main_loop()
```

`packages/toga-console/examples/console_demo/src/console_demo/app.py`:

```python
"""Console Demo: feeds the toga-console widget from a burst, a pipe, and a subprocess.

The self-test runs at startup and from its button: it writes the burst directly,
then streams the same bytes through an OS pipe until the pipe's attachment sees
the end, and compares the native view's text with the model's text and with the
expected text. It then trims the console to seven lines and compares the native
view's text with the model's text and with the last seven expected lines. The
verdict is printed as ``SELFTEST OK`` or ``SELFTEST FAIL`` so a log reader can
check a backend without eyes on the screen.
"""

import asyncio
import os
import sys
import threading
import time

import toga
from toga.constants import COLUMN, ROW
from toga.platform import current_platform

from toga_console import Console
from toga_console.model import DEFAULT_MAX_LINES

BURST = [
    b"Hello from the burst\r\n",
    b"Progress: 0%\r",
    b"Progress: 50%\r",
    b"Progress: 100%\r\n",
    b"Backspace demo: abcX\x08Y\r\n",
    b"\x1b]0;Title bar status\x1b\\",
    b"\x1b[31mRed via CSI, stripped\x1b[0m\r\n",
    "Split emoji: 🐍".encode()[:-2],
    "🐍".encode()[-2:] + b" done\r\n",
    # A combining accent that opens a line can hide the newline before it.
    b"\xcc\x81 accent",
    b" line\r\n",
]
EXPECTED = (
    "Hello from the burst\n"
    "Progress: 100%\n"
    "Backspace demo: abcY\n"
    "Red via CSI, stripped\n"
    "Split emoji: 🐍 done\n"
    "\u0301 accent line\n"
)
# The self-test's trim keeps the last seven of its twelve lines.
TRIMMED = "\u0301 accent line\n" + EXPECTED
CHILD_SCRIPT = (
    "import sys, time\n"
    "for i in range(3):\n"
    "    print('stdout line', i); sys.stdout.flush(); time.sleep(0.2)\n"
    "print('stderr line', file=sys.stderr)\n"
)


class ConsoleDemo(toga.App):
    def startup(self):
        self.console = Console(flex=1, placeholder="Press a button.")
        self.result = toga.Label("", flex=1)
        self.follow = toga.Switch("Follow", value=True, on_change=self.set_follow)
        buttons = [
            toga.Button("Burst", on_press=self.burst),
            toga.Button("Pipe", on_press=self.pipe),
            toga.Button("Self-test", on_press=self.run_self_test),
            toga.Button("Clear", on_press=self.clear),
        ]
        if current_platform == "macOS":  # the phones cannot spawn a Python child
            buttons.insert(2, toga.Button("Subprocess", on_press=self.subprocess))

        # Two rows so the controls fit a phone's width.
        toolbar = toga.Box(
            children=[
                toga.Box(children=buttons, direction=ROW, gap=5),
                toga.Box(
                    children=[self.follow, self.result],
                    direction=ROW,
                    align_items="center",
                    gap=5,
                ),
            ],
            direction=COLUMN,
            margin=5,
            gap=5,
        )
        self.main_window = toga.MainWindow()
        self.main_window.content = toga.Box(
            children=[toolbar, self.console], direction=COLUMN
        )
        self.main_window.show()

    async def on_running(self):
        await self.self_test()
        if os.environ.get("CONSOLE_DEMO_EXIT"):
            self.request_exit()

    def burst(self, widget=None, **kwargs):
        for chunk in BURST:
            self.console.write(chunk)

    def pipe(self, widget=None, **kwargs):
        read_end, write_end = os.pipe()

        def feed():
            for chunk in BURST:
                os.write(write_end, chunk)
                # Outlast the 50 ms flush interval, so each chunk is shown on its own.
                time.sleep(0.1)
            os.close(write_end)

        attachment = self.console.attach(read_end, stream="stderr")
        threading.Thread(target=feed, daemon=True).start()
        asyncio.get_running_loop().create_task(self._close_after(attachment, read_end))
        return attachment

    async def _close_after(self, attachment, fd):
        try:
            await attachment.wait()
        finally:
            os.close(fd)

    async def subprocess(self, widget=None, **kwargs):
        process = await asyncio.create_subprocess_exec(
            sys.executable,
            "-c",
            CHILD_SCRIPT,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        self.console.attach(process.stdout)
        self.console.attach(process.stderr, stream="stderr")
        await process.wait()

    def clear(self, widget=None, **kwargs):
        self.console.clear()

    def set_follow(self, widget, **kwargs):
        self.console.follow = self.follow.value

    async def run_self_test(self, widget=None, **kwargs):
        await self.self_test()

    async def self_test(self):
        self.console.clear()
        self.burst()
        await asyncio.sleep(0.2)
        attachment = self.pipe()
        for _ in range(100):
            await asyncio.sleep(0.05)
            if self.console.value.count("accent line") >= 2 and attachment.done:
                break
        await asyncio.sleep(0.2)
        native, model = self.console._impl.get_value(), self.console.value
        # The pipe's end must reach its attachment, on Android too.
        pipe_done = attachment.done
        ok = native == model == EXPECTED * 2 and pipe_done
        # Twelve lines down to seven: the trim runs through the newline that precedes
        # the combining-character line.
        self.console.max_lines = 7
        await asyncio.sleep(0.2)
        trimmed_native = self.console._impl.get_value()
        trimmed_model = self.console.value
        self.console.max_lines = DEFAULT_MAX_LINES
        ok = ok and trimmed_native == trimmed_model == TRIMMED
        verdict = "OK" if ok else "FAIL"
        self.result.text = f"Self-test {verdict}"
        print(
            f"SELFTEST {verdict} native={native!r} model={model!r} "
            f"trimmed_native={trimmed_native!r} trimmed_model={trimmed_model!r} "
            f"pipe_done={pipe_done}",
            flush=True,
        )


def main():
    return ConsoleDemo("Console Demo", "org.beeware.examples.console_demo")
```

- [ ] **Step 2: Run the demo on macOS to verify the self-test fails without the backend**

```bash
cd /Users/kattni/Development/pyscribble && mkdir -p .superpowers/sdd/2026-10-07-toga-console-package && cd packages/toga-console/examples/console_demo && CONSOLE_DEMO_EXIT=1 timeout 300 ../../../../.venv/bin/briefcase dev 2>&1 | tee ../../../../.superpowers/sdd/2026-10-07-toga-console-package/demo-macos.log | grep -E "SELFTEST|Error|Traceback|Starting in dev mode" | head
```

Expected: the first run installs the requirements into the demo's dev venv, then the app fails to start with a traceback ending in `AttributeError: module ... has no attribute 'Console'` or an entry point load error naming `toga_console.cocoa_console`, because the backend module does not exist yet. No `SELFTEST` line. If the window stays open with no output for a minute, the start failed before printing; read the full log file.

- [ ] **Step 3: Implement the Cocoa backend**

`packages/toga-console/src/toga_console/cocoa_console.py`:

```python
from rubicon.objc import NSRange
from toga_cocoa.colors import native_color
from toga_cocoa.libs import (
    NSAttributedString,
    NSColor,
    NSFontAttributeName,
    NSFontManager,
    NSForegroundColorAttributeName,
    NSMutableDictionary,
)
from toga_cocoa.widgets.multilinetextinput import MultilineTextInput

# NSStringCompareOptions
NSLiteralSearch = 2  # matches a newline even when a combining character follows it
NSBackwardsSearch = 4
# NSFontTraitMask
NSItalicFontMask = 1 << 0
NSBoldFontMask = 1 << 1
# NSNotFound is NSIntegerMax.
NSNotFound = 0x7FFFFFFFFFFFFFFF


class Console(MultilineTextInput):
    def create(self):
        super().create()
        text = self.native_text
        text.editable = False
        text.selectable = True
        text.allowsUndo = False
        # Console output is not prose.
        text.setContinuousSpellCheckingEnabled(False)
        text.setGrammarCheckingEnabled(False)
        text.setAutomaticSpellingCorrectionEnabled(False)
        text.setAutomaticTextReplacementEnabled(False)
        text.setAutomaticTextCompletionEnabled(False)

        # NSTextView.font and .textColor read back the *first character's* attributes
        # once the storage is styled, so the base style is tracked here instead.
        self.base_font = text.font
        self.base_color = NSColor.textColor
        self.attributes = {}

    # Inherited methods that must keep the base style in sync

    def set_readonly(self, value):
        self.native_text.editable = False  # a console is never editable

    def set_enabled(self, value):
        self.native_text.selectable = value  # editing stays off

    def set_font(self, font):
        super().set_font(font)
        self.base_font = font._impl.native
        self.attributes = {}
        storage = self.native_text.textStorage
        storage.addAttribute(
            NSFontAttributeName,
            value=self.base_font,
            range=NSRange(0, storage.length()),
        )

    def set_color(self, value):
        super().set_color(value)
        self.base_color = native_color(value) or NSColor.textColor
        self.attributes = {}

    # Console backend contract

    def replace_tail(self, runs):
        # Build every piece first: an exception between beginEditing and endEditing
        # would leave the storage mid-edit.
        pieces = [
            NSAttributedString.alloc().initWithString(
                text, attributes=self._attributes(style)
            )
            for text, style in runs
        ]
        storage = self.native_text.textStorage
        length = storage.length()
        found = storage.string.rangeOfString(
            "\n", options=NSBackwardsSearch | NSLiteralSearch
        )
        start = 0 if found.location == NSNotFound else found.location + 1
        storage.beginEditing()
        if length > start:
            storage.deleteCharactersInRange(NSRange(start, length - start))
        for piece in pieces:
            storage.appendAttributedString(piece)
        storage.endEditing()

    def trim_lines(self, count):
        storage = self.native_text.textStorage
        string = storage.string
        length = storage.length()
        end = 0
        for _ in range(count):
            found = string.rangeOfString(
                "\n", options=NSLiteralSearch, range=NSRange(end, length - end)
            )
            if found.location == NSNotFound:
                end = length
                break
            end = found.location + 1
        if end:
            storage.deleteCharactersInRange(NSRange(0, end))

    def clear(self):
        storage = self.native_text.textStorage
        storage.deleteCharactersInRange(NSRange(0, storage.length()))

    # Styles

    def _attributes(self, style):
        try:
            return self.attributes[style]
        except KeyError:
            pass
        attributes = NSMutableDictionary.alloc().init()
        font = self.base_font
        traits = (NSBoldFontMask if style.bold else 0) | (
            NSItalicFontMask if style.italic else 0
        )
        if traits:
            font = NSFontManager.sharedFontManager.convertFont(font, toHaveTrait=traits)
        attributes[NSFontAttributeName] = font
        attributes[NSForegroundColorAttributeName] = (
            self.base_color if style.color is None else native_color(style.color)
        )
        self.attributes[style] = attributes
        return attributes
```

- [ ] **Step 4: Run the demo on macOS to verify the self-test passes**

```bash
cd /Users/kattni/Development/pyscribble/packages/toga-console/examples/console_demo && CONSOLE_DEMO_EXIT=1 timeout 300 ../../../../.venv/bin/briefcase dev -r 2>&1 | tee ../../../../.superpowers/sdd/2026-10-07-toga-console-package/demo-macos.log | grep -E "SELFTEST|Error|Traceback" | head
```

Expected: one line starting `SELFTEST OK native=` whose `native` and `model` values are equal and the app exits on its own. `-r` reinstalls the widget from `../..` into the demo's dev venv; use it after every change to the package. A `SELFTEST FAIL` line shows both texts: a difference in the tail means `replace_tail` found the wrong newline; a difference at the top means `trim_lines` or `clear`.

Then the package suite and lint, both unchanged by this task but run anyway:

Run: `cd /Users/kattni/Development/pyscribble/packages/toga-console && ../../.venv/bin/pytest -q -p no:cacheprovider`
Expected: `73 passed`.

Run: `cd /Users/kattni/Development/pyscribble && .venv/bin/ruff check packages/toga-console && .venv/bin/ruff format --check packages/toga-console`
Expected: `All checks passed!` and no file listed.

Check by hand when a person is at the Mac (not a gate for this task; record the result in the ledger when it happens): run `briefcase dev` without `CONSOLE_DEMO_EXIT`, press Burst and read the six lines in order; press Pipe and see them again in red; press Subprocess and watch three stdout lines arrive one by one and a red stderr line; press Clear; select some text and copy it; turn Follow off, press Burst twenty times, and confirm the view stays where it was.

- [ ] **Step 5: Commit**

```bash
cd /Users/kattni/Development/pyscribble && git add packages/toga-console/src/toga_console/cocoa_console.py packages/toga-console/examples/console_demo/pyproject.toml packages/toga-console/examples/console_demo/LICENSE packages/toga-console/examples/console_demo/src/console_demo/__init__.py packages/toga-console/examples/console_demo/src/console_demo/__main__.py packages/toga-console/examples/console_demo/src/console_demo/app.py && git commit -m "Add the Cocoa console backend and a demo app with a self-test"
```

---

### Task 6: The iOS backend on the simulator

**Files:**
- Create: `packages/toga-console/src/toga_console/iOS_console.py`

**Interfaces:**
- Consumes: the backend contract from Task 3, the demo app from Task 5.
- Produces: `toga_console.iOS_console.Console`.

- [ ] **Step 1: Pick a simulator and run the demo to verify it fails without the backend**

```bash
xcrun simctl list devices available | grep -E "^\s+iPhone" | head -3
```

Expected: at least one iPhone line, for example `iPhone 17 Pro (UDID) (Shutdown)`. Use that name in the `-d` option below, in quotes.

```bash
cd /Users/kattni/Development/pyscribble/packages/toga-console/examples/console_demo && LOG=../../../../.superpowers/sdd/2026-10-07-toga-console-package/demo-ios.log && (../../../../.venv/bin/briefcase run iOS -d "iPhone 17 Pro" > "$LOG" 2>&1 & echo $! > "$LOG.pid") && for i in $(seq 1 600); do grep -q -E "SELFTEST|Traceback|Error" "$LOG" && break; sleep 2; done; grep -E "SELFTEST|Traceback|Error" "$LOG" | head -5; kill "$(cat "$LOG.pid")" 2>/dev/null
```

Expected: the first run creates the Xcode project, builds it, boots the simulator, and the app fails at startup with a traceback naming `toga_console.iOS_console` (the module does not exist). No `SELFTEST` line. The loop waits up to twenty minutes for the first build.

- [ ] **Step 2: Add a trim round to the demo's self-test**

The self-test so far reaches `replace_tail` only; it never trims. In `packages/toga-console/examples/console_demo/src/console_demo/app.py`, after the first comparison in `self_test`, set `self.console.max_lines = 7` (the console then holds twelve committed lines and trims five, through the newline that precedes the combining-character line), `await asyncio.sleep(0.2)`, and compare `self.console._impl.get_value()` with `self.console.value` again; the verdict is `OK` only when both comparisons hold, and the printed line includes both pairs when they differ. Restore `max_lines` to its default afterwards so the buttons behave as before. Verify on macOS first:

```bash
cd /Users/kattni/Development/pyscribble/packages/toga-console/examples/console_demo && CONSOLE_DEMO_EXIT=1 timeout 300 ../../../../.venv/bin/briefcase dev -r 2>&1 | tee ../../../../.superpowers/sdd/2026-10-07-toga-console-package/demo-macos.log | grep -E "SELFTEST|Traceback|Error" | head
```

Expected: `SELFTEST OK`.

- [ ] **Step 3: Implement the iOS backend**

`packages/toga-console/src/toga_console/iOS_console.py`:

```python
from rubicon.objc import NSMutableDictionary, NSRange, send_message
from rubicon.objc.types import NSInteger
from toga_iOS.colors import native_color
from toga_iOS.libs import (
    NSAttributedString,
    NSFontAttributeName,
    NSForegroundColorAttributeName,
    UIColor,
    UIFont,
    UIFontDescriptorTraitBold,
    UIFontDescriptorTraitItalic,
)
from toga_iOS.widgets.multilinetextinput import MultilineTextInput

UIColor.declare_class_property("labelColor")

# UITextAutocapitalizationType / UITextAutocorrectionType / UITextSpellCheckingType /
# UITextSmartQuotesType / UITextSmartDashesType / UITextSmartInsertDeleteType
UITextAutocapitalizationTypeNone = 0
UITextAutocorrectionTypeNo = 1
UITextSpellCheckingTypeNo = 1
UITextSmartQuotesTypeNo = 1
UITextSmartDashesTypeNo = 1
UITextSmartInsertDeleteTypeNo = 1
# NSStringCompareOptions. Literal search matches a newline even when a combining
# character follows it; the default comparison treats the pair as one character.
NSLiteralSearch = 2
NSBackwardsSearch = 4
# NSNotFound is NSIntegerMax.
NSNotFound = 0x7FFFFFFFFFFFFFFF


class Console(MultilineTextInput):
    def create(self):
        super().create()
        self.native.editable = False
        self.native.selectable = True
        # UITextView forwards its UITextInputTraits setters to an internal object, so
        # rubicon cannot see them as properties and attribute assignment is silently
        # dropped. Send the messages directly.
        for selector, value in (
            ("setAutocapitalizationType:", UITextAutocapitalizationTypeNone),
            ("setAutocorrectionType:", UITextAutocorrectionTypeNo),
            ("setSpellCheckingType:", UITextSpellCheckingTypeNo),
            ("setSmartQuotesType:", UITextSmartQuotesTypeNo),
            ("setSmartDashesType:", UITextSmartDashesTypeNo),
            ("setSmartInsertDeleteType:", UITextSmartInsertDeleteTypeNo),
        ):
            send_message(
                self.native, selector, value, restype=None, argtypes=[NSInteger]
            )

        # UITextView.font and .textColor read back the *first character's* attributes
        # once the storage is styled, so the base style is tracked here instead.
        self.base_font = self.native.font
        self.base_color = UIColor.labelColor
        self.attributes = {}

    # Inherited methods that must keep the base style and the placeholder in sync

    def set_readonly(self, value):
        self.native.editable = False  # a console is never editable

    def set_enabled(self, value):
        # Editing stays off; a disabled console only loses selection.
        self.native.selectable = value

    def get_enabled(self):
        return self.native.isSelectable()

    def set_font(self, font):
        super().set_font(font)
        self.base_font = font._impl.native
        self.attributes = {}
        storage = self.native.textStorage
        if self.base_font is not None:
            storage.addAttribute(
                NSFontAttributeName,
                value=self.base_font,
                range=NSRange(0, storage.length()),
            )

    def set_color(self, value):
        super().set_color(value)
        self.base_color = native_color(value) or UIColor.labelColor
        self.attributes = {}

    def scroll_to_bottom(self):
        length = self.native.textStorage.length()
        if length:
            self.native.scrollRangeToVisible(NSRange(length - 1, 1))

    # Console backend contract

    def replace_tail(self, runs):
        # Build every piece first, so nothing can raise between beginEditing and
        # endEditing and leave the storage mid-edit.
        pieces = [
            NSAttributedString.alloc().initWithString(
                text, attributes=self._attributes(style)
            )
            for text, style in runs
        ]
        storage = self.native.textStorage
        length = storage.length()
        found = storage.string.rangeOfString(
            "\n", options=NSBackwardsSearch | NSLiteralSearch
        )
        start = 0 if found.location == NSNotFound else found.location + 1
        storage.beginEditing()
        if length > start:
            storage.deleteCharactersInRange(NSRange(start, length - start))
        for piece in pieces:
            storage.appendAttributedString(piece)
        storage.endEditing()
        self._update_placeholder()

    def trim_lines(self, count):
        storage = self.native.textStorage
        string = storage.string
        length = storage.length()
        end = 0
        for _ in range(count):
            found = string.rangeOfString(
                "\n", options=NSLiteralSearch, range=NSRange(end, length - end)
            )
            if found.location == NSNotFound:
                end = length
                break
            end = found.location + 1
        if end:
            storage.deleteCharactersInRange(NSRange(0, end))
        self._update_placeholder()

    def clear(self):
        storage = self.native.textStorage
        storage.deleteCharactersInRange(NSRange(0, storage.length()))
        self._update_placeholder()

    # Styles and placeholder

    def _update_placeholder(self):
        # The base class hides its placeholder label from set_value, which the console
        # never calls, so the storage edits above keep it in sync instead.
        self.placeholder_label.setHidden(self.native.textStorage.length() > 0)

    def _attributes(self, style):
        try:
            return self.attributes[style]
        except KeyError:
            pass
        attributes = NSMutableDictionary.alloc().init()
        font = self.base_font
        traits = (UIFontDescriptorTraitBold if style.bold else 0) | (
            UIFontDescriptorTraitItalic if style.italic else 0
        )
        if traits and font is not None:
            # If there is no font with the requested traits, this returns None.
            styled = UIFont.fontWithDescriptor(
                font.fontDescriptor.fontDescriptorWithSymbolicTraits(traits),
                size=font.pointSize,
            )
            if styled is not None:
                font = styled
        if font is not None:
            attributes[NSFontAttributeName] = font
        attributes[NSForegroundColorAttributeName] = (
            self.base_color if style.color is None else native_color(style.color)
        )
        self.attributes[style] = attributes
        return attributes
```

- [ ] **Step 4: Run the demo on the simulator to verify the self-test passes**

```bash
cd /Users/kattni/Development/pyscribble/packages/toga-console/examples/console_demo && LOG=../../../../.superpowers/sdd/2026-10-07-toga-console-package/demo-ios.log && (../../../../.venv/bin/briefcase run iOS -r -d "iPhone 17 Pro" > "$LOG" 2>&1 & echo $! > "$LOG.pid") && for i in $(seq 1 600); do grep -q -E "SELFTEST|Traceback" "$LOG" && break; sleep 2; done; grep -E "SELFTEST|Traceback" "$LOG" | head -5; kill "$(cat "$LOG.pid")" 2>/dev/null
```

Expected: one line starting `SELFTEST OK native=`. `-r` reinstalls the widget from `../..`; use it after every change to the package.

Run: `cd /Users/kattni/Development/pyscribble && .venv/bin/ruff check packages/toga-console && .venv/bin/ruff format --check packages/toga-console`
Expected: `All checks passed!` and no file listed.

Check by hand when a person is at the Mac (not a gate): on the simulator, tap Burst and Pipe and read the lines; long-press the text and confirm a selection with Copy appears and no keyboard; the placeholder shows after Clear and disappears on the next Burst.

- [ ] **Step 5: Commit**

```bash
cd /Users/kattni/Development/pyscribble && git add packages/toga-console/src/toga_console/iOS_console.py packages/toga-console/examples/console_demo/src/console_demo/app.py && git commit -m "Add the iOS console backend and a trim round in the demo's self-test"
```

---

### Task 7: The Android backend on the emulator

**Files:**
- Create: `packages/toga-console/src/toga_console/android_console.py`

**Interfaces:**
- Consumes: the backend contract from Task 3, the demo app from Task 5.
- Produces: `toga_console.android_console.Console`.

- [ ] **Step 1: Build the wheel and run the demo to verify it fails without the backend**

```bash
cd /Users/kattni/Development/pyscribble/packages/toga-console && rm -rf dist && uv build 2>&1 | tail -2 && ls dist
```

Expected: `dist/toga_console-0.1.0.dev0-py3-none-any.whl` listed (plus the sdist). The demo's Android requirement names exactly this file.

```bash
cd /Users/kattni/Development/pyscribble/packages/toga-console/examples/console_demo && LOG=../../../../.superpowers/sdd/2026-10-07-toga-console-package/demo-android.log && (../../../../.venv/bin/briefcase run android -d @beePhone > "$LOG" 2>&1 & echo $! > "$LOG.pid") && for i in $(seq 1 900); do grep -q -E "SELFTEST|Traceback|PyException|BUILD FAILED" "$LOG" && break; sleep 2; done; grep -E "SELFTEST|Traceback|PyException|BUILD FAILED" "$LOG" | head -5; kill "$(cat "$LOG.pid")" 2>/dev/null
```

Expected: Briefcase uses its managed SDK and JDK under `~/Library/Caches/org.beeware.briefcase/tools`, the Gradle build runs (several minutes the first time), the `beePhone` emulator boots, and the app fails at startup with a traceback naming `toga_console.android_console`. No `SELFTEST` line. If the log ends with a prompt about which device to use, the `-d @beePhone` name does not match: run `~/Library/Caches/org.beeware.briefcase/tools/android_sdk/emulator/emulator -list-avds` and use a listed name.

- [ ] **Step 2: Pin the trimmed text in the demo's self-test**

The trim round compares native with model only, so a model that stopped trimming would still pass. In `self_test`, require as well that the trimmed model text equals `"\u0301 accent line\n" + EXPECTED` (the last seven lines), and print the trimmed model text when that fails. Verify on macOS first:

```bash
cd /Users/kattni/Development/pyscribble/packages/toga-console/examples/console_demo && CONSOLE_DEMO_EXIT=1 timeout 300 ../../../../.venv/bin/briefcase dev -r 2>&1 | tee ../../../../.superpowers/sdd/2026-10-07-toga-console-package/demo-macos.log | grep -E "SELFTEST|Traceback|Error" | head
```

Expected: `SELFTEST OK`.

- [ ] **Step 3: Implement the Android backend**

`packages/toga-console/src/toga_console/android_console.py`:

```python
import weakref

from android.graphics import Typeface
from android.text import Selection, SpannableString, Spanned, TextUtils
from android.text.style import ForegroundColorSpan, StyleSpan
from java import dynamic_proxy
from java.lang import Runnable
from toga_android.colors import native_color
from toga_android.widgets.base import suppress_reference_error
from toga_android.widgets.multilinetextinput import MultilineTextInput


class TogaBottomScroller(dynamic_proxy(Runnable)):
    def __init__(self, impl):
        super().__init__()
        self.impl = weakref.proxy(impl)

    def run(self):
        with suppress_reference_error():
            self.impl._scroll_to_bottom_now()


class Console(MultilineTextInput):
    def create(self):
        super().create()
        native = self.native
        # Read-only but selectable: with no key listener nothing can be typed and no
        # keyboard appears, while selectable text keeps copying and touch scrolling.
        # Clearing the key listener also sets the input type to TYPE_NULL, so no
        # suggestions or autocorrection apply. Never call setInputType() after
        # this: it installs a key listener again, and a type without the multi-line
        # flag turns the view into a single line.
        native.setKeyListener(None)
        native.setTextIsSelectable(True)
        native.setCursorVisible(False)
        self.bottom_scroller = TogaBottomScroller(self)

    def set_readonly(self, readonly):
        # Always read-only. The base would make the view unfocusable, which also
        # ends text selection.
        pass

    def _on_change(self):
        # The text watcher fires for the edits below; the interface reports its own
        # on_change once per flush.
        pass

    def scroll_to_bottom(self):
        # Scroll the view, never the selection: the base moves the cursor to the
        # end, and the view would then follow it (see _drop_caret). Posted, so it
        # runs after the next layout pass.
        self.native.post(self.bottom_scroller)

    def _scroll_to_bottom_now(self):
        bottom = self._bottom()
        if bottom is not None:
            self.native.scrollTo(0, bottom)

    def _bottom(self):
        # The scroll offset that shows the end of the text; None before the first
        # layout pass.
        native = self.native
        layout = native.getLayout()
        if layout is None:
            return None
        text_bottom = (
            layout.getLineTop(layout.getLineCount())
            + native.getPaddingTop()
            + native.getPaddingBottom()
        )
        return max(0, text_bottom - native.getHeight())

    # Console backend contract

    def replace_tail(self, runs):
        editable = self.native.getText()
        self._drop_caret(editable)
        start = TextUtils.lastIndexOf(editable, "\n") + 1
        editable.delete(start, editable.length())
        for text, style in runs:
            editable.append(self._spannable(text, style))

    def trim_lines(self, count):
        editable = self.native.getText()
        self._drop_caret(editable)
        end = 0
        for _ in range(count):
            index = TextUtils.indexOf(editable, "\n", end)
            if index < 0:
                end = editable.length()
                break
            end = index + 1
        if end:
            editable.delete(0, end)
            # TextView keeps its scroll offset when the text shrinks, which could
            # leave the view past the end of what remains.
            bottom = self._bottom()
            if bottom is not None and self.native.getScrollY() > bottom:
                self.native.scrollTo(0, bottom)

    def clear(self):
        self.native.getText().clear()
        self.native.scrollTo(0, 0)  # TextView would keep the old offset

    # Selection and styles

    def _drop_caret(self, editable):
        # TextView scrolls the selection into view after every edit, and output
        # appended at a caret carries it along, so a caret would pull the view to
        # itself on every flush, follow or not. A selected range is the user's.
        start = Selection.getSelectionStart(editable)
        if start >= 0 and start == Selection.getSelectionEnd(editable):
            Selection.removeSelection(editable)

    def _spannable(self, text, style):
        spannable = SpannableString(text)
        end = spannable.length()
        if style.color is not None:
            spannable.setSpan(
                ForegroundColorSpan(native_color(style.color)),
                0,
                end,
                Spanned.SPAN_EXCLUSIVE_EXCLUSIVE,
            )
        if style.bold or style.italic:
            typeface_style = (Typeface.BOLD if style.bold else Typeface.NORMAL) | (
                Typeface.ITALIC if style.italic else Typeface.NORMAL
            )
            spannable.setSpan(
                StyleSpan(typeface_style), 0, end, Spanned.SPAN_EXCLUSIVE_EXCLUSIVE
            )
        return spannable
```

- [ ] **Step 4: Rebuild the wheel and run the demo on the emulator to verify the self-test passes**

```bash
cd /Users/kattni/Development/pyscribble/packages/toga-console && rm -rf dist && uv build 2>&1 | tail -1 && cd examples/console_demo && LOG=../../../../.superpowers/sdd/2026-10-07-toga-console-package/demo-android.log && (../../../../.venv/bin/briefcase run android -r -d @beePhone > "$LOG" 2>&1 & echo $! > "$LOG.pid") && for i in $(seq 1 900); do grep -q -E "SELFTEST|Traceback|PyException|BUILD FAILED" "$LOG" && break; sleep 2; done; grep -E "SELFTEST|Traceback|PyException|BUILD FAILED" "$LOG" | head -5; kill "$(cat "$LOG.pid")" 2>/dev/null
```

Expected: one line starting `SELFTEST OK native=`. A startup crash on Android logs as `PyException`, which the loop's grep catches. The wheel must be rebuilt before every Android run that follows a package change, and `-r` makes Briefcase reinstall it. Stop the emulator afterwards, and kill any `adb logcat` process Briefcase left behind:

```bash
~/Library/Caches/org.beeware.briefcase/tools/android_sdk/platform-tools/adb emu kill; pkill -f "adb.*logcat" || true
```

Run: `cd /Users/kattni/Development/pyscribble && .venv/bin/ruff check packages/toga-console && .venv/bin/ruff format --check packages/toga-console`
Expected: `All checks passed!` and no file listed.

Also confirm, with a throwaway script or a log line, that `console.enabled = False` then `True` leaves the view uneditable: the key listener stays `None`, so this holds without an override.

Check by hand when a person is at the Mac (not a gate): on the emulator, tap Burst and Pipe and read the lines; long-press the text and confirm selection handles and Copy appear with no keyboard; scroll by touch after twenty Bursts with Follow off.

- [ ] **Step 5: Commit**

```bash
cd /Users/kattni/Development/pyscribble && git add packages/toga-console/src/toga_console/android_console.py packages/toga-console/examples/console_demo/src/console_demo/app.py && git commit -m "Add the Android console backend and pin the trimmed text in the demo's self-test"
```

---

### Task 8: README and the final check

**Files:**
- Modify: `packages/toga-console/README.md`

**Interfaces:**
- Consumes: everything above.
- Produces: the package's documentation.

- [ ] **Step 1: Write the README**

`packages/toga-console/README.md`:

````markdown
# toga-console

A [Toga](https://toga.readthedocs.io) widget that behaves like a console. Feed it bytes or text from anywhere: a subprocess's stdout and stderr, an OS pipe, an asyncio stream, a serial link. It decodes incrementally, honours carriage returns and backspaces, strips terminal escape sequences, keeps a bounded scrollback, and follows the newest output. Native backends for macOS, iOS, and Android, plus the dummy backend for tests.

## Install

Not on PyPI yet. From a checkout of this repository:

```
pip install packages/toga-console
```

## Use

```python
import asyncio
import sys

import toga

from toga_console import Console


class Example(toga.App):
    def startup(self):
        self.console = Console(flex=1)
        self.main_window = toga.MainWindow()
        self.main_window.content = self.console
        self.main_window.show()

    async def on_running(self):
        process = await asyncio.create_subprocess_exec(
            sys.executable,
            "-c",
            "import sys; print('hello'); print('oops', file=sys.stderr)",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        self.console.attach(process.stdout)
        self.console.attach(process.stderr, stream="stderr")  # red by default
        await process.wait()
```

Anything running on the event loop can also call `console.write(data, stream="stdout")` directly, with bytes or text.

## API

| Member | Meaning |
|---|---|
| `Console(id=None, style=None, *, max_lines=2000, encoding="utf-8", errors="replace", follow=True, styles=None, placeholder=None, on_change=None, **style_properties)` | Always read-only and selectable; monospace unless a font family is given. |
| `write(data, *, stream="stdout")` | Append bytes or text on a named stream. Each stream has its own decoder and escape parser; all streams share one cursor and scrollback. |
| `attach(source, *, stream="stdout")` | Read a source until it ends: an `asyncio.StreamReader`, an async iterable of bytes or text, a file-like object with `fileno()`, or a file descriptor. Returns an `Attachment`. A regular file is read to its current end; on Android, descriptors are read on a helper thread so end-of-file arrives. |
| `clear()` | Empty the scrollback and the display at once. |
| `flush()` | Apply pending output to the display now instead of after the 50 ms interval. |
| `value` | The scrollback text. Assigning clears, then writes the text on `stdout`. |
| `max_lines` | Committed lines kept; assigning trims at once. |
| `follow` | Scroll to the newest output after each update. |
| `styles` | A dict from stream name to `Style`; by default `stderr` is red. A change applies to text written afterwards. |
| `on_change` | Fires once per display update that changed what is shown. Use it to show a "new output" hint while the console is hidden. |
| `Attachment` | `cancel()` stops the source; `await wait()` returns at its end or after cancel and raises the error the source raised; `done`, `error`, `stream`. |
| `Style(color=None, bold=False, italic=False)` | `color` is any Toga colour value; `None` is the widget's own text colour. |

## Behaviour

| Input | Effect |
|---|---|
| `\n` | commits the line |
| `\r` | moves to the start of the line; later text overwrites, so progress lines update in place |
| `\b` | moves back one column |
| `\t` | kept |
| CSI, OSC, and other escape sequences | consumed; rendering SGR colours is a planned extension |
| other control characters | dropped |

A line reaching 4096 characters is split, a sequence of 256 characters without its terminator is abandoned, and the oldest lines drop past `max_lines`. Long lines wrap at the view's width. Each stream's decoder and escape parser keep their state across writes and attachments, so a sequence left open by one source affects the next text on that stream.

## Threads

`write` and every other method run on the event loop thread. From another thread, use `loop.call_soon_threadsafe(console.write, data)`. Sources given to `attach` are pumped by the loop itself.

## Demo

`examples/console_demo` is a Briefcase app with a self-test that compares the native view's text with the model's. From that directory: `briefcase dev` on macOS, `briefcase run iOS` on the simulator, and for Android build the wheel first (`uv build` in the package directory) because Gradle rejects a path requirement whose directory contains the Android build tree, then `briefcase run android`.

## Tests

```
pytest
```

runs on the dummy backend with warnings as errors. The native backends are checked by the demo's self-test on each platform.

When developing inside the PyScribBLE repository, install the package editable into its venv from the repository root: `uv pip install -e packages/toga-console`.

## A note on the interface name

The widget looks its backends up under the Toga interface group `toga_console`. Toga currently warns about `toga_` interface names it does not know; the widget suppresses that one warning when it asks for its factory, and the block goes away once Toga has a way to register external widgets.

## Licence

BSD-3-Clause.
````

- [ ] **Step 2: Run everything**

Run: `cd /Users/kattni/Development/pyscribble/packages/toga-console && ../../.venv/bin/pytest -q -p no:cacheprovider`
Expected: `73 passed`.

Run: `cd /Users/kattni/Development/pyscribble && .venv/bin/pytest -q -p no:cacheprovider 2>&1 | tail -1`
Expected: `202 passed, 9 skipped`.

Run: `cd /Users/kattni/Development/pyscribble && .venv/bin/ruff check . && .venv/bin/ruff format --check .`
Expected: `All checks passed!` and no file listed as needing formatting.

- [ ] **Step 3: Commit**

```bash
cd /Users/kattni/Development/pyscribble && git add packages/toga-console/README.md && git commit -m "Document toga-console"
```

---

## Done when

All eight tasks are committed; the package suite passes with warnings as errors; the root suite is unchanged at 202 passed, 9 skipped; the demo's self-test printed `SELFTEST OK` on macOS, on the iOS simulator, and on the Android emulator; and the three hand-check lists are recorded in the ledger as deferred to the owner, who could not be at the Mac during this plan.

## Notes for the second plan (PyScribBLE integration)

- The app's own Android build must install the console from a wheel, not from `./packages/toga-console`, once `examples/console_demo/build` exists inside that directory.
- `console.on_change` is the hook for the editor's "Console •" dot; `Console.attach` takes the session's `asyncio.StreamReader` as is.
- Changes to the widget after this plan need `briefcase dev -r` in the app so its dev venv reinstalls the package.

## Final fix wave (after the whole-branch review)

The whole-branch review found no Critical issues and three Important ones, all at edges the spec was silent on; one fix dispatch landed them with tests (commits c4c9e9d and adac27f), and a scoped re-review confirmed each:

1. A stream resets its decoder and escape parser when its last live attachment ends (EOF, cancel, or error), through an `on_end` hook `start_pump` passes to `Attachment._finish`; `Console.attach` counts live attachments per stream. An `ESC` inside an unfinished CSI or intermediate sequence starts a new sequence. `clear()` still keeps stream state.
2. Lone surrogate code points become U+FFFD in `Scrollback.put`, since no native text view can hold one.
3. The Android reader thread is tested on every platform: a `fake_android` fixture (faking `sys.getandroidapilevel`) parametrizes the descriptor tests over both pumps, and a cancel test proves the next chunk stays in the pipe for the owner and the thread exits.
4. `errors` is validated at construction with `codecs.lookup_error`.
5. A pending flush task that is already done no longer blocks later flushes.
6. README: sources are delivered to `write` on the loop (Android reads on a helper thread); descriptors on macOS and iOS are switched to non-blocking and never closed by the widget; a stream resets when its last attachment ends.

The package suite is 88 tests after the wave. The spec's section 5 escape range was corrected to 0x30–0x7E and the attachment-end reset, surrogate mapping, and `errors` validation were added to the spec.
