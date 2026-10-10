"""Timestamp freshness: unknown, non-finite and FUTURE timestamps confer no authority.

STATUS: PROVEN in V1 -> PORTED+TESTED

PROVENANCE
    V1 path:   sidecar/cache_freshness.py (S164, "shared local-producer timestamp contract")
    V1 commit: a454538f
    V1 tests:  tests/test_orch_cache_freshness.py (5 tests + 12 subtests, all passed on
               unchanged code before extraction). The cache_freshness assertions are
               ported; assertions about V1 consumers (ORCH mode selection, exit context)
               are not, because those consumers are not extracted.

WHAT IT DOES
    ``cache_freshness(cache, now, max_age_s)`` reads ``cache["ts"]`` (epoch seconds) and
    returns ``(age_seconds, is_fresh)``. Anything doubtful returns ``(None, False)``:
    a missing/None/empty/boolean/non-numeric timestamp, NaN or infinity, a timestamp,
    clock or budget <= 0 (budget < 0), or a timestamp in the future (negative age). A
    bad clock or a bad budget can never validate a cache. ``fresh`` is ``age <= budget``
    (inclusive). Callers keep their own budgets and their own stale-input behaviour.

CHANGES MADE IN EXTRACTION
    * Added ``timestamp_freshness(ts, now, max_age_s)`` for a bare timestamp (the same
      rules; ``cache_freshness`` now delegates to it).
    * Type hints. Behaviour unchanged.

KNOWN LIMITATIONS
    * No clock-skew tolerance: a producer whose clock runs ahead of the consumer's reads
      as "future" and is refused. That is intentional (fail closed); fix the clocks.
    * Numeric strings are accepted (``"910"``), as in V1.
"""
from __future__ import annotations

import math
from typing import Any, Mapping, Optional, Tuple

__all__ = ["timestamp_freshness", "cache_freshness"]


def timestamp_freshness(ts: Any, now: Any, max_age_s: Any) -> Tuple[Optional[float], bool]:
    """Return ``(age_seconds, fresh)``; ``(None, False)`` for any unusable input."""
    try:
        values = (ts, now, max_age_s)
        if any(isinstance(value, bool) for value in values):
            return None, False
        stamp, current, budget = (float(value) for value in values)
        if not all(math.isfinite(value) for value in (stamp, current, budget)):
            return None, False
        if stamp <= 0 or current <= 0 or budget < 0:
            return None, False
        age = current - stamp
        if age < 0:
            return None, False
        return age, age <= budget
    except (TypeError, ValueError, OverflowError):
        return None, False


def cache_freshness(cache: Any, now: Any, max_age_s: Any) -> Tuple[Optional[float], bool]:
    """Freshness of ``cache["ts"]``; a non-mapping cache is unusable."""
    if not isinstance(cache, Mapping):
        return None, False
    return timestamp_freshness(cache.get("ts"), now, max_age_s)
