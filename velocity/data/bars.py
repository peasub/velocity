"""Daily bars (`velocity.bar.v1`, docs/DATA_CONTRACTS.md §1). Money is Decimal, never float (ADR-007)."""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, replace
from decimal import Decimal, InvalidOperation

QUALITY = ("OK", "SUSPECT", "MISSING")
# The largest price the store's DECIMAL(18,6) columns hold. IBKR's split-adjusted history of a serial reverse-splitter
# can go far above it ($62 trillion seen on 2026-10-12, S08-P08): such a bar is flagged OUT_OF_RANGE and never stored.
PRICE_MAX = Decimal("999999999999.999999")


def to_decimal(value: object) -> Decimal:
    """Strict conversion: str, int or Decimal only. A float would carry binary rounding into money."""
    if isinstance(value, bool) or isinstance(value, float):
        raise TypeError(f"refusing {type(value).__name__} for a price; pass a string or Decimal")
    try:
        result = Decimal(str(value)) if not isinstance(value, Decimal) else value
    except InvalidOperation as exc:
        raise ValueError(f"not a number: {value!r}") from exc
    if not result.is_finite():
        raise ValueError(f"not a finite number: {value!r}")
    return result


def as_utc(t: dt.datetime, name: str = "time") -> dt.datetime:
    """``t`` in UTC; refuses a naive time (ADR-008). DuckDB and ``astimezone`` would read a naive time in the
    machine's local zone, so a vintage on a Toronto machine would admit data up to 4-5 hours too new
    (Juno's S05-P09 review, N1). Every interface that takes a point-in-time cut goes through here."""
    if t.tzinfo is None or t.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware (ADR-008): a naive time would be read in local time")
    return t.astimezone(dt.timezone.utc)


@dataclass(frozen=True)
class Bar:
    security_id: str
    symbol: str
    session: dt.date
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: int
    source: str
    known_at: dt.datetime
    quality: str = "OK"
    con_id: int | None = None  # IBKR contract id: stable across ticker and exchange changes (ADR-009)

    def __post_init__(self) -> None:
        if self.known_at.tzinfo is None:
            raise ValueError("known_at must be timezone-aware UTC (ADR-008)")
        if self.quality not in QUALITY:
            raise ValueError(f"quality must be one of {QUALITY}")

    def with_quality(self, quality: str) -> "Bar":
        return replace(self, quality=quality)


def make_bar(security_id: str, symbol: str, session: dt.date, o: object, h: object, l: object, c: object,
             volume: int, source: str, known_at: dt.datetime, con_id: int | None = None) -> Bar:
    return Bar(security_id, symbol, session, to_decimal(o), to_decimal(h), to_decimal(l), to_decimal(c),
               int(volume), source, known_at, con_id=con_id)
