"""The configuration loader (S12-P01). See velocity/config/__init__.py and docs/CONFIG_SCHEMA.md."""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import tomllib
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from enum import Enum
from pathlib import Path
from types import MappingProxyType
from typing import Any, Callable, Mapping

from velocity.risk.ceiling import D18

ROOT = Path(__file__).resolve().parents[2]
CONFIG_DIR = ROOT / "config"
LOCAL_SETTINGS = Path.home() / "velocity-data" / "settings.toml"
ACCOUNT_SHAPED = re.compile(r"\b(?:DU|U|DF|F)\d{5,}\b")
ACCOUNT_ID = re.compile(r"^(DU|U)\d+$")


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
    "risk": (ALL, {"max_position_pct": Key("fraction", check=lambda v: 0 < v <= Decimal("0.50"), rule="> 0 and <= 0.50"),
                   "max_position_usd": Key("money"), "planned_loss_per_trade_usd": Key("money"),
                   "daily_halt_usd": Key("money"), "total_halt_usd": Key("money"), "total_capital_usd": Key("money")}),
    "execution": (ALL, {"slippage_bps": Key("money", required=False, check=lambda v: 0 <= v <= 100, rule="0-100"),
                        "participation": Key("fraction", required=False, check=lambda v: 0 < v <= 1, rule="> 0 and <= 1")}),
    "logging": (ALL, {"level": Key("level", required=False, default="INFO")}),
    "persistence": (ALL, {"ledger_path": Key("path"), "journal_path": Key("path")}),
    "notify": (CONNECTED, {"telegram": Key("bool")}),
}
KNOB_DEFAULTS = {("universe", "min_price"): "liquidity_min_price",
                 ("universe", "min_dollar_volume_20d"): "liquidity_min_dollar_volume_20d",
                 ("research", "stale_days"): "research_stale_days",
                 ("execution", "slippage_bps"): "slippage_bps", ("execution", "participation"): "fill_participation"}
LOCAL_SCHEMA = {"sec": {"user_agent"}, "botdata": {"source"}, "account": {"allow_list"}}
PORTS = {Mode.PAPER: 4002, Mode.LIVE_READ_ONLY: 4001, Mode.LIVE: 4001}
SAFETY_SECRETS = ("velocity-telegram-token", "velocity-telegram-chat", "velocity-flex-token")


def _value(section: str, name: str, key: Key, raw: Any) -> Any:
    where = f"{section}.{name}"
    if key.kind in ("money", "fraction"):
        if not isinstance(raw, (str, int)) or isinstance(raw, bool):
            raise ConfigError(f"{where}: write money and fractions as strings (\"0.10\"), got {raw!r}")
        try:
            value: Any = Decimal(str(raw))
        except InvalidOperation:
            raise ConfigError(f"{where}: not a number: {raw!r}") from None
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


def _mask(account: str) -> str:
    return account[:2] + "*" * max(0, len(account) - 5) + account[-3:]


@dataclass(frozen=True)
class Settings:
    mode: Mode
    sections: Mapping[str, Mapping[str, Any]]
    config_hash: str
    risk_hash: str
    commit: str
    entries_allowed: bool
    missing_secrets: tuple[str, ...]
    _allow_list: tuple[str, ...] = field(repr=False, default=())

    def get(self, section: str, key: str) -> Any:
        if section == "risk":
            raise ConfigError("the risk section is read only by velocity.risk (risk_section_for_risk)")
        return self.sections[section][key]

    def risk_section_for_risk(self, caller: str) -> Mapping[str, Any]:
        """Only velocity.risk may read the risk section (ADR-002 rule 3)."""
        if not caller.startswith("velocity.risk"):
            raise ConfigError(f"{caller} may not read the risk section")
        return self.sections["risk"]

    def allow_list_for_risk(self, caller: str) -> tuple[str, ...]:
        if not caller.startswith("velocity.risk"):
            raise ConfigError(f"{caller} may not read the account allow-list")
        return self._allow_list

    def loaded_record(self) -> dict[str, Any]:
        """The ``config_loaded`` ledger record (docs/DATA_CONTRACTS.md §3): hash, commit, mode, non-secret values."""
        values = {s: {k: v for k, v in kv.items()} for s, kv in self.sections.items()}
        return {"kind": "config_loaded", "mode": self.mode.value, "config_hash": self.config_hash,
                "risk_hash": self.risk_hash, "commit": self.commit, "entries_allowed": self.entries_allowed,
                "missing_secrets": list(self.missing_secrets),
                "allow_list_masked": [_mask(a) for a in self._allow_list],
                "allow_list_sha256": hashlib.sha256(",".join(sorted(self._allow_list)).encode()).hexdigest(),
                "values": json.loads(_canonical(values))}


def changed_record(previous: Mapping[str, Any] | None, current: Mapping[str, Any]) -> dict[str, Any] | None:
    """A ``config_changed`` record listing the keys that differ from the previous start, or None."""
    if not previous or previous.get("config_hash") == current.get("config_hash"):
        return None
    before, after = previous.get("values", {}), current.get("values", {})
    keys = sorted({f"{s}.{k}" for s in set(before) | set(after)
                   for k in set(before.get(s, {})) | set(after.get(s, {}))
                   if before.get(s, {}).get(k) != after.get(s, {}).get(k)})
    if previous.get("allow_list_sha256") != current.get("allow_list_sha256"):
        keys.append("account.allow_list")
    return {"kind": "config_changed", "mode": current["mode"], "keys": keys,
            "from": previous.get("config_hash"), "to": current.get("config_hash")}


