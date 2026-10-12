import datetime as dt
from decimal import Decimal

from velocity.data.bars import make_bar
from velocity.data.corporate import CorporateAction, adjusted_closes

D = dt.date
UTC = dt.timezone.utc


def nvda(day: dt.date, close: str):
    return make_bar("NASDAQ:NVDA", "NVDA", day, close, close, close, close, 1, "RAW", dt.datetime(2024, 6, 11, tzinfo=UTC))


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
    bars = [make_bar("NYSE:SRE", "SRE", D(2026, 9, 24), "100", "100", "100", "100", 1, "RAW", dt.datetime(2026, 9, 30, tzinfo=UTC)),
            make_bar("NYSE:SRE", "SRE", D(2026, 9, 25), "99", "99", "99", "99", 1, "RAW", dt.datetime(2026, 9, 30, tzinfo=UTC))]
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
    raw = [b.__class__(**{**b.__dict__, "source": "RAW"}) for b in ib]
    with _pytest.raises(ValueError):
        adjusted_closes([ib[0], raw[1]], [split], as_of=when)  # never mix conventions in one series


# Juno's S05-P09 review, N3 and N4.
SPLIT_JUNE = CorporateAction("NYSE:X", "SPLIT", D(2026, 6, 8), Decimal("2"), dt.datetime(2026, 5, 1, tzinfo=UTC))
DIV_MAY = CorporateAction("NYSE:X", "DIVIDEND", D(2026, 5, 4), Decimal("1"), dt.datetime(2026, 4, 20, tzinfo=UTC))


def x_bars(closes: dict[dt.date, str], source: str, pulled: dt.datetime | dict[dt.date, dt.datetime]):
    when = lambda day: pulled[day] if isinstance(pulled, dict) else pulled  # noqa: E731
    return [make_bar("NYSE:X", "X", day, c, c, c, c, 1, source, when(day)) for day, c in closes.items()]


def test_dividend_before_a_split_on_ibkr_bars_uses_the_same_split_scale() -> None:
    """$1 per old share, ex 2026-05-04, raw previous close 100 (IBKR shows 50 after the 2:1 split of 2026-06-08).
    The factor is 1 - 1/100 = 0.99, the same as on raw bars; before the fix it was 1 - 1/50 = 0.98."""
    pulled = dt.datetime(2026, 10, 12, tzinfo=UTC)
    closes = {D(2026, 5, 1): "50", D(2026, 5, 4): "49.5", D(2026, 6, 8): "50"}
    adjusted = adjusted_closes(x_bars(closes, "IBKR:TRADES", pulled), [DIV_MAY, SPLIT_JUNE], as_of=pulled)
    assert adjusted[D(2026, 5, 1)] == Decimal("49.50")  # 50 × 0.99
    assert adjusted[D(2026, 5, 4)] == Decimal("49.5") and adjusted[D(2026, 6, 8)] == Decimal("50")
    raw = {D(2026, 5, 1): "100", D(2026, 5, 4): "99", D(2026, 6, 8): "50"}
    on_raw = adjusted_closes(x_bars(raw, "RAW", pulled), [DIV_MAY, SPLIT_JUNE], as_of=pulled)
    assert on_raw == adjusted  # both conventions give the same adjusted series


def test_ibkr_bars_pulled_before_a_split_get_the_split_applied() -> None:
    """Bars pulled before the ex-date carry the old scale, so the split has to be applied to them."""
    before = dt.datetime(2026, 6, 1, tzinfo=UTC)
    after = dt.datetime(2026, 6, 9, tzinfo=UTC)
    pulled = {D(2026, 5, 1): before, D(2026, 5, 4): before, D(2026, 6, 8): after}
    closes = {D(2026, 5, 1): "100", D(2026, 5, 4): "99", D(2026, 6, 8): "50"}
    adjusted = adjusted_closes(x_bars(closes, "IBKR:TRADES", pulled), [DIV_MAY, SPLIT_JUNE], as_of=after)
    assert adjusted == {D(2026, 5, 1): Decimal("49.5"), D(2026, 5, 4): Decimal("49.5"), D(2026, 6, 8): Decimal("50")}


def test_ibkr_bars_pulled_on_both_sides_of_a_split_are_refused() -> None:
    import pytest

    pulled = {D(2026, 5, 1): dt.datetime(2026, 6, 1, tzinfo=UTC), D(2026, 5, 4): dt.datetime(2026, 6, 9, tzinfo=UTC),
              D(2026, 6, 8): dt.datetime(2026, 6, 9, tzinfo=UTC)}
    closes = {D(2026, 5, 1): "100", D(2026, 5, 4): "49.5", D(2026, 6, 8): "50"}
    with pytest.raises(ValueError, match="mix price scales"):
        adjusted_closes(x_bars(closes, "IBKR:TRADES", pulled), [SPLIT_JUNE], as_of=dt.datetime(2026, 6, 9, tzinfo=UTC))


def test_an_unknown_bar_source_fails_closed() -> None:
    """The exact-string check let "IBKR:TRADES:broad" count as raw and halve it again (review N4)."""
    import pytest

    pulled = dt.datetime(2026, 10, 12, tzinfo=UTC)
    bars = x_bars({D(2026, 6, 5): "50", D(2026, 6, 8): "50"}, "IBKR:TRADES:broad", pulled)
    with pytest.raises(ValueError, match="unknown bar source"):
        adjusted_closes(bars, [SPLIT_JUNE], as_of=pulled)
