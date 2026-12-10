"""The configuration loader (S12-P01; ADR-002, ADR-016). See velocity/config/__init__.py and docs/CONFIG_SCHEMA.md.

Every failure is a ``ConfigError`` naming the file and key (ADR-002 rule 1). The ``risk`` section and the account
allow-list live in a ``RiskContract`` that only ``velocity.risk`` may take (ADR-002 rule 3); they are never in
``Settings.sections`` or the ``config_loaded`` receipt. The receipt masks accounts with ``redact.mask_account`` and
fingerprints the allow-list with an HMAC keyed by a machine-local secret (rule 7), never a plain hash. Since S14-P01
the receipt also names the mode file and ``knob_values``; the RISK knobs enter ``risk_hash`` instead (rule 3), and
``changed_record`` gives each changed key's old and new value (``velocity.config.startup`` adds the start's fields).
Every start, in every mode, also refuses a ``code`` knob whose registry value differs from its constant
(``_check_code_knobs``; ADR-002 rule 6, change of 2026-12-10), so ``knob_values`` records what runs.

Rowan's rules (2026-10-28; PROPOSED until Juno reviews; Juno's S12-P01 review round 2, data_dir and S2):
- rule 1: ``environment.data_dir`` is one value in all five committed mode files, checked at every start
  (``SHARED_ACROSS_MODES``); ``LOCAL_SETTINGS`` is a fixed path and never follows it;
- rule 2: the machine-local allow-list is split by kind (``paper_allow_list``: ``DU`` ids only, may be empty;
  ``live_allow_list``: ``U`` ids only, required in LIVE_READ_ONLY and LIVE). Both are checked in every connected
  mode, and each mode hands risk only its own list.
"""

from __future__ import annotations

import hashlib
import hmac
import importlib
import ipaddress
import json
import re
import subprocess
import tomllib
import weakref
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from enum import Enum
from pathlib import Path
from types import MappingProxyType, ModuleType
from typing import Any, Callable, Collection, Mapping

from velocity.reporting.redact import mask_account
from velocity.risk.ceiling import (D18, D18_TEAM, SECTION_7_MAX_POSITION_PCT, SECTION_7_MAX_POSITIONS,
                                   SECTION_7_SHARES)

ROOT = Path(__file__).resolve().parents[2]
CONFIG_DIR = ROOT / "config"
LOCAL_SETTINGS = Path.home() / "velocity-data" / "settings.toml"  # fixed: never follows data_dir (Rowan's rule 1)
ACCOUNT_SHAPED = re.compile(r"\b(?:DU|U|DF|F)\d{5,}\b")
ACCOUNT_ID = re.compile(r"(DU|U)\d+")  # used with fullmatch: no trailing newline or space


class ConfigError(RuntimeError):
    """The settings are wrong; the process must not start."""


class Mode(str, Enum):
    DEV = "DEV"
    BACKTEST = "BACKTEST"
    PAPER = "PAPER"
    LIVE_READ_ONLY = "LIVE_READ_ONLY"
    LIVE = "LIVE"

    @property
    def file(self) -> str:
        return self.value.lower() + ".toml"

    @property
    def connects(self) -> bool:
        return self in (Mode.PAPER, Mode.LIVE_READ_ONLY, Mode.LIVE)

    @property
    def live_contract(self) -> bool:
        return self in (Mode.LIVE_READ_ONLY, Mode.LIVE)


ALL = frozenset(Mode)
CONNECTED = frozenset({Mode.PAPER, Mode.LIVE_READ_ONLY, Mode.LIVE})


@dataclass(frozen=True)
class Key:
    kind: str  # "str", "bool", "int", "money", "fraction", "path", "level", "mode"
    required: bool = True
    default: Any = None
    check: Callable[[Any], bool] | None = None
    rule: str = ""


SCHEMA: dict[str, tuple[frozenset[Mode], dict[str, Key]]] = {
    "environment": (ALL, {"mode": Key("mode"), "data_dir": Key("path")}),
    "broker": (CONNECTED, {"host": Key("str"), "port": Key("int"),
                           "client_id": Key("int", check=lambda v: 1 <= v <= 999 and v != 17,
                                            rule="1-999 and never 17 (read-only checks)")}),
    "market_data": (ALL, {"delayed_ok": Key("bool", required=False, default=True)}),
    "universe": (ALL, {"min_price": Key("money", required=False), "min_dollar_volume_20d": Key("money", required=False)}),
    "research": (ALL, {"stale_days": Key("int", required=False, check=lambda v: 1 <= v <= 60, rule="1-60")}),
    "portfolio": (ALL, {"max_positions": Key("int", check=lambda v: 1 <= v <= 20, rule="1-20")}),
    "risk": (ALL, {"max_position_pct": Key("fraction", check=lambda v: 0 < v <= 1, rule="> 0 and <= 1"),
                   "max_position_usd": Key("money"), "planned_loss_per_trade_usd": Key("money"),
                   "daily_halt_usd": Key("money"), "total_halt_usd": Key("money"), "total_capital_usd": Key("money")}),
    "execution": (ALL, {"slippage_bps": Key("money", required=False, check=lambda v: 0 <= v <= 100, rule="0-100"),
                        "stop_slippage_bps": Key("money", required=False, check=lambda v: 0 <= v <= 100,
                                                 rule="0-100"),
                        "participation": Key("fraction", required=False, check=lambda v: 0 < v <= 1, rule="> 0 and <= 1")}),
    "logging": (ALL, {"level": Key("level", required=False, default="INFO")}),
    "persistence": (ALL, {"ledger_path": Key("path"), "journal_path": Key("path")}),
    "notify": (CONNECTED, {"telegram": Key("bool")}),
}
KNOB_DEFAULTS = {("universe", "min_price"): "liquidity_min_price",
                 ("universe", "min_dollar_volume_20d"): "liquidity_min_dollar_volume_20d",
                 ("research", "stale_days"): "research_stale_days",
                 ("execution", "slippage_bps"): "slippage_bps", ("execution", "stop_slippage_bps"): "stop_slippage_bps",
                 ("execution", "participation"): "fill_participation"}
