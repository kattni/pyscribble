# PyScribBLE design: version 1

**Date:** 2026-10-04
**Status:** Approved in conversation. This document is the written record for review.
**Revised:** 2026-10-07, to adopt toga-code-editor for the editor.
**Repository:** https://github.com/kattni/pyscribble

## 1. Purpose

PyScribBLE is a mobile Bluetooth CircuitPython editor. It connects to a CircuitPython board over Bluetooth Low Energy (BLE), shows the Python files on the board, and lets the user edit and save them. It replaces the Bluetooth path of code.circuitpython.org for people who prefer a native app to a browser, and it must be simple enough for a beginner in a classroom.

The app is built with BeeWare: Toga for the interface, Briefcase for packaging, and the toga-code-editor widget for editing. macOS is the development and testing platform; Android and iOS are the targets. Windows and Linux are out of scope for this version.

**Success for version 1:** a beginner opens the app, connects to their board, opens code.py, changes it, saves it, and the board runs the new code.

**Test hardware:** Circuit Playground Bluefruit (nRF52840) on the latest CircuitPython, which speaks version 4 of the BLE file transfer protocol.

## 2. Scope

### In scope

- Find a board, connect to it, and guide the user through pairing.
- List the Python files at the top level of the drive, plus settings.toml.
- Open one file at a time, edit it with syntax highlighting and line numbers, save it to the board, and reload it from the board.
- Save automatically after a long idle period with unsaved changes.
- Remember the last board and reconnect to it on launch.
- Keep unsaved work when the connection drops.

### Out of scope for version 1

- Creating, renaming, deleting, uploading, or downloading files.
- Browsing folders, including /lib, and managing libraries.
- Windows and Linux.

### Stretch goal

A serial console with REPL access over the board's CircuitPython service. Toga has no console widget today, so this also means building one for Toga. The transport layer is generic over GATT characteristics, so the console plugs in without changes beneath the session.

## 3. Facts the design depends on

Verified during design. Sources are linked.

