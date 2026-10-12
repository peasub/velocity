"""An append-only, hash-chained, fsynced JSON Lines log (S11-P02; ADR-001, ARCHITECTURE §5, DATA_CONTRACTS §§3-4).

**Each line** carries:
- ``seq`` (1, 2, 3 …);
- ``prev_hash`` (the previous line's ``hash``, or 64 zeros for the first);
- ``hash`` (the SHA-256 of the line's canonical JSON without ``hash``).

**Rules:**
- **Durable before acting:** ``append`` opens with ``O_APPEND``, writes one whole line and ``fsync``s before it
  returns. A caller acts (sends an order, returns an approval) only after ``append`` has returned.
- **Fail closed at startup:** ``open`` checks the whole chain. A torn last line (a crash mid-write), a bad hash, a
  gap in ``seq`` or a broken ``prev_hash`` raises ``LedgerCorrupt``, and the caller halts new orders. The log is
  never truncated or repaired silently; repair is an operator step.
- **Never twice:** an ``order_intent`` with an ``intent_id`` already used, an ``exec_id`` seen before, or a
  ``risk_review`` approval consumed twice for the same leg raises ``LedgerRefused`` before anything is written.
- **Complete records:** each kind's required fields are checked (DATA_CONTRACTS §3); a ``decision`` must carry
  the master prompt §46 fields, with model fields written explicitly as none until S10.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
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


def _plain(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, (dt.datetime, dt.date)):
        if isinstance(value, dt.datetime) and value.tzinfo is None:
            raise LedgerRefused("times in the ledger must be timezone-aware (ADR-008)")
        return value.isoformat()
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, float):
        raise LedgerRefused("no floats in the ledger: money and quantities are Decimal or int (ADR-007)")
    return value


def canonical(record: Mapping[str, Any]) -> str:
    return json.dumps(_plain(record), sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _digest(record: Mapping[str, Any]) -> str:
    return hashlib.sha256(canonical({k: v for k, v in record.items() if k != "hash"}).encode()).hexdigest()


class AppendLog:
    """One ledger or journal file. Use ``AppendLog.open(path)``: it verifies the chain before any append."""

    def __init__(self, path: Path, records: list[dict[str, Any]]) -> None:
        self.path = Path(path)
        self._records = records
        self._intents = {r["intent_id"] for r in records if r.get("kind") == "order_intent"}
        self._execs = {r["exec_id"] for r in records if r.get("kind") == "fill"}
        self._legs = {(r["approval_id"], r["leg"]) for r in records if r.get("kind") == "order_intent"}

    @classmethod
    def open(cls, path: Path) -> "AppendLog":
        path = Path(path)
        records: list[dict[str, Any]] = []
        if path.exists():
            raw = path.read_bytes()
            if raw and not raw.endswith(b"\n"):
                raise LedgerCorrupt(f"{path.name}: the last line is torn (a crash mid-write); new orders halt")
            prev = GENESIS
            for n, line in enumerate(raw.decode("utf-8").splitlines(), 1):
                try:
                    rec = json.loads(line)
                except ValueError:
                    raise LedgerCorrupt(f"{path.name}: line {n} is not JSON") from None
                if rec.get("seq") != n or rec.get("prev_hash") != prev or rec.get("hash") != _digest(rec):
                    raise LedgerCorrupt(f"{path.name}: the hash chain breaks at line {n}; new orders halt")
                prev = rec["hash"]
                records.append(rec)
        return cls(path, records)

    @property
    def head(self) -> str:
        return self._records[-1]["hash"] if self._records else GENESIS

    def _check(self, kind: str, record: Mapping[str, Any]) -> None:
        if kind not in REQUIRED:
            raise LedgerRefused(f"unknown record kind {kind!r}")
        missing = [k for k in REQUIRED[kind] if k not in record]
        if missing:
            raise LedgerRefused(f"{kind} is missing {', '.join(missing)}")
        if kind == "decision" and record["action"] not in ACTIONS:
            raise LedgerRefused(f"decision action must be one of {sorted(ACTIONS)}")
        if kind == "decision" and not record["reasons"]:
            raise LedgerRefused("every decision, NO_TRADE included, carries its reasons (OR-6)")
        if kind == "risk_review" and record["verdict"] not in VERDICTS:
            raise LedgerRefused(f"risk_review verdict must be one of {sorted(VERDICTS)}")
        if kind == "order_intent":
            if record["intent_id"] in self._intents:
                raise LedgerRefused(f"intent_id {record['intent_id']} was already used: it is never reused")
            if (record["approval_id"], record["leg"]) in self._legs:
                raise LedgerRefused(f"approval {record['approval_id']} was already used for leg {record['leg']}")
        if kind == "fill" and record["exec_id"] in self._execs:
            raise LedgerRefused(f"exec_id {record['exec_id']} is already recorded")

    def append(self, kind: str, record: Mapping[str, Any], *, now: dt.datetime | None = None) -> dict[str, Any]:
        """Write one record durably and return it with seq, prev_hash and hash. Act on it only after this returns."""
        self._check(kind, record)
        full = dict(_plain(record))
        full.update(kind=kind, seq=len(self._records) + 1, prev_hash=self.head,
                    written_at=_plain(now or dt.datetime.now(dt.timezone.utc)))
        full["hash"] = _digest(full)
        line = (canonical(full) + "\n").encode("utf-8")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(self.path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        try:
            written = os.write(fd, line)
            if written != len(line):
                raise LedgerCorrupt(f"{self.path.name}: short write; new orders halt")
            os.fsync(fd)
        finally:
            os.close(fd)
        self._records.append(full)
        if kind == "order_intent":
            self._intents.add(full["intent_id"])
            self._legs.add((full["approval_id"], full["leg"]))
        if kind == "fill":
            self._execs.add(full["exec_id"])
        return full

    def records(self, kind: str | None = None) -> Iterator[dict[str, Any]]:
        return (r for r in self._records if kind is None or r["kind"] == kind)

    def intent_used(self, intent_id: str) -> bool:
        return intent_id in self._intents
