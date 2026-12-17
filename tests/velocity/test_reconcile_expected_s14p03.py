"""S14-P03 K1: exact share arithmetic (``velocity.data.corporate``: ``split_ratio``, ``Move``, ``Split``,
``shares_through_splits``, ``carry_through``).

Requirements: EX-1 and EX-3 (reconciliation stops new orders on an unexplained mismatch, so ``expected`` must be
exact), SC-1 (long or flat), the backlog's S14-P03 task 3 ("expected = the ledger's booked fills × the ratio of every
SPLIT ... known at as_of; integer shares, no tolerance"). Design: docs/designs/S14-P03_RECONCILIATION_DESIGN_2026-12-10.md
§4, §6.2 and §9 K1; ARCHITECTURE §5.2 (Remy's CHANGE B, Juno's S13-P02 round-4 R4-5); Juno's S14-P03 round-1 P3-1 and
round 2 (the known answers 7, 3, 1, 10, 115 and 10 recomputed there with her own ``Fraction`` code).

Every case is a known answer worked by hand in its comment, or agrees with the separate reference at the end. Pure
arithmetic: no broker, no ledger, no network, no clock.
"""

from __future__ import annotations

import datetime as dt
import math
import random
from decimal import Decimal
from fractions import Fraction

import pytest

from velocity.data.calendar import MarketCalendar
from velocity.data.corporate import (CorporateAction, Move, SharesUnreadable, Split, SplitRatioRefused, SplitRow,
                                     ThroughSplits, carry_through, pull_side, shares_through_splits, split_ratio)

UTC = dt.timezone.utc
D1, D2, D3, D4 = dt.date(2026, 6, 1), dt.date(2026, 6, 2), dt.date(2026, 6, 3), dt.date(2026, 6, 4)  # Mon to Thu
KNOWN = dt.datetime(2026, 5, 1, 12, tzinfo=UTC)  # the split's record, known weeks before
AFTER = dt.datetime(2026, 6, 4, 21, tzinfo=UTC)  # Thursday after the close: every June 1-3 ex-date has opened


def fill(day: dt.date, shares: int, tag: str = "") -> Move:
    """A Velocity fill at 11:00 New York time (15:00 UTC in June), so its session is ``day``."""
    return Move(f"0000e0d5.{day:%m%d}{tag}.{shares}", dt.datetime.combine(day, dt.time(15), UTC), day, shares)


def split(ex_date: dt.date, terms: str, known_at: dt.datetime = KNOWN) -> Split:
    return Split.from_row(SplitRow("NYSE:X", ex_date, terms, known_at))


def shares(moves: list[Move], splits: list[Split], as_of: dt.datetime = AFTER) -> int:
    return shares_through_splits(moves, splits, as_of).shares


# --- Known answers (design §9 K1) -------------------------------------------------------------------------------------


def test_r4_5_two_fills_then_a_reverse_split_then_a_fill_on_the_ex_date() -> None:
    # 3 + 3 = 6 before the ex-date; 6 × 1/2 = 3; the fill of 4 on the ex-date is post-split: 3 + 4 = 7.
    assert shares([fill(D1, 3), fill(D2, 3), fill(D3, 4)], [split(D3, "1/2")]) == 7


def test_the_floor_is_taken_once_per_ex_date_never_per_fill() -> None:
    # (3 + 3) × 1/2 = 3. Per fill it would be floor(1.5) + floor(1.5) = 2: one real share under-protected.
    assert shares([fill(D1, 3), fill(D1, 3, "b")], [split(D2, "1/2")]) == 3
    assert shares([fill(D1, 3), fill(D2, 3)], [split(D3, "1/2")]) == 3


def test_fifteen_through_one_for_ten_is_one() -> None:
    # 15 × 1/10 = 1.5 → 1 (cash in lieu for the half). Rounding would give 2.
    assert shares([fill(D1, 15)], [split(D2, "1/10")]) == 1


def test_seven_through_three_for_two_is_ten() -> None:
    # 7 × 3/2 = 10.5 → 10.
    assert shares([fill(D1, 7)], [split(D2, "3/2")]) == 10


