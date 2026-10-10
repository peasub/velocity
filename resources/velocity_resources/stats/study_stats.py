"""Study statistics: cluster bootstrap, Holm adjustment, anytime-valid betting e-process.

STATUS: PROVEN in V1 -> PORTED+TESTED

PROVENANCE
    V1 path:   sidecar/trade_quality/study_stats.py
    V1 commit: a454538f (branch codex/imac-v8.42-candidate-9a9afcb8)
    V1 tests:  tests/test_s183_audit_loop_upgrade.py::test_study_stats (51 checks in the
               file, 6 on this module; all passed on unchanged code before extraction)
    V1 evidence: S183 showed 485 "independent" scoreboard rows were really 20 trading
               days, so a row-level bootstrap overstated precision; the e-process gave
               0/400 false alarms under peeking in V1's own simulation.

WHAT IT GIVES YOU
    * ``cluster_bootstrap_ci`` - percentile interval from resampling whole clusters
      (days, weeks, industries) with replacement. The honest interval when rows share
      a cluster's tape.
    * ``holm`` - Holm step-down family-wise adjusted p-values.
    * ``betting_eprocess`` / ``sequential_ship_monitor`` - an anytime-valid test of a
      bounded mean (Waudby-Smith & Ramdas 2023, "Estimating means of bounded random
      variables by betting", predictable plug-in bets). Under H0 the wealth is a
      nonnegative supermartingale, so by Ville's inequality P(sup wealth >= 1/alpha)
      <= alpha: the result may be read after EVERY observation without inflating the
      false-alarm rate.

CHANGES MADE IN EXTRACTION (see CHANGELOG.md)
    * ``holm`` now raises ``ValueError`` on NaN / infinite / out-of-range p-values.
      V1 silently adjusted a valid p-value to 1.0 when a NaN shared the family.
    * ``betting_eprocess`` raises ``ValueError`` on a non-finite observation or an
      alpha outside (0, 1). V1 returned NaN wealth.
    * ``cluster_bootstrap_ci`` validates alpha and n_boot.
    * ``sequential_ship_monitor`` no longer has V1's ETH-specific default bounds
      (-300/150 bps); ``lo`` and ``hi`` are required keywords.
    * ``sequential_ship_monitor`` spends ``alpha/2`` per side (threshold ``2/alpha``,
      i.e. 40 at alpha=0.05). V1 used ``1/alpha`` for both the benefit and the harm test,
      so its combined two-sided false-alarm bound was ``2*alpha``. (Fix 2026-10-10.)
    * Type hints; no behaviour change for valid inputs.

KNOWN LIMITATIONS
    * Rows whose cluster key is missing form ONE cluster keyed ``None``. Validate your
      rows first if that is not what you want.
    * The percentile interval is the plain percentile method (no BCa correction).
    * The e-process variance plug-in uses (x_i - mean_{i-1})^2 where the paper uses
      (x_i - mean_i)^2. Validity is unaffected (the bet stays predictable); power can
      differ marginally from the paper's numbers.
    * Outcomes are clipped to [lo, hi]. Choose bounds from a written rule, not from
      the sample being tested.

Pure standard library; no I/O; deterministic given the seed.
"""
from __future__ import annotations

import math
import random
from typing import Callable, Dict, Hashable, List, Mapping, Optional, Sequence, Tuple, Union

__all__ = [
    "cluster_bootstrap_ci",
    "holm",
    "betting_eprocess",
    "sequential_ship_monitor",
]

Number = Union[int, float]


def _check_alpha(alpha: float) -> float:
    a = float(alpha)
    if not (0.0 < a < 1.0) or not math.isfinite(a):
        raise ValueError("alpha must be in (0, 1)")
    return a


