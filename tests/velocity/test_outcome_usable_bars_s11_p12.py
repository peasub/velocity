"""S11-P12, R3-2 (Juno's S11-P07 outcomes review round 3): the measure and ``censor`` no longer rely on the loader's
quality gate alone. One clock test, ``settled_bar`` (dated on a session, known at or after its close), and one test
for a bar a path may price with, ``usable_bar`` (settled, quality OK), used by ``measure``'s window, a trailing stop's
first close, ``_kept`` and ``censor``'s last bar. So an early pull stored OK never prices a fill (Juno's probe Q3), and
a bar dated on a day that is not a session never raises ``NotSessionError`` (probe Q4).

The market is ``test_outcomes_s11_p07``'s: decided at Thursday 2026-10-15's close (T), 3 sessions from Friday 10-16
(S1) to Wednesday 10-21 (END).
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import pytest
from test_outcome_ledger_s11_p07 import ledger
from test_outcome_review_round2_s11_p07 import CRASH, TRAIL_2, kept, through, without
from test_outcomes_s11_p07 import CAL, END, H, MOO_100, NO_SLIP, PRICES, S1, S2, S3, T, bar, decision, store_with, \
    view_at

from velocity.engine.outcomes import OutcomeRefused, censor, measure, settled_bar, usable_bar

HOUR = dt.timedelta(hours=1)
SATURDAY_BEFORE, SATURDAY_IN = dt.date(2026, 10, 10), dt.date(2026, 10, 17)
BLACK_FRIDAY = dt.date(2026, 11, 27)  # an early close: 13:00 New York, 18:00 UTC


def early(session: dt.date, prices: dict = PRICES, hours: int = 2):
    """``session``'s bar pulled ``hours`` before its close and stored with quality OK: a writer that skipped the
    loader's LOOK_AHEAD gate (S14's daily pull, a repair tool)."""
    return bar(session, *prices[session], known_at=CAL.close_utc(session) - hours * HOUR)


def test_the_two_predicates_known_answers() -> None:
    """Settled goes by the clock and the calendar, whatever the flag; usable needs both. A bar exactly at the close is
    settled (at or after), one a microsecond earlier is not; an early close counts its own close; a Saturday is
    answered, never raised."""
    at_close = bar(S1, *PRICES[S1])
    just_before = bar(S1, *PRICES[S1], known_at=CAL.close_utc(S1) - dt.timedelta(microseconds=1))
    flagged = at_close.with_quality("SUSPECT")
    saturday = bar(SATURDAY_IN, "50", "51", "49", "50", known_at=CAL.close_utc(S2))
    half_day = bar(BLACK_FRIDAY, "50", "51", "49", "50", known_at=dt.datetime(2026, 11, 27, 18, tzinfo=dt.timezone.utc))
    assert CAL.close_utc(BLACK_FRIDAY) == half_day.known_at
    table = [(at_close, True, True), (just_before, False, False), (flagged, True, False), (saturday, False, False),
             (half_day, True, True)]
    for b, settled, usable in table:
        assert (settled_bar(b, CAL), usable_bar(b, CAL)) == (settled, usable), b


def test_an_early_pull_stored_ok_never_prices_a_kept_path_probe_q3(tmp_path: Path) -> None:
    """Juno's probe Q3: S1's bar was pulled two hours before its close and stored OK, the data stops after S1, and the
    partial bar trades down to 40, through the stop at 45. Before R3-2, censor kept a STOP on S1 priced from that bar,
    with last_bar_session T, and the ledger refused the record. Now S1 is not usable: the market-on-open entry's own
    session is unknown, so nothing is kept, the newest settled bar is T's, and the ledger takes it."""
    record = decision()
    store = store_with(through(CRASH, T), extra=(early(S1, CRASH),))
    with pytest.raises(OutcomeRefused, match=r"no bar on 2026-10-19, 2026-10-20, 2026-10-21; bars not OK on "
                                             r"2026-10-16 \(pulled before its close\)") as refused:
        measure(record, view_at(store), CAL, H, NO_SLIP)
    assert refused.value.reason == "MISSING_BAR"
    out = censor(record, view_at(store), CAL, H, NO_SLIP)
    assert out["censored"]["reason"] == "MISSING_BAR" and kept(out) is None
    assert out["censored"]["last_bar_session"] == T and out["bars_known_at"] == CAL.close_utc(T)
    with ledger(tmp_path, record) as log:
        log.append("outcome", out, now=CAL.close_utc(END))