def test_one_hundred_through_23_20_is_115_where_a_float_gives_114() -> None:
    # 100 × 23/20 = 115 exactly. In floats 100 × 1.15 = 114.99999999999999, whose floor is 114.
    assert shares([fill(D1, 100)], [split(D2, "23/20")]) == 115
    assert math.floor(100 * float(Fraction(23, 20))) == 114  # the float mutant's answer, so the case can tell


def test_thirty_through_one_for_three_is_ten_where_a_truncated_decimal_gives_nine() -> None:
    # Quinn's case: 30 × 1/3 = 10 exactly; 30 × 0.333 = 9.99 and 30 × 0.33 = 9.9 both floor to 9.
    assert shares([fill(D1, 30)], [split(D2, "1/3")]) == 10
    assert [math.floor(30 * Fraction(Decimal(d))) for d in ("0.333", "0.33")] == [9, 9]


def test_a_fill_on_the_ex_date_is_not_scaled() -> None:
    # 10 bought on the ex-date are post-split shares: 10, never 5.
    assert shares([fill(D2, 10)], [split(D2, "1/2")]) == 10
    # 10 before (→ 5) plus 10 on the ex-date: 15. And 10 the day after: unscaled too.
    assert shares([fill(D1, 10), fill(D2, 10)], [split(D2, "1/2")]) == 15
    assert shares([fill(D3, 10)], [split(D2, "1/2")]) == 10


def test_two_splits_scale_the_earlier_fills_twice_and_floor_at_each_ex_date() -> None:
    # 7 (D1) × 3/2 at D2 = 10.5 → 10; + 5 (D2) = 15; × 1/4 at D3 = 3.75 → 3; + 1 (D4) = 4.
    moves, splits = [fill(D1, 7), fill(D2, 5), fill(D4, 1)], [split(D2, "3/2"), split(D3, "1/4")]
    assert shares(moves, splits) == 4
    # 3 (D1) through 1:2 at D2 → 1 (1.5 floored: cash in lieu); then 2:1 at D3 → 2. Composing the ratios first
    # (1/2 × 2 = 1) would give 3: a share the holder no longer has after the first ex-date.
    assert shares([fill(D1, 3)], [split(D2, "1/2"), split(D3, "2/1")]) == 2


def test_sells_and_buys_net_before_the_split() -> None:
    # Buy 100, sell 40 (a TRIM) before a 1:3 split: 60 × 1/3 = 20; buy 5 after: 25.
    assert shares([fill(D1, 100), fill(D2, -40), fill(D3, 5)], [split(D3, "1/3")]) == 25


def test_no_split_and_no_fill() -> None:
    assert shares([fill(D1, 40), fill(D2, -40)], []) == 0
    assert shares([], [split(D2, "1/2")]) == 0
    assert shares_through_splits([], [], AFTER) == ThroughSplits(0, (), ())


def test_the_answer_does_not_depend_on_the_order_given() -> None:
    moves = [fill(D1, 7), fill(D2, 5), fill(D4, 1), fill(D3, 2)]
    splits = [split(D2, "3/2"), split(D3, "1/4")]
    expected = shares(moves, splits)
    for seed in range(10):
        random.Random(seed).shuffle(moves)
        random.Random(seed + 100).shuffle(splits)
        assert shares(moves, splits) == expected


# --- Which splits apply at as_of: known_at and pull_side == "after" ----------------------------------------------------


def test_a_split_not_yet_known_at_as_of_is_neither_applied_nor_listed() -> None:
    """``known_at`` after ``as_of``: the split is not applied. It is not listed as pending either: a record made at
    ``as_of`` names only what was known then (no leakage; ARCHITECTURE §5.2, "known at as_of")."""
    late = split(D2, "1/2", known_at=dt.datetime(2026, 6, 4, 22, tzinfo=UTC))
    assert shares_through_splits([fill(D1, 10)], [late], AFTER) == ThroughSplits(10, (), ())


def test_a_split_known_exactly_at_as_of_counts() -> None:
    on_time = split(D2, "1/2", known_at=AFTER)
    assert shares_through_splits([fill(D1, 10)], [on_time], AFTER) == ThroughSplits(5, (on_time,), ())


