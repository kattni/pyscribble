# PyScribBLE Android Transport Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Run PyScribBLE on Android 12 and later with a Bluetooth Low Energy transport that satisfies the app's existing transport contract, packaged through a vendored Briefcase template that carries one small Java bridge.

**Architecture:** `src/pyscribble/ble/android.py` implements `Transport` and `Connection` from `src/pyscribble/ble/transport.py` on top of `BleBridge`, a Java class in the vendored template that subclasses Android's abstract scan and GATT callbacks and forwards every event to the `IBleListener` interface, which Python implements through a Chaquopy dynamic proxy. Every event hops onto the Toga event loop before any state changes, mirroring the CoreBluetooth transport. The bridge and the permission plumbing are injected, so the desktop suite tests the transport against fakes; the phone runs the existing hardware suite through Briefcase's test mode.

**Tech Stack:** Python 3.14, Toga 0.5.7 (toga-android on the phone, dummy backend in tests), Briefcase 0.4.5 with Chaquopy, Android SDK managed by Briefcase, `toga-console` from its wheel, pytest 9 with pytest-asyncio in auto mode, ruff.

**Spec:** `docs/superpowers/specs/2026-10-08-android-transport-design.md`

## Global Constraints

- Android 12 (API 31) and later only, enforced by Briefcase configuration: `min_os_version = "31"` in `[tool.briefcase.app.pyscribble.android]`. The vendored template is never edited for it.
- The vendored template at `android/template/` is a copy of the `v0.4.5` tag of `beeware/briefcase-android-gradle-template`, unchanged except for two added files, `IBleListener.java` and `BleBridge.java`, in `{{ cookiecutter.format }}/app/src/main/java/org/beeware/android/`, plus `VENDORED.md` at its top level. No `.git` directory is copied.
- Permissions requested at runtime, in this order: `android.permission.BLUETOOTH_SCAN`, `android.permission.BLUETOOTH_CONNECT`. The manifest entries come from the app's existing `permission.bluetooth` setting; nothing is added to the manifest by hand.
- MTU requested: 517; `max_write_length = max(20, mtu - 3)`; 20 when the request fails or is refused.
- GATT statuses 5, 15 and 137 map to `BondLost` when the device was bonded at connect time and to `PairingFailed` otherwise; every other non-zero status is `BluetoothError` naming the status. Adapter state `STATE_ON = 12`; bond state `BOND_BONDED = 12`; `PackageManager.PERMISSION_GRANTED = 0`.
- Client characteristic configuration descriptor: `00002902-0000-1000-8000-00805f9b34fb`.
- The console package is required as its wheel, `./packages/toga-console/dist/toga_console-0.1.0.dev0-py3-none-any.whl`, rebuilt with `uv build` whenever the package changes. The wheel is a build artifact and is not committed.
- No new user-facing sentences: permission refusal, Bluetooth off, pairing failure, lost bond, and a drop use the connect screen's existing sentences.
- Tests: `.venv/bin/pytest -q -p no:cacheprovider` from the repository root is the suite; it starts at `225 passed, 10 skipped` and each task's expected count is given. Lint: `.venv/bin/ruff check . && .venv/bin/ruff format --check .` must be clean before every commit.
- Commits name their files explicitly. Never `git add -A`, `git add .`, or `git add tools`. Nothing in this plan runs Bluetooth from the session that executes it; the phone steps are the owner's, from Terminal with the phone on ADB.

## Review Focus

1. **A permission refused once, then granted on Retry**: readiness asks again every time a permission is missing, and an interrupted request (Android hands back empty arrays) counts as a refusal. Pinned by `test_wait_ready_asks_again_after_a_refusal` and `test_an_interrupted_permission_request_is_a_refusal` (Task 3).
2. **Bluetooth turned off while connected**: every pending operation fails, `on_disconnect` fires exactly once, and a connect in flight fails with `BluetoothOff`. Pinned by `test_adapter_off_ends_the_connection_once` and `test_adapter_off_fails_a_connect_in_flight` (Task 4).
3. **A bridge call refused outright** (the stack returns false): the transport raises at once instead of waiting forever for a callback. Pinned by `test_a_refused_operation_raises_instead_of_hanging` (Task 4).
4. **An event delivered on a Java thread**: it lands on the loop and the transport's state changes there. Pinned by `test_events_from_another_thread_reach_the_loop` (Task 3).
5. **A scan result with no name and no service UUIDs** (a bonded board, or a stranger): it becomes a `Device` with `name=None` and no services, never an exception. Pinned by `test_scan_result_without_name_or_services` (Task 3).

---

## File structure

```
packages/toga-console/dist/toga_console-0.1.0.dev0-py3-none-any.whl   built, not committed
android/template/                                  vendored Briefcase 0.4.5 Android template
android/template/VENDORED.md                       where it came from and how to refresh it
android/template/{{ cookiecutter.format }}/app/src/main/java/org/beeware/android/IBleListener.java
android/template/{{ cookiecutter.format }}/app/src/main/java/org/beeware/android/BleBridge.java
pyproject.toml                                     the Android section
src/pyscribble/ble/android.py                      AndroidTransport, AndroidConnection, _Events, _Permissions
src/pyscribble/app.py                              default_transport picks the Android transport
tests/test_android.py                              FakeBridge, FakePermissions, the transport tests
tests/conftest.py                                  make_transport picks the Android transport on the phone
docs/manual-checks.md                              the Android section
README.md                                          the Android subsection
```

---

### Task 1: The console wheel, the vendored template, and the first Android build

**Files:**
- Create: `android/template/` (copied), `android/template/VENDORED.md`
- Modify: `pyproject.toml`
- Build artifact: `packages/toga-console/dist/toga_console-0.1.0.dev0-py3-none-any.whl`

**Interfaces:**
- Consumes: the existing `[tool.briefcase.app.pyscribble]` table and `permission.bluetooth`.
- Produces: the vendored template directory the later tasks add Java to; the Android section of `pyproject.toml`; a created and built Android project under `build/pyscribble/android/`.

- [ ] **Step 1: Build the console wheel**

Run: `cd /Users/kattni/Development/pyscribble/packages/toga-console && rm -rf dist && uv build 2>&1 | tail -2 && ls dist`
Expected: `toga_console-0.1.0.dev0-py3-none-any.whl` and the sdist listed.

- [ ] **Step 2: Vendor the template**

Run:

```bash
cd /Users/kattni/Development/pyscribble && mkdir -p android/template && git -C "$HOME/Library/Caches/org.beeware.briefcase/templates/briefcase-android-gradle-template" archive origin/v0.4.5 | tar -x -C android/template && find android/template -type f | wc -l && ls android/template
```

Expected: `61` files; the listing shows `cookiecutter.json`, `hooks` (if upstream has them), and the `{{ cookiecutter.format }}` directory.

Then write `android/template/VENDORED.md`:

```markdown
# Vendored Briefcase Android template

A copy of the `v0.4.5` tag of https://github.com/beeware/briefcase-android-gradle-template,
taken with `git archive` on 2026-10-08, so that this app can ship the Java bridge the
Android Bluetooth transport needs (`BleBridge.java` and `IBleListener.java` under
`{{ cookiecutter.format }}/app/src/main/java/org/beeware/android/`). Those two files and
this note are the only additions; nothing upstream is edited. The minimum Android
version comes from `min_os_version` in `pyproject.toml`, not from here.

To refresh after a Briefcase upgrade: delete everything here except this note and the two
Java files, run the same `git archive` for the new tag, and re-create the Android project
(`rm -rf build/pyscribble/android && briefcase create android`).
```

- [ ] **Step 3: Add the Android section to pyproject.toml**

Insert after the `[tool.briefcase.app.pyscribble.iOS]` table (its `requires` list ends with `"rubicon-objc >= 0.5.7",\n]`):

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

- [ ] **Step 4: Create and build the Android project**

Run: `cd /Users/kattni/Development/pyscribble && rm -rf build/pyscribble/android && .venv/bin/briefcase create android 2>&1 | grep -E 'Using app template|toga_console|toga-android|Successfully installed|error|Error' | head -8`
Expected: `Using app template: android/template, branch v0.4.5`; a `Processing /Users/kattni/Development/pyscribble/packages/toga-console/dist/toga_console-0.1.0.dev0-py3-none-any.whl` or equivalent pip line; `Successfully installed … toga-android-0.5.7 … toga-console-0.1.0.dev0 …`; no error.

Run: `cd /Users/kattni/Development/pyscribble && grep -n 'minSdkVersion' build/pyscribble/android/gradle/app/build.gradle`
Expected: `minSdkVersion 31`.

Run: `cd /Users/kattni/Development/pyscribble && .venv/bin/briefcase build android 2>&1 | tail -3`
Expected: `BUILD SUCCESSFUL` and `[pyscribble] Built build/pyscribble/android/gradle/app/build/outputs/apk/debug/app-debug.apk` (the path Briefcase prints).

- [ ] **Step 5: Suite and lint**

Run: `cd /Users/kattni/Development/pyscribble && .venv/bin/pytest -q -p no:cacheprovider 2>&1 | tail -1`
Expected: `225 passed, 10 skipped`.

Run: `cd /Users/kattni/Development/pyscribble && .venv/bin/ruff check . && .venv/bin/ruff format --check .`
Expected: clean.

- [ ] **Step 6: Commit**

