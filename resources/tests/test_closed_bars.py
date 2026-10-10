"""Tests for velocity_resources.data.closed_bars.

Ported from V1 tests/test_closed_candles.py (commit a454538f): closure, continuity,
tamper and freshness semantics on 5-minute bars, through the V1 KuCoin row order.
V1's client-adapter test is not ported (the KuCoin client is not extracted).
New: daily session bars with weekends, holidays, a session calendar and partial days.
"""
from __future__ import annotations

import dataclasses
from dataclasses import replace
from datetime import date, datetime, time, timedelta
from decimal import Decimal as D
from zoneinfo import ZoneInfo

import pytest

from velocity_resources.data.closed_bars import (
    ClosedBarSnapshot,
    build_snapshot,
    snapshot_usable,
    validate_snapshot,
)

NOW = 1788824700  # a 300 s boundary
V1_BUDGETS = dict(max_snapshot_age_s=120, max_close_age_s=390)  # V1 ox09 DEFAULT_POLICY


def from_kucoin_rows(rows):
    """V1 fixture adapter: KuCoin [ts, open, close, high, low, volume, turnover] -> OHLCV."""
    out = []
    for row in rows:
        if not isinstance(row, (list, tuple)) or len(row) != 7:
            raise ValueError("candle_row_invalid")
        out.append((row[0], row[1], row[3], row[4], row[2], row[5]))
    return out


def kucoin_rows(n=100):
    """V1 fixture: KuCoin order [ts, open, close, high, low, volume, turnover]."""
    return [[str(NOW - i * 300), "100", "100", "101", "99", "3", "300"] for i in range(n)]


def snap(rows, **kw):
    kw.setdefault("limit", 220)
    return build_snapshot(from_kucoin_rows(rows), "ETH-USDT", interval_s=300, **kw)


# ---------------------------------------------------------------- V1 ports (5-minute bars)


def test_v1_short_response_excludes_partial_even_at_boundary():
    s = snap(kucoin_rows(3), as_of=NOW + 1)
    assert len(s.bars) == 2
    assert s.bars[-1].start_ts == NOW - 300


def test_v1_request_start_not_response_end_controls_closure():
    s = snap(kucoin_rows(), as_of=NOW + 299)
    assert s.bars[-1].start_ts == NOW - 300


def test_v1_order_is_normalized_and_snapshot_immutable():
    a = snap(kucoin_rows(), as_of=NOW, limit=80)
    b = snap(list(reversed(kucoin_rows())), as_of=NOW, limit=80)
    assert a == b
    with pytest.raises(dataclasses.FrozenInstanceError):
        a.symbol = "WRONG"  # type: ignore[misc]
    with pytest.raises(dataclasses.FrozenInstanceError):
        a.bars[0].close = D(1)  # type: ignore[misc]


def _variants():
    out = [kucoin_rows() + [kucoin_rows()[1]], kucoin_rows()[:4] + kucoin_rows()[5:]]
    for index, value in [(0, str(NOW - 301)), (2, "NaN"), (3, "98"), (5, "-1")]:
        r = kucoin_rows()
        r[1][index] = value
        out.append(r)
    return out


@pytest.mark.parametrize("rows", _variants(), ids=["duplicate", "gap", "misaligned", "nan_close",
                                                    "high_below_open", "negative_volume"])
def test_v1_duplicate_gap_misalignment_and_bad_ohlc_rejected(rows):
    with pytest.raises(ValueError):
        snap(rows, as_of=NOW)


def test_v1_tamper_and_stale_inputs_cannot_grant_relief():
    s = snap(kucoin_rows(), as_of=NOW)
    for changed in [replace(s, input_sha256="0" * 64), replace(s, symbol="BTC-USDT")]:
        ok, reason = snapshot_usable(changed, symbol="ETH-USDT", now=NOW, **V1_BUDGETS)
        assert not ok and reason in ("input_invalid", "input_identity_invalid")
    for now in (NOW - 1, NOW + 121):
        assert snapshot_usable(s, symbol="ETH-USDT", now=now, **V1_BUDGETS) == (False, "snapshot_stale_or_future")
    stale = snap(kucoin_rows()[3:], as_of=NOW)
    assert snapshot_usable(stale, symbol="ETH-USDT", now=NOW, **V1_BUDGETS) == (False, "closed_bar_stale_or_future")


