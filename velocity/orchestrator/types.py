"""The decision seam's value types (S11-P01; ARCHITECTURE §2.2, §4.1, ADR-016).

The Orchestrator returns ``Proposal``s and nothing else: it never holds a broker, an executor or risk, and it reads
data only through the clock-bound views in its ``DecisionContext`` (``MarketView``, ``ResearchView``; §4.4). Every
proposal carries its reasons, NO_TRADE included (OR-6). Its legs are requests: only a risk-issued approval
(``velocity.risk.approval``) reaches execution. No LLM is anywhere in this path (OR-8).
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from decimal import Decimal
from enum import Enum
from typing import TYPE_CHECKING, Mapping, Protocol

from velocity.engine.fills import Kind, Side, TimeInForce

if TYPE_CHECKING:
    from velocity.engine.view import MarketView, ResearchView


class Action(str, Enum):
    NO_TRADE = "NO_TRADE"
    WATCH = "WATCH"
    BUY = "BUY"
    HOLD = "HOLD"
    TRIM = "TRIM"
    EXIT = "EXIT"


TRADING = frozenset({Action.BUY, Action.TRIM, Action.EXIT})  # the only actions that carry legs


@dataclass(frozen=True)
class Reason:
    code: str  # a stable code, e.g. "SMA20_ABOVE", "RESEARCH_STALE"
    text: str  # plain English for the ledger and the operator

    def __post_init__(self) -> None:
        if not self.code or not self.text:
            raise ValueError("a reason needs a code and a text (OR-6)")


@dataclass(frozen=True)
class Leg:
    """One order request inside a proposal: entry, protective stop or exit (ARCHITECTURE §4.1)."""

    leg: str  # "entry", "protective" or "exit"
    side: Side
    kind: Kind
    quantity: int
    limit: Decimal | None = None
    stop: Decimal | None = None
    trail: Decimal | None = None
    tif: TimeInForce = TimeInForce.GTC

    def __post_init__(self) -> None:
        if self.leg not in ("entry", "protective", "exit"):
            raise ValueError(f"unknown leg {self.leg!r}")
        if isinstance(self.quantity, bool) or not isinstance(self.quantity, int) or self.quantity <= 0:
            raise ValueError("a leg's quantity is a positive whole number of shares")
        if self.side is Side.SELL and self.leg == "entry":
            raise ValueError("Velocity is long or flat: an entry is a BUY (SC-1)")


@dataclass(frozen=True)
class Proposal:
    decision_id: str
    session: dt.date
    security_id: str
    action: Action
    reasons: tuple[Reason, ...]
    legs: tuple[Leg, ...] = ()
    con_id: int | None = None
    research: Mapping[str, object] | None = None  # SI2601's levels and whether Velocity agrees (RI-3)
    feature_versions: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.decision_id:
            raise ValueError("a proposal needs a decision_id")
        if not self.reasons:
            raise ValueError("every decision, NO_TRADE included, carries its reasons (OR-6)")
        if self.legs and self.action not in TRADING:
            raise ValueError(f"a {self.action.value} decision carries no order legs")
        if self.action is Action.BUY and not any(leg.leg == "entry" for leg in self.legs):
            raise ValueError("a BUY needs an entry leg")
        if self.action in (Action.TRIM, Action.EXIT) and not any(leg.leg == "exit" for leg in self.legs):
            raise ValueError(f"a {self.action.value} needs an exit leg")


@dataclass(frozen=True)
class DecisionContext:
    """Everything decision code may see at a session's close: views bound to the engine clock, never a store."""

    session: dt.date
    now: dt.datetime
    market: "MarketView"
    research: "ResearchView | None"
    holdings: Mapping[str, int]
    cash: Decimal


class Orchestrator(Protocol):
    def decide(self, ctx: DecisionContext) -> list[Proposal]: ...
