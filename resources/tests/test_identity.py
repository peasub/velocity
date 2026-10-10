"""Tests for velocity_resources.identity (ids, allocator, opportunity_windows).

Ported from V1 (commit a454538f): tests/test_opportunity_identity.py (11 of 12 tests; the
12th exercised V1's trade-to-opportunity matcher, not extracted) and the identity-contract
parts of tests/test_trade_identity.py. V1 used America/Los_Angeles; the ports pass it
explicitly. New: allocator persistence/idempotency, namespace validation, multi-symbol
windows, New York market days.
"""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from velocity_resources.identity import (
    DaySequenceAllocator,
    SequenceAllocator,
    build_opportunity_identity_registry,
    canonicalize_opportunity_rows,
    format_day_id,
    format_sequence_id,
    normalize_day,
    opportunity_identity_issues,
    parse_day_id,
    parse_sequence_id,
    short_day_id,
    short_sequence_id,
    valid_namespace,
)

NAMESPACE = "kucoin_bot_V8.22"
PT = "America/Los_Angeles"
NY = "America/New_York"


def _row(annotation_id, start, end, side="buy", *, opportunity_id="", timeframe_min="15",
         legacy_opportunity_id="", symbol=None):
    row = {"annotation_id": annotation_id, "opportunity_id": opportunity_id, "start_iso": start,
           "end_iso": end, "expected_side": side, "expected_move_bps": "80",
           "actual_bot_action": "missed_opportunity", "timeframe_min": timeframe_min,
           "legacy_opportunity_id": legacy_opportunity_id}
    if symbol is not None:
        row["symbol"] = symbol
    return row


def _by_annotation(rows):
    return {str(row["annotation_id"]): row for row in rows}


def canon(rows, **kw):
    return canonicalize_opportunity_rows(rows, NAMESPACE, tz=kw.pop("tz", PT), **kw)


# ---------------------------------------------------------------- sequence ids (V1 trade ids)


def test_v1_trade_identity_format_contract():
    assert format_sequence_id("kucoin_bot_TEST", 3) == "kucoin_bot_TEST-T003"
    assert parse_sequence_id("kucoin_bot_TEST-T003", "kucoin_bot_TEST") == 3
    assert short_sequence_id("kucoin_bot_TEST-T003") == "T003"


def test_sequence_id_edges():
    assert format_sequence_id("ns", 0) == "" and format_sequence_id("", 1) == ""
    assert format_sequence_id("ns", True) == ""          # bool is not a sequence
    assert format_sequence_id(" ns ", 7) == "ns-T007"    # V1 strips the namespace
    assert format_sequence_id("ns", 1234) == "ns-T1234"
    assert parse_sequence_id("ns-T01") is None           # fewer than 3 digits
    assert parse_sequence_id("ns-T000") is None
    assert parse_sequence_id("ns-T005", "other") is None
    assert parse_sequence_id("a-T001-T002") == 2         # greedy namespace "a-T001"
    assert short_sequence_id("not an id") == "not an id"
    assert format_sequence_id("velocity", 12, prefix="D", width=5) == "velocity-D00012"
    assert parse_sequence_id("velocity-D00012", prefix="D", width=5) == 12


@pytest.mark.parametrize("ns", ["bad ns", "line\nbreak", "-leading", "semi;colon", ""])
def test_unsafe_namespaces_are_refused(ns):
    # V1 formatted any non-empty text, so "line\nbreak" produced an unparseable id.
    assert not valid_namespace(ns)
    assert format_sequence_id(ns, 1) == ""


def test_prefix_must_be_letters():
    with pytest.raises(ValueError):
        format_sequence_id("ns", 1, prefix="T-")


# ---------------------------------------------------------------- day ids (V1 opportunity ids)


