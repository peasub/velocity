"""BOT DATA reports: the operator's research contract ``stockbro.botdata.v1`` (S06-P01; RI-1..RI-6, D13, D14).

Velocity reads the reports as they come and never asks for a format change (D13, 2026-10-11: "feel free to
use any format"):
- both file-name patterns are read, and a file is identified by its content (``run_id``, ticker,
  ``generated_at_utc``), not by its name;
- every score is converted to out of 10, with the original value and scale kept (D14, 2026-10-12);
- price levels are parsed out of the plan's text; the original wording is kept, and a level is marked
  uncertain when the text holds more than one price. A level next to a non-US currency gives no price, and a
  report whose ``instrument.currency`` is not USD gives only uncertain levels (fail closed; Juno's S06-P01 review);
- a report is reference only. A file that does not say so is rejected (fail closed, RI-3).
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import hashlib
import json
import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Iterable

SCHEMA = "stockbro.botdata.v1"
FINAL_STATUSES = frozenset({"FULL_REPORT", "FULL_VALIDATION", "FINAL"})
PROBABILITY_TOLERANCE = Decimal("0.5")
STALE_DAYS = 14  # PROPOSED knob (ADR-002): a report older than this no longer supports a new entry

# <TICKER>_S2601_BOTDATA_2026-09-26T082128Z.json (contract §4) and
# BOT_DATA_<TICKER>_S2601_v1.4.2_20261008T012535Z.json (used since 2026-10-05).
_OLD_NAME = re.compile(r"^(?P<ticker>[A-Z0-9.]+)_(?P<framework>[A-Z]+\d{4})_BOTDATA_"
                       r"(?P<stamp>\d{4}-\d{2}-\d{2}T\d{6}Z)\.json$")
_NEW_NAME = re.compile(r"^BOT_DATA_(?P<ticker>[A-Z0-9.]+)_(?P<framework>[A-Z]+\d{4})_v(?P<version>[\d.]+)_"
                       r"(?P<stamp>\d{8}T\d{6}Z)\.json$")
_ENGINE = re.compile(r"^(?P<framework>[A-Z]+\d{4})\b.*?\bv(?P<version>\d+(?:\.\d+)*)")
_NUM = r"(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)(?![\d,]*\d)"  # "1,234.50" or "1234.50"
_PRICE = re.compile(rf"\$\s?{_NUM}")
_RANGE_TAIL = re.compile(rf"\s*(?:-|–|—|\bto\b)\s*(\$\s?)?{_NUM}")
# What makes a bare second number a duration or a percentage, not a price: "$40 - 3 weeks", "$5 - 10% below".
_NOT_PRICE = re.compile(r"\s*(?:%|percent|pct\b|x\b|times\b|(?:trading\s+)?(?:days?|weeks?|wks?|months?|years?"
                        r"|hours?|minutes?|sessions?|bars?|[dwmy])\b)", re.IGNORECASE)
# A currency other than the US dollar anywhere in the text: "C$5.72", "A$12", "CA$", "€5", "£5", "5.72 CAD".
_FOREIGN = re.compile(r"(?<![A-Za-z])(?!US\$)[A-Za-z]{1,3}\$|[€£¥₹₩]|\b(?:CAD|AUD|EUR|GBP|CHF|JPY|HKD|NZD|SGD|"
                      r"CNY|RMB|SEK|NOK|DKK|ILS|INR|KRW|ZAR|MXN|BRL|TWD)\b")
# Sections and fields whose JSON type the code relies on; a present value of another type is MALFORMED.
_DICTS = ("run", "instrument", "scores", "framework_specific", "forecasts", "tactical_plan", "technicals",
          "market_snapshot")
_LISTS = (("scores", "factor_scores"), ("tactical_plan", "targets"), ("technicals", "support_levels"),
          ("technicals", "resistance_levels"))
_STRS = (("run", "run_id"), ("run", "framework"), ("run", "analysis_status"), ("run", "engine_version"),
         ("run", "supersedes_run_id"), ("instrument", "ticker"), ("instrument", "company_name"),
         ("instrument", "exchange"), ("instrument", "currency"))


@dataclass(frozen=True)
class Issue:
    code: str  # MALFORMED, WRONG_SCHEMA, MISSING, NOT_REFERENCE_ONLY, BAD_TIME, SCORE_RANGE, BAD_PROBABILITIES,
    #            ENGINE_VERSION, PROVISIONAL, NAME_MISMATCH, UNKNOWN_NAME, DUPLICATE, RUN_ID_CONFLICT, SUPERSEDED,
    #            SUPERSEDES_OTHER, SUPERSEDES_UNKNOWN, SUPERSEDES_CYCLE, STALE
    where: str
    detail: str
    error: bool  # an error rejects the report; a warning keeps it with the warning recorded


@dataclass(frozen=True)
class Score:
    """One score out of 10 (D14), with the value and scale exactly as the report gave them."""

    name: str
    out_of_10: Decimal
    raw: Decimal
    scale: int


@dataclass(frozen=True)
class Level:
    """A price level parsed from the plan's text, in US dollars. ``certain`` is False when the text holds several
    prices or the report's currency is not USD; ``low`` and ``high`` are None when no US-dollar price is named."""

    name: str
    text: str
    low: Decimal | None
    high: Decimal | None
    certain: bool