LIVE_RISK_KNOBS = {("portfolio" if name == "max_positions" else "risk", name): f"live_{name}"
                   for name in sorted(D18_TEAM)}  # the team's limits inside D18 (S12-P02; RISK owner)
# the only knobs with a ``ceiling``, each naming exactly its own D18 key (rule 6; Juno's S14-P01 K1 review, F1)
CEILING_REFS = {knob: f"velocity.risk.ceiling:D18.{name}" for (_, name), knob in LIVE_RISK_KNOBS.items()}
RISK_PAIRS = (("planned_loss_per_trade_usd", "max_position_usd"), ("daily_halt_usd", "total_halt_usd"),
              ("max_position_usd", "total_capital_usd"))  # (smaller, larger): a mode file's values must agree
TEAM_PAIRS = tuple(pair for pair in RISK_PAIRS if set(pair) <= D18_TEAM)  # so must the team's knobs
SHARED_ACROSS_MODES = (("environment", "data_dir"),)  # "may differ by mode: no", no registry default (Rowan's rule 1)
PAPER_LIST, LIVE_LIST = "paper_allow_list", "live_allow_list"  # Rowan's rule 2 (Juno S12-P01 round 2, S2)
LOCAL_SCHEMA = {"sec": {"user_agent"}, "botdata": {"source"}, "account": {PAPER_LIST, LIVE_LIST}}
PORTS = {Mode.PAPER: 4002, Mode.LIVE_READ_ONLY: 4001, Mode.LIVE: 4001}
# ADR-014 rule 3 (S13-P04): a Gateway on this machine only. PAPER joined in S13-P05 (Juno's S13-P04 review R2-5):
# its process wires only over loopback, and the read-only research scripts take their own --host.
LOOPBACK_MODES = frozenset({Mode.PAPER, Mode.LIVE_READ_ONLY, Mode.LIVE})
SAFETY_SECRETS = ("velocity-telegram-token", "velocity-telegram-chat", "velocity-flex-token")
RECEIPT_KEY = "velocity-receipt-key"  # machine-local secret keying the allow-list HMAC (ADR-002 rule 7)
RECEIPT_KEY_MIN = 32
RISK_SECTIONS = ("risk", "portfolio")  # what risk_hash covers (ADR-002 rules 3 and 5)
RISK_OWNER = "RISK"  # entries of this owner or in RISK_SECTIONS enter risk_hash only (S14-P01)
NON_LIVE_MAX_POSITION_PCT = SECTION_7_MAX_POSITION_PCT  # requirements §7: DEV, BACKTEST and PAPER
RISK_CALLERS = frozenset({"velocity.risk"})  # exact match, never a prefix (ADR-002 rule 3)
_PUBLIC = r"[A-Za-z][A-Za-z0-9_]*"  # no part starts with _: not runtime/__main__.py (Juno's K1 review, F3)
CODE_REF = re.compile(rf"velocity(?:\.{_PUBLIC})+:{_PUBLIC}(?:\.{_PUBLIC})*")  # velocity.<module>:<attribute> (rule 6)
CODE_RULE = "a knob changes only with its code constant, in one commit (ADR-002 rule 6). Refusing to start."


def _value(section: str, name: str, key: Key, raw: Any) -> Any:
    where = f"{section}.{name}"
    if key.kind in ("money", "fraction"):
        if not isinstance(raw, (str, int)) or isinstance(raw, bool):
            raise ConfigError(f"{where}: write money and fractions as strings (\"0.10\"), got {raw!r}")
        try:
            value: Any = Decimal(str(raw))
        except InvalidOperation:
            raise ConfigError(f"{where}: not a number: {raw!r}") from None
        if not value.is_finite():
            raise ConfigError(f"{where}: must be a finite number, got {raw!r}")
        if key.kind == "money" and key.check is None and not value > 0:
            raise ConfigError(f"{where}: must be > 0, got {raw!r}")
    elif key.kind == "int":
        if not isinstance(raw, int) or isinstance(raw, bool):
            raise ConfigError(f"{where}: must be a whole number, got {raw!r}")
        value = raw
    elif key.kind == "bool":
        if not isinstance(raw, bool):
            raise ConfigError(f"{where}: must be true or false, got {raw!r}")
        value = raw
    elif key.kind == "level":
        if raw not in ("DEBUG", "INFO", "WARNING"):
            raise ConfigError(f"{where}: must be DEBUG, INFO or WARNING, got {raw!r}")
        value = raw
    elif key.kind == "mode":
        try:
            value = Mode(raw)
        except ValueError:
            raise ConfigError(f"{where}: unknown mode {raw!r}") from None
    elif key.kind == "path":
        if not isinstance(raw, str) or not raw:
            raise ConfigError(f"{where}: must be a path, got {raw!r}")
        value = Path(raw).expanduser()
        if not value.is_absolute():
            raise ConfigError(f"{where}: must be an absolute path or start with ~, got {raw!r}")
        if value.resolve() == ROOT or ROOT in value.resolve().parents:
            raise ConfigError(f"{where}: must be outside the repo (runtime data never goes to git)")
    else:
        if not isinstance(raw, str) or not raw:
            raise ConfigError(f"{where}: must be text, got {raw!r}")
        value = raw
    if key.check is not None and not key.check(value):
        raise ConfigError(f"{where}: {raw!r} is out of range ({key.rule})")
    return value


