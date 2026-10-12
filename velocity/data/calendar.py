"""US exchange sessions in UTC (ADR-003: exchange_calendars, XNYS)."""

from __future__ import annotations

import datetime as dt
from functools import lru_cache
from typing import Any


@lru_cache(maxsize=4)
def _calendar(code: str) -> Any:
    import exchange_calendars as xc  # pinned in requirements/data.txt
    return xc.get_calendar(code, start="1990-01-01")  # explicit: the library's default starts ~20 years back (S05-P12)


def _utc(ts: Any) -> dt.datetime:
    return ts.to_pydatetime().astimezone(dt.timezone.utc)


class MarketCalendar:
    """Sessions of one exchange. Dates are exchange session dates; times are timezone-aware UTC."""

    def __init__(self, code: str = "XNYS") -> None:
        self.code = code
        self._cal = _calendar(code)

    @property
    def first_session(self) -> dt.date:
        return self._cal.first_session.date()

    @property
    def last_session(self) -> dt.date:
        return self._cal.last_session.date()

    def is_session(self, day: dt.date) -> bool:
        return bool(self._cal.is_session(day.isoformat()))

    def sessions(self, start: dt.date, end: dt.date) -> list[dt.date]:
        return [ts.date() for ts in self._cal.sessions_in_range(start.isoformat(), end.isoformat())]

    def open_utc(self, session: dt.date) -> dt.datetime:
        return _utc(self._cal.session_open(session.isoformat()))

    def close_utc(self, session: dt.date) -> dt.datetime:
        return _utc(self._cal.session_close(session.isoformat()))

    def is_early_close(self, session: dt.date) -> bool:
        return session.isoformat() in {ts.date().isoformat() for ts in self._cal.early_closes}

    def previous_session(self, day: dt.date) -> dt.date:
        """The last session strictly before `day`."""
        d = day - dt.timedelta(days=1)
        while not self.is_session(d):
            d -= dt.timedelta(days=1)
        return d

    def next_session(self, day: dt.date) -> dt.date:
        """The first session strictly after `day`."""
        d = day + dt.timedelta(days=1)
        while not self.is_session(d):
            d += dt.timedelta(days=1)
        return d

    def last_closed_session(self, now: dt.datetime) -> dt.date:
        """The newest session whose close is at or before `now` (UTC): the newest bar a decision may use."""
        from velocity.data.bars import as_utc
        now = as_utc(now, "now")
        d = now.astimezone(dt.timezone.utc).date() + dt.timedelta(days=1)
        while not (self.is_session(d) and self.close_utc(d) <= now):
            d -= dt.timedelta(days=1)
        return d