@dataclass(frozen=True)
class FileName:
    pattern: str  # "contract" (§4) or "versioned"
    ticker: str
    framework: str
    version: str | None
    stamp: dt.datetime


@dataclass
class Report:
    file_name: str
    sha256: str
    known_at: dt.datetime | None
    data: dict[str, Any]
    issues: list[Issue] = field(default_factory=list)
    run_id: str = ""
    framework: str = ""
    ticker: str = ""
    generated_at: dt.datetime | None = None
    source_cutoff: dt.datetime | None = None
    engine_version: str | None = None
    engine_key: str | None = None  # "S2601 v1.4.2": scores compare only within one key (RI-6)
    status: str = ""
    supersedes: str | None = None

    @property
    def ok(self) -> bool:
        return not any(issue.error for issue in self.issues)

    @property
    def provisional(self) -> bool:
        """Anything but a full, final report is provisional evidence (RI-4)."""
        return self.status not in FINAL_STATUSES

    @property
    def company_key(self) -> str:
        """Which company the run is about: its valid, normalized ISIN, else "TICKER:<ticker>" (a weaker key: "TLX" is
        both Talanx and Telix, ADR-009). Reruns supersede each other only within one company and framework."""
        isin = normalize_isin(section(self.data, "instrument").get("isin"))
        return isin or f"TICKER:{self.ticker}"

    @property
    def identity(self) -> dict[str, str | None]:
        """What security resolution needs (velocity.data.universe.resolve)."""
        inst = section(self.data, "instrument")
        return {"symbol": self.ticker, "isin": normalize_isin(inst.get("isin")), "cusip": inst.get("cusip"),
                "name": inst.get("company_name"), "exchange": inst.get("exchange"), "currency": inst.get("currency")}

    def scores(self) -> list[Score]:
        return report_scores(self.data)

    def levels(self) -> list[Level]:
        return report_levels(self.data)


# --------------------------------------------------------------------------- small parsers


def section(data: Any, key: str) -> dict[str, Any]:
    """``data[key]`` when it is a JSON object, else {}. ``check`` records a present non-object as MALFORMED."""
    value = data.get(key) if isinstance(data, dict) else None
    return value if isinstance(value, dict) else {}


def items(data: dict[str, Any], key: str) -> list[Any]:
    """``data[key]`` when it is a JSON list, else []. ``check`` records a present non-list as MALFORMED."""
    value = data.get(key)
    return value if isinstance(value, list) else []


def parse_name(name: str) -> FileName | None:
    old = _OLD_NAME.match(name)
    if old:
        stamp = dt.datetime.strptime(old["stamp"], "%Y-%m-%dT%H%M%SZ").replace(tzinfo=dt.timezone.utc)
        return FileName("contract", old["ticker"], old["framework"], None, stamp)
    new = _NEW_NAME.match(name)
    if new:
        stamp = dt.datetime.strptime(new["stamp"], "%Y%m%dT%H%M%SZ").replace(tzinfo=dt.timezone.utc)
        return FileName("versioned", new["ticker"], new["framework"], new["version"], stamp)
    return None


