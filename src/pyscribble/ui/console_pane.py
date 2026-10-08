"""The console pane: the board's serial output, summoned under the editor.

One Console widget lives for the whole app, so the scrollback survives a change of
file and a reconnect. The pane is hidden until its toggle is pressed; output that
arrives while it is hidden puts a dot on the toggle.
"""

from __future__ import annotations

import toga
from toga.constants import COLUMN, ROW
from toga.style.pack import NONE, PACK

from pyscribble.constants import CONSOLE_FLEX
from pyscribble.session import BoardSession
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

    # --- user actions ---

    def on_toggle(self, widget, **kwargs) -> None:
        self.shown = not self.shown
        self.widget.style.display = PACK if self.shown else NONE
        if self.shown:
            self.unseen = False
        self.render()

    def on_clear(self, widget, **kwargs) -> None:
        self.console.clear()
