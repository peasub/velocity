"""S11-P04: the exit plan (protective trailing stop, time limit, sale before an earnings release) and the backtest
executor's cancel, modify and OCA semantics (OR-1, OR-3, ADR-018, ADR-019; Juno's S11-P10 review round 2, N2; Juno's
S11-P03 review, P2-3a to P2-3c).

Every case builds its own bars and drives ``SimExecutor`` or ``run()`` session by session, so each rule of
``velocity/engine/fills.py`` it relies on is visible: market-on-open fills at the open, a stop gapped through fills at
the open, a trailing stop's level moves only with closes and applies from the next session. Nothing connects to
anything.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
from decimal import Decimal as D
from pathlib import Path
from typing import Any

import pytest

from velocity.data import earnings as er
from velocity.data.bars import make_bar
from velocity.data.calendar import MarketCalendar
from velocity.data.store import BarStore
from velocity.engine.clock import Event, Phase, SimClock, timeline
from velocity.engine.costs import Schedule
from velocity.engine.fills import Kind, Side, TimeInForce
from velocity.engine.portfolio import Portfolio
from velocity.engine.runner import SeamError, SimExecutor, SimExposure, run
from velocity.engine.view import EventsView, MarketView, NoEarnings, ResearchView
from velocity.orchestrator import exits
from velocity.orchestrator.entry import EntryRules
from velocity.orchestrator.exits import (EARNINGS_AHEAD, EARNINGS_DATE_UNKNOWN_HELD, EARNINGS_NO_DATA_HELD, EVIDENCE,
                                         EXIT_PLAN, EXIT_WORKING, HOLD_SESSIONS, NO_EXIT_PLAN, NO_PROTECTIVE_STOP, PLAN,
                                         PLAN_HOLD, TIME_LIMIT, ExitRules, TradePlan)
from velocity.orchestrator.types import (Action, DecisionContext, ExitPlan, Held, Leg, Proposal, Reason,
                                         WorkingOrder)
from velocity.risk.approval import Approval, issue
from velocity.risk.stub import ApproveAllRisk
from velocity.studies import vh06

UTC = dt.timezone.utc
CAL = MarketCalendar("XNYS")
LOADED = dt.datetime(2026, 12, 1, tzinfo=UTC)  # the bars' pull: after every session used here
SID = "NYSE:LHX"
WHY = (Reason("TEST", "test"),)
FREE = Schedule(slippage_bps=D("0"))
DAYS = CAL.sessions(dt.date(2026, 9, 1), dt.date(2026, 11, 30))
RISK = ApproveAllRisk("BACKTEST")
FLAT = ("100", "101", "99", "100")
_n = iter(range(10**6))


def bars(rows: list[Any]) -> BarStore:
    """One (open, high, low, close[, volume]) per session from DAYS[0]; None leaves that session without a bar."""
    store = BarStore()
    store.add(make_bar(SID, "LHX", d, row[0], row[1], row[2], row[3], row[4] if len(row) > 4 else 10**6, "test",
                       LOADED) for d, row in zip(DAYS, rows) if row is not None)
    return store


def drifting(n: int) -> list[tuple[str, str, str, str]]:
    """``n`` sessions whose opens all differ (100.00, 100.01, ...), so a fill's price names its session."""
    return [(str(D(100) + D(i) / 100), str(D(101) + D(i) / 100), str(D(99) + D(i) / 100), str(D(100) + D(i) / 100))
            for i in range(n)]


def sim(store: BarStore, cash: str = "100000") -> SimExecutor:
    return SimExecutor(Portfolio(cash=D(cash)), FREE, store=store, mode="BACKTEST")


def buy(day: dt.date, *legs: Leg, plan: ExitPlan | None = None) -> Proposal:
    return Proposal(f"b{next(_n)}", day, SID, Action.BUY, WHY, legs=legs, plan=plan)


def sell(day: dt.date, action: Action, leg: Leg) -> Proposal:
    return Proposal(f"s{next(_n)}", day, SID, action, WHY, legs=(leg,))


def moo(quantity: int) -> Leg:
    return Leg("exit", Side.SELL, Kind.MARKET_ON_OPEN, quantity, tif=TimeInForce.DAY)


ENTRY = Leg("entry", Side.BUY, Kind.MARKET_ON_OPEN, 10)
STOP95 = Leg("protective", Side.SELL, Kind.STOP, 10, stop=D("95"))
FAR_TRAIL = Leg("protective", Side.SELL, Kind.TRAILING_STOP, 10, trail=D("50"))


def protective(ex: SimExecutor) -> list[WorkingOrder]:
    return [o for o in ex.working_orders().get(SID, ()) if o.leg == "protective"]


def sells(ex: SimExecutor) -> list[tuple[int, D]]:
    return [(f.quantity, f.price) for f in ex.fills if f.side is Side.SELL]


CALENDAR = "symbol,name,reportDate,fiscalDateEnding,estimate,currency,timeOfTheDay\n"


def events(clock: SimClock, release: dt.date | None, when: str = "pre-market", fetched: dt.date = DAYS[0]) -> EventsView:
    """LHX's next release on ``release`` (``when``: pre-market reacts that session, post-market the next), from a
    calendar fetched at noon UTC on ``fetched``; no SEC release. None: no date known at all."""
    text = CALENDAR + (f"LHX,LHX INC,{release.isoformat()},,,USD,{when}\n" if release is not None else "")
    return EventsView(clock, CAL, er.parse_calendar(text, dt.datetime.combine(fetched, dt.time(12), UTC)),
                      lambda sid, at: [])


def clock_at(day: dt.date) -> SimClock:
    clock = SimClock(CAL)
    clock.advance(Event(CAL.close_utc(day), Phase.CLOSE, day))
    return clock


class Boom:
    """A view the exit rules must never read: any attribute raises (PRODUCT §6: no new opinion mid-trade)."""

    def __getattr__(self, name: str) -> Any:
        raise AssertionError(f"the exit rules read {name}: an exit follows the plan, not the market or research")


STOP_WORKING = WorkingOrder("S000002", "d-buy", SID, "protective", Side.SELL, Kind.TRAILING_STOP, 10, None, None,
                            D("5"), TimeInForce.GTC)


