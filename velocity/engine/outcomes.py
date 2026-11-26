"""Outcome records: each decision's return over a horizon, beside its two controls' (S11-P07, S11-P12; DE-3, OR-3,
OR-4, OR-6; DATA_CONTRACTS §3 ``velocity.outcome.v1``; HOLD, TRIM and EXIT: the DE3-2 (b) design,
``docs/designs/S11-P12_DE3-2b_HELD_OUTCOMES.md``).

``measure(decision, view, calendar, horizon, schedule)`` is pure: it reads the decision record and the security's
closed bars through the clock-bound ``MarketView``, and returns the ``outcome`` record the ledger appends (it writes
nothing itself). One window for all three returns: from the open of the session after the decision (``entry_session``)
to the open ``horizon`` sessions later (``end_session``), where whatever is still held is sold. That is the study
control's window (``velocity.studies.baselines.control``: bought at the open of t+1, sold at the open of t+1+H).

**The three returns of a NO TRADE, WATCH or BUY** (basis ``PROPOSED_LEGS_ON_BARS``; a decision on a held position is
below), each net of every cost (``velocity.engine.costs``: commission, regulatory fees, slippage; the schedule the
executor books, ``Schedule.from_settings``), a fraction of the cash a buy takes (``costs.outlay``):
``(shares x sale price after slippage - the sale's fees) / outlay - 1``, rounded to 6 places (0.01 basis point):
- ``decision``: the decision's own legs, as proposed, on the bars, by the engine's fill rules (``fills.fill_price``,
  ``fills.trail_after_close``, as ``SimExecutor`` works them): the entry within its time in force (a market-on-open or
  DAY entry only on the first session); its protective stop from the bar the entry fills on (matched from the entry's
  fill price when the entry filled inside the bar, R3), a trailing stop starting from the decision session's close and
  ratcheted at each close once working; the plan's time limit (``plan.hold_sessions``: sold at the open that many
  sessions after the first fill's session, as exit.v1 does). A BUY whose entry never fills is flat: 0. A NO TRADE or
  WATCH places no order: 0 (Velocity stayed out; the cash earns nothing in this price-only measure).
- ``buy_next_open`` (OR-4's control): bought at the entry session's open, held to the end, no stop.
- ``hold_to_horizon`` (OR-3's control): the decision's own entry, held to the end with no stop and no time limit; an
  entry that never fills counts as flat (OR-4: "counting its unfilled trades"). A decision with no entry leg (NO
  TRADE, WATCH) or a market-on-open entry has the same entry as ``buy_next_open``, so the two controls are one trade.

**Shares:** a BUY's entry quantity for all three paths; a NO TRADE or WATCH, the whole shares ``notional`` ($10,000,
the studies' ``NOTIONAL``) buys at the entry session's open, at least one; the record names that notional. So the
three returns of one decision share one size, and a decision compares with its controls fairly (OR-3, OR-4); across
decisions the sizes differ (a $200 BUY's costs drag more than a $10,000 NO TRADE's control), so compare differences,
such as ``decision`` minus ``buy_next_open``, never control returns of different decisions (Juno's S11-P07 outcomes
review, DE3-6).

**No look-ahead, no partial data** (DE-1, ADR-008): ``measured_at`` is the view's now, and the record's ``known_at``
(the same instant). A horizon whose end session has not closed by then raises ``OutcomeNotYet``; every bar is read
through the view, so only closed sessions and the versions known at its time are used (or at its vintage, recorded, in
a DEV or BACKTEST run on history loaded later; paper and live never read with one). A session of the window without a
bar, or with a bar that is not usable, refuses the outcome (``OutcomeRefused``), and so do a trailing stop's missing
or unusable first close, a limit entry whose trailing stop would sell at once (N4) and a window off the exchange
calendar: it is measured again once the data is repaired, never filled in.

**A usable bar** (``usable_bar``; Juno's S11-P07 outcomes review round 3, R3-2) has quality OK and is settled
(``settled_bar``): dated on a session and known at or after that session's close. The loader's gate marks an early
pull SUSPECT and refuses a bar on a day that is not a session (``velocity.data.quality``), but not every writer of the
store runs it (S14's daily pull, a repair tool), so the measure checks the clock itself: a bar pulled before its close
and stored OK never prices a fill, and a bar dated on a weekend never raises ``NotSessionError``.

**Censoring** (Juno's S11-P07 outcomes review, DE3-1): a halted or delisted stock's missing bar is never repaired, so
a refusal for data or for the bracket carries its ``reason`` (``CENSOR_REASONS``), and ``censor`` builds the
``CENSORED`` outcome the writer appends once it gives up waiting: no returns, the reason, the refusal's words and the
newest session with a bar. Every decision past its horizon then has one current outcome, measured or censored, and a
summary built from them shows what it leaves out (survivorship). A later repair re-measures it (``supersedes``). When
the bars before the gap already fix the decision's own path (its stop or time limit sold before it, or its entry ended
unfilled), the censoring keeps that path and its return, so a stop-out's loss before a halt or a delisting is never
dropped (round 2, R2-1); the controls, held to the end, are not kept.

**The ledger checks the record** before it writes it (``velocity.ledger.outcome.check_outcome``): bound to its recorded
decision, measured after its horizon's close, each return priced again from the record's own fills and costs by the
one formula both use (``net_return``). One outcome per decision and horizon: a re-measure, say after a bar is
corrected, passes the current outcome's ledger ``hash`` as ``supersedes``.

**Decisions on a held position** (HOLD, TRIM, EXIT; S11-P12, DE3-2 (b), basis ``HELD_ON_BARS``): measured on the shares
the decision is about, read from the decision record's ``position`` snapshot (``journal.position_of``: what it saw at
its close, never a position rebuilt later), from the decision close's mark (``as_of``'s close, whose bar must be
usable; ``mark``), over the same window, by ``velocity.ledger.outcome.held_return``: the sale's cash after its costs
over the shares' value at the mark, less one (no buy is charged: the shares are held). Three returns, all on one
quantity (a HOLD's shares held, ``HELD``; a TRIM's or EXIT's one market-on-open exit leg, ``DECISION``):
- ``sell_next_open``: sold at ``entry_session``'s open; ``hold_to_horizon`` (OR-3): held with no stop to
  ``end_session``'s open;
- ``decision``: an EXIT's or TRIM's own leg, which is ``sell_next_open`` fill for fill; a HOLD's path is held under the
  position's resting protective stop (a trailing stop from ``level + trail``, ratcheted first with the decision close's
  own bar, then at each close; a STP fixed), sold at its plan's time limit (the open ``hold_sessions - sessions + 1``
  sessions after ``as_of``, exit.v1's rule, ``TIME_LIMIT``) or at ``end_session``'s open, whichever comes first,
  unless the stop fired before (``STOP``). With no stop and no limit in the window it is ``hold_to_horizon``.
Every case the rule leaves out (the design's §2, ``HELD_LIMITS``) is refused with no reason and its ``limit`` named,
before any bar is read, so it is a defect, never a censoring: no snapshot, or one that could not read a field the
measure needs (``unreadable``: any for a HOLD, the shares for a TRIM or EXIT; a null working sell; Juno's round 2,
P3-R2-1), an exit leg that is not one market-on-open, an EXIT that is not every share held or a TRIM that is not
fewer, a HOLD beside a working ``stop_fired`` sale (ARCHITECTURE §5.2 rule P, a documented live state) or any other
sell, under a stop that does not cover exactly the shares held, at or past its time limit, or under a stop whose rule
or level is unknown. A held censoring always keeps its ``position``, and its own path (with its mark) when the bars
before the gap fixed it: an EXIT's or TRIM's next-open sale, a HOLD's stop or time limit. The mark bar's ``known_at``
joins ``bars_known_at``.

**Left out, and stated in the record's ``basis``:** the risk verdict (a vetoed or shrunk BUY, TRIM or EXIT is measured
as proposed: the Orchestrator's choice, not the account's; the account's own P&L comes from its fills), the cash a
gapped market-on-open entry could not pay (``SimExecutor``'s ``unpaid``), the 10% volume cap on a fill
(``fills.PARTICIPATION``), a sale before an earnings release (a later EXIT decision), risk's kill sales, and for a held
decision dividends (the bars are price only) and splits (no corporate-action table loads yet: a summary flags or
excludes a window with one; the design's §6, "For Atlas" 2).
"""

