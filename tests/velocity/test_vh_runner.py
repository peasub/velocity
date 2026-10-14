"""S08-P02: the VH runner's summaries, Holm, the block bootstrap and the one-verdict-run guard (Juno's VH verdict
readiness review, part 5: none of these had a test)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from velocity.studies.stats import week_bootstrap

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("run_vh_studies", ROOT / "scripts" / "run_vh_studies.py")
vh = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(vh)  # type: ignore[union-attr]


def test_holm_adjusts_in_order_and_never_lowers_a_p() -> None:
    assert vh.holm([0.01, 0.04, 0.03]) == pytest.approx([0.03, 0.06, 0.06])
    assert vh.holm([0.5]) == [0.5]


def test_blocks_widen_the_interval_of_overlapping_weeks() -> None:
    """Weekly values that move together for four weeks: blocks of 4 give a wider interval than single weeks."""
    rng = np.random.default_rng(1)
    shocks = rng.normal(0, 0.01, 200)
    overlapping = [float(shocks[i:i + 4].mean()) for i in range(197)]
    single, blocks = week_bootstrap(overlapping), week_bootstrap(overlapping, block=4)
    assert single.mean == blocks.mean
    assert (blocks.hi - blocks.lo) > 1.3 * (single.hi - single.lo)


def signals() -> pd.DataFrame:
    weeks = [f"2020-W{w:02d}" for w in range(1, 41)]
    rows = []
    for k, week in enumerate(weeks):
        day = pd.Timestamp("2020-01-03") + pd.Timedelta(weeks=k)
        rows += [{"security_id": "NYSE:A", "session": day, "week": week, "up": True, "golden": True, "mom": True,
                  "net": 0.02 + 0.001 * (k % 3), "net_2x": 0.019 + 0.001 * (k % 3)},
                 {"security_id": "NYSE:B", "session": day, "week": week, "up": False, "golden": False, "mom": False,
                  "net": -0.01, "net_2x": -0.011}]
    return pd.DataFrame(rows)


def test_vh01_reports_the_rule_against_all_with_its_label_and_the_control_beside_spy() -> None:
    sig = signals()
    spy = pd.Series(0.01, index=sig["session"].unique())
    picks = pd.DataFrame({"run": ["2020-01-10", "2020-03-01"], "ticker": ["A", "ZZZ"]})
    text = "\n".join(vh.vh01(sig, "verdict", spy, picks))
    assert "UP (close > SMA200), primary vs all" in text and "**Primary verdict: PASS**" in text
    assert "evidence: PROVEN on this universe from 2019-01-01" in text
    assert "SPY over the same sessions 1.00%" in text
    assert "1 of 1 eligible picks (100%); 1 picks were not eligible" in text
    assert "design run, no verdict" in "\n".join(vh.vh01(sig, "design", spy, picks))


def test_a_verdict_run_is_refused_outside_docs_studies_and_when_one_exists(tmp_path: Path, monkeypatch) -> None:
    with pytest.raises(SystemExit, match="writes under"):
        vh.main(["--db", "x", "--spy-db", "y", "--period", "verdict", "--out-dir", str(tmp_path)])
    fake_root = tmp_path / "repo"
    (fake_root / "docs" / "studies" / "old").mkdir(parents=True)
    (fake_root / "docs" / "studies" / "old" / "VH01_RESULT_VERDICT_2026-10-15.md").write_text("x", encoding="utf-8")
    monkeypatch.setattr(vh, "ROOT", fake_root)
    with pytest.raises(SystemExit, match="never repeated"):
        vh.main(["--db", "x", "--spy-db", "y", "--period", "verdict", "--out-dir", str(fake_root / "docs" / "studies")])


def test_vh04_judges_by_its_two_bars() -> None:
    assert vh.judge(((0.05, -0.40), (0.045, -0.20), None))[0] == "PASS"  # 50% cut for half a point of CAGR
    assert vh.judge(((0.05, -0.40), (0.01, -0.20), None))[0] == "FAIL"  # costs 4 points
    assert vh.judge(((0.05, -0.40), (0.05, -0.38), None))[0] == "FAIL"  # a 5% cut
    assert vh.judge(((0.05, -0.40), (0.03, -0.30), None))[0] == "INCONCLUSIVE"


def trades(exit_day: str, entry: float = 50.0) -> pd.DataFrame:
    sessions = [pd.Timestamp("2026-10-01"), pd.Timestamp("2026-10-02")]
    return pd.DataFrame([{"session": pd.Timestamp("2026-09-30"), "close_sessions": sessions, "closes": [50.0, 51.0],
                          "entry_open": entry, "exit_open": 52.0, "exit_session": pd.Timestamp(exit_day), "net": 0.03}])


def test_a_position_whose_exit_day_has_no_spy_bar_is_sold_the_next_calendar_day() -> None:
    """Round 2, item 7: a hold exiting on a day the calendar lacks is sold on the next day, for the same cash as on
    its own day (round 3, R3-4: an exact comparison, which fails if a missed day leaves it marked)."""
    days = ("2026-10-01", "2026-10-02", "2026-10-05", "2026-10-13", "2026-10-14")
    full = vh.portfolio(trades("2026-10-13"), {}, [pd.Timestamp(d) for d in days])
    gap = vh.portfolio(trades("2026-10-13"), {}, [pd.Timestamp(d) for d in days if d != "2026-10-13"])
    assert gap.iloc[-1] == pytest.approx(full.iloc[-1]) and full.iloc[-1] != pytest.approx(full.iloc[-3])


def test_vh04_s_calendar_reaches_exits_after_spy_s_last_bar() -> None:
    """Round 3, R3-1: SPY's last bar at the vintage is 2026-10-09; positions exiting 2026-10-12 must still be sold."""
    up = trades("2026-10-12")
    spy = pd.DataFrame({"session": pd.to_datetime(["2026-09-30", "2026-10-02", "2026-10-09"])})
    cal = vh.vh04_calendar(up, spy)
    assert cal == [pd.Timestamp(d) for d in ("2026-09-30", "2026-10-01", "2026-10-02", "2026-10-09", "2026-10-12")]
    curve = vh.portfolio(up, {}, cal)
    sold = vh.portfolio(up, {}, cal + [pd.Timestamp("2026-10-13")])
    assert curve.iloc[-1] == pytest.approx(sold.iloc[-1])  # nothing left to sell after 10-12


