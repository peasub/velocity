"""An append-only, hash-chained, fsynced JSON Lines log: the decision ledger (S11-P02, S11-P07; ADR-001,
ARCHITECTURE §§4-5, DATA_CONTRACTS §§3-4).

**Each line** carries:
- ``seq`` (1, 2, 3 …);
- ``prev_hash`` (the previous line's ``hash``, or 64 zeros for the first);
- ``hash`` (the SHA-256 of the line's canonical JSON without ``hash``).

**What it detects:** an edited, deleted-from-the-middle, inserted or reordered line and a torn last line (the chain);
and, through the head anchor ``<name>.head`` written atomically after each append (review F4), a cut-off, emptied or
deleted log, or a log restored without its ``.head``. **What it cannot detect:** a folder restored or lost as a
whole, log and ``.head`` together (an older backup, or a wrong ``ledger_path``): the anchor lives beside the log, so
it goes back with it. The guards there are start-up reconciliation with IBKR (S14) and the intent allocator's own
high-water mark (ARCHITECTURE §5.1 rule 4; Juno's S11-P07 review, must-fix 3). The hash is unkeyed SHA-256, so it
catches accidents and partial edits, not a deliberate rewrite of every line together with the anchor.

**Rules:**
- **One writer per file:** ``open`` takes an exclusive ``flock`` on a sibling ``<name>.lock`` and holds it until
  ``close``; a second opener (another process, or a second ``open`` in this one) gets ``LedgerRefused``.
- **Durable before acting:** ``append`` opens with ``O_APPEND``, writes one whole line and ``fsync``s before it
  returns; when it creates the file (or ``open`` creates its folder), the parent folder is fsynced too. A caller
  acts (sends an order, returns an approval) only after ``append`` has returned. After any failed write or fsync
  the object is broken and refuses every later append: reopen to verify the file.
- **Fail closed at startup:** ``open`` checks the whole chain and the anchor. A torn last line (a crash mid-write), a
  bad hash, a gap in ``seq``, a broken ``prev_hash``, a log behind its anchor, or a non-empty log without one raises
  ``LedgerCorrupt``, and the caller halts new orders. The log is never truncated or repaired silently; repair is an
  operator step (``docs/runbooks/LEDGER_REPAIR.md``). Adopting a log that never had an anchor takes an ``Adoption``
  (the reason and the operator's words), which the ledger records as its next line.
- **Never twice:** a ``decision_id`` already recorded, an ``order_intent`` with an ``intent_id`` already used, an
  ``exec_id`` seen before, or a ``risk_review`` approval consumed twice for the same leg raises ``LedgerRefused``
  before anything is written. One-time ids are non-empty ``str``s and a leg is a ``str`` or an ``int`` (exact types:
  no Enum, Decimal or subclass), and every comparison runs on the plain values stored (review F8; S11-P07 must-fix 1).
- **Complete records:** each kind's required fields are checked (DATA_CONTRACTS §3); a ``decision`` must carry
  the master prompt §46 fields, with model fields written explicitly as none until S10. Floats, bool quantities,
  non-finite Decimals, naive or non-UTC times, time text without a UTC offset (any shape ``fromisoformat`` reads,
  and IBKR's local forms) and unknown types are refused, and the contracts' time fields (``TIME_FIELDS``) must be
  UTC ``datetime``s (ADR-007, ADR-008; S11-P07 should-fix 9).
- **No account number in clear** in any key or value, by the one rule ``velocity.reporting.redact`` masks them
  with; a value under an ``account…`` or ``acct…`` key must be masked (review F9; S11-P07 must-fix 4).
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
from dataclasses import dataclass
from decimal import Decimal
from enum import Enum
from pathlib import Path
from typing import Any, Iterator, Mapping

from velocity.reporting.redact import ACCOUNT_PATTERN as ACCOUNT_IN_CLEAR  # the pattern, for readers and tests
from velocity.reporting.redact import account_numbers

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
    "ledger_adopted": ("reason", "operator_words", "adopted_seq", "adopted_hash"),
}
ACTIONS = frozenset({"NO_TRADE", "WATCH", "BUY", "HOLD", "TRIM", "EXIT"})
VERDICTS = frozenset({"APPROVED", "SHRUNK", "VETOED"})
APPROVING = ("APPROVED", "SHRUNK")

NAIVE_ISO_TIME = re.compile(r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(:\d{2}(\.\d+)?)?$")  # a backstop; _time_text reads more
IBKR_TIME = re.compile(r"\d{8}[ \-]+\d{2}:\d{2}(:\d{2})?(\s+[A-Za-z][\w/+\-]*)?")  # "20261015  14:30:00 US/Eastern"
TIME_FIELDS = ("known_at", "executed_at", "broker_time", "measured_at", "created_at")  # DATA_CONTRACTS §§3-4
HEX64 = re.compile(r"[0-9a-f]{64}")
MASKED_ACCOUNT = re.compile(r"[A-Za-z0-9]{0,2}\*+[A-Za-z0-9]{0,3}")  # "DU*****67" (redact.mask_account), "U****567"


class LedgerCorrupt(RuntimeError):
    """The log on disk fails its checks: halt new orders; the operator decides how to repair it."""


class LedgerRefused(ValueError):
    """A record that must never be written (incomplete, or a second use of a one-time id). Nothing was written."""


@dataclass(frozen=True)
class Adoption:
    """An operator's adoption of a log that never had a head anchor (docs/runbooks/LEDGER_REPAIR.md step 4). Both
    texts go into the ``ledger_adopted`` record, so the chain itself shows who adopted it and why (must-fix 2)."""

    reason: str
    operator_words: str

    def __post_init__(self) -> None:
        if not all(isinstance(t, str) and t.strip() for t in (self.reason, self.operator_words)):
            raise LedgerRefused("an adoption names its reason and the operator's own words")


def _account_key(key: str) -> bool:
    return key.lower().lstrip("_").startswith(("account", "acct"))


def _text(value: str, what: str = "text") -> None:
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:  # a lone surrogate, e.g. from badly decoded PDF text (review note 12)
        raise LedgerRefused(f"{what} that is not valid Unicode (a lone surrogate): decode it first") from None
    if account_numbers(value):
        raise LedgerRefused("an account number in clear: mask it first (velocity.reporting.redact; review F9)")


def _time_text(text: str) -> str | None:
    """Why ``text`` is refused as a time, or None. Any text Python's ``fromisoformat`` reads as a time without an
    offset, or with one other than UTC, and IBKR's local-time forms (Juno's S11-P07 review, should-fix 9). A date
    alone ("2026-10-15") is a session, not a time, and is kept."""
    s = text.strip()
    if not (8 <= len(s) <= 40 and s[:4].isdigit()):
        return None
    if IBKR_TIME.fullmatch(s) or NAIVE_ISO_TIME.match(s):
        return "a time without an offset"
    try:
        dt.date.fromisoformat(s)
        return None
    except ValueError:
        pass
    try:
        offset = dt.datetime.fromisoformat(s).utcoffset()
    except ValueError:
        return None
    if offset is None:
        return "a time without an offset"
    return None if offset == dt.timedelta(0) else "a time with a non-UTC offset"


def _masked(key: str, value: Any) -> None:
    """A value under an account key is masked text, None or a bool; never a number or clear text (F9; must-fix 4)."""
    if isinstance(value, Mapping):
        return  # its own keys are checked as they come
    for v in value if isinstance(value, (list, tuple)) else (value,):
        if not (v is None or isinstance(v, bool) or (isinstance(v, str) and MASKED_ACCOUNT.fullmatch(v))):
            raise LedgerRefused(f"{key}: account numbers are masked before they reach the ledger "
                                "(velocity.reporting.redact.mask_account; review F9)")


def _safe(value: Any) -> None:
    """Refuse, before anything is written, what must never reach the ledger (ADR-007, ADR-008; reviews F8, F9)."""
    if isinstance(value, Mapping):
        for k, v in value.items():
            key = str(k)
            _text(key, "a key")
            if _account_key(key):
                _masked(key, v)
            _safe(v)
        return
    if isinstance(value, (list, tuple)):
        for v in value:
            _safe(v)
        return
    if isinstance(value, Enum):
        _safe(value.value)
        return
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise LedgerRefused("no NaN or Infinity in the ledger (ADR-007)")
        return
    if isinstance(value, dt.datetime):
        if value.tzinfo is None or value.utcoffset() is None:
            raise LedgerRefused("times in the ledger must be timezone-aware (ADR-008)")
        if value.utcoffset() != dt.timedelta(0):
            raise LedgerRefused("times in the ledger must be UTC (ADR-008)")
        return
    if isinstance(value, float):
        raise LedgerRefused("no floats in the ledger: money and quantities are Decimal or int (ADR-007)")
    if isinstance(value, str):
        _text(value)
        why = _time_text(value)
        if why:
            raise LedgerRefused(f"{why} ({value!r}): pass a UTC datetime (ADR-008; review F8, should-fix 9)")
        return
    if value is None or isinstance(value, (int, dt.date)):
        return
    raise LedgerRefused(f"the ledger cannot store a {type(value).__name__}")


def _plain(value: Any) -> Any:
    """The stored form of a value already checked by ``_safe`` (or read back from the file): no checks here, so a
    rule made stricter later never stops an older, valid ledger from opening."""
    if isinstance(value, Mapping):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    if isinstance(value, Enum):
        return _plain(value.value)
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, (dt.datetime, dt.date)):
        return value.isoformat()
    return value


def _dumps(plain: Any) -> str:
    return json.dumps(plain, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def canonical(record: Mapping[str, Any]) -> str:
    """A record's canonical JSON, after the ledger's value checks (``LedgerRefused`` if it could not be stored)."""
    _safe(record)
    return _dumps(_plain(record))


def _digest(record: Mapping[str, Any]) -> str:
    return hashlib.sha256(_dumps(_plain({k: v for k, v in record.items() if k != "hash"})).encode()).hexdigest()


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


_BEHIND = ("it was cut off, emptied or deleted, or restored without its .head; new orders halt "
           "(docs/runbooks/LEDGER_REPAIR.md step 3)")


def _check_anchor(path: Path, records: list[dict[str, Any]], adopt: Any) -> Adoption | None:
    """A log shorter than its anchor was cut off, emptied or deleted: refuse it (review F4). Returns the operator's
    ``Adoption`` when it is to anchor a log that has none."""
    anchor = anchor_path(path)
    if not anchor.exists():
        if not records:
            if adopt:
                raise LedgerRefused(f"{path.name}: nothing to adopt (the log is missing or empty)")
            # A new ledger is anchored before its first line (should-fix 6): a crash during the first append then
            # catches up like any other, and "no anchor beside a non-empty log" always means something was lost.
            _write_anchor(path, 0, GENESIS)
            return None
        if not adopt:
            raise LedgerCorrupt(f"{path.name}: no head anchor beside a non-empty log; new orders halt. If it had one, "
                                f"treat it as lost lines ({_BEHIND}); only a log that never had one is adopted "
                                "(step 4)")
        if type(adopt) is not Adoption:
            raise LedgerRefused("adopting needs Adoption(reason=..., operator_words=...): the ledger records who "
                                "adopted it and why (docs/runbooks/LEDGER_REPAIR.md step 4)")
        return adopt
    try:
        head = json.loads(anchor.read_text(encoding="utf-8"))
        seq, digest = head["seq"], head["hash"]
        if type(seq) is not int or seq < 0 or type(digest) is not str or not HEX64.fullmatch(digest) or (
                (seq == 0) != (digest == GENESIS)):
            raise ValueError("not an anchor")  # e.g. seq -1 once raised IndexError (review note 11)
    except (OSError, ValueError, KeyError, TypeError):
        raise LedgerCorrupt(f"{anchor.name} is unreadable; new orders halt; treat it as lost lines "
                            "(docs/runbooks/LEDGER_REPAIR.md step 3)") from None
    if len(records) < seq or (seq and records[seq - 1]["hash"] != digest):
        raise LedgerCorrupt(f"{path.name} is behind its anchor (seq {len(records)} < {seq}, or a different history): "
                            + _BEHIND)
    if adopt:
        raise LedgerRefused(f"{path.name} has its head anchor: there is nothing to adopt")
    if len(records) > seq:  # a crash between the line's fsync and the anchor's: the line is durable, catch up
        _write_anchor(path, records[-1]["seq"], records[-1]["hash"])
    return None


def _one_time_id(kind: str, field: str, value: Any) -> None:
    if type(value) is not str or not value:
        raise LedgerRefused(f"{kind} {field} must be a non-empty string")


def _leg(value: Any) -> None:
    if type(value) not in (str, int) or value == "":
        raise LedgerRefused("an order_intent leg is a non-empty str or an int, compared as stored (must-fix 1)")


class AppendLog:
    """One ledger file, one writer. Use ``AppendLog.open(path)`` (it locks and verifies the chain before any append)
    and ``close()`` it, or use it as a context manager."""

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
                           and r.get("verdict") in APPROVING and r.get("approval_id")}

    @classmethod
    def open(cls, path: Path | str, *, adopt: Adoption | None = None) -> "AppendLog":
        """Lock, verify the chain and the head anchor. ``adopt=Adoption(...)`` (an operator step, runbook step 4)
        anchors a log that never had an anchor and records the adoption as its next line."""
        path = Path(path).expanduser()  # the configs write "~/velocity-data/…" (must-fix 2)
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
            adoption = _check_anchor(path, records, adopt)
            log = cls(path, records, lock)
            if adoption is not None:
                last = records[-1]
                _write_anchor(path, last["seq"], last["hash"])
                log.append("ledger_adopted", {"reason": adoption.reason, "operator_words": adoption.operator_words,
                                              "adopted_seq": last["seq"], "adopted_hash": last["hash"]})
            return log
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

    def _check(self, kind: str, record: Mapping[str, Any], plain: Mapping[str, Any]) -> None:
        """The record rules. Types are checked on ``record`` as given; every comparison with stored state runs on
        ``plain``, the form that is stored and reloaded (must-fix 1)."""
        if kind not in REQUIRED:
            raise LedgerRefused(f"unknown record kind {kind!r}")
        missing = [k for k in REQUIRED[kind] if k not in record]
        if missing:
            raise LedgerRefused(f"{kind} is missing {', '.join(missing)}")
        if isinstance(record.get("quantity"), bool):
            raise LedgerRefused(f"{kind} quantity must be an int or Decimal, not a bool")
        if kind == "decision":
            _one_time_id(kind, "decision_id", record["decision_id"])
            if plain["decision_id"] in self._decisions:
                raise LedgerRefused(f"decision_id {plain['decision_id']} is already recorded")
            if plain["action"] not in ACTIONS:
                raise LedgerRefused(f"decision action must be one of {sorted(ACTIONS)}")
            if not record["reasons"]:
                raise LedgerRefused("every decision, NO_TRADE included, carries its reasons (OR-6)")
        if kind == "risk_review" and plain["verdict"] not in VERDICTS:
            raise LedgerRefused(f"risk_review verdict must be one of {sorted(VERDICTS)}")
        if kind == "order_intent":
            for field in ("intent_id", "approval_id", "decision_id"):
                _one_time_id(kind, field, record[field])
            _leg(record["leg"])
            if plain["intent_id"] in self._intents:
                raise LedgerRefused(f"intent_id {plain['intent_id']} was already used: it is never reused")
            if (plain["approval_id"], plain["leg"]) in self._legs:
                raise LedgerRefused(f"approval {plain['approval_id']} was already used for leg {plain['leg']}")
            if plain["decision_id"] not in self._decisions:
                raise LedgerRefused(f"order_intent for unknown decision {plain['decision_id']} (review F8)")
            if plain["approval_id"] not in self._approvals:
                raise LedgerRefused(f"order_intent without a recorded approval {plain['approval_id']}: only risk "
                                    "approves")
        if kind == "fill":
            _one_time_id(kind, "exec_id", record["exec_id"])
            if plain["intent_id"] not in self._intents:
                raise LedgerRefused(f"fill for unknown intent {plain['intent_id']} (review F8)")
            if plain["exec_id"] in self._execs:
                raise LedgerRefused(f"exec_id {plain['exec_id']} is already recorded")

    def append(self, kind: str, record: Mapping[str, Any], *, now: dt.datetime | None = None) -> dict[str, Any]:
        """Write one record durably and return a copy with seq, prev_hash and hash. Act on it only after this
        returns."""
        if self._broken:
            raise LedgerCorrupt(f"{self.path.name}: an earlier write failed; new orders halt; reopen to verify")
        if self._lock is None:
            raise LedgerRefused(f"{self.path.name} is closed")
        written_at = now or dt.datetime.now(dt.timezone.utc)
        if not isinstance(record, Mapping):
            raise LedgerRefused("a ledger record is a mapping of fields")
        for field in TIME_FIELDS:  # the contracts' own time fields are UTC datetimes, never text (should-fix 9)
            if field in record and not isinstance(record[field], dt.datetime):
                raise LedgerRefused(f"{kind} {field} must be a UTC datetime, not {type(record[field]).__name__}")
        if not isinstance(written_at, dt.datetime):
            raise LedgerRefused("now is a UTC datetime")
        _safe(record)  # value safety first: floats, NaN, naive or non-UTC times, accounts in clear
        _safe(written_at)
        plain = _plain(record)
        self._check(kind, record, plain)
        full = dict(plain)
        full.update(kind=kind, seq=len(self._records) + 1, prev_hash=self.head, written_at=_plain(written_at))
        full["hash"] = _digest(full)
        line = (_dumps(full) + "\n").encode("utf-8")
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
        if kind == "risk_review" and full.get("verdict") in APPROVING and full.get("approval_id"):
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
