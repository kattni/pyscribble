"""PyScribBLE: window, transport choice, session, screens, and the event router."""

from __future__ import annotations

import asyncio
import logging
import logging.handlers
from collections.abc import Callable
from pathlib import Path

import toga
import toga.platform

from pyscribble.ble.transport import BluetoothError, Transport
from pyscribble.constants import WINDOW_SIZE
from pyscribble.protocol.client import FileNotFound
from pyscribble.session import BoardSession, SessionState
from pyscribble.ui import messages
from pyscribble.ui.connect import ConnectScreen
from pyscribble.ui.console_pane import ConsolePane
from pyscribble.ui.editor import EditorScreen
from pyscribble.ui.files import FilesScreen

log = logging.getLogger(__name__)

TransportFactory = Callable[[asyncio.AbstractEventLoop], Transport]


def default_transport(loop: asyncio.AbstractEventLoop) -> Transport:
    """The one place that knows which platform this is."""
    platform = toga.platform.current_platform
    if platform in {"macOS", "iOS"}:
        from pyscribble.ble.corebluetooth import CoreBluetoothTransport

        return CoreBluetoothTransport(loop)
    if platform == "android":
        from pyscribble.ble.android import AndroidTransport

        return AndroidTransport(loop)
    raise RuntimeError(f"PyScribBLE has no Bluetooth transport for {platform} yet")


def configure_logging(logs_path: Path) -> None:
    logs_path.mkdir(parents=True, exist_ok=True)
    handler = logging.handlers.RotatingFileHandler(
        logs_path / "pyscribble.log",
        maxBytes=1_000_000,
        backupCount=3,
        encoding="utf-8",
    )
    handler.setFormatter(
        logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    )
    package_logger = logging.getLogger("pyscribble")
    package_logger.setLevel(logging.DEBUG)
    package_logger.addHandler(handler)


