"""Purged, embargoed, expanding walk-forward gate for model promotion.

STATUS: PROVEN in V1 -> PORTED+TESTED

PROVENANCE
    V1 path:   sidecar/ml_rebuild/walk_forward_gate.py ("ML26", V8.8, 2026-06-10)
    V1 commit: 1f63d70db6fae3aa3ad1b81535b3cfc2344dd898 - the last commit where the file
               existed. Added in ee8680da ("V8.8 - DAY ONE OF RESEARCH"), never changed,
               and deleted in b6eeb764 ("V9.40 (S177): ... retired studies deleted") during
               the September cleanup. Recovered read-only with ``git show``.
    V1 tests:  tests/test_ml26_walkforward_gate.py at the same commit (10 checks, all
               passed on the recovered, unchanged code before extraction).
    V1 evidence: the old accepted-trade model was promoted on stratified 4-fold CV
               (ROC AUC 0.76) while its chronological holdout was a coin flip (AUC 0.504,
               negative Brier skill). This gate was V1's only permitted promotion path
               afterwards; V1 rule: "shuffled/stratified CV is banned for promotion".

THE RULE THIS ENCODES
    * Expanding chronological folds: train strictly in the past, test strictly in the
      future. Train rows whose LABEL window could reach the test span are PURGED
      (``ts_train <= test_start - purge_s - embargo_s``), so ``purge_s`` must equal the
      label horizon; ``embargo_s`` is an extra gap against serial correlation.
    * The baseline is the TRAIN base rate predicted as a constant. A model passes only
      when ALL hold out-of-sample:
        - pooled Brier skill vs that baseline > 0,
        - pooled ROC AUC >= ``min_auc`` AND fold-mean ROC AUC >= ``min_auc``
          (the fold mean guards against the pooling artifact: per-fold constants with
          drifting base rates score > 0.5 pooled but exactly 0.5 per fold),
        - positive Brier skill in at least half of the folds.
    * Verdicts: PASS / FAIL / INSUFFICIENT_DATA (too few OOS rows) /
      DEGENERATE (minority class too small).

    Model-agnostic: pass ``fit_fn(X_train, y_train) -> predict_fn(x) -> probability``.

CHANGES MADE IN EXTRACTION (see CHANGELOG.md)
    * ``purge_s`` and ``embargo_s`` are required keywords. V1's defaults (480 min / 60 min)
      were its ETH label horizon; they are kept only as ``V1_PURGE_S`` / ``V1_EMBARGO_S``.
    * ``roc_auc`` is now an O(n log n) average-rank Mann-Whitney statistic. V1's version
      compared every positive with every negative (O(n_pos * n_neg)); results are
      identical, including ties (tested against the V1 algorithm).
    * A NaN or infinite prediction raises ``ValueError``. V1 clamped NaN to 0.0, which
      silently turned a broken model's output into a confident "no".
    * Inputs are validated (finite timestamps, 0/1 labels, matching lengths, n_folds >= 1,
      non-negative purge/embargo). Folds skipped for a single-class training set are
      counted in ``GateResult.skipped_folds`` and named in ``reasons``.
    * ``constant_base_rate_fit`` added: the null control (a model that knows only the
      train base rate). It must score fold-mean AUC 0.5 and FAIL.
    * Removed: the V1 ML25 demo runner and its CSV/report paths.

KNOWN LIMITATIONS
    * Equal-count blocks: rows sharing one timestamp (for example many symbols on one
      date) can straddle a block boundary. Purge/embargo still keep train labels clear
      of the test span, but test blocks may then start mid-date.
    * Binary labels only. Probabilities are clipped to [0, 1] after the finiteness check.
    * Passing the gate is necessary, not sufficient: a promoted model still needs a
      policy replay with controls, cluster-true n and train/serve parity.

Pure standard library; no I/O.
"""
from __future__ import annotations

import dataclasses
import math
from typing import Callable, List, Optional, Sequence, Tuple

__all__ = [
    "V1_PURGE_S",
    "V1_EMBARGO_S",
    "FitFn",
    "purged_walk_forward_splits",
    "brier",
    "roc_auc",
    "FoldResult",
    "GateResult",
    "evaluate_walk_forward",
    "constant_base_rate_fit",
]

V1_PURGE_S = 480 * 60.0      # V1's ETH label horizon (crossing ladder) - reference only
V1_EMBARGO_S = 60 * 60.0     # V1's extra gap - reference only

FitFn = Callable[[List[List[float]], List[int]], Callable[[List[float]], float]]


# ----------------------------- splits ----------------------------- #

