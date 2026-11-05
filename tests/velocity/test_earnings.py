"""S11-P05: earnings release dates, point in time, and the interim blackout rule (ADR-019)."""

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
    # 2026-11-04 reacts 16 sessions after 2026-10-13, 10 after 2026-10-21. These lines count at the interim window of
    # 10, passed explicitly since S11-P03 moved the default to 21 (VH-06); the 21-session cases are below.
    assert not er.in_blackout(scheduled, D(2026, 10, 13), CAL, sessions=10)
    assert er.in_blackout(scheduled, D(2026, 10, 21), CAL, sessions=10)
    assert not er.in_blackout(scheduled, D(2026, 10, 20), CAL, sessions=10)  # 11 sessions ahead
    assert er.in_blackout(None, D(2026, 10, 21), CAL)  # no date: blocked, because ambiguity fails closed (F3)
    unknown = er.blackout(None, D(2026, 10, 21), CAL)
    assert (unknown.state, unknown.reason, unknown.blocks_entry) == ("UNKNOWN", "NO_DATE", True)
    assert er.blackout(scheduled, D(2026, 10, 13), CAL, sessions=10).state == "CLEAR"
    assert (er.blackout(scheduled, D(2026, 10, 21), CAL, sessions=10).state,
            er.blackout(scheduled, D(2026, 10, 21), CAL, sessions=10).reason) == ("BLOCKED", "SCHEDULED")


def test_the_default_window_is_the_longest_hold_plus_one() -> None:
    """S11-P03 (VH-06's reading, item 2; PROPOSED until Juno's review): the default window is VH-06's registered arm B,
    the 20-session hold + 1. A release 16 sessions ahead now blocks; one 22 sessions ahead does not; 21 is the edge."""
    from velocity.studies import vh06
    assert er.EARNINGS_BLACKOUT_SESSIONS == vh06.WINDOW == vh06.HOLD + 1 == 21
    scheduled = er.next_release("ARRY", [at(2025, 11, 5, 21)], rows(), at(2026, 10, 13), CAL)
    assert scheduled is not None and scheduled.reaction == D(2026, 11, 4)
    assert er.blackout(scheduled, D(2026, 10, 13), CAL).state == "BLOCKED"  # 16 sessions ahead
    edge = CAL.sessions(D(2026, 9, 1), D(2026, 11, 4))
    at_21, at_22 = edge[-22], edge[-23]  # decided 21 and 22 sessions before the reaction session
    assert len(CAL.sessions(at_21 + dt.timedelta(days=1), D(2026, 11, 4))) == 21
    assert er.blackout(scheduled, at_21, CAL).state == "BLOCKED"
    assert er.blackout(scheduled, at_22, CAL).state == "CLEAR"


def test_saved_calendars_count_each_row_from_its_fetch_stamp(tmp_path) -> None:
    """The engine's EventsView and the weekly view read the saved calendars one way (S11-P03): a row is known from its
    file's stamp, a file without a valid stamp is skipped, and no folder gives no rows (never an error)."""
    text = "symbol,name,reportDate,fiscalDateEnding,estimate,currency,timeOfTheDay\nARRY,Array,2026-11-04,,,USD,\n"
    (tmp_path / "av_calendar_20261012T130000Z.csv").write_text(text, encoding="utf-8")
    (tmp_path / "av_calendar_not-a-stamp.csv").write_text(text, encoding="utf-8")
    got = er.saved_calendars(tmp_path)
    assert [(r.symbol, r.report_date, r.known_at) for r in got] == [
        ("ARRY", D(2026, 11, 4), dt.datetime(2026, 10, 12, 13, tzinfo=dt.timezone.utc))]
    assert er.saved_calendars(tmp_path / "missing") == []


def test_on_its_own_the_estimate_moves_past_an_early_quarterly_guess() -> None:
    """``estimated_next`` alone skips a candidate once it passes; ``next_release`` keeps it OVERDUE first (below)."""
    releases = [at(2025, 2, 20, 21), at(2025, 5, 7, 21), at(2025, 8, 6, 21), at(2025, 11, 4, 21)]
    assert er.estimated_next(releases, at(2026, 1, 15)) == D(2026, 2, 3)  # 2025-11-04 + 13 weeks, the safe side
    assert er.estimated_next(releases, at(2026, 2, 4)) == D(2026, 2, 19)  # then 2025-02-20 + 52 weeks



# --------------------------------------------------------------------------- Juno's S11-P05 review, F2-F4, F7

YEARLY = [at(2025, 2, 20, 21), at(2025, 5, 7, 21), at(2025, 8, 6, 21), at(2025, 11, 4, 21)]


