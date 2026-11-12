"""S08-P07: deflated and probabilistic Sharpe ratios and PBO by CSCV (velocity/studies/overfit.py; ADR-004).

Known answers: Bailey and López de Prado (2014), "The deflated Sharpe ratio", numerical example (SR0 = 0.1132 a day,
DSR = 0.9004); the expected maximum of 2 and 3 standard normals (1/sqrt(pi) and 3/(2 sqrt(pi))); and PBO values
enumerated by hand on small matrices.

The 7 mutants of ``overfit.py`` the author ran on 2026-11-12, each caught by this file (Juno's S08-P07 review, P3-6;
her own 17 are listed in her review): ``lam <= 0`` to ``lam < 0``; the in-sample tie to the last index; ``(1 + gamma)``
for ``(1 - gamma)``; ``(kurtosis - 3) / 4`` for ``(kurtosis - 1) / 4``; ``sqrt(n_obs)`` for ``sqrt(n_obs - 1)``;
minimum ranks (``i + 1``) for average ranks; keeping the earliest rows instead of dropping them."""

from __future__ import annotations

import math
import random

import pytest

from velocity.studies import overfit


# ------------------------------------------------------------------------------------------ deflated Sharpe

def test_the_published_deflated_sharpe_example() -> None:
    """BLdP 2014: 100 trials, annual variance of their Sharpe ratios 0.5, best annual SR 2.5, five years of daily
    returns (1,250), skewness -3, kurtosis 10: SR0 = 0.1132 a day and DSR = 0.9004."""
    var = 0.5 / 250
    sr = 2.5 / math.sqrt(250)
    assert overfit.sharpe_threshold(100, var) == pytest.approx(0.1132, abs=5e-5)
    assert overfit.deflated_sharpe(sr, 1250, 100, var, skew=-3.0, kurtosis=10.0) == pytest.approx(0.9004, abs=5e-4)


def test_the_expected_maximum_of_normals_has_its_closed_forms() -> None:
    assert overfit.expected_max_z_exact(1) == pytest.approx(0.0, abs=1e-9)
    assert overfit.expected_max_z_exact(2) == pytest.approx(1 / math.sqrt(math.pi), abs=1e-9)
    assert overfit.expected_max_z_exact(3) == pytest.approx(3 / (2 * math.sqrt(math.pi)), abs=1e-9)
    assert overfit.expected_max_z(1) == 0.0


@pytest.mark.parametrize("n", [2, 3, 5, 13, 30, 100, 1000])
def test_the_approximation_stays_near_the_exact_value(n: int) -> None:
    assert overfit.expected_max_z(n) == pytest.approx(overfit.expected_max_z_exact(n), abs=0.05)


def test_the_expected_maximum_grows_with_the_trials() -> None:
    values = [overfit.expected_max_z(n) for n in (1, 2, 5, 13, 30, 100)]
    assert values == sorted(values) and len(set(values)) == len(values)


def test_one_trial_is_not_deflated() -> None:
    sr = 0.09
    assert overfit.deflated_sharpe(sr, 402, 1, 1 / 401) == pytest.approx(overfit.probabilistic_sharpe(sr, 402))


def test_psr_is_a_half_at_its_benchmark_and_moves_the_right_way() -> None:
    assert overfit.probabilistic_sharpe(0.1, 300, benchmark=0.1) == pytest.approx(0.5)
    base = overfit.probabilistic_sharpe(0.1, 300)
    assert overfit.probabilistic_sharpe(0.1, 600) > base  # more data, more confidence
    assert overfit.probabilistic_sharpe(0.1, 300, skew=-2.0) < base  # a left tail costs confidence
    assert overfit.probabilistic_sharpe(0.1, 300, kurtosis=12.0) < base  # so do fat tails
    assert overfit.probabilistic_sharpe(-0.1, 300) == pytest.approx(1 - base, abs=1e-12)


