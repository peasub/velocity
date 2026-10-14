"""S08-P10: the stored round lots become shares once, and only IBKR TRADES rows change."""

from __future__ import annotations

import datetime as dt
import importlib.util
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("migrate_volume_lots", ROOT / "scripts" / "migrate_volume_lots.py")
mv = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mv)  # type: ignore[union-attr]
NOW = dt.datetime(2026, 10, 14, 2, tzinfo=dt.timezone.utc)


def test_the_migration_multiplies_once_and_leaves_other_sources(tmp_path: Path) -> None:
    path = tmp_path / "bars.duckdb"
    db = duckdb.connect(str(path))
    db.execute("CREATE TABLE daily_bar (security_id TEXT, session DATE, close DOUBLE, volume BIGINT, source TEXT, "
               "known_at TIMESTAMPTZ)")
    db.executemany("INSERT INTO daily_bar VALUES (?,?,?,?,?,?)", [
        ("NYSE:LHX", dt.date(2026, 10, 12), 238.25, 15543, "IBKR:TRADES", dt.datetime(2026, 10, 13, tzinfo=dt.timezone.utc)),
        ("NYSE:LHX", dt.date(2026, 10, 12), 238.25, 1077026, "OTHER", dt.datetime(2026, 10, 13, tzinfo=dt.timezone.utc)),
        ("NYSE:LHX", dt.date(2026, 10, 13), 234.72, 2233100, "IBKR:TRADES",  # loaded later, already in shares (F2)
         dt.datetime(2026, 10, 15, tzinfo=dt.timezone.utc))])
    db.close()
    assert "would multiply the volume of 1 " in mv.migrate(path, False, NOW)
    assert "multiplied the volume of 1 rows" in mv.migrate(path, True, NOW)
    assert mv.migrate(path, True, NOW).endswith("already migrated")
    db = duckdb.connect(str(path), read_only=True)
    assert sorted(db.execute("SELECT volume FROM daily_bar").fetchall()) == [(1077026,), (1554300,), (2233100,)]
    assert db.execute("SELECT id FROM store_migration").fetchall() == [(mv.MIGRATION,)]
