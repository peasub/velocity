#!/usr/bin/env python3
"""Write the point-in-time history of BOT DATA runs (S06-P04) from a Drive manifest.

    python scripts/botdata_history.py docs/research/botdata/DRIVE_MANIFEST_2026-10-12.json \
        --out docs/research/botdata/RUN_HISTORY_2026-10-12.csv [--reports ~/velocity-data/botdata/raw]

``--reports`` adds the content's own clocks for files already on disk. Read-only apart from the CSV.
"""

from __future__ import annotations

import argparse
import datetime as dt
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from velocity.research import botdata as bd  # noqa: E402
from velocity.research import history as hist  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--reports", type=Path, help="folder of BOT DATA files already on disk")
    args = parser.parse_args(argv)

    files = hist.load_manifest(args.manifest)
    reports = {}
    if args.reports and args.reports.is_dir():
        reports = {p.name: bd.read_file(p) for p in args.reports.glob("*.json")}
    rows = hist.history(files, reports)
    args.out.write_text(hist.to_csv(rows), encoding="utf-8")
    first, last = rows[0].known_at.date(), rows[-1].known_at.date()
    print(f"wrote {args.out}: {len(rows)} runs, {len({r.ticker for r in rows})} tickers, {first} to {last}")
    print(f"  content read for {sum(r.file_name in reports for r in rows)} of {len(rows)} files")
    print(f"  same-day reruns: {', '.join(r.file_name for r in rows if r.rerun_of) or 'none'}")
    print(f"  slow publication (> {hist.SLOW_PUBLISH_MINUTES} min): "
          f"{', '.join(f'{r.ticker} {r.lag_minutes} min' for r in rows if 'SLOW_PUBLISH' in r.flags) or 'none'}")
    print(f"  clock errors: {', '.join(r.file_name for r in rows if 'CLOCK_ERROR' in r.flags) or 'none'}")
    weeks = hist.weeks_without_runs(rows, first, dt.datetime.now(dt.timezone.utc).date())
    print(f"  weeks without a run since {first}: {', '.join(weeks) or 'none'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