```bash
cd /Users/kattni/Development/pyscribble && git add android/template pyproject.toml && git commit -m "Vendor the Briefcase Android template and configure the Android build"
```

---

### Task 2: The Java bridge

**Files:**
- Create: `android/template/{{ cookiecutter.format }}/app/src/main/java/org/beeware/android/IBleListener.java`
- Create: `android/template/{{ cookiecutter.format }}/app/src/main/java/org/beeware/android/BleBridge.java`

**Interfaces:**
- Consumes: the vendored template from Task 1.
- Produces: the Java class `org.beeware.android.BleBridge(Context context, IBleListener listener)` with `boolean isEnabled()`, `void startScan()`, `void stopScan()`, `void connect(String address)`, `boolean disconnect()`, `boolean discoverServices()`, `String[] characteristicUuids()`, `boolean requestMtu(int mtu)`, `boolean read(String uuid)`, `boolean writeNoResponse(String uuid, byte[] value)`, `boolean setNotify(String uuid, boolean enabled)`, `boolean isBonded(String address)`; and the interface `org.beeware.android.IBleListener` with the eleven event methods below. Task 3 implements the interface in Python.

- [ ] **Step 1: Write the listener interface**

`android/template/{{ cookiecutter.format }}/app/src/main/java/org/beeware/android/IBleListener.java`:

```java
package org.beeware.android;

/**
 * Every Bluetooth Low Energy event BleBridge forwards. Python implements this
 * interface with a Chaquopy dynamic proxy; methods are called on whichever
 * thread Android raises the event on, so the implementation must not touch
 * shared state before hopping onto its own event loop.
 */
public interface IBleListener {
    void onScanResult(String address, String name, int rssi, String[] serviceUuids);
    void onConnected();
    void onDisconnected(int status);
    void onServicesDiscovered(int status);
    void onCharacteristicRead(String uuid, byte[] value, int status);
    void onCharacteristicWrite(String uuid, int status);
    void onCharacteristicChanged(String uuid, byte[] value);
    void onDescriptorWrite(String uuid, int status);
    void onMtuChanged(int mtu, int status);
    void onAdapterStateChanged(int state);
    void onBondStateChanged(String address, int state, int previousState);
}
```

- [ ] **Step 2: Write the bridge**

`android/template/{{ cookiecutter.format }}/app/src/main/java/org/beeware/android/BleBridge.java`:

```java
package org.beeware.android;

import android.bluetooth.BluetoothAdapter;
import android.bluetooth.BluetoothDevice;
import android.bluetooth.BluetoothGatt;
import android.bluetooth.BluetoothGattCallback;
import android.bluetooth.BluetoothGattCharacteristic;
import android.bluetooth.BluetoothGattDescriptor;
import android.bluetooth.BluetoothGattService;
import android.bluetooth.BluetoothManager;
import android.bluetooth.BluetoothProfile;
import android.bluetooth.le.BluetoothLeScanner;
import android.bluetooth.le.ScanCallback;
import android.bluetooth.le.ScanRecord;
import android.bluetooth.le.ScanResult;
import android.bluetooth.le.ScanSettings;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.os.ParcelUuid;
import android.util.Log;

import androidx.core.content.ContextCompat;

import java.util.ArrayList;
import java.util.List;
import java.util.UUID;

/**
 * A thin forwarding layer over Android's Bluetooth Low Energy API. It exists
 * because the scan and GATT callbacks are abstract classes, which Python cannot
 * subclass through Chaquopy; everything it hears goes straight to IBleListener.
 * No protocol knowledge lives here: UUIDs are strings and values are bytes.
 */
public class BleBridge {
    private static final String TAG = "BleBridge";
    private static final UUID CLIENT_CONFIG =
        UUID.fromString("00002902-0000-1000-8000-00805f9b34fb");

    private final Context context;
    private final IBleListener listener;
    private final BluetoothAdapter adapter;
    private BluetoothGatt gatt;

    private final ScanCallback scanCallback = new ScanCallback() {
        @Override
        public void onScanResult(int callbackType, ScanResult result) {
            forward(result);
        }

        @Override
        public void onBatchScanResults(List<ScanResult> results) {
            for (ScanResult result : results) {
                forward(result);
            }
        }

        @Override
        public void onScanFailed(int errorCode) {
            Log.w(TAG, "scan failed: " + errorCode);
        }

        private void forward(ScanResult result) {
            ScanRecord record = result.getScanRecord();
            String name = record == null ? null : record.getDeviceName();
            List<String> uuids = new ArrayList<>();
            if (record != null && record.getServiceUuids() != null) {
                for (ParcelUuid uuid : record.getServiceUuids()) {
                    uuids.add(uuid.getUuid().toString());
                }
            }
            listener.onScanResult(
                result.getDevice().getAddress(), name, result.getRssi(),
                uuids.toArray(new String[0]));
        }
    };

    private final BluetoothGattCallback gattCallback = new BluetoothGattCallback() {
        @Override
        public void onConnectionStateChange(BluetoothGatt g, int status, int newState) {
            if (newState == BluetoothProfile.STATE_CONNECTED) {
                listener.onConnected();
            } else if (newState == BluetoothProfile.STATE_DISCONNECTED) {
                g.close();
                if (gatt == g) {
                    gatt = null;
                }
                listener.onDisconnected(status);
            }
        }

        @Override
        public void onServicesDiscovered(BluetoothGatt g, int status) {
            listener.onServicesDiscovered(status);
        }

        // Android 12 and 13 call the two-argument form; Android 13 and later call
        // the form with the value. Each version calls exactly one of them.
        @Override
        public void onCharacteristicRead(
                BluetoothGatt g, BluetoothGattCharacteristic c, int status) {
            listener.onCharacteristicRead(c.getUuid().toString(), c.getValue(), status);
        }

        @Override
        public void onCharacteristicRead(
                BluetoothGatt g, BluetoothGattCharacteristic c, byte[] value, int status) {
            listener.onCharacteristicRead(c.getUuid().toString(), value, status);
        }

        @Override
        public void onCharacteristicWrite(
                BluetoothGatt g, BluetoothGattCharacteristic c, int status) {
            listener.onCharacteristicWrite(c.getUuid().toString(), status);
        }

        @Override
        public void onCharacteristicChanged(BluetoothGatt g, BluetoothGattCharacteristic c) {
            listener.onCharacteristicChanged(c.getUuid().toString(), c.getValue());
        }

        @Override
        public void onCharacteristicChanged(
                BluetoothGatt g, BluetoothGattCharacteristic c, byte[] value) {
            listener.onCharacteristicChanged(c.getUuid().toString(), value);
        }

        @Override
        public void onDescriptorWrite(BluetoothGatt g, BluetoothGattDescriptor d, int status) {
            listener.onDescriptorWrite(d.getCharacteristic().getUuid().toString(), status);
        }

        @Override
        public void onMtuChanged(BluetoothGatt g, int mtu, int status) {
            listener.onMtuChanged(mtu, status);
        }
    };

    private final BroadcastReceiver receiver = new BroadcastReceiver() {
        @Override
        public void onReceive(Context c, Intent intent) {
            String action = intent.getAction();
            if (BluetoothAdapter.ACTION_STATE_CHANGED.equals(action)) {
                listener.onAdapterStateChanged(
                    intent.getIntExtra(BluetoothAdapter.EXTRA_STATE, BluetoothAdapter.ERROR));
            } else if (BluetoothDevice.ACTION_BOND_STATE_CHANGED.equals(action)) {
                BluetoothDevice device = intent.getParcelableExtra(BluetoothDevice.EXTRA_DEVICE);
                listener.onBondStateChanged(
                    device == null ? "" : device.getAddress(),
                    intent.getIntExtra(BluetoothDevice.EXTRA_BOND_STATE, BluetoothDevice.ERROR),
                    intent.getIntExtra(
                        BluetoothDevice.EXTRA_PREVIOUS_BOND_STATE, BluetoothDevice.ERROR));
            }
        }
    };

    public BleBridge(Context context, IBleListener listener) {
        this.context = context.getApplicationContext();
        this.listener = listener;
        BluetoothManager manager =
            (BluetoothManager) this.context.getSystemService(Context.BLUETOOTH_SERVICE);
        this.adapter = manager == null ? null : manager.getAdapter();
        IntentFilter filter = new IntentFilter();
        filter.addAction(BluetoothAdapter.ACTION_STATE_CHANGED);
        filter.addAction(BluetoothDevice.ACTION_BOND_STATE_CHANGED);
        // System broadcasts reach a non-exported receiver; the flag is required
        // from Android 14 onwards.
        ContextCompat.registerReceiver(
            this.context, receiver, filter, ContextCompat.RECEIVER_NOT_EXPORTED);
    }

    public boolean isEnabled() {
        return adapter != null && adapter.isEnabled();
    }

    public void startScan() {
        BluetoothLeScanner scanner = adapter == null ? null : adapter.getBluetoothLeScanner();
        if (scanner == null) {
            return;
        }
        ScanSettings settings = new ScanSettings.Builder()
            .setScanMode(ScanSettings.SCAN_MODE_LOW_LATENCY)
            .build();
        scanner.startScan(null, settings, scanCallback);
    }

    public void stopScan() {
        BluetoothLeScanner scanner = adapter == null ? null : adapter.getBluetoothLeScanner();
        if (scanner != null) {
            scanner.stopScan(scanCallback);
        }
    }

    public void connect(String address) {
        if (gatt != null) {
            gatt.disconnect();
            gatt.close();
            gatt = null;
        }
        BluetoothDevice device = adapter.getRemoteDevice(address);
        gatt = device.connectGatt(context, false, gattCallback, BluetoothDevice.TRANSPORT_LE);
    }

    /** Ask Android to drop the link; false when nothing is connected, so no callback follows. */
    public boolean disconnect() {
        if (gatt == null) {
            return false;
        }
        gatt.disconnect();
        return true;
    }

    public boolean discoverServices() {
        return gatt != null && gatt.discoverServices();
    }

    public String[] characteristicUuids() {
        List<String> uuids = new ArrayList<>();
        if (gatt != null) {
            for (BluetoothGattService service : gatt.getServices()) {
                for (BluetoothGattCharacteristic c : service.getCharacteristics()) {
                    uuids.add(c.getUuid().toString());
                }
            }
        }
        return uuids.toArray(new String[0]);
    }

    public boolean requestMtu(int mtu) {
        return gatt != null && gatt.requestMtu(mtu);
    }

    public boolean read(String uuid) {
        BluetoothGattCharacteristic c = find(uuid);
        return c != null && gatt.readCharacteristic(c);
    }

    public boolean writeNoResponse(String uuid, byte[] value) {
        BluetoothGattCharacteristic c = find(uuid);
        if (c == null) {
            return false;
        }
        c.setWriteType(BluetoothGattCharacteristic.WRITE_TYPE_NO_RESPONSE);
        c.setValue(value);
        return gatt.writeCharacteristic(c);
    }

    public boolean setNotify(String uuid, boolean enabled) {
        BluetoothGattCharacteristic c = find(uuid);
        if (c == null || !gatt.setCharacteristicNotification(c, enabled)) {
            return false;
        }
        BluetoothGattDescriptor d = c.getDescriptor(CLIENT_CONFIG);
        if (d == null) {
            return false;
        }
        d.setValue(enabled
            ? BluetoothGattDescriptor.ENABLE_NOTIFICATION_VALUE
            : BluetoothGattDescriptor.DISABLE_NOTIFICATION_VALUE);
        return gatt.writeDescriptor(d);
    }

    public boolean isBonded(String address) {
        return adapter != null
            && adapter.getRemoteDevice(address).getBondState() == BluetoothDevice.BOND_BONDED;
    }

    private BluetoothGattCharacteristic find(String uuid) {
        if (gatt == null) {
            return null;
        }
        UUID target = UUID.fromString(uuid);
        for (BluetoothGattService service : gatt.getServices()) {
            BluetoothGattCharacteristic c = service.getCharacteristic(target);
            if (c != null) {
                return c;
            }
        }
        return null;
    }
}
```