@pytest.mark.parametrize("as_of, side", [
    (dt.datetime(2026, 6, 2, 19, tzinfo=UTC), "before"),  # Tuesday 15:00 ET, in the session before the ex-date
    (dt.datetime(2026, 6, 3, 2, 30, tzinfo=UTC), "ambiguous"),  # Tuesday 22:30 ET: the UTC date is already the ex-date
    (dt.datetime(2026, 6, 3, 12, tzinfo=UTC), "ambiguous"),  # Wednesday 08:00 ET: the New York date is the ex-date
    (dt.datetime(2026, 6, 3, 13, 29, 59, tzinfo=UTC), "ambiguous"),  # one second before the open
])
def test_a_known_split_whose_ex_date_session_has_not_opened_is_pending_not_applied(as_of: dt.datetime,
                                                                                   side: str) -> None:
    ex_wed = split(D3, "1/2")
    assert pull_side(as_of, D3) == side
    assert shares_through_splits([fill(D1, 10)], [ex_wed], as_of) == ThroughSplits(10, (), (ex_wed,))


def test_a_split_applies_from_the_ex_date_open() -> None:
    ex_wed = split(D3, "1/2")
    at_open = dt.datetime(2026, 6, 3, 13, 30, tzinfo=UTC)  # 09:30 ET
    assert pull_side(at_open, D3) == "after"
    assert shares_through_splits([fill(D1, 10)], [ex_wed], at_open) == ThroughSplits(5, (ex_wed,), ())


def test_a_weekend_ex_date_applies_from_the_next_session_open() -> None:
    saturday, monday_open = dt.date(2026, 6, 6), dt.datetime(2026, 6, 8, 13, 30, tzinfo=UTC)
    ex_sat = split(saturday, "1/2")
    noon_saturday = dt.datetime(2026, 6, 6, 16, tzinfo=UTC)  # the ex-date's own date, before any session opened
    assert shares_through_splits([fill(D1, 10)], [ex_sat], noon_saturday) == ThroughSplits(10, (), (ex_sat,))
    assert shares_through_splits([fill(D1, 10)], [ex_sat], monday_open) == ThroughSplits(5, (ex_sat,), ())


def test_applied_and_pending_are_listed_in_ex_date_order() -> None:
    first, second, last = split(D1, "2/1"), split(D2, "3/1"), split(D4, "1/2")
    pre_open_thursday = dt.datetime(2026, 6, 4, 12, tzinfo=UTC)
    got = shares_through_splits([fill(D1, 1)], [last, second, first], pre_open_thursday)
    # 1 bought on D1, the ex-date of the 2:1: unscaled by it; × 3 at D2 → 3; the D4 split is pending.
    assert got == ThroughSplits(3, (first, second), (last,))
    assert shares_through_splits([], [last, second], AFTER).applied == (second, last)


# --- split_ratio: exact "p/q" terms only (P3-1) ------------------------------------------------------------------------


@pytest.mark.parametrize("terms, ratio", [
    ("1/2", Fraction(1, 2)), ("3/2", Fraction(3, 2)), ("10/1", Fraction(10)), ("1/8", Fraction(1, 8)),
    ("1/3", Fraction(1, 3)), ("1/1000", Fraction(1, 1000)), ("23/20", Fraction(23, 20)), ("2/4", Fraction(1, 2)),
])
def test_split_ratio_takes_exact_terms(terms: str, ratio: Fraction) -> None:
    got = split_ratio(terms)
    assert got == ratio and type(got) is Fraction


@pytest.mark.parametrize("value", ["0.5", "0.333", "0.33", "0.3333333333"])
def test_a_decimal_only_row_is_refused_whatever_its_value(value: str) -> None:
    """A row with no exact terms is refused, whatever decimal it carries: by the row (terms None), by the decimal
    itself, by its text, and as a ``Split`` ratio. So no path turns a decimal into a ratio."""
    with pytest.raises(SplitRatioRefused):
        Split.from_row(SplitRow("NYSE:X", D2, None, KNOWN))
    for given in (None, Decimal(value), float(value), value):
        with pytest.raises(SplitRatioRefused):
            split_ratio(given)  # type: ignore[arg-type]
    with pytest.raises(SplitRatioRefused):
        Split("NYSE:X", D2, Decimal(value), KNOWN)  # type: ignore[arg-type]
    # Today's corporate_action record carries only the decimal; nothing reads it as a ratio here.
    action = CorporateAction("NYSE:X", "SPLIT", D2, Decimal(value), KNOWN)
    with pytest.raises(SplitRatioRefused):
        split_ratio(action.value)  # type: ignore[arg-type]


