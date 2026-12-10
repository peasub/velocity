"""The spread rule SPR for new entries, estimated from closed daily bars (S13-P07 F2; ADR-020; master prompt §25
"maximum spread", §47 "spread too wide", §53 "extreme spread"; design
``docs/designs/S13-P07_F2_F3_DESIGN_2026-12-09.md`` §2.2). Pure rules: no I/O and no clock. Risk reads the bars and the exchange calendar's answers through its own
``MarketView`` (``bars_between``, ``is_trading_day``) and hands them in; nothing here reads a store, a file or a clock.

- **SPR-0, the measure** (``measure``): the ``SPREAD_SESSIONS`` exchange sessions ending at the decision session T
  (``window``), which give 20 consecutive pairs. Each session needs exactly one bar of quality ``OK`` with
  ``0 < low ≤ close ≤ high``; anything else is a window that is not whole (SPR-3). The estimator is Abdi and Ranaldo's
  close-high-low ("CHL"; 2017, *Review of Financial Studies* 30(12); formula PROVEN by citation, accuracy on SI2601
  names UNVERIFIED): ``η_t = (ln high_t + ln low_t) / 2``, ``c_t = ln close_t``, and
  ``s_raw = sqrt(max(0, 4 × mean_t[(c_t − η_t)(c_t − η_{t+1})]))`` over the pairs. In Decimal, in a local context of
  precision 28 (each mean's sum is taken exactly, then divided once: ``_mean``):
  - the point estimate ``estimate = max(s_raw rounded up to 0.0001, tick(close_T) / close_T)``: no quote is narrower
    than one tick (Rule 612, ``costs.tick``); the floor is not rounded;
  - ``mean_product``, the signed mean of the products before the ``max(0, ·)``, and ``se``, its standard error (the
    sample standard deviation of the products, n − 1 denominator, over ``sqrt(n)``), unrounded;
  - the one-sided lower bound (O-1, Remy's choice (b)): ``lower_raw = sqrt(max(0, 4 × (mean_product −
    SPREAD_LOWER_BOUND_SE × se)))``, rounded up to 0.0001 and floored at the same tick, so ``lower ≤ estimate``.
    One wide outlier session raises ``se`` faster than the mean, so it can lower SPR-1's bound while SPR-2's point
    estimate rises (Juno's F2 diff check, D-2); a lower bound at a CONFIRM can only cost less, and ``confirm`` never
    enlarges past the approval.
- **SPR-1** (``stop_slippage``): the protective stop's sale is priced at the larger of ``stop_slippage_bps`` and half
  the lower bound in basis points (``half_spread_bps``). Risk applies it to the stop's sale only (``engine._size``).
- **SPR-2** (``as_check``, ``WIDE``): the entry is vetoed ``SPREAD_WIDE`` when the point estimate is larger than the
  entry's own stop distance ``(price − stop) / price``: the round trip through the spread alone would cost more than a
  stop-out (1R; INFERRED). Strict ``>``: a spread equal to the distance passes.
- **SPR-3** (``UNKNOWN``): the entry is vetoed ``SPREAD_UNKNOWN`` when the window is not whole: a missing session, a
  duplicate bar or one on a day that is not a session of the window, a bar that is not ``OK`` or has ``close`` outside
  ``[low, high]`` or ``low ≤ 0``, fewer than 21 sessions, or a market read that fails (risk's ``_spread``).

**Method, not knobs** (Juno's round 1 ruling on A4; her F2 diff check, O-6): ``SPREAD_SESSIONS`` (Abdi and Ranaldo's
monthly estimate, one month of daily data), the estimator and its rounding, the tick floor (a fact of Rule 612) and
``SPREAD_LOWER_BOUND_SE`` (a fixed one-sided convention, about 97.7% nominal, not tuned). Juno's three conditions on the
2: it is a code constant here only, never in ``config/knobs.toml``, a mode file or the settings; it is never chosen or
changed from outcomes (P&L, fills, SPR's shrink or veto counts), only by a dated ADR-020 change with its evidence and
her review; and every ``spread`` check records it (``lower_bound_se``). ``tests/velocity/test_s13_p07_spread.py`` pins
both constants.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from decimal import ROUND_CEILING, ROUND_HALF_EVEN, Decimal, localcontext
from typing import Callable, Sequence

from velocity.data.bars import Bar
from velocity.engine.costs import tick

ESTIMATOR = "CHL"  # Abdi and Ranaldo (2017), close-high-low
SPREAD_SESSIONS = 21  # the window: 21 whole XNYS sessions ending at T, 20 pairs (method, by citation; P3-1, A4)
SPREAD_LOWER_BOUND_SE = 2  # standard errors below the mean for SPR-1's one-sided bound (method; O-1, O-6)
PRECISION = 28  # the Decimal context every value is computed in
STEP = Decimal("0.0001")  # s_raw and lower_raw are rounded up (ROUND_CEILING) to this, the conservative side
BPS = Decimal(10_000)
CALENDAR_DAYS = 60  # calendar days searched for the window's sessions: 21 sessions span about 30
ZERO = Decimal(0)
# a spread check's results
PASS = "PASS"
WIDE = "WIDE"
UNKNOWN = "UNKNOWN"
USED = {"SPR-1": "lower", "SPR-2": "estimate"}  # which form each rule reads (O-1: the record says so)


@dataclass(frozen=True)
class Estimate:
    """SPR-0 over one whole window: the values every ``spread`` check records. ``raw`` and ``lower_raw`` are before
    their rounding; ``estimate`` (SPR-2's) and ``lower`` (SPR-1's) are rounded up to ``STEP`` and floored at
    ``floor``, one tick over the last close, unrounded."""

    first_session: dt.date
    last_session: dt.date
    pairs: int
    raw: Decimal
    mean_product: Decimal
    se: Decimal
    floor: Decimal
    estimate: Decimal
    lower_raw: Decimal
    lower: Decimal
    known_at: dt.datetime

    @property
    def half_spread_bps(self) -> Decimal:
        """Half the lower bound in basis points: what SPR-1 compares with ``stop_slippage_bps``."""
        with localcontext() as ctx:
            ctx.prec, ctx.rounding = PRECISION, ROUND_HALF_EVEN
            return self.lower / 2 * BPS


def window(last: dt.date, is_session: Callable[[dt.date], bool]) -> tuple[dt.date, ...]:
    """The ``SPREAD_SESSIONS`` exchange sessions ending at ``last`` (the decision session T), oldest first, by the
    calendar's ``is_session`` (risk passes ``MarketView.is_trading_day``). ValueError when ``last`` is no session, or
    the calendar gives fewer within ``CALENDAR_DAYS`` calendar days."""
    if not is_session(last):
        raise ValueError(f"{last.isoformat()} is not an exchange session")
    found: list[dt.date] = []
    day = last
    for _ in range(CALENDAR_DAYS):
        if is_session(day):
            found.append(day)
            if len(found) == SPREAD_SESSIONS:
                return tuple(reversed(found))
        day -= dt.timedelta(days=1)
    raise ValueError(f"the calendar gives {len(found)} sessions in the {CALENDAR_DAYS} days to {last.isoformat()}, "
                     f"fewer than {SPREAD_SESSIONS}")


def _root(value: Decimal) -> Decimal:
    """``sqrt(max(0, 4 × value))``, in the caller's context."""
    return (4 * max(value, ZERO)).sqrt()