- [ ] **Step 3: Re-create the project so the template's new Java is copied, and build**

Run: `cd /Users/kattni/Development/pyscribble && rm -rf build/pyscribble/android && .venv/bin/briefcase create android 2>&1 | grep -E 'Using app template|Successfully installed|error|Error' | head -4 && ls build/pyscribble/android/gradle/app/src/main/java/org/beeware/android/`
Expected: the template line, the pip success line, and the listing shows `BleBridge.java` and `IBleListener.java` beside `MainActivity.java`.

Run: `cd /Users/kattni/Development/pyscribble && .venv/bin/briefcase build android 2>&1 | grep -E 'error:|warning: \[deprecation\]|BUILD' | head -10`
Expected: `BUILD SUCCESSFUL`; deprecation warnings for `setValue`, `writeCharacteristic`, `writeDescriptor`, and `getValue` are acceptable (they are the Android 12 forms); no `error:` line. If `javac` reports an error, fix the Java and rebuild; the build is this task's test.

- [ ] **Step 4: Suite and lint**

Run: `cd /Users/kattni/Development/pyscribble && .venv/bin/pytest -q -p no:cacheprovider 2>&1 | tail -1`
Expected: `225 passed, 10 skipped`.

Run: `cd /Users/kattni/Development/pyscribble && .venv/bin/ruff check . && .venv/bin/ruff format --check .`
Expected: clean (ruff ignores Java).

- [ ] **Step 5: Commit**

```bash
cd /Users/kattni/Development/pyscribble && git add "android/template/{{ cookiecutter.format }}/app/src/main/java/org/beeware/android/IBleListener.java" "android/template/{{ cookiecutter.format }}/app/src/main/java/org/beeware/android/BleBridge.java" && git commit -m "Add the Java bridge that forwards Android's Bluetooth callbacks to Python"
```

---

### Task 3: The transport: readiness, scanning, and connecting

**Files:**
- Create: `src/pyscribble/ble/android.py`
- Create: `tests/test_android.py`

**Interfaces:**
- Consumes: `Transport`, `Connection`, `Device`, and the error classes from `src/pyscribble/ble/transport.py`; `CONNECT_TIMEOUT` from `src/pyscribble/constants.py`; `VERSION_CHARACTERISTIC` and `TRANSFER_CHARACTERISTIC` from `src/pyscribble/protocol/filetransfer.py`; the bridge's method names from Task 2.
- Produces: `pyscribble.ble.android.AndroidTransport(loop, *, bridge_factory=None, permissions=None)` with `wait_ready`, `start_scan`, `stop_scan`, `connect`, `reconnect`; `AndroidConnection` with `device`, `max_write_length`, `on_disconnect`, `_closed`, `_setup()`, `_handle_disconnect(error)`; `_Events` with `scan_result(address, name, rssi, service_uuids)`, `connected()`, `disconnected(status)`, `services_discovered(status)`, `characteristic_read(uuid, value, status)`, `characteristic_written(uuid, status)`, `characteristic_changed(uuid, value)`, `descriptor_written(uuid, status)`, `mtu_changed(mtu, status)`, `adapter_state_changed(state)`, `bond_state_changed(address, state, previous)`; the constants `PERMISSIONS`, `MTU_REQUEST`. Task 4 adds `read`, `write`, `subscribe`, `disconnect` and the remaining event handlers to `AndroidConnection`; the test helpers `FakeBridge`, `FakePermissions`, `make`, `settle`, `drive`, `connected` in `tests/test_android.py` are reused by Task 4.

- [ ] **Step 1: Write the failing tests**

`tests/test_android.py`:

