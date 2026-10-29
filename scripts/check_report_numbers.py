#!/usr/bin/env python3
"""Check the active BOT DATA reports' company numbers against SEC filings (S06-P08; Ellis).

    .venv/bin/python scripts/check_report_numbers.py --out docs/research/REPORT_NUMBERS_CHECK_<date>.md
    .venv/bin/python scripts/check_report_numbers.py --runs <run_id> ... --out ...   # the runs a note listed

Reads the BOT DATA archive (~/velocity-data/botdata/archive) and the SEC store (~/velocity-data/fundamentals.duckdb,
read-only); fetches each company's filing list and the main document of its newest 10-K, 10-Q or 20-F public before the
report from SEC EDGAR (free; the contact comes from machine-local settings). A 40-F keeps its content in exhibits, which
are not read, so it is listed as not checked. Writes only the markdown tables it is given with --out: the analysis
around them is written by hand, in a new dated note (a re-run never overwrites an earlier note), and every language
match is text to read, not a finding, until a person has read it and classified the row.
"""

from __future__ import annotations

import argparse
import json
import sys
from decimal import Decimal
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from velocity.data.fundamentals import FundamentalsStore  # noqa: E402
from velocity.data.sources import sec  # noqa: E402
from velocity.research import botdata as bd  # noqa: E402
from velocity.research import report_check as rc  # noqa: E402
from velocity.research.provider import FileResearchProvider  # noqa: E402

DATA = Path.home() / "velocity-data"
TERMS = ("going_concern", "convertibles", "warrants", "atm")


def money(value: Decimal | None) -> str:
    if value is None:
        return "n/a"
    if abs(value) >= 1_000_000:
        return f"${value / 1_000_000:,.2f}M"
    return f"${value:,.0f}"


def cell(f: rc.Figure, shares: bool = False) -> str:
    """"report vs filing at <date> (difference)", with the reason when the report has no number, and the caveat when
    the two are not compared."""
    show = (lambda v: "n/a" if v is None else f"{v:,.0f}") if shares else money
    report = show(f.report) if f.report is not None or not f.report_note else f"n/a ({f.report_note})"
    when = "" if f.period_end is None else f" {'to' if f.name == 'revenue_ttm' else 'at'} {f.period_end}"
    if f.caveat:
        return f"{report} vs {show(f.filing)}{when}: {f.caveat}, not compared"
    diff = "" if f.diff_pct is None else f" ({f.diff_pct:+}%{' FLAG' if f.flagged else ''})"
    return f"{report} vs {show(f.filing)}{when}{diff}"


def financing_cell(found: Iterable[Any]) -> str:
    """Financing filings by kind: count and the latest of each (the list is oldest first)."""
    parts = []
    for kind in rc.ALL_KINDS:
        group = [f for f in found if rc.financing_kind(f) == kind]
        if group:
            label = "6-K to read" if kind == "6-K" else kind
            parts.append(f"{label} {len(group)} (latest {group[-1].form} {group[-1].filed})")
    return "; ".join(parts) or "none"


def as_denials(k: int) -> str:
    """What k mentions do: "reads as a denial" for one, else "read as denials"."""
    return "reads as a denial" if k == 1 else "read as denials"


def language_cell(lang: rc.Language) -> str:
    """The status and the filing's matches, which are text to read, not findings (Juno's round-2 review, R2-1), with
    how many of them read as denials when any do (round 3, S5)."""
    n, k = lang.filing_hits, lang.filing_denials
    return (lang.status + (f", {n} match{'es' * (n != 1)} to read" if n else "")
            + (f" ({k} of {n} {as_denials(k)})" if k else ""))


def quote(text: str) -> str:
    """Text in quotes on one line: a line break or a run of spaces shows as one space, so a list item stays whole."""
    return '"' + " ".join(text.split()) + '"'


def report_words(lang: rc.Language) -> str:
    """The report's words a row rests on, never cut (Juno's round-3 review, S1): its field whole, with the field's
    length; or, from its text, the mention shown (the first denied one, else the first) and how many there are."""
    if not lang.report_text:
        return "says nothing"
    said = f"({lang.where}{', reads as none' * lang.report_says_none}) {quote(lang.report_text)}"
    if lang.where != "report text":
        return said + f" (the whole field, {len(lang.report_text)} characters)"
    n, k = lang.report_mentions, lang.report_denials
    return said + (f" (the report's text names it {n} time{'s' * (n != 1)}, {k} {as_denials(k)}; shown: the first "
                   f"{'denied ' * bool(k)}one)")


