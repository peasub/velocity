"""S08-P08: the coverage report's numbers, from a small store (scripts/broad_coverage.py)."""

from __future__ import annotations

import datetime as dt
import importlib.util
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("broad_coverage", ROOT / "scripts" / "broad_coverage.py")
bc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(bc)  # type: ignore[union-attr]


def store(rows: list[tuple]) -> duckdb.DuckDBPyConnection:
    db = duckdb.connect(":memory:")
    db.execute("CREATE TABLE daily_bar (security_id TEXT, session DATE, close DOUBLE, volume BIGINT, quality TEXT)")
    db.executemany("INSERT INTO daily_bar VALUES (?,?,?,?,?)", rows)
    return db


def test_the_floor_reads_only_the_twenty_sessions_up_to_each_year_end() -> None:
    days = [dt.date(2025, 12, 1) + dt.timedelta(days=i) for i in range(31)]  # 2025-12-01 .. 12-31
    rows = [("NYSE:BIG", d, 50.0, 200_000, "OK") for d in days]  # $10M a day
    rows += [("NYSE:THIN", d, 50.0, 1_000, "OK") for d in days]  # $50k a day
    rows += [("NYSE:NEW", d, 50.0, 200_000, "OK") for d in days[-5:]]  # only 5 sessions: no 20-day average yet
    rows += [("NYSE:CHEAP", d, 4.0, 5_000_000, "SUSPECT" if d == days[0] else "OK") for d in days]  # under $5
    c = bc.coverage(store(rows))
    assert c["stocks"] == 4 and c["flagged"] == 1 and c["floor"] == [(2025, 4, 1)]
    text = bc.report(c, [{"status": "US", "security_id": s, "type": "COMMON"}
                         for s in ("NYSE:BIG", "NYSE:THIN", "NYSE:NEW", "NYSE:CHEAP", "NYSE:NONE")], dt.date(2026, 10, 14))
    assert "Listed but without any bar: 1 (NYSE:NONE)" in text and "Survivorship bias" in text