```python
"""The Android transport against a fake bridge and fake permissions.

The real bridge is a Java class; the fake records every call and lets a test
answer it by firing the listener's events, on the loop or from another thread.
"""

import asyncio
import threading

import pytest

from pyscribble.ble.android import (
    MTU_REQUEST,
    PERMISSIONS,
    AndroidTransport,
)
from pyscribble.ble.transport import (
    BluetoothError,
    BluetoothOff,
    BluetoothUnauthorized,
    ConnectTimeout,
    Device,
    ServiceNotFound,
)
from pyscribble.protocol.filetransfer import (
    TRANSFER_CHARACTERISTIC,
    VERSION_CHARACTERISTIC,
)
from pyscribble.protocol.serial import TX_CHARACTERISTIC

ADDRESS = "DE:64:38:40:59:19"
GRANTED = 0
DENIED = -1


class FakeBridge:
    """Stands in for the Java BleBridge: records calls and answers nothing on its own."""

    def __init__(self, events):
        self.events = events
        self.calls: list[tuple] = []
        self.enabled = True
        self.bonded: set[str] = set()
        self.characteristics = [
            str(VERSION_CHARACTERISTIC),
            str(TRANSFER_CHARACTERISTIC),
            str(TX_CHARACTERISTIC),
        ]
        self.refuse: set[str] = set()  # bridge methods that return False
        self.connected = False
        self.silent_disconnect = False  # True: never report the disconnect back

    def isEnabled(self):
        return self.enabled

    def startScan(self):
        self.calls.append(("startScan",))

    def stopScan(self):
        self.calls.append(("stopScan",))

    def connect(self, address):
        self.calls.append(("connect", address))
        self.connected = True

    def disconnect(self):
        self.calls.append(("disconnect",))
        was_connected, self.connected = self.connected, False
        if was_connected and not self.silent_disconnect:
            # Android reports the close on a later turn, as the real bridge does.
            asyncio.get_running_loop().call_soon(self.events.disconnected, 0)
        return was_connected

    def discoverServices(self):
        self.calls.append(("discoverServices",))
        return "discoverServices" not in self.refuse

    def characteristicUuids(self):
        return list(self.characteristics)

    def requestMtu(self, mtu):
        self.calls.append(("requestMtu", mtu))
        return "requestMtu" not in self.refuse

    def read(self, uuid):
        self.calls.append(("read", uuid))
        return "read" not in self.refuse

    def writeNoResponse(self, uuid, value):
        self.calls.append(("write", uuid, bytes(value)))
        return "write" not in self.refuse

    def setNotify(self, uuid, enabled):
        self.calls.append(("setNotify", uuid, enabled))
        return "setNotify" not in self.refuse

    def isBonded(self, address):
        return address in self.bonded


class FakePermissions:
    def __init__(self, granted=True, answers=None):
        self.granted = set(PERMISSIONS) if granted else set()
        self.answers = list(answers or [])  # per request: a list of results, or None
        self.requests: list[list[str]] = []

    def check(self, permission):
        return permission in self.granted

    def request(self, permissions, on_complete):
        permissions = list(permissions)
        self.requests.append(permissions)
        results = self.answers.pop(0) if self.answers else [GRANTED] * len(permissions)
        if results is None:
            results = []  # Android hands back empty arrays when a request is interrupted
        for permission, result in zip(permissions, results, strict=False):
            if result == GRANTED:
                self.granted.add(permission)
        on_complete(permissions, results)


def make(**kwargs):
    loop = asyncio.get_running_loop()
    bridges = []

    def factory(events):
        bridges.append(FakeBridge(events))
        return bridges[-1]

    permissions = kwargs.pop("permissions", FakePermissions())
    transport = AndroidTransport(loop, bridge_factory=factory, permissions=permissions)
    return transport, bridges[0], permissions


async def settle(turns=5):
    for _ in range(turns):
        await asyncio.sleep(0)


async def drive(coro, *fires):
    """Run a transport coroutine while firing bridge events between loop turns."""
    task = asyncio.ensure_future(coro)
    for fire in fires:
        await settle()
        fire()
    return await task


async def connected(**kwargs):
    """A transport with an open, set-up connection: connected, discovered, MTU 247."""
    transport, bridge, permissions = make(**kwargs)
    events = bridge.events
    connection = await drive(
        transport.connect(Device(id=ADDRESS, name="CIRCUITPY5919", rssi=-60), 1),
        events.connected,
        lambda: events.services_discovered(0),
        lambda: events.mtu_changed(247, 0),
    )
    return transport, bridge, connection


# --- readiness -------------------------------------------------------------------


async def test_wait_ready_requests_missing_permissions_and_returns_when_granted():
    transport, bridge, permissions = make(permissions=FakePermissions(granted=False))
    await transport.wait_ready()
    assert permissions.requests == [list(PERMISSIONS)]


async def test_wait_ready_skips_the_request_when_already_granted():
    transport, bridge, permissions = make()
    await transport.wait_ready()
    assert permissions.requests == []


async def test_wait_ready_raises_unauthorized_when_a_permission_is_refused():
    permissions = FakePermissions(granted=False, answers=[[GRANTED, DENIED]])
    transport, bridge, _ = make(permissions=permissions)
    with pytest.raises(BluetoothUnauthorized):
        await transport.wait_ready()


async def test_wait_ready_asks_again_after_a_refusal():
    permissions = FakePermissions(granted=False, answers=[[DENIED, DENIED]])
    transport, bridge, _ = make(permissions=permissions)
    with pytest.raises(BluetoothUnauthorized):
        await transport.wait_ready()
    await transport.wait_ready()  # the second answer is a grant
    assert len(permissions.requests) == 2


async def test_an_interrupted_permission_request_is_a_refusal():
    permissions = FakePermissions(granted=False, answers=[None])
    transport, bridge, _ = make(permissions=permissions)
    with pytest.raises(BluetoothUnauthorized):
        await transport.wait_ready()


async def test_wait_ready_raises_bluetooth_off_when_the_adapter_is_off():
    transport, bridge, _ = make()
    bridge.enabled = False
    with pytest.raises(BluetoothOff):
        await transport.wait_ready()


# --- scanning --------------------------------------------------------------------


async def test_scan_results_become_devices():
    transport, bridge, _ = make()
    found = []
    transport.start_scan(found.append)
    bridge.events.scan_result(ADDRESS, "CIRCUITPY5919", -60, [str(TRANSFER_CHARACTERISTIC)])
    await settle()
    assert found == [
        Device(
            id=ADDRESS,
            name="CIRCUITPY5919",
            rssi=-60,
            services=frozenset({TRANSFER_CHARACTERISTIC}),
        )
    ]
    assert bridge.calls == [("startScan",)]


async def test_scan_result_without_name_or_services():
    transport, bridge, _ = make()
    found = []
    transport.start_scan(found.append)
    bridge.events.scan_result(ADDRESS, None, -70, None)
    await settle()
    assert found == [Device(id=ADDRESS, name=None, rssi=-70, services=frozenset())]


async def test_stop_scan_stops_forwarding():
    transport, bridge, _ = make()
    found = []
    transport.start_scan(found.append)
    transport.stop_scan()
    bridge.events.scan_result(ADDRESS, "CIRCUITPY5919", -60, [])
    await settle()
    assert found == []
    assert bridge.calls == [("startScan",), ("stopScan",)]


async def test_events_from_another_thread_reach_the_loop():
    transport, bridge, _ = make()
    found = []
    transport.start_scan(found.append)
    thread = threading.Thread(
        target=bridge.events.scan_result, args=(ADDRESS, "CIRCUITPY5919", -60, [])
    )
    thread.start()
    thread.join()
    await settle()
    assert [device.id for device in found] == [ADDRESS]


# --- connecting ------------------------------------------------------------------


async def test_connect_discovers_requests_mtu_and_sets_the_write_length():
    transport, bridge, connection = await connected()
    assert bridge.calls == [
        ("connect", ADDRESS),
        ("discoverServices",),
        ("requestMtu", MTU_REQUEST),
    ]
    assert connection.device == Device(id=ADDRESS, name="CIRCUITPY5919", rssi=0)
    assert connection.max_write_length == 244


async def test_connect_times_out_and_abandons_the_attempt():
    transport, bridge, _ = make()
    with pytest.raises(ConnectTimeout):
        await transport.connect(Device(id=ADDRESS, name=None, rssi=0), 0.05)
    assert bridge.calls == [("connect", ADDRESS), ("disconnect",)]


async def test_a_drop_during_connect_is_a_connect_timeout():
    transport, bridge, _ = make()
    with pytest.raises(ConnectTimeout, match="133"):
        await drive(
            transport.connect(Device(id=ADDRESS, name=None, rssi=0), 1),
            lambda: bridge.events.disconnected(133),
        )


async def test_a_board_without_the_file_transfer_service_is_refused():
    transport, bridge, _ = make()
    bridge.characteristics = [str(TX_CHARACTERISTIC)]
    with pytest.raises(ServiceNotFound):
        await drive(
            transport.connect(Device(id=ADDRESS, name=None, rssi=0), 1),
            bridge.events.connected,
            lambda: bridge.events.services_discovered(0),
        )
    assert bridge.calls[-1] == ("disconnect",)


async def test_discovery_failure_status_is_a_bluetooth_error():
    transport, bridge, _ = make()
    with pytest.raises(BluetoothError, match="129"):
        await drive(
            transport.connect(Device(id=ADDRESS, name=None, rssi=0), 1),
            bridge.events.connected,
            lambda: bridge.events.services_discovered(129),
        )


async def test_a_failed_mtu_request_keeps_the_minimum_write_length():
    transport, bridge, _ = make()
    connection = await drive(
        transport.connect(Device(id=ADDRESS, name=None, rssi=0), 1),
        bridge.events.connected,
        lambda: bridge.events.services_discovered(0),
        lambda: bridge.events.mtu_changed(23, 4),
    )
    assert connection.max_write_length == 20


async def test_a_refused_mtu_request_keeps_the_minimum_write_length():
    transport, bridge, _ = make()
    bridge.refuse.add("requestMtu")
    connection = await drive(
        transport.connect(Device(id=ADDRESS, name=None, rssi=0), 1),
        bridge.events.connected,
        lambda: bridge.events.services_discovered(0),
    )
    assert connection.max_write_length == 20


async def test_reconnect_uses_the_remembered_address_without_scanning():
    transport, bridge, _ = make()
    connection = await drive(
        transport.reconnect(ADDRESS, 1),
        bridge.events.connected,
        lambda: bridge.events.services_discovered(0),
        lambda: bridge.events.mtu_changed(247, 0),
    )
    assert connection.device.id == ADDRESS
    assert ("startScan",) not in bridge.calls


async def test_a_name_seen_while_scanning_is_kept_for_the_reconnect():
    transport, bridge, _ = make()
    transport.start_scan(lambda device: None)
    bridge.events.scan_result(ADDRESS, "CIRCUITPY5919", -60, [])
    await settle()
    transport.stop_scan()
    connection = await drive(
        transport.reconnect(ADDRESS, 1),
        bridge.events.connected,
        lambda: bridge.events.services_discovered(0),
        lambda: bridge.events.mtu_changed(247, 0),
    )
    assert connection.device.name == "CIRCUITPY5919"
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `cd /Users/kattni/Development/pyscribble && .venv/bin/pytest -q -p no:cacheprovider tests/test_android.py 2>&1 | tail -3`
Expected: collection error `ModuleNotFoundError: No module named 'pyscribble.ble.android'`.

- [ ] **Step 3: Write the transport**

`src/pyscribble/ble/android.py`:

```python
"""The Android transport: Bluetooth Low Energy through a small Java bridge.

``BleBridge`` (Java, in the vendored Briefcase template under ``android/template``)
subclasses Android's abstract scan and GATT callbacks and forwards every event to
``IBleListener``, a Java interface this module implements with a Chaquopy dynamic
proxy. Every event hops onto the Toga event loop before any state is touched, so
the transport runs single-threaded like the CoreBluetooth one. The bridge and the
permission plumbing are injected, so the desktop suite tests this module against
fakes without Java.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Iterable
from uuid import UUID

from pyscribble.ble.transport import (
    BluetoothError,
    BluetoothOff,
    BluetoothUnauthorized,
    BondLost,
    ConnectTimeout,
    Device,
    Disconnected,
    PairingFailed,
    ServiceNotFound,
)
from pyscribble.constants import CONNECT_TIMEOUT
from pyscribble.protocol.filetransfer import (
    TRANSFER_CHARACTERISTIC,
    VERSION_CHARACTERISTIC,
)

log = logging.getLogger(__name__)

PERMISSIONS = (
    "android.permission.BLUETOOTH_SCAN",
    "android.permission.BLUETOOTH_CONNECT",
)
"""Asked for at runtime as "Nearby devices"; the manifest entries come from Briefcase."""

MTU_REQUEST = 517
"""Asked for at connect so the board's 512-byte notifications arrive whole."""

