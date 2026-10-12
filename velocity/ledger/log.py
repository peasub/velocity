"""An append-only, hash-chained, fsynced JSON Lines log (S11-P02; ADR-001, ARCHITECTURE §5, DATA_CONTRACTS §§3-4).

**Each line** carries:
- ``seq`` (1, 2, 3 …);
- ``prev_hash`` (the previous line's ``hash``, or 64 zeros for the first);
- ``hash`` (the SHA-256 of the line's canonical JSON without ``hash``).

**What it detects:** an edited, deleted-from-the-middle, inserted or reordered line, a torn last line, and (through
the head anchor ``<name>.head``, written atomically after each append; review F4) a cut-off tail, an emptied file or a
restore from an older copy. The hash is unkeyed SHA-256, so it catches accidents and partial edits, not a deliberate
rewrite of every line together with the anchor.

**Rules:**
- **One writer per file:** ``open`` takes an exclusive ``flock`` on a sibling ``<name>.lock`` and holds it until
  ``close``; a second opener (another process, or a second ``open`` in this one) gets ``LedgerRefused``.
- **Durable before acting:** ``append`` opens with ``O_APPEND``, writes one whole line and ``fsync``s before it
  returns; when it creates the file (or ``open`` creates its folder), the parent folder is fsynced too. A caller
  acts (sends an order, returns an approval) only after ``append`` has returned. After any failed write or fsync
  the object is broken and refuses every later append: reopen to verify the file.
- **Fail closed at startup:** ``open`` checks the whole chain. A torn last line (a crash mid-write), a bad hash, a
  gap in ``seq`` or a broken ``prev_hash`` raises ``LedgerCorrupt``, and the caller halts new orders. The log is
  never truncated or repaired silently; repair is an operator step.
- **Never twice:** a ``decision_id`` already recorded, an ``order_intent`` with an ``intent_id`` already used, an
  ``exec_id`` seen before, or a ``risk_review`` approval consumed twice for the same leg raises
  ``LedgerRefused`` before anything is written. One-time ids must be non-empty strings.
- **Complete records:** each kind's required fields are checked (DATA_CONTRACTS §3); a ``decision`` must carry
  the master prompt §46 fields, with model fields written explicitly as none until S10. Floats, bool quantities,
  non-finite Decimals, naive or non-UTC times and unknown types are refused (ADR-007, ADR-008).
- **Readers get copies:** ``append`` and ``records`` return deep copies, so a reader cannot change ledger state.
"""

from __future__ import annotations

import copy
import datetime as dt
import fcntl
import hashlib
import json
import os
import re
from decimal import Decimal
from enum import Enum
from pathlib import Path
from typing import Any, Iterator, Mapping

GENESIS = "0" * 64
REQUIRED: dict[str, tuple[str, ...]] = {
    "decision": ("decision_id", "as_of", "security_id", "action", "reasons", "inputs", "mode", "engine_version",
                 "config_hash", "research_engine_key", "feature_versions", "feature_snapshot_ref", "strategy_version",
                 "regime", "portfolio_state_ref", "risk_state_ref", "model_id", "model_version", "prediction",
                 "calibration"),
    "risk_review": ("decision_id", "stage", "verdict", "mode", "risk_hash"),
    "order_intent": ("intent_id", "approval_id", "decision_id", "leg", "purpose", "security_id", "side", "type",
                     "quantity", "mode"),
    "order_event": ("intent_id", "state", "known_at"),
    "fill": ("intent_id", "exec_id", "quantity", "price", "commission", "executed_at", "known_at"),
    "config_loaded": ("mode", "config_hash", "git_commit"),
    "config_changed": ("config_hash", "previous_config_hash", "changed_keys"),
    "outcome": ("decision_id", "horizon", "measured_at"),
}
ACTIONS = frozenset({"NO_TRADE", "WATCH", "BUY", "HOLD", "TRIM", "EXIT"})
VERDICTS = frozenset({"APPROVED", "SHRUNK", "VETOED"})


class LedgerCorrupt(RuntimeError):
    """The log on disk fails its checks: halt new orders; the operator decides how to repair it."""


