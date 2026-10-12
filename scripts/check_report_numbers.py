#!/usr/bin/env python3
"""Check the active BOT DATA reports' company numbers against SEC filings (S06-P08; Ellis).

    .venv/bin/python scripts/check_report_numbers.py --out docs/research/REPORT_NUMBERS_CHECK_<date>.md

Reads the BOT DATA archive (~/velocity-data/botdata/archive) and the SEC store (~/velocity-data/fundamentals.duckdb);
fetches each company's filing list from SEC EDGAR (free; the contact comes from machine-local settings). Writes only the
markdown table it is given with --out: the analysis around it is written by hand.
"""

from __future__ import annotations

import argparse
import sys
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from velocity.data.fundamentals import FundamentalsStore  # noqa: E402
from velocity.data.sources import sec  # noqa: E402
from velocity.research import botdata as bd  # noqa: E402
from velocity.research import report_check as rc  # noqa: E402

DATA = Path.home() / "velocity-data"


def money(value: Decimal | None) -> str:
    if value is None:
        return "n/a"
    if abs(value) >= 1_000_000:
        return f"${value / 1_000_000:,.2f}M"
    return f"${value:,.0f}"


def cell(f: rc.Figure, shares: bool = False) -> str:
    show = (lambda v: "n/a" if v is None else f"{v:,.0f}") if shares else money
    diff = "" if f.diff_pct is None else f" ({f.diff_pct:+}%{' FLAG' if f.flagged else ''})"
    return f"{show(f.report)} vs {show(f.filing)}{diff}"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--archive", type=Path, default=DATA / "botdata" / "archive")
    ap.add_argument("--db", type=Path, default=DATA / "fundamentals.duckdb")
    ap.add_argument("--out", type=Path)
    args = ap.parse_args(argv)
    reports = [bd.read_file(p) for p in sorted(args.archive.glob("*.json"))
               if not p.name.startswith(("BOT_DATA_TEMPLATE", "BOT_DATA_SCHEMA"))]
    active, _ = bd.active_runs(reports)
    client = sec.SecClient(sec.user_agent())
    by_ticker = sec.companies(client)
    store = FundamentalsStore(str(args.db))
    lines = ["| Stock | Report (UTC) | Shares: report vs filing | Cash + investments | Revenue, last 12 months | "
             "Debt (INFERRED) | Financing filings in the year before |", "|---|---|---|---|---|---|---|"]
    details = []
    try:
        for report in sorted(active.values(), key=lambda r: r.ticker):
            when = report.generated_at.strftime("%Y-%m-%d %H:%M")
            company = by_ticker.get(report.ticker)
            name = bd.section(report.data, "instrument").get("company_name") or ""
            if company is None:
                lines.append(f"| {report.ticker} | {when} | no SEC filer under this ticker | | | | |")
                continue
            if name and not _same(name, company.name):
                lines.append(f"| {report.ticker} | {when} | SEC ticker is {company.name}, not {name}: not compared | | | | |")
                continue
            figs = {f.name: f for f in rc.check(report.data, store, company.cik, report.generated_at)}
            money_raised = rc.financing(sec.filings(client, company.cik), report.generated_at)
            raised = ", ".join(f"{f.form} {f.filed}" for f in money_raised[-4:]) or "none"
            if len(money_raised) > 4:
                raised = f"{len(money_raised)} filings; latest: {raised}"
            debt = figs.get("debt")
            lines.append(f"| {report.ticker} | {when} | {cell(figs['shares'], shares=True)} | "
                         f"{cell(figs['cash']) if 'cash' in figs else 'n/a'} | {cell(figs['revenue_ttm'])} | "
                         f"{cell(debt) if debt else 'n/a'} | {raised} |")
            atm = bd.section(report.data, "capital_structure").get("atm_shelf")
            details.append(f"- **{report.ticker}** (CIK {company.cik}, run `{report.run_id}`): "
                           + "; ".join(f"{f.name} {f.period_end or 'n/a'} from {f.source}" for f in figs.values())
                           + (f". Report's ATM/shelf text: \"{str(atm)[:160]}\"" if atm else ". Report's ATM/shelf text: none"))
    finally:
        store.close()
    text = "\n".join(lines) + "\n\n**Sources, per stock:**\n\n" + "\n".join(details) + "\n"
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
