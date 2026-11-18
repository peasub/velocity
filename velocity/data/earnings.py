"""Earnings release dates, point in time (S11-P05; OR-2; ADR-019).

Two sources, each counted only from the moment Velocity could have known it:
- **past releases:** SEC 8-K item 2.02 acceptance times (``FundamentalsStore.release_times``: the true times, public
  from the stored ones; S05-P07, S11-P05 F1);
- **scheduled releases:** Alpha Vantage's free earnings calendar, saved raw with the time it was fetched
  (``scripts/earnings_calendar.py``; D5, D6). A date first fetched after a decision never reaches that decision.

Without a scheduled date, the next release is estimated from the same quarter a year earlier. Companies report on a
steady yearly rhythm, and the estimate uses only releases public at ``as_of``. An expected release that has not come
stays expected (OVERDUE) for up to ``EARNINGS_OVERDUE_CAP_SESSIONS`` sessions, instead of the guess jumping past it, and
a calendar older than ``CALENDAR_MAX_AGE_DAYS`` no longer beats the estimate alone (Juno's S11-P05 review, F2, F4).

``blackout`` is ADR-019's rule (fail closed): BLOCKED when the next release reacts within
``EARNINGS_BLACKOUT_SESSIONS`` sessions, CLEAR when it does not, UNKNOWN when the stock has no known or estimated date
(F3). Only CLEAR lets a new entry through by default. Evidence: in the small SI2601 names, earnings sessions opened 10%
or more lower 25 times as often as other days (docs/reviews/S11-P08_TRADER_REVIEW_2026-10-12.md). The window is the
longest planned hold + 1 (21 for VH-06's 20-session hold, ``vh06.WINDOW``): VH-06's arm B cut the trades hit by a 10%+
earnings gap by 93.2% as registered, which kept date-unknown stocks, and by 91.8% with them blocked, as here; the
interim 10 cut about half (INCONCLUSIVE on cost, which is not settled; S11-P03, PROPOSED until Juno's review;
docs/studies/VH06_VERDICT_READING_2026-10-15.md). A window of 0 removes the window ahead only: a release due by the
decided session (overdue included) and unknown dates still block (Juno's S11-P03 review, P3-2).
"""

from __future__ import annotations

import csv
import datetime as dt
import io
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Protocol

from velocity.data.bars import as_utc

log = logging.getLogger(__name__)

EARNINGS_BLACKOUT_SESSIONS = 21  # PROPOSED knob (ADR-019, VH-06): no new entry this many sessions before a release reacts
EARNINGS_OVERDUE_CAP_SESSIONS = 20  # PROPOSED knob: an overdue release keeps the blackout on this long (S11-P05 F2)
CALENDAR_MAX_AGE_DAYS = 3  # PROPOSED knob: an older calendar no longer beats the estimate alone (S11-P05 F4)
YEAR = dt.timedelta(days=364)  # 52 weeks: the same weekday a year later
QUARTER = dt.timedelta(days=91)
SAME_QUARTER = dt.timedelta(days=45)  # a year-ago release pairs with a release this year at most this far from it
EARLY = dt.timedelta(days=7)  # a release this much before a scheduled date is that scheduled release, come early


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
    source: str  # "SCHEDULED", "ESTIMATED", or "OVERDUE": expected by now, not come yet, so it may come any day
    reaction: dt.date  # the first session whose open can price it in (for OVERDUE, the one it was expected at)


@dataclass(frozen=True)
class Blackout:
    """ADR-019's answer for a new entry (Juno's S11-P05 review, F3). ``state``: BLOCKED, CLEAR, or UNKNOWN when the
    stock has no known or estimated date. ``reason``: the release's source, NO_DATE, or NO_DATA when a run has no
    earnings data at all. ``window``: the sessions the answer was counted with, set by ``EventsView.blackout``, which
    passes it to ``blackout``, so a decision records the window it used (OR-6; Juno's S11-P03 review, P3-6); None when
    the giver does not say (``blackout`` itself leaves it: its source is pinned by VH-06's pre-registration)."""

    state: str
    reason: str
    release: NextRelease | None = None
    window: int | None = None

    @property
    def blocks_entry(self) -> bool:
        """Only CLEAR lets a new entry through (ambiguity fails closed). A rule that buys an UNKNOWN stock anyway, at a
        smaller size (ADR-019, PROPOSED), reads ``state`` and does so on purpose, recording "date unknown"."""
        return self.state != "CLEAR"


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


