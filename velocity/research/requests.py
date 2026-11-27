"""Requests for a fresh SI2601 report, their delivery to the operator, and who started a report (S06-P02; RI-7, D19).

Velocity may ask for a fresh report itself when a trade decision needs one (operator Inbox, 2026-10-12: "if you
need run si2601 report for your trading decision whitout me asking"). The request reaches the operator by Telegram,
and each report shows who started it (operator, 2026-10-16: "you can send message on telegram ... clairfy if this
cluade run report or user ran").
- **The list** is one append-only JSON Lines file kept outside the research archive, with two kinds of line: a
  request, and a delivery mark. Only PAPER and LIVE write it. The wiring (S11-P03) gives DEV and BACKTEST
  ``NoRequests``, which records nothing, so a replay never writes into the live list (Juno's S06-P02 review,
  should-fix 6).
- **A request:** the symbol is stripped and upper-cased and must be in the US universe given. A symbol already
  asked for in the last ``REQUEST_REPEAT_HOURS`` is not written again. The reason is written with its account-shaped
  text masked, by the ledger's rule (Juno's S11-P03 round 8, R8-2). The clock must be aware (ADR-008) and never
  behind the list's newest line (``ClockBehind``). That refuses a clock set back, but not every replay's clock: one
  after the newest line, or any aware clock on an empty list, passes. The ``NoRequests`` wiring above is what keeps
  replays out (Juno's S06-P02 round-2 review, must-fix 1).
- **Reading** never raises on a bad line: it is skipped and named. A line dated after the reader's ``as_of`` is
  ignored (no look-ahead).
- **Delivery:** ``deliver`` sends the undelivered requests through a ``Notifier`` and writes their delivery mark
  only after the send succeeded. A failed send loses nothing: the requests stay pending for the next run. Nothing is
  sent while the list could not take the mark (a clock behind its newest line). A crash, or a lock held too long,
  between the send and the mark sends them again (at least once, never zero times).
- **Who started a report** (``started_by``, INFERRED: the report itself does not say): "REQUESTED_BY_VELOCITY" when
  Velocity requested a report for its ticker at most ``REQUEST_ANSWER_DAYS`` before the run was generated; otherwise
  "RUN_BY_OPERATOR". It reads the request, never its delivery: whether a message got through is telemetry, and
  telemetry never changes what a candidate says (AGENTS.md).
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Collection, Iterable, Protocol

from velocity.data.bars import as_utc
from velocity.reporting.notify import Notifier, NotifyError
from velocity.reporting.redact import mask_accounts
from velocity.research import botdata as bd
from velocity.research.jsonl import LockBusy, append_lines, checked_now, iso_z, locked, read_lines, utc_now

log = logging.getLogger(__name__)

REQUEST_REPEAT_HOURS = 24  # PROPOSED knob (ADR-002): a symbol asked for within this window is not asked again
REQUEST_ANSWER_DAYS = 7  # PROPOSED knob (ADR-002): a run this soon after Velocity's request counts as requested
MESSAGE_BATCH = 10  # requests per message, so a message stays far below Telegram's 4,096 characters
REASON_CHARS = 200
REQUESTED_BY_VELOCITY = "REQUESTED_BY_VELOCITY"
RUN_BY_OPERATOR = "RUN_BY_OPERATOR"


def normalize_symbol(symbol: object) -> str:
    """" pacb " -> "PACB"; anything but text is refused."""
    if not isinstance(symbol, str) or not symbol.strip():
        raise ValueError(f"not a symbol: {symbol!r}")
    return symbol.strip().upper()


def _compact(at: dt.datetime) -> str:
    return at.astimezone(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")


@dataclass(frozen=True)
class ReportRequest:
    request_id: str  # "<requested_at, compact>_<SYMBOL>"
    symbol: str
    reason: str
    requested_at: dt.datetime
    delivered_at: dt.datetime | None = None  # when the operator was told, as known at the reader's as_of
    repeated: bool = False  # True when an earlier request for the symbol was returned and nothing new was written


class ReportRequester(Protocol):
    """What the engine (S11-P03), never decision code, uses to ask for a fresh report."""

    def request_report(self, symbol: str, reason: str) -> ReportRequest | None: ...


class NoRequests:
    """DEV and BACKTEST: records nothing, so a replay never writes into the live request list."""

    def request_report(self, symbol: str, reason: str) -> None:
        return None


def read_requests(path: Path, as_of: dt.datetime | None = None) -> tuple[list[ReportRequest], list[str]]:
    """The requests known at ``as_of`` (all when None), oldest first, each with its delivery time if that was known
    by then too; and a problem for each line that cannot be used. Never raises on a bad line."""
    as_of = as_utc(as_of, "as_of") if as_of is not None else None
    name = Path(path).name
    try:
        lines, problems = read_lines(Path(path))
    except OSError as exc:
        return [], [f"{name}: cannot be read ({type(exc).__name__})"]
    found: dict[str, ReportRequest] = {}
    delivered: dict[str, dt.datetime] = {}
    for number, line in lines:
        kind = line.get("kind", "request")  # lines written before S06-P02's fix have no kind
        if kind == "delivered":
            at, rid = bd.parse_time(line.get("delivered_at")), line.get("request_id")
            if at is None or not isinstance(rid, str):
                problems.append(f"{name} line {number}: a delivery mark without request_id and delivered_at; skipped")
            elif as_of is None or at <= as_of:
                delivered.setdefault(rid, at)
            continue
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
    out = [dataclasses.replace(q, delivered_at=delivered.get(q.request_id)) for q in found.values()]
    return sorted(out, key=lambda q: (q.requested_at, q.request_id)), problems


class RequestList:
    """The request list of PAPER and LIVE (see the module doc). ``universe`` is the set of US symbols Velocity
    trades; a symbol outside it is refused."""

    def __init__(self, path: Path, *, universe: Collection[str], clock: Callable[[], dt.datetime] = utc_now) -> None:
        self.path = Path(path)
        self.universe = frozenset(normalize_symbol(s) for s in universe)
        self.clock = clock

    def _now(self, lines: Iterable[ReportRequest]) -> dt.datetime:
        newest = max((t for q in lines for t in (q.requested_at, q.delivered_at) if t is not None), default=None)
        return checked_now(self.clock, newest, "the list's newest line")

    def request_report(self, symbol: str, reason: str) -> ReportRequest:
        """Record a request for a fresh report, unless the symbol was asked for in the last
        ``REQUEST_REPEAT_HOURS`` (that request is returned with ``repeated=True``, as the list holds it). A new
        request's reason is written, and returned, with its account-shaped text masked (``redact.mask_accounts``): it
        quotes run ids, company keys and file names from the reports (Juno's S11-P03 round 8, R8-2). A reason that is
        not text is kept as text, as ``read_requests`` reads one back."""
        symbol = normalize_symbol(symbol)
        if symbol not in self.universe:
            raise ValueError(f"{symbol} is not in the US universe: no report request")
        reason = mask_accounts(str(reason or ""))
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
                                      "reason": reason, "requested_at": iso_z(now)}])
        return request

    def check_clock(self) -> dt.datetime:
        """The clock's aware now; ValueError when it stands before the list's newest line (nothing may be written)."""
        return self._now(read_requests(self.path)[0])

    def pending(self) -> list[ReportRequest]:
        """Requests not yet delivered, oldest first."""
        return [q for q in read_requests(self.path, as_of=as_utc(self.clock(), "clock"))[0] if q.delivered_at is None]

    def mark_delivered(self, request_ids: Iterable[str], channel: str) -> None:
        """Record that the operator was told; call it only after the send succeeded."""
        ids = list(request_ids)
        if not ids:
            return
        with locked(self.path):
            now = self._now(read_requests(self.path)[0])
            append_lines(self.path, [{"kind": "delivered", "request_id": rid, "channel": channel,
                                      "delivered_at": iso_z(now)} for rid in ids])


@dataclass(frozen=True)
class Delivery:
    sent: tuple[str, ...]  # request ids now marked delivered
    pending: tuple[str, ...]  # request ids still waiting (the send failed)
    error: str | None  # the notifier's error, already redacted by it


def message(requests: Iterable[ReportRequest]) -> str:
    """The operator's message: who is asking (Velocity, not the operator), which stocks, and why."""
    lines = ["Velocity asks for a fresh SI2601 report (this request comes from Velocity, not from you):"]
    for q in requests:
        reason = " ".join(q.reason.split())[:REASON_CHARS] or "no reason given"
        lines.append(f"- {q.symbol}: {reason} (asked {q.requested_at:%Y-%m-%d %H:%M} UTC)")
    lines.append(f'Reports you run for these within {REQUEST_ANSWER_DAYS} days are marked "requested by Velocity"; '
                 'your other reports are marked "run by you".')
    return "\n".join(lines)


def deliver(requests: RequestList, notifier: Notifier) -> Delivery:
    """Send every pending request, ``MESSAGE_BATCH`` per message; mark a batch delivered only after its send."""
    waiting = requests.pending()
    sent: list[str] = []

    def kept(start: int, why: str) -> Delivery:
        log.warning("report requests not delivered (kept for the next run): %s", why)
        return Delivery(tuple(sent), tuple(q.request_id for q in waiting[start:]), why)

    if waiting:
        try:
            requests.check_clock()  # a list that cannot take the mark gets no send: no message repeated every run
        except ValueError as exc:
            return kept(0, str(exc))
    for start in range(0, len(waiting), MESSAGE_BATCH):
        batch = waiting[start:start + MESSAGE_BATCH]
        try:
            notifier.send(message(batch))
        except NotifyError as exc:
            return kept(start, str(exc))
        try:
            requests.mark_delivered((q.request_id for q in batch), notifier.channel)
        except (LockBusy, ValueError) as exc:  # sent, not marked: it goes out once more next time (at least once)
            return kept(start, f"sent, but not marked delivered: {exc}")
        sent.extend(q.request_id for q in batch)
    return Delivery(tuple(sent), (), None)


def started_by(ticker: str, generated_at: dt.datetime, requests: Iterable[ReportRequest]) -> str:
    """REQUESTED_BY_VELOCITY when Velocity requested a report for the ticker before the run was generated, and at
    most ``REQUEST_ANSWER_DAYS`` before; otherwise RUN_BY_OPERATOR (INFERRED). The delivery is not read (telemetry)."""
    window = dt.timedelta(days=REQUEST_ANSWER_DAYS)
    for q in requests:
        if q.symbol == ticker and q.requested_at <= generated_at <= q.requested_at + window:
            return REQUESTED_BY_VELOCITY
    return RUN_BY_OPERATOR
