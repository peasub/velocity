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
