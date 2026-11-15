"""The halt book's file: PAPER, LIVE_READ_ONLY and LIVE keep their halt state here (S12-P05; ARCHITECTURE §3.2).

One JSON document per mode (``velocity.halts.v1``, ``velocity.risk.halts``), kept with the tested store from
``resources/`` (``velocity_resources.persistence.DurableJsonStore``, V1's RNA-B03 entry fence):
- **Durable:** every write goes to a temporary file in the same folder, is synced (``F_FULLFSYNC`` on macOS), then
  atomically replaces the file, and the folder is synced. A reader sees the old document or the new one, never part
  of one.
- **Fail closed:** a file that cannot be read (invalid JSON, NaN, duplicate keys, a symlink) raises from ``load``;
  the store then refuses to write over it, so the evidence stays. The halt book turns that into "no new entry" until
  the operator repairs the file. A missing file is a new book.
- **One writer at a time:** ``update`` holds an exclusive lock on ``<name>.lock`` while it reads, changes and writes
  (``velocity.research.jsonl.locked``), so the engine and an operator's command never interleave. Reads take no lock.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Callable, Mapping

from velocity.research.jsonl import locked
from velocity_resources.persistence import DurableJsonStore

log = logging.getLogger(__name__)


class HaltFileError(OSError):
    """The halt file could not be read or written; its text names the cause, never a secret."""


class HaltFile:
    """A persisted ``velocity.risk.halts.HaltStore``."""

    persisted = True

    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        self._file = DurableJsonStore(self.path)

    def __repr__(self) -> str:
        return f"HaltFile({self.path.name})"

    def load(self) -> Mapping[str, Any] | None:
        data = self._file.load()
        if self._file.load_error:
            raise HaltFileError(f"{self.path.name} cannot be read ({self._file.load_error}): repair it first")
        return data

    def update(self, change: Callable[[Mapping[str, Any] | None], Mapping[str, Any]]) -> Mapping[str, Any]:
        with locked(self.path):
            new = change(self.load())
            if not self._file.save(new):
                raise HaltFileError(f"{self.path.name} was not written ({self._file.write_error})")
        log.info("halt state written to %s", self.path.name)
        return new
