"""Risk's verdicts and the only way to make an approval (S11-P01 seam; ADR-016, ARCHITECTURE §2.2).

``Approval`` can be constructed only inside ``velocity.risk``: its constructor checks a module-private token, and
an AST test fails any other module that builds one. Python cannot make a type truly unforgeable (INFERRED); the
ledger check before every intent is the real guard (S11-P07), and this is the first one.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from typing import Protocol

from velocity.orchestrator.types import Leg, Proposal, Reason

_ISSUER = object()  # module-private: only velocity.risk code holds it


@dataclass(frozen=True)
class Approval:
    approval_id: str
    decision_id: str
    security_id: str
    legs: tuple[Leg, ...]  # the approved legs, possibly with smaller quantities (SHRUNK)
    verdict: str  # "APPROVED" or "SHRUNK"
    mode: str
    reasons: tuple[Reason, ...]
    risk_hash: str
    valid_for_session: dt.date
    _issuer: object = field(default=None, repr=False, compare=False)

    def __post_init__(self) -> None:
        if self._issuer is not _ISSUER:
            raise TypeError("only velocity.risk issues approvals (ADR-016)")
        if self.verdict not in ("APPROVED", "SHRUNK") or not self.legs:
            raise ValueError("an approval approves at least one leg, as APPROVED or SHRUNK")


@dataclass(frozen=True)
class Vetoed:
    decision_id: str
    reasons: tuple[Reason, ...]


class RiskEngine(Protocol):
    def review(self, proposal: Proposal) -> Approval | Vetoed: ...


def issue(**fields: object) -> Approval:
    """Build an approval. For velocity.risk modules only (the AST test enforces it)."""
    return Approval(**fields, _issuer=_ISSUER)  # type: ignore[arg-type]
