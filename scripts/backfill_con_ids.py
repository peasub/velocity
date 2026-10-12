#!/usr/bin/env python3
"""Record the IBKR conId of every security in universe files into the bar store's append-only map (ADR-009).

    .venv/bin/python scripts/backfill_con_ids.py docs/research/UNIVERSE_CHECK_2026-10-12.csv \
        docs/research/ETF_UNIVERSE_2026-10-12.csv [--db ~/velocity-data/bars.duckdb]

Stored bars are never rewritten; bars loaded from now on carry their conId themselves.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from velocity.data.store import BarStore  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("universe", type=Path, nargs="+")
    ap.add_argument("--db", type=Path, default=Path.home() / "velocity-data" / "bars.duckdb")
    args = ap.parse_args(argv)
    store = BarStore(str(args.db))
    now = dt.datetime.now(dt.timezone.utc)
    added = 0
    for path in args.universe:
        for r in csv.DictReader(path.open()):
            if r.get("status") == "US" and r.get("con_id"):
                added += store.add_mapping(r["security_id"], int(r["con_id"]), f"universe:{path.name}", now)
    store.close()
    print(f"recorded {added} new conId mappings in {args.db}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
