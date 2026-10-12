"""Corporate actions and adjusted prices (S05-P04, `velocity.corpaction.v1`).

Adjusted prices are computed on read and use only the actions known at `as_of`, so a backtest never sees a
split or dividend before it was announced (no look-ahead).

**Price convention depends on the source** (Juno's S04-P02 review, finding 1): IBKR `TRADES` bars arrive already
split-adjusted, so for them only dividends are applied here. Applying a split again would halve every pre-split
price of a 2:1 split. Bars from different conventions are never mixed in one series, and a source in neither
list is refused (S05-P09 review, N4). Dividends are put on the bars' split scale first (N3).
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from decimal import Decimal
from typing import Iterable

from velocity.data.bars import Bar, as_utc, to_decimal

# Every bar source must be named in exactly one set; an unknown label fails closed (Juno's S05-P09 review, N4), so a
# label such as "IBKR:TRADES:broad" can never be treated as raw and split-adjusted a second time.
SPLIT_ADJUSTED_SOURCES = frozenset({"IBKR:TRADES"})  # the source has already divided pre-split prices
RAW_SOURCES = frozenset({"RAW"})  # prices as traded that day (no source of this kind is wired in yet)


def _split_adjusted(source: str) -> bool:
    if source in SPLIT_ADJUSTED_SOURCES:
        return True
    if source in RAW_SOURCES:
        return False
    raise ValueError(f"unknown bar source {source!r}: add it to SPLIT_ADJUSTED_SOURCES or RAW_SOURCES "
                     "(velocity/data/corporate.py) before adjusting its prices")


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
        object.__setattr__(self, "known_at", as_utc(self.known_at, "known_at"))  # a naive time is refused (ADR-008)
        if self.value <= 0:
            raise ValueError("value must be positive")


def pull_side(known_at: dt.datetime, ex_date: dt.date) -> str:
    """Whether a pull at ``known_at`` saw the split with ``ex_date`` already applied, on the exchange clock (Juno's
    S05-P10 review, F2): "before" up to the close of the session before the ex-date, "after" from the ex-date's
    open, and "ambiguous" in between (the evening and night before), when a restatement may or may not be in."""
    from velocity.data.calendar import MarketCalendar  # exchange_calendars is pinned in requirements/data.txt
    cal = MarketCalendar("XNYS")
    when = as_utc(known_at, "known_at")
    first, last = cal.first_session, cal.last_session
    if not first < ex_date <= last:  # the session before the ex-date must be on the calendar too (S05-P12 review, F2)
        raise ValueError(f"split with ex-date {ex_date} is outside the XNYS calendar ({first} to {last}): its pull "
                         "side cannot be read, so the series is refused")
    ex_open = cal.open_utc(ex_date) if cal.is_session(ex_date) else cal.open_utc(cal.next_session(ex_date))
    prev_close = cal.close_utc(cal.previous_session(ex_date))
    if when >= ex_open:
        return "after"
    if when <= prev_close:
        return "before"
    return "ambiguous"


def _splits_in_bar(bar: Bar, splits: list[CorporateAction]) -> Decimal:
    """The split ratio a split-adjusted source has already divided ``bar`` by: every split after the bar's session
    whose ex-date had opened when the bar was pulled (the source restates its whole history after each split)."""
    ratio = Decimal(1)
    for split in splits:
        if bar.session < split.ex_date and pull_side(bar.known_at, split.ex_date) == "after":
            ratio *= split.value
    return ratio


def adjustment_factors(bars: Iterable[Bar], actions: Iterable[CorporateAction], as_of: dt.datetime) -> dict[dt.date, Decimal]:
    """Backward adjustment factor per session: adjusted price = bar price × factor.
    Splits divide earlier prices by the ratio; dividends multiply earlier prices by (1 − D / previous close).

    ``DIVIDEND.value`` is cash per share as paid on its ex-date (``velocity.corpaction.v1``). On a split-adjusted
    source the previous close is on a later split's scale, so the dividend is put on the same scale first:
    D / (splits already in that bar). Otherwise a $1 dividend before a 2:1 split would count twice (Juno's S05-P09
    review, N3). On a split-adjusted source a split is skipped only when every earlier bar was pulled on or after its
    ex-date (so the source has applied it); bars all pulled before it are adjusted like raw bars. Earlier bars pulled
    partly before and partly after a split mix two price scales and are refused."""
    as_of = as_utc(as_of, "as_of")
    bars = sorted(bars, key=lambda b: b.session)
    conventions = {_split_adjusted(b.source) for b in bars}
    if len(conventions) > 1:
        raise ValueError("bars mix split-adjusted and raw sources; adjust each source on its own")
    splits_done = conventions == {True}
    actions = list(actions)
    splits = [a for a in actions if a.kind == "SPLIT"]
    by_session = {b.session: b for b in bars}
    already_in_bars: list[CorporateAction] = []
    if splits_done:
        for split in splits:
            sides = {pull_side(b.known_at, split.ex_date) for b in bars if b.session < split.ex_date}
            if "ambiguous" in sides:
                raise ValueError(f"bars before the {split.ex_date} split were pulled between the close before it and "
                                 "its open, when the source may or may not have restated; re-pull the series")
            pulled_after = {side == "after" for side in sides}
            if len(pulled_after) > 1:
                raise ValueError(f"split-adjusted bars before the {split.ex_date} split were pulled both before and "
                                 "after it, so they mix price scales; re-pull the series")
            if pulled_after == {True}:
                already_in_bars.append(split)  # the source has divided these bars; a split pulled earlier is applied
    closes = {b.session: b.close for b in bars}
    known = [a for a in actions if a.known_at <= as_of and not any(a is s for s in already_in_bars)]
    factors = {b.session: Decimal(1) for b in bars}
    for action in known:
        if action.kind == "SPLIT":
            step = Decimal(1) / action.value
        else:
            before = [d for d in closes if d < action.ex_date]
            if not before:
                continue
            prev_day = max(before)
            dividend = action.value / _splits_in_bar(by_session[prev_day], already_in_bars)
            step = Decimal(1) - dividend / closes[prev_day]
        for day in factors:
            if day < action.ex_date:
                factors[day] *= step
    return factors


def adjusted_closes(bars: Iterable[Bar], actions: Iterable[CorporateAction], as_of: dt.datetime) -> dict[dt.date, Decimal]:
    bars = list(bars)
    factors = adjustment_factors(bars, actions, as_of)
    return {b.session: b.close * factors[b.session] for b in bars}