def held_ctx(day: dt.date, sessions: int, *, plan: ExitPlan | None = PLAN, ev: Any = "far", quantity: int = 10,
             working: tuple[WorkingOrder, ...] = (STOP_WORKING,), position: bool = True) -> DecisionContext:
    clock = clock_at(day)
    view = events(clock, day + dt.timedelta(days=120)) if ev == "far" else ev(clock) if callable(ev) else ev
    opened = CAL.sessions(day - dt.timedelta(days=60), day)[-sessions]
    positions = {SID: Held(SID, quantity, "d-buy", opened, sessions, plan)} if position else {}
    return DecisionContext(day, clock.now(), Boom(), Boom(), {SID: quantity}, D("0"),  # type: ignore[arg-type]
                           {SID: working} if working else {}, view, positions=positions)


def one(ctx: DecisionContext) -> Proposal:
    out = ExitRules().decide(ctx)
    assert len(out) == 1
    return out[0]


def codes(p: Proposal) -> set[str]:
    return {r.code for r in p.reasons}


# --------------------------------------------------------------------------- the trail ratchets on closes only


def test_the_trail_ratchets_on_closes_only_and_a_bar_never_moves_its_own_stop() -> None:
    """A 5-point trail from the 100 decision close. An intraday high of 120 does not move it; a 110 close raises it to
    105 from the next session only (that bar dips to 99 and does not fill); the next bar's low reaches 105: sold at 105,
    the stop's level, not at the 120 high minus 5."""
    rows = [FLAT, ("100", "120", "99", "100"), ("100", "111", "99", "110"), ("108", "109", "104", "106")]
    ex = sim(bars(rows))
    ex.submit([RISK.review(buy(DAYS[0], ENTRY, Leg("protective", Side.SELL, Kind.TRAILING_STOP, 10, trail=D("5"))))],
              DAYS[0])
    ex.on_open(DAYS[1])
    ex.on_close(DAYS[1])
    stop = next(o for o in ex.working if o.kind is Kind.TRAILING_STOP)
    assert stop.high_water == D("100") and stop.stop_level == D("95")  # the 120 high is not a close
    ex.on_open(DAYS[2])
    assert sells(ex) == []  # the low of 99 is above 95; the 110 close is not known yet
    ex.on_close(DAYS[2])
    assert next(o for o in ex.working if o.kind is Kind.TRAILING_STOP).stop_level == D("105")
    ex.on_open(DAYS[3])
    assert sells(ex) == [(10, D("105"))]


def test_the_trail_never_falls_and_a_gap_through_it_fills_at_the_open() -> None:
    rows = [FLAT, ("100", "101", "99", "110"), ("110", "111", "106", "107"), ("100", "101", "98", "99")]
    ex = sim(bars(rows))
    ex.submit([RISK.review(buy(DAYS[0], ENTRY, Leg("protective", Side.SELL, Kind.TRAILING_STOP, 10, trail=D("5"))))],
              DAYS[0])
    for day in DAYS[1:3]:
        ex.on_open(day)
        ex.on_close(day)
    stop = next(o for o in ex.working if o.kind is Kind.TRAILING_STOP)
    assert stop.high_water == D("110") and stop.stop_level == D("105")  # the 107 close did not lower it
    ex.on_open(DAYS[3])
    assert sells(ex) == [(10, D("100"))]  # opened at 100, below 105: the gap fills at the real open


# --------------------------------------------------------------------------- the time limit exits at the open


class BuyOnce:
    """An entry rule set for the trade plan: buy 10 at the next open with a trailing stop on ``day``'s close."""

    name = "buy-once"
    fees = None  # no cost schedule, named for run()'s fee check (R3-4)

    def __init__(self, day: dt.date, protective: Leg = FAR_TRAIL) -> None:
        self.day, self.protective = day, protective

    def decide(self, ctx: DecisionContext) -> list[Proposal]:
        if ctx.session != self.day:
            return []
        return [Proposal(f"{ctx.session}/{SID}/buy-once", ctx.session, SID, Action.BUY, WHY,
                         legs=(ENTRY, self.protective))]


def run_plan(rows: list[Any], last: int, release: dt.date | None, *, rules: Any = None,
             when: str = "pre-market") -> tuple[SimExecutor, list[dict[str, object]]]:
    store = bars(rows)
    clock = SimClock(CAL)
    ex = sim(store)
    journal = run(timeline(CAL, DAYS[0], DAYS[last]), clock, MarketView(store, clock, vintage=LOADED),
                  rules or TradePlan(BuyOnce(DAYS[0])), ex, RISK, earnings=events(clock, release, when))
    return ex, journal


def test_the_time_limit_sells_at_the_open_after_20_sessions_held() -> None:
    """Bought at the open of DAYS[1] (session 1 of the hold), the 20th session's close decides EXIT, and the position is
    sold at the next open, DAYS[21]: the control's "buy at the next open, sell 20 sessions later"."""
    rows = drifting(24)
    ex, journal = run_plan(rows, 23, DAYS[0] + dt.timedelta(days=120))
    assert [(f.side, f.session, f.price) for f in ex.fills] == [
        (Side.BUY, DAYS[1], D(rows[1][0])), (Side.SELL, DAYS[21], D(rows[21][0]))]
    assert ex.holdings().get(SID, 0) == 0 and ex.working == []  # the stop went with the position (OCA, FLAT)
    mine = {j["as_of"]: j for j in journal if j["kind"] == "decision" and j["security_id"] == SID
            and str(j["decision_id"]).endswith(exits.VERSION)}
    assert mine[DAYS[20].isoformat()]["action"] == "EXIT"
    assert [r["code"] for r in mine[DAYS[20].isoformat()]["reasons"]] == [TIME_LIMIT]  # type: ignore[index]
    assert {mine[d.isoformat()]["action"] for d in DAYS[1:20]} == {"HOLD"}
    assert DAYS[21].isoformat() not in mine  # flat after the open: nothing left to decide


def test_a_time_limit_exit_on_a_session_without_a_bar_sells_at_the_next_open() -> None:
    """The market-on-open EXIT ends unfilled on a session with no bar (a halt, missing data); the next close decides
    EXIT again and the position is sold at the next open that trades. The stop kept protecting meanwhile."""
    rows: list[Any] = drifting(24)
    rows[21] = None
    ex, journal = run_plan(rows, 23, DAYS[0] + dt.timedelta(days=120))
    assert [(f.side, f.session) for f in ex.fills] == [(Side.BUY, DAYS[1]), (Side.SELL, DAYS[22])]
    assert ex.fills[-1].price == D(rows[22][0])
    exits_decided = [j["as_of"] for j in journal if j["kind"] == "decision" and j["action"] == "EXIT"]
    assert exits_decided == [DAYS[20].isoformat(), DAYS[21].isoformat()]


