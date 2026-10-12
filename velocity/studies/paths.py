"""Day-by-day trade paths for VH-02 and VH-03, using the same rules as velocity/engine/fills.py.

Every function takes one stock's arrays (open, high, low, close, atr) and the index of the signal session i.
The entry is the open of i+1. Exit orders are placed at the entry close, so they work from session i+2 on.
- **Gap:** a stop gapped through fills at the open; a limit gapped through fills at the open.
- **Touch:** a limit only touched does not fill.
- **Both hit:** when one bar hits both stop and target, the stop fills first.
Each function returns (exit index, exit price), or None when the data ends before the trade can finish.
"""

from __future__ import annotations

import math

import numpy as np


def hold(o: np.ndarray, i: int, horizon: int) -> tuple[int, float] | None:
    j = i + 1 + horizon
    return (j, float(o[j])) if j < len(o) else None


def trailing(o: np.ndarray, h: np.ndarray, low: np.ndarray, c: np.ndarray, atr: np.ndarray, i: int,
             mult: float, limit: int) -> tuple[int, float] | None:
    """Sell stop at (highest close since entry − mult × ATR at the entry close); time limit ``limit`` sessions."""
    e = i + 1
    last = e + limit
    if last >= len(o) or not math.isfinite(atr[e]):
        return None
    trail = mult * float(atr[e])
    high_water = float(c[e])
    for j in range(e + 1, last):
        level = high_water - trail
        if o[j] <= level:
            return j, float(o[j])
        if low[j] <= level:
            return j, level
        high_water = max(high_water, float(c[j]))
    return last, float(o[last])


def bracket(o: np.ndarray, h: np.ndarray, low: np.ndarray, i: int, target_pct: float, stop_pct: float,
            limit: int) -> tuple[int, float] | None:
    """A sell limit at entry × (1 + target) and a sell stop at entry × (1 − stop); time limit ``limit``."""
    e = i + 1
    last = e + limit
    if last >= len(o):
        return None
    entry = float(o[e])
    target, stop = entry * (1 + target_pct), entry * (1 - stop_pct)
    for j in range(e + 1, last):
        if o[j] <= stop:
            return j, float(o[j])
        if o[j] >= target:
            return j, float(o[j])
        if low[j] <= stop:  # stop first when one bar reaches both
            return j, stop
        if h[j] > target:
            return j, target
    return last, float(o[last])


def limit_entry(o: np.ndarray, low: np.ndarray, i: int, level: float, days: int) -> tuple[int, float] | None:
    """A buy limit at ``level``, good for ``days`` sessions from i+1. Returns (fill index, price) or None if unfilled."""
    for j in range(i + 1, min(i + 1 + days, len(o))):
        if o[j] <= level:
            return j, float(o[j])
        if low[j] < level:
            return j, level
    return None