def test_v1_snapshot_fetched_before_boundary_stays_closed():
    s = snap(kucoin_rows(), as_of=NOW)
    validate_snapshot(s)
    assert snapshot_usable(s, symbol="ETH-USDT", now=NOW + 30, **V1_BUDGETS) == (True, "ok")


# ---------------------------------------------------------------- generic contract


def test_digest_mismatch_names_its_reason():
    s = snap(kucoin_rows(), as_of=NOW)
    with pytest.raises(ValueError, match="snapshot_digest_mismatch"):
        validate_snapshot(replace(s, input_sha256="0" * 64))
    with pytest.raises(ValueError, match="snapshot_digest_mismatch"):
        validate_snapshot(replace(s, symbol="BTC-USDT"))


def test_future_bar_rejects_the_whole_response():
    rows = from_kucoin_rows(kucoin_rows(5))
    rows.append((NOW + 600, "100", "101", "99", "100", "1"))
    with pytest.raises(ValueError, match="bar_timestamp_invalid"):
        build_snapshot(rows, "X", as_of=NOW, limit=10, interval_s=300)


def test_limit_keeps_the_most_recent_closed_bars():
    s = snap(kucoin_rows(50), as_of=NOW + 300, limit=10)
    assert len(s.bars) == 10 and s.bars[-1].start_ts == NOW and s.bars[0].start_ts == NOW - 9 * 300


@pytest.mark.parametrize("ts", [True, 1.5, "abc", float("nan"), 0, -300])
def test_bad_timestamps_rejected(ts):
    with pytest.raises(ValueError):
        build_snapshot([(ts, 1, 2, 1, 1, 1)], "X", as_of=NOW, limit=1, interval_s=300)


def test_mapping_rows_and_explicit_end_must_match_interval():
    row = dict(start_ts=NOW - 300, open="10", high="11", low="9", close="10", volume="5")
    s = build_snapshot([row], "X", as_of=NOW, limit=1, interval_s=300)
    assert s.bars[0].end_ts == NOW
    with pytest.raises(ValueError):
        build_snapshot([dict(row, end_ts=NOW + 1)], "X", as_of=NOW + 1, limit=1, interval_s=300)
    with pytest.raises(ValueError, match="bar_row_invalid"):
        build_snapshot([{"start_ts": NOW - 300}], "X", as_of=NOW, limit=1, interval_s=300)


def test_all_partial_response_is_invalid_not_empty():
    with pytest.raises(ValueError, match="snapshot_contract_invalid"):
        build_snapshot([(NOW, 1, 1, 1, 1, 1)], "X", as_of=NOW + 1, limit=5, interval_s=300)


def test_snapshot_usable_none_and_bad_clock():
    s = snap(kucoin_rows(), as_of=NOW)
    assert snapshot_usable(None, symbol="X", now=NOW, **V1_BUDGETS) == (False, "input_unavailable")
    assert snapshot_usable(s, symbol="ETH-USDT", now=float("nan"), **V1_BUDGETS) == (False, "input_identity_invalid")


# ---------------------------------------------------------------- daily session bars

NY = ZoneInfo("America/New_York")


def _session(d: date):
    start = int(datetime.combine(d, time(9, 30), NY).timestamp())
    end = int(datetime.combine(d, time(16, 0), NY).timestamp())
    return start, end


def _weekdays(first: date, n: int, skip=()):
    out, d = [], first
    while len(out) < n:
        if d.weekday() < 5 and d not in skip:
            out.append(d)
        d += timedelta(days=1)
    return out


