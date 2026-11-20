"""Simulated fills on daily bars (S07-P02; OR-1, OR-3, ARCHITECTURE §5 "the price gaps through the stop").

One rule set for every backtest, stated so a reviewer can check it line by line:
- **Market on open:** fills at the session's open.
- **Limit:** a buy fills at the open when the open is at or below the limit (a gap in our favour), otherwise at
  the limit when the low trades *through* it. A sell is the mirror image. A bar that only touches the limit
  does not fill unless ``fill_on_touch`` is on: being first in the queue is not assumed.
- **Stop:** a sell stop fills at the open when the open is at or below the stop. A stop cannot cap a gap: the
  fill is at the real open. Otherwise it fills at the stop when the low reaches it. A buy stop is the mirror image.
- **Trailing stop (sell):** its level is the highest close since entry minus the trail. It is updated at each
  close and applies from the next session, so a bar never moves its own stop.
- **Same bar, stop and target:** the opening print comes first. A stop the open gapped through fills there; else,
  when the bar opens at or above a sell limit (target), the target fills at the open, even if the low reaches the
  stop later in the bar (Juno's S11-P08 review, should-fix 4; as ``velocity/studies/paths.py``'s bracket). When the
  open is below the target and one bar reaches both inside the bar, the stop is assumed to fill first: intrabar
  order is unknown on daily bars, so the worse outcome is taken.
- **Partial fills:** at most ``participation`` of the bar's volume fills per order (not per position: an exit and
  the stop re-placed after it can each take one cap of the same bar). The rest of a GTC order stays working.
  The rest of a DAY order, and of a market-on-open order, expires.
Costs are applied separately (S07-P03).
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, replace
from decimal import ROUND_FLOOR, Decimal
from enum import Enum

from velocity.data.bars import Bar

PARTICIPATION = Decimal("0.10")  # PROPOSED knob (ADR-002): the share of a day's volume one order may take


class Side(str, Enum):
    BUY = "BUY"
    SELL = "SELL"


class Kind(str, Enum):
    MARKET_ON_OPEN = "MOO"
    LIMIT = "LMT"
    STOP = "STP"
    TRAILING_STOP = "TRAIL"


class TimeInForce(str, Enum):
    DAY = "DAY"
    GTC = "GTC"


@dataclass(frozen=True)
class SimOrder:
    order_id: str
    security_id: str
    side: Side
    kind: Kind
    quantity: int  # remaining shares
    limit: Decimal | None = None
    stop: Decimal | None = None
    trail: Decimal | None = None  # trailing amount in price units
    high_water: Decimal | None = None  # highest close since the trailing stop started
    tif: TimeInForce = TimeInForce.GTC

    def __post_init__(self) -> None:
        if self.quantity <= 0:
            raise ValueError("quantity must be positive")
        needs = {Kind.LIMIT: self.limit, Kind.STOP: self.stop, Kind.TRAILING_STOP: self.trail}
        if self.kind in needs and needs[self.kind] is None:
            raise ValueError(f"a {self.kind.value} order needs its price")
        if self.kind is Kind.TRAILING_STOP and (self.side is not Side.SELL or self.high_water is None):
            raise ValueError("a trailing stop is a sell with a starting high-water mark")

    @property
    def stop_level(self) -> Decimal | None:
        if self.kind is Kind.STOP:
            return self.stop
        if self.kind is Kind.TRAILING_STOP:
            assert self.high_water is not None and self.trail is not None
            return self.high_water - self.trail
        return None


@dataclass(frozen=True)
class Fill:
    order_id: str
    security_id: str
    session: dt.date
    side: Side
    quantity: int
    price: Decimal
    reason: str  # "open", "gap", "limit", "stop"


def capacity(bar: Bar, participation: Decimal = PARTICIPATION) -> int:
    return int((Decimal(bar.volume) * participation).to_integral_value(rounding=ROUND_FLOOR))


def fill_price(order: SimOrder, bar: Bar, fill_on_touch: bool = False) -> tuple[Decimal, str] | None:
    """Where ``order`` would fill on ``bar``, before any volume limit; None when it would not fill."""
    o, h, low = bar.open, bar.high, bar.low
    if order.kind is Kind.MARKET_ON_OPEN:
        return o, "open"
    if order.kind is Kind.LIMIT:
        assert order.limit is not None
        lim = order.limit
        if order.side is Side.BUY:
            if o <= lim:
                return o, "gap"
            return (lim, "limit") if low < lim or (fill_on_touch and low == lim) else None
        if o >= lim:
            return o, "gap"
        return (lim, "limit") if h > lim or (fill_on_touch and h == lim) else None
    level = order.stop_level
    assert level is not None
    if order.side is Side.SELL:
        if o <= level:
            return o, "gap"
        return (level, "stop") if low <= level else None
    if o >= level:
        return o, "gap"
    return (level, "stop") if h >= level else None


def at_open(order: SimOrder, bar: Bar) -> bool:
    """Whether ``order`` fills at ``bar``'s opening print: a market-on-open order, or a price the open reached or
    gapped through (``fill_price``'s "open" and "gap"; a touch rule never applies at the open)."""
    found = fill_price(order, bar)
    return found is not None and found[1] in ("open", "gap")


def match(order: SimOrder, bar: Bar, *, participation: Decimal = PARTICIPATION,
          fill_on_touch: bool = False) -> tuple[Fill | None, SimOrder | None]:
    """Try ``order`` on one bar. Returns the fill (if any) and the order still working after this session."""
    if bar.security_id != order.security_id:
        raise ValueError("bar and order are for different securities")
    found = fill_price(order, bar, fill_on_touch)
    if found is None:
        return None, (order if order.tif is TimeInForce.GTC and order.kind is not Kind.MARKET_ON_OPEN else None)
    price, reason = found
    qty = min(order.quantity, capacity(bar, participation))
    if qty <= 0:
        return None, (order if order.tif is TimeInForce.GTC and order.kind is not Kind.MARKET_ON_OPEN else None)
    fill = Fill(order.order_id, order.security_id, bar.session, order.side, qty, price, reason)
    left = order.quantity - qty
    keep = left > 0 and order.tif is TimeInForce.GTC and order.kind is not Kind.MARKET_ON_OPEN
    return fill, (replace(order, quantity=left) if keep else None)


def match_bracket(stop: SimOrder, target: SimOrder, bar: Bar, **kwargs: object) -> tuple[Fill | None, str]:
    """A protective stop and a sell-limit target on one position. The opening print comes first: a stop the open
    gapped through fills there; else a target the open reached fills there, even if the low reaches the stop later
    (Juno's S11-P08 review, should-fix 4). If both would fill inside the bar, the stop fills first."""
    if stop.side is not Side.SELL or target.side is not Side.SELL or target.kind is not Kind.LIMIT:
        raise ValueError("a bracket is a sell stop and a sell limit on the same position")
    legs = [(stop, "stop"), (target, "target")]
    if at_open(target, bar) and not at_open(stop, bar):
        legs.reverse()
    for order, which in legs:
        fill, _ = match(order, bar, **kwargs)  # type: ignore[arg-type]
        if fill is not None:
            return fill, which
    return None, "none"


def trail_after_close(order: SimOrder, bar: Bar) -> SimOrder:
    """Raise a trailing stop's high-water mark with this session's close; the new level applies from tomorrow."""
    if order.kind is not Kind.TRAILING_STOP or order.high_water is None:
        return order
    return replace(order, high_water=max(order.high_water, bar.close))
