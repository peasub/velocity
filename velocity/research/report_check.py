"""The reports' company numbers checked against SEC filings, point in time (S06-P08; Ellis, financial analyst).

A BOT DATA report states shares, cash, debt and revenue. This module reads what the company's filings showed at the
moment the report was generated (``FundamentalsStore.fact_history`` with ``as_of``), so a filing made after the report
can never count against it. Nothing here changes a report or feeds a decision: the result is a research note.

- **shares:** the cover-page count (``dei:EntityCommonStockSharesOutstanding``), else the balance-sheet count;
- **cash:** cash and equivalents plus one short-term investment line at the same balance-sheet date (the reports' field
  is ``cash_and_investments``);
- **revenue_ttm:** the last twelve months: a fiscal year, else this year to date plus the prior fiscal year minus the
  prior year to date, else four quarters in a row. Built per revenue tag, and across the tags when they agree on every
  period they share (a company that switched tags; INFERRED);
- **debt:** the debt lines tagged at the balance-sheet date. Companies tag debt in many ways, so this one is INFERRED
  and never flagged.

A figure is shown but not compared (its ``caveat``) when the newest filing gives one date several values (two share
classes), or when its twelve months end before the newest period the filings reach (an older year after a tag
switch). When the report has no number, ``report_note`` says why: missing, null, or text where the contract wants a
JSON number (Juno's S06-P08 review, should-fix 3, 6 and 7).

``financing`` lists financing filings in the year before a report by kind (``financing_kind``). ``latest_periodic``
picks the newest original 10-K, 10-Q, 20-F or 40-F public before the report. ``dilution_language`` reads a main
document's text for going-concern, convertible, warrant and ATM language, and sets it beside what the report says
(must-fix 2), including when the report's words deny it ("No current ATM…": "report says none", Juno's round-2 review,
R2-1). A 40-F's main document is only a wrapper, so the script does not read one: its row is "not checked" (finding 2).
A match on either side is text to read, not a finding until a person has read it.
"""

from __future__ import annotations

import datetime as dt
import html
import json
import re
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

# Financing filings by kind, read from the form in a company's EDGAR index (Juno's S06-P08 review, should-fix 5). A form
# never says how much was raised: these count filings, not money, and a person reads the filing.
# - registration: registers securities for a later sale (a shelf, an IPO, a follow-on; S-11 for a REIT, N-2 for a
#   business development company or closed-end fund). Capacity; no cash by itself.
# - sale: a prospectus for a sale under a registration (424B1, 424B2, 424B4, 424B5, 424B8; an ATM sale or a shelf
#   takedown is usually a 424B5, and a 424B2 can be a debt takedown), a Form D notice of an exempt sale, or an 8-K with
#   item 3.02 (an unregistered sale of equity).
# - resale or supplement: a 424B3 or 424B7. Often a resale by holders, which adds to the float but raises nothing for
#   the company, or the supplement a resale registration refiles after each 10-Q; so not a "sale" (Juno's round-2
#   review, finding 5).
# - debt: an 8-K with item 2.03 (a new direct financial obligation: a loan, notes, convertible notes).
# - 6-K: a foreign issuer's current report. Its form does not say whether it reports a sale, so it is listed to read.
# Not counted: S-8 (employee plans), S-4 and F-4 (shares for a merger), POS AM (it can also deregister unsold
# securities), S-3D and F-3D (dividend reinvestment), D/A (it updates an earlier notice), 425 (merger news), and an 8-K
# with item 1.01 alone: a material agreement can be an equity distribution (ATM) agreement, but just as well a lease, a
# supply contract or a merger, so the form cannot say. The ATM agreement shows in the sale filings that use it and in
# the filing text's ATM language (``dilution_language``).
REGISTRATION_FORMS = frozenset({"S-1", "S-1/A", "S-1MEF", "S-3", "S-3/A", "S-3ASR", "S-3MEF", "S-11", "S-11/A",
                                "S-11MEF", "N-2", "N-2/A", "N-2ASR", "N-2MEF", "F-1", "F-1/A", "F-1MEF", "F-3", "F-3/A",
                                "F-3ASR", "F-3MEF", "F-10", "F-10/A"})
