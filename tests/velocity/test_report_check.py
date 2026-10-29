"""S06-P08: the reports' company numbers against SEC filings, point in time (Ellis)."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal

from velocity.data.fundamentals import FundamentalsStore
from velocity.data.sources.sec import Fact, Filing
from velocity.research import report_check as rc

UTC = dt.timezone.utc
CIK = 1927958
D = dt.date
REPORT_AT = dt.datetime(2026, 10, 8, 1, 25, tzinfo=UTC)


def fact(concept: str, start: dt.date | None, end: dt.date, value: str, accession: str, filed: dt.datetime,
         unit: str = "USD", taxonomy: str = "us-gaap") -> Fact:
    return Fact(CIK, taxonomy, concept, unit, start, end, Decimal(value), "10-Q", None, None, accession, filed)


Q2_FILED = dt.datetime(2026, 8, 13, 20, 5, tzinfo=UTC)
LATE = dt.datetime(2026, 11, 12, 21, 0, tzinfo=UTC)  # after the report: must never count


def store() -> FundamentalsStore:
    """Synthetic facts shaped like AIRO's filings (Juno's S06-P08 review, note 16): AIRO tags its $5.49M overdraft under
    no concept the check reads, so the ShortTermBorrowings line here is made up for the debt sum."""
    s = FundamentalsStore()
    s.add_facts([
        fact("EntityCommonStockSharesOutstanding", None, D(2026, 5, 11), "30000000", "q1", Q2_FILED, "shares", "dei"),
        fact("EntityCommonStockSharesOutstanding", None, D(2026, 8, 10), "31555917", "q2", Q2_FILED, "shares", "dei"),
        fact("EntityCommonStockSharesOutstanding", None, D(2026, 11, 10), "40000000", "q3", LATE, "shares", "dei"),
        fact("CashAndCashEquivalentsAtCarryingValue", None, D(2026, 3, 31), "30000000", "q1", Q2_FILED),  # older: unused
        fact("CashAndCashEquivalentsAtCarryingValue", None, D(2026, 6, 30), "25850000", "q2", Q2_FILED),
        fact("ShortTermInvestments", None, D(2026, 6, 30), "1000000", "q2", Q2_FILED),
        fact("ShortTermInvestments", None, D(2026, 3, 31), "9000000", "q1", Q2_FILED),  # another date: not added
        fact("LongTermDebtCurrent", None, D(2026, 6, 30), "1350000", "q2", Q2_FILED),
        fact("ShortTermBorrowings", None, D(2026, 6, 30), "5490000", "q2", Q2_FILED),
        # revenue: FY2025, H1 2026 and H1 2025 give the last twelve months
        fact("Revenues", D(2025, 1, 1), D(2025, 12, 31), "90900000", "fy25", Q2_FILED),
        fact("Revenues", D(2026, 1, 1), D(2026, 6, 30), "70000000", "q2", Q2_FILED),
        fact("Revenues", D(2025, 1, 1), D(2025, 6, 30), "54257000", "q2", Q2_FILED),
        fact("Revenues", D(2026, 1, 1), D(2026, 9, 30), "99000000", "q3", LATE),  # filed after the report
    ])
    return s


def report(**snapshot: object) -> dict:
    values = {"shares_basic": 31555917, "cash_and_investments": 26850000, "debt": 6840000}
    values.update(snapshot)
    return {"market_snapshot": values, "fundamentals": {"revenue_ttm": 106643000}}


def figures(data: dict) -> dict[str, rc.Figure]:
    return {f.name: f for f in rc.check(data, store(), CIK, REPORT_AT)}


def test_each_number_is_read_as_the_filings_showed_it_when_the_report_was_made() -> None:
    f = figures(report())
    assert (f["shares"].filing, f["shares"].period_end, f["shares"].diff_pct) == (Decimal(31555917), D(2026, 8, 10), 0)
    assert f["cash"].filing == Decimal(26850000) and f["cash"].period_end == D(2026, 6, 30)  # cash + one investment line
    assert "ShortTermInvestments q2" in f["cash"].source
    assert f["revenue_ttm"].filing == Decimal(106643000)  # 70.0M + 90.9M - 54.257M, not the later 9-month figure
    assert f["revenue_ttm"].period_end == D(2026, 6, 30) and "q3" not in f["revenue_ttm"].source
    assert not any(x.flagged for x in f.values())


def test_a_large_difference_is_flagged_but_debt_never_is() -> None:
    f = figures(report(shares_basic=20000000, cash_and_investments=40000000, debt=1))
    assert f["shares"].flagged and f["shares"].diff_pct == Decimal("-36.6")
    assert f["cash"].flagged
    assert f["debt"].filing == Decimal(6840000) and f["debt"].label == "INFERRED" and not f["debt"].flagged


def test_a_missing_report_value_or_filing_gives_no_difference() -> None:
    data = report()
    data["fundamentals"]["revenue_ttm"] = None
    f = {x.name: x for x in rc.check(data, FundamentalsStore(), CIK, REPORT_AT)}
    assert f["shares"].filing is None and f["shares"].diff_pct is None and f["revenue_ttm"].diff_pct is None
    assert f["cash"].source == "no recent tagged cash" and "debt" not in f


def row(start: dt.date | None, end: dt.date, value: str, acc: str = "a") -> tuple:
    return (start, end, Decimal(value), "10-Q", acc, REPORT_AT)


def test_twelve_months_from_a_year_ytd_or_four_quarters() -> None:
    assert rc.ttm([row(D(2025, 1, 1), D(2025, 12, 31), "100")])[:2] == (Decimal(100), D(2025, 12, 31))
    quarters = [row(D(2025, 10, 1), D(2025, 12, 31), "4"), row(D(2026, 1, 1), D(2026, 3, 31), "1"),
                row(D(2026, 4, 1), D(2026, 6, 30), "2"), row(D(2026, 7, 1), D(2026, 9, 30), "3")]
    assert rc.ttm(quarters)[:2] == (Decimal(10), D(2026, 9, 30))
    assert rc.ttm(quarters[1:]) is None  # three quarters are not a year
    assert rc.ttm([row(None, D(2026, 6, 30), "5")]) is None  # a balance is not a flow


def test_financing_filings_in_the_year_before_the_report() -> None:
    def filing(form: str, day: dt.date, items: tuple[str, ...] = ()) -> Filing:
        return Filing(f"{form}-{day}", form, day, None, items)

    found = rc.financing([
        filing("S-3", D(2026, 3, 2)), filing("424B5", D(2026, 9, 1)), filing("8-K", D(2026, 5, 5), ("3.02",)),
        filing("8-K", D(2026, 8, 13), ("2.02",)),  # earnings: not financing
        filing("424B5", D(2025, 9, 1)),  # more than a year before
        filing("S-1", D(2026, 10, 20)),  # after the report
    ], REPORT_AT)
    assert [f.form for f in found] == ["S-3", "424B5", "8-K"]


def test_the_newest_balance_wins_across_tags_and_stale_figures_are_not_compared() -> None:
    """UMAC tags June cash only with restricted cash included; PACB's "Revenues" stops in 2017."""
    s = FundamentalsStore()
    s.add_facts([
        fact("CashAndCashEquivalentsAtCarryingValue", None, D(2026, 3, 31), "100", "q1", Q2_FILED),
        fact("CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents", None, D(2026, 6, 30), "300", "q2", Q2_FILED),
        fact("Revenues", D(2017, 1, 1), D(2017, 12, 31), "93470000", "fy17", Q2_FILED),
    ])
    f = {x.name: x for x in rc.check(report(), s, CIK, REPORT_AT)}
    assert (f["cash"].filing, f["cash"].period_end) == (Decimal(300), D(2026, 6, 30))
    assert f["revenue_ttm"].filing is None and f["revenue_ttm"].source == "no recent twelve months tagged"