def test_a_late_release_stays_overdue_and_blocks_until_it_comes_or_the_cap() -> None:
    """F2: the 2026-02-03 quarterly guess passes with no release (a fiscal year end reports later); the blackout stays
    on, instead of jumping past the real 2026-02-19 release."""
    late = er.next_release("X", YEARLY, [], at(2026, 2, 4, 21), CAL)
    assert (late.day, late.source, late.reaction) == (D(2026, 2, 3), "OVERDUE", D(2026, 2, 3))
    assert er.blackout(late, D(2026, 2, 4), CAL).state == "BLOCKED"
    came = er.next_release("X", YEARLY + [at(2026, 2, 19, 21)], [], at(2026, 2, 20, 21), CAL)
    assert (came.day, came.source) == (D(2026, 5, 6), "ESTIMATED")  # 2025-05-07 + 52 weeks, not a re-run of Q4
    capped = er.next_release("X", YEARLY, [], at(2026, 3, 10, 21), CAL)  # 24 sessions late: past the cap of 20
    assert (capped.source, capped.day) == ("ESTIMATED", D(2026, 5, 5))
    assert er.next_release("X", YEARLY, [], at(2026, 2, 4, 21), CAL, overdue_cap=0).source == "ESTIMATED"


def test_a_window_of_0_removes_the_window_but_overdue_and_unknown_dates_still_block() -> None:
    """Juno's S11-P03 review, P3-2: what the knob's rollback says (config/knobs.toml, ADR-019). At 0 a release one
    session ahead is CLEAR, while a release due by the decided session (overdue, or reacting that day) and a stock
    with no date still block."""
    late = er.next_release("X", YEARLY, [], at(2026, 2, 4, 21), CAL)
    assert er.blackout(late, D(2026, 2, 4), CAL, sessions=0).state == "BLOCKED"
    assert er.blackout(None, D(2026, 2, 4), CAL, sessions=0).blocks_entry
    soon = er.next_release("ARRY", [at(2025, 11, 5, 21)], rows(), at(2026, 11, 3), CAL)
    assert soon is not None and soon.reaction == D(2026, 11, 4)
    assert er.blackout(soon, D(2026, 11, 3), CAL, sessions=0).state == "CLEAR"
    assert er.blackout(soon, D(2026, 11, 3), CAL, sessions=1).state == "BLOCKED"
    today = er.next_release("ARRY", [at(2025, 11, 5, 21)], rows(), at(2026, 11, 4, 21), CAL)
    assert today is not None and today.reaction == D(2026, 11, 4)
    assert er.blackout(today, D(2026, 11, 4), CAL, sessions=0).state == "BLOCKED"


def test_a_scheduled_date_that_passes_without_a_release_is_overdue() -> None:
    """F4: a postponed release (the calendar's 2026-11-04 passes, no 8-K) keeps the blackout on."""
    postponed = er.next_release("ARRY", [at(2026, 8, 6, 21)], rows(), at(2026, 11, 6, 21), CAL)
    assert (postponed.day, postponed.source) == (D(2026, 11, 4), "OVERDUE")
    released = er.next_release("ARRY", [at(2026, 8, 6, 21), at(2026, 11, 4, 21)], rows(), at(2026, 11, 6, 21), CAL)
    assert released.source == "ESTIMATED"


def test_a_stale_calendar_does_not_beat_an_earlier_estimate() -> None:
    """F4: after CALENDAR_MAX_AGE_DAYS a fetched date no longer wins alone; the earlier of it and the estimate does."""
    releases = [at(2025, 10, 29, 21), at(2026, 1, 28, 21), at(2026, 4, 29, 21), at(2026, 7, 29, 21)]  # due 2026-10-28
    fresh = er.next_release("ARRY", releases, rows(), at(2026, 10, 14, 21), CAL)
    assert (fresh.day, fresh.source) == (D(2026, 11, 4), "SCHEDULED")
    stale = er.next_release("ARRY", releases, rows(), at(2026, 10, 20, 21), CAL)  # the 10-12 fetch is 8 days old
    assert (stale.day, stale.source) == (D(2026, 10, 28), "ESTIMATED")


def test_the_open_itself_is_too_late_for_that_session_and_holidays_are_skipped() -> None:
    """F7: a release at 09:30:00 New York cannot be in that morning's open; holidays and early closes are skipped."""
    assert er.reaction_session(at(2026, 8, 13, 13, 30), CAL) == D(2026, 8, 14)
    assert er.reaction_session(dt.datetime(2026, 8, 13, 13, 29, 59, tzinfo=UTC), CAL) == D(2026, 8, 13)
    assert er.reaction_session(at(2026, 11, 25, 21), CAL) == D(2026, 11, 27)  # Thanksgiving: the Friday after
    assert er.reaction_session(at(2026, 11, 27, 19), CAL) == D(2026, 11, 30)  # after Friday's 13:00 early close


def test_vh06_pins_the_estimator_it_will_run() -> None:
    """F6: VH-06 runs only with the estimator its pre-registration pins. Changing any pinned function fails here until
    a dated entry under the study's Changes, made before any outcome, moves the pin."""
    import ast
    import hashlib
    import re
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    pins = dict(re.findall(r"- `(\w+)`: `([0-9a-f]{64})`", (root / "docs/studies/VH06_PREREG.md").read_text()))
    found = {}
    for path in ("velocity/data/earnings.py", "velocity/data/sources/sec.py", "velocity/data/fundamentals.py"):
        source = (root / path).read_text()
        found |= {n.name: hashlib.sha256(ast.get_source_segment(source, n).encode()).hexdigest()
                  for n in ast.walk(ast.parse(source)) if isinstance(n, ast.FunctionDef) and n.name in pins}
    assert len(pins) == 9 and found == pins  # six estimator functions (F6), the release-time correction (F1), blackout
    assert (er.YEAR.days, er.QUARTER.days, er.SAME_QUARTER.days, er.EARLY.days, er.EARNINGS_OVERDUE_CAP_SESSIONS) == \
        (364, 91, 45, 7, 20)