def test_psr_with_normal_moments_is_the_t_statistic_rescaled() -> None:
    """With skewness 0 and kurtosis 3 the spread is 1 + SR^2 / 2: PSR(0) = Phi(SR sqrt(T - 1) / sqrt(1 + SR^2/2))."""
    sr, n = 0.1, 101
    expected = 0.5 * (1 + math.erf(sr * 10 / math.sqrt(1 + sr * sr / 2) / math.sqrt(2)))
    assert overfit.probabilistic_sharpe(sr, n) == pytest.approx(expected, abs=1e-12)


def test_the_null_variance_turns_sr0_into_t_units() -> None:
    n = 402
    sr0 = overfit.sharpe_threshold(13, overfit.null_sharpe_variance(n))
    assert sr0 * math.sqrt(n - 1) == pytest.approx(overfit.expected_max_z(13))


def test_an_interval_gives_the_effective_sharpe_ratio() -> None:
    z = 1.959963984540054
    assert overfit.sharpe_from_interval(1.0, 1.0 - z, 1.0 + z, 100) == pytest.approx(0.1)
    assert overfit.sharpe_from_interval(-0.5, -0.5 - z, -0.5 + z, 25) == pytest.approx(-0.1)
    # A 90% interval as wide as a 95% one implies a larger standard error, so a smaller Sharpe ratio.
    assert overfit.sharpe_from_interval(1.0, 0.0, 2.0, 100, level=0.90) < overfit.sharpe_from_interval(
        1.0, 0.0, 2.0, 100, level=0.95)


@pytest.mark.parametrize("call", [
    lambda: overfit.expected_max_z(0),
    lambda: overfit.expected_max_z(2.0),
    lambda: overfit.expected_max_z(True),
    lambda: overfit.sharpe_threshold(3, -1.0),
    lambda: overfit.sharpe_threshold(3, math.nan),
    lambda: overfit.null_sharpe_variance(1),
    lambda: overfit.probabilistic_sharpe(0.1, 1),
    lambda: overfit.probabilistic_sharpe(math.nan, 100),
    lambda: overfit.probabilistic_sharpe(2.0, 100, skew=3.0),  # 1 - 6 + 4 < 0: no spread
    lambda: overfit.sharpe_from_interval(0.1, 0.2, 0.2, 100),
    lambda: overfit.sharpe_from_interval(0.1, 0.0, 0.2, 1),
    lambda: overfit.sharpe_from_interval(0.1, 0.0, 0.2, 100, level=1.0),
])
def test_bad_inputs_are_refused(call) -> None:
    with pytest.raises(ValueError):
        call()


# -------------------------------------------------------------------------------------------- PBO by CSCV

def _columns(*cols: list[float]) -> list[list[float]]:
    return [list(r) for r in zip(*cols)]


def test_pbo_enumerated_by_hand() -> None:
    """Two configurations, four one-row blocks, mean metric. Splits (0,1), (0,2), (1,3) and (2,3) choose the
    configuration that is worse out of sample; (0,3) and (1,2) do not: PBO = 4/6."""
    a = [3.0, 0.0, 1.2, 0.5]
    b = [0.0, 1.0, 0.0, 2.0]
    result = overfit.pbo_cscv(_columns(a, b), n_blocks=4, metric=overfit.mean_metric)
    assert result.n_splits == 6 and result.n_configs == 2
    assert result.pbo == pytest.approx(4 / 6)
    worse, better = math.log(0.5), math.log(2.0)
    assert result.logits == pytest.approx((worse, worse, better, better, worse, worse))


def test_pbo_is_one_when_the_in_sample_winner_always_loses_later() -> None:
    """B mirrors A and A sums to 0, so every half's winner is the other half's loser."""
    a = [3.0, 1.0, -1.5, -2.5]
    result = overfit.pbo_cscv(_columns(a, [-x for x in a]), n_blocks=4, metric=overfit.mean_metric)
    assert result.pbo == 1.0