# The smallest write-without-response payload BLE guarantees
_MIN_WRITE_LENGTH = 20
_PERMISSION_GRANTED = 0  # PackageManager.PERMISSION_GRANTED
_STATE_ON = 12  # BluetoothAdapter.STATE_ON
_GATT_SUCCESS = 0
# GATT_INSUFFICIENT_AUTHENTICATION, GATT_INSUFFICIENT_ENCRYPTION, GATT_AUTH_FAIL:
# the pairing step did not complete, or a bond one side kept is gone.
_PAIRING_STATUSES = frozenset({5, 15, 137})


def _resolve(future: asyncio.Future, value) -> None:
    if not future.done():
        future.set_result(value)


def _fail(future: asyncio.Future | None, error: Exception) -> None:
    if future is not None and not future.done():
        future.set_exception(error)


def _to_bytes(value) -> bytes:
    # A Java byte[] arrives as a Chaquopy array of signed bytes.
    try:
        return bytes(value)
    except (TypeError, ValueError):
        return bytes(b & 0xFF for b in value)


# --- the Java side ----------------------------------------------------------------


def _activity():
    from java import jclass

    return jclass("org.beeware.android.MainActivity").singletonThis


class _Permissions:
    """Android's runtime permissions; a fake replaces this in the desktop suite."""

    def check(self, permission: str) -> bool:
        from java import jclass

        ContextCompat = jclass("androidx.core.content.ContextCompat")
        status = ContextCompat.checkSelfPermission(_activity(), permission)
        return int(status) == _PERMISSION_GRANTED

    def request(self, permissions: Iterable[str], on_complete) -> None:
        import toga

        app = toga.App.app
        if app is None:
            # Briefcase's test mode: no Toga app routes the answer back to us.
            raise BluetoothUnauthorized(
                "run the app once and allow Nearby devices before the tests"
            )
        app._impl.request_permissions(list(permissions), on_complete)


def _default_bridge_factory(events: _Events):
    """Build the Java bridge around the activity, with ``events`` as its listener."""
    from java import dynamic_proxy, jclass

    IBleListener = jclass("org.beeware.android.IBleListener")

    class Listener(dynamic_proxy(IBleListener)):
        def onScanResult(self, address, name, rssi, serviceUuids):
            events.scan_result(address, name, rssi, serviceUuids)

        def onConnected(self):
            events.connected()

        def onDisconnected(self, status):
            events.disconnected(status)

        def onServicesDiscovered(self, status):
            events.services_discovered(status)

        def onCharacteristicRead(self, uuid, value, status):
            events.characteristic_read(uuid, value, status)

        def onCharacteristicWrite(self, uuid, status):
            events.characteristic_written(uuid, status)

        def onCharacteristicChanged(self, uuid, value):
            events.characteristic_changed(uuid, value)

        def onDescriptorWrite(self, uuid, status):
            events.descriptor_written(uuid, status)

        def onMtuChanged(self, mtu, status):
            events.mtu_changed(mtu, status)

        def onAdapterStateChanged(self, state):
            events.adapter_state_changed(state)

        def onBondStateChanged(self, address, state, previousState):
            events.bond_state_changed(address, state, previousState)

    BleBridge = jclass("org.beeware.android.BleBridge")
    return BleBridge(_activity(), Listener())


class _Events:
    """The listener's events in Python terms: convert the arguments, then hop onto
    the loop. Called on Android's threads; touches no transport state itself."""

    def __init__(self, transport: AndroidTransport):
        self._transport = transport

    def _post(self, callback, *args) -> None:
        self._transport._loop.call_soon_threadsafe(callback, *args)

    def scan_result(self, address, name, rssi, service_uuids) -> None:
        services = frozenset(UUID(str(u)) for u in (service_uuids or []))
        self._post(
            self._transport._scan_result,
            str(address),
            None if name is None else str(name),
            int(rssi),
            services,
        )

    def connected(self) -> None:
        self._post(self._transport._connection_event, "_connected_now")

    def disconnected(self, status) -> None:
        self._post(self._transport._connection_event, "_disconnected", int(status))

    def services_discovered(self, status) -> None:
        self._post(
            self._transport._connection_event, "_services_discovered", int(status)
        )

    def characteristic_read(self, uuid, value, status) -> None:
        self._post(
            self._transport._connection_event,
            "_characteristic_read",
            UUID(str(uuid)),
            _to_bytes(value),
            int(status),
        )

    def characteristic_written(self, uuid, status) -> None:
        self._post(
            self._transport._connection_event,
            "_characteristic_written",
            UUID(str(uuid)),
            int(status),
        )

    def characteristic_changed(self, uuid, value) -> None:
        self._post(
            self._transport._connection_event,
            "_characteristic_changed",
            UUID(str(uuid)),
            _to_bytes(value),
        )

    def descriptor_written(self, uuid, status) -> None:
        self._post(
            self._transport._connection_event,
            "_descriptor_written",
            UUID(str(uuid)),
            int(status),
        )

    def mtu_changed(self, mtu, status) -> None:
        self._post(
            self._transport._connection_event, "_mtu_changed", int(mtu), int(status)
        )

    def adapter_state_changed(self, state) -> None:
        self._post(self._transport._adapter_state_changed, int(state))

    def bond_state_changed(self, address, state, previous) -> None:
        self._post(
            self._transport._bond_state_changed, str(address), int(state), int(previous)
        )


# --- the transport ----------------------------------------------------------------


class AndroidTransport:
    def __init__(
        self,
        loop: asyncio.AbstractEventLoop,
        *,
        bridge_factory: Callable[[_Events], object] | None = None,
        permissions=None,
    ):
        self._loop = loop
        self._events = _Events(self)
        self._bridge = (bridge_factory or _default_bridge_factory)(self._events)
        self._permissions = permissions or _Permissions()
        self._on_found: Callable[[Device], None] | None = None
        self._names: dict[str, str | None] = {}
        self._connection: AndroidConnection | None = None

    # --- readiness ---

    async def wait_ready(self) -> None:
        if any(not self._permissions.check(p) for p in PERMISSIONS):
            future = self._loop.create_future()

            def complete(permissions, results) -> None:
                results = list(results)
                granted = bool(results) and all(
                    int(result) == _PERMISSION_GRANTED for result in results
                )
                self._loop.call_soon_threadsafe(_resolve, future, granted)

            self._permissions.request(PERMISSIONS, complete)
            if not await future:
                raise BluetoothUnauthorized()
        if not self._bridge.isEnabled():
            raise BluetoothOff()

    # --- scanning ---

    def start_scan(self, on_found: Callable[[Device], None]) -> None:
        # Unfiltered on purpose: a bonded CircuitPython board advertises its name
        # only, with no service UUIDs, so a service filter would never see it.
        self._on_found = on_found
        self._bridge.startScan()

    def stop_scan(self) -> None:
        self._on_found = None
        self._bridge.stopScan()

    # --- connecting ---

    async def connect(self, device: Device, timeout: float) -> AndroidConnection:
        if device.name is not None:
            self._names[device.id] = device.name
        return await self._connect(device.id, timeout)

    async def reconnect(self, device_id: str, timeout: float) -> AndroidConnection:
        return await self._connect(device_id, timeout)

    async def _connect(self, address: str, timeout: float) -> AndroidConnection:
        if self._connection is not None and not self._connection._closed:
            await self._connection.disconnect()
        connection = AndroidConnection(
            self, address, Device(id=address, name=self._names.get(address), rssi=0)
        )
        self._connection = connection
        self._bridge.connect(address)
        try:
            await asyncio.wait_for(asyncio.shield(connection._connected), timeout)
        except TimeoutError:
            connection._abandon()
            raise ConnectTimeout(
                f"no answer from {self._names.get(address) or address} in {timeout:.0f} s"
            ) from None
        try:
            await asyncio.wait_for(connection._setup(), timeout)
        except TimeoutError:
            await connection.disconnect()
            raise ConnectTimeout("service discovery timed out") from None
        except BluetoothError:
            await connection.disconnect()
            raise
        return connection

    # --- events, already on the loop ---

    def _scan_result(
        self, address: str, name: str | None, rssi: int, services: frozenset[UUID]
    ) -> None:
        if name is not None or address not in self._names:
            self._names[address] = name
        if self._on_found is not None:
            self._on_found(Device(id=address, name=name, rssi=rssi, services=services))

    def _connection_event(self, name: str, *args) -> None:
        connection = self._connection
        if connection is not None:
            getattr(connection, name)(*args)

    def _adapter_state_changed(self, state: int) -> None:
        log.info("Bluetooth adapter state is now %d", state)
        if state == _STATE_ON:
            if self._on_found is not None:
                # Android forgets a scan requested while it was off.
                self._bridge.startScan()
            return
        # Below on, the link and anything pending on it are gone.
        connection = self._connection
        if connection is not None:
            connection._handle_disconnect(BluetoothOff("Bluetooth is off"))
        self._names.clear()

    def _bond_state_changed(self, address: str, state: int, previous: int) -> None:
        log.info("bond with %s changed from %d to %d", address, previous, state)


