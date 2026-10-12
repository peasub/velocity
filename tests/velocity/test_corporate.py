import datetime as dt
from decimal import Decimal

from velocity.data.bars import make_bar
from velocity.data.corporate import CorporateAction, adjusted_closes

D = dt.date
UTC = dt.timezone.utc


def nvda(day: dt.date, close: str):
    return make_bar("NASDAQ:NVDA", "NVDA", day, close, close, close, close, 1, "test", dt.datetime(2024, 6, 11, tzinfo=UTC))


def test_known_answer_nvda_ten_for_one_split_june_2024() -> None:
    # Public closes: 1208.88 on 2024-06-07 (pre-split), 121.79 on 2024-06-10 (ex-date). Split announced 2024-05-22.
    bars = [nvda(D(2024, 6, 7), "1208.88"), nvda(D(2024, 6, 10), "121.79")]
    split = CorporateAction("NASDAQ:NVDA", "SPLIT", D(2024, 6, 10), Decimal(10), dt.datetime(2024, 5, 22, 20, tzinfo=UTC))
    adjusted = adjusted_closes(bars, [split], as_of=dt.datetime(2024, 6, 11, tzinfo=UTC))
    assert adjusted == {D(2024, 6, 7): Decimal("120.888"), D(2024, 6, 10): Decimal("121.79")}


def test_an_action_is_not_applied_before_it_was_known() -> None:
    bars = [nvda(D(2024, 6, 7), "1208.88"), nvda(D(2024, 6, 10), "121.79")]
    split = CorporateAction("NASDAQ:NVDA", "SPLIT", D(2024, 6, 10), Decimal(10), dt.datetime(2024, 5, 22, 20, tzinfo=UTC))
    before = adjusted_closes(bars, [split], as_of=dt.datetime(2024, 5, 1, tzinfo=UTC))
    assert before[D(2024, 6, 7)] == Decimal("1208.88")


def test_dividend_adjusts_earlier_prices_by_one_minus_dividend_over_previous_close() -> None:
    bars = [make_bar("NYSE:SRE", "SRE", D(2026, 9, 24), "100", "100", "100", "100", 1, "test", dt.datetime(2026, 9, 30, tzinfo=UTC)),
            make_bar("NYSE:SRE", "SRE", D(2026, 9, 25), "99", "99", "99", "99", 1, "test", dt.datetime(2026, 9, 30, tzinfo=UTC))]
    dividend = CorporateAction("NYSE:SRE", "DIVIDEND", D(2026, 9, 25), Decimal("1"), dt.datetime(2026, 9, 1, tzinfo=UTC))
    adjusted = adjusted_closes(bars, [dividend], as_of=dt.datetime(2026, 9, 30, tzinfo=UTC))
    assert adjusted == {D(2026, 9, 24): Decimal("99.00"), D(2026, 9, 25): Decimal("99")}


def test_ibkr_bars_are_already_split_adjusted_so_a_split_is_not_applied_twice() -> None:
    """Juno's S04-P02 finding 1: 2:1 split, IBKR bars at 50 and 50 must stay 50, not become 25."""
    import pytest as _pytest

    when = dt.datetime(2026, 10, 12, tzinfo=UTC)
    ib = [make_bar("NYSE:X", "X", D(2026, 6, 5), "50", "50", "50", "50", 1, "IBKR:TRADES", when),
          make_bar("NYSE:X", "X", D(2026, 6, 8), "50", "50", "50", "50", 1, "IBKR:TRADES", when)]
    split = CorporateAction("NYSE:X", "SPLIT", D(2026, 6, 8), Decimal("2"), dt.datetime(2026, 5, 1, tzinfo=UTC))
    assert adjusted_closes(ib, [split], as_of=when) == {D(2026, 6, 5): Decimal("50"), D(2026, 6, 8): Decimal("50")}
    raw = [b.__class__(**{**b.__dict__, "source": "raw"}) for b in ib]
    with _pytest.raises(ValueError):
        adjusted_closes([ib[0], raw[1]], [split], as_of=when)  # never mix conventions in one series