**CircuitPython BLE workflow** ([docs](https://docs.circuitpython.org/en/latest/docs/workflows.html)). The board advertises the file transfer service `0xFEBB`. A new device can bond only when the user presses reset during the fast blue blink after startup, and the board then advertises at reduced power, so the phone must be close. Once bonded, the board advertises with a rotating address that only bonded devices can resolve. `CIRCUITPY_BLE_NAME` in settings.toml sets the advertised name; the default is `CIRCUITPY` followed by four hex characters. Verified on CircuitPython 10.3.1: once bonded, the board advertises its name only, with no service UUIDs; the file transfer service appears in the advertisement only during the bonding window. Scans therefore run unfiltered, and the session treats a device as a board when it advertises the service, or its name starts with `CIRCUITPY`, or it is the remembered board. The board also exposes a CircuitPython service whose TX and RX characteristics behave like the Nordic UART Service and carry the REPL; the stretch goal uses them.

**BLE file transfer protocol, version 4** ([spec](https://github.com/adafruit/Adafruit_CircuitPython_BLE_File_Transfer)). Service `0xFEBB`. Version characteristic `ADAF0100-4669-6C65-5472-616E73666572`, a little-endian u32. Transfer characteristic `ADAF0200-4669-6C65-5472-616E73666572`, write-without-response and notify. All integers are little-endian. Paths are UTF-8, absolute, and unterminated; their lengths travel separately. Status codes: `0x01` OK, `0x02` error, `0x05` read-only filesystem.

| Command | Request | Reply | Continuation |
|---|---|---|---|
| Read file | `0x10` | `0x11` | client sends `0x12` |
| Write file | `0x20` | `0x21` | client sends `0x22` with data |
| Delete | `0x30` | `0x31` | |
| Make directory | `0x40` | `0x41` | |
| List directory | `0x50` | `0x51` per entry | |
| Move | `0x60` | `0x61` | |

The board sends each reply as a sequence of MTU-sized notifications, so the client reassembles a byte stream into packets.

**bleak** ([README](https://github.com/hbldh/bleak)) supports macOS through PyObjC and Android only through python-for-android, and has no iOS backend. It cannot serve a Briefcase mobile app.

**Toga** ([dialogs](https://toga.beeware.org/en/stable/reference/api/application/dialogs/)) has no file dialogs on iOS or Android, and `App.paths` resolves inside the app sandbox. This shaped the scope. `DetailedList` is available on macOS, iOS, and Android. `QuestionDialog` and `ConfirmDialog` offer two buttons.

**toga-code-editor** ([repo](https://github.com/kattni/toga-code-editor)). `CodeEditor` subclasses `toga.MultilineTextInput` and adds Pygments highlighting, a line-number gutter, and the properties `language`, `show_line_numbers`, and `theme`. It ships backends for Cocoa, iOS, Android, and the dummy backend through `togax_code_editor` entry points, and requires `toga-core >= 0.5.7` and `pygments >= 2.19`. `language_for_filename` returns `python` for .py files and `toml` for settings.toml. Programmatic `value` assignment re-highlights at once; typing re-lexes the whole buffer after a 150 ms pause. On Android, programmatic assignment also fires `on_change`. The package is at version 0.1.0.dev0 and is not on PyPI yet.

**Briefcase** ([macOS](https://briefcase.beeware.org/en/stable/reference/platforms/macOS/), [iOS](https://briefcase.beeware.org/en/stable/reference/platforms/iOS/xcode/), [Android](https://briefcase.beeware.org/en/stable/reference/platforms/android/gradle/)). The cross-platform `permission.bluetooth` setting adds `NSBluetoothAlwaysUsageDescription` and the `com.apple.security.device.bluetooth` entitlement on macOS, `NSBluetoothAlwaysUsageDescription` on iOS, and `BLUETOOTH_SCAN` plus `BLUETOOTH_CONNECT` on Android, with the legacy permissions for older SDKs. `info."Key"` adds Info.plist keys. A physical iOS device is deployed from Xcode after `briefcase open iOS`; a free Apple ID suffices, with a profile that expires after seven days.

**Simulators have no Bluetooth.** Neither the iOS Simulator nor the Android emulator can reach a board. Mobile testing uses real devices from the first build.

## 4. Architecture

Four layers; each depends only on the layer below it.

```
ui  →  session  →  protocol  →  ble
```

```
src/pyscribble/
  app.py                Toga App. Builds the window, picks the transport for the
                        platform, creates the session, wires the screens.
  constants.py          Every tunable number, named: timeouts, chunk size, idle
                        interval, window size.
  preferences.py        Reads and writes last_board.json under App.paths.config.
  session.py            BoardSession: connection state, file list, open document,
                        idle auto-save timer, events.
  document.py           Document: path, board_text, text, dirty, mtime.
  ui/
    connect.py          Connect screen.
    files.py            Files screen.
    editor.py           Editor screen, built on CodeEditor.
  protocol/
    filetransfer.py     Sans-I/O codec: packet dataclasses with pack() and
                        unpack(), and the stream parser.
    client.py           FileTransferClient: listdir, read_file, write_file,
                        delete_file.
  ble/
    transport.py        Transport and Connection protocols, Device dataclass,
                        errors.
    corebluetooth.py    Rubicon-ObjC implementation for macOS and iOS.
    fake.py             In-memory board for tests.
```

Nothing above `ble/` imports Rubicon or inspects the platform. `app.py` selects the transport once: `CoreBluetoothTransport` on macOS and iOS, `AndroidTransport` on Android once it exists, and a clear error elsewhere. Tests pass `FakeTransport` to the session directly.

**Initial constants.** All live in `constants.py` and are starting points to tune, not promises.

| Constant | Initial value | Used for |
|---|---|---|
| `READ_CHUNK_SIZE` | 490 bytes | Chunk requested per read packet; chunk plus 16-byte header must fit the board's 512-byte packet buffer (a 512-byte chunk lost its tail on hardware) |
| `PACKET_TIMEOUT` | 10 s | One packet exchange on the transfer characteristic |
| `PAIRING_TIMEOUT` | 60 s | `client.start()`, which may wait on the system pairing prompt |
| `CONNECT_TIMEOUT` | 15 s | `transport.connect` |
| `RECONNECT_TIMEOUT` | 10 s | Quiet reconnect on launch and after a drop |
| `SCAN_HINT_SECONDS` | 10 s | Promote the pairing instructions when no board appears |
| `IDLE_AUTOSAVE_SECONDS` | 60 s | Idle auto-save |
| `WINDOW_SIZE` | 400 × 760 | macOS window, phone-shaped |

**Concurrency.** Everything runs on asyncio on Toga's event loop. The CoreBluetooth central manager runs on a private serial dispatch queue, and every delegate callback hops onto the asyncio loop with `call_soon_threadsafe` before touching state. That keeps the transport independent of the main run loop, which Toga drives in the app but pytest does not drive in the hardware tests. The Android transport will receive callbacks on a binder thread and hop to the loop the same way. Nothing above the transport knows the difference.

**One session for the life of the app.** `BoardSession` owns the transport, the client, the file list, and the open document. Screens call session methods and subscribe to session events. They hold no state beyond their widgets.

## 5. Bluetooth transport

### Interface

```python
@dataclass(frozen=True)
class Device:
    id: str            # platform identifier; CBPeripheral.identifier on Apple platforms
    name: str | None
    rssi: int
    services: frozenset[UUID] = frozenset()  # advertised; empty for a bonded board

class Transport(Protocol):
    async def wait_ready(self) -> None: ...
    def start_scan(self, on_found: Callable[[Device], None]) -> None: ...  # unfiltered
    def stop_scan(self) -> None: ...
    async def connect(self, device: Device, timeout: float) -> Connection: ...
    async def reconnect(self, device_id: str, timeout: float) -> Connection: ...

class Connection(Protocol):
    device: Device
    max_write_length: int
    on_disconnect: Callable[[Exception | None], None]
    async def read(self, characteristic: UUID) -> bytes: ...
    async def write(self, characteristic: UUID, data: bytes) -> None: ...
    async def subscribe(self, characteristic: UUID, on_notify: Callable[[bytes], None]) -> None: ...
    async def disconnect(self) -> None: ...
```

`wait_ready` returns when Bluetooth is powered on and the app is authorized; otherwise it raises `BluetoothOff` or `BluetoothUnauthorized`. `connect` discovers the file transfer service, and the CircuitPython service when present, with their characteristics before returning, so callers address characteristics by UUID alone. `write` is write-without-response: it splits `data` at `max_write_length` and waits for the stack's ready signal between chunks. Errors: `BluetoothOff`, `BluetoothUnauthorized`, `ConnectTimeout`, `PairingFailed`, `Disconnected`.

### CoreBluetooth implementation

Two Rubicon classes implement `CBCentralManagerDelegate` and `CBPeripheralDelegate`. Each callback resolves a future or pushes to a queue. Four details decide whether it works:

- **Readiness.** Scanning before the manager reports `poweredOn` fails silently. `wait_ready` waits for the state callback and maps `poweredOff` and `unauthorized` to their errors.
- **Retention.** CoreBluetooth drops a `CBPeripheral` nobody holds. The transport keeps every discovered peripheral, and both delegates, in Python-side dictionaries keyed by identifier.
- **Flow control.** `write` checks `canSendWriteWithoutResponse` and awaits `peripheralIsReadyToSendWriteWithoutResponse:` between chunks. `max_write_length` comes from `maximumWriteValueLengthForType:`.
- **Pairing.** The transfer characteristic requires encryption, so the first subscribe or write triggers the system pairing prompt. An authentication error from CoreBluetooth becomes `PairingFailed`.

`reconnect` calls `retrievePeripheralsWithIdentifiers:` with the stored identifier and connects without scanning. On `didDisconnectPeripheral`, the transport cancels every in-flight future with `Disconnected`, then calls `on_disconnect`.

### Fake board

`FakeTransport` holds a dictionary filesystem and implements the server side of the protocol with the same packet classes the client uses. It can split notifications at any byte boundary, disconnect in the middle of a transfer, reply read-only, refuse pairing, and report Bluetooth off or unauthorized. Every session and screen test runs on it.

## 6. Protocol layer

### Codec

`protocol/filetransfer.py` defines one frozen dataclass per packet, each with `pack() -> bytes` and `unpack(data) -> packet`, built on `struct` with the little-endian layouts from the spec. Version 1 defines the packets for list directory, read file, write file, and delete. Delete exists for test cleanup only; the app never calls it. Each remaining command is one dataclass pair when file management arrives.

`StreamParser` accumulates notification bytes and yields complete packets. It reads the command byte, then the fixed header for that command, then the variable tail whose length the header declares.

### Client

`FileTransferClient(connection)` offers:

- `start()`: reads the version characteristic, raises `UnsupportedVersion` below 4, and subscribes to the transfer characteristic, feeding notifications to the parser.
- `listdir(path) -> list[Entry]`: sends one request and collects `0x51` replies until the entry number equals the total. `Entry` has `name`, `is_dir`, `size`, and `mtime_ns`.
- `read_file(path) -> bytes`: requests the first chunk of `READ_CHUNK_SIZE` bytes and sends continuations until the data is complete. It accepts shorter chunks than requested.
- `write_file(path, data, mtime_ns) -> None`: sends the header, then alternates between awaiting the board's free-space reply and sending that many bytes, until the board reports the full length written.
- `delete_file(path) -> None`: used by the hardware tests.

An `asyncio.Lock` serializes commands. Each packet exchange in `listdir`, `read_file`, `write_file`, and `delete_file` has `PACKET_TIMEOUT` seconds to complete or raises `TransferTimeout`. `start()` is different: its first access to the service may wait on the system pairing prompt, so the session gives it `PAIRING_TIMEOUT` seconds instead. Status codes map to `FileNotFound`, `ReadOnlyFilesystem`, and `ProtocolError`; all inherit from `FileTransferError`. The client handles bytes only. Text decoding belongs to the document.

## 7. Session and document

### States and events

`BoardSession` is in one of `disconnected`, `scanning`, `connecting`, or `connected`. Pairing happens inside `connecting`. The session emits `state_changed`, `boards_changed`, `files_changed`, `document_changed`, `save_started`, `save_finished`, and `error`. Screens subscribe and never poll.

### Remembering the board

After a successful connect, the session writes the device identifier and name to `last_board.json` under `App.paths.config`. On launch, if the file exists, the session calls `reconnect` with `RECONNECT_TIMEOUT` seconds while the connect screen shows "Reconnecting to NAME…" and a button to choose a different board. If reconnect fails, the session starts scanning.

### File list

On connect, the session lists `/` and keeps entries that are files and whose names end in `.py` or equal `settings.toml`. It shows `code.py` first, then the rest alphabetically. Refresh repeats this.

### Document

Opening a file reads its bytes and decodes them as UTF-8. On failure the session raises `NotTextFile` and nothing opens. A `Document` holds `path`, `board_text` (as last read from or written to the board), `text` (current), `mtime_ns` from the listing, and `dirty`, which is `text != board_text`. Line endings stay as the widget gives them.

### Save and reload

`save()` takes a snapshot of `text`, encodes it as UTF-8, and calls `write_file` with the current time. On success, `board_text` becomes the snapshot. If the user typed during the save, the document is still dirty afterward. One save runs at a time: the session ignores a save request while one is in flight, and the Save control is disabled. The board performs its standard auto-reload on each write; the app does nothing more.

`reload()` reads the file again and replaces both `board_text` and `text`.

### Idle auto-save

When the document becomes dirty, the session starts a timer for `IDLE_AUTOSAVE_SECONDS`, initially 60. Every edit restarts it. When it fires with the document dirty, the session connected, and no save in flight, the session saves. Save, reload, close, and disconnect cancel the timer. The session takes a clock function so tests can advance time.

### Disconnects

An unexpected disconnect keeps the document. The session tries `reconnect` to the same device for `RECONNECT_TIMEOUT` seconds, then moves to `disconnected` and the connect screen. Reconnecting to the same device restores `connected` with the document intact and Save enabled. An explicit disconnect by the user, or connecting to a different board, requires the document to be clean or discarded first.

## 8. Screens

One window. The app swaps one of three screens into the window's content. Each screen has a slim top bar made from a `Box` and a body. On macOS the window opens at `WINDOW_SIZE`, a phone-shaped portrait, so the Mac shows the mobile layout.

### Connect

- Top bar: the app name.
- Body, scanning: a `DetailedList` of boards found, title = name, subtitle = "Last used" for the remembered board. Tapping a row connects.
- Body, reconnecting: "Reconnecting to NAME…", an indeterminate `ProgressBar`, and a "Choose a different board" button.
- Body, connecting: "Connecting…" during `transport.connect`, then "If asked, accept the pairing request." during `client.start()`, which is when the system prompt appears on a first connection.
- Below the body, always: the pairing instructions in plain words. Press reset. After the startup blinks, when the light blinks blue quickly, press reset again. Keep the phone close to the board.
- Bluetooth off or unauthorized: one sentence naming what to turn on replaces the list, with the Settings app named on macOS and iOS.
- Scanning runs while this screen is visible and stops when it leaves.

### Files

- Top bar: board name, Refresh, Disconnect.
- Body: a `DetailedList` of files, title = name, subtitle = size, with "Unsaved changes" as the subtitle of the open document. Tapping a row opens the editor.

### Editor

- Top bar: Back, file name with a dirty marker, Reload, Save. Save is disabled when the document is clean or a save is in flight.
- Body: a `CodeEditor` filling the space, with `language` set from `language_for_filename` when a file opens, line numbers on, and the default theme. The widget defaults to a monospace font.
- Status line at the bottom: "Saving…", "Saved", "Unsaved changes", "Disconnected, changes kept", or an error sentence.
- On macOS, Save and Reload are also `toga.Command`s with the standard shortcuts, calling the same session methods.

### Editor widget

`CodeEditor` from toga-code-editor is used directly, with no wrapper. It is a `MultilineTextInput`, so the screen writes `value` when a file opens or reloads, reads it when saving, and listens to `on_change`. The handler pushes the new text into the document. Dirty is `text != board_text`, a comparison rather than a flag, so an `on_change` fired by programmatic assignment, which Android does, changes nothing.

### Prompts

Toga offers two-button dialogs, so:

- Back from the editor never prompts. The document stays open and marked in the file list.
- Opening a different file, disconnecting, or quitting with a dirty document asks a `QuestionDialog`: "Save changes to NAME?" Yes saves and proceeds; No discards and proceeds. If the save fails, the app reports the error and stays put.
- Reload with a dirty document asks a `ConfirmDialog`: "Discard your changes and reload NAME from the board?"

## 9. Error handling

Exceptions are raised in the layer that knows what happened and translated into sentences only in the screens.

| Condition | Raised in | What the user sees |
|---|---|---|
| Bluetooth off | transport | "Turn on Bluetooth to find your board." replaces the board list |
| Bluetooth not allowed | transport | "Allow Bluetooth for PyScribBLE in System Settings." |
| No boards after `SCAN_HINT_SECONDS` | connect screen | The pairing instructions become the main content |
| Connect timeout | transport | "Couldn't connect. Move closer and try again." with Retry |
| Bond lost: this device keeps a pairing the board no longer has (CoreBluetooth error 14) | transport | "This device remembers an old pairing with the board. Forget the board in Bluetooth settings, put it into pairing mode, then tap it again." with Retry |
| Dropped during connect, before the files screen | connect screen | "Couldn't connect. Move closer and try again."; scanning resumes so a tap retries |
| Bluetooth switched off during a session | session | the link drops, the quiet reconnect is skipped, and the connect screen shows "Turn on Bluetooth to find your board." with Retry; Retry restarts the session once Bluetooth is back and the kept document survives. The transport re-issues a scan that Bluetooth discarded while off |
| Pairing cancelled or failed | transport | The pairing instructions, with Retry |
| Version below 4 | client | "Update CircuitPython on your board to use PyScribBLE." |
| Dropped connection | transport | Quiet reconnect, then "Connection to NAME was lost. Your changes are kept." |
| Read-only filesystem on save | client | "The board is read-only right now. If your code calls storage.remount, remove it. Otherwise press reset and try again." The document stays dirty |
| File missing on open or reload | client | "NAME is no longer on the board." and the list refreshes |
| Not a text file | session | "NAME isn't a text file." |
| Timeout or garbled reply | client | "Something went wrong talking to the board." with Retry |
| Anything else | any | Toga `ErrorDialog` with the message |

Logging uses the standard `logging` module, writing to `pyscribble.log` under `App.paths.logs` with rotation. Debug level records packet command bytes and lengths, never file contents.

## 10. Testing

Four tiers run with no hardware and no display. A fifth, opt-in tier needs a board.

**Codec tests** round-trip every packet, check byte-exact fixtures from the spec, and feed the stream parser replies split at every boundary.

**Client tests** run on the fake board: listings, reads and writes spanning many chunks, each status code, a timeout, and a disconnect mid-write.

**Session tests** cover the state machine, file filtering and order, dirty tracking, save snapshots, reconnect keeping the document, the remembered-board file, and the idle timer with an injected clock.

**Screen tests** run on Toga's dummy backend (`TOGA_BACKEND=toga_dummy`) with the fake board. toga-code-editor provides its own dummy backend, whose `simulate_change()` stands in for typing. The tests check screen transitions, enabled states, status text, dirty tracking through the editor, and prompt flow.

### Hardware tests

They live under the `hardware` marker and are skipped unless `--board NAME` is given:

```bash
pytest -m hardware --board CIRCUITPY
```

With the flag and no matching board within fifteen seconds, the run fails rather than skips. They never run in CI. They need a board already bonded with the Mac and a one-time macOS Bluetooth permission for the process running pytest.

A session-scoped fixture builds the real transport, scans, connects, and starts the client. The tests write only `pyscribble_test.py` and delete it at the end. They never touch code.py, settings.toml, or any other file. In order:

1. The version characteristic reads as 4 or newer.
2. Listing `/` works, entries have sane sizes and flags, and the usual files are present.
3. Reading `boot_out.txt` decodes as text and mentions CircuitPython.
4. Writing a payload of a few kilobytes and reading it back is byte-exact.
5. Overwriting it with a shorter payload shrinks the file.
6. The listing shows the scratch file with the right size.
7. A write of about twenty kilobytes completes; throughput is printed as a diagnostic.
8. The connection survives the auto-reload a write triggers, checked by listing immediately after.
9. After an explicit disconnect, `reconnect` by identifier works.

Run them after any change to `ble/` or `protocol/`, and after updating CircuitPython on the board.

### Manual checklist

Pairing, Bluetooth off and unauthorized, and the screens on a real phone stay manual. `docs/manual-checks.md` lists them.

### Continuous integration

A GitHub Actions workflow on a macOS runner with Python 3.14 runs `ruff check`, `ruff format --check`, and `pytest`.

## 11. Project scaffold

| Setting | Value |
|---|---|
| Formal name | PyScribBLE |
| App name | pyscribble |
| Module | pyscribble |
| Bundle | com.kattni |
| Description | A mobile Bluetooth CircuitPython editor. |
| Python | 3.14 or newer |
| License | BSD 3-Clause |

**Dependencies.** The app requires `toga` 0.5.7 or newer, `rubicon-objc`, and `toga-code-editor`, which brings `pygments`; Briefcase adds the platform backends. Development requires `pytest`, `pytest-asyncio`, `toga-dummy`, and `ruff`. `bleak` sits in a `probe` extra for the throwaway tool only. Exact versions are pinned at scaffold time.

**Installing toga-code-editor before its PyPI release.** macOS and iOS pin a commit with a direct reference, `toga-code-editor @ git+https://github.com/kattni/toga-code-editor.git@COMMIT`, in their `requires`. Android installs a wheel built in the widget repository with `uv build --wheel`, as the widget's own example app does. Once the package is on PyPI, all three platforms use the plain requirement.

**pyproject essentials.**

- `permission.bluetooth = "PyScribBLE connects to your CircuitPython board over Bluetooth."` in the app section.
- macOS section: the defaults.
- Android section, when that work starts: `feature."android.hardware.bluetooth_le" = true`.

**Tools.** `tools/bleak_probe.py` validates the codec against a real board before the Rubicon transport exists and stays as a debugging aid. It is excluded from the app package.

**Workflow.** `briefcase dev` for daily work on the Mac and `briefcase run macOS` for the packaged check. For iOS: `briefcase create iOS`, `briefcase build iOS`, then `briefcase open iOS` and run on the phone from Xcode with Developer Mode enabled on the phone.

## 12. Build order

1. Scaffold, codec, fake board, client, and their tests. No Bluetooth.
2. The bleak probe validates the codec against the Circuit Playground Bluefruit.
3. The CoreBluetooth transport; the hardware tests pass on macOS.
4. Session, document, and screens, tested on the dummy backend.
5. End to end on macOS with the real board.
6. iOS on a device.
7. Android: verify callback subclassing under Chaquopy, then the transport.
8. Stretch: the console, if time allows.

## 13. Risks

| Risk | How it is handled |
|---|---|
| The connection may not survive the board's auto-reload | Hardware test 8 answers it early; the session's quiet reconnect covers it either way |
| Android scan and GATT callbacks are abstract Java classes, which Chaquopy cannot subclass at runtime | A short spike at step 7 chooses between Chaquopy's static proxy generator and a Java shim added through `build_gradle_extra_content` |
| toga-code-editor is alpha and subclasses Toga backend internals, pinned to Toga 0.5.7 | Both packages are Kattni's; pin matching versions and raise them together |
| Re-highlighting re-lexes the whole buffer after each pause in typing | code.py is at most a few hundred lines; acceptable on a phone |
| The iOS keyboard may cover the editor | The widget handles the Android soft keyboard itself; iOS is checked on the device at step 6 and the layout adjusted then |
| BLE throughput is a few kilobytes per second | code.py is small; the status line shows "Saving…"; no progress bar in version 1 |

## 14. Decisions

- Name: PyScribBLE, chosen to fit under an iOS icon without a separate display name.
- Own BLE layer over Rubicon-ObjC rather than bleak, so one implementation serves macOS and iOS.
- Sans-I/O codec with symmetric packet classes, so the fake board reuses them.
- Delete included in the codec for test cleanup only.
- Idle auto-save at sixty seconds, as one named constant.
- Two-button prompts, because Toga offers no three-button dialog on mobile.
- toga-code-editor for the editor, used directly without a wrapper, since it is the editor the wrapper existed to allow.
- Python 3.14.
