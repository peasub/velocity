"""Decimal quantisation to an increment (price tick, share lot) and clean decimal strings.

STATUS: PROVEN in V1 -> PORTED+TESTED

PROVENANCE
    V1 path:   utils.py (q_down, q_up, to_str_q), commit a454538f. Used on every V1 order
               price and size for months.
    V1 tests:  none direct (exercised through V1's execution tests).

WHAT IT GIVES YOU
    * ``q_down(x, inc)`` - largest multiple of ``inc`` that is <= x (floor).
    * ``q_up(x, inc)``   - smallest multiple of ``inc`` that is >= x (ceiling).
    * ``to_str_q(x, inc)`` - ``q_down`` formatted without exponent or trailing zeros
      (what a broker API wants).
    Typical use: buy-limit price ``q_down(px, tick)`` never pays more than intended; sell-limit
    ``q_up(px, tick)``; order size ``q_down(qty, lot)`` never exceeds the risk budget.

CHANGES MADE IN EXTRACTION (see CHANGELOG)
    * Bug fix - negative inputs: V1 used ``ROUND_DOWN`` (toward zero), so ``q_down(-1.5, 1)``
      returned ``-1`` although documented as floor; now ``ROUND_FLOOR`` / ``ROUND_CEILING``.
      Identical to V1 for every non-negative input (V1 only passed positives).
    * Bug fix - silent bad increment: V1 returned ``x`` unchanged when ``inc <= 0``, so a
      missing tick size produced an unrounded order price. Now ``ValueError``.
    * Floats are refused (``TypeError``): money math stays Decimal end to end. ``int`` and
      numeric ``str`` are accepted; NaN/infinity raise ``ValueError``.
"""
from __future__ import annotations

from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal, InvalidOperation
from typing import Union

__all__ = ["q_down", "q_up", "to_str_q", "as_decimal"]

DecimalLike = Union[Decimal, int, str]


def as_decimal(value: DecimalLike, name: str = "value") -> Decimal:
    """Finite Decimal from Decimal/int/str; floats and bools are refused."""
    if isinstance(value, bool) or isinstance(value, float):
        raise TypeError(f"{name}: use Decimal, int or str for money, not {type(value).__name__}")
    try:
        d = value if isinstance(value, Decimal) else Decimal(value)
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError(f"{name}: not a number: {value!r}") from exc
    if not d.is_finite():
        raise ValueError(f"{name}: non-finite")
    return d


def _inc(inc: DecimalLike) -> Decimal:
    d = as_decimal(inc, "increment")
    if d <= 0:
        raise ValueError("increment must be > 0")
    return d


def q_down(x: DecimalLike, inc: DecimalLike) -> Decimal:
    """Floor ``x`` to a multiple of ``inc``."""
    xd, step = as_decimal(x, "x"), _inc(inc)
    return (xd / step).to_integral_value(rounding=ROUND_FLOOR) * step


def q_up(x: DecimalLike, inc: DecimalLike) -> Decimal:
    """Ceiling of ``x`` to a multiple of ``inc``."""
    xd, step = as_decimal(x, "x"), _inc(inc)
    return (xd / step).to_integral_value(rounding=ROUND_CEILING) * step


def to_str_q(x: DecimalLike, inc: DecimalLike) -> str:
    """``q_down(x, inc)`` as a plain decimal string with no exponent or trailing zeros."""
    q = q_down(x, inc)
    s = format(q, "f")
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    if s in ("", "-0"):
        return "0"
    return s