CALENDAR_PREFIX = "av_calendar_"  # scripts/earnings_calendar.py saves each fetch as av_calendar_<UTC stamp>.csv


def saved_calendars(folder: Path) -> list[Scheduled]:
    """Every saved calendar in ``folder``, each row known from its file's fetch stamp (the name says when Velocity
    received it; the file is never changed). A missing folder gives no rows: with no calendar every date is the SEC
    estimate, or unknown, and unknown blocks (ADR-019); the engine's ``wiring.events_view`` refuses a folder it is
    given that does not exist (Juno's S11-P03 review, P3-3). A file whose name carries no valid stamp is skipped, and
    each one is logged, so a calendar never drops out of a PAPER or LIVE run unseen."""
    rows: list[Scheduled] = []
    if not Path(folder).is_dir():
        return rows
    for path in sorted(Path(folder).glob(f"{CALENDAR_PREFIX}*.csv")):
        try:
            stamp = dt.datetime.strptime(path.stem.removeprefix(CALENDAR_PREFIX), "%Y%m%dT%H%M%SZ")
        except ValueError:
            log.warning("earnings calendar %s skipped: its name carries no fetch stamp (%s<YYYYMMDDTHHMMSSZ>.csv), so "
                        "when Velocity learned its dates is unknown", path.name, CALENDAR_PREFIX)
            continue
        rows += parse_calendar(path.read_text(encoding="utf-8"), stamp.replace(tzinfo=dt.timezone.utc))
    return rows


def _latest_fetch(rows: Iterable[Scheduled], symbol: str, as_of: dt.datetime) -> list[Scheduled]:
    """The symbol's rows from the latest calendar fetched by ``as_of`` (a moved date replaces the old one)."""
    known = [r for r in rows if r.symbol == symbol.upper() and r.known_at <= as_of]
    latest = max((r.known_at for r in known), default=None)
    return [r for r in known if r.known_at == latest]


def scheduled_next(rows: Iterable[Scheduled], symbol: str, as_of: dt.datetime) -> Scheduled | None:
    """The earliest scheduled release on or after ``as_of``'s day, from calendars fetched by ``as_of``. When several
    fetches list the symbol, the latest fetch wins (a moved date replaces the old one)."""
    as_of = as_utc(as_of, "as_of")
    upcoming = [r for r in _latest_fetch(rows, symbol, as_of) if r.report_date >= as_of.date()]
    return min(upcoming, key=lambda r: r.report_date) if upcoming else None


def estimated_next(releases: Iterable[dt.datetime], as_of: dt.datetime) -> dt.date | None:
    """The next release day on or after ``as_of``'s day, estimated from releases public at ``as_of``: the earliest of
    each past release a year later (52 weeks) and the latest release plus whole quarters. None when there is no history.

    Once a candidate passes it is skipped, so on its own this function jumps past a late release; ``next_release``
    keeps such a release OVERDUE first (Juno's S11-P05 review, F2)."""
    as_of = as_utc(as_of, "as_of")
    past = sorted(r.date() for r in releases if as_utc(r, "release") <= as_of)
    if not past:
        return None
    today = as_of.date()
    quarterly = past[-1]
    while quarterly < today:
        quarterly += QUARTER
    return min([d + YEAR for d in past if d + YEAR >= today] + [quarterly])


def expected_after_last(releases: Iterable[dt.datetime], as_of: dt.datetime) -> dt.date | None:
    """The first release expected after the latest one public at ``as_of``, whether or not its day has passed: the
    earliest of each past release a year later and the latest plus a quarter.

    Each release pairs with at most one year-ago release: the nearest one dated from ``SAME_QUARTER`` before it to
    ``EARLY`` after it, which has been reported. A year-ago release left unpaired is still expected, so a company that
    files twice a quarter (a preliminary 8-K, then full results weeks later, as VG, PACB, DFLI and ABUS do) keeps its
    second release expected (Juno's S11-P05 review, round 2, G1). The window ends soon after the release, so a first
    preliminary never uses up the year-ago full results due two weeks later (round 3, H1)."""
    as_of = as_utc(as_of, "as_of")
    past = sorted(r.date() for r in releases if as_utc(r, "release") <= as_of)
    if not past:
        return None
    last = past[-1]
    unpaired = sorted(d + YEAR for d in past)
    for r in past:
        near = [c for c in unpaired if r - SAME_QUARTER <= c <= r + EARLY]
        if near:
            unpaired.remove(min(near, key=lambda c: (abs(c - r), c)))
    return min([c for c in unpaired if c > last] + [last + QUARTER])


