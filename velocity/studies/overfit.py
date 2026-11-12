"""Overfitting checks: probabilistic and deflated Sharpe ratios, and PBO by CSCV (S08-P07; ADR-004; PROTOCOL.md §1).

Built in-house from the published formulas, with no third-party code (ADR-004: `pypbo` is AGPL and is never copied):

- **Probabilistic Sharpe ratio** (Bailey and López de Prado 2012, "The Sharpe ratio efficient frontier"):
  ``PSR(SR*) = Phi((SR - SR*) sqrt(T - 1) / sqrt(1 - skew SR + (kurt - 1) / 4 SR^2))``, with SR, SR* per period and
  ``kurt`` the raw (not excess) kurtosis, 3 for a normal series.
- **Deflated Sharpe ratio** (Bailey and López de Prado 2014, "The deflated Sharpe ratio"): the PSR against
  ``SR0 = sqrt(V) ((1 - gamma) Phi^-1(1 - 1/N) + gamma Phi^-1(1 - 1/(N e)))``, the expected best Sharpe ratio of
  N trials with no skill, where V is the variance of the trials' Sharpe estimates and gamma Euler's constant.
- **Probability of backtest overfitting** (Bailey, Borwein, López de Prado and Zhu 2017, "The probability of
  backtest overfitting"; combinatorially symmetric cross-validation, CSCV): the share of the C(S, S/2) splits of S
  time blocks in which the configuration best in-sample ranks at or below the median out of sample.

Statistics use floats (ADR-007). Nothing here reads data, places an order or changes a setting: a result is evidence,
not permission.
"""

from __future__ import annotations

import itertools
import math
from dataclasses import dataclass
from statistics import NormalDist
from typing import Callable, Sequence

EULER_GAMMA = 0.5772156649015329
_NORMAL = NormalDist()


def expected_max_z(n_trials: int) -> float:
    """The expected largest of ``n_trials`` independent standard normal draws, by Bailey and López de Prado's (2014)
    approximation ``(1 - gamma) Phi^-1(1 - 1/N) + gamma Phi^-1(1 - 1/(N e))``; 0 for one trial."""
    if isinstance(n_trials, bool) or not isinstance(n_trials, int) or n_trials < 1:
        raise ValueError(f"n_trials must be a whole number >= 1, not {n_trials!r}")
    if n_trials == 1:
        return 0.0
    return ((1 - EULER_GAMMA) * _NORMAL.inv_cdf(1 - 1 / n_trials)
            + EULER_GAMMA * _NORMAL.inv_cdf(1 - 1 / (n_trials * math.e)))


def expected_max_z_exact(n_trials: int, *, steps: int = 4000, bound: float = 10.0) -> float:
    """The same expectation by numerical integration, ``E[max] = integral of x N phi(x) Phi(x)^(N-1) dx``
    (Simpson's rule on [-bound, bound]): a check on the approximation, exact to about 1e-9 for N up to 10,000."""
    if isinstance(n_trials, bool) or not isinstance(n_trials, int) or n_trials < 1:
        raise ValueError(f"n_trials must be a whole number >= 1, not {n_trials!r}")
    if steps % 2:
        steps += 1
    h = 2 * bound / steps
    acc = 0.0
    for i in range(steps + 1):
        x = -bound + i * h
        f = x * n_trials * _NORMAL.pdf(x) * _NORMAL.cdf(x) ** (n_trials - 1)
        acc += f * (1 if i in (0, steps) else 4 if i % 2 else 2)
    return acc * h / 3


def sharpe_threshold(n_trials: int, var_sharpe: float) -> float:
    """SR0: the Sharpe ratio the best of ``n_trials`` skill-free trials is expected to show, when the trials'
    Sharpe estimates vary with variance ``var_sharpe`` (per period, the same units as the Sharpe ratio squared)."""
    if not math.isfinite(var_sharpe) or var_sharpe < 0:
        raise ValueError(f"var_sharpe must be finite and >= 0, not {var_sharpe!r}")
    return math.sqrt(var_sharpe) * expected_max_z(n_trials)


