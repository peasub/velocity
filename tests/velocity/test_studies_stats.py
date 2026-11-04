from velocity.studies.stats import WeekTest, verdict, week_bootstrap


def test_a_clear_positive_effect_passes_and_noise_does_not() -> None:
    strong = week_bootstrap([0.01 + 0.001 * (i % 5) for i in range(100)])
    assert strong.lo > 0 and strong.p_two_sided < 0.01
    assert verdict(strong, strong) == "PASS"
    noise = week_bootstrap([(-1) ** i * 0.01 for i in range(100)])
    assert noise.lo < 0 < noise.hi and noise.p_two_sided > 0.5
    assert verdict(noise, noise) == "FAIL"  # mean is exactly 0 here


def test_robustness_failure_blocks_a_pass() -> None:
    strong = week_bootstrap([0.01] * 50 + [0.02] * 50)
    weak = WeekTest(100, 0.001, -0.002, 0.004, 0.5)
    assert verdict(strong, weak) == "INCONCLUSIVE"


def test_too_few_weeks_is_inconclusive() -> None:
    assert verdict(week_bootstrap([0.5]), week_bootstrap([0.5])) == "INCONCLUSIVE"


# ---------------------------------------------------------------- the EWC t test (S08-P06, VH-05; Juno's review F2)

import math  # noqa: E402

import numpy as np  # noqa: E402
import pytest  # noqa: E402

from velocity.studies.stats import HarTest, ewc_df, ewc_test, t_cdf, t_ppf  # noqa: E402


@pytest.mark.parametrize("df, q, expected", [
    (1, 0.975, 12.7062), (2, 0.975, 4.3027), (3, 0.975, 3.1824), (4, 0.975, 2.7764), (5, 0.975, 2.5706),
    (6, 0.975, 2.4469), (25, 0.975, 2.0595), (10, 0.95, 1.8125), (4, 0.9975, 5.5976), (6, 0.98, 2.6122),
])
def test_t_quantiles_match_the_printed_tables(df: int, q: float, expected: float) -> None:
    assert t_ppf(q, df) == pytest.approx(expected, abs=2e-4)
    assert t_cdf(t_ppf(q, df), df) == pytest.approx(q, abs=1e-10)


def test_t_cdf_is_symmetric_cauchy_at_one_df_and_refuses_a_fractional_df() -> None:
    for df in (1, 2, 3, 6, 9):
        assert t_cdf(0.0, df) == 0.5 and t_cdf(-1.3, df) == pytest.approx(1 - t_cdf(1.3, df), abs=1e-15)
    assert t_cdf(1.0, 1) == pytest.approx(0.75)  # Cauchy: 1/2 + atan(1)/pi
    assert t_ppf(0.975, 400) == pytest.approx(1.9659, abs=1e-3)  # near the normal's 1.96
    with pytest.raises(ValueError):
        t_cdf(1.0, 2.5)  # type: ignore[arg-type]


def test_ewc_uses_4_cosine_terms_at_26_runs_and_6_at_52() -> None:
    assert [ewc_df(n) for n in (2, 3, 8, 26, 52, 100)] == [1, 1, 2, 4, 6, 9]


def test_ewc_known_answer_by_hand() -> None:
    """Six values, B = 1: Lambda_1 = sqrt(2/6) sum cos(pi (t - 1/2) / 6) x_t, se = |Lambda_1| / sqrt(6), and t is
    read against t(1), the Cauchy distribution."""
    x = [0.01, -0.02, 0.03, 0.0, 0.015, -0.005]
    lam = math.sqrt(2 / 6) * sum(math.cos(math.pi * (t + 0.5) / 6) * v for t, v in enumerate(x))
    se = abs(lam) / math.sqrt(6)
    mean = sum(x) / 6
    got = ewc_test(x)
    assert got.df == 1 and got.se == pytest.approx(se) and got.mean == pytest.approx(mean)
    assert got.p_greater == pytest.approx(0.5 - math.atan(mean / se) / math.pi)
    assert got.lo == pytest.approx(mean - 12.7062 * se, rel=1e-4) and got.hi == pytest.approx(mean + 12.7062 * se, rel=1e-4)
    assert got.p_two_sided == pytest.approx(2 * min(got.p_greater, 1 - got.p_greater))


def test_ewc_edge_cases() -> None:
    assert ewc_test([0.1]) == HarTest(1, 0.1, None, None, None)
    flat = ewc_test([0.02] * 26)
    assert flat.se == 0.0 and flat.p_greater == 0.0 and flat.lo == flat.hi == 0.02
    assert ewc_test([0.0] * 26).p_greater == 1.0
    with pytest.raises(ValueError):
        ewc_test([0.1, 0.2, 0.3], df=3)


def test_ewc_is_exact_for_independent_normal_values() -> None:
    """2,000 null paths of 26 values: the one-sided 2.5% test rejects within simulation error of 2.5% (an exact
    t(4) under independence; sd of the rate 0.35 points)."""
    rng = np.random.default_rng(20261104)
    rate = sum(ewc_test(rng.normal(0.0, 0.03, 26).tolist()).p_greater < 0.025 for _ in range(2000)) / 2000
    assert 0.015 < rate < 0.036


def test_ewc_holds_its_level_where_the_block_bootstrap_did_not() -> None:
    """Weekly d as moving averages of four shocks (20-session holds sampled weekly): EWC's one-sided 2.5% test rejects
    a true mean of 0 in about 3.3% of paths (scripts/vh05_null_sim.py); a 4-block percentile bootstrap of 26 runs
    rejected in about 10% (Juno's S08-P06 review, F2)."""
    rng = np.random.default_rng(7)
    shocks = rng.normal(0.0, 0.06, (2000, 29))
    rate = sum(ewc_test(np.convolve(s, np.ones(4) / 4, mode="valid").tolist()).p_greater < 0.025 for s in shocks) / 2000
    assert rate < 0.05
