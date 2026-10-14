"""Every point-in-time read refuses a naive time and cuts in UTC (ADR-008; Juno's S05-P09 review, N1).

A naive time is read by DuckDB and by ``astimezone`` in the machine's local zone. On a Toronto machine a naive
20:00 vintage became 00:00Z the next day and admitted a bar version known at 22:00Z: a silent look-ahead. These
tests also run with the process zone forced to America/Toronto, so they hold on the iMac as well as in CI.
"""

from __future__ import annotations

import datetime as dt
import time
from decimal import Decimal as D

import pytest

pytest.importorskip("duckdb")

from velocity.data.bars import as_utc, make_bar  # noqa: E402
from velocity.data.fundamentals import FundamentalsStore  # noqa: E402
from velocity.data.sources.sec import Fact  # noqa: E402
from velocity.data.store import BarStore  # noqa: E402
from velocity.studies.panel import load_panel  # noqa: E402

UTC = dt.timezone.utc
SESSION = dt.date(2026, 10, 12)
LATE = dt.datetime(2026, 10, 12, 22, 0, tzinfo=UTC)  # the bar version became known at 22:00Z
NAIVE = dt.datetime(2026, 10, 12, 20, 0)  # 20:00 Toronto = 00:00Z next day, after LATE
AWARE = dt.datetime(2026, 10, 12, 20, 0, tzinfo=UTC)
EDT = dt.timezone(dt.timedelta(hours=-4))


@pytest.fixture
def toronto(monkeypatch: pytest.MonkeyPatch):
    """Runs the test with the process zone at America/Toronto, then restores it."""
    monkeypatch.setenv("TZ", "America/Toronto")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


@pytest.fixture
def bar_db(tmp_path):
    path = tmp_path / "bars.duckdb"
    store = BarStore(str(path))
    store.add([make_bar("NYSE:L", "L", SESSION, "10", "10", "10", "10", 1000, "IBKR:TRADES", LATE)])
    store.close()
    return path


def test_as_utc_refuses_naive_and_converts_aware() -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        as_utc(NAIVE, "vintage")
    assert as_utc(dt.datetime(2026, 10, 12, 16, tzinfo=EDT)) == AWARE
    assert as_utc(AWARE).tzinfo is UTC


def test_load_panel_refuses_a_naive_vintage(bar_db, toronto) -> None:
    with pytest.raises(ValueError, match="vintage must be timezone-aware"):
        load_panel(bar_db, SESSION, SESSION, NAIVE)


@pytest.mark.parametrize("vintage, rows", [
    (AWARE, 0),  # 20:00Z: before the bar version became known
    (dt.datetime(2026, 10, 12, 17, 59, tzinfo=EDT), 0),  # 21:59Z
    (dt.datetime(2026, 10, 12, 18, 0, tzinfo=EDT), 1),  # 22:00Z: the same instant as known_at
    (LATE, 1),
])
def test_load_panel_cuts_at_the_utc_instant_in_any_local_zone(bar_db, toronto, vintage, rows) -> None:
    assert len(load_panel(bar_db, SESSION, SESSION, vintage)) == rows


def test_fundamentals_reads_refuse_naive_times(toronto) -> None:
    store = FundamentalsStore()
    store.add_facts([Fact(cik=1, taxonomy="us-gaap", concept="Revenues", unit="USD", period_start=dt.date(2026, 1, 1),
                          period_end=dt.date(2026, 3, 31), value=D("100"), form="10-Q", fiscal_year=2026,
                          fiscal_period="Q1", accession="0001-26-000001", known_at=LATE)])
    with pytest.raises(ValueError, match="as_of must be timezone-aware"):
        store.fact_history(1, "Revenues", NAIVE)
    with pytest.raises(ValueError, match="as_of must be timezone-aware"):
        store.events(1, "EARNINGS", NAIVE)
    assert store.fact_history(1, "Revenues", AWARE) == []
    assert len(store.fact_history(1, "Revenues", LATE)) == 1


def test_a_suspect_bar_is_dropped_and_never_falls_back_to_an_older_version(tmp_path) -> None:
    """S08-P08 review round 2: the quality filter applies to the newest version known at the vintage. A SUSPECT re-pull
    leaves the session out; it does not bring back the older OK version."""
    from dataclasses import replace
    path = tmp_path / "bars.duckdb"
    store = BarStore(str(path))
    ok = make_bar("NYSE:L", "L", SESSION, "10", "10", "10", "10", 1000, "IBKR:TRADES", LATE)
    redo = replace(make_bar("NYSE:L", "L", SESSION, "10", "10", "0", "10", 1000, "IBKR:TRADES",
                            LATE + dt.timedelta(days=1)), quality="SUSPECT")
    store.add([ok])
    store.add([redo])
    store.close()
    assert len(load_panel(path, SESSION, SESSION, LATE + dt.timedelta(hours=1))) == 1  # only the OK version known
    assert len(load_panel(path, SESSION, SESSION, LATE + dt.timedelta(days=2))) == 0  # newest is SUSPECT: no row