def _canonical(obj: Any) -> str:
    def norm(x: Any) -> Any:
        if isinstance(x, Mapping):
            return {k: norm(v) for k, v in sorted(x.items())}
        if isinstance(x, (list, tuple)):
            return [norm(v) for v in x]
        if isinstance(x, (Decimal, Path, Mode)):
            return str(x.value if isinstance(x, Mode) else x)
        return x
    return json.dumps(norm(obj), sort_keys=True, separators=(",", ":"))


def _sha(obj: Any) -> str:
    return hashlib.sha256(_canonical(obj).encode()).hexdigest()


def _git_commit() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True,
                              check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def _allow_list_hmac(accounts: tuple[str, ...], key: str) -> str:
    """HMAC-SHA256 of the sorted full ids, keyed by the machine-local receipt key (ADR-002 rule 7)."""
    return hmac.new(key.encode(), ",".join(sorted(accounts)).encode(), hashlib.sha256).hexdigest()


def _is_risk_knob(knob: Mapping[str, Any]) -> bool:
    """A risk value, so it enters only ``risk_hash`` (ADR-002 rule 3): a knob RISK owns, whatever its section, and any
    knob in the risk or portfolio section, whoever owns it (a future OPERATOR-owned risk limit; Juno's S14-P01 review,
    P3-5). Both halves are tested."""
    return knob.get("owner") == RISK_OWNER or knob.get("section") in RISK_SECTIONS


