#!/usr/bin/env python3
"""Write the point-in-time history of BOT DATA runs (S06-P04) from a Drive manifest.

    python scripts/botdata_history.py docs/research/botdata/DRIVE_MANIFEST_2026-10-12.json \
        --out docs/research/botdata/RUN_HISTORY_<today>.csv [--reports ~/velocity-data/botdata/archive]

``--out`` is always a new dated file: an existing file is never overwritten (the kept first build,
``RUN_HISTORY_2026-10-12.csv``, and the other dated tables stay as they were; Juno's S06-P04 round-2 review, R1).

``--reports`` is the archive the mirror keeps (ADR-001). Its files are read the way a replay reads them
(``FileResearchProvider`` with the manifest's Drive times), so each row gets the content's own clock, its SHA-256 and
the contract result, and a file that is not the bytes Drive listed counts from the mirror's first-seen record.
Every manifest entry is a run or an exclusion with its reason. Read-only apart from the CSV.
"""

from __future__ import annotations

import argparse
import datetime as dt
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from velocity.research import history as hist  # noqa: E402
from velocity.research.provider import FileResearchProvider  # noqa: E402


def _names(rows: list[hist.HistoryRow], flag: str) -> str:
    return ", ".join(r.file_name for r in rows if flag in r.flags) or "none"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--reports", type=Path, help="the BOT DATA archive (~/velocity-data/botdata/archive)")
    args = parser.parse_args(argv)

    if args.out.exists() or args.out.is_symlink():  # a broken symlink is not 'exists', yet writing follows it
        print(f"--out: {args.out} exists; write to a new dated file", file=sys.stderr)
        return 2
    files = hist.load_manifest(args.manifest)
    try:
        hist.unique_entries(files)
    except ValueError as exc:  # a name listed twice: refused with a message, nothing written (Juno S06-P04 round 2, R4)
        print(f"refused: {exc}", file=sys.stderr)
        return 1
    names = [str(entry["name"]) for entry in files]
    reports, undated, provider = {}, [], None
    if args.reports is not None:
        if not args.reports.is_dir():  # never a table that silently read nothing
            print(f"--reports: no folder at {args.reports}", file=sys.stderr)
            return 2
        unusable: list[hist.Excluded] = []  # one bad entry never stops the table; its file counts from the mirror
        provider = FileResearchProvider(args.reports, published=hist.published(files, unusable))
        for item in unusable:
            print(f"  no Drive time for {item.file_name}: {item.detail}")
        reports = {r.file_name: r for r in provider.scan()}
        undated = [name for name in names if name not in reports  # in the folder, but given no time or unreadable
                   and ((args.reports / name).exists() or (args.reports / name).is_symlink())]
    excluded: list[hist.Excluded] = []
    rows = hist.history(files, reports, excluded, undated)
    args.out.write_text(hist.to_csv(rows), encoding="utf-8")
    print(f"wrote {args.out}: listed {len(files)} = {len(rows)} runs + {len(excluded)} excluded")
    for item in excluded:
        print(f"  excluded {item.file_name}: {item.reason} ({item.detail})")
    if provider is not None:
        unread = [r.file_name for r in rows if r.ok is None]
        print(f"  content read for {len(rows) - len(unread)} of {len(rows)} runs; not read: {', '.join(unread) or 'none'}")
        rejected = [f"{r.file_name} ({' '.join(r.errors)})" for r in rows if r.ok is False]
        print(f"  rejected by the contract: {', '.join(rejected) or 'none'}")
        print(f"  in the archive, not in the listing: {', '.join(sorted(set(reports) - set(names))) or 'none'}")
        for problem in [*(f"{name}: no first-seen record yet" for name in provider.unrecorded), *provider.problems]:
            print(f"  problem: {problem}")
    if not rows:
        return 0
    first, last = hist.ny_date(rows[0].known_at), hist.ny_date(rows[-1].known_at)
    print(f"  {len({r.ticker for r in rows})} tickers, {first} to {last} (New York dates)")
    print(f"  same-day reruns: {', '.join(r.file_name for r in rows if r.rerun_of) or 'none'}")
    print(f"  slow publication (> {hist.SLOW_PUBLISH_MINUTES} min): "
          f"{', '.join(f'{r.ticker} {r.lag_minutes} min' for r in rows if 'SLOW_PUBLISH' in r.flags) or 'none'}")
    print(f"  clock errors: {_names(rows, 'CLOCK_ERROR')}")
    print(f"  not the bytes Drive listed: {_names(rows, 'DRIVE_MISMATCH')}")
    weeks = hist.weeks_without_runs(rows, first, dt.datetime.now(hist.NEW_YORK).date())
    print(f"  weeks without a run since {first}: {', '.join(weeks) or 'none'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
