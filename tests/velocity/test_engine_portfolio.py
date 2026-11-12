"""Portfolio accounting (S07-P04): a hand-worked example, to the cent."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal as D

import pytest

from velocity.engine.costs import Schedule, cost
from velocity.engine.fills import Fill, Side
from velocity.engine.portfolio import AccountingError, Portfolio

NO_SLIP = Schedule(slippage_bps=D("0"), stop_slippage_bps=D("0"), min_slippage_ticks=D("0"))  # no slippage at all
DAY = dt.date(2026, 9, 1)  # outside the FINRA fee holiday


def trade(p: Portfolio, side: Side, qty: int, price: str, schedule: Schedule = NO_SLIP) -> None:
    fill = Fill("o", "NYSE:LHX", DAY, side, qty, D(price), "open")
    p.apply(fill, cost(side, qty, D(price), DAY, schedule))


def test_a_round_trip_matches_the_hand_calculation() -> None:
    p = Portfolio(cash=D("10000"))
    trade(p, Side.BUY, 100, "50.00")   # 5,000 + 1.00 commission           -> cash 4,999.00, basis 5,001
    trade(p, Side.BUY, 50, "60.00")    # 3,000 + 1.00                       -> cash 1,998.00, basis 8,002
    assert p.cash == D("1998.00") and p.held("NYSE:LHX") == 150
    trade(p, Side.SELL, 75, "70.00")   # 5,250 - 1.00 - 0.12 fees = 5,248.88; basis out 8,002 x 75/150 = 4,001
    assert p.cash == D("7246.88")
    assert p.realised_pnl == D("1247.88")
    assert p.positions["NYSE:LHX"].cost_basis == D("4001")
    prices = {"NYSE:LHX": D("65")}
    assert p.equity(prices) == D("12121.88")            # 7,246.88 + 75 x 65
    assert p.unrealised(prices) == D("874")             # 4,875 - 4,001
    assert p.equity(prices) - D("10000") == p.realised_pnl + p.unrealised(prices)
    assert p.fees_paid == D("3.12")


def test_closing_a_position_leaves_no_crumbs() -> None:
    p = Portfolio(cash=D("10000"))
    trade(p, Side.BUY, 3, "33.33")
    trade(p, Side.SELL, 3, "33.33")
    assert "NYSE:LHX" not in p.positions
    assert p.cash == D("10000") - p.fees_paid  # a flat round trip costs exactly its fees


def test_slippage_is_tracked_separately_from_fees() -> None:
    p = Portfolio(cash=D("10000"))
    trade(p, Side.BUY, 100, "50.00", Schedule())  # 10 bps: fills at 50.05
    assert p.slippage_paid == D("5.00") and p.positions["NYSE:LHX"].cost_basis == D("5006.00")


def test_a_cash_account_cannot_borrow_or_sell_short() -> None:
    p = Portfolio(cash=D("1000"))
    with pytest.raises(AccountingError):
        trade(p, Side.BUY, 100, "50.00")
    with pytest.raises(AccountingError):
        trade(p, Side.SELL, 1, "50.00")
    assert p.cash == D("1000") and not p.positions


def test_a_holding_without_a_price_is_never_valued_at_zero() -> None:
    p = Portfolio(cash=D("10000"))
    trade(p, Side.BUY, 10, "50.00")
    with pytest.raises(KeyError):
        p.equity({})