def test_the_trade_plan_puts_exits_first_and_forwards_the_entry_rules_fees() -> None:
    from test_entry_s11_p03 import context, run_of
    ctx = dataclasses.replace(context(run_of(), run_of("NASDAQ:AAA")), holdings={SID: 10},
                              positions={SID: Held(SID, 10, "d-buy", DAYS[0], 20, PLAN)})
    out = TradePlan(EntryRules()).decide(ctx)
    assert [(p.security_id, p.action) for p in out] == [(SID, Action.EXIT), ("NASDAQ:AAA", Action.BUY)]
    fees = Schedule(slippage_bps=D("25"))
    assert TradePlan(EntryRules(fees=fees)).fees == fees and TradePlan(BuyOnce(DAYS[0])).fees is None
    store = bars([FLAT] * 2)
    clock = SimClock(CAL)
    with pytest.raises(SeamError, match="simulator books"):  # run()'s R2-1 check still sees the rules' schedule
        run(timeline(CAL, DAYS[0], DAYS[1]), clock, MarketView(store, clock, vintage=LOADED),
            TradePlan(EntryRules(fees=fees)), sim(store), RISK)


@pytest.mark.parametrize(("sessions", "action"), [(1, Action.HOLD), (19, Action.HOLD), (20, Action.EXIT),
                                                  (31, Action.EXIT)])
def test_the_time_limit_counts_the_sessions_held(sessions: int, action: Action) -> None:
    p = one(held_ctx(DAYS[40], sessions))
    assert p.action is action
    if action is Action.EXIT:
        assert codes(p) == {TIME_LIMIT}
        assert p.legs == (Leg("exit", Side.SELL, Kind.MARKET_ON_OPEN, 10, tif=TimeInForce.DAY),)  # every share
    else:
        assert codes(p) == {PLAN_HOLD} and p.legs == ()


def test_the_plan_recorded_at_entry_is_followed_not_the_rules_default() -> None:
    """A plan of 5 sessions, recorded at its entry, sells after 5 although exit.v1's default is 20; a plan without
    the sale before a release holds through one."""
    assert one(held_ctx(DAYS[40], 5, plan=ExitPlan("exit.v0", 5, False))).action is Action.EXIT
    near = (lambda clock: events(clock, DAYS[41]))  # reacts at the next open
    assert one(held_ctx(DAYS[40], 3, plan=ExitPlan("exit.v0", 20, False), ev=near)).action is Action.HOLD
    assert one(held_ctx(DAYS[40], 3, ev=near)).action is Action.EXIT  # exit.v1's own plan sells before it


# --------------------------------------------------------------------------- the sale before an earnings release


@pytest.mark.parametrize(("release", "when", "action"), [
    (11, "pre-market", Action.EXIT),  # reacts at the next open: as early as can still be sold
    (12, "pre-market", Action.EXIT),  # reacts two sessions on: sold at the open before it (VH-06's arm C)
    (11, "post-market", Action.EXIT),  # after the close of the next session, so it reacts two sessions on
    (13, "pre-market", Action.HOLD),  # three sessions on: tomorrow's close decides
    (12, "post-market", Action.HOLD),
])
def test_a_held_name_is_sold_at_the_open_before_the_expected_reaction(release: int, when: str, action: Action) -> None:
    ctx = held_ctx(DAYS[10], 3, ev=lambda clock: events(clock, DAYS[release], when, fetched=DAYS[10]))
    p = one(ctx)
    assert p.action is action
    assert (EARNINGS_AHEAD in codes(p)) is (action is Action.EXIT)


def test_an_overdue_release_sells_at_the_next_open() -> None:
    """The calendar's date passed with no release: it may come at any open (ADR-019's OVERDUE), so it is sold."""
    p = one(held_ctx(DAYS[10], 8, ev=lambda clock: events(clock, DAYS[8], fetched=DAYS[5])))
    assert p.action is Action.EXIT and codes(p) == {EARNINGS_AHEAD} and "overdue" in p.reasons[0].text


def test_an_unknown_date_or_unreadable_earnings_data_holds_and_says_so() -> None:
    """VH-06's arm C held stocks with no known date to the horizon; data that cannot be read is no reason to sell.
    The time limit still applies."""
    unknown = one(held_ctx(DAYS[10], 3, ev=lambda clock: events(clock, None)))
    assert unknown.action is Action.HOLD and codes(unknown) == {PLAN_HOLD, EARNINGS_DATE_UNKNOWN_HELD}
    no_data = one(held_ctx(DAYS[10], 3, ev=NoEarnings()))
    assert no_data.action is Action.HOLD and codes(no_data) == {PLAN_HOLD, EARNINGS_NO_DATA_HELD}
    late = one(held_ctx(DAYS[30], 20, ev=NoEarnings()))
    assert late.action is Action.EXIT and codes(late) == {TIME_LIMIT, EARNINGS_NO_DATA_HELD}


def test_the_exit_before_a_release_runs_in_the_loop_at_the_open_before_the_reaction() -> None:
    """Bought at DAYS[1]; the release reacts at DAYS[8]: the DAYS[6] close decides EXIT and the position is sold at
    the open of DAYS[7], the last open before the reaction."""
    rows = drifting(10)
    ex, journal = run_plan(rows, 9, DAYS[8])
    assert [(f.side, f.session, f.price) for f in ex.fills] == [
        (Side.BUY, DAYS[1], D(rows[1][0])), (Side.SELL, DAYS[7], D(rows[7][0]))]
    exit_line = next(j for j in journal if j["kind"] == "decision" and j["action"] == "EXIT")
    assert exit_line["as_of"] == DAYS[6].isoformat()
    assert [r["code"] for r in exit_line["reasons"]] == [EARNINGS_AHEAD]  # type: ignore[union-attr]


class BrokenEvents:
    """An earnings view with a defect (``TypeError``) or one that cannot read (``ValueError``)."""

    def __init__(self, error: Exception) -> None:
        self.error = error

    def reacts_within(self, security_id: str, sessions: int) -> Any:
        raise self.error


