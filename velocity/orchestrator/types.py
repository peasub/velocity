"""The decision seam's value types (S11-P01; ARCHITECTURE §2.2, §4.1, ADR-016).

The Orchestrator returns ``Proposal``s and nothing else: it never holds a broker, an executor or risk, and it reads
data only through the clock-bound views in its ``DecisionContext`` (``MarketView``, ``ResearchView``; §4.4). Every
proposal carries its reasons, NO_TRADE included (OR-6). Its legs are requests: only a risk-issued approval
(``velocity.risk.approval``) reaches execution. No LLM is anywhere in this path (OR-8).
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Mapping as AbcMapping
from dataclasses import dataclass, field
from decimal import Decimal
from enum import Enum
from typing import TYPE_CHECKING, Mapping, Protocol

from velocity.data.bars import to_decimal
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
# Reason codes of a HOLD the operator must hear about in PAPER and LIVE (Juno's S11-P04 review, P2-3; S12-P05): the
# earnings data of a held name could not be read, or a position has no exit plan. The engine alerts on them (D19); the
# codes are exit.v1's (``velocity.orchestrator.exits``), kept here so the engine imports no rule module.
ALERT_CODES = frozenset({"EARNINGS_NO_DATA_HELD", "NO_EXIT_PLAN"})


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
    trailing stop; an exit is a market-on-open or a limit order, never a stop: the position's one stop is its
    protective leg (Invariant S d; Juno's S11-P08 review, should-fix 3). A leg carries exactly the price its kind
    uses, a finite Decimal above zero (Juno's S11-P01 review, finding 4). An entry defaults to DAY, so a re-proposed
    entry never stacks on yesterday's; stops and exits default to GTC (finding 5)."""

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
        if self.leg == "exit" and kind not in (Kind.MARKET_ON_OPEN, Kind.LIMIT):  # no second stop-type seller
            raise ValueError("an exit leg is a market-on-open or a limit order: the position's one stop is its "
                             "protective leg (Invariant S d; S11-P08 review, should-fix 3)")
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

    @classmethod
    def from_record(cls, record: object) -> "Leg":
        """A leg as ``velocity.engine.journal.decision_record`` writes it (``leg``, ``side``, ``kind``, ``quantity``,
        ``limit``, ``stop``, ``trail``, ``tif``), in the ledger's stored form (prices as decimal text) or as built
        (Decimals), checked as any ``Leg`` is built. The one reader of a recorded leg, through ``Proposal.from_record``:
        the decision ledger runs it on append, so a leg a reader would refuse is refused at write time (S14-P02;
        Juno's S11-P12 build review, P3-R2-1), and the outcome reader reads with it. Anything it cannot read raises
        ``ValueError``."""
        if not isinstance(record, AbcMapping):
            raise ValueError("a recorded leg is a mapping of its fields")
        try:
            tif = record.get("tif")
            return cls(record["leg"], Side(record["side"]), Kind(record["kind"]), record["quantity"],
                       limit=_price(record.get("limit")), stop=_price(record.get("stop")),
                       trail=_price(record.get("trail")), tif=None if tif is None else TimeInForce(tif))
        except (KeyError, TypeError) as exc:
            raise ValueError(f"a recorded leg cannot be read: {type(exc).__name__}: {exc}") from None


def _price(value: object) -> Decimal | None:
    """A recorded price: None, or exact decimal text or a Decimal (``to_decimal``: never a float)."""
    return None if value is None else to_decimal(value)


MAX_HOLD_SESSIONS = 252  # a sanity bound on a plan's time limit (one year of sessions); the plan sets the real one