def test_v1_format_parse_and_short_code_contract():
    assert normalize_day("20260712", tz=PT) == "20260712"
    opportunity_id = format_day_id(NAMESPACE, "2026-07-12T14:06:00-07:00", 2, tz=PT)
    assert opportunity_id == "kucoin_bot_V8.22-20260712-O002"
    assert parse_day_id(opportunity_id) == ("20260712", 2)
    assert parse_day_id(opportunity_id, NAMESPACE) == ("20260712", 2)
    assert parse_day_id(opportunity_id, "kucoin_bot_V8.21") is None
    assert short_day_id(opportunity_id) == "20260712-O002"
    assert format_day_id(NAMESPACE, "2026-07-12", 0, tz=PT) == ""
    assert parse_day_id("20260712-O002", NAMESPACE) is None


def test_v1_local_day_is_used_for_utc_link_epoch():
    utc_dt = datetime(2026, 7, 13, 6, 30, tzinfo=timezone.utc)  # 23:30 on the 12th in Pacific
    link_epoch = utc_dt.timestamp()
    assert normalize_day(utc_dt, tz=PT) == "20260712"
    assert normalize_day(link_epoch, tz=PT) == "20260712"
    assert normalize_day(str(link_epoch), tz=PT) == "20260712"
    assert normalize_day("2026-07-13T06:30:00Z", tz=PT) == "20260712"
    assert format_day_id(NAMESPACE, link_epoch, 4, tz=PT).endswith("-20260712-O004")


def test_new_york_market_day():
    # 2026-10-09 01:30 UTC is still 2026-10-08 in New York.
    assert normalize_day("2026-10-09T01:30:00Z", tz=NY) == "20261008"
    assert normalize_day("2026-10-09T01:30:00", tz=NY) == "20261009"   # naive = market-local
    assert normalize_day("2026-02-30", tz=NY) == ""
    assert normalize_day("20261341", tz=NY) == ""
    assert normalize_day(True, tz=NY) == "" and normalize_day(None, tz=NY) == ""
    assert parse_day_id("ns-20260230-O001") is None                      # impossible date


# ---------------------------------------------------------------- windows (V1 ports)


def test_v1_timezone_less_miner_iso_is_explicitly_local():
    rows = canon([_row("local_market_time", "2026-07-12T23:30:00", "2026-07-12T23:45:00")])
    assert rows[0]["opportunity_code"] == "20260712-O001"


def test_v1_rerun_keeps_existing_ids_stable():
    source = [
        _row("wave_60m", "2026-07-12T10:00:00-07:00", "2026-07-12T11:00:00-07:00", timeframe_min="60"),
        _row("wave_15m", "2026-07-12T10:05:00-07:00", "2026-07-12T10:20:00-07:00", timeframe_min="15"),
    ]
    first = canon(source)
    second = canon(list(reversed(first)))
    first_ids = {a: str(r["opportunity_id"]) for a, r in _by_annotation(first).items()}
    second_ids = {a: str(r["opportunity_id"]) for a, r in _by_annotation(second).items()}
    assert second_ids == first_ids
    assert len(set(first_ids.values())) == 1


def test_v1_late_discovered_earlier_wave_gets_next_serial():
    initial = canon([_row("known_later_wave", "2026-07-12T12:00:00-07:00", "2026-07-12T12:15:00-07:00")])
    assert initial[0]["opportunity_code"] == "20260712-O001"
    refreshed = canon(initial + [_row("late_discovered_earlier_wave", "2026-07-12T08:00:00-07:00",
                                      "2026-07-12T08:15:00-07:00")])
    indexed = _by_annotation(refreshed)
    assert indexed["known_later_wave"]["opportunity_code"] == "20260712-O001"
    assert indexed["late_discovered_earlier_wave"]["opportunity_code"] == "20260712-O002"


def test_v1_persisted_primary_legacy_alias_never_changes_on_rerun():
    initial = canon([_row("known_member", "2026-07-12T10:00:00-07:00", "2026-07-12T10:30:00-07:00")])
    primary = str(initial[0]["legacy_opportunity_id"])
    refreshed = canon([_row("earlier_member", "2026-07-12T09:55:00-07:00", "2026-07-12T10:10:00-07:00"), *initial])
    rerun = canon(list(reversed(refreshed)))
    assert {str(r["legacy_opportunity_id"]) for r in refreshed} == {primary}
    assert {str(r["legacy_opportunity_id"]) for r in rerun} == {primary}
    assert any(alias != primary for alias in str(rerun[0]["opportunity_aliases"]).split(";"))