def test_only_unreadable_earnings_data_is_held_and_a_defect_stops_the_run() -> None:
    """Juno's S11-P04 review, P2-3: LookupError and ValueError are "cannot read" (held, said so); a TypeError is a bug
    and must not become a silent hold."""
    for error in (LookupError("unmapped"), ValueError("not a US listing")):
        p = one(held_ctx(DAYS[10], 3, ev=BrokenEvents(error)))
        assert p.action is Action.HOLD and EARNINGS_NO_DATA_HELD in codes(p)
    with pytest.raises(TypeError):
        one(held_ctx(DAYS[10], 3, ev=BrokenEvents(TypeError("a bug"))))


def test_reacts_within_counts_like_the_blackout_and_validates_its_window() -> None:
    clock = clock_at(DAYS[10])
    view = events(clock, DAYS[12], fetched=DAYS[10])
    assert view.reacts_within(SID, 2).state == "BLOCKED" and view.reacts_within(SID, 1).state == "CLEAR"
    assert view.reacts_within(SID, 2).release == view.next_release(SID)
    with pytest.raises(ValueError):
        view.reacts_within(SID, -1)
    with pytest.raises(LookupError):
        NoEarnings().reacts_within(SID, 2)
    assert events(clock, None).reacts_within(SID, 2).state == "UNKNOWN"

    class BeforeAnyClose:
        def now(self) -> dt.datetime:
            return dt.datetime.combine(DAYS[10], dt.time(13), UTC)

        def last_closed_session(self) -> None:
            return None

    with pytest.raises(LookupError):  # no closed session to count from: no reading, never a sale (P3-4)
        events(BeforeAnyClose(), DAYS[12], fetched=DAYS[9]).reacts_within(SID, 2)  # type: ignore[arg-type]


# --------------------------------------------------------------------------- P2-3c: the window and the hold


def test_the_blackout_window_is_the_longest_planned_hold_plus_one() -> None:
    """Juno's S11-P03 review, P2-3c: ADR-019's window is the longest planned hold + 1, the hold VH-06 priced."""
    assert er.EARNINGS_BLACKOUT_SESSIONS == PLAN.hold_sessions + 1 == vh06.WINDOW
    assert HOLD_SESSIONS == PLAN.hold_sessions == vh06.HOLD


def test_an_entry_clear_of_the_window_is_sold_before_the_release_reacts() -> None:
    """Decided at DAYS[0]: a reaction at DAYS[21] (the time limit's own sale open) is in the blackout, one at DAYS[22]
    is not; that position is sold at the open of DAYS[21], before the reaction. A window of 20 would have let the
    DAYS[21] reaction through, and the hold would have sold into it."""
    decided = DAYS[0]
    at = {n: er.NextRelease(DAYS[n], "SCHEDULED", DAYS[n]) for n in (21, 22)}
    assert er.blackout(at[21], decided, CAL).state == "BLOCKED"
    assert er.blackout(at[22], decided, CAL).state == "CLEAR"
    assert er.blackout(at[21], decided, CAL, er.EARNINGS_BLACKOUT_SESSIONS - 1).state == "CLEAR"
    rows = drifting(24)
    ex, _ = run_plan(rows, 23, DAYS[22])
    sold = [f for f in ex.fills if f.side is Side.SELL]
    assert [f.session for f in sold] == [DAYS[21]] and DAYS[21] < DAYS[22]


def test_entry_rules_alone_set_no_plan_and_the_trade_plan_sets_exit_v1() -> None:
    """P2-3c: entry.v1 alone holds through releases and says so; the trade plan carries exit.v1 on every BUY."""
    from test_entry_s11_p03 import context, run_of

    from velocity.orchestrator import entry
    alone = EntryRules().decide(context(run_of()))[0]
    assert alone.action is Action.BUY and alone.plan is None
    assert "holds through any earnings release" in " ".join((entry.__doc__ or "").split())
    planned = TradePlan(EntryRules()).decide(context(run_of()))[0]
    assert planned.action is Action.BUY and planned.plan == PLAN and EXIT_PLAN in codes(planned)
    assert planned.legs == alone.legs and planned.feature_versions["exit"] == exits.VERSION


# --------------------------------------------------------------------------- the plan, never a new opinion


def test_the_exit_rules_never_read_the_market_or_research() -> None:
    """Every case above ran on a context whose market and research raise when read (``Boom``); this one says it."""
    for sessions in (1, 20):
        ExitRules().decide(held_ctx(DAYS[40], sessions))  # Boom would raise


def test_a_held_name_keeps_its_plan_when_si2601_turns_against_it() -> None:
    """The trade plan drops the entry rules' decision on a held name: an AVOID verdict after entry changes nothing."""
    from test_entry_s11_p03 import DAY, context, run_of
    ctx = context(run_of(verdict="AVOID"), holdings={SID: 10})
    ctx = dataclasses.replace(ctx, positions={SID: Held(SID, 10, "d-buy", DAY, 3, PLAN)},
                              working={SID: (STOP_WORKING,)})
    out = TradePlan(EntryRules()).decide(ctx)
    assert [(p.security_id, p.action, codes(p)) for p in out] == [(SID, Action.HOLD, {PLAN_HOLD})]


def test_exit_v1_never_trims_and_explains_every_hold() -> None:
    cases = [held_ctx(DAYS[40], n, ev=ev) for n in (1, 5, 19, 20, 25)
             for ev in ("far", NoEarnings(), lambda clock: events(clock, DAYS[41]))]
    cases += [held_ctx(DAYS[40], 3, plan=None), held_ctx(DAYS[40], 3, position=False), held_ctx(DAYS[40], 3, working=()),
              held_ctx(DAYS[40], 30, working=(STOP_WORKING, dataclasses.replace(STOP_WORKING, order_id="S3", leg="exit",
                                                                                  kind=Kind.MARKET_ON_OPEN, trail=None)))]
    seen: set[str] = set()
    for ctx in cases:
        for p in ExitRules().decide(ctx):
            assert p.action in (Action.HOLD, Action.EXIT)
            seen |= codes(p)
    assert seen <= set(EVIDENCE) and {TIME_LIMIT, EARNINGS_AHEAD, PLAN_HOLD, EXIT_WORKING, NO_EXIT_PLAN,
                                      NO_PROTECTIVE_STOP, EARNINGS_NO_DATA_HELD} <= seen


