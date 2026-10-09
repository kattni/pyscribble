# PyScribBLE Android Transport Design

**Date:** 2026-10-08
**Status:** approved; amended after execution (2026-10-09) to what shipped, and again after the polish pass of the same day (the deferred review findings)
**Target:** Samsung Galaxy S24 Ultra on Android 15 or 16, and any phone on Android 12 or later

## 1. Goal

Run PyScribBLE on Android, the app's real target, with the same behaviour as on macOS and iPadOS: find the board, pair, list and edit its files, keep the serial console, reconnect quietly after a drop. The only new code is a Bluetooth Low Energy transport for Android that satisfies the transport contract the session already uses, plus the packaging that puts the app on the phone.

## 2. Decisions made

- **Java bridge in a vendored Briefcase template** (option 2 of three). Android's `ScanCallback` and `BluetoothGattCallback` are abstract classes, and Chaquopy's dynamic proxies can only implement Java interfaces, while the Briefcase Android template's Java is fixed and Briefcase 0.4.5 has no way to add Gradle content. A small Java class in the app's own copy of the template subclasses the two callbacks and forwards every event to a Java interface that Python implements. The alternatives, a Maven library with interface-based callbacks (RxAndroidBle) and upstream Chaquopy static-proxy support in Briefcase, stay open for later.
- **The template is vendored in this repository**, not forked on GitHub: `android/template/` is a copy of the official template at the commit Briefcase 0.4.5 pins (the head of its `v0.4.5` branch), unchanged except for the two added Java files.
- **Android 12 (API 31) and later only.** One permission model: `BLUETOOTH_SCAN` and `BLUETOOTH_CONNECT`, asked at runtime as "Nearby devices", no location permission. The minimum SDK is enforced by Briefcase configuration, `min_os_version = "31"` in the app's Android table, which the template's Gradle file reads as `minSdkVersion`; the template itself is not edited for it.

## 3. Facts the design depends on

- Briefcase 0.4.5 copies every key of the app's config table into the template context (`create.py`, `output_format_template_context`), so `min_os_version`, `base_theme`, and `build_gradle_dependencies` reach the template without Briefcase code knowing them.
- The app's existing `permission.bluetooth` setting makes Briefcase emit `BLUETOOTH_SCAN` (flagged `neverForLocation`), `BLUETOOTH_CONNECT`, and the pre-31 legacy permissions capped at SDK 30 (`platforms/android/gradle.py`).
- Toga's Android app implementation exposes `request_permissions(permissions, on_complete)` and `_native_checkSelfPermission(permission)` (`toga_android/app.py`), and the activity is `toga.App.app._impl.native`.
- Toga hands a Python object to Java as a `dynamic_proxy` of a Java interface (`MainActivity.setPythonApp(self)`); Chaquopy calls the proxy's methods on whichever Java thread raises the event.
- The project's Briefcase test entry `tests/pyscribble.py` passes its command-line arguments to pytest, and Briefcase's test mode runs `tests.pyscribble` as the main module, so `briefcase run android --test -d <serial> -- -m hardware --board CIRCUITPY5919` runs the hardware suite on the phone.
- CircuitPython's BLE address is a static random address derived from the chip, stable across resets and re-flashes, so it serves as the board's identifier; its notifications are up to 512 bytes, so the MTU must be raised; the transfer characteristic requires encryption, and Android bonds on the first access to it with the system's pairing dialog.
- Gradle refuses a path requirement that is a source directory, so the console package is required as its built wheel, as the console demo does.

## 4. Architecture

The activity comes from the template's `MainActivity.singletonThis`, which exists both in the app and in Briefcase's test mode, where no Toga app is constructed. `src/pyscribble/ble/android.py` holds `AndroidTransport` and `AndroidConnection`, implementing the contract in `src/pyscribble/ble/transport.py` exactly as `CoreBluetoothTransport` does: `wait_ready`, `start_scan`, `stop_scan`, `connect`, `reconnect`; and on a connection `read`, `write`, `subscribe`, `disconnect`, `max_write_length`, `on_disconnect`, and `device`. `pyscribble.app.default_transport` returns it when `toga.platform.current_platform == "android"`. Nothing above the transport changes.