def parse_time(value: Any) -> dt.datetime | None:
    """An ISO time with an explicit zone, as UTC; None for anything else (a time without a zone is ambiguous)."""
    if not isinstance(value, str):
        return None
    try:
        parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed.astimezone(dt.timezone.utc) if parsed.tzinfo else None


def engine_key(engine_version: Any) -> str | None:
    """The framework and version that scores are compared within, from the leading part of the engine string:
    "S2601 v1.4.2 | Math v1.2" -> "S2601 v1.4.2"; "S2601 Math & Validation Core v1.2 + Gem Purity v2.0" ->
    "S2601 v1.2" (the leading layer's version, INFERRED as the release; ADR-010)."""
    if not isinstance(engine_version, str):
        return None
    match = _ENGINE.match(re.split(r"[|+;]", engine_version)[0].strip())
    return f"{match['framework']} v{match['version']}" if match else None


def number(value: Any) -> Decimal | None:
    """A JSON number as Decimal (through its text, so 62.85 stays 62.85); None for anything else."""
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return None
    try:
        result = Decimal(str(value))
    except InvalidOperation:
        return None
    return result if result.is_finite() else None


def _decimal(text: str) -> Decimal:
    return Decimal(text.replace(",", ""))


def parse_level(name: str, text: Any) -> Level | None:
    """Price levels out of plan text: "Observational reset $5.72-$6.35 only" -> 5.72 to 6.35, certain.

    Fails closed (Juno's S06-P01 review, finding 2): "$1,234.50" is 1234.50; "a - b" is a range only when b is a
    price too ("$40 - 3 weeks" and "$5 - 10% below" are the single price 40 and 5); a text that names a currency
    other than the US dollar ("C$5.72", "€5") gives no price at all, never a US-dollar level marked certain."""
    if not isinstance(text, str) or not text.strip():
        return None
    if _FOREIGN.search(text):
        return Level(name, text, None, None, certain=False)
    found: list[tuple[Decimal, Decimal]] = []
    pos = 0
    while match := _PRICE.search(text, pos):
        first, pos = _decimal(match[1]), match.end()
        tail = _RANGE_TAIL.match(text, pos)
        if tail and (tail[1] or not _NOT_PRICE.match(text, tail.end())):
            low, high = sorted((first, _decimal(tail[2])))
            found.append((low, high))
            pos = tail.end()
        else:
            found.append((first, first))
    low, high = found[0] if found else (None, None)
    return Level(name, text, low, high, certain=len(found) == 1)


# --------------------------------------------------------------------------- scores and levels


def report_scores(data: dict[str, Any]) -> list[Score]:
    """Every numeric score in the report, out of 10 (D14). ``_0_100`` scores are divided by 10."""
    out: list[Score] = []

    def add(name: str, value: Any, scale: int) -> None:
        raw = number(value)
        if raw is not None:
            out.append(Score(name, raw / 10 if scale == 100 else raw, raw, scale))

    for name in ("scores", "framework_specific"):
        for key, value in section(data, name).items():
            if key.endswith("_0_100"):
                add(f"{name}.{key[:-6]}", value, 100)
            elif key.endswith("_0_10"):
                add(f"{name}.{key[:-5]}", value, 10)
    for factor in items(section(data, "scores"), "factor_scores"):
        if isinstance(factor, dict):
            add(f"factor.{factor.get('name', '?')}", factor.get("score_0_10"), 10)
    return out


