"""File-based ResearchProvider (S06-P02; ARCHITECTURE §4, RI-1 to RI-7).

Reads BOT DATA files from one folder (the archive the S06-P03 mirror keeps) and hands the Orchestrator the active,
fresh runs that Velocity knew about at a given time. It only reads: ``candidates`` writes nothing, so any number of
processes may read at once, a read-only folder works, and no reader's clock can change a record (Juno's S06-P02
review, must-fix 1):
- **known_at:** the time Velocity first had a file: the mirror's record for its SHA-256 (``archive.first_seen``; the
  mirror is the only writer), or, when replaying the past, the file's Drive upload time (``published``, built by
  ``history.published``; S06-P04). A Drive time applies only to the bytes Drive listed (size, and SHA-256 when the
  listing gives it): a file changed under the same name counts from the mirror's record and is named in
  ``problems`` (Juno's S06-P04 review, must-fix 1). A file with neither time is not a candidate: it is listed in
  ``unrecorded`` until the mirror records it;
- **reruns, copies and stale runs:** handled by ``botdata.active_runs`` and ``botdata.is_stale``. A run that another
  fresh run may have replaced without Velocity being able to tell is found by ``possible_replacements``, the one rule
  the research features and the risk engine both read (ADR-010, S06-P11; a wrong or changed ISIN since Juno's S06-P11
  review, should-fix 1), and ``competing_runs`` describes such runs for the decision and the veto that name them
  (Remy's T3 note, ask 1);
- **rejected files:** every file known by ``as_of`` that cannot be used is listed with its reasons, whatever time it
  claims, and so is a file that cannot be read (READ_ERROR): one bad entry never stops the feed. When a company's
  newer run is rejected and an older one is served, the served run carries NEWER_RUN_REJECTED and the file names;
- **who started a run:** ``started_by``, from the request list when one is given (``velocity.research.requests``);
- **IBKR listing names:** ``listing_names`` (security_id -> name, ``listing_names_from_universe``), which
  ``ResearchView.listing_name`` gives the research lookups with the ISIN (Juno's S06-P11 review, should-fix 4);
- **fresh reports** are requested through ``velocity.research.requests`` (RI-7), not through the provider.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import logging
import re
from dataclasses import dataclass
from decimal import ROUND_FLOOR, Decimal
from pathlib import Path
from typing import Iterable, Mapping, Protocol

from velocity.data.bars import as_utc
from velocity.data.universe import _same_name, name_key
from velocity.reporting.redact import redact
from velocity.research import botdata as bd
from velocity.research import requests as rq
from velocity.research.archive import LEGACY_ARRIVALS, first_seen, original_name
from velocity.research.history import DriveTime

log = logging.getLogger(__name__)

_NOT_REPORTS = re.compile(r"^BOT_DATA_(TEMPLATE|SCHEMA)_", re.IGNORECASE)
NEWER_RUN_REJECTED = "NEWER_RUN_REJECTED"
READ_ERROR = "READ_ERROR"
CLOSE_STAMP_SECONDS = 60  # PROPOSED knob (ADR-002): a price stamped this soon after the session close is the close
_INTRADAY = r"intraday|live|real[\s-]?time|pre[\s-]?market|after[\s-]?hours|extended[\s-]hours|delayed"
_INTRADAY_WORDS = re.compile(rf"\b(?:{_INTRADAY})\b", re.IGNORECASE)
_NOT_INTRADAY = re.compile(rf"\b(?:not|non)[\s-]+(?:{_INTRADAY})\b", re.IGNORECASE)  # "close (not live)"
_CLOSE_WORDS = re.compile(r"\b(?:clos(?:e|ed|ing)|eod|end[\s-]of[\s-]day)\b", re.IGNORECASE)


def _basis_from_text(text: object) -> str | None:
    """Whole words only ("delivered" holds no "live", "disclosed" no "close"); a negated intraday word ("not live")
    does not count; None when the text says neither, or both."""
    if not isinstance(text, str):
        return None
    intraday = bool(_INTRADAY_WORDS.search(_NOT_INTRADAY.sub(" ", text)))
    close = bool(_CLOSE_WORDS.search(text))
    return None if intraday == close else "INTRADAY" if intraday else "CLOSE"


def _basis_from_time(at: dt.datetime | None) -> str | None:
    """INTRADAY for a time inside a NYSE session, CLOSE for one within ``CLOSE_STAMP_SECONDS`` after its close; None for
    any other time (before the open, after hours, a holiday, outside the calendar's range)."""
    if at is None:
        return None
    from velocity.data.calendar import MarketCalendar  # loaded only when a report gives the price's time
    cal, day = MarketCalendar("XNYS"), at.date()  # a NYSE session lies within one UTC date
    try:
        if not cal.is_session(day):
            return None
        opens, closes = cal.open_utc(day), cal.close_utc(day)
    except ValueError:  # outside the calendar's range
        return None
    if opens <= at < closes:
        return "INTRADAY"
    return "CLOSE" if closes <= at < closes + dt.timedelta(seconds=CLOSE_STAMP_SECONDS) else None


def price_basis(text: object, timestamp: object = None) -> str | None:
    """CLOSE or INTRADAY (RI-6), from ``market_snapshot.price_timestamp_utc`` read against the NYSE session, and
    from the free-text ``price_basis``. One that says nothing defers to the other; when they disagree it is None
    (the time may be when the price was fetched, not the price's own time)."""
    by_time, by_text = _basis_from_time(bd.parse_time(timestamp)), _basis_from_text(text)
    if by_time and by_text and by_time != by_text:
        return None
    return by_time or by_text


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
    source_cutoff: dt.datetime | None  # run.source_cutoff_utc (RI-6)
    known_at: dt.datetime
    status: str
    provisional: bool  # RI-4: provisional evidence never triggers a trade on its own
    operator_selected: bool  # RI-5: one-off reports are not a random sample
    started_by: str  # REQUESTED_BY_VELOCITY or RUN_BY_OPERATOR (requests.started_by; INFERRED): a provenance
    #                  label for reports and research evaluation (RI-5); decision code does not use it
    price_basis: str | None
    price_timestamp: dt.datetime | None  # market_snapshot.price_timestamp_utc (RI-6)
    verdict: str | None
    scores: tuple[bd.Score, ...]
    levels: tuple[bd.Level, ...]
    warnings: tuple[str, ...]
    newer_rejected: tuple[str, ...]  # files of a newer run of the same company that were rejected
    file_name: str
    sha256: str

    @property
    def gem_10(self) -> Decimal | None:
        """The headline score out of 10 (D14), when the report has one."""
        return next((s.out_of_10 for s in self.scores if s.name == "scores.gem_score"), None)

    def file_ref(self) -> dict[str, object]:
        """The run as a decision's record names it: its ``run_id`` with its file's SHA-256 and first-seen ``known_at``
        (UTC ISO text), so the S17 replay can prove which bytes, and which first-seen time, the decision read, whatever
        later happens to the archive (Juno's S06-P02 review, O3; DATA_CONTRACTS §3). The one form for every run a
        decision names: the entry rules' research record and ``competing_runs``."""
        return {"run_id": self.run_id, "sha256": self.sha256, "known_at": self.known_at.isoformat()}


class ResearchProvider(Protocol):
    def candidates(self, as_of: dt.datetime) -> list[Candidate]: ...


def _named(name: str | None) -> bool:
    return bool(name_key(name)) if isinstance(name, str) else False


def possible_replacements(served: Candidate, runs: Iterable[Candidate],
                          company_name: str | None = None) -> tuple[Candidate, ...]:
    """The runs among ``runs`` that may have replaced ``served`` without Velocity being able to tell (ADR-010): runs of
    another company key on its ticker and framework, generated at the same moment or later, that may be the same
    company. A rerun that writes the company's name another way, or drops or mistypes its ISIN, or carries a wrong ISIN
    that still passes the check digit, or a new ISIN after a CUSIP change, and does not name the older run in
    ``supersedes_run_id`` (or cannot: two valid ISINs never join) looks like this (Juno's S06-P07 review, must-fix 1;
    round 2, finding 1; S06-P11 review, should-fix 1). Ambiguity fails closed:
    - ``served`` has no valid ISIN: every such run counts. Its company is known only by its name, and another name may
      be the same company's rerun;
    - ``served`` has an ISIN, and the run none: it counts unless it names a company that agrees neither with
      ``company_name`` nor with ``served``'s own name (Talanx's run on Telix's "TLX" leaves Telix's ISIN run served).
      Every such run counts when no ``company_name`` is given;
    - both carry valid ISINs that differ: given a ``company_name``, the run counts only when it names a company that
      agrees with it or with ``served``'s own name (Talanx with its own ISIN leaves Telix's ISIN run served to a lookup
      by Telix's ISIN and name). Every such run counts when no ``company_name`` is given: a wrong ISIN that passes the
      check digit under a name written another way ("PacBio Inc.") looks exactly like another company's run, so the
      lookup by ISIN alone and the risk gate fail closed (Juno's S06-P11 round-2 review, must-fix 1, option a; cost:
      Telix's BUY waits while Talanx's newer ISIN run on "TLX" is fresh);
    - a run that names no company counts, and so does every run when neither name is known.
    So without a ``company_name`` every run of another company key on the ticker and framework, as new or newer,
    counts: names play no part (Juno's S06-P11 round-3 review, P3 item 5).
    Names agree as ``velocity.data.universe._same_name`` says; ``served``'s name is compared both ways.
    The research features read "AMBIGUOUS" when the run they would serve has one (``features.research``), and the risk
    engine vetoes a BUY while any run of the security has one (``RESEARCH_AMBIGUOUS``). Pure: it reads only its
    arguments, so both read the one rule (S06-P11)."""
    own = served.company_name if _named(served.company_name) else None

    def may_be_its_rerun(run: Candidate) -> bool:
        if served.isin is None or not _named(run.company_name):
            return True
        other = run.company_name or ""
        agrees = (company_name is not None and _same_name(other, company_name)) or (
            own is not None and (_same_name(other, own) or _same_name(own, other)))
        if run.isin is None:  # it may be the rerun that dropped or mistyped the ISIN, unless it names another company
            return company_name is None or agrees
        # another valid ISIN: with a lookup name, a run whose name agrees only; without one, every run (a wrong ISIN
        # that passes the check digit under a name written another way looks like another company: Juno's S06-P11
        # round-2 review, must-fix 1, option a)
        return agrees or company_name is None

    return tuple(run for run in runs
                 if (run.ticker, run.framework) == (served.ticker, served.framework)
                 and run.company_key != served.company_key and run.generated_at >= served.generated_at
                 and may_be_its_rerun(run))


_DAY_MICROSECONDS = Decimal(86_400_000_000)


def competing_runs(runs: Iterable[Candidate], now: dt.datetime,
                   stale_days: int = bd.STALE_DAYS) -> tuple[dict[str, object], ...]:
    """The runs that keep a security's BUY at ``RESEARCH_AMBIGUOUS``, as the decision and the risk veto record them
    (Remy's T3 note of 2026-11-05, ask 1; ADR-010 point 8): each run once (by ``run_id``), oldest first, with its
    company key and name, ISIN, ``generated_at``, and the days until it is stale (``botdata.is_stale``: fresh until
    ``stale_days`` after its generation, ``stale_after``). The daily review then tells T3 (another company's own ISIN
    and name) from the ISIN-change pause (the company's name under a new valid ISIN), X5 (a wrong ISIN under a name
    written another way, which to Velocity looks exactly like T3) and a run that names no company. Each is named by
    ``Candidate.file_ref`` (its file's ``sha256`` beside its first-seen ``known_at``), so a replay can prove which bytes
    kept the decision there (Juno's S06-P02 review, O3). ``days_until_stale`` is rounded down to 0.01 of a day. The
    company key and name are a report's free text, so they pass through ``velocity.reporting.redact`` ("F1234567
    Holdings" becomes "F*****67 Holdings"): the ledger refuses an account number in clear, and a veto it refuses would
    raise instead of vetoing (Juno's S11-P03 round-3 review, R3-1). The ISIN (normalized, with a known country
    prefix), the hash and the times keep their form. Pure: it reads only its arguments and the redaction rule, which
    changes the text only."""
    now = as_utc(now, "now")
    out = []
    for run in sorted({r.run_id: r for r in runs}.values(), key=lambda r: (r.generated_at, r.run_id)):
        stale_after = bd.stale_after(run.generated_at, stale_days)
        left = (stale_after - now) // dt.timedelta(microseconds=1)
        out.append({
            **run.file_ref(), "framework": run.framework, "company_key": redact(run.company_key),
            "company_name": None if run.company_name is None else redact(run.company_name), "isin": run.isin,
            "security_id": run.security_id, "generated_at": run.generated_at.isoformat(),
            "stale_after": stale_after.isoformat(),
            "days_until_stale": (Decimal(left) / _DAY_MICROSECONDS).quantize(Decimal("0.01"), rounding=ROUND_FLOOR),
        })
    return tuple(out)


def run_label(record: Mapping[str, object]) -> str:
    """A competing run's company in plain English: its company key, name and ISIN (``competing_runs``), redacted again
    so a record built elsewhere (a journal line read back) puts no account number in clear into a text (R3-1)."""
    return redact(f"{record['company_key']} ({record.get('company_name') or 'no company name'}, ISIN "
                  f"{record.get('isin') or 'none'})")


def competing_text(competing: Iterable[Mapping[str, object]]) -> str:
    """The records of ``competing_runs`` in one plain-English clause for a reason's text; empty when none."""
    named = [f"{run_label(c)}, generated {c['generated_at']}, stale in {c['days_until_stale']} days"
             for c in competing]
    return f"; competing run(s): {'; '.join(named)}" if named else ""


class FileResearchProvider:
    def __init__(self, folder: Path, *, stale_days: int = bd.STALE_DAYS, operator_selected: bool = True,
                 published: Mapping[str, DriveTime] | None = None,
                 securities: Mapping[str, str] | None = None, requests: Path | None = None,
                 listing_names: Mapping[str, str] | None = None) -> None:
        """``published`` (file name -> ``DriveTime``, from ``history.published``; S06-P04) replays the past: a file
        of the listed bytes counts from the moment it reached Drive instead of the moment the mirror recorded it. A
        bare time is refused: it would tie the time to the name, not to the bytes. ``requests`` is the request list
        (read only), for ``started_by``. ``listing_names`` (security_id -> IBKR listing name, from
        ``listing_names_from_universe``) is what ``ResearchView.listing_name`` gives the research lookups (Juno's
        S06-P11 review, should-fix 4)."""
        self.folder = Path(folder)
        self.published = dict(published or {})
        bare = sorted(name for name, drive in self.published.items() if not isinstance(drive, DriveTime))
        if bare:
            raise TypeError(f"published maps file names to DriveTime; build it with history.published ({bare[:3]})")
        self.securities = dict(securities or {})  # ISIN or run_id -> security_id (securities_from_universe)
        self.listing_names = dict(listing_names or {})  # security_id -> IBKR listing name (listing_names_from_universe)
        self.requests = Path(requests) if requests is not None else None
        self.stale_days = stale_days
        self.operator_selected = operator_selected
        self.rejected: list[bd.Report] = []
        self.set_aside: list[bd.Report] = []
        self.unrecorded: list[str] = []  # report files with no first-seen record and no Drive time: invisible
        self.problems: list[str] = []  # unusable lines in the manifest or the request list, and files whose bytes
        #                                are not the ones Drive listed (their Drive time is not used)
        self.unreadable: list[bd.Report] = []  # report files that cannot be read (READ_ERROR), from the last scan
        self._noted: tuple[tuple[str, ...], tuple[str, ...]] = ((), ())

    # ------------------------------------------------------------------ reading

    def scan(self) -> list[bd.Report]:
        """Read every report file with the time Velocity first had it. Writes nothing."""
        if not self.folder.is_dir():
            raise FileNotFoundError(f"research folder not found: {self.folder}")
        seen, self.problems = first_seen(self.folder)
        reports: list[bd.Report] = []
        self.unrecorded, self.unreadable = [], []
        for path in sorted(self.folder.glob("*.json")):
            if path.name == LEGACY_ARRIVALS or _NOT_REPORTS.match(path.name):
                continue
            try:
                raw = path.read_bytes()
            except OSError as exc:  # a folder named *.json, a dangling link, a file removed since the listing
                self.unreadable.append(bd.Report(path.name, "", None, {}, [
                    bd.Issue(READ_ERROR, "file", f"cannot be read: {type(exc).__name__}", True)]))
                continue
            digest, drive = hashlib.sha256(raw).hexdigest(), self.published.get(path.name)
            if drive is not None and (differs := drive.mismatch(len(raw), digest)):  # not the bytes Drive listed
                self.problems.append(f"{path.name}: {differs}; its Drive time is not used")
                drive = None
            known_at = drive.created if drive is not None else seen.get(digest)
            if known_at is None:
                self.unrecorded.append(path.name)
                continue
            # read with the time Velocity first had the file, so a report generated later is refused as a clock error
            reports.append(bd.read(raw, path.name, known_at))
        return reports

    def candidates(self, as_of: dt.datetime) -> list[Candidate]:
        """Active, valid, fresh runs that Velocity knew at ``as_of``, newest first."""
        as_of = as_utc(as_of, "as_of")
        known = [r for r in self.scan() if r.known_at is not None and r.known_at <= as_of]
        self._note()
        timely = [r for r in known if r.ok and r.generated_at is not None and r.generated_at <= as_of]
        active, aside = bd.active_runs(timely, fresh_at=as_of, stale_days=self.stale_days)  # TICKER_SHARED: fresh only
        # every known file that cannot be used, whatever time it claims (should-fix 7), and RUN_ID_CONFLICT files
        self.rejected = [*self.unreadable, *(r for r in known if not r.ok), *(r for r in aside if not r.ok)]
        self.set_aside = [r for r in aside if r.ok]
        asked: list[rq.ReportRequest] = []
        if self.requests is not None:
            asked, problems = rq.read_requests(self.requests, as_of)
            self.problems.extend(problems)
        newer_bad = [r for r in self.rejected if r.known_at is not None]  # known by as_of: never a look-ahead
        fresh = [r for r in active.values() if not bd.is_stale(r, as_of, self.stale_days)]
        return sorted((self._candidate(r, asked, newer_bad) for r in fresh),
                      key=lambda c: (c.generated_at, c.run_id), reverse=True)

    def _note(self) -> None:
        """Log once (until it changes) what keeps research out of view: a mirror that is not running shows here."""
        noted = (tuple(self.unrecorded), tuple(self.problems))
        if noted != self._noted and (self.unrecorded or self.problems):
            log.warning("research: %d report file(s) have no first-seen record yet and stay invisible until the mirror "
                        "records them (%s); %d record problem(s) (%s)", len(self.unrecorded),
                        ", ".join(self.unrecorded[:5]), len(self.problems), "; ".join(self.problems[:3]))
        self._noted = noted

    def _candidate(self, report: bd.Report, asked: list[rq.ReportRequest], rejected: list[bd.Report]) -> Candidate:
        inst = bd.section(report.data, "instrument")
        snapshot = bd.section(report.data, "market_snapshot")
        assert report.generated_at is not None and report.known_at is not None  # a valid report has both
        newer = _newer_rejected(report, rejected)
        return Candidate(
            run_id=report.run_id, framework=report.framework, engine_key=report.engine_key, ticker=report.ticker,
            isin=bd.normalize_isin(inst.get("isin")), company_key=report.company_key,
            security_id=self.securities.get(_security_key(report)), company_name=inst.get("company_name"),
            exchange=inst.get("exchange"), generated_at=report.generated_at, source_cutoff=report.source_cutoff,
            known_at=report.known_at, status=report.status, provisional=report.provisional,
            operator_selected=self.operator_selected,
            started_by=rq.started_by(report.ticker, report.generated_at, asked),
            price_basis=price_basis(snapshot.get("price_basis"), snapshot.get("price_timestamp_utc")),
            price_timestamp=bd.parse_time(snapshot.get("price_timestamp_utc")),
            verdict=bd.section(report.data, "scores").get("verdict"),
            scores=tuple(report.scores()), levels=tuple(report.levels()),
            warnings=tuple(sorted({i.code for i in report.issues} | ({NEWER_RUN_REJECTED} if newer else set()))),
            newer_rejected=newer, file_name=report.file_name, sha256=report.sha256,
        )


def _claimed(report: bd.Report) -> tuple[str, str, str | None, dt.datetime | None]:
    """The ticker, framework, ISIN and time a report claims: from its content, else from its file name (unreadable
    content)."""
    name = bd.parse_name(original_name(report.file_name))
    ticker = report.ticker or (name.ticker if name else "")
    framework = report.framework or (name.framework if name else "")
    isin = bd.normalize_isin(bd.section(report.data, "instrument").get("isin"))
    return ticker, framework, isin, report.generated_at or (name.stamp if name else None)


def _newer_rejected(run: bd.Report, rejected: Iterable[bd.Report]) -> tuple[str, ...]:
    """Rejected files that name the run's company (by ISIN when both have one, else by ticker) and framework (when
    they say one) with a later time, or, when they give no time, that arrived later (Juno's S06-P02 review,
    should-fix 4). Runs replace each other only within one company and framework (``botdata.active_runs``)."""
    assert run.generated_at is not None and run.known_at is not None
    run_isin = bd.normalize_isin(bd.section(run.data, "instrument").get("isin"))
    found = []
    for other in rejected:
        ticker, framework, isin, at = _claimed(other)
        if framework and framework != run.framework:
            continue
        same = isin == run_isin if isin and run_isin else ticker == run.ticker
        later = at > run.generated_at if at else other.known_at is not None and other.known_at > run.known_at
        if same and later:
            found.append(other.file_name)
    return tuple(sorted(set(found)))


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
    by_symbol = {r["symbol"]: r for r in rows if r.get("status") == "US"}
    out: dict[str, str] = {}
    for report in reports:
        row = by_symbol.get(report.ticker)
        name = bd.section(report.data, "instrument").get("company_name")
        name = name if isinstance(name, str) else ""  # a malformed file names no company: never a crash (S13-P06)
        if row and name and _same_name(name, row.get("ibkr_name", "")):
            out[_security_key(report)] = row["security_id"]
        else:  # every name left without a listing is logged (and listed if asked), never dropped silently
            miss = (f"{report.ticker}: report says {name!r}, universe says "
                    f"{(row.get('ibkr_name') if row else 'no US listing')!r}")
            log.warning("research run %s has no US listing: %s", report.run_id, miss)
            if unmatched is not None:
                unmatched.append(miss)
    return out


def listing_names_from_universe(rows: Iterable[Mapping[str, str]]) -> dict[str, str]:
    """security_id -> IBKR listing name (``ibkr_name``) of every US row of the universe file, the rows and the name
    ``securities_from_universe`` matches reports against. The research lookups pass it with the security's ISIN
    (``ResearchView.listing_name``; Juno's S06-P11 review, should-fix 4). A security whose rows give two different
    names is left out and logged: its lookups then go by the ISIN alone, the stricter one (fails closed)."""
    found: dict[str, set[str]] = {}
    for row in rows:
        sid, name = row.get("security_id"), row.get("ibkr_name")
        if row.get("status") == "US" and sid and isinstance(name, str) and name.strip():
            found.setdefault(sid, set()).add(name)
    split = sorted(sid for sid, names in found.items() if len(names) > 1)
    if split:
        log.warning("universe rows give %d security id(s) two IBKR names, left out of the research lookups: %s",
                    len(split), ", ".join(split[:5]))
    return {sid: next(iter(names)) for sid, names in found.items() if len(names) == 1}
