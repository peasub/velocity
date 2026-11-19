"""S11-P10: the simulator's order handling after Juno's S11-P01 round 2 (N1-N3, the F5 and F7 remainders).

Each test drives ``SimExecutor`` directly on hand-made bars, so the session-by-session behaviour is explicit.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal as D

import pytest

from velocity.data.bars import make_bar
from velocity.data.calendar import MarketCalendar
from velocity.data.store import BarStore
from velocity.engine.clock import SimClock, timeline
from velocity.engine.costs import Schedule
from velocity.engine.fills import Kind, Side, TimeInForce
from velocity.engine.portfolio import Portfolio
from velocity.engine.runner import SeamError, SimExecutor, run
from velocity.engine.view import MarketView
from velocity.orchestrator import Action, DecisionContext, Leg, Proposal, Reason
from velocity.risk.stub import ApproveAllRisk

UTC = dt.timezone.utc
CAL = MarketCalendar("XNYS")
LOADED = dt.datetime(2026, 10, 12, tzinfo=UTC)
SID = "NYSE:LHX"
WHY = (Reason("TEST", "test"),)
FREE = Schedule(slippage_bps=D("0"))
DAYS = CAL.sessions(dt.date(2026, 9, 1), dt.date(2026, 9, 30))[:8]


def bars(rows: list[tuple[str, str, str, str] | None], volume: int = 10**6) -> BarStore:
    """One (open, high, low, close) per session; None leaves that session without a bar."""
    store = BarStore()
    store.add(make_bar(SID, "LHX", d, o, h, lo, c, volume, "test", LOADED)
              for d, row in zip(DAYS, rows) if row is not None for o, h, lo, c in [row])
    return store


def sim(store: BarStore, cash: str = "100000") -> SimExecutor:
    return SimExecutor(Portfolio(cash=D(cash)), FREE, store=store, mode="BACKTEST")


RISK = ApproveAllRisk("BACKTEST")
_n = iter(range(10**6))


def buy(day: dt.date, *legs: Leg) -> Proposal:
    return Proposal(f"b{next(_n)}", day, SID, Action.BUY, WHY, legs=legs)


def sell(day: dt.date, action: Action, leg: Leg) -> Proposal:
    return Proposal(f"s{next(_n)}", day, SID, action, WHY, legs=(leg,))


ENTRY = Leg("entry", Side.BUY, Kind.MARKET_ON_OPEN, 10)
STOP95 = Leg("protective", Side.SELL, Kind.STOP, 10, stop=D("95"))
FLAT_BAR = ("100", "101", "99", "100")


# --------------------------------------------------------------------------- N1: brackets


def test_an_unfilled_entry_takes_its_stop_with_it() -> None:
    ex = sim(bars([FLAT_BAR, FLAT_BAR, FLAT_BAR, ("84", "84", "80", "80")]))
    limit = Leg("entry", Side.BUY, Kind.LIMIT, 10, limit=D("90"))  # DAY by default: never reached
    stop85 = Leg("protective", Side.SELL, Kind.STOP, 10, stop=D("85"))
    ex.submit([RISK.review(buy(DAYS[0], limit, stop85))], DAYS[0])
    assert ex.working_orders()[SID][0].leg == "entry"  # the stop waits for its entry, it is not working
    ex.on_open(DAYS[1])
    assert ex.working == [] and ex.working_orders() == {} and ex.fills == []
    ex.submit([RISK.review(buy(DAYS[1], ENTRY))], DAYS[1])  # a later position without a stop of its own
    ex.on_open(DAYS[2])
    ex.on_open(DAYS[3])
    assert ex.holdings() == {SID: 10}  # the old, orphaned stop never sold it


def test_a_filled_entry_starts_its_stop_on_the_same_bar() -> None:
    ex = sim(bars([FLAT_BAR, ("100", "100", "94", "96")]))
    ex.submit([RISK.review(buy(DAYS[0], ENTRY, STOP95))], DAYS[0])
    fills = ex.on_open(DAYS[1])
    assert [(f.side, f.quantity, f.price) for f in fills] == [(Side.BUY, 10, D("100")), (Side.SELL, 10, D("95"))]
    assert ex.holdings().get(SID, 0) == 0 and ex.working == []


def test_a_partial_fill_gets_a_stop_for_the_shares_filled_and_it_grows() -> None:
    ex = sim(bars([FLAT_BAR] * 4, volume=60))  # 10% of 60 = 6 shares a session
    gtc = Leg("entry", Side.BUY, Kind.LIMIT, 10, limit=D("100"), tif=TimeInForce.GTC)
    ex.submit([RISK.review(buy(DAYS[0], gtc, STOP95))], DAYS[0])
    ex.on_open(DAYS[1])
    stop = [o for o in ex.working if o.kind is Kind.STOP]
    assert ex.holdings() == {SID: 6} and [o.quantity for o in stop] == [6]
    ex.on_open(DAYS[2])
    stop = [o for o in ex.working if o.kind is Kind.STOP]
    assert ex.holdings() == {SID: 10} and [o.quantity for o in stop] == [10]


def test_one_protective_stop_per_position_and_never_larger_than_the_entry() -> None:
    with pytest.raises(ValueError, match="at most one protective"):
        buy(DAYS[0], ENTRY, STOP95, Leg("protective", Side.SELL, Kind.STOP, 10, stop=D("90")))
    for qty in (11, 4):  # exactly the entry's quantity (S11-P10 review, R2)
        with pytest.raises(ValueError, match="exactly the entry"):
            buy(DAYS[0], ENTRY, Leg("protective", Side.SELL, Kind.STOP, qty, stop=D("95")))
    ex = sim(bars([FLAT_BAR] * 3))
    ex.submit([RISK.review(buy(DAYS[0], ENTRY, STOP95))], DAYS[0])
    ex.on_open(DAYS[1])
    with pytest.raises(SeamError, match="one per position"):
        ex.submit([RISK.review(buy(DAYS[1], ENTRY, STOP95))], DAYS[1])


# --------------------------------------------------------------------------- F5 remainder: sells never stack


def test_a_second_working_exit_is_refused_and_an_exit_cannot_sell_more_than_held() -> None:
    ex = sim(bars([FLAT_BAR] * 4))
    ex.submit([RISK.review(buy(DAYS[0], Leg("entry", Side.BUY, Kind.MARKET_ON_OPEN, 30)))], DAYS[0])
    ex.on_open(DAYS[1])
    # S11-P04: a TRIM is market-on-open only (ADR-018 rule 3), so the working exit here is a full EXIT at a limit
    target = Leg("exit", Side.SELL, Kind.LIMIT, 30, limit=D("120"))  # GTC by default, far above the market
    ex.submit([RISK.review(sell(DAYS[1], Action.EXIT, target))], DAYS[1])
    with pytest.raises(SeamError, match="working exit"):
        ex.submit([RISK.review(sell(DAYS[2], Action.EXIT, target))], DAYS[2])
    with pytest.raises(SeamError, match="more than the"):
        sim(bars([FLAT_BAR])).submit(
            [RISK.review(sell(DAYS[0], Action.EXIT, Leg("exit", Side.SELL, Kind.MARKET_ON_OPEN, 5)))], DAYS[0])


class BlindTrim:
    """Juno's round-2 probe: a sale re-proposed at every close, never looking at what is working. It was a LIMIT TRIM
    of 10; since S11-P04 a TRIM is market-on-open only (ADR-018 rule 3), so the working sale is a full EXIT at a limit
    (a blind market-on-open TRIM is in test_exit_plan_s11_p04.py)."""

    fees = None  # no cost schedule, named for run()'s fee check (R3-4)

    def decide(self, ctx: DecisionContext) -> list[Proposal]:
        if not ctx.holdings.get(SID):
            return [Proposal(f"{ctx.session}:buy", ctx.session, SID, Action.BUY, WHY,
                             legs=(Leg("entry", Side.BUY, Kind.MARKET_ON_OPEN, 30),))]
        return [Proposal(f"{ctx.session}:trim", ctx.session, SID, Action.EXIT, WHY,
                         legs=(Leg("exit", Side.SELL, Kind.LIMIT, 30, limit=D("150")),))]


def test_blindly_re_proposed_trims_never_sell_more_than_one_trim() -> None:
    rows = [FLAT_BAR, FLAT_BAR, FLAT_BAR, FLAT_BAR, ("150", "160", "149", "155"), FLAT_BAR]
    store = bars(rows)
    clock = SimClock(CAL)
    view = MarketView(store, clock, vintage=LOADED)
    ex = sim(store)
    with pytest.raises(SeamError, match="working exit"):  # the second TRIM is refused: the run stops (fail closed)
        run(timeline(CAL, DAYS[0], DAYS[5]), clock, view, BlindTrim(), ex, RISK)
    assert ex.holdings() == {SID: 30}  # nothing was sold twice; was "all 30 sold" before the fix


# --------------------------------------------------------------------------- one seller: stop first, FLAT cancels


def test_a_stop_and_an_exit_on_one_bar_never_oversell() -> None:
    ex = sim(bars([FLAT_BAR, FLAT_BAR, ("90", "91", "85", "88")]))
    ex.submit([RISK.review(buy(DAYS[0], ENTRY, STOP95))], DAYS[0])
    ex.on_open(DAYS[1])
    ex.submit([RISK.review(sell(DAYS[1], Action.EXIT, Leg("exit", Side.SELL, Kind.MARKET_ON_OPEN, 10)))], DAYS[1])
    fills = ex.on_open(DAYS[2])  # the decided exit trades first, in the opening auction (R4); the stop has no shares left
    assert [(f.quantity, f.price) for f in fills if f.side is Side.SELL] == [(10, D("90"))]
    assert ex.holdings().get(SID, 0) == 0 and ex.working == []


def test_at_flat_every_leftover_sell_is_cancelled() -> None:
    ex = sim(bars([FLAT_BAR] * 4))
    ex.submit([RISK.review(buy(DAYS[0], ENTRY, STOP95))], DAYS[0])
    ex.on_open(DAYS[1])
    ex.submit([RISK.review(sell(DAYS[1], Action.EXIT, Leg("exit", Side.SELL, Kind.MARKET_ON_OPEN, 10)))], DAYS[1])
    ex.on_open(DAYS[2])
    assert ex.holdings().get(SID, 0) == 0 and ex.working == []  # the stop went with the position


# --------------------------------------------------------------------------- N2, N3, F7


def test_a_day_order_ends_with_its_session_even_without_a_bar() -> None:
    ex = sim(bars([FLAT_BAR, None, ("95", "96", "80", "85")]))
    ex.submit([RISK.review(buy(DAYS[0], Leg("entry", Side.BUY, Kind.LIMIT, 10, limit=D("90"))))], DAYS[0])
    ex.on_open(DAYS[1])  # no bar for the stock that session: the DAY order still ends
    ex.on_open(DAYS[2])
    assert ex.working == [] and ex.fills == []  # never filled a session late


def test_a_refused_batch_records_nothing_and_can_be_retried() -> None:
    ex = sim(bars([None, FLAT_BAR]))  # no close at or before the decision session for the trailing stop's start
    trail = Leg("protective", Side.SELL, Kind.TRAILING_STOP, 10, trail=D("5"))
    approvals = [RISK.review(buy(DAYS[0], ENTRY)), RISK.review(buy(DAYS[0], ENTRY, trail))]
    with pytest.raises(SeamError):
        ex.submit(approvals, DAYS[0])  # second approval: an entry while another is planned, refused before recording
    assert ex.working == [] and ex._consumed == set()
    with pytest.raises(SeamError, match="trailing stop needs"):
        ex.submit([approvals[1]], DAYS[0])
    assert ex.working == [] and ex._consumed == set()
    ex.submit([approvals[0]], DAYS[0])
    assert len(ex.working) == 1


def test_a_trailing_stop_starts_from_the_decision_close_in_the_simulators_own_data() -> None:
    ex = sim(bars([FLAT_BAR, ("100", "103", "99", "102"), ("102", "102", "101", "101")]))
    trail = Leg("protective", Side.SELL, Kind.TRAILING_STOP, 10, trail=D("5"))
    ex.submit([RISK.review(buy(DAYS[0], ENTRY, trail))], DAYS[0])
    ex.on_open(DAYS[1])
    stop = next(o for o in ex.working if o.kind is Kind.TRAILING_STOP)
    assert stop.high_water == D("100") and stop.stop_level == D("95")  # the 2026-09-01 close, not a future one


class ViewExecutor(SimExecutor):
    """An executor that reads through a view (as SimExecutor once did): run() checks its clock too."""


def test_run_refuses_an_executor_view_on_another_clock() -> None:
    store = bars([FLAT_BAR] * 3)
    clock = SimClock(CAL)
    ex = ViewExecutor(Portfolio(cash=D("100000")), FREE, store=store, mode="BACKTEST")
    ex.view = MarketView(store, SimClock(CAL), vintage=LOADED)  # type: ignore[attr-defined]
    with pytest.raises(SeamError, match="own clock"):
        run(timeline(CAL, DAYS[0], DAYS[2]), clock, MarketView(store, clock, vintage=LOADED), BlindTrim(), ex, RISK)


def test_the_vintage_is_read_only() -> None:
    view = MarketView(bars([FLAT_BAR]), SimClock(CAL), vintage=LOADED)
    with pytest.raises(AttributeError):
        view.vintage = None  # type: ignore[misc]


# --------------------------------------------------------------------------- S11-P10 review (Juno), R1-R8


class StopOutAndReenter:
    """Juno's round-2 probe C: buy with a stop when flat and nothing works; get stopped out; buy again."""

    fees = None  # no cost schedule, named for run()'s fee check (R3-4)

    def decide(self, ctx: DecisionContext) -> list[Proposal]:
        if ctx.holdings.get(SID) or ctx.working.get(SID):
            return [Proposal(f"{ctx.session}:hold", ctx.session, SID, Action.HOLD, WHY)]
        return [Proposal(f"{ctx.session}:buy", ctx.session, SID, Action.BUY, WHY,
                         legs=(ENTRY, Leg("protective", Side.SELL, Kind.STOP, 10, stop=D("95"))))]