def report_levels(data: dict[str, Any]) -> list[Level]:
    """The plan's levels: entries and stop parsed from text, targets and support/resistance as given. When the
    report's ``instrument.currency`` is given and is not USD, every level is uncertain (finding 2)."""
    plan = section(data, "tactical_plan")
    levels = [lvl for key in ("preferred_entry", "secondary_entry", "breakout_entry", "invalidation_stop")
              if (lvl := parse_level(key, plan.get(key))) is not None]
    for target in items(plan, "targets"):
        price = number(target.get("price")) if isinstance(target, dict) else None
        if price is not None:
            levels.append(Level(f"target.{target.get('label', '?')}", str(target.get("condition") or ""), price, price, True))
    tech = section(data, "technicals")
    for key in ("support_levels", "resistance_levels"):
        for value in items(tech, key):
            price = number(value)
            if price is not None:
                levels.append(Level(key[:-7], "", price, price, True))
    currency = section(data, "instrument").get("currency")
    if currency is not None and str(currency).strip().upper() != "USD":
        levels = [dataclasses.replace(lvl, certain=False) for lvl in levels]
    return levels


# --------------------------------------------------------------------------- one report

_ISIN = re.compile(r"[A-Z]{2}[A-Z0-9]{9}[0-9]")


def normalize_isin(value: object) -> str | None:
    """The ISIN upper-cased and stripped, or None unless it is 12 characters with a valid ISO 6166 check digit.
    A placeholder such as "N/A" would otherwise be one company key for every report that uses it, and a padded or
    lower-case ISIN would split one company into two (Juno's S05-P09 review, N6)."""
    if not isinstance(value, str):
        return None
    isin = value.strip().upper()
    if not _ISIN.fullmatch(isin):
        return None
    digits = "".join(str(int(ch, 36)) for ch in isin[:-1])  # letters become 10..35
    total = 0
    for i, ch in enumerate(reversed(digits)):  # Luhn, doubling every other digit from the right of the payload
        d = int(ch) * 2 if i % 2 == 0 else int(ch)
        total += d - 9 if d > 9 else d
    return isin if (10 - total % 10) % 10 == int(isin[-1]) else None



def check(data: Any, file_name: str = "") -> list[Issue]:
    """Validate one parsed report against the contract. Errors reject it; warnings are kept with it."""
    if not isinstance(data, dict):
        return [Issue("MALFORMED", "", "the file is not a JSON object", True)]
    issues: list[Issue] = []

    def err(code: str, where: str, detail: str) -> None:
        issues.append(Issue(code, where, detail, True))

    def warn(code: str, where: str, detail: str) -> None:
        issues.append(Issue(code, where, detail, False))

    for key in _DICTS:
        if data.get(key) is not None and not isinstance(data[key], dict):
            err("MALFORMED", key, f"must be an object, got {type(data[key]).__name__}")
    for outer, key in _LISTS:
        value = section(data, outer).get(key)
        if value is not None and not isinstance(value, list):
            err("MALFORMED", f"{outer}.{key}", f"must be a list, got {type(value).__name__}")
    for outer, key in _STRS:
        value = section(data, outer).get(key)
        if value is not None and not isinstance(value, str):
            err("MALFORMED", f"{outer}.{key}", f"must be text, got {type(value).__name__}")

    if data.get("schema_version") != SCHEMA:
        err("WRONG_SCHEMA", "schema_version", f"expected {SCHEMA}, got {data.get('schema_version')!r}")
    run = section(data, "run")
    inst = section(data, "instrument")
    for where, value in (("run.run_id", run.get("run_id")), ("run.framework", run.get("framework")),
                         ("run.generated_at_utc", run.get("generated_at_utc")), ("instrument.ticker", inst.get("ticker"))):
        if not value:
            err("MISSING", where, "required")
    if run.get("reference_only") is not True or run.get("do_not_treat_as_direct_order") is not True:
        err("NOT_REFERENCE_ONLY", "run", "a report must say reference_only and do_not_treat_as_direct_order (RI-3)")

    generated = parse_time(run.get("generated_at_utc"))
    if run.get("generated_at_utc") and generated is None:
        err("BAD_TIME", "run.generated_at_utc", f"not an ISO time with a zone: {run.get('generated_at_utc')!r}")
    cutoff = parse_time(run.get("source_cutoff_utc"))
    if run.get("source_cutoff_utc") is not None and cutoff is None:
        err("BAD_TIME", "run.source_cutoff_utc", f"not an ISO time with a zone: {run.get('source_cutoff_utc')!r}")
    if generated and cutoff and cutoff > generated:
        err("BAD_TIME", "run.source_cutoff_utc", "the evidence cutoff is after the report was generated (look-ahead)")

    if engine_key(run.get("engine_version")) is None:
        warn("ENGINE_VERSION", "run.engine_version",
             f"no recognisable engine version ({run.get('engine_version')!r}); its scores compare with no other run")
    if not isinstance(run.get("analysis_status"), str) or run["analysis_status"] not in FINAL_STATUSES:
        warn("PROVISIONAL", "run.analysis_status", f"{run.get('analysis_status')!r}: provisional evidence only (RI-4)")

    for name in ("scores", "framework_specific"):
        for key, value in section(data, name).items():
            top = 100 if key.endswith("_0_100") else 10 if key.endswith("_0_10") else None
            raw = number(value)
            if top is not None and value is not None and (raw is None or not 0 <= raw <= top):
                err("SCORE_RANGE", f"{name}.{key}", f"{value!r} is not between 0 and {top}")
    for i, factor in enumerate(items(section(data, "scores"), "factor_scores")):
        raw = number(factor.get("score_0_10")) if isinstance(factor, dict) else None
        if raw is None or not 0 <= raw <= 10:
            err("SCORE_RANGE", f"scores.factor_scores[{i}]", "score_0_10 must be between 0 and 10")

    for horizon, branches in section(data, "forecasts").items():
        if not isinstance(branches, dict):
            continue
        probs = [number(b.get("probability_pct")) for b in branches.values() if isinstance(b, dict) and "probability_pct" in b]
        if probs and (None in probs or abs(sum(p for p in probs if p is not None) - 100) > PROBABILITY_TOLERANCE):
            warn("BAD_PROBABILITIES", f"forecasts.{horizon}", "scenario probabilities do not sum to 100")

    if inst.get("isin") not in (None, "") and normalize_isin(inst.get("isin")) is None:
        warn("BAD_ISIN", "instrument.isin", f"{inst.get('isin')!r} is not a valid ISIN; the run is matched by ticker")

    parsed = parse_name(file_name) if file_name else None
    if file_name and parsed is None:
        warn("UNKNOWN_NAME", "file", f"{file_name!r} matches neither naming pattern; identified by content")
    elif parsed and isinstance(inst.get("ticker"), str) and inst["ticker"] and parsed.ticker != inst["ticker"]:
        warn("NAME_MISMATCH", "file", f"file name says {parsed.ticker}, content says {inst.get('ticker')}")
    return issues