from __future__ import annotations

import datetime as dt
from dataclasses import asdict, dataclass, replace
from decimal import Decimal
from typing import Any, Mapping, NamedTuple, Sequence

from velocity.data.bars import Bar, as_utc, to_decimal
from velocity.data.calendar import MarketCalendar
from velocity.engine.costs import Schedule
from velocity.engine.fills import Kind, Side, SimOrder, TimeInForce, fill_price, trail_after_close
from velocity.engine.journal import SCHEMA as DECISION_SCHEMA
from velocity.engine.view import LookAheadError, MarketView
from velocity.ledger.log import MODES, stored
from velocity.ledger.outcome import (BASIS, CENSOR_REASONS, EXIT_READS, FLAT, HELD_BASIS, POSITION, SCHEMA, SELL,
                                     SIM_MODES, TRAIL_LOOKBACK, OutcomeInvalid, held_return, net_return,
                                     notional_shares)
from velocity.orchestrator.types import MAX_HOLD_SESSIONS, Action, ExitPlan, Leg, Proposal, Reason

NOTIONAL = Decimal("10000")  # the studies' notional (velocity.studies.baselines.NOTIONAL; a test keeps them equal)
MEASURED = tuple(Action)  # every decision is measured: HOLD, TRIM and EXIT on its position (DE3-2 (b))
HELD = (Action.HOLD, Action.TRIM, Action.EXIT)  # decisions on a held position: HELD_ON_BARS
# Why a held decision is not measured (design §2, "Where the rule stops"): a named defect, never a censoring. The
# writer's tally names each (``Defect.limit``); STOP_FIRED_WORKING is ARCHITECTURE §5.2 rule P's documented live state
# (a stop fired and its sale stands for it), told apart from the anomalies (P3-6).
HELD_LIMITS = ("NO_POSITION", "SNAPSHOT_UNREADABLE", "EXIT_LEGS", "EXIT_NOT_MOO", "EXIT_SIZE", "SELLS_ANOMALY",
               "STOP_FIRED_WORKING", "AT_TIME_LIMIT", "STOP_UNKNOWN")


class OutcomeRefused(ValueError):
    """An outcome that cannot be measured from this decision and these bars (a missing or suspect bar, a record that
    is not a decision, a held decision the measure leaves out). Nothing is returned, so nothing is written. ``reason``
    is one of ``CENSOR_REASONS`` when the writer may record it as a censoring once it gives up (``censor``), and None
    for the rest: a defect, never censored. ``limit`` names the held-decision limit hit (``HELD_LIMITS``), if any."""

    def __init__(self, message: str, reason: str | None = None, *, limit: str | None = None) -> None:
        super().__init__(message)
        if reason is not None and reason not in CENSOR_REASONS:
            raise ValueError(f"an outcome is censored for one of {', '.join(CENSOR_REASONS)}, not {reason!r}")
        if limit is not None and (reason is not None or limit not in HELD_LIMITS):
            raise ValueError(f"a held decision's limit is one of {', '.join(HELD_LIMITS)}, never censored: {limit!r}")
        self.reason, self.limit = reason, limit


