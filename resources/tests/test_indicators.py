"""Known-answer, consistency and edge-case tests for velocity_resources.indicators.

V1 had no direct unit tests for indicators.py (only the math auditor's property checks),
so every test here is new. Published reference: the StockCharts ChartSchool RSI worked
example (Wilder RSI, 14 periods), reproduced to 2 decimals.
"""
from __future__ import annotations

import math
import random
from decimal import Decimal

import pytest

from velocity_resources.indicators import (
    adx_series,
    adx_wilder,
    atr_sma,
    atr_wilder,
    bollinger_bandwidth,
    bollinger_bandwidth_series,
    efficiency_ratio,
    efficiency_ratio_series,
    ema,
    rsi_cutler,
    rsi_wilder,
    sigmoid,
    to_decimals,
    true_ranges,
    zscore_last,
)

D = Decimal

# StockCharts "Relative Strength Index (RSI)" worked example (cs-rsi spreadsheet).
SC_CLOSES = [44.3389, 44.0902, 44.1497, 43.6124, 44.3278, 44.8264, 45.0955, 45.4245, 45.8433,
             46.0826, 45.8931, 46.0328, 45.6140, 46.2820, 46.2820, 46.0028, 46.0328, 46.4116,
             46.2222, 45.6439, 46.2122, 46.2521, 45.7137, 46.4515, 45.7835, 45.3548, 44.0288,
             44.1783, 44.2181, 44.5672, 43.4205, 42.6628, 43.1314]
SC_RSI14 = [70.53, 66.32, 66.55, 69.41, 66.36, 57.97, 62.93, 63.26, 56.06, 62.38, 54.71, 50.42,
            39.99, 41.46, 41.87, 45.46, 37.30, 33.08, 37.77]


def _random_walk_bars(n: int, seed: int = 1, start: float = 100.0):
    rng = random.Random(seed)
    highs, lows, closes = [], [], []
    px = start
    for _ in range(n):
        o = px
        c = max(1.0, o * (1 + rng.gauss(0, 0.015)))
        h = max(o, c) * (1 + abs(rng.gauss(0, 0.006)))
        lo = min(o, c) * (1 - abs(rng.gauss(0, 0.006)))
        highs.append(round(h, 4))
        lows.append(round(lo, 4))
        closes.append(round(c, 4))
        px = c
    return highs, lows, closes


# ---------------------------------------------------------------- coercion


def test_to_decimals_accepts_numbers_and_rejects_bad_values():
    assert to_decimals([1, "2.5", 0.1, D("3")]) == [D(1), D("2.5"), D("0.1"), D(3)]
    for bad in (float("nan"), float("inf"), "NaN", True, "abc", None):
        with pytest.raises(ValueError):
            to_decimals([1, bad])


# ---------------------------------------------------------------- EMA


def test_ema_known_answer_first_seed():
    # k = 2/3: 1 -> 2*(2/3) + 1*(1/3) = 5/3 -> 3*(2/3) + (5/3)*(1/3) = 23/9
    assert ema([1, 2, 3], 2) == pytest.approx(D(23) / D(9))


def test_ema_known_answer_sma_seed():
    # k = 1/2, seed = mean(1, 2, 3) = 2, then 4 -> 3
    assert ema([1, 2, 3, 4], 3, seed="sma") == D(3)


def test_ema_first_seed_matches_pandas_adjust_false():
    pd = pytest.importorskip("pandas")
    rng = random.Random(3)
    xs = [round(100 + rng.gauss(0, 2), 4) for _ in range(250)]
    expected = pd.Series(xs).ewm(span=20, adjust=False).mean().iloc[-1]
    assert float(ema(xs, 20)) == pytest.approx(expected, rel=1e-12)


def test_ema_insufficient_and_invalid():
    assert ema([1, 2], 3) is None
    with pytest.raises(ValueError):
        ema([1, 2, 3], 0)
    with pytest.raises(ValueError):
        ema([1, 2, 3], True)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        ema([1, 2, 3], 2, seed="median")
    with pytest.raises(ValueError):
        ema([1, float("nan"), 3], 2)


# ---------------------------------------------------------------- RSI