def _overdue(reaction: dt.date, as_of: dt.datetime, calendar: Sessions, cap: int) -> bool:
    """A release expected at ``reaction`` that has not come: that session's open has passed, by at most ``cap``
    sessions."""
    if calendar.open_utc(reaction) > as_of:
        return False
    return len(calendar.sessions(reaction, as_of.date())) - 1 <= cap


def next_release(symbol: str, releases: Iterable[dt.datetime], calendar_rows: Iterable[Scheduled],
                 as_of: dt.datetime, calendar: Sessions, overdue_cap: int = EARNINGS_OVERDUE_CAP_SESSIONS,
                 max_age_days: int = CALENDAR_MAX_AGE_DAYS) -> NextRelease | None:
    """The next release known or estimated at ``as_of`` (Juno's S11-P05 review, F2, F4):
    - a scheduled date from a calendar no older than ``max_age_days``; from an older one, the earlier of it and the
      estimate;
    - a scheduled date, or an expected one, that has passed with no release since stays OVERDUE for up to
      ``overdue_cap`` sessions;
    - else the estimate."""
    as_of = as_utc(as_of, "as_of")
    public = sorted(r.date() for r in releases if as_utc(r, "release") <= as_of)
    calendar_rows = list(calendar_rows)

    estimate = None
    due = expected_after_last([dt.datetime.combine(d, dt.time(), dt.timezone.utc) for d in public], as_of)
    if due is not None:
        reaction = scheduled_reaction(Scheduled(symbol, due, None, "", as_of), calendar)
        if _overdue(reaction, as_of, calendar, overdue_cap):
            estimate = NextRelease(due, "OVERDUE", reaction)
        elif calendar.open_utc(reaction) > as_of:
            estimate = NextRelease(due, "ESTIMATED", reaction)
        else:  # overdue past the cap: the next candidate takes over
            day = estimated_next([dt.datetime.combine(d, dt.time(), dt.timezone.utc) for d in public], as_of)
            if day is not None:
                estimate = NextRelease(day, "ESTIMATED", scheduled_reaction(Scheduled(symbol, day, None, "", as_of),
                                                                            calendar))

    row = scheduled_next(calendar_rows, symbol, as_of)
    if row is not None:
        scheduled = NextRelease(row.report_date, "SCHEDULED", scheduled_reaction(row, calendar))
        if as_of - row.known_at <= dt.timedelta(days=max_age_days) or estimate is None:
            return scheduled
        return min((scheduled, estimate), key=lambda r: r.reaction)  # a stale calendar does not beat the estimate

    passed = [r for r in _latest_fetch(calendar_rows, symbol, as_of) if r.report_date < as_of.date()]
    if passed:  # the calendar's date has passed: overdue unless a release has come since (a postponement, F4)
        last = max(passed, key=lambda r: r.report_date)
        came = any(d >= last.report_date - EARLY for d in public)  # a preliminary weeks before is not it (G1)
        reaction = scheduled_reaction(last, calendar)
        if not came and _overdue(reaction, as_of, calendar, overdue_cap):
            return NextRelease(last.report_date, "OVERDUE", reaction)
    return estimate


def in_blackout(release: NextRelease | None, decision_session: dt.date, calendar: Sessions,
                sessions: int = EARNINGS_BLACKOUT_SESSIONS) -> bool:
    """True when a new entry decided at ``decision_session``'s close would hold through a release that reacts within
    the next ``sessions`` sessions, or one that is OVERDUE (ADR-019). No known or estimated release: True, because
    ambiguity fails closed; ``blackout`` tells that case apart as UNKNOWN (Juno's S11-P05 review, F3)."""
    return blackout(release, decision_session, calendar, sessions).blocks_entry


def blackout(release: NextRelease | None, decision_session: dt.date, calendar: Sessions,
             sessions: int = EARNINGS_BLACKOUT_SESSIONS) -> Blackout:
    """ADR-019's three-way answer for a new entry decided at ``decision_session``'s close (F3)."""
    if release is None:
        return Blackout("UNKNOWN", "NO_DATE")
    ahead = calendar.sessions(decision_session + dt.timedelta(days=1), release.reaction)
    return Blackout("BLOCKED" if len(ahead) <= sessions else "CLEAR", release.source, release)
