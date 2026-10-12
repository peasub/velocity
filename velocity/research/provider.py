"""File-based ResearchProvider (S06-P02; ARCHITECTURE §4, RI-1 to RI-7).

Reads BOT DATA files from one folder (the mirror S06-P03 keeps) and hands the Orchestrator the active,
fresh runs that Velocity knew about at a given time:
- **known_at:** the time Velocity first saw a file, recorded once per file hash in ``arrivals.json`` beside
  the reports and never changed, so ``candidates(as_of)`` never shows a run before Velocity had it;
- **reruns, copies and stale runs:** handled by ``botdata.active_runs`` and ``botdata.is_stale``;
- **rejected files:** listed with their reasons, never used;
- **fresh reports:** ``request_report`` records a request for a new run (RI-7; operator, 2026-10-12: "if you
  need run si2601 report for your trading decision whitout me asking"). How a request reaches Stock Bro is
  decided with the operator; for now requests are an append-only list.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import logging
import re
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Callable, Iterable, Mapping, Protocol

from velocity.data.bars import as_utc
from velocity.research import botdata as bd

log = logging.getLogger(__name__)

ARRIVALS = "arrivals.json"
REQUESTS = "requests.jsonl"
REQUEST_REPEAT_HOURS = 24  # an open request for the same symbol is not repeated within this window
_NOT_REPORTS = re.compile(r"^BOT_DATA_(TEMPLATE|SCHEMA)_", re.IGNORECASE)


def utc_now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def stamp(at: dt.datetime) -> str:
    return at.astimezone(dt.timezone.utc).isoformat().replace("+00:00", "Z")


def price_basis(text: object) -> str | None:
    """CLOSE or INTRADAY from the report's free-text price basis (RI-6); None when it does not say."""
    if not isinstance(text, str):
        return None
    lowered = text.lower()
    if "intraday" in lowered or "live" in lowered or "real-time" in lowered:
        return "INTRADAY"
    if "clos" in lowered:
        return "CLOSE"
    return None


@dataclass(frozen=True)
class Candidate:
    """One SI2601-family run, as the Orchestrator sees it. Reference only: never an order (RI-3)."""

    run_id: str
    framework: str
    engine_key: str | None
    ticker: str
    isin: str | None  # normalized and checksum-valid (botdata.normalize_isin), else None
    company_key: str  # ISIN, or "TICKER:<ticker>:<company name words>" when the report gives no valid one
    security_id: str | None  # the resolved US listing, or None when it could not be confirmed (never guessed)
    company_name: str | None
    exchange: str | None
    generated_at: dt.datetime
    known_at: dt.datetime
    status: str
    provisional: bool  # RI-4: provisional evidence never triggers a trade on its own
    operator_selected: bool  # RI-5: one-off reports are not a random sample
    price_basis: str | None
    verdict: str | None
    scores: tuple[bd.Score, ...]
    levels: tuple[bd.Level, ...]
    warnings: tuple[str, ...]
    file_name: str
    sha256: str

    @property
    def gem_10(self) -> Decimal | None:
        """The headline score out of 10 (D14), when the report has one."""
        return next((s.out_of_10 for s in self.scores if s.name == "scores.gem_score"), None)


@dataclass(frozen=True)
class ReportRequest:
    symbol: str
    reason: str
    requested_at: dt.datetime
    repeated: bool  # True when an open request for the symbol already existed, so nothing new was written


class ResearchProvider(Protocol):
    def candidates(self, as_of: dt.datetime) -> list[Candidate]: ...

    def request_report(self, symbol: str, reason: str) -> ReportRequest: ...


