"""S08-P08 review, F1 and F3: the study's stock list refuses a vintage that hides stocks, and counts a renamed
stock (two tickers, one IBKR contract) once."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import duckdb
import pytest

from velocity.studies import vh

UTC = dt.timezone.utc


def store(path: Path) -> Path:
    db = duckdb.connect(str(path))
    db.execute("""CREATE TABLE daily_bar (security_id TEXT, symbol TEXT, con_id BIGINT, session DATE,
                  known_at TIMESTAMPTZ)""")
    db.executemany("INSERT INTO daily_bar VALUES (?,?,?,?,?)", [
        ("NASDAQ:MIMI", "MIMI", 7, dt.date(2026, 10, 9), dt.datetime(2026, 10, 12, 23, tzinfo=UTC)),
        ("NASDAQ:AXNX", "AXNX", 7, dt.date(2026, 10, 9), dt.datetime(2026, 10, 14, 0, 30, tzinfo=UTC)),
        ("NYSE:LHX", "LHX", 9, dt.date(2026, 10, 9), dt.datetime(2026, 10, 12, 22, tzinfo=UTC))])
    db.close()
    return path


def test_a_vintage_that_hides_stocks_is_refused_and_a_renamed_stock_counts_once(tmp_path: Path) -> None:
    path = store(tmp_path / "broad.duckdb")
    with pytest.raises(ValueError, match="hides 1 stocks"):
        vh._ids(path, dt.datetime(2026, 10, 14, tzinfo=UTC))
    assert vh._ids(path, dt.datetime(2026, 10, 14, 1, tzinfo=UTC)) == ["NASDAQ:AXNX", "NYSE:LHX"]