def read(raw: bytes, file_name: str, known_at: dt.datetime | None = None) -> Report:
    """Parse and validate one BOT DATA file. Never raises on bad content: problems become issues (a wrongly typed
    section or field is MALFORMED, and so is JSON nested too deeply to parse; Juno's S06-P01 review, finding 1)."""
    digest = hashlib.sha256(raw).hexdigest()
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError) as exc:
        return Report(file_name, digest, known_at, {}, [Issue("MALFORMED", "file", f"not valid JSON: {exc!s:.200}", True)])
    report = Report(file_name, digest, known_at, data if isinstance(data, dict) else {}, check(data, file_name))
    run = section(report.data, "run")

    def text(value: Any) -> str:
        return value if isinstance(value, str) else ""

    report.run_id = text(run.get("run_id"))
    report.framework = text(run.get("framework"))
    report.ticker = text(section(report.data, "instrument").get("ticker"))
    report.generated_at = parse_time(run.get("generated_at_utc"))
    report.source_cutoff = parse_time(run.get("source_cutoff_utc"))
    report.engine_version = run.get("engine_version")
    report.engine_key = engine_key(run.get("engine_version"))
    report.status = text(run.get("analysis_status"))
    report.supersedes = text(run.get("supersedes_run_id")) or None
    return report


def read_file(path: Path, known_at: dt.datetime | None = None) -> Report:
    path = Path(path)
    return read(path.read_bytes(), path.name, known_at)


# --------------------------------------------------------------------------- an archive of reports