def test_rsi_wilder_matches_published_stockcharts_example():
    got = [float(rsi_wilder(SC_CLOSES[:k], 14)) for k in range(15, len(SC_CLOSES) + 1)]
    assert [round(g, 2) for g in got] == pytest.approx(SC_RSI14, abs=1e-9)


def test_rsi_cutler_equals_wilder_on_the_first_value_and_differs_after():
    # With exactly length+1 closes both use the same simple averages.
    assert rsi_cutler(SC_CLOSES[:15], 14) == rsi_wilder(SC_CLOSES[:15], 14)
    assert round(float(rsi_cutler(SC_CLOSES[:15], 14)), 2) == 70.53
    assert rsi_cutler(SC_CLOSES, 14) != rsi_wilder(SC_CLOSES, 14)


def test_rsi_cutler_known_answer():
    assert rsi_cutler([1, 2, 1, 2, 1], 4) == D(50)       # equal gains and losses
    assert rsi_cutler([1, 2, 3, 3, 2], 4) == D(100) - D(100) / (D(1) + D(2))  # RS = 2


@pytest.mark.parametrize("fn", [rsi_cutler, rsi_wilder])
def test_rsi_extremes_and_flat(fn):
    assert fn(list(range(1, 30)), 14) == D(100)
    assert fn(list(range(30, 1, -1)), 14) == D(0)
    # Regression (fixed in extraction): V1 returned 100 for a flat series (a halted stock
    # would read "maximally overbought"); flat is neutral.
    assert fn([50] * 20, 14) == D(50)
    assert fn([50] * 14, 14) is None


# ---------------------------------------------------------------- ATR


def _bars_with_true_ranges(trs):
    """Constant close 100, high/low symmetric: each bar's true range equals tr."""
    highs = [D(100)] + [D(100) + D(t) / 2 for t in trs]
    lows = [D(100)] + [D(100) - D(t) / 2 for t in trs]
    closes = [D(100)] * (len(trs) + 1)
    return highs, lows, closes


def test_true_range_uses_previous_close_for_gaps():
    assert true_ranges([100, 105], [99, 104], [100, 104.5]) == [D(5)]   # gap up: 105 - 100
    assert true_ranges([100, 96], [99, 95], [100, 95.5]) == [D(5)]      # gap down: 100 - 95


def test_atr_known_answers():
    h, lo, c = _bars_with_true_ranges([1, 2, 3, 4, 5])
    assert atr_sma(h, lo, c, 3) == D(4)                       # mean(3, 4, 5)
    # Wilder: seed mean(1,2,3) = 2 -> (2*2 + 4)/3 = 8/3 -> (8/3*2 + 5)/3 = 31/9
    assert atr_wilder(h, lo, c, 3) == pytest.approx(D(31) / D(9))
    assert atr_wilder(h[:4], lo[:4], c[:4], 3) == D(2)        # exactly n true ranges: the seed
    assert atr_wilder(h[:3], lo[:3], c[:3], 3) is None


def test_atr_flat_is_zero():
    assert atr_wilder([10] * 20, [10] * 20, [10] * 20, 14) == D(0)
    assert atr_sma([10] * 20, [10] * 20, [10] * 20, 14) == D(0)


def test_mismatched_hlc_lengths_raise():
    # Regression (fixed in extraction): V1 indexed from the end and silently paired the
    # wrong bars when the lists had different lengths.
    with pytest.raises(ValueError):
        atr_sma([1, 2, 3, 4], [1, 2, 3], [1, 2, 3, 4], 2)
    with pytest.raises(ValueError):
        adx_wilder([1, 2, 3, 4], [1, 2, 3, 4], [1, 2, 3], 2)


# ---------------------------------------------------------------- Bollinger / ER


def test_bollinger_bandwidth_known_answer():
    # mean 3, population variance 2 -> 4 * sqrt(2) / 3
    assert float(bollinger_bandwidth([1, 2, 3, 4, 5], 5)) == pytest.approx(4 * math.sqrt(2) / 3, rel=1e-15)
    assert float(bollinger_bandwidth([1, 2, 3, 4, 5], 5, k=1)) == pytest.approx(2 * math.sqrt(2) / 3, rel=1e-15)
    assert bollinger_bandwidth([7] * 10, 5) == D(0)
    assert bollinger_bandwidth([-1, 1], 2) is None            # zero mean
    assert bollinger_bandwidth([1, 2], 3) is None


