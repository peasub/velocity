"""A close already recorded, read back from the mode's ledger, for the engine loop's resume (S13-P14; Juno's S13-P03
review, P2-2; DATA_CONTRACTS §3 "Resuming a close").

A PAPER, LIVE_READ_ONLY or LIVE process that dies inside a close and restarts before the next session's open
(``RealClock.window_end``) meets that close again, its decisions already in the ledger. The engine loop never decides
it again (``velocity.engine.runner.run``): the Orchestrator is not asked, and a decision, a review and an approval
are recorded once (only the kill switch's sales the ledger does not hold yet are proposed). This module only reads
what the earlier process recorded, and sorts it:

- ``decisions``: the decision ids recorded for the session (``as_of``), in ledger order;
- ``unreviewed``: decisions with order legs whose review is not recorded (the process died between the two): risk
  never approved them, so nothing of them can be sent;
- ``unsent``: approvals (APPROVED or SHRUNK reviews of those decisions) that a VETOED review did not end, as the ledger
  counts them, and that no ``order_intent`` names: the executor never wrote an intent for them, so, by the write-ahead
  rule (ARCHITECTURE §5.1 rule 1), none was sent under them;
- ``intended``: approvals an ``order_intent`` names: the executor's, settled by §5.1 rule 2 at its start (an intent
  with no ``order_event`` was never sent; one at or past ``SUBMISSION_PENDING`` is ``UNKNOWN`` until reconciliation
  finds it or proves it absent, S14-P05). The resume never sends one.

An approval of an earlier process cannot be sent from its record: only risk issues an approval, in its own process
(``velocity.risk.approval``). So until S17-P03 completes the resume (risk's send-time confirm of the recorded
approval, S13-P07, after S14-P07's startup reconciliation, through S13-P08's write-ahead executor), ``unsent`` and
``unreviewed`` fail closed: the loop sends nothing of the close and tells the operator what waits (``alert_text``).

Pure: it reads records (the ledger's stored form, ``AppendLog.records()``) and never writes, connects or decides.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from typing import Any, Iterable, Mapping

from velocity.ledger.log import APPROVING

NAMED = 3  # ids an alert names before it counts the rest (the outbox keeps 600 characters of text)


@dataclass(frozen=True)
class RecordedApproval:
    """One approval recorded at the close: its id, its decision and the security."""

    approval_id: str
    decision_id: str
    security_id: str


@dataclass(frozen=True)
class RecordedClose:
    """What the mode's ledger holds of one close (see the module)."""

    session: dt.date
    decisions: tuple[str, ...]
    unreviewed: tuple[str, ...]
    unsent: tuple[RecordedApproval, ...]
    intended: tuple[RecordedApproval, ...]

    @property
    def waiting(self) -> bool:
        """Whether anything of the close waits (an approval not sent, or a decision never reviewed)."""
        return bool(self.unsent or self.unreviewed)

    def alert_text(self) -> str:
        """The operator's plain-English alert: what was found, what waits and until when."""
        parts = [f"Velocity restarted inside the close of {self.session.isoformat()}, after "
                 f"{_count(len(self.decisions), 'recorded decision')}: none was decided, reviewed or sent again, and "
                 "the Orchestrator was not asked again."]
        if self.unsent:
            parts.append(f"{_count(len(self.unsent), 'approved order')} never sent, waiting for the next close: "
                         f"{_named([a.decision_id for a in self.unsent])}.")
        if self.unreviewed:
            parts.append(f"{_count(len(self.unreviewed), 'order')} never reviewed by risk, waiting for the next "
                         f"close: {_named(list(self.unreviewed))}.")
        if self.intended:
            parts.append(f"{_count(len(self.intended), 'approved order')} with intents: reconciliation settles them.")
        return " ".join(parts)


def _count(n: int, noun: str) -> str:
    return f"{n} {noun}" if n == 1 else f"{n} {noun}s"


