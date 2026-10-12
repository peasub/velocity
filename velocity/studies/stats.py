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


def week_bootstrap(values: Sequence[float], *, n_boot: int = 2000, seed: int = 0, alpha: float = 0.05) -> WeekTest:
    """One value per independent week: the mean, a percentile interval, and a bootstrap two-sided p-value
    for "mean = 0" (shifted-null method)."""
    xs = [float(v) for v in values if v is not None and math.isfinite(v)]
    if len(xs) < 2:
        return WeekTest(len(xs), statistics.fmean(xs) if xs else float("nan"), None, None, None)
    rng = random.Random(seed)
    mean = statistics.fmean(xs)
    centred = [x - mean for x in xs]
    draws, null = [], []
    for _ in range(n_boot):
        idx = [rng.randrange(len(xs)) for _ in xs]
        draws.append(statistics.fmean(xs[i] for i in idx))
        null.append(statistics.fmean(centred[i] for i in idx))
    draws.sort()
    lo = draws[int(math.floor(alpha / 2 * n_boot))]
    hi = draws[min(n_boot - 1, int(math.ceil((1 - alpha / 2) * n_boot)) - 1)]
    p = (sum(1 for d in null if abs(d) >= abs(mean)) + 1) / (n_boot + 1)
    return WeekTest(len(xs), mean, lo, hi, p)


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