def cluster_bootstrap_ci(
    rows: Sequence[Mapping[str, object]],
    stat: Callable[[List[Mapping[str, object]]], Optional[float]],
    cluster_key: str = "day",
    *,
    alpha: float = 0.05,
    n_boot: int = 2000,
    seed: int = 0,
) -> Tuple[Optional[float], Optional[float], int]:
    """Percentile interval of ``stat`` under a cluster bootstrap.

    Whole clusters (all rows sharing ``row[cluster_key]``) are resampled with
    replacement, so within-cluster correlation is kept intact.

    Returns ``(lo, hi, n_clusters)``. Draws whose statistic is undefined (``None`` or
    non-finite) are dropped; with fewer than 2 clusters, or fewer than 10 defined
    draws, the interval is ``(None, None)``.
    """
    alpha = _check_alpha(alpha)
    if int(n_boot) < 1:
        raise ValueError("n_boot must be >= 1")
    clusters: Dict[Hashable, List[Mapping[str, object]]] = {}
    for r in rows:
        clusters.setdefault(r.get(cluster_key), []).append(r)  # type: ignore[arg-type]
    keys = list(clusters)
    if len(keys) < 2:
        return None, None, len(keys)
    rng = random.Random(seed)
    draws: List[float] = []
    for _ in range(int(n_boot)):
        sample = [x for k in rng.choices(keys, k=len(keys)) for x in clusters[k]]
        v = stat(sample)
        if v is not None and math.isfinite(v):
            draws.append(float(v))
    if len(draws) < 10:
        return None, None, len(keys)
    draws.sort()
    lo = draws[max(0, int(math.floor((alpha / 2) * len(draws))))]
    hi = draws[min(len(draws) - 1, int(math.ceil((1 - alpha / 2) * len(draws))) - 1)]
    return lo, hi, len(keys)


def holm(pvalues: Sequence[Number]) -> List[float]:
    """Holm step-down adjusted p-values, returned in the input order.

    Raises ``ValueError`` if any p-value is NaN, infinite or outside [0, 1]: a broken
    member must not silently change the adjustment of the rest of the family.
    """
    ps = [float(p) for p in pvalues]
    for p in ps:
        if not math.isfinite(p) or p < 0.0 or p > 1.0:
            raise ValueError(f"invalid p-value: {p!r}")
    m = len(ps)
    order = sorted(range(m), key=lambda i: ps[i])
    adj = [0.0] * m
    running = 0.0
    for rank, i in enumerate(order):
        running = max(running, min(1.0, (m - rank) * ps[i]))
        adj[i] = running
    return adj


def betting_eprocess(
    xs: Sequence[Number],
    mu0: float,
    *,
    lo: float,
    hi: float,
    alternative: str = "greater",
    alpha: float = 0.05,
) -> Dict[str, float]:
    """Anytime-valid e-process for H0: mean <= mu0 ('greater') or mean >= mu0 ('less').

    Outcomes are clipped to [lo, hi] and scaled to [0, 1]. Bets use the predictable
    plug-in ``lambda_t = sqrt(2 log(1/alpha) / (sigma2_{t-1} * t * log(1 + t)))``,
    truncated to half the admissible range so wealth stays positive.

    Returns ``{"wealth", "max_wealth", "n"}``; ``max_wealth >= 1/alpha`` rejects H0 at
    level alpha, at any data-dependent stopping time. When ``mu0`` sits at or beyond a
    bound, H0 cannot be rejected and ``{"wealth": 1, "max_wealth": 1, "n": 0}`` is
    returned.
    """
    if not hi > lo:
        raise ValueError("need hi > lo")
    if alternative not in ("greater", "less"):
        raise ValueError("alternative must be 'greater' or 'less'")
    alpha = _check_alpha(alpha)
    values = [float(x) for x in xs]
    if any(not math.isfinite(v) for v in values):
        raise ValueError("non-finite observation")
    m = (min(max(float(mu0), lo), hi) - lo) / (hi - lo)
    if alternative == "less":
        m = 1.0 - m
    if not 0.0 < m < 1.0:
        return {"wealth": 1.0, "max_wealth": 1.0, "n": 0}
    wealth, peak, n = 1.0, 1.0, 0
    sum_y, sum_sq = 0.0, 0.0          # running sums behind the shrunk plug-ins
    mean_hat, var_hat = 0.5, 0.25     # mu_hat_0 = 1/2, sigma2_hat_0 = 1/4
    cap = 0.5 / m
    log_inv_alpha = math.log(1.0 / alpha)
    for t, x in enumerate(values, start=1):
        y = (min(max(x, lo), hi) - lo) / (hi - lo)
        if alternative == "less":
            y = 1.0 - y
        # the bet uses only data before t (predictable), so wealth is a supermartingale under H0
        lam = math.sqrt(2.0 * log_inv_alpha / (max(var_hat, 1e-4) * t * math.log(1.0 + t)))
        lam = max(0.0, min(lam, cap))
        wealth *= 1.0 + lam * (y - m)
        peak = max(peak, wealth)
        n = t
        sum_sq += (y - mean_hat) ** 2
        sum_y += y
        mean_hat = (0.5 + sum_y) / (t + 1)       # WSR: (1/2 + sum y_i) / (t + 1)
        var_hat = (0.25 + sum_sq) / (t + 1)      # WSR: (1/4 + sum (y_i - mu_hat)^2) / (t + 1)
    return {"wealth": wealth, "max_wealth": peak, "n": n}