The transport owns one `BleBridge` Java object and one listener: a Python class implementing the Java interface `IBleListener` through `java.dynamic_proxy`. Every listener method converts its arguments to Python values (`bytes(value)` for byte arrays, `str` for UUIDs and addresses) and posts a bound method onto the Toga event loop with `loop.call_soon_threadsafe`; no transport state is touched on a Java thread. This is the same pattern as the macOS transport's `_post` from its dispatch queue.

The transport is built with two injection points, `AndroidTransport(loop, *, bridge_factory=None, permissions=None)`: the bridge factory, whose default imports the Java class and builds it with the activity and the listener, and a permissions object with `check(permission) -> bool` and `request(permissions, on_complete)`, whose default wraps Toga's Android app implementation. Tests inject fakes for both.

## 5. The Java bridge

Two files under `android/template/{{ cookiecutter.format }}/app/src/main/java/org/beeware/android/`, in the template's existing package.

`IBleListener`, an interface of event methods, all `void`:

| Method | Arguments |
|---|---|
| `onScanResult` | `String address, String name, int rssi, String[] serviceUuids` |
| `onScanFailed` | `int errorCode` |
| `onConnected` | `int attempt` |
| `onDisconnected` | `int attempt, int status` |
| `onServicesDiscovered` | `int attempt, int status` |
| `onCharacteristicRead` | `int attempt, String uuid, byte[] value, int status` |
| `onCharacteristicWrite` | `int attempt, String uuid, int status` |
| `onCharacteristicChanged` | `int attempt, String uuid, byte[] value` |
| `onDescriptorWrite` | `int attempt, String uuid, int status` |
| `onMtuChanged` | `int attempt, int mtu, int status` |
| `onAdapterStateChanged` | `int state` |
| `onBondStateChanged` | `String address, int state, int previousState` |

Every GATT event names the connect attempt it belongs to: the number `connect` returned for that link. The bridge lets a GATT go before it delivers the event, so an event can still be on its way when the next attempt starts; the transport drops it by number.

`BleBridge`, constructed with a context and the listener, with these public methods:

| Method | Effect |
|---|---|
| `isEnabled()` | the adapter's enabled state |
| `startScan()` / `stopScan()` | an unfiltered low-energy scan reporting every result; `startScan` is boolean, false when nothing was started (the bridge is closed, or Bluetooth is off and Android has no scanner to offer), and both catch the `IllegalStateException` an adapter going off raises |
| `connect(String address)` | int: `getRemoteDevice(address).connectGatt(context, false, callback, TRANSPORT_LE)`, created and published under the bridge's lock; returns the attempt's number, which every event about this link carries, or 0 for a null adapter, a malformed address, a null GATT, or after `close()` (checked again under the lock that publishes the GATT), in which case no callback follows; a GATT already open is disconnected and closed first |
| `disconnect()` | `gatt.disconnect()`; the GATT is closed in the disconnected callback; returns false when nothing is connected, and also when the connect never completed (Android sends no callback for a cancelled pending connect, so that GATT is closed here), so the caller does not wait |
| `close()` | releases the scan, the GATT, and the broadcast receiver in nested try/finally; idempotent; `connect` and `startScan` refuse afterwards |
| `discoverServices()` | `gatt.discoverServices()`, returning its boolean |
| `characteristicUuids()` | every discovered characteristic UUID as strings, so Python can check for the file-transfer service |
| `requestMtu(int mtu)` | `gatt.requestMtu(mtu)`, returning its boolean |
| `read(String uuid)` | finds the characteristic by UUID across all services and calls `readCharacteristic`; false when absent or refused |
| `writeNoResponse(String uuid, byte[] value)` | a write with `WRITE_TYPE_NO_RESPONSE`; false when absent or refused |
| `setNotify(String uuid, boolean enabled)` | `setCharacteristicNotification` followed by writing the client characteristic configuration descriptor (`00002902-…`); false when absent or refused |
| `isBonded(String address)` | whether the device's bond state is `BOND_BONDED` |

