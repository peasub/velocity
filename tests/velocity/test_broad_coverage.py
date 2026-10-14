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



def test_the_report_and_the_study_panel_read_volume_the_same_way(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """S08-P10 review rounds 2 and 3 (G4, H1, H3): one lot per stock and pull, from its whole history, in both the
    coverage SQL and the panel: a $2,900 stock (10-share lots), a stock that crossed $1,000 after March (March sets
    40-share lots), a stock with a break in its bars, and a stock pulled twice under different lots."""
    import pandas as pd
    from velocity.data.volume import lot_factors
    from velocity.studies.panel import add_features, load_panel, split_series
    utc = dt.timezone.utc
    october, april = dt.datetime(2026, 10, 13, 22, tzinfo=utc), dt.datetime(2026, 4, 20, 22, tzinfo=utc)
    def bars(sid, start, end, close, volume, pulled):  # type: ignore[no-untyped-def]
        return [(sid, d.date(), close(d), volume, pulled) for d in pd.bdate_range(start, end)]
    rows = bars("NYSE:AZO", "2026-03-02", "2026-10-12", lambda d: 2_900.0, 10_000, october)  # $29M stored: $2.9M
    rows += bars("NYSE:LHX", "2026-03-02", "2026-10-12", lambda d: 238.0, 100_000, october)  # 100-share lots
    rows += bars("NYSE:LLY", "2026-03-02", "2026-10-12", lambda d: 980.0 if d.month < 6 else 1_180.0, 15_000, october)
    rows += bars("NYSE:TEVA", "2026-03-02", "2026-04-30", lambda d: 300.0, 50_000, october)
    rows += bars("NYSE:TEVA", "2026-08-03", "2026-10-12", lambda d: 200.0, 50_000, october)  # a break: series #2 at
    # $200 would get 100-share lots on its own; the stock's March $300 sets 40 for both series (round 4, I2)
    rows += bars("NYSE:MPC", "2025-09-01", "2026-04-17", lambda d: 200.0 if d < pd.Timestamp("2026-03-01") else 460.0,
                 30_000, april)  # pulled in April: September 2025's $200 sets 100-share lots
    rows += bars("NYSE:MPC", "2026-04-20", "2026-10-12", lambda d: 460.0, 30_000, october)  # March 2026's $460: 40
    path = tmp_path / "broad.duckdb"
    db = duckdb.connect(str(path))
    db.execute("""CREATE TABLE daily_bar (security_id TEXT, session DATE, open DOUBLE, high DOUBLE, low DOUBLE,
                  close DOUBLE, volume BIGINT, quality TEXT, con_id BIGINT, known_at TIMESTAMPTZ)""")
    db.executemany("INSERT INTO daily_bar VALUES (?,?,?,?,?,?,?,?,?,?)",
                   [(s, d, c, c, c, c, v, "OK", hash(s) % 1000, k) for s, d, c, v, k in rows])
    factors = {(r.security_id, r.pulled): r.factor for r in lot_factors(db).itertuples()}
    assert factors[("NYSE:AZO", october.date())] == 0.1 and factors[("NYSE:LHX", october.date())] == 1.0
    assert factors[("NYSE:LLY", october.date())] == 0.4  # March's $980: 40 shares, though it trades at $1,180 now
    assert factors[("NYSE:TEVA", october.date())] == 0.4  # one lot for the stock, across its break
    assert factors[("NYSE:MPC", april.date())] == 1.0 and factors[("NYSE:MPC", october.date())] == 0.4
    c = bc.coverage(db)
    db.close()
    panel = add_features(split_series(load_panel(path, dt.date(2025, 9, 1), dt.date(2026, 10, 12),
                                                 dt.datetime(2026, 10, 14, tzinfo=utc))))
    last = panel[panel["session"] == panel["session"].max()]
    eligible = sorted(s.split("#")[0] for s in last.loc[last["eligible"], "security_id"])
    assert c["floor"][-1][3] == len(eligible)
    assert eligible == ["NYSE:LHX", "NYSE:LLY", "NYSE:MPC"]  # AZO $2.9M and TEVA#2 $4M of shares fall short