class LedgerRefused(ValueError):
    """A record that must never be written (incomplete, or a second use of a one-time id). Nothing was written."""


ACCOUNT_IN_CLEAR = re.compile(r"\b(?:DU|U|DF|F)\d{6,}\b")
NAIVE_ISO_TIME = re.compile(r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(:\d{2}(\.\d+)?)?$")
ACCOUNT_KEYS = frozenset({"account", "account_id", "acct"})


def _plain(value: Any) -> Any:
    if isinstance(value, Mapping):
        out = {}
        for k, v in value.items():
            if str(k).lower() in ACCOUNT_KEYS and isinstance(v, str) and ACCOUNT_IN_CLEAR.search(v):
                raise LedgerRefused(f"{k}: account numbers are masked before they reach the ledger (review F9)")
            out[str(k)] = _plain(v)
        return out
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise LedgerRefused("no NaN or Infinity in the ledger (ADR-007)")
        return str(value)
    if isinstance(value, (dt.datetime, dt.date)):
        if isinstance(value, dt.datetime) and value.tzinfo is None:
            raise LedgerRefused("times in the ledger must be timezone-aware (ADR-008)")
        if isinstance(value, dt.datetime) and value.utcoffset() != dt.timedelta(0):
            raise LedgerRefused("times in the ledger must be UTC (ADR-008)")
        return value.isoformat()
    if isinstance(value, Enum):
        return _plain(value.value)
    if isinstance(value, float):
        raise LedgerRefused("no floats in the ledger: money and quantities are Decimal or int (ADR-007)")
    if isinstance(value, str):
        if ACCOUNT_IN_CLEAR.search(value):
            raise LedgerRefused("an account number in clear: mask it first (velocity.reporting.redact; review F9)")
        if NAIVE_ISO_TIME.match(value):
            raise LedgerRefused(f"a time without an offset ({value!r}): pass a UTC datetime (ADR-008; review F8)")
        return value
    if value is None or isinstance(value, int):
        return value
    raise LedgerRefused(f"the ledger cannot store a {type(value).__name__}")


def canonical(record: Mapping[str, Any]) -> str:
    return json.dumps(_plain(record), sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _digest(record: Mapping[str, Any]) -> str:
    return hashlib.sha256(canonical({k: v for k, v in record.items() if k != "hash"}).encode()).hexdigest()


def _fsync_dir(path: Path) -> None:
    """Make a new directory entry durable: POSIX fsync(2) syncs a file's data, not the folder that names it."""
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def anchor_path(path: Path) -> Path:
    return path.with_name(path.name + ".head")


def _write_anchor(path: Path, seq: int, head: str) -> None:
    """Record the newest seq and hash beside the log, atomically (temp file, fsync, rename, folder fsync)."""
    anchor, tmp = anchor_path(path), path.with_name(path.name + ".head.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.write(fd, json.dumps({"seq": seq, "hash": head}).encode())
        os.fsync(fd)
    finally:
        os.close(fd)
    os.replace(tmp, anchor)
    _fsync_dir(path.parent)


def _check_anchor(path: Path, records: list[dict[str, Any]], adopt: bool) -> None:
    """A log shorter than its anchor was cut off, emptied or restored from an old copy: refuse it (review F4)."""
    anchor = anchor_path(path)
    if not anchor.exists():
        if records and not adopt:
            raise LedgerCorrupt(f"{path.name}: no head anchor beside a non-empty log; new orders halt "
                                "(an operator adopts it with AppendLog.open(path, adopt=True); docs/runbooks/LEDGER_REPAIR.md)")
        if records:
            _write_anchor(path, records[-1]["seq"], records[-1]["hash"])
        return
    try:
        head = json.loads(anchor.read_text(encoding="utf-8"))
        seq, digest = int(head["seq"]), str(head["hash"])
    except (OSError, ValueError, KeyError, TypeError):
        raise LedgerCorrupt(f"{anchor.name} is unreadable; new orders halt") from None
    if len(records) < seq or (seq and records[seq - 1]["hash"] != digest):
        raise LedgerCorrupt(f"{path.name} is behind its anchor (seq {len(records)} < {seq}, or a different history): "
                            "it was cut off, emptied or restored from an old copy; new orders halt")
    if len(records) > seq:  # a crash between the line's fsync and the anchor's: the line is durable, catch up
        _write_anchor(path, records[-1]["seq"], records[-1]["hash"])


def _one_time_id(kind: str, field: str, value: Any) -> None:
    if not isinstance(value, str) or not value:
        raise LedgerRefused(f"{kind} {field} must be a non-empty string")


class AppendLog:
    """One ledger or journal file, one writer. Use ``AppendLog.open(path)`` (it locks and verifies the chain before
    any append) and ``close()`` it, or use it as a context manager."""

    def __init__(self, path: Path, records: list[dict[str, Any]], lock: Any = None) -> None:
        self.path = Path(path)
        self._lock = lock
        self._broken = False
        self._records = records
        self._decisions = {r["decision_id"] for r in records if r.get("kind") == "decision"}
        self._intents = {r["intent_id"] for r in records if r.get("kind") == "order_intent"}
        self._execs = {r["exec_id"] for r in records if r.get("kind") == "fill"}
        self._legs = {(r["approval_id"], r["leg"]) for r in records if r.get("kind") == "order_intent"}
        self._approvals = {r["approval_id"] for r in records if r.get("kind") == "risk_review"
                           and r.get("verdict") in ("APPROVED", "SHRUNK") and r.get("approval_id")}

    @classmethod
    def open(cls, path: Path, *, adopt: bool = False) -> "AppendLog":
        """Lock, verify the chain and the head anchor. ``adopt=True`` (an operator step) anchors an existing log."""
        path = Path(path)
        missing = [d for d in (path.parent, *path.parent.parents) if not d.exists()]
        path.parent.mkdir(parents=True, exist_ok=True)
        for d in reversed(missing):
            _fsync_dir(d.parent)
        lock = open(path.with_name(path.name + ".lock"), "a")
        try:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            lock.close()
            raise LedgerRefused(f"{path.name} is already open for writing: one writer per file") from None
        try:
            records = cls._verify(path)
            _check_anchor(path, records, adopt)
            return cls(path, records, lock)
        except BaseException:
            lock.close()
            raise

    @staticmethod
    def _verify(path: Path) -> list[dict[str, Any]]:
        records: list[dict[str, Any]] = []
        if not path.exists():
            return records
        raw = path.read_bytes()
        if raw and not raw.endswith(b"\n"):
            raise LedgerCorrupt(f"{path.name}: the last line is torn (a crash mid-write); new orders halt")
        prev = GENESIS
        # Split on b"\n" only: str.splitlines() also splits on U+2028, U+2029 and U+0085 inside text (review F2).
        for n, line in enumerate(raw.split(b"\n")[:-1], 1):
            try:
                rec = json.loads(line.decode("utf-8"))
            except ValueError:
                raise LedgerCorrupt(f"{path.name}: line {n} is not JSON") from None
            if rec.get("seq") != n or rec.get("prev_hash") != prev or rec.get("hash") != _digest(rec):
                raise LedgerCorrupt(f"{path.name}: the hash chain breaks at line {n}; new orders halt")
            prev = rec["hash"]
            records.append(rec)
        return records

    def close(self) -> None:
        """Release the single-writer lock. The object refuses appends afterwards."""
        if self._lock is not None:
            self._lock.close()
            self._lock = None

    def __enter__(self) -> "AppendLog":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    @property
    def head(self) -> str:
        return self._records[-1]["hash"] if self._records else GENESIS

    def _check(self, kind: str, record: Mapping[str, Any]) -> None:
        if kind not in REQUIRED:
            raise LedgerRefused(f"unknown record kind {kind!r}")
        missing = [k for k in REQUIRED[kind] if k not in record]
        if missing:
            raise LedgerRefused(f"{kind} is missing {', '.join(missing)}")
        if isinstance(record.get("quantity"), bool):
            raise LedgerRefused(f"{kind} quantity must be an int or Decimal, not a bool")
        if kind == "decision":
            _one_time_id(kind, "decision_id", record["decision_id"])
            if record["decision_id"] in self._decisions:
                raise LedgerRefused(f"decision_id {record['decision_id']} is already recorded")
            if record["action"] not in ACTIONS:
                raise LedgerRefused(f"decision action must be one of {sorted(ACTIONS)}")
            if not record["reasons"]:
                raise LedgerRefused("every decision, NO_TRADE included, carries its reasons (OR-6)")
        if kind == "risk_review" and record["verdict"] not in VERDICTS:
            raise LedgerRefused(f"risk_review verdict must be one of {sorted(VERDICTS)}")
        if kind == "order_intent":
            _one_time_id(kind, "intent_id", record["intent_id"])
            if record["intent_id"] in self._intents:
                raise LedgerRefused(f"intent_id {record['intent_id']} was already used: it is never reused")
            if (record["approval_id"], record["leg"]) in self._legs:
                raise LedgerRefused(f"approval {record['approval_id']} was already used for leg {record['leg']}")
            if record["decision_id"] not in self._decisions:
                raise LedgerRefused(f"order_intent for unknown decision {record['decision_id']} (review F8)")
            if record["approval_id"] not in self._approvals:
                raise LedgerRefused(f"order_intent without a recorded approval {record['approval_id']}: only risk approves")
        if kind == "fill":
            _one_time_id(kind, "exec_id", record["exec_id"])
            if record["intent_id"] not in self._intents:
                raise LedgerRefused(f"fill for unknown intent {record['intent_id']} (review F8)")
            if record["exec_id"] in self._execs:
                raise LedgerRefused(f"exec_id {record['exec_id']} is already recorded")

    def append(self, kind: str, record: Mapping[str, Any], *, now: dt.datetime | None = None) -> dict[str, Any]:
        """Write one record durably and return a copy with seq, prev_hash and hash. Act on it only after this
        returns."""
        if self._broken:
            raise LedgerCorrupt(f"{self.path.name}: an earlier write failed; new orders halt; reopen to verify")
        if self._lock is None:
            raise LedgerRefused(f"{self.path.name} is closed")
        plain = _plain(record)  # value safety first: floats, NaN, naive or non-UTC times, accounts in clear
        self._check(kind, record)
        full = dict(plain)
        full.update(kind=kind, seq=len(self._records) + 1, prev_hash=self.head,
                    written_at=_plain(now or dt.datetime.now(dt.timezone.utc)))
        full["hash"] = _digest(full)
        line = (canonical(full) + "\n").encode("utf-8")
        created = not self.path.exists()
        try:
            fd = os.open(self.path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
            try:
                written = os.write(fd, line)
                if written != len(line):
                    raise LedgerCorrupt(f"{self.path.name}: short write; new orders halt")
                os.fsync(fd)
            finally:
                os.close(fd)
            if created:
                _fsync_dir(self.path.parent)
            _write_anchor(self.path, full["seq"], full["hash"])
        except BaseException:
            self._broken = True  # disk and memory may differ now: never append after a torn or unsynced line
            raise
        self._records.append(full)
        if kind == "decision":
            self._decisions.add(full["decision_id"])
        if kind == "risk_review" and full.get("verdict") in ("APPROVED", "SHRUNK") and full.get("approval_id"):
            self._approvals.add(full["approval_id"])
        if kind == "order_intent":
            self._intents.add(full["intent_id"])
            self._legs.add((full["approval_id"], full["leg"]))
        if kind == "fill":
            self._execs.add(full["exec_id"])
        return copy.deepcopy(full)

    def records(self, kind: str | None = None) -> Iterator[dict[str, Any]]:
        """Deep copies of the records, oldest first: editing them never changes the ledger (review F7)."""
        return (copy.deepcopy(r) for r in self._records if kind is None or r["kind"] == kind)

    def intent_used(self, intent_id: str) -> bool:
        return intent_id in self._intents
