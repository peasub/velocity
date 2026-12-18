"""SI2601's S2603 typed reports (``stockbro.s2603.v1``): a read-only parser (S06-P14 task 2; RI-1..RI-3, ADR-010).

Since November SI2601 publishes company research as S2603 typed reports, one folder per run (not as BOT DATA). The
mirror (``s2603_archive.py``) keeps the files byte for byte with a first-seen time; this module reads them.

**It only reads and reports.** It decides no entry, reinterprets no ``NO_TRADE`` or veto, picks no setup, sets no
freshness rule, and has no network or broker import. A report's own words are kept as given: ``trade_permission``,
``trade_not_authorized``, the vetoes and each setup's ``state``. Mapping these to the research contract (which setup
gives entry, stop and exits; freshness; what ``NO_TRADE`` and ``WATCH_ONLY_NO_TRADE`` mean to the Orchestrator)
waits for Rowan's ADR-010 change and the operator's answer on S06-P14 (task 3; nothing here serves a trade).

Fail closed (a refused report has ``ok`` False and is never listed as a run):
- the schema version is not exactly ``stockbro.s2603.v1``, or the file is not a JSON object;
- ``run.run_id``, ``run.market_asof``, ``instrument.ticker``, ``exchange``, ``currency``, ``execution.setups``,
  ``execution.trade_permission``, ``vetoes`` or ``trade_not_authorized`` is missing or of the wrong type;
- the report is not reference only (``reference_only`` true, ``direct_order`` false);
- the exchange is not in ``US_EXCHANGES`` or the currency is not USD (only US-listed stocks are automated; AGENTS.md,
  operator decision D1);
- a setup price (watch zone, entry, stop, targets) is missing, not a JSON number, not above zero, or above
  ``MAX_PRICE``; the stop is not below the entry; or target 1 is not above the entry;
- the report is dated after the time Velocity first had it (a clock error: ``BAD_TIME``);
- its ``run.status`` or ``quality.publication_status`` says it is blocked or unpublished (``STATUS_BLOCKED``: any status
  holding ``BLOCKED`` or ``UNPUBLISHED``, such as ``QMS_BLOCKED_UNPUBLISHED``).

**Status is recorded, and not final is a warning** (Juno's S06-P14 round 1, P2-2). ``STATUS_NOT_FINAL`` is raised for a
``run.status`` outside ``FINAL_STATUSES`` and for a ``quality.publication_status`` that starts with ``PENDING`` (the
real fresh runs, NEXT and PACB, carry one). The parser neither serves nor hides such a report: **how ``PENDING_*`` and
other not-final runs may be served is Rowan's ADR-010 change to decide**, not this module.

Other warnings, all kept beside the levels the report gave, never repaired: ``WATCH_ZONE_INVERTED``,
``TARGET2_ORDER`` (target 2 not above target 1), ``STOP_FAR`` (the stop below ``STOP_FAR_FRACTION`` of the entry: a
stop that far away is not a usable risk level), ``GENERATED_AT_MISSING`` (without ``run.generated_at_utc`` only the
``market_asof`` date is checked against the first-seen time, so a close dated the first-seen day passes at any hour),
``PRICE_FROM_SPOT`` and ``PRICE_MISSING``. The ``integrity`` hashes are recorded as given, **never verified** against
the file, the QM audit or the receipt.

Prices are read with ``parse_float=Decimal``, so no float ever stands in for a price (ADR-007). A report's own
inconsistency that does not touch the levels it gives (a watch zone whose low is above its high) is kept as a
warning, never repaired.

**A READBACK copy is the same run** (same ``run_id``), never a second one: ``runs`` keeps the original as the run's
report and lists the READBACK beside it. Files are grouped by ``run_id`` whether they pass or not, and a run whose own
files disagree is set aside whole, never served from the file that passes (Juno's round 1, P2-1): a READBACK whose
levels or permission differ from the original (``READBACK_DIFFERS``), a second, different file under the same ``run_id``
(``RUN_ID_CONFLICT``), and any file of the run that is refused (the others get ``RUN_ID_CONFLICT``, or
``READBACK_DIFFERS`` when a READBACK is one side).
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import hashlib
import json
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any, Iterable

from velocity.data.bars import as_utc
from velocity.research.archive import first_seen

SCHEMA = "stockbro.s2603.v1"
FRAMEWORK = "S2603"
# The exchanges whose listings Velocity may trade (US-listed only; AGENTS.md, operator decision D1). Compared
# case-insensitively with spaces collapsed; anything else, TSX and TSXV included, is refused (fail closed).
US_EXCHANGES = frozenset({"NASDAQ", "NYSE", "NYSE AMERICAN", "NYSE ARCA", "CBOE BZX"})
MAX_PRICE = Decimal("1000000")  # a value range checked where data enters (S08-P08 lesson); no US stock trades there
# Statuses that need no warning. Small and explicit on purpose; anything else, and any publication_status starting
# PENDING, is STATUS_NOT_FINAL. Whether a not-final run may be served is the ADR-010 change's to decide (Rowan).
FINAL_STATUSES = frozenset({"FINAL_RESEARCH_REPORT"})
BLOCKED_WORDS = ("BLOCKED", "UNPUBLISHED")  # in run.status or quality.publication_status: refused (STATUS_BLOCKED)
PENDING_PREFIX = "PENDING"
STOP_FAR_FRACTION = Decimal("0.5")  # a stop below this share of the entry is STOP_FAR (a warning, never a refusal)
CLOCK_TOLERANCE = dt.timedelta(minutes=5)  # a report's own generated_at_utc may lead its first-seen time by this
_SETUP_PRICES = ("watch_zone_low", "watch_zone_high", "conditional_entry", "stop_reference", "target1_6m",
                 "target2_6m")
_SETUP_RATIOS = ("net_rr_target1", "net_rr_target2")  # may be negative (a target barely above the entry)
_FILE_KEY = "TYPED_REPORT"


@dataclass(frozen=True)
class Issue:
    code: str  # errors: NOT_JSON, WRONG_SCHEMA, MISSING, MALFORMED, NOT_REFERENCE_ONLY, NOT_US_LISTING, NOT_USD,
    #            BAD_LEVEL, LEVEL_ORDER, BAD_TIME, STATUS_BLOCKED, RUN_ID_CONFLICT, READBACK_DIFFERS;
    #            warnings: WATCH_ZONE_INVERTED, TARGET2_ORDER, STOP_FAR, STATUS_NOT_FINAL, GENERATED_AT_MISSING,
    #            PRICE_FROM_SPOT, PRICE_MISSING
    where: str
    detail: str
    error: bool


@dataclass(frozen=True)
class Setup:
    """One ``execution.setups`` entry as the report gave it. Prices are Decimal; ``state`` is the report's own word."""

    name: str
    state: str
    watch_zone_low: Decimal
    watch_zone_high: Decimal
    conditional_entry: Decimal
    stop_reference: Decimal
    target1_6m: Decimal
    target2_6m: Decimal
    net_rr_target1: Decimal | None
    net_rr_target2: Decimal | None


