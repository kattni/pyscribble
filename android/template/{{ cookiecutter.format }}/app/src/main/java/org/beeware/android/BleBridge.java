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
