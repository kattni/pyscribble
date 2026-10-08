"""One open file."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Document:
    path: str
    board_text: str
    """The text as last read from, or written to, the board."""
    text: str
    """The text as it is in the editor now."""
    mtime_ns: int = 0
    """Modification time from the board's listing, kept for later conflict checks."""

    @property
    def name(self) -> str:
        return self.path.rsplit("/", 1)[-1]

    @property
    def dirty(self) -> bool:
        return self.text != self.board_text