@dataclass(frozen=True)
class Report:
    """One typed-report file. ``known_at`` is the archive's first-seen time (None: not read with one). A refused file
    (``ok`` False) carries what could be read of its identity and no setups, so it can be listed with its reasons."""

    file_name: str
    sha256: str
    known_at: dt.datetime | None
    is_readback: bool
    run_id: str = ""
    framework: str = ""
    framework_version: str = ""
    market_asof: dt.date | None = None
    generated_at: dt.datetime | None = None
    status: str = ""
    reference_only: bool | None = None
    direct_order: bool | None = None
    ticker: str = ""
    issuer_name: str = ""
    exchange: str = ""
    currency: str = ""
    price: Decimal | None = None
    setups: tuple[Setup, ...] = ()
    trade_permission: str = ""
    trade_not_authorized: bool | None = None
    vetoes: tuple[str, ...] = ()
    confidence: str | None = None
    publication_status: str | None = None
    integrity: tuple[tuple[str, str], ...] = ()  # every "*sha256" the report's integrity block holds, as given
    issues: tuple[Issue, ...] = field(default=())

    @property
    def ok(self) -> bool:
        return not any(i.error for i in self.issues)

    @property
    def not_final(self) -> bool:
        """True when the report carries ``STATUS_NOT_FINAL``."""
        return any(i.code == "STATUS_NOT_FINAL" for i in self.issues)


@dataclass(frozen=True)
class Run:
    """One run (one ``run_id``): its report, and the READBACK copies of it, which are not runs of their own."""

    run_id: str
    report: Report  # the original; the earliest READBACK only when the original was never archived
    readbacks: tuple[Report, ...] = ()
    readback_only: bool = False


