"""S11-P05: earnings release dates, point in time, and the interim blackout rule (ADR-018)."""

from __future__ import annotations

import datetime as dt

import pytest

from velocity.data import earnings as er
from velocity.data.calendar import MarketCalendar

UTC = dt.timezone.utc
D = dt.date
CAL = MarketCalendar("XNYS")


def at(y: int, m: int, d: int, h: int = 0, mi: int = 0) -> dt.datetime:
    return dt.datetime(y, m, d, h, mi, tzinfo=UTC)


def test_a_release_reacts_at_the_first_open_after_it() -> None:
    assert er.reaction_session(at(2026, 8, 13, 20, 5), CAL) == D(2026, 8, 14)  # 16:05 New York: next morning
    assert er.reaction_session(at(2026, 8, 13, 11, 0), CAL) == D(2026, 8, 13)  # 07:00 New York: that morning
    assert er.reaction_session(at(2026, 8, 14, 21, 0), CAL) == D(2026, 8, 17)  # Friday evening: Monday
    with pytest.raises(ValueError):
        er.reaction_session(dt.datetime(2026, 8, 13, 20, 5), CAL)  # a naive time is refused (ADR-008)


CSV = """symbol,name,reportDate,fiscalDateEnding,estimate,currency,timeOfTheDay
ARRY,ARRAY TECHNOLOGIES INCORPORATED,2026-11-04,2026-09-30,0.07,USD,
SNDK,SANDISK CORPORATION,2026-10-29,2026-09-30,45.22,USD,post-market
RTX,RTX CORPORATION,2026-10-20,2026-09-30,1.75,USD,pre-market
BAD,BROKEN ROW,not-a-date,,,USD,
"""
FETCHED = at(2026, 10, 12, 23, 50)


def rows() -> list[er.Scheduled]:
    return er.parse_calendar(CSV, FETCHED)


def test_the_calendar_is_parsed_and_a_rate_limit_note_gives_nothing() -> None:
    parsed = {r.symbol: r for r in rows()}
    assert set(parsed) == {"ARRY", "SNDK", "RTX"}  # the row without a valid date is skipped
    assert parsed["SNDK"].time_of_day == "post-market" and parsed["SNDK"].known_at == FETCHED
    assert er.parse_calendar('{"Information": "rate limit"}', FETCHED) == []


def test_reaction_of_a_scheduled_release_depends_on_its_time_of_day() -> None:
    parsed = {r.symbol: r for r in rows()}
    assert er.scheduled_reaction(parsed["SNDK"], CAL) == D(2026, 10, 30)  # after the close: next session
    assert er.scheduled_reaction(parsed["RTX"], CAL) == D(2026, 10, 20)  # before the open: that session
    assert er.scheduled_reaction(parsed["ARRY"], CAL) == D(2026, 11, 4)  # unknown: that session (the safer answer)


def test_a_calendar_counts_only_from_when_it_was_fetched_and_the_latest_fetch_wins() -> None:
    assert er.scheduled_next(rows(), "ARRY", at(2026, 10, 12, 12)) is None  # fetched later that day
    assert er.scheduled_next(rows(), "arry", at(2026, 10, 13)).report_date == D(2026, 11, 4)
    moved = er.parse_calendar(CSV.replace("2026-11-04", "2026-11-06"), at(2026, 10, 20))
    assert er.scheduled_next(rows() + moved, "ARRY", at(2026, 10, 21)).report_date == D(2026, 11, 6)
    assert er.scheduled_next(rows() + moved, "ARRY", at(2026, 10, 15)).report_date == D(2026, 11, 4)
    assert er.scheduled_next(rows(), "ARRY", at(2026, 11, 5)) is None  # the date has passed


def test_without_a_schedule_the_next_release_is_estimated_from_the_past_year() -> None:
    releases = [at(2025, 11, 5, 21), at(2026, 2, 20, 21), at(2026, 5, 7, 21), at(2026, 8, 6, 21)]
    assert er.estimated_next(releases, at(2026, 10, 13)) == D(2026, 11, 4)  # 2025-11-05 + 52 weeks
    assert er.estimated_next(releases[-1:], at(2026, 10, 13)) == D(2026, 11, 5)  # only one release: a quarter on
    assert er.estimated_next(releases, at(2025, 11, 1)) is None  # nothing public yet
    assert er.estimated_next([at(2027, 1, 1)], at(2026, 10, 13)) is None  # a release after as_of is never used


def test_next_release_prefers_the_schedule_and_the_blackout_counts_sessions() -> None:
    releases = [at(2025, 11, 5, 21)]
    scheduled = er.next_release("ARRY", releases, rows(), at(2026, 10, 13), CAL)
    assert (scheduled.day, scheduled.source, scheduled.reaction) == (D(2026, 11, 4), "SCHEDULED", D(2026, 11, 4))
    estimated = er.next_release("CODX", releases, rows(), at(2026, 10, 13), CAL)
    assert (estimated.day, estimated.source) == (D(2026, 11, 4), "ESTIMATED")
    assert er.next_release("NONE", [], rows(), at(2026, 10, 13), CAL) is None
    # 2026-11-04 reacts 16 sessions after 2026-10-13, 10 after 2026-10-21
    assert not er.in_blackout(scheduled, D(2026, 10, 13), CAL)
    assert er.in_blackout(scheduled, D(2026, 10, 21), CAL)
    assert not er.in_blackout(scheduled, D(2026, 10, 20), CAL)  # 11 sessions ahead
    assert not er.in_blackout(None, D(2026, 10, 21), CAL)


def test_an_early_quarterly_guess_gives_way_to_the_yearly_one_once_it_passes() -> None:
    """A fiscal year end often reports later than a quarter: the guess moves on once the early date passes."""
    releases = [at(2025, 2, 20, 21), at(2025, 5, 7, 21), at(2025, 8, 6, 21), at(2025, 11, 4, 21)]
    assert er.estimated_next(releases, at(2026, 1, 15)) == D(2026, 2, 3)  # 2025-11-04 + 13 weeks, the safe side
    assert er.estimated_next(releases, at(2026, 2, 4)) == D(2026, 2, 19)  # then 2025-02-20 + 52 weeks
