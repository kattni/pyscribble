"""The hardware suite's board lookup: one scan per session, then reconnects.

Android blocks an app's sixth scan start within 30 seconds, so a fixture that
scanned on every test would fail from the sixth test on.
"""

import asyncio

from pyscribble.ble.transport import Device
from tests.hardware.test_board import KNOWN_BOARDS, locate_board


class FakeTransport:
    def __init__(self):
        self.calls = []
        self.device = Device(id="DE:64:38:40:59:19", name="CIRCUITPY5919", rssi=-60)

    def start_scan(self, on_found):
        self.calls.append("scan")
        asyncio.get_running_loop().call_soon(on_found, self.device)

    def stop_scan(self):
        self.calls.append("stop")


async def test_the_board_is_scanned_for_once_and_remembered():
    KNOWN_BOARDS.pop("CIRCUITPY5919", None)
    transport = FakeTransport()
    first = await locate_board(transport, "CIRCUITPY5919")
    second = await locate_board(transport, "CIRCUITPY5919")
    assert first == second == transport.device
    assert transport.calls == ["scan", "stop"]
    KNOWN_BOARDS.pop("CIRCUITPY5919", None)
