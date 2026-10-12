"""Trading costs for US stocks at IBKR Pro Fixed (S07-P03; SC-4, D8, research 10).

Source: IBKR's stock commissions page, read 2026-10-12 (PROVEN there):
- **commission:** USD 0.005 a share, at least USD 1.00 and at most 1% of the trade value, per order;
- **regulatory fees passed through on Fixed:**
  - SEC transaction fee: USD 0.0000206 × the value of sales;
  - FINRA trading activity fee (TAF): USD 0.00 a share sold during the fee holiday, 2026-10-01 to 2026-12-31.
    Outside the holiday, FINRA's usual USD 0.000166 a share sold, at most USD 8.30, is used (UNVERIFIED:
    not on the IBKR page during the holiday);
  - FINRA CAT fee: USD 0.000003 a share.
- **not charged:** currency conversion, because the bot never converts (D7: one manual conversion).
- **slippage:** a PROPOSED knob (ADR-002), in basis points of the price, against the trader on each side. The
  edge test (S08) reports results across a range of it.
All amounts are Decimal and rounded to cents per order.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from velocity.engine.fills import Side

CENT = Decimal("0.01")
TAF_HOLIDAY = (dt.date(2026, 10, 1), dt.date(2026, 12, 31))


def cents(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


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


def commission(quantity: int, price: Decimal, schedule: Schedule = Schedule()) -> Decimal:
    value = Decimal(quantity) * price
    fee = max(schedule.minimum, schedule.per_share * quantity)
    return cents(min(fee, schedule.maximum_share_of_value * value))


def regulatory(side: Side, quantity: int, price: Decimal, day: dt.date, schedule: Schedule = Schedule()) -> Decimal:
    fee = schedule.cat_per_share * quantity
    if side is Side.SELL:
        fee += schedule.sec_rate * Decimal(quantity) * price
        if not TAF_HOLIDAY[0] <= day <= TAF_HOLIDAY[1]:
            fee += min(schedule.taf_per_share * quantity, schedule.taf_cap)
    return cents(fee)


def with_slippage(side: Side, price: Decimal, schedule: Schedule = Schedule()) -> Decimal:
    shift = price * schedule.slippage_bps / Decimal(10_000)
    return price + shift if side is Side.BUY else price - shift


def cost(side: Side, quantity: int, price: Decimal, day: dt.date, schedule: Schedule = Schedule()) -> Cost:
    """Every cost of one fill at ``price`` (the simulated fill price, before slippage)."""
    worse = with_slippage(side, price, schedule)
    return Cost(commission(quantity, worse, schedule), regulatory(side, quantity, worse, day, schedule),
                cents(abs(worse - price) * quantity), worse)