def _knob_values(knobs: Mapping[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """Every registered knob's value, split in two (S14-P01; ADR-002 rules 3 and 6): the knobs ``config_loaded`` lists
    in ``knob_values``, and the RISK knobs (owner RISK, or the risk or portfolio section), which enter only ``risk_hash``. A float
    is kept as its text, as ``_sections`` keeps a knob default; a knob that is not a table with a ``value``, or whose
    value is not text, a whole number, true/false or a float, refuses to start, naming the knob."""
    listed: dict[str, Any] = {}
    risk: dict[str, Any] = {}
    for name, knob in knobs.items():
        if not isinstance(knob, dict) or "value" not in knob:
            raise ConfigError(f"knobs.toml: knobs.{name} must be a table with a value")
        raw = knob["value"]
        if not isinstance(raw, (str, int, bool, float)):
            raise ConfigError(f"knobs.toml: knobs.{name}: a value must be text, a number or true/false, "
                              f"got a {type(raw).__name__}")
        (risk if _is_risk_knob(knob) else listed)[name] = str(raw) if isinstance(raw, float) else raw
    return listed, risk


def code_value(ref: str) -> object:
    """The constant a knob's ``code`` (or ``ceiling``) reference names, ``velocity.<module>:<attribute>``; each dotted
    part of the attribute indexes a mapping or reads an attribute (``D18.max_positions``, ``Schedule.slippage_bps``).
    The one reader for every start (``_check_code_knobs``) and for ``tests/velocity/test_knobs.py``, so CI and a start
    compare alike (ADR-002 rule 6, change of 2026-12-10). Another shape (a module or attribute part starting with
    ``_`` included, so never ``velocity.runtime.__main__``) refuses before anything is imported; a module or attribute
    that cannot be read refuses, and so does a path through another module (``loader:os.environ``), so a reference
    reads only velocity's own constants."""
    if not isinstance(ref, str) or not CODE_REF.fullmatch(ref):
        raise ConfigError(f"{ref!r} is not a velocity.<module>:<attribute> reference")
    module, _, attr = ref.partition(":")
    try:
        obj: object = importlib.import_module(module)  # inside the call: no code module needs velocity.config built
        for part in attr.split("."):
            obj = obj[part] if isinstance(obj, Mapping) else getattr(obj, part)
            if isinstance(obj, ModuleType):
                raise ConfigError(f"cannot read {ref}: {part} is a module, not a constant")
    except (ImportError, AttributeError, LookupError) as exc:
        raise ConfigError(f"cannot read {ref} ({type(exc).__name__})") from None
    return obj


def _number(x: object) -> Decimal | None:
    """``Decimal(str(x))`` when that is a finite number, else None (true/false, NaN, an infinity and text that does
    not read as a number are not). A registry value may be text (``"0.10"``); a constant may not (the caller)."""
    try:
        value = Decimal(str(x))
    except InvalidOperation:
        return None
    return value if value.is_finite() else None


def _check_code_knobs(knobs: Mapping[str, Any]) -> None:
    """Every start, in every mode, refuses when a knob's registry value is not numerically equal to the code constant
    its ``code`` reference names, so ``knob_values`` and ``risk_hash`` record what runs (ADR-002 rule 6, change of
    2026-12-10: Rowan's decision on Juno's S14-P01 review P2-2 (a); S14-P01 K1). Only the five team D18 knobs
    (``CEILING_REFS``, the ``live_*`` limits) carry a ``ceiling``, each exactly ``velocity.risk.ceiling:D18.<name>``;
    they have no constant and are not compared: ``_check_team_limits`` holds them under D18. Any other knob with a
    ``ceiling``, or one of the five without its own, refuses, so a ``code`` swapped for a ``ceiling`` never starts
    unchecked (Juno's K1 review, F1). A knob with neither reference, or both, refuses, and so does a ``code`` reference
    of another shape; all before any module is imported. A constant counts as a number only when it is one (an int, a
    float or a Decimal; text that reads as a number does not: F4). One error names every mismatch, sorted by knob, with
    both values. Nothing turns the check off (rule 5)."""
    refs: dict[str, str] = {}
    for name in sorted(knobs):
        knob = knobs[name]
        if ("code" in knob) == ("ceiling" in knob):
            raise ConfigError(f"knobs.toml: knobs.{name} needs a code or a ceiling reference, not "
                              f"{'both' if 'code' in knob else 'neither'}, so no knob runs unchecked (ADR-002 rule 6). "
                              "Refusing to start.")
        ceiling = CEILING_REFS.get(name)
        if ceiling is not None and knob.get("ceiling") != ceiling:
            raise ConfigError(f"knobs.toml: knobs.{name} is a team D18 limit: it needs ceiling = \"{ceiling}\" and no "
                              "code reference (ADR-002 rule 6). Refusing to start.")
        if ceiling is None and "ceiling" in knob:
            raise ConfigError(f"knobs.toml: knobs.{name}: a ceiling reference is only for the team's D18 limits "
                              f"({', '.join(sorted(CEILING_REFS))}); every other knob names its code constant, so no "
                              "knob runs unchecked (ADR-002 rule 6). Refusing to start.")
        if "code" in knob:
            if not isinstance(knob["code"], str) or not CODE_REF.fullmatch(knob["code"]):
                raise ConfigError(f"knobs.toml: knobs.{name}: code = {knob['code']!r} is not a "
                                  "velocity.<module>:<attribute> reference. Refusing to start.")
            refs[name] = knob["code"]
    mismatches = []
    for name, ref in refs.items():
        try:
            constant = code_value(ref)
        except ConfigError as exc:
            raise ConfigError(f"knobs.toml: knobs.{name}: {exc}. Refusing to start.") from None
        value = knobs[name]["value"]
        numeric = isinstance(constant, (int, float, Decimal))  # a bool is an int, but _number refuses it
        code, registry = _number(constant) if numeric else None, _number(value)
        if code is None or registry is None or code != registry:
            runs = constant if numeric else f"a {type(constant).__name__}"
            kind = "" if code is not None and registry is not None else " (both must be finite numbers)"
            mismatches.append(f"knobs.{name} = {value}, but the code runs {ref} = {runs}{kind}")
    if mismatches:
        raise ConfigError(f"knobs.toml: {'; '.join(mismatches)}; {CODE_RULE}")


def _risk_hash(sections: Mapping[str, Mapping[str, Any]], risk_knobs: Mapping[str, Any]) -> str:
    """SHA-256 of the risk and portfolio sections and the RISK knobs (ADR-002 rules 3 and 5; S14-P01): every risk
    value stays out of the receipt, and a change to any of them shows as ``risk_hash_changed``."""
    return _sha({**{name: sections[name] for name in RISK_SECTIONS}, "risk_knobs": risk_knobs})


@dataclass(frozen=True)
class RiskContract:
    """The risk section and the mode's own account allow-list (full ids): handed only to ``velocity.risk`` (ADR-002
    rule 3). PAPER's is ``paper_allow_list``; LIVE_READ_ONLY's and LIVE's is ``live_allow_list`` (Rowan's rule 2)."""

    section: Mapping[str, Any] = field(repr=False)
    allow_list: tuple[str, ...] = field(repr=False)


@dataclass(frozen=True)
class Settings:
    mode: Mode
    sections: Mapping[str, Mapping[str, Any]]  # every section except ``risk``
    config_hash: str
    risk_hash: str
    git_commit: str
    entries_allowed: bool
    missing_secrets: tuple[str, ...]
    allow_list_hmac: str | None
    mode_file: str  # the mode file read, as an absolute path (DATA_CONTRACTS §3; S14-P01)
    knob_values: Mapping[str, Any]  # the registry's values but the RISK ones, which are in risk_hash (S14-P01)
    risk_knob_names: frozenset[str]  # the RISK knobs' names, never their values: changed_record hides them (P3-1)
    _risk: RiskContract = field(repr=False)

    def get(self, section: str, key: str) -> Any:
        """A non-risk setting; ``risk`` is not in ``sections`` at all (it is handed only to velocity.risk)."""
        try:
            return self.sections[section][key]
        except KeyError:
            raise ConfigError(f"no setting {section}.{key} in {self.mode.value} "
                              "(risk is read only by velocity.risk)") from None

    def risk_contract_for_risk(self, caller: str) -> RiskContract:
        """Only velocity.risk may take the risk section and the allow-list (ADR-002 rule 3; an AST test enforces it)."""
        if caller not in RISK_CALLERS:
            raise ConfigError(f"{caller} may not read the risk section or the account allow-list")
        return self._risk

    def loaded_record(self) -> dict[str, Any]:
        """The settings part of the ``config_loaded`` record (docs/DATA_CONTRACTS.md §3; ADR-002 rule 5): mode, the
        mode file, hashes, git commit, the non-risk values and ``knob_values``, under the field names the ledger
        requires (``velocity.ledger.log.REQUIRED``; review R2-M1). The start adds ``engine_version`` and
        ``created_at``: ``velocity.config.startup.startup_records`` builds the whole record (S14-P01).

        The risk values are not here (``risk_hash`` is, the RISK knobs included); accounts are masked by
        ``redact.mask_account`` and the list is fingerprinted with a keyed HMAC, so the record cannot be brute-forced
        back to an id (ADR-002 rule 7)."""
        return {"kind": "config_loaded", "mode": self.mode.value, "mode_file": self.mode_file,
                "config_hash": self.config_hash, "risk_hash": self.risk_hash, "git_commit": self.git_commit,
                "entries_allowed": self.entries_allowed, "missing_secrets": list(self.missing_secrets),
                "allow_list_masked": [mask_account(a) for a in self._risk.allow_list],
                "allow_list_hmac": self.allow_list_hmac,
                "values": json.loads(_canonical(self.sections)),
                "knob_values": json.loads(_canonical(self.knob_values))}


def _flat(record: Mapping[str, Any], risk_knobs: Collection[str]) -> dict[str, Any]:
    """A ``config_loaded`` record's comparable settings by name: ``section.key`` for ``values``, ``knobs.<name>`` for
    ``knob_values``. A ``risk`` section in ``values`` and a RISK knob in ``knob_values`` are dropped: this build never
    writes them, but a record written by an older build or by hand may (Juno's S14-P01 review, P3-1)."""
    flat = {f"{s}.{k}": v for s, body in (record.get("values") or {}).items() if s != "risk"
            for k, v in (body or {}).items()}
    flat.update({f"knobs.{k}": v for k, v in (record.get("knob_values") or {}).items() if k not in risk_knobs})
    return flat


def changed_record(previous: Mapping[str, Any] | None, current: Mapping[str, Any], *,
                   risk_knobs: Collection[str]) -> dict[str, Any] | None:
    """The ``config_changed`` record against the previous start's ``config_loaded`` (DATA_CONTRACTS §3), or None, less
    the two fields the start adds (``alert_sent`` and ``created_at``; ``velocity.config.startup``, S14-P01).
    ``risk_knobs`` names the current registry's RISK knobs (``Settings.risk_knob_names``).

    Field names are the ledger's (``velocity.ledger.log.REQUIRED``; review R2-M1). ``changed_keys`` lists the
    ``section.key`` and ``knobs.<name>`` names that differ, and ``changed_values`` each one's ``old`` and ``new``
    value (null where a side has none): neither ever names a ``risk.*`` key, a RISK knob or the allow-list, which
    show only as the booleans ``risk_hash_changed`` and ``allow_list_changed`` (ADR-002 rules 3 and 7), whatever the
    previous record holds (P3-1). The ``portfolio`` section is listed (it is in ``Settings.sections``) and also hashed
    in ``risk_hash`` (P3-2). On an allow-list change the record carries the old and new masked forms and HMACs
    (``previous_allow_list_masked``, ``allow_list_masked``, ``previous_allow_list_hmac``, ``allow_list_hmac``; all four
    null when it did not change), never an id. A change of commit alone reads as ``changed_keys == []`` with two
    different commits (review S4)."""
    if not previous or previous.get("config_hash") == current.get("config_hash"):
        return None
    before, after = _flat(previous, risk_knobs), _flat(current, risk_knobs)
    keys = sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))
    allow_changed = previous.get("allow_list_hmac") != current.get("allow_list_hmac")
    return {"kind": "config_changed", "mode": current["mode"],
            "previous_config_hash": previous.get("config_hash"), "config_hash": current["config_hash"],
            "previous_git_commit": previous.get("git_commit"), "git_commit": current["git_commit"],
            "changed_keys": keys,
            "changed_values": {k: {"old": before.get(k), "new": after.get(k)} for k in keys},
            "risk_hash_changed": previous.get("risk_hash") != current.get("risk_hash"),
            "allow_list_changed": allow_changed,
            "previous_allow_list_masked": list(previous.get("allow_list_masked") or []) if allow_changed else None,
            "allow_list_masked": list(current.get("allow_list_masked") or []) if allow_changed else None,
            "previous_allow_list_hmac": previous.get("allow_list_hmac") if allow_changed else None,
            "allow_list_hmac": current.get("allow_list_hmac") if allow_changed else None}


