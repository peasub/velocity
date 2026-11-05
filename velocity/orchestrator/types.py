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
    from velocity.engine.view import EventsView, MarketView, NoEarnings, ResearchView


class Action(str, Enum):
    NO_TRADE = "NO_TRADE"
    WATCH = "WATCH"
    BUY = "BUY"
    HOLD = "HOLD"
    TRIM = "TRIM"
    EXIT = "EXIT"


TRADING = frozenset({Action.BUY, Action.TRIM, Action.EXIT})  # the only actions that carry legs

# Reason codes after which a fresh SI2601 report may let a later decision buy (RI-7): provisional research, a run that
# may have been replaced, a newer run rejected. They belong to the seam, not to one rule set: the engine asks for a
# report for any decision that carries one (``velocity.engine.wiring.ask_for_reports``), and imports no rule module
# (Juno's S11-P03 review, P3-7). ``velocity.orchestrator.entry`` gives all three.
REQUEST_CODES = frozenset({"RESEARCH_PROVISIONAL", "RESEARCH_AMBIGUOUS", "NEWER_RUN_REJECTED"})


def _text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


@dataclass(frozen=True)
class Reason:
    code: str  # a stable code, e.g. "SMA20_ABOVE", "RESEARCH_STALE"
    text: str  # plain English for the ledger and the operator

    def __post_init__(self) -> None:
        if not (_text(self.code) and _text(self.text)):
            raise ValueError("a reason needs a code and a text (OR-6)")


MAX_LEG_QUANTITY = 10_000_000  # a sanity bound, far above any real order; risk sizes the actual limit (S12)
_PRICE_OF = {Kind.LIMIT: "limit", Kind.STOP: "stop", Kind.TRAILING_STOP: "trail", Kind.MARKET_ON_OPEN: None}