def _parse(path: Path) -> dict[str, Any]:
    if not path.exists():
        raise ConfigError(f"missing settings file {path}")
    text = path.read_text(encoding="utf-8")
    return text, tomllib.loads(text)  # type: ignore[return-value]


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


def _check_risk(mode: Mode, s: dict[str, dict[str, Any]], source: str) -> None:
    r, p = s["risk"], s["portfolio"]
    if r["planned_loss_per_trade_usd"] > r["max_position_usd"]:
        raise ConfigError(f"{source}: risk.planned_loss_per_trade_usd exceeds risk.max_position_usd")
    if r["daily_halt_usd"] > r["total_halt_usd"]:
        raise ConfigError(f"{source}: risk.daily_halt_usd exceeds risk.total_halt_usd")
    if r["max_position_usd"] > r["total_capital_usd"]:
        raise ConfigError(f"{source}: risk.max_position_usd exceeds risk.total_capital_usd")
    if not mode.live_contract and r["max_position_pct"] > Decimal("0.10"):
        raise ConfigError(f"{source}: risk.max_position_pct must be <= 0.10 outside the live test (requirements §7)")
    if mode.live_contract:
        for name, ceiling in D18.items():
            value = p[name] if name == "max_positions" else r[name]
            if value > ceiling:
                raise ConfigError(f"{source}: {name} = {value} is above the D18 ceiling {ceiling} "
                                  "(configuration may only tighten it)")


def _local(mode: Mode, path: Path) -> tuple[str, ...]:
    if not path.exists():
        data: dict[str, Any] = {}
    else:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    for section, body in data.items():
        if section not in LOCAL_SCHEMA:
            raise ConfigError(f"{path}: unknown section [{section}]")
        extra = sorted(set(body) - LOCAL_SCHEMA[section])
        if extra:
            raise ConfigError(f"{path}: unknown key(s) {', '.join(f'{section}.{k}' for k in extra)}")
    if not mode.connects:
        return ()  # DEV and BACKTEST never read the account allow-list
    accounts = data.get("account", {}).get("allow_list", [])
    if not isinstance(accounts, list) or not all(isinstance(a, str) and ACCOUNT_ID.match(a) for a in accounts):
        raise ConfigError(f"{path}: account.allow_list must be a list of full IBKR account ids (DU… or U…)")
    if mode is Mode.LIVE:
        if not accounts:
            raise ConfigError(f"{path}: LIVE needs a non-empty account.allow_list")
        if any(a.startswith("DU") for a in accounts):
            raise ConfigError(f"{path}: a paper (DU…) account cannot be on the LIVE allow-list")
    return tuple(accounts)


def load(mode: Mode | str, *, live_flag: bool = False, config_dir: Path = CONFIG_DIR,
         local_path: Path = LOCAL_SETTINGS, secrets: Callable[[str], str | None] | None = None) -> Settings:
    """Load and check the settings for ``mode``; raise ConfigError on any problem (never start half-configured)."""
    try:
        mode = Mode(mode)
    except ValueError:
        raise ConfigError(f"unknown mode {mode!r}") from None
    if (mode is Mode.LIVE) != bool(live_flag):
        raise ConfigError("LIVE needs the --live confirmation flag, and --live is only for LIVE")
    path = config_dir / mode.file
    text, data = _parse(path)
    if ACCOUNT_SHAPED.search(text):
        raise ConfigError(f"{path.name}: holds an account-number-shaped value; accounts live only in machine-local settings")
    knobs = tomllib.loads((config_dir / "knobs.toml").read_text(encoding="utf-8"))["knobs"]
    sections = _sections(mode, data, knobs, path.name)
    if sections["environment"]["mode"] is not mode:
        raise ConfigError(f"{path.name} says mode {sections['environment']['mode'].value}, the command line says {mode.value}")
    if mode.connects and sections["broker"]["port"] != PORTS[mode]:
        raise ConfigError(f"{path.name}: broker.port must be {PORTS[mode]} in {mode.value}")
    if mode in (Mode.PAPER, Mode.LIVE) and not sections["notify"]["telegram"]:
        raise ConfigError(f"{path.name}: notify.telegram must be true in {mode.value} (halts message the operator, D19)")
    _check_risk(mode, sections, path.name)
    risk_hash = _sha({"risk": sections["risk"], "portfolio": sections["portfolio"]})
    if mode is Mode.LIVE_READ_ONLY:
        _, live_data = _parse(config_dir / Mode.LIVE.file)
        live = _sections(Mode.LIVE, live_data, knobs, Mode.LIVE.file)
        if _sha({"risk": live["risk"], "portfolio": live["portfolio"]}) != risk_hash:
            raise ConfigError("live_read_only.toml: the risk and portfolio sections must equal live.toml's")
    allow = _local(mode, local_path)
    missing: tuple[str, ...] = ()
    if mode in (Mode.PAPER, Mode.LIVE):
        lookup = secrets or (lambda name: None)
        missing = tuple(name for name in SAFETY_SECRETS if not lookup(name))
    frozen = MappingProxyType({k: MappingProxyType(dict(v)) for k, v in sections.items()})
    commit = _git_commit()
    effective = {"sections": sections, "allow_list_sha256": hashlib.sha256(",".join(sorted(allow)).encode()).hexdigest()}
    return Settings(mode, frozen, _sha({"effective": effective, "commit": commit}), risk_hash, commit,
                    entries_allowed=not missing, missing_secrets=missing, _allow_list=allow)
