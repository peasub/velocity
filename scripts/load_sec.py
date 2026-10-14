#!/usr/bin/env python3
"""Load SEC EDGAR facts and events for a universe into the local fundamentals store (S05-P07). Read-only on SEC.

    .venv/bin/python scripts/load_sec.py --universe docs/research/UNIVERSE_CHECK_2026-10-12.csv \
        --report docs/research/SEC_COVERAGE_2026-10-12.md
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from velocity.data.fundamentals import FundamentalsStore  # noqa: E402
from velocity.data.sources import sec  # noqa: E402
from velocity.data.universe import _same_name  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--universe", type=Path, required=True)
    ap.add_argument("--db", type=Path, default=Path.home() / "velocity-data" / "fundamentals.duckdb")
    ap.add_argument("--report", type=Path)
    ap.add_argument("--events-only", action="store_true",
                    help="only earnings (8-K 2.02) and delisting events, not the facts: the broad universe for VH-06 (S08-P09)")
    ap.add_argument("--skip-loaded", action="store_true", help="skip companies that already have events in the store")
    args = ap.parse_args(argv)
    if ROOT in args.db.resolve().parents:
        print("FAIL  the store must live outside the repo")
        return 2
    client = sec.SecClient(sec.user_agent())
    by_ticker = sec.companies(client)
    store = FundamentalsStore(str(args.db))
    now = dt.datetime.now(dt.timezone.utc)
    rows = [r for r in csv.DictReader(args.universe.open()) if r["status"] == "US"]
    done = store.event_ciks() if args.skip_loaded else set()
    lines = []
    for r in rows:
        company = by_ticker.get(r["symbol"])
        if company is None:
            lines.append(f"| {r['security_id']} | not in SEC's list | | | | | |")
            print(lines[-1], flush=True)
            continue
        if company.cik in done:  # still one row, so the log maps every stock to its CIK (Juno's S08-P09 review, F1)
            lines.append(f"| {r['security_id']} | {company.cik} {company.name} | already loaded | | | | |")
            print(lines[-1], flush=True)
            continue
        named = _same_name(company.name, r.get("ibkr_name", "")) if r.get("ibkr_name") else True
        try:
            fs = sec.filings(client, company.cik)
        except Exception as exc:  # one company's failure never stops a 5,000-company load (S08-P08 lesson)
            lines.append(f"| {r['security_id']} | {company.cik} {company.name} | failed: {type(exc).__name__} | | | | |")
            print(lines[-1], flush=True)
            continue
        index = {f.accession: f for f in fs}
        facts = [] if args.events_only else sec.facts(client, company.cik, index)
        added = store.add_facts(facts)
        er, dl = sec.earnings_releases(fs), sec.delistings(fs)
        store.add_events(company.cik, "EARNINGS", er)
        store.add_events(company.cik, "DELISTING", dl)
        concepts = len({f.concept for f in facts})
        first = min((f.period_end for f in facts), default=None)
        lines.append(f"| {r['security_id']} | {company.cik} {company.name}{'' if named else ' (NAME DIFFERS: check)'} | "
                     f"{len(facts):,} ({added:,} new) | {concepts} | {first or 'none'} | {len(er)} "
                     f"({er[-1].filed if er else 'none'}) | {len(dl)} |")
        print(lines[-1], flush=True)
    counts = store.counts()
    store.close()
    if args.report:
        out = [f"# SEC EDGAR coverage for the SI2601 US names ({now.date()})", "",
               "Loaded by `scripts/load_sec.py` into `~/velocity-data/fundamentals.duckdb`, outside git. Free, with no key. The contact is in local settings (S05-P06).",
               "",
               "**Point in time:** each fact is known from its filing's EDGAR acceptance time (`velocity/data/sources/sec.py`). A restatement shows only from its own filing.",
               "",
               "| Stock | SEC company | Facts | Concepts | Earliest period | Earnings releases (8-K 2.02), latest | Delisting notices |",
               "|---|---|---|---|---|---|---|"] + lines + ["",
               f"**Totals in the store:** {counts['facts']:,} facts and {counts['events']:,} events.", "",
               "**Notes:**",
               "- Foreign issuers that file under IFRS (20-F, 6-K) have few or no us-gaap facts, and their earnings news is not an 8-K item 2.02.",
               "- Delisting notices for *these* names should be zero (they all trade). The same loader on a list of delisted companies feeds the survivorship measure (S05-P08)."]
        args.report.write_text("\n".join(out) + "\n", encoding="utf-8")
        print(f"wrote {args.report}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