def test_a_position_without_a_plan_is_held_and_flagged_never_sold() -> None:
    for ctx in (held_ctx(DAYS[40], 40, plan=None), held_ctx(DAYS[40], 40, position=False)):
        p = one(ctx)
        assert p.action is Action.HOLD and codes(p) == {NO_EXIT_PLAN}
    bare = one(held_ctx(DAYS[40], 3, working=()))
    assert codes(bare) == {PLAN_HOLD, NO_PROTECTIVE_STOP}


def test_an_exit_already_working_is_not_stacked() -> None:
    working = (STOP_WORKING, WorkingOrder("S3", "d-x", SID, "exit", Side.SELL, Kind.MARKET_ON_OPEN, 10, None, None, None,
                                          TimeInForce.DAY))
    p = one(held_ctx(DAYS[40], 30, working=working))
    assert p.action is Action.HOLD and codes(p) == {EXIT_WORKING}


def test_only_a_buy_carries_an_exit_plan_and_a_plan_is_well_formed() -> None:
    with pytest.raises(ValueError, match="only a BUY"):
        Proposal("x", DAYS[0], SID, Action.EXIT, WHY, legs=(moo(10),), plan=PLAN)
    with pytest.raises(ValueError, match="only a BUY"):
        buy(DAYS[0], ENTRY, plan={"hold_sessions": 20})  # type: ignore[arg-type]
    for bad in (dict(version="", hold_sessions=20, exit_before_release=True),
                dict(version="x", hold_sessions=0, exit_before_release=True),
                dict(version="x", hold_sessions=True, exit_before_release=True),
                dict(version="x", hold_sessions=20, exit_before_release=1)):
        with pytest.raises(ValueError):
            ExitPlan(**bad)  # type: ignore[arg-type]


# --------------------------------------------------------------------------- the engine records and hands back the plan


class Recorder:
    """Wraps rules and keeps every context's positions."""

    def __init__(self, inner: Any) -> None:
        self.inner, self.seen = inner, {}
        self.fees = inner.fees  # a wrapper forwards the inner rules' schedule (R3-4)

    def decide(self, ctx: DecisionContext) -> list[Proposal]:
        self.seen[ctx.session] = dict(ctx.positions)
        return self.inner.decide(ctx)


def test_the_engine_hands_back_each_position_with_its_age_and_the_plan_risk_approved() -> None:
    store = bars([FLAT] * 6)
    clock = SimClock(CAL)
    ex = sim(store)
    rules = Recorder(TradePlan(BuyOnce(DAYS[0])))
    journal = run(timeline(CAL, DAYS[0], DAYS[4]), clock, MarketView(store, clock, vintage=LOADED), rules, ex, RISK,
                  earnings=events(clock, DAYS[0] + dt.timedelta(days=120)))
    did = f"{DAYS[0]}/{SID}/buy-once"
    assert rules.seen[DAYS[0]] == {}
    assert rules.seen[DAYS[3]] == {SID: Held(SID, 10, did, DAYS[1], 3, PLAN)}
    assert ex.opened() == {SID: (did, DAYS[1])}
    buy_line = next(j for j in journal if j["kind"] == "decision" and j["action"] == "BUY")
    assert buy_line["plan"] == {"version": exits.VERSION, "hold_sessions": 20, "exit_before_release": True}
    assert all(j["plan"] is None for j in journal if j["kind"] == "decision" and j["action"] != "BUY")


def test_a_buy_without_a_plan_is_held_under_its_stop_and_flagged() -> None:
    class Bare:
        fees = None  # no cost schedule, named for run()'s fee check (R3-4)

        def decide(self, ctx: DecisionContext) -> list[Proposal]:
            out = ExitRules().decide(ctx)
            return out + BuyOnce(DAYS[0]).decide(ctx)  # a BUY with no plan

    rows = drifting(24)
    ex, journal = run_plan(rows, 23, DAYS[0] + dt.timedelta(days=120), rules=Bare())
    assert ex.holdings() == {SID: 10}  # never sold by a time limit it was not given
    holds = [j for j in journal if j["kind"] == "decision" and j["action"] == "HOLD"]
    assert holds and all([r["code"] for r in j["reasons"]] == [NO_EXIT_PLAN] for j in holds)  # type: ignore[union-attr]


# --------------------------------------------------------------------------- one seller: OCA, TRIM, cancel, modify


def bought(rows: list[Any], *legs: Leg, quantity: int = 10) -> SimExecutor:
    """An executor that bought ``quantity`` at the open of DAYS[1] with ``legs``' protective stop."""
    ex = sim(bars(rows))
    entry = Leg("entry", Side.BUY, Kind.MARKET_ON_OPEN, quantity)
    ex.submit([RISK.review(buy(DAYS[0], entry, *legs))], DAYS[0])
    ex.on_open(DAYS[1])
    assert ex.holdings() == {SID: quantity}
    return ex


def test_a_stop_and_a_full_exit_are_one_oca_group_so_only_one_sells() -> None:
    """A target (full EXIT, GTC LIMIT 105) and the stop (95) both reached on one bar, where volume lets the stop sell
    only 6: the stop fills first (the worse outcome), its fill cancels the target, and the stop's other 4 keep working.
    Before S11-P04 the target sold those 4 at 105 on the same bar: two sellers."""
    ex = bought([FLAT, FLAT, ("100", "106", "94", "100", 60)], STOP95)
    ex.submit([RISK.review(sell(DAYS[1], Action.EXIT, Leg("exit", Side.SELL, Kind.LIMIT, 10, limit=D("105"))))],
              DAYS[1])
    groups = {ex._group[o.order_id] for o in ex.working}
    assert groups == {f"{SID}#1"}  # stop and target in the position's one group
    ex.on_open(DAYS[2])
    assert sells(ex) == [(6, D("95"))]
    assert [(o.leg, o.quantity) for o in ex.working_orders()[SID]] == [("protective", 4)]


