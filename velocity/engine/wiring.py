"""Engine wiring for the entry decisions (S11-P03): the report requester for each mode, asking for fresh reports
after a close's decisions, and the earnings view over SEC releases and the saved calendars. Not decision code: it
holds stores and files, and only the engine loop (``runner.run``) or a session's setup calls it.

- **Report requests** (RI-7; Juno's S06-P02 review, should-fix 6, and round 2, must-fix 2): PAPER and LIVE get the
  request list, every other mode ``NoRequests``, so a replay never writes into the live list. After a close's approvals
  are submitted, the engine asks for a fresh report for each decision whose reasons say one may let a later decision
  buy (the seam's ``orchestrator.types.REQUEST_CODES``; no rule module is imported here: Juno's S11-P03 review, P3-7).
  A request that fails (``ValueError``, ``ClockBehind``, ``FileNotFoundError``, ``LockBusy``, or any other
  ``OSError``) is logged here and recorded in ``Asked.error``; ``runner.run`` logs any other error, so no request
  stops the run: a request is telemetry, and it changes no decision.
- **Earnings** (ADR-019; Juno's S11-P11 review, round 2, K1): past releases are SEC 8-K item 2.02 times
  (``FundamentalsStore.release_times``) of the company the security maps to; the source raises for a security it
  cannot map, so missing data never reads as "no release". Scheduled dates are the saved calendars, each row known from
  its fetch (``earnings.saved_calendars``). Backtests see estimated dates only: no calendar fetched before 2026-10-12
  was saved (ADR-019, J4).
- **Research** (S13-P06, Juno's S11-P03 round 4, R4-4; S06-P11 should-fix 4): `research_provider` is how a session
  builds its ``FileResearchProvider``: with ``securities_from_universe`` and ``listing_names_from_universe`` from the
  universe file, so the session's ``ResearchView.listing_name`` gives the IBKR listing name the research lookups pass
  with the ISIN.
- **Contracts** (S13-P06): `qualified_contracts` is risk's paper and live ``ContractSource``, the conId IBKR qualified
  by ISIN or CUSIP read from the map at the engine clock's now, and IBKR's contract read fresh
  (`velocity.risk.sources.QualifiedContracts`).
"""

from __future__ import annotations

import datetime as dt
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Collection, Iterable, Mapping, Protocol

from velocity.broker.reader import BrokerReader
from velocity.data.earnings import Scheduled, Sessions, saved_calendars
from velocity.data.universe import ticker_of
from velocity.engine.clock import Clock
from velocity.engine.view import EventsView
from velocity.orchestrator.types import REQUEST_CODES, Proposal
from velocity.research.botdata import STALE_DAYS
from velocity.research.history import DriveTime
from velocity.research.jsonl import LockBusy
from velocity.research.provider import FileResearchProvider, listing_names_from_universe, securities_from_universe
from velocity.research.requests import NoRequests, ReportRequester, RequestList
from velocity.risk.sources import QualifiedContracts

log = logging.getLogger(__name__)

WRITING_MODES = ("PAPER", "LIVE")  # the only modes that write the request list (velocity.research.requests)
KNOWN_MODES = ("DEV", "BACKTEST", "PAPER", "LIVE_READ_ONLY", "LIVE")
REQUEST_ERRORS = (ValueError, OSError, LockBusy)  # ClockBehind is a ValueError, FileNotFoundError an OSError


def requester_for(mode: str, path: Path | None, universe: Collection[str]) -> ReportRequester:
    """``RequestList`` in PAPER and LIVE; ``NoRequests`` in DEV, BACKTEST and LIVE_READ_ONLY. An unknown mode, or a
    writing mode without a path, raises: ambiguity fails closed."""
    if mode not in KNOWN_MODES:
        raise ValueError(f"unknown mode {mode!r}")
    if mode not in WRITING_MODES:
        return NoRequests()
    if path is None:
        raise ValueError(f"{mode} writes the request list: give its path")
    return RequestList(path, universe=universe)


@dataclass(frozen=True)
class Asked:
    """One request the engine tried: what it asked and what came of it (telemetry; no decision reads it)."""

    decision_id: str
    symbol: str
    reason: str
    request_id: str | None  # None: nothing recorded (NoRequests, or the request failed)
    error: str | None  # the failure, logged; None when it went through


def ask_for_reports(proposals: Iterable[Proposal], requester: ReportRequester) -> list[Asked]:
    """Ask for a fresh SI2601 report for every decision that carries a ``REQUEST_CODES`` reason. Each failure is
    logged and the next request still goes; nothing here raises a request error into the run."""
    out: list[Asked] = []
    for p in proposals:
        wanted = [r for r in p.reasons if r.code in REQUEST_CODES]
        if not wanted:
            continue
        reason = "; ".join(f"{r.code}: {r.text}" for r in wanted)
        try:
            symbol = ticker_of(p.security_id)
        except ValueError as exc:
            log.warning("no report request for %s: %s", p.decision_id, exc)
            out.append(Asked(p.decision_id, "", reason, None, f"{type(exc).__name__}: {exc}"))
            continue
        try:
            request = requester.request_report(symbol, reason)
        except REQUEST_ERRORS as exc:
            log.warning("report request for %s (%s) failed, the decision run goes on: %s: %s", symbol, p.decision_id,
                        type(exc).__name__, exc)
            out.append(Asked(p.decision_id, symbol, reason, None, f"{type(exc).__name__}: {exc}"))
            continue
        out.append(Asked(p.decision_id, symbol, reason, request.request_id if request is not None else None, None))
    return out