def _named(ids: list[str]) -> str:
    shown = ", ".join(ids[:NAMED])
    return shown if len(ids) <= NAMED else f"{shown} and {len(ids) - NAMED} more"


def _text(value: object) -> str | None:
    return value if isinstance(value, str) and value else None


def _protective_only(review: Mapping[str, Any]) -> bool:
    """Every leg the approval lists is a protective stop (the ledger's own test, ``velocity.ledger.log``)."""
    legs = review.get("legs")
    return isinstance(legs, list) and bool(legs) and all(
        isinstance(g, Mapping) and g.get("leg") == "protective" for g in legs)


def recorded_close(records: Iterable[Mapping[str, Any]], session: dt.date) -> RecordedClose | None:
    """The close of ``session`` as the ledger's ``records`` hold it (oldest first), or None when no decision of that
    session is recorded. An approval counts as the ledger counts it (``AppendLog.approval``): a VETOED review of its
    decision revokes the approvals recorded before it and the one it names, and ends every later one that is not of
    the protective stop alone (ADR-018 rule 4; Juno's S11-P07 review, round 3, R3-1). An approval an intent names is
    ``intended`` whether or not a veto ended it later: the executor holds its intent either way.

    A send-time ``CONFIRM`` approval (``risk.confirm``, S13-P07) is no approval of the close of its own: it checks one
    (``confirms``), so an intent that names it counts for the close's approval it confirms, and it is never listed as
    unsent itself. A ``CONFIRM`` veto ends its decision's approvals as a ``REVIEW`` veto does (the ledger's rule)."""
    day = session.isoformat()
    decisions: dict[str, Mapping[str, Any]] = {}
    reviewed: set[str] = set()
    vetoed: set[str] = set()
    approvals: list[RecordedApproval] = []  # every approval of the close, oldest first
    ended: set[str] = set()  # approval ids a veto revoked or ended
    named: set[str] = set()  # approval ids an order_intent names
    confirms: dict[str, str] = {}  # a CONFIRM approval id -> the approval it checked
    for rec in records:
        kind = rec.get("kind")
        decision_id = _text(rec.get("decision_id"))
        approval_id = _text(rec.get("approval_id"))
        if kind == "decision" and rec.get("as_of") == day and decision_id is not None:
            decisions[decision_id] = rec
        elif kind == "risk_review" and decision_id is not None and decision_id in decisions:
            reviewed.add(decision_id)
            if rec.get("verdict") in APPROVING and approval_id is not None and rec.get("stage") == "CONFIRM":
                base = _text(rec.get("confirms"))
                if base is not None:
                    confirms[approval_id] = base
            elif rec.get("verdict") in APPROVING and approval_id is not None:
                approvals.append(RecordedApproval(approval_id, decision_id, _text(rec.get("security_id")) or ""))
                if decision_id in vetoed and not _protective_only(rec):
                    ended.add(approval_id)
            elif rec.get("verdict") == "VETOED":
                vetoed.add(decision_id)
                ended.update(a.approval_id for a in approvals if a.decision_id == decision_id)
                if approval_id is not None:
                    ended.add(approval_id)
        elif kind == "order_intent" and approval_id is not None:
            named.add(approval_id)
    for approval_id in list(named):  # a CONFIRM's intent counts for the approval it checked, through any chain
        seen: set[str] = set()
        while approval_id in confirms and approval_id not in seen:
            seen.add(approval_id)
            approval_id = confirms[approval_id]
            named.add(approval_id)
    if not decisions:
        return None
    return RecordedClose(
        session=session,
        decisions=tuple(decisions),
        unreviewed=tuple(d for d, rec in decisions.items() if rec.get("legs") and d not in reviewed),
        unsent=tuple(a for a in approvals if a.approval_id not in ended and a.approval_id not in named),
        intended=tuple(a for a in approvals if a.approval_id in named))
