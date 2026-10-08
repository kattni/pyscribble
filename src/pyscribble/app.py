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
from pyscribble.ui.files import FilesScreen

log = logging.getLogger(__name__)

TransportFactory = Callable[[asyncio.AbstractEventLoop], Transport]


def default_transport(loop: asyncio.AbstractEventLoop) -> Transport:
    """The one place that knows which platform this is."""
    platform = toga.platform.current_platform
    if platform in {"macOS", "iOS"}:
        from pyscribble.ble.corebluetooth import CoreBluetoothTransport

        return CoreBluetoothTransport(loop)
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
        """Start the session once. Toga calls on_running as soon as the loop runs, and the
        connect screen's Retry calls this too, so overlapping starts are ignored."""
        if self._starting:
            return
        self._starting = True
        try:
            await self.session.start()
        except BluetoothError as exc:
            log.warning("Bluetooth is not usable: %s", exc)
            await self.connect_screen.show_problem(exc)
        finally:
            self._starting = False

    async def open_file(self, name: str) -> None:
        try:
            await self.session.open_file(name)
        except FileNotFound as exc:
            self.files_screen.show_problem(exc, name=name)
            await self.session.refresh_files()
        except Exception as exc:
            if not messages.is_known(exc):
                await self.report_unexpected(exc)
                return
            log.warning("opening %s failed: %s", name, exc)
            self.files_screen.show_problem(exc, name=name)

    async def disconnect(self) -> None:
        await self.session.disconnect()
        self.session.start_scanning()

    async def report_unexpected(self, exc: BaseException) -> None:
        """The spec's last row: anything unexpected goes to an error dialog, and the log."""
        log.error("unexpected error", exc_info=exc)
        await self.main_window.dialog(
            toga.ErrorDialog("Something went wrong", str(exc) or type(exc).__name__)
        )


def main():
    return PyScribBLE()
