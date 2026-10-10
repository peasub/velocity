"""Tests for velocity_resources.stats.study_stats.

Ported from V1 tests/test_s183_audit_loop_upgrade.py::test_study_stats (commit a454538f),
plus known-answer, edge-case and regression tests added during extraction.
"""
from __future__ import annotations

import math
import random

import pytest

from velocity_resources.stats.study_stats import (
    betting_eprocess,
    cluster_bootstrap_ci,
    holm,
    sequential_ship_monitor,
)

# V1's sequential monitor defaults (ETH per-trade bps bounds), now passed explicitly.
V1_BOUNDS = dict(lo=-300.0, hi=150.0)


def _mean_v(rows):
    return sum(x["v"] for x in rows) / len(rows) if rows else None


# ---------------------------------------------------------------- V1 ports


def test_v1_holm_step_down_known_answer():
    assert holm([0.01, 0.04, 0.03, 0.2]) == [0.04, 0.09, 0.09, 0.2]


def test_v1_cluster_bootstrap_resamples_whole_days():
    rng = random.Random(7)
    rows = [{"day": i // 5, "v": rng.gauss(0, 1)} for i in range(100)]
    lo, hi, n = cluster_bootstrap_ci(rows, _mean_v, seed=1)
    assert n == 20 and lo is not None and lo < hi


def test_v1_monitor_anytime_valid_under_null_with_peeking():
    rng = random.Random(7)
    false = 0
    for _ in range(150):
        xs = [max(-300, min(150, rng.gauss(-27.6, 60))) for _ in range(120)]
        m = sum(xs) / len(xs)
        false += sequential_ship_monitor(xs, m, **V1_BOUNDS)["verdict"] != "COLLECTING"
    assert false / 150 <= 0.05


def test_v1_monitor_flags_strong_harm_and_benefit_and_not_three_trades():
    rng = random.Random(11)
    harm = [max(-300, min(150, rng.gauss(-80, 50))) for _ in range(80)]
    assert sequential_ship_monitor(harm, -27.6, **V1_BOUNDS)["verdict"] == "HARM_EVIDENCED"
    good = [max(-300, min(150, rng.gauss(20, 50))) for _ in range(120)]
    assert sequential_ship_monitor(good, -27.6, **V1_BOUNDS)["verdict"] == "BENEFIT_EVIDENCED"
    assert sequential_ship_monitor([-120.1, 70.0, -34.7], -27.6, **V1_BOUNDS)["verdict"] == "COLLECTING"


# ---------------------------------------------------------------- Holm


def test_holm_textbook_example_and_monotone():
    adj = holm([0.01, 0.02, 0.03, 0.04, 0.05])
    assert adj == pytest.approx([0.05, 0.08, 0.09, 0.09, 0.09])
    # adjusted values are monotone in the raw order and never below the raw p
    raw = [0.2, 0.001, 0.04, 0.04, 0.9]
    out = holm(raw)
    assert all(a >= r for a, r in zip(out, raw))
    order = sorted(range(len(raw)), key=lambda i: raw[i])
    assert [out[i] for i in order] == sorted(out)


def test_holm_edge_cases():
    assert holm([]) == []
    assert holm([0.03]) == [0.03]
    assert holm([0.5, 0.5]) == [1.0, 1.0]
    assert holm([0.0, 1.0]) == [0.0, 1.0]


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), -0.01, 1.01])
def test_holm_rejects_invalid_pvalues(bad):
    # Regression (fixed in extraction): V1 returned [0.03, 1.0, 1.0] for
    # [0.01, nan, 0.03] - a NaN member silently pushed a valid p to 1.0.
    with pytest.raises(ValueError):
        holm([0.01, bad, 0.03])


# ---------------------------------------------------------------- cluster bootstrap


