"""Durable, atomic JSON writes (fsync file AND directory) and a strict JSON reader.

STATUS: PROVEN in V1 -> PORTED+TESTED

PROVENANCE
    V1 path:   durable_json.py ("[DAILY AUDIT FIX] Durable replacement for financial
               lifecycle journals"); used by V1's state.py, exit accounting and margin-debt
               journals on the live money path.
    V1 commit: a454538f
    V1 tests:  tests/test_state_durability.py (11 tests, all passed on unchanged code
               before extraction), notably: disk failure leaves the last durable file intact
               with no temp files; a failed file OR directory fsync is reported as failure;
               the written file is mode 0600.

GUARANTEES
    * ``write_bytes`` writes to a temp file in the SAME directory (``mkstemp``, mode 0600),
      flushes and fsyncs it, atomically ``os.replace``s it over the target, then fsyncs the
      directory. It returns only after all of that; any failure raises and the temp file
      is removed. Readers never see a partial file.
    * A symlinked target is refused (``ValueError("journal_symlink")``).
    * ``write_json`` refuses NaN/Infinity (``allow_nan=False``) and sorts keys, so equal
      payloads produce identical bytes.

CHANGES MADE IN EXTRACTION
    * ``write_json`` encodes finite ``Decimal`` values as strings (V1 raised TypeError and
      callers stringified by hand); a non-finite Decimal raises ``ValueError``.
    * Paths may be ``str`` or ``Path``.
    * New ``read_json_strict``: rejects symlinks, NaN/Infinity tokens, duplicate keys and a
      non-object top level - the read-side counterpart V1 implemented inside state.py.

CHANGES AFTER EXTRACTION
    * 2026-11-06 (Velocity S11-P07; Juno's S11-P07 review, should-fix 7): on macOS the file and the directory are
      synced with ``fcntl(F_FULLFSYNC)``, because there ``fsync`` hands the data to the drive, which may write it
      later and out of order (Apple's fsync(2) manual page, INFERRED; not run on macOS in the cloud session). A
      volume without it (EINVAL, ENOTSUP, ENOTTY) falls back to ``fsync``; any other error is raised, as before.
      The helper is public, ``full_fsync``: ``velocity.ledger`` syncs its log, anchor and folder with it, so the
      barrier lives in one place.
    * 2026-11-06 (Velocity S11-P07; Juno's S11-P07 review round 2, R2-4): the fallback to ``fsync`` logs a WARNING,
      once per volume in a process, so a runtime volume without ``F_FULLFSYNC`` (the iMac's, to be checked) is seen
      rather than silent.

KNOWN LIMITATIONS
    * POSIX semantics (macOS/Linux). On a directory fsync failure the new file may already
      be in place; the call still raises, so callers must treat the state as "not known
      durable" (the fenced store does).
    * No cross-process locking: one writer per file.
"""
from __future__ import annotations

import errno
import fcntl
import json
import logging
import os
import sys
import tempfile
from decimal import Decimal
from pathlib import Path
from typing import Any, Dict, Union

__all__ = ["write_json", "write_bytes", "read_json_strict", "full_fsync"]

PathLike = Union[str, "os.PathLike[str]"]
_FULLFSYNC = getattr(fcntl, "F_FULLFSYNC", None) if sys.platform == "darwin" else None
_UNSUPPORTED = frozenset({errno.EINVAL, errno.ENOTSUP, errno.ENOTTY, getattr(errno, "EOPNOTSUPP", errno.ENOTSUP)})
_LOG = logging.getLogger(__name__)
_FELL_BACK: set[int | None] = set()  # the volumes (st_dev) whose fallback to fsync was logged in this process


def full_fsync(fd: int) -> None:
    """Make ``fd``'s data durable: ``fsync``, or on macOS ``fcntl(F_FULLFSYNC)`` (see CHANGES AFTER EXTRACTION)."""
    if _FULLFSYNC is not None:
        try:
            fcntl.fcntl(fd, _FULLFSYNC)
            return
        except OSError as exc:
            if exc.errno not in _UNSUPPORTED:
                raise
            _warn_fallback(fd, exc.errno)
    os.fsync(fd)


def _warn_fallback(fd: int, code: int) -> None:
    """One WARNING per volume: the fallback is logged, never silent (R2-4). The log never stops the sync."""
    try:
        volume: int | None = os.fstat(fd).st_dev
    except OSError:
        volume = None
    if volume not in _FELL_BACK:
        _FELL_BACK.add(volume)
        _LOG.warning("F_FULLFSYNC is not supported on volume %s (%s): falling back to fsync, which on macOS is not a "
                     "write barrier (durable_json; logged once per volume)", volume, errno.errorcode.get(code, code))


def _default(obj: Any) -> Any:
    if isinstance(obj, Decimal):
        if not obj.is_finite():
            raise ValueError("nonfinite_decimal")
        return str(obj)
    raise TypeError(f"Object of type {type(obj).__name__} is not JSON serializable")


def write_json(path: PathLike, payload: Dict[str, Any]) -> None:
    """Acknowledge only after file and directory fsync; never swallow failure."""
    encoded = json.dumps(payload, indent=2, sort_keys=True, allow_nan=False, default=_default).encode("utf-8")
    write_bytes(path, encoded)


def write_bytes(path: PathLike, encoded: bytes) -> None:
    """Atomically replace ``path`` with ``encoded`` without partial tails."""
    path = Path(path)
    if path.is_symlink():
        raise ValueError("journal_symlink")
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=path.name + ".tmp.", dir=path.parent)
    temporary = Path(name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(encoded)
            handle.flush()
            full_fsync(handle.fileno())
        os.replace(temporary, path)
        directory_fd = os.open(path.parent, os.O_RDONLY)
        try:
            full_fsync(directory_fd)
        finally:
            os.close(directory_fd)
    finally:
        temporary.unlink(missing_ok=True)


def _no_constants(token: str) -> Any:
    raise ValueError(f"nonfinite_json_constant:{token}")


def _no_duplicates(pairs: Any) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for key, value in pairs:
        if key in out:
            raise ValueError(f"duplicate_json_key:{key}")
        out[key] = value
    return out


def read_json_strict(path: PathLike) -> Dict[str, Any]:
    """Read a JSON object strictly. Raises ``FileNotFoundError`` when absent and
    ``ValueError`` for a symlink, invalid JSON, NaN/Infinity, duplicate keys or a
    non-object top level."""
    path = Path(path)
    if path.is_symlink():
        raise ValueError("journal_symlink")
    text = path.read_text(encoding="utf-8")
    try:
        data = json.loads(text, parse_constant=_no_constants, object_pairs_hook=_no_duplicates)
    except json.JSONDecodeError as exc:
        raise ValueError(f"invalid_json:{exc.msg}") from exc
    if not isinstance(data, dict):
        raise ValueError("invalid_top_level")
    return data