def test_v1_overlapping_15m_and_60m_rows_share_one_wave_id():
    rows = canon([
        _row("buy_60m", "2026-07-12T09:55:00-07:00", "2026-07-12T10:55:00-07:00", timeframe_min="60"),
        _row("buy_15m", "2026-07-12T10:00:00-07:00", "2026-07-12T10:15:00-07:00", timeframe_min="15"),
    ])
    assert rows[0]["opportunity_id"] == rows[1]["opportunity_id"]
    assert rows[0]["opportunity_code"] == "20260712-O001"


def test_v1_different_side_or_disjoint_windows_get_distinct_ids():
    rows = canon([
        _row("buy_early", "2026-07-12T10:00:00-07:00", "2026-07-12T10:15:00-07:00", "buy"),
        _row("sell_same_time", "2026-07-12T10:00:00-07:00", "2026-07-12T10:15:00-07:00", "sell"),
        _row("buy_disjoint", "2026-07-12T12:00:00-07:00", "2026-07-12T12:15:00-07:00", "buy"),
    ])
    assert len({str(r["opportunity_id"]) for r in rows}) == 3


def test_v1_bridge_row_never_collapses_two_persisted_ids():
    first_id = format_day_id(NAMESPACE, "2026-07-12", 1, tz=PT)
    second_id = format_day_id(NAMESPACE, "2026-07-12", 2, tz=PT)
    rows = canon([
        _row("persisted_first", "2026-07-12T10:00:00-07:00", "2026-07-12T10:10:00-07:00", opportunity_id=first_id),
        _row("persisted_second", "2026-07-12T10:30:00-07:00", "2026-07-12T10:40:00-07:00", opportunity_id=second_id),
        _row("new_bridge", "2026-07-12T10:09:00-07:00", "2026-07-12T10:31:00-07:00"),
    ])
    indexed = _by_annotation(rows)
    assert indexed["persisted_first"]["opportunity_id"] == first_id
    assert indexed["persisted_second"]["opportunity_id"] == second_id
    assert {str(r["opportunity_id"]) for r in rows} == {first_id, second_id}


def test_v1_integrity_checker_flags_identity_corruption():
    first_id = format_day_id(NAMESPACE, "2026-07-12", 1, tz=PT)
    second_id = format_day_id(NAMESPACE, "2026-07-12", 2, tz=PT)
    third_id = format_day_id(NAMESPACE, "2026-07-12", 3, tz=PT)
    rows = [
        _row("invalid", "2026-07-12T08:00:00-07:00", "2026-07-12T08:15:00-07:00"),
        _row("wrong_day", "2026-07-13T08:00:00-07:00", "2026-07-13T08:15:00-07:00", opportunity_id=first_id),
        _row("shared_annotation", "2026-07-12T09:00:00-07:00", "2026-07-12T09:15:00-07:00", "buy",
             opportunity_id=second_id, legacy_opportunity_id="legacy_shared"),
        _row("same_id_wrong_side_far_away", "2026-07-12T12:00:00-07:00", "2026-07-12T12:15:00-07:00", "sell",
             opportunity_id=second_id),
        _row("shared_annotation", "2026-07-12T13:00:00-07:00", "2026-07-12T13:15:00-07:00", "sell",
             opportunity_id=third_id, legacy_opportunity_id="legacy_shared"),
    ]
    issues = opportunity_identity_issues(rows, NAMESPACE, tz=PT)
    for prefix in ("missing_or_invalid_id:", "date_mismatch:", "side_conflict:", "disjoint_lifecycle:",
                   "alias_collision:", "annotation_collision:"):
        assert any(issue.startswith(prefix) for issue in issues), prefix


