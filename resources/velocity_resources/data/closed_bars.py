"""Closed-bar snapshots: use only bars that had CLOSED when the data request started.

STATUS: PROVEN in V1 -> PORTED+TESTED (generalised from 5-minute crypto candles to any
fixed interval and to exchange-session bars such as daily equity bars)

PROVENANCE
    V1 path:   closed_candles.py (S150) and the freshness pre-checks of
               ox09_adaptive.assess (snapshot age, last-close age, identity)
    V1 commit: a454538f
    V1 tests:  tests/test_closed_candles.py (7 tests + 6 subtests, all passed on
               unchanged code before extraction)

THE CONTRACT (look-ahead protection)
    * ``as_of`` is the time the request STARTED. A bar is closed only if its end time is
      ``<= as_of``; a response that finishes after a boundary cannot retroactively close a
      bar. Unclosed (partial) bars are dropped, never padded.
    * A bar that STARTS after ``as_of`` makes the whole response invalid (a clock or feed
      fault), as do duplicates, misalignment, non-finite values and impossible OHLCV.
    * Rows are sorted by start time before the most recent ``limit`` closed bars are kept;
      gaps are never filled and duplicates are never silently dropped.
    * The snapshot is immutable (frozen dataclasses, tuple of bars) and carries a SHA-256
      of its semantic content; ``validate_snapshot`` re-derives it, so a tampered snapshot
      or one relabelled to another symbol fails closed.
    * ``snapshot_usable`` answers "may a decision use this now?": identity, snapshot age
      and last-close age, each failing with a named reason. Unavailable input never grants
      permission.

BAR KINDS
    * Fixed interval (``interval_s=300``, ``3600`` ...): ``end_ts = start_ts + interval_s``,
      starts must align to the interval and, by default, be contiguous (V1 behaviour).
    * Session bars (``interval_s=None``), e.g. daily bars: each row carries its own
      ``end_ts`` (for a US daily bar typically the 16:00 America/New_York close). Weekends
      and holidays are allowed gaps. Pass ``session_starts`` (the exchange calendar's
      session open times) to make a MISSING session an error.

CHANGES MADE IN EXTRACTION
    * Interval, limits and symbol are parameters (V1 hard-coded 300 s, 512 bars and the
      KuCoin row order ``[ts, open, close, high, low, volume, turnover]``). Rows are now
      plain OHLCV: ``(start_ts, open, high, low, close, volume[, end_ts])`` or a mapping
      with those keys (the V1 row-order adapter lives only in the ported tests).
    * Bars carry ``end_ts``; the digest covers it (digests are not comparable with V1's).
    * Boolean timestamps are rejected (V1 accepted ``True`` as 1).
    * ``snapshot_usable`` ports V1's ``ox09_adaptive.assess`` pre-checks as a standalone
      function with explicit budgets (V1: 120 s snapshot age, 390 s close age).

KNOWN LIMITATIONS
    * Timestamps are integer epoch seconds. Convert exchange-local session times to epoch
      with a real calendar (zoneinfo + exchange holidays) before calling.
    * Session mode checks non-overlap and (optionally) calendar completeness, not that each
      bar is exactly one session long.
"""
from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any, Iterable, Mapping, Optional, Sequence, Tuple

__all__ = [
    "ClosedBar",
    "ClosedBarSnapshot",
    "build_snapshot",
    "validate_snapshot",
    "snapshot_usable",
    "MAX_PRICE",
    "MAX_VOLUME",
]

MAX_PRICE = Decimal("1e18")
MAX_VOLUME = Decimal("1e30")
DEFAULT_MAX_ROWS = 20000
DEFAULT_MAX_BARS = 10000


@dataclass(frozen=True)
class ClosedBar:
    start_ts: int
    end_ts: int
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: Decimal


@dataclass(frozen=True)
class ClosedBarSnapshot:
    symbol: str
    interval_s: Optional[int]
    as_of: float
    bars: Tuple[ClosedBar, ...]
    input_sha256: str


def _digest(symbol: str, interval_s: Optional[int], bars: Sequence[ClosedBar]) -> str:
    # Semantic input identity; acquisition time is reported separately (as in V1).
    payload = [symbol, interval_s, [[b.start_ts, b.end_ts, str(b.open), str(b.high),
                                     str(b.low), str(b.close), str(b.volume)] for b in bars]]
    return hashlib.sha256(json.dumps(payload, separators=(",", ":")).encode()).hexdigest()


