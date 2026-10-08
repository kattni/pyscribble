"""The CircuitPython service: the board's serial console over BLE.

The UUIDs come from CircuitPython's ``supervisor/shared/bluetooth/serial.c`` on its
base UUID ``ADAF0000-4369-7263-7569-74507974686E``. TX carries the console output as
notifications of up to 512 bytes, and only while a client is subscribed. RX takes
input, which this app does not send yet. The version characteristic holds the
CircuitPython version string and needs no pairing to read.
"""

from __future__ import annotations

from uuid import UUID

SERVICE_UUID = UUID("adaf0001-4369-7263-7569-74507974686e")
RX_CHARACTERISTIC = UUID("adaf0002-4369-7263-7569-74507974686e")
TX_CHARACTERISTIC = UUID("adaf0003-4369-7263-7569-74507974686e")
VERSION_CHARACTERISTIC = UUID("adaf0100-4369-7263-7569-74507974686e")