def test_v1_integrity_checker_rejects_invalid_side_reversed_time_and_masked_date():
    opportunity_id = format_day_id(NAMESPACE, "2026-07-12", 1, tz=PT)
    invalid_side = _row("invalid_side", "2026-07-12T08:00:00-07:00", "2026-07-12T08:15:00-07:00", "hold",
                        opportunity_id=opportunity_id)
    reversed_time = _row("reversed", "2026-07-12T10:15:00-07:00", "2026-07-12T10:00:00-07:00",
                         opportunity_id=opportunity_id)
    masked_date = _row("masked_date", "2026-07-13T08:00:00-07:00", "2026-07-13T08:15:00-07:00",
                       opportunity_id=opportunity_id)
    masked_date["opportunity_day"] = "20260712"
    non_finite = _row("non_finite", "2026-07-12T11:00:00-07:00", "2026-07-12T11:15:00-07:00",
                      opportunity_id=opportunity_id)
    non_finite["start_iso"] = "nan"
    issues = opportunity_identity_issues([invalid_side, reversed_time, masked_date, non_finite], NAMESPACE, tz=PT)
    assert any(i.startswith("invalid_side:") for i in issues)
    assert any(i.startswith("reversed_lifecycle:") for i in issues)
    assert any(i.startswith("date_mismatch:") and ":start:20260713" in i for i in issues)
    assert any(i.startswith("missing_lifecycle:") for i in issues)


def test_canonical_rows_have_no_integrity_issues_and_registry_collapses_members():
    rows = canon([
        _row("buy_60m", "2026-07-12T10:00:00-07:00", "2026-07-12T11:00:00-07:00", timeframe_min="60"),
        _row("buy_15m", "2026-07-12T10:05:00-07:00", "2026-07-12T10:20:00-07:00", timeframe_min="15"),
        _row("sell_pm", "2026-07-12T14:00:00-07:00", "2026-07-12T14:15:00-07:00", "sell"),
    ])
    assert opportunity_identity_issues(rows, NAMESPACE, tz=PT) == []
    registry = build_opportunity_identity_registry(rows, NAMESPACE, tz=PT)
    assert [r["opportunity_code"] for r in registry] == ["20260712-O001", "20260712-O002"]
    assert registry[0]["annotation_ids"] == "buy_60m;buy_15m"
    assert registry[0]["legacy_opportunity_id"].startswith("opp_cluster_buy_")
    # the registry itself re-canonicalises to the same ids
    again = canon(registry)
    assert [r["opportunity_id"] for r in again] == [r["opportunity_id"] for r in registry]


# ---------------------------------------------------------------- windows (new: symbols, daily)


def test_symbols_never_share_a_window_and_aliases_do_not_collide():
    rows = canonicalize_opportunity_rows([
        _row("aapl", "2026-10-08T09:30:00", "2026-10-08T16:00:00", symbol="AAPL"),
        _row("msft", "2026-10-08T09:30:00", "2026-10-08T16:00:00", symbol="msft"),
    ], "velocity", tz=NY)
    assert rows[0]["opportunity_id"] != rows[1]["opportunity_id"]
    assert rows[0]["legacy_opportunity_id"].startswith("opp_cluster_AAPL_buy_")
    assert rows[1]["legacy_opportunity_id"].startswith("opp_cluster_MSFT_buy_")
    assert opportunity_identity_issues(rows, "velocity", tz=NY) == []


def test_daily_windows_with_a_wide_merge_gap():
    day = 86400
    rows = canonicalize_opportunity_rows([
        _row("d1", "2026-10-05T09:30:00", "2026-10-05T16:00:00", symbol="AAPL"),
        _row("d1b", "2026-10-05T12:00:00", "2026-10-05T16:00:00", symbol="AAPL"),
    ], "velocity", tz=NY, merge_gap_seconds=2 * day)
    assert rows[0]["opportunity_id"] == rows[1]["opportunity_id"] == "velocity-20261005-O001"