def test_cluster_bootstrap_is_deterministic_given_seed():
    rng = random.Random(3)
    rows = [{"day": i // 4, "v": rng.random()} for i in range(80)]
    assert cluster_bootstrap_ci(rows, _mean_v, seed=5) == cluster_bootstrap_ci(rows, _mean_v, seed=5)


def test_cluster_bootstrap_is_wider_than_row_bootstrap_when_rows_share_a_day():
    """The S183 lesson: 20 days x 25 identical rows is n=20, not n=500."""
    rng = random.Random(9)
    rows = []
    for day in range(20):
        v = rng.gauss(0, 1)
        rows.extend({"day": day, "row": f"{day}-{j}", "v": v} for j in range(25))
    lo_c, hi_c, n_c = cluster_bootstrap_ci(rows, _mean_v, "day", seed=2)
    lo_r, hi_r, n_r = cluster_bootstrap_ci(rows, _mean_v, "row", seed=2)  # naive: every row its own cluster
    assert n_c == 20 and n_r == 500
    assert (hi_c - lo_c) > 3.0 * (hi_r - lo_r)


def test_cluster_bootstrap_degenerate_inputs():
    assert cluster_bootstrap_ci([], _mean_v) == (None, None, 0)
    one_day = [{"day": 1, "v": 1.0}, {"day": 1, "v": 2.0}]
    assert cluster_bootstrap_ci(one_day, _mean_v) == (None, None, 1)
    two_days = [{"day": 1, "v": 1.0}, {"day": 2, "v": 2.0}]
    assert cluster_bootstrap_ci(two_days, lambda r: None) == (None, None, 2)
    assert cluster_bootstrap_ci(two_days, lambda r: float("nan")) == (None, None, 2)


def test_cluster_bootstrap_missing_key_forms_one_none_cluster():
    rows = [{"v": 1.0}, {"v": 2.0}, {"day": 1, "v": 3.0}]
    _, _, n = cluster_bootstrap_ci(rows, _mean_v, seed=0)
    assert n == 2  # {None, 1}: documented limitation


@pytest.mark.parametrize("kw", [dict(alpha=0.0), dict(alpha=1.0), dict(alpha=float("nan")), dict(n_boot=0)])
def test_cluster_bootstrap_validates_parameters(kw):
    rows = [{"day": i, "v": float(i)} for i in range(5)]
    with pytest.raises(ValueError):
        cluster_bootstrap_ci(rows, _mean_v, **kw)


# ---------------------------------------------------------------- betting e-process


def test_eprocess_known_answer_two_successes():
    # Hand computation: t=1 bet capped at 0.5/m = 1 -> wealth 1.5; t=2 again capped -> 2.25.
    out = betting_eprocess([1.0, 1.0], 0.5, lo=0.0, hi=1.0)
    assert out["wealth"] == pytest.approx(2.25)
    assert out["max_wealth"] == pytest.approx(2.25)
    assert out["n"] == 2
    mirror = betting_eprocess([0.0, 0.0], 0.5, lo=0.0, hi=1.0, alternative="less")
    assert mirror["wealth"] == pytest.approx(2.25)


def test_eprocess_wealth_falls_when_data_contradict_alternative():
    out = betting_eprocess([0.0] * 10, 0.5, lo=0.0, hi=1.0)
    assert out["wealth"] < 1.0 and out["max_wealth"] == 1.0


def test_eprocess_mu0_at_bound_cannot_reject():
    assert betting_eprocess([1.0] * 50, 1.0, lo=0.0, hi=1.0) == {"wealth": 1.0, "max_wealth": 1.0, "n": 0}
    assert betting_eprocess([0.0] * 50, 0.0, lo=0.0, hi=1.0, alternative="less")["n"] == 0


def test_eprocess_clips_outcomes_to_bounds():
    a = betting_eprocess([5.0, 7.0, -3.0], 0.5, lo=0.0, hi=1.0)
    b = betting_eprocess([1.0, 1.0, 0.0], 0.5, lo=0.0, hi=1.0)
    assert a == b


def test_eprocess_anytime_validity_under_exact_null():
    """Peek after every observation: P(sup wealth >= 20) must stay <= alpha = 0.05."""
    rng = random.Random(2026)
    sims, alarms = 400, 0
    for _ in range(sims):
        xs = [rng.random() for _ in range(300)]  # Uniform(0,1): true mean exactly 0.5
        alarms += betting_eprocess(xs, 0.5, lo=0.0, hi=1.0)["max_wealth"] >= 20.0
    assert alarms / sims <= 0.05


def test_eprocess_has_power_against_a_real_shift():
    rng = random.Random(5)
    xs = [1.0 if rng.random() < 0.75 else 0.0 for _ in range(200)]
    assert betting_eprocess(xs, 0.5, lo=0.0, hi=1.0)["max_wealth"] >= 20.0


@pytest.mark.parametrize(
    "kwargs",
    [
        dict(xs=[0.1, float("nan")], mu0=0.5, lo=0.0, hi=1.0),
        dict(xs=[0.1, float("inf")], mu0=0.5, lo=0.0, hi=1.0),
        dict(xs=[0.1], mu0=0.5, lo=1.0, hi=1.0),
        dict(xs=[0.1], mu0=0.5, lo=0.0, hi=1.0, alternative="two-sided"),
        dict(xs=[0.1], mu0=0.5, lo=0.0, hi=1.0, alpha=0.0),
    ],
)
def test_eprocess_rejects_invalid_input(kwargs):
    # Regression (fixed in extraction): V1 returned NaN wealth for a NaN observation.
    with pytest.raises(ValueError):
        betting_eprocess(**kwargs)


# ---------------------------------------------------------------- sequential monitor


def test_monitor_skips_missing_and_nonfinite_without_counting_them_as_zero():
    out = sequential_ship_monitor([None, float("nan"), 10.0, float("inf"), 20.0], 0.0, lo=-100.0, hi=100.0)
    assert out["n"] == 2 and out["mean"] == 15.0 and out["verdict"] == "COLLECTING"


def test_monitor_empty_input_collects():
    out = sequential_ship_monitor([], 0.0, lo=-1.0, hi=1.0)
    assert out["verdict"] == "COLLECTING" and out["n"] == 0 and out["mean"] is None
    assert out["threshold"] == pytest.approx(40.0)  # 2/alpha: alpha/2 spent per side


def test_monitor_requires_explicit_bounds():
    # V1 silently defaulted to ETH-specific -300/150 bps bounds.
    with pytest.raises(TypeError):
        sequential_ship_monitor([1.0], 0.0)  # type: ignore[call-arg]


def test_monitor_threshold_follows_alpha():
    out = sequential_ship_monitor([1.0] * 5, 0.0, lo=-1.0, hi=1.0, alpha=0.1)
    assert out["threshold"] == pytest.approx(20.0)  # 2/alpha
    assert math.isfinite(out["e_benefit"]) and math.isfinite(out["e_harm"])


def test_monitor_spends_half_alpha_per_side():
    """Regression (fix 2026-10-10): V1 used 1/alpha on BOTH the benefit and the harm
    e-process, so the combined two-sided false-alarm bound was 2*alpha. Each side now
    spends alpha/2 (threshold 2/alpha), so P(any false verdict) <= alpha."""
    for alpha in (0.05, 0.1, 0.2):
        out = sequential_ship_monitor([0.5] * 3, 0.0, lo=-1.0, hi=1.0, alpha=alpha)
        assert out["alpha"] == pytest.approx(alpha)
        assert out["alpha_per_side"] == pytest.approx(alpha / 2)
        assert out["threshold"] == pytest.approx(2.0 / alpha)


def test_monitor_combined_false_alarm_rate_under_exact_null_with_peeking():
    """Either verdict counts as a false alarm; peeking after every observation is allowed."""
    rng = random.Random(4242)
    sims, alarms = 400, 0
    for _ in range(sims):
        xs = [rng.random() for _ in range(300)]  # Uniform(0,1): true mean exactly 0.5
        alarms += sequential_ship_monitor(xs, 0.5, lo=0.0, hi=1.0)["verdict"] != "COLLECTING"
    assert alarms / sims <= 0.05