def _int_ts(value: Any, code: str) -> int:
    if isinstance(value, bool):
        raise ValueError(code)
    try:
        stamp = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ValueError(code) from exc
    if not stamp.is_finite() or stamp != stamp.to_integral_value():
        raise ValueError(code)
    ts = int(stamp)
    if ts <= 0:
        raise ValueError(code)
    return ts


def _dec(value: Any) -> Decimal:
    if isinstance(value, bool):
        raise ValueError("bar_value_invalid")
    try:
        d = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ValueError("bar_value_invalid") from exc
    if not d.is_finite():
        raise ValueError("bar_value_invalid")
    return d


def _check_interval(interval_s: Optional[int]) -> None:
    if interval_s is not None and (isinstance(interval_s, bool) or not isinstance(interval_s, int)
                                   or interval_s <= 0):
        raise ValueError("interval_invalid")


def _unpack(row: Any) -> Tuple[Any, Any, Any, Any, Any, Any, Any]:
    if isinstance(row, Mapping):
        try:
            return (row["start_ts"], row["open"], row["high"], row["low"], row["close"],
                    row["volume"], row.get("end_ts"))
        except KeyError as exc:
            raise ValueError("bar_row_invalid") from exc
    if isinstance(row, (list, tuple)) and len(row) in (6, 7):
        return (row[0], row[1], row[2], row[3], row[4], row[5], row[6] if len(row) == 7 else None)
    raise ValueError("bar_row_invalid")


def validate_snapshot(snapshot: ClosedBarSnapshot, *, require_contiguous: Optional[bool] = None,
                      session_starts: Optional[Iterable[int]] = None,
                      max_bars: int = DEFAULT_MAX_BARS) -> None:
    """Raise ``ValueError(<reason>)`` unless the snapshot satisfies the whole contract.

    ``require_contiguous`` defaults to True for fixed-interval snapshots and is ignored
    for session snapshots, which use ``session_starts`` for completeness instead.
    """
    if not isinstance(snapshot, ClosedBarSnapshot) or not isinstance(snapshot.symbol, str) or not snapshot.symbol:
        raise ValueError("snapshot_contract_invalid")
    _check_interval(snapshot.interval_s)
    as_of = snapshot.as_of
    if isinstance(as_of, bool) or not isinstance(as_of, (int, float)) or not math.isfinite(as_of) or as_of <= 0:
        raise ValueError("snapshot_contract_invalid")
    if not isinstance(snapshot.bars, tuple) or not 1 <= len(snapshot.bars) <= max_bars:
        raise ValueError("snapshot_contract_invalid")
    interval = snapshot.interval_s
    contiguous = (interval is not None) if require_contiguous is None else bool(require_contiguous)
    calendar = sorted(set(session_starts)) if session_starts is not None else None
    prior: Optional[ClosedBar] = None
    for b in snapshot.bars:
        if (not isinstance(b, ClosedBar) or type(b.start_ts) is not int or type(b.end_ts) is not int
                or b.start_ts <= 0 or b.end_ts <= b.start_ts or b.end_ts > as_of):
            raise ValueError("bar_timestamp_invalid")
        if interval is not None and (b.start_ts % interval or b.end_ts != b.start_ts + interval):
            raise ValueError("bar_timestamp_invalid")
        if prior is not None:
            if b.start_ts <= prior.start_ts or b.start_ts < prior.end_ts:
                raise ValueError("bar_gap_or_duplicate")
            if interval is not None and contiguous and b.start_ts - prior.start_ts != interval:
                raise ValueError("bar_gap_or_duplicate")
        values = (b.open, b.high, b.low, b.close, b.volume)
        if any(not isinstance(v, Decimal) or not v.is_finite() for v in values):
            raise ValueError("bar_value_invalid")
        if not (0 < b.low <= min(b.open, b.close) <= max(b.open, b.close) <= b.high <= MAX_PRICE
                and 0 <= b.volume <= MAX_VOLUME):
            raise ValueError("bar_ohlcv_invalid")
        prior = b
    if calendar is not None:
        _check_calendar(snapshot.bars, calendar)
    if snapshot.input_sha256 != _digest(snapshot.symbol, interval, snapshot.bars):
        raise ValueError("snapshot_digest_mismatch")


