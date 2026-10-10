"""Float series versions of the indicators, for rolling studies and regime features:
efficiency-ratio series, Bollinger-bandwidth series, Wilder ADX/DI series, z-score of the
last value, and a numerically stable sigmoid.

STATUS: PROVEN in V1 -> PORTED+TESTED

PROVENANCE
    V1 path:   indicators.py (_er_series_f, _bbw_series_f, _adx_series_f, _zscore_last,
               _sigmoid), commit a454538f
    V1 tests:  no direct unit tests; V1's math auditor (sidecar/math_audit/run.py) checked
               z-score standardisation and the sigma ~ 0 guard, sigmoid bounds and
               monotonicity, BBW agreement with the Decimal function (|delta| = 6e-13) and
               ADX/DI agreement with the Decimal function; V1's regime classifier used
               them live.

ALIGNMENT (important for point-in-time joins)
    For ``m`` input bars and period ``n``:
    * ``efficiency_ratio_series`` -> value k belongs to bar ``n + k`` (first at bar n).
    * ``bollinger_bandwidth_series`` -> value k belongs to bar ``n - 1 + k``.
    * ``adx_series`` -> ``pdi[k]`` / ``mdi[k]`` belong to bar ``n + k``;
      ``adx[k]`` belongs to bar ``2n - 1 + k``.

CHANGES MADE IN EXTRACTION
    * ``efficiency_ratio_series`` (V1 ``_er_series_f``) needed ``n + 2`` bars although the
      first value only needs ``n + 1``; it now returns that first value.
    * ``bollinger_bandwidth_series`` computes each window with a two-pass mean/variance
      (``math.fsum``) instead of V1's running sum of squares, which drifts on long series
      of large prices. Values agree with V1 to ~1e-12 on normal data; O(m*n) instead of
      O(m), which is negligible for daily bars.
    * ``adx_series`` gains ``require_adx`` (default True = V1 behaviour: all three lists
      empty until an ADX value exists); ``False`` returns the DI lists as soon as they
      exist (used by ``adx_wilder``).
    * Inputs are validated: equal lengths, finite values, ``n >= 1``.
    * Public names without leading underscores; type hints.

KNOWN LIMITATIONS
    * ``zscore_last`` is an anomaly measure (distance from the window mean), not a trend
      strength measure: a sustained trend normalises back to z ~ 0 (V1 math-auditor note).
    * Float arithmetic: use ``decimal_indicators`` where values feed money decisions.
"""
from __future__ import annotations

import math
from typing import List, Sequence, Tuple

__all__ = [
    "zscore_last",
    "sigmoid",
    "efficiency_ratio_series",
    "bollinger_bandwidth_series",
    "adx_series",
]


def _finite_floats(name: str, values: Sequence[float]) -> List[float]:
    out = []
    for v in values:
        if isinstance(v, bool):
            raise ValueError(f"{name}: boolean is not a number")
        f = float(v)
        if not math.isfinite(f):
            raise ValueError(f"{name}: non-finite value")
        out.append(f)
    return out


def _check_n(n: int) -> int:
    if isinstance(n, bool) or not isinstance(n, int) or n < 1:
        raise ValueError("n must be an int >= 1")
    return n


