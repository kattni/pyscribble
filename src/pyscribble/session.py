"""The board session: the one object that owns the connection, the file list, and
the open document. Screens call its methods and listen to its events.
"""

from __future__ import annotations

import asyncio
import functools
import logging
import time
from collections.abc import Awaitable, Callable
from enum import StrEnum
from pathlib import Path

from pyscribble import preferences
from pyscribble.ble.transport import (
    BluetoothError,
    BluetoothOff,
    BluetoothUnauthorized,
    Connection,
    Device,
    Disconnected,
    PairingFailed,
    Transport,
)
from pyscribble.constants import (
    CONNECT_TIMEOUT,
    IDLE_AUTOSAVE_SECONDS,
    PACKET_TIMEOUT,
    PAIRING_TIMEOUT,
    RECONNECT_TIMEOUT,
)
from pyscribble.document import Document
from pyscribble.preferences import RememberedBoard
from pyscribble.protocol.client import Entry, FileTransferClient, FileTransferError
from pyscribble.protocol.filetransfer import SERVICE_UUID
from pyscribble.protocol.serial import TX_CHARACTERISTIC

log = logging.getLogger(__name__)

Listener = Callable[[str, object], None]
Command = Callable[[FileTransferClient], Awaitable[object]]


class SessionState(StrEnum):
    DISCONNECTED = "disconnected"
    SCANNING = "scanning"
    CONNECTING = "connecting"
    CONNECTED = "connected"


class NotTextFile(Exception):
    """The file is not UTF-8 text, so the editor cannot show it."""

    def __init__(self, name: str):
        super().__init__(name)
        self.name = name


class DroppedConnection(Exception):
    """The link dropped and the quiet reconnect did not repair it."""

    def __init__(self, name: str):
        super().__init__(name)
        self.name = name


class ConsoleReader(asyncio.StreamReader):
    """The board's serial output as a stream.

    Bytes after ``end()`` are ignored: a notification can trail the disconnect that
    closed the link, and a plain StreamReader would raise on it.
    """

    def __init__(self) -> None:
        super().__init__()
        self.ended = False

    def feed(self, data: bytes) -> None:
        if not self.ended:
            self.feed_data(data)

    def end(self) -> None:
        if not self.ended:
            self.ended = True
            self.feed_eof()


def is_editable(entry: Entry) -> bool:
    return not entry.is_dir and (
        entry.name.endswith(".py") or entry.name == "settings.toml"
    )


def _file_order(entry: Entry) -> tuple[bool, str]:
    return (entry.name != "code.py", entry.name)


def _editable(entries: list[Entry]) -> list[Entry]:
    return sorted((entry for entry in entries if is_editable(entry)), key=_file_order)