def _mean(values: Sequence[Decimal], over: int) -> Decimal:
    """``sum(values) / over``: the sum taken in a context wide enough to be exact for values of precision 28, then
    divided once in the caller's context. So equal values have exactly their own mean, and ``se`` is exactly 0 on a
    constant range (design test 1), not a rounding residue."""
    with localcontext() as wide:
        wide.prec = 3 * PRECISION
        total = sum(values, ZERO)
    return total / over


def measure(bars: Sequence[Bar], sessions: Sequence[dt.date]) -> Estimate | str:
    """SPR-0 on ``bars``, the security's closed bars read for the window ``sessions`` (``window``), or why the window
    is not whole (SPR-3). The bars may come in any order; each session needs exactly one."""
    expected = tuple(sessions)
    if len(expected) != SPREAD_SESSIONS or len(set(expected)) != SPREAD_SESSIONS:
        return f"the window has {len(set(expected))} sessions, not {SPREAD_SESSIONS}"
    span = f"the {SPREAD_SESSIONS} sessions {expected[0].isoformat()} to {expected[-1].isoformat()}"
    by: dict[dt.date, Bar] = {}
    stray: list[str] = []
    for bar in bars:
        if bar.session not in expected:
            stray.append(f"a bar of {bar.session.isoformat()}, which is not one of them")
        elif bar.session in by:
            stray.append(f"two bars of {bar.session.isoformat()}")
        else:
            by[bar.session] = bar
    missing = [d.isoformat() for d in expected if d not in by]
    if missing:
        stray.insert(0, f"no bar of {', '.join(missing)}")
    for d in expected:
        bar = by.get(d)
        if bar is None:
            continue
        if bar.quality != "OK":
            stray.append(f"the bar of {d.isoformat()} is {bar.quality}")
        elif not ZERO < bar.low <= bar.close <= bar.high:
            stray.append(f"the bar of {d.isoformat()} has low {bar.low}, close {bar.close}, high {bar.high}, not "
                         "0 < low ≤ close ≤ high")
    if stray:
        return f"{span} are not whole: {'; '.join(stray)}"
    ordered = [by[d] for d in expected]
    with localcontext() as ctx:
        ctx.prec, ctx.rounding = PRECISION, ROUND_HALF_EVEN
        eta = [(b.high.ln() + b.low.ln()) / 2 for b in ordered]
        c = [b.close.ln() for b in ordered]
        products = [(c[t] - eta[t]) * (c[t] - eta[t + 1]) for t in range(len(ordered) - 1)]
        n = len(products)
        mean = _mean(products, n)
        se = _mean([(x - mean) ** 2 for x in products], n - 1).sqrt() / Decimal(n).sqrt()
        raw = _root(mean)
        lower_raw = _root(mean - SPREAD_LOWER_BOUND_SE * se)
        close = ordered[-1].close
        floor = tick(close) / close
        estimate = max(raw.quantize(STEP, ROUND_CEILING), floor)
        lower = max(lower_raw.quantize(STEP, ROUND_CEILING), floor)
    return Estimate(expected[0], expected[-1], n, raw, mean, se, floor, estimate, lower_raw, lower,
                    max(b.known_at for b in ordered))