def test_last_years_release_of_the_same_quarter_is_not_a_new_expected_date() -> None:
    """A release two days before last year's date is that same quarter: no spurious OVERDUE once the old date passes."""
    early = er.next_release("X", YEARLY + [at(2026, 2, 17, 21)], [], at(2026, 2, 24, 21), CAL)
    assert (early.source, early.day) == ("ESTIMATED", D(2026, 5, 6))


def test_a_calendar_fetch_is_due_once_the_newest_is_20_hours_old(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """F4: every local cycle asks; only one fetch a day spends one of the 25 free calls."""
    import importlib.util
    from pathlib import Path

    spec = importlib.util.spec_from_file_location(
        "earnings_calendar", Path(__file__).resolve().parents[2] / "scripts" / "earnings_calendar.py")
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)  # type: ignore[union-attr]
    assert script.fetch_due(tmp_path, at(2026, 10, 13, 20))  # nothing saved yet
    (tmp_path / "av_calendar_20261013T000017Z.csv").write_text("symbol,\n", encoding="utf-8")
    assert not script.fetch_due(tmp_path, at(2026, 10, 13, 20))
    assert script.fetch_due(tmp_path, at(2026, 10, 13, 20, 1))


def test_a_second_release_in_the_quarter_stays_expected() -> None:
    """Juno's round 2, G1: a company that files a preliminary 8-K and full results three weeks later (VG, PACB, DFLI,
    ABUS). After this year's preliminary, the full results are still expected, not skipped."""
    two_a_quarter = [at(2025, 7, 15, 21), at(2025, 8, 5, 21), at(2025, 10, 15, 21), at(2025, 11, 5, 21),
                     at(2026, 1, 14, 21), at(2026, 2, 4, 21), at(2026, 4, 15, 21), at(2026, 5, 6, 21),
                     at(2026, 7, 14, 21), at(2026, 8, 4, 21), at(2026, 10, 14, 21)]
    full = er.next_release("VG", two_a_quarter, [], at(2026, 10, 23, 21), CAL)
    assert (full.day, full.source) == (D(2026, 11, 4), "ESTIMATED")  # 2025-11-05 + 52 weeks
    assert er.blackout(full, D(2026, 10, 23), CAL).state == "BLOCKED"
    prelim_only = [at(2026, 9, 14, 21)]  # a preliminary three weeks before the calendar's date is not that release
    late = er.next_release("ARRY", prelim_only, rows(), at(2026, 11, 6, 21), CAL)
    assert (late.day, late.source) == (D(2026, 11, 4), "OVERDUE")


def test_the_overdue_cap_is_twenty_sessions_exactly() -> None:
    """Round 2, G4: still OVERDUE 20 sessions after the expected reaction, the next guess at 21."""
    after = CAL.sessions(D(2026, 2, 3), D(2026, 3, 31))
    assert er.next_release("X", YEARLY, [], at(after[20].year, after[20].month, after[20].day, 21), CAL).source == "OVERDUE"
    assert er.next_release("X", YEARLY, [], at(after[21].year, after[21].month, after[21].day, 21), CAL).source == "ESTIMATED"


def test_a_first_preliminary_does_not_use_up_the_full_results_due_soon_after() -> None:
    """Round 3, H1 (DFLI, 2025): a first-ever preliminary on 07-29 must not pair with last year's full-results date
    (08-13), so the full results stay expected and the blackout holds."""
    history = [at(2024, 5, 14, 21), at(2024, 8, 13, 21), at(2024, 11, 12, 21), at(2025, 3, 31, 21), at(2025, 5, 13, 21),
               at(2025, 7, 29, 21)]
    full = er.next_release("DFLI", history, [], at(2025, 8, 1, 21), CAL)
    assert (full.day, full.source) == (D(2025, 8, 12), "ESTIMATED")  # 2024-08-13 + 52 weeks
    assert er.blackout(full, D(2025, 8, 1), CAL).state == "BLOCKED"


def test_a_preliminary_weeks_before_a_passed_scheduled_date_is_not_that_release() -> None:
    """Round 3, H3: a preliminary 8 to 30 days before the calendar's date leaves that date OVERDUE once it passes."""
    for days_before in (8, 20, 30):
        prelim = [dt.datetime.combine(D(2026, 11, 4) - dt.timedelta(days=days_before), dt.time(21), UTC)]
        assert er.next_release("ARRY", prelim, rows(), at(2026, 11, 6, 21), CAL).source == "OVERDUE"
    on_time = [at(2026, 11, 2, 21)]  # two days early: that release
    assert er.next_release("ARRY", on_time, rows(), at(2026, 11, 6, 21), CAL).source != "OVERDUE"