def null_sharpe_variance(n_obs: int) -> float:
    """The variance of a per-period Sharpe estimate from ``n_obs`` normal values when the true Sharpe ratio is 0:
    ``1 / (n_obs - 1)``, the scale the PSR's ``sqrt(T - 1)`` uses. With it, SR0 in t units is ``expected_max_z``."""
    if n_obs < 2:
        raise ValueError(f"n_obs must be >= 2, not {n_obs!r}")
    return 1.0 / (n_obs - 1)


def probabilistic_sharpe(sharpe: float, n_obs: int, *, benchmark: float = 0.0, skew: float = 0.0,
                         kurtosis: float = 3.0) -> float:
    """PSR: the probability that the true per-period Sharpe ratio exceeds ``benchmark``, given an estimate
    ``sharpe`` from ``n_obs`` values with the stated skewness and raw kurtosis (3 for a normal series)."""
    if n_obs < 2:
        raise ValueError(f"n_obs must be >= 2, not {n_obs!r}")
    if not all(math.isfinite(v) for v in (sharpe, benchmark, skew, kurtosis)):
        raise ValueError("sharpe, benchmark, skew and kurtosis must be finite")
    spread = 1.0 - skew * sharpe + (kurtosis - 1.0) / 4.0 * sharpe * sharpe
    if spread <= 0:
        raise ValueError(f"1 - skew SR + (kurt - 1)/4 SR^2 = {spread!r} is not positive for these moments")
    return _NORMAL.cdf((sharpe - benchmark) * math.sqrt(n_obs - 1) / math.sqrt(spread))


def deflated_sharpe(sharpe: float, n_obs: int, n_trials: int, var_sharpe: float, *, skew: float = 0.0,
                    kurtosis: float = 3.0) -> float:
    """DSR: the PSR against SR0, the expected best Sharpe ratio of ``n_trials`` skill-free trials. PROTOCOL.md §1
    asks DSR >= 0.95 for a rule promoted to the strategy."""
    return probabilistic_sharpe(sharpe, n_obs, benchmark=sharpe_threshold(n_trials, var_sharpe), skew=skew,
                                kurtosis=kurtosis)


def sharpe_from_interval(mean: float, lo: float, hi: float, n_obs: int, *, level: float = 0.95) -> float:
    """The per-period Sharpe ratio that a reported mean and its two-sided ``level`` interval imply:
    ``se = (hi - lo) / (2 z)``, ``SR = mean / (se sqrt(n_obs))``.

    With a block-bootstrap or HAR interval this is the *effective* Sharpe ratio: the one a series of independent
    values with the same t statistic would have, so the overlap the interval allows for is kept. A percentile
    interval need not be symmetric; the width-based se is then an approximation (INFERRED)."""
    if n_obs < 2:
        raise ValueError(f"n_obs must be >= 2, not {n_obs!r}")
    if not 0.0 < level < 1.0:
        raise ValueError(f"level must be in (0, 1), not {level!r}")
    if not all(math.isfinite(v) for v in (mean, lo, hi)) or not lo < hi:
        raise ValueError(f"need finite values with lo < hi, not ({mean!r}, {lo!r}, {hi!r})")
    se = (hi - lo) / (2 * _NORMAL.inv_cdf(0.5 + level / 2))
    return mean / (se * math.sqrt(n_obs))


# ------------------------------------------------------------------------------------------------ PBO by CSCV

@dataclass(frozen=True)
class PboResult:
    """``pbo`` is the share of splits whose in-sample best ranks at or below the out-of-sample median
    (``logit <= 0``); ``logits`` holds one value per split, in the order of ``itertools.combinations``."""
    pbo: float
    logits: tuple[float, ...]
    n_blocks: int
    n_splits: int
    n_configs: int
    rows_used: int
    rows_dropped: int


def sharpe_metric(n: int, total: float, total_sq: float) -> float:
    """The Sharpe ratio (mean over sample standard deviation) from a count, a sum and a sum of squares. A flat
    series scores 0 when its mean is 0 and plus or minus infinity otherwise."""
    if n < 2:
        raise ValueError(f"a block set needs at least 2 values, not {n}")
    mean = total / n
    var = max(0.0, (total_sq - n * mean * mean) / (n - 1))
    if var == 0.0:
        return 0.0 if mean == 0 else math.copysign(math.inf, mean)
    return mean / math.sqrt(var)


