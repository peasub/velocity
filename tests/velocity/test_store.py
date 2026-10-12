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
