"""The files screen: the board's Python files and settings.toml."""

from __future__ import annotations

import logging

import toga
from toga.constants import COLUMN

from pyscribble.session import BoardSession, SessionState
from pyscribble.ui import messages
from pyscribble.ui.topbar import TopBar

log = logging.getLogger(__name__)


def format_size(size: int) -> str:
    if size < 1024:
        return f"{size} B"
    return f"{size / 1024:.1f} KB"


class FilesScreen:
    def __init__(self, app, session: BoardSession):
        self.app = app
        self.session = session
        self.refresh_button = toga.Button("Refresh", on_press=self.on_refresh)
        self.disconnect_button = toga.Button("Disconnect", on_press=self.on_disconnect)
        self.bar = TopBar("", right=[self.refresh_button, self.disconnect_button])
        self.status = toga.Label("", margin=(4, 12))
        self.files = toga.DetailedList(data=[], on_select=self.on_select, flex=1)
        self.widget = toga.Box(
            children=[self.bar.widget, self.status, self.files],
            direction=COLUMN,
            flex=1,
        )
        self.note: str = ""
        self._rows: list[dict] = []
        self._refreshing = False
        session.subscribe(self.on_session_event)
        self.render()

    def render(self) -> None:
        self.bar.title.text = self.session.board_name
        document = self.session.document
        rows = [
            {
                "title": entry.name,
                "subtitle": (
                    "Unsaved changes"
                    if document is not None
                    and document.name == entry.name
                    and document.dirty
                    else format_size(entry.size)
                ),
                "icon": None,
            }
            for entry in self.session.files
        ]
        if rows != self._rows:
            # Replacing the data can fire on_select with a stale selection; ignore it.
            self._rows = rows
            self._refreshing = True
            try:
                self.files.data = rows
            finally:
                self._refreshing = False
        busy = self.session.state is not SessionState.CONNECTED
        self.refresh_button.enabled = not busy
        self.disconnect_button.enabled = not busy
        if self.session.state is SessionState.CONNECTING and self.session.reconnecting:
            self.status.text = messages.wrap(
                messages.reconnecting(self.session.board_name)
            )
        else:
            self.status.text = messages.wrap(self.note)

    def on_session_event(self, event: str, payload) -> None:
        if event == "state_changed" and payload in (
            SessionState.DISCONNECTED,
            SessionState.SCANNING,
        ):
            self.note = (
                ""  # a sentence about the old link does not belong to the next one
            )
        if event in (
            "state_changed",
            "files_changed",
            "document_changed",
            "save_finished",
        ):
            self.render()

    def on_select(self, widget, **kwargs) -> None:
        # Synchronous on purpose: the selection is read before anything else can change it.
        if self._refreshing:
            return
        row = widget.selection
        if row is None or self.session.state is not SessionState.CONNECTED:
            return
        self.note = ""
        self.app.spawn(self.app.open_file(row.title))

    async def on_refresh(self, widget, **kwargs) -> None:
        self.note = ""
        try:
            await self.session.refresh_files()
        except Exception as exc:
            if not messages.is_known(exc):
                await self.app.report_unexpected(exc)
                return
            log.warning("refresh failed: %s", exc)
            self.note = messages.describe(exc)
            self.render()

    async def on_disconnect(self, widget, **kwargs) -> None:
        await self.app.disconnect()

    def show_problem(self, exc: BaseException, *, name: str = "") -> None:
        self.note = messages.describe(exc, name=name)
        self.render()
