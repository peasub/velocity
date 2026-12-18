#!/usr/bin/env python3
"""Copy SI2601's S2603 typed reports from the synced Drive folder into Velocity's archive, with a hash each (S06-P14).

    .venv/bin/python scripts/mirror_s2603.py [--source <Research - Company reports (S-series) folder>]
        [--archive ~/velocity-data/s2603/archive]

Copies each run folder's TYPED_REPORT (READBACK too), QM_AUDIT and POSTPUBLICATION_RECEIPT JSON files, byte for byte;
PDFs and everything else stay. Read-only on the source. The archive lives outside the repo.
Like the BOT DATA mirror this job is the only writer of first-seen times (``archived_at``): wall clock only, under
the archive's lock. A second run while one is working waits up to 30 seconds, then stops without writing (exit 3); a
system clock behind the archive's newest record stops it too (exit 4). Reading the archive: scripts/s2603_report.py.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from velocity.research.jsonl import LockBusy  # noqa: E402
from velocity.research.s2603_archive import ClockBehind, mirror  # noqa: E402

SETTINGS = Path.home() / "velocity-data" / "settings.toml"
S_SERIES = "My Drive/Stock Bro Research Reports/Research — Company reports (S-series)"  # an em dash


def default_source() -> Path | None:
    """The S-series folder: [s2603] source in the machine-local settings, else the one Google Drive for desktop
    folder found under ~/Library/CloudStorage (ADR-002: no personal path in the repo)."""
    import tomllib
    if SETTINGS.exists():
        source = tomllib.loads(SETTINGS.read_text(encoding="utf-8")).get("s2603", {}).get("source")
        if source:
            return Path(source).expanduser()
    found = sorted(Path.home().glob(f"Library/CloudStorage/GoogleDrive-*/{S_SERIES}"))
    return found[0] if len(found) == 1 else None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--source", type=Path, default=None)
    ap.add_argument("--archive", type=Path, default=Path.home() / "velocity-data" / "s2603" / "archive")
    args = ap.parse_args(argv)
    if ROOT in args.archive.resolve().parents:
        print("FAIL  the archive must live outside the repo")
        return 2
    args.source = args.source or default_source()
    if args.source is None or not args.source.is_dir():
        print(f"FAIL  S2603 reports folder not found: {args.source} (is Google Drive for desktop running?)")
        return 1
    try:
        r = mirror(args.source, args.archive)  # stamps with the wall clock: the mirror takes no other
    except LockBusy as exc:
        print(f"FAIL  {exc}: another mirror run is working; nothing written")
        return 3
    except ClockBehind as exc:
        print(f"FAIL  {exc}; nothing written")
        return 4
    except OSError as exc:
        print(f"FAIL  cannot read the source folder ({type(exc).__name__}); is Google Drive for desktop running?")
        return 1
    print(f"copied {len(r.copied)}, already archived {r.already}, renamed {len(r.renamed)}, "
          f"refused by the parser {len(r.invalid)}, recorded without a copy {len(r.adopted)}")
    for name, codes in sorted(r.invalid.items()):
        print(f"NOTE  {name}: {', '.join(codes)} (archived; the parser will not serve it)")
    for line in r.skipped:
        print(f"NOTE  skipped (not copied): {line}")
    for w in r.warnings:
        print(f"WARN  {w}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
