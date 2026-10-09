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
import android.bluetooth.BluetoothStatusCodes;
import android.bluetooth.le.BluetoothLeScanner;
import android.bluetooth.le.ScanCallback;
import android.bluetooth.le.ScanRecord;
import android.bluetooth.le.ScanResult;
import android.bluetooth.le.ScanSettings;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.os.Build;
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
 *
 * Threads: Python calls the public methods on its event loop thread; scan
 * results and broadcasts arrive on the main thread; GATT callbacks arrive on
 * binder threads. The one GATT reference is therefore volatile, read once per
 * method, and swapped or cleared under a lock. Every listener call is caught,
 * because an exception thrown on the main thread would end the app.
 *
 * Attempts: each connect() numbers its GATT, and every GATT event carries that
 * number. A callback decides under the lock whether its GATT is still the
 * current one and which number it has; the delivery itself happens outside the
 * lock, so an event can still be in flight when a new attempt starts, and the
 * number lets Python tell the two apart.
 */
public class BleBridge {
    private static final String TAG = "BleBridge";
    private static final UUID CLIENT_CONFIG =
        UUID.fromString("00002902-0000-1000-8000-00805f9b34fb");

    private final Context context;
    private final IBleListener listener;
    private final BluetoothAdapter adapter;
    private final Object lock = new Object();
    private volatile BluetoothGatt gatt;
    private volatile boolean connectedSeen;
    private int attempt;  // the number of the GATT in `gatt`; guarded by `lock`
    private boolean closed;

    private void deliver(Runnable event) {
        try {
            event.run();
        } catch (Throwable t) {
            Log.e(TAG, "the listener failed", t);
        }
    }

