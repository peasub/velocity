"""S08-P07: the overfitting-check script's inputs are the verdict reports' own numbers, its costs are the study cost
code's, and its headline holds (scripts/run_overfit_checks.py)."""

from __future__ import annotations

import hashlib
import importlib.util
import random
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


# The verdict reports byte for byte as their runs committed them (6511937, 94b8009; Juno's S08-P07 review checked
# them against those commits). A report is never edited (PROTOCOL.md §3); the clone is shallow, so the pin is the
# hash, not git history (Juno's P3-3).
VERDICT_SHA256 = {
    "VH01_RESULT_VERDICT_2026-10-14.md": "45dd1acb48a0681c564b7704942981f1b58afa14c99ee3d3b016b51011e56dea",
    "VH02_RESULT_VERDICT_2026-10-14.md": "1356acc669a91c2fd8149b84b8f667ccea953afbf3388ed66c41c608de958ab6",
    "VH03_RESULT_VERDICT_2026-10-14.md": "ba4f56b8d9db3945423e652eb09d6e539b74b5d48e064289b7c99c84db989d9e",
    "VH04_RESULT_VERDICT_2026-10-14.md": "a7c5c960dc3d6ff4aa932668e456c1b974dd2d70bbea7915818abda25ce10810",
    "VH06_RESULT_VERDICT_2026-10-14.md": "11af2deb73820d4aec07f16ca2fcfa63207acc8f899b8be86e8a5e4e0af713f5",
}


def test_the_inputs_are_the_verdict_reports_byte_for_byte() -> None:
    assert {t.source for t in oc.TRIALS} == set(VERDICT_SHA256)
    for name, digest in VERDICT_SHA256.items():
        assert hashlib.sha256((ROOT / oc.STUDIES / name).read_bytes()).hexdigest() == digest, name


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


def test_the_written_out_cost_is_the_study_cost_off_the_grid_too() -> None:
    """The dense scan reads ``explicit_cost``; on 300 random cents from $5 to $150 it equals the study code."""
    rng = random.Random(20261112)
    for c in rng.sample(range(500, 15_001), 300):
        for notional in (oc.D18_TRADE, oc.STUDY_TRADE):
            assert oc.explicit_cost(c / 100, notional) == pytest.approx(oc.study_cost(c / 100, notional), abs=1e-9)


def test_the_cost_envelope_covers_every_cent() -> None:
    """Juno's P2-1: one share just above $75 costs 2.60 points extra under the $1-floor reading, which the 12 grid
    prices missed (their largest was 2.44 at $80); the 1%-cap reading peaks at 1.96."""
    env = oc.envelope()
    assert (round(env.low, 2), env.low_price) == (1.12, 5.0)
    assert (round(env.high, 2), env.high_price) == (2.60, 75.01)
    assert round(env.high_cap, 2) == 1.96
    grid = oc.cost_rows()
    assert env.high > max(r["addon_floor"] for r in grid if not r["refused"])
    text = oc.render()
    assert "-2.12% to -0.64%" in text and "+0.59 to +1.36" in text


def test_d18_sizing_follows_the_risk_engines_rule() -> None:
    """Juno's P2-2: D18 sizes by the $5 planned loss after costs, so a wider stop means a smaller position, and the
    $1-floor reading (UNVERIFIED) shrinks it further."""
    assert oc.d18_shares(10, 0.018) == 14  # 15 shares would lose $5.0x
    assert (oc.d18_shares(10, 0.03), oc.d18_shares(10, 0.03, cap=False)) == (9, 9)
    assert (oc.d18_shares(10, 0.05), oc.d18_shares(10, 0.05, cap=False)) == (7, 5)
    assert (oc.d18_shares(10, 0.08), oc.d18_shares(10, 0.08, cap=False)) == (4, 3)
    assert oc.d18_shares(40, 0.12) == 0  # one share already loses more than $5: no trade
    assert oc.d18_shares(200, 0.01) == 0  # one share is above the $150 cap


@pytest.mark.parametrize("price, stop", [(10, 0.03), (10, 0.08), (25, 0.05), (7.5, 0.12)])
@pytest.mark.parametrize("cap", [True, False])
def test_d18_shares_are_the_most_within_five_dollars(price: float, stop: float, cap: bool) -> None:
    q = oc.d18_shares(price, stop, cap=cap)
    schedule = oc.Schedule() if cap else oc.FLOOR_SCHEDULE
    px = oc.Decimal(str(price))
    stop_px = px * (1 - oc.Decimal(str(stop)))

    def loss(n: int) -> oc.Decimal:
        return (oc.Decimal(n) * (px - stop_px) + oc.cost(oc.Side.BUY, n, px, oc.EXIT_DAY, schedule).total
                + oc.cost(oc.Side.SELL, n, stop_px, oc.EXIT_DAY, schedule).total)

    assert q == 0 or loss(q) <= 5
    assert (q + 1) * price > 150 or loss(q + 1) > 5


def test_rounding_moves_the_largest_trials_dsr_a_little() -> None:
    """Juno's P3-1: t 1.75 to 1.89, DSR 0.52 to 0.57, for VH-01's 12-1 momentum."""
    best = next(t for t in oc.TRIALS if t.arm == "12-1 momentum > 0 vs all")
    t_lo, t_hi, d_lo, d_hi = oc.rounding_bounds(best)
    assert (round(t_lo, 2), round(t_hi, 2)) == (1.75, 1.89)
    assert (round(d_lo, 2), round(d_hi, 2)) == (0.52, 0.57)
    assert d_hi < 0.95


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
    assert "| All | 14 | 13 | 13 return comparisons + 1 hit-rate test |" in text  # Juno's P3-7
    assert "### D18 sizing: at most $5 lost at the stop after costs, at most $150 a position" in text
    assert "-0.000" not in text