Every operation that returns false makes the transport raise `BluetoothError` at once instead of waiting for a callback that will never come. `onDescriptorWrite` carries the UUID of the descriptor's characteristic.

The one GATT reference is volatile, read once per method, swapped and cleared under a lock, and every callback decides under that lock whether its GATT is still current and which attempt number it carries, dropping the event otherwise; every listener call is wrapped so an exception on the main thread cannot end the app; on API 33 and later writes and descriptor writes use the value-carrying calls, so a notification on the same characteristic cannot replace a pending write's buffer. Inside, a private `ScanCallback` subclass forwards results; a private `BluetoothGattCallback` subclass forwards connection state, discovery, reads, writes, descriptor writes, MTU, and changed values, overriding both the pre-33 and the API 33 `onCharacteristicChanged` signatures so values arrive on every supported version; and a `BroadcastReceiver` registered exported (both are protected broadcasts; the bond one comes from the Bluetooth app, which a non-exported receiver would never hear) for `BluetoothAdapter.ACTION_STATE_CHANGED` and `BluetoothDevice.ACTION_BOND_STATE_CHANGED` forwards those two. The bridge holds at most one GATT connection; a second `connect` while one is open disconnects the first. No UUID or protocol knowledge lives in Java.

## 6. Transport behaviour

**Readiness.** `wait_ready` checks `BLUETOOTH_SCAN` and `BLUETOOTH_CONNECT` with `ContextCompat.checkSelfPermission`; if either is missing it requests both through Toga's `request_permissions` and awaits the result on a future. Any refusal raises `BluetoothUnauthorized`. In Briefcase's test mode there is no Toga app to route the request's result, so a missing permission raises `BluetoothUnauthorized` with the advice to run the app once and allow Nearby devices. Then `isEnabled()` false raises `BluetoothOff`. The connect screen already turns these into its "allow Bluetooth in Settings" and "turn on Bluetooth" sentences with Retry.

**Scanning.** Unfiltered, as on the Mac, because a bonded board advertises its name and no services. Each result becomes `Device(id=address, name=name or None, rssi=rssi)`; the session's `_is_board` does the filtering, as today. A scan the bridge refuses (Bluetooth went off since `wait_ready`) is logged, and the scan starts when the adapter comes back.

