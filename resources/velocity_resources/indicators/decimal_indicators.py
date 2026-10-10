"""Classic technical indicators on Decimal inputs (last value only): EMA, RSI, ATR,
Bollinger bandwidth, Kaufman efficiency ratio, Wilder ADX/DI.

STATUS: PROVEN in V1 -> PORTED+TESTED (fixes and two canonical variants added; see below)

PROVENANCE
    V1 path:   indicators.py (ema, rsi, atr, bollinger_bandwidth, directional_efficiency,
               adx_wilder) and utils.py (D0/D1 constants only)
    V1 commit: a454538f
    V1 tests:  no direct unit tests; exercised by V1's math auditor
               (sidecar/math_audit/run.py, report PRL/REPORTS/latest_math_audit.md:
               14 PASS / 0 FLAG - property checks only: bounds, direction, flat = 0,
               cross-implementation agreement of the last DI value) and by V1's live
               regime classifier for months. V1 ran them on 1-minute and 5-minute ETH bars;
               the formulas are bar-length independent and are used here on daily bars.

CANONICAL DEFINITIONS CHECKED (known-answer tests in tests/test_indicators.py)
    EMA      alpha = 2/(n+1), recursive. V1 seeds with the FIRST value (= pandas
             ``ewm(span=n, adjust=False)``); ``seed="sma"`` seeds with the mean of the first
             n values (TA-Lib / most charting packages). Both converge on long histories.
    RSI      Wilder (1978): average gain/loss seeded with the simple mean of the first n
             changes, then Wilder smoothing avg = (avg*(n-1) + x)/n over ALL history.
             Checked against the published StockCharts example (19 values, 2 dp).
             V1's ``rsi`` was NOT Wilder: it averaged the last n changes with a simple mean
             (Cutler's RSI). Both are provided under honest names.
    ATR      Wilder: first ATR = mean of the first n true ranges, then Wilder smoothing.
             True range needs a previous close, so the first bar contributes no TR
             (TA-Lib convention). V1's ``atr`` was the simple mean of the last n TRs and is
             kept as ``atr_sma``.
    BBW      (upper - lower) / middle = 2*k*sd/mean with POPULATION sd (Bollinger).
    ER       Kaufman efficiency ratio |C_t - C_{t-n}| / sum |C_i - C_{i-1}|.
    ADX      Wilder: TR/+DM/-DM summed over the first n bars, then Wilder smoothing;
             DI = 100*DM/TR; DX = 100*|DI+ - DI-|/(DI+ + DI-); first ADX = mean of the
             first n DX values, then (ADX*(n-1) + DX)/n.

CHANGES MADE IN EXTRACTION (bugs fixed, each with a test that fails on V1 - see CHANGELOG)
    * ``adx_wilder``: V1 skipped the first DX value (it updated the smoothed sums BEFORE
      computing the first DI), so its ADX seed averaged DX[n+1..2n] instead of
      DX[n..2n-1] and disagreed with V1's own ``_adx_series_f``. Now canonical and equal
      to ``adx_series(...)[0][-1]``.
    * RSI of a flat series: V1 returned 100 ("maximally overbought") when there were no
      gains AND no losses - e.g. a halted stock. Both RSI variants now return 50.
    * Mismatched high/low/close lengths raised nothing in V1 and silently paired the
      wrong bars (negative indexing). They now raise ``ValueError``.
    * Inputs are coerced to Decimal (int, str, float via ``str``, Decimal); NaN, infinite
      and boolean values raise ``ValueError``; ``length < 1`` raises ``ValueError``.
    * ``bollinger_bandwidth`` uses ``Decimal.sqrt`` instead of a float round trip.
    * Renamed for honesty: ``rsi`` -> ``rsi_cutler``, ``atr`` -> ``atr_sma``,
      ``directional_efficiency`` -> ``efficiency_ratio``. New: ``rsi_wilder``,
      ``atr_wilder``, ``ema(seed="sma")``.

KNOWN LIMITATIONS
    * Last-value functions recompute from the full list each call: O(n) per call. For long
      histories evaluated bar by bar use the float series in ``float_series``.
    * ``adx_wilder`` computes in float internally (as V1 did) and returns Decimal.
    * Results are only as point-in-time as the bars you pass: pass CLOSED bars only
      (see ``velocity_resources.data.closed_bars``).
"""
from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Iterable, List, Optional, Sequence, Tuple, Union

__all__ = [
    "to_decimals",
    "ema",
    "rsi_cutler",
    "rsi_wilder",
    "atr_sma",
    "atr_wilder",
    "true_ranges",
    "bollinger_bandwidth",
    "efficiency_ratio",
    "adx_wilder",
]

