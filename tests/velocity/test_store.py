import datetime as dt
from decimal import Decimal

import pytest

pytest.importorskip("duckdb")
from velocity.data.bars import make_bar  # noqa: E402
from velocity.data.store import BarStore  # noqa: E402

D = dt.date
UTC = dt.timezone.utc
FIRST = dt.datetime(2026, 10, 9, 21, 0, tzinfo=UTC)
FIX = dt.datetime(2026, 10, 10, 9, 0, tzinfo=UTC)


def bar(close: str, known_at: dt.datetime, day: dt.date = D(2026, 10, 9)):
    return make_bar("NYSE:LHX", "LHX", day, "236.10", "238.00", "235.00", close, 1200000, "test", known_at)


def test_point_in_time_reads_and_append_only_corrections() -> None:
    store = BarStore()
    store.add([bar("236.60", FIRST), bar("230.00", FIRST, D(2026, 10, 8))])
    store.add([bar("236.65", FIX)])  # a later correction is a new row, not an overwrite
    before_fix = store.bars("NYSE:LHX", D(2026, 10, 1), D(2026, 10, 9), as_of=dt.datetime(2026, 10, 10, 8, 0, tzinfo=UTC))
    after_fix = store.bars("NYSE:LHX", D(2026, 10, 1), D(2026, 10, 9), as_of=FIX)
    assert [b.close for b in before_fix] == [Decimal("230.00"), Decimal("236.60")]
    assert [b.close for b in after_fix] == [Decimal("230.00"), Decimal("236.65")]
    assert store.bars("NYSE:LHX", D(2026, 10, 1), D(2026, 10, 9), as_of=dt.datetime(2026, 10, 9, 20, 0, tzinfo=UTC)) == []
    assert after_fix[1].known_at == FIX and isinstance(after_fix[1].close, Decimal)


def test_the_same_version_cannot_be_written_twice_and_precision_is_guarded() -> None:
    store = BarStore()
    store.add([bar("236.60", FIRST)])
    with pytest.raises(Exception):
        store.add([bar("999.00", FIRST)])
    with pytest.raises(ValueError):
        store.add([bar("236.6000001", FIX)])


def test_an_empty_batch_stores_nothing() -> None:
    assert BarStore().add([]) == 0


def test_loaded_ids_lists_securities_with_bars() -> None:
    import datetime as _dt

    from velocity.data.bars import make_bar as _make
    from velocity.data.store import BarStore as _Store

    store = _Store()
    assert store.loaded_ids() == set()
    store.add([_make("NYSE:LHX", "LHX", _dt.date(2026, 10, 9), "1", "1", "1", "1", 1, "t",
                     _dt.datetime(2026, 10, 12, tzinfo=_dt.timezone.utc))])
    assert store.loaded_ids() == {"NYSE:LHX"}


def test_a_failed_batch_leaves_nothing_behind_and_in_pull_duplicates_keep_the_first() -> None:
    """Juno's S04-P02 finding 7."""
    import datetime as _dt

    import pytest as _pytest

    from velocity.data.bars import make_bar as _make
    from velocity.data.store import BarStore as _Store

    t = _dt.datetime(2026, 10, 12, tzinfo=_dt.timezone.utc)
    store = _Store()
    store.add([_make("NYSE:LHX", "LHX", _dt.date(2026, 10, 8), "1", "1", "1", "1", 1, "t", t, con_id=371886040)])
    batch = [_make("NYSE:LHX", "LHX", _dt.date(2026, 10, 9), "2", "2", "2", "2", 1, "t", t),
             _make("NYSE:LHX", "LHX", _dt.date(2026, 10, 8), "9", "9", "9", "9", 1, "t", t)]  # clashes with the stored row
    with _pytest.raises(Exception):
        store.add(batch)
    assert [b.session for b in store.bars("NYSE:LHX", _dt.date(2026, 10, 1), _dt.date(2026, 10, 31), t)] == [_dt.date(2026, 10, 8)]
    twice = [_make("NYSE:LHX", "LHX", _dt.date(2026, 10, 9), "2", "2", "2", "2", 1, "t", t),
             _make("NYSE:LHX", "LHX", _dt.date(2026, 10, 9), "3", "3", "3", "3", 1, "t", t)]
    assert store.add(twice) == 1 and store.duplicates_dropped == [("NYSE:LHX", _dt.date(2026, 10, 9))]
    got = store.bars("NYSE:LHX", _dt.date(2026, 10, 1), _dt.date(2026, 10, 31), t)
    assert [str(b.close) for b in got] == ["1.000000", "2.000000"] and got[0].con_id == 371886040


def test_reads_refuse_times_without_a_time_zone() -> None:
    import datetime as _dt

    import pytest as _pytest

    from velocity.data.calendar import MarketCalendar
    from velocity.data.store import BarStore as _Store
    from velocity.engine.clock import SimClock
    from velocity.engine.view import MarketView

    with _pytest.raises(ValueError):
        _Store().bars("NYSE:LHX", _dt.date(2026, 1, 1), _dt.date(2026, 2, 1), _dt.datetime(2026, 2, 1))
    with _pytest.raises(ValueError):
        MarketView(_Store(), SimClock(MarketCalendar("XNYS")), vintage=_dt.datetime(2026, 2, 1))


def test_a_price_beyond_decimal_18_6_is_refused_with_a_clear_error() -> None:
    store = BarStore()
    t = dt.datetime(2026, 10, 10, tzinfo=dt.timezone.utc)
    with pytest.raises(ValueError, match="does not fit DECIMAL"):
        store.add([bar("1000000000000", t)])
    assert store.loaded_ids() == set()  # nothing stored
    assert store.add([bar("999999999999.999999", t)]) == 1  # the largest price that fits


def test_a_pull_without_bars_is_logged_append_only_and_read_point_in_time(tmp_path) -> None:
    """S08-P06, Juno's R4-1: a refused or empty answer leaves a dated row (``pull_log``); a stock not pulled leaves
    none. A store made before the table gets it when opened; bars and answers never touch each other."""
    import duckdb

    old = tmp_path / "old.duckdb"
    con = duckdb.connect(str(old))
    con.execute("CREATE TABLE daily_bar (security_id TEXT, session DATE, known_at TIMESTAMPTZ)")
    con.close()
    store = BarStore(str(old))
    store.add_answer("NYSE:GONE", 101, "unknown_contract", FIRST)
    store.add_answer("NYSE:GONE", 101, "unknown_contract", FIX)
    store.add_answer("NYSE:LHX", None, "empty", FIX)
    assert store.answers("NYSE:GONE", FIX) == [("unknown_contract", FIRST), ("unknown_contract", FIX)]
    assert store.answers("NYSE:GONE", FIX - dt.timedelta(microseconds=1)) == [("unknown_contract", FIRST)]
    assert store.answers("NYSE:LHX", FIX) == [("empty", FIX)] and store.answers("NYSE:NONE", FIX) == []
    assert store.loaded_ids() == set()  # an answer without bars is not a loaded stock
    with pytest.raises(Exception):  # the same security and time twice: refused, never overwritten
        store.add_answer("NYSE:GONE", 101, "empty", FIX)
    with pytest.raises(ValueError, match="pull log answer"):
        store.add_answer("NYSE:GONE", 101, "timeout", FIX + dt.timedelta(hours=1))
    with pytest.raises(ValueError):
        store.add_answer("NYSE:GONE", 101, "unknown_contract", dt.datetime(2026, 10, 11))
    assert store.answers("NYSE:GONE", FIX + dt.timedelta(days=1)) == [("unknown_contract", FIRST),
                                                                      ("unknown_contract", FIX)]
