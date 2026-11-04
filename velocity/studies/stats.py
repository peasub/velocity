"""Week-level statistics for the VH studies (PROTOCOL.md; ADR-004)."""

from __future__ import annotations

import math
import random
import statistics
from dataclasses import dataclass
from typing import Sequence


@dataclass(frozen=True)
class WeekTest:
    weeks: int
    mean: float
    lo: float | None
    hi: float | None
    p_two_sided: float | None


def week_bootstrap(values: Sequence[float], *, n_boot: int = 2000, seed: int = 0, alpha: float = 0.05,
                   block: int = 1) -> WeekTest:
    """One value per week, in time order: the mean, a percentile interval, and a bootstrap two-sided p-value for
    "mean = 0" (shifted-null method). ``block`` > 1 resamples runs of that many consecutive weeks (a moving-block
    bootstrap), for weekly values that overlap: 20-session holds span about four signal weeks (Juno's VH readiness
    review; VH_COMMON Changes, 2026-10-14)."""
    xs = [float(v) for v in values if v is not None and math.isfinite(v)]
    if len(xs) < 2:
        return WeekTest(len(xs), statistics.fmean(xs) if xs else float("nan"), None, None, None)
    rng = random.Random(seed)
    mean = statistics.fmean(xs)
    centred = [x - mean for x in xs]
    size = max(1, min(block, len(xs)))
    draws, null = [], []
    for _ in range(n_boot):
        idx: list[int] = []
        while len(idx) < len(xs):
            start = rng.randrange(len(xs) - size + 1)
            idx.extend(range(start, start + size))
        idx = idx[:len(xs)]
        draws.append(statistics.fmean(xs[i] for i in idx))
        null.append(statistics.fmean(centred[i] for i in idx))
    draws.sort()
    lo = draws[int(math.floor(alpha / 2 * n_boot))]
    hi = draws[min(n_boot - 1, int(math.ceil((1 - alpha / 2) * n_boot)) - 1)]
    p = (sum(1 for d in null if abs(d) >= abs(mean)) + 1) / (n_boot + 1)
    return WeekTest(len(xs), mean, lo, hi, p)


def t_cdf(t: float, df: int) -> float:
    """Student's t CDF for a whole number of degrees of freedom, in closed form (Abramowitz & Stegun 26.7.3-4).
    Pure math: the project has no scipy."""
    if df < 1 or int(df) != df:
        raise ValueError(f"df must be a whole number >= 1, not {df!r}")
    if math.isnan(t):
        raise ValueError("t is NaN")
    theta = math.atan(t / math.sqrt(df))
    s, c = math.sin(theta), math.cos(theta)
    if df % 2:
        acc = term = c if df > 1 else 0.0
        for k in range(1, (df - 3) // 2 + 1):
            term *= c * c * (2 * k) / (2 * k + 1)
            acc += term
        inner = (2 / math.pi) * (theta + s * acc)
    else:
        acc = term = 1.0
        for k in range(1, (df - 2) // 2 + 1):
            term *= c * c * (2 * k - 1) / (2 * k)
            acc += term
        inner = s * acc
    return min(1.0, max(0.0, 0.5 + inner / 2))


def t_ppf(p: float, df: int) -> float:
    """The quantile of ``t_cdf`` by bisection (to about 1e-12)."""
    if not 0.0 < p < 1.0:
        raise ValueError(f"p must be in (0, 1), not {p!r}")
    lo, hi = -1.0, 1.0
    while t_cdf(lo, df) > p:
        lo *= 2
    while t_cdf(hi, df) < p:
        hi *= 2
    for _ in range(200):
        mid = (lo + hi) / 2
        if t_cdf(mid, df) < p:
            lo = mid
        else:
            hi = mid
        if hi - lo < 1e-12 * max(1.0, abs(mid)):
            break
    return (lo + hi) / 2


@dataclass(frozen=True)
class HarTest:
    """A mean of weekly values with a standard error that allows for overlap between neighbouring weeks (HAR).

    ``lo`` and ``hi`` are the 95% two-sided interval, ``p_two_sided`` tests "mean = 0" and ``p_greater`` the
    one-sided "mean <= 0"; all from t with ``df`` degrees of freedom. None when there are fewer than 2 values."""
    weeks: int
    mean: float
    lo: float | None
    hi: float | None
    p_two_sided: float | None
    se: float | None = None
    df: int | None = None
    p_greater: float | None = None


def ewc_df(n: int) -> int:
    """The number of cosine terms B for ``n`` weekly values: round(0.4 n^(2/3)), at least 1 and at most n - 1
    (Lazarus, Lewis, Stock and Watson 2018, "HAR inference: recommendations for practice"). 4 at 26, 6 at 52."""
    return max(1, min(n - 1, math.floor(0.4 * n ** (2 / 3) + 0.5)))


def ewc_test(values: Sequence[float], *, df: int | None = None, alpha: float = 0.05) -> HarTest:
    """The mean of ``values`` (in time order) with the equal-weighted cosine (EWC) long-run variance:
    ``Omega = mean of Lambda_j^2`` over j = 1..B, ``Lambda_j = sqrt(2/n) sum_t cos(pi j (t - 1/2) / n) x_t``, and
    ``t = mean / sqrt(Omega / n)`` read against Student's t with B degrees of freedom.

    For independent normal values the t is exactly t(B); for values that overlap (20-session holds sampled weekly)
    the low-frequency terms carry the overlap, which a bootstrap of 26 values understates (Juno's S08-P06 review,
    F2). ``df`` defaults to ``ewc_df(n)``."""
    xs = [float(v) for v in values if v is not None and math.isfinite(v)]
    n = len(xs)
    if n < 2:
        return HarTest(n, statistics.fmean(xs) if xs else float("nan"), None, None, None)
    b = ewc_df(n) if df is None else int(df)
    if not 1 <= b <= n - 1:
        raise ValueError(f"B must be between 1 and {n - 1} for {n} values, not {b}")
    mean = statistics.fmean(xs)
    dev = [x - mean for x in xs]  # the cosines sum to 0, so this changes nothing but rounding: a flat series has se 0
    lams = [math.sqrt(2.0 / n) * math.fsum(math.cos(math.pi * j * (t + 0.5) / n) * x for t, x in enumerate(dev))
            for j in range(1, b + 1)]
    se = math.sqrt(math.fsum(lam * lam for lam in lams) / b / n)
    if se == 0.0:  # no variation at all: the sign of the mean is certain
        p_greater = 0.0 if mean > 0 else 1.0
        return HarTest(n, mean, mean, mean, 1.0 if mean == 0 else 0.0, 0.0, b, p_greater)
    tstat = mean / se
    half = t_ppf(1 - alpha / 2, b) * se
    p_greater = 1.0 - t_cdf(tstat, b)
    return HarTest(n, mean, mean - half, mean + half, min(1.0, 2 * min(p_greater, 1.0 - p_greater)), se, b, p_greater)


def verdict(test: WeekTest, robust: WeekTest) -> str:
    """PROTOCOL.md: PASS needs mean > 0, lower bound > 0, and the same at 2x slippage; FAIL when mean <= 0 or the
    interval is wholly below 0; otherwise INCONCLUSIVE."""
    if test.lo is None or robust.lo is None:
        return "INCONCLUSIVE"
    if test.mean > 0 and test.lo > 0 and robust.mean > 0 and robust.lo > 0:
        return "PASS"
    if test.mean <= 0 or (test.hi is not None and test.hi < 0):
        return "FAIL"
    return "INCONCLUSIVE"
