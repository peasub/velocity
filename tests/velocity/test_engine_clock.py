"""Event timeline, clocks and the point-in-time market view (S07-P01; S11-P09): nothing is seen before it exists,
and on both clocks a decision reads at its event's time."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal

import pytest

from velocity.data.bars import make_bar
from velocity.data.calendar import MarketCalendar
from velocity.data.store import BarStore
from velocity.engine import clock as clock_module
from velocity.engine.clock import Event, EventNotYet, Phase, RealClock, SimClock, TimeTravelError, timeline
from velocity.engine.view import LookAheadError, MarketView

UTC = dt.timezone.utc
CAL = MarketCalendar("XNYS")
LOADED = dt.datetime(2026, 10, 12, 4, 0, tzinfo=UTC)  # when the history was loaded (its vintage)


def store_with(days: list[dt.date], known_at: dt.datetime = LOADED) -> BarStore:
    store = BarStore()
    store.add(make_bar("NYSE:LHX", "LHX", d, "100", "101", "99", str(100 + i), 1000, "test", known_at)
              for i, d in enumerate(days))
    return store


def at(clock: SimClock | RealClock, session: dt.date, phase: Phase) -> None:
    when = CAL.open_utc(session) if phase is Phase.OPEN else CAL.close_utc(session)
    clock.advance(Event(when, phase, session))


def test_timeline_has_an_open_and_a_close_per_session_in_utc() -> None:
    events = list(timeline(CAL, dt.date(2026, 11, 26), dt.date(2026, 11, 30)))
    assert [(e.session.isoformat(), e.phase.value) for e in events] == [
        ("2026-11-27", "OPEN"), ("2026-11-27", "CLOSE"), ("2026-11-30", "OPEN"), ("2026-11-30", "CLOSE")]
    assert events[1].at == dt.datetime(2026, 11, 27, 18, 0, tzinfo=UTC)  # day after Thanksgiving: 13:00 ET close
    assert events == sorted(events)


def test_daylight_saving_moves_the_open_in_utc() -> None:
    summer = list(timeline(CAL, dt.date(2026, 10, 30), dt.date(2026, 10, 30)))[0]
    winter = list(timeline(CAL, dt.date(2026, 11, 2), dt.date(2026, 11, 2)))[0]
    assert (summer.at.hour, summer.at.minute) == (13, 30) and (winter.at.hour, winter.at.minute) == (14, 30)


def test_the_simulated_clock_never_moves_backwards() -> None:
    clock = SimClock(CAL)
    with pytest.raises(RuntimeError):
        clock.now()
    at(clock, dt.date(2026, 10, 9), Phase.CLOSE)
    with pytest.raises(TimeTravelError):
        at(clock, dt.date(2026, 10, 9), Phase.OPEN)


def test_todays_bar_is_hidden_at_the_open_and_visible_at_the_close() -> None:
    days = CAL.sessions(dt.date(2026, 10, 5), dt.date(2026, 10, 9))
    view_clock = SimClock(CAL)
    view = MarketView(store_with(days), view_clock, vintage=LOADED)
    at(view_clock, dt.date(2026, 10, 9), Phase.OPEN)
    assert view_clock.last_closed_session() == dt.date(2026, 10, 8)
    assert [b.session for b in view.history("NYSE:LHX", 3)] == days[1:4]
    with pytest.raises(LookAheadError):
        view.bars_between("NYSE:LHX", days[0], dt.date(2026, 10, 9))
    at(view_clock, dt.date(2026, 10, 9), Phase.CLOSE)
    assert view.history("NYSE:LHX", 1)[0].close == Decimal("104")


def test_weekends_and_holidays_look_back_to_the_last_real_close() -> None:
    clock = SimClock(CAL)
    monday_open = dt.date(2026, 11, 30)
    at(clock, monday_open, Phase.OPEN)
    assert clock.last_closed_session() == dt.date(2026, 11, 27)  # Friday's early close


def test_live_reads_see_only_data_versions_known_by_now() -> None:
    session = dt.date(2026, 10, 8)
    store = store_with([session], known_at=CAL.close_utc(session) + dt.timedelta(minutes=30))
    clock = SimClock(CAL)
    at(clock, session, Phase.CLOSE)  # the bar arrives 30 minutes after the close
    live = MarketView(store, clock)  # no vintage: strict
    assert live.history("NYSE:LHX", 1) == []
    assert MarketView(store, clock, vintage=LOADED).history("NYSE:LHX", 1)[0].session == session


def test_the_real_clock_reads_wall_time_in_utc() -> None:
    wall = RealClock(CAL).wall()
    assert wall.utcoffset() == dt.timedelta(0) and abs(dt.datetime.now(UTC) - wall) < dt.timedelta(seconds=5)


def test_the_real_clock_takes_no_clock() -> None:
    """No caller hands a PAPER or LIVE run another wall time through the constructor or an attribute (S11-P09, as the
    mirror; Juno's S11-P09 review, J4: an instance override of ``wall`` once passed ``type(clock) is RealClock``)."""
    with pytest.raises(TypeError):
        RealClock(CAL, wall_time=lambda: dt.datetime(2030, 1, 1, tzinfo=UTC))  # type: ignore[call-arg]
    for clock in (RealClock(CAL), SimClock(CAL)):
        assert not hasattr(clock, "__dict__")
        for name in ("wall", "now", "advance", "window_end", "last_closed_session"):
            with pytest.raises(AttributeError):
                setattr(clock, name, lambda *a: dt.datetime(2099, 1, 1, tzinfo=UTC))


def test_the_real_clocks_now_is_the_decision_events_time_not_the_wall_time(monkeypatch: pytest.MonkeyPatch) -> None:
    """Juno's S11-P01 review, F11 (S11-P09): decide() runs after the close, but the views read the close event's time,
    as the replay does; before its first event the real clock has no now, as the simulated one."""
    session = dt.date(2026, 10, 8)
    wall = [CAL.close_utc(session) + dt.timedelta(hours=3)]
    monkeypatch.setattr(clock_module, "utc_now", lambda: wall[0])
    clock = RealClock(CAL)
    with pytest.raises(RuntimeError, match="has not started"):
        clock.now()
    at(clock, session, Phase.CLOSE)
    assert clock.now() == CAL.close_utc(session) and clock.wall() == wall[0]
    assert clock.last_closed_session() == session
    wall[0] += dt.timedelta(hours=1)
    assert clock.now() == CAL.close_utc(session)  # one time for the whole close: one research snapshot
    store = store_with([session], known_at=CAL.close_utc(session) + dt.timedelta(minutes=30))
    assert MarketView(store, clock).history("NYSE:LHX", 1) == []  # the bar came after the event: not in this decision


def test_the_real_clock_never_moves_to_an_event_the_wall_time_has_not_reached(monkeypatch: pytest.MonkeyPatch) -> None:
    session = dt.date(2026, 10, 9)
    close = CAL.close_utc(session)
    monkeypatch.setattr(clock_module, "utc_now", lambda: close - dt.timedelta(seconds=1))
    clock = RealClock(CAL)
    with pytest.raises(EventNotYet, match="wall time is only"):
        at(clock, session, Phase.CLOSE)
    with pytest.raises(RuntimeError):
        clock.now()  # nothing moved
    at(clock, session, Phase.OPEN)  # the open has happened
    assert clock.now() == CAL.open_utc(session)
    monkeypatch.setattr(clock_module, "utc_now", lambda: close)
    late = RealClock(CAL)
    at(late, session, Phase.CLOSE)  # exactly at the event: it has happened
    with pytest.raises(TimeTravelError):
        at(late, session, Phase.OPEN)


def test_the_real_clock_refuses_a_naive_wall_time(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(clock_module, "utc_now", lambda: dt.datetime(2026, 10, 9, 21))
    clock = RealClock(CAL)
    with pytest.raises(ValueError, match="timezone-aware"):
        clock.wall()
    with pytest.raises(ValueError, match="timezone-aware"):
        at(clock, dt.date(2026, 10, 9), Phase.CLOSE)