@dataclass(frozen=True)
class ExitPlan:
    """The exit plan a BUY carries (OR-1, OR-3; S11-P04), made at entry and followed until the position is flat.

    The protective stop is the BUY's own protective leg: it rests at the broker and is ratcheted there, so it is not
    repeated here. The plan adds what decision code acts on later, and only this, never a new opinion mid-trade:
    - ``hold_sessions``: the time limit. The position is sold at the open after it has been held this many sessions
      (the session of its first fill counts as one), as the studies' "sell N sessions later" control does;
    - ``exit_before_release``: sell at the open before the expected earnings reaction (ADR-019's PROPOSED default,
      VH-06's arm C)."""

    version: str
    hold_sessions: int
    exit_before_release: bool

    def __post_init__(self) -> None:
        if not _text(self.version):
            raise ValueError("an exit plan names its rule version")
        if type(self.hold_sessions) is not int or not 0 < self.hold_sessions <= MAX_HOLD_SESSIONS:
            raise ValueError(f"an exit plan's time limit is a whole number of sessions from 1 to {MAX_HOLD_SESSIONS}")
        if type(self.exit_before_release) is not bool:
            raise ValueError("exit_before_release is True or False")

    @classmethod
    def from_record(cls, record: object) -> "ExitPlan":
        """The plan exactly as ``velocity.engine.journal.decision_record`` writes it (S14-P02; DATA_CONTRACTS §3
        ``plan``): a mapping of ``version``, ``hold_sessions`` and ``exit_before_release`` and nothing else, each of
        the type the plan holds, the same in the stored form. Anything else raises ``ValueError``: a reader never
        guesses a plan, and never fills one in from today's settings."""
        if not isinstance(record, AbcMapping) or set(record) != set(PLAN_FIELDS):
            found = sorted(map(str, record)) if isinstance(record, AbcMapping) else type(record).__name__
            raise ValueError(f"a recorded plan holds exactly {', '.join(PLAN_FIELDS)}, not {found}")
        return cls(record["version"], record["hold_sessions"], record["exit_before_release"])


PLAN_FIELDS = ("version", "hold_sessions", "exit_before_release")  # a recorded plan's fields (decision_record)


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
    feature_versions: Mapping[str, str] = field(default_factory=dict)  # rule versions, and the settings they read (OR-6)
    plan: ExitPlan | None = None  # a BUY's exit plan (OR-1, OR-3; S11-P04); no other action carries one
    inputs: Mapping[str, object] = field(default_factory=dict)  # the values the decision's rules read (OR-6)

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
        if self.action is Action.TRIM and any(g.kind is not Kind.MARKET_ON_OPEN for g in self.legs):
            # ADR-018 rule 3, ARCHITECTURE §5.2 (c): a TRIM is a MOO sent after the stop is amended down by its size,
            # and the stop is amended back after the auction. A TRIM that works longer would sit beside a stop sized
            # for shares it may sell (Juno's S11-P10 review round 2, N2)
            raise ValueError("a TRIM is a market-on-open order (ADR-018 rule 3)")
        if self.plan is not None and (type(self.plan) is not ExitPlan or self.action is not Action.BUY):
            raise ValueError("only a BUY carries an exit plan, as an ExitPlan (OR-1, OR-3)")
        if not isinstance(self.inputs, AbcMapping):
            raise ValueError("a proposal's inputs are a mapping of the values its rules read (OR-6)")

    @classmethod
    def from_record(cls, record: object) -> "Proposal":
        """The decision a ``velocity.engine.journal.decision_record`` record holds, checked as any ``Proposal`` is
        built: its ``decision_id``, session (``as_of``), ``security_id``, ``action``, ``reasons``, ``legs`` (each
        through ``Leg.from_record``; missing or null: none) and ``plan`` (through ``ExitPlan.from_record``; missing or
        null: none), in the ledger's stored form (``as_of`` as ISO date text, prices as decimal text) or as built. The
        record's other fields (``inputs``, ``research``, ``feature_versions``, ``con_id``) are not read here.

        The one reader of a recorded decision (S14-P02; Juno's review, P3-1): the decision ledger runs it on append
        and the outcome reader reads with it, so the ledger refuses any decision whose legs, plan or action a reader would refuse; the record's ``schema`` and a BUY's ``plan`` key are the readers' own checks (DATA_CONTRACTS §3) (a HOLD with a leg, a
        BUY without one entry, a stop above its limit entry, a plan on anything but a BUY, a TRIM that is not a
        market-on-open order …). Anything it cannot read raises ``ValueError``."""
        if not isinstance(record, AbcMapping):
            raise ValueError("a recorded decision is a mapping of its fields")
        legs, plan, session = record.get("legs"), record.get("plan"), record.get("as_of")
        if legs is not None and not isinstance(legs, (list, tuple)):
            raise ValueError("a decision's legs are a list of legs (velocity.orchestrator.Leg)")
        read: list[Leg] = []
        for index, leg in enumerate(legs or ()):
            try:
                read.append(Leg.from_record(leg))
            except ValueError as exc:
                raise ValueError(f"leg {index} is not a leg velocity.orchestrator.Leg builds: {exc}") from None
        try:
            exit_plan = None if plan is None else ExitPlan.from_record(plan)
        except ValueError as exc:
            raise ValueError(f"its plan is not the exit plan journal.decision_record writes: {exc}") from None
        try:
            day = session if type(session) is dt.date else dt.date.fromisoformat(session)  # type: ignore[arg-type]
            if type(session) is str and day.isoformat() != session:  # readers compare as_of as text (resume.py)
                raise ValueError(f"a decision's as_of is its session as YYYY-MM-DD, not {session!r}")
            reasons = tuple(Reason(r["code"], r["text"]) for r in record["reasons"])
            return cls(record["decision_id"], day, record["security_id"], Action(record["action"]), reasons,
                       legs=tuple(read), plan=exit_plan)
        except (KeyError, TypeError) as exc:
            raise ValueError(f"a recorded decision cannot be read: {type(exc).__name__}: {exc}") from None