def sequential_ship_monitor(
    nets: Sequence[Optional[Number]],
    baseline: float,
    *,
    lo: float,
    hi: float,
    alpha: float = 0.05,
) -> Dict[str, object]:
    """Anytime-valid benefit/harm read of a change's per-trade result against a baseline.

    Two one-sided e-processes run side by side: one for mean > baseline (benefit) and
    one for mean < baseline (harm). Each spends ``alpha / 2``, so each verdict needs its
    e-value to reach ``2 / alpha``. By the union bound, the chance of ANY false verdict
    (benefit or harm) under the null stays at or below ``alpha``, however often the
    monitor is read.

    ``BENEFIT_EVIDENCED`` when the benefit e-process crosses ``2/alpha``;
    ``HARM_EVIDENCED`` when the harm one does; ``COLLECTING`` otherwise.
    ``None`` and non-finite entries are skipped (they are not zero outcomes).

    Report-only: a HARM verdict should trigger the change's named rollback by a person
    or a governed process; this function never acts.
    """
    alpha = _check_alpha(alpha)
    xs = [float(x) for x in nets if x is not None and math.isfinite(float(x))]
    # [FIX 2026-10-10] V1 spent the full alpha on EACH side (threshold 1/alpha, e.g. 20),
    # so its combined two-sided false-alarm bound was 2*alpha (10% at alpha=0.05).
    # Spending alpha/2 per side restores the stated level. Found by the sidecars review
    # (06_..., finding 8); test: test_monitor_spends_half_alpha_per_side.
    side_alpha = alpha / 2.0
    threshold = 1.0 / side_alpha
    up = betting_eprocess(xs, baseline, lo=lo, hi=hi, alternative="greater", alpha=side_alpha)
    down = betting_eprocess(xs, baseline, lo=lo, hi=hi, alternative="less", alpha=side_alpha)
    if up["max_wealth"] >= threshold:
        verdict = "BENEFIT_EVIDENCED"
    elif down["max_wealth"] >= threshold:
        verdict = "HARM_EVIDENCED"
    else:
        verdict = "COLLECTING"
    mean = (sum(xs) / len(xs)) if xs else None
    return {
        "verdict": verdict,
        "n": len(xs),
        "mean": None if mean is None else round(mean, 1),
        "baseline": baseline,
        "e_benefit": round(up["max_wealth"], 2),
        "e_harm": round(down["max_wealth"], 2),
        "threshold": threshold,
        "alpha": alpha,
        "alpha_per_side": side_alpha,
        "bounds": [lo, hi],
        "method": "betting e-process (anytime-valid, Ville), clipped outcomes",
    }
