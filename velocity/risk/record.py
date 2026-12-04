"""The ``risk_review`` record: made only here (S12-P02; ADR-016 rule 3, DATA_CONTRACTS §3 ``velocity.risk_review.v1``).

Only ``velocity.risk`` writes a review: the risk engine appends ``review_record(...)`` to its ledger before it returns
the verdict, and the engine loop's in-memory journal takes ``review_line(...)`` from here instead of building one
itself. An AST test (``tests/velocity/seam_scan.py``, ``scan_approvals``) fails any module outside ``velocity/risk``
that builds or writes a ``risk_review`` record.

One shape (S11-P09; Juno's S11-P01 review, F9): ``review_line`` is ``review_record`` with ``kind`` and without the
fields only risk knows (``RISK_ONLY``: the limits it checked, the exposure's session and the halt state it read,
S12-P05), so a journal line, once
serialized as the ledger stores it (``velocity.ledger.stored``), equals the ledger's record of the same review less
those two fields and the ledger's own (``seq``, ``prev_hash``, ``hash``, ``written_at``).
"""

from __future__ import annotations

import datetime as dt
from typing import Mapping

from velocity.orchestrator.types import Leg, Proposal
from velocity.risk.approval import Approval, Vetoed

SCHEMA = "velocity.risk_review.v1"
KIND = "risk_review"
REVIEW = "REVIEW"  # the stage at the close
CONFIRM = "CONFIRM"  # the stage at send time (risk.confirm, S13-P07; ARCHITECTURE §3.1 check 2)
RISK_ONLY = ("checks", "exposure_session", "halt_state")  # in risk's ledger record only: the loop does not see them


def _reasons(verdict: Approval | Vetoed) -> list[dict[str, str]]:
    return [{"code": r.code, "text": r.text} for r in verdict.reasons]


def review_line(proposal: Proposal, verdict: Approval | Vetoed, *, engine: str, mode: str, risk_hash: str | None,
                created_at: dt.datetime, stage: str = REVIEW) -> dict[str, object]:
    """The engine loop's journal line for one review: the ledger record's shape (``review_record``) with ``kind``,
    less ``RISK_ONLY``. ``mode`` and ``risk_hash`` are the reviewing engine's (an approval's own for an approval),
    ``created_at`` the decision time (the risk engine stamps its record with ``MarketView.now()``, the same time)."""
    record = review_record(proposal, verdict, engine=engine, stage=stage, mode=mode, risk_hash=risk_hash, checks=[],
                           exposure_session=None, created_at=created_at, halt_state=None)
    return {"kind": KIND, **{k: v for k, v in record.items() if k not in RISK_ONLY}}


def review_record(proposal: Proposal, verdict: Approval | Vetoed, *, engine: str, stage: str, mode: str,
                  risk_hash: str | None, checks: list[Mapping[str, object]], exposure_session: dt.date | None,
                  created_at: dt.datetime, halt_state: Mapping[str, object] | None) -> dict[str, object]:
    """The ledger record (DATA_CONTRACTS §3): every proposed leg with its approved quantity (0 when vetoed) and its
    prices, the limits checked with their values, the exposure's session, the halt state the review read
    (``velocity.risk.halts.HaltState.as_record``, S12-P05), the mode and ``risk_hash``."""
    approved = list(verdict.legs) if isinstance(verdict, Approval) else []
    legs = []
    for index, leg in enumerate(proposal.legs):
        legs.append({"leg": leg.leg, "side": leg.side.value, "kind": leg.kind.value, "tif": leg.tif.value,
                     "proposed": leg.quantity, "approved": approved[index].quantity if approved else 0,
                     "limit": leg.limit, "stop": leg.stop, "trail": leg.trail})
    return {
        "schema": SCHEMA, "decision_id": proposal.decision_id, "security_id": proposal.security_id,
        "con_id": proposal.con_id, "action": proposal.action.value, "stage": stage,
        "verdict": verdict.verdict if isinstance(verdict, Approval) else "VETOED",
        "approval_id": verdict.approval_id if isinstance(verdict, Approval) else None,
        "valid_for_session": proposal.session, "mode": mode, "risk_hash": risk_hash, "risk_engine": engine,
        "reasons": _reasons(verdict), "legs": legs, "checks": [dict(c) for c in checks],
        "exposure_session": exposure_session, "halt_state": dict(halt_state) if halt_state is not None else None,
        "created_at": created_at,
    }


def confirm_record(base: Mapping[str, object], proposed: tuple[Leg, ...], verdict: Approval | Vetoed, *, send: str,
                   engine: str, mode: str, risk_hash: str | None, checks: list[Mapping[str, object]],
                   exposure_session: dt.date | None, halt_state: Mapping[str, object] | None, read_id: str | None,
                   valid_for_session: dt.date, created_at: dt.datetime) -> dict[str, object]:
    """The ledger record of a send-time check (S13-P07; DATA_CONTRACTS §3, stage ``CONFIRM``): ``review_record``'s
    shape, for the approval it confirms (``base``, the recorded approving review) instead of a proposal. ``proposed``
    are the legs this send asks for (the base's, or for a stop sent on its own its protective leg at the price sent);
    each is listed with its approved quantity, 0 when vetoed. ``confirms`` names the base approval, ``send`` the kind
    of send (``ENTRY``, ``EXIT``, ``STOP``) and ``read_id`` the open-orders read a stop was sized from. Each leg also
    names ``approved_stop``, the stop price approved (None when vetoed): rule P may clamp a stop sent on its own below
    the price asked (S13-P07 task 6), so the price proposed and the one approved can differ."""
    approved = list(verdict.legs) if isinstance(verdict, Approval) else []
    legs = []
    for index, leg in enumerate(proposed):
        legs.append({"leg": leg.leg, "side": leg.side.value, "kind": leg.kind.value, "tif": leg.tif.value,
                     "proposed": leg.quantity, "approved": approved[index].quantity if approved else 0,
                     "limit": leg.limit, "stop": leg.stop, "trail": leg.trail,
                     "approved_stop": approved[index].stop if approved else None})
    return {
        "schema": SCHEMA, "decision_id": base["decision_id"], "security_id": base["security_id"],
        "con_id": base.get("con_id"), "action": base.get("action"), "stage": CONFIRM,
        "verdict": verdict.verdict if isinstance(verdict, Approval) else "VETOED",
        "approval_id": verdict.approval_id if isinstance(verdict, Approval) else None,
        "confirms": base.get("approval_id"), "send": send, "read_id": read_id,
        "valid_for_session": valid_for_session, "mode": mode, "risk_hash": risk_hash, "risk_engine": engine,
        "reasons": _reasons(verdict), "legs": legs, "checks": [dict(c) for c in checks],
        "exposure_session": exposure_session, "halt_state": dict(halt_state) if halt_state is not None else None,
        "created_at": created_at,
    }