class ReleaseStore(Protocol):
    def release_times(self, cik: int, kind: str, as_of: dt.datetime) -> list[dt.datetime]: ...


def sec_releases(store: ReleaseStore, ciks: Mapping[str, int]) -> Callable[[str, dt.datetime], list[dt.datetime]]:
    """The releases source of an ``EventsView``: the 8-K item 2.02 times public at ``as_of`` of the SEC company a
    security id (``NYSE:LHX``) maps to. A key that is not a US security id is refused at once; a security with no
    company raises ``LookupError``, so it reads as no data (blocked), never as "no release" (K1). A mapped company with
    no release is an empty list: the view answers UNKNOWN, which blocks too, as "date unknown"."""
    for key in ciks:
        ticker_of(key)
    mapped = dict(ciks)

    def releases(security_id: str, as_of: dt.datetime) -> list[dt.datetime]:
        if security_id not in mapped:
            raise LookupError(f"{security_id} maps to no SEC company: its releases are unknown, not absent (ADR-019)")
        return store.release_times(mapped[security_id], "EARNINGS", as_of)
    return releases


def events_view(clock: Clock, calendar: Sessions, store: ReleaseStore, ciks: Mapping[str, int],
                calendars: Path | None = None, schedule: Iterable[Scheduled] | None = None) -> EventsView:
    """The earnings view a run hands to decisions (``run(..., earnings=...)``): SEC releases by security, and the saved
    calendars in ``calendars`` (or ``schedule`` rows already read), each row known from its fetch.

    A ``calendars`` folder that does not exist raises ``FileNotFoundError`` (Juno's S11-P03 review, P3-3): a wrong
    path would otherwise leave PAPER and LIVE on the SEC estimates alone (90th-percentile error 15 sessions), while
    ADR-019 gives them the calendar too. A run that has no calendar passes no folder, as backtests do. A file in it
    whose name carries no fetch stamp is skipped and logged (``earnings.saved_calendars``)."""
    if calendars is not None and not Path(calendars).is_dir():
        raise FileNotFoundError(f"the earnings calendar folder {calendars} does not exist: a run given one reads it, "
                                "and never falls back to the SEC estimates alone unseen (ADR-019)")
    rows = list(schedule or []) + (saved_calendars(calendars) if calendars is not None else [])
    return EventsView(clock, calendar, rows, sec_releases(store, ciks))


def research_provider(folder: Path, universe: Iterable[Mapping[str, str]], *,
                      published: Mapping[str, DriveTime] | None = None, requests: Path | None = None,
                      stale_days: int = STALE_DAYS, unmatched: list[str] | None = None) -> FileResearchProvider:
    """The research provider a session hands its ``ResearchView`` (S13-P06; Juno's S11-P03 round 4, R4-4): the
    archive's runs mapped to US listings (``securities_from_universe``: ticker and company name, ADR-009) and the
    listing names (``listing_names_from_universe``), both from the universe file's rows, so the research lookups pass
    the IBKR listing name with the ISIN (Juno's S06-P11 review, should-fix 4).

    The runs are mapped from one scan at build time: a run first seen later has no ``security_id`` until the next
    build, so it supports no entry (fails closed; a session builds its provider at each start). Only usable runs are
    mapped: a rejected one is never a candidate, so it is neither mapped nor named in ``unmatched``. Each run left
    without a listing is logged by ``securities_from_universe`` and listed in ``unmatched`` when one is given."""
    rows = list(universe)
    reports = [r for r in FileResearchProvider(folder, published=published).scan() if r.ok]
    return FileResearchProvider(folder, stale_days=stale_days, published=published, requests=requests,
                                securities=securities_from_universe(rows, reports, unmatched),
                                listing_names=listing_names_from_universe(rows))


class ConIds(Protocol):
    def qualified_con_id(self, security_id: str, as_of: dt.datetime) -> int | None: ...


def qualified_contracts(store: ConIds, clock: Clock, reader: BrokerReader) -> QualifiedContracts:
    """Risk's paper and live ``ContractSource`` (S13-P06): the conId IBKR qualified for the security by its ISIN or
    CUSIP, known at the engine clock's now (``BarStore.qualified_con_id``: the decision event's time, so a mapping
    recorded after the event is not seen; a bar's or a universe file's conId is never read, Juno's S13-P06 round 1,
    P2-3), and IBKR's contract for it read fresh (``reader.contract``). Risk gets the two functions, never the store
    or the clock (ARCHITECTURE §4.4, N5)."""
    return QualifiedContracts(con_id_of=lambda security_id: store.qualified_con_id(security_id, clock.now()),
                              details_of=reader.contract)