class AndroidConnection:
    def __init__(self, transport: AndroidTransport, address: str, device: Device):
        self._transport = transport
        self._bridge = transport._bridge
        self._loop = transport._loop
        self._address = address
        self.device = device
        self.on_disconnect: Callable[[Exception | None], None] = lambda error: None
        self.max_write_length = _MIN_WRITE_LENGTH
        self._connected: asyncio.Future = self._loop.create_future()
        self._discovery: asyncio.Future | None = None
        self._mtu: asyncio.Future | None = None
        self._bonded_at_connect = False
        self._reads: dict[UUID, asyncio.Future] = {}
        self._writes: dict[UUID, asyncio.Future] = {}
        self._notify_requests: dict[UUID, asyncio.Future] = {}
        self._subscribers: dict[UUID, Callable[[bytes], None]] = {}
        self._close_future: asyncio.Future | None = None
        self._closed = False

    # --- set-up, awaited by the transport right after the link is up ---

    async def _setup(self) -> None:
        self._bonded_at_connect = bool(self._bridge.isBonded(self._address))
        self._discovery = self._loop.create_future()
        if not self._bridge.discoverServices():
            raise BluetoothError("service discovery was refused")
        await self._discovery
        found = {UUID(str(uuid)) for uuid in self._bridge.characteristicUuids()}
        if VERSION_CHARACTERISTIC not in found or TRANSFER_CHARACTERISTIC not in found:
            raise ServiceNotFound("the board does not offer the file transfer service")
        self._mtu = self._loop.create_future()
        if self._bridge.requestMtu(MTU_REQUEST):
            mtu = await self._mtu
            if mtu is not None:
                self.max_write_length = max(_MIN_WRITE_LENGTH, mtu - 3)

    def _abandon(self) -> None:
        """Give up on a connect that never answered: no callback will be reported."""
        self._closed = True
        self._bridge.disconnect()

    # --- events, already on the loop ---

    def _connected_now(self) -> None:
        _resolve(self._connected, None)

    def _services_discovered(self, status: int) -> None:
        if status == _GATT_SUCCESS:
            _resolve(self._discovery, None)
        else:
            _fail(self._discovery, BluetoothError(f"service discovery failed: GATT status {status}"))

    def _mtu_changed(self, mtu: int, status: int) -> None:
        if status != _GATT_SUCCESS:
            log.warning("MTU request failed: GATT status %d", status)
            mtu = None
        if self._mtu is not None:
            _resolve(self._mtu, mtu)

    def _disconnected(self, status: int) -> None:
        error = (
            None
            if status == _GATT_SUCCESS
            else BluetoothError(f"the link closed: GATT status {status}")
        )
        self._handle_disconnect(error)

    def _handle_disconnect(self, error: BluetoothError | None) -> None:
        if self._closed:
            return  # already reported: by Android, by the adapter going off, or by a timeout
        self._closed = True
        if not self._connected.done():
            # The link never came up: the connect attempt fails; nobody listens yet.
            failure = (
                error
                if isinstance(error, BluetoothOff)
                else ConnectTimeout(str(error) if error else "the board closed the link")
            )
            self._connected.set_exception(failure)
            return
        if self._close_future is not None:
            failure = None  # the close was requested
        elif isinstance(error, PairingFailed):
            failure = error  # the bond is gone; say so rather than "disconnected"
        else:
            failure = Disconnected(str(error) if error else "the board disconnected")
        pending = [
            *self._reads.values(),
            *self._writes.values(),
            *self._notify_requests.values(),
            self._discovery,
            self._mtu,
        ]
        for future in pending:
            _fail(future, failure or Disconnected("the connection was closed"))
        self._reads.clear()
        self._writes.clear()
        self._notify_requests.clear()
        if self._close_future is not None:
            _resolve(self._close_future, None)
        self.on_disconnect(failure)

    def _check_open(self) -> None:
        if self._closed:
            raise Disconnected("the board is not connected")
```

The `Connection` interface's `read`, `write`, `subscribe`, and `disconnect`, and the remaining event handlers, arrive in Task 4; this task's tests do not call them.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `cd /Users/kattni/Development/pyscribble && .venv/bin/pytest -q -p no:cacheprovider tests/test_android.py 2>&1 | tail -1`
Expected: `19 passed`.

Run: `cd /Users/kattni/Development/pyscribble && .venv/bin/pytest -q -p no:cacheprovider 2>&1 | tail -1`
Expected: `244 passed, 10 skipped`.

Run: `cd /Users/kattni/Development/pyscribble && .venv/bin/ruff check . && .venv/bin/ruff format --check .`
Expected: clean; format with `.venv/bin/ruff format src tests` if needed and re-run.

- [ ] **Step 5: Commit**

```bash
cd /Users/kattni/Development/pyscribble && git add src/pyscribble/ble/android.py tests/test_android.py && git commit -m "Add the Android transport: permissions, scanning, and connecting over the Java bridge"
```

---

### Task 4: The transport: reads, writes, notifications, disconnects, and the adapter

**Files:**
- Modify: `src/pyscribble/ble/android.py`
- Modify: `tests/test_android.py`

**Interfaces:**
- Consumes: everything Task 3 produced, including the test helpers.
- Produces: `AndroidConnection.read(characteristic) -> bytes`, `write(characteristic, data)`, `subscribe(characteristic, on_notify)`, `disconnect()`, and the handlers `_characteristic_read`, `_characteristic_written`, `_characteristic_changed`, `_descriptor_written`, `_error(status, what)`; the complete transport.

- [ ] **Step 1: Write the failing tests**

In `tests/test_android.py`, add `BondLost`, `Disconnected`, and `PairingFailed` to the `from pyscribble.ble.transport import (...)` block, keeping it sorted, then append:

```python
# --- reads, writes, notifications ------------------------------------------------


async def test_read_returns_the_value():
    transport, bridge, connection = await connected()
    value = await drive(
        connection.read(VERSION_CHARACTERISTIC),
        lambda: bridge.events.characteristic_read(
            str(VERSION_CHARACTERISTIC), b"\x04\x00\x00\x00", 0
        ),
    )
    assert value == b"\x04\x00\x00\x00"
    assert bridge.calls[-1] == ("read", str(VERSION_CHARACTERISTIC))


async def test_read_failure_status_is_a_bluetooth_error():
    transport, bridge, connection = await connected()
    with pytest.raises(BluetoothError, match="GATT status 2"):
        await drive(
            connection.read(VERSION_CHARACTERISTIC),
            lambda: bridge.events.characteristic_read(str(VERSION_CHARACTERISTIC), b"", 2),
        )


async def test_write_splits_at_the_write_length_and_waits_for_each_completion():
    transport, bridge, connection = await connected()
    connection.max_write_length = 4

    def fire():
        bridge.events.characteristic_written(str(TRANSFER_CHARACTERISTIC), 0)

    await drive(connection.write(TRANSFER_CHARACTERISTIC, b"abcdefghij"), fire, fire, fire)
    writes = [call for call in bridge.calls if call[0] == "write"]
    assert writes == [
        ("write", str(TRANSFER_CHARACTERISTIC), b"abcd"),
        ("write", str(TRANSFER_CHARACTERISTIC), b"efgh"),
        ("write", str(TRANSFER_CHARACTERISTIC), b"ij"),
    ]


async def test_the_next_chunk_waits_for_the_previous_completion():
    transport, bridge, connection = await connected()
    connection.max_write_length = 4
    task = asyncio.ensure_future(connection.write(TRANSFER_CHARACTERISTIC, b"abcdefgh"))
    await settle()
    assert [call for call in bridge.calls if call[0] == "write"] == [
        ("write", str(TRANSFER_CHARACTERISTIC), b"abcd")
    ]
    bridge.events.characteristic_written(str(TRANSFER_CHARACTERISTIC), 0)
    await settle()
    assert len([call for call in bridge.calls if call[0] == "write"]) == 2
    bridge.events.characteristic_written(str(TRANSFER_CHARACTERISTIC), 0)
    await task


async def test_write_failure_status_is_a_bluetooth_error():
    transport, bridge, connection = await connected()
    with pytest.raises(BluetoothError, match="GATT status 13"):
        await drive(
            connection.write(TRANSFER_CHARACTERISTIC, b"abc"),
            lambda: bridge.events.characteristic_written(str(TRANSFER_CHARACTERISTIC), 13),
        )


async def test_subscribe_enables_notifications_and_delivers_changes():
    transport, bridge, connection = await connected()
    received = []
    await drive(
        connection.subscribe(TRANSFER_CHARACTERISTIC, received.append),
        lambda: bridge.events.descriptor_written(str(TRANSFER_CHARACTERISTIC), 0),
    )
    assert bridge.calls[-1] == ("setNotify", str(TRANSFER_CHARACTERISTIC), True)
    bridge.events.characteristic_changed(str(TRANSFER_CHARACTERISTIC), b"\x10\x00")
    bridge.events.characteristic_changed(str(TX_CHARACTERISTIC), b"not subscribed")
    await settle()
    assert received == [b"\x10\x00"]


@pytest.mark.parametrize("status", [5, 15, 137])
async def test_pairing_statuses_are_pairing_failed_without_a_bond(status):
    transport, bridge, connection = await connected()
    with pytest.raises(PairingFailed) as info:
        await drive(
            connection.subscribe(TRANSFER_CHARACTERISTIC, lambda data: None),
            lambda: bridge.events.descriptor_written(str(TRANSFER_CHARACTERISTIC), status),
        )
    assert not isinstance(info.value, BondLost)


