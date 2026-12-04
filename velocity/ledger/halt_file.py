"""The halt book's file: PAPER, LIVE_READ_ONLY and LIVE keep their halt state here (S12-P05; ARCHITECTURE §3.2).

One JSON document per mode (``velocity.halts.v1``, ``velocity.risk.halts``), kept with the tested store from
``resources/`` (``velocity_resources.persistence.DurableJsonStore``, V1's RNA-B03 entry fence):
- **Durable:** every write goes to a temporary file in the same folder, is synced (``F_FULLFSYNC`` on macOS), then
  atomically replaces the file, and the folder is synced. A reader sees the old document or the new one, never part
  of one.
- **Fail closed:** a file that cannot be read (invalid JSON, NaN, duplicate keys, a symlink) raises from ``load``;
  the store then refuses to write over it, so the evidence stays. The halt book turns that into "no new entry" until
  the operator repairs the file. A missing file is a new book; in PAPER, LIVE_READ_ONLY and LIVE risk checks the book
  against the mode's ledger at every read, so a deleted or older file that lacks a halt the ledger records blocks
  every entry (``velocity.risk.halt_history``; Vera's S12-P07 finding F1, S14-P09).
- **One writer at a time:** ``update`` holds an exclusive lock on ``<name>.lock`` while it reads, changes and writes
  (``velocity.research.jsonl.locked``), so the engine and an operator's command never interleave. Reads take no lock.
- **One file per mode, at a path fixed in code** (``halt_path``; S14-P09, ARCHITECTURE §2): ``~/velocity-data/halts/``
  ``paper.json``, ``live_read_only.json`` or ``live.json``, as ``velocity.config.loader.LOCAL_SETTINGS`` is fixed. The
  operator's command tool (``scripts/velocity_kill.py``) takes it from here, and the engine's PAPER and LIVE wiring
  must too (S13/S17, not built), so a command is never written to a file the engine does not read. DEV and BACKTEST
  keep their halts in memory.
- **Repair** (``docs/runbooks/KILL_COMMAND.md``): restore the last good copy; never delete the file, since deleting
  erases every halt, the peak and every release.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Callable, Mapping

from velocity.research.jsonl import locked
from velocity_resources.persistence import DurableJsonStore

log = logging.getLogger(__name__)
HALT_FOLDER = Path.home() / "velocity-data" / "halts"  # fixed in code: never follows a setting (S14-P09)
HALT_MODES = ("PAPER", "LIVE_READ_ONLY", "LIVE")  # the modes that keep a halt file (= halts.CONNECTED_MODES, tested)


def halt_path(mode: str, folder: Path = HALT_FOLDER) -> Path:
    """The mode's halt file. ValueError for DEV, BACKTEST or an unknown mode: they have none, so nothing may write
    one for them (ambiguity fails closed)."""
    if mode not in HALT_MODES:
        raise ValueError(f"{mode!r} keeps no halt file: only {', '.join(HALT_MODES)} do (DEV and BACKTEST keep their "
                         "halts in memory)")
    return Path(folder) / f"{mode.lower()}.json"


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