@dataclass(frozen=True)
class Leg:
    """One order request inside a proposal: entry, protective stop or exit (ARCHITECTURE §4.1).

    Long or flat (SC-1): an entry is a BUY; an exit and a protective stop are SELLs; a protective stop is a STP or a
    trailing stop. A leg carries exactly the price its kind uses, a finite Decimal above zero (Juno's S11-P01
    review, finding 4). An entry defaults to DAY, so a re-proposed entry never stacks on yesterday's; stops and
    exits default to GTC (finding 5)."""

    leg: str  # "entry", "protective" or "exit"
    side: Side
    kind: Kind
    quantity: int
    limit: Decimal | None = None
    stop: Decimal | None = None
    trail: Decimal | None = None
    tif: TimeInForce | None = None  # None: DAY for an entry, GTC otherwise

    def __post_init__(self) -> None:
        if self.leg not in ("entry", "protective", "exit"):
            raise ValueError(f"unknown leg {self.leg!r}")
        try:
            side, kind = Side(self.side), Kind(self.kind)
            tif = TimeInForce(self.tif) if self.tif is not None else (
                TimeInForce.DAY if self.leg == "entry" else TimeInForce.GTC)
        except ValueError as exc:
            raise ValueError(f"a leg's side, kind or time in force is not valid: {exc}") from None
        object.__setattr__(self, "side", side)
        object.__setattr__(self, "kind", kind)
        object.__setattr__(self, "tif", tif)
        if type(self.quantity) is not int or not 0 < self.quantity <= MAX_LEG_QUANTITY:  # no bool, no int subclass
            raise ValueError("a leg's quantity is a positive whole number of shares")
        if self.leg == "entry" and side is not Side.BUY:
            raise ValueError("Velocity is long or flat: an entry is a BUY (SC-1)")
        if self.leg in ("exit", "protective") and side is not Side.SELL:
            raise ValueError(f"long or flat (SC-1): a {self.leg} leg is a SELL")
        if self.leg == "protective" and kind not in (Kind.STOP, Kind.TRAILING_STOP):
            raise ValueError("a protective leg is a stop or a trailing stop")
        if self.leg == "protective" and tif is not TimeInForce.GTC:
            raise ValueError("a protective stop rests until filled or cancelled: GTC (ADR-017 rule 4; S11-P10 review, R8)")
        uses = _PRICE_OF[kind]
        for name in ("limit", "stop", "trail"):
            value = getattr(self, name)
            if name != uses:
                if value is not None:
                    raise ValueError(f"a {kind.value} leg carries no {name}")
            elif type(value) is not Decimal or not value.is_finite() or value <= 0:
                raise ValueError(f"a {kind.value} leg needs its {name} as a finite Decimal above zero")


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
        if not (_text(self.decision_id) and _text(self.security_id)):
            raise ValueError("a proposal needs a decision_id and a security_id")
        if type(self.session) is not dt.date:
            raise ValueError("a proposal's session is a date")
        try:
            object.__setattr__(self, "action", Action(self.action))
        except ValueError:
            raise ValueError(f"unknown action {self.action!r}") from None
        if isinstance(self.reasons, (str, bytes)) or isinstance(self.legs, (str, bytes)):
            raise ValueError("reasons and legs are sequences of Reason and Leg")
        object.__setattr__(self, "reasons", tuple(self.reasons))
        object.__setattr__(self, "legs", tuple(self.legs))
        if not self.reasons or not all(type(r) is Reason for r in self.reasons):
            raise ValueError("every decision, NO_TRADE included, carries its reasons (OR-6)")
        if not all(type(g) is Leg for g in self.legs):
            raise ValueError("a proposal's legs are Leg values")
        if self.legs and self.action not in TRADING:
            raise ValueError(f"a {self.action.value} decision carries no order legs")
        roles = {g.leg for g in self.legs}
        if self.action is Action.BUY and ("entry" not in roles or "exit" in roles):
            raise ValueError("a BUY needs an entry leg and carries no exit leg")
        if self.action is Action.BUY:  # one bracket: one entry, at most one protective stop for exactly its shares
            entries = [g for g in self.legs if g.leg == "entry"]
            stops = [g for g in self.legs if g.leg == "protective"]
            if len(entries) != 1 or len(stops) > 1 or any(g.quantity != entries[0].quantity for g in stops):
                raise ValueError("a BUY has one entry leg and at most one protective stop, for exactly the entry's "
                                 "quantity (round 2, N1; S11-P10 review, R2)")
            entry = entries[0]
            if entry.kind is Kind.LIMIT and any(g.kind is Kind.STOP and g.stop >= entry.limit for g in stops):
                raise ValueError("a protective stop at or above its limit entry's price would sell at once (R3)")
        if self.action in (Action.TRIM, Action.EXIT) and ("exit" not in roles or roles - {"exit"}):
            raise ValueError(f"a {self.action.value} carries exit legs only")


@dataclass(frozen=True)
class WorkingOrder:
    """An order still working at the broker or simulator, so decision code does not stack a second one."""

    order_id: str
    decision_id: str
    security_id: str
    leg: str
    side: Side
    kind: Kind
    quantity: int
    limit: Decimal | None
    stop: Decimal | None
    trail: Decimal | None
    tif: TimeInForce


@dataclass(frozen=True)
class DecisionContext:
    """Everything decision code may see at a session's close: views bound to the engine clock, never a store.
    Not built yet (ARCHITECTURE §4.1): the market condition and settled cash; ``cash`` is total cash."""

    session: dt.date
    now: dt.datetime
    market: "MarketView"
    research: "ResearchView | None"
    holdings: Mapping[str, int]
    cash: Decimal
    working: Mapping[str, tuple[WorkingOrder, ...]] = field(default_factory=dict)
    events: "EventsView | NoEarnings | None" = None  # earnings at the engine clock (S11-P11; ADR-019)

    def __post_init__(self) -> None:
        if self.events is None:  # no earnings data: every new entry is in blackout (Juno's S11-P11 review, J8)
            from velocity.engine.view import NoEarnings
            object.__setattr__(self, "events", NoEarnings())


class Orchestrator(Protocol):
    def decide(self, ctx: DecisionContext) -> list[Proposal]: ...
