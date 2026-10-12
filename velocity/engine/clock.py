"""Event timeline and clocks (S07-P01; ADR-008, DE-1).

A trading day has two moments: the OPEN, when orders decided at the previous close are sent, and the CLOSE,
when the day's bar exists and tomorrow's decisions are made. The simulated clock only moves forward. The
real clock reads the wall time. Both answer the ARCHITECTURE §4 ``Clock`` interface.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from enum import Enum
from typing import Iterator, Protocol

from velocity.data.calendar import MarketCalendar


class Phase(str, Enum):
    OPEN = "OPEN"
    CLOSE = "CLOSE"


@dataclass(frozen=True, order=True)
class Event:
    at: dt.datetime  # UTC
    phase: Phase
    session: dt.date


class TimeTravelError(RuntimeError):
    """The simulated clock was asked to move backwards."""


class Clock(Protocol):
    def now(self) -> dt.datetime: ...

    def is_trading_day(self, day: dt.date) -> bool: ...

    def last_closed_session(self) -> dt.date | None: ...


def timeline(calendar: MarketCalendar, start: dt.date, end: dt.date) -> Iterator[Event]:
    """OPEN and CLOSE events for every session from start to end, in time order (early closes included)."""
    for session in calendar.sessions(start, end):
        yield Event(calendar.open_utc(session), Phase.OPEN, session)
        yield Event(calendar.close_utc(session), Phase.CLOSE, session)


class _SessionsMixin:
    calendar: MarketCalendar

    def now(self) -> dt.datetime:
        raise NotImplementedError

    def is_trading_day(self, day: dt.date) -> bool:
        return self.calendar.is_session(day)

    def last_closed_session(self) -> dt.date | None:
        """The latest session whose close is at or before now: the newest bar that may exist."""
        now = self.now()
        day = now.date()
        for _ in range(15):  # never more than a long holiday run apart
            if self.calendar.is_session(day) and self.calendar.close_utc(day) <= now:
                return day
            day -= dt.timedelta(days=1)
        return None


class SimClock(_SessionsMixin):
    """The backtest clock: set by the event loop, forward only."""

    def __init__(self, calendar: MarketCalendar) -> None:
        self.calendar = calendar
        self._event: Event | None = None

    def advance(self, event: Event) -> None:
        if self._event is not None and event.at < self._event.at:
            raise TimeTravelError(f"clock at {self._event.at.isoformat()} cannot move back to {event.at.isoformat()}")
        self._event = event

    @property
    def event(self) -> Event:
        if self._event is None:
            raise RuntimeError("the simulated clock has not started")
        return self._event

    def now(self) -> dt.datetime:
        return self.event.at


class RealClock(_SessionsMixin):
    """The paper and live clock: wall time in UTC."""

    def __init__(self, calendar: MarketCalendar) -> None:
        self.calendar = calendar

    def now(self) -> dt.datetime:
        return dt.datetime.now(dt.timezone.utc)