def is_readback_name(name: str) -> bool:
    return "READBACK" in name.upper()


def is_typed_report_name(name: str) -> bool:
    return name.lower().endswith(".json") and _FILE_KEY in name.upper()


def _exchange_key(exchange: str) -> str:
    return " ".join(exchange.upper().split())


def _price(value: Any) -> Decimal | None:
    """A JSON number above zero and at most ``MAX_PRICE`` as Decimal; None for anything else (text, bool, null, zero,
    negative, NaN, infinite, out of range)."""
    if isinstance(value, bool) or not isinstance(value, (Decimal, int)):
        return None
    number = Decimal(value)
    return number if number.is_finite() and Decimal(0) < number <= MAX_PRICE else None


def _number(value: Any) -> Decimal | None:
    """A finite JSON number (negative allowed), else None."""
    if isinstance(value, bool) or not isinstance(value, (Decimal, int)):
        return None
    number = Decimal(value)
    return number if number.is_finite() and abs(number) <= MAX_PRICE else None


def _refuse_constant(name: str) -> Any:
    raise ValueError(f"{name} is not a JSON number")  # NaN, Infinity: json.loads would accept them


def read(raw: bytes, file_name: str, known_at: dt.datetime | None = None) -> Report:
    """Read one typed-report file. Never raises on content: every problem is an ``Issue``. ``known_at`` is the time
    Velocity first had the file (``archive.first_seen``)."""
    digest = hashlib.sha256(raw).hexdigest()
    base = Report(file_name=file_name, sha256=digest, known_at=as_utc(known_at, "known_at") if known_at else None,
                  is_readback=is_readback_name(file_name))
    try:
        data = json.loads(raw.decode("utf-8"), parse_float=Decimal, parse_constant=_refuse_constant)
    except (UnicodeDecodeError, ValueError, RecursionError) as exc:
        return dataclasses.replace(base, issues=(Issue("NOT_JSON", "file", f"not valid JSON ({exc!s:.80})", True),))
    if not isinstance(data, dict):
        return dataclasses.replace(base, issues=(Issue("NOT_JSON", "file", "not a JSON object", True),))
    return _parse(data, base)


