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
        from pyscribble.ble.corebluetooth import CoreBluetoothTransport

        return CoreBluetoothTransport(loop)

    return factory
