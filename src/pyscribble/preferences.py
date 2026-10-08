"""The one thing the app remembers between launches: the last board."""

from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass
from pathlib import Path

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class RememberedBoard:
    id: str
    name: str | None


def load(path: Path) -> RememberedBoard | None:
    """The remembered board, or None if the file is missing or unusable."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as exc:
        log.warning("ignoring unreadable %s: %s", path, exc)
        return None
    if not isinstance(raw, dict) or not isinstance(raw.get("id"), str):
        log.warning("ignoring %s: not a remembered board", path)
        return None
    name = raw.get("name")
    return RememberedBoard(id=raw["id"], name=name if isinstance(name, str) else None)


def save(path: Path, board: RememberedBoard) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(asdict(board)), encoding="utf-8")
