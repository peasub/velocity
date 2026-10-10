"""Tests for velocity_resources.ml.walk_forward_gate.

Ported from V1 tests/test_ml26_walkforward_gate.py at commit 1f63d70d (10 checks; the
module and its tests were deleted from V1 in b6eeb764 and recovered read-only), plus the
null-control, purge-leakage, metric-equivalence and validation tests added in extraction.
"""
from __future__ import annotations

import random
from typing import Callable, Dict, List

import pytest

from velocity_resources.ml.walk_forward_gate import (
    brier,
    constant_base_rate_fit,
    evaluate_walk_forward,
    purged_walk_forward_splits,
    roc_auc,
)


# ---------------------------------------------------------------- V1 fixtures (verbatim logic)


def _bucket_freq_fit(X: List[List[float]], y: List[int]) -> Callable[[List[float]], float]:
    """V1's deliberately dumb demo model: P(y=1) by decile of the first feature,
    shrunk to the train base rate (copied from the V1 module's demo section)."""
    base = sum(y) / len(y)
    counts: Dict[int, List[int]] = {}
    for xi, yi in zip(X, y):
        b = int(min(9, max(0, xi[0] * 10)))
        counts.setdefault(b, [0, 0])
        counts[b][0] += 1
        counts[b][1] += yi

    def predict(x: List[float]) -> float:
        b = int(min(9, max(0, x[0] * 10)))
        n, k = counts.get(b, [0, 0])
        return (k + 5 * base) / (n + 5)

    return predict


def _lcg(seed=42):
    s = seed
    while True:
        s = (1103515245 * s + 12345) % (2 ** 31)
        yield s / (2 ** 31)


def _known_skill_world(n=600):
    """Stable x->y relation through all of time: forward-predictable."""
    rng = _lcg(7)
    ts, X, y = [], [], []
    for i in range(n):
        x = next(rng)
        ts.append(i * 600.0)
        X.append([x])
        y.append(1 if next(rng) < 0.15 + 0.7 * x else 0)
    return ts, X, y


