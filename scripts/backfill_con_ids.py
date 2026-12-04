#!/usr/bin/env python3
"""Record the IBKR conId of every security in universe files into the bar store's append-only map (ADR-009).

    .venv/bin/python scripts/backfill_con_ids.py docs/research/UNIVERSE_CHECK_2026-10-12.csv \
        docs/research/ETF_UNIVERSE_2026-10-12.csv [--db ~/velocity-data/bars.duckdb]

Stored bars are never rewritten; bars loaded from now on carry their conId themselves.

A batch job, so one bad row never ends the run (S13-P06; Kai's S08-P08 lesson): a row the map refuses (a non-US
security id, a conId that is not a whole number, a clash at the same time) is skipped, counted and named. A conId the
files list under two names (NASDAQ:AXNX and NASDAQ:MIMI share one in BROAD_UNIVERSE_2026-10-12.csv) is skipped for both:
never a pick. The exit code is 1 when any row was refused, else 0. A replayed file never undoes a rename IBKR answered
later (``BarStore.add_mapping`` without ``reassert``).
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
    rows = []
    for path in args.universe:
        with path.open(encoding="utf-8") as fh:
            rows += [(path.name, r) for r in csv.DictReader(fh) if r.get("status") == "US" and r.get("con_id")]
    names: dict[str, set[str]] = {}
    for _, r in rows:
        names.setdefault(r["con_id"].strip(), set()).add(r.get("security_id") or "")
    shared = {c for c, n in names.items() if len(n) > 1}
    store = BarStore(str(args.db))
    now = dt.datetime.now(dt.timezone.utc)
    added, refused = 0, []
    try:
        for file_name, r in rows:
            if r["con_id"].strip() in shared:
                continue
            try:
                added += store.add_mapping(r.get("security_id") or "", int(r["con_id"]), f"universe:{file_name}", now)
            except (ValueError, LookupError) as exc:
                refused.append(f"{file_name}: {r.get('security_id')!r} conId {r['con_id']!r}: {exc}")
    finally:
        store.close()
    print(f"recorded {added} new conId mappings in {args.db}")
    if shared:
        print(f"skipped {len(shared)} conId(s) listed under two names (never a pick): "
              + "; ".join(f"{c} ({', '.join(sorted(names[c]))})" for c in sorted(shared)[:10]))
    if refused:
        print(f"refused {len(refused)} row(s):")
        for line in refused[:20]:
            print(f"  {line}")
    return 1 if refused else 0


if __name__ == "__main__":
    sys.exit(main())