def stop_slippage(found: Estimate, knob: Decimal) -> Decimal:
    """SPR-1: the stop's slippage in basis points, the larger of ``knob`` (``stop_slippage_bps``) and half the lower
    bound (``half_spread_bps``)."""
    return max(knob, found.half_spread_bps)


def stop_distance(price: Decimal, stop: Decimal) -> Decimal:
    """``(price − stop) / price`` at precision 28, unrounded: SPR-2's threshold, the entry's own stop distance."""
    with localcontext() as ctx:
        ctx.prec, ctx.rounding = PRECISION, ROUND_HALF_EVEN
        return (price - stop) / price


def as_check(found: Estimate | str, *, first: dt.date | None, last: dt.date | None, known_at: dt.datetime | None,
             entry_price: Decimal, stop: Decimal, knob: Decimal) -> dict[str, object]:
    """The ``spread`` check of a review (DATA_CONTRACTS §3; design §2.2 "Record"): ``result`` ``PASS`` or ``WIDE``
    (SPR-2 on the point estimate against ``entry_price`` and ``stop``, ``_size``'s own; R2-4) for an ``Estimate``, or
    ``UNKNOWN`` with the reason the window is not whole (``found`` is then that text; ``first``, ``last`` and
    ``known_at`` are what risk could place and read of the window, each None when it could not)."""
    distance = stop_distance(entry_price, stop)
    out: dict[str, object] = {
        "check": "spread", "estimator": ESTIMATOR, "first_session": first, "last_session": last, "pairs": None,
        "raw": None, "mean_product": None, "se": None, "floor": None, "estimate": None,
        "lower_bound_se": SPREAD_LOWER_BOUND_SE, "lower_raw": None, "lower": None, "used": dict(USED),
        "half_spread_bps": None, "stop_slippage_bps_used": None, "entry_price": entry_price, "stop": stop,
        "stop_distance": distance, "known_at": known_at, "result": UNKNOWN, "why": found,
    }
    if isinstance(found, str):
        return out
    used = stop_slippage(found, knob)
    out.update(first_session=found.first_session, last_session=found.last_session, pairs=found.pairs, raw=found.raw,
               mean_product=found.mean_product, se=found.se, floor=found.floor, estimate=found.estimate,
               lower_raw=found.lower_raw, lower=found.lower, half_spread_bps=found.half_spread_bps,
               stop_slippage_bps_used=used, known_at=found.known_at)
    if found.estimate > distance:
        out.update(result=WIDE, why=f"the spread's point estimate {found.estimate} is above the entry's stop distance "
                                    f"{distance:.6f} ({entry_price} to {stop}): the round trip through the spread "
                                    "alone would cost more than a stop-out (SPR-2, ADR-020)")
    else:
        out.update(result=PASS, why=f"the spread's point estimate {found.estimate} is at or under the stop distance "
                                    f"{distance:.6f}; the stop's sale is priced at {used} bps, the larger of "
                                    f"stop_slippage_bps {knob} and half the lower bound {found.lower}, "
                                    f"{found.half_spread_bps} bps (SPR-1, ADR-020)")
    return out
