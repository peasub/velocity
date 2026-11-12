"""Event timeline and clocks (S07-P01; ADR-008, DE-1; S11-P09).

A trading day has two moments: the OPEN, when orders decided at the previous close are sent, and the CLOSE,
when the day's bar exists and tomorrow's decisions are made. Both clocks answer the ARCHITECTURE §4 ``Clock``
interface, and the engine loop moves both from event to event (``advance``), forward only:
- **now is the current event's time, in every mode** (Juno's S11-P01 review, F11). The views read the clock's now, so
  a decision sees what was known at its event, never what arrived while ``decide()`` ran: a replay of the day,
  driven through the same events, sees the same bars, research and earnings dates (docs/PARITY.md). It is also one
  time for the whole close, so a close's reads give one snapshot on either clock;
- the real clock (paper and live) also checks, at each ``advance``, that the wall time has reached the event: live
  never decides ahead of time. ``RealClock.wall()`` is the wall time, for what is stamped as it happens (S13).
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from enum import Enum
from typing import Iterator, Protocol

from velocity.data.bars import as_utc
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
    """The clock was asked to move backwards."""


class EventNotYet(RuntimeError):
    """The real clock was asked to move to an event the wall time has not reached: live never decides ahead of time."""


class Clock(Protocol):
    def now(self) -> dt.datetime: ...

    def is_trading_day(self, day: dt.date) -> bool: ...

    def last_closed_session(self) -> dt.date | None: ...


class EventClock(Clock, Protocol):
    """The clock ``run()`` drives: ``SimClock`` or ``RealClock``."""

    calendar: MarketCalendar

    def advance(self, event: Event) -> None: ...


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


class _EventClockBase(_SessionsMixin):
    """Moved by the engine loop from event to event, forward only; its now is the current event's time."""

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
            raise RuntimeError(f"the {type(self).__name__} has not started: run() advances it to the first event")
        return self._event

    def now(self) -> dt.datetime:
        return self.event.at


class SimClock(_EventClockBase):
    """The backtest clock: set by the event loop, forward only."""


def utc_now() -> dt.datetime:
    """The wall time in UTC: ``RealClock``'s only source of it. ``RealClock`` takes no clock, so no caller can hand a
    PAPER or LIVE run another time to check its events against (as ``research.archive.mirror``; Juno's S06-P02 review,
    must-fix 1); tests stand one in by patching this function."""
    return dt.datetime.now(dt.timezone.utc)


class RealClock(_EventClockBase):
    """The paper and live clock (S11-P09; Juno's S11-P01 review, F11). Its now is the decision event's time, as
    ``SimClock``'s, not the wall time when ``decide()`` runs: research uploaded, or a bar corrected, after the event
    stays out of the decision, as it does in the replay. ``advance`` also checks that the wall time has reached the
    event (``EventNotYet``); it never waits. ``wall`` is the wall time in UTC (``utc_now``), refused if naive."""

    def wall(self) -> dt.datetime:
        return as_utc(utc_now(), "the wall time")

    def advance(self, event: Event) -> None:
        wall = self.wall()
        if wall < event.at:
            raise EventNotYet(f"the {event.phase.value} event of {event.session.isoformat()} is at "
                              f"{event.at.isoformat()}, and the wall time is only {wall.isoformat()}")
        super().advance(event)