async def test_pairing_statuses_are_bond_lost_with_a_bond():
    transport, bridge, _ = make()
    bridge.bonded.add(ADDRESS)
    connection = await drive(
        transport.connect(Device(id=ADDRESS, name=None, rssi=0), 1),
        bridge.events.connected,
        lambda: bridge.events.services_discovered(0),
        lambda: bridge.events.mtu_changed(247, 0),
    )
    with pytest.raises(BondLost):
        await drive(
            connection.subscribe(TRANSFER_CHARACTERISTIC, lambda data: None),
            lambda: bridge.events.descriptor_written(str(TRANSFER_CHARACTERISTIC), 15),
        )


async def test_a_refused_operation_raises_instead_of_hanging():
    transport, bridge, connection = await connected()
    bridge.refuse.update({"read", "write", "setNotify"})
    with pytest.raises(BluetoothError, match="refused"):
        await asyncio.wait_for(connection.read(VERSION_CHARACTERISTIC), 1)
    with pytest.raises(BluetoothError, match="refused"):
        await asyncio.wait_for(connection.write(TRANSFER_CHARACTERISTIC, b"x"), 1)
    with pytest.raises(BluetoothError, match="refused"):
        await asyncio.wait_for(
            connection.subscribe(TRANSFER_CHARACTERISTIC, lambda data: None), 1
        )


# --- disconnects and the adapter -------------------------------------------------


async def test_a_drop_fires_on_disconnect_once_and_fails_pending_futures():
    transport, bridge, connection = await connected()
    events = []
    connection.on_disconnect = events.append
    pending = asyncio.ensure_future(connection.read(VERSION_CHARACTERISTIC))
    await settle()
    bridge.events.disconnected(8)
    bridge.events.disconnected(8)
    await settle()
    with pytest.raises(Disconnected):
        await pending
    assert len(events) == 1 and isinstance(events[0], Disconnected)
    with pytest.raises(Disconnected):
        await connection.read(VERSION_CHARACTERISTIC)


async def test_a_requested_disconnect_fires_none():
    transport, bridge, connection = await connected()
    events = []
    connection.on_disconnect = events.append
    await connection.disconnect()  # the fake reports the close on the next turn
    assert events == [None]
    assert bridge.calls[-1] == ("disconnect",)


async def test_disconnect_when_android_has_nothing_to_close_returns_at_once():
    transport, bridge, connection = await connected()
    bridge.connected = False  # the bridge will answer False: no callback is coming
    events = []
    connection.on_disconnect = events.append
    await asyncio.wait_for(connection.disconnect(), 1)
    assert events == [None]


async def test_disconnect_without_a_callback_gives_up_after_the_timeout(monkeypatch):
    import pyscribble.ble.android as module

    monkeypatch.setattr(module, "CONNECT_TIMEOUT", 0.05)
    transport, bridge, connection = await connected()
    bridge.silent_disconnect = True  # Android never reports the close
    events = []
    connection.on_disconnect = events.append
    await connection.disconnect()
    assert events == [None]
    assert connection._closed


async def test_adapter_off_ends_the_connection_once():
    transport, bridge, connection = await connected()
    events = []
    connection.on_disconnect = events.append
    bridge.events.adapter_state_changed(13)  # STATE_TURNING_OFF
    bridge.events.adapter_state_changed(10)  # STATE_OFF
    await settle()
    assert len(events) == 1 and isinstance(events[0], Disconnected)
    assert "Bluetooth is off" in str(events[0])


async def test_adapter_off_fails_a_connect_in_flight():
    transport, bridge, _ = make()
    with pytest.raises(BluetoothOff):
        await drive(
            transport.connect(Device(id=ADDRESS, name=None, rssi=0), 1),
            lambda: bridge.events.adapter_state_changed(10),
        )


async def test_adapter_back_on_reissues_a_requested_scan():
    transport, bridge, _ = make()
    transport.start_scan(lambda device: None)
    bridge.events.adapter_state_changed(10)
    bridge.events.adapter_state_changed(12)
    await settle()
    assert bridge.calls == [("startScan",), ("startScan",)]


async def test_a_second_connect_closes_the_first_link():
    transport, bridge, first = await connected()
    second = await drive(
        transport.connect(Device(id=ADDRESS, name=None, rssi=0), 1),
        bridge.events.connected,
        lambda: bridge.events.services_discovered(0),
        lambda: bridge.events.mtu_changed(247, 0),
    )
    assert first._closed and not second._closed


async def test_bond_state_changes_are_logged(caplog):
    transport, bridge, _ = make()
    with caplog.at_level("INFO", logger="pyscribble.ble.android"):
        bridge.events.bond_state_changed(ADDRESS, 12, 11)
        await settle()
    assert f"bond with {ADDRESS} changed from 11 to 12" in caplog.text
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `cd /Users/kattni/Development/pyscribble && .venv/bin/pytest -q -p no:cacheprovider tests/test_android.py 2>&1 | tail -1`
Expected: 16 failures, each `AttributeError: 'AndroidConnection' object has no attribute 'read'` (or `'write'`, `'subscribe'`, `'disconnect'`), and `test_adapter_off_ends_the_connection_once`, `test_adapter_off_fails_a_connect_in_flight`, `test_adapter_back_on_reissues_a_requested_scan`, `test_bond_state_changes_are_logged` passing already (Task 3 wrote those handlers); 19 earlier tests still pass. Say so in the report: the adapter and bond tests are guards.

- [ ] **Step 3: Complete the connection**

In `src/pyscribble/ble/android.py`, add to `AndroidConnection` after `_abandon`:

```python
    # --- the Connection interface ---

    async def read(self, characteristic: UUID) -> bytes:
        self._check_open()
        future = self._loop.create_future()
        self._reads[characteristic] = future
        if not self._bridge.read(str(characteristic)):
            del self._reads[characteristic]
            raise BluetoothError(f"the read of {characteristic} was refused")
        return await future

    async def write(self, characteristic: UUID, data: bytes) -> None:
        key = str(characteristic)
        for start in range(0, len(data), self.max_write_length):
            chunk = data[start : start + self.max_write_length]
            # Flow control: the next write goes out only after Android reports
            # this one, so write-without-response never overruns the stack.
            self._check_open()
            future = self._loop.create_future()
            self._writes[characteristic] = future
            if not self._bridge.writeNoResponse(key, chunk):
                del self._writes[characteristic]
                raise BluetoothError(f"the write to {characteristic} was refused")
            await future

    async def subscribe(
        self, characteristic: UUID, on_notify: Callable[[bytes], None]
    ) -> None:
        # Pairing: the transfer characteristic is encrypted, so on a first
        # connection this call is where Android shows its pairing dialog. A
        # refusal arrives as a GATT status that _error turns into PairingFailed.
        self._check_open()
        self._subscribers[characteristic] = on_notify
        future = self._loop.create_future()
        self._notify_requests[characteristic] = future
        if not self._bridge.setNotify(str(characteristic), True):
            del self._notify_requests[characteristic]
            del self._subscribers[characteristic]
            raise BluetoothError(f"notifications on {characteristic} were refused")
        await future

    async def disconnect(self) -> None:
        if self._closed:
            return
        if self._close_future is None:
            self._close_future = self._loop.create_future()
            if not self._bridge.disconnect():
                # Nothing to close on Android's side: no callback will come.
                self._handle_disconnect(None)
                return
        try:
            await asyncio.wait_for(asyncio.shield(self._close_future), CONNECT_TIMEOUT)
        except TimeoutError:
            log.warning("no disconnect callback from Android; treating the link as closed")
            self._handle_disconnect(None)
```

and add these event handlers after `_mtu_changed`:

```python
    def _characteristic_read(self, uuid: UUID, value: bytes, status: int) -> None:
        future = self._reads.pop(uuid, None)
        if future is None or future.done():
            return
        if status == _GATT_SUCCESS:
            future.set_result(value)
        else:
            future.set_exception(self._error(status, f"the read of {uuid}"))

    def _characteristic_written(self, uuid: UUID, status: int) -> None:
        future = self._writes.pop(uuid, None)
        if future is None or future.done():
            return
        if status == _GATT_SUCCESS:
            future.set_result(None)
        else:
            future.set_exception(self._error(status, f"the write to {uuid}"))

    def _characteristic_changed(self, uuid: UUID, value: bytes) -> None:
        callback = self._subscribers.get(uuid)
        if callback is not None:
            callback(value)

    def _descriptor_written(self, uuid: UUID, status: int) -> None:
        future = self._notify_requests.pop(uuid, None)
        if future is None or future.done():
            return
        if status == _GATT_SUCCESS:
            future.set_result(None)
        else:
            self._subscribers.pop(uuid, None)
            future.set_exception(self._error(status, f"notifications on {uuid}"))

    def _error(self, status: int, what: str) -> BluetoothError:
        """Map a GATT status onto the transport's errors."""
        if status in _PAIRING_STATUSES:
            text = f"{what}: the pairing step did not complete (GATT status {status})"
            # Bonded here but refused there: the board no longer has the key.
            return BondLost(text) if self._bonded_at_connect else PairingFailed(text)
        return BluetoothError(f"{what} failed: GATT status {status}")
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `cd /Users/kattni/Development/pyscribble && .venv/bin/pytest -q -p no:cacheprovider tests/test_android.py 2>&1 | tail -1`
Expected: `39 passed` (19 from Task 3, 18 new tests of which one is parametrized three ways).

Run: `cd /Users/kattni/Development/pyscribble && .venv/bin/pytest -q -p no:cacheprovider 2>&1 | tail -1`
Expected: `264 passed, 10 skipped`.

Run: `cd /Users/kattni/Development/pyscribble && .venv/bin/ruff check . && .venv/bin/ruff format --check .`
Expected: clean; format if needed and re-run.

- [ ] **Step 5: Commit**

```bash
cd /Users/kattni/Development/pyscribble && git add src/pyscribble/ble/android.py tests/test_android.py && git commit -m "Android transport: reads, writes with flow control, notifications, disconnects, and the adapter going off"
```

---

### Task 5: Wiring, the hardware suite on the phone, the manual checks, and the README

**Files:**
- Modify: `src/pyscribble/app.py`, `tests/conftest.py`, `tests/test_app.py`, `docs/manual-checks.md`, `README.md`

**Interfaces:**
- Consumes: `AndroidTransport` from Task 3; `default_transport` in `src/pyscribble/app.py`; `make_transport` in `tests/conftest.py`.
- Produces: the app's platform switch returning the Android transport; the hardware fixture doing the same on the phone; the Android checklist; the README's Android steps; the owner's phone commands.

- [ ] **Step 1: Write the failing test**

Append to `tests/test_app.py`:

```python
# --- the platform switch ---------------------------------------------------------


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
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `cd /Users/kattni/Development/pyscribble && .venv/bin/pytest -q -p no:cacheprovider tests/test_app.py -k default_transport_picks 2>&1 | tail -3`
Expected: FAIL with `RuntimeError: PyScribBLE has no Bluetooth transport for android yet`.

- [ ] **Step 3: The platform switch and the hardware fixture**

In `src/pyscribble/app.py`, replace:

```python
    if platform in {"macOS", "iOS"}:
        from pyscribble.ble.corebluetooth import CoreBluetoothTransport

        return CoreBluetoothTransport(loop)
    raise RuntimeError(f"PyScribBLE has no Bluetooth transport for {platform} yet")
```

with:

```python
    if platform in {"macOS", "iOS"}:
        from pyscribble.ble.corebluetooth import CoreBluetoothTransport

        return CoreBluetoothTransport(loop)
    if platform == "android":
        from pyscribble.ble.android import AndroidTransport

        return AndroidTransport(loop)
    raise RuntimeError(f"PyScribBLE has no Bluetooth transport for {platform} yet")
```

In `tests/conftest.py`, replace the `factory` inside `make_transport`:

```python
    def factory(loop):
        if kind == "bleak":
            from tools.bleak_probe import BleakTransport

            return BleakTransport()
        from pyscribble.ble.corebluetooth import CoreBluetoothTransport

        return CoreBluetoothTransport(loop)
```

with:

```python
    def factory(loop):
        if kind == "bleak":
            from tools.bleak_probe import BleakTransport

            return BleakTransport()
        import toga.platform

        if toga.platform.current_platform == "android":
            from pyscribble.ble.android import AndroidTransport

            return AndroidTransport(loop)
        from pyscribble.ble.corebluetooth import CoreBluetoothTransport

        return CoreBluetoothTransport(loop)
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `cd /Users/kattni/Development/pyscribble && .venv/bin/pytest -q -p no:cacheprovider 2>&1 | tail -1`
Expected: `265 passed, 10 skipped`.

Run: `cd /Users/kattni/Development/pyscribble && .venv/bin/ruff check . && .venv/bin/ruff format --check .`
Expected: clean.

- [ ] **Step 5: The manual checks and the README**

In `docs/manual-checks.md`, add before `## Dropped connections`:

```markdown
## Android

- [ ] First launch on the phone: Android asks to allow Nearby devices. Deny: the
      connect screen reads the "allow Bluetooth in Settings" sentence with Retry.
      Allow it in Settings, Retry: "Looking for boards…" and the board appears.
- [ ] Tap the board: Android's pairing dialog appears; Pair. The files screen appears
      with code.py first. Open code.py, edit, Save: the status reads "Saved" and the
      board reloads.
- [ ] Press Console after the save: the pane shows the reload banner. The rest of the
      Editing and Console sections apply unchanged.
- [ ] Turn Bluetooth off in Quick Settings: the connect screen reads "Turn on
      Bluetooth". Turn it on, Retry: the board reconnects without pairing again.
- [ ] Forget the board in the phone's Bluetooth settings while connected, then Retry:
      the lost-bond sentence appears; pair again and the files screen returns.
```

In `README.md`, add after the `## Run` section's text and before `## Test`:

````markdown
## Android

The app targets Android 12 and later. The build needs the console widget as a wheel
and uses the vendored Briefcase template under `android/template/`, which carries
the Java bridge for Bluetooth:

```console
(cd packages/toga-console && uv build)
.venv/bin/briefcase run android -d <device serial>
```

`adb devices` lists the serial of a phone connected with USB debugging on. The
hardware tests run on the phone with the same board the Mac uses:

```console
.venv/bin/briefcase run android --test -d <device serial> -- -m hardware --board CIRCUITPY5919
```
````

- [ ] **Step 6: Commit**

```bash
cd /Users/kattni/Development/pyscribble && git add src/pyscribble/app.py tests/conftest.py tests/test_app.py docs/manual-checks.md README.md && git commit -m "Pick the Android transport on Android, run the hardware suite on the phone, and add the Android checks"
```

- [ ] **Step 7: The owner's phone steps (not a gate for this plan)**

From Terminal, with the Galaxy S24 Ultra on USB with debugging enabled, in this order:

1. `cd /Users/kattni/Development/pyscribble && .venv/bin/briefcase run android -d <serial>`: the app installs and starts; work through the Android section of `docs/manual-checks.md`. The first run grants Nearby devices, which the test run below needs.
2. `.venv/bin/briefcase run android --test -d <serial> -- -m hardware --board CIRCUITPY5919`: expect `10 passed` in the streamed log and Briefcase's `Test suite passed!`.
3. If a bridge call misbehaves on the phone, the log line to look for is Briefcase's streamed Python traceback; `adb logcat -s BleBridge` shows the bridge's own warnings (scan failures).

---

## Done when

The five tasks are committed on `android-transport`; the suite is at `281 passed, 10 skipped` (see the execution notes); lint is clean; `briefcase build android` compiles the bridge; and the owner's phone steps are recorded as theirs, with the first `briefcase run android` and the hardware run on the phone still to do.

## Execution notes (2026-10-09)

Executed inline with a fresh reviewer per task and a whole-plan review at the end. The code deviates from the task text in these places, each ruled during execution:

- **Task 1.** Briefcase merges `requires` across tables, so the console widget moved out of the base table into the macOS and iOS tables as the path and stays a wheel for Android.
- **Task 2.** Two fix rounds: the receiver is registered exported (the bond broadcast comes from the Bluetooth app); `connect` returns false for a refused request; `disconnect` closes a GATT whose connect never completed and returns false; the GATT field is handled under a lock with events from a replaced GATT dropped; every listener call is caught; `close()` and `onScanFailed(int)` added; API 33 value-carrying writes; the version comments name Android 12L.
- **Task 3.** `disconnect()` moved in from Task 4 (the brief's `_connect` needed it); a refused connect raises at once; `max_write_length` is capped at 512; a scan failure is logged; `close()` releases the bridge; a cancelled connect abandons the attempt; `_to_bytes(None)` is empty bytes; the threading test runs the loop in debug mode so only a thread-safe post passes. Counts from here on are +7.
- **Task 4.** Every read, write chunk, and subscribe holds one `asyncio.Lock` per connection; a null-value read failure is pinned end to end. +2.
- **Task 5.** `tests/pyscribble.py` gains `main()`: pytest on a worker thread on Android, with `-o asyncio_mode=auto` since the phone bundles no pyproject.toml; the hardware fixture releases the transport after any set-up failure and, after the final review, scans once per session; the checklist's lost-bond step has the board forget its bond while the phone keeps it; the README says `briefcase run android -r`.
- **Final fix wave.** Bluetooth off at connect or during set-up raises `BluetoothOff`; a drop before the link is up abandons the attempt; a bond Android drops under a live link is reported as `BondLost`. The suite ends at `281 passed, 10 skipped`.
- **Polish (2026-10-09, after the plan).** Every deferred review finding was taken, in five batches with a fresh reviewer each and a whole-range review at the end: docs and packaging (the per-platform `requires` comment, VENDORED.md's commit and refresh recipe, ruff's exclusion of the template, verbatim checklist quotes, one bond-erasure procedure); the Java bridge (attempt-numbered events, a boolean `startScan`, `connect` re-checking `closed` and a malformed address) with the fake mirroring its pending-attempt disconnect; the transport (`close()` ending the Python side, the `_resolve` guard, address validation, a pending-attempt `disconnect()` returning when the report lands, a cancelled operation's late answer kept from the next one, set-up futures created on acceptance); test pins for every path the reviews named; the phone entry's failure marker; and the Mac transport's matching cancellation and power-off gaps; the batch reviews' and the whole-range review's follow-ups were taken too. A change under `android/template/` needs the Android project re-created (`rm -rf build/pyscribble/android`), since Briefcase renders the template only on create. The suite ends at `315 passed, 10 skipped`.