def test_efficiency_ratio_known_answers():
    assert efficiency_ratio([10, 11, 10, 12], 3) == D("0.5")  # |12-10| / (1+1+2)
    assert efficiency_ratio(list(range(20)), 10) == D(1)
    assert efficiency_ratio([5] * 12, 10) == D(0)
    assert efficiency_ratio([1, 2], 2) is None


# ---------------------------------------------------------------- ADX


def _textbook_adx(highs, lows, closes, n):
    """Independent Wilder ADX written straight from the definitions (no shared code)."""
    trs, pdms, mdms = [], [], []
    for i in range(1, len(closes)):
        up, down = highs[i] - highs[i - 1], lows[i - 1] - lows[i]
        pdms.append(up if up > down and up > 0 else 0.0)
        mdms.append(down if down > up and down > 0 else 0.0)
        trs.append(max(highs[i] - lows[i], abs(highs[i] - closes[i - 1]), abs(lows[i] - closes[i - 1])))
    s_tr, s_p, s_m = sum(trs[:n]), sum(pdms[:n]), sum(mdms[:n])
    dis = []
    for j in range(n - 1, len(trs)):
        if j > n - 1:
            s_tr = s_tr - s_tr / n + trs[j]
            s_p = s_p - s_p / n + pdms[j]
            s_m = s_m - s_m / n + mdms[j]
        dis.append((100 * s_p / s_tr, 100 * s_m / s_tr))
    dxs = [100 * abs(p - m) / (p + m) if p + m else 0.0 for p, m in dis]
    adx = sum(dxs[:n]) / n
    for dx in dxs[n:]:
        adx = (adx * (n - 1) + dx) / n
    return adx, dis[-1][0], dis[-1][1]


def test_adx_matches_independent_textbook_implementation():
    for seed in range(5):
        h, lo, c = _random_walk_bars(120, seed=seed)
        adx, pdi, mdi = adx_wilder(h, lo, c, 14)
        e_adx, e_pdi, e_mdi = _textbook_adx(h, lo, c, 14)
        assert float(adx) == pytest.approx(e_adx, abs=1e-9)
        assert float(pdi) == pytest.approx(e_pdi, abs=1e-9)
        assert float(mdi) == pytest.approx(e_mdi, abs=1e-9)


def test_adx_wilder_agrees_with_adx_series():
    # Regression (fixed in extraction): V1's adx_wilder skipped the first DX value, so its
    # ADX disagreed with V1's own _adx_series_f on the same bars.
    h, lo, c = _random_walk_bars(80, seed=9)
    adx, pdi, mdi = adx_wilder(h, lo, c, 14)
    s_adx, s_pdi, s_mdi = adx_series(h, lo, c, 14)
    assert float(adx) == pytest.approx(s_adx[-1], abs=1e-12)
    assert float(pdi) == pytest.approx(s_pdi[-1], abs=1e-12)
    assert float(mdi) == pytest.approx(s_mdi[-1], abs=1e-12)


def test_adx_clean_trends():
    n = 14
    up_h = [i + 1.0 for i in range(40)]
    up_l = [float(i) for i in range(40)]
    up_c = [i + 1.0 for i in range(40)]
    adx, pdi, mdi = adx_wilder(up_h, up_l, up_c, n)
    assert (adx, pdi, mdi) == (D(100), D(100), D(0))
    adx, pdi, mdi = adx_wilder(up_h[::-1], up_l[::-1], [x - 1 for x in up_c[::-1]], n)
    assert pdi == D(0) and mdi == D(100) and adx == D(100)


