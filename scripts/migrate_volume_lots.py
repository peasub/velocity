"""Convert stored IBKR volume from round lots to shares, once per store (S08-P10; DATA_CONTRACTS §1).

Bars loaded before 2026-10-14 hold IBKR's historical volume as it came: round lots of 100 while the Gateway's "Send
market data in lots for US stocks for dual-mode API clients" setting is on (docs/research/VOLUME_UNITS_2026-10-14.md).
The adapter now multiplies by ``ibkr_history.VOLUME_LOT``; this multiplies the rows already stored, in one transaction,
and records itself in ``store_migration`` so it never runs twice. It changes volume only: prices, sessions and
``known_at`` stay as they are.

    .venv/bin/python scripts/migrate_volume_lots.py              # what it would change
    .venv/bin/python scripts/migrate_volume_lots.py --apply      # change it
"""

from __future__ import annotations

import argparse
import datetime as dt
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from velocity.data.sources.ibkr_history import VOLUME_LOT  # noqa: E402

MIGRATION = "2026-10-14-volume-lots-to-shares"
STORES = (Path.home() / "velocity-data" / "broad.duckdb", Path.home() / "velocity-data" / "bars.duckdb")
SOURCE = "IBKR:TRADES"
# Only rows loaded before the fixed loader existed hold lots: the broad load ended 2026-10-14 00:35:25 UTC. A store
# rebuilt later with the fixed loader is never multiplied again (Juno's S08-P10 review, F2).
CUTOFF = dt.datetime(2026, 10, 14, 0, 35, 26, tzinfo=dt.timezone.utc)


def migrate(path: Path, apply: bool, now: dt.datetime) -> str:
    import duckdb
    db = duckdb.connect(str(path), read_only=not apply)
    try:
        has_log = db.execute("SELECT count(*) FROM information_schema.tables WHERE table_name = 'store_migration'"
                             ).fetchone()[0]
        if has_log and db.execute("SELECT count(*) FROM store_migration WHERE id = ?", [MIGRATION]).fetchone()[0]:
            return f"{path.name}: already migrated"
        rows = db.execute("SELECT count(*) FROM daily_bar WHERE source = ? AND known_at <= ?",
                          [SOURCE, CUTOFF]).fetchone()[0]
        if not apply:
            return f"{path.name}: would multiply the volume of {rows:,} {SOURCE} rows by {VOLUME_LOT}"
        db.execute("BEGIN TRANSACTION")
        db.execute("""CREATE TABLE IF NOT EXISTS store_migration (
                          id TEXT PRIMARY KEY, applied_at TIMESTAMPTZ NOT NULL, note TEXT NOT NULL)""")
        db.execute("UPDATE daily_bar SET volume = volume * ? WHERE source = ? AND known_at <= ?",
                   [VOLUME_LOT, SOURCE, CUTOFF])
        db.execute("INSERT INTO store_migration VALUES (?, ?, ?)",
                   [MIGRATION, now, f"{SOURCE} volume x{VOLUME_LOT}: IBKR round lots to shares ({rows} rows; S08-P10)"])
        db.execute("COMMIT")
        return f"{path.name}: multiplied the volume of {rows:,} rows by {VOLUME_LOT}"
    finally:
        db.close()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args(argv)
    now = dt.datetime.now(dt.timezone.utc)
    for path in STORES:
        print(migrate(path, args.apply, now) if path.exists() else f"{path.name}: not found")
    return 0


if __name__ == "__main__":
    sys.exit(main())
