"""IBKR Fixed costs (S07-P03), checked against IBKR's own published examples (read 2026-10-12)."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal as D

import pytest

from velocity.engine.costs import Schedule, commission, cost, regulatory, with_slippage
from velocity.engine.fills import Side

IN_HOLIDAY = dt.date(2026, 11, 2)
BEFORE = dt.date(2026, 9, 1)


@pytest.mark.parametrize("qty, price, expected", [
    (100, "25", "1.00"),     # IBKR example: 100 shares at USD 25 = USD 1.00 (the minimum)
    (1000, "25", "5.00"),    # IBKR example: 1,000 shares at USD 25 = USD 5.00
    (1000, "0.25", "2.50"),  # IBKR example: 1,000 shares at USD 0.25 = USD 2.50 (the 1% cap)
    (7246, "1.40", "36.23"),
    (1, "50", "0.50"),       # 1% of USD 50 is below the minimum: the cap wins
])
def test_commission_matches_ibkrs_published_examples(qty: int, price: str, expected: str) -> None:
    assert commission(qty, D(price)) == D(expected)


def test_regulatory_fees_fall_on_sales_and_follow_the_taf_holiday() -> None:
    assert regulatory(Side.BUY, 1000, D("25"), BEFORE) == D("0.00")  # CAT only: 0.003 rounds to 0.00
    # A sale of 1,000 at USD 25: SEC 0.0000206 * 25,000 = 0.515; CAT 0.003; TAF 0.166 outside the holiday.
    assert regulatory(Side.SELL, 1000, D("25"), BEFORE) == D("0.68")
    assert regulatory(Side.SELL, 1000, D("25"), IN_HOLIDAY) == D("0.52")
    assert regulatory(Side.SELL, 100_000, D("1"), BEFORE) == D("10.66")  # TAF capped at 8.30: 2.06 + 0.30 + 8.30


def test_slippage_always_works_against_the_trader() -> None:
    assert with_slippage(Side.BUY, D("100")) == D("100.10")
    assert with_slippage(Side.SELL, D("100")) == D("99.90")
    # S12-P03: 0 bps still pays the floor of half a one-cent tick; only no floor as well is frictionless
    assert with_slippage(Side.BUY, D("100"), Schedule(slippage_bps=D("0"))) == D("100.005")
    assert with_slippage(Side.BUY, D("100"), Schedule(slippage_bps=D("0"), min_slippage_ticks=D("0"))) == D("100")


def test_one_fill_costs_add_up() -> None:
    c = cost(Side.SELL, 1000, D("25"), BEFORE)
    assert c.price == D("24.975")
    assert c.slippage == D("25.00")       # 0.025 worse on 1,000 shares
    assert c.commission == D("5.00")
    assert c.regulatory == D("0.68")      # SEC on 24,975 = 0.5145; CAT 0.003; TAF 0.166 -> 0.6835 -> 0.68
    assert c.fees == D("5.68") and c.total == D("30.68")