def mean_metric(n: int, total: float, total_sq: float) -> float:
    """The mean, for CSCV on mean returns instead of Sharpe ratios."""
    if n < 1:
        raise ValueError("a block set needs at least 1 value")
    return total / n


def _average_ranks(values: Sequence[float]) -> list[float]:
    """Ranks from 1 (smallest) to N, ties sharing their average rank."""
    order = sorted(range(len(values)), key=lambda i: values[i])
    ranks = [0.0] * len(values)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
            j += 1
        for k in range(i, j + 1):
            ranks[order[k]] = (i + j) / 2 + 1
        i = j + 1
    return ranks


def pbo_cscv(returns: Sequence[Sequence[float]], *, n_blocks: int = 16,
             metric: Callable[[int, float, float], float] = sharpe_metric) -> PboResult:
    """PBO by CSCV (Bailey, Borwein, López de Prado and Zhu 2017).

    ``returns`` holds T rows in time order (one per period, e.g. one per signal week), each with the N
    configurations' results. The rows are cut into ``n_blocks`` contiguous blocks of equal size; the
    ``T mod n_blocks`` earliest rows are dropped so the blocks are equal (``rows_dropped`` says how many). For each of
    the C(S, S/2) ways to choose half the blocks as in-sample:

    - the configuration with the best in-sample ``metric`` is chosen (on a tie, the lowest column index);
    - its out-of-sample rank r among the N (1 = worst, ties averaged) gives ``w = r / (N + 1)`` and
      ``logit = ln(w / (1 - w))``.

    PBO is the share of splits with ``logit <= 0``: the in-sample choice did no better than the out-of-sample
    median. Every value must be finite."""
    if isinstance(n_blocks, bool) or not isinstance(n_blocks, int) or n_blocks < 2 or n_blocks % 2:
        raise ValueError(f"n_blocks must be an even whole number >= 2, not {n_blocks!r}")
    rows = [list(map(float, r)) for r in returns]
    if not rows:
        raise ValueError("no rows")
    n_configs = len(rows[0])
    if n_configs < 2 or any(len(r) != n_configs for r in rows):
        raise ValueError("every row needs the same number (>= 2) of configurations")
    if not all(math.isfinite(v) for r in rows for v in r):
        raise ValueError("every value must be finite")
    size = len(rows) // n_blocks
    if size < 1:
        raise ValueError(f"{len(rows)} rows are too few for {n_blocks} blocks")
    dropped = len(rows) - size * n_blocks
    rows = rows[dropped:]
    # Per block and configuration: the count, sum and sum of squares, so each split costs O(S N).
    sums = [[0.0] * n_configs for _ in range(n_blocks)]
    squares = [[0.0] * n_configs for _ in range(n_blocks)]
    for b in range(n_blocks):
        for r in rows[b * size:(b + 1) * size]:
            for j, v in enumerate(r):
                sums[b][j] += v
                squares[b][j] += v * v
    logits: list[float] = []
    every = range(n_blocks)
    for chosen in itertools.combinations(every, n_blocks // 2):
        inside = set(chosen)
        outside = [b for b in every if b not in inside]
        n_half = size * len(chosen)

        def scores(blocks: Sequence[int]) -> list[float]:
            return [metric(n_half, math.fsum(sums[b][j] for b in blocks), math.fsum(squares[b][j] for b in blocks))
                    for j in range(n_configs)]

        is_scores = scores(chosen)
        best = max(range(n_configs), key=lambda j: (is_scores[j], -j))
        w = _average_ranks(scores(outside))[best] / (n_configs + 1)
        logits.append(math.log(w / (1 - w)))
    pbo = sum(1 for lam in logits if lam <= 0) / len(logits)
    return PboResult(pbo, tuple(logits), n_blocks, len(logits), n_configs, len(rows), dropped)
