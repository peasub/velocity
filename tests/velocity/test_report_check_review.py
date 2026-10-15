"""S06-P08: Juno's independent checks of the report-number check (review 2026-10-15).

These pin risky paths that ``test_report_check.py`` leaves open: the newest balance, the same-date tie, the stale edge,
the YTD formula on other fiscal calendars, no double counting, and the point-in-time edges. Each expected value is
worked out by hand in the test, never with the module's own helpers. Each test passes on the reviewed code.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal

import pytest

from velocity.data.fundamentals import FundamentalsStore
from velocity.data.sources.sec import Fact, Filing
from velocity.research import report_check as rc

UTC = dt.timezone.utc
D = dt.date
CIK = 42
AS_OF = dt.datetime(2026, 10, 8, 1, 25, tzinfo=UTC)  # a report's generated_at
EARLY = dt.datetime(2026, 8, 13, 20, 5, tzinfo=UTC)  # long before the report
CASH, RESTRICTED = "CashAndCashEquivalentsAtCarryingValue", "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents"
SHARES = "EntityCommonStockSharesOutstanding"
RFC = "RevenueFromContractWithCustomerExcludingAssessedTax"


def fact(concept: str, start: dt.date | None, end: dt.date, value: str, acc: str = "a",
         known: dt.datetime = EARLY, unit: str = "USD") -> Fact:
    taxonomy = "dei" if concept == SHARES else "us-gaap"
    return Fact(CIK, taxonomy, concept, unit, start, end, Decimal(value), "10-Q", None, None, acc, known)


def store(*facts: Fact) -> FundamentalsStore:
    s = FundamentalsStore()
    s.add_facts(list(facts))
    return s


def figures(s: FundamentalsStore, data: dict | None = None, as_of: dt.datetime = AS_OF) -> dict[str, rc.Figure]:
    return {f.name: f for f in rc.check(data or {}, s, CIK, as_of)}


def revenue_ttm(*facts: Fact) -> tuple:
    return rc.ttm(store(*facts).fact_history(CIK, "Revenues", AS_OF, "USD"))


# ------------------------------------------------------------------ balances: which date and which tag
def test_the_newest_balance_of_one_tag_wins_over_its_older_ones() -> None:
    s = store(fact(SHARES, None, D(2026, 5, 11), "900", "q1", unit="shares"),
              fact(SHARES, None, D(2026, 8, 10), "1000", "q2", unit="shares"),
              fact(CASH, None, D(2026, 3, 31), "70", "q1"), fact(CASH, None, D(2026, 6, 30), "80", "q2"))
    f = figures(s)
    assert (f["shares"].filing, f["shares"].period_end) == (Decimal(1000), D(2026, 8, 10))
    assert (f["cash"].filing, f["cash"].period_end) == (Decimal(80), D(2026, 6, 30))


def test_on_one_date_plain_cash_wins_over_cash_with_restricted_cash() -> None:
    f = figures(store(fact(CASH, None, D(2026, 6, 30), "100"), fact(RESTRICTED, None, D(2026, 6, 30), "103")))
    assert f["cash"].filing == Decimal(100) and f["cash"].source.startswith(CASH)


def test_a_balance_400_days_old_is_used_and_401_days_old_is_not() -> None:
    # AS_OF is 2026-10-08 (UTC): 2025-09-03 is 400 days before it, 2025-09-02 is 401.
    used = figures(store(fact(SHARES, None, D(2025, 9, 3), "5", unit="shares"), fact(CASH, None, D(2025, 9, 3), "6")))
    stale = figures(store(fact(SHARES, None, D(2025, 9, 2), "5", unit="shares"), fact(CASH, None, D(2025, 9, 2), "6")))
    assert (used["shares"].filing, used["cash"].filing) == (Decimal(5), Decimal(6))
    assert (stale["shares"].filing, stale["cash"].filing) == (None, None)


def test_the_same_holdings_under_two_investment_tags_are_counted_once() -> None:
    s = store(fact(CASH, None, D(2026, 6, 30), "100"), fact("ShortTermInvestments", None, D(2026, 6, 30), "10"),
              fact("AvailableForSaleSecuritiesDebtSecuritiesCurrent", None, D(2026, 6, 30), "10"))
    assert figures(s)["cash"].filing == Decimal(110)


def test_total_debt_wins_over_its_current_and_noncurrent_parts() -> None:
    s = store(fact(CASH, None, D(2026, 6, 30), "1"), fact("LongTermDebt", None, D(2026, 6, 30), "300"),
              fact("LongTermDebtCurrent", None, D(2026, 6, 30), "50"),
              fact("LongTermDebtNoncurrent", None, D(2026, 6, 30), "250"))
    assert figures(s)["debt"].filing == Decimal(300)


# ------------------------------------------------------------------ twelve months of revenue
def test_ytd_formula_on_a_june_fiscal_year_uses_the_longest_period_at_the_end() -> None:
    # FY ends Jun 30. Nine months to Mar 31, 2026 = 300; FY to Jun 30, 2025 = 380; nine months to Mar 31, 2025 = 270.
    # The 10-Q also tags its three-month quarter (110), which must not be taken for the year to date.
    got = revenue_ttm(fact("Revenues", D(2025, 7, 1), D(2026, 3, 31), "300"),
                      fact("Revenues", D(2026, 1, 1), D(2026, 3, 31), "110"),
                      fact("Revenues", D(2024, 7, 1), D(2025, 6, 30), "380"),
                      fact("Revenues", D(2024, 7, 1), D(2025, 3, 31), "270"))
    assert got[:2] == (Decimal(410), D(2026, 3, 31))  # 300 + 380 - 270


def test_ytd_formula_takes_the_prior_year_to_date_not_the_prior_quarter() -> None:
    got = revenue_ttm(fact("Revenues", D(2026, 1, 1), D(2026, 6, 30), "70"),
                      fact("Revenues", D(2026, 4, 1), D(2026, 6, 30), "40"),
                      fact("Revenues", D(2025, 1, 1), D(2025, 12, 31), "100"),
                      fact("Revenues", D(2025, 1, 1), D(2025, 6, 30), "50"),
                      fact("Revenues", D(2025, 4, 1), D(2025, 6, 30), "30"))
    assert got[0] == Decimal(120)  # 70 + 100 - 50; with the prior quarter it would be 140


def test_ytd_formula_on_52_53_week_years() -> None:
    # A 53-week year ends Sat Jan 3, 2026 (371 days); 26 weeks to Sat Jul 4, 2026; prior 26 weeks to Sat Jun 28, 2025.
    got = revenue_ttm(fact("Revenues", D(2026, 1, 4), D(2026, 7, 4), "500"),
                      fact("Revenues", D(2024, 12, 29), D(2026, 1, 3), "900"),
                      fact("Revenues", D(2024, 12, 29), D(2025, 6, 28), "400"))
    assert got[:2] == (Decimal(1000), D(2026, 7, 4))


def test_ytd_formula_after_the_first_quarter() -> None:
    got = revenue_ttm(fact("Revenues", D(2026, 1, 1), D(2026, 3, 31), "30"),
                      fact("Revenues", D(2025, 1, 1), D(2025, 12, 31), "100"),
                      fact("Revenues", D(2025, 1, 1), D(2025, 3, 31), "20"))
    assert got[:2] == (Decimal(110), D(2026, 3, 31))


def test_a_restated_year_counts_only_from_its_own_filing() -> None:
    got = revenue_ttm(fact("Revenues", D(2026, 1, 1), D(2026, 6, 30), "70"),
                      fact("Revenues", D(2025, 1, 1), D(2025, 12, 31), "100", "10-K"),
                      fact("Revenues", D(2025, 1, 1), D(2025, 12, 31), "90", "10-K/A", dt.datetime(2026, 9, 1, tzinfo=UTC)),
                      fact("Revenues", D(2025, 1, 1), D(2025, 12, 31), "50", "late", dt.datetime(2026, 10, 9, tzinfo=UTC)),
                      fact("Revenues", D(2025, 1, 1), D(2025, 6, 30), "40"))
    assert got[0] == Decimal(120)  # 70 + 90 - 40: the September amendment, never the October 9 filing


def test_the_revenue_tag_with_the_newest_twelve_months_wins() -> None:
    s = store(fact("Revenues", D(2025, 1, 1), D(2025, 12, 31), "100"),
              fact(RFC, D(2026, 1, 1), D(2026, 6, 30), "70"), fact(RFC, D(2025, 1, 1), D(2025, 12, 31), "100"),
              fact(RFC, D(2025, 1, 1), D(2025, 6, 30), "50"))
    f = figures(s)["revenue_ttm"]
    assert (f.filing, f.period_end) == (Decimal(120), D(2026, 6, 30)) and f.source.startswith(RFC)


# ------------------------------------------------------------------ point in time and flags
def test_a_filing_accepted_at_the_report_moment_counts_and_one_microsecond_later_does_not() -> None:
    s = store(fact(SHARES, None, D(2026, 8, 10), "100", "on-time", AS_OF, "shares"),
              fact(SHARES, None, D(2026, 9, 10), "200", "late", AS_OF + dt.timedelta(microseconds=1), "shares"))
    assert figures(s)["shares"].filing == Decimal(100)


def test_a_naive_report_time_is_refused() -> None:
    with pytest.raises(ValueError):
        rc.check({}, store(), CIK, AS_OF.replace(tzinfo=None))
    with pytest.raises(ValueError):
        rc.financing([], AS_OF.replace(tzinfo=None))


def test_a_difference_is_flagged_only_over_the_limit() -> None:
    s = store(fact(SHARES, None, D(2026, 8, 10), "1000", unit="shares"))
    at_limit = figures(s, {"market_snapshot": {"shares_basic": 1050}})["shares"]
    over = figures(s, {"market_snapshot": {"shares_basic": 1051}})["shares"]
    assert (at_limit.diff_pct, at_limit.flagged) == (Decimal("5.0"), False)
    assert (over.diff_pct, over.flagged) == (Decimal("5.1"), True)


def test_financing_window_edges_and_8k_items() -> None:
    def filing(form: str, day: dt.date, accepted: dt.datetime | None, items: tuple[str, ...] = ()) -> Filing:
        return Filing(f"{form}-{day}", form, day, accepted, items)

    start = AS_OF - dt.timedelta(days=365)
    found = rc.financing([
        filing("424B5", D(2026, 10, 8), AS_OF),  # public at the report moment: counts
        filing("424B5", D(2025, 10, 8), start),  # exactly 365 days before: counts
        filing("424B5", D(2025, 10, 7), start - dt.timedelta(seconds=1)),  # just outside
        filing("424B5", D(2026, 10, 7), None),  # no acceptance time: public only from Oct 8, 04:00 UTC (after the report)
        filing("8-K/A", D(2026, 5, 1), None, ("3.02",)),  # an amended unregistered sale counts
        filing("8-K", D(2026, 5, 2), None, ("3.020",)),  # items match whole, not by prefix
    ], AS_OF)
    assert [(f.form, f.filed) for f in found] == [("424B5", D(2026, 10, 8)), ("424B5", D(2025, 10, 8)),
                                                  ("8-K/A", D(2026, 5, 1))]