class PyScribBLE(toga.App):
    def __init__(
        self,
        *args,
        transport_factory: TransportFactory | None = None,
        preferences_path: Path | None = None,
        logs_path: Path | None = None,
        **kwargs,
    ):
        self._transport_factory = transport_factory or default_transport
        self._preferences_path = preferences_path
        self._logs_path = logs_path
        self._starting = False
        self._tasks: set[asyncio.Task] = set()
        super().__init__(*args, **kwargs)

    def startup(self) -> None:
        configure_logging(self._logs_path or self.paths.logs)
        transport = self._transport_factory(self.loop)
        self.session = BoardSession(
            transport, self._preferences_path or self.paths.config / "last_board.json"
        )
        self.main_window = toga.MainWindow(title=self.formal_name, size=WINDOW_SIZE)
        self.connect_screen = ConnectScreen(self, self.session)
        self.files_screen = FilesScreen(self, self.session)
        self.console_pane = ConsolePane(self.session)
        self.editor_screen = EditorScreen(self, self.session, self.console_pane)
        self.commands.add(
            toga.Command(
                self.on_save_command,
                text="Save",
                shortcut=toga.Key.MOD_1 + "s",
                group=toga.Group.FILE,
                order=10,
            ),
            toga.Command(
                self.on_reload_command,
                text="Reload from Board",
                shortcut=toga.Key.MOD_1 + "r",
                group=toga.Group.FILE,
                order=20,
            ),
        )
        self.current_screen = None
        self.show_screen(self.connect_screen)
        self.session.subscribe(self._route)
        self.main_window.show()

    async def on_running(self) -> None:
        await self.start_session()

    # --- background actions ---

    def spawn(self, coroutine) -> asyncio.Task:
        """Run a screen action started from a synchronous handler; log anything it raises."""
        task = self.loop.create_task(coroutine)
        self._tasks.add(task)
        task.add_done_callback(self._task_done)
        return task

    def _task_done(self, task: asyncio.Task) -> None:
        self._tasks.discard(task)
        if not task.cancelled() and task.exception() is not None:
            log.error("background action failed", exc_info=task.exception())

    # --- screens ---

    def show_screen(self, screen) -> None:
        self.current_screen = screen
        screen.render()
        self.main_window.content = screen.widget

    def _route(self, event: str, payload) -> None:
        if event != "state_changed":
            return
        if (
            payload is SessionState.CONNECTED
            and self.current_screen is self.connect_screen
        ):
            self.show_screen(self.files_screen)
        elif payload in (SessionState.DISCONNECTED, SessionState.SCANNING):
            if (
                self.current_screen is not self.connect_screen
                and not self.session.reconnecting
            ):
                self.show_screen(self.connect_screen)

    # --- session actions shared by screens ---

    async def start_session(self) -> None:
        """Start the session once. Toga calls on_running as soon as the loop runs, and
        the connect screen's Retry calls this too, so overlapping starts are ignored."""
        if self._starting:
            return
        self._starting = True
        try:
            await self.session.start()
        except BluetoothError as exc:
            log.warning("Bluetooth is not usable: %s", exc)
            await self.connect_screen.show_problem(exc)
        except Exception as exc:
            await self.report_unexpected(exc)
        finally:
            self._starting = False

    async def open_file(self, name: str) -> None:
        document = self.session.document
        if document is not None and document.name == name:
            self.show_screen(self.editor_screen)  # never re-read an open file
            return
        if not await self.resolve_unsaved_changes():
            return
        try:
            await self.session.open_file(name)
        except FileNotFound as exc:
            self.files_screen.show_problem(exc, name=name)
            await self.session.refresh_files()
            return
        except Exception as exc:
            if not messages.is_known(exc):
                await self.report_unexpected(exc)
                return
            log.warning("opening %s failed: %s", name, exc)
            self.files_screen.show_problem(exc, name=name)
            return
        self.editor_screen.load(self.session.document)
        self.show_screen(self.editor_screen)

    async def disconnect(self) -> None:
        if not await self.resolve_unsaved_changes():
            return
        await self.session.disconnect()
        self.session.start_scanning()

    async def resolve_unsaved_changes(self) -> bool:
        """Ask about a dirty document. True means proceed; False means stay put.

        Waits for a save in flight first, and holds the idle auto-save while the
        prompt is open, so a quit or disconnect never cuts a write short and "No"
        really means the edits are not written. "Yes" counts only once the text is
        on the board.
        """
        await self.session.settle_save()
        self.session.cancel_idle_autosave()
        document = self.session.document
        if document is None or not document.dirty:
            return True
        if self.session.state is not SessionState.CONNECTED:
            discard = await self.main_window.dialog(
                toga.ConfirmDialog(
                    "Unsaved changes",
                    f"Discard unsaved changes to {document.name}? The board is not connected.",
                )
            )
            if discard:
                self.session.close_document()
            return discard
        wants_save = await self.main_window.dialog(
            toga.QuestionDialog("Unsaved changes", f"Save changes to {document.name}?")
        )
        if not wants_save:
            await (
                self.session.settle_save()
            )  # a save that began under the prompt finishes
            self.session.close_document()
            return True
        if not await self.editor_screen.save():
            self.show_screen(self.editor_screen)  # the status line there says why
            return False
        return True

    async def on_exit(self) -> bool:
        await self.session.settle_save()
        self.session.cancel_idle_autosave()  # nothing may start writing under the prompt
        document = self.session.document
        if document is None or not document.dirty:
            return True
        if self.session.state is not SessionState.CONNECTED:
            quit_anyway = await self.main_window.dialog(
                toga.ConfirmDialog(
                    "Unsaved changes",
                    f"Discard unsaved changes to {document.name} and quit?",
                )
            )
            if quit_anyway:
                await (
                    self.session.settle_save()
                )  # a reconnect under the prompt may have saved
            return quit_anyway
        return await self.resolve_unsaved_changes()

    async def report_unexpected(self, exc: BaseException) -> None:
        """The spec's last row: anything unexpected goes to an error dialog, and the log."""
        log.error("unexpected error", exc_info=exc)
        await self.main_window.dialog(
            toga.ErrorDialog("Something went wrong", str(exc) or type(exc).__name__)
        )

    async def on_save_command(self, command, **kwargs) -> None:
        if (
            self.current_screen is self.editor_screen
            and self.session.state is SessionState.CONNECTED
        ):
            await self.editor_screen.save()

    async def on_reload_command(self, command, **kwargs) -> None:
        if self.current_screen is self.editor_screen:
            await self.editor_screen.reload()


def main():
    return PyScribBLE()
