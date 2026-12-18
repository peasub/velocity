#!/usr/bin/env python3
"""Turn a Ticker Repository snapshot into a US watch list (S06-P13). Read-only: no network, no order, no IBKR.

    .venv/bin/python scripts/si2601_watchlist.py --snapshot ~/velocity-data/si2601/ticker_repository_<stamp>.json \
        --out ~/velocity-data/si2601/watchlist.csv

A watch list only: never trade levels, holdings or backtest picks (ADR-010). See velocity/research/ticker_repository.py.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from velocity.research.ticker_repository import (  # noqa: E402
    CSV_COLUMNS, NOT_IN_US_REFERENCE, SnapshotError, build_watchlist, entry_row, load_reference, read_snapshot)

DEFAULT_REFERENCE = ROOT / "docs" / "research" / "BROAD_UNIVERSE_2026-10-12.csv"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--snapshot", type=Path, required=True)
    ap.add_argument("--reference", type=Path, default=DEFAULT_REFERENCE)
    ap.add_argument("--out", type=Path, help="CSV path (default: stdout)")
    args = ap.parse_args(argv)
    try:
        snap = read_snapshot(args.snapshot)
        wl = build_watchlist(snap, load_reference(args.reference))
    except (SnapshotError, OSError, UnicodeDecodeError) as e:
        print(f"REFUSED: {e}", file=sys.stderr)
        return 2
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=CSV_COLUMNS, lineterminator="\n")
    writer.writeheader()
    for e in wl.entries:
        writer.writerow(entry_row(e))
    if args.out:
        args.out.write_text(buf.getvalue(), encoding="utf-8")
    else:
        sys.stdout.write(buf.getvalue())
    report = sys.stderr if not args.out else sys.stdout
    print(f"snapshot_sha256: {wl.snapshot_sha256}", file=report)
    print(f"known_at: {wl.known_at.isoformat()}", file=report)
    age = dt.datetime.now(dt.timezone.utc) - snap.fetched_at
    print(f"snapshot age: {age.total_seconds() / 86400:.1f} days (the tab is not point-in-time)", file=report)
    print(f"admitted: {len(wl.entries)}", file=report)
    by_reason = wl.refused_by_reason()
    print(f"refused: {len(wl.refused)}", file=report)
    for reason in sorted(by_reason):
        print(f"  {reason}: {len(by_reason[reason])} ({', '.join(by_reason[reason])})", file=report)
    if NOT_IN_US_REFERENCE in by_reason:
        print(f"note: {NOT_IN_US_REFERENCE} may include names listed after the 2026-10-12 reference; "
              "S13-P06 refreshes it", file=report)
    print(f"folded aliases: {wl.folded_aliases}", file=report)
    print(f"merges: {len(wl.merges)}", file=report)
    for m in wl.merges:
        print(f"  {' + '.join(m.tickers)} ({m.why})", file=report)
    for w in wl.warnings:
        print(f"warning: {w}", file=report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