def test_a_stock_can_be_bought_with_a_stop_again_after_a_stop_out() -> None:
    """R1: the first bracket's bookkeeping used to block every later bracket on the stock, and the run aborted."""
    rows = [FLAT_BAR, FLAT_BAR, ("94", "95", "90", "92"), ("92", "93", "91", "92"), FLAT_BAR, FLAT_BAR]
    store = bars(rows)
    clock = SimClock(CAL)
    ex = sim(store)
    run(timeline(CAL, DAYS[0], DAYS[5]), clock, MarketView(store, clock, vintage=LOADED), StopOutAndReenter(), ex, RISK)
    buys = [f for f in ex.fills if f.side is Side.BUY]
    stopped = [f for f in ex.fills if f.side is Side.SELL]
    assert len(buys) >= 2 and len(stopped) >= 1  # stopped out, then bought again with a new stop
    assert set(ex._children) <= {o.order_id for o in ex.working}  # only entries still in the book keep stop state


class ShrinkBoth:
    name, mode = "ShrinkBoth", "BACKTEST"  # risk reviews in the run's mode (S11-P09 review, J3)
    fees = None  # plans no costs (run() asks every risk engine; Juno's S12-P03 review, P2-1)
    halts = None  # keeps no halt book (a test double): run() drives no kill switch for it (S12-P05)

    @staticmethod
    def bound_to(clock: object) -> bool:  # reads no view (run() asks every risk engine; S12-P02 review S1)
        return True

    def __init__(self, to: int, stop_only: bool = False) -> None:
        self.to, self.stop_only = to, stop_only

    def review(self, proposal: Proposal):  # type: ignore[no-untyped-def]
        from dataclasses import replace as rep
        from velocity.risk.approval import issue
        legs = tuple(rep(g, quantity=self.to) if (g.leg == "protective" or not self.stop_only) else g
                     for g in proposal.legs)
        return issue(approval_id=f"SB-{next(_n)}", decision_id=proposal.decision_id, security_id=proposal.security_id,
                     legs=legs, verdict="SHRUNK", mode="BACKTEST", reasons=WHY, risk_hash="h",
                     valid_for_session=proposal.session)


