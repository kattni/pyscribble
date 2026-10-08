"""The board session: the one object that owns the connection, the file list, and
the open document. Screens call its methods and listen to its events.
"""

from __future__ import annotations

import asyncio
import functools
import logging
import time
from collections.abc import Callable
from enum import StrEnum
from pathlib import Path

from pyscribble import preferences
from pyscribble.ble.transport import (
    BluetoothError,
    Connection,
    Device,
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

log = logging.getLogger(__name__)

Listener = Callable[[str, object], None]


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
        self._connected_device: Device | None = None
        self._listeners: list[Listener] = []
        self._idle_task: asyncio.Task | None = None
        self._connect_task: asyncio.Task | None = None
        self._closed_on_purpose: set[int] = set()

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
                self._connect_task = None
        self.start_scanning()

    def cancel_connect(self) -> None:
        """Abandon a quiet reconnect; the session falls back to scanning."""
        if self._connect_task is not None:
            self._connect_task.cancel()

    def start_scanning(self) -> None:
        self.boards = []
        self._set_state(SessionState.SCANNING)
        self._emit("boards_changed", self.boards)
        self.transport.start_scan(SERVICE_UUID, self._on_found)

    def stop_scanning(self) -> None:
        if self.state is SessionState.SCANNING:
            self.transport.stop_scan()
            self._set_state(SessionState.DISCONNECTED)

    def _on_found(self, device: Device) -> None:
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
        if self.state is SessionState.SCANNING:
            self.transport.stop_scan()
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
            await asyncio.wait_for(client.start(), PAIRING_TIMEOUT)
        except TimeoutError:
            await self._close(connection)
            raise PairingFailed("no answer to the pairing request in time") from None
        except Exception:
            await self._close(connection)
            raise
        try:
            entries = await client.listdir("/")
        except Exception:
            await self._close(connection)
            raise
        if connection.device.name:
            device = connection.device
        self.connection = connection
        self.client = client
        self._connected_device = device
        self.remembered = RememberedBoard(id=device.id, name=device.name)
        preferences.save(self._preferences_path, self.remembered)
        self.files = _editable(entries)
        self._set_state(SessionState.CONNECTED)
        self._emit("files_changed", self.files)

    async def _close(self, connection: Connection) -> None:
        self._closed_on_purpose.add(id(connection))
        await connection.disconnect()

    async def disconnect(self) -> None:
        """An explicit disconnect. The caller has resolved unsaved changes first."""
        self.close_document()
        connection, self.connection, self.client = self.connection, None, None
        self._connected_device = None
        if connection is not None:
            await self._close(connection)
        self._set_state(SessionState.DISCONNECTED)

    # --- dropped connections ---

    def _on_disconnect(self, connection: Connection, error: Exception | None) -> None:
        if id(connection) in self._closed_on_purpose:
            self._closed_on_purpose.discard(id(connection))
            return
        if connection is not self.connection:
            return
        log.warning("connection dropped: %s", error)
        self.connection = None
        self.client = None
        self.saving = False
        self._cancel_idle_timer()
        self._connect_task = asyncio.get_running_loop().create_task(self._recover())

    async def _recover(self) -> None:
        device = self._connected_device
        try:
            if device is not None and await self._try_reconnect(device.id, device.name):
                return
        except asyncio.CancelledError:
            asyncio.current_task().uncancel()
            self._set_state(SessionState.DISCONNECTED)
        finally:
            self._connect_task = None
        self.last_error = DroppedConnection(self.board_name)
        self._emit("error", self.last_error)
        self.start_scanning()

    # --- the file list ---

    async def refresh_files(self) -> None:
        entries = await self._call(self.client.listdir("/"))
        self.files = _editable(entries)
        self._emit("files_changed", self.files)

    async def _call(self, command):
        """Run a client command. If it leaves the client unusable, drop the link and
        reconnect quietly, the same way a dropped connection is handled."""
        client = self.client
        try:
            return await command
        except FileTransferError:
            if (
                client is not None
                and client is self.client
                and client.broken
                and self.state is SessionState.CONNECTED
            ):
                await self._abandon_link()
            raise

    async def _abandon_link(self) -> None:
        connection, self.connection, self.client = self.connection, None, None
        self.saving = False
        self._cancel_idle_timer()
        if connection is not None:
            await self._close(connection)
        self._connect_task = asyncio.get_running_loop().create_task(self._recover())

    # --- the document ---

    async def open_file(self, name: str) -> Document:
        path = "/" + name
        data = await self._call(self.client.read_file(path))
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            raise NotTextFile(name) from None
        mtime = next((entry.mtime_ns for entry in self.files if entry.name == name), 0)
        self._cancel_idle_timer()
        self.document = Document(path, text, text, mtime)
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
        document = self.document
        if document is None or self.saving or self.state is not SessionState.CONNECTED:
            return
        self.saving = True
        self._cancel_idle_timer()
        self._emit("save_started", document)
        snapshot = document.text
        try:
            await self._call(
                self.client.write_file(
                    document.path, snapshot.encode("utf-8"), self._now_ns()
                )
            )
        except Exception as exc:
            self.saving = False
            self.last_error = exc
            self._emit("save_failed", exc)
            raise
        document.board_text = snapshot
        self.saving = False
        self._emit("save_finished", document)
        if document.dirty:  # the user typed during the save
            self._restart_idle_timer()

    async def reload(self) -> None:
        document = self.document
        if document is None:
            return
        data = await self._call(self.client.read_file(document.path))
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
        if self.document is not None:
            self.document = None
            self._emit("document_changed", None)

    # --- idle auto-save ---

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