def _parse(path: Path) -> tuple[str, dict[str, Any]]:
    if not path.is_file():
        raise ConfigError(f"missing settings file {path}")
    text = path.read_text(encoding="utf-8")
    try:
        return text, tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"{path.name}: not valid TOML ({exc})") from None


def _knobs(config_dir: Path) -> Mapping[str, Any]:
    _, data = _parse(config_dir / "knobs.toml")
    knobs = data.get("knobs")
    if not isinstance(knobs, dict):
        raise ConfigError("knobs.toml: missing the [knobs] registry")
    for section_key, name in KNOB_DEFAULTS.items():
        if not isinstance(knobs.get(name), dict) or "value" not in knobs[name]:
            raise ConfigError(f"knobs.toml: missing knob {name} (default for {'.'.join(section_key)})")
    return knobs


def _sections(mode: Mode, data: dict[str, Any], knobs: Mapping[str, Any], source: str) -> dict[str, dict[str, Any]]:
    unknown = sorted(set(data) - set(SCHEMA))
    if unknown:
        raise ConfigError(f"{source}: unknown section(s) {', '.join(unknown)}")
    out: dict[str, dict[str, Any]] = {}
    for section, (modes, keys) in SCHEMA.items():
        given = data.get(section)
        if mode not in modes:
            if given is not None:
                raise ConfigError(f"{source}: section [{section}] is not allowed in {mode.value}")
            continue
        given = given or {}
        if not isinstance(given, dict):
            raise ConfigError(f"{source}: [{section}] must be a table")
        extra = sorted(set(given) - set(keys))
        if extra:
            raise ConfigError(f"{source}: unknown key(s) {', '.join(f'{section}.{k}' for k in extra)}")
        values: dict[str, Any] = {}
        for name, key in keys.items():
            if name in given and (section, name) in KNOB_DEFAULTS:
                raise ConfigError(f"{source}: {section}.{name} may not differ by mode; it is set only in knobs.toml "
                                  "(ADR-002 rule 6)")
            if name in given:
                values[name] = _value(section, name, key, given[name])
            elif (section, name) in KNOB_DEFAULTS:
                knob = knobs[KNOB_DEFAULTS[(section, name)]]["value"]
                values[name] = _value(section, name, key, knob if not isinstance(knob, float) else str(knob))
            elif not key.required:
                values[name] = key.default
            else:
                raise ConfigError(f"{source}: missing required key {section}.{name} (no default for it)")
        out[section] = values
    return out