class OutcomeNotYet(LookAheadError):
    """The horizon's end session has not closed at the view's now: measuring now would need bars not yet known."""


def settled_bar(bar: Bar, calendar: MarketCalendar) -> bool:
    """Whether ``bar`` is dated on a session and was known at or after that session's close: a closed session's bar,
    whatever its quality flag (Juno's S11-P07 outcomes review round 3, R3-1 and R3-2). A pull before the close, flagged
    by the loader or stored OK by a writer that skipped its gate, is not; nor is a bar dated on a day that is not a
    session, which is answered here, never with ``NotSessionError``."""
    return calendar.is_session(bar.session) and bar.known_at >= calendar.close_utc(bar.session)


def usable_bar(bar: Bar, calendar: MarketCalendar) -> bool:
    """Whether a path may price with ``bar``: settled (``settled_bar``) and its quality OK. The one test for every bar
    a path reads: the window's, a kept path's and a trailing stop's first close (R3-2)."""
    return bar.quality == "OK" and settled_bar(bar, calendar)


def _unusable(bar: Bar, calendar: MarketCalendar) -> str:
    """Why ``bar`` is not usable, in the words a refusal names: its flag, or what the clock says."""
    if bar.quality != "OK":
        return bar.quality
    return "pulled before its close" if calendar.is_session(bar.session) else "not a session"


@dataclass(frozen=True)
class _Path:
    """One path through the window: how it ended (``HORIZON``, ``STOP``, ``TIME_LIMIT``, ``NOT_FILLED`` or
    ``NO_ORDER``), its net return, and its fills (session, price before slippage, and how it filled)."""

    end: str
    net: Decimal
    entry: dict[str, Any] | None = None
    exit: dict[str, Any] | None = None

    def record(self) -> dict[str, Any]:
        return {"end": self.end, "entry": self.entry, "exit": self.exit}


def _fill(bar: Bar, price: Decimal, how: str) -> dict[str, Any]:
    return {"session": bar.session, "price": price, "how": how}


def _net(quantity: int, bought: Bar, buy_price: Decimal, sold: Bar, sell_price: Decimal, schedule: Schedule, *,
         stop: bool) -> Decimal:
    """The round trip's return after costs: ``velocity.ledger.outcome.net_return``, the formula the ledger prices the
    record's fills with again."""
    try:
        return net_return(quantity, bought.session, buy_price, sold.session, sell_price, schedule, stop=stop)
    except OutcomeInvalid as exc:
        raise OutcomeRefused(str(exc)) from None


def _trade(window: Sequence[Bar | None], entry: SimOrder, schedule: Schedule, *, stop: SimOrder | None = None,
           hold: int | None = None) -> _Path | None:
    """Work ``entry`` (and its ``stop`` from the entry's fill, and the plan's time limit ``hold``) through the window
    by the engine's fill rules, and sell what is still held at the last session's open. A session whose bar is missing
    or not OK is None (``censor``'s window; ``measure``'s has none): a path that reaches one while it waits to buy or
    holds is not known, so None (Juno's S11-P07 outcomes review round 2, R2-1)."""
    quantity, last = entry.quantity, len(window) - 1
    bought: tuple[Bar, Decimal, str] | None = None  # the entry's bar, fill price and how it filled
    limit_at = last  # where the plan's time limit sells, once the entry has filled

    def sold(end: str, bar: Bar, price: Decimal, how: str, *, by_stop: bool) -> _Path:
        assert bought is not None
        start, paid_price, how_in = bought
        return _Path(end, _net(quantity, start, paid_price, bar, price, schedule, stop=by_stop),
                     _fill(start, paid_price, how_in), _fill(bar, price, how))

    for i, bar in enumerate(window):
        if bought is None:
            if i == last or (i > 0 and (entry.kind is Kind.MARKET_ON_OPEN or entry.tif is TimeInForce.DAY)):
                break  # the horizon is over, or a market-on-open or DAY entry ended with its session (fills.match)
            if bar is None:
                return None  # the entry may have filled on this session: not known
            found = fill_price(entry, bar)
            if found is None:
                continue
            bought = (bar, *found)
            if hold is not None:
                limit_at = i + hold
            if found[1] in ("limit", "stop"):  # filled inside the bar: its stop is matched from that fill (R3)
                bar = replace(bar, open=found[0])
        elif bar is None:
            return None  # held through this session: not known
        elif i in (limit_at, last):  # sold at the open, before any stop (a market-on-open sale)
            return sold("TIME_LIMIT" if i == limit_at and hold is not None else "HORIZON", bar, bar.open, "open",
                        by_stop=False)
        if stop is not None:
            hit = fill_price(stop, bar)
            if hit is not None:
                return sold("STOP", bar, hit[0], hit[1], by_stop=True)
            stop = trail_after_close(stop, bar)  # the daily ratchet: closes only, applies from the next session
    return _Path("NOT_FILLED", FLAT)


def _known(path: _Path | None) -> _Path:
    """A path through ``measure``'s window, which has an OK bar on every session, so it always ends."""
    assert path is not None
    return path