SALE_FORMS = frozenset({"424B1", "424B2", "424B4", "424B5", "424B8", "D"})
RESALE_FORMS = frozenset({"424B3", "424B7"})
SALE_ITEMS = ("3.02",)
DEBT_ITEMS = ("2.03",)
FINANCING_FORMS = REGISTRATION_FORMS | SALE_FORMS | RESALE_FORMS
# what ``financing`` lists unless asked for "6-K" too
FINANCING_KINDS = ("sale", "resale or supplement", "registration", "debt")
ALL_KINDS = FINANCING_KINDS + ("6-K",)

# Differences worth a second look in the note (judgment for a research note, not a trading setting).
FLAG_PCT = {"shares": Decimal(5), "cash": Decimal(15), "revenue_ttm": Decimal(10)}
# A filing figure whose period ended longer ago than this before the report is stale (a concept the company stopped
# using, such as PACB's "Revenues" last tagged for 2017) and is not compared.
MAX_AGE_DAYS = 400


class Facts(Protocol):
    def fact_history(self, cik: int, concept: str, as_of: dt.datetime, unit: str | None = None) -> list[Row]: ...

    def fact_values(self, cik: int, concept: str, as_of: dt.datetime, unit: str | None,
                    period_start: dt.date | None, period_end: dt.date) -> list[Decimal]: ...


@dataclass(frozen=True)
class Figure:
    name: str  # shares, cash, revenue_ttm, debt
    report: Decimal | None
    filing: Decimal | None
    period_end: dt.date | None  # the filing figure's balance-sheet date or period end
    source: str  # the concepts and accessions behind the filing figure
    label: str  # PROVEN (read from tagged filings) or INFERRED (debt; revenue merged across two tags)
    report_note: str = ""  # why the report has no number: "missing", "null", 'text "140"' or "not a number (…)"
    caveat: str = ""  # why the two are not compared: "several values on one date …", "older period …"

    @property
    def diff_pct(self) -> Decimal | None:
        """How far the report is from the filing, in percent of the filing figure; None when not comparable."""
        if self.caveat or self.report is None or self.filing is None or self.filing == 0:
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


def merge(histories: Sequence[Sequence[Row]]) -> tuple[list[Row], int] | None:
    """One flow history from several tags, with the number of periods they share; or None.

    Only when at least two tags have periods, they share at least one period, and they agree on every period they
    share: a company that switches revenue tags usually tags the comparative period under the new tag too (Juno's
    S06-P08 review, should-fix 3). A shared period keeps the first tag's row. Two tags that agree where they overlap may
    still differ elsewhere (one may include other income), so a figure built from the merge is INFERRED."""
    periods: dict[tuple[dt.date, dt.date], Row] = {}
    shared = tags = 0
    for rows in histories:
        durations = {(r[0], r[1]): r for r in rows if r[0] is not None}  # one row per period within a tag
        tags += bool(durations)
        for period, r in durations.items():
            if period not in periods:
                periods[period] = r
            elif periods[period][2] != r[2]:
                return None
            else:
                shared += 1
    if tags < 2 or shared == 0:
        return None
    return sorted(periods.values(), key=lambda r: (r[1], r[0])), shared


def _recent(end: dt.date, as_of: dt.datetime) -> bool:
    """Whether a period that ended on ``end`` is recent at ``as_of``, which is UTC (``check`` converts it, so one
    instant written in New York time gives the same answer: Juno's S06-P08 review, note 9)."""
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


def _plain(value: Decimal) -> str:
    return f"{value.normalize():f}"


def _several(store: Facts, cik: int, concept: str, row: Row, as_of: dt.datetime, unit: str) -> str:
    """A caveat when the newest filing gives ``row``'s date several values (two share classes), else ""."""
    values = store.fact_values(cik, concept, as_of, unit, row[0], row[1])
    if len(values) < 2:
        return ""
    return f"several values on one date ({concept}: {', '.join(_plain(v) for v in values)})"


def report_number(data: dict[str, Any], section: str, key: str) -> tuple[Decimal | None, str]:
    """The report's number, or None and why: "missing", "null", 'text "140"' or "not a number (…)". The contract's
    numbers are JSON numbers, so "140" written as text is not read as 140 (``botdata.number``; finding 8)."""
    part = bd.section(data, section)
    if key not in part:
        return None, "missing"
    value = part[key]
    if value is None:
        return None, "null"
    found = bd.number(value)
    if found is not None:
        return found, ""
    if isinstance(value, str):
        return None, "text " + json.dumps(value[:40], ensure_ascii=False)
    return None, f"not a number ({type(value).__name__})"


