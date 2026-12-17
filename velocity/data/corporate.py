"""Corporate actions and adjusted prices (S05-P04, `velocity.corpaction.v1`).

Adjusted prices are computed on read and use only the actions known at `as_of`, so a backtest never sees a
split or dividend before it was announced (no look-ahead).

**Price convention depends on the source** (Juno's S04-P02 review, finding 1): IBKR `TRADES` bars arrive already
split-adjusted, so for them only dividends are applied here. Applying a split again would halve every pre-split
price of a 2:1 split. Bars from different conventions are never mixed in one series, and a source in neither
list is refused (S05-P09 review, N4). Dividends are put on the bars' split scale first (N3).

**Shares through splits** (S14-P03 K1; EX-1, EX-3, SC-1; S14-P03 task 3; ARCHITECTURE §5.2, Remy's CHANGE B, Juno's
S13-P02 R4-5): what a position's booked fills come to through the splits whose ex-date session has opened, in exact
rationals, rounded down once per ex-date, never per fill; a ratio only as exact ``"p/q"`` terms (S14-P03 P3-1). Pure:
no clock, no I/O; for the reconciler and the executor's read builder (S13-P08).
"""

from __future__ import annotations

import datetime as dt
import math
import re
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction
from typing import Iterable
from zoneinfo import ZoneInfo

from velocity.data.bars import Bar, as_utc, to_decimal

NEW_YORK = ZoneInfo("America/New_York")  # a fill's session is its New York date (S14-P03 design §6.2)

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


# --- Shares through splits (S14-P03 K1; design §4, §6.2) ------------------------------------------------------------


class SharesUnreadable(ValueError):
    """No share count can be given, so the reconciler records ``EXPECTED_UNREADABLE`` (S14-P03 design §6.2): two
    splits with one ex-date, sells above buys (SC-1: long or flat), or an ex-date off the calendar. Never a guess."""


class SplitRatioRefused(SharesUnreadable):
    """A split ratio that is not exact ``"p/q"`` terms (S14-P03 design §6.2; Juno's round-1 P3-1, O-4)."""


_TERMS = re.compile(r"([1-9][0-9]*)/([1-9][0-9]*)")  # ASCII digits, no sign, no space, no zero term


def split_ratio(terms: str | None) -> Fraction:
    """New shares per old share, exactly, from the text ``"p/q"`` with ``p`` and ``q`` positive whole numbers
    (``"1/2"`` for 1:2; DATA_CONTRACTS §4 writes rule P's ``f`` so, R4-7). Anything else raises ``SplitRatioRefused``:
    None (a row with only a decimal value), a number of any type, a decimal text, a zero, a sign, a space, "". No
    decimal is ever taken: ``0.333`` carries 30 shares through 1:3 to 9, not 10 (Quinn's case)."""
    match = _TERMS.fullmatch(terms) if isinstance(terms, str) else None
    if match is None:
        shown = repr(terms[:40]) if isinstance(terms, str) else type(terms).__name__
        raise SplitRatioRefused(f'a split ratio must be exact "p/q" terms, p and q positive whole numbers, not {shown}')
    try:
        return Fraction(int(match[1]), int(match[2]))
    except ValueError as exc:  # more digits than int() will read
        raise SplitRatioRefused("a split ratio's terms are too long to read") from exc


def _check(ok: bool, message: str) -> None:
    if not ok:
        raise ValueError(message)


@dataclass(frozen=True)
class SplitRow:
    """A split as its source gives it (design §4): ``terms`` is ``"p/q"``, or None for a decimal-only row (refused)."""
    security_id: str
    ex_date: dt.date
    terms: str | None
    known_at: dt.datetime

    def __post_init__(self) -> None:
        object.__setattr__(self, "known_at", as_utc(self.known_at, "known_at"))


@dataclass(frozen=True)
class Split:
    """A split with its exact ratio (new shares per old share), as the reconciliation record lists it."""
    security_id: str
    ex_date: dt.date
    ratio: Fraction
    known_at: dt.datetime

    def __post_init__(self) -> None:
        _check(isinstance(self.security_id, str) and bool(self.security_id), "security_id must be a non-empty text")
        _check(type(self.ex_date) is dt.date, f"ex_date must be a date, not {self.ex_date!r}")
        if not isinstance(self.ratio, Fraction) or self.ratio <= 0:  # never a float or a Decimal (P3-1)
            raise SplitRatioRefused(f"a split ratio must be a positive Fraction, not {self.ratio!r}")
        object.__setattr__(self, "known_at", as_utc(self.known_at, "known_at"))

    @classmethod
    def from_row(cls, row: SplitRow) -> "Split":
        """A source row that cannot be read (no exact terms, or a bad field) is ``SharesUnreadable``, never a crash."""
        try:
            return cls(row.security_id, row.ex_date, split_ratio(row.terms), row.known_at)
        except SharesUnreadable:
            raise
        except (TypeError, ValueError) as exc:
            raise SharesUnreadable(f"a split row cannot be read: {exc}") from exc


