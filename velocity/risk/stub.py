"""ApproveAllRisk: the explicit stand-in for the risk engine until S12-P02 (ARCHITECTURE §2.2, ADR-016).

The backtest runs the same seam live will: every proposal with legs goes through ``review`` and only approvals reach
the executor. This stub approves every leg unchanged, and every record it makes says ``STUB``, so no result can be
mistaken for a risk-checked one.
"""

from __future__ import annotations

from velocity.orchestrator.types import Proposal, Reason
from velocity.risk.approval import Approval, Vetoed, issue

STUB_REASON = Reason("STUB", "approve-all stub until the risk engine exists (S12-P02); nothing was checked")


class ApproveAllRisk:
    name = "ApproveAllRisk"

    def __init__(self, mode: str = "BACKTEST") -> None:
        if mode not in ("DEV", "BACKTEST"):
            raise ValueError("the approve-all stub runs only in DEV and BACKTEST, never against an account")
        self.mode = mode

    def review(self, proposal: Proposal) -> Approval | Vetoed:
        return issue(approval_id=f"STUB-{proposal.decision_id}", decision_id=proposal.decision_id,
                     security_id=proposal.security_id, legs=proposal.legs, verdict="APPROVED", mode=self.mode,
                     reasons=(STUB_REASON,), risk_hash="stub", valid_for_session=proposal.session)