def test_the_stop_sells_what_risk_approved() -> None:
    """R2: a stop shrunk by risk sold the whole fill. Now a shrunk stop must shrink with its entry, and it sells that."""
    class Once:
        fees = None  # no cost schedule, named for run()'s fee check (R3-4)

        def decide(self, ctx: DecisionContext) -> list[Proposal]:
            if ctx.session != DAYS[0]:
                return []
            return [Proposal("b", ctx.session, SID, Action.BUY, WHY,
                             legs=(ENTRY, Leg("protective", Side.SELL, Kind.STOP, 10, stop=D("95"))))]

    rows = [FLAT_BAR, FLAT_BAR, ("90", "91", "85", "88")]
    for risk, expect in ((ShrinkBoth(4), 4), (ShrinkBoth(4, stop_only=True), None)):
        store = bars(rows)
        clock = SimClock(CAL)
        ex = sim(store)
        if expect is None:
            with pytest.raises(SeamError, match="covers exactly its entry"):
                run(timeline(CAL, DAYS[0], DAYS[2]), clock, MarketView(store, clock, vintage=LOADED), Once(), ex, risk)
        else:
            run(timeline(CAL, DAYS[0], DAYS[2]), clock, MarketView(store, clock, vintage=LOADED), Once(), ex, risk)
            assert [f.quantity for f in ex.fills if f.side is Side.SELL] == [expect]