def _orders(proposal: Proposal, entry: Leg, bars: list[Bar], calendar: MarketCalendar
            ) -> tuple[SimOrder, SimOrder | None, int | None, list[dt.datetime]]:
    """The decision's entry and protective stop as ``SimExecutor`` works them, its plan's time limit, and the
    ``known_at`` of the close a trailing stop starts from (the decision session's, R6). Refuses, with the reason a
    censoring names, a trailing stop with no close in ``bars`` (the month to the decision) or a first close that is
    not usable (``usable_bar``, R3-2), and a limit entry whose trailing stop would sell at once (N4)."""
    sid = proposal.security_id
    buy = SimOrder("entry", sid, entry.side, entry.kind, entry.quantity, limit=entry.limit, stop=entry.stop,
                   tif=entry.tif)
    hold = proposal.plan.hold_sessions if proposal.plan is not None else None
    protective = next((g for g in proposal.legs if g.leg == "protective"), None)
    if protective is None:
        return buy, None, hold, []
    high_water, used = None, []
    if protective.kind is Kind.TRAILING_STOP:  # starts from the decision session's close (SimExecutor, R6)
        before = [b for b in bars if b.session <= proposal.session]
        if not before:
            raise OutcomeRefused(f"{sid}: no close in the month to {proposal.session.isoformat()}: a trailing "
                                 "stop starts from one", "MISSING_BAR")
        if not usable_bar(before[-1], calendar):  # it sets every level of the stop, as a window bar sets a price
            raise OutcomeRefused(f"{sid}: the close a trailing stop starts from, {before[-1].session}, is "
                                 f"{_unusable(before[-1], calendar)}: measured again once repaired, never filled in",
                                 "BAR_NOT_OK")
        high_water = before[-1].close
        used.append(before[-1].known_at)
        if entry.kind is Kind.LIMIT and high_water - protective.trail >= entry.limit:
            raise OutcomeRefused(f"{sid}: a trailing stop starting at {high_water - protective.trail} would "
                                 f"sell at once below its limit entry at {entry.limit}; the simulator refuses "
                                 "this bracket (S11-P10 review round 2, N4)", "BRACKET_REFUSED")
    stop = SimOrder("protective", sid, protective.side, protective.kind, protective.quantity, stop=protective.stop,
                    trail=protective.trail, high_water=high_water, tif=protective.tif)
    return buy, stop, hold, used


def _kept(proposal: Proposal, bars: list[Bar], days: list[dt.date], schedule: Schedule,
          calendar: MarketCalendar) -> _Path | None:
    """The decision's own path when the bars before the window's first session without a usable bar already fix it
    (Juno's S11-P07 outcomes review round 2, R2-1; ``usable_bar``, round 3, R3-2): its stop or its plan's time limit
    sold before that session, or its entry ended unfilled (a market-on-open or DAY entry after its own session, any
    entry by the last session, where none starts). None when the path waits to buy or holds at that session, for a
    NO TRADE or WATCH (its own return is 0 by its action), and when its stop cannot be worked (``_orders`` refuses)."""
    entries = [g for g in proposal.legs if g.leg == "entry"]
    if not entries:
        return None
    try:
        buy, stop, hold, _ = _orders(proposal, entries[0], bars, calendar)
    except OutcomeRefused:
        return None
    usable = {b.session: b for b in bars if usable_bar(b, calendar)}
    return _trade([usable.get(d) for d in days], buy, schedule, stop=stop, hold=hold)


def _price(value: Any) -> Decimal | None:
    return None if value is None else to_decimal(value)


class _Terms(NamedTuple):
    """What a held decision is measured on (design §§2-3): its position snapshot (the record's ``position``, typed),
    the shares and their basis, a HOLD's protective stop as it rested at the decision's close (before that close's
    ratchet), and the index in the window where its plan's time limit sells (None: no plan)."""

    position: dict[str, Any]
    quantity: int
    basis: str
    stop: SimOrder | None
    limit_at: int | None


def _typed(raw: Any) -> dict[str, Any]:
    """The decision's stored ``position`` (``journal.position_of``) with its dates and prices typed again; a null
    working sell stays null here, for ``_terms`` to refuse (P3-R2-1). ``KeyError``, ``TypeError`` or ``ValueError``
    when it is not a snapshot."""
    if not isinstance(raw, Mapping) or set(raw) != set(POSITION):
        raise ValueError(f"a position snapshot names exactly {', '.join(POSITION)}")
    plan, opened = raw["plan"], raw["opened"]
    sells = []
    for sell in raw["sells"]:
        if sell is not None and (not isinstance(sell, Mapping) or set(sell) != set(SELL)):
            raise ValueError(f"a working sell names exactly {', '.join(SELL)}")
        sells.append(None if sell is None else {**sell, **{k: _price(sell[k]) for k in ("level", "limit", "trail")}})
    return {**raw, "opened": None if opened is None else dt.date.fromisoformat(opened), "sells": sells,
            "plan": None if plan is None else asdict(ExitPlan(plan["version"], plan["hold_sessions"],
                                                              plan["exit_before_release"])),
            "unreadable": list(raw["unreadable"])}