def purged_walk_forward_splits(
    ts: Sequence[float],
    n_folds: int = 4,
    *,
    purge_s: float,
    embargo_s: float,
) -> List[Tuple[List[int], List[int]]]:
    """Expanding chronological folds over time-sorted rows.

    Rows are split into ``n_folds + 1`` equal-count blocks in time order. Fold k tests
    block k (k = 1..n_folds); its train set is every row of EARLIER blocks whose label
    window cannot touch the test span: ``ts_train <= test_start - purge_s - embargo_s``.
    Returns ``[(train_indices, test_indices), ...]`` (indices into ``ts``); folds whose
    train set is empty after purging are omitted. Fewer than ``2 * (n_folds + 1)`` rows
    gives ``[]``.
    """
    if type(n_folds) is not int or n_folds < 1:
        raise ValueError("n_folds must be an int >= 1")
    purge_s, embargo_s = float(purge_s), float(embargo_s)
    if not (math.isfinite(purge_s) and math.isfinite(embargo_s)) or purge_s < 0 or embargo_s < 0:
        raise ValueError("purge_s and embargo_s must be finite and >= 0")
    times = [float(t) for t in ts]
    if any(not math.isfinite(t) for t in times):
        raise ValueError("non-finite timestamp")
    n = len(times)
    if n < (n_folds + 1) * 2:
        return []
    order = sorted(range(n), key=lambda i: times[i])
    blocks: List[List[int]] = []
    base = n // (n_folds + 1)
    extra = n % (n_folds + 1)
    pos = 0
    for b in range(n_folds + 1):
        size = base + (1 if b < extra else 0)
        blocks.append(order[pos:pos + size])
        pos += size
    out: List[Tuple[List[int], List[int]]] = []
    for k in range(1, n_folds + 1):
        test = blocks[k]
        if not test:
            continue
        test_start = min(times[i] for i in test)
        cutoff = test_start - purge_s - embargo_s
        train = [i for b in blocks[:k] for i in b if times[i] <= cutoff]
        if train:
            out.append((train, test))
    return out


# ----------------------------- metrics ----------------------------- #

def brier(y: Sequence[int], p: Sequence[float]) -> float:
    """Mean squared error of probabilities against 0/1 outcomes."""
    if len(y) != len(p) or not y:
        raise ValueError("brier needs equal-length, non-empty inputs")
    return sum((pi - yi) ** 2 for yi, pi in zip(y, p)) / len(y)


def roc_auc(y: Sequence[int], p: Sequence[float]) -> Optional[float]:
    """Rank-based ROC AUC (Mann-Whitney U / (n_pos * n_neg)), ties count one half.

    ``None`` when one class is absent. O(n log n) via average ranks.
    """
    if len(y) != len(p):
        raise ValueError("roc_auc needs equal-length inputs")
    n_pos = sum(1 for yi in y if yi == 1)
    n_neg = len(y) - n_pos
    if n_pos == 0 or n_neg == 0:
        return None
    order = sorted(range(len(p)), key=lambda i: p[i])
    ranks = [0.0] * len(p)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and p[order[j + 1]] == p[order[i]]:
            j += 1
        avg = (i + j) / 2.0 + 1.0  # 1-based average rank of the tie group
        for k in range(i, j + 1):
            ranks[order[k]] = avg
        i = j + 1
    rank_sum_pos = sum(r for r, yi in zip(ranks, y) if yi == 1)
    u = rank_sum_pos - n_pos * (n_pos + 1) / 2.0
    return u / (n_pos * n_neg)


# ----------------------------- evaluation ----------------------------- #

@dataclasses.dataclass
class FoldResult:
    n_train: int
    n_test: int
    base_rate_train: float
    brier_model: float
    brier_base: float
    auc: Optional[float]

    @property
    def brier_skill(self) -> float:
        return (self.brier_base - self.brier_model) / self.brier_base if self.brier_base > 0 else 0.0


@dataclasses.dataclass
class GateResult:
    folds: List[FoldResult]
    n_test_total: int
    n_test_pos: int
    n_test_neg: int
    pooled_brier_skill: float
    pooled_auc: Optional[float]
    mean_fold_auc: Optional[float]
    verdict: str
    reasons: List[str]
    skipped_folds: int = 0


def _validate_xy(ts: Sequence[float], X: Sequence[Sequence[float]], y: Sequence[int]) -> None:
    if not (len(ts) == len(X) == len(y)):
        raise ValueError("ts, X and y must have equal length")
    for yi in y:
        if isinstance(yi, bool) or yi not in (0, 1):
            raise ValueError("labels must be the integers 0 or 1")


