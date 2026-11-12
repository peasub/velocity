#!/usr/bin/env python3
"""Match a Drive manifest to Velocity's BOT DATA archive, file by file (S06-P09).

    python scripts/botdata_archive_match.py docs/research/botdata/DRIVE_MANIFEST_2026-10-12.json \
        --archive ~/velocity-data/botdata/archive --out docs/research/botdata/ARCHIVE_MATCH_2026-11-12.csv

Prints ``listed = matched + unmatched`` and, for each unmatched entry, why. A Drive manifest that lists a SHA-256 is
matched by it; one that does not is matched by exact name and size, and the line says so. Read-only apart from the
CSV, which is never written over an existing file.
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from velocity.data.calendar import MarketCalendar  # noqa: E402
from velocity.research import drive_match as dm  # noqa: E402
from velocity.research import history as hist  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--archive", type=Path, required=True, help="the BOT DATA archive (~/velocity-data/botdata/archive)")
    parser.add_argument("--out", type=Path, required=True, help="a new dated CSV; an existing file is never overwritten")
    args = parser.parse_args(argv)
    if not args.archive.is_dir():
        print(f"--archive: no folder at {args.archive}", file=sys.stderr)
        return 2
    if args.out.exists() or args.out.is_symlink():  # a broken symlink is not 'exists', yet writing follows it
        print(f"--out: {args.out} exists; write to a new dated file", file=sys.stderr)
        return 2
    try:
        files = hist.load_manifest(args.manifest)
        matches, problems = dm.match_archive(files, args.archive, MarketCalendar("XNYS"))
    except ValueError as exc:  # a name listed twice: refused, nothing written
        print(f"refused: {exc}", file=sys.stderr)
        return 1
    args.out.write_text(dm.to_csv(matches), encoding="utf-8")
    matched = [m for m in matches if m.matched]
    print(f"wrote {args.out}: listed {len(matches)} = {len(matched)} matched + {len(matches) - len(matched)} unmatched")
    print(f"  basis: {', '.join(f'{n} by {s}' for s, n in sorted(Counter(m.status for m in matched).items())) or 'none'}")
    for m in matches:
        if not m.matched:
            print(f"  unmatched {m.file_name}: {m.status}")
    late = dm.late_versions(matches)
    moved = [m.file_name for m in late if m.first_decision_created != m.first_decision_modified]
    print(f"  later version than Drive created (mtime after createdTime): {len(late)}; "
          f"changes the first decision: {', '.join(moved) or 'none'}")
    for problem in problems:
        print(f"  problem: {problem}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
