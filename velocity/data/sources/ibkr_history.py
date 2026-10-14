"""IBKR daily history as Velocity's free price source (S05-P01; research 10 §4.1).

Read-only: it only calls reqHistoricalData. Raw `TRADES` bars are stored (split-adjusted by IBKR, not
dividend-adjusted); dividends are applied on read from corporate actions. Limits to remember:
- survivorship bias: IBKR has no data for delisted securities, so every backtest must say so;
- IBKR may revise history ("adjusted, compressed and filtered"), so each pull is stored with its own known_at;
- pacing: at most 60 historical requests in 10 minutes; the Pacer keeps under it.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import time
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Callable, Protocol

from velocity.data.bars import Bar


# IBKR returns a US stock's historical volume in round lots of 100 while the Gateway's "Send market data in lots for
# US stocks for dual-mode API clients" setting is on, and in shares when it is off (IBKR's TWS API documentation,
# "Historical Volume Scaling"). Velocity assumes the setting is on (UNVERIFIED on each Gateway; paper and live run
# separate ones) and multiplies by the lot; ``volume_scale_error`` refuses a pull whose volume is about 100 times off
# the stored rows, so a changed setting stops the load. IBKR's count is not the consolidated share volume either: see
# docs/research/VOLUME_UNITS_2026-10-14.md (S08-P10; knob ibkr_volume_lot).
VOLUME_LOT = 100


class SessionCloses(Protocol):
    def close_utc(self, session: dt.date) -> dt.datetime: ...


def _price(value: Any) -> Decimal:
    """The broker hands floats; convert at the edge using the shortest exact repr (ADR-007)."""
    return Decimal(repr(float(value)))


@dataclass(frozen=True)
class Batch:
    source: str
    security_id: str
    request: str
    fetched_at: dt.datetime
    sha256: str
    bars: tuple[Bar, ...]


def to_bars(raw: list[Any], security_id: str, symbol: str, fetched_at: dt.datetime, calendar: SessionCloses,
            source: str = "IBKR:TRADES", con_id: int | None = None, volume_lot: int = VOLUME_LOT) -> list[Bar]:
    """Converts ib_async BarData to Bars, dropping any session that had not closed when fetched (a partial bar).
    Volume becomes shares: IBKR's round lots times ``volume_lot``."""
    out = []
    for b in raw:
        session = b.date if isinstance(b.date, dt.date) and not isinstance(b.date, dt.datetime) else b.date.date()
        if calendar.close_utc(session) > fetched_at:
            continue
        out.append(Bar(security_id, symbol, session, _price(b.open), _price(b.high), _price(b.low), _price(b.close),
                       int(b.volume) * volume_lot, source, fetched_at, con_id=con_id))
    return out


def volume_scale_error(new: list[Bar], stored: dict[dt.date, int]) -> str | None:
    """A pull whose volume sits about 100 times above or below the stored rows for the same sessions: the Gateway's
    lots setting changed, or the lot was applied twice (Juno's S08-P10 review, F3). None when it agrees or nothing
    overlaps."""
    ratios = sorted(b.volume / stored[b.session] for b in new if stored.get(b.session) and b.volume)
    if len(ratios) < 5:
        return None
    middle = ratios[len(ratios) // 2]
    if middle > 30 or middle < 1 / 30:
        return f"volume is {middle:.3g} times the stored rows for the same sessions: check the Gateway's lots setting"
    return None


def checksum(bars: list[Bar]) -> str:
    lines = [f"{b.security_id},{b.session.isoformat()},{b.open},{b.high},{b.low},{b.close},{b.volume}" for b in bars]
    return hashlib.sha256("\n".join(lines).encode()).hexdigest()


class Pacer:
    """Keeps historical requests under IBKR's limit of 60 in 10 minutes (we use 50, with spacing)."""

    def __init__(self, max_requests: int = 50, window_s: float = 600.0, clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], None] = time.sleep) -> None:
        self.max_requests, self.window_s, self.clock, self.sleep = max_requests, window_s, clock, sleep
        self.sent: list[float] = []

    def wait(self) -> None:
        now = self.clock()
        self.sent = [t for t in self.sent if now - t < self.window_s]
        if len(self.sent) >= self.max_requests:
            self.sleep(self.window_s - (now - self.sent[0]) + 0.5)
        self.sent.append(self.clock())


def fetch(ib: Any, contract: Any, security_id: str, years: int, calendar: SessionCloses, pacer: Pacer,
          now: Callable[[], dt.datetime] = lambda: dt.datetime.now(dt.timezone.utc)) -> Batch:
    pacer.wait()
    request = f"reqHistoricalData {security_id} {years} Y 1 day TRADES useRTH"
    raw = ib.reqHistoricalData(contract, endDateTime="", durationStr=f"{years} Y", barSizeSetting="1 day",
                               whatToShow="TRADES", useRTH=True, formatDate=1)
    fetched_at = now()
    bars = to_bars(raw, security_id, contract.symbol, fetched_at, calendar,
                   con_id=getattr(contract, "conId", None) or None)
    return Batch("IBKR:TRADES", security_id, request, fetched_at, checksum(bars), tuple(bars))
