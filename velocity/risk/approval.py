"""Risk's verdicts and the only way to make an approval (S11-P01 seam; ADR-016, ARCHITECTURE §2.2).

An ``Approval`` exists only if ``issue()`` made it (Juno's S11-P01 review, finding 1):
- the constructor works only while ``issue()`` runs (a module-private context flag), so ``Approval(...)`` and
  ``dataclasses.replace(...)`` raise;
- copying, pickling and subclassing raise;
- ``issue()`` records a digest of every approval it makes, and ``verify()`` checks that digest and the exact type.
  An approval built around the constructor (``object.__new__``) or changed afterwards (``object.__setattr__``)
  fails ``verify``, and every executor calls ``verify`` before it queues anything.

Python cannot make a value truly unforgeable (INFERRED). The ledger check before every intent is the real guard
(S11-P07); this is the first one, and an AST test keeps other modules from calling ``issue``.
"""

from __future__ import annotations

import contextvars
import datetime as dt
import hashlib
from dataclasses import dataclass, fields
from typing import Any, Protocol

from velocity.orchestrator.types import Leg, Proposal, Reason

_ISSUING: contextvars.ContextVar[bool] = contextvars.ContextVar("velocity_risk_issuing", default=False)
_ISSUED: dict[str, str] = {}  # approval_id -> digest of the approval issue() made under that id
VERDICTS = ("APPROVED", "SHRUNK")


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

    def __post_init__(self) -> None:
        if not _ISSUING.get():
            raise TypeError("only velocity.risk issues approvals (ADR-016)")
        object.__setattr__(self, "legs", tuple(self.legs))
        object.__setattr__(self, "reasons", tuple(self.reasons))
        if self.verdict not in VERDICTS or not self.legs or not all(type(g) is Leg for g in self.legs):
            raise ValueError("an approval approves at least one Leg, as APPROVED or SHRUNK")
        if not all(isinstance(r, Reason) for r in self.reasons):
            raise ValueError("an approval's reasons are Reason values")

    def __init_subclass__(cls, **kwargs: Any) -> None:
        raise TypeError("Approval cannot be subclassed (ADR-016)")

    def __reduce__(self) -> Any:
        raise TypeError("an approval cannot be copied or pickled: risk issues each one (ADR-016)")

    def __copy__(self) -> Any:
        raise TypeError("an approval cannot be copied (ADR-016)")

    def __deepcopy__(self, memo: Any) -> Any:
        raise TypeError("an approval cannot be copied (ADR-016)")


def _digest(a: Approval) -> str:
    """Every field of an approval, in a fixed text form, hashed: any change after issue() shows."""
    parts = []
    for f in fields(Approval):
        value = getattr(a, f.name, None)
        if f.name == "legs":
            value = [[g.leg, g.side.value, g.kind.value, g.quantity, str(g.limit), str(g.stop), str(g.trail),
                      g.tif.value] for g in value]
        elif f.name == "reasons":
            value = [[r.code, r.text] for r in value]
        parts.append(f"{f.name}={value!r}")
    return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Vetoed:
    decision_id: str
    reasons: tuple[Reason, ...]


class RiskEngine(Protocol):
    def review(self, proposal: Proposal) -> Approval | Vetoed: ...


def issue(**values: object) -> Approval:
    """Build an approval. For velocity.risk modules only (the AST test enforces it). One approval_id names one
    approval: issuing a different approval under a used id is refused."""
    token = _ISSUING.set(True)
    try:
        approval = Approval(**values)  # type: ignore[arg-type]
    finally:
        _ISSUING.reset(token)
    digest = _digest(approval)
    if _ISSUED.setdefault(approval.approval_id, digest) != digest:
        raise ValueError(f"approval id {approval.approval_id!r} already names another approval")
    return approval


def verify(approval: object) -> Approval:
    """The approval itself, when issue() made it and nothing changed since; else TypeError. Executors call this
    before queueing anything (Juno's S11-P01 review, finding 1)."""
    if type(approval) is not Approval:
        raise TypeError("the executor accepts only risk-issued approvals (ADR-016)")
    if _ISSUED.get(getattr(approval, "approval_id", "")) != _digest(approval):
        raise TypeError(f"approval {getattr(approval, 'approval_id', '?')!r} was not issued by risk, or was changed")
    return approval
