"""BOT DATA reports: the operator's research contract ``stockbro.botdata.v1`` (S06-P01; RI-1..RI-6, D13, D14).

Velocity reads the reports as they come and never asks for a format change (D13, 2026-10-11: "feel free to
use any format"):
- both file-name patterns are read, and a file is identified by its content (``run_id``, ticker,
  ``generated_at_utc``), not by its name. A name or ``run_id`` whose ticker, framework, version or time disagrees
  with the content is flagged, and a report generated after Velocity first had the file is a clock error
  (rejected; Juno's S06-P01 review, findings 5 and 10);
- every score is converted to out of 10, with the original value and scale kept (D14, 2026-10-12). A score must
  be a JSON number: one written as text is rejected (finding 8);
- price levels are parsed out of the plan's text; the original wording is kept, and a level is marked
  uncertain when the text holds more than one price. A level next to a non-US currency gives no price, and a
  report whose ``instrument.currency`` is not USD gives only uncertain levels (fail closed; Juno's S06-P01 review).
  A price that is not a number above zero is dropped with a warning (finding 9);
- a report is reference only. A file that does not say so is rejected (fail closed, RI-3).
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import hashlib
import json
import re
import unicodedata
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any, Iterable

from velocity.data.bars import as_utc
from velocity.data.universe import _same_name, name_key

SCHEMA = "stockbro.botdata.v1"
FINAL_STATUSES = frozenset({"FULL_REPORT", "FULL_VALIDATION", "FINAL"})
PROBABILITY_TOLERANCE = Decimal("0.5")
STALE_DAYS = 14  # PROPOSED knob (ADR-002): a report older than this no longer supports a new entry
CLOCK_TOLERANCE_MINUTES = 5  # PROPOSED knob (ADR-002): slack between a report's time, its file name and its arrival

# <TICKER>_S2601_BOTDATA_2026-09-26T082128Z.json (contract §4) and
# BOT_DATA_<TICKER>_S2601_v1.4.2_20261008T012535Z.json (used since 2026-10-05).
_OLD_NAME = re.compile(r"^(?P<ticker>[A-Z0-9.]+)_(?P<framework>[A-Z]+\d{4})_BOTDATA_"
                       r"(?P<stamp>\d{4}-\d{2}-\d{2}T\d{6}Z)\.json$")
_NEW_NAME = re.compile(r"^BOT_DATA_(?P<ticker>[A-Z0-9.]+)_(?P<framework>[A-Z]+\d{4})_v(?P<version>[\d.]+)_"
                       r"(?P<stamp>\d{8}T\d{6}Z)\.json$")
# 20261008T012535Z_AIRO_S2601, or with the engine version as in the real runs: 20261005T031416Z_PACB_S2601_v1.4.
_RUN_ID = re.compile(r"^(?P<stamp>\d{8}T\d{6}Z)_(?P<ticker>[A-Z0-9.]+)_(?P<framework>[A-Z]+\d{4})"
                     r"(?:_v(?P<version>\d+(?:\.\d+)*))?$")
_COPY = re.compile(r"__[0-9a-f]{8}(?=\.json$)")  # the archive's "<name>__<sha8>.json" for a second file under a name
_TICKER = re.compile(r"[A-Z0-9.]+")  # what both file-name patterns and every universe symbol use
_ENGINE = re.compile(r"^(?P<framework>[A-Z]+\d{4})\b.*?\bv(?P<version>\d+(?:\.\d+)*)")
_SCALE = re.compile(r"_0_(\d+)$")  # a score key's scale: gem_score_0_100, desk_edge_0_10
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
    code: str  # errors: MALFORMED, WRONG_SCHEMA, MISSING, PLACEHOLDER, NOT_REFERENCE_ONLY, BAD_TIME, SCORE_RANGE,
    #            SCORE_TEXT, RUN_ID_CONFLICT; warnings: BAD_PROBABILITIES, ENGINE_VERSION, PROVISIONAL, NAME_MISMATCH,
    #            UNKNOWN_NAME, RUN_ID_FORMAT, RUN_ID_MISMATCH, UNKNOWN_SCALE, SCORE_DUPLICATE, BAD_LEVEL, BAD_ISIN,
    #            DUPLICATE, SUPERSEDED, SUPERSEDES_OTHER, SUPERSEDES_UNKNOWN, SUPERSEDES_CYCLE, SUPERSEDES_NAME,
    #            SUPERSEDES_ISIN, SUPERSEDES_LATER, TIE, TICKER_SHARED, ISIN_CONFLICT, SCORE_KEY, TICKER_TEXT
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
    """A price level parsed from the plan's text (or given as a number), in US dollars. ``certain`` is False when the
    text holds several prices or the report's currency is not USD; ``low`` and ``high`` are None when no US-dollar
    price is named."""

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
        """Which company the run is about: its valid, normalized ISIN, else "TICKER:<ticker>:<company name words>"
        (a weaker key: "TLX" is both Talanx and Telix, ADR-009, so the name keeps two companies' ISIN-less runs
        apart; Juno's S06-P01 review, finding 7). Without a usable name it is "TICKER:<ticker>". Reruns supersede
        each other only within one company and framework, or, on one ticker and framework where at most one of the two
        runs carries a valid ISIN, when the later one names the other in ``supersedes_run_id`` and the link does not
        make one company of two valid ISINs (``active_runs``)."""
        inst = section(self.data, "instrument")
        isin = normalize_isin(inst.get("isin"))
        if isin:
            return isin
        name = inst.get("company_name")
        words = name_key(name) if isinstance(name, str) else ""
        return f"TICKER:{self.ticker}:{words}" if words else f"TICKER:{self.ticker}"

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


def _stamp(text: str, layout: str) -> dt.datetime | None:
    """A compact UTC stamp from a file name or run_id; None for an impossible one ("20261399T000000Z")."""
    try:
        return dt.datetime.strptime(text, layout).replace(tzinfo=dt.timezone.utc)
    except ValueError:
        return None


def original_name(name: str) -> str:
    """The source name of an archived file: "<name>__<sha8>.json" -> "<name>.json". The archive keeps a second file
    that arrived under a name already archived as such a copy (``archive.mirror``); its name is checked against its
    content under the source name, like any other file (Juno's S06-P07 round-2 review, O2)."""
    return _COPY.sub("", name)


def parse_name(name: str) -> FileName | None:
    """Either naming pattern, or None (also for a name whose time stamp is impossible: it is then UNKNOWN_NAME and
    the file is identified by content, never a crash)."""
    old = _OLD_NAME.match(name)
    if old and (stamp := _stamp(old["stamp"], "%Y-%m-%dT%H%M%SZ")):
        return FileName("contract", old["ticker"], old["framework"], None, stamp)
    new = _NEW_NAME.match(name)
    if new and (stamp := _stamp(new["stamp"], "%Y%m%dT%H%M%SZ")):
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
    """A JSON number as Decimal (through its text, so 62.85 stays 62.85, and -0 is 0); None for anything else,
    including a number written as text ("62.85", "1e1", "６２"): the contract's numbers are JSON numbers (finding 8)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    result = Decimal(str(value))
    if not result.is_finite():
        return None
    return result.copy_abs() if result.is_zero() else result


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


def _scores(data: dict[str, Any]) -> tuple[list[Score], list[Issue]]:
    """Every score out of 10 (D14), and what was wrong on the way (Juno's S06-P01 review, finding 8):
    - errors: a score written as text (SCORE_TEXT); one that is not a number from 0 to its scale (SCORE_RANGE);
    - warnings: a key ending ``_0_<n>`` for a scale other than 10 or 100, which is not read (UNKNOWN_SCALE); a factor
      named twice, in any letter case, both kept (SCORE_DUPLICATE); a score key with spaces before or after it, or with
      any character outside ASCII (a zero-width space, which ``str.strip`` keeps), not read, and a factor whose name is
      not text, read as ``factor.?`` (SCORE_KEY; Juno's S06-P07 review, nit 7; round 2, nit 6; S06-P11 review, nit 6).
    An empty (null) score is skipped; a factor must have one."""
    out: list[Score] = []
    issues: list[Issue] = []

    def take(where: str, name: str, value: Any, scale: int) -> None:
        raw = number(value)
        if isinstance(value, str):
            issues.append(Issue("SCORE_TEXT", where, f"{value!r} is text; a score must be a JSON number", True))
        elif raw is None or not 0 <= raw <= scale:
            issues.append(Issue("SCORE_RANGE", where, f"{value!r} is not a number from 0 to {scale}", True))
        else:
            out.append(Score(name, raw / 10 if scale == 100 else raw, raw, scale))

    for part in ("scores", "framework_specific"):
        for key, value in section(data, part).items():
            if key != key.strip() or not key.isascii():  # " gem_score_0_100", "\u200bgem_score_0_100": not as written
                # checked first: a space or an invisible character is no part of a score's name (round 2, nit 6)
                plain = "".join(ch for ch in unicodedata.normalize("NFKC", key) if ch.isascii()).strip()
                if _SCALE.search(plain):
                    issues.append(Issue("SCORE_KEY", f"{part}.{plain}", f"the key {key!r} has spaces around it or "
                                        "characters outside ASCII; not read", False))
                continue
            scale = _SCALE.search(key)
            if scale is None:
                continue
            if int(scale[1]) not in (10, 100):
                issues.append(Issue("UNKNOWN_SCALE", f"{part}.{key}",
                                    f"a score out of {int(scale[1])} is not read (only out of 10 or 100)", False))
            elif value is not None:
                take(f"{part}.{key}", f"{part}.{key[:scale.start()]}", value, int(scale[1]))
    named: set[str] = set()
    for i, factor in enumerate(items(section(data, "scores"), "factor_scores")):
        where = f"scores.factor_scores[{i}]"
        if not isinstance(factor, dict):
            issues.append(Issue("SCORE_RANGE", where, "a factor must be an object with score_0_10", True))
            continue
        given = factor.get("name")
        if not isinstance(given, str) or not given.strip():
            issues.append(Issue("SCORE_KEY", f"{where}.name", f"{given!r} is not a name; read as factor.?", False))
            given = "?"
        name, folded = f"factor.{given}", given.strip().casefold()  # "A" and "a " are one factor named twice
        if folded in named:
            issues.append(Issue("SCORE_DUPLICATE", where, f"{name} is named twice; both are kept", False))
        named.add(folded)
        take(where, name, factor.get("score_0_10"), 10)
    return out, issues


def report_scores(data: dict[str, Any]) -> list[Score]:
    """Every valid score in the report, out of 10 (D14). ``_0_100`` scores are divided by 10."""
    return _scores(data)[0]


def _levels(data: dict[str, Any]) -> tuple[list[Level], list[Issue]]:
    """The plan's levels, and a BAD_LEVEL warning for each price dropped because it is not a number above zero
    (finding 9: "$7.55" written as text, 0, -3). An entry or stop is text to parse, or a JSON number above zero used as
    given; any other type (0, true, a list, an object) is dropped with BAD_LEVEL too (Juno's S06-P07 review,
    should-fix 4). An empty (null) price is skipped."""
    issues: list[Issue] = []

    def bad(where: str, value: Any) -> None:
        issues.append(Issue("BAD_LEVEL", where, f"{value!r} is not a price above zero; dropped", False))

    plan = section(data, "tactical_plan")
    levels: list[Level] = []
    for key in ("preferred_entry", "secondary_entry", "breakout_entry", "invalidation_stop"):
        value = plan.get(key)
        if value is not None and not isinstance(value, str):  # a typed level (Juno's S06-P07 review, should-fix 4)
            price = number(value)
            if price is None or price <= 0:
                bad(f"tactical_plan.{key}", value)
            else:  # a JSON number above zero is a price as given (ADR-010: typed fields are used first)
                levels.append(Level(key, str(price), price, price, True))
            continue
        lvl = parse_level(key, value)
        if lvl is not None and lvl.low is not None and lvl.low <= 0:  # "$0": no price, never a level at zero
            bad(f"tactical_plan.{key}", lvl.text)
            lvl = dataclasses.replace(lvl, low=None, high=None, certain=False)
        if lvl is not None:
            levels.append(lvl)
    for i, target in enumerate(items(plan, "targets")):
        if not isinstance(target, dict):
            bad(f"tactical_plan.targets[{i}]", target)
            continue
        price = number(target.get("price"))
        if price is None or price <= 0:
            if target.get("price") is not None:
                bad(f"tactical_plan.targets[{i}].price", target.get("price"))
            continue
        levels.append(Level(f"target.{target.get('label', '?')}", str(target.get("condition") or ""), price, price, True))
    tech = section(data, "technicals")
    for key in ("support_levels", "resistance_levels"):
        for i, value in enumerate(items(tech, key)):
            price = number(value)
            if price is None or price <= 0:
                if value is not None:
                    bad(f"technicals.{key}[{i}]", value)
                continue
            levels.append(Level(key[:-7], "", price, price, True))
    currency = section(data, "instrument").get("currency")
    if currency is not None and str(currency).strip().upper() != "USD":
        levels = [dataclasses.replace(lvl, certain=False) for lvl in levels]
    return levels, issues


def report_levels(data: dict[str, Any]) -> list[Level]:
    """The plan's levels: entries and stop parsed from text (or given as a JSON number), targets and
    support/resistance as given (prices above zero only). When the report's ``instrument.currency`` is given and is
    not USD, every level is uncertain (finding 2)."""
    return _levels(data)[0]


# --------------------------------------------------------------------------- one report

_ISIN = re.compile(r"[A-Z]{2}[A-Z0-9]{9}[0-9]")
# ISO 3166-1 alpha-2 (249 codes); the ISO 6166 prefixes for securities without one country (XS, EU, XA to XD); and AN
# (Netherlands Antilles): withdrawn as a country in 2010 but still on live ISINs (Schlumberger, AN8068571086).
_ISIN_PREFIXES = frozenset("""
AD AE AF AG AI AL AM AO AQ AR AS AT AU AW AX AZ BA BB BD BE BF BG BH BI BJ BL BM BN BO BQ BR BS BT BV BW BY BZ CA CC
CD CF CG CH CI CK CL CM CN CO CR CU CV CW CX CY CZ DE DJ DK DM DO DZ EC EE EG EH ER ES ET FI FJ FK FM FO FR GA GB GD
GE GF GG GH GI GL GM GN GP GQ GR GS GT GU GW GY HK HM HN HR HT HU ID IE IL IM IN IO IQ IR IS IT JE JM JO JP KE KG KH
KI KM KN KP KR KW KY KZ LA LB LC LI LK LR LS LT LU LV LY MA MC MD ME MF MG MH MK ML MM MN MO MP MQ MR MS MT MU MV MW
MX MY MZ NA NC NE NF NG NI NL NO NP NR NU NZ OM PA PE PF PG PH PK PL PM PN PR PS PT PW PY QA RE RO RS RU RW SA SB SC
SD SE SG SH SI SJ SK SL SM SN SO SR SS ST SV SX SY SZ TC TD TF TG TH TJ TK TL TM TN TO TR TT TV TW TZ UA UG UM US UY
UZ VA VC VE VG VI VN VU WF WS YE YT ZA ZM ZW
XS EU XA XB XC XD AN
""".split())


def normalize_isin(value: object) -> str | None:
    """The ISIN upper-cased and stripped, or None unless it is 12 characters with a known country prefix and a
    valid ISO 6166 check digit. A placeholder such as "N/A" would otherwise be one company key for every report that
    uses it, and a padded or lower-case ISIN would split one company into two (Juno's S05-P09 review, N6). The prefix
    check catches a made-up ISIN whose check digit happens to work, such as ZZ0000000008 (S06-P01 review, finding 11)."""
    if not isinstance(value, str):
        return None
    isin = value.strip().upper()
    if not _ISIN.fullmatch(isin) or isin[:2] not in _ISIN_PREFIXES:
        return None
    digits = "".join(str(int(ch, 36)) for ch in isin[:-1])  # letters become 10..35
    total = 0
    for i, ch in enumerate(reversed(digits)):  # Luhn, doubling every other digit from the right of the payload
        d = int(ch) * 2 if i % 2 == 0 else int(ch)
        total += d - 9 if d > 9 else d
    return isin if (10 - total % 10) % 10 == int(isin[-1]) else None



def _text(value: Any) -> str:
    """A text field, stripped; "" for anything else (``check`` records a wrong type as MALFORMED)."""
    return value.strip() if isinstance(value, str) else ""


def _ticker(value: Any) -> str:
    """A ticker in Unicode NFKC form, stripped and upper case: " airo " and full-width "ＡＩＲＯ" are AIRO (finding 10;
    Juno's S06-P07 review, nit 7). "" for anything but text."""
    return unicodedata.normalize("NFKC", value).strip().upper() if isinstance(value, str) else ""


def _identity(data: Any) -> tuple[str, str, str]:
    """run_id (stripped), framework (stripped, upper case) and ticker (``_ticker``), as ``check`` and ``read`` both see
    them (finding 10: " airo " is AIRO, so it matches the file name and the universe)."""
    run, inst = section(data, "run"), section(data, "instrument")
    return _text(run.get("run_id")), _text(run.get("framework")).upper(), _ticker(inst.get("ticker"))


def _run_key(engine_version: Any, framework: str) -> str | None:
    """The engine key, or None when the engine string cannot be read or names another framework than the run's:
    such a run's scores compare with no other run (finding 5)."""
    key = engine_key(engine_version)
    return key if key and key.split()[0] == framework else None


def _iso(at: dt.datetime) -> str:
    return at.astimezone(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def clock_error(generated: dt.datetime, known_at: dt.datetime) -> bool:
    """True when a report was generated more than ``CLOCK_TOLERANCE_MINUTES`` after Velocity first had it. The one
    clock-error rule: BAD_TIME here, CLOCK_ERROR in the run history (Juno's S06-P04 review, should-fix 4). A naive
    ``known_at`` is refused (ADR-008)."""
    return generated - as_utc(known_at, "known_at") > dt.timedelta(minutes=CLOCK_TOLERANCE_MINUTES)


def check(data: Any, file_name: str = "", known_at: dt.datetime | None = None) -> list[Issue]:
    """Validate one parsed report against the contract. Errors reject it; warnings are kept with it. ``known_at`` is
    when Velocity first had the file: a report generated after that is a clock error (finding 5). An archived copy's
    name ("<name>__<sha8>.json") is checked as its source name (``original_name``)."""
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
    run_id, framework, ticker = _identity(data)
    for where, value in (("run.run_id", run_id), ("run.framework", framework),
                         ("run.generated_at_utc", run.get("generated_at_utc")), ("instrument.ticker", ticker)):
        if not value:
            err("MISSING", where, "required")
    run_parts = _RUN_ID.fullmatch(run_id)
    run_time = _stamp(run_parts["stamp"], "%Y%m%dT%H%M%SZ") if run_parts else None
    if "YYYY" in run_id.upper():  # the template's "YYYYMMDDTHHMMSSZ_TICKER_FRAMEWORK": every copy would share it
        err("PLACEHOLDER", "run.run_id", f"{run_id!r} is the template's placeholder, not a run id (finding 10)")
    elif run_id and run_time is None:
        warn("RUN_ID_FORMAT", "run.run_id", f"{run_id!r} is not <time>_<TICKER>_<FRAMEWORK>[_v<version>]")
    if run.get("reference_only") is not True or run.get("do_not_treat_as_direct_order") is not True:
        err("NOT_REFERENCE_ONLY", "run", "a report must say reference_only and do_not_treat_as_direct_order (RI-3)")

    tolerance = dt.timedelta(minutes=CLOCK_TOLERANCE_MINUTES)
    generated = parse_time(run.get("generated_at_utc"))
    if run.get("generated_at_utc") and generated is None:
        err("BAD_TIME", "run.generated_at_utc", f"not an ISO time with a zone: {run.get('generated_at_utc')!r}")
    if generated and known_at is not None and clock_error(generated, known_at):
        err("BAD_TIME", "run.generated_at_utc",
            f"generated {_iso(generated)}, after Velocity first had the file ({_iso(known_at)}): a clock error")
    cutoff = parse_time(run.get("source_cutoff_utc"))
    if run.get("source_cutoff_utc") is not None and cutoff is None:
        err("BAD_TIME", "run.source_cutoff_utc", f"not an ISO time with a zone: {run.get('source_cutoff_utc')!r}")
    if generated and cutoff and cutoff > generated:
        err("BAD_TIME", "run.source_cutoff_utc", "the evidence cutoff is after the report was generated (look-ahead)")

    key = engine_key(run.get("engine_version"))
    if key is None:
        warn("ENGINE_VERSION", "run.engine_version",
             f"no recognisable engine version ({run.get('engine_version')!r}); its scores compare with no other run")
    elif framework and key.split()[0] != framework:
        warn("ENGINE_VERSION", "run.engine_version",
             f"the engine is {key} but the run's framework is {framework}; its scores compare with no other run")
    if not isinstance(run.get("analysis_status"), str) or run["analysis_status"] not in FINAL_STATUSES:
        warn("PROVISIONAL", "run.analysis_status", f"{run.get('analysis_status')!r}: provisional evidence only (RI-4)")

    issues.extend(_scores(data)[1])
    issues.extend(_levels(data)[1])

    for horizon, branches in section(data, "forecasts").items():
        if not isinstance(branches, dict):
            continue
        probs = [number(b.get("probability_pct")) for b in branches.values() if isinstance(b, dict) and "probability_pct" in b]
        if probs and (None in probs or abs(sum(p for p in probs if p is not None) - 100) > PROBABILITY_TOLERANCE):
            warn("BAD_PROBABILITIES", f"forecasts.{horizon}", "scenario probabilities do not sum to 100")

    if inst.get("isin") not in (None, "") and normalize_isin(inst.get("isin")) is None:
        warn("BAD_ISIN", "instrument.isin", f"{inst.get('isin')!r} is not a valid ISIN; the run is matched by ticker")
    given_ticker = inst.get("ticker")
    if ticker and isinstance(given_ticker, str):  # nit 7 of Juno's S06-P07 review, and round 2, nit 7
        if not _TICKER.fullmatch(ticker):
            warn("TICKER_TEXT", "instrument.ticker",
                 f"{ticker!r} holds characters other than A-Z, 0-9 and '.'; no listing will match it")
        elif not given_ticker.isascii():  # NFKC made it plain ("ＡＩＲＯ"), or upper case did ("ß" -> "SS", "ı" -> "I")
            warn("TICKER_TEXT", "instrument.ticker",
                 f"{given_ticker!r} is read as {ticker!r} (Unicode NFKC, then upper case)")

    def disagreements(said_ticker: str, said_framework: str, version: str | None, at: dt.datetime | None) -> list[str]:
        """What a file name or run_id says that the content does not (findings 5 and 10)."""
        out = []
        if ticker and said_ticker != ticker:
            out.append(f"ticker {said_ticker} (content: {ticker})")
        if framework and said_framework != framework:
            out.append(f"framework {said_framework} (content: {framework})")
        if version and key and version != key.partition(" v")[2]:
            out.append(f"version {version} (engine: {key})")
        if at and generated and abs(at - generated) > tolerance:
            out.append(f"time {_iso(at)} (content: {_iso(generated)})")
        return out

    parsed = parse_name(original_name(file_name)) if file_name else None  # an archived copy: its source name (O2)
    if file_name and parsed is None:
        warn("UNKNOWN_NAME", "file", f"{file_name!r} matches neither naming pattern; identified by content")
    elif parsed and (found := disagreements(parsed.ticker, parsed.framework, parsed.version, parsed.stamp)):
        warn("NAME_MISMATCH", "file", "the file name disagrees with the content: " + "; ".join(found))
    if run_parts and run_time and (found := disagreements(run_parts["ticker"], run_parts["framework"],
                                                          run_parts["version"], run_time)):
        warn("RUN_ID_MISMATCH", "run.run_id", "the run_id disagrees with the content: " + "; ".join(found))
    return issues


def _unique_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """One JSON object, refusing a key given twice: ``json.loads`` would keep the last one silently (finding 11)."""
    out: dict[str, Any] = {}
    for key, value in pairs:
        if key in out:
            raise ValueError(f"the key {key!r} appears twice in one object")
        out[key] = value
    return out


def read(raw: bytes, file_name: str, known_at: dt.datetime | None = None) -> Report:
    """Parse and validate one BOT DATA file. Never raises on bad content: problems become issues (a wrongly typed
    section or field is MALFORMED, and so is JSON nested too deeply to parse or an object with a key given twice;
    Juno's S06-P01 review, findings 1 and 11). A UTF-8 byte-order mark is allowed. ``known_at`` is when Velocity
    first had the file; a naive time is refused (ADR-008)."""
    digest = hashlib.sha256(raw).hexdigest()
    known_at = as_utc(known_at, "known_at") if known_at is not None else None
    try:
        data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_unique_keys)
    except (UnicodeDecodeError, ValueError, RecursionError) as exc:
        return Report(file_name, digest, known_at, {}, [Issue("MALFORMED", "file", f"not valid JSON: {exc!s:.200}", True)])
    report = Report(file_name, digest, known_at, data if isinstance(data, dict) else {}, check(data, file_name, known_at))
    run = section(report.data, "run")
    report.run_id, report.framework, report.ticker = _identity(report.data)
    report.generated_at = parse_time(run.get("generated_at_utc"))
    report.source_cutoff = parse_time(run.get("source_cutoff_utc"))
    report.engine_version = run.get("engine_version")
    report.engine_key = _run_key(run.get("engine_version"), report.framework)
    report.status = run["analysis_status"] if isinstance(run.get("analysis_status"), str) else ""
    report.supersedes = _text(run.get("supersedes_run_id")) or None
    return report


def read_file(path: Path, known_at: dt.datetime | None = None) -> Report:
    path = Path(path)
    return read(path.read_bytes(), path.name, known_at)


# --------------------------------------------------------------------------- an archive of reports


def is_stale(report: Report, as_of: dt.datetime, max_age_days: int = STALE_DAYS) -> bool:
    """True when the report is too old to support a new entry on ``as_of`` (stale research guard, S12). A naive
    ``as_of`` is refused (ADR-008; Juno's S05-P12 review, finding 4)."""
    as_of = as_utc(as_of, "as_of")
    return report.generated_at is None or as_of > stale_after(report.generated_at, max_age_days)


def stale_after(generated_at: dt.datetime, max_age_days: int = STALE_DAYS) -> dt.datetime:
    """The last moment a run generated at ``generated_at`` is fresh (``is_stale`` is True after it): the one boundary
    the provider and the records of competing runs both use (S11-P03, Remy's T3 note)."""
    return generated_at + dt.timedelta(days=max_age_days)


def _isinless(report: Report) -> bool:
    return report.company_key.startswith("TICKER:")


def _company_name(report: Report) -> object:
    return section(report.data, "instrument").get("company_name")


def _isin_text(report: Report) -> str:
    """The run's ISIN for a warning: the valid one, else what was given ("no ISIN" when nothing was)."""
    given = section(report.data, "instrument").get("isin")
    valid = normalize_isin(given)
    if valid:
        return valid
    return f"no valid ISIN ({given!r})" if given not in (None, "") else "no ISIN"


def _when(report: Report) -> str:
    return _iso(report.generated_at) if report.generated_at else "an unknown time"


def _link_kind(report: Report, target: Report) -> str:
    """How a link from ``report`` to ``target`` reads: "SAME" (one company and framework), "SUPERSEDES_NAME" or
    "SUPERSEDES_ISIN" (one ticker and framework, two company keys, at most one valid ISIN), else "SUPERSEDES_OTHER"."""
    if target.framework != report.framework:
        return "SUPERSEDES_OTHER"
    if target.company_key == report.company_key:
        return "SAME"
    if target.ticker != report.ticker or not (_isinless(target) or _isinless(report)):
        return "SUPERSEDES_OTHER"  # another ticker, or two valid ISINs that differ: two companies
    return "SUPERSEDES_NAME" if _isinless(target) and _isinless(report) else "SUPERSEDES_ISIN"


def _supersede_links(usable: dict[str, Report]) -> dict[str, tuple[str, str]]:
    """run_id -> (the run_id it names in ``supersedes_run_id``, the link's kind), for the links that may count. A link
    may count only when:
    - the named run is a usable run Velocity has (else SUPERSEDES_UNKNOWN), and not the run itself (SUPERSEDES_CYCLE);
    - both runs are of one framework, and either one company, or one ticker where at most one of the two carries a
      valid ISIN (below). Any other link is SUPERSEDES_OTHER: a template copied for another ticker (Juno's S06-P01
      review, finding 3), or a run of another valid ISIN;
    - the named run was generated before the run that names it. An honest run names only a run that already exists,
      so a link to a run of the same moment or later is a producer error: it is ignored with SUPERSEDES_LATER, and the
      latest run wins (Juno's S06-P07 round-2 review, finding 2). Every link that counts therefore points back in
      time, so the links never form a cycle.
    ``_companies`` then refuses a link whose join would make one company of two valid ISINs (SUPERSEDES_OTHER). An
    ignored link leaves both runs to "latest wins" (``active_runs``).

    On one ticker and framework, the producer's own link outranks a comparison of names or ISINs, and joins the two
    runs' company keys into one company (``_companies``):
    - neither run has a valid ISIN, and their names differ ("PacBio Inc." superseding "Pacific Biosciences of
      California, Inc."): SUPERSEDES_NAME, naming both names (Juno's S06-P07 review, must-fix 1);
    - one run has a valid ISIN and the other none, or a mistyped one (BAD_ISIN): SUPERSEDES_ISIN, naming both ISINs
      and both names (round 2, finding 1). Two valid ISINs that differ never join, directly or through other links.
    A mistaken link sets a run aside. To a lookup that gives the company name it never makes one company's run answer
    for another's: a lookup by the other company's ISIN and name finds no run (``features.research``), and the risk
    engine finds no run of that security. A lookup by the ISIN alone falls back to the ticker's runs without a valid
    ISIN and can serve the linking run (Juno's S06-P11 review, case T2): S11-P03 passes the ISIN and the name."""
    links: dict[str, tuple[str, str]] = {}
    for report in usable.values():
        if not report.supersedes:
            continue
        target = usable.get(report.supersedes)
        if report.supersedes == report.run_id:
            report.issues.append(Issue("SUPERSEDES_CYCLE", "run.supersedes_run_id", "a run supersedes itself", False))
            continue
        if target is None:
            report.issues.append(Issue("SUPERSEDES_UNKNOWN", "run.supersedes_run_id",
                                       f"{report.supersedes!r} is not a usable run Velocity has", False))
            continue
        kind = _link_kind(report, target)
        if kind == "SUPERSEDES_OTHER":
            report.issues.append(Issue(kind, "run.supersedes_run_id",
                                       f"{report.supersedes} is another company or framework; ignored", False))
            continue
        if not (target.generated_at and report.generated_at and target.generated_at < report.generated_at):
            report.issues.append(Issue("SUPERSEDES_LATER", "run.supersedes_run_id",
                                       f"{target.run_id} was generated at {_when(target)}, not before this run "
                                       f"({_when(report)}): a run supersedes only an older one; ignored, the latest "
                                       "run wins", False))
            continue
        links[report.run_id] = (target.run_id, kind)
    return links


def _name_words(report: Report) -> str:
    name = _company_name(report)
    return name_key(name) if isinstance(name, str) else ""


def _held_isins(usable: dict[str, Report]) -> dict[tuple[str, str], frozenset[str]]:
    """(company key, framework) -> the valid ISINs the key holds: its own ISIN, or, for a key without one, the ISINs
    its name words claim: those of the runs on its ticker and framework that carry a valid ISIN and name a company of
    the same words ("Pacific Biosciences of California, Inc." claims PACB's ISIN). A name never joins two keys; it can
    only stop a link from joining them (``_companies``; Juno's S06-P11 review, should-fix 2, case X8b)."""
    claimed: dict[tuple[str, str, str], set[str]] = {}
    for r in usable.values():
        if not _isinless(r) and (words := _name_words(r)):
            claimed.setdefault((r.ticker, r.framework, words), set()).add(r.company_key)
    held: dict[tuple[str, str], frozenset[str]] = {}
    for r in usable.values():
        if not _isinless(r):
            held[(r.company_key, r.framework)] = frozenset({r.company_key})
        else:
            words = _name_words(r)
            held[(r.company_key, r.framework)] = frozenset(claimed.get((r.ticker, r.framework, words), ()) if words
                                                           else ())
    return held


def _companies(usable: dict[str, Report],
               links: dict[str, tuple[str, str]]) -> tuple[dict[str, tuple[str, str]], set[str]]:
    """run_id -> the (company, framework) its run competes in, and the run_ids that the links that count set aside.

    A run competes under its own key, except that the keys a link joins (two names, or an ISIN and a run without a
    valid one; ``_supersede_links``) are one company, so an older run under either key is replaced too. A company never
    holds two valid ISINs (Juno's S06-P11 review, should-fix 2): a link whose join would put two in one company,
    directly or through links counted before it, is refused with SUPERSEDES_OTHER and sets nothing aside. A key without
    a valid ISIN holds the ISINs its name words claim (``_held_isins``), so another company's run cannot set aside the
    rerun that doubts an ISIN run of that name (case X8b). Links are taken oldest naming run first (then by run_id), so
    the answer never depends on the input order, and a link counted earlier stands (case X9: Telix's own link to its
    run without an ISIN counts, and Talanx's later link to that run is refused)."""
    parent: dict[tuple[str, str], tuple[str, str]] = {}
    held = _held_isins(usable)

    def root(node: tuple[str, str]) -> tuple[str, str]:
        while parent.get(node, node) != node:
            node = parent[node]
        return node

    replaced: set[str] = set()
    for new_id, (old_id, kind) in sorted(links.items(), key=lambda item: (usable[item[0]].generated_at, item[0])):
        new, old = usable[new_id], usable[old_id]
        a, b = root((new.company_key, new.framework)), root((old.company_key, old.framework))
        joined = held[a] | held[b]
        if a != b and len(joined) > 1:
            new.issues.append(Issue("SUPERSEDES_OTHER", "run.supersedes_run_id",
                                    f"{old_id} carries {_isin_text(old)} and names {_company_name(old)!r}; this run "
                                    f"carries {_isin_text(new)} and names {_company_name(new)!r}: the link would make "
                                    f"one company of the ISINs {', '.join(sorted(joined))}; ignored", False))
            continue
        if a != b:
            parent[max(a, b)] = min(a, b)  # the same grouping whatever the input order
            held[min(a, b)] = joined
        replaced.add(old_id)
        if kind == "SUPERSEDES_NAME":
            new.issues.append(Issue(kind, "run.supersedes_run_id",
                                    f"no ISIN on either run; {old_id} names the company {_company_name(old)!r}, this "
                                    f"run {_company_name(new)!r}: one company, because this run supersedes it", False))
        elif kind == "SUPERSEDES_ISIN":
            new.issues.append(Issue(kind, "run.supersedes_run_id",
                                    f"{old_id} carries {_isin_text(old)} and names {_company_name(old)!r}; this run "
                                    f"carries {_isin_text(new)} and names {_company_name(new)!r}: one company, because "
                                    f"this run supersedes it on {new.ticker}", False))
    return {run_id: root((r.company_key, r.framework)) for run_id, r in usable.items()}, replaced


def _may_be_one_company(a: Report, b: Report) -> bool:
    """Whether two runs with different valid ISINs on one ticker may be one company: their names agree (either way,
    ``_same_name``), or one of them names no company, so Velocity cannot tell."""
    name_a, name_b = _company_name(a), _company_name(b)
    if not (_name_words(a) and _name_words(b)):
        return True
    assert isinstance(name_a, str) and isinstance(name_b, str)  # a name with words is text
    return _same_name(name_a, name_b) or _same_name(name_b, name_a)


def _warn_shared_tickers(runs: Iterable[Report]) -> None:
    """TICKER_SHARED on every run given whose ticker and framework another run given shares under another company key,
    when at least one of the two carries no valid ISIN. They may be two companies on one ticker (Telix and Talanx on
    "TLX"), or one company whose rerun writes its name another way, or drops or mistypes its ISIN (BAD_ISIN), and does
    not name the older run. Velocity cannot tell which, so a lookup fails closed when the other run is as new or newer
    (``provider.possible_replacements``; ADR-010), and the cure is an ISIN in every report (Juno's S06-P07 review,
    must-fix 1; round 2, finding 1).

    Two runs with valid ISINs that differ get no TICKER_SHARED. When their names agree, or one names no company, both
    get ISIN_CONFLICT instead: one company whose rerun carries a wrong ISIN that still passes the check digit, or whose
    ISIN changed (a new CUSIP at a reverse split), or two companies. The older run then reads AMBIGUOUS too (Juno's
    S06-P11 review, should-fix 1). Telix and Talanx, each with its own ISIN and name, get neither warning."""
    groups: dict[tuple[str, str], list[Report]] = {}
    for report in runs:
        groups.setdefault((report.ticker, report.framework), []).append(report)
    for (ticker, _), group in groups.items():
        for report in group:
            others = [o for o in group if o.company_key != report.company_key and (_isinless(o) or _isinless(report))]
            if others:
                names = sorted({repr(_company_name(r)) for r in (report, *others)})
                isins = sorted({_isin_text(r) for r in (report, *others)})
                report.issues.append(Issue("TICKER_SHARED", "instrument.company_name",
                                           f"active runs on {ticker} name {', '.join(names)} and carry "
                                           f"{', '.join(isins)}: two companies, or one written two ways; give the "
                                           "ISIN in every report", False))
            split = [o for o in group if o.company_key != report.company_key and not _isinless(o)
                     and not _isinless(report) and _may_be_one_company(report, o)]
            if split:
                names = sorted({repr(_company_name(r)) for r in (report, *split)})
                isins = sorted({r.company_key for r in (report, *split)})
                report.issues.append(Issue("ISIN_CONFLICT", "instrument.isin",
                                           f"active runs on {ticker} carry {', '.join(isins)} and name "
                                           f"{', '.join(names)}: one ISIN is wrong, or the company changed it; give "
                                           "the right ISIN in every report", False))


def active_runs(reports: Iterable[Report], *, fresh_at: dt.datetime | None = None,
                stale_days: int = STALE_DAYS) -> tuple[dict[tuple[str, str], Report], list[Report]]:
    """The run Velocity uses for each (company, framework), and the rest with the reason they were set aside.

    Rejected reports are set aside. An identical copy of a run already seen is a DUPLICATE; two different files with
    one run_id are a RUN_ID_CONFLICT (an error) and every file of that run is set aside until the operator resolves
    it (finding 4). A run named in a valid ``supersedes_run_id`` link (an older run of the same company and framework,
    or of the same ticker and framework where at most one of the two carries a valid ISIN: SUPERSEDES_NAME,
    SUPERSEDES_ISIN) is SUPERSEDED, and the company keys such a link joins are one company (``_supersede_links``),
    unless the join would make one company of two valid ISINs (``_companies``: the link is then SUPERSEDES_OTHER).
    Otherwise the latest ``generated_at_utc`` wins; two runs generated at the same moment are a TIE (both warned),
    and the larger run_id wins, whatever the input order. Active runs that share a ticker and framework under another
    company key, one of them without a valid ISIN, get TICKER_SHARED, and two with different valid ISINs whose names
    agree get ISIN_CONFLICT (``_warn_shared_tickers``): among the runs fresh at ``fresh_at`` (the provider's time, so a
    stale run never marks a fresh one; Juno's S06-P07 round-2 review, finding 3), or among all active runs when no time
    is given (the archive's view: the validation report). The result is keyed by each active run's own company key,
    and holds stale runs too: the provider leaves those out.

    The reports given are not changed: the result holds copies with these findings added, so calling it twice gives
    the same answer (Juno's S06-P01 review, finding 11)."""
    usable: dict[str, Report] = {}
    copies: dict[str, list[Report]] = {}
    aside: list[Report] = []
    for report in (dataclasses.replace(r, issues=list(r.issues)) for r in reports):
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
    company, replaced = _companies(usable, _supersede_links(usable))
    active: dict[tuple[str, str], Report] = {}
    for report in sorted(usable.values(), key=lambda r: (r.generated_at or dt.datetime.min.replace(tzinfo=dt.timezone.utc),
                                                         r.run_id)):
        if report.run_id in replaced:
            report.issues.append(Issue("SUPERSEDED", "run.run_id", "a later run names it in supersedes_run_id", False))
            aside.append(report)
            continue
        key = company[report.run_id]
        if key in active:
            earlier = active[key]
            if earlier.generated_at == report.generated_at:
                detail = f"{earlier.run_id} and {report.run_id} were generated at the same moment; the larger run_id wins"
                earlier.issues.append(Issue("TIE", "run.generated_at_utc", detail, False))
                report.issues.append(Issue("TIE", "run.generated_at_utc", detail, False))
            earlier.issues.append(Issue("SUPERSEDED", "run.generated_at_utc", f"a later run exists: {report.run_id}", False))
            aside.append(earlier)
        active[key] = report
    _warn_shared_tickers(r for r in active.values() if fresh_at is None or not is_stale(r, fresh_at, stale_days))
    return {(r.company_key, r.framework): r for r in active.values()}, aside  # keyed by the winner's own company