@pytest.mark.parametrize("terms", [
    "0.333", "1/0", "0/1", "-1/2", "1.5/1", "",  # the design's list
    "10", "1/-2", "+1/2", " 1/2", "1/2 ", "1/2\n", "1 /2", "1//2", "1/2/3", "/2", "1/", "01/2", "1/02", "00/1",
    "1:2", "½", "\u0661/\u0662", "1e3/1", "0x10/1", "1_000/1",  # Arabic-Indic digits that int() would accept
])
def test_split_ratio_refuses_any_other_text(terms: str) -> None:
    with pytest.raises(SplitRatioRefused):
        split_ratio(terms)


@pytest.mark.parametrize("terms", [None, 2, 0.5, Fraction(1, 2), Decimal("0.5"), b"1/2", ("1", "2")])
def test_split_ratio_refuses_anything_that_is_not_text(terms: object) -> None:
    with pytest.raises(SplitRatioRefused):
        split_ratio(terms)  # type: ignore[arg-type]


def test_terms_too_long_to_read_are_refused_not_a_crash() -> None:
    with pytest.raises(SplitRatioRefused):
        split_ratio("1/" + "1" * 5000)


def test_a_refused_ratio_is_an_unreadable_expected_and_a_value_error() -> None:
    assert issubclass(SplitRatioRefused, SharesUnreadable) and issubclass(SharesUnreadable, ValueError)


@pytest.mark.parametrize("ratio", [Decimal("0.5"), 0.5, 2, Fraction(0), Fraction(-1, 2), "1/2", None])
def test_a_split_takes_only_a_positive_fraction(ratio: object) -> None:
    with pytest.raises(SplitRatioRefused):
        Split("NYSE:X", D2, ratio, KNOWN)  # type: ignore[arg-type]


# --- Refusals: ambiguous data and sells above buys (SC-1) -------------------------------------------------------------


def test_two_known_splits_with_one_ex_date_are_refused() -> None:
    for second in ("1/2", "1/3"):
        with pytest.raises(SharesUnreadable, match="one ex-date"):
            shares_through_splits([fill(D1, 10)], [split(D2, "1/2"), split(D2, second)], AFTER)
    with pytest.raises(SharesUnreadable, match="one ex-date"):  # both pending: still ambiguous
        shares_through_splits([fill(D1, 10)], [split(D3, "1/2"), split(D3, "1/3")],
                              dt.datetime(2026, 6, 2, 19, tzinfo=UTC))
    with pytest.raises(SharesUnreadable, match="one ex-date"):
        carry_through([fill(D1, 10)], [split(D2, "1/2"), split(D2, "1/2")])


def test_a_second_row_for_one_ex_date_not_yet_known_does_not_refuse() -> None:
    later_row = split(D2, "1/3", known_at=dt.datetime(2026, 6, 5, tzinfo=UTC))
    assert shares([fill(D1, 10)], [split(D2, "1/2"), later_row]) == 5


def test_sells_above_buys_before_a_split_are_refused() -> None:
    with pytest.raises(SharesUnreadable, match="SC-1"):
        shares([fill(D1, 5), fill(D2, -10), fill(D4, 20)], [split(D3, "1/2")])


def test_sells_above_buys_at_the_end_are_refused() -> None:
    with pytest.raises(SharesUnreadable, match="SC-1"):
        shares([fill(D1, 5), fill(D2, -6)], [])
    # 3 through 1:2 → 1 share; selling 2 of them after the ex-date is a short.
    with pytest.raises(SharesUnreadable, match="SC-1"):
        shares([fill(D1, 3), fill(D3, -2)], [split(D2, "1/2")])
    assert shares([fill(D1, 3), fill(D3, -1)], [split(D2, "1/2")]) == 0


def test_a_known_split_off_the_calendar_is_unreadable_and_an_unknown_one_is_ignored() -> None:
    old = split(dt.date(1900, 1, 2), "1/2")
    with pytest.raises(SharesUnreadable, match="outside the XNYS calendar"):
        shares([fill(D1, 10)], [old])
    unknown = split(dt.date(1900, 1, 2), "1/2", known_at=dt.datetime(2026, 6, 5, tzinfo=UTC))
    assert shares([fill(D1, 10)], [unknown]) == 10