@pytest.mark.parametrize("protective", [
    Leg("protective", Side.SELL, Kind.STOP, 10, stop=D("93.5")),
    Leg("protective", Side.SELL, Kind.TRAILING_STOP, 10, trail=D("7")),  # starts at 93 from the 100 close
])
def test_a_stop_started_inside_the_bar_never_sells_above_its_entry(protective: Leg) -> None:
    """R3: the next bar opens 97 and dips to 93; the limit entry buys at 94 inside the bar. Its stop starts then,
    so it can sell at most at 94 (a round trip at the entry), never at 95 or 97 (gains that could not happen)."""
    ex = sim(bars([FLAT_BAR, ("97", "98", "93", "96")]))
    entry = Leg("entry", Side.BUY, Kind.LIMIT, 10, limit=D("94"))
    ex.submit([RISK.review(buy(DAYS[0], entry, protective))], DAYS[0])
    ex.on_open(DAYS[1])
    sells = [f.price for f in ex.fills if f.side is Side.SELL]
    assert all(price <= D("94") for price in sells)
    assert ex.portfolio.cash <= D("100000")  # no phantom gain


def test_a_stop_at_or_above_a_limit_entry_is_refused() -> None:
    with pytest.raises(ValueError, match="at or above"):
        buy(DAYS[0], Leg("entry", Side.BUY, Kind.LIMIT, 10, limit=D("94")),
            Leg("protective", Side.SELL, Kind.STOP, 10, stop=D("95")))


