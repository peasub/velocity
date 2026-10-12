"""The reports' company numbers checked against SEC filings, point in time (S06-P08; Ellis, financial analyst).

A BOT DATA report states shares, cash, debt and revenue. This module reads what the company's filings showed at the
moment the report was generated (``FundamentalsStore.fact_history`` with ``as_of``), so a filing made after the report
can never count against it. Nothing here changes a report or feeds a decision: the result is a research note.

- **shares:** the cover-page count (``dei:EntityCommonStockSharesOutstanding``), else the balance-sheet count;
- **cash:** cash and equivalents plus one short-term investment line at the same balance-sheet date (the reports' field
  is ``cash_and_investments``);
- **revenue_ttm:** the last twelve months: a fiscal year, else this year to date plus the prior fiscal year minus the
  prior year to date, else four quarters in a row;
- **debt:** the debt lines tagged at the balance-sheet date. Companies tag debt in many ways, so this one is INFERRED
  and never flagged.

``financing`` lists the filings that raise or register money in the year before a report: registration statements,
prospectus supplements (an ATM program files 424B5s) and 8-K item 3.02 (unregistered sales of equity).
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Iterable, Protocol, Sequence

from velocity.data.bars import as_utc
from velocity.data.sources.sec import known_at
from velocity.research import botdata as bd

Row = tuple  # (period_start, period_end, value, form, accession, known_at), as FundamentalsStore.fact_history gives it

SHARES = ("EntityCommonStockSharesOutstanding", "CommonStockSharesOutstanding")
CASH = ("CashAndCashEquivalentsAtCarryingValue", "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents")
INVESTMENTS = ("ShortTermInvestments", "OtherShortTermInvestments", "MarketableSecuritiesCurrent",
               "AvailableForSaleSecuritiesDebtSecuritiesCurrent")
REVENUE = ("Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax")
DEBT_TOTAL = "LongTermDebt"
DEBT_PARTS = ("LongTermDebtCurrent", "LongTermDebtNoncurrent")
DEBT_OTHER = ("ShortTermBorrowings", "LineOfCredit", "ConvertibleNotesPayable", "ConvertibleNotesPayableCurrent",
              "NotesPayable")
FINANCING_FORMS = frozenset({"S-1", "S-1/A", "S-3", "S-3/A", "S-3ASR", "F-1", "F-1/A", "F-3", "F-3/A", "424B2", "424B3",
                             "424B4", "424B5", "424B7"})
# Differences worth a second look in the note (judgment for a research note, not a trading setting).
FLAG_PCT = {"shares": Decimal(5), "cash": Decimal(15), "revenue_ttm": Decimal(10)}
# A filing figure whose period ended longer ago than this before the report is stale (a concept the company stopped
# using, such as PACB's "Revenues" last tagged for 2017) and is not compared.
MAX_AGE_DAYS = 400


class Facts(Protocol):
    def fact_history(self, cik: int, concept: str, as_of: dt.datetime, unit: str | None = None) -> list[Row]: ...


@dataclass(frozen=True)
class Figure:
    name: str  # shares, cash, revenue_ttm, debt
    report: Decimal | None
    filing: Decimal | None
    period_end: dt.date | None  # the filing figure's balance-sheet date or period end
    source: str  # the concepts and accessions behind the filing figure
    label: str  # PROVEN (read from tagged filings) or INFERRED (debt)

    @property
    def diff_pct(self) -> Decimal | None:
        """How far the report is from the filing, in percent of the filing figure."""
        if self.report is None or self.filing is None or self.filing == 0:
            return None
        return ((self.report - self.filing) / abs(self.filing) * 100).quantize(Decimal("0.1"))

    @property
    def flagged(self) -> bool:
        limit = FLAG_PCT.get(self.name)
        return limit is not None and self.diff_pct is not None and abs(self.diff_pct) > limit


def _days(row: Row) -> int:
    return (row[1] - row[0]).days + 1


def latest_instant(rows: Iterable[Row]) -> Row | None:
    """The newest balance-sheet value (no period start)."""
    instants = [r for r in rows if r[0] is None]
    return max(instants, key=lambda r: r[1]) if instants else None


def ttm(rows: Sequence[Row]) -> tuple[Decimal, dt.date, str] | None:
    """Twelve months of a flow ending at its newest period end: (value, period end, accessions), or None."""
    durations = [r for r in rows if r[0] is not None]
    if not durations:
        return None
    end = max(r[1] for r in durations)
    at_end = [r for r in durations if r[1] == end]
    year = [r for r in at_end if 350 <= _days(r) <= 380]
    if year:
        return year[0][2], end, year[0][4]
    ytd = max(at_end, key=_days)
    if _days(ytd) < 350:
        prior_fy = [r for r in durations if 350 <= _days(r) <= 380
                    and abs((ytd[0] - dt.timedelta(days=1) - r[1]).days) <= 7]
        prior_ytd = [r for r in durations if abs(_days(r) - _days(ytd)) <= 10 and abs((end - r[1]).days - 365) <= 10]
        if prior_fy and prior_ytd:
            fy, py = prior_fy[-1], prior_ytd[-1]
            return ytd[2] + fy[2] - py[2], end, f"{ytd[4]} + {fy[4]} - {py[4]}"
    quarters, until = [], end
    for _ in range(4):
        found = [r for r in durations if 80 <= _days(r) <= 100 and abs((until - r[1]).days) <= 7]
        if not found:
            return None
        quarters.append(found[-1])
        until = found[-1][0] - dt.timedelta(days=1)
    return sum((q[2] for q in quarters), Decimal(0)), end, " + ".join(q[4] for q in quarters)


def _recent(end: dt.date, as_of: dt.datetime) -> bool:
    return (as_of.date() - end).days <= MAX_AGE_DAYS


def _first(store: Facts, cik: int, concepts: Sequence[str], as_of: dt.datetime, unit: str) -> tuple[str, Row] | None:
    """The newest recent balance among ``concepts``; on the same date the earlier concept in the list wins. (UMAC tags
    its June cash only with restricted cash included, so the plain cash tag's March balance must not win.)"""
    found = [(concept, row) for concept in concepts
             if (row := latest_instant(store.fact_history(cik, concept, as_of, unit))) is not None
             and _recent(row[1], as_of)]
    return max(found, key=lambda cr: (cr[1][1], -concepts.index(cr[0]))) if found else None


def _at(store: Facts, cik: int, concept: str, as_of: dt.datetime, day: dt.date) -> Row | None:
    return next((r for r in store.fact_history(cik, concept, as_of, "USD") if r[0] is None and r[1] == day), None)


def _report_number(data: dict[str, Any], section: str, key: str) -> Decimal | None:
    return bd.number(bd.section(data, section).get(key))


def check(data: dict[str, Any], store: Facts, cik: int, as_of: dt.datetime) -> list[Figure]:
    """The report's shares, cash, revenue and debt next to what the filings showed at ``as_of``."""
    figures = []
    shares = _first(store, cik, SHARES, as_of, "shares")
    figures.append(Figure("shares", _report_number(data, "market_snapshot", "shares_basic"),
                          shares[1][2] if shares else None, shares[1][1] if shares else None,
                          f"{shares[0]} {shares[1][4]}" if shares else "no tagged share count", "PROVEN"))
    cash = _first(store, cik, CASH, as_of, "USD")
    if cash:
        day, total, parts = cash[1][1], cash[1][2], [f"{cash[0]} {cash[1][4]}"]
        for concept in INVESTMENTS:
            row = _at(store, cik, concept, as_of, day)
            if row is not None:
                total += row[2]
                parts.append(f"{concept} {row[4]}")
                break
        figures.append(Figure("cash", _report_number(data, "market_snapshot", "cash_and_investments"), total, day,
                              " + ".join(parts), "PROVEN"))
        debt_rows = []
        whole = _at(store, cik, DEBT_TOTAL, as_of, day)
        if whole is not None:
            debt_rows.append((DEBT_TOTAL, whole))
        else:
            debt_rows += [(c, r) for c in DEBT_PARTS if (r := _at(store, cik, c, as_of, day)) is not None]
        debt_rows += [(c, r) for c in DEBT_OTHER if (r := _at(store, cik, c, as_of, day)) is not None]
        figures.append(Figure("debt", _report_number(data, "market_snapshot", "debt"),
                              sum((r[2] for _, r in debt_rows), Decimal(0)) if debt_rows else None,
                              day if debt_rows else None,
                              " + ".join(f"{c} {r[4]}" for c, r in debt_rows) or "no debt line tagged at that date",
                              "INFERRED"))
    else:
        figures.append(Figure("cash", _report_number(data, "market_snapshot", "cash_and_investments"), None, None,
                              "no recent tagged cash", "PROVEN"))
    revenue = [(c, t) for c in REVENUE if (t := ttm(store.fact_history(cik, c, as_of, "USD"))) is not None
               and _recent(t[1], as_of)]
    best = max(revenue, key=lambda ct: ct[1][1]) if revenue else None
    figures.append(Figure("revenue_ttm", _report_number(data, "fundamentals", "revenue_ttm"),
                          best[1][0] if best else None, best[1][1] if best else None,
                          f"{best[0]} {best[1][2]}" if best else "no recent twelve months tagged", "PROVEN"))
    return figures


def financing(filings: Iterable[Any], as_of: dt.datetime, days: int = 365) -> list[Any]:
    """Filings that raise or register money in the ``days`` before ``as_of`` (only those public by then)."""
    as_of = as_utc(as_of, "as_of")
    since = as_of - dt.timedelta(days=days)
    return [f for f in filings if (f.form in FINANCING_FORMS or (f.form.startswith("8-K") and "3.02" in f.items))
            and since <= known_at(f.filed, f.accepted) <= as_of]
