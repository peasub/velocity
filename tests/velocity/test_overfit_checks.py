"""S08-P07: the overfitting-check script's inputs are the verdict reports' own numbers, its costs are the study cost
code's, and its headline holds (scripts/run_overfit_checks.py)."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("run_overfit_checks", ROOT / "scripts" / "run_overfit_checks.py")
oc = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = oc  # a dataclass with string annotations looks its module up while it is built
_spec.loader.exec_module(oc)  # type: ignore[union-attr]


@pytest.mark.parametrize("trial", oc.TRIALS, ids=lambda t: f"{t.study}:{t.line}")
def test_every_input_is_on_its_report_line(trial) -> None:
    lines = (ROOT / oc.STUDIES / trial.source).read_text(encoding="utf-8").splitlines()
    assert trial.quote in lines[trial.line - 1]
    if trial.mean is not None:  # the transcribed numbers are the quoted ones
        assert oc.amount(trial, trial.mean) in trial.quote
        assert f"{oc.amount(trial, trial.lo)} to {oc.amount(trial, trial.hi)}" in trial.quote


def test_the_reports_were_never_edited_after_the_verdict_runs() -> None:
    """The inputs come from the reports as committed by the verdict runs (0ac2c03, b18aba3): a report is never
    edited (PROTOCOL.md §3), so its first line still names the verdict period."""
    for name in {t.source for t in oc.TRIALS}:
        first = (ROOT / oc.STUDIES / name).read_text(encoding="utf-8").splitlines()[0]
        assert "verdict period (2019-01-01 to 2026-12-31)" in first


def test_the_ledger_counts_the_registered_comparisons_and_stays_in_budget() -> None:
    assert oc.N_TRIALS == len(oc.TRIALS)
    assert all(spent <= budget for _, budget, spent, _ in oc.BUDGETS)
    per_study = {s: sum(1 for t in oc.TRIALS if t.study == s) for s, *_ in oc.BUDGETS}
    assert per_study == {s: spent for s, _, spent, _ in oc.BUDGETS}
    assert sum(1 for t in oc.TRIALS if t.role == "primary") == 6  # VH-01 to VH-04 one each, VH-06 two


@pytest.mark.parametrize("notional", [oc.D18_TRADE, oc.STUDY_TRADE])
@pytest.mark.parametrize("price", oc.PRICES)
def test_the_written_out_cost_is_the_study_cost(price: float, notional: float) -> None:
    assert oc.explicit_cost(price, notional) == pytest.approx(oc.study_cost(price, notional), abs=1e-9)


def test_the_d18_costs_pinned() -> None:
    """At $150: 30 shares of a $5 stock cost $1 a side plus 0.2% slippage; one $80 share pays the 1% cap, or $1 a
    side if IBKR's minimum always applies (UNVERIFIED). At $10,000 a $50 stock pays $1 a side."""
    # paid 30 x 5.005 + 1.00 = 151.15; got 30 x 4.995 - 1.01 (commission, SEC, CAT and TAF) = 148.84: -1.528%
    assert oc.study_cost(5, 150) == pytest.approx((1 - 148.84 / 151.15) * 100, abs=1e-6)
    assert oc.round_trip_cost(80, 150) == (1, 80, pytest.approx(2.18, abs=0.01))
    assert oc.round_trip_cost(80, 150, one_dollar_floor=True)[2] == pytest.approx(2.66, abs=0.01)
    assert oc.study_cost(50, 10_000) == pytest.approx(0.22, abs=0.01)
    rows = oc.cost_rows()
    assert [r["refused"] for r in rows] == [p > 150 for p in oc.PRICES]
    assert all(r["addon"] > 1.0 for r in rows if not r["refused"])  # every D18 trade costs a point or more extra


def test_no_trial_reaches_the_promotion_bar() -> None:
    """PROTOCOL.md §1: DSR >= 0.95 for a rule promoted to the strategy. None reaches it at the registered N."""
    rows = oc.sharpe_rows()
    assert all(r["dsr_null"] < 0.95 and r["dsr_emp"] < 0.95 for r in rows if r["sr"] is not None)
    best = max((r for r in rows if r["sr"] is not None), key=lambda r: r["sr"])
    assert best["trial"].arm == "12-1 momentum > 0 vs all" and best["trial"].role == "secondary"
    assert best["psr"] > 0.95  # undeflated it would pass, which is why deflation is applied


def test_the_report_tables_render() -> None:
    text = oc.render()
    assert "### Deflated Sharpe ratio, N = 13 trials" in text
    assert "| VH-06 | B: no buy into a release within 21 sessions | primary | 402 | -15.4 bp |" in text
    assert "(D18 refuses: one share is above $150)" in text
    assert "-0.000" not in text