def check(data: dict[str, Any], store: Facts, cik: int, as_of: dt.datetime) -> list[Figure]:
    """The report's shares, cash, revenue and debt next to what the filings showed at ``as_of``."""
    as_of = as_utc(as_of, "as_of")
    figures = []
    reported, note = report_number(data, "market_snapshot", "shares_basic")
    shares = _first(store, cik, SHARES, as_of, "shares")
    if shares is None:
        figures.append(Figure("shares", reported, None, None, "no tagged share count", "PROVEN", note))
    else:
        concept, row = shares
        caveat = _several(store, cik, concept, row, as_of, "shares")
        figures.append(Figure("shares", reported, None if caveat else row[2], row[1], f"{concept} {row[4]}", "PROVEN",
                              note, caveat))
    reported, note = report_number(data, "market_snapshot", "cash_and_investments")
    cash = _first(store, cik, CASH, as_of, "USD")
    day = cash[1][1] if cash else None
    if cash:
        caveats = [_several(store, cik, cash[0], cash[1], as_of, "USD")]
        total, parts = cash[1][2], [f"{cash[0]} {cash[1][4]}"]
        for concept in INVESTMENTS:
            row = _at(store, cik, concept, as_of, day)
            if row is not None:
                caveats.append(_several(store, cik, concept, row, as_of, "USD"))
                total += row[2]
                parts.append(f"{concept} {row[4]}")
                break
        caveat = "; ".join(c for c in caveats if c)
        figures.append(Figure("cash", reported, None if caveat else total, day, " + ".join(parts), "PROVEN", note,
                              caveat))
        debt_rows = []
        whole = _at(store, cik, DEBT_TOTAL, as_of, day)
        if whole is not None:
            debt_rows.append((DEBT_TOTAL, whole))
        else:
            debt_rows += [(c, r) for c in DEBT_PARTS if (r := _at(store, cik, c, as_of, day)) is not None]
        debt_rows += [(c, r) for c in DEBT_OTHER if (r := _at(store, cik, c, as_of, day)) is not None]
        reported_debt, debt_note = report_number(data, "market_snapshot", "debt")
        figures.append(Figure("debt", reported_debt,
                              sum((r[2] for _, r in debt_rows), Decimal(0)) if debt_rows else None,
                              day if debt_rows else None,
                              " + ".join(f"{c} {r[4]}" for c, r in debt_rows) or "no debt line tagged at that date",
                              "INFERRED", debt_note))
    else:
        figures.append(Figure("cash", reported, None, None, "no recent tagged cash", "PROVEN", note))
    figures.append(_revenue(data, store, cik, as_of, day))
    return figures


def _revenue(data: dict[str, Any], store: Facts, cik: int, as_of: dt.datetime, cash_day: dt.date | None) -> Figure:
    """Twelve months of revenue: the candidate with the newest end wins, and on one end a single tag (PROVEN) wins over
    the merge (INFERRED). It is not compared when it ends before the newest revenue period or balance-sheet date the
    filings reach: an older year after a tag switch must never be flagged (Juno's S06-P08 review, should-fix 3)."""
    reported, note = report_number(data, "fundamentals", "revenue_ttm")
    histories = {c: store.fact_history(cik, c, as_of, "USD") for c in REVENUE}
    candidates = [(c, t, "PROVEN") for c, rows in histories.items()
                  if (t := ttm(rows)) is not None and _recent(t[1], as_of)]
    merged = merge(list(histories.values()))
    if merged is not None and (t := ttm(merged[0])) is not None and _recent(t[1], as_of):
        candidates.append((f"{' and '.join(REVENUE)} merged (they agree on {merged[1]} shared period"
                           f"{'s' * (merged[1] != 1)})", t, "INFERRED"))
    if not candidates:
        return Figure("revenue_ttm", reported, None, None, "no recent twelve months tagged", "PROVEN", note)
    name, (value, end, accessions), label = max(candidates, key=lambda c: (c[1][1], c[2] == "PROVEN"))
    reach = [r[1] for rows in histories.values() for r in rows if r[0] is not None]
    newest = max(reach + ([cash_day] if cash_day else []))
    caveat = f"older period (the filings reach {newest})" if end < newest else ""
    return Figure("revenue_ttm", reported, value, end, f"{name} {accessions}", label, note, caveat)