    /** The attempt number of a callback's GATT, or 0 when this bridge no longer owns it. */
    private int attemptOf(BluetoothGatt g) {
        synchronized (lock) {
            return g == gatt ? attempt : 0;
        }
    }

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
            deliver(() -> listener.onScanFailed(errorCode));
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
            String address = result.getDevice().getAddress();
            int rssi = result.getRssi();
            String[] serviceUuids = uuids.toArray(new String[0]);
            deliver(() -> listener.onScanResult(address, name, rssi, serviceUuids));
        }
    };

    private final BluetoothGattCallback gattCallback = new BluetoothGattCallback() {
        @Override
        public void onConnectionStateChange(BluetoothGatt g, int status, int newState) {
            if (newState == BluetoothProfile.STATE_CONNECTED) {
                int id;
                synchronized (lock) {
                    if (g != gatt) {
                        // A GATT this bridge let go: replaced by connect(), or
                        // closed by disconnect() or close().
                        return;
                    }
                    connectedSeen = true;
                    id = attempt;
                }
                deliver(() -> listener.onConnected(id));
            } else if (newState == BluetoothProfile.STATE_DISCONNECTED) {
                int id;
                synchronized (lock) {
                    id = g == gatt ? attempt : 0;
                    if (id != 0) {
                        gatt = null;
                        connectedSeen = false;
                    }
                }
                g.close();  // on every disconnect, so client registrations never leak
                if (id != 0) {
                    deliver(() -> listener.onDisconnected(id, status));
                }
            }
        }

        @Override
        public void onServicesDiscovered(BluetoothGatt g, int status) {
            int id = attemptOf(g);
            if (id == 0) {
                return;
            }
            deliver(() -> listener.onServicesDiscovered(id, status));
        }

        // Android 12 and 12L (API 31 and 32) call the forms without the value;
        // Android 13 and later (API 33+) call only the forms with it. Neither
        // override calls super, so every value arrives exactly once.
        @Override
        public void onCharacteristicRead(
                BluetoothGatt g, BluetoothGattCharacteristic c, int status) {
            int id = attemptOf(g);
            if (id == 0) {
                return;
            }
            String uuid = c.getUuid().toString();
            byte[] value = c.getValue();
            deliver(() -> listener.onCharacteristicRead(id, uuid, value, status));
        }

        @Override
        public void onCharacteristicRead(
                BluetoothGatt g, BluetoothGattCharacteristic c, byte[] value, int status) {
            int id = attemptOf(g);
            if (id == 0) {
                return;
            }
            String uuid = c.getUuid().toString();
            deliver(() -> listener.onCharacteristicRead(id, uuid, value, status));
        }

        @Override
        public void onCharacteristicWrite(
                BluetoothGatt g, BluetoothGattCharacteristic c, int status) {
            int id = attemptOf(g);
            if (id == 0) {
                return;
            }
            String uuid = c.getUuid().toString();
            deliver(() -> listener.onCharacteristicWrite(id, uuid, status));
        }

        @Override
        public void onCharacteristicChanged(BluetoothGatt g, BluetoothGattCharacteristic c) {
            int id = attemptOf(g);
            if (id == 0) {
                return;
            }
            String uuid = c.getUuid().toString();
            byte[] value = c.getValue();
            deliver(() -> listener.onCharacteristicChanged(id, uuid, value));
        }

        @Override
        public void onCharacteristicChanged(
                BluetoothGatt g, BluetoothGattCharacteristic c, byte[] value) {
            int id = attemptOf(g);
            if (id == 0) {
                return;
            }
            String uuid = c.getUuid().toString();
            deliver(() -> listener.onCharacteristicChanged(id, uuid, value));
        }

        @Override
        public void onDescriptorWrite(BluetoothGatt g, BluetoothGattDescriptor d, int status) {
            int id = attemptOf(g);
            if (id == 0) {
                return;
            }
            String uuid = d.getCharacteristic().getUuid().toString();
            deliver(() -> listener.onDescriptorWrite(id, uuid, status));
        }

        @Override
        public void onMtuChanged(BluetoothGatt g, int mtu, int status) {
            int id = attemptOf(g);
            if (id == 0) {
                return;
            }
            deliver(() -> listener.onMtuChanged(id, mtu, status));
        }
    };

    private final BroadcastReceiver receiver = new BroadcastReceiver() {
        @Override
        public void onReceive(Context c, Intent intent) {
            String action = intent.getAction();
            if (BluetoothAdapter.ACTION_STATE_CHANGED.equals(action)) {
                int state = intent.getIntExtra(BluetoothAdapter.EXTRA_STATE, BluetoothAdapter.ERROR);
                deliver(() -> listener.onAdapterStateChanged(state));
            } else if (BluetoothDevice.ACTION_BOND_STATE_CHANGED.equals(action)) {
                BluetoothDevice device = intent.getParcelableExtra(BluetoothDevice.EXTRA_DEVICE);
                String address = device == null ? "" : device.getAddress();
                int state = intent.getIntExtra(BluetoothDevice.EXTRA_BOND_STATE, BluetoothDevice.ERROR);
                int previous = intent.getIntExtra(
                    BluetoothDevice.EXTRA_PREVIOUS_BOND_STATE, BluetoothDevice.ERROR);
                deliver(() -> listener.onBondStateChanged(address, state, previous));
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
        // Both are protected broadcasts only the platform can send. The bond
        // broadcast comes from the Bluetooth app, not the system process, so a
        // non-exported receiver would never hear it; exporting exposes nothing.
        ContextCompat.registerReceiver(
            this.context, receiver, filter, ContextCompat.RECEIVER_EXPORTED);
    }

    public boolean isEnabled() {
        return adapter != null && adapter.isEnabled();
    }

    /**
     * Start an unfiltered scan; false when nothing was started: the bridge is
     * closed, or Bluetooth is off, in which case Android has no scanner to offer
     * and the adapter-state broadcast says when it is back.
     */
    public boolean startScan() {
        BluetoothLeScanner scanner = adapter == null ? null : adapter.getBluetoothLeScanner();
        if (scanner == null) {
            return false;
        }
        ScanSettings settings = new ScanSettings.Builder()
            .setScanMode(ScanSettings.SCAN_MODE_LOW_LATENCY)
            .build();
        // Checked and started under the lock, like connect(), so a close() cannot
        // slip between the check and the start and leave a scan feeding a dead bridge.
        synchronized (lock) {
            if (closed) {
                return false;
            }
            try {
                scanner.startScan(null, settings, scanCallback);
            } catch (IllegalStateException e) {
                Log.w(TAG, "starting the scan failed", e);  // the adapter went off meanwhile
                return false;
            }
        }
        return true;
    }

    public void stopScan() {
        BluetoothLeScanner scanner = adapter == null ? null : adapter.getBluetoothLeScanner();
        if (scanner == null) {
            return;
        }
        try {
            scanner.stopScan(scanCallback);
        } catch (IllegalStateException e) {
            Log.w(TAG, "stopping the scan failed", e);  // the adapter went off meanwhile
        }
    }

    /**
     * Start connecting. Returns the attempt's number, which every event about
     * this link will carry, or 0 when nothing was started: a null adapter, a
     * malformed address, a null GATT, or a closed bridge. After 0 no callback
     * follows. A GATT already open is disconnected and closed first.
     */
    public int connect(String address) {
        if (adapter == null) {
            return 0;
        }
        BluetoothDevice device;
        try {
            device = adapter.getRemoteDevice(address);
        } catch (IllegalArgumentException e) {
            Log.w(TAG, "not a Bluetooth address: " + address);
            return 0;
        }
        BluetoothGatt previous;
        synchronized (lock) {
            if (closed) {
                return 0;
            }
            previous = gatt;
            gatt = null;
            connectedSeen = false;
        }
        if (previous != null) {
            previous.disconnect();
            previous.close();
        }
        // Created and published under the lock, so a callback arriving on a binder
        // thread before the field is set waits for it instead of being dropped.
        // Nothing under the lock waits on a callback, so this cannot deadlock.
        synchronized (lock) {
            if (closed) {
                return 0;  // close() ran while the previous GATT was being let go
            }
            attempt += 1;
            gatt = device.connectGatt(
                context, false, gattCallback, BluetoothDevice.TRANSPORT_LE);
            return gatt == null ? 0 : attempt;
        }
    }

    /**
     * Ask Android to drop the link; true when a disconnected callback will follow
     * and is worth waiting for. False when there is nothing to wait for: nothing is
     * connected, or the connect never completed (Android sends no callback for a
     * cancelled pending connect, so that GATT is closed here). A report already on
     * its way when the GATT was let go can still arrive after a false; the listener
     * drops it.
     */
    public boolean disconnect() {
        BluetoothGatt g;
        boolean pending;
        synchronized (lock) {
            g = gatt;
            if (g == null) {
                return false;
            }
            pending = !connectedSeen;
            if (pending) {
                gatt = null;
            }
        }
        if (pending) {
            g.disconnect();
            g.close();
            return false;
        }
        g.disconnect();
        return true;
    }

    /** Release everything: the scan, the GATT, and the receiver. The bridge is dead afterwards. */
    public void close() {
        BluetoothGatt g;
        synchronized (lock) {
            if (closed) {
                return;
            }
            closed = true;
            g = gatt;
            gatt = null;
            connectedSeen = false;
        }
        try {
            stopScan();  // handles the adapter having left STATE_ON meanwhile
        } catch (RuntimeException e) {
            Log.w(TAG, "stopping the scan failed", e);  // anything else: still release the rest
        } finally {
            try {
                if (g != null) {
                    g.disconnect();
                    g.close();
                }
            } finally {
                try {
                    context.unregisterReceiver(receiver);
                } catch (IllegalArgumentException ignored) {
                    // never registered, or already gone
                }
            }
        }
    }

    public boolean discoverServices() {
        BluetoothGatt g = gatt;
        return g != null && g.discoverServices();
    }

    public String[] characteristicUuids() {
        List<String> uuids = new ArrayList<>();
        BluetoothGatt g = gatt;
        if (g != null) {
            for (BluetoothGattService service : g.getServices()) {
                for (BluetoothGattCharacteristic c : service.getCharacteristics()) {
                    uuids.add(c.getUuid().toString());
                }
            }
        }
        return uuids.toArray(new String[0]);
    }

    public boolean requestMtu(int mtu) {
        BluetoothGatt g = gatt;
        return g != null && g.requestMtu(mtu);
    }

    public boolean read(String uuid) {
        BluetoothGatt g = gatt;
        BluetoothGattCharacteristic c = find(g, uuid);
        return c != null && g.readCharacteristic(c);
    }

    public boolean writeNoResponse(String uuid, byte[] value) {
        BluetoothGatt g = gatt;
        BluetoothGattCharacteristic c = find(g, uuid);
        if (c == null) {
            return false;
        }
        if (Build.VERSION.SDK_INT >= 33) {
            // The value travels with the call, so a notification landing on the
            // same characteristic cannot replace it on the way out.
            return g.writeCharacteristic(
                c, value, BluetoothGattCharacteristic.WRITE_TYPE_NO_RESPONSE)
                == BluetoothStatusCodes.SUCCESS;
        }
        c.setWriteType(BluetoothGattCharacteristic.WRITE_TYPE_NO_RESPONSE);
        c.setValue(value);
        return g.writeCharacteristic(c);
    }

    public boolean setNotify(String uuid, boolean enabled) {
        BluetoothGatt g = gatt;
        BluetoothGattCharacteristic c = find(g, uuid);
        if (c == null || !g.setCharacteristicNotification(c, enabled)) {
            return false;
        }
        BluetoothGattDescriptor d = c.getDescriptor(CLIENT_CONFIG);
        if (d == null) {
            return false;
        }
        byte[] value = enabled
            ? BluetoothGattDescriptor.ENABLE_NOTIFICATION_VALUE
            : BluetoothGattDescriptor.DISABLE_NOTIFICATION_VALUE;
        if (Build.VERSION.SDK_INT >= 33) {
            return g.writeDescriptor(d, value) == BluetoothStatusCodes.SUCCESS;
        }
        d.setValue(value);
        return g.writeDescriptor(d);
    }

    public boolean isBonded(String address) {
        return adapter != null
            && adapter.getRemoteDevice(address).getBondState() == BluetoothDevice.BOND_BONDED;
    }

    private BluetoothGattCharacteristic find(BluetoothGatt g, String uuid) {
        if (g == null) {
            return null;
        }
        UUID target = UUID.fromString(uuid);
        for (BluetoothGattService service : g.getServices()) {
            BluetoothGattCharacteristic c = service.getCharacteristic(target);
            if (c != null) {
                return c;
            }
        }
        return null;
    }
}