def _check_calendar(bars: Sequence[ClosedBar], calendar: Sequence[int]) -> None:
    import bisect

    known = set(calendar)
    for b in bars:
        if b.start_ts not in known:
            raise ValueError("bar_not_in_session_calendar")
    for a, b in zip(bars, bars[1:]):
        lo = bisect.bisect_right(calendar, a.start_ts)
        hi = bisect.bisect_left(calendar, b.start_ts)
        if hi > lo:
            raise ValueError("missing_session")


def build_snapshot(rows: Sequence[Any], symbol: str, *, as_of: float, limit: int,
                   interval_s: Optional[int] = None, require_contiguous: Optional[bool] = None,
                   session_starts: Optional[Iterable[int]] = None,
                   max_rows: int = DEFAULT_MAX_ROWS, max_bars: int = DEFAULT_MAX_BARS) -> ClosedBarSnapshot:
    """Build a validated snapshot of the most recent ``limit`` bars closed by ``as_of``.

    ``rows``: ``(start_ts, open, high, low, close, volume[, end_ts])`` tuples/lists or
    mappings with those keys. With ``interval_s`` set, ``end_ts`` may be omitted.
    """
    _check_interval(interval_s)
    if (not isinstance(rows, (list, tuple)) or not 1 <= len(rows) <= max_rows
            or isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= max_bars
            or not isinstance(symbol, str) or not symbol
            or isinstance(as_of, bool) or not isinstance(as_of, (int, float))
            or not math.isfinite(as_of) or as_of <= 0):
        raise ValueError("bar_response_invalid")
    bars, seen = [], set()
    for row in rows:
        start_raw, o, h, lo, c, v, end_raw = _unpack(row)
        start = _int_ts(start_raw, "bar_timestamp_invalid")
        if start in seen or start > as_of:
            raise ValueError("bar_timestamp_invalid")
        if interval_s is not None and start % interval_s:
            raise ValueError("bar_timestamp_invalid")
        seen.add(start)
        if end_raw is None:
            if interval_s is None:
                raise ValueError("bar_end_required_for_session_bars")
            end = start + interval_s
        else:
            end = _int_ts(end_raw, "bar_timestamp_invalid")
            if end <= start or (interval_s is not None and end != start + interval_s):
                raise ValueError("bar_timestamp_invalid")
        if end <= as_of:
            bars.append(ClosedBar(start, end, _dec(o), _dec(h), _dec(lo), _dec(c), _dec(v)))
    kept = tuple(sorted(bars, key=lambda b: b.start_ts)[-limit:])
    snapshot = ClosedBarSnapshot(symbol, interval_s, as_of, kept, _digest(symbol, interval_s, kept))
    validate_snapshot(snapshot, require_contiguous=require_contiguous, session_starts=session_starts,
                      max_bars=max_bars)
    return snapshot


def snapshot_usable(snapshot: Optional[ClosedBarSnapshot], *, symbol: str, now: float,
                    max_snapshot_age_s: float, max_close_age_s: float,
                    **validate_kwargs: Any) -> Tuple[bool, str]:
    """``(True, "ok")`` only if the snapshot is valid, for ``symbol``, fetched at most
    ``max_snapshot_age_s`` ago and its last bar closed at most ``max_close_age_s`` ago.
    Future timestamps never pass. Reasons: input_unavailable, input_invalid,
    input_identity_invalid, snapshot_stale_or_future, closed_bar_stale_or_future.

    For daily bars choose ``max_close_age_s`` to cover weekends and holidays (for example
    four calendar days) or, better, compare against the calendar's previous session.
    """
    if snapshot is None:
        return False, "input_unavailable"
    try:
        validate_snapshot(snapshot, **validate_kwargs)
    except (ValueError, TypeError):
        return False, "input_invalid"
    if isinstance(now, bool) or not isinstance(now, (int, float)) or not math.isfinite(now) or snapshot.symbol != symbol:
        return False, "input_identity_invalid"
    age = now - snapshot.as_of
    if not 0 <= age <= max_snapshot_age_s:
        return False, "snapshot_stale_or_future"
    close_age = now - snapshot.bars[-1].end_ts
    if not 0 <= close_age <= max_close_age_s:
        return False, "closed_bar_stale_or_future"
    return True, "ok"
