"""The console pane: the board's serial output, summoned under the editor.

One Console widget lives for the whole app, so the scrollback survives a change of
file and a reconnect. The pane is hidden until its toggle is pressed; output that
arrives while it is hidden puts a dot on the toggle.
"""

from __future__ import annotations

import asyncio

import toga
from toga.constants import COLUMN, ROW
from toga.style.pack import NONE, PACK

from pyscribble.constants import CONSOLE_FLEX
from pyscribble.session import BoardSession, SessionState
from pyscribble.ui import messages
from toga_console import Console, Style

BOARD_STREAM = "board"
APP_STREAM = "app"


class ConsolePane:
    def __init__(self, session: BoardSession):
        self.session = session
        self.console = Console(
            flex=1,
            placeholder=messages.CONSOLE_PLACEHOLDER,
            styles={APP_STREAM: Style(color="gray")},
            on_change=self.on_output,
        )
        self.toggle = toga.Button(messages.CONSOLE, on_press=self.on_toggle)
        self.clear_button = toga.Button(messages.CLEAR, on_press=self.on_clear)
        header = toga.Box(
            children=[
                toga.Label(
                    messages.CONSOLE_TITLE, flex=1, font_weight="bold", margin=(0, 8)
                ),
                self.clear_button,
            ],
            direction=ROW,
            align_items="center",
            margin=(4, 8),
            gap=8,
        )
        self.widget = toga.Box(
            children=[header, self.console], direction=COLUMN, flex=CONSOLE_FLEX
        )
        self.widget.style.display = NONE
        self.shown = False
        self.unseen = False
        self._board_id: str | None = None  # the board the scrollback came from
        self._lost = False  # a "Connection lost." marker awaits its "Reconnected."
        session.subscribe(self.on_session_event)

    # --- rendering ---

    def render(self) -> None:
        if self.shown:
            self.toggle.text = messages.HIDE_CONSOLE
        elif self.unseen:
            self.toggle.text = messages.CONSOLE_NEW
        else:
            self.toggle.text = messages.CONSOLE

    # --- events ---

    def on_output(self, widget, **kwargs) -> None:
        if not self.shown:
            self.unseen = True
            self.render()

    def on_session_event(self, event: str, payload) -> None:
        if event == "console_attached":
            self.console.attach(payload, stream=BOARD_STREAM)
        elif event == "link_lost":
            self._lost = True
            # The transport hands notifications to the loop, and the last one can
            # share a turn with the disconnect: give the widget's pump that turn to
            # drain the reader, so the marker follows the board's final bytes.
            asyncio.get_running_loop().call_soon(
                self._marker, messages.CONNECTION_LOST_MARKER
            )
        elif event == "state_changed" and payload is SessionState.CONNECTED:
            self._on_connected()

    def _on_connected(self) -> None:
        board_id = self.session.connected_board_id
        if self._board_id is not None and board_id != self._board_id:
            # Output from another board must not pose as this board's.
            self.console.clear()
            self._lost = False
            self.unseen = False  # clear() fires no on_change; nothing is left to see
            self.render()
        elif self._lost:
            self._lost = False
            self._marker(messages.RECONNECTED_MARKER)
        self._board_id = board_id

    def _marker(self, text: str) -> None:
        """Write one of the app's own lines, starting a fresh line if the board's
        last one is unfinished."""
        value = self.console.value
        prefix = "" if not value or value.endswith("\n") else "\n"
        self.console.write(f"{prefix}{text}\n", stream=APP_STREAM)

    # --- user actions ---

    def on_toggle(self, widget, **kwargs) -> None:
        self.shown = not self.shown
        self.widget.style.display = PACK if self.shown else NONE
        if self.shown:
            self.unseen = False
        self.render()

    def on_clear(self, widget, **kwargs) -> None:
        self.console.clear()