def evaluate_walk_forward(
    ts: Sequence[float],
    X: List[List[float]],
    y: Sequence[int],
    fit_fn: FitFn,
    n_folds: int = 4,
    *,
    purge_s: float,
    embargo_s: float,
    min_test_total: int = 100,
    min_minority: int = 20,
    min_auc: float = 0.55,
) -> GateResult:
    """Run the purged walk-forward gate and return per-fold and pooled results."""
    _validate_xy(ts, X, y)
    splits = purged_walk_forward_splits(ts, n_folds, purge_s=purge_s, embargo_s=embargo_s)
    folds: List[FoldResult] = []
    oos_y: List[int] = []
    oos_p: List[float] = []
    oos_pb: List[float] = []
    skipped = 0
    for train, test in splits:
        ytr = [int(y[i]) for i in train]
        if len(set(ytr)) < 2:
            skipped += 1
            continue
        predict = fit_fn([list(X[i]) for i in train], ytr)
        base = sum(ytr) / len(ytr)
        yte = [int(y[i]) for i in test]
        pte: List[float] = []
        for i in test:
            raw = float(predict(list(X[i])))
            if not math.isfinite(raw):
                raise ValueError("model returned a non-finite prediction")
            pte.append(min(1.0, max(0.0, raw)))
        folds.append(FoldResult(n_train=len(train), n_test=len(test),
                                base_rate_train=base,
                                brier_model=brier(yte, pte),
                                brier_base=brier(yte, [base] * len(yte)),
                                auc=roc_auc(yte, pte)))
        oos_y.extend(yte)
        oos_p.extend(pte)
        oos_pb.extend([base] * len(yte))

    reasons: List[str] = []
    if skipped:
        reasons.append(f"skipped_folds={skipped} (single-class train)")
    n_pos, n_neg = sum(oos_y), len(oos_y) - sum(oos_y)
    pooled_skill = 0.0
    pooled_auc = None
    if oos_y:
        bb = brier(oos_y, oos_pb)
        pooled_skill = (bb - brier(oos_y, oos_p)) / bb if bb > 0 else 0.0
        pooled_auc = roc_auc(oos_y, oos_p)
    # POOLING ARTIFACT GUARD: pooled AUC can be inflated by base-rate drift across
    # folds (a per-fold CONSTANT ranks rows across folds and scores > 0.5 pooled).
    # The per-fold mean has no such artifact - a constant scores exactly 0.5 - so
    # the gate requires BOTH.
    fold_aucs = [f.auc for f in folds if f.auc is not None]
    mean_fold_auc = sum(fold_aucs) / len(fold_aucs) if fold_aucs else None

    if len(oos_y) < min_test_total:
        verdict = "INSUFFICIENT_DATA"
        reasons.append(f"oos_rows={len(oos_y)}<{min_test_total}")
    elif min(n_pos, n_neg) < min_minority:
        verdict = "DEGENERATE"
        reasons.append(f"minority_class={min(n_pos, n_neg)}<{min_minority}")
    else:
        ok_skill = pooled_skill > 0.0
        ok_auc = (pooled_auc is not None and pooled_auc >= min_auc
                  and mean_fold_auc is not None and mean_fold_auc >= min_auc)
        pos_folds = sum(1 for f in folds if f.brier_skill > 0)
        ok_stab = bool(folds) and pos_folds >= (len(folds) + 1) // 2
        if not ok_skill:
            reasons.append(f"pooled_brier_skill={pooled_skill:+.4f}<=0")
        if not ok_auc:
            reasons.append(
                f"auc pooled={pooled_auc if pooled_auc is None else round(pooled_auc, 3)} "
                f"fold_mean={mean_fold_auc if mean_fold_auc is None else round(mean_fold_auc, 3)} "
                f"(both must be >={min_auc})")
        if not ok_stab:
            reasons.append(f"stable_folds={pos_folds}/{len(folds)}")
        verdict = "PASS" if (ok_skill and ok_auc and ok_stab) else "FAIL"
    return GateResult(folds=folds, n_test_total=len(oos_y), n_test_pos=n_pos,
                      n_test_neg=n_neg, pooled_brier_skill=pooled_skill,
                      pooled_auc=pooled_auc, mean_fold_auc=mean_fold_auc,
                      verdict=verdict, reasons=reasons, skipped_folds=skipped)


def constant_base_rate_fit(X: List[List[float]], y: List[int]) -> Callable[[List[float]], float]:
    """The null control: predict the training base rate for every row.

    Its fold AUCs are exactly 0.5 (all ties) and its Brier skill is 0, so it must FAIL.
    Run it beside any candidate model to show the gate is not passing by construction.
    """
    base = sum(y) / len(y)
    return lambda _x: base