def test_symbol_conflict_is_flagged():
    oid = format_day_id("velocity", "2026-10-05", 1, tz=NY)
    rows = [_row("a", "2026-10-05T09:30:00", "2026-10-05T10:00:00", opportunity_id=oid, symbol="AAPL"),
            _row("b", "2026-10-05T09:35:00", "2026-10-05T10:00:00", opportunity_id=oid, symbol="MSFT")]
    assert any(i.startswith("symbol_conflict:") for i in opportunity_identity_issues(rows, "velocity", tz=NY))


def test_input_rows_are_not_mutated():
    src = [_row("x", "2026-07-12T10:00:00-07:00", "2026-07-12T10:15:00-07:00")]
    before = [dict(r) for r in src]
    canon(src)
    assert src == before


# ---------------------------------------------------------------- allocator


def test_v1_mixed_native_and_legacy_ids_advance_after_high_water():
    alloc = SequenceAllocator("kucoin_bot_TEST")
    alloc.observe(["kucoin_bot_TEST-T005", "other_ns-T099", "garbage"])
    assert alloc.high_water == 5
    assert alloc.assign("legacy-entry-at-30") == "kucoin_bot_TEST-T006"


def test_v1_identity_recovers_by_business_key_after_restart():
    alloc = SequenceAllocator("velocity")
    first = alloc.assign("order-1")
    assert alloc.assign("order-1") == first                       # idempotent
    restored = SequenceAllocator.from_state(alloc.to_state(), namespace="velocity")
    assert restored.assign("order-1") == first                    # same id after restart
    assert restored.assign("order-2") == "velocity-T002"           # never reuses


def test_ids_assigned_in_order_are_stable_under_later_filtering():
    alloc = SequenceAllocator("velocity")
    ids = [alloc.assign(f"entry-{t}") for t in (10, 100, 400)]
    assert ids == ["velocity-T001", "velocity-T002", "velocity-T003"]
    assert alloc.assign("entry-400") == "velocity-T003"


@pytest.mark.parametrize("mutate", [
    lambda s: s.update(schema="other"),
    lambda s: s.update(namespace="elsewhere"),
    lambda s: s.update(high_water=0),
    lambda s: s["assigned"].update({"dup": "velocity-T001"}),
    lambda s: s["assigned"].update({"bad": "velocity-T9"}),
    lambda s: s.update(high_water=True),
])
def test_allocator_state_fails_closed(mutate):
    alloc = SequenceAllocator("velocity")
    alloc.assign("a")
    alloc.assign("b")
    state = alloc.to_state()
    mutate(state)
    with pytest.raises(ValueError):
        SequenceAllocator.from_state(state, namespace="velocity")


def test_allocator_rejects_bad_keys_and_namespaces():
    with pytest.raises(ValueError):
        SequenceAllocator("bad ns")
    alloc = SequenceAllocator("velocity")
    for key in ("", "   ", None, 7):
        with pytest.raises(ValueError):
            alloc.assign(key)  # type: ignore[arg-type]


def test_day_allocator_per_day_sequences_and_conflicts():
    alloc = DaySequenceAllocator("velocity", tz=NY)
    a = alloc.assign("decision-a", "2026-10-08")
    b = alloc.assign("decision-b", "2026-10-08")
    c = alloc.assign("decision-c", "2026-10-09T10:00:00")
    assert (a, b, c) == ("velocity-20261008-D001", "velocity-20261008-D002", "velocity-20261009-D001")
    assert alloc.assign("decision-a", "20261008") == a
    with pytest.raises(ValueError):
        alloc.assign("decision-a", "2026-10-09")
    alloc.observe(["velocity-20261009-D007"])
    assert alloc.assign("decision-d", "2026-10-09") == "velocity-20261009-D008"
    restored = DaySequenceAllocator.from_state(alloc.to_state(), namespace="velocity")
    assert restored.assign("decision-b", "2026-10-08") == b
    assert restored.high_water("2026-10-09") == 8
    bad = alloc.to_state()
    bad["assigned"]["x"] = "velocity-20261010-D001"   # above that day's high-water (0)
    with pytest.raises(ValueError):
        DaySequenceAllocator.from_state(bad)