def _parse(data: dict[str, Any], base: Report) -> Report:
    issues: list[Issue] = []

    def err(code: str, where: str, detail: str) -> None:
        issues.append(Issue(code, where, detail, True))

    def warn(code: str, where: str, detail: str) -> None:
        issues.append(Issue(code, where, detail, False))

    if data.get("schema_version") != SCHEMA:
        err("WRONG_SCHEMA", "schema_version", f"must be exactly {SCHEMA}, not {str(data.get('schema_version'))[:40]!r}")

    def section(name: str, parent: dict[str, Any] = data) -> dict[str, Any]:
        value = parent.get(name)
        if isinstance(value, dict):
            return value
        err("MISSING" if value is None else "MALFORMED", name, "must be a JSON object")
        return {}

    def text(parent: dict[str, Any], key: str, where: str, required: bool) -> str:
        value = parent.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
        if required or value is not None:
            err("MISSING" if value is None else "MALFORMED", f"{where}.{key}", "must be a non-empty text")
        return ""

    def flag(parent: dict[str, Any], key: str, where: str) -> bool | None:
        value = parent.get(key)
        if isinstance(value, bool):
            return value
        err("MISSING" if value is None else "MALFORMED", f"{where}.{key}", "must be true or false")
        return None

    run, instrument, execution = section("run"), section("instrument"), section("execution")
    run_id = text(run, "run_id", "run", True)
    framework = text(run, "framework", "run", True)
    if framework and framework != FRAMEWORK:
        err("WRONG_SCHEMA", "run.framework", f"must be {FRAMEWORK}, not {framework[:20]!r}")
    asof_text = text(run, "market_asof", "run", True)
    market_asof: dt.date | None = None
    if asof_text:
        try:
            market_asof = dt.date.fromisoformat(asof_text) if len(asof_text) == 10 else None
        except ValueError:
            market_asof = None
        if market_asof is None:
            err("MALFORMED", "run.market_asof", "must be a date, YYYY-MM-DD")
    reference_only, direct_order = flag(run, "reference_only", "run"), flag(run, "direct_order", "run")
    if reference_only is False or direct_order is True:  # a report that is not reference only is refused (RI-3)
        err("NOT_REFERENCE_ONLY", "run", "reference_only must be true and direct_order false")
    generated_at = None
    if run.get("generated_at_utc") is None:
        warn("GENERATED_AT_MISSING", "run.generated_at_utc", "absent: only market_asof is checked against first-seen")
    else:
        try:
            parsed = dt.datetime.fromisoformat(str(run["generated_at_utc"]).replace("Z", "+00:00"))
            generated_at = parsed.astimezone(dt.timezone.utc) if parsed.tzinfo else None
        except ValueError:
            generated_at = None
        if generated_at is None:
            err("MALFORMED", "run.generated_at_utc", "must be an ISO time with a zone")

    ticker = text(instrument, "ticker", "instrument", True)
    exchange = text(instrument, "exchange", "instrument", True)
    currency = text(instrument, "currency", "instrument", True)
    if exchange and _exchange_key(exchange) not in US_EXCHANGES:
        err("NOT_US_LISTING", "instrument.exchange", f"{exchange[:30]!r} is not a US exchange; only US-listed stocks "
                                                      "are automated")
    if currency and currency.upper() != "USD":
        err("NOT_USD", "instrument.currency", f"{currency[:10]!r}: levels are read only in US dollars")
    price = _price(instrument.get("price"))
    if price is None and instrument.get("price") is not None:
        err("BAD_LEVEL", "instrument.price", "must be a number above zero")
    elif price is None:
        price = _price(execution.get("spot"))
        if price is None:
            warn("PRICE_MISSING", "instrument.price", "no price in the report; none is filled in")
        else:
            warn("PRICE_FROM_SPOT", "instrument.price", "no instrument.price; execution.spot is given instead")

    permission = text(execution, "trade_permission", "execution", True)
    authorized = flag(execution, "trade_not_authorized", "execution")
    vetoes_raw = execution.get("vetoes")
    vetoes: tuple[str, ...] = ()
    if isinstance(vetoes_raw, list) and all(isinstance(v, str) for v in vetoes_raw):
        vetoes = tuple(vetoes_raw)
    else:
        err("MISSING" if vetoes_raw is None else "MALFORMED", "execution.vetoes", "must be a list of texts")

    setups = _setups(execution.get("setups"), err, warn)
    quality = data.get("quality") if isinstance(data.get("quality"), dict) else {}
    integrity_block = data.get("integrity") if isinstance(data.get("integrity"), dict) else {}
    status = text(run, "status", "run", False)
    publication = quality.get("publication_status") if isinstance(quality.get("publication_status"), str) else None
    shown = " ".join(x for x in (status, publication or "") if x).upper()
    if any(word in shown for word in BLOCKED_WORDS):
        err("STATUS_BLOCKED", "run.status", f"status {status[:60]!r} / publication {str(publication)[:60]!r} says "
                                            "blocked or unpublished")
    elif status not in FINAL_STATUSES or (publication or "").upper().startswith(PENDING_PREFIX):
        warn("STATUS_NOT_FINAL", "run.status", f"status {status[:60]!r}, publication_status "
                                               f"{str(publication)[:60]!r}: not a final, published report")

    if base.known_at is not None:  # a report dated after Velocity first had it is a clock error: never served
        if market_asof is not None and market_asof > base.known_at.date():
            err("BAD_TIME", "run.market_asof", f"{market_asof} is after the time Velocity first had the file")
        if generated_at is not None and generated_at > base.known_at + CLOCK_TOLERANCE:
            err("BAD_TIME", "run.generated_at_utc", "is after the time Velocity first had the file")

    def optional_text(value: Any) -> str | None:
        return value if isinstance(value, str) and value else None

    ok = not any(i.error for i in issues)
    return dataclasses.replace(
        base, run_id=run_id, framework=framework, framework_version=text(run, "framework_version", "run", False),
        market_asof=market_asof, generated_at=generated_at, status=status,
        reference_only=reference_only, direct_order=direct_order, ticker=ticker,
        issuer_name=text(instrument, "issuer_name", "instrument", False), exchange=exchange, currency=currency,
        price=price, setups=setups if ok else (), trade_permission=permission, trade_not_authorized=authorized,
        vetoes=vetoes, confidence=optional_text(quality.get("confidence")),
        publication_status=optional_text(quality.get("publication_status")),
        integrity=tuple(sorted((k, v) for k, v in integrity_block.items()
                               if k.endswith("sha256") and isinstance(v, str))),
        issues=tuple(issues))


