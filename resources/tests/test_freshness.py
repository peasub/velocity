"""Tests for velocity_resources.data.freshness.

Ported from V1 tests/test_orch_cache_freshness.py (commit a454538f): the cache_freshness
assertions of all three relevant tests. Consumer assertions (V1 ORCH) are not ported.
"""
from __future__ import annotations

from decimal import Decimal

import pytest

from velocity_resources.data.freshness import cache_freshness, timestamp_freshness


def test_v1_existing_boundary_and_numeric_timestamp_compatibility():
    for ts, expected in ((1000, True), ("910", True), (909.99, False)):
        assert cache_freshness({"ts": ts}, 1000, 90)[1] is expected


@pytest.mark.parametrize(
    "value", [None, "", True, False, 0, -1, "bad", float("nan"), float("inf"), float("-inf"), 1000.001, 1e30]
)
def test_v1_bad_future_missing_and_nonfinite_timestamps_are_unavailable(value):
    assert cache_freshness({"ts": value}, 1000, 90) == (None, False)


@pytest.mark.parametrize("value", [None, True, "bad", -1, float("nan"), float("inf")])
def test_v1_bad_clock_or_budget_cannot_validate_cache(value):
    assert cache_freshness({"ts": 1000}, value, 90)[1] is False
    assert cache_freshness({"ts": 1000}, 1000, value)[1] is False


def test_age_is_reported_and_boundary_is_inclusive():
    assert cache_freshness({"ts": 910}, 1000, 90) == (90.0, True)
    assert cache_freshness({"ts": 909}, 1000, 90) == (91.0, False)
    assert cache_freshness({"ts": 1000}, 1000, 0) == (0.0, True)


def test_non_mapping_cache_and_missing_key():
    assert cache_freshness(None, 1000, 90) == (None, False)
    assert cache_freshness([("ts", 1000)], 1000, 90) == (None, False)
    assert cache_freshness({}, 1000, 90) == (None, False)


def test_timestamp_freshness_accepts_decimal_and_rejects_overflow():
    assert timestamp_freshness(Decimal("950.5"), 1000, 90) == (49.5, True)
    assert timestamp_freshness(10 ** 400, 1000, 90) == (None, False)  # float overflow
