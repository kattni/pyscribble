# toga-console and the PyScribBLE console pane

Design, 2026-10-07. Approved in conversation; this document is the written form for review.

## 1. Goal

Show what the board prints: output, errors, tracebacks, and the reload banner, next to the code they point at, so a beginner can fix the mistake the traceback names. The widget that does the showing is generic. `toga-console` behaves like a console for any pipe-like source, including a subprocess's stdout and stderr, knows nothing about Bluetooth or CircuitPython, is built in this repository as its own package, and will be extracted and handed to BeeWare afterwards.

### In scope

- The `toga-console` package: a `Console` widget with native backends for macOS (Cocoa), iOS, and Android, plus the dummy backend; the console model; source adapters; a demo app; its own test suite.
- PyScribBLE: the session subscribes to the board's serial output and hands it to the app as a stream reader; the editor screen gains a summoned console pane.

### Out of scope, for later versions

Input of any kind (the REPL, interrupt and reload buttons, the RX characteristic); rendering SGR colour sequences; horizontal scrolling; a draggable divider; a full-screen console; console access from the files screen; keeping the scrollback across launches; GTK, Winforms, and Web backends, which are handover work.

## 2. Package, naming, and registration

The package lives at `packages/toga-console/` with the layout of toga-code-editor:

```
packages/toga-console/
  pyproject.toml            name "toga-console"; depends only on toga-core >= 0.5.7
  LICENSE                   BSD-3-Clause
  README.md
  src/toga_console/
    __init__.py             exports Console, Style, Attachment
    console.py              the widget (interface)
    model.py                streams, escape parsing, scrollback; pure Python
    sources.py              the pumps behind attach()
    cocoa_console.py        backends, one per platform, named like the editor's
    iOS_console.py
    android_console.py
    dummy_console.py
  tests/                    pytest on the dummy backend, warnings are errors
  examples/console_demo/    a Briefcase app that exercises each native backend
```

Backends register through entry points in the group `toga_console.backend.<toga backend>`, one each for `toga_cocoa`, `toga_iOS`, `toga_android`, and `toga_dummy`, each mapping `Console` to the backend class. The widget's `factory` property calls `get_factory("toga_console")`. There is no `togax_` prefix: the package will be official. Toga warns about any `toga_` interface it does not know, so, exactly as toga-code-editor does since its commit c1cb8aa, the `factory` property wraps the lookup in `warnings.catch_warnings()` and ignores only the "Unrecognized official Toga interface" RuntimeWarning, with a comment pointing at the planned Toga registration mechanism. When Toga gains that mechanism, the block is deleted and nothing else changes. The package's `pyproject.toml` names the BeeWare Team (`team@beeware.org`) as maintainer, which the coming Toga release uses to recognise official external widgets; the suppression stays until that release ships.

PyScribBLE consumes the package from that directory in three places:

- Briefcase: `requires = ["./packages/toga-console"]` in the app's `[tool.briefcase.app.pyscribble]` table. Briefcase turns a local path absolute at build time, so `briefcase dev` and the packaged app both install it.
- uv: the development venv installs the package editable with `uv pip install -e packages/toga-console`, an explicit command in CI and in the package README's development note, because a dependency group cannot carry a relative path under `uv pip install --group`.
- CI: installs both and runs the package's tests as a second pytest command from `packages/toga-console`.

Extraction is a directory move plus a git pin in those three places, the way the editor is consumed today. The first task of the implementation bumps the editor pin to c1cb8aa, the commit that renamed its group.

## 3. Facts the design depends on

Verified unless marked otherwise.

**Toga's factory mechanism.** `toga.platform.get_factory(group)` returns a namespace whose attributes come from the entry points `<group>.backend.<current backend>`; the current backend is `TOGA_BACKEND` when set, else the platform's. A group name starting with `toga_` that Toga does not list raises `RuntimeWarning("Unrecognized official Toga interface ...")` at construction of the factory; the result is cached, so the warning fires once. `Pack.display` accepts `pack` and `none`; `none` removes the widget from layout.

**Platform text views.** toga_cocoa's `MultilineTextInput` is an `NSScrollView` whose document view is a `TogaTextView` (an `NSTextView`); text is read and set through `.string`, and the view preserves `\r\n`, `\n`, and `\r` byte-exact. toga_iOS's is a `TogaMultilineTextView` (a `UITextView`). toga_android's wraps an `EditText`. toga_dummy's records actions and values. toga-code-editor's backends subclass each of these and already carry the per-platform code that derives bold and italic fonts from a base font.

**Event loops.** macOS and iOS run rubicon's `RubiconEventLoop`, which implements `add_reader` and `remove_reader`. Android's loop is selector based. The demo app run on each platform is the check that file-descriptor sources work there.