def test_market_on_open_orders_trade_in_the_auction_before_any_stop() -> None:
    """R4: the open (99) is above the stop (95) and the low (93) below it: the decided exit sells at the open."""
    ex = sim(bars([FLAT_BAR, FLAT_BAR, ("99", "100", "93", "94")]))
    ex.submit([RISK.review(buy(DAYS[0], Leg("entry", Side.BUY, Kind.MARKET_ON_OPEN, 30),
                               Leg("protective", Side.SELL, Kind.STOP, 30, stop=D("95"))))], DAYS[0])
    ex.on_open(DAYS[1])
    ex.submit([RISK.review(sell(DAYS[1], Action.TRIM, Leg("exit", Side.SELL, Kind.MARKET_ON_OPEN, 10)))], DAYS[1])
    ex.on_open(DAYS[2])
    sells = sorted((f.quantity, f.price) for f in ex.fills if f.side is Side.SELL)
    assert sells == [(10, D("99")), (20, D("95"))]


def test_a_partly_filled_buy_stop_entry_has_one_stop() -> None:
    """R5: a BUY STOP entry worked before its own stop got a second copy of it."""
    ex = sim(bars([FLAT_BAR, ("100", "102", "99", "101"), ("101", "102", "100", "101"), ("90", "90", "88", "89")],
                  volume=60))
    entry = Leg("entry", Side.BUY, Kind.STOP, 10, stop=D("101"), tif=TimeInForce.GTC)
    ex.submit([RISK.review(buy(DAYS[0], entry, STOP95))], DAYS[0])
    ex.on_open(DAYS[1])
    ex.on_open(DAYS[2])
    stops = [o for o in ex.working if o.kind is Kind.STOP and o.side is Side.SELL]
    assert len(stops) == 1 and stops[0].quantity == ex.holdings()[SID]


