"""Test configuration.

Toga's dummy backend is selected before toga is imported anywhere. The hardware
tests are skipped unless ``--board NAME`` names a bonded CircuitPython board.
"""

import os

os.environ.setdefault("TOGA_BACKEND", "toga_dummy")

import pytest  # noqa: E402


def pytest_addoption(parser):
    parser.addoption(
        "--board",
        action="store",
        default=None,
        metavar="NAME",
        help="advertised name of a bonded CircuitPython board; enables the hardware tests",
    )
    parser.addoption(
        "--transport",
        action="store",
        default="corebluetooth",
        choices=["corebluetooth", "bleak"],
        help="which transport the hardware tests drive (bleak is the dev-only probe)",
    )


def pytest_collection_modifyitems(config, items):
    if config.getoption("--board"):
        return
    skip = pytest.mark.skip(reason="hardware tests need --board NAME")
    for item in items:
        if "hardware" in item.keywords:
            item.add_marker(skip)


@pytest.fixture
def board_name(request):
    return request.config.getoption("--board")


@pytest.fixture
def make_transport(request):
    """A factory taking the running loop and returning the transport under test."""
    kind = request.config.getoption("--transport")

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

    return factory


import asyncio  # noqa: E402


@pytest.fixture
def board_files():
    return {
        "/code.py": b"print('hi')\n",
        "/boot.py": b"# boot\n",
        "/settings.toml": b'CIRCUITPY_BLE_NAME="CIRCUITPY"\n',
        "/boot_out.txt": b"Adafruit CircuitPython 10.0.0\n",
        "/latin1.py": b"# caf\xe9\n",
        "/lib/neopixel.mpy": b"\x00",
    }


@pytest.fixture
def make_app(tmp_path, board_files):
    """Build the real app on the dummy backend around a fake board."""
    from pyscribble.app import PyScribBLE
    from pyscribble.ble.fake import FakeBoard, FakeTransport

    def factory(board=None, **board_kwargs):
        board = board or FakeBoard(board_files, **board_kwargs)
        app = PyScribBLE(
            "PyScribBLE",
            "com.kattni.pyscribble",
            transport_factory=lambda loop: FakeTransport(board),
            preferences_path=tmp_path / "last_board.json",
            logs_path=tmp_path / "logs",
        )
        app.main_window._impl.dialog_responses = {}
        return board, app

    return factory


async def settle(turns=10):
    for _ in range(turns):
        await asyncio.sleep(0)


@pytest.fixture
def settled():
    return settle
