"""Every tunable number, in one place.

These are the spec's starting values, not promises. Tune them here and nowhere else.
"""

READ_CHUNK_SIZE = 490
"""Bytes requested per read packet.

The board's transfer characteristic is a packet buffer with a 512-byte maximum
packet, and a reply larger than that loses its tail (measured on CircuitPython
10.3.1: a 512-byte chunk arrived as 16 + 496 bytes and then nothing). The chunk
plus the 16-byte read header must fit in 512; 490 is what Adafruit's own client uses.
"""

PACKET_TIMEOUT = 10.0
"""Seconds for one packet exchange on the transfer characteristic."""

PAIRING_TIMEOUT = 60.0
"""Seconds for the client's start step, which may wait on the system pairing prompt."""

CONNECT_TIMEOUT = 15.0
"""Seconds for a connect attempt the user asked for."""

RECONNECT_TIMEOUT = 10.0
"""Seconds for the quiet reconnect on launch and after a dropped connection."""

SCAN_HINT_SECONDS = 10.0
"""Seconds of scanning with no board before the pairing instructions take over."""

IDLE_AUTOSAVE_SECONDS = 60.0
"""Seconds of no typing, with unsaved changes, before the session saves on its own."""

WINDOW_SIZE = (400, 760)
"""The macOS window, phone-shaped, so the Mac shows the mobile layout."""

LABEL_WRAP_COLUMNS = 46
"""Where long sentences in labels wrap. Toga's macOS label widens the window to fit a single line."""

EDITOR_FLEX = 3
"""The code editor's share of the editor screen when the console pane is shown."""

CONSOLE_FLEX = 2
"""The console pane's share: about twelve monospace lines on a phone."""