**No subprocesses on the phones.** iOS forbids `exec`; Chaquopy ships no interpreter executable, so `sys.executable` is `None` on Android. The demo's subprocess button exists on desktop only; async and file-descriptor sources cover the phones.

**CircuitPython's serial over BLE** (firmware main, `supervisor/shared/bluetooth/serial.c` and `bluetooth.c`). The CircuitPython service `ADAF0001-4369-7263-7569-74507974686E` has three characteristics on the same base: RX `ADAF0002`, write, encrypted without MITM, the board's input, unused here; TX `ADAF0003`, notify, encrypted without MITM, up to 512 bytes a packet, fed by a packet buffer that gathers characters per packet; version `ADAF0100`, readable without encryption, the CircuitPython version string. Output is sent only while a client is subscribed. The console emits `\r\n` line endings. The status bar is written as OSC title sequences, `ESC ] 0 ; text ESC \`. The app's CoreBluetooth connection discovers every service and characteristic of the peripheral, so subscribing to TX needs no transport change. *To confirm on the board before implementation, with a probe that subscribes, writes a scratch file to trigger auto-reload, and records what arrives:* the exact bytes of the reload banner and status bar, and that the subscription survives the auto-reload.

## 4. Public API

```python
from toga_console import Attachment, Console, Style

class Console(toga.MultilineTextInput):
    def __init__(
        self,
        id: str | None = None,
        style=None,
        *,
        max_lines: int = 2000,
        encoding: str = "utf-8",
        errors: str = "replace",
        follow: bool = True,
        styles: Mapping[str, Style] | None = None,
        placeholder: str | None = None,
        on_change=None,
        **kwargs,                      # style properties; monospace unless font_family is given
    ): ...

    def write(self, data: bytes | str, *, stream: str = "stdout") -> None: ...
    def attach(self, source, *, stream: str = "stdout") -> Attachment: ...
    def clear(self) -> None: ...
    def flush(self) -> None: ...

    value: str          # the scrollback text; assigning clears, then writes the text on stream "stdout"
    max_lines: int      # assigning trims at once
    follow: bool        # keep the newest output in view after each flush
    styles: dict[str, Style]   # mutable; a change applies to text written afterwards

@dataclass(frozen=True)
class Style:
    color: Color | str | None = None   # any Toga colour value, parsed on construction; None is the widget's text colour
    bold: bool = False
    italic: bool = False

class Attachment:
    stream: str
    done: bool
    error: BaseException | None
    def cancel(self) -> None: ...        # idempotent; ends the pump
    async def wait(self) -> None: ...    # returns at EOF or cancel; raises the source's error