def _terms(proposal: Proposal, raw: Any) -> _Terms:
    """A held decision's terms (``_Terms``), or ``OutcomeRefused`` with no reason and the ``limit`` it hits, for
    every case the measure leaves out (design §2, "Where the rule stops"; fail loud): no position, or one it cannot
    read (a field it needs that the snapshot nulled: for a HOLD any, for a TRIM or EXIT its shares, ``EXIT_READS``; a
    null working sell: P3-R2-1); an EXIT or TRIM that is not one market-on-open exit leg, an EXIT of fewer shares than
    held, a TRIM of all (P3-4); a HOLD beside a working ``stop_fired`` sale (ARCHITECTURE §5.2 rule P), beside any
    other sell, or under a stop that does not cover exactly the shares held, or more than one; a HOLD at or past its
    plan's time limit (exit.v1 would have sold); a stop whose rule or level is unknown. These come from the record
    alone, so they are refused before any bar is read: never censored."""
    action, ident = proposal.action, proposal.decision_id

    def refuse(limit: str, words: str) -> OutcomeRefused:
        return OutcomeRefused(f"{ident}: a {action.value} {words}", limit=limit)

    if raw is None:
        raise refuse("NO_POSITION", "decides a held position, and its decision record has no position snapshot")
    unreadable = raw.get("unreadable") if isinstance(raw, Mapping) else None
    if unreadable and (action is Action.HOLD or set(EXIT_READS) & set(unreadable)):
        raise refuse("SNAPSHOT_UNREADABLE", f"has a position snapshot that could not read {unreadable} (P3-R2-1)")
    try:
        position = _typed(raw)
    except (KeyError, TypeError, ValueError) as exc:
        raise refuse("SNAPSHOT_UNREADABLE", f"has a position snapshot that cannot be read: {exc}") from None
    held, sells = position["quantity"], position["sells"]
    if type(held) is not int or held < 1:
        raise refuse("NO_POSITION", f"is measured on the shares held, and its snapshot holds {held!r}")
    if any(sell is None for sell in sells):
        raise refuse("SNAPSHOT_UNREADABLE", "has a null working sell in its snapshot: refused, never skipped "
                                            "(P3-R2-1)")
    if action is not Action.HOLD:
        if len(proposal.legs) != 1:
            raise refuse("EXIT_LEGS", f"is measured on one exit leg, not {len(proposal.legs)}")
        (leg,) = proposal.legs
        if leg.kind is not Kind.MARKET_ON_OPEN:
            raise refuse("EXIT_NOT_MOO", f"exit leg is a {leg.kind.value}: only a market-on-open exit is measured "
                                         "(no rule set proposes another)")
        if (leg.quantity != held) if action is Action.EXIT else (leg.quantity >= held):
            raise refuse("EXIT_SIZE", f"of {leg.quantity} with {held} held: an EXIT sells every share, a TRIM fewer "
                                      "(a mismatch between the holdings and risk's exposure; P3-4)")
        return _Terms(position, leg.quantity, "DECISION", None, None)
    if any(sell["leg"] == "stop_fired" for sell in sells):
        raise refuse("STOP_FIRED_WORKING", "while a stop_fired sale works: the stop has fired and its sale stands "
                                           "for it (ARCHITECTURE §5.2 rule P), a documented live state, not a hold")
    stops = [sell for sell in sells if sell["leg"] == "protective"]
    if len(stops) != len(sells) or len(stops) > 1 or any(sell["quantity"] != held for sell in stops):
        beside = [(s["leg"], s["quantity"]) for s in sells]
        raise refuse("SELLS_ANOMALY", f"of {held} held beside working sells {beside}: not one stop for exactly the "
                                      "shares held, for reconciliation")
    plan, limit_at = position["plan"], None
    if plan is not None:
        sessions = position["sessions"]
        if type(sessions) is not int or sessions < 1:
            raise refuse("SNAPSHOT_UNREADABLE", f"under a plan has no sessions held in its snapshot ({sessions!r})")
        if sessions >= plan["hold_sessions"]:
            raise refuse("AT_TIME_LIMIT", f"held {sessions} sessions under a plan of {plan['hold_sessions']}: at its "
                                          "time limit exit.v1 sells")
        limit_at = plan["hold_sessions"] - sessions  # the open hold_sessions - sessions + 1 sessions after as_of
    stop = None
    if stops:
        kind, level, trail = stops[0]["kind"], stops[0]["level"], stops[0]["trail"]
        sid = proposal.security_id
        if kind == Kind.TRAILING_STOP.value and level is not None and trail is not None:
            stop = SimOrder("protective", sid, Side.SELL, Kind.TRAILING_STOP, held, trail=trail,
                            high_water=level + trail)
        elif kind == Kind.STOP.value and level is not None:
            stop = SimOrder("protective", sid, Side.SELL, Kind.STOP, held, stop=level)
        else:
            raise refuse("STOP_UNKNOWN", f"under a {kind} stop at {level} (trail {trail}): its rule or level is "
                                         "unknown")
    return _Terms(position, held, "HELD", stop, limit_at)


def _sale(end: str, bar: Bar, price: Decimal, how: str, quantity: int, mark: Bar, schedule: Schedule) -> _Path:
    """A held path's sale on ``bar`` (it buys nothing), priced from ``mark``'s close by ``held_return``."""
    try:
        net = held_return(quantity, mark.close, bar.session, price, schedule, stop=end == "STOP")
    except OutcomeInvalid as exc:
        raise OutcomeRefused(str(exc)) from None
    return _Path(end, net, None, _fill(bar, price, how))