def _setups(value: Any, err: Any, warn: Any) -> tuple[Setup, ...]:
    if not isinstance(value, list) or not value:
        err("MISSING" if value is None else "MALFORMED", "execution.setups", "must be a non-empty list")
        return ()
    setups: list[Setup] = []
    for index, entry in enumerate(value):
        where = f"execution.setups[{index}]"
        if not isinstance(entry, dict):
            err("MALFORMED", where, "must be a JSON object")
            continue
        name = entry.get("name") if isinstance(entry.get("name"), str) and entry.get("name") else ""
        state = entry.get("state") if isinstance(entry.get("state"), str) and entry.get("state") else ""
        for key, got in (("name", name), ("state", state)):
            if not got:
                err("MISSING", f"{where}.{key}", "must be a non-empty text")
        prices: dict[str, Decimal] = {}
        for key in _SETUP_PRICES:
            price = _price(entry.get(key))
            if price is None:
                err("BAD_LEVEL", f"{where}.{key}", "missing, not a JSON number, or not above zero (and under the cap)")
            else:
                prices[key] = price
        ratios = {key: _number(entry.get(key)) for key in _SETUP_RATIOS}
        for key, ratio in ratios.items():
            if ratio is None and entry.get(key) is not None:
                err("BAD_LEVEL", f"{where}.{key}", "must be a JSON number")
        if len(prices) < len(_SETUP_PRICES) or not name or not state:
            continue
        if prices["stop_reference"] >= prices["conditional_entry"]:
            err("LEVEL_ORDER", where, "stop_reference must be below conditional_entry")
        if prices["target1_6m"] <= prices["conditional_entry"]:
            err("LEVEL_ORDER", where, "target1_6m must be above conditional_entry")
        if prices["target2_6m"] <= prices["target1_6m"]:
            warn("TARGET2_ORDER", where, "target2_6m is not above target1_6m; kept as the report gave it")
        if prices["stop_reference"] < prices["conditional_entry"] * STOP_FAR_FRACTION:
            warn("STOP_FAR", where, f"stop_reference is below {STOP_FAR_FRACTION * 100:.0f}% of conditional_entry: not a usable "
                                    "risk level; kept as the report gave it")
        if prices["watch_zone_low"] > prices["watch_zone_high"]:
            warn("WATCH_ZONE_INVERTED", where, "watch_zone_low is above watch_zone_high; kept as the report gave it")
        setups.append(Setup(
            name=name, state=state, watch_zone_low=prices["watch_zone_low"], watch_zone_high=prices["watch_zone_high"],
            conditional_entry=prices["conditional_entry"], stop_reference=prices["stop_reference"],
            target1_6m=prices["target1_6m"], target2_6m=prices["target2_6m"],
            net_rr_target1=ratios["net_rr_target1"], net_rr_target2=ratios["net_rr_target2"]))
    return tuple(setups)


# ----------------------------------------------------------------------------------------------------- runs

def _levels(report: Report) -> tuple[Any, ...]:
    """What a READBACK must repeat from its original: identity, permission, vetoes and every setup."""
    return (report.ticker, report.market_asof, report.trade_permission, report.trade_not_authorized, report.vetoes,
            report.setups)


def _with(report: Report, issue: Issue) -> Report:
    return dataclasses.replace(report, issues=(*report.issues, issue))