def test_pbo_ties_pick_the_first_configuration_and_share_ranks() -> None:
    """Split (0,1): A and B tie in sample, so A (the first) is chosen; out of sample A and B tie at the bottom with
    rank 1.5 of 3: w = 1.5 / 4, logit ln(0.6)."""
    rows = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0], [0.0, 0.0, 0.0]]
    result = overfit.pbo_cscv(rows, n_blocks=4, metric=overfit.mean_metric)
    assert result.logits[0] == pytest.approx(math.log(0.6))
    assert result.pbo == 1.0


def test_pbo_counts_the_median_as_overfit() -> None:
    """A = [2, 0, 1, 0], B = [0, 1, 0, 1]. Splits (0,1) and (0,3) pick A, which then ties B out of sample (logit 0,
    counted); (0,2) and (1,3) pick the later loser; (1,2) and (2,3) tie in sample, pick A, and A then wins. So
    PBO = 4/6. Counting only logit < 0 would give 2/6; picking B on in-sample ties would give 6/6."""
    result = overfit.pbo_cscv(_columns([2.0, 0.0, 1.0, 0.0], [0.0, 1.0, 0.0, 1.0]), n_blocks=4,
                              metric=overfit.mean_metric)
    assert result.logits[0] == 0.0 and result.logits[2] == 0.0
    assert result.pbo == pytest.approx(4 / 6)


def test_pbo_is_zero_for_a_configuration_that_is_always_best() -> None:
    rng = random.Random(7)
    rows = [[1.0 + 0.01 * (i % 3)] + [rng.gauss(0.0, 1.0) for _ in range(5)] for i in range(160)]
    result = overfit.pbo_cscv(rows, n_blocks=8)
    assert result.pbo == 0.0 and result.n_splits == math.comb(8, 4)
    assert min(result.logits) == pytest.approx(math.log(6 / 1))


def test_pbo_of_pure_noise_is_near_a_half() -> None:
    rng = random.Random(20261112)
    rows = [[rng.gauss(0.0, 1.0) for _ in range(10)] for _ in range(400)]
    result = overfit.pbo_cscv(rows, n_blocks=10)
    assert 0.3 < result.pbo < 0.7


def test_pbo_drops_the_earliest_rows_to_make_equal_blocks() -> None:
    rng = random.Random(3)
    rows = [[rng.gauss(0.0, 1.0), rng.gauss(0.0, 1.0)] for _ in range(34)]
    result = overfit.pbo_cscv(rows, n_blocks=4)
    assert (result.rows_used, result.rows_dropped) == (32, 2)
    assert result.pbo == overfit.pbo_cscv(rows[2:], n_blocks=4).pbo


def test_the_sharpe_metric_handles_flat_series() -> None:
    assert overfit.sharpe_metric(3, 3.0, 3.0) == math.inf
    assert overfit.sharpe_metric(3, -3.0, 3.0) == -math.inf
    assert overfit.sharpe_metric(3, 0.0, 0.0) == 0.0
    assert overfit.sharpe_metric(4, 2.0, 2.0) == pytest.approx(0.5 / math.sqrt((2.0 - 4 * 0.25) / 3))


@pytest.mark.parametrize("rows, blocks", [
    ([[1.0, 2.0]] * 8, 3),  # odd number of blocks
    ([[1.0, 2.0]] * 8, 0),
    ([[1.0, 2.0]] * 3, 4),  # too few rows
    ([[1.0]] * 8, 2),  # one configuration
    ([[1.0, 2.0], [1.0]] * 4, 2),  # ragged
    ([[1.0, math.nan]] * 8, 2),
    ([], 2),
])
def test_pbo_refuses_bad_matrices(rows, blocks) -> None:
    with pytest.raises(ValueError):
        overfit.pbo_cscv(rows, n_blocks=blocks)