def test_adx_bar_count_boundaries():
    h, lo, c = _random_walk_bars(40, seed=2)
    n = 14
    assert adx_wilder(h[:n], lo[:n], c[:n], n) == (None, None, None)
    adx, pdi, mdi = adx_wilder(h[:n + 1], lo[:n + 1], c[:n + 1], n)   # DIs exist, ADX not yet
    assert adx is None and pdi is not None and mdi is not None
    assert adx_wilder(h[:2 * n - 1], lo[:2 * n - 1], c[:2 * n - 1], n)[0] is None
    assert adx_wilder(h[:2 * n], lo[:2 * n], c[:2 * n], n)[0] is not None


def test_adx_flat_market_is_zero_not_error():
    adx, pdi, mdi = adx_wilder([10] * 40, [10] * 40, [10] * 40, 14)
    assert (adx, pdi, mdi) == (D(0), D(0), D(0))


# ---------------------------------------------------------------- float series


def test_adx_series_alignment_and_require_adx():
    h, lo, c = _random_walk_bars(60, seed=4)
    n = 14
    adx, pdi, mdi = adx_series(h, lo, c, n)
    assert len(pdi) == len(mdi) == 60 - n
    assert len(adx) == 60 - 2 * n + 1
    assert adx_series(h[:20], lo[:20], c[:20], n) == ([], [], [])
    a, p, m = adx_series(h[:20], lo[:20], c[:20], n, require_adx=False)
    assert a == [] and len(p) == len(m) == 20 - n


def test_efficiency_ratio_series_matches_decimal_and_starts_at_n_plus_one_bars():
    h, lo, c = _random_walk_bars(50, seed=6)
    series = efficiency_ratio_series(c, 10)
    assert len(series) == 50 - 10
    for k, value in enumerate(series):
        assert value == pytest.approx(float(efficiency_ratio(c[:10 + k + 1], 10)), abs=1e-12)
    # Regression (fixed in extraction): V1 returned [] for exactly n+1 closes.
    assert len(efficiency_ratio_series(c[:11], 10)) == 1


def test_bollinger_bandwidth_series_matches_decimal_function():
    h, lo, c = _random_walk_bars(60, seed=8)
    series = bollinger_bandwidth_series(c, 20)
    assert len(series) == 60 - 19
    for k, value in enumerate(series):
        assert value == pytest.approx(float(bollinger_bandwidth(c[:20 + k], 20)), rel=1e-12)


def test_bollinger_bandwidth_series_is_stable_at_large_price_levels():
    """V1 used a running sum of squares, which cancels catastrophically when the price
    level is huge relative to its spread; the two-pass window stays accurate."""
    rng = random.Random(1)
    closes = [1e8 + rng.gauss(0, 0.01) for _ in range(500)]
    series = bollinger_bandwidth_series(closes, 20)
    exact = float(bollinger_bandwidth(closes[-20:], 20))
    assert series[-1] == pytest.approx(exact, rel=1e-6)


def test_zscore_last_known_answer_and_guards():
    vals = [0.0] * 19 + [1.0]                       # mean 0.05, sample sd sqrt(0.05)
    z, indet = zscore_last(vals, 20)
    assert not indet and z == pytest.approx(0.95 / math.sqrt(0.05))
    assert zscore_last([1.0] * 30, 20) == (0.0, True)  # sigma ~ 0
    assert zscore_last([1.0, 2.0], 20) == (0.0, True)  # too short
    assert zscore_last([], 20) == (0.0, True)


def test_sigmoid_bounds_symmetry_and_no_overflow():
    assert sigmoid(3.0, 2.0, 3.0) == 0.5
    assert sigmoid(1e6, 1.0, 0.0) == 1.0
    assert sigmoid(-1e6, 1.0, 0.0) == 0.0
    xs = [-5 + 0.5 * i for i in range(21)]
    ys = [sigmoid(x, 1.3, 0.2) for x in xs]
    assert ys == sorted(ys)
    assert sigmoid(0.7, 2.0, 0.2) + sigmoid(-0.3, 2.0, 0.2) == pytest.approx(1.0)


def test_float_series_validate_inputs():
    with pytest.raises(ValueError):
        efficiency_ratio_series([1.0, float("nan"), 2.0], 1)
    with pytest.raises(ValueError):
        adx_series([1.0, 2.0], [1.0], [1.0, 2.0], 1)
    with pytest.raises(ValueError):
        bollinger_bandwidth_series([1.0, 2.0], 0)
