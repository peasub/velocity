"""S08-P09: VH-06's arms on a stock whose releases and gaps are known (docs/studies/VH06_PREREG.md, Changes,
2026-10-14), and the runner's guards."""

from __future__ import annotations

import datetime as dt
import importlib.util
import subprocess
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from velocity.data.calendar import MarketCalendar
from velocity.studies import vh06

ROOT = Path(__file__).resolve().parents[2]
UTC = dt.timezone.utc
CAL = vh06.FastSessions(dt.date(2013, 1, 1), dt.date(2017, 12, 31))
QUARTERS = [dt.date(2014, 1, 7) + dt.timedelta(days=91 * k) for k in range(11)]  # Tuesdays, 2014-01-07 to 2016-07-05


def releases(days: list[dt.date]) -> vh06.Releases:
    """Releases at 12:00 UTC, before the open, so each reacts the same session."""
    times = [dt.datetime.combine(d, dt.time(12), UTC) for d in days]
    return vh06.Releases.build(times, times, CAL)


def stock(gap_on: dt.date | None = None) -> pd.DataFrame:
    """Flat at 100 from 2015-01-02 to 2016-06-30, every session eligible, with one 12% down opening gap."""
    days = CAL.sessions(dt.date(2015, 1, 2), dt.date(2016, 6, 30))
    g = pd.DataFrame({"security_id": "NYSE:TEST", "session": pd.to_datetime(days), "open": 100.0, "close": 100.0,
                      "atr14": 1.0, "sma200": 90.0, "eligible": True})
    if gap_on is not None:
        g.loc[g["session"] == pd.Timestamp(gap_on), "open"] = 88.0
    return g


def signal(day: str, rel: vh06.Releases | None, gap_on: dt.date | None = None) -> dict:
    g = stock(gap_on)
    ends = {pd.Timestamp(day)}
    rows, opens, dates = vh06.stock_signals(g, pd.Timestamp(day), pd.Timestamp(day), ends, rel, CAL)
    assert len(rows) == 1 and len(opens[0]) == 21 and len(dates[0]) == 21
    return rows[0]


def test_fast_sessions_answer_as_the_market_calendar_does() -> None:
    cal = MarketCalendar()
    start, end = dt.date(2016, 3, 1), dt.date(2016, 4, 30)
    assert CAL.sessions(start, end) == cal.sessions(start, end)
    assert all(CAL.open_utc(d) == cal.open_utc(d) and CAL.close_utc(d) == cal.close_utc(d) for d in cal.sessions(start, end))
    with pytest.raises(ValueError):
        CAL.sessions(dt.date(2012, 1, 1), dt.date(2012, 2, 1))


def test_cik_map_reads_the_load_table_and_the_last_row_wins() -> None:
    lines = ["| NASDAQ:AACG | 1420529 ATA Creativity Global | 0 (0 new) | 0 | none | 0 (none) | 0 |",
             "progress line", "| NYSE:X | 1 Old | x |", "| NYSE:X | 2 New | x |"]
    assert vh06.cik_map(lines) == {"NASDAQ:AACG": 1420529, "NYSE:X": 2}


def test_a_release_expected_inside_the_hold_is_blocked_avoided_by_c_and_hits_a() -> None:
    """Quarterly releases make 2016-04-05 expected. The signal of Friday 2016-03-18 enters 03-21 and holds to the exit
    20 sessions later; the release reacts at 04-05's open with a 12% gap."""
    s = signal("2016-03-18", releases(QUARTERS), gap_on=dt.date(2016, 4, 5))
    assert s["source"] == "ESTIMATED" and not s["unknown"]
    assert s["b"] and not s["b10"]  # 04-05 is the 11th session after the signal close: past the interim 10
    assert s["actual_in"] and s["expected_in"] and s["err"] == 0
    assert s["hit"] and s["hit5"] and s["any"]
    assert s["c_exit_session"] == pd.Timestamp("2016-04-04") and not s["c_hit"] and not s["c_any"]


def test_a_release_overdue_at_the_signal_is_blocked_and_c_never_buys() -> None:
    s = signal("2016-04-15", releases(QUARTERS[:9]))  # 2016-04-05 expected, not come: OVERDUE
    assert s["source"] == "OVERDUE" and s["b"] and s["b10"] and s["expected_in"] and s["c_off"] == 0


