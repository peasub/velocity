"""Earnings release dates, point in time (S11-P05; OR-2; ADR-019).

Two sources, each counted only from the moment Velocity could have known it:
- **past releases:** SEC 8-K item 2.02 acceptance times (``FundamentalsStore.events``, S05-P07);
- **scheduled releases:** Alpha Vantage's free earnings calendar, saved raw with the time it was fetched
  (``scripts/earnings_calendar.py``; D5, D6). A date first fetched after a decision never reaches that decision.

Without a scheduled date, the next release is estimated from the same quarter a year earlier. Companies report on a
steady yearly rhythm, and the estimate uses only releases public at ``as_of``.

``in_blackout`` is the interim rule of ADR-019 (fail closed, until study VH-06 decides): no new entry when the next
release reacts within ``EARNINGS_BLACKOUT_SESSIONS`` sessions. Evidence: in the small SI2601 names, earnings sessions
opened 10% or more lower 25 times as often as other days (docs/reviews/S11-P08_TRADER_REVIEW_2026-10-12.md).
"""

from __future__ import annotations

import csv
import datetime as dt
import io
from dataclasses import dataclass
from typing import Iterable, Protocol

from velocity.data.bars import as_utc

EARNINGS_BLACKOUT_SESSIONS = 10  # PROPOSED knob (ADR-019): no new entry this many sessions before a release reacts
YEAR = dt.timedelta(days=364)  # 52 weeks: the same weekday a year later
QUARTER = dt.timedelta(days=91)


class Sessions(Protocol):
    def sessions(self, start: dt.date, end: dt.date) -> list[dt.date]: ...
    def open_utc(self, session: dt.date) -> dt.datetime: ...


@dataclass(frozen=True)
class Scheduled:
    """One row of the earnings calendar, as fetched."""

    symbol: str
    report_date: dt.date
    fiscal_date_ending: dt.date | None
    time_of_day: str  # "pre-market", "post-market" or "" when the calendar does not say
    known_at: dt.datetime  # when Velocity fetched the calendar


@dataclass(frozen=True)
class NextRelease:
    day: dt.date  # the release's calendar day (scheduled), or the estimate
    source: str  # "SCHEDULED" or "ESTIMATED"
    reaction: dt.date  # the first session whose open can price it in


def reaction_session(release_at: dt.datetime, calendar: Sessions) -> dt.date:
    """The first session whose open is after the release: an evening release reacts at the next open."""
    release_at = as_utc(release_at, "release_at")
    day = release_at.date() - dt.timedelta(days=1)
    for session in calendar.sessions(day, day + dt.timedelta(days=14)):
        if calendar.open_utc(session) > release_at:
            return session
    raise ValueError(f"no session within two weeks after {release_at.isoformat()}")


def scheduled_reaction(row: Scheduled, calendar: Sessions) -> dt.date:
    """Reaction session of a scheduled release. Unknown time of day counts as before the open (the earlier, safer
    answer); after the close reacts the next session."""
    days = calendar.sessions(row.report_date, row.report_date + dt.timedelta(days=14))
    if not days:
        raise ValueError(f"no session on or after {row.report_date}")
    if row.time_of_day == "post-market" and days[0] == row.report_date:
        return days[1]
    return days[0]


def parse_calendar(text: str, known_at: dt.datetime) -> list[Scheduled]:
    """Alpha Vantage EARNINGS_CALENDAR CSV (symbol, name, reportDate, fiscalDateEnding, estimate, currency,
    timeOfTheDay). Rows without a valid date are skipped; a non-CSV answer (a rate-limit note) gives no rows."""
    known_at = as_utc(known_at, "known_at")
    out = []
    for row in csv.DictReader(io.StringIO(text)):
        try:
            report = dt.date.fromisoformat(str(row.get("reportDate", "")).strip())
        except ValueError:
            continue
        try:
            fiscal = dt.date.fromisoformat(str(row.get("fiscalDateEnding", "")).strip())
        except ValueError:
            fiscal = None
        symbol = str(row.get("symbol", "")).strip().upper()
        if symbol:
            out.append(Scheduled(symbol, report, fiscal, str(row.get("timeOfTheDay") or "").strip(), known_at))
    return out


def scheduled_next(rows: Iterable[Scheduled], symbol: str, as_of: dt.datetime) -> Scheduled | None:
    """The earliest scheduled release on or after ``as_of``'s day, from calendars fetched by ``as_of``. When several
    fetches list the symbol, the latest fetch wins (a moved date replaces the old one)."""
    as_of = as_utc(as_of, "as_of")
    known = [r for r in rows if r.symbol == symbol.upper() and r.known_at <= as_of]
    if not known:
        return None
    latest = max(r.known_at for r in known)
    upcoming = [r for r in known if r.known_at == latest and r.report_date >= as_of.date()]
    return min(upcoming, key=lambda r: r.report_date) if upcoming else None


def estimated_next(releases: Iterable[dt.datetime], as_of: dt.datetime) -> dt.date | None:
    """The next release day estimated from releases public at ``as_of``: the earliest of each past release a year
    later (52 weeks) and the latest release plus whole quarters. None when there is no history.

    The earliest candidate keeps the blackout on the safe side. If an early guess passes with no release (a fiscal
    year end reports later than a quarter), the next candidate takes over."""
    as_of = as_utc(as_of, "as_of")
    past = sorted(r.date() for r in releases if as_utc(r, "release") <= as_of)
    if not past:
        return None
    today = as_of.date()
    quarterly = past[-1]
    while quarterly < today:
        quarterly += QUARTER
    return min([d + YEAR for d in past if d + YEAR >= today] + [quarterly])


def next_release(symbol: str, releases: Iterable[dt.datetime], calendar_rows: Iterable[Scheduled],
                 as_of: dt.datetime, calendar: Sessions) -> NextRelease | None:
    """The next release known or estimated at ``as_of``: a scheduled date first, else the estimate."""
    row = scheduled_next(calendar_rows, symbol, as_of)
    if row is not None:
        return NextRelease(row.report_date, "SCHEDULED", scheduled_reaction(row, calendar))
    day = estimated_next(releases, as_of)
    if day is None:
        return None
    est = Scheduled(symbol, day, None, "", as_utc(as_of, "as_of"))
    return NextRelease(day, "ESTIMATED", scheduled_reaction(est, calendar))


def in_blackout(release: NextRelease | None, decision_session: dt.date, calendar: Sessions,
                sessions: int = EARNINGS_BLACKOUT_SESSIONS) -> bool:
    """True when a new entry decided at ``decision_session``'s close would hold through a release that reacts within
    the next ``sessions`` sessions (ADR-019). No known or estimated release: not in blackout, and the decision
    records that the date is unknown."""
    if release is None:
        return False
    ahead = calendar.sessions(decision_session + dt.timedelta(days=1), release.reaction)
    return len(ahead) <= sessions