def test_an_entry_priced_above_one_slot_is_counted_as_skipped() -> None:
    skipped: list[float] = []
    cal = [pd.Timestamp(d) for d in ("2026-10-01", "2026-10-02", "2026-10-05")]
    vh.portfolio(trades("2026-10-05", entry=9_000.0), {}, cal, skipped=skipped)  # a $5,000 slot buys 0 shares
    assert skipped == [("price", 0.03)]


def test_vix_closes_read_cboe_s_file(tmp_path: Path, monkeypatch) -> None:
    (tmp_path / "VIX_History_20261014T000000Z.csv").write_text(
        "DATE,OPEN,HIGH,LOW,CLOSE\n10/12/2026,15.39,15.53,15.11,15.21\n10/13/2026,15.61,15.61,15.17,15.27\n",
        encoding="utf-8")
    monkeypatch.setattr(vh, "VIX_DIR", tmp_path)
    vix = vh.vix_closes()
    assert vix[pd.Timestamp("2026-10-13")] == 15.27 and len(vix) == 2


def test_vh02_and_vh03_report_their_lines() -> None:
    sig = signals()
    up = sig[sig["up"]].copy()
    for arm, extra in (("A", 0.001), ("B", 0.0), ("A2", -0.001)):
        up[f"{arm}_net"], up[f"{arm}_net_2x"], up[f"{arm}_days"] = up["net"] + extra, up["net_2x"] + extra, 20.0
    up["L1_net"], up["L1_net_2x"], up["L05_net"], up["L05_net_2x"] = up["net"], up["net_2x"], up["net"], up["net_2x"]
    up["L1_fill"], up["L05_fill"] = 1.0, 1.0
    spy = pd.Series(0.01, index=sig["session"].unique())
    two = "\n".join(vh.vh02(up, "verdict", spy))
    assert "A: 3×ATR trail + 40 sessions vs hold 20 (primary)" in two and " bp, hold " in two and "(gross, price only)" in two
    three = "\n".join(vh.vh03(up, "verdict", spy))
    assert "Limit at close − 1×ATR" in three and "SI2601-zone limit (descriptive): not run" in three


def test_a_verdict_run_is_refused_from_a_tree_with_untracked_files(tmp_path: Path, monkeypatch) -> None:
    """Round 2, item 1: a dirty tree, untracked files included, stops the verdict run before any data is read."""
    import subprocess
    fake_root = tmp_path / "repo"
    (fake_root / "docs" / "studies").mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(fake_root)], check=True)
    (fake_root / "scratch.txt").write_text("x", encoding="utf-8")
    monkeypatch.setattr(vh, "ROOT", fake_root)
    with pytest.raises(SystemExit, match="clean tree"):
        vh.main(["--db", "x", "--spy-db", "y", "--period", "verdict", "--out-dir", str(fake_root / "docs" / "studies")])