def test_a_stock_with_no_release_history_is_date_unknown_and_kept() -> None:
    s = signal("2016-03-18", None, gap_on=dt.date(2016, 4, 5))
    assert s["unknown"] and not s["b"] and not s["hit"] and s["any"] and s["c_off"] == vh06.HOLD


def test_c_never_bought_earns_zero_and_the_week_is_iso() -> None:
    sig = pd.DataFrame({"session": pd.to_datetime(["2016-03-18", "2016-03-18"]), "entry_open": [100.0, 100.0],
                        "exit_open": [110.0, 110.0], "exit_session": pd.to_datetime(["2016-04-18"] * 2),
                        "c_exit_open": [100.0, 105.0], "c_exit_session": pd.to_datetime(["2016-03-21", "2016-04-04"]),
                        "c_off": [0, 10]})
    out = vh06.add_returns(sig)
    assert out["c_net"].iat[0] == 0.0 and 0.04 < out["c_net"].iat[1] < 0.05 and out["week"].iat[0] == "2016-W11"


def test_the_placebo_draws_from_c_s_early_exits_with_its_seed() -> None:
    n = 6
    sig = pd.DataFrame({"security_id": [f"S{k}" for k in range(n)], "session": pd.Timestamp("2016-03-18"),
                        "week": "2016-W11", "entry_open": 100.0, "net": 0.01, "net_2x": 0.008,
                        "actual_in": [True, False, False, False, False, False],
                        "expected_in": [True, True, False, False, False, False],
                        "unknown": [False, False, False, False, False, True], "c_off": [5, 0, 20, 20, 20, 20]})
    opens = np.tile(np.linspace(100, 120, 21), (n, 1))
    dates = np.tile(np.array(CAL.sessions(dt.date(2016, 3, 21), dt.date(2016, 4, 19))[:21], dtype="datetime64[D]"), (n, 1))
    pl = vh06.placebo(sig, opens, dates)
    assert list(pl["security_id"]) == ["S2", "S3", "S4"]  # no actual, no expected, a known date
    assert set(pl["k"]) <= {0, 5}
    assert all((pl["p_net"] == 0.0) == (pl["k"] == 0))
    assert pl.equals(vh06.placebo(sig, opens, dates))


_spec = importlib.util.spec_from_file_location("run_vh06", ROOT / "scripts" / "run_vh06.py")
runner = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(runner)  # type: ignore[union-attr]


def test_the_bars_of_vh06() -> None:
    assert runner.judge(0.60, -0.0005, -0.0008) == "PASS"
    assert runner.judge(0.60, -0.0005, -0.0015) == "INCONCLUSIVE (fails at 2× slippage)"
    assert runner.judge(0.20, 0.0, 0.0) == "FAIL" and runner.judge(0.60, -0.0031, -0.004) == "FAIL"
    assert runner.judge(0.40, -0.0005, -0.0005) == "INCONCLUSIVE"


def test_the_runner_checks_the_pins(tmp_path: Path, monkeypatch) -> None:
    if not runner.ACCEPT.exists():
        pytest.skip("the filer classes live on the study machine")
    assert runner.check_pins() == runner.hashlib.sha256(runner.ACCEPT.read_bytes()).hexdigest()
    text = (ROOT / "docs/studies/VH06_PREREG.md").read_text(encoding="utf-8")
    bad = tmp_path / "VH06_PREREG.md"
    bad.write_text(text.replace("`reaction_session`: `bd3f", "`reaction_session`: `0d3f"), encoding="utf-8")
    with pytest.raises(SystemExit, match="reaction_session"):
        runner.check_pins(bad)
    if all(src.exists() for src in runner.CIK_SOURCES):  # R2-2: a changed CIK-table pin stops the run
        bad.write_text(text.replace("`sec_events.log`, SHA-256 `7e93", "`sec_events.log`, SHA-256 `0e93"), encoding="utf-8")
        with pytest.raises(SystemExit, match="CIK table sec_events.log"):
            runner.check_pins(bad)