# --- The records -------------------------------------------------------------------------------------------------------


def test_a_move_is_a_whole_nonzero_share_count_at_a_utc_time_on_its_new_york_date() -> None:
    toronto = dt.timezone(dt.timedelta(hours=-4))
    move = Move("base.1", dt.datetime(2026, 6, 2, 11, tzinfo=toronto), D2, 10)
    assert move.executed_at == dt.datetime(2026, 6, 2, 15, tzinfo=UTC) and move.executed_at.tzinfo is UTC
    late = dt.datetime(2026, 6, 3, 3, 30, tzinfo=UTC)  # 23:30 ET on Tuesday: the New York date is Tuesday
    assert Move("base.2", late, D2, -5).session == D2
    with pytest.raises(ValueError):
        Move("base.2", late, D3, -5)  # the UTC date is not the session
    with pytest.raises(ValueError):
        Move("base.3", dt.datetime(2026, 6, 2, 15), D2, 10)  # naive (ADR-008)
    with pytest.raises(ValueError):
        Move("base.4", dt.datetime(2026, 6, 2, 15, tzinfo=UTC), dt.datetime(2026, 6, 2, tzinfo=UTC), 10)
    for bad in (0, True, 1.0, Decimal(1), "1"):
        with pytest.raises(ValueError):
            Move("base.5", dt.datetime(2026, 6, 2, 15, tzinfo=UTC), D2, bad)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        Move("", dt.datetime(2026, 6, 2, 15, tzinfo=UTC), D2, 10)


def test_split_and_row_times_are_utc_aware() -> None:
    with pytest.raises(ValueError):
        SplitRow("NYSE:X", D2, "1/2", dt.datetime(2026, 5, 1))
    with pytest.raises(ValueError):
        Split("NYSE:X", D2, Fraction(1, 2), dt.datetime(2026, 5, 1))
    with pytest.raises(ValueError):
        Split("NYSE:X", dt.datetime(2026, 6, 2, tzinfo=UTC), Fraction(1, 2), KNOWN)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        Split("", D2, Fraction(1, 2), KNOWN)


@pytest.mark.parametrize("row", [
    SplitRow("", D2, "1/2", KNOWN),  # no security
    SplitRow("NYSE:X", dt.datetime(2026, 6, 2, tzinfo=UTC), "1/2", KNOWN),  # a time where a date belongs
    SplitRow("NYSE:X", "2026-06-02", "1/2", KNOWN),  # type: ignore[arg-type]
])
def test_a_source_row_with_a_bad_field_is_unreadable_not_a_crash(row: SplitRow) -> None:
    """The reconciler records ``EXPECTED_UNREADABLE`` for any ``SharesUnreadable``: a bad row fails its position
    closed, and never escapes as another error."""
    with pytest.raises(SharesUnreadable, match="cannot be read"):
        Split.from_row(row)


def test_only_moves_and_splits_are_taken() -> None:
    action = CorporateAction("NYSE:X", "SPLIT", D2, Decimal("0.5"), KNOWN)
    with pytest.raises(TypeError):
        shares_through_splits([fill(D1, 10)], [action], AFTER)  # type: ignore[list-item]
    with pytest.raises(TypeError):
        carry_through([{"shares": 10}], [])  # type: ignore[list-item]
    with pytest.raises(ValueError):
        shares_through_splits([], [], dt.datetime(2026, 6, 4))  # a naive as_of


# --- 500 seeded cases against a separate reference ---------------------------------------------------------------------

CAL = MarketCalendar("XNYS")
SESSIONS = CAL.sessions(dt.date(2026, 2, 2), dt.date(2026, 7, 31))  # spans the March DST change
FIRST_OPEN: dict[dt.date, dt.datetime] = {}
REFUSED = "refused"


def first_open(ex_date: dt.date) -> dt.datetime:
    """The open of the first session on or after ``ex_date``, read from the calendar directly (not ``pull_side``)."""
    if ex_date not in FIRST_OPEN:
        FIRST_OPEN[ex_date] = CAL.open_utc(CAL.sessions(ex_date, ex_date + dt.timedelta(days=10))[0])
    return FIRST_OPEN[ex_date]


