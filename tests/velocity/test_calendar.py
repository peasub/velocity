import datetime as dt

import pytest

pytest.importorskip("exchange_calendars")
from velocity.data.calendar import MarketCalendar  # noqa: E402

D = dt.date
UTC = dt.timezone.utc


@pytest.fixture(scope="module")
def cal() -> MarketCalendar:
    return MarketCalendar("XNYS")


def test_holidays_and_early_closes(cal: MarketCalendar) -> None:
    assert not cal.is_session(D(2026, 11, 26))  # Thanksgiving
    assert cal.is_session(D(2026, 11, 27)) and cal.is_early_close(D(2026, 11, 27))
    assert cal.close_utc(D(2026, 11, 27)) == dt.datetime(2026, 11, 27, 18, 0, tzinfo=UTC)  # 13:00 New York
    assert not cal.is_session(D(2026, 7, 3))  # Independence Day observed (July 4 is a Saturday)
    assert not cal.is_session(D(2026, 12, 25)) and not cal.is_session(D(2026, 10, 11))  # Christmas; a Sunday


def test_close_times_follow_daylight_saving(cal: MarketCalendar) -> None:
    assert cal.close_utc(D(2026, 3, 6)) == dt.datetime(2026, 3, 6, 21, 0, tzinfo=UTC)   # EST
    assert cal.close_utc(D(2026, 3, 9)) == dt.datetime(2026, 3, 9, 20, 0, tzinfo=UTC)   # EDT
    assert cal.open_utc(D(2026, 3, 9)) == dt.datetime(2026, 3, 9, 13, 30, tzinfo=UTC)


def test_session_stepping_and_the_last_closed_session(cal: MarketCalendar) -> None:
    assert cal.next_session(D(2026, 11, 25)) == D(2026, 11, 27)
    assert cal.previous_session(D(2026, 11, 27)) == D(2026, 11, 25)
    assert cal.sessions(D(2026, 11, 23), D(2026, 11, 29)) == [D(2026, 11, 23), D(2026, 11, 24), D(2026, 11, 25), D(2026, 11, 27)]
    # Monday 2026-10-12, before the open: the newest closed session is Friday the 9th.
    assert cal.last_closed_session(dt.datetime(2026, 10, 12, 3, 54, tzinfo=UTC)) == D(2026, 10, 9)
    # One minute before and after the close on Friday the 9th.
    assert cal.last_closed_session(dt.datetime(2026, 10, 9, 19, 59, tzinfo=UTC)) == D(2026, 10, 8)
    assert cal.last_closed_session(dt.datetime(2026, 10, 9, 20, 0, tzinfo=UTC)) == D(2026, 10, 9)
