"""Corporate actions and adjusted prices (S05-P04, `velocity.corpaction.v1`).

Adjusted prices are computed on read and use only the actions known at `as_of`, so a backtest never sees a
split or dividend before it was announced (no look-ahead).

**Price convention depends on the source** (Juno's S04-P02 review, finding 1): IBKR `TRADES` bars arrive already
split-adjusted, so for them only dividends are applied here. Applying a split again would halve every pre-split
price of a 2:1 split. Bars from different conventions are never mixed in one series.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from decimal import Decimal
from typing import Iterable

from velocity.data.bars import Bar, to_decimal

SPLIT_ADJUSTED_SOURCES = frozenset({"IBKR:TRADES"})  # these sources already divide pre-split prices


@dataclass(frozen=True)
class CorporateAction:
    security_id: str
    kind: str  # SPLIT (value = new shares per old share, e.g. 10) or DIVIDEND (value = cash per share)
    ex_date: dt.date
    value: Decimal
    known_at: dt.datetime

    def __post_init__(self) -> None:
        if self.kind not in ("SPLIT", "DIVIDEND"):
            raise ValueError("kind must be SPLIT or DIVIDEND")
        object.__setattr__(self, "value", to_decimal(self.value))
        if self.value <= 0:
            raise ValueError("value must be positive")


def adjustment_factors(bars: Iterable[Bar], actions: Iterable[CorporateAction], as_of: dt.datetime) -> dict[dt.date, Decimal]:
    """Backward adjustment factor per session: adjusted price = raw price × factor.
    Splits divide earlier prices by the ratio; dividends multiply earlier prices by (1 − D / previous close)."""
    bars = sorted(bars, key=lambda b: b.session)
    conventions = {b.source in SPLIT_ADJUSTED_SOURCES for b in bars}
    if len(conventions) > 1:
        raise ValueError("bars mix split-adjusted and raw sources; adjust each source on its own")
    splits_done = conventions == {True}
    closes = {b.session: b.close for b in bars}
    known = [a for a in actions if a.known_at <= as_of and not (splits_done and a.kind == "SPLIT")]
    factors = {b.session: Decimal(1) for b in bars}
    for action in known:
        if action.kind == "SPLIT":
            step = Decimal(1) / action.value
        else:
            before = [d for d in closes if d < action.ex_date]
            if not before:
                continue
            prev_close = closes[max(before)]
            step = Decimal(1) - action.value / prev_close
        for day in factors:
            if day < action.ex_date:
                factors[day] *= step
    return factors


def adjusted_closes(bars: Iterable[Bar], actions: Iterable[CorporateAction], as_of: dt.datetime) -> dict[dt.date, Decimal]:
    bars = list(bars)
    factors = adjustment_factors(bars, actions, as_of)
    return {b.session: b.close * factors[b.session] for b in bars}