@dataclass(frozen=True)
class WorkingOrder:
    """An order still working at the broker or simulator, so decision code does not stack a second one.

    ``level`` (S11-P12, DE3-2 (b)) is a stop's trigger price resting at the close, before that close's ratchet: a
    trailing stop's high-water mark less its trail (``SimOrder.stop_level``), a STP's price; None for any other order,
    and for an executor that does not give it. The outcome of a HOLD reads it from the decision's ``position``
    snapshot (``velocity.engine.journal.position_of``); with None there, that outcome is a named defect, never a
    guessed stop. The reader contract, S13's and S14's as for ``limit``, ``stop`` and ``trail``: a finite Decimal or
    None, never a float, since ``portfolio_state_ref`` hashes every field before any proposal and refuses a float
    (Juno's round 2, P3-R2-2). Last, with a default, so every older constructor still builds one."""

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
    level: Decimal | None = None


@dataclass(frozen=True)
class Held:
    """A position held at the close, as decision code sees it (S11-P04): the BUY that opened it, when, and its plan.
    The engine builds it from the executor (which order opened the position, and in which session) and from the
    plans of the BUYs risk approved; decision code never counts sessions itself."""

    security_id: str
    quantity: int
    decision_id: str  # the BUY whose entry opened the position
    opened: dt.date  # the session of the position's first fill
    sessions: int  # sessions held: from the first fill's session to the decided session, both included
    plan: ExitPlan | None  # the plan that BUY carried; None when it carried none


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
    positions: Mapping[str, Held] = field(default_factory=dict)  # held positions and their plans (S11-P04)

    def __post_init__(self) -> None:
        if self.events is None:  # no earnings data: every new entry is in blackout (Juno's S11-P11 review, J8)
            from velocity.engine.view import NoEarnings
            object.__setattr__(self, "events", NoEarnings())


class Orchestrator(Protocol):
    def decide(self, ctx: DecisionContext) -> list[Proposal]: ...