LEGEND = """**Dilution language in the newest annual or quarterly report.** Every cell is text to read, not a finding, \
until a person has read the filing's and the report's words (quoted under Sources) and classified the row by hand: \
covered, denied, boilerplate or a real miss, with an evidence label and the words the classification rests on.

- *both*: the filing's main document matches and the report says something about the term;
- *(field does not name it)*: added to *both* or *report only* when the report's words are its field for the term \
(`atm_shelf`, `convertibles`, `warrants_options_rsus`) and never name the term. Such a field covers several subjects \
("Options 4.1M and RSUs 1.2M outstanding." for warrants), but it can also describe the term another way (a sales \
program "through Maxim"): read it;
- *filing only*: the filing matches and the report says nothing about it;
- *(report says none)*: the report's words for it read as a denial ("No current ATM…", "None"): it starts with one, \
or has no, not, none, nil, never or without within four words of the term. The rule leans towards this mark: read \
the report's words;
- *report only*: the report says something about it and the filing's main document has no match;
- *neither*: not found in the filing's main document (exhibits are not read; a 40-F's are its content, so a 40-F is \
not checked), and the report says nothing;
- *(k of n read as denials)*: that many of the filing's n matches have one of those denial words within four words \
("has no warrants outstanding", "substantial doubt … does not exist"), shown when k is above 0. A hint that the \
filing may agree with a report that says none, never a status.

A filing match can be boilerplate or a denial too ("concluded that substantial doubt does not exist", "did not have \
any warrants outstanding"). The status is a triage hint, wrong both ways at times: a denial can read as *both*, an \
affirmation as *(report says none)*. Sources quote each report field whole, with its length, and from the report's \
text the mention shown and how many there are. A periodic report accepted after the report's evidence cutoff is \
marked: the report's author could not have read it."""


def build(reports: list[bd.Report], store: rc.Facts, by_ticker: Mapping[str, sec.Company],
          filings_of: Callable[[int], list[sec.Filing]], document_of: Callable[[int, sec.Filing], str | None],
          runs: Iterable[str] | None = None) -> str:
    """The two tables and the sources, for the active runs, or for ``runs`` (by run_id) when given."""
    if runs is None:
        chosen = sorted(bd.active_runs(reports)[0].values(), key=lambda r: r.ticker)
        missing: list[str] = []
    else:
        wanted, by_id = list(dict.fromkeys(runs)), {}
        for report in reports:
            if report.ok:
                by_id.setdefault(report.run_id, report)
        chosen = sorted((by_id[r] for r in wanted if r in by_id), key=lambda r: r.ticker)
        missing = [r for r in wanted if r not in by_id]
    lines = ["| Stock | Report (UTC) | Shares: report vs filing | Cash + investments | Revenue, last 12 months | "
             "Debt (INFERRED) | Financing filings in the year before |", "|---|---|---|---|---|---|---|"]
    words = ["| Stock | Newest 10-K/10-Q/20-F/40-F public before the report | Going concern | Convertibles | "
             "Warrants | ATM |", "|---|---|---|---|---|---|"]
    details = []
    for run_id in missing:
        lines.append(f"| ? | | run `{run_id}` is not a usable report in the archive: not compared | | | | |")
    for report in chosen:
        when = report.generated_at.strftime("%Y-%m-%d %H:%M")
        company = by_ticker.get(report.ticker)
        name = bd.section(report.data, "instrument").get("company_name")
        if company is None:
            lines.append(f"| {report.ticker} | {when} | no SEC filer under this ticker | | | | |")
            continue
        if not isinstance(name, str) or not name.strip():
            # fail closed: the ticker alone could be another company (TLX is Talanx and Telix; ADR-009)
            lines.append(f"| {report.ticker} | {when} | no company name in the report: not compared | | | | |")
            continue
        if not _same(name, company.name):
            lines.append(f"| {report.ticker} | {when} | SEC ticker is {company.name}, not {name}: not compared "
                         "| | | | |")
            continue
        figs = {f.name: f for f in rc.check(report.data, store, company.cik, report.generated_at)}
        filing_list = filings_of(company.cik)
        found = rc.financing(filing_list, report.generated_at, kinds=rc.ALL_KINDS)
        debt = figs.get("debt")
        lines.append(f"| {report.ticker} | {when} | {cell(figs['shares'], shares=True)} | {cell(figs['cash'])} | "
                     f"{cell(figs['revenue_ttm'])} | {cell(debt) if debt else 'n/a'} | {financing_cell(found)} |")
        periodic = rc.latest_periodic(filing_list, report.generated_at)
        exhibits = periodic is not None and periodic.form in rc.EXHIBIT_FORMS
        document = document_of(company.cik, periodic) if periodic is not None and not exhibits else None
        if periodic is None:
            what = "none public before the report"
        else:
            what = f"{periodic.form} {periodic.filed} `{periodic.accession}`"
            if report.source_cutoff is not None and \
                    sec.known_at(periodic.filed, periodic.accepted) > report.source_cutoff:
                what += " (after the report's evidence cutoff)"  # Juno's round-2 review, finding 6
            if exhibits:
                what += ": exhibits not read"  # finding 2
            elif document is None:
                what += ": document not read"
        if document is None:
            words.append(f"| {report.ticker} | {what} | not checked | not checked | not checked | not checked |")
            langs: list[rc.Language] = []
        else:
            langs = rc.dilution_language(rc.filing_text(document), report.data)
            words.append(f"| {report.ticker} | {what} | " + " | ".join(language_cell(x) for x in langs) + " |")
        cutoff = report.source_cutoff.strftime("%Y-%m-%d %H:%M") if report.source_cutoff else "not given"
        atm = bd.section(report.data, "capital_structure").get("atm_shelf")
        atm_text = atm if isinstance(atm, str) else json.dumps(atm, ensure_ascii=False)
        details.append(
            f"- **{report.ticker}** (CIK {company.cik}, run `{report.run_id}`, evidence cutoff {cutoff} UTC): "
            + "; ".join(f"{f.name} {f.period_end or 'n/a'} from {f.source} ({f.label})"
                        + (f", report {f.report_note}" if f.report_note else "")
                        + (f", {f.caveat}" if f.caveat else "") for f in figs.values())
            + ". Financing filings: " + (", ".join(f"{rc.financing_kind(f)} {f.form} {f.filed} `{f.accession}`"
                                                   for f in found) or "none")
            + (f". Report's ATM/shelf text: {quote(atm_text)}" if atm else ". Report's ATM/shelf text: none")
            + "".join(f"\n  - {x.term}, {x.status}: filing \"{x.filing_snippet or 'no match'}\"; report "
                      + report_words(x) for x in langs))
    return ("\n".join(lines) + "\n\n" + LEGEND + "\n\n" + "\n".join(words) + "\n\n**Sources, per stock:**\n\n"
            + "\n".join(details) + "\n")


