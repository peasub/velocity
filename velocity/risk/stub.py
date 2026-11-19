"""ApproveAllRisk: the explicit stand-in for the risk engine until S12-P02 (ARCHITECTURE §2.2, ADR-016).

The backtest runs the same seam live will: every proposal with legs goes through ``review`` and only approvals reach
the executor. This stub approves every leg unchanged, and every record it makes says ``STUB``, so no result can be
mistaken for a risk-checked one. Its mode is given, DEV or BACKTEST, and cannot change afterwards; the executor
refuses an approval of another mode (Juno's S11-P01 review, finding 2).
"""

from __future__ import annotations

from velocity.orchestrator.types import Proposal, Reason
from velocity.risk.approval import Approval, Vetoed, issue, new_approval_id

STUB_REASON = Reason("STUB", "approve-all stub until the risk engine exists (S12-P02); nothing was checked")
STUB_MODES = ("DEV", "BACKTEST")


class ApproveAllRisk:
    """``run()`` asks every risk engine the same questions, this one too (Juno's S12-P02 round 2, N-R2-1): it reads no
    view, so ``bound_to`` is True on any clock; it plans no costs (``fees`` None) and keeps no halt book (``halts``
    None). No exemption rests on its ``stub`` label: ``run()`` knows the stub by its type, and the label only refuses
    (a stub may drive only a DEV or BACKTEST executor)."""

    name = "ApproveAllRisk"
    stub = True  # run() refuses a stub with an executor that is not DEV or BACKTEST
    fees = None  # it plans no costs: run() compares no schedule with it
    halts = None  # it keeps no halt book: no kill switch to drive

    def __init__(self, mode: str) -> None:
        if mode not in STUB_MODES:
            raise ValueError("the approve-all stub runs only in DEV and BACKTEST, never against an account")
        self._mode = mode

    @property
    def mode(self) -> str:
        return self._mode

    def bound_to(self, clock: object) -> bool:
        """True on any clock: the stub reads no market, research or exposure view, so no clock can leak through it."""
        return True

    @property
    def risk_hash(self) -> str:
        """No risk settings: "stub", one of the stub's three marks (``verify``), on every approval and journal line."""
        return "stub"

    def review(self, proposal: Proposal) -> Approval | Vetoed:
        return issue(approval_id=new_approval_id("STUB", proposal.decision_id), decision_id=proposal.decision_id,
                     security_id=proposal.security_id, legs=proposal.legs, verdict="APPROVED", mode=self._mode,
                     reasons=(STUB_REASON,), risk_hash="stub", valid_for_session=proposal.session)
