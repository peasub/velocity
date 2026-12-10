"""Exit plans across a restart (S14-P02; Juno's S11-P04 review, P2-4; DATA_CONTRACTS §3 ``plan``; OR-1, OR-3,
ADR-006).

A held position follows the exit plan its BUY carried (``Proposal.plan``; ``velocity.orchestrator.exits``): the time
limit and the sale before an earnings release. Within one run the engine loop keeps the plan of each BUY risk
approved. A restart loses that memory, so before this package a position opened by a BUY of an earlier run was held
with ``NO_EXIT_PLAN``: under its trail, past its time limit and through any release. ``EarlierDecisions`` rebuilds
such a plan from the decision record of the BUY that opened the position (the decision id the executor's
``opened()`` names), read exactly as ``velocity.engine.journal.decision_record`` wrote it (``ExitPlan.from_record``):
never recomputed from today's settings, rules or bars.

**Where the records come from** (``runner.run``): in PAPER, LIVE_READ_ONLY and LIVE the mode's ledger, its
``decision`` records read once before the first event; in DEV and BACKTEST, which keep the journal in memory, the
journals of every earlier run of this replay, in order, each once (``run(..., earlier=...)``): after a second stop
the BUY is in the first run's journal only, and a journal given twice holds it twice (Juno's review, P3-3). One
reader for both (ADR-006). An old record is read with today's value checks (``stored``): if a check tightens later,
an older, valid BUY can read as unreadable, which fails closed with the alert below.

**Fail closed, never a guessed plan:** a record that cannot be found, or that cannot be read as the BUY that opened
this position, raises ``PlanUnreadable``: more than one record with the id; not a ``velocity.decision.v1`` record the
ledger would store; another mode's; not a BUY; another security's; decided on or after the session of the position's
first fill (a BUY decided at a close fills at a later open); no ``plan`` field; a plan not in the writer's shape. The
engine then holds the position with no plan (``NO_EXIT_PLAN``, under its protective stop) and alerts the operator. A
BUY recorded with ``plan`` null (entry rules run alone) is read as no plan: that is what it carried, not a failure.

**The stop is not the plan's:** the protective stop is the BUY's own leg, resting at the broker (in a replay, in the
simulator's book) and ratcheted there (``ExitPlan``). This module reads records only: it holds no executor and sends
nothing, so it never places, re-places or amends a stop, and a working stop that a ratchet or an amend raised above
the BUY's first stop stands (ARCHITECTURE §3.2: risk may only tighten a stop).
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from typing import Any, Iterable, Mapping

from velocity.engine.journal import SCHEMA
from velocity.ledger.log import stored
from velocity.orchestrator.types import Action, ExitPlan
from velocity.reporting.redact import mask_accounts


class PlanUnreadable(ValueError):
    """The exit plan of a held position's BUY cannot be rebuilt from its decision record: never guessed."""


@dataclass(frozen=True)
class EarlierDecisions:
    """The decision records of earlier runs in one mode, by decision id as recorded (account-shaped text masked, as
    ``decision_record`` keeps it). Build it with ``of``."""

    mode: str
    by_id: Mapping[str, tuple[Mapping[str, Any], ...]]

    @classmethod
    def of(cls, records: Iterable[object], mode: str) -> "EarlierDecisions":
        """Index ``records``: the mode's ledger records, or a journal's lines; only ``decision`` ones are kept, so a
        journal's review and cancel lines are passed over. A record whose id is not text cannot name a position."""
        found: dict[str, list[Mapping[str, Any]]] = {}
        for record in records:
            if isinstance(record, Mapping) and record.get("kind") == "decision" \
                    and type(record.get("decision_id")) is str:
                found.setdefault(record["decision_id"], []).append(record)
        return cls(mode, {k: tuple(v) for k, v in found.items()})

    def plan(self, decision_id: str, security_id: str, opened: dt.date) -> ExitPlan | None:
        """The exit plan the BUY ``decision_id`` carried when it opened ``security_id``'s position, whose first fill
        was in session ``opened``: None when the BUY carried none. Raises ``PlanUnreadable`` (module doc)."""
        key = mask_accounts(decision_id)
        found = self.by_id.get(key, ())
        if not found:
            raise PlanUnreadable(f"no decision record of {key}, the BUY that opened the position, was found")
        if len(found) > 1:
            raise PlanUnreadable(f"{len(found)} decision records hold {key}: which one opened the position is unknown")
        try:
            record = stored(found[0])  # the ledger's value checks; a journal line and a ledger record read alike
        except ValueError as exc:
            raise PlanUnreadable(f"the decision record of {key} cannot be read: {exc}") from None
        if record.get("schema") != SCHEMA:
            raise PlanUnreadable(f"the decision record of {key} is not a {SCHEMA} record")
        if record.get("mode") != self.mode:
            raise PlanUnreadable(f"the decision record of {key} is of mode {record.get('mode')!r}, the run is "
                                 f"{self.mode}")
        if record.get("action") != Action.BUY.value:
            raise PlanUnreadable(f"the decision record of {key} is a {record.get('action')!r}, not the BUY that opened "
                                 "the position")
        if record.get("security_id") != mask_accounts(security_id):
            raise PlanUnreadable(f"the decision record of {key} is for {record.get('security_id')!r}, not the "
                                 f"{mask_accounts(security_id)} held")
        try:
            as_of = dt.date.fromisoformat(record["as_of"])
        except (KeyError, TypeError, ValueError):
            raise PlanUnreadable(f"the decision record of {key} names no session it was decided on") from None
        if as_of >= opened:
            raise PlanUnreadable(f"the decision record of {key} was decided on {as_of.isoformat()}, not before the "
                                 f"position's first fill on {opened.isoformat()}")
        if "plan" not in record:
            raise PlanUnreadable(f"the decision record of {key} has no plan field (journal.decision_record writes one, "
                                 "null when the BUY carried none)")
        if record["plan"] is None:
            return None
        try:
            return ExitPlan.from_record(record["plan"])
        except ValueError as exc:
            raise PlanUnreadable(f"the plan in the decision record of {key} cannot be read: {exc}") from None