def archived_reports(archive: Path) -> list[bd.Report]:
    """Every archived report, read the way the research provider reads it: with the time Velocity first had it, so a
    report generated after it arrived is refused (BAD_TIME) and one with no first-seen record is not read (Juno's
    S06-P07 round-2 review, O3). The files left out are named on stderr."""
    provider = FileResearchProvider(archive)
    reports = provider.scan()
    for name in provider.unrecorded:
        print(f"WARN  {name}: no first-seen record yet; not read", file=sys.stderr)
    for report in provider.unreadable:
        print(f"WARN  {report.file_name}: cannot be read; not read", file=sys.stderr)
    return reports


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--archive", type=Path, default=DATA / "botdata" / "archive")
    ap.add_argument("--db", type=Path, default=DATA / "fundamentals.duckdb")
    ap.add_argument("--runs", nargs="+", help="check these run_ids (any usable report) instead of the active runs")
    ap.add_argument("--out", type=Path)
    args = ap.parse_args(argv)
    if args.out and args.out.exists():
        print(f"{args.out} exists: a re-run is a new dated note, never an overwrite", file=sys.stderr)
        return 1
    if not args.archive.is_dir():  # one line, not a traceback from scan() (Juno's S06-P11 review, nit 7)
        print(f"no BOT DATA archive at {args.archive}: nothing to check", file=sys.stderr)
        return 2
    reports = archived_reports(args.archive)
    client = sec.SecClient(sec.user_agent())
    store = FundamentalsStore(str(args.db), read_only=True)
    try:
        text = build(reports, store, sec.companies(client), lambda cik: sec.filings(client, cik),
                     lambda cik, filing: sec.document(client, cik, filing), args.runs)
    finally:
        store.close()
    if args.out:
        args.out.write_text(text, encoding="utf-8")
        print(f"wrote {args.out}")
    print(text)
    return 0


def _same(report_name: str, sec_name: str) -> bool:
    from velocity.data.universe import _same_name
    return _same_name(report_name, sec_name) or _same_name(sec_name, report_name)


if __name__ == "__main__":
    sys.exit(main())
