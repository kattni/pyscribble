"""The connect screen: boards found, pairing guidance, and every Bluetooth problem."""

from __future__ import annotations

import asyncio
import logging

import toga
from toga.constants import COLUMN

from pyscribble.ble.transport import (
    BluetoothOff,
    BluetoothUnauthorized,
    Device,
    Disconnected,
)
from pyscribble.constants import SCAN_HINT_SECONDS
from pyscribble.session import BoardSession, DroppedConnection, SessionState
from pyscribble.ui import messages
from pyscribble.ui.topbar import TopBar

log = logging.getLogger(__name__)


class ConnectScreen:
    def __init__(self, app, session: BoardSession):
        self.app = app
        self.session = session
        self.bar = TopBar("PyScribBLE")
        self.status = toga.Label("", margin=(8, 12))
        self.progress = toga.ProgressBar(max=None, margin=(0, 12))
        self.boards = toga.DetailedList(data=[], on_select=self.on_select, flex=1)
        self.retry = toga.Button("Retry", on_press=self.on_retry, margin=12)
        self.choose = toga.Button(
            "Choose a different board", on_press=self.on_choose, margin=12
        )
        self.instructions = toga.Label(
            messages.wrap(messages.PAIRING_INSTRUCTIONS), margin=12
        )
        self.body = toga.Box(direction=COLUMN, flex=1)
        self.footer = toga.Box(direction=COLUMN)
        self.widget = toga.Box(
            children=[self.bar.widget, self.body, self.footer], direction=COLUMN, flex=1
        )
        self.message: str | None = None
        self.progress_text = messages.CONNECTING
        self.hint_due = False
        self._devices: list[Device] = []
        self._rows: list[dict] = []
        self._refreshing = False
        self._hint_task: asyncio.Task | None = None
        session.subscribe(self.on_session_event)
        self.render()

    # --- rendering ---

    def _show(self, text: str) -> None:
        self.status.text = messages.wrap(text)

    def render(self) -> None:
        self.body.clear()
        self.footer.clear()
        self.progress.stop()
        state = self.session.state
        if state is SessionState.CONNECTING and self.session.reconnecting:
            self._show(messages.reconnecting(self.session.board_name))
            self.body.add(self.status, self.progress, self.choose)
            self.footer.add(self.instructions)
            self.progress.start()
            return
        if state is SessionState.CONNECTING:
            self._show(self.progress_text)
            self.body.add(self.status, self.progress)
            self.footer.add(self.instructions)
            self.progress.start()
            return
        self._devices = list(self.session.boards)
        remembered = self.session.remembered.id if self.session.remembered else None
        rows = [
            {
                "title": device.name or "Unnamed board",
                "subtitle": "Last used" if device.id == remembered else "",
                "icon": None,
            }
            for device in self._devices
        ]
        if rows != self._rows:
            # Replacing the data can fire on_select with a stale selection; ignore it.
            self._rows = rows
            self._refreshing = True
            try:
                self.boards.data = rows
            finally:
                self._refreshing = False
        if self.message is not None:
            # A problem to explain. While scanning, the list stays so a tap can retry.
            self._show(self.message)
            self.body.add(self.status)
            self.body.add(self.boards if state is SessionState.SCANNING else self.retry)
            self.footer.add(self.instructions)
        elif self._devices:
            self._show(messages.TAP_TO_CONNECT)
            self.body.add(self.status, self.boards)
            self.footer.add(self.instructions)
        elif self.hint_due:
            self._show(messages.NO_BOARDS_YET)
            self.body.add(self.status, self.instructions)
        else:
            self._show(messages.LOOKING)
            self.body.add(self.status, self.boards)
            self.footer.add(self.instructions)

    async def show_problem(self, exc: BaseException) -> None:
        self.message = messages.describe(exc)
        self.render()

    # --- session events ---

    def on_session_event(self, event: str, payload) -> None:
        if event == "state_changed":
            if payload is SessionState.SCANNING:
                self._start_hint_timer()
            else:
                self._cancel_hint_timer()
            self.render()
        elif event == "boards_changed":
            if payload:
                self._cancel_hint_timer()
                self.hint_due = False
            self.render()
        elif event == "progress":
            self.progress_text = (
                messages.PAIRING if payload == "pairing" else messages.CONNECTING
            )
            self.render()
        elif event == "error" and isinstance(
            payload, (DroppedConnection, BluetoothOff, BluetoothUnauthorized)
        ):
            self.message = messages.describe(payload)
            self.render()

    def _start_hint_timer(self) -> None:
        self._cancel_hint_timer()
        self.hint_due = False
        self._hint_task = self.app.loop.create_task(self._hint_after_delay())

    def _cancel_hint_timer(self) -> None:
        if self._hint_task is not None:
            self._hint_task.cancel()
            self._hint_task = None

    async def _hint_after_delay(self) -> None:
        await asyncio.sleep(SCAN_HINT_SECONDS)
        self._hint_task = None
        if self.session.state is SessionState.SCANNING and not self.session.boards:
            self.hint_due = True
            self.render()

    # --- user actions ---

    def on_select(self, widget, **kwargs) -> None:
        # Synchronous on purpose: the selection is read before anything else can change it.
        if self._refreshing:
            return
        row = widget.selection
        if row is None or self.session.state is not SessionState.SCANNING:
            return
        device = self._devices[widget.data.index(row)]
        self.app.spawn(self.connect_to(device))

    async def connect_to(self, device: Device) -> None:
        document = self.session.document
        if (
            document is not None
            and document.dirty
            and device.id
            != (self.session.remembered.id if self.session.remembered else None)
        ):
            discard = await self.app.main_window.dialog(
                toga.ConfirmDialog(
                    "Unsaved changes",
                    f"Discard unsaved changes to {document.name} and connect to "
                    f"{device.name or 'this board'}?",
                )
            )
            if not discard:
                return
            self.session.close_document()
        self.message = None
        try:
            await self.session.connect(device)
        except Exception as exc:
            if isinstance(exc, Disconnected):
                # The link dropped before the files screen; nothing was kept.
                log.warning("connect to %s failed: %s", device.id, exc)
                self.message = messages.CONNECT_FAILED
            elif messages.is_known(exc):
                log.warning("connect to %s failed: %s", device.id, exc)
                self.message = messages.describe(exc)
            else:
                await self.app.report_unexpected(exc)
            if isinstance(exc, (BluetoothOff, BluetoothUnauthorized)):
                pass  # scanning cannot help; Retry restarts once Bluetooth is back
            elif self.session.state is SessionState.DISCONNECTED:
                self.session.start_scanning()  # the list comes back, so a tap can retry
        self.render()

    async def on_retry(self, widget, **kwargs) -> None:
        self.message = None
        self.render()
        await self.app.start_session()

    def on_choose(self, widget, **kwargs) -> None:
        self.session.cancel_connect()
