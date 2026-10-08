"""Every sentence the user can read, in one place, in the spec's words."""

from __future__ import annotations

import textwrap

from pyscribble.ble.transport import (
    BluetoothError,
    BluetoothOff,
    BluetoothUnauthorized,
    BondLost,
    ConnectTimeout,
    Disconnected,
    PairingFailed,
    ServiceNotFound,
)
from pyscribble.constants import LABEL_WRAP_COLUMNS
from pyscribble.protocol.client import (
    FileNotFound,
    FileTransferError,
    ProtocolError,
    ReadOnlyFilesystem,
    TransferTimeout,
    UnsupportedVersion,
)
from pyscribble.session import DroppedConnection, NotTextFile

BLUETOOTH_OFF = "Turn on Bluetooth to find your board."
BLUETOOTH_UNAUTHORIZED = "Allow Bluetooth for PyScribBLE in System Settings."
CONNECT_FAILED = "Couldn't connect. Move closer and try again."
PAIRING_FAILED = (
    "Pairing didn't finish. Press reset on the board, wait for the fast blue blink, "
    "press reset again, then retry."
)
BOND_LOST = (
    "This device remembers an old pairing with the board. Forget the board in "
    "Bluetooth settings, put it into pairing mode, then tap it again."
)
OLD_FIRMWARE = "Update CircuitPython on your board to use PyScribBLE."
READ_ONLY = (
    "The board is read-only right now. If your code calls storage.remount, remove it. "
    "Otherwise press reset and try again."
)
SOMETHING_WRONG = "Something went wrong talking to the board."
DISCONNECTED_CHANGES_KEPT = "Disconnected, changes kept"
LOOKING = "Looking for boards…"
TAP_TO_CONNECT = "Tap your board to connect."
NO_BOARDS_YET = "No boards found yet. Put your board into pairing mode:"
CONNECTING = "Connecting…"
PAIRING = "If asked, accept the pairing request."
PAIRING_INSTRUCTIONS = (
    "Press reset on the board. After the startup blinks, when the light blinks blue "
    "quickly, press reset again. Keep the board close."
)

CONSOLE = "Console"
CONSOLE_NEW = "Console •"
HIDE_CONSOLE = "Hide console"
CONSOLE_TITLE = "Console"
CLEAR = "Clear"
CONSOLE_PLACEHOLDER = "Nothing from the board yet."
CONNECTION_LOST_MARKER = "Connection lost."
RECONNECTED_MARKER = "Reconnected."

KNOWN_ERRORS = (BluetoothError, FileTransferError, NotTextFile, DroppedConnection)


def lost(name: str) -> str:
    return f"Connection to {name} was lost. Your changes are kept."


def missing(name: str) -> str:
    return f"{name} is no longer on the board."


def not_text(name: str) -> str:
    return f"{name} isn't a text file."


def reconnecting(name: str) -> str:
    return f"Reconnecting to {name}…"


def wrap(text: str) -> str:
    """Break a sentence into lines that fit a phone-width window.

    Toga's macOS label never wraps on its own: it widens the window to fit one line.
    The words stay verbatim; only line breaks are added.
    """
    return "\n".join(
        textwrap.fill(
            line, LABEL_WRAP_COLUMNS, break_long_words=False, break_on_hyphens=False
        )
        if line
        else ""
        for line in text.split("\n")
    )


def is_known(exc: BaseException) -> bool:
    """True for errors the spec's table names. Anything else gets an error dialog."""
    return isinstance(exc, KNOWN_ERRORS)


def describe(exc: BaseException, *, name: str = "") -> str:
    """The sentence for an error. Anything unexpected shows its own message."""
    match exc:
        case BluetoothOff():
            return BLUETOOTH_OFF
        case BluetoothUnauthorized():
            return BLUETOOTH_UNAUTHORIZED
        case BondLost():
            return BOND_LOST
        case PairingFailed():
            return PAIRING_FAILED
        case ConnectTimeout():
            return CONNECT_FAILED
        case ServiceNotFound():
            return OLD_FIRMWARE
        case UnsupportedVersion():
            return OLD_FIRMWARE
        case ReadOnlyFilesystem():
            return READ_ONLY
        case FileNotFound():
            return missing(name)
        case NotTextFile():
            return not_text(exc.name)
        case DroppedConnection():
            return lost(exc.name)
        case Disconnected():
            return DISCONNECTED_CHANGES_KEPT
        case TransferTimeout() | ProtocolError():
            return SOMETHING_WRONG
        case BluetoothError():
            return CONNECT_FAILED
        case FileTransferError():
            return SOMETHING_WRONG
    return str(exc) or type(exc).__name__
