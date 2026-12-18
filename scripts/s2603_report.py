#!/usr/bin/env python3
"""List the S2603 typed reports in Velocity's archive (S06-P14). Read-only: no lock, no write, no network.

    .venv/bin/python scripts/s2603_report.py [--archive ~/velocity-data/s2603/archive] [--today YYYY-MM-DD]

One block per run: ticker, run_id, market_asof (and its age in days against today; "fresh" is only the 14-day
reading ``botdata.STALE_DAYS``, a listing aid, not a rule: freshness for trading waits for the ADR-010 change), the
report's own trade permission and vetoes, each setup's state, entry, stop and targets, and its READBACK copies. Then
the refused files with their reasons. It decides nothing and serves no trade.
"""

from __future__ import annotations

import argparse
import datetime as dt
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from velocity.research import s2603  # noqa: E402
from velocity.research.botdata import STALE_DAYS  # noqa: E402
from velocity.research.jsonl import read_lines  # noqa: E402
from velocity.research.s2603_archive import MANIFEST  # noqa: E402


def lines(archive: Path, today: dt.date) -> list[str]:
    found = s2603.read_archive(archive)
    runs, refused = s2603.runs(found.reports)
    try:
        folder = {str(e.get("file")): str(e.get("source_folder") or "") for _, e in read_lines(archive / MANIFEST)[0]}
    except OSError:
        folder = {}
    out: list[str] = []
    for run in runs:
        r = run.report
        age = (today - r.market_asof).days if r.market_asof else None
        fresh = "fresh" if age is not None and 0 <= age <= STALE_DAYS else "not fresh"
        out.append(f"{r.ticker:6} {run.run_id}  asof {r.market_asof} ({age}d, {fresh} by the {STALE_DAYS}-day listing "
                   f"reading)  permission {r.trade_permission}  price {r.price}")
        out.append(f"       folder {folder.get(r.file_name, '?')}; file {r.file_name}; first seen "
                   f"{r.known_at.isoformat() if r.known_at else '?'}; status {r.status}; publication {r.publication_status}; "
                   f"confidence {r.confidence}")
        out.append(f"       vetoes {', '.join(r.vetoes) or 'none'}; trade_not_authorized {r.trade_not_authorized}")
        for s in r.setups:
            out.append(f"       {s.name}: {s.state}  entry {s.conditional_entry}  stop {s.stop_reference}  "
                       f"t1 {s.target1_6m}  t2 {s.target2_6m}  zone {s.watch_zone_low}-{s.watch_zone_high}")
        if run.readbacks or run.readback_only:
            out.append("       readback copies: " + (", ".join(x.file_name for x in run.readbacks) or "none")
                       + ("; the original was never archived" if run.readback_only else ""))
        for i in r.issues:
            out.append(f"       warning {i.code}: {i.detail}")
    out.append("")
    out.append(f"{len(runs)} runs for {len({x.report.ticker for x in runs})} tickers; {len(refused)} refused file(s)")
    for r in refused:
        why = "; ".join(f"{i.code} ({i.where}: {i.detail})" for i in r.issues if i.error)
        out.append(f"REFUSED {r.file_name} [{r.ticker or '?'} {r.run_id or '?'}]: {why}")
    for name in found.unrecorded:
        out.append(f"NOT SEEN {name}: no first-seen record yet (run scripts/mirror_s2603.py)")
    for name in found.unreadable:
        out.append(f"NOT SEEN {name}: cannot be read")
    out.extend(f"WARN  {p}" for p in found.problems)
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--archive", type=Path, default=Path.home() / "velocity-data" / "s2603" / "archive")
    ap.add_argument("--today", type=dt.date.fromisoformat, default=dt.datetime.now(dt.timezone.utc).date())
    args = ap.parse_args(argv)
    if not args.archive.is_dir():
        print(f"FAIL  no archive at {args.archive}")
        return 1
    print("\n".join(lines(args.archive, args.today)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
