"""S11-P08, Juno's review (docs/reviews/S11-P08_REVIEW_2026-10-15.md), should-fix 3 and 4: known answers worked by hand.

- **Should-fix 3:** an exit leg is a market-on-open or a limit order, never a stop or a trailing stop (Invariant S d:
  the position's one stop-type seller is its protective leg); protective legs are unchanged. ``OrderIntent`` refuses a
  native TRAIL for every purpose: the engine's trailing stop models ADR-017's SELL STP amended after each close.
- **Should-fix 4:** the opening print comes first. A bar that opens at or above the target fills the target at the
  open even if its low reaches the stop later (the review's probes A, ``match_bracket``, and A2, ``SimExecutor``), as
  ``velocity/studies/paths.py``'s bracket does. With the open below the target, a bar reaching both still takes the
  stop first. Nothing connects to anything.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal as D
from typing import Any

import numpy as np
import pytest

from velocity.broker import types as t
from velocity.data.bars import make_bar
from velocity.data.calendar import MarketCalendar
from velocity.data.store import BarStore
from velocity.engine.costs import Schedule
from velocity.engine.fills import Kind, Side, SimOrder, TimeInForce, at_open, match_bracket
from velocity.engine.portfolio import Portfolio
from velocity.engine.runner import SimExecutor
from velocity.orchestrator.types import Action, Leg, Proposal, Reason
from velocity.risk.stub import ApproveAllRisk
from velocity.studies import paths

UTC = dt.timezone.utc
SID = "NYSE:LHX"
DAYS = MarketCalendar("XNYS").sessions(dt.date(2026, 9, 1), dt.date(2026, 9, 30))
LOADED = dt.datetime(2026, 10, 12, tzinfo=UTC)
WHY = (Reason("TEST", "test"),)
RISK = ApproveAllRisk("BACKTEST")
FREE = Schedule(slippage_bps=D("0"), stop_slippage_bps=D("0"), min_slippage_ticks=D("0"))
FLAT = ("100", "101", "99", "100")


# --------------------------------------------------------------------------- should-fix 3 (a): exit legs


@pytest.mark.parametrize("kind, price", [(Kind.STOP, {"stop": D("95")}), (Kind.TRAILING_STOP, {"trail": D("5")})])
def test_an_exit_leg_is_never_a_stop_or_a_trailing_stop(kind: Kind, price: dict[str, D]) -> None:
    with pytest.raises(ValueError, match="an exit leg is a market-on-open or a limit order"):
        Leg("exit", Side.SELL, kind, 10, **price)


def test_an_exit_with_a_stop_leg_cannot_be_proposed() -> None:
    """The review's probe B2: a Proposal(EXIT) with a STP exit leg beside the protective stop was two stop-type
    sellers. The leg is refused before the proposal exists."""
    with pytest.raises(ValueError, match="Invariant S d"):
        Proposal("x1", DAYS[1], SID, Action.EXIT, WHY, legs=(Leg("exit", Side.SELL, Kind.STOP, 10, stop=D("97")),))


def test_exit_legs_stay_market_on_open_or_limit_and_protective_legs_are_unchanged() -> None:
    assert Leg("exit", Side.SELL, Kind.MARKET_ON_OPEN, 10).tif is TimeInForce.GTC
    assert Leg("exit", Side.SELL, Kind.LIMIT, 10, limit=D("110")).limit == D("110")
    assert Leg("protective", Side.SELL, Kind.STOP, 10, stop=D("95")).kind is Kind.STOP
    assert Leg("protective", Side.SELL, Kind.TRAILING_STOP, 10, trail=D("5")).kind is Kind.TRAILING_STOP


# --------------------------------------------------------------------------- should-fix 3 (b): no native TRAIL


def intent(purpose: t.Purpose, side: t.Side, **kw: object) -> t.OrderIntent:
    base: dict[str, object] = dict(
        intent_id="velpaper-I010", approval_id="A1", decision_id="D1", leg=purpose.value.lower(), purpose=purpose,
        con_id=4242, security_id=SID, side=side, quantity=10, order_type=t.OrderType.TRAILING_STOP,
        tif=t.TimeInForce.GTC, valid_for_session=dt.date(2026, 10, 15), mode="PAPER", client_id=21, order_id=10,
        trail=D("3"))
    base.update(kw)
    return t.OrderIntent(**base)  # type: ignore[arg-type]


@pytest.mark.parametrize("purpose, side", [(t.Purpose.ENTRY, t.Side.BUY), (t.Purpose.EXIT, t.Side.SELL)])
def test_order_intent_refuses_a_native_trail_for_an_entry_and_an_exit(purpose: t.Purpose, side: t.Side) -> None:
    with pytest.raises(ValueError, match="no native TRAIL"):
        intent(purpose, side)


def test_order_intent_refuses_a_protective_trail_as_before_and_keeps_its_other_types() -> None:
    with pytest.raises(ValueError, match="SELL STP"):  # the existing refusal comes first for a protective order
        intent(t.Purpose.PROTECTIVE, t.Side.SELL)
    with pytest.raises(ValueError, match="no native TRAIL"):  # a TRAIL without its trail is refused too
        intent(t.Purpose.EXIT, t.Side.SELL, trail=None)
    assert intent(t.Purpose.EXIT, t.Side.SELL, order_type=t.OrderType.LIMIT, trail=None, limit=D("110")).limit
    assert intent(t.Purpose.EXIT, t.Side.SELL, order_type=t.OrderType.MARKET_ON_OPEN, trail=None).quantity == 10
    assert intent(t.Purpose.PROTECTIVE, t.Side.SELL, order_type=t.OrderType.STOP, trail=None, stop=D("95")).stop
    assert t.OrderType.TRAILING_STOP.value == Kind.TRAILING_STOP.value == "TRAIL"  # the enum is the engine's set


# --------------------------------------------------------------------------- should-fix 4: match_bracket


def bar(o: str, h: str, low: str, c: str, volume: int = 1_000_000) -> Any:
    return make_bar(SID, "LHX", DAYS[2], o, h, low, c, volume, "test", LOADED)


def sim_order(kind: Kind, **kw: Any) -> SimOrder:
    return SimOrder("o1", SID, Side.SELL, kind, 100, **kw)


STOP = sim_order(Kind.STOP, stop=D("95"))
TARGET = sim_order(Kind.LIMIT, limit=D("110"))


@pytest.mark.parametrize("o, h, low, expect", [
    ("112", "113", "94", ("target", D("112"), "gap")),   # probe A: the open is above the target, the low the stop
    ("110", "111", "94", ("target", D("110"), "gap")),   # the open exactly at the target: at the open too
    ("109.99", "111", "94", ("stop", D("95"), "stop")),  # the open below the target: both intrabar, the stop first
    ("100", "111", "94", ("stop", D("95"), "stop")),     # the review's PROVEN rule, unchanged
    ("100", "111", "96", ("target", D("110"), "limit")),  # only the target is reached
    ("90", "112", "88", ("stop", D("90"), "gap")),       # a gap through the stop fills at the open
    ("100", "105", "96", None),                          # neither
])
def test_match_bracket_takes_the_opening_print_first(o: str, h: str, low: str, expect: Any) -> None:
    fill, which = match_bracket(STOP, TARGET, bar(o, h, low, "100"))
    assert (None if fill is None else (which, fill.price, fill.reason)) == expect
    if fill is None:
        assert which == "none"


def test_a_touch_rule_never_changes_the_opening_print() -> None:
    """``fill_on_touch`` reaches ``match`` but not the order: an open exactly at the target is the open either way."""
    fill, which = match_bracket(STOP, TARGET, bar("110", "111", "94", "100"), fill_on_touch=True)
    assert (which, fill.price, fill.reason) == ("target", D("110"), "gap")
    fill, which = match_bracket(STOP, TARGET, bar("100", "110", "95", "100"), fill_on_touch=True)
    assert (which, fill.price, fill.reason) == ("stop", D("95"), "stop")  # both touched inside the bar: the stop


def test_when_the_open_fills_both_the_stop_comes_first() -> None:
    """A stop raised above the target (a ratcheted trail): an open at 100 gaps through the stop at 101 and reaches the
    target at 99. Both would sell at the open; the stop fills, as ``paths.bracket`` checks the stop's gap first."""
    trail = sim_order(Kind.TRAILING_STOP, trail=D("4"), high_water=D("105"))  # level 101
    fill, which = match_bracket(trail, sim_order(Kind.LIMIT, limit=D("99")), bar("100", "102", "98", "100"))
    assert (which, fill.price, fill.reason) == ("stop", D("100"), "gap")