# --------------------------------------------------------------------------- financing filings


def financing_kind(filing: Any) -> str | None:
    """"sale", "resale or supplement", "registration", "debt" or "6-K" for a financing filing (see
    ``REGISTRATION_FORMS``), else None. An 8-K's items match whole: "3.020" is not item 3.02. An 8-K with items 3.02 and
    2.03 is a sale."""
    form = filing.form
    if form in SALE_FORMS:
        return "sale"
    if form in RESALE_FORMS:
        return "resale or supplement"
    if form in REGISTRATION_FORMS:
        return "registration"
    if form.startswith("8-K"):
        if any(item in filing.items for item in SALE_ITEMS):
            return "sale"
        if any(item in filing.items for item in DEBT_ITEMS):
            return "debt"
    if form in ("6-K", "6-K/A"):
        return "6-K"
    return None


def financing(filings: Iterable[Any], as_of: dt.datetime, days: int = 365,
              kinds: Sequence[str] = FINANCING_KINDS) -> list[Any]:
    """Financing filings of ``kinds`` in the ``days`` before ``as_of``, only those public by then, in the order
    given."""
    as_of = as_utc(as_of, "as_of")
    since = as_of - dt.timedelta(days=days)
    return [f for f in filings if financing_kind(f) in kinds and since <= known_at(f.filed, f.accepted) <= as_of]


# --------------------------------------------------------------------------- dilution language in the filing text

# Original annual and quarterly reports. An amendment (10-K/A) often holds only part of the report, such as Part III.
PERIODIC_FORMS = frozenset({"10-K", "10-KT", "10-Q", "10-QT", "20-F", "40-F"})
# Reports whose main document is a wrapper: a 40-F's annual information form, MD&A and statements are exhibits, which
# are not read, so its language is "not checked" rather than "neither" (Juno's S06-P08 round-2 review, finding 2).
EXHIBIT_FORMS = frozenset({"40-F"})
_INSTRUMENT = r"(?:notes?|debentures?|bonds?|debt|loans?|preferred)\b"
# The words to find. A match is text for a person to read, not a finding until it has been read: a filing can say
# that substantial doubt was alleviated or does not exist, or that no warrants are left.
LANGUAGE = {
    # ASC 205-40's phrase: "substantial doubt about the Company's ability to continue as a going concern"
    "going_concern": re.compile(r"substantial\s+doubt.{0,300}?going[-\s]concern|going[-\s]concern.{0,300}?substantial"
                                r"\s+doubt", re.I | re.S),
    # up to three words between: "convertible senior secured notes", "exchangeable senior notes", "convertible loan"
    "convertibles": re.compile(r"\b(?:convertible|exchangeable)\s+(?:[\w-]+\s+){0,3}?" + _INSTRUMENT, re.I),
    # not the verb in "represent(s) and warrant(s)"
    "warrants": re.compile(r"(?<!represents and )(?<!represent and )\b(?:pre-funded\s+)?warrants?\b", re.I),
    "atm": re.compile(r"\bat[-\s]the[-\s]market\b(?!\s+(?:price|value|rate))|\bATM\s+(?:program|offering|facility|"
                      r"agreement|sales?)\b|equity\s+distribution\s+agreement|open\s+market\s+sale\s+agreement|"
                      r"(?:at\s+market\s+issuance|controlled\s+equity\s+offering)\s+sales\s+agreement", re.I),
}
# Where a report says each one (``capital_structure``); a report that says it elsewhere is found by its text.
REPORT_FIELDS = {"going_concern": None, "convertibles": "convertibles", "warrants": "warrants_options_rsus",
                 "atm": "atm_shelf"}