def test_an_early_pull_stored_ok_in_the_window_is_refused_until_the_pull_after_the_close(tmp_path: Path) -> None:
    """Every session of the window has a bar, but S2's is an early pull stored OK: measure refuses it (BAR_NOT_OK),
    never prices with it. Once the pull after S2's close is stored (a later known_at), the measure reads that version
    and equals the one on whole data."""
    record = decision()
    store = store_with(without(PRICES, S2), extra=(early(S2, {S2: ("51", "53", "40", "41")}),))
    with pytest.raises(OutcomeRefused, match=r"bars not OK on 2026-10-19 \(pulled before its close\)") as refused:
        measure(record, view_at(store), CAL, H, NO_SLIP)
    assert refused.value.reason == "BAR_NOT_OK"
    store.add([bar(S2, *PRICES[S2], known_at=CAL.close_utc(S2) + HOUR)])
    assert measure(record, view_at(store), CAL, H, NO_SLIP)["returns"] == \
        measure(record, view_at(store_with()), CAL, H, NO_SLIP)["returns"]


def test_a_trailing_stop_never_starts_from_an_early_pull(tmp_path: Path) -> None:
    """T's bar, whose close a trailing stop starts from, was pulled before T's close and stored OK: its "close" is a
    price from inside the session. The measure refuses it (BAR_NOT_OK, in the words of why), and the censoring keeps
    no path (its stop cannot be worked), names END as the last bar, and appends."""
    record = decision(legs=(MOO_100, TRAIL_2))
    store = store_with(without(PRICES, T), extra=(early(T),))
    with pytest.raises(OutcomeRefused, match="the close a trailing stop starts from, 2026-10-15, is pulled before "
                                             "its close") as refused:
        measure(record, view_at(store), CAL, H, NO_SLIP)
    assert refused.value.reason == "BAR_NOT_OK"
    out = censor(record, view_at(store), CAL, H, NO_SLIP)
    assert out["censored"]["reason"] == "BAR_NOT_OK" and kept(out) is None
    assert out["censored"]["last_bar_session"] == END
    with ledger(tmp_path, record) as log:
        log.append("outcome", out, now=CAL.close_utc(END))


@pytest.mark.parametrize("prices, saturday, last_bar", [
    (without(PRICES, S2), SATURDAY_BEFORE, END),  # Juno's probe Q4: a Saturday in the month before, a halt on S2
    (through(PRICES, S1), SATURDAY_IN, S1),  # the data stops after S1, then a Saturday bar: not the last bar
], ids=["Saturday before, halted on S2", "delisted after S1, then a Saturday bar"])
def test_a_bar_on_a_day_that_is_not_a_session_never_raises_probe_q4(tmp_path: Path, prices: dict,
                                                                    saturday: dt.date, last_bar: dt.date) -> None:
    """A bar dated on a Saturday, from a writer that skipped the loader's calendar check. Before R3-2, censor raised
    NotSessionError reading its close. Now it is not settled: it never counts as the last bar (the ledger would refuse
    a Saturday there), and the censoring appends."""
    record = decision()
    store = store_with(prices, extra=(bar(saturday, "50", "51", "49", "50", known_at=CAL.close_utc(S3)),))
    out = censor(record, view_at(store), CAL, H, NO_SLIP)
    assert out["censored"]["reason"] == "MISSING_BAR" and out["censored"]["last_bar_session"] == last_bar
    with ledger(tmp_path, record) as log:
        log.append("outcome", out, now=CAL.close_utc(END))


def test_a_saturday_bar_beside_a_whole_window_changes_nothing() -> None:
    """A Saturday bar inside the window's dates is not a window session: the measure reads past it, as before."""
    store = store_with(extra=(bar(SATURDAY_IN, "1", "1", "1", "1", known_at=CAL.close_utc(S2)),))
    assert measure(decision(), view_at(store), CAL, H, NO_SLIP)["returns"] == \
        measure(decision(), view_at(store_with()), CAL, H, NO_SLIP)["returns"]
