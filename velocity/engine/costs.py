"""Trading costs for US stocks at IBKR Pro Fixed (S07-P03; SC-4, D8, research 10).

Source: IBKR's stock commissions page, read 2026-10-12 (PROVEN there):
- **commission:** USD 0.005 a share, at least USD 1.00 and at most 1% of the trade value, per order. Which wins when
  1% of the value is under $1 is UNVERIFIED (Juno's S11-P08 review, should-fix 2). ``commission`` lets the 1% maximum
  win, the cheaper reading, and the simulator books it; risk plans with the costlier one, the $1 minimum always
  charged (``minimum_always``; Juno's S12-P03 review, P1-1), so a planned loss is never priced cheaper than either
  reading, for an order of any value, one worth under $1 included (round 2, R2-1). When the rule is settled, the
  stricter pricing is kept or dropped as a dated change;
- **regulatory fees passed through on Fixed:**
  - SEC transaction fee: USD 0.0000206 × the value of sales;
  - FINRA trading activity fee (TAF): USD 0.00 a share sold during the fee holiday, 2026-10-01 to 2026-12-31.
    Outside the holiday, FINRA's usual USD 0.000166 a share sold, at most USD 8.30, is used (UNVERIFIED:
    not on the IBKR page during the holiday);
  - FINRA CAT fee: USD 0.000003 a share.
- **not charged:** currency conversion, because the bot never converts (D7: one manual conversion).
- **slippage:** against the trader on each side, three PROPOSED knobs (ADR-002, ``config/knobs.toml``):
  - ``slippage_bps``, in basis points of the price, for every fill but a stop's. The edge test (S08) reports results
    across a range of it;
  - ``stop_slippage_bps``, the same for a stop's fill, never below ``slippage_bps`` (``cost(..., stop=True)`` pays
    the larger, and the loader refuses a lower one: Juno's S12-P03 review, P3-5): a triggered stop is a market
    order and pays the spread, and after a trading halt it can fill far from the stop (Remy's S11-P08 finding 3,
    INFERRED). It equals ``slippage_bps`` until paper (S17) measures trigger against fill; Quinn's sensitivity runs
    vary it;
  - a floor of ``min_slippage_ticks`` ticks a side, half a tick (S12-P03; S11-P08 finding 3, Juno's review must-fix
    2): a flat 10 bps is under half a one-cent spread for any price under $5.00 (PROVEN arithmetic), and no fill pays
    less than half the narrowest spread a stock can quote. The tick is $0.01 from $1.00 up and $0.0001 below (SEC Reg
    NMS Rule 612; ``tick``). At 10 bps the floor binds only under $5.00 a share, where Velocity never buys
    (``universe.MIN_PRICE``), so it reaches stop-outs below $5 and sensitivity runs at low bps. UNVERIFIED: whether
    the 2024 amendment's $0.005 tick for the tightest-quoted stocks is in force; for such a stock the floor errs
    against the trader. The study panel (``velocity.studies.panel.costs_round_trip``) keeps its pre-registered flat
    bps with no floor (docs/PARITY.md).
All amounts are Decimal and rounded to cents per order.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, fields, replace
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from velocity.engine.fills import Side

CENT = Decimal("0.01")
SUB_DOLLAR_TICK = Decimal("0.0001")  # Rule 612: quotes under $1.00 may step by $0.0001
ZERO = Decimal("0")
TAF_HOLIDAY = (dt.date(2026, 10, 1), dt.date(2026, 12, 31))


def cents(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def tick(price: Decimal) -> Decimal:
    """The narrowest quoting step at ``price`` (SEC Reg NMS Rule 612): $0.01 from $1.00 up, $0.0001 below."""
    return CENT if price >= 1 else SUB_DOLLAR_TICK


@dataclass(frozen=True)
class Schedule:
    per_share: Decimal = Decimal("0.005")
    minimum: Decimal = Decimal("1.00")
    maximum_share_of_value: Decimal = Decimal("0.01")
    sec_rate: Decimal = Decimal("0.0000206")
    taf_per_share: Decimal = Decimal("0.000166")
    taf_cap: Decimal = Decimal("8.30")
    cat_per_share: Decimal = Decimal("0.000003")
    slippage_bps: Decimal = Decimal("10")  # PROPOSED knob: 0.10% against the trader on each side
    stop_slippage_bps: Decimal = Decimal("10")  # PROPOSED knob: the same for a stop's fill (S11-P08 finding 3)
    min_slippage_ticks: Decimal = Decimal("0.5")  # PROPOSED knob: at least half a tick a side (S11-P08 finding 3)
    minimum_floor: bool = False  # code only, no setting: True under ``minimum_always``, risk's pricing (R2-1)

    @classmethod
    def from_settings(cls, settings: Any) -> "Schedule":
        """The schedule for the loaded settings (``velocity.config``): ``execution.slippage_bps`` and
        ``execution.stop_slippage_bps``. The risk engine, the entry rules and the executor must build theirs here, so
        the planned loss, a BUY's bound and the booked fills use one schedule (no wiring builds a ``SimExecutor`` from
        settings yet: S13 and S17's must). The engine loop (``run``) checks that the rules' schedule is the executor's,
        and that risk's is never cheaper than it, field by field (``cheaper_fields``)."""
        return cls(slippage_bps=settings.get("execution", "slippage_bps"),
                   stop_slippage_bps=settings.get("execution", "stop_slippage_bps"))