REPORT_LANGUAGE = {**LANGUAGE, "going_concern": re.compile(r"going[-\s]concern|substantial\s+doubt", re.I)}
# The term inside the report's own field: for the denial check, and to mark a field that never names its term (Juno's
# round-3 review, S2). Looser than the filing's patterns, because the field is already about the term ("No active ATM
# was used…"). Going concern has no field (``REPORT_FIELDS``), so it is not here: the report's text is read for it
# with ``REPORT_LANGUAGE`` (S6).
REPORT_TERMS = {
    "convertibles": re.compile(r"\b(?:convertibles?|exchangeables?)\b", re.I),
    "warrants": re.compile(r"\bwarrants?\b", re.I),
    "atm": re.compile(r"\bATMs?\b|\bat[-\s]the[-\s]market\b|equity\s+distribution|sales\s+agreement", re.I),
}
# When the report's words deny a term (Juno's S06-P08 round-2 review, R2-1): its field starts with a denial ("No current
# ATM…", "None", "Not relied upon…", "n/a"), or a denial word stands within NEAR_WORDS words of the term in the same
# clause ("…no unverified ATM capacity…", "No going-concern doubt is disclosed", "Warrants: none"). The rule leans
# towards "says none" on purpose. Such a row reads "filing only (report says none)" and is read by a person, while a
# denial read as a mention ("both") would hide the very case the check exists to find.
NEAR_WORDS = 4
# How far on each side of a term ``_denied`` looks, in characters: four words fit in far fewer, and a filing's text is
# long (the filing side is counted too: Juno's round-3 review, S5).
REACH = 400
_STARTS_DENIAL = re.compile(r"[\s\[{\"']*(?:(?:no|none|not|nil|nothing|false)\b|n/a\b)", re.I)
_DENIAL_WORD = re.compile(r"\b(?:no|not|none|nil|never|without)\b|\bn/a\b", re.I)
_CLAUSE_END = re.compile(r"[.;!?|](?=\s|$)")  # "$7.90M" and "S-3/ATM" do not end a clause; the report's " | " does


@dataclass(frozen=True)
class Language:
    term: str  # going_concern, convertibles, warrants, atm
    filing_hits: int  # matches in the filing's main document
    filing_snippet: str  # the first match with some words around it, or ""
    report_text: str  # what the report says of it: its field whole, a snippet of its text, or "" for nothing
    where: str  # the report field it came from, "report text", or ""
    report_says_none: bool = False  # the report's words deny it ("No current ATM…", "None"): see NEAR_WORDS
    report_mentions: int = 0  # how often those words name the term (``REPORT_TERMS`` in a field, else in its text)
    report_denials: int = 0  # how many of those mentions read as denials (``_denied``)
    filing_denials: int = 0  # how many of the filing's matches have a denial word near them: a hint, never a status

    @property
    def status(self) -> str:
        """Text to read, not a finding until read:
        - "both": the filing's main document matches and the report says something about the term;
        - "filing only": the filing matches and the report says nothing;
        - "filing only (report says none)": the filing matches and the report's words deny it, the case this check
          exists to find (or the report's "no" is about something else: read both);
        - "report only", "neither", or "neither (report says none)".
        "both" and "report only" add "(field does not name it)" when the report's words are its field for the term
        and never name the term: a field covers several subjects ("Options 4.1M and RSUs 1.2M outstanding." for
        warrants), but it can also describe a program another way (CODX's common sales "through Maxim"). Marked to
        read, never downgraded (Juno's round-3 review, S2).
        A filing match can itself be boilerplate or a denial ("concluded that substantial doubt does not exist")."""
        filing = self.filing_hits > 0
        if self.report_says_none:
            return ("filing only" if filing else "neither") + " (report says none)"
        status = {(True, True): "both", (True, False): "filing only", (False, True): "report only",
                  (False, False): "neither"}[(filing, bool(self.report_text))]
        unnamed = self.where.startswith("capital_structure.") and self.report_mentions == 0
        return status + " (field does not name it)" * unnamed


def latest_periodic(filings: Iterable[Any], as_of: dt.datetime) -> Any | None:
    """The newest original 10-K, 10-Q, 20-F or 40-F public at ``as_of`` (its acceptance time, else the next New York
    day). Newest by that time, never by accession number: an accession's prefix is the filing agent's, so a later
    filing can have a smaller one (ARRY's 10-K 0001820721-26-000008, its later 10-Q 0001628280-26-053517)."""
    as_of = as_utc(as_of, "as_of")
    public = [f for f in filings if f.form in PERIODIC_FORMS and known_at(f.filed, f.accepted) <= as_of]
    return max(public, key=lambda f: (known_at(f.filed, f.accepted), f.accession)) if public else None