def reference(moves: list[Move], splits: list[Split], as_of: dt.datetime) -> object:
    """Day by day: on each date, first the split of that ex-date (if applied), then that date's fills. Floors by
    integer division of the exact terms. Written apart from the module's sum-then-scale loop."""
    known = [s for s in splits if s.known_at <= as_of]
    if len({s.ex_date for s in known}) < len(known):
        return REFUSED
    applied = {s.ex_date: s for s in known if as_of >= first_open(s.ex_date)}
    held = 0
    for day in sorted({m.session for m in moves} | set(applied)):
        if day in applied:
            if held < 0:
                return REFUSED
            held = held * applied[day].ratio.numerator // applied[day].ratio.denominator
        held += sum(m.shares for m in moves if m.session == day)
    if held < 0:
        return REFUSED
    pending = tuple(sorted((s for s in known if s.ex_date not in applied), key=lambda s: s.ex_date))
    return ThroughSplits(held, tuple(applied[d] for d in sorted(applied)), pending)


RATIOS = tuple(Fraction(*t) for t in ((1, 2), (1, 3), (2, 1), (3, 2), (1, 10), (23, 20), (1, 7), (5, 4), (3, 1),
                                        (1, 20), (7, 3), (1, 15), (11, 10), (1, 1000)))
TIMES = (dt.time(3), dt.time(12), dt.time(13, 30), dt.time(14, 30), dt.time(17), dt.time(21))  # UTC; spans the opens


def random_case(rng: random.Random, n: int) -> tuple[list[Move], list[Split], dt.datetime]:
    moves = []
    for i in range(rng.randint(0, 6)):
        day = rng.choice(SESSIONS)
        size = rng.choice((rng.randint(1, 40) * 10, rng.randint(1, 400)))  # round lots half the time
        size = size if rng.random() < 0.75 else -(size // 2 or 1)
        at = dt.datetime.combine(day, dt.time(rng.randint(14, 19), rng.randint(0, 59)), UTC)  # same New York date
        moves.append(Move(f"case{n}.{i}", at, day, size))
    splits: list[Split] = []
    for _ in range(rng.choice((0, 1, 1, 2, 2, 3))):
        ex_date = rng.choice(SESSIONS) + dt.timedelta(days=rng.choice((0,) * 9 + (5,)))  # now and then a weekend
        if splits and rng.random() < 0.05:
            ex_date = splits[0].ex_date  # now and then two rows for one ex-date
        known_at = dt.datetime.combine(ex_date - dt.timedelta(days=rng.randint(-20, 40)), dt.time(12), UTC)
        splits.append(Split("NYSE:X", ex_date, rng.choice(RATIOS), known_at))
    as_of_day = rng.choice(SESSIONS)
    if splits and rng.random() < 0.4:  # near an ex-date, so the evening before and the pre-open come up often
        as_of_day = rng.choice(splits).ex_date + dt.timedelta(days=rng.randint(-1, 1))
    return moves, splits, dt.datetime.combine(as_of_day, rng.choice(TIMES), UTC)


def test_500_seeded_cases_agree_with_the_separate_fraction_reference() -> None:
    rng = random.Random(1403)  # S14-P03
    seen = {"refused": 0, "pending": 0, "unknown": 0, "floored": 0, "applied": 0}
    for n in range(500):
        moves, splits, as_of = random_case(rng, n)
        want = reference(moves, splits, as_of)
        try:
            got: object = shares_through_splits(moves, splits, as_of)
        except SharesUnreadable:
            got = REFUSED
        assert got == want, (n, moves, splits, as_of)
        if want == REFUSED:
            seen["refused"] += 1
            continue
        assert isinstance(want, ThroughSplits)
        seen["pending"] += bool(want.pending)
        seen["applied"] += bool(want.applied)
        seen["unknown"] += any(s.known_at > as_of for s in splits)
        exact = sum(m.shares * math.prod((s.ratio for s in want.applied if m.session < s.ex_date), start=Fraction(1))
                    for m in moves)
        seen["floored"] += exact != want.shares  # a case where rounding down lost a fraction
    assert min(seen.values()) >= 25, seen  # the generator reaches every branch, not just the easy one