```

- The widget is always read-only and always selectable, so text can be copied. The base class's `readonly` is not a parameter. If input is ever added it arrives as a new handler, not by unlocking editing.
- **Streams** are named channels created on first use. Each has its own decoder and escape-parser state, because a multibyte character or a control sequence may split across chunks and belongs to one stream. All streams share one cursor and one scrollback, like a terminal. The default `styles` maps `stderr` to `Style(color="red")`; any other name starts with the plain style.
- **Sources** accepted by `attach`: an `asyncio.StreamReader`; any async iterable of `bytes` or `str`; an object with `fileno()`, such as a pipe end or a file. Anything else raises `TypeError`. An attachment ends at EOF; `cancel` ends it early; an error raised by the source is stored on the attachment and raised by `wait`, and nothing is written to the console about it. When an attachment ends and no other live attachment shares its stream, the console resets that stream's decoder and escape parser, so a source that died mid-sequence cannot swallow the next source's text. Attachments are not cancelled by `clear`; the app cancels what it no longer wants.
- `write` with a `str` skips decoding but passes through the same console semantics. Any other type raises `TypeError`. `max_lines` below 1 raises `ValueError`; an unknown `encoding` or `errors` raises `LookupError` at construction.
- `on_change` fires once per flush that changed the display, after the backend calls. That is how an app shows a hint for output that arrived while the console was hidden.
- `write` and every other method run on the event loop thread. Other threads use `loop.call_soon_threadsafe`.

## 5. Console semantics

Bytes are decoded incrementally per stream with the widget's `encoding` and `errors`. Decoded text then passes through the stream's escape parser and into the scrollback, character by character:

| Input | Effect |
|---|---|
| `\n` | commits the current line and starts a new, empty one at column 0 |
| `\r` | moves the cursor to column 0; later text overwrites |
| `\b` | moves the cursor back one column, not below 0 |
| `\t` | kept as a character; the view renders it |
| `ESC [` params, final byte 0x40–0x7E | a CSI sequence; consumed |
| `ESC ]` text, ended by BEL or `ESC \` | an OSC sequence; consumed |
| `ESC` then intermediates 0x20–0x2F and a final 0x30–0x7E, or `ESC` then one byte 0x30–0x7E other than `[` and `]` | other escape sequences; consumed |
| other C0 control characters and DEL | dropped |
| anything else | written at the cursor, overwriting the cell there or appending; cursor moves right one |

`\r\n` therefore needs no special case. Parser state persists across chunks; a sequence that reaches 256 characters without its terminator is abandoned and dropped, so a corrupt stream cannot hold the parser. An `ESC` inside an unfinished CSI, OSC, or intermediate sequence starts a new sequence. A lone surrogate code point becomes U+FFFD, because the native text views cannot hold one. When the current line reaches 4096 cells it is committed as if a newline had arrived, so no line grows without bound. Past `max_lines` committed lines, the oldest drop. Every cell remembers the style of the stream that wrote it; committed lines store runs of equal style. `value` is the committed lines joined with `\n`, followed by the current line, so it ends with `\n` exactly when the last character written was a newline.

Visual wrapping stays the platform default: long lines wrap at the view's width so nothing is hidden off-screen on a phone.

## 6. Architecture

### The model

`model.py` holds `Stream` (name, style, incremental decoder, escape parser) and `Scrollback` (committed lines as runs, the current line as cells, the cursor column, and the counters a flush needs). It has no Toga imports.

### The flush protocol

A write updates the model and schedules a flush: a task that sleeps `FLUSH_INTERVAL` and then applies the changes, unless one is pending. A task rather than a bare `call_later`, because Toga's Android loop only wakes reliably for tasks (the editor's debounce learned this). When no loop is running, the write applies at once. `flush()` cancels the pending task and flushes now. A flush uses three counters: `D`, the committed lines the display showed after the last flush; `C`, the lines committed since, including the old current line if it was committed; `T`, the lines dropped from the top since. The display's tail, the text after its last newline, is always the current line as of the last flush. The flush then issues, in order:

1. If `T <= D`: `trim_lines(T)` when `T > 0`, then `replace_tail(runs)` where the runs are the `C` newly committed lines, each ending in `\n`, followed by the current line. Afterwards the display shows `D - T + C` committed lines.
2. If `T > D`: the trim would reach lines the display never showed, so `clear()` then `replace_tail(runs)` with every retained committed line and the current line.
3. `scroll_to_bottom()` when `follow` is on.
4. `on_change()`.

`clear()` on the widget resets the model and calls the backend's `clear()` at once, not coalesced. A flush with nothing changed issues nothing. The current line's runs are rewritten every flush, which costs one short line.

### The backend contract

Backends search for newlines literally (NSString's default comparison treats a newline followed by a combining character as one character and misses it), build every run's attributed text before they begin a storage edit, and never let `enabled` unlock editing (a disabled console only loses selection). Each backend subclasses its platform's `MultilineTextInput` implementation and adds four things: `create()` configures a read-only, selectable, monospace view with autocorrection and smart punctuation off; `replace_tail(runs)` replaces everything after the native text's last newline with the styled runs; `trim_lines(n)` deletes from the start through the nth newline; `clear()` empties the view. `scroll_to_bottom`, `set_font`, `set_color`, and `set_background_color` are inherited; the base font and colour are what `Style` derives from, with the same font-trait code the editor uses. The interface overrides `value` entirely, so the base `set_value` is never called. All UTF-16 arithmetic stays native: Cocoa and iOS search and edit the `NSTextStorage` with attributed strings; Android edits the `EditText`'s `Editable` with colour and style spans; the dummy records each call as an action and also applies it to a shadow string, which is what the tests compare with the model.

### Sources

`attach` starts one task per source, owned by the `Attachment`. A stream reader is read in chunks of `READ_CHUNK` until it returns empty. An async iterable is iterated. A file-descriptor source is set non-blocking and read through `loop.add_reader`; an empty read is EOF, and the reader is removed at EOF or cancel. Each chunk goes to `write` on the attachment's stream. The task captures an exception into `attachment.error` rather than letting it escape.

## 7. PyScribBLE integration

### Session

`src/pyscribble/protocol/serial.py` holds the four UUIDs of the CircuitPython service. In `BoardSession._attach`, right after the file transfer client starts, the session subscribes to TX with a callback that feeds an `asyncio.StreamReader`, stores it as `console_reader`, and emits `console_attached` with the reader. When the link drops, or `disconnect()` closes it, the session feeds EOF so the attachment ends, and `console_reader` becomes `None`. Nothing else in the session changes. Subscribing before the listing means output is captured from the first moment the link is usable.

`FakeConnection.subscribe` accepts the TX characteristic as well as the transfer one. `FakeBoard` gains `console(data: bytes)`, which delivers bytes to the subscriber in notification-sized chunks, and `reload_banner`, which when set is delivered after every successful write, modelling the auto-reload that a save triggers. The default banner is the real board's text once the probe has recorded it.

### The editor pane

The app owns one `Console` instance, created at startup, placed in the editor screen. It uses stream `board` for the board's bytes and stream `app` for the app's own markers, styled in a dimmer colour.

The editor screen's layout becomes: top bar; the code editor with flex 3; the console pane with flex 2. The pane is a Box holding a slim header row, with a label reading `Console` and a `Clear` button, above the Console widget. The pane starts with `display = none`. The top bar gains a toggle button:

| State | Button text |
|---|---|
| hidden, nothing new since last shown | `Console` |
| hidden, output arrived since last shown | `Console •` |
| shown | `Hide console` |

The dot is driven by the widget's `on_change`; showing the pane clears it. Whether the pane is shown is kept for the session, across files and reconnects. The scrollback is kept across files and reconnects, cleared when the session connects to a different board than the one the scrollback came from. The placeholder reads `Nothing from the board yet.`

On `console_attached` the screen attaches the reader on stream `board`. When the session leaves CONNECTED without a request, the app writes `Connection lost.` on stream `app`; when the quiet reconnect reaches CONNECTED again it writes `Reconnected.` Both on their own lines.

On a phone the keyboard covers the pane while the user types and it reappears when the keyboard goes.

## 8. Testing

**The package**, with the dummy backend and `filterwarnings = ["error"]`:

- Model: multibyte characters and escape sequences split across chunks, per stream; carriage return overwrite, backspace, CRLF; CSI and OSC with both terminators; the abandoned-sequence bound; dropped control characters; the 4096 valve; trimming at `max_lines` and on assignment; `value` in both directions; `clear`; lazily created streams and their styles.
- Flush: coalescing into one flush per interval; `flush` forcing it; the exact backend call sequence for both trim cases; `on_change` once per changed flush and not for an empty one; the invariant test, a seeded random mix of writes, carriage returns, newlines, trims, and flushes, after which the dummy's shadow string equals `value`. No new dependencies.
- Sources: a stream reader, an async iterable, an OS pipe, and a real subprocess printing to stdout and stderr, checking both streams arrive with their styles; EOF ends the attachment; cancel stops it; a raising source sets `error` and `wait` raises it.
- Factory: constructing a Console emits no warning.

**The native backends** cannot run under pytest. The demo app in `examples/console_demo` fills its window with a Console and offers buttons: `Burst` writes a scripted sequence with CRLF, a carriage-return progress line, backspaces, an OSC title, a CSI colour sequence, and a multibyte character split across two writes; `Pipe` writes the same through an OS pipe from a thread; `Subprocess`, desktop only, attaches a Python child printing to stdout and stderr; `Clear`; and a `Follow` switch. Each backend is checked by running the demo: macOS with `briefcase dev`, iOS on the simulator, Android on the `beePhone` emulator through Briefcase's managed SDK, and comparing the screen with the expected text.

**The app**, on the fake board: the session subscribes at attach and the reader gets the fake's bytes; EOF on a drop; the toggle's three states and the dot; `Clear`; the pane and scrollback surviving a change of file and a reconnect; the markers; clearing on a different board; the banner after a write.

**Hardware**: a tenth hardware test subscribes, writes the scratch file, and expects the reload banner within a few seconds, which also proves the subscription survives the reload. `docs/manual-checks.md` gains an Editing step: open code.py, add a line that raises, Save, show the console, and read the traceback with the line number.

## 9. Constants

| Name | Value | Why |
|---|---|---|
| `FLUSH_INTERVAL` | 0.05 s | one display update per burst, invisible to a reader |
| `DEFAULT_MAX_LINES` | 2000 | ample scrollback, bounded memory on a phone |
| `MAX_LINE_LENGTH` | 4096 cells | the runaway-line valve |
| `MAX_SEQUENCE_LENGTH` | 256 characters | the escape-sequence bound |
| `READ_CHUNK` | 4096 bytes | pump read size |
| Pane split | code 3 : console 2 | about twelve monospace lines on a phone |

## 10. Risks

| Risk | How it is handled |
|---|---|
| The subscription does not survive the board's auto-reload | The probe answers it before implementation; if it drops, the session resubscribes on the reconnect path it already has |
| The status bar or banner bytes differ from the expectation | The probe records the real bytes; the fake's default banner and the parser tests use them |
| `add_reader` or `display = none` misbehaves on a phone backend | The demo app run on each platform is a task of its own; a failure is fixed in that backend before the app uses it |
| Toga changes the warning or adds the registration mechanism | One block in `factory` to delete, covered by the no-warning test |
| The Android emulator is slow | Verification on it is a single task; nothing else waits on it |

## 11. Later versions

Input over RX with interrupt and reload buttons, then a REPL; SGR colour rendering, which only adds styles to the parser the model already has; a `wrap` property for horizontal scrolling; a full-screen console and access from the files screen; a draggable divider; GTK, Winforms, and Web backends for the handover.