def test_a_trailing_stop_bracket_gapped_through_its_target_sells_the_target_at_the_open() -> None:
    trail = sim_order(Kind.TRAILING_STOP, trail=D("5"), high_water=D("100"))  # level 95
    fill, which = match_bracket(trail, TARGET, bar("112", "113", "94", "100"))
    assert (which, fill.price, fill.reason) == ("target", D("112"), "gap")


def test_at_open_names_the_orders_the_opening_print_fills() -> None:
    gap_up = bar("112", "113", "94", "100")
    assert at_open(TARGET, gap_up) and not at_open(STOP, gap_up)
    assert at_open(STOP, bar("90", "92", "88", "91")) and not at_open(TARGET, bar("100", "111", "96", "100"))
    assert at_open(SimOrder("m1", SID, Side.SELL, Kind.MARKET_ON_OPEN, 5), gap_up)


@pytest.mark.parametrize("o, h, low", [
    ("112", "113", "94"),  # probe A
    ("100", "111", "94"),  # both intrabar
    ("100", "111", "96"),  # the target only
    ("100", "101", "94"),  # the stop only
    ("90", "112", "88"),   # a gap through the stop
])
def test_match_bracket_agrees_with_the_studies_bracket(o: str, h: str, low: str) -> None:
    """``paths.bracket`` (the VH evidence) on the same bar: entry 100 at session 1, +10% target and -5% stop, the bar
    under test at session 2. The engine and the study book the same exit price."""
    opens, highs, lows = (np.array([100.0, 100.0, float(x), 100.0]) for x in (o, h, low))
    exit_at = paths.bracket(opens, highs, lows, 0, 0.10, 0.05, limit=2)
    fill, _ = match_bracket(STOP, TARGET, bar(o, h, low, "100"))
    assert exit_at is not None and exit_at[0] == 2 and fill is not None
    assert float(fill.price) == pytest.approx(exit_at[1])