def test_an_exit_filled_in_part_cancels_the_stop_and_the_stop_is_re_placed_for_the_rest() -> None:
    """A market-on-open EXIT of 10 that the volume lets sell only 6: its fill cancels the stop (OCA), and the stop is
    re-placed at once for the 4 still held, at the same level and in the same group (ARCHITECTURE §5.2)."""
    ex = bought([FLAT, FLAT, ("100", "101", "99", "100", 60)], STOP95)
    first = protective(ex)[0].order_id
    ex.submit([RISK.review(sell(DAYS[1], Action.EXIT, moo(10)))], DAYS[1])
    ex.on_open(DAYS[2])
    assert sells(ex) == [(6, D("100"))]
    again = protective(ex)
    assert [(o.quantity, o.stop) for o in again] == [(4, D("95"))] and again[0].order_id != first
    assert ex._group[again[0].order_id] == f"{SID}#1"
    ex2 = bought([FLAT, FLAT, ("100", "101", "94", "96", 60)], STOP95)  # the bar then falls through the stop
    ex2.submit([RISK.review(sell(DAYS[1], Action.EXIT, moo(10)))], DAYS[1])
    ex2.on_open(DAYS[2])
    assert sells(ex2) == [(6, D("100")), (4, D("95"))] and ex2.holdings().get(SID, 0) == 0 and ex2.working == []


def test_a_full_exit_cancels_the_working_entry_so_the_exit_leaves_the_position_flat() -> None:
    """A GTC entry of 10 that fills 6 a session: an EXIT of the 6 held cancels the rest of the entry (Juno's S11-P10
    review, R9: before S11-P04 the entry bought 4 more after the exit and reopened the position)."""
    gtc = Leg("entry", Side.BUY, Kind.LIMIT, 10, limit=D("100"), tif=TimeInForce.GTC)
    ex = sim(bars([FLAT, ("100", "101", "99", "100", 60), ("100", "101", "99", "100", 60), FLAT]))
    ex.submit([RISK.review(buy(DAYS[0], gtc, STOP95))], DAYS[0])
    ex.on_open(DAYS[1])
    assert ex.holdings() == {SID: 6}
    ex.submit([RISK.review(sell(DAYS[1], Action.EXIT, moo(6)))], DAYS[1])
    assert {o.leg for o in ex.working_orders()[SID]} == {"protective", "exit"}  # the entry is gone at once
    ex.on_open(DAYS[2])
    ex.on_open(DAYS[3])
    assert ex.holdings().get(SID, 0) == 0 and ex.working == [] and ex.opened() == {}


def test_an_entry_and_a_full_exit_at_one_close_are_refused() -> None:
    ex = bought([FLAT] * 3, STOP95)
    with pytest.raises(SeamError, match="an entry and a full exit"):
        ex.submit([RISK.review(sell(DAYS[1], Action.EXIT, moo(10))), RISK.review(buy(DAYS[1], ENTRY))], DAYS[1])
    assert ex._consumed and len(ex.working) == 1  # nothing of the refused batch was recorded


def test_an_entry_beside_a_working_full_exit_is_refused() -> None:
    """Juno's S11-P04 review, P3-3: a later BUY beside a GTC full exit would leave that exit in the OCA group while no
    longer selling the whole position."""
    ex = bought([FLAT] * 4, STOP95)
    ex.submit([RISK.review(sell(DAYS[1], Action.EXIT, Leg("exit", Side.SELL, Kind.LIMIT, 10, limit=D("150"))))],
              DAYS[1])
    ex.on_open(DAYS[2])
    with pytest.raises(SeamError, match="working full exit"):
        ex.submit([RISK.review(buy(DAYS[2], Leg("entry", Side.BUY, Kind.MARKET_ON_OPEN, 5)))], DAYS[2])
    assert sorted(o.leg for o in ex.working_orders()[SID]) == ["exit", "protective"]


def test_a_trim_amends_the_stop_down_by_its_size_and_back_after_the_auction() -> None:
    """ADR-018 rule 3 (Juno's S11-P10 review round 2, N2): with 30 held and a stop of 30, a TRIM of 10 makes the stop
    20 before the open, so stop and TRIM never exceed the shares held; after the auction the stop is the shares held."""
    stop30 = Leg("protective", Side.SELL, Kind.STOP, 30, stop=D("95"))
    ex = bought([FLAT] * 3, stop30, quantity=30)
    ex.submit([RISK.review(sell(DAYS[1], Action.TRIM, moo(10)))], DAYS[1])
    book = {o.leg: o.quantity for o in ex.working_orders()[SID]}
    assert book == {"protective": 20, "exit": 10}
    ex.on_open(DAYS[2])
    assert sells(ex) == [(10, D("100"))]
    assert ex.holdings() == {SID: 20} and [o.quantity for o in protective(ex)] == [20]


def test_a_trim_that_does_not_fill_gives_the_stop_back_its_shares() -> None:
    stop30 = Leg("protective", Side.SELL, Kind.STOP, 30, stop=D("95"))
    ex = bought([FLAT, FLAT, None, FLAT], stop30, quantity=30)  # no bar on DAYS[2]: the MOO TRIM ends unfilled
    ex.submit([RISK.review(sell(DAYS[1], Action.TRIM, moo(10)))], DAYS[1])
    ex.on_open(DAYS[2])
    assert sells(ex) == [] and [o.quantity for o in protective(ex)] == [30]


def test_a_trim_that_is_not_market_on_open_is_refused() -> None:
    """Until the amend is modelled for longer orders, a TRIM is market-on-open only (ADR-018 rule 3): in the proposal,
    and in the executor for an exit of part of the position (it sees approvals, not actions)."""
    with pytest.raises(ValueError, match="market-on-open"):
        sell(DAYS[1], Action.TRIM, Leg("exit", Side.SELL, Kind.LIMIT, 10, limit=D("120")))
    ex = bought([FLAT] * 3, Leg("protective", Side.SELL, Kind.STOP, 30, stop=D("95")), quantity=30)
    part = RISK.review(sell(DAYS[1], Action.EXIT, Leg("exit", Side.SELL, Kind.LIMIT, 10, limit=D("120"))))
    with pytest.raises(SeamError, match="TRIM"):
        ex.submit([part], DAYS[1])
    assert [o.quantity for o in protective(ex)] == [30]


class BlindMooTrim:
    """A TRIM of 10 re-proposed at every close while shares are held (the round-2 probe, market-on-open)."""

    fees = None  # no cost schedule, named for run()'s fee check (R3-4)

    def decide(self, ctx: DecisionContext) -> list[Proposal]:
        if ctx.session == DAYS[0]:
            return [Proposal(f"{ctx.session}:buy", ctx.session, SID, Action.BUY, WHY,
                             legs=(Leg("entry", Side.BUY, Kind.MARKET_ON_OPEN, 30),
                                   Leg("protective", Side.SELL, Kind.STOP, 30, stop=D("50"))))]
        if ctx.holdings.get(SID):
            return [Proposal(f"{ctx.session}:trim", ctx.session, SID, Action.TRIM, WHY, legs=(moo(10),))]
        return []


