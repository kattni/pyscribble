package org.beeware.android;

/**
 * Every Bluetooth Low Energy event BleBridge forwards. Python implements this
 * interface with a Chaquopy dynamic proxy; methods are called on whichever
 * thread Android raises the event on, so the implementation must not touch
 * shared state before hopping onto its own event loop.
 *
 * On Android 12 and 12L (API 31 and 32) a failed read may carry a null or stale value.
 */
public interface IBleListener {
    void onScanResult(String address, String name, int rssi, String[] serviceUuids);
    void onScanFailed(int errorCode);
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