**Connecting.** `connect(device, timeout)` and `reconnect(device_id, timeout)` first raise `ConnectTimeout` for an address that is not Android's upper-case form (only a hand-edited preferences file can supply one; Android's `getRemoteDevice` would throw, and that is no `BluetoothError`), then `BluetoothOff` when the adapter is off, then call `bridge.connect(address)`: a refusal raises `ConnectTimeout` at once (`BluetoothOff` when the adapter is off); otherwise they record the attempt's number on the connection and await `onConnected` within the timeout, ignoring any event that carries an earlier number. A `disconnect()` on an attempt still pending returns when Android's report lands, or at once when the bridge has nothing to report. Expiry, cancellation (the connect screen's "choose a different board"), and a drop or adapter-off before the link is up all abandon the attempt (the connection is marked closed and the bridge asked to disconnect), raising `ConnectTimeout`, `CancelledError`, or the adapter's own error. After connecting: `discoverServices()` awaited on `onServicesDiscovered` (a non-zero status is a `BluetoothError`; a missing file-transfer service is `ServiceNotFound`), then `requestMtu(517)` awaited on `onMtuChanged`; `max_write_length` is the granted MTU less three, capped at 512 (the ATT attribute limit), and 20 if the request fails or is refused. The bond state at connect time is recorded with `isBonded(address)`. Set-up creates the future for each answer only once Android has accepted the request, so a refusal leaves no future for the close to fail with an exception nobody retrieves.

**Reads and writes.** Android allows one outstanding GATT operation per connection across characteristics, so every read, write chunk, and subscribe holds one `asyncio.Lock` per connection until its callback. A null value from Java (a failed read on Android 12 and 12L) becomes empty bytes. `read` awaits `onCharacteristicRead` for the UUID. `write` sends with `writeNoResponse` and awaits `onCharacteristicWrite` before returning, so the next write never races the stack; a write larger than `max_write_length` is the caller's error, as today. An operation cancelled while Android still owes its callback leaves a future in its place for that answer, and the next operation waits for it before issuing its own (the wait ends with the link if Android never answers), so a late answer never lands on the wrong caller; a subscribe registers its callback only at that point, so the cancelled request's late failure cannot remove it.

**Subscribing.** `subscribe` calls `setNotify(..., true)` and awaits `onDescriptorWrite`; values then arrive through `onCharacteristicChanged` to the registered callback. Android bonds on this first access to the encrypted characteristic, showing its pairing dialog.

**Errors.** GATT statuses map onto the existing errors: `GATT_INSUFFICIENT_AUTHENTICATION` (5), `GATT_INSUFFICIENT_ENCRYPTION` (15), and `GATT_AUTH_FAIL` (137) are `BondLost` when the device was bonded at connect time and `PairingFailed` otherwise; any other non-zero status is `BluetoothError` with the status in its text. A bond broadcast reporting `BOND_BONDED` to `BOND_NONE` for the live link's address marks the connection, and whatever fails next is `BondLost`, since Android itself dropped the key the board refused. `onDisconnected` on an open connection fires `on_disconnect(Disconnected(...))` once, fails every pending future, and closes the GATT; a requested `disconnect()` fires `on_disconnect(None)`. `onAdapterStateChanged` below `STATE_ON` fails pending connects and set-up with `BluetoothOff` itself, ends open connections with `Disconnected("Bluetooth is off")`, and clears known devices, as the macOS transport does; back at `STATE_ON` a requested scan is re-issued. The transport's `close()` drops the scan callback, ends an open link as a requested close (`on_disconnect(None)` once, pending work failed with `Disconnected`), and releases the bridge. An operation cancelled while Android still owes its answer leaves a future in its place; the next operation waits for that answer (or for the link to end) before issuing its own, and the answer's outcome is retrieved as it lands, so neither a stale answer nor an unretrieved exception reaches anyone.

**Threads.** Every listener method posts to the loop; futures are resolved only on the loop; the bridge's methods are called from the loop thread, which Android accepts for GATT operations.

## 7. Packaging

Briefcase merges `requires` cumulatively across the base, platform, and format tables, and Gradle refuses a source directory, so the console widget is declared per platform: the base table's `requires` is empty, the macOS and iOS tables require `./packages/toga-console` (an editable install for `briefcase dev`), and the Android table requires the wheel:

```toml
[tool.briefcase.app.pyscribble.android]
template = "android/template"
min_os_version = "31"
requires = [
    "./packages/toga-console/dist/toga_console-0.1.0.dev0-py3-none-any.whl",
    "toga-android ~= 0.5.7",
]
base_theme = "Theme.MaterialComponents.Light.DarkActionBar"
build_gradle_dependencies = [
    "com.google.android.material:material:1.12.0",
]
```

The wheel path is relative to the project root and is verified against the demo's working form in the plan's first task, as is the `template` path. The wheel is rebuilt with `uv build` in `packages/toga-console` whenever the package changes. `android/template/VENDORED.md` says where the copy came from (commit `32244ad8bd608cc451f05718d07f2e3429541333` of `beeware/briefcase-android-gradle-template`, the head of its `v0.4.5` branch and the hash Briefcase 0.4.5 pins; Briefcase checks no hash for a local template), that only the two Java files are additions, and that refreshing it is an archive of the newly pinned commit, diffed against the copy first, plus those two files. The template's `.git` directory is not copied. After rebuilding the wheel, `briefcase run android -r` installs it and rebuilds.

## 8. Testing

**Desktop, in the normal suite.** `tests/test_android.py` tests `AndroidTransport` against `FakeBridge`, a Python stand-in for the Java class that records calls and lets a test deliver listener events, including from a worker thread. The transport receives a fake permission requester and activity through the same injection. Covered: permissions granted and denied; the adapter off at start and mid-session; scan results becoming devices and reaching the session's filter; connect and reconnect by address, with timeout; discovery failure and a board without the service; the MTU arithmetic including a failed request; subscribe with its descriptor write; write flow control; every row of the status mapping, with and without a bond; a drop firing `on_disconnect` once and failing pending futures (under a pending read, write chunk, or subscribe); a requested disconnect firing `None`, and one on a pending attempt returning when the report lands; events delivered from another thread landing on the loop's own thread; events from an earlier attempt dropped; a refused scan start logged; `close()` ending an open link; a malformed address; a cancelled operation's late answer kept from the next one; a refused discovery; names forgotten when the adapter goes off; the closed guard after an abandon; a write waiting for a read. The fake board and the session tests are untouched.

**On the phone.** The hardware suite in `tests/hardware/test_board.py` runs with three changes: its transport fixture picks `AndroidTransport` when `toga.platform.current_platform == "android"`, it scans for the board once per session and reconnects to the remembered device afterwards (Android blocks an app's sixth scan start within 30 seconds), and it releases the transport after every test. Briefcase's test entry, `tests/pyscribble.py`, runs pytest on a worker thread on Android (the activity runs the entry inside `onCreate`, and scan results are posted to the main Looper) and passes `-o asyncio_mode=auto`, because the phone bundles no `pyproject.toml`; if pytest itself raises before the exit marker, the entry prints the traceback and `EXIT 1`, since Briefcase reads the log until the marker. The run needs the app to have been run once, allowed Nearby devices, and paired with the board. Command: `briefcase run android --test -d <serial> -- -m hardware --board CIRCUITPY5919`, from Terminal.

**Manual checks.** `docs/manual-checks.md` gains an Android section: first launch asks for Nearby devices (allow, and once deny to see the Settings sentence); the first connect shows Android's pairing dialog; then the Editing and Console steps as on the iPad; Bluetooth off mid-session shows "turn on Bluetooth" and recovers after it is back on.

## 9. Errors and messages

No new sentences. Permission refusal, Bluetooth off, pairing failure, lost bond, a drop, and the quiet reconnect all use the connect screen's existing sentences and the session's existing behaviour, which live above the transport.

## 10. Constants

- Permissions requested: `android.permission.BLUETOOTH_SCAN`, `android.permission.BLUETOOTH_CONNECT`.
- MTU requested: 517; `max_write_length = min(max(20, mtu - 3), 512)`, fallback 20.
- GATT statuses mapped to pairing errors: 5, 15, 137. Adapter states: `STATE_ON = 12`. Bond states: `BOND_NONE = 10`, `BOND_BONDED = 12`.
- Client characteristic configuration descriptor: `00002902-0000-1000-8000-00805f9b34fb`.
- Briefcase: `min_os_version = "31"`, template path `android/template`.

## 11. Risks

- A relative `template` path may need to be absolute or project-root-relative in a form Briefcase accepts; the plan's first task proves the create step before any Java is written.
- Chaquopy's handling of `String[]` and `byte[]` arguments into a dynamic proxy is routine but unverified in this project; the first bridge test on the phone is a scan.
- Samsung's Bluetooth stack is known to report status 133 on connect under load; the transport treats it as `BluetoothError` and the session's reconnect retries.
- The Java bridge is compiled by Gradle on every create; a Java error surfaces only at `briefcase build android`, not in the desktop suite.

## 12. Out of scope

Android before 12; keeping the link with the screen off or the app in the background; forgetting a bond from inside the app; turning Bluetooth on from the app; the emulator; the Rx and static-proxy alternatives.