def is_stale(report: Report, as_of: dt.datetime, max_age_days: int = STALE_DAYS) -> bool:
    """True when the report is too old to support a new entry on ``as_of`` (stale research guard, S12). A naive
    ``as_of`` is refused (ADR-008; Juno's S05-P12 review, finding 4)."""
    from velocity.data.bars import as_utc
    as_of = as_utc(as_of, "as_of")
    return report.generated_at is None or as_of - report.generated_at > dt.timedelta(days=max_age_days)


def _supersede_links(usable: dict[str, Report]) -> dict[str, str]:
    """run_id -> the run_id it supersedes, for the links that count: the named run is known and is the same company
    and framework. A link to another company or framework, to an unknown run, to itself or around a cycle is
    ignored with a warning, so that run falls back to "latest wins" (Juno's S06-P01 review, finding 3)."""
    links: dict[str, str] = {}
    for report in usable.values():
        if not report.supersedes:
            continue
        target = usable.get(report.supersedes)
        if report.supersedes == report.run_id:
            report.issues.append(Issue("SUPERSEDES_CYCLE", "run.supersedes_run_id", "a run supersedes itself", False))
        elif target is None:
            report.issues.append(Issue("SUPERSEDES_UNKNOWN", "run.supersedes_run_id",
                                       f"{report.supersedes!r} is not a usable run Velocity has", False))
        elif (target.company_key, target.framework) != (report.company_key, report.framework):
            report.issues.append(Issue("SUPERSEDES_OTHER", "run.supersedes_run_id",
                                       f"{report.supersedes} is another company or framework; ignored", False))
        else:
            links[report.run_id] = report.supersedes
    in_cycle: set[str] = set()
    for start in links:
        path, node = [start], links[start]
        while node in links and node not in path:
            path.append(node)
            node = links[node]
        if node in path:
            in_cycle.update(path[path.index(node):])
    for run_id in sorted(in_cycle):
        usable[run_id].issues.append(Issue("SUPERSEDES_CYCLE", "run.supersedes_run_id",
                                           f"supersedes_run_id links form a cycle: {sorted(in_cycle)}", False))
        del links[run_id]
    return links


def active_runs(reports: Iterable[Report]) -> tuple[dict[tuple[str, str], Report], list[Report]]:
    """The run Velocity uses for each (company, framework), and the rest with the reason they were set aside.

    Rejected reports are set aside. An identical copy of a run already seen is a DUPLICATE; two different files with
    one run_id are a RUN_ID_CONFLICT (an error) and every file of that run is set aside until the operator resolves
    it (finding 4). A run named in a valid ``supersedes_run_id`` link (same company and framework) is SUPERSEDED.
    Otherwise the latest ``generated_at_utc`` wins."""
    usable: dict[str, Report] = {}
    copies: dict[str, list[Report]] = {}
    aside: list[Report] = []
    for report in reports:
        if not report.ok:
            aside.append(report)
        elif report.run_id in copies:
            copies[report.run_id].append(report)
        else:
            copies[report.run_id] = [report]
    for run_id, group in copies.items():
        first = group[0]
        if len({r.sha256 for r in group}) > 1:
            names = sorted(r.file_name for r in group)
            for report in group:
                report.issues.append(Issue("RUN_ID_CONFLICT", "run.run_id",
                                           f"different files share run_id {run_id!r}: {names}", True))
            aside.extend(group)
            continue
        usable[run_id] = first
        for report in group[1:]:
            report.issues.append(Issue("DUPLICATE", "run.run_id", f"an identical copy of {first.file_name}", False))
            aside.append(report)
    replaced = set(_supersede_links(usable).values())
    active: dict[tuple[str, str], Report] = {}
    for report in sorted(usable.values(), key=lambda r: (r.generated_at or dt.datetime.min.replace(tzinfo=dt.timezone.utc),
                                                         r.run_id)):
        if report.run_id in replaced:
            report.issues.append(Issue("SUPERSEDED", "run.run_id", "a later run names it in supersedes_run_id", False))
            aside.append(report)
            continue
        key = (report.company_key, report.framework)
        if key in active:
            earlier = active[key]
            earlier.issues.append(Issue("SUPERSEDED", "run.generated_at_utc", f"a later run exists: {report.run_id}", False))
            aside.append(earlier)
        active[key] = report
    return active, aside