def test_blind_market_on_open_trims_sell_one_trim_a_session_and_the_stop_follows() -> None:
    store = bars([FLAT] * 6)
    clock = SimClock(CAL)
    ex = sim(store)
    after: list[tuple[int, list[int]]] = []
    original = ex.on_open

    def watched(session: dt.date) -> list[Any]:
        out = original(session)
        after.append((ex.holdings().get(SID, 0), [o.quantity for o in protective(ex)]))
        return out

    ex.on_open = watched  # type: ignore[method-assign]
    run(timeline(CAL, DAYS[0], DAYS[5]), clock, MarketView(store, clock, vintage=LOADED), BlindMooTrim(), ex, RISK)
    assert sells(ex) == [(10, D("100"))] * 3
    assert after[:5] == [(0, []), (30, [30]), (20, [20]), (10, [10]), (0, [])]  # DAYS[0]'s open came before the BUY


def test_modify_amends_a_stop_in_place_only_up_and_only_to_invariant_s() -> None:
    """Juno's S11-P04 review, P1-1: with 10 held the stop's size is exactly 10. A smaller stop (4) or none (0) would
    leave shares unprotected, as a cancel would (ADR-018 rule 4), so both are refused; so is a larger one."""
    ex = bought([FLAT] * 3, STOP95)
    stop_id = protective(ex)[0].order_id
    ex.modify(stop_id, stop=D("96"))
    assert [(o.order_id, o.stop) for o in protective(ex)] == [(stop_id, D("96"))]  # the same order
    ex.modify(stop_id, stop=D("96"))  # the same level is accepted and changes nothing (J03)
    assert [(o.order_id, o.stop, o.quantity) for o in protective(ex)] == [(stop_id, D("96"), 10)]
    with pytest.raises(SeamError, match="WOULD_LOOSEN"):
        ex.modify(stop_id, stop=D("95.5"))
    for wrong in (11, 4, 0):
        with pytest.raises(SeamError, match="Invariant S"):
            ex.modify(stop_id, quantity=wrong)
    assert [o.quantity for o in protective(ex)] == [10]
    ex.modify(stop_id, quantity=10)
    ex.submit([RISK.review(sell(DAYS[1], Action.EXIT, Leg("exit", Side.SELL, Kind.LIMIT, 10, limit=D("150"))))],
              DAYS[1])  # a full exit: its size is the shares held, whatever the stop's
    with pytest.raises(SeamError, match="not a protective stop"):
        ex.modify(next(o.order_id for o in ex.working_orders()[SID] if o.leg == "exit"), quantity=5)
    with pytest.raises(SeamError, match="no working order"):
        ex.modify("S999999", quantity=1)
    assert [o.quantity for o in protective(ex)] == [10]


def test_while_a_trim_works_the_stop_is_exactly_the_shares_held_less_the_trim() -> None:
    """J02, J08: 30 held, a TRIM of 10 working: the stop may be 20 and nothing else."""
    ex = bought([FLAT] * 3, Leg("protective", Side.SELL, Kind.STOP, 30, stop=D("95")), quantity=30)
    ex.submit([RISK.review(sell(DAYS[1], Action.TRIM, moo(10)))], DAYS[1])
    stop_id = protective(ex)[0].order_id
    for wrong in (21, 30, 19, 0):
        with pytest.raises(SeamError, match="Invariant S"):
            ex.modify(stop_id, quantity=wrong)
    ex.modify(stop_id, quantity=20)
    assert [o.quantity for o in protective(ex)] == [20]


def test_a_trim_cancelled_before_the_open_gives_the_stop_back_at_once() -> None:
    """P1-1 (b): the stop was amended down for the TRIM; when the TRIM leaves the book early, the book shows the stop
    for every share held again at once, not only after the next open."""
    ex = bought([FLAT] * 3, Leg("protective", Side.SELL, Kind.STOP, 30, stop=D("95")), quantity=30)
    ex.submit([RISK.review(sell(DAYS[1], Action.TRIM, moo(10)))], DAYS[1])
    trim_id = next(o.order_id for o in ex.working_orders()[SID] if o.leg == "exit")
    assert [o.quantity for o in protective(ex)] == [20]
    assert ex.cancel(trim_id) is True
    assert [(o.leg, o.quantity) for o in ex.working_orders()[SID]] == [("protective", 30)] and ex._trimmed == {}
    ex.on_open(DAYS[2])
    assert sells(ex) == [] and [o.quantity for o in protective(ex)] == [30]


def test_a_stop_cancelled_by_a_later_partial_exit_fill_is_re_placed_and_works_from_the_next_session() -> None:
    """J01 (Juno's probe p3): a GTC LIMIT full exit sells 6 at 105 after the auction; its fill cancels the stop, which
    is re-placed for the 4 left at 95 in the same group, beside the exit's other 4. The next session the stop fills,
    and its fill cancels the rest of the exit: one seller throughout."""
    ex = bought([FLAT, FLAT, ("100", "106", "96", "100", 60), ("96", "97", "94", "95")], STOP95)
    first = protective(ex)[0].order_id
    ex.submit([RISK.review(sell(DAYS[1], Action.EXIT, Leg("exit", Side.SELL, Kind.LIMIT, 10, limit=D("105"))))],
              DAYS[1])
    ex.on_open(DAYS[2])
    assert sells(ex) == [(6, D("105"))]
    book = ex.working_orders()[SID]
    assert sorted((o.leg, o.quantity) for o in book) == [("exit", 4), ("protective", 4)]
    again = protective(ex)[0]
    assert again.order_id != first and again.stop == D("95") and ex._group[again.order_id] == f"{SID}#1"
    assert {ex._group[o.order_id] for o in book} == {f"{SID}#1"}
    ex.on_open(DAYS[3])
    assert sells(ex) == [(6, D("105")), (4, D("95"))] and ex.holdings().get(SID, 0) == 0 and ex.working == []


