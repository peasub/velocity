"""Durable JSON state store with an ENTRY FENCE: a persistence failure blocks new risk.

STATUS: PROVEN pattern in V1 -> PORTED+TESTED (generic re-statement of V1 state.py)

PROVENANCE
    V1 path:   state.py (state_save, state_load, entry_persistence_blocker, RNA-B03
               "persistence failures must not masquerade as durable FLAT truth")
    V1 commit: a454538f
    V1 tests:  tests/test_state_durability.py (11 tests, all passed on unchanged code before
               extraction). The generic behaviours are ported to tests/test_fenced_store.py;
               V1's bot-specific fields (positions, TP fills, protections) are not.

THE PATTERN
    * ``load()``: a missing file is a fresh start (``None``, no blocker). ANY other failure
      - unreadable, invalid JSON, NaN/Infinity, duplicate keys, not an object, or the
      caller's ``validator`` raising - LATCHES ``load_error`` and returns ``None``.
    * While ``load_error`` is latched, ``save()`` refuses: a fresh default must never
      overwrite unreadable prior state; the original bytes are the evidence. Recovery is
      explicit: ``quarantine_unreadable()`` renames the file aside (never deletes it) and
      clears the latch.
    * ``save()`` validates (finite numbers only, then the caller's ``validator``) BEFORE
      writing, writes durably (``durable_json.write_json``), and on any failure records
      ``write_error`` and returns ``False``. The next successful save clears it.
    * ``entry_blocker()`` returns ``""`` only when state is known durable. Callers check it
      before submitting any order that adds risk ("persist intent before every broker
      call; block new entries after a failed write").

CHANGES MADE IN EXTRACTION
    * Generic class instead of V1's BotState-specific functions; a ``validator`` callback
      replaces V1's hand-written field checks.
    * New ``quarantine_unreadable()`` (V1 left recovery to a manual file operation).

KNOWN LIMITATIONS
    * Single writer per file; no locking. Payloads must be JSON objects; Decimal values are
      written as strings and come back as strings (convert in your schema layer).
"""
from __future__ import annotations

import math
import os
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any, Callable, Dict, Mapping, Optional, Union

from .durable_json import read_json_strict, write_json

__all__ = ["DurableJsonStore", "validate_finite_numbers"]

Validator = Callable[[Mapping[str, Any]], None]


def validate_finite_numbers(value: Any) -> None:
    """Raise ``ValueError`` if any float or Decimal anywhere in ``value`` is non-finite."""
    if isinstance(value, Decimal) and not value.is_finite():
        raise ValueError("nonfinite_decimal")
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("nonfinite_float")
    if isinstance(value, Mapping):
        for child in value.values():
            validate_finite_numbers(child)
    elif isinstance(value, (list, tuple)):
        for child in value:
            validate_finite_numbers(child)


class DurableJsonStore:
    """One durable JSON document with load/save latches and an entry fence."""

    def __init__(self, path: Union[str, "os.PathLike[str]"], *, validator: Optional[Validator] = None) -> None:
        self.path = Path(path)
        self._validator = validator
        self.load_error = ""
        self.write_error = ""

    # ------------------------------------------------------------ load / save

    def load(self) -> Optional[Dict[str, Any]]:
        """Return the stored object, ``None`` for a fresh start or a latched failure."""
        try:
            data = read_json_strict(self.path)
        except FileNotFoundError:
            self.load_error = ""
            return None
        except Exception as exc:  # unreadable, invalid, symlink, permission ...
            self.load_error = type(exc).__name__ if not str(exc) else f"{type(exc).__name__}:{exc}"
            return None
        try:
            validate_finite_numbers(data)
            if self._validator is not None:
                self._validator(data)
        except Exception as exc:
            self.load_error = f"{type(exc).__name__}:{exc}"
            return None
        self.load_error = ""
        return data

    def save(self, payload: Mapping[str, Any]) -> bool:
        """Durably write ``payload``; ``False`` (with ``write_error``) on any failure."""
        if self.load_error:
            return False
        try:
            if not isinstance(payload, Mapping):
                raise ValueError("payload_not_an_object")
            validate_finite_numbers(payload)
            if self._validator is not None:
                self._validator(payload)
            write_json(self.path, dict(payload))
        except Exception as exc:
            self.write_error = type(exc).__name__
            return False
        self.write_error = ""
        return True

    # ------------------------------------------------------------ fence

    def entry_blocker(self) -> str:
        """``""`` when state is known durable; otherwise the reason new risk is blocked."""
        if self.load_error:
            return "state_load_failed:" + self.load_error
        if self.write_error:
            return "state_save_failed:" + self.write_error
        return ""

    # ------------------------------------------------------------ recovery

    def quarantine_unreadable(self, *, now: Optional[datetime] = None) -> Optional[Path]:
        """Rename an unreadable state file aside (evidence kept) and clear the load latch.

        Returns the quarantine path, or ``None`` when nothing was latched or no file exists.
        """
        if not self.load_error:
            return None
        stamp = (now or datetime.now(timezone.utc)).strftime("%Y%m%dT%H%M%SZ")
        target = self.path.with_name(f"{self.path.name}.unreadable.{stamp}")
        if self.path.exists() or self.path.is_symlink():
            if target.exists():
                raise FileExistsError(str(target))
            os.replace(self.path, target)
        else:
            target = None  # type: ignore[assignment]
        self.load_error = ""
        return target
