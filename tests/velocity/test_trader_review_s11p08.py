"""S11-P08: Juno's checks of the engine behaviour that Remy's trader review relies on (review 2026-10-15).

They pin, as known answers worked by hand, what the review leans on and no test pinned yet:
- the cost of a full D18 position ($150) under IBKR Fixed with 10 bps slippage (finding 2: $2.30, 46% of $5);
- the 1% maximum setting the commission below $100 of value, which decides the cost share of smaller positions;
- the flat 10 bps slippage sitting under half a one-cent spread below $5 a share (finding 3);
- a protective order never being a native TRAIL at the broker seam (finding 4, closed in design: ADR-017, PARITY.md);
- a market-on-open entry filling at whatever the open is, with its bracket stop at the price decided the night before,
  so any price bound on an entry has to come from the entry order and the sizing (the review's must-fix 1).
Each test passes on the reviewed code. The open defects of the review (docs/reviews/S11-P08_REVIEW_2026-10-15.md) are
not pinned here.

2026-11-12 (S12-P03, by Kai): finding 3's fix is built, a slippage floor of half a tick a side (``costs.py``). Three
pins move with it, each kept as written for prices from $5.00 up: the $2.00 case of the $150 round trip ($2.76, not
$2.30), the 10 bps check (10 bps alone is still under half a cent at $2.00; the floor now lifts the fill to it), and
the market-on-open gap case, whose "slippage off" schedule now turns the floor off as well.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal as D

import pytest

from velocity.broker import types as t
from velocity.data.bars import make_bar
from velocity.data.calendar import MarketCalendar
from velocity.data.store import BarStore
from velocity.engine.costs import Schedule, commission, cost, with_slippage
from velocity.engine.fills import Kind, Side
from velocity.engine.portfolio import Portfolio
from velocity.engine.runner import SimExecutor
from velocity.orchestrator import Action, Leg, Proposal, Reason
from velocity.risk.stub import ApproveAllRisk

UTC = dt.timezone.utc
IN_HOLIDAY = dt.date(2026, 11, 2)  # FINRA TAF holiday, 2026-10-01 to 2026-12-31 (costs.py)
AFTER = dt.date(2027, 1, 15)
SID = "NYSE:LHX"
DAYS = MarketCalendar("XNYS").sessions(dt.date(2026, 9, 1), dt.date(2026, 9, 30))[:4]
LOADED = dt.datetime(2026, 10, 12, tzinfo=UTC)


def round_trip(qty: int, buy: str, sell: str, day: dt.date) -> D:
    return cost(Side.BUY, qty, D(buy), day).total + cost(Side.SELL, qty, D(sell), day).total


def test_a_full_d18_position_costs_2_30_a_round_trip_in_the_taf_holiday_and_2_31_after() -> None:
    # $150 at $5 = 30 shares. Each side: commission max($1, 30 x $0.005) = $1.00 (1% of $150 is $1.50, no cap);
    # slippage 10 bps x $5 x 30 = $0.15. The sale adds SEC 0.0000206 x $149.85 and CAT, under half a cent: $0.00;
    # outside the holiday TAF 30 x 0.000166 lifts it to $0.01. So $2.30, 46% of the $5 planned loss; $2.31 after.
    assert cost(Side.BUY, 30, D("5"), IN_HOLIDAY).commission == D("1.00")
    assert round_trip(30, "5", "5", IN_HOLIDAY) == D("2.30")
    assert round_trip(30, "5", "5", AFTER) == D("2.31")
    assert round_trip(30, "5", "5", IN_HOLIDAY) / D("5") == D("0.46")


@pytest.mark.parametrize("qty, price", [(3, "50"), (1, "149")])
def test_a_150_position_costs_the_same_round_trip_at_any_price(qty: int, price: str) -> None:
    # From $100 of value up, the $1 minimum (or the per-share rate) sets the commission, not the price.
    assert round_trip(qty, price, price, IN_HOLIDAY) == D("2.30")


def test_under_five_dollars_the_half_tick_floor_raises_the_150_round_trip() -> None:
    # S12-P03: 75 shares at $2.00. Slippage max(10 bps = $0.002, half a tick = $0.005) = $0.005 a share, $0.375 ->
    # $0.38 a side; commissions $1.00 each (1% of about $150 is $1.50, no cap); fees under half a cent in the holiday.
    # So $2.76 a round trip, 55% of the $5 planned loss (it was $2.30 at the flat 10 bps).
    assert round_trip(75, "2", "2", IN_HOLIDAY) == D("2.76")


@pytest.mark.parametrize("qty, price, expected", [
    (10, "10", "1.00"),  # $100 of value: 1% equals the $1 minimum
    (6, "10", "0.60"),   # $60: the 1% maximum is below the minimum, and costs.py lets the maximum win
    (4, "10", "0.40"),
])
def test_under_100_of_value_the_one_percent_maximum_sets_the_commission(qty: int, price: str, expected: str) -> None:
    assert commission(qty, D(price)) == D(expected)


def test_ten_bps_of_slippage_is_under_half_a_cent_below_five_dollars() -> None:
    half_tick = D("0.005")  # half of a one-cent spread, the tightest quote a stock above $1 can have
    assert D("2.00") * Schedule().slippage_bps / 10_000 == D("0.002") < half_tick  # the flat 10 bps alone
    assert with_slippage(Side.BUY, D("2.00")) - D("2.00") == half_tick  # S12-P03: the floor lifts it to half a tick
    assert with_slippage(Side.BUY, D("5.00")) - D("5.00") == half_tick
    assert Schedule().slippage_bps == D("10")


def test_a_protective_order_is_never_a_native_trail_at_the_broker_seam() -> None:
    with pytest.raises(ValueError, match="SELL STP"):
        t.OrderIntent(intent_id="velpaper-I009", approval_id="A1", decision_id="D1", leg="protective",
                      purpose=t.Purpose.PROTECTIVE, con_id=4242, security_id=SID, side=t.Side.SELL, quantity=10,
                      order_type=t.OrderType.TRAILING_STOP, tif=t.TimeInForce.GTC,
                      valid_for_session=dt.date(2026, 10, 15), mode="PAPER", client_id=21, order_id=9,
                      trail=D("3"))


def test_a_market_on_open_entry_fills_at_a_gapped_open_and_its_stop_keeps_its_price() -> None:
    # Sized the night before at the $10.00 close inside D18: 15 shares = $150, stop $9.83, so the planned loss is
    # 15 x $0.17 = $2.55 plus about $2.31 of costs (10 bps), $4.86. The open gaps 8% up to $10.80: the engine buys
    # there ($162), and the stop still sits at $9.83. The next day's ordinary stop-out (no gap) loses 15 x $0.97 =
    # $14.55 before costs and $16.56 after commissions (slippage off here): above the $15 daily halt, 3.4 times the
    # plan. The engine adds no price bound of its own; the bound has to come from the entry order and the sizing.
    store = BarStore()
    rows = [("10", "10.1", "9.9", "10"), ("10.80", "10.9", "10.7", "10.75"), ("9.90", "9.95", "9.60", "9.65")]
    store.add(make_bar(SID, "LHX", d, o, h, lo, c, 10**6, "test", LOADED) for d, (o, h, lo, c) in zip(DAYS, rows))
    off = Schedule(slippage_bps=D("0"), stop_slippage_bps=D("0"), min_slippage_ticks=D("0"))  # slippage off (S12-P03)
    ex = SimExecutor(Portfolio(cash=D("300")), off, store=store, mode="BACKTEST")
    buy = Proposal("b1", DAYS[0], SID, Action.BUY, (Reason("TEST", "test"),), legs=(
        Leg("entry", Side.BUY, Kind.MARKET_ON_OPEN, 15), Leg("protective", Side.SELL, Kind.STOP, 15, stop=D("9.83"))))
    ex.submit([ApproveAllRisk("BACKTEST").review(buy)], DAYS[0])
    bought = ex.on_open(DAYS[1])
    assert [(f.side, f.quantity, f.price, f.reason) for f in bought] == [(Side.BUY, 15, D("10.80"), "open")]
    assert bought[0].quantity * bought[0].price == D("162.00")
    ex.on_close(DAYS[1])
    sold = ex.on_open(DAYS[2])
    assert [(f.side, f.quantity, f.price, f.reason) for f in sold] == [(Side.SELL, 15, D("9.83"), "stop")]
    assert (bought[0].price - sold[0].price) * 15 == D("14.55")
    assert D("300") - ex.portfolio.cash == D("16.56")