class BoardSession:
    def __init__(
        self,
        transport: Transport,
        preferences_path: Path,
        *,
        sleep=asyncio.sleep,
        now_ns=time.time_ns,
        packet_timeout: float = PACKET_TIMEOUT,
    ):
        self.transport = transport
        self._preferences_path = Path(preferences_path)
        self._sleep = sleep
        self._now_ns = now_ns
        self._packet_timeout = packet_timeout
        self.state = SessionState.DISCONNECTED
        self.reconnecting = False
        self.boards: list[Device] = []
        self.files: list[Entry] = []
        self.document: Document | None = None
        self.remembered: RememberedBoard | None = preferences.load(
            self._preferences_path
        )
        self.saving = False
        self.last_error: Exception | None = None
        self.connection: Connection | None = None
        self.client: FileTransferClient | None = None
        self.console_reader: ConsoleReader | None = None
        self._connected_device: Device | None = None
        self._document_board_id: str | None = None
        self._listeners: list[Listener] = []
        self._idle_task: asyncio.Task | None = None
        self._connect_task: asyncio.Task | None = None
        self._scanning = False
        self._save_settled = asyncio.Event()
        self._save_settled.set()

    # --- events ---

    def subscribe(self, listener: Listener) -> None:
        self._listeners.append(listener)

    def _emit(self, event: str, payload=None) -> None:
        for listener in list(self._listeners):
            listener(event, payload)

    def _set_state(self, state: SessionState, *, reconnecting: bool = False) -> None:
        self.state = state
        self.reconnecting = reconnecting
        self._emit("state_changed", state)

    @property
    def board_name(self) -> str:
        if self._connected_device is not None and self._connected_device.name:
            return self._connected_device.name
        if self.remembered is not None and self.remembered.name:
            return self.remembered.name
        return "your board"

    @property
    def connected_board_id(self) -> str | None:
        return self._connected_device.id if self._connected_device else None

    # --- launch and scanning ---

    async def start(self) -> None:
        """Wait for Bluetooth, try the remembered board quietly, else scan."""
        await self.transport.wait_ready()
        if self.remembered is not None:
            self._connect_task = asyncio.current_task()
            try:
                if await self._try_reconnect(self.remembered.id, self.remembered.name):
                    return
            except asyncio.CancelledError:
                asyncio.current_task().uncancel()
                self._set_state(SessionState.DISCONNECTED)
            finally:
                if self._connect_task is asyncio.current_task():
                    self._connect_task = None
        self.start_scanning()

    def cancel_connect(self) -> None:
        """Abandon a quiet reconnect; the session falls back to scanning."""
        if self._connect_task is not None:
            self._connect_task.cancel()

    def start_scanning(self) -> None:
        self.boards = []
        self._scanning = True
        self._set_state(SessionState.SCANNING)
        self._emit("boards_changed", self.boards)
        self.transport.start_scan(self._on_found, self._on_scan_failed)

    def stop_scanning(self) -> None:
        self._stop_scan()
        if self.state is SessionState.SCANNING:
            self._set_state(SessionState.DISCONNECTED)

    def _stop_scan(self) -> None:
        if self._scanning:
            self._scanning = False
            self.transport.stop_scan()

    def _on_scan_failed(self, error: BluetoothError) -> None:
        """The scan ended on its own, as when Bluetooth is turned off. It doesn't
        resume, so the connect screen's Retry starts the session over."""
        if not self._scanning:
            return  # a failure after the scan stopped
        log.warning("scanning stopped: %s", error)
        self._scanning = False
        self.last_error = error
        self._set_state(SessionState.DISCONNECTED)
        self._emit("error", error)

    def _is_board(self, device: Device) -> bool:
        """A CircuitPython board advertises the file transfer service only while it
        accepts a new bond; afterwards it advertises its name alone."""
        if SERVICE_UUID in device.services:
            return True
        if device.name and device.name.upper().startswith("CIRCUITPY"):
            return True
        return self.remembered is not None and device.id == self.remembered.id

    def _on_found(self, device: Device) -> None:
        if not self._scanning or not self._is_board(device):
            return  # a discovery after the scan stopped, or not a board
        for index, known in enumerate(self.boards):
            if known.id == device.id:
                self.boards[index] = device
                break
        else:
            self.boards.append(device)
        self._emit("boards_changed", self.boards)

    # --- connecting ---

    async def connect(self, device: Device) -> None:
        """Connect to a board the user chose. Raises on failure after returning to disconnected."""
        self._stop_scan()
        self._set_state(SessionState.CONNECTING)
        self._emit("progress", "connecting")
        try:
            connection = await self.transport.connect(device, CONNECT_TIMEOUT)
            await self._attach(connection, device)
        except Exception as exc:
            self.last_error = exc
            self._set_state(SessionState.DISCONNECTED)
            raise

    async def _try_reconnect(self, device_id: str, name: str | None) -> bool:
        self._set_state(SessionState.CONNECTING, reconnecting=True)
        try:
            connection = await self.transport.reconnect(device_id, RECONNECT_TIMEOUT)
            await self._attach(connection, Device(id=device_id, name=name, rssi=0))
            return True
        except (BluetoothError, FileTransferError, TimeoutError) as exc:
            log.info("quiet reconnect to %s failed: %s", device_id, exc)
            self.last_error = exc
            self._set_state(SessionState.DISCONNECTED)
            return False

    async def _attach(self, connection: Connection, device: Device) -> None:
        # The session's handler goes on first; the client chains it.
        connection.on_disconnect = functools.partial(self._on_disconnect, connection)
        client = FileTransferClient(connection, packet_timeout=self._packet_timeout)
        self._emit("progress", "pairing")
        try:
            try:
                await asyncio.wait_for(client.start(), PAIRING_TIMEOUT)
            except TimeoutError:
                raise PairingFailed(
                    "no answer to the pairing request in time"
                ) from None
            reader = await self._subscribe_console(connection)
            entries = await client.listdir("/")
        except BaseException:
            # Also on cancellation: a half-open link must never be left behind.
            await self._close(connection)
            raise
        if connection.device.name:
            device = connection.device
        if self.document is not None and self._document_board_id != device.id:
            # A file read from another board must not pose as this board's.
            self.close_document()
        self.connection = connection
        self.client = client
        self._connected_device = device
        self.remembered = RememberedBoard(id=device.id, name=device.name)
        try:
            preferences.save(self._preferences_path, self.remembered)
        except OSError as exc:
            log.warning("could not remember the board: %s", exc)
        self.files = _editable(entries)
        self.console_reader = reader
        self._set_state(SessionState.CONNECTED)
        self._emit("files_changed", self.files)
        if reader is not None:
            self._emit("console_attached", reader)

    async def _subscribe_console(self, connection: Connection) -> ConsoleReader | None:
        """Subscribe to the board's serial output. Best effort: a board without the
        CircuitPython service still connects and edits."""
        reader = ConsoleReader()
        try:
            await connection.subscribe(TX_CHARACTERISTIC, reader.feed)
        except Exception as exc:
            log.warning("no serial console from this board: %s", exc)
            return None
        return reader

    def _end_console(self) -> None:
        reader, self.console_reader = self.console_reader, None
        if reader is not None:
            reader.end()

    async def _close(self, connection: Connection) -> None:
        try:
            await connection.disconnect()
        except Exception as exc:
            log.warning("closing the connection failed: %s", exc)

    async def disconnect(self) -> None:
        """An explicit disconnect. The caller has resolved unsaved changes first."""
        await self.settle_save()
        self.close_document()
        connection, self.connection, self.client = self.connection, None, None
        self._end_console()
        self._connected_device = None
        self.files = []
        if connection is not None:
            await self._close(connection)
        self._set_state(SessionState.DISCONNECTED)

    # --- dropped and untrusted connections ---

    def _on_disconnect(self, connection: Connection, error: Exception | None) -> None:
        if connection is not self.connection:
            return  # closed on purpose, or a link that was never attached
        log.warning("connection dropped: %s", error)
        self.connection = None
        self.client = None
        self._end_console()
        self._emit("link_lost", error)
        self._finish_save()
        self._cancel_idle_timer()
        self._connect_task = asyncio.get_running_loop().create_task(self._recover())

    async def _abandon_link(self) -> None:
        """Drop a link whose stream can no longer be trusted, then reconnect quietly."""
        connection, self.connection, self.client = self.connection, None, None
        self._end_console()
        self._emit("link_lost", None)
        self._finish_save()
        self._cancel_idle_timer()
        if connection is not None:
            await self._close(connection)
        self._connect_task = asyncio.get_running_loop().create_task(self._recover())

    async def _recover(self) -> None:
        device = self._connected_device
        bluetooth_problem: BluetoothError | None = None
        try:
            await self.transport.wait_ready()
            if device is not None and await self._try_reconnect(device.id, device.name):
                return
            if isinstance(self.last_error, (BluetoothOff, BluetoothUnauthorized)):
                bluetooth_problem = self.last_error  # set by the reconnect just now
        except (BluetoothOff, BluetoothUnauthorized) as exc:
            bluetooth_problem = self.last_error = exc
            self._set_state(SessionState.DISCONNECTED)
        except asyncio.CancelledError:
            asyncio.current_task().uncancel()
            self._set_state(SessionState.DISCONNECTED)
        finally:
            if self._connect_task is asyncio.current_task():
                self._connect_task = None
        if bluetooth_problem is not None:
            # Scanning cannot help. The connect screen's Retry starts the session
            # over once Bluetooth is back, and the kept document survives that.
            self._emit("error", bluetooth_problem)
            return
        self.last_error = DroppedConnection(self.board_name)
        self._emit("error", self.last_error)
        self.start_scanning()

    async def _call(self, command: Command):
        """Run a client command. If it leaves the client unusable, drop the link and
        reconnect quietly, the same way a dropped connection is handled."""
        client = self.client
        if client is None or self.state is not SessionState.CONNECTED:
            raise Disconnected("the board is not connected")
        try:
            return await command(client)
        except FileTransferError:
            if client.broken and client is self.client:
                await self._abandon_link()
            raise

    # --- the file list ---

    async def refresh_files(self) -> None:
        entries = await self._call(lambda client: client.listdir("/"))
        self.files = _editable(entries)
        self._emit("files_changed", self.files)

    # --- the document ---

    async def open_file(self, name: str) -> Document:
        path = "/" + name
        data = await self._call(lambda client: client.read_file(path))
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            raise NotTextFile(name) from None
        mtime = next((entry.mtime_ns for entry in self.files if entry.name == name), 0)
        self._cancel_idle_timer()
        self.document = Document(path, text, text, mtime)
        self._document_board_id = (
            self._connected_device.id if self._connected_device else None
        )
        self._emit("document_changed", self.document)
        return self.document

    def update_text(self, text: str) -> None:
        """The editor's text changed. Dirty is a comparison, so a no-op edit is harmless."""
        if self.document is None:
            return
        self.document.text = text
        if self.document.dirty:
            self._restart_idle_timer()
        else:
            self._cancel_idle_timer()
        self._emit("document_changed", self.document)

    async def save(self) -> None:
        """Write the document to the board.

        Waits for a save already in flight, then writes if the document is still
        dirty. Returns only once the text as of this call is on the board; raises
        Disconnected when there is no board to write to, so a caller that offered
        to save can tell that nothing was saved.
        """
        document = self.document
        if document is None:
            return
        while self.saving:
            await self._save_settled.wait()
        if self.document is not document or not document.dirty:
            return
        if self.state is not SessionState.CONNECTED or self.client is None:
            error = Disconnected("the board is not connected")
            self.last_error = error
            self._emit("save_failed", error)
            raise error
        self.saving = True
        self._save_settled.clear()
        self._cancel_idle_timer()
        self._emit("save_started", document)
        snapshot = document.text
        try:
            await self._call(
                lambda client: client.write_file(
                    document.path, snapshot.encode("utf-8"), self._now_ns()
                )
            )
        except Exception as exc:
            self._finish_save()
            self.last_error = exc
            self._emit("save_failed", exc)
            raise
        document.board_text = snapshot
        self._finish_save()
        self._emit("save_finished", document)
        if document.dirty:  # the user typed during the save
            self._restart_idle_timer()

    async def settle_save(self) -> None:
        """Return once no save is in flight."""
        while self.saving:
            await self._save_settled.wait()

    def _finish_save(self) -> None:
        self.saving = False
        self._save_settled.set()

    async def reload(self) -> None:
        document = self.document
        if document is None:
            return
        data = await self._call(lambda client: client.read_file(document.path))
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            raise NotTextFile(document.name) from None
        self._cancel_idle_timer()
        document.board_text = text
        document.text = text
        self._emit("document_changed", document)

    def close_document(self) -> None:
        self._cancel_idle_timer()
        self._document_board_id = None
        if self.document is not None:
            self.document = None
            self._emit("document_changed", None)

    # --- idle auto-save ---

    @property
    def idle_autosave_armed(self) -> bool:
        """True while the idle auto-save timer is waiting to write."""
        return self._idle_task is not None

    def cancel_idle_autosave(self) -> None:
        """Hold the idle auto-save, for example while a prompt about the document is open.
        The next edit starts it again."""
        self._cancel_idle_timer()

    def _restart_idle_timer(self) -> None:
        self._cancel_idle_timer()
        self._idle_task = asyncio.get_running_loop().create_task(self._idle_autosave())

    def _cancel_idle_timer(self) -> None:
        if self._idle_task is not None:
            self._idle_task.cancel()
            self._idle_task = None

    async def _idle_autosave(self) -> None:
        await self._sleep(IDLE_AUTOSAVE_SECONDS)
        self._idle_task = None  # before save(), which would otherwise cancel this task
        if (
            self.document is not None
            and self.document.dirty
            and self.state is SessionState.CONNECTED
            and not self.saving
        ):
            try:
                await self.save()
            except Exception as exc:
                log.warning("idle auto-save failed: %s", exc)