def test_entries_not_bought_are_reported_per_arm_and_reason() -> None:
    line = vh.not_bought({"unfiltered": [("price", 0.1), ("price", -0.3), ("cash", 0.02)], "filtered": []})
    assert line == ("Entries not bought, at 10 bps: unfiltered: 2 split-adjusted price above one slot (mean net -10.00%), "
                    "1 order and fees above the cash left (mean net 2.00%); filtered: 0 split-adjusted price above one "
                    "slot, 0 order and fees above the cash left.")


def repo(tmp_path: Path) -> Path:
    """A git repository with one commit and an empty docs/studies (git log needs a commit)."""
    import subprocess
    root = tmp_path / "repo"
    (root / "docs" / "studies").mkdir(parents=True)
    (root / "README").write_text("x", encoding="utf-8")
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    commit(root, "init")
    return root


def commit(root: Path, msg: str) -> None:
    import subprocess
    subprocess.run(["git", "-C", str(root), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(root), "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", msg], check=True)


def test_a_verdict_file_anywhere_in_git_history_refuses_the_run(tmp_path: Path, monkeypatch) -> None:
    """Round 3, R3-4: a verdict file committed and then deleted still refuses a second run."""
    root = repo(tmp_path)
    report = root / "docs" / "studies" / "VH02_RESULT_VERDICT_2026-10-15.md"
    report.write_text("x", encoding="utf-8")
    commit(root, "verdict")
    report.unlink()
    commit(root, "gone")
    monkeypatch.setattr(vh, "ROOT", root)
    with pytest.raises(SystemExit, match="never repeated"):
        vh.verdict_guard(root / "docs" / "studies")


def test_the_guard_stops_when_git_cannot_answer(tmp_path: Path, monkeypatch) -> None:
    """Round 3, R3-5: a folder that is not a repository is not a clean tree."""
    (tmp_path / "docs" / "studies").mkdir(parents=True)
    monkeypatch.setattr(vh, "ROOT", tmp_path)
    with pytest.raises(SystemExit, match="needs git's answer"):
        vh.verdict_guard(tmp_path / "docs" / "studies")


def test_a_verdict_run_with_no_vix_history_stops_before_reading_data(tmp_path: Path, monkeypatch) -> None:
    root = repo(tmp_path)
    monkeypatch.setattr(vh, "ROOT", root)
    monkeypatch.setattr(vh, "VIX_DIR", tmp_path / "no-vix")
    monkeypatch.setattr(vh, "build_signals", lambda *a, **k: pytest.fail("data was read"))
    with pytest.raises(SystemExit, match="VIX history"):
        vh.main(["--db", "x", "--spy-db", "y", "--period", "verdict", "--out-dir", str(root / "docs" / "studies")])


def test_provenance_names_the_stores_passed_and_the_vix_file(tmp_path: Path) -> None:
    import hashlib
    vix = tmp_path / "VIX_History_20261014T000000Z.csv"
    vix.write_text("DATE,OPEN,HIGH,LOW,CLOSE\n", encoding="utf-8")
    text = vh.provenance(Path("/a/other.duckdb"), Path("/b/spy.duckdb"), vix)
    assert "`other.duckdb` and `spy.duckdb` (SPY)" in text and vix.name in text
    assert hashlib.sha256(vix.read_bytes()).hexdigest()[:16] in text and "moving blocks of 4 weeks" in text


def test_vh02_s_tail_check_reads_only_entries_every_arm_has() -> None:
    """Round 3, R3-2: the last weeks have a control but no arm; the worst 5% compares the same entries."""
    sig = signals()
    up = sig[sig["up"]].copy().reset_index(drop=True)
    for arm in ("A", "B", "A2"):
        up[f"{arm}_net"], up[f"{arm}_net_2x"], up[f"{arm}_days"] = up["net"], up["net_2x"], 20.0
    up["L1_net"] = up["L1_net_2x"] = up["L05_net"] = up["L05_net_2x"] = up["net"]
    late = up.index[-4:]
    up.loc[late, "net"], up.loc[late, "net_2x"] = -0.5, -0.5  # four control-only trades, very bad
    up.loc[late, ["A_net", "A_net_2x", "B_net", "B_net_2x", "A2_net", "A2_net_2x"]] = np.nan
    text = "\n".join(vh.vh02(up, "verdict", pd.Series(0.01, index=sig["session"].unique())))
    assert "on the 36 entries that have both: A 2.00%, hold 2.00%" in text