@dataclass(frozen=True)
class Move:
    """One booked fill as shares (S14-P03 design §4): ``shares`` > 0 for a buy, < 0 for a sell. ``session`` must be
    the New York date of ``executed_at`` (§6.2)."""
    exec_id_base: str
    executed_at: dt.datetime
    session: dt.date
    shares: int

    def __post_init__(self) -> None:
        _check(isinstance(self.exec_id_base, str) and bool(self.exec_id_base), "exec_id_base must be a non-empty text")
        _check(type(self.shares) is int and self.shares != 0, f"shares must be a non-zero int, not {self.shares!r}")
        executed_at = as_utc(self.executed_at, "executed_at")
        object.__setattr__(self, "executed_at", executed_at)
        _check(type(self.session) is dt.date and self.session == executed_at.astimezone(NEW_YORK).date(),
               f"session {self.session!r} is not the New York date of executed_at {executed_at}")


@dataclass(frozen=True)
class ThroughSplits:
    """``shares_through_splits``'s answer: known splits in ex-date order, ``pending`` = ex-date session not open."""
    shares: int
    applied: tuple[Split, ...]
    pending: tuple[Split, ...]


def _typed(items: Iterable[object], kind: type) -> list:
    items = list(items)
    if not all(isinstance(item, kind) for item in items):
        raise TypeError(f"expected only {kind.__name__} records")
    return items


def _one_per_ex_date(splits: list[Split]) -> list[Split]:
    if len({s.ex_date for s in splits}) != len(splits):
        raise SharesUnreadable("two splits with one ex-date: the data is ambiguous (S14-P03 design §6.2)")
    return sorted(splits, key=lambda s: s.ex_date)


def carry_through(moves: Iterable[Move], splits: Iterable[Split]) -> int:
    """§6.2's arithmetic, every split given applied: in ex-date order, the fills of earlier sessions not yet counted
    are added, then the total is multiplied by the ratio as an exact ``Fraction`` and rounded down, once per ex-date,
    never per fill; later fills add unscaled. ``explained_since`` (design §6.7) picks its own splits and uses this.
    ``SharesUnreadable`` for two splits with one ex-date, or sells above buys before a split or at the end (SC-1)."""
    rest = _typed(moves, Move)
    running = 0
    for split in _one_per_ex_date(_typed(splits, Split)):
        running += sum(m.shares for m in rest if m.session < split.ex_date)
        rest = [m for m in rest if m.session >= split.ex_date]
        if running < 0:
            raise SharesUnreadable(f"sells exceed buys by {-running} before the {split.ex_date} split (SC-1)")
        running = math.floor(running * split.ratio)
    running += sum(m.shares for m in rest)
    if running < 0:
        raise SharesUnreadable(f"sells exceed buys by {-running} (SC-1)")
    return running


def shares_through_splits(moves: Iterable[Move], splits: Iterable[Split], as_of: dt.datetime) -> ThroughSplits:
    """What ``moves`` come to at ``as_of``: the reconciler's ``expected`` (§6.2). Which fills count is the caller's
    choice (L1's for a run, §6.7's for ``explained_since``). A split counts once known (``known_at`` ≤ ``as_of``);
    one not yet known is not listed. It applies once its ex-date session has opened (``pull_side(as_of, ex_date) ==
    "after"``), never by comparing dates; until then it is pending, so in the evening before and the pre-open, when
    IBKR may show either count (UNVERIFIED, S17), a difference is reported. ``SharesUnreadable`` as ``carry_through``
    gives it, also for two known splits with one ex-date (pending included), or an ex-date off the XNYS calendar."""
    as_of = as_utc(as_of, "as_of")
    known = _one_per_ex_date([s for s in _typed(splits, Split) if s.known_at <= as_of])
    applied: list[Split] = []
    pending: list[Split] = []
    for split in known:
        try:
            side = pull_side(as_of, split.ex_date)
        except ValueError as exc:  # an ex-date off the calendar: its pull side cannot be read
            raise SharesUnreadable(str(exc)) from exc
        (applied if side == "after" else pending).append(split)
    return ThroughSplits(carry_through(moves, applied), tuple(applied), tuple(pending))