MINIMUM_ALWAYS = Decimal("1")  # maximum_share_of_value under minimum_always: 100% of the value, never the 1%


def minimum_always(schedule: Schedule) -> Schedule:
    """``schedule`` under the costlier reading of IBKR's minimum: USD 1.00 or USD 0.005 a share, whichever is more,
    not capped at 1% of the value (Juno's S12-P03 review, P1-1). The cap becomes 100% of the value, and the minimum
    floors the commission after it (``minimum_floor``), so every order pays at least USD 1.00: one worth under $1
    too, and a sale at $0, such as a trailing stop started at zero (Juno's round-2 review, R2-1). The result is
    exactly USD 1.00 or USD 0.005 a share, the more, at any price from $0.005 a share up; below that the 100% cap
    may bind above the minimum, never under either reading. A schedule with a higher maximum keeps it."""
    return replace(schedule, maximum_share_of_value=max(schedule.maximum_share_of_value, MINIMUM_ALWAYS),
                   minimum_floor=True)


def cheaper_fields(schedule: Schedule, than: Schedule) -> list[str]:
    """The fields in which ``schedule`` is lower than ``than``. Every cost here rises with each field (a commission,
    a fee, a cap, the minimum's floor, the slippage or its floor), so with none lower, ``schedule`` never prices a
    fill cheaper than ``than`` books it, to within a cent's rounding (Juno's S12-P03 review, P2-1)."""
    return [f.name for f in fields(Schedule) if getattr(schedule, f.name) < getattr(than, f.name)]


@dataclass(frozen=True)
class Cost:
    commission: Decimal
    regulatory: Decimal
    slippage: Decimal  # the cash cost of the worse price
    price: Decimal  # the price after slippage

    @property
    def fees(self) -> Decimal:
        """What the broker charges: commission plus regulatory fees."""
        return self.commission + self.regulatory

    @property
    def total(self) -> Decimal:
        return self.commission + self.regulatory + self.slippage


def outlay(quantity: int, c: Cost) -> Decimal:
    """What a buy of ``quantity`` shares at the costs ``c`` takes from cash: the shares at the price after slippage,
    plus the commission and fees. One formula for the portfolio's booking (``Portfolio.apply``), the simulator's
    unpaid-entry check, risk's settled-cash check and the entry rules' cash bound (S12-P04)."""
    return Decimal(quantity) * c.price + c.fees


def commission(quantity: int, price: Decimal, schedule: Schedule = Schedule()) -> Decimal:
    """The per-share fee, at least the minimum, capped at ``maximum_share_of_value`` of the value; with
    ``minimum_floor`` never under the minimum, even where the cap is lower (``minimum_always``)."""
    value = Decimal(quantity) * price
    fee = min(max(schedule.minimum, schedule.per_share * quantity), schedule.maximum_share_of_value * value)
    return cents(max(fee, schedule.minimum) if schedule.minimum_floor else fee)


def regulatory(side: Side, quantity: int, price: Decimal, day: dt.date, schedule: Schedule = Schedule()) -> Decimal:
    fee = schedule.cat_per_share * quantity
    if side is Side.SELL:
        fee += schedule.sec_rate * Decimal(quantity) * price
        if not TAF_HOLIDAY[0] <= day <= TAF_HOLIDAY[1]:
            fee += min(schedule.taf_per_share * quantity, schedule.taf_cap)
    return cents(fee)


def with_slippage(side: Side, price: Decimal, schedule: Schedule = Schedule(), *, stop: bool = False) -> Decimal:
    """``price`` moved against the trader: the larger of the bps and ``min_slippage_ticks`` ticks. A stop's fill
    pays the larger of ``stop_slippage_bps`` and ``slippage_bps``, never less than an ordinary fill (a 2x slippage
    run raises both). A sale never prices below zero."""
    bps = max(schedule.stop_slippage_bps, schedule.slippage_bps) if stop else schedule.slippage_bps
    shift = max(price * bps / Decimal(10_000), schedule.min_slippage_ticks * tick(price))
    return price + shift if side is Side.BUY else max(price - shift, ZERO)


def cost(side: Side, quantity: int, price: Decimal, day: dt.date, schedule: Schedule = Schedule(), *,
         stop: bool = False) -> Cost:
    """Every cost of one fill at ``price`` (the simulated fill price, before slippage); ``stop`` when the fill is a
    stop order's (a triggered stop trades as a market order)."""
    worse = with_slippage(side, price, schedule, stop=stop)
    return Cost(commission(quantity, worse, schedule), regulatory(side, quantity, worse, day, schedule),
                cents(abs(worse - price) * quantity), worse)