def filing_text(document: str) -> str:
    """A filing's HTML as plain text: no hidden inline-XBRL header, scripts, styles or tags; entities decoded; one
    space between words."""
    text = re.sub(r"(?is)<(script|style|ix:header)\b.*?</\1\s*>", " ", document)
    text = re.sub(r"(?s)<[^>]*>", " ", text)
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


def _snippet(text: str, match: re.Match[str], width: int = 100) -> str:
    start, end = max(0, match.start() - width), min(len(text), match.end() + width)
    return ("..." if start else "") + text[start:end].strip() + ("..." if end < len(text) else "")


def _strings(value: Any) -> list[str]:
    """Every text value in a report, its keys left out (so a key such as "warrants_options_rsus" never matches)."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [s for v in value.values() for s in _strings(v)]
    if isinstance(value, list):
        return [s for v in value for s in _strings(v)]
    return []


def _said(value: Any) -> str:
    """A report field as text, or "" when it says nothing (null, blank, an empty list or object)."""
    if isinstance(value, str):
        return value.strip()
    if value is None or value == [] or value == {}:
        return ""
    return json.dumps(value, ensure_ascii=False)


def _denied(text: str, start: int, end: int) -> bool:
    """Whether a denial word stands within ``NEAR_WORDS`` words of ``text[start:end]``, in the same clause (looking at
    most ``REACH`` characters each way)."""
    before = _CLAUSE_END.split(text[max(0, start - REACH):start])[-1].split()[-NEAR_WORDS:]
    after = _CLAUSE_END.split(text[end:end + REACH])[0].split()[:NEAR_WORDS]
    return any(_DENIAL_WORD.search(word) for word in before + after)


def _field_says_none(value: Any, said: str, denials: int) -> bool:
    """Whether a report field denies its term: ``false`` or a zero, text with no letter or digit ("—"), text that
    starts with a denial, or a denial near the term (``denials`` of its mentions read as one)."""
    if value is False or bd.number(value) == 0 or not re.search(r"[^\W_]", said):
        return True
    return bool(_STARTS_DENIAL.match(said)) or denials > 0


def _report_says(term: str, capital: dict[str, Any], report_text: str) -> tuple[str, str, bool, int, int]:
    """What the report says of ``term``: (its words, where, whether they deny it, how often they name it, how many of
    those mentions read as denials). Its ``capital_structure`` field first, whole; else its text, where one denied
    mention is enough for "says none", and the words shown are that denial."""
    field = REPORT_FIELDS[term]
    if field and (said := _said(capital.get(field))):
        named = list(REPORT_TERMS[term].finditer(said))
        denials = sum(_denied(said, m.start(), m.end()) for m in named)
        return (said, f"capital_structure.{field}", _field_says_none(capital.get(field), said, denials), len(named),
                denials)
    mentions = list(REPORT_LANGUAGE[term].finditer(report_text))
    if not mentions:
        return "", "", False, 0, 0
    denied = [m for m in mentions if _denied(report_text, m.start(), m.end())]
    return _snippet(report_text, (denied or mentions)[0]), "report text", bool(denied), len(mentions), len(denied)


def dilution_language(text: str, data: dict[str, Any]) -> list[Language]:
    """Going-concern, convertible, warrant and ATM language in a filing's plain text (``filing_text``), beside what the
    report says: its ``capital_structure`` field, else its mentions anywhere in the report's text; whether the
    report's words deny it (R2-1); and how many of the filing's matches have a denial word near them, by the same rule
    ("has no warrants outstanding": Juno's round-3 review, S5). That count is a hint to read, and changes no status."""
    capital = bd.section(data, "capital_structure")
    report_text = " | ".join(_strings(data))
    out = []
    for term, pattern in LANGUAGE.items():
        hits = list(pattern.finditer(text))
        said, where, says_none, mentions, denials = _report_says(term, capital, report_text)
        out.append(Language(term, len(hits), _snippet(text, hits[0]) if hits else "", said, where, says_none,
                            mentions, denials, sum(_denied(text, m.start(), m.end()) for m in hits)))
    return out
