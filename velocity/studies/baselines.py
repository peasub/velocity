"""Controls every rule must beat (S08-P01; AGENTS.md "Evidence before trust").

**The control:** "buy at the next open, hold to the horizon". A signal at session t's close buys at the open of
t+1 and sells at the open H sessions later. It has no stop and no target. Everything is net of IBKR Fixed costs
and a flat slippage (costs.py, ``REGISTERED``: no half-tick floor), on a fixed notional.

**The benchmark:** SPY (or a sector ETF) bought and sold at the same opens, before costs: the passive
alternative.

Rows carry their entry day and week, so statistics can be clustered (V1 lesson: 485 rows were really
20 days). Statistics use floats, as ADR-007 allows; prices and costs stay Decimal until the return is formed.
"""

from __future__ import annotations

import datetime as dt
import statistics
from dataclasses import dataclass
from decimal import ROUND_FLOOR, Decimal
from typing import Iterable, Sequence

from velocity.data.bars import Bar
from velocity.engine.costs import Schedule, cost
from velocity.engine.fills import Side

NOTIONAL = Decimal("10000")
# The studies' pre-registered cost: IBKR Fixed and a flat 10 bps a side (VH_COMMON, PROTOCOL). The engine's half-tick
# floor (S12-P03) is off here, so a re-run of a registered study prices as registered; adopting the floor is a dated
# change to the pre-registration (docs/PARITY.md).
REGISTERED = Schedule(min_slippage_ticks=Decimal("0"))

# Stated next to every backtest result (ADR-001 "Known limitation"; Juno's S05-P09 review, N2). There is no raw-price
# source or split history yet, so the price floor and per-share costs cannot be put back on traded prices; until
# then the bias is disclosed, not corrected.
SPLIT_BASIS_CAVEAT = (
    "split-adjusted prices: IBKR restates the whole bar history after every split, so earlier days are seen on "
    "the scale of the latest split (a look-ahead in price scale). The $5 price floor (where a study uses one) and the per-share commission "
    "(USD 0.005 a share, min USD 1, max 1%) are applied to these adjusted prices, not to the prices traded that day: "
    "before a later reverse split a stock can pass the floor while it traded below $5, and its commission is "
    "understated; before a later forward split the commission is overstated. Not corrected until a raw-price "
    "source with split history exists (ADR-001)."
)


@dataclass(frozen=True)
class Outcome:
    security_id: str
    signal_day: dt.date
    entry_day: dt.date
    exit_day: dt.date
    horizon: int
    gross: float  # open-to-open return, before costs
    net: float  # after commission, regulatory fees and slippage on both sides
    benchmark: float | None  # the benchmark's open-to-open return over the same sessions
    excess: float | None  # net minus benchmark

    @property
    def week(self) -> str:
        iso = self.entry_day.isocalendar()
        return f"{iso.year}-W{iso.week:02d}"


def round_trip(entry: Bar, exit_: Bar, schedule: Schedule, notional: Decimal = NOTIONAL) -> tuple[float, float] | None:
    """Gross and net return of buying at ``entry``'s open and selling at ``exit_``'s open."""
    qty = int((notional / entry.open).to_integral_value(rounding=ROUND_FLOOR)) if entry.open > 0 else 0
    if qty <= 0:
        return None
    buy = cost(Side.BUY, qty, entry.open, entry.session, schedule)
    sell = cost(Side.SELL, qty, exit_.open, exit_.session, schedule)
    paid = buy.price * qty + buy.fees
    got = sell.price * qty - sell.fees
    return float(exit_.open / entry.open - 1), float(got / paid - 1)


def control(bars: Sequence[Bar], signal_days: Iterable[dt.date], horizon: int, schedule: Schedule = REGISTERED,
            benchmark: Sequence[Bar] = ()) -> list[Outcome]:
    """The control for each signal day: buy at the next open, sell at the open ``horizon`` sessions later.
    Signals too close to the end of the data to finish are left out (never filled in)."""
    index = {b.session: i for i, b in enumerate(bars)}
    bench = {b.session: b for b in benchmark}
    out: list[Outcome] = []
    for day in signal_days:
        i = index.get(day)
        if i is None or i + 1 + horizon >= len(bars):
            continue
        entry, exit_ = bars[i + 1], bars[i + 1 + horizon]
        result = round_trip(entry, exit_, schedule)
        if result is None:
            continue
        gross, net = result
        b_in, b_out = bench.get(entry.session), bench.get(exit_.session)
        b_ret = float(b_out.open / b_in.open - 1) if b_in and b_out else None
        out.append(Outcome(bars[0].security_id, day, entry.session, exit_.session, horizon, gross, net, b_ret,
                           net - b_ret if b_ret is not None else None))
    return out


def every_day(bars: Sequence[Bar]) -> list[dt.date]:
    """The unconditional control: a signal on every session (what any rule's entries are compared against)."""
    return [b.session for b in bars]


@dataclass(frozen=True)
class Summary:
    n: int
    clusters: int
    mean_net: float
    median_net: float
    hit_rate: float
    mean_excess: float | None
    ci_excess: tuple[float | None, float | None]  # 95%, entry weeks resampled


def summarise(outcomes: Sequence[Outcome], *, n_boot: int = 1000, seed: int = 0) -> Summary:
    from velocity_resources.stats.study_stats import cluster_bootstrap_ci

    if not outcomes:
        return Summary(0, 0, float("nan"), float("nan"), float("nan"), None, (None, None))
    nets = [o.net for o in outcomes]
    excess = [o.excess for o in outcomes if o.excess is not None]
    rows = [{"week": o.week, "excess": o.excess} for o in outcomes if o.excess is not None]

    def mean_excess(sample: list) -> float | None:
        return statistics.fmean(r["excess"] for r in sample) if sample else None

    lo, hi, k = cluster_bootstrap_ci(rows, mean_excess, cluster_key="week", n_boot=n_boot, seed=seed) if rows \
        else (None, None, 0)
    return Summary(len(outcomes), k, statistics.fmean(nets), statistics.median(nets),
                   sum(1 for x in nets if x > 0) / len(nets), statistics.fmean(excess) if excess else None, (lo, hi))