def runs(reports: Iterable[Report]) -> tuple[list[Run], list[Report]]:
    """(runs, refused): one ``Run`` per ``run_id`` whose files all pass, and every report that is not served, with its
    reasons. Reports are grouped by ``run_id`` **whether they pass or not**: a run whose own files disagree is set aside
    whole and never served from the file that passes (Juno's S06-P14 round 1, P2-1). A READBACK is part of its run,
    never a run of its own. The group is set aside when:
    - any of its files is refused (the others get ``RUN_ID_CONFLICT``, or ``READBACK_DIFFERS`` when one side is a
      READBACK);
    - two different originals carry the ``run_id`` (``RUN_ID_CONFLICT``);
    - a READBACK differs from the original in identity, permission, vetoes or levels (``READBACK_DIFFERS``).
    A file with no readable ``run_id`` is refused on its own. Sorted by ticker, ``market_asof`` and ``run_id``."""
    refused: list[Report] = []
    by_run: dict[str, list[Report]] = {}
    for r in reports:
        if r.run_id:
            by_run.setdefault(r.run_id, []).append(r)
        else:
            refused.append(r)
    active: list[Run] = []
    for run_id, group in sorted(by_run.items()):
        group.sort(key=lambda r: (r.known_at or dt.datetime.max.replace(tzinfo=dt.timezone.utc), r.file_name))
        bad = [r for r in group if not r.ok]
        if bad:
            why = ", ".join(sorted({i.code for r in bad for i in r.issues if i.error}))
            for r in group:
                if r.ok:
                    code = "READBACK_DIFFERS" if r.is_readback or any(x.is_readback for x in bad) else "RUN_ID_CONFLICT"
                    r = _with(r, Issue(code, "run.run_id", f"another file of {run_id} is refused ({why}): the whole "
                                       "run is set aside", True))
                refused.append(r)
            continue
        originals = [r for r in group if not r.is_readback]
        readbacks = [r for r in group if r.is_readback]
        if len({r.sha256 for r in originals}) > 1:
            refused += [_with(r, Issue("RUN_ID_CONFLICT", "run.run_id", f"{len(originals)} different files carry "
                                       f"{run_id}", True)) for r in group]
            continue
        primary = originals[0] if originals else readbacks[0]
        beside = [r for r in group if r is not primary and r.sha256 != primary.sha256]
        if any(_levels(r) != _levels(primary) for r in beside):
            refused += [_with(r, Issue("READBACK_DIFFERS", "run.run_id", f"a READBACK of {run_id} differs from the "
                                       "report in identity, permission, vetoes or levels", True)) for r in group]
            continue
        active.append(Run(run_id=run_id, report=primary, readbacks=tuple(beside), readback_only=not originals))
    active.sort(key=lambda x: (x.report.ticker, x.report.market_asof or dt.date.min, x.run_id))
    return active, sorted(refused, key=lambda r: (r.file_name, r.sha256))


def newest_per_ticker(found: Iterable[Run]) -> dict[str, Run]:
    """The run with the latest ``market_asof`` per ticker (then the latest first-seen time). A listing aid for reports:
    which run serves a trade, if any, is the ADR-010 change's to say."""
    newest: dict[str, Run] = {}
    for r in found:
        key = (r.report.market_asof or dt.date.min, r.report.known_at or dt.datetime.min.replace(tzinfo=dt.timezone.utc))
        cur = newest.get(r.report.ticker)
        if cur is None or key > (cur.report.market_asof or dt.date.min,
                                 cur.report.known_at or dt.datetime.min.replace(tzinfo=dt.timezone.utc)):
            newest[r.report.ticker] = r
    return newest


# --------------------------------------------------------------------------------------------------- archive

@dataclass
class ArchiveRead:
    reports: list[Report] = field(default_factory=list)
    unrecorded: list[str] = field(default_factory=list)  # typed reports with no first-seen record yet: not read
    unreadable: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)


def json_files(folder: Path) -> list[Path]:
    """The regular ``.json`` files of ``folder``, the extension in any case (``a.JSON`` too), in name order. Raises
    ``OSError`` when the folder cannot be listed."""
    return [p for p in sorted(Path(folder).iterdir())
            if p.suffix.lower() == ".json" and not p.name.startswith(".") and p.is_file()]


def read_archive(archive: Path) -> ArchiveRead:
    """Every typed report in the archive, each read with the time Velocity first had it (``archive.first_seen``). Only
    reads: no lock, no write. A file with no valid first-seen record is listed in ``unrecorded`` and not read."""
    archive = Path(archive)
    seen, problems = first_seen(archive)
    found = ArchiveRead(problems=list(problems))
    try:
        files = json_files(archive) if archive.is_dir() else []
    except OSError as exc:
        found.problems.append(f"the archive cannot be listed ({type(exc).__name__}); no report was read")
        return found
    for path in files:
        if not is_typed_report_name(path.name):
            continue
        try:
            raw = path.read_bytes()
        except OSError:
            found.unreadable.append(path.name)
            continue
        known_at = seen.get(hashlib.sha256(raw).hexdigest())
        if known_at is None:
            found.unrecorded.append(path.name)
            continue
        found.reports.append(read(raw, path.name, known_at))
    return found
