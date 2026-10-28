"""Requests for a fresh SI2601 report (S06-P02; RI-7).

Velocity may ask for a fresh report itself when a trade decision needs one (operator Inbox, 2026-10-12: "if you
need run si2601 report for your trading decision whitout me asking").
- **The list** is one append-only JSON Lines file kept outside the research archive. Only PAPER and LIVE write it.
  The wiring (S11-P03) gives DEV and BACKTEST ``NoRequests``, which records nothing, so a replay never writes into
  the live list (Juno's S06-P02 review, should-fix 6).
- **A request:** the symbol is stripped and upper-cased and must be in the US universe given. A symbol already
  asked for in the last ``REQUEST_REPEAT_HOURS`` is not written again. The clock must be aware and never behind the
  list's newest line, so a replay's clock is refused (ADR-008).
- **Reading** never raises on a bad line: it is skipped and named. A line dated after the reader's ``as_of`` is
  ignored (no look-ahead).
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Collection, Iterable, Protocol

from velocity.data.bars import as_utc
from velocity.research import botdata as bd
from velocity.research.jsonl import append_lines, locked, read_lines

log = logging.getLogger(__name__)

REQUEST_REPEAT_HOURS = 24  # PROPOSED knob (ADR-002): a symbol asked for within this window is not asked again


def utc_now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def normalize_symbol(symbol: object) -> str:
    """" pacb " -> "PACB"; anything but text is refused."""
    if not isinstance(symbol, str) or not symbol.strip():
        raise ValueError(f"not a symbol: {symbol!r}")
    return symbol.strip().upper()


def _compact(at: dt.datetime) -> str:
    return at.astimezone(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _iso(at: dt.datetime) -> str:
    return at.astimezone(dt.timezone.utc).isoformat().replace("+00:00", "Z")


@dataclass(frozen=True)
class ReportRequest:
    request_id: str  # "<requested_at, compact>_<SYMBOL>"
    symbol: str
    reason: str
    requested_at: dt.datetime
    repeated: bool = False  # True when an earlier request for the symbol was returned and nothing new was written


class ReportRequester(Protocol):
    """What the engine (S11-P03), never decision code, uses to ask for a fresh report."""

    def request_report(self, symbol: str, reason: str) -> ReportRequest | None: ...


class NoRequests:
    """DEV and BACKTEST: records nothing, so a replay never writes into the live request list."""

    def request_report(self, symbol: str, reason: str) -> None:
        return None


def read_requests(path: Path, as_of: dt.datetime | None = None) -> tuple[list[ReportRequest], list[str]]:
    """The requests known at ``as_of`` (all when None), oldest first, and a problem for each line that cannot be
    used. Never raises on a bad line."""
    as_of = as_utc(as_of, "as_of") if as_of is not None else None
    name = Path(path).name
    try:
        lines, problems = read_lines(Path(path))
    except OSError as exc:
        return [], [f"{name}: cannot be read ({type(exc).__name__})"]
    found: dict[str, ReportRequest] = {}
    for number, line in lines:
        kind = line.get("kind", "request")  # lines written before S06-P02's fix have no kind
        asked = bd.parse_time(line.get("requested_at"))
        try:
            symbol = normalize_symbol(line.get("symbol"))
        except ValueError:
            symbol = ""
        if kind != "request" or asked is None or not symbol:
            problems.append(f"{name} line {number}: not a request with a symbol and a requested_at time with a zone; "
                            "skipped")
            continue
        if as_of is not None and asked > as_of:
            continue  # asked after the reader's moment: unknown then
        rid = line.get("request_id") if isinstance(line.get("request_id"), str) else f"{_compact(asked)}_{symbol}"
        found.setdefault(rid, ReportRequest(rid, symbol, str(line.get("reason") or ""), asked))
    return sorted(found.values(), key=lambda q: (q.requested_at, q.request_id)), problems


class RequestList:
    """The request list of PAPER and LIVE (see the module doc). ``universe`` is the set of US symbols Velocity
    trades; a symbol outside it is refused."""

    def __init__(self, path: Path, *, universe: Collection[str], clock: Callable[[], dt.datetime] = utc_now) -> None:
        self.path = Path(path)
        self.universe = frozenset(normalize_symbol(s) for s in universe)
        self.clock = clock

    def _now(self, lines: Iterable[ReportRequest]) -> dt.datetime:
        now = as_utc(self.clock(), "clock").astimezone(dt.timezone.utc)
        newest = max((q.requested_at for q in lines), default=None)
        if newest is not None and now < newest:
            raise ValueError(f"the clock reads {_iso(now)}, before the list's newest line ({_iso(newest)}): "
                             "a replay never writes into the request list")
        return now

    def request_report(self, symbol: str, reason: str) -> ReportRequest:
        """Record a request for a fresh report, unless the symbol was asked for in the last
        ``REQUEST_REPEAT_HOURS`` (that request is returned with ``repeated=True``)."""
        symbol = normalize_symbol(symbol)
        if symbol not in self.universe:
            raise ValueError(f"{symbol} is not in the US universe: no report request")
        with locked(self.path):
            known, problems = read_requests(self.path)
            for problem in problems:
                log.warning("report requests: %s", problem)
            now = self._now(known)
            for earlier in reversed(known):
                if earlier.symbol == symbol and now - earlier.requested_at < dt.timedelta(hours=REQUEST_REPEAT_HOURS):
                    return dataclasses.replace(earlier, repeated=True)
            request = ReportRequest(f"{_compact(now)}_{symbol}", symbol, reason, now)
            append_lines(self.path, [{"kind": "request", "request_id": request.request_id, "symbol": symbol,
                                      "reason": reason, "requested_at": _iso(now)}])
        return request