def _check_risk(mode: Mode, s: dict[str, dict[str, Any]], knobs: Mapping[str, Any], source: str) -> None:
    r, p = s["risk"], s["portfolio"]
    for smaller, larger in RISK_PAIRS:
        if r[smaller] > r[larger]:
            raise ConfigError(f"{source}: risk.{smaller} exceeds risk.{larger}")
    if not mode.live_contract:  # requirements §7's paper column, relative to the capital (Juno S12-P01 round 2, S-R2-1)
        if r["max_position_pct"] > NON_LIVE_MAX_POSITION_PCT:
            raise ConfigError(f"{source}: risk.max_position_pct must be <= 0.10 outside the live test (requirements §7)")
        capital = r["total_capital_usd"]
        for name, share in SECTION_7_SHARES.items():
            if r[name] > share * capital:
                raise ConfigError(f"{source}: risk.{name} = {r[name]} is above requirements §7's {share} of "
                                  f"total_capital_usd ({share * capital}) outside the live test")
        if p["max_positions"] > SECTION_7_MAX_POSITIONS:
            raise ConfigError(f"{source}: portfolio.max_positions = {p['max_positions']} is above requirements §7's "
                              f"{SECTION_7_MAX_POSITIONS} outside the live test")
    if mode.live_contract:
        for name, ceiling in D18.items():
            value = p[name] if name == "max_positions" else r[name]
            if value > ceiling:
                raise ConfigError(f"{source}: {name} = {value} is above the D18 ceiling {ceiling} "
                                  "(configuration may only tighten it)")
        _check_team_limits(s, knobs, source)


def _check_team_limits(s: dict[str, dict[str, Any]], knobs: Mapping[str, Any], source: str) -> None:
    """The D18 split (S12-P02; the operator, 2026-10-12: "it needs to be dynamic"): every limit Claude set as
    delegated, the total halt included (Juno's S12-P02 review, S3), is a team RISK knob in knobs.toml
    (``LIVE_RISK_KNOBS``). In LIVE and LIVE_READ_ONLY a knob that is missing, malformed or above its D18 ceiling
    refuses to start (the team may only tighten the code ceiling), and so does a mode-file value above its knob
    (configuration may only tighten the team's limit). The $300 total, the operator's own number, stays OPERATOR."""
    team: dict[str, Any] = {}
    for (section, name), knob_name in LIVE_RISK_KNOBS.items():
        knob = knobs.get(knob_name)
        if not isinstance(knob, dict) or "value" not in knob:
            raise ConfigError(f"knobs.toml: missing RISK knob {knob_name} (the team's {section}.{name} in "
                              "LIVE and LIVE_READ_ONLY)")
        try:
            limit = _value(section, name, SCHEMA[section][1][name], knob["value"])
        except ConfigError as exc:
            raise ConfigError(f"knobs.toml: {knob_name}: {exc}") from None
        if limit > D18[name]:
            raise ConfigError(f"knobs.toml: {knob_name} = {limit} is above the D18 ceiling {D18[name]} "
                              "(the team may only tighten it)")
        if s[section][name] > limit:
            raise ConfigError(f"{source}: {section}.{name} = {s[section][name]} is above its RISK knob "
                              f"{knob_name} = {limit} in knobs.toml (configuration may only tighten it)")
        team[name] = limit
    for smaller, larger in TEAM_PAIRS:
        if team[smaller] > team[larger]:
            raise ConfigError(f"knobs.toml: live_{smaller} = {team[smaller]} exceeds live_{larger} = {team[larger]}")