def test_modify_raises_a_trailing_stops_level_by_its_high_water_mark() -> None:
    ex = bought([FLAT] * 3, Leg("protective", Side.SELL, Kind.TRAILING_STOP, 10, trail=D("5")))
    stop = next(o for o in ex.working if o.kind is Kind.TRAILING_STOP)
    ex.modify(stop.order_id, stop=D("97"))
    raised = next(o for o in ex.working if o.kind is Kind.TRAILING_STOP)
    assert raised.stop_level == D("97") and raised.high_water == D("102")
    with pytest.raises(SeamError, match="WOULD_LOOSEN"):
        ex.modify(stop.order_id, stop=D("96"))


def test_cancel_takes_entries_and_exits_out_but_never_a_stop_while_shares_are_held() -> None:
    ex = bought([FLAT] * 3, STOP95)
    stop_id = protective(ex)[0].order_id
    with pytest.raises(SeamError, match="never cancelled"):
        ex.cancel(stop_id)
    ex.submit([RISK.review(sell(DAYS[1], Action.EXIT, Leg("exit", Side.SELL, Kind.LIMIT, 10, limit=D("150"))))],
              DAYS[1])
    exit_id = next(o.order_id for o in ex.working_orders()[SID] if o.leg == "exit")
    assert ex.cancel(exit_id) is True and ex.cancel(exit_id) is False
    assert [o.leg for o in ex.working_orders()[SID]] == ["protective"] and exit_id not in ex._group
    pending = sim(bars([FLAT] * 3))
    stop85 = Leg("protective", Side.SELL, Kind.STOP, 10, stop=D("85"))
    pending.submit([RISK.review(buy(DAYS[0], Leg("entry", Side.BUY, Kind.LIMIT, 10, limit=D("90")), stop85))], DAYS[0])
    entry_id = pending.working[0].order_id
    assert pending.cancel(entry_id) is True and pending.working == [] and pending._children == {}


def test_each_position_has_its_own_group_and_its_opening_decision() -> None:
    """A stop-out and a new BUY: the second position gets group #2 and its own opening decision and session."""
    ex = sim(bars([FLAT, FLAT, ("94", "95", "90", "92"), FLAT, FLAT]))
    first = buy(DAYS[0], ENTRY, STOP95)
    ex.submit([RISK.review(first)], DAYS[0])
    ex.on_open(DAYS[1])
    assert ex.opened() == {SID: (first.decision_id, DAYS[1])} and ex._group[protective(ex)[0].order_id] == f"{SID}#1"
    ex.on_open(DAYS[2])  # gapped through the stop: sold at the 94 open
    assert sells(ex) == [(10, D("94"))] and ex.opened() == {}
    second = buy(DAYS[2], ENTRY, STOP95)
    ex.submit([RISK.review(second)], DAYS[2])
    ex.on_open(DAYS[3])
    assert ex.opened() == {SID: (second.decision_id, DAYS[3])} and ex._group[protective(ex)[0].order_id] == f"{SID}#2"


# --------------------------------------------------------------------------- entry.v1 + exit.v1 through the real risk engine


def test_the_trade_plan_runs_through_the_real_risk_engine_and_sells_at_the_time_limit(tmp_path: Path) -> None:
    """entry.v1's BUY (with exit.v1's plan) and the time-limit EXIT both go through ``velocity.risk.engine.Risk`` on
    the simulator's own exposure: bought at the next open, held 20 sessions, sold at the open after."""
    from test_entry_s11_p03 import DAY, LOADED as ENTRY_LOADED, Runs, events as entry_events, risk_engine, run_of, store

    from velocity.research.botdata import stale_after

    class FreshRuns(Runs):
        """As the real provider: a run past ``research_stale_days`` (14) is no longer listed."""

        def candidates(self, as_of: dt.datetime) -> list[Any]:
            return [c for c in super().candidates(as_of) if as_of <= stale_after(c.generated_at)]

    market = store({SID: ("100", 10**6)}, end=dt.date(2026, 10, 30))
    clock = SimClock(CAL)
    days = CAL.sessions(DAY, dt.date(2026, 10, 30))
    ex = SimExecutor(Portfolio(cash=D("100000")), store=market, mode="BACKTEST")
    research = ResearchView(FreshRuns(run_of()), clock)
    risk = risk_engine(tmp_path, clock, research, market, exposure=SimExposure(ex, clock))
    journal = run(timeline(CAL, days[0], days[23]), clock, MarketView(market, clock, vintage=ENTRY_LOADED),
                  TradePlan(EntryRules()), ex, risk, research=research, earnings=entry_events(clock))
    trades = [(f.side, f.session) for f in ex.fills]
    assert trades == [(Side.BUY, days[1]), (Side.SELL, days[21])]  # the run went stale meanwhile: no second BUY
    exit_line = next(j for j in journal if j["kind"] == "decision" and j["action"] == "EXIT")
    assert exit_line["as_of"] == days[20].isoformat()
    review = next(j for j in journal if j["kind"] == "risk_review" and j["decision_id"] == exit_line["decision_id"])
    assert review["verdict"] == "APPROVED"
    assert next(j for j in journal if j["kind"] == "decision" and j["action"] == "BUY")["plan"]["hold_sessions"] == 20  # type: ignore[index]


def test_every_exit_reason_cites_its_evidence() -> None:
    assert set(EVIDENCE) == {TIME_LIMIT, EARNINGS_AHEAD, PLAN_HOLD, EXIT_WORKING, NO_EXIT_PLAN, NO_PROTECTIVE_STOP,
                             EARNINGS_DATE_UNKNOWN_HELD, EARNINGS_NO_DATA_HELD, EXIT_PLAN}
    assert all(text.strip() for text in EVIDENCE.values())


def test_an_approval_is_still_used_once_with_the_new_book() -> None:
    """The cancel and OCA bookkeeping does not reopen the one-use rule (Juno's S11-P01 review, F2)."""
    ex = bought([FLAT] * 3, STOP95)
    approval: Approval = RISK.review(sell(DAYS[1], Action.EXIT, moo(10)))  # type: ignore[assignment]
    ex.submit([approval], DAYS[1])
    with pytest.raises(SeamError, match="already used"):
        ex.submit([approval], DAYS[1])
    lone = issue(approval_id=f"LONE-{next(_n)}", decision_id="d-lone", security_id=SID, legs=(moo(10),),
                 verdict="APPROVED", mode="BACKTEST", reasons=WHY, risk_hash="h", valid_for_session=DAYS[1])
    with pytest.raises(SeamError, match="working exit"):
        ex.submit([lone], DAYS[1])