def test_an_open_exactly_at_the_target_is_a_known_difference_from_the_study() -> None:
    """Pinned, known difference (Juno's S11-P08 code review, P3-1; docs/PARITY.md): ``paths.bracket`` builds its target
    in floats, and 100 × 1.10 is 110.00000000000001 there, so an open of exactly 110 is below the study's target. On
    bar 110/111/94 the study books the stop at 95; the engine, with the exact Decimal 110, books the target at the
    open. A float artefact of the study, not an engine defect: S11-P06's replay (F8) checks it. If this test fails,
    the two now agree here: update PARITY.md and move the row into the cross-check above."""
    assert 100.0 * (1 + 0.10) > 110.0  # the study's float target sits above the exact price
    opens, highs, lows = (np.array([100.0, 100.0, x, 100.0]) for x in (110.0, 111.0, 94.0))
    exit_at = paths.bracket(opens, highs, lows, 0, 0.10, 0.05, limit=2)
    fill, which = match_bracket(STOP, TARGET, bar("110", "111", "94", "100"))
    assert exit_at is not None and exit_at[0] == 2 and exit_at[1] == pytest.approx(95.0)  # the study: the stop
    assert (which, fill.price, fill.reason) == ("target", D("110"), "gap")  # the engine: the target at the open


# --------------------------------------------------------------------------- should-fix 4: SimExecutor


def store(rows: list[Any]) -> BarStore:
    out = BarStore()
    out.add(make_bar(SID, "LHX", d, r[0], r[1], r[2], r[3], r[4] if len(r) > 4 else 10**6, "test", LOADED)
            for d, r in zip(DAYS, rows))
    return out


def held_with_target(rows: list[Any], protective: Leg, target: str = "110") -> SimExecutor:
    """10 shares bought at the DAYS[1] open with ``protective`` as their bracket stop, then a GTC LIMIT full exit at
    ``target`` approved at the DAYS[1] close: both work from DAYS[2] in the position's one OCA group."""
    ex = SimExecutor(Portfolio(cash=D("100000")), FREE, store=store(rows), mode="BACKTEST")
    entry = Leg("entry", Side.BUY, Kind.MARKET_ON_OPEN, 10)
    ex.submit([RISK.review(Proposal("b1", DAYS[0], SID, Action.BUY, WHY, legs=(entry, protective)))], DAYS[0])
    ex.on_open(DAYS[1])
    exit_leg = Leg("exit", Side.SELL, Kind.LIMIT, 10, limit=D(target))
    ex.submit([RISK.review(Proposal("x1", DAYS[1], SID, Action.EXIT, WHY, legs=(exit_leg,)))], DAYS[1])
    assert ex.holdings() == {SID: 10} and len(ex.working) == 2
    return ex


