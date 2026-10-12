"""S05-P12: Juno's S05-P11 findings 5-7."""

from __future__ import annotations

import datetime as dt
import json

import pytest

from test_botdata import airo
from velocity.data.bars import make_bar
from velocity.data.corporate import CorporateAction, adjusted_closes, pull_side
from velocity.data.universe import _same_name
from velocity.research import botdata as bd
from velocity.research import history as hist
from velocity.research.provider import securities_from_universe

UTC = dt.timezone.utc


def test_a_split_from_2005_is_read_on_the_exchange_calendar() -> None:
    assert pull_side(dt.datetime(2005, 7, 29, 18, 0, tzinfo=UTC), dt.date(2005, 8, 1)) == "before"
    assert pull_side(dt.datetime(2005, 8, 1, 15, 0, tzinfo=UTC), dt.date(2005, 8, 1)) == "after"


def test_the_last_point_in_time_reads_refuse_naive_times() -> None:
    bar = make_bar("NYSE:X", "X", dt.date(2026, 6, 5), "1", "1", "1", "1", 1, "raw", dt.datetime(2026, 6, 6, tzinfo=UTC))
    with pytest.raises(ValueError):
        adjusted_closes([bar], [], dt.datetime(2026, 6, 6))
    with pytest.raises(ValueError):
        hist.known_by([], dt.datetime(2026, 6, 6))


@pytest.mark.parametrize("report, ibkr, same", [
    ("Pacific Biosciences of California, Inc.", "PACIFIC BIOSCIENCES OF CALIF", True),
    ("Huntington Ingalls Industries, Inc.", "HUNTINGTON INGALLS INDUSTRIE", True),
    ("Telix Pharmaceuticals Limited", "TELIX PHARMACEUTICALS LTD", True),
    ("Talanx AG", "TELIX PHARMACEUTICALS LTD", False),
    ("Pac Bio", "PACIFIC BIOSCIENCES OF CALIF", False),  # 3-letter fragments never match
])
def test_truncated_ibkr_names_still_match_and_others_do_not(report: str, ibkr: str, same: bool) -> None:
    assert _same_name(report, ibkr) is same


def test_unmatched_names_are_reported() -> None:
    d = airo()
    d["instrument"].update(ticker="TLX", isin="DE000TLX1005", company_name="Talanx AG")
    reports = [bd.read(json.dumps(d).encode(), "r.json")]
    rows = [{"symbol": "TLX", "status": "US", "security_id": "NASDAQ:TLX", "ibkr_name": "TELIX PHARMACEUTICALS LTD"}]
    missed: list[str] = []
    assert securities_from_universe(rows, reports, unmatched=missed) == {}
    assert missed and "Talanx AG" in missed[0] and "TELIX" in missed[0]


# --------------------------------------------------------------------------- Juno's S05-P12 review fixes


@pytest.mark.parametrize("report, ibkr", [
    ("Intel Corporation", "AXIOM INTELLIGENCE-CL A"),
    ("Ball Corporation", "BALLARD POWER SYSTEMS INC"),
    ("Angi Inc.", "ANGIODYNAMICS INC"),
    ("Bank First Corporation", "FIRST FINL BANKSHARES INC"),
    ("Pacific Biosciences of California, Inc.", "PACIFIC BIOSCIENCES OF CALI"),  # 27 chars: never cut, so no prefix
    ("Pacific Gas Corporation", "PACIFIC BIOSCIENCES OF CALIF"),  # only the last IBKR word may be a prefix
])
def test_a_prefix_never_matches_a_different_company(report: str, ibkr: str) -> None:
    assert _same_name(report, ibkr) is False
    assert _same_name(ibkr, report) is False  # the report side is never treated as cut


@pytest.mark.parametrize("ex_date", [dt.date(1989, 6, 5), dt.date(1990, 1, 2), dt.date(2100, 1, 4)])
def test_a_split_outside_the_calendar_fails_closed_with_a_clear_message(ex_date: dt.date) -> None:
    with pytest.raises(ValueError, match=rf"ex-date {ex_date}.*outside the XNYS calendar \(1990-01-02 to "):
        pull_side(dt.datetime(2026, 6, 6, tzinfo=UTC), ex_date)
    bar = make_bar("NYSE:X", "X", dt.date(2026, 6, 5), "1", "1", "1", "1", 1, "IBKR:TRADES",
                   dt.datetime(2026, 6, 6, tzinfo=UTC))
    early = make_bar("NYSE:X", "X", dt.date(1989, 1, 3), "1", "1", "1", "1", 1, "IBKR:TRADES",
                     dt.datetime(2026, 6, 6, tzinfo=UTC))
    split = CorporateAction("NYSE:X", "SPLIT", ex_date, "2", dt.datetime(1989, 1, 1, tzinfo=UTC))
    with pytest.raises(ValueError, match="outside the XNYS calendar"):
        adjusted_closes([early, bar], [split], dt.datetime(2026, 6, 6, tzinfo=UTC))


def test_a_corporate_action_and_the_stale_guard_refuse_naive_times() -> None:
    with pytest.raises(ValueError):
        CorporateAction("NYSE:X", "SPLIT", dt.date(2026, 6, 1), "2", dt.datetime(2026, 6, 1))
    eastern = dt.timezone(dt.timedelta(hours=-4))
    action = CorporateAction("NYSE:X", "SPLIT", dt.date(2026, 6, 1), "2", dt.datetime(2026, 6, 1, 20, tzinfo=eastern))
    assert action.known_at == dt.datetime(2026, 6, 2, 0, tzinfo=UTC)
    report = bd.read(json.dumps(airo()).encode(), "r.json")
    with pytest.raises(ValueError):
        bd.is_stale(report, dt.datetime(2026, 10, 12))


def test_unmatched_names_are_always_logged(caplog: pytest.LogCaptureFixture) -> None:
    d = airo()
    d["instrument"].update(ticker="TLX", isin="DE000TLX1005", company_name="Talanx AG")
    reports = [bd.read(json.dumps(d).encode(), "r.json")]
    rows = [{"symbol": "TLX", "status": "US", "security_id": "NASDAQ:TLX", "ibkr_name": "TELIX PHARMACEUTICALS LTD"}]
    with caplog.at_level("WARNING", logger="velocity.research.provider"):
        assert securities_from_universe(rows, reports) == {}
    assert "Talanx AG" in caplog.text and "TELIX" in caplog.text