HOLIDAY = date(2026, 11, 26)  # US Thanksgiving: NYSE closed
DAYS = _weekdays(date(2026, 11, 16), 10, skip=(HOLIDAY,))
CALENDAR = [_session(d)[0] for d in DAYS]


def daily_rows(days=DAYS):
    rows = []
    for i, d in enumerate(days):
        s, e = _session(d)
        rows.append((s, 100 + i, 102 + i, 99 + i, 101 + i, 1_000_000, e))
    return rows


def test_daily_bars_allow_weekends_and_holidays():
    as_of = _session(DAYS[-1])[1] + 60
    s = build_snapshot(daily_rows(), "AAPL", as_of=as_of, limit=250, session_starts=CALENDAR)
    assert s.interval_s is None and len(s.bars) == 10
    assert [b.close for b in s.bars][:2] == [D(101), D(102)]


def test_todays_daily_bar_is_excluded_until_the_close():
    last_start, last_end = _session(DAYS[-1])
    before = build_snapshot(daily_rows(), "AAPL", as_of=last_end - 60, limit=250)
    assert before.bars[-1].start_ts == _session(DAYS[-2])[0]
    at_close = build_snapshot(daily_rows(), "AAPL", as_of=last_end, limit=250)
    assert at_close.bars[-1].start_ts == last_start


def test_missing_session_is_detected_with_a_calendar():
    rows = daily_rows()
    del rows[4]  # a trading day the feed dropped
    as_of = _session(DAYS[-1])[1]
    build_snapshot(rows, "AAPL", as_of=as_of, limit=250)  # no calendar: gaps are allowed
    with pytest.raises(ValueError, match="missing_session"):
        build_snapshot(rows, "AAPL", as_of=as_of, limit=250, session_starts=CALENDAR)


def test_bar_outside_the_calendar_is_rejected():
    rows = daily_rows()
    s, e = _session(HOLIDAY)
    rows.append((s, 1, 1, 1, 1, 1, e))
    with pytest.raises(ValueError, match="bar_not_in_session_calendar"):
        build_snapshot(rows, "AAPL", as_of=_session(DAYS[-1])[1], limit=250, session_starts=CALENDAR)


def test_session_bars_need_an_end_and_must_not_overlap():
    with pytest.raises(ValueError, match="bar_end_required_for_session_bars"):
        build_snapshot([(CALENDAR[0], 1, 1, 1, 1, 1)], "AAPL", as_of=CALENDAR[-1], limit=5)
    s0, e0 = _session(DAYS[0])
    overlapping = [(s0, 1, 1, 1, 1, 1, e0), (s0 + 3600, 1, 1, 1, 1, 1, e0 + 3600)]
    with pytest.raises(ValueError, match="bar_gap_or_duplicate"):
        build_snapshot(overlapping, "AAPL", as_of=e0 + 7200, limit=5)


def test_daily_snapshot_usable_with_weekend_budget():
    as_of = _session(DAYS[-1])[1] + 60
    s = build_snapshot(daily_rows(), "AAPL", as_of=as_of, limit=250)
    four_days = 4 * 86400
    assert snapshot_usable(s, symbol="AAPL", now=as_of + 30, max_snapshot_age_s=300,
                           max_close_age_s=four_days) == (True, "ok")
    assert snapshot_usable(s, symbol="AAPL", now=as_of + 5 * 86400, max_snapshot_age_s=10 * 86400,
                           max_close_age_s=four_days) == (False, "closed_bar_stale_or_future")


def test_validate_rejects_a_snapshot_whose_bar_closes_after_as_of():
    s = build_snapshot(daily_rows(), "AAPL", as_of=_session(DAYS[-1])[1], limit=250)
    moved = ClosedBarSnapshot(s.symbol, s.interval_s, s.bars[-1].end_ts - 1, s.bars, s.input_sha256)
    with pytest.raises(ValueError, match="bar_timestamp_invalid"):
        validate_snapshot(moved)