def _hold(window: Sequence[Bar | None], mark: Bar, terms: _Terms, schedule: Schedule) -> _Path | None:
    """A HOLD's own path (design §2, the engine's rules as ``_trade`` applies them to a BUY's stop): its stop ratcheted
    with the decision close's own bar first (step 1: the simulator ratchets after the decision; ``max`` makes it
    harmless if that close was applied already); at each session the plan's time limit sells at the open first, then
    the last session's open, then the stop (``fill_price``: at the stop, or at an open through it), else the stop
    ratchets at the close. None when it reaches a session without a usable bar while held (``censor``'s window)."""
    stop = None if terms.stop is None else trail_after_close(terms.stop, mark)
    last = len(window) - 1
    for i, bar in enumerate(window):
        if bar is None:
            return None  # held through this session: not known
        if i in (terms.limit_at, last):  # sold at the open, before any stop (TIME_LIMIT on end_session too)
            return _sale("TIME_LIMIT" if i == terms.limit_at else "HORIZON", bar, bar.open, "open", terms.quantity,
                         mark, schedule)
        if stop is not None:
            hit = fill_price(stop, bar)
            if hit is not None:
                return _sale("STOP", bar, hit[0], hit[1], terms.quantity, mark, schedule)
            stop = trail_after_close(stop, bar)
    raise AssertionError("a window's last session always sells")  # pragma: no cover


def _read(decision: Mapping[str, Any]) -> tuple[Proposal, str, Any]:
    """The decision record (as ``journal.decision_record`` builds it, or as the ledger stores and reads it back),
    checked as a ``Proposal`` is, its mode and its stored ``position`` snapshot (None for a record without one)."""
    if not isinstance(decision, Mapping):
        raise OutcomeRefused("a decision record is a mapping of fields")
    try:
        plain = stored(decision)  # the ledger's value checks; both forms become the stored one
    except ValueError as exc:
        raise OutcomeRefused(f"the decision record could not be stored: {exc}") from None
    if plain.get("kind", "decision") != "decision" or plain.get("schema") != DECISION_SCHEMA:
        raise OutcomeRefused(f"not a {DECISION_SCHEMA} record")
    if plain.get("mode") not in MODES:
        raise OutcomeRefused(f"the decision's mode must be one of {list(MODES)}")
    try:
        legs = tuple(Leg(g["leg"], Side(g["side"]), Kind(g["kind"]), g["quantity"], limit=_price(g.get("limit")),
                         stop=_price(g.get("stop")), trail=_price(g.get("trail")),
                         tif=None if g.get("tif") is None else TimeInForce(g["tif"]))
                     for g in plain.get("legs") or ())
        plan = plain.get("plan")
        proposal = Proposal(plain["decision_id"], dt.date.fromisoformat(plain["as_of"]), plain["security_id"],
                            Action(plain["action"]), tuple(Reason(r["code"], r["text"]) for r in plain["reasons"]),
                            legs=legs, plan=None if plan is None else ExitPlan(plan["version"], plan["hold_sessions"],
                                                                               plan["exit_before_release"]))
    except (KeyError, TypeError, ValueError) as exc:
        raise OutcomeRefused(f"the decision record cannot be read as a decision: {exc}") from None
    return proposal, plain["mode"], plain.get("position")


def window(calendar: MarketCalendar, as_of: dt.date, horizon: int) -> list[dt.date]:
    """The sessions from the one after ``as_of`` to ``horizon`` sessions after it, both included: ``entry_session``
    first, ``end_session`` last (the writer reads its end the same way, ``velocity.engine.outcome_writer``). A date
    outside the exchange calendar raises a ``ValueError``."""
    days = [calendar.next_session(as_of)]
    while len(days) <= horizon:
        days.append(calendar.next_session(days[-1]))
    return days


def _record(proposal: Proposal, mode: str, horizon: int, days: list[dt.date], view: MarketView,
            measured_at: dt.datetime, supersedes: str | None, **rest: Any) -> dict[str, Any]:
    """The fields a measured and a censored outcome share, and ``rest``, its status's own."""
    return {
        "schema": SCHEMA, "decision_id": proposal.decision_id, "security_id": proposal.security_id,
        "action": proposal.action.value, "as_of": proposal.session, "mode": mode, "horizon": horizon,
        "entry_session": days[0], "end_session": days[-1], "basis": HELD_BASIS if proposal.action in HELD else BASIS,
        "vintage": None if view.vintage is None else as_utc(view.vintage, "vintage"),
        "measured_at": measured_at, "known_at": measured_at, "supersedes": supersedes, **rest,
    }


def _whole(sid: str, sessions: list[dt.date], found: Mapping[dt.date, Bar], calendar: MarketCalendar,
           what: str) -> None:
    """Refuse, with the reason a censoring names, ``what`` (the window, and a held decision's mark) when a session
    of ``sessions`` has no bar, or one that is not usable (``usable_bar``: the flag and the clock, R3-2)."""
    problems = []
    missing = [d.isoformat() for d in sessions if d not in found]
    if missing:
        problems.append(f"no bar on {', '.join(missing)}")
    suspect = [f"{d.isoformat()} ({_unusable(found[d], calendar)})" for d in sessions
               if d in found and not usable_bar(found[d], calendar)]
    if suspect:
        problems.append(f"bars not OK on {', '.join(suspect)}")
    if problems:
        raise OutcomeRefused(f"{sid}: {what} has {'; '.join(problems)}: measured again once repaired, never filled in",
                             "MISSING_BAR" if missing else "BAR_NOT_OK")