def test_a_trailing_stop_starts_from_the_newest_close_when_the_decision_day_has_no_bar() -> None:
    """R6: a missing bar on the decision session no longer aborts the run."""
    ex = sim(bars([FLAT_BAR, None, FLAT_BAR]))
    trail = Leg("protective", Side.SELL, Kind.TRAILING_STOP, 10, trail=D("5"))
    ex.submit([RISK.review(buy(DAYS[1], ENTRY, trail))], DAYS[1])
    ex.on_open(DAYS[2])
    stop = next(o for o in ex.working if o.kind is Kind.TRAILING_STOP)
    assert stop.high_water == D("100")  # the 2026-09-01 close


def test_a_stop_is_never_larger_than_the_shares_held() -> None:
    """R7: after a TRIM the working stop showed 30 on 20 held."""
    ex = sim(bars([FLAT_BAR] * 3))
    ex.submit([RISK.review(buy(DAYS[0], Leg("entry", Side.BUY, Kind.MARKET_ON_OPEN, 30),
                               Leg("protective", Side.SELL, Kind.STOP, 30, stop=D("95"))))], DAYS[0])
    ex.on_open(DAYS[1])
    ex.submit([RISK.review(sell(DAYS[1], Action.TRIM, Leg("exit", Side.SELL, Kind.MARKET_ON_OPEN, 10)))], DAYS[1])
    ex.on_open(DAYS[2])
    stop = next(o for o in ex.working if o.kind is Kind.STOP)
    assert ex.holdings()[SID] == 20 and stop.quantity == 20


def test_a_protective_stop_is_gtc() -> None:
    """R8: a DAY stop vanished after one session and left the position unprotected."""
    with pytest.raises(ValueError, match="GTC"):
        Leg("protective", Side.SELL, Kind.STOP, 10, stop=D("95"), tif=TimeInForce.DAY)


def test_a_protective_leg_without_its_entry_is_refused_and_an_unfilled_bracket_frees_the_stock() -> None:
    """Review R10 (mutants M07 and M09)."""
    from velocity.risk.approval import issue
    ex = sim(bars([FLAT_BAR] * 3))
    lone = issue(approval_id=f"LONE-{next(_n)}", decision_id="d-lone", security_id=SID, legs=(STOP95,),
                 verdict="APPROVED", mode="BACKTEST", reasons=WHY, risk_hash="h", valid_for_session=DAYS[0])
    with pytest.raises(SeamError, match="needs its entry"):
        ex.submit([lone], DAYS[0])
    limit = Leg("entry", Side.BUY, Kind.LIMIT, 10, limit=D("90"))  # DAY, never reached
    stop85 = Leg("protective", Side.SELL, Kind.STOP, 10, stop=D("85"))
    ex.submit([RISK.review(buy(DAYS[0], limit, stop85))], DAYS[0])
    ex.on_open(DAYS[1])
    ex.submit([RISK.review(buy(DAYS[1], ENTRY, STOP95))], DAYS[1])  # accepted: the unfilled bracket left no stop
    assert [o.leg for o in ex.working_orders()[SID]] == ["entry"]


def test_an_exact_clone_in_one_batch_is_refused() -> None:
    """Review R9: the reuse check compares approval ids, not object identity."""
    import dataclasses
    ex = sim(bars([FLAT_BAR] * 2))
    a = RISK.review(buy(DAYS[0], ENTRY))
    clone = object.__new__(type(a))
    for f in dataclasses.fields(a):
        object.__setattr__(clone, f.name, getattr(a, f.name))
    with pytest.raises(SeamError, match="already used"):
        ex.submit([a, clone], DAYS[0])
    assert ex.working == []


# --------------------------------------------------------------------------- S11-P10 review round 2: N1 and N3


def test_a_re_armed_stop_keeps_its_role_and_still_blocks_a_second_bracket() -> None:
    """Round 2, N1: a GTC entry filling over two sessions, whose stop fired in between, re-armed the stop without its
    role; the book then showed leg "" and a second bracket on the stock was accepted."""
    ex = sim(bars([FLAT_BAR, ("100", "101", "94", "96"), FLAT_BAR, FLAT_BAR], volume=60))  # 6 shares a session
    gtc = Leg("entry", Side.BUY, Kind.LIMIT, 10, limit=D("100"), tif=TimeInForce.GTC)
    ex.submit([RISK.review(buy(DAYS[0], gtc, STOP95))], DAYS[0])
    ex.on_open(DAYS[1])  # buys 6 at the open; the stop sells them at 95 the same day
    assert ex.holdings().get(SID, 0) == 0
    ex.on_open(DAYS[2])  # buys the last 4: the stop is re-armed for them
    legs = {o.leg for o in ex.working_orders()[SID]}
    assert ex.holdings()[SID] == 4 and legs == {"protective"}
    with pytest.raises(SeamError, match="one per position"):
        ex.submit([RISK.review(buy(DAYS[2], ENTRY, STOP95))], DAYS[2])