STOP95 = Leg("protective", Side.SELL, Kind.STOP, 10, stop=D("95"))
TRAIL5 = Leg("protective", Side.SELL, Kind.TRAILING_STOP, 10, trail=D("5"))  # starts at 95 from the 100 close


@pytest.mark.parametrize("protective", [STOP95, TRAIL5], ids=["stop", "trailing stop"])
def test_the_executor_sells_a_gapped_through_target_at_the_open_before_the_stop(protective: Leg) -> None:
    """Probe A2: the bar opens at 112, above the 110 target, and its low of 94 later reaches the 95 stop. The target
    sells all 10 at the open; its fill cancels the stop (one OCA group), and the position is flat."""
    ex = held_with_target([FLAT, FLAT, ("112", "113", "94", "96")], protective)
    sold = ex.on_open(DAYS[2])
    assert [(f.side, f.quantity, f.price, f.reason) for f in sold] == [(Side.SELL, 10, D("112"), "gap")]
    assert ex.holdings().get(SID, 0) == 0 and ex.working == [] and ex.opened() == {}


@pytest.mark.parametrize("o, expect", [("110", (10, D("110"), "gap")), ("109", (10, D("95"), "stop"))])
def test_at_the_target_the_open_sells_and_below_it_the_stop_still_comes_first(o: str, expect: Any) -> None:
    ex = held_with_target([FLAT, FLAT, (o, "111", "94", "96")], STOP95)
    sold = ex.on_open(DAYS[2])
    assert [(f.quantity, f.price, f.reason) for f in sold] == [expect]
    assert ex.holdings().get(SID, 0) == 0 and ex.working == []


def test_a_stop_cancelled_by_the_opening_print_works_again_in_the_same_session() -> None:
    """Volume lets each order take 6 (10% of 60): the target sells 6 at the 112 open, and its fill cancels the stop
    (OCA). The stop is re-placed at 95 for the 4 left and works in the same session, as after the auction
    (docs/PARITY.md), so the low of 94 sells them at 95, and that fill cancels the rest of the target: flat, one seller
    at a time. Without the re-place on this bar, the 4 would ride the fall to 94 with no stop (code-review finding)."""
    ex = held_with_target([FLAT, FLAT, ("112", "113", "94", "96", 60)], STOP95)
    sold = ex.on_open(DAYS[2])
    assert [(f.quantity, f.price, f.reason) for f in sold] == [(6, D("112"), "gap"), (4, D("95"), "stop")]
    assert ex.holdings().get(SID, 0) == 0 and ex.working == []


def test_a_target_the_open_fills_in_part_leaves_the_rest_and_a_re_placed_stop_in_one_group() -> None:
    """The same opening sale on a bar whose low stays above the stop: the re-placed stop for the 4 left and the rest of
    the GTC target both keep working, in the position's one OCA group."""
    ex = held_with_target([FLAT, FLAT, ("112", "113", "96", "97", 60)], STOP95)
    sold = ex.on_open(DAYS[2])
    assert [(f.quantity, f.price, f.reason) for f in sold] == [(6, D("112"), "gap")]
    book = sorted((o.leg, o.kind, o.quantity, o.stop or o.limit) for o in ex.working_orders()[SID])
    assert book == [("exit", Kind.LIMIT, 4, D("110")), ("protective", Kind.STOP, 4, D("95"))]
    assert {ex._group[o.order_id] for o in ex.working} == {f"{SID}#1"}


def test_when_the_open_fills_both_the_executor_works_the_gapped_stop_first() -> None:
    """Juno's S11-P08 code review, P3-4 (the executor's copy of ``match_bracket``'s test above): STP 95 and a LMT exit
    at 90, bar 94/96/93 with 60 shares, so each order may take 6. The open fills both; the gapped stop comes first and
    sells 6 at 94, and its partial fill cancels the target (OCA). The stop's rest keeps the 4 left, and no stop is
    re-placed beside it. Were the target worked first, its 6 would cancel the stop, and the stop re-placed in the same
    session would sell the other 4 too (the review's surviving mutants M14 and M17)."""
    ex = held_with_target([FLAT, FLAT, ("94", "96", "93", "95", 60)], STOP95, target="90")
    sold = ex.on_open(DAYS[2])
    assert [(f.side, f.quantity, f.price, f.reason) for f in sold] == [(Side.SELL, 6, D("94"), "gap")]
    assert ex.holdings() == {SID: 4}
    book = [(o.leg, o.kind, o.quantity, o.stop) for o in ex.working_orders()[SID]]
    assert book == [("protective", Kind.STOP, 4, D("95"))]
