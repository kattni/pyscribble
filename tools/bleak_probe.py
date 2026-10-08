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

SCAN_TIMEOUT = 15.0


class BleakTransport:
    def __init__(self):
        self._scanner: BleakScanner | None = None
        self._tasks: set[asyncio.Task] = set()
        self._devices: dict[str, object] = {}

    async def wait_ready(self) -> None:
        return  # bleak raises from start_scan or connect if the adapter is unusable

    def start_scan(self, on_found: Callable[[Device], None]) -> None:
        def detected(ble_device, advertisement):
            self._devices[ble_device.address] = ble_device
            on_found(
                Device(
                    id=ble_device.address,
                    name=advertisement.local_name or ble_device.name,
                    rssi=advertisement.rssi,
                    services=frozenset(UUID(u) for u in advertisement.service_uuids),
                )
            )

        self._scanner = BleakScanner(
            detected
        )  # unfiltered: a bonded board advertises no services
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

    def _check_connected(self) -> None:
        # After a drop, bleak clears its services and raises a generic error from
        # every call; the transport contract wants Disconnected.
        if self._client is None or not self._client.is_connected:
            raise Disconnected("the board is not connected")

    async def read(self, characteristic: UUID) -> bytes:
        self._check_connected()
        try:
            return bytes(await self._client.read_gatt_char(str(characteristic)))
        except BleakError as exc:
            raise _translate(exc) from exc

    async def write(self, characteristic: UUID, data: bytes) -> None:
        for start in range(0, len(data), self.max_write_length):
            chunk = data[start : start + self.max_write_length]
            self._check_connected()
            try:
                await self._client.write_gatt_char(
                    str(characteristic), chunk, response=False
                )
            except BleakError as exc:
                raise _translate(exc) from exc

    async def subscribe(
        self, characteristic: UUID, on_notify: Callable[[bytes], None]
    ) -> None:
        self._check_connected()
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

    transport.start_scan(on_found)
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
