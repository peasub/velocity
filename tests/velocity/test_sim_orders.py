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
    ex = sim(bars([FLAT_BAR, FLAT_BAR, FLAT_BAR, ("94", "94", "80", "80")]))
    limit = Leg("entry", Side.BUY, Kind.LIMIT, 10, limit=D("90"))  # DAY by default: never reached
    ex.submit([RISK.review(buy(DAYS[0], limit, STOP95))], DAYS[0])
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
    with pytest.raises(ValueError, match="no larger"):
        buy(DAYS[0], ENTRY, Leg("protective", Side.SELL, Kind.STOP, 11, stop=D("95")))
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
    trim = Leg("exit", Side.SELL, Kind.LIMIT, 10, limit=D("120"))  # GTC by default, far above the market
    ex.submit([RISK.review(sell(DAYS[1], Action.TRIM, trim))], DAYS[1])
    with pytest.raises(SeamError, match="working exit"):
        ex.submit([RISK.review(sell(DAYS[2], Action.TRIM, trim))], DAYS[2])
    with pytest.raises(SeamError, match="more than the"):
        sim(bars([FLAT_BAR])).submit(
            [RISK.review(sell(DAYS[0], Action.EXIT, Leg("exit", Side.SELL, Kind.MARKET_ON_OPEN, 5)))], DAYS[0])


class BlindTrim:
    """Juno's round-2 probe: a TRIM of 10 re-proposed at every close, never looking at what is working."""

    def decide(self, ctx: DecisionContext) -> list[Proposal]:
        if not ctx.holdings.get(SID):
            return [Proposal(f"{ctx.session}:buy", ctx.session, SID, Action.BUY, WHY,
                             legs=(Leg("entry", Side.BUY, Kind.MARKET_ON_OPEN, 30),))]
        return [Proposal(f"{ctx.session}:trim", ctx.session, SID, Action.TRIM, WHY,
                         legs=(Leg("exit", Side.SELL, Kind.LIMIT, 10, limit=D("150")),))]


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
    fills = ex.on_open(DAYS[2])  # the gap below 95: the stop fills first, at the open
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
    ex = sim(bars([None, FLAT_BAR]))  # no bar at the decision session for the trailing stop's start
    trail = Leg("protective", Side.SELL, Kind.TRAILING_STOP, 10, trail=D("5"))
    approvals = [RISK.review(buy(DAYS[0], ENTRY)), RISK.review(buy(DAYS[0], ENTRY, trail))]
    with pytest.raises(SeamError):
        ex.submit(approvals, DAYS[0])  # second approval: an entry while another is planned, refused before recording
    assert ex.working == [] and ex._consumed == set()
    with pytest.raises(SeamError, match="starting close"):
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
