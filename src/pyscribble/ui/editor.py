"""The editor screen: one file, syntax highlighted, with Save and Reload."""

from __future__ import annotations

import logging

import toga
from toga.constants import COLUMN
from toga_code_editor import CodeEditor, language_for_filename

from pyscribble.constants import EDITOR_FLEX
from pyscribble.document import Document
from pyscribble.session import BoardSession, SessionState
from pyscribble.ui import messages
from pyscribble.ui.console_pane import ConsolePane
from pyscribble.ui.topbar import TopBar

log = logging.getLogger(__name__)


class EditorScreen:
    def __init__(self, app, session: BoardSession, pane: ConsolePane):
        self.app = app
        self.session = session
        self.pane = pane
        self.back = toga.Button("Back", on_press=self.on_back)
        self.reload_button = toga.Button("Reload", on_press=self.on_reload)
        self.save_button = toga.Button("Save", on_press=self.on_save)
        self.bar = TopBar(
            "",
            left=self.back,
            right=[pane.toggle, self.reload_button, self.save_button],
            title_above=True,
        )
        self.editor = CodeEditor(
            on_change=self.on_change, show_line_numbers=True, flex=EDITOR_FLEX
        )
        self.status = toga.Label("", margin=(6, 12))
        self.widget = toga.Box(
            children=[self.bar.widget, self.editor, pane.widget, self.status],
            direction=COLUMN,
            flex=1,
        )
        self.note: str = ""
        self._loading = False
        session.subscribe(self.on_session_event)

    # --- loading and rendering ---

    def load(self, document: Document) -> None:
        """Put a document's text into the editor without treating it as an edit."""
        self._loading = True
        try:
            self.editor.language = language_for_filename(document.name)
            self.editor.value = document.text
        finally:
            self._loading = False
        self.note = ""
        self.render()

    def render(self) -> None:
        document = self.session.document
        if document is None:
            self.bar.title.text = ""
            self.status.text = ""
            self.save_button.enabled = False
            self.reload_button.enabled = False
            return
        connected = self.session.state is SessionState.CONNECTED
        self.bar.title.text = f"{document.name} •" if document.dirty else document.name
        self.save_button.enabled = (
            document.dirty and connected and not self.session.saving
        )
        self.reload_button.enabled = connected and not self.session.saving
        self.status.text = messages.wrap(self._status_text(document, connected))

    def _status_text(self, document: Document, connected: bool) -> str:
        if self.session.saving:
            return "Saving…"
        if self.session.state is SessionState.CONNECTING and self.session.reconnecting:
            return messages.reconnecting(self.session.board_name)
        if not connected:
            return messages.DISCONNECTED_CHANGES_KEPT
        if self.note:
            return self.note
        return "Unsaved changes" if document.dirty else ""

    # --- events ---

    def on_change(self, widget, **kwargs) -> None:
        if self._loading or self.session.document is None:
            return
        self.note = ""
        self.session.update_text(self.editor.value)

    def on_session_event(self, event: str, payload) -> None:
        if event == "save_finished":
            self.note = "Saved"
        elif event == "save_failed":
            self.note = messages.describe(payload)
        elif (
            event == "document_changed"
            and payload is not None
            and payload.text != self.editor.value
        ):
            self.load(payload)  # reload(), or a document opened elsewhere
            return
        if event in (
            "state_changed",
            "document_changed",
            "save_started",
            "save_finished",
            "save_failed",
        ):
            self.render()

    # --- user actions ---

    async def on_save(self, widget, **kwargs) -> None:
        await self.save()

    async def save(self) -> bool:
        """Save the document. True only when the text is on the board afterwards; a
        failure, or nothing to write to, leaves the status line to explain."""
        try:
            await self.session.save()
        except Exception as exc:
            log.warning("save failed: %s", exc)
            if not messages.is_known(exc):
                await self.app.report_unexpected(exc)
            return False
        document = self.session.document
        return document is None or not document.dirty

    async def on_reload(self, widget, **kwargs) -> None:
        await self.reload()

    async def reload(self) -> None:
        document = self.session.document
        if document is None:
            return
        if document.dirty:
            # Hold the idle auto-save while the prompt is open: the edits the user is
            # about to discard must not reach the board behind the dialog.
            self.session.cancel_idle_autosave()
            confirmed = await self.app.main_window.dialog(
                toga.ConfirmDialog(
                    "Reload from the board",
                    f"Discard your changes and reload {document.name} from the board?",
                )
            )
            if not confirmed:
                return
            await (
                self.session.settle_save()
            )  # a save that began under the prompt finishes
        try:
            await self.session.reload()
        except Exception as exc:
            log.warning("reload failed: %s", exc)
            self.note = messages.describe(exc, name=document.name)
            self.render()

    def on_back(self, widget, **kwargs) -> None:
        self.app.show_screen(self.app.files_screen)
