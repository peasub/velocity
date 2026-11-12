"""The engine loop's journal lines, in the ledger's own form (S11-P09; Juno's S11-P01 review, F9; DATA_CONTRACTS §3).

``run()`` returns a journal: one ``decision`` line per proposal and one ``risk_review`` line per proposal with legs.
Both kinds are the ledger's records, serialized by the ledger's one serializer (``velocity.ledger.stored``: Decimals as
text, dates and times as ISO text), so:
- ``json.dumps(journal)`` works, and nothing in a line is a float;
- a ``decision`` line is ``decision_record(...)`` (``velocity.decision.v1``) with ``kind``: exactly what the ledger
  stores for it, less the ledger's own fields (``LEDGER_OWN``). The decision writer (S13/S14) appends the same record;
- a ``risk_review`` line is ``velocity.risk.record.review_line``: the risk engine's ledger record less the two fields
  only risk sees (``RISK_ONLY``).
``from_ledger`` turns a ledger record into the journal line it answers, which is what PARITY test 2 (S17) compares.

A line the ledger would refuse (a float, a naive time, an account number in clear) stops the run before any order
(``LedgerRefused``): a decision line before its review, a review line after ``risk.review`` (and after the risk
engine's own ledger append), but before ``submit``. The backtest refuses what paper and live could not record.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import hashlib
import re
from dataclasses import dataclass
from typing import Any, Mapping

from velocity.data.bars import as_utc
from velocity.ledger.log import canonical, stored
from velocity.orchestrator.types import DecisionContext, Proposal
from velocity.risk.approval import MODES
from velocity.risk.record import RISK_ONLY

SCHEMA = "velocity.decision.v1"
KIND = "decision"
LEDGER_OWN = ("seq", "prev_hash", "hash", "written_at")  # the ledger adds these to every record it writes
_HEX64 = re.compile(r"[0-9a-f]{64}")


def _text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


@dataclass(frozen=True)
class RunStamp:
    """What every decision of one run names about the run (``velocity.decision.v1``), fixed when the run starts:
    its mode (the executor's), the rule set's name (``strategy_version``), the code (``engine_version``: the release
    or git commit the wiring names) and the settings (``config_hash``, as in ``config_loaded``). A run wired in code
    (tests, studies) may leave the last two None; ``run()`` refuses that outside DEV and BACKTEST."""

    mode: str
    strategy_version: str
    engine_version: str | None = None
    config_hash: str | None = None

    def __post_init__(self) -> None:
        if self.mode not in MODES:
            raise ValueError(f"unknown mode {self.mode!r}")
        if not _text(self.strategy_version):
            raise ValueError("a run names its rule set (strategy_version)")
        if self.engine_version is not None and not _text(self.engine_version):
            raise ValueError("engine_version is text: the release or git commit")
        if self.config_hash is not None and not (isinstance(self.config_hash, str)
                                                 and _HEX64.fullmatch(self.config_hash)):
            raise ValueError("config_hash is the settings' SHA-256 (64 lower-case hex digits, ADR-002 rule 5)")


def state_ref(value: object) -> str:
    """The SHA-256 of ``value``'s canonical JSON, after the ledger's value checks: what a decision's ``*_ref`` field
    names, so a replay that rebuilds the same state finds the same hash."""
    return hashlib.sha256(canonical({"state": value}).encode("utf-8")).hexdigest()


def portfolio_state_ref(ctx: DecisionContext) -> str:
    """The portfolio as the decision saw it: the session, holdings, cash, working orders and held positions (with the
    plan each BUY carried) of ``ctx``, hashed (``state_ref``)."""
    return state_ref({
        "session": ctx.session, "holdings": dict(ctx.holdings), "cash": ctx.cash,
        "working": {sid: [dataclasses.asdict(o) for o in orders] for sid, orders in ctx.working.items()},
        "positions": {sid: dataclasses.asdict(held) for sid, held in ctx.positions.items()},
    })


def decision_record(p: Proposal, stamp: RunStamp, *, created_at: dt.datetime,
                    portfolio_state_ref: str | None) -> dict[str, Any]:
    """The ``velocity.decision.v1`` record of one proposal (DATA_CONTRACTS §3): every field the ledger requires, and
    the proposal's own. How the contract's names map:
    - ``as_of`` is the session decided on; ``created_at`` the decision time (the close event's);
    - the contract's levels and proposed size are the ``legs`` (each with its quantity, its kind's price and its time in
      force: Velocity's own levels) and ``research`` (SI2601's levels, each with Velocity's agree or disagree, RI-3);
    - ``research_engine_key`` is the served run's engine key, when the research record names one (RI-6);
    - ``feature_snapshot_ref`` hashes ``inputs``, the values the rules read (OR-6);
    - ``regime``, ``risk_state_ref`` and the model fields are None: no market condition, halt state or model exists yet
      (S09, S12-P05, S10)."""
    research = dict(p.research) if p.research is not None else None
    engine_key = research.get("engine_key") if research is not None else None
    return {
        "schema": SCHEMA, "decision_id": p.decision_id, "as_of": p.session, "security_id": p.security_id,
        "con_id": p.con_id, "action": p.action.value,
        "reasons": [{"code": r.code, "text": r.text} for r in p.reasons],
        "legs": [{"leg": g.leg, "side": g.side.value, "kind": g.kind.value, "quantity": g.quantity, "limit": g.limit,
                  "stop": g.stop, "trail": g.trail, "tif": g.tif.value} for g in p.legs],
        "inputs": dict(p.inputs),  # the values the rules read (OR-6; Juno's S11-P03 review, P3-6)
        "research": research,  # the runs named (RI-3; S11-P03, O3) and SI2601's levels with agree or disagree
        "plan": None if p.plan is None else {"version": p.plan.version, "hold_sessions": p.plan.hold_sessions,
                                             "exit_before_release": p.plan.exit_before_release},  # OR-1 (S11-P04)
        "feature_versions": dict(p.feature_versions),
        "mode": stamp.mode, "engine_version": stamp.engine_version, "config_hash": stamp.config_hash,
        "strategy_version": stamp.strategy_version,
        "research_engine_key": engine_key if isinstance(engine_key, str) else None,
        "feature_snapshot_ref": state_ref(dict(p.inputs)),
        "regime": None, "portfolio_state_ref": portfolio_state_ref, "risk_state_ref": None,
        "model_id": None, "model_version": None, "prediction": None, "calibration": None,
        "created_at": as_utc(created_at, "created_at"),
    }


def decision_line(p: Proposal, stamp: RunStamp, *, created_at: dt.datetime,
                  portfolio_state_ref: str | None) -> dict[str, Any]:
    """The journal's ``decision`` line: ``decision_record`` as the ledger stores it, with ``kind``."""
    return {"kind": KIND, **stored(decision_record(p, stamp, created_at=created_at,
                                                   portfolio_state_ref=portfolio_state_ref))}


def from_ledger(record: Mapping[str, Any]) -> dict[str, Any]:
    """The journal line a ledger record answers: the record less the ledger's own fields, and for a ``risk_review``
    less the fields only risk sees. A decision's record equals its journal line; a review's equals it here."""
    drop = LEDGER_OWN + (RISK_ONLY if record.get("kind") == "risk_review" else ())  # a read: velocity.risk writes
    return {k: v for k, v in record.items() if k not in drop}