def _leaky_world(n=600):
    """V1's old failure mode: the feature is slow time drift and labels live in long
    temporal blocks. Shuffled CV memorises the neighbourhood; forward folds cannot."""
    ts, X, y = [], [], []
    block = n // 10
    for i in range(n):
        ts.append(i * 600.0)
        X.append([i / n])
        y.append(1 if (i // block) % 2 == 0 else 0)
    return ts, X, y


def _shuffled_cv_auc(X, y):
    """The BANNED metric, reproduced only to prove the gate catches it."""
    tr = [i for i in range(len(y)) if i % 2 == 0]
    te = [i for i in range(len(y)) if i % 2 == 1]
    predict = _bucket_freq_fit([X[i] for i in tr], [y[i] for i in tr])
    return roc_auc([y[i] for i in te], [predict(X[i]) for i in te])


# ---------------------------------------------------------------- V1 ports


def test_v1_splits_chronological_and_purged():
    ts = [float(i * 600) for i in range(300)]
    splits = purged_walk_forward_splits(ts, n_folds=4, purge_s=6000, embargo_s=600)
    assert len(splits) == 4
    for train, test in splits:
        t0 = min(ts[i] for i in test)
        assert all(ts[i] <= t0 - 6600 for i in train)
        assert max(ts[i] for i in train) < t0


def test_v1_splits_insufficient_rows():
    assert purged_walk_forward_splits([1.0, 2.0, 3.0], 4, purge_s=0, embargo_s=0) == []


def test_v1_metric_sanity():
    assert abs(brier([1, 0], [1.0, 0.0])) < 1e-12
    assert abs(brier([1, 0], [0.0, 1.0]) - 1.0) < 1e-12
    assert roc_auc([1, 1, 0, 0], [0.9, 0.8, 0.2, 0.1]) == 1.0
    assert roc_auc([1, 1, 0, 0], [0.1, 0.2, 0.8, 0.9]) == 0.0
    assert roc_auc([1, 1], [0.5, 0.6]) is None


def test_v1_gate_passes_known_skill():
    ts, X, y = _known_skill_world()
    res = evaluate_walk_forward(ts, X, y, _bucket_freq_fit, purge_s=6000, embargo_s=600)
    assert res.verdict == "PASS"
    assert res.pooled_brier_skill > 0
    assert res.pooled_auc is not None and res.pooled_auc >= 0.6


def test_v1_gate_rejects_the_old_failure_mode():
    ts, X, y = _leaky_world()
    shuffled = _shuffled_cv_auc(X, y)
    res = evaluate_walk_forward(ts, X, y, _bucket_freq_fit, purge_s=6000, embargo_s=600)
    assert shuffled is not None and shuffled > 0.85          # the banned metric looks great
    assert res.verdict == "FAIL" and res.pooled_brier_skill <= 0   # the gate refuses it


def test_v1_gate_insufficient_data():
    ts, X, y = _known_skill_world(60)
    res = evaluate_walk_forward(ts, X, y, _bucket_freq_fit, purge_s=600, embargo_s=0, min_test_total=100)
    assert res.verdict == "INSUFFICIENT_DATA"


def test_v1_gate_degenerate_single_class():
    rng = _lcg(9)
    ts, X, y = [], [], []
    for i in range(400):
        ts.append(i * 600.0)
        X.append([next(rng)])
        y.append(1 if i < 100 else 0)
    res = evaluate_walk_forward(ts, X, y, _bucket_freq_fit, purge_s=600, embargo_s=0, min_minority=20)
    assert res.verdict == "DEGENERATE"


# ---------------------------------------------------------------- null control


def test_constant_base_rate_model_scores_half_and_fails():
    ts, X, y = _known_skill_world()
    res = evaluate_walk_forward(ts, X, y, constant_base_rate_fit, purge_s=6000, embargo_s=600)
    assert res.mean_fold_auc == pytest.approx(0.5)
    assert all(f.auc == pytest.approx(0.5) for f in res.folds)
    assert res.pooled_brier_skill == pytest.approx(0.0)
    assert res.verdict == "FAIL"


def test_pooling_artifact_guard_catches_a_constant_under_base_rate_drift():
    """Per-fold constants with a drifting base rate rank rows ACROSS folds, so the
    pooled AUC exceeds 0.5 while every fold is exactly 0.5. The gate must still FAIL."""
    rng = random.Random(4)
    ts, X, y = [], [], []
    n = 1000
    for i in range(n):
        p = 0.1 + 0.8 * i / n            # base rate drifts upward through time
        ts.append(float(i))
        X.append([rng.random()])
        y.append(1 if rng.random() < p else 0)
    res = evaluate_walk_forward(ts, X, y, constant_base_rate_fit, purge_s=0, embargo_s=0,
                                min_auc=0.55)
    assert res.pooled_auc is not None and res.pooled_auc > 0.55   # the artifact
    assert res.mean_fold_auc == pytest.approx(0.5)
    assert res.verdict == "FAIL"
    assert any("fold_mean" in r for r in res.reasons)


# ---------------------------------------------------------------- leakage / purge


def test_purge_removes_every_train_row_whose_label_window_overlaps_the_test_span():
    horizon = 5 * 86400.0                 # e.g. a 5-day swing label
    ts = [i * 86400.0 for i in range(250)]  # daily rows
    unpurged = purged_walk_forward_splits(ts, n_folds=4, purge_s=0, embargo_s=0)
    purged = purged_walk_forward_splits(ts, n_folds=4, purge_s=horizon, embargo_s=0)

    def overlapping(splits):
        bad = 0
        for train, test in splits:
            t0 = min(ts[i] for i in test)
            bad += sum(1 for i in train if ts[i] + horizon > t0)  # label window reaches test span
        return bad

    assert overlapping(unpurged) > 0      # without purging, labels leak into the test span
    assert overlapping(purged) == 0       # with purge = label horizon, none do
    for (tr_u, te_u), (tr_p, te_p) in zip(unpurged, purged):
        assert te_u == te_p and set(tr_p) < set(tr_u)


def test_embargo_adds_a_gap_beyond_the_purge():
    ts = [float(i) for i in range(100)]
    for train, test in purged_walk_forward_splits(ts, n_folds=4, purge_s=3, embargo_s=4):
        assert max(ts[i] for i in train) <= min(ts[i] for i in test) - 7


def test_splits_use_time_order_not_input_order():
    ts = [float(i) for i in range(50)]
    shuffled = ts[:]
    random.Random(1).shuffle(shuffled)
    for train, test in purged_walk_forward_splits(shuffled, n_folds=3, purge_s=0, embargo_s=0):
        assert max(shuffled[i] for i in train) < min(shuffled[i] for i in test)


# ---------------------------------------------------------------- metrics


def _v1_pairwise_auc(y, p):
    """V1's original O(n_pos * n_neg) algorithm, kept here as the reference."""
    pos = [pi for yi, pi in zip(y, p) if yi == 1]
    neg = [pi for yi, pi in zip(y, p) if yi == 0]
    if not pos or not neg:
        return None
    wins = ties = 0
    for pp in pos:
        for nn in neg:
            if pp > nn:
                wins += 1
            elif pp == nn:
                ties += 1
    return (wins + 0.5 * ties) / (len(pos) * len(neg))


@pytest.mark.parametrize("seed", range(6))
def test_roc_auc_matches_v1_pairwise_algorithm(seed):
    rng = random.Random(seed)
    y = [rng.randint(0, 1) for _ in range(300)]
    p = [round(rng.random(), 1) for _ in range(300)]  # coarse rounding -> many ties
    assert roc_auc(y, p) == pytest.approx(_v1_pairwise_auc(y, p), abs=1e-12)


def test_roc_auc_all_ties_is_half():
    assert roc_auc([1, 0, 1, 0], [0.3] * 4) == 0.5


def test_brier_rejects_empty_or_mismatched():
    with pytest.raises(ValueError):
        brier([], [])
    with pytest.raises(ValueError):
        brier([1], [0.5, 0.5])


# ---------------------------------------------------------------- validation


def test_nan_prediction_raises():
    # Regression (fixed in extraction): V1 clamped NaN with min(1, max(0, nan)) == 0.0,
    # so a broken model's output was scored as a confident "no".
    ts, X, y = _known_skill_world(300)
    with pytest.raises(ValueError, match="non-finite"):
        evaluate_walk_forward(ts, X, y, lambda X_, y_: (lambda x: float("nan")), purge_s=0, embargo_s=0)


@pytest.mark.parametrize("labels", [[0, 1, 2], [True, False, True]])
def test_labels_must_be_zero_or_one(labels):
    with pytest.raises(ValueError):
        evaluate_walk_forward([1.0, 2.0, 3.0], [[0.0]] * 3, labels, constant_base_rate_fit,
                              purge_s=0, embargo_s=0)


def test_mismatched_lengths_and_bad_parameters_raise():
    with pytest.raises(ValueError):
        evaluate_walk_forward([1.0, 2.0], [[0.0]], [0, 1], constant_base_rate_fit, purge_s=0, embargo_s=0)
    with pytest.raises(ValueError):
        purged_walk_forward_splits([1.0] * 20, 0, purge_s=0, embargo_s=0)
    with pytest.raises(ValueError):
        purged_walk_forward_splits([1.0] * 20, 4, purge_s=-1, embargo_s=0)
    with pytest.raises(ValueError):
        purged_walk_forward_splits([1.0, float("nan")] * 10, 4, purge_s=0, embargo_s=0)


def test_purge_and_embargo_are_required():
    with pytest.raises(TypeError):
        purged_walk_forward_splits([1.0] * 20, 4)  # type: ignore[call-arg]


def test_single_class_train_folds_are_counted_as_skipped():
    ts = [float(i) for i in range(200)]
    X = [[0.5]] * 200
    y = [0] * 60 + [1, 0] * 70     # the first block is single-class
    res = evaluate_walk_forward(ts, X, y, constant_base_rate_fit, n_folds=4, purge_s=0, embargo_s=0,
                                min_test_total=1, min_minority=1)
    assert res.skipped_folds == 1
    assert any("skipped_folds=1" in r for r in res.reasons)
