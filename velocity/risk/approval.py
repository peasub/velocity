"""Risk's verdicts and the only way to make an approval (S11-P01 seam; ADR-016, ARCHITECTURE §2.2).

An ``Approval`` exists only if ``issue()`` made it (Juno's S11-P01 review, finding 1):
- the constructor works only while ``issue()`` runs (a module-private context flag), so ``Approval(...)`` and
  ``dataclasses.replace(...)`` raise;
- copying, pickling and subclassing raise;
- ``issue()`` records a digest of every approval it makes, and ``verify()`` checks that digest and the exact type.
  An approval built around the constructor (``object.__new__``) or changed afterwards (``object.__setattr__``)
  fails ``verify``, and every executor calls ``verify`` before it queues anything.

Python cannot make a value truly unforgeable (INFERRED). The ledger binds every intent to the approval risk recorded
(the same decision, security and mode; its leg unused, on the same side and within the approved quantity; not
revoked by a later veto; never the stub's outside DEV and BACKTEST; S11-P07), so for what it checks it is the guard
outside the process; the session, the prices and the send-time CONFIRM are S13's. This is the first guard, and an AST
test keeps other modules from calling ``issue``.

**Approval ids are unique in the process** (S12-P02; Juno's S11-P01 review round 2, N6; S11-P11 review, J6):
``new_approval_id`` numbers every id from one process-wide counter, so two runs in one process, or two issuers,
never reuse an id, even for the same decision. The digest registry therefore needs no run scope. It still lives
as long as the process (about 200 bytes an approval: a 10-year, 8-position backtest stays a few megabytes;
INFERRED). The risk engine also skips any id its ledger already holds, so a restart never reuses one either.
"""

from __future__ import annotations

import contextvars
import datetime as dt
import hashlib
import itertools
from dataclasses import dataclass, fields
from decimal import Decimal
from typing import Any, Protocol

from velocity.engine.fills import Kind, Side, TimeInForce
from velocity.orchestrator.types import Leg, Proposal, Reason

_ISSUING: contextvars.ContextVar[bool] = contextvars.ContextVar("velocity_risk_issuing", default=False)
_ISSUED: dict[str, str] = {}  # approval_id -> digest of the approval issue() made under that id
_SERIAL = itertools.count(1)  # one counter for every issuer in the process (N6)
VERDICTS = ("APPROVED", "SHRUNK")
MODES = ("DEV", "BACKTEST", "PAPER", "LIVE_READ_ONLY", "LIVE")
SIM_MODES = ("DEV", "BACKTEST")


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
        if self.mode not in MODES or type(self.valid_for_session) is not dt.date:  # S11-P01 round 2, N6
            raise ValueError("an approval names a known mode and its session as a date")

    def __init_subclass__(cls, **kwargs: Any) -> None:
        raise TypeError("Approval cannot be subclassed (ADR-016)")

    def __reduce__(self) -> Any:
        raise TypeError("an approval cannot be copied or pickled: risk issues each one (ADR-016)")

    def __copy__(self) -> Any:
        raise TypeError("an approval cannot be copied (ADR-016)")

    def __deepcopy__(self, memo: Any) -> Any:
        raise TypeError("an approval cannot be copied (ADR-016)")


def _plain(value: object) -> object:
    """``value`` in a fixed form. Exact types only: a subclass can print one value and hold another, so a swapped-in
    ``int`` or ``Decimal`` subclass is refused rather than digested (Juno's S11-P01 review round 2, N6)."""
    if type(value) in (Side, Kind, TimeInForce):
        return value.value  # type: ignore[union-attr]
    if type(value) is tuple:
        return [_plain(v) for v in value]  # type: ignore[union-attr]
    if type(value) in (Leg, Reason):
        return [_plain(getattr(value, f.name)) for f in fields(value)]  # type: ignore[arg-type]
    if value is None or type(value) in (str, int, Decimal, dt.date):
        return value
    raise TypeError(f"an approval holds plain values only, not a {type(value).__name__}")


def _digest(a: Approval) -> str:
    """Every field of an approval, in a fixed text form, hashed: any change after issue() shows."""
    parts = [f"{f.name}={_plain(getattr(a, f.name, None))!r}" for f in fields(Approval)]
    return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Vetoed:
    decision_id: str
    reasons: tuple[Reason, ...]


class RiskEngine(Protocol):
    def review(self, proposal: Proposal) -> Approval | Vetoed: ...


def new_approval_id(prefix: str, decision_id: str) -> str:
    """A fresh approval id, ``<prefix>-<decision_id>-<n>``, with ``n`` from the process-wide counter: never the same
    twice in one process (S12-P02; N6). For velocity.risk modules only."""
    if not (isinstance(prefix, str) and prefix.isalpha() and prefix.isupper()):
        raise ValueError("an approval id prefix is upper-case letters, e.g. RISK or STUB")
    if not isinstance(decision_id, str) or not decision_id.strip():
        raise ValueError("an approval id names its decision")
    return f"{prefix}-{decision_id}-{next(_SERIAL)}"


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
    if any(type(g) is not Leg or type(g.quantity) is not int for g in getattr(approval, "legs", ())):
        raise TypeError("an approval's legs are Leg values with whole-number quantities")  # N6: no int subclass
    stub = (any(r.code == "STUB" for r in getattr(approval, "reasons", ())) or getattr(approval, "risk_hash", "") == "stub"
            or str(getattr(approval, "approval_id", "")).startswith("STUB-"))  # three marks, each checked (S11-P11 J5)
    if stub and getattr(approval, "mode", "") not in SIM_MODES:
        raise TypeError("a stub approval never reaches an executor outside DEV and BACKTEST (N6)")
    if _ISSUED.get(getattr(approval, "approval_id", "")) != _digest(approval):
        raise TypeError(f"approval {getattr(approval, 'approval_id', '?')!r} was not issued by risk, or was changed")
    return approval