def test_a_vh06_verdict_run_is_refused_outside_docs_studies_dirty_or_repeated(tmp_path: Path, monkeypatch) -> None:
    with pytest.raises(SystemExit, match="writes under"):
        runner.verdict_guard(tmp_path)
    fake = tmp_path / "repo"
    (fake / "docs" / "studies").mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(fake)], check=True)
    (fake / "scratch.txt").write_text("x", encoding="utf-8")
    monkeypatch.setattr(runner, "ROOT", fake)
    with pytest.raises(SystemExit, match="clean tree"):
        runner.verdict_guard(fake / "docs" / "studies")
    (fake / "scratch.txt").unlink()
    (fake / "docs" / "studies" / "VH06_RESULT_VERDICT_2026-10-15.md").write_text("x", encoding="utf-8")
    subprocess.run(["git", "-C", str(fake), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(fake), "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "x"], check=True)
    with pytest.raises(SystemExit, match="never repeated"):
        runner.verdict_guard(fake / "docs" / "studies")


def test_a_reaction_expected_at_the_exit_session_is_blocked_at_21_and_c_sells_the_session_before() -> None:
    """Juno's S08-P09 review, F4: 2016-04-05 is 21 sessions after Friday 2016-03-04's close (Good Friday is closed),
    so it is the exit session. A window of 20 would leave it clear."""
    s = signal("2016-03-04", releases(QUARTERS), gap_on=dt.date(2016, 4, 5))
    assert s["b"] and s["expected_in"] and s["hit"]  # the exit sells after that open's gap
    assert s["c_exit_session"] == pd.Timestamp("2016-04-04") and s["c_off"] == 19 and not s["c_hit"]


def test_a_reaction_expected_one_session_after_the_exit_is_clear() -> None:
    s = signal("2016-03-03", releases(QUARTERS), gap_on=dt.date(2016, 4, 5))
    assert not s["b"] and not s["expected_in"] and not s["actual_in"] and not s["hit"] and s["c_off"] == vh06.HOLD


def test_a_reaction_expected_at_the_entry_session_is_blocked_by_b_and_held_by_c() -> None:
    """The entry buys after that open's gap: B still blocks it (ADR-019 counts it), C holds the full hold."""
    s = signal("2016-04-04", releases(QUARTERS), gap_on=dt.date(2016, 4, 5))
    assert s["b"] and not s["expected_in"] and not s["hit"] and s["c_off"] == vh06.HOLD


def test_a_shifted_release_is_public_only_from_its_stored_time() -> None:
    """F4: EDGAR's JSON stored the release 5 hours after it happened; at a close between the two it is not public."""
    true = dt.datetime(2016, 4, 5, 20, 30, tzinfo=UTC)
    rel = vh06.Releases.build([true + dt.timedelta(hours=5)], [true], CAL)
    assert rel.public(dt.datetime(2016, 4, 5, 22, tzinfo=UTC)) == []
    assert rel.public(dt.datetime(2016, 4, 6, 2, tzinfo=UTC)) == [true]


def test_the_cik_map_fills_from_the_si2601_table_and_follows_renames(tmp_path: Path) -> None:
    log = tmp_path / "sec_events.log"
    log.write_text("| NYSE:A | 1 A Corp | 0 |\n| NASDAQ:MIMI | 7 Mimi | 0 |\n", encoding="utf-8")
    table = tmp_path / "SEC_COVERAGE.md"
    table.write_text("| NYSE:A | 99 Old | x |\n| NYSE:LHX | 202058 L3HARRIS | x |\n", encoding="utf-8")
    uni = tmp_path / "u.csv"
    uni.write_text("symbol,status,security_id,con_id\nMIMI,US,NASDAQ:MIMI,5\nAXNX,US,NASDAQ:AXNX,5\nZ,US,NYSE:Z,6\n",
                   encoding="utf-8")
    assert runner.load_ciks((log, table), uni) == {"NYSE:A": 1, "NASDAQ:MIMI": 7, "NYSE:LHX": 202058, "NASDAQ:AXNX": 7}


def test_the_vh06_guard_stops_when_git_cannot_answer(tmp_path: Path, monkeypatch) -> None:
    """F3: a folder that is not a repository is not a clean tree."""
    (tmp_path / "docs" / "studies").mkdir(parents=True)
    monkeypatch.setattr(runner, "ROOT", tmp_path)
    with pytest.raises(SystemExit, match="needs git's answer"):
        runner.verdict_guard(tmp_path / "docs" / "studies")