def _measure_held(proposal: Proposal, terms: _Terms, bars: list[Bar], days: list[dt.date],
                  calendar: MarketCalendar, schedule: Schedule) -> dict[str, Any]:
    """The fields of a measured HOLD, TRIM or EXIT (design §§2-3): on ``terms``' shares, from the mark (``as_of``'s
    close, whose bar must be usable); ``sell_next_open`` sold at ``entry_session``'s open, ``hold_to_horizon`` at
    ``end_session``'s; an EXIT's or TRIM's own path is its market-on-open leg, the next-open sale, and a HOLD's is
    held under its resting stop and its plan's time limit (``_hold``). The mark bar's ``known_at`` joins
    ``bars_known_at`` (P3-2)."""
    found = {b.session: b for b in bars}
    _whole(proposal.security_id, [proposal.session, *days], found, calendar,
           f"the mark {proposal.session.isoformat()} and the window {days[0].isoformat()} to {days[-1].isoformat()}")
    mark, ordered = found[proposal.session], [found[d] for d in days]
    first, end = ordered[0], ordered[-1]
    next_open = _sale("NEXT_OPEN", first, first.open, "open", terms.quantity, mark, schedule)
    held = _sale("HORIZON", end, end.open, "open", terms.quantity, mark, schedule)
    own = _known(_hold(ordered, mark, terms, schedule)) if proposal.action is Action.HOLD else next_open
    return dict(status="MEASURED", censored=None, quantity=terms.quantity, quantity_basis=terms.basis, notional=None,
                mark={"session": mark.session, "price": mark.close}, position=terms.position,
                returns={"decision": own.net, "sell_next_open": next_open.net, "hold_to_horizon": held.net},
                paths={"decision": own.record(), "sell_next_open": next_open.record(),
                       "hold_to_horizon": held.record()},
                costs=asdict(schedule), bars_known_at=as_utc(max(b.known_at for b in [mark, *ordered]),
                                                             "a bar's known_at"))


def _kept_held(proposal: Proposal, terms: _Terms, bars: list[Bar], days: list[dt.date], schedule: Schedule,
               calendar: MarketCalendar) -> tuple[_Path, Bar] | None:
    """A held decision's own path and its mark bar when the bars before the window's first session without a usable
    bar already fix it (design §4b rule 10): an EXIT's or TRIM's sale at ``entry_session``'s open, or a HOLD's stop or
    time limit before that session. None when the mark's bar is not usable (no return can be priced), or a HOLD is
    held through the gap."""
    usable = {b.session: b for b in bars if usable_bar(b, calendar)}
    mark, walk = usable.get(proposal.session), [usable.get(d) for d in days]
    if mark is None or (proposal.action is not Action.HOLD and walk[0] is None):
        return None
    if proposal.action is not Action.HOLD:
        path: _Path | None = _sale("NEXT_OPEN", walk[0], walk[0].open, "open", terms.quantity, mark, schedule)
    else:
        path = _hold(walk, mark, terms, schedule)
    return None if path is None else (path, mark)


def measure(decision: Mapping[str, Any], view: MarketView, calendar: MarketCalendar, horizon: int,
            schedule: Schedule = Schedule(), *, notional: Decimal = NOTIONAL,
            supersedes: str | None = None) -> dict[str, Any]:
    """The ``MEASURED`` ``velocity.outcome.v1`` record of ``decision`` at ``horizon`` sessions, measured at ``view``'s
    now (module docstring). Raises ``OutcomeNotYet`` before the horizon's end session has closed, and
    ``OutcomeRefused`` for a decision not measured here or bars that are missing or not usable (``usable_bar``; with
    the ``reason`` a censoring would name). The record is ready for ``AppendLog.append("outcome", record)`` after its
    decision (DATA_CONTRACTS §3). ``supersedes`` is the ledger ``hash`` of the outcome it replaces at this horizon,
    and None for the first."""
    proposal, mode, position = _read(decision)
    if type(horizon) is not int or not 1 <= horizon <= MAX_HOLD_SESSIONS:
        raise OutcomeRefused(f"a horizon is a whole number of sessions from 1 to {MAX_HOLD_SESSIONS}")
    if type(schedule) is not Schedule:
        raise OutcomeRefused("costs come from a velocity.engine.costs.Schedule (the executor's)")
    if type(notional) is not Decimal or not notional.is_finite() or notional <= 0:
        raise OutcomeRefused("the notional is a finite Decimal above zero")
    terms = _terms(proposal, position) if proposal.action in HELD else None  # its limits, before any bar (DE3-2 (b))
    if view.vintage is not None and mode not in SIM_MODES:
        raise OutcomeRefused(f"a {mode} decision is never measured with a vintage: only DEV and BACKTEST read with one "
                             "(Juno's S11-P09 review, J1)")
    measured_at = as_utc(view.now(), "the view's now")
    try:
        days = window(calendar, proposal.session, horizon)
    except ValueError as exc:  # a date outside the exchange calendar (exchange_calendars' errors are ValueErrors)
        raise OutcomeRefused(f"{proposal.decision_id}: the window is not on the XNYS calendar: {exc}") from None
    closed = view.last_closed_session()
    if closed is None or closed < days[-1]:
        raise OutcomeNotYet(f"{proposal.decision_id}: the {horizon}-session horizon ends at the open of "
                            f"{days[-1].isoformat()}, which has not closed at {measured_at.isoformat()}")
    sid = proposal.security_id
    # one read: the window, and the month before it, where a trailing stop finds its first close (a held decision's
    # mark is the decision session's close, in it too)
    bars = view.bars_between(sid, proposal.session - TRAIL_LOOKBACK, days[-1])
    if terms is not None:
        return _record(proposal, mode, horizon, days, view, measured_at, supersedes,
                       **_measure_held(proposal, terms, bars, days, calendar, schedule))
    found = {b.session: b for b in bars}
    _whole(sid, days, found, calendar, f"the window {days[0].isoformat()} to {days[-1].isoformat()}")
    ordered = [found[d] for d in days]
    used = [b.known_at for b in ordered]  # every bar the paths read, for bars_known_at
    opening = ordered[0].open
    entries = [g for g in proposal.legs if g.leg == "entry"]
    if entries:
        quantity, quantity_basis = entries[0].quantity, "DECISION"
    else:
        if opening <= 0:
            raise OutcomeRefused(f"{sid}: an open of {opening} on {days[0].isoformat()} buys no shares")
        quantity = notional_shares(notional, opening)
        quantity_basis = "NOTIONAL"
    next_open = SimOrder("buy_next_open", sid, Side.BUY, Kind.MARKET_ON_OPEN, quantity, tif=TimeInForce.DAY)
    control = _known(_trade(ordered, next_open, schedule))
    if not entries:  # a NO TRADE or WATCH: no order, flat; its own entry is the next open's
        own, hold_control = _Path("NO_ORDER", FLAT), control
    else:
        buy, stop, hold, started = _orders(proposal, entries[0], bars, calendar)
        used += started
        own = _known(_trade(ordered, buy, schedule, stop=stop, hold=hold))
        hold_control = _known(_trade(ordered, buy, schedule))
    return _record(
        proposal, mode, horizon, days, view, measured_at, supersedes, status="MEASURED", censored=None,
        quantity=quantity, quantity_basis=quantity_basis,
        notional=notional if quantity_basis == "NOTIONAL" else None, mark=None, position=None,
        returns={"decision": own.net, "buy_next_open": control.net, "hold_to_horizon": hold_control.net},
        paths={"decision": own.record(), "buy_next_open": control.record(), "hold_to_horizon": hold_control.record()},
        costs=asdict(schedule), bars_known_at=as_utc(max(used), "a bar's known_at"))


