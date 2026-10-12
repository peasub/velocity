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