D0 = Decimal("0")
D1 = Decimal("1")
D50 = Decimal("50")
D100 = Decimal("100")

NumberLike = Union[Decimal, int, float, str]


def to_decimals(values: Iterable[NumberLike]) -> List[Decimal]:
    """Coerce numbers to finite Decimals (floats go through ``str``). Rejects NaN, inf, bool."""
    out: List[Decimal] = []
    for v in values:
        if isinstance(v, bool):
            raise ValueError("boolean is not a price")
        if isinstance(v, Decimal):
            d = v
        elif isinstance(v, (int, float, str)):
            try:
                d = Decimal(str(v)) if isinstance(v, float) else Decimal(v)
            except (InvalidOperation, ValueError) as exc:
                raise ValueError(f"not a number: {v!r}") from exc
        else:
            raise ValueError(f"unsupported value type: {type(v).__name__}")
        if not d.is_finite():
            raise ValueError(f"non-finite value: {v!r}")
        out.append(d)
    return out


def _check_length(length: int) -> int:
    if isinstance(length, bool) or not isinstance(length, int) or length < 1:
        raise ValueError("length must be an int >= 1")
    return length


def _hlc(highs: Sequence[NumberLike], lows: Sequence[NumberLike],
         closes: Sequence[NumberLike]) -> Tuple[List[Decimal], List[Decimal], List[Decimal]]:
    if not (len(highs) == len(lows) == len(closes)):
        raise ValueError("highs, lows and closes must have equal length")
    return to_decimals(highs), to_decimals(lows), to_decimals(closes)


# ---------------------------------------------------------------- EMA


def ema(vals: Sequence[NumberLike], length: int, *, seed: str = "first") -> Optional[Decimal]:
    """Exponential moving average of the WHOLE series (alpha = 2/(length+1)); last value.

    ``seed="first"`` (V1 behaviour) starts the recursion at the first value, equal to
    pandas ``ewm(span=length, adjust=False).mean().iloc[-1]``. ``seed="sma"`` starts at the
    mean of the first ``length`` values (TA-Lib convention). Returns ``None`` when fewer
    than ``length`` values are given.
    """
    _check_length(length)
    if seed not in ("first", "sma"):
        raise ValueError("seed must be 'first' or 'sma'")
    xs = to_decimals(vals)
    if len(xs) < length:
        return None
    k = Decimal(2) / (Decimal(length) + D1)
    if seed == "first":
        e, rest = xs[0], xs[1:]
    else:
        e, rest = sum(xs[:length], D0) / Decimal(length), xs[length:]
    for v in rest:
        e = (v * k) + (e * (D1 - k))
    return e


# ---------------------------------------------------------------- RSI


def _changes(xs: Sequence[Decimal]) -> List[Decimal]:
    return [xs[i] - xs[i - 1] for i in range(1, len(xs))]


def _rsi_from_averages(avg_gain: Decimal, avg_loss: Decimal) -> Decimal:
    if avg_loss == 0:
        return D50 if avg_gain == 0 else D100   # flat series is neutral, not overbought
    rs = avg_gain / avg_loss
    return D100 - (D100 / (D1 + rs))


def rsi_cutler(closes: Sequence[NumberLike], length: int) -> Optional[Decimal]:
    """Cutler's RSI: simple mean of the gains/losses of the LAST ``length`` changes.

    This is exactly V1's ``rsi`` (which was labelled "Wilder" but was not), except that a
    flat window returns 50 instead of 100. Needs ``length + 1`` closes.
    """
    _check_length(length)
    xs = to_decimals(closes)
    if len(xs) < length + 1:
        return None
    window = _changes(xs[-(length + 1):])
    gains = sum((c for c in window if c > 0), D0)
    losses = sum((-c for c in window if c < 0), D0)
    return _rsi_from_averages(gains / Decimal(length), losses / Decimal(length))


def rsi_wilder(closes: Sequence[NumberLike], length: int = 14) -> Optional[Decimal]:
    """Wilder's RSI over the whole series: SMA seed of the first ``length`` changes, then
    Wilder smoothing ``avg = (avg*(length-1) + x)/length``. Needs ``length + 1`` closes."""
    _check_length(length)
    xs = to_decimals(closes)
    if len(xs) < length + 1:
        return None
    ch = _changes(xs)
    n = Decimal(length)
    avg_gain = sum((c for c in ch[:length] if c > 0), D0) / n
    avg_loss = sum((-c for c in ch[:length] if c < 0), D0) / n
    for c in ch[length:]:
        gain = c if c > 0 else D0
        loss = -c if c < 0 else D0
        avg_gain = (avg_gain * (n - D1) + gain) / n
        avg_loss = (avg_loss * (n - D1) + loss) / n
    return _rsi_from_averages(avg_gain, avg_loss)


