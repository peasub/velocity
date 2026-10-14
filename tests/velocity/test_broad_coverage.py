"""S08-P08: the coverage report's numbers, from a small store (scripts/broad_coverage.py)."""

from __future__ import annotations

import datetime as dt
import importlib.util
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("broad_coverage", ROOT / "scripts" / "broad_coverage.py")
bc = importlib.util.module_from_spec(_spec)
PULLED_2025 = dt.datetime(2026, 1, 5, tzinfo=dt.timezone.utc)  # a pull in the 100-share era for these prices
_spec.loader.exec_module(bc)  # type: ignore[union-attr]


def store(rows: list[tuple]) -> duckdb.DuckDBPyConnection:
    db = duckdb.connect(":memory:")
    db.execute("CREATE TABLE daily_bar (security_id TEXT, session DATE, close DOUBLE, volume BIGINT, quality TEXT, "
               "con_id BIGINT, known_at TIMESTAMPTZ)")
    db.executemany("INSERT INTO daily_bar VALUES (?,?,?,?,?,?,?)",
                   [(*r[:5], hash(r[0]) % 1000, r[5] if len(r) > 5 else PULLED_2025) for r in rows])
    return db


def test_the_floor_reads_only_the_twenty_sessions_up_to_each_year_end() -> None:
    days = [dt.date(2025, 12, 1) + dt.timedelta(days=i) for i in range(31)]  # 2025-12-01 .. 12-31
    rows = [("NYSE:BIG", d, 50.0, 200_000, "OK") for d in days]  # $10M a day
    rows += [("NYSE:THIN", d, 50.0, 1_000, "OK") for d in days]  # $50k a day
    rows += [("NYSE:NEW", d, 50.0, 200_000, "OK") for d in days[-5:]]  # only 5 sessions: no 20-day average yet
    rows += [("NYSE:CHEAP", d, 4.0, 5_000_000, "SUSPECT" if d == days[0] else "OK") for d in days]  # under $5
    rows += [("NYSE:FIVE", d, 5.0, 1_000_000, "OK") for d in days]  # exactly $5 and $5M a day: eligible (F7)
    c = bc.coverage(store(rows))
    assert c["stocks"] == 5 and c["flagged"] == 1 and c["floor"] == [(2025, dt.date(2025, 12, 31), 5, 2)]
    text = bc.report(c, [{"status": "US", "security_id": s, "type": "COMMON"}
                         for s in ("NYSE:BIG", "NYSE:THIN", "NYSE:NEW", "NYSE:CHEAP", "NYSE:FIVE", "NYSE:NONE")],
                     dt.date(2026, 10, 14), {"out_of_range": (1, 9), "refused": {"NONE"}})
    assert "Listed but without any bar: 1 (NYSE:NONE); IBKR refused 1 of them" in text and "Survivorship bias" in text
    assert "| COMMON | 6 | 5 |" in text and "OUT_OF_RANGE: 9 bars of 1 stocks" in text  # the type table (F7)
    assert "median 0.1 years" in text and "0 stocks have 5 years" in text  # history counted in bars: 31 bars is 0.1 of a 252-bar year



def test_the_report_and_the_study_panel_read_volume_the_same_way() -> None:
    """S08-P10 review round 2, G4: a $2,900 stock pulled in October 2026 is counted in 10-share lots in both the
    coverage SQL and the panel, so its $29M of stored dollar volume a day is $2.9M of shares: not eligible."""
    import pandas as pd
    from velocity.studies.panel import add_features
    pulled = dt.datetime(2026, 10, 13, 22, tzinfo=dt.timezone.utc)
    days = [d.date() for d in pd.bdate_range("2026-03-02", "2026-10-12")]
    rows = [("NYSE:AZO", d, 2_900.0, 10_000, "OK", pulled) for d in days]
    rows += [("NYSE:LHX", d, 238.0, 100_000, "OK", pulled) for d in days]  # $23.8M a day, 100-share lots: eligible
    rows += [("NYSE:LLY", d, 980.0, 6_000, "OK", pulled) for d in days]  # $5.9M stored, 40-share lots: $2.4M, not
    c = bc.coverage(store(rows))
    frame = pd.DataFrame([{"security_id": s, "session": pd.Timestamp(d), "open": p, "high": p, "low": p, "close": p,
                           "volume": float(v), "known_at": k} for s, d, p, v, _, k in rows])
    panel = add_features(frame)
    last = panel[panel["session"] == panel["session"].max()]
    assert c["floor"][-1][3] == int(last["eligible"].sum()) == 1
    assert bool(last.loc[last["security_id"] == "NYSE:LHX", "eligible"].iloc[0])