def censor(decision: Mapping[str, Any], view: MarketView, calendar: MarketCalendar, horizon: int,
           schedule: Schedule, *, supersedes: str | None = None) -> dict[str, Any]:
    """The ``CENSORED`` ``velocity.outcome.v1`` record of ``decision`` at ``horizon``: it can never be measured (Juno's
    S11-P07 outcomes review, DE3-1). The writer appends it once it gives up on a refusal (when is its policy, not this
    function's). It measures first, at ``view``'s now: a horizon not yet closed raises ``OutcomeNotYet``, a decision
    ``measure`` can measure is never censored, and a refusal with no ``reason`` (a defect, or a decision not measured
    here) is raised again (``OutcomeRefused``). The record names the reason, the refusal's words and
    ``last_bar_session``, the newest session with a bar known at or after its close, from a month before the decision to
    ``end_session`` (where a delisted stock's data stops; None for none), with ``bars_known_at`` the newest of their
    ``known_at``.

    It keeps the decision's own path when the bars before the first missing or not-OK session already fix it (round
    2, R2-1; ``_kept``): ``censored.decision`` holds its fills and its return, priced with ``schedule``, which has no
    default: the executor's, ``Schedule.from_settings`` of the decision's run. ``quantity``, ``quantity_basis`` and
    ``costs`` come with it. The controls are never kept: ``returns``, ``paths`` and ``notional`` are null. Otherwise
    ``censored.decision`` and those fields are null too.

    Only a settled bar (``settled_bar``: on a session, known at or after its close) counts for ``last_bar_session``
    and ``bars_known_at``, whatever its flag (round 3, R3-1): a bar stored before its own session closed (a pull before
    the close, flagged LOOK_AHEAD or not) does not (round 2, R2-2; round 3, R3-2), since the ledger holds a censoring's
    ``bars_known_at`` at or after that session's close, so a censoring can always be built, even when no pull after the
    close ever comes (a stock delisted at that close); nor does a bar dated on a day that is not a session (R3-2). When
    to give up waiting for that pull is the writer's retry policy (``velocity.engine.outcome_writer``)."""
    try:
        measure(decision, view, calendar, horizon, schedule, supersedes=supersedes)
    except OutcomeRefused as exc:
        if exc.reason is None:
            raise
        refused = exc
    else:
        raise OutcomeRefused(f"{decision.get('decision_id')} is measurable at {horizon} sessions: its outcome is "
                             "measured, never censored")
    proposal, mode, position = _read(decision)  # measure read all three, and the window, without a refusal
    days = window(calendar, proposal.session, horizon)
    bars = view.bars_between(proposal.security_id, proposal.session - TRAIL_LOOKBACK, days[-1])
    settled = [b for b in bars if settled_bar(b, calendar)]  # on a session, not pulled before its close (R2-2, R3-2)
    newest = max(settled, key=lambda b: b.session, default=None)
    mark: dict[str, Any] | None = None
    if proposal.action in HELD:  # every held censoring keeps its position (rule 11), and its mark with a kept path
        terms = _terms(proposal, position)
        found = _kept_held(proposal, terms, bars, days, schedule, calendar)
        kept, held = (None if found is None else found[0]), terms.position
        quantity, basis = (None, None) if found is None else (terms.quantity, terms.basis)
        if found is not None:
            mark = {"session": found[1].session, "price": found[1].close}
    else:
        kept, held = _kept(proposal, bars, days, schedule, calendar), None
        quantity = next(g.quantity for g in proposal.legs if g.leg == "entry") if kept is not None else None
        basis = None if kept is None else "DECISION"
    return _record(
        proposal, mode, horizon, days, view, as_utc(view.now(), "the view's now"), supersedes, status="CENSORED",
        censored={"reason": refused.reason, "detail": str(refused),
                  "last_bar_session": None if newest is None else newest.session,
                  "decision": None if kept is None else {**kept.record(), "return": kept.net}},
        quantity=quantity, quantity_basis=basis, notional=None, mark=mark, position=held, returns=None,
        paths=None, costs=None if kept is None else asdict(schedule),
        bars_known_at=None if newest is None else as_utc(max(b.known_at for b in settled), "a bar's known_at"))