def zscore_last(vals: Sequence[float], window: int) -> Tuple[float, bool]:
    """Return ``(z_last, indeterminate)``: z-score of the last value within the trailing
    ``window`` (sample sd, n-1). Indeterminate (z = 0.0) when fewer than
    ``max(20, window // 4)`` values are available or the sd is ~0."""
    _check_n(window)
    xs = _finite_floats("vals", vals)
    if not xs:
        return 0.0, True
    w = xs[-window:] if len(xs) >= window else xs
    if len(w) < max(20, window // 4):
        return 0.0, True
    mu = math.fsum(w) / len(w)
    var = math.fsum((x - mu) * (x - mu) for x in w) / max(1, (len(w) - 1))
    sig = math.sqrt(var)
    if sig < 1e-12:
        return 0.0, True
    return (w[-1] - mu) / sig, False


def sigmoid(x: float, k: float, theta: float) -> float:
    """Numerically stable logistic ``1 / (1 + exp(-k (x - theta)))``."""
    y = k * (x - theta)
    if y >= 0:
        return 1.0 / (1.0 + math.exp(-y))
    ez = math.exp(y)
    return ez / (1.0 + ez)


def efficiency_ratio_series(closes: Sequence[float], n: int) -> List[float]:
    """Kaufman efficiency ratio for every bar from bar ``n`` on, O(m)."""
    _check_n(n)
    c = _finite_floats("closes", closes)
    m = len(c)
    if m < n + 1:
        return []
    diffs = [0.0] * m
    for i in range(1, m):
        diffs[i] = abs(c[i] - c[i - 1])
    out: List[float] = []
    roll = math.fsum(diffs[1:n + 1])
    for i in range(n, m):
        if i > n:
            roll += diffs[i] - diffs[i - n]
        net = abs(c[i] - c[i - n])
        out.append(net / roll if roll > 0 else 0.0)
    return out


def bollinger_bandwidth_series(closes: Sequence[float], n: int, k: float = 2.0) -> List[float]:
    """Bollinger bandwidth ``2*k*sd/mean`` (population sd) for every bar from bar n-1 on.
    A zero-mean window yields 0.0 (as in V1)."""
    _check_n(n)
    c = _finite_floats("closes", closes)
    out: List[float] = []
    for i in range(n - 1, len(c)):
        w = c[i - n + 1:i + 1]
        mean = math.fsum(w) / n
        var = math.fsum((x - mean) * (x - mean) for x in w) / n
        out.append((2.0 * k * math.sqrt(var) / mean) if mean != 0 else 0.0)
    return out


def adx_series(highs: Sequence[float], lows: Sequence[float], closes: Sequence[float], n: int,
               *, require_adx: bool = True) -> Tuple[List[float], List[float], List[float]]:
    """Wilder ADX / +DI / -DI series. See the module docstring for alignment.

    With ``require_adx=True`` (V1 behaviour) all three lists are empty until at least one
    ADX value exists (``2n`` bars). With ``False`` the DI lists are returned from ``n + 1``
    bars on and the ADX list may be empty.
    """
    _check_n(n)
    if not (len(highs) == len(lows) == len(closes)):
        raise ValueError("highs, lows and closes must have equal length")
    H = _finite_floats("highs", highs)
    L = _finite_floats("lows", lows)
    C = _finite_floats("closes", closes)
    m = len(C)
    if m < n + 1:
        return [], [], []

    tr = [0.0] * m
    pdm = [0.0] * m
    mdm = [0.0] * m
    for i in range(1, m):
        up = H[i] - H[i - 1]
        dn = L[i - 1] - L[i]
        pdm[i] = up if (up > dn and up > 0) else 0.0
        mdm[i] = dn if (dn > up and dn > 0) else 0.0
        tr[i] = max(H[i] - L[i], abs(H[i] - C[i - 1]), abs(L[i] - C[i - 1]))

    atr_s = math.fsum(tr[1:n + 1])
    pdm_s = math.fsum(pdm[1:n + 1])
    mdm_s = math.fsum(mdm[1:n + 1])

    pdi_list: List[float] = []
    mdi_list: List[float] = []
    dx_list: List[float] = []
    for i in range(n, m):
        if i > n:
            atr_s = atr_s - (atr_s / n) + tr[i]
            pdm_s = pdm_s - (pdm_s / n) + pdm[i]
            mdm_s = mdm_s - (mdm_s / n) + mdm[i]
        if atr_s <= 0:
            pdi = mdi = 0.0
        else:
            pdi = 100.0 * (pdm_s / atr_s)
            mdi = 100.0 * (mdm_s / atr_s)
        pdi_list.append(pdi)
        mdi_list.append(mdi)
        denom = pdi + mdi
        dx_list.append(100.0 * abs(pdi - mdi) / denom if denom > 0 else 0.0)

    if len(dx_list) < n:
        return ([], [], []) if require_adx else ([], pdi_list, mdi_list)

    adx_v = math.fsum(dx_list[:n]) / n
    adx_list: List[float] = [adx_v]
    for i in range(n, len(dx_list)):
        adx_v = ((adx_v * (n - 1)) + dx_list[i]) / n
        adx_list.append(adx_v)
    return adx_list, pdi_list, mdi_list