# ---------------------------------------------------------------- ATR


def true_ranges(highs: Sequence[NumberLike], lows: Sequence[NumberLike],
                closes: Sequence[NumberLike]) -> List[Decimal]:
    """True range for every bar that has a previous close (len = bars - 1)."""
    h, lo, c = _hlc(highs, lows, closes)
    return [max(h[i] - lo[i], abs(h[i] - c[i - 1]), abs(lo[i] - c[i - 1])) for i in range(1, len(c))]


def atr_sma(highs: Sequence[NumberLike], lows: Sequence[NumberLike],
            closes: Sequence[NumberLike], length: int) -> Optional[Decimal]:
    """Simple ATR: arithmetic mean of the last ``length`` true ranges (V1's ``atr``)."""
    _check_length(length)
    trs = true_ranges(highs, lows, closes)
    if len(trs) < length:
        return None
    return sum(trs[-length:], D0) / Decimal(length)


def atr_wilder(highs: Sequence[NumberLike], lows: Sequence[NumberLike],
               closes: Sequence[NumberLike], length: int = 14) -> Optional[Decimal]:
    """Wilder's ATR over the whole series: mean of the first ``length`` true ranges, then
    ``atr = (atr*(length-1) + tr)/length``. Needs ``length + 1`` bars."""
    _check_length(length)
    trs = true_ranges(highs, lows, closes)
    if len(trs) < length:
        return None
    n = Decimal(length)
    a = sum(trs[:length], D0) / n
    for tr in trs[length:]:
        a = (a * (n - D1) + tr) / n
    return a


# ---------------------------------------------------------------- Bollinger / ER


def bollinger_bandwidth(closes: Sequence[NumberLike], length: int, k: NumberLike = 2) -> Optional[Decimal]:
    """Bollinger bandwidth (upper - lower) / middle with population sd: 2*k*sd/mean.

    ``None`` with fewer than ``length`` closes or a zero mean.
    """
    _check_length(length)
    (kd,) = to_decimals([k])
    xs = to_decimals(closes)
    if len(xs) < length:
        return None
    window = xs[-length:]
    mean = sum(window, D0) / Decimal(length)
    if mean == 0:
        return None
    var = sum(((x - mean) ** 2 for x in window), D0) / Decimal(length)
    sd = var.sqrt()
    return (Decimal(2) * kd * sd) / mean


def efficiency_ratio(closes: Sequence[NumberLike], length: int) -> Optional[Decimal]:
    """Kaufman efficiency ratio over the last ``length`` changes (0 = pure chop, 1 = straight
    line). V1 name: ``directional_efficiency``. A flat window returns 0."""
    _check_length(length)
    xs = to_decimals(closes)
    if len(xs) < length + 1:
        return None
    window = xs[-(length + 1):]
    change = abs(window[-1] - window[0])
    path = sum((abs(window[i] - window[i - 1]) for i in range(1, len(window))), D0)
    if path == 0:
        return D0
    return change / path


# ---------------------------------------------------------------- ADX


def adx_wilder(highs: Sequence[NumberLike], lows: Sequence[NumberLike],
               closes: Sequence[NumberLike], n: int = 14
               ) -> Tuple[Optional[Decimal], Optional[Decimal], Optional[Decimal]]:
    """Return ``(ADX, +DI, -DI)`` for the last bar using Wilder smoothing.

    Needs ``2n`` bars for an ADX value; with ``n+1 .. 2n-1`` bars only the DIs are
    returned (ADX ``None``); with fewer, all three are ``None``. Float arithmetic inside,
    Decimal out (as in V1).
    """
    from .float_series import adx_series  # local import keeps one Wilder implementation

    _check_length(n)
    h, lo, c = _hlc(highs, lows, closes)
    if len(c) < n + 1:
        return None, None, None
    adx_s, pdi_s, mdi_s = adx_series([float(x) for x in h], [float(x) for x in lo],
                                     [float(x) for x in c], n, require_adx=False)
    if not pdi_s:
        return None, None, None
    pdi = Decimal(str(pdi_s[-1]))
    mdi = Decimal(str(mdi_s[-1]))
    adx = Decimal(str(adx_s[-1])) if adx_s else None
    return adx, pdi, mdi