def _shared(mode: Mode, sections: Mapping[str, Mapping[str, Any]], config_dir: Path) -> None:
    """Rowan's rule 1 (2026-10-28; Juno's S12-P01 review round 2, data_dir): each key in ``SHARED_ACROSS_MODES`` is
    one value in all five committed mode files, so paper is never checked on data live does not read. At every start
    the other four files' values are checked as the loading file's was (``_value``; paths after ``~`` expansion, not
    as text) and compared with it. A difference or a missing value refuses to start, naming both files and the key."""
    for other in Mode:
        if other is mode:
            continue
        data = _parse(config_dir / other.file)[1]
        for section, name in SHARED_ACROSS_MODES:
            where, body = f"{section}.{name}", data.get(section)
            raw = body.get(name) if isinstance(body, dict) else None
            if raw is None:
                raise ConfigError(f"{other.file} has no {where}; it must equal {mode.file}'s (one value in all five "
                                  "mode files)")
            try:
                value = _value(section, name, SCHEMA[section][1][name], raw)
            except ConfigError as exc:
                raise ConfigError(f"{other.file}: {exc} (it must equal {mode.file}'s)") from None
            if value != sections[section][name]:
                raise ConfigError(f"{mode.file} and {other.file} differ on {where}; it is one value in all five mode "
                                  "files (docs/CONFIG_SCHEMA.md)")


# Every Settings that load() returned in this process, with the mode and sections it was built with (Juno's S13-P04
# review, P2-3). A frozen dataclass can still be copied with changes (``dataclasses.replace``), which makes a new
# object that never passed load()'s checks (``--live``, the port, the loopback host): `velocity.broker.wiring` builds
# broker objects only from an object listed here, unchanged. A lint against mistakes, not a sandbox: code that writes
# into this table on purpose gets past it, and review catches that.
_LOADED: dict[int, tuple[weakref.ref[Settings], Mode, Mapping[str, Mapping[str, Any]]]] = {}


def _sealed(settings: Settings) -> Settings:
    key = id(settings)

    def forget(ref: weakref.ref[Settings]) -> None:
        entry = _LOADED.get(key)
        if entry is not None and entry[0] is ref:  # not a newer object that reuses the id
            del _LOADED[key]

    _LOADED[key] = (weakref.ref(settings, forget), settings.mode, settings.sections)
    return settings


def is_loaded(settings: object) -> bool:
    """True only for a `Settings` that `load()` returned in this process, whose ``mode`` and ``sections`` are still the
    very objects it was built with. A copy (``dataclasses.replace``, even with no change) is not, nor is an object
    whose ``mode`` or ``sections`` was overwritten (even with an equal value). Only those two fields are compared: an
    overwritten other field (a hash, ``entries_allowed``) is not seen here (Juno's S13-P04 review, R2-3)."""
    entry = _LOADED.get(id(settings))
    return (entry is not None and entry[0]() is settings and getattr(settings, "mode", None) is entry[1]
            and getattr(settings, "sections", None) is entry[2])


def is_loopback(host: object) -> bool:
    """True for an IP literal on the loopback range (127.0.0.0/8, ::1). A host name, "localhost" included, is not:
    what a name resolves to is the machine's hosts file, not this setting (ADR-014 rule 3, S13-P04)."""
    if not isinstance(host, str):
        return False
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _kind(account: object) -> str | None:
    """PAPER for a full ``DU…`` id, LIVE for a full ``U…`` id, None for anything else (as ``velocity.risk.account``)."""
    if not isinstance(account, str) or not ACCOUNT_ID.fullmatch(account):
        return None
    return "PAPER" if account.startswith("DU") else "LIVE"


def _allow_list(path: Path, body: Mapping[str, Any], name: str, kind: str) -> tuple[str, ...]:
    """One allow-list of full ids, all of ``kind``. Messages name the file and key, never an id (ADR-002 rule 7)."""
    accounts = body.get(name, [])
    where, shape = f"{path}: account.{name}", "DU…" if kind == "PAPER" else "U…"
    if not isinstance(accounts, list) or not all(isinstance(a, str) for a in accounts):
        raise ConfigError(f"{where} must be a list of full {kind.lower()} account ids ({shape})")
    for account in accounts:
        found = _kind(account)
        if found is None:
            raise ConfigError(f"{where} holds a value that is not a full IBKR account id; it takes only {shape} ids")
        if found != kind:
            raise ConfigError(f"{where} holds a {found.lower()} account id; it takes only {kind.lower()} ({shape}) ids")
    return tuple(accounts)


def _local(mode: Mode, path: Path) -> tuple[str, ...]:
    """The machine-local file at its fixed path; returns the allow-list of ``mode`` only (Rowan's rule 2)."""
    data: dict[str, Any] = _parse(path)[1] if path.exists() else {}
    for section, body in data.items():
        if section not in LOCAL_SCHEMA:
            raise ConfigError(f"{path}: unknown section [{section}]")
        if not isinstance(body, dict):
            raise ConfigError(f"{path}: [{section}] must be a table")
        extra = sorted(set(body) - LOCAL_SCHEMA[section])
        if extra:
            hint = (f" (account.allow_list is split into account.{PAPER_LIST} and account.{LIVE_LIST}; rename it)"
                    if section == "account" and "allow_list" in extra else "")
            raise ConfigError(f"{path}: unknown key(s) {', '.join(f'{section}.{k}' for k in extra)}{hint}")
    if not mode.connects:
        return ()  # DEV and BACKTEST never read the account allow-lists
    body = data.get("account", {})
    paper = _allow_list(path, body, PAPER_LIST, "PAPER")  # both lists are checked whatever the mode
    live = _allow_list(path, body, LIVE_LIST, "LIVE")
    if not mode.live_contract:
        return paper  # may be empty: the paper Gateway and risk's DU check at connect guard PAPER
    if not live:  # LIVE_READ_ONLY too: it checks the contract S16 runs (Juno S12-P01 round 2, S2)
        raise ConfigError(f"{path}: {mode.value} needs a non-empty account.{LIVE_LIST}")
    return live