class FileResearchProvider:
    def __init__(self, folder: Path, *, clock: Callable[[], dt.datetime] = utc_now,
                 stale_days: int = bd.STALE_DAYS, operator_selected: bool = True,
                 published: Mapping[str, dt.datetime] | None = None,
                 securities: Mapping[str, str] | None = None) -> None:
        """``published`` (file name -> Drive creation time, S06-P04) replays the past: a file counts from the
        moment it reached Drive instead of the moment this provider first saw it."""
        self.folder = Path(folder)
        self.published = dict(published or {})
        self.securities = dict(securities or {})  # ISIN or run_id -> security_id (securities_from_universe)
        self.clock = clock
        self.stale_days = stale_days
        self.operator_selected = operator_selected
        self.rejected: list[bd.Report] = []
        self.set_aside: list[bd.Report] = []

    # ------------------------------------------------------------------ reading

    def _arrivals(self) -> dict[str, str]:
        path = self.folder / ARRIVALS
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}

    def scan(self) -> list[bd.Report]:
        """Read every report file, recording the first-seen time of any file not seen before."""
        arrivals = self._arrivals()
        reports: list[bd.Report] = []
        for path in sorted(self.folder.glob("*.json")):
            if path.name == ARRIVALS or _NOT_REPORTS.match(path.name):
                continue
            raw = path.read_bytes()
            first_seen = arrivals.setdefault(hashlib.sha256(raw).hexdigest(), stamp(self.clock()))
            # read with the time Velocity first had the file, so a report generated later is refused as a clock error
            reports.append(bd.read(raw, path.name, self.published.get(path.name) or bd.parse_time(first_seen)))
        tmp = self.folder / f".{ARRIVALS}.tmp"
        tmp.write_text(json.dumps(arrivals, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        tmp.replace(self.folder / ARRIVALS)
        return reports

    def candidates(self, as_of: dt.datetime) -> list[Candidate]:
        """Active, valid, fresh runs that Velocity knew at ``as_of``, newest first."""
        as_of = as_utc(as_of, "as_of")
        reports = self.scan()
        known = [r for r in reports if r.known_at is not None and r.known_at <= as_of
                 and (r.generated_at is None or r.generated_at <= as_of)]
        active, aside = bd.active_runs(known)
        self.rejected = [r for r in aside if not r.ok]  # with RUN_ID_CONFLICT files (Juno's S06-P01 review, finding 11)
        self.set_aside = [r for r in aside if r.ok]
        fresh = [r for r in active.values() if not bd.is_stale(r, as_of, self.stale_days)]
        return sorted((self._candidate(r) for r in fresh), key=lambda c: (c.generated_at, c.run_id), reverse=True)

    def _candidate(self, report: bd.Report) -> Candidate:
        inst = report.data.get("instrument") or {}
        assert report.generated_at is not None and report.known_at is not None  # a valid report has both
        return Candidate(
            run_id=report.run_id, framework=report.framework, engine_key=report.engine_key, ticker=report.ticker,
            isin=bd.normalize_isin(inst.get("isin")), company_key=report.company_key,
            security_id=self.securities.get(_security_key(report)), company_name=inst.get("company_name"),
            exchange=inst.get("exchange"),
            generated_at=report.generated_at, known_at=report.known_at, status=report.status,
            provisional=report.provisional, operator_selected=self.operator_selected,
            price_basis=price_basis((report.data.get("market_snapshot") or {}).get("price_basis")),
            verdict=(report.data.get("scores") or {}).get("verdict"),
            scores=tuple(report.scores()), levels=tuple(report.levels()),
            warnings=tuple(sorted({i.code for i in report.issues})), file_name=report.file_name, sha256=report.sha256,
        )

    # ------------------------------------------------------------------ fresh reports (RI-7)

    def request_report(self, symbol: str, reason: str) -> ReportRequest:
        """Record a request for a fresh report; an open request from the last 24 hours is not repeated."""
        now = self.clock()
        path = self.folder / REQUESTS
        lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
        for line in reversed(lines):
            entry = json.loads(line)
            asked = bd.parse_time(entry.get("requested_at"))
            if entry.get("symbol") == symbol and entry.get("status") == "OPEN" and asked \
                    and now - asked < dt.timedelta(hours=REQUEST_REPEAT_HOURS):
                return ReportRequest(symbol, entry.get("reason", ""), asked, repeated=True)
        entry = {"symbol": symbol, "reason": reason, "requested_at": stamp(now), "status": "OPEN"}
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, sort_keys=True) + "\n")
        return ReportRequest(symbol, reason, now, repeated=False)


def _security_key(report: bd.Report) -> str:
    """The key a run's security_id is filed under: its ISIN, else its own run_id. An ISIN-less run's key is only as
    good as its company name, so those are decided one run at a time (Juno's S05-P11 review, finding 3)."""
    key = report.company_key
    return report.run_id if key.startswith("TICKER:") else key


def securities_from_universe(rows: Iterable[Mapping[str, str]], reports: Iterable[bd.Report],
                             unmatched: list[str] | None = None) -> dict[str, str]:
    """ISIN (or, for a run without one, its run_id) -> security_id: a report's ticker is looked up in the universe
    file and kept only when the company names agree (ADR-009). "TLX" maps Telix's runs to NASDAQ:TLX and leaves
    Talanx's unmapped, with or without ISINs on the runs."""
    from velocity.data.universe import _same_name
    by_symbol = {r["symbol"]: r for r in rows if r.get("status") == "US"}
    out: dict[str, str] = {}
    for report in reports:
        row = by_symbol.get(report.ticker)
        name = (report.data.get("instrument") or {}).get("company_name") or ""
        if row and name and _same_name(name, row.get("ibkr_name", "")):
            out[_security_key(report)] = row["security_id"]
        else:  # every name left without a listing is logged (and listed if asked), never dropped silently
            miss = (f"{report.ticker}: report says {name!r}, universe says "
                    f"{(row.get('ibkr_name') if row else 'no US listing')!r}")
            log.warning("research run %s has no US listing: %s", report.run_id, miss)
            if unmatched is not None:
                unmatched.append(miss)
    return out
