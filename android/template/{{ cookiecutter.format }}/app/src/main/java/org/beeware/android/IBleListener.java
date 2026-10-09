package org.beeware.android;

/**
 * Every Bluetooth Low Energy event BleBridge forwards. Python implements this
 * interface with a Chaquopy dynamic proxy; methods are called on whichever
 * thread Android raises the event on, so the implementation must not touch
 * shared state before hopping onto its own event loop.
 *
 * Every GATT event carries the number of the connect attempt it belongs to,
 * the value connect() returned for that link. An event from an earlier attempt
 * can still be on its way when a new attempt starts; the listener drops it by
 * number instead of mistaking it for news about the new link.
 *
 * On Android 12 and 12L (API 31 and 32) a failed read may carry a null or stale value.
 */
public interface IBleListener {
    void onScanResult(String address, String name, int rssi, String[] serviceUuids);
    void onScanFailed(int errorCode);
    void onConnected(int attempt);
    void onDisconnected(int attempt, int status);
    void onServicesDiscovered(int attempt, int status);
    void onCharacteristicRead(int attempt, String uuid, byte[] value, int status);
    void onCharacteristicWrite(int attempt, String uuid, int status);
    void onCharacteristicChanged(int attempt, String uuid, byte[] value);
    void onDescriptorWrite(int attempt, String uuid, int status);
    void onMtuChanged(int attempt, int mtu, int status);
    void onAdapterStateChanged(int state);
    void onBondStateChanged(String address, int state, int previousState);
}