def _secret(lookup: Callable[[str], Any], name: str) -> str | None:
    """A secret's text, or None when it is missing or blank: a blank never stands in for a secret (ADR-002 rule 7;
    Juno round 2, S-R2-2). Anything but text refuses to start, naming the key and never the value (S-R2-3)."""
    value = lookup(name)
    if value is not None and not isinstance(value, str):
        raise ConfigError(f"{name}: a secret must be text, got a {type(value).__name__} (refusing to start)")
    return value if value and value.strip() else None


def load(mode: Mode | str, *, live_flag: bool = False, config_dir: Path = CONFIG_DIR,
         local_path: Path = LOCAL_SETTINGS, secrets: Callable[[str], str | None] | None = None) -> Settings:
    """Load and check the settings for ``mode``; raise ConfigError on any problem (never start half-configured)."""
    try:
        mode = Mode(mode)
    except ValueError:
        raise ConfigError(f"unknown mode {mode!r}") from None
    if not isinstance(live_flag, bool):
        raise ConfigError("live_flag must be True or False")
    if (mode is Mode.LIVE) != live_flag:
        raise ConfigError("LIVE needs the --live confirmation flag, and --live is only for LIVE")
    path = config_dir / mode.file
    text, data = _parse(path)
    if ACCOUNT_SHAPED.search(text):
        raise ConfigError(f"{path.name}: holds an account-number-shaped value; accounts live only in machine-local settings")
    knobs = _knobs(config_dir)
    sections = _sections(mode, data, knobs, path.name)
    execution = sections["execution"]  # both set only in knobs.toml (KNOB_DEFAULTS)
    if execution["stop_slippage_bps"] < execution["slippage_bps"]:  # Juno's S12-P03 review, P3-5
        raise ConfigError(f"knobs.toml: stop_slippage_bps = {execution['stop_slippage_bps']} is below slippage_bps = "
                          f"{execution['slippage_bps']}; a stop's fill pays the larger, so config_loaded would record "
                          "a slippage no fill pays")
    if sections["environment"]["mode"] is not mode:
        raise ConfigError(f"{path.name} says mode {sections['environment']['mode'].value}, the command line says {mode.value}")
    if mode.connects and sections["broker"]["port"] != PORTS[mode]:
        raise ConfigError(f"{path.name}: broker.port must be {PORTS[mode]} in {mode.value}")
    if mode in LOOPBACK_MODES and not is_loopback(sections["broker"]["host"]):
        raise ConfigError(f"{path.name}: broker.host must be a loopback address (an IP literal in 127.0.0.0/8 or ::1, "
                          f"such as 127.0.0.1) in {mode.value}: Velocity reaches only a Gateway on its own "
                          "machine (ADR-014 rule 3, ADR-017 rule 1)")
    if mode in (Mode.PAPER, Mode.LIVE) and not sections["notify"]["telegram"]:
        raise ConfigError(f"{path.name}: notify.telegram must be true in {mode.value} (halts message the operator, D19)")
    _check_risk(mode, sections, knobs, path.name)
    knob_values, risk_knobs = _knob_values(knobs)
    _check_code_knobs(knobs)  # after _knob_values, so a malformed value keeps its own message (rule 6, 2026-12-10)
    risk_hash = _risk_hash(sections, risk_knobs)
    if mode is Mode.LIVE_READ_ONLY:
        _, live_data = _parse(config_dir / Mode.LIVE.file)
        live = _sections(Mode.LIVE, live_data, knobs, Mode.LIVE.file)
        if _risk_hash(live, risk_knobs) != risk_hash:
            raise ConfigError("live_read_only.toml: the risk and portfolio sections must equal live.toml's")
    _shared(mode, sections, config_dir)
    allow = _local(mode, local_path)
    lookup = secrets or (lambda name: None)
    missing: tuple[str, ...] = ()
    if mode in (Mode.PAPER, Mode.LIVE):
        missing = tuple(name for name in SAFETY_SECRETS if _secret(lookup, name) is None)
    key = _secret(lookup, RECEIPT_KEY) if allow else None
    if allow and (not key or len(key) < RECEIPT_KEY_MIN):
        raise ConfigError(f"{RECEIPT_KEY} is missing or shorter than {RECEIPT_KEY_MIN} characters; the account "
                          "allow-list receipt needs it (refusing to start)")
    digest = _allow_list_hmac(allow, key) if allow and key else None
    risk = RiskContract(MappingProxyType(dict(sections.pop("risk"))), allow)
    frozen = MappingProxyType({k: MappingProxyType(dict(v)) for k, v in sections.items()})
    commit = _git_commit()
    # every knob's effective value goes into config_hash (ADR-002 rule 6): the RISK knobs through risk_hash
    effective = {"sections": sections, "risk_hash": risk_hash, "allow_list_hmac": digest, "knob_values": knob_values}
    return _sealed(Settings(mode, frozen, _sha({"effective": effective, "commit": commit}), risk_hash, commit,
                            entries_allowed=not missing, missing_secrets=missing, allow_list_hmac=digest,
                            mode_file=str(path.resolve()), knob_values=MappingProxyType(knob_values),
                            risk_knob_names=frozenset(risk_knobs), _risk=risk))