def test_the_stop_is_cut_to_the_shares_held_at_the_end_of_the_open() -> None:
    """Round 2, N3 (R7's cap): an EXIT of 3 while the GTC entry still works, then 4 more filled: 7 held, stop 7."""
    ex = sim(bars([FLAT_BAR] * 4, volume=60))
    gtc = Leg("entry", Side.BUY, Kind.LIMIT, 10, limit=D("100"), tif=TimeInForce.GTC)
    ex.submit([RISK.review(buy(DAYS[0], gtc, STOP95))], DAYS[0])
    ex.on_open(DAYS[1])  # 6 bought, stop 6
    ex.submit([RISK.review(sell(DAYS[1], Action.EXIT, Leg("exit", Side.SELL, Kind.MARKET_ON_OPEN, 3)))], DAYS[1])
    ex.on_open(DAYS[2])  # the exit sells 3, the entry buys 4 more: 7 held
    stop = next(o for o in ex.working if o.kind is Kind.STOP)
    assert ex.holdings()[SID] == 7 and stop.quantity == 7


def test_shrinking_the_entry_but_not_its_stop_is_refused() -> None:
    """Round 2, N3 (round-2 probe G): an approval with the entry shrunk to 4 and the stop left at 10."""
    from velocity.risk.approval import issue

    class EntryOnly:
        name, mode = "EntryOnly", "BACKTEST"
        fees = None  # plans no costs (run() asks every risk engine; Juno's S12-P03 review, P2-1)
        halts = None  # keeps no halt book (a test double): run() drives no kill switch for it (S12-P05)

        @staticmethod
        def bound_to(clock: object) -> bool:  # reads no view
            return True

        def review(self, proposal: Proposal):  # type: ignore[no-untyped-def]
            from dataclasses import replace as rep
            legs = tuple(rep(g, quantity=4) if g.leg == "entry" else g for g in proposal.legs)
            return issue(approval_id=f"EO-{next(_n)}", decision_id=proposal.decision_id,
                         security_id=proposal.security_id, legs=legs, verdict="SHRUNK", mode="BACKTEST",
                         reasons=WHY, risk_hash="h", valid_for_session=proposal.session)

    class Once:
        fees = None  # no cost schedule, named for run()'s fee check (R3-4)

        def decide(self, ctx: DecisionContext) -> list[Proposal]:
            return [buy(ctx.session, ENTRY, STOP95)] if ctx.session == DAYS[0] else []

    store = bars([FLAT_BAR] * 2)
    clock = SimClock(CAL)
    with pytest.raises(SeamError, match="covers exactly its entry"):
        run(timeline(CAL, DAYS[0], DAYS[1]), clock, MarketView(store, clock, vintage=LOADED), Once(), sim(store),
            EntryOnly())



@pytest.mark.parametrize("trail", ["5", "2", "6"])
def test_a_trailing_stop_starting_above_its_limit_entry_is_refused(trail: str) -> None:
    """S11-P10 review round 2, N4: from a 100 close a trail of 5 or 2 starts at 95 or 98, above a limit entry at 94,
    and a trail of 6 starts exactly at it (S11-P11 review, J9); either would round-trip at the entry, as a plain STOP
    there would (refused in Proposal)."""
    ex = sim(bars([FLAT_BAR, ("97", "98", "93", "96")]))
    entry = Leg("entry", Side.BUY, Kind.LIMIT, 10, limit=D("94"))
    leg = Leg("protective", Side.SELL, Kind.TRAILING_STOP, 10, trail=D(trail))
    with pytest.raises(SeamError, match="would sell at once"):
        ex.submit([RISK.review(buy(DAYS[0], entry, leg))], DAYS[0])
    assert ex.working == []
