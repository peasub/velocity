"""Settings that fail closed (S12-P01; ADR-002, ADR-016, docs/CONFIG_SCHEMA.md; Juno's S04-P10 review S5 named tests
and Juno's S12-P01 review M1-M6).

Every refuse-to-start branch in ``velocity.config.loader`` has a row below that names the key in the message. All
account ids and tokens here are obvious fakes.
"""

from __future__ import annotations

import ast
import hashlib
import hmac
import json
import logging
import re
import shutil
import tomllib
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from velocity.config import ConfigError, Mode, load, loader
from velocity.config.loader import RECEIPT_KEY, SAFETY_SECRETS, changed_record
from velocity.ledger.log import REQUIRED, AppendLog
from velocity.reporting.redact import mask_account
from velocity.risk.ceiling import D18, D18_OPERATOR, D18_TEAM

ROOT = Path(__file__).resolve().parents[2]
FAKE_ACCOUNT = "U1234567"
FAKE_TOKEN = "123456789:FAKEfakeFAKEfakeFAKEfakeFAKEfake00"
FAKE_KEY = "fake-receipt-key-for-tests-only-0123456789"
RISK_KNOB_NAMES = frozenset({f"live_{name}" for name in D18_TEAM} | {"pending_result_alert_minutes"})  # S14-P01


def secrets_with(key: str | None = FAKE_KEY, token: str = FAKE_TOKEN):
    return lambda name: key if name == RECEIPT_KEY else token


ALL_SECRETS = secrets_with()


@pytest.fixture()
def cfg(tmp_path: Path) -> Path:
    d = tmp_path / "config"
    shutil.copytree(ROOT / "config", d)
    return d


@pytest.fixture()
def local(tmp_path: Path) -> Path:
    p = tmp_path / "settings.toml"
    p.write_text(f'[account]\nlive_allow_list = ["{FAKE_ACCOUNT}"]\n', encoding="utf-8")
    return p


def edit(cfg: Path, mode: str, old: str, new: str) -> None:
    path = cfg / f"{mode}.toml"
    text = path.read_text(encoding="utf-8")
    assert old in text, old
    path.write_text(text.replace(old, new, 1), encoding="utf-8")


def set_key(cfg: Path, mode: str, key: str, literal: str) -> None:
    """Replace the line ``key = ...`` (every key name is unique within a mode file)."""
    path = cfg / f"{mode}.toml"
    text, n = re.subn(rf"(?m)^{key} = .*$", lambda _: f"{key} = {literal}", path.read_text(encoding="utf-8"))
    assert n == 1, key
    path.write_text(text, encoding="utf-8")


def load_mode(mode: Mode | str, cfg: Path, local: Path, secrets=ALL_SECRETS):
    return load(mode, live_flag=Mode(mode) is Mode.LIVE, config_dir=cfg, local_path=local, secrets=secrets)


def test_every_committed_mode_file_loads(cfg: Path, local: Path) -> None:
    for mode in Mode:
        s = load_mode(mode, cfg, local)
        assert s.mode is mode and s.entries_allowed and len(s.config_hash) == 64


# --- M2: one row per refuse-to-start branch, each naming the key --------------------------------------------------

def _drop(key: str):
    return lambda cfg, mode: edit(cfg, mode, re.search(rf"(?m)^{key} = .*\n", (cfg / f"{mode}.toml").read_text())[0], "")


def _set(key: str, literal: str):
    return lambda cfg, mode: set_key(cfg, mode, key, literal)


def _after(header: str, line: str):
    return lambda cfg, mode: edit(cfg, mode, header, f"{header}\n{line}")


def _prepend(text: str):
    def go(cfg: Path, mode: str) -> None:
        path = cfg / f"{mode}.toml"
        path.write_text(text + path.read_text(encoding="utf-8"), encoding="utf-8")
    return go


def _knob(name: str, literal: str):
    def go(cfg: Path, mode: str) -> None:
        path = cfg / "knobs.toml"
        text = path.read_text(encoding="utf-8")
        block = text.index(f"[knobs.{name}]")
        text = text[:block] + re.sub(r"(?m)^value = .*$", f"value = {literal}", text[block:], count=1)
        path.write_text(text, encoding="utf-8")
    return go


PAPER_REFUSALS = [
    # closed schema (ADR-002 rule 1)
    ("unknown key", _after("[risk]", 'max_postion_usd = "1"'), "unknown key(s) risk.max_postion_usd"),
    ("unknown section", lambda c, m: edit(c, m, "[environment]", "[enviroment]"), "unknown section(s) enviroment"),
    ("missing key", _drop("daily_halt_usd"), "missing required key risk.daily_halt_usd"),
    ("section not a table", _prepend('logging = "INFO"\n'), "[logging] must be a table"),
    ("unknown mode in file", _set("mode", '"SHADOW"'), "environment.mode: unknown mode 'SHADOW'"),
    ("empty text", _set("host", '""'), "broker.host: must be text"),
    ("text not text", _set("host", "5"), "broker.host: must be text"),
    ("int not int", _set("max_positions", '"8"'), "portfolio.max_positions: must be a whole number"),
    ("bool is not int", _set("max_positions", "true"), "portfolio.max_positions: must be a whole number"),
    ("bool not bool", _set("telegram", '"yes"'), "notify.telegram: must be true or false"),
    ("bad log level", _prepend('[logging]\nlevel = "TRACE"\n\n'), "logging.level: must be DEBUG, INFO or WARNING"),
    ("client_id 17", _set("client_id", "17"), "broker.client_id: 17 is out of range"),
    ("client_id 0", _set("client_id", "0"), "broker.client_id: 0 is out of range"),
    ("client_id 1000", _set("client_id", "1000"), "broker.client_id: 1000 is out of range"),
    ("max_positions 0", _set("max_positions", "0"), "portfolio.max_positions: 0 is out of range"),
    ("max_positions 21", _set("max_positions", "21"), "portfolio.max_positions: 21 is out of range"),
    # money: Decimal from strings only, finite, > 0 (M5)
    ("money as float", _set("max_position_usd", "30000.5"), "risk.max_position_usd: write money and fractions as strings"),
    ("money as bool", _set("max_position_usd", "true"), "risk.max_position_usd: write money and fractions as strings"),
    ("money not a number", _set("total_halt_usd", '"abc"'), "risk.total_halt_usd: not a number"),
    ("money zero", _set("total_capital_usd", '"0"'), "risk.total_capital_usd: must be > 0"),
    ("money negative", _set("daily_halt_usd", '"-5"'), "risk.daily_halt_usd: must be > 0"),
    ("Infinity", _set("total_halt_usd", '"Infinity"'), "risk.total_halt_usd: must be a finite number"),
    ("-Infinity", _set("daily_halt_usd", '"-Infinity"'), "risk.daily_halt_usd: must be a finite number"),
    ("NaN", _set("total_capital_usd", '"NaN"'), "risk.total_capital_usd: must be a finite number"),
    ("sNaN", _set("planned_loss_per_trade_usd", '"sNaN"'), "risk.planned_loss_per_trade_usd: must be a finite"),
    ("pct NaN", _set("max_position_pct", '"NaN"'), "risk.max_position_pct: must be a finite number"),
    ("pct zero", _set("max_position_pct", '"0"'), "risk.max_position_pct: '0' is out of range"),
    ("pct above 1", _set("max_position_pct", '"1.01"'), "risk.max_position_pct: '1.01' is out of range"),
    # cross-checks (_check_risk)
    ("loss above position", _set("planned_loss_per_trade_usd", '"30001"'),
     "risk.planned_loss_per_trade_usd exceeds risk.max_position_usd"),
    ("daily above total", _set("daily_halt_usd", '"30000.01"'), "risk.daily_halt_usd exceeds risk.total_halt_usd"),
    ("position above capital", _set("max_position_usd", '"300000.01"'),
     "risk.max_position_usd exceeds risk.total_capital_usd"),
    ("paper share above 0.10", _set("max_position_pct", '"0.11"'), "risk.max_position_pct must be <= 0.10"),
    # mode agreement, broker and notify (ADR-002 rule 4, D19)
    ("port", _set("port", "4001"), "broker.port must be 4002"),
    ("telegram off", _set("telegram", "false"), "notify.telegram must be true"),
    # paths (S9)
    ("path in repo", _set("data_dir", f'"{ROOT}/runtime"'), "environment.data_dir: must be outside the repo"),
    ("empty path", _set("journal_path", '""'), "persistence.journal_path: must be a path"),
    ("path not text", _set("data_dir", "5"), "environment.data_dir: must be a path"),
    ("relative path", _set("ledger_path", '"relative/dir"'), "persistence.ledger_path: must be an absolute path"),
    # knobs fixed across modes (M6, ADR-002 rule 6): one row per section
    ("universe knob in mode file", _prepend('[universe]\nmin_price = "0.01"\n\n'), "universe.min_price may not differ by mode"),
    ("research knob in mode file", _prepend("[research]\nstale_days = 30\n\n"), "research.stale_days may not differ by mode"),
    ("execution knob in mode file", _prepend('[execution]\nparticipation = "0.5"\n\n'),
     "execution.participation may not differ by mode"),
    # knob registry ranges (the knob value is checked with the same rules)
    ("stale_days knob 0", _knob("research_stale_days", "0"), "research.stale_days: 0 is out of range"),
    ("slippage knob 101", _knob("slippage_bps", '"101"'), "execution.slippage_bps: '101' is out of range"),
    ("participation knob 0", _knob("fill_participation", '"0"'), "execution.participation: '0' is out of range"),
    ("participation knob 1.5", _knob("fill_participation", '"1.5"'), "execution.participation: '1.5' is out of range"),
    ("min_price knob Infinity", _knob("liquidity_min_price", '"Infinity"'), "universe.min_price: must be a finite"),
    # files (S6: every failure is a ConfigError)
    ("account-shaped value", _set("host", '"127.0.0.1"  # account DU1234567'), "paper.toml: holds an account-number-shaped"),
    ("bad TOML", _prepend("[risk\n"), "paper.toml: not valid TOML"),
    ("duplicate key", _after("[risk]", 'total_halt_usd = "1"'), "paper.toml: not valid TOML"),
    ("missing mode file", lambda c, m: (c / f"{m}.toml").unlink(), "missing settings file"),
    ("missing knobs.toml", lambda c, m: (c / "knobs.toml").unlink(), "missing settings file"),
    ("knobs.toml bad TOML", lambda c, m: (c / "knobs.toml").write_text("[knobs\n"), "knobs.toml: not valid TOML"),
    ("knobs registry missing", lambda c, m: (c / "knobs.toml").write_text("budget = 25\n"), "missing the [knobs] registry"),
    ("knob missing", lambda c, m: edit(c, "knobs", "[knobs.slippage_bps]", "[knobs.slippage_bps_old]"),
     "missing knob slippage_bps (default for execution.slippage_bps)"),
]


@pytest.mark.parametrize("change, words", [r[1:] for r in PAPER_REFUSALS], ids=[r[0] for r in PAPER_REFUSALS])
def test_bad_paper_settings_refuse_to_start_and_name_the_problem(cfg: Path, local: Path, change, words: str) -> None:
    change(cfg, "paper")
    with pytest.raises(ConfigError, match=re.escape(words)):
        load_mode("PAPER", cfg, local)


@pytest.mark.parametrize("mode", ["dev", "backtest"])
@pytest.mark.parametrize("section", ["broker", "notify"])
def test_connected_sections_refuse_in_dev_and_backtest(cfg: Path, local: Path, mode: str, section: str) -> None:
    body = {"broker": 'host = "x"\nport = 4002\nclient_id = 5', "notify": "telegram = true"}[section]
    edit(cfg, mode, "[portfolio]", f"[{section}]\n{body}\n\n[portfolio]")
    with pytest.raises(ConfigError, match=rf"section \[{section}\] is not allowed in {mode.upper()}"):
        load_mode(mode.upper(), cfg, local)


# --- D18 ceiling (ADR-002 rule 3): every number +$0.01, the share and the count, in LIVE and LIVE_READ_ONLY --------

D18_ROWS = [(k, str(v + Decimal("0.01"))) for k, v in D18.items() if isinstance(v, Decimal)] + [("max_positions", "3")]


def test_d18_rows_cover_every_ceiling() -> None:
    assert {k for k, _ in D18_ROWS} == set(D18) and len(D18_ROWS) == 7


@pytest.mark.parametrize("mode", ["live", "live_read_only"])
@pytest.mark.parametrize("key, value", D18_ROWS)
def test_d18_plus_one_cent_refuses(cfg: Path, local: Path, mode: str, key: str, value: str) -> None:
    set_key(cfg, mode, key, value if key == "max_positions" else f'"{value}"')
    with pytest.raises(ConfigError, match=rf"{key} = {re.escape(value)} is above the D18 ceiling"):
        load_mode(mode.upper(), cfg, local)


# --- the D18 split (S12-P02; operator, 2026-10-12: "it needs to be dynamic"): per-trade limits are RISK knobs -------

TEAM_ROWS = [  # knob, mode-file key, one step above the D18 ceiling, a tighter value
    ("live_max_positions", "max_positions", "3", "1"),
    ("live_max_position_usd", "max_position_usd", '"150.01"', '"100"'),
    ("live_planned_loss_per_trade_usd", "planned_loss_per_trade_usd", '"5.01"', '"4"'),
    ("live_daily_halt_usd", "daily_halt_usd", '"15.01"', '"10"'),
    ("live_total_halt_usd", "total_halt_usd", '"50.01"', '"40"'),  # team-set, not the operator's (Juno S12-P02, S3)
]


def test_team_rows_cover_every_team_limit() -> None:
    assert {r[1] for r in TEAM_ROWS} == set(D18_TEAM) and {r[0] for r in TEAM_ROWS} == set(
        loader.LIVE_RISK_KNOBS.values())


@pytest.mark.parametrize("mode", ["LIVE", "LIVE_READ_ONLY"])
@pytest.mark.parametrize("knob, key, above, tighter", TEAM_ROWS)
def test_a_team_knob_above_its_d18_ceiling_refuses(cfg: Path, local: Path, mode: str, knob: str, key: str,
                                                   above: str, tighter: str) -> None:
    _knob(knob, above)(cfg, mode)
    with pytest.raises(ConfigError, match=re.escape(f"knobs.toml: {knob} = {above.strip(chr(34))} is above the D18 "
                                                    f"ceiling {D18[key]} (the team may only tighten it)")):
        load_mode(mode, cfg, local)


@pytest.mark.parametrize("mode", ["live", "live_read_only"])
@pytest.mark.parametrize("knob, key, above, tighter", TEAM_ROWS)
def test_a_live_value_above_its_team_knob_refuses(cfg: Path, local: Path, mode: str, knob: str, key: str,
                                                  above: str, tighter: str) -> None:
    _knob(knob, tighter)(cfg, mode)
    with pytest.raises(ConfigError, match=re.escape(f"{mode}.toml: ") + r"\w+\." + re.escape(
            f"{key} = {D18[key]} is above its RISK knob {knob} = {tighter.strip(chr(34))} in knobs.toml")):
        load_mode(mode.upper(), cfg, local)


@pytest.mark.parametrize("knob, key, above, tighter", TEAM_ROWS)
def test_the_team_tightens_a_limit_with_its_knob_and_the_live_files(cfg: Path, local: Path, knob: str, key: str,
                                                                    above: str, tighter: str) -> None:
    """Dynamic inside the ceiling: a tighter knob with the same value in both LIVE files loads, and risk gets it."""
    _knob(knob, tighter)(cfg, "live")
    for mode in ("live", "live_read_only"):
        set_key(cfg, mode, key, tighter)
    for mode in ("LIVE", "LIVE_READ_ONLY"):
        s = load_mode(mode, cfg, local)
        got = s.get("portfolio", key) if key == "max_positions" else s.risk_contract_for_risk("velocity.risk").section[key]
        assert got == (int(tighter) if key == "max_positions" else Decimal(tighter.strip('"'))), (mode, key)


@pytest.mark.parametrize("mode", ["LIVE", "LIVE_READ_ONLY"])
def test_team_knobs_that_contradict_each_other_refuse(cfg: Path, local: Path, mode: str) -> None:
    """With the total halt a team knob (Juno's S12-P02 review, S3), the knobs must agree with each other as a mode
    file's values must: a $10 total halt under the $15 daily halt refuses, naming both knobs."""
    _knob("live_total_halt_usd", '"10"')(cfg, "live")
    for name in ("live", "live_read_only"):
        set_key(cfg, name, "total_halt_usd", '"10"')
        set_key(cfg, name, "daily_halt_usd", '"10"')
    with pytest.raises(ConfigError, match=re.escape("knobs.toml: live_daily_halt_usd = 15 exceeds live_total_halt_usd "
                                                    "= 10")):
        load_mode(mode, cfg, local)


def test_a_live_value_under_its_knob_loads(cfg: Path, local: Path) -> None:
    """Configuration may only tighten: a mode-file value below the team's knob is allowed (the knob stays 15)."""
    for mode in ("live", "live_read_only"):
        set_key(cfg, mode, "daily_halt_usd", '"12"')
    assert load_mode("LIVE", cfg, local).risk_contract_for_risk("velocity.risk").section["daily_halt_usd"] == 12


def _drop_knob(cfg: Path, name: str) -> None:
    """Remove ``[knobs.<name>]`` and its fields from the scratch registry."""
    path = cfg / "knobs.toml"
    text = path.read_text(encoding="utf-8")
    start = text.index(f"[knobs.{name}]")
    end = text.index("\n[", start)
    path.write_text(text[:start] + text[end + 1:], encoding="utf-8")


@pytest.mark.parametrize("change, words", [
    (lambda c: _drop_knob(c, "live_daily_halt_usd"), "knobs.toml: missing RISK knob live_daily_halt_usd"),
    (lambda c: _knob("live_max_position_usd", "150.0")(c, "live"),
     "knobs.toml: live_max_position_usd: risk.max_position_usd: write money and fractions as strings"),
    (lambda c: _knob("live_planned_loss_per_trade_usd", '"0"')(c, "live"),
     "knobs.toml: live_planned_loss_per_trade_usd: risk.planned_loss_per_trade_usd: must be > 0"),
    (lambda c: _knob("live_max_positions", '"2"')(c, "live"),
     "knobs.toml: live_max_positions: portfolio.max_positions: must be a whole number"),
], ids=["missing", "float", "zero", "text count"])
def test_a_bad_team_knob_refuses_live_but_not_paper(cfg: Path, local: Path, change, words: str) -> None:
    change(cfg)
    for mode in ("LIVE", "LIVE_READ_ONLY"):
        with pytest.raises(ConfigError, match=re.escape(words)):
            load_mode(mode, cfg, local)
    assert load_mode("PAPER", cfg, local).mode is Mode.PAPER  # the live limits are not paper's


def test_a_renamed_team_knob_refuses_live_and_paper(cfg: Path, local: Path) -> None:
    """Renamed, ``live_daily_halt_usd`` is missing in the live modes, and its ``ceiling`` now sits on a knob that is
    not a team D18 limit, so PAPER refuses too (Juno's S14-P01 K1 review, F1; before it, PAPER loaded)."""
    edit(cfg, "knobs", "[knobs.live_daily_halt_usd]", "[knobs.live_daily_halt]")
    for mode in ("LIVE", "LIVE_READ_ONLY"):
        with pytest.raises(ConfigError, match=re.escape("knobs.toml: missing RISK knob live_daily_halt_usd")):
            load_mode(mode, cfg, local)
    with pytest.raises(ConfigError, match=re.escape("knobs.toml: knobs.live_daily_halt: a ceiling reference is only "
                                                    "for the team's D18 limits")):
        load_mode("PAPER", cfg, local)


def test_live_runs_slippage_from_the_registry_only(cfg: Path, local: Path) -> None:
    edit(cfg, "live", "[portfolio]", '[execution]\nslippage_bps = "0"\n\n[portfolio]')
    with pytest.raises(ConfigError, match=re.escape("execution.slippage_bps may not differ by mode")):
        load_mode("LIVE", cfg, local)


# --- mode agreement (ADR-002 rule 4): file against command line, and --live --------------------------------------

@pytest.mark.parametrize("mode", list(Mode))
@pytest.mark.parametrize("file_says", list(Mode))
def test_the_file_mode_must_equal_the_command_line(cfg: Path, local: Path, mode: Mode, file_says: Mode) -> None:
    if mode is file_says:
        return
    set_key(cfg, mode.value.lower(), "mode", f'"{file_says.value}"')
    with pytest.raises(ConfigError, match=f"says mode {file_says.value}, the command line says {mode.value}"):
        load_mode(mode, cfg, local)


@pytest.mark.parametrize("mode", list(Mode))
def test_live_flag_only_for_live(cfg: Path, local: Path, mode: Mode) -> None:
    with pytest.raises(ConfigError, match="--live"):
        load(mode, live_flag=mode is not Mode.LIVE, config_dir=cfg, local_path=local, secrets=ALL_SECRETS)


@pytest.mark.parametrize("flag", ["no", 1, "True", None])
def test_live_flag_must_be_a_real_bool(cfg: Path, local: Path, flag) -> None:
    with pytest.raises(ConfigError, match="live_flag must be True or False"):
        load("LIVE", live_flag=flag, config_dir=cfg, local_path=local, secrets=ALL_SECRETS)


def test_unknown_command_line_mode(cfg: Path, local: Path) -> None:
    for bad in ("SHADOW", "live", " LIVE"):
        with pytest.raises(ConfigError, match="unknown mode"):
            load(bad, config_dir=cfg, local_path=local)


def test_live_read_only_must_carry_the_live_risk_contract(cfg: Path, local: Path) -> None:
    set_key(cfg, "live_read_only", "max_position_usd", '"100"')
    with pytest.raises(ConfigError, match="must equal live.toml"):
        load_mode("LIVE_READ_ONLY", cfg, local)


# --- the machine-local file and the allow-list --------------------------------------------------------------------

LOCAL_REFUSALS = [
    ("PAPER", '[botdat]\nsource = "x"\n', r"unknown section \[botdat\]"),
    ("PAPER", '[sec]\nuser_agnt = "x"\n', re.escape("unknown key(s) sec.user_agnt")),
    ("PAPER", 'account = "x"\n', r"\[account\] must be a table"),
    ("PAPER", "[account\n", "not valid TOML"),
    ("PAPER", '[account]\nlive_allow_list = "U1234567"\n', "account.live_allow_list must be a list of full live"),
    ("PAPER", '[account]\nlive_allow_list = ["X1234567"]\n', "account.live_allow_list holds a value that is not a full"),
    ("PAPER", '[account]\nlive_allow_list = ["U1234567\\n"]\n', "account.live_allow_list holds a value that is not"),
    ("PAPER", '[account]\npaper_allow_list = [1234567]\n', "account.paper_allow_list must be a list of full paper"),
    ("LIVE", "[account]\nlive_allow_list = []\n", "LIVE needs a non-empty account.live_allow_list"),
    ("LIVE", "", "LIVE needs a non-empty account.live_allow_list"),
    ("LIVE", '[account]\nlive_allow_list = ["DU1234567"]\n', r"account.live_allow_list holds a paper account id"),
]


@pytest.mark.parametrize("mode, text, pattern", LOCAL_REFUSALS)
def test_bad_machine_local_settings_refuse(cfg: Path, tmp_path: Path, mode: str, text: str, pattern: str) -> None:
    p = tmp_path / "local.toml"
    p.write_text(text, encoding="utf-8")
    with pytest.raises(ConfigError, match=pattern):
        load_mode(mode, cfg, p)


@pytest.mark.parametrize("key", [None, "", "short-key"])
def test_an_allow_list_without_the_receipt_key_refuses(cfg: Path, local: Path, key) -> None:
    with pytest.raises(ConfigError, match=f"{RECEIPT_KEY} is missing or shorter"):
        load_mode("LIVE", cfg, local, secrets=secrets_with(key=key))


def test_no_allow_list_needs_no_receipt_key(cfg: Path, tmp_path: Path) -> None:
    s = load_mode("PAPER", cfg, tmp_path / "absent.toml", secrets=secrets_with(key=None))
    assert s.allow_list_hmac is None and s.loaded_record()["allow_list_masked"] == []


def test_a_missing_safety_secret_blocks_new_entries(cfg: Path, local: Path) -> None:
    s = load_mode("PAPER", cfg, local, secrets=lambda n: None if "flex" in n else (FAKE_KEY if n == RECEIPT_KEY else "x"))
    assert not s.entries_allowed and s.missing_secrets == ("velocity-flex-token",)
    assert load("BACKTEST", config_dir=cfg, local_path=local).entries_allowed  # backtests need no secret


# --- M1: only velocity.risk sees the risk section and the allow-list ----------------------------------------------

def test_only_risk_takes_the_risk_section_and_the_allow_list(cfg: Path, local: Path) -> None:
    s = load_mode("LIVE", cfg, local)
    assert "risk" not in s.sections
    assert "risk" not in s.loaded_record()["values"]
    for section, key in (("risk", "max_position_usd"), ("portfolio", "max_postions")):
        with pytest.raises(ConfigError, match=re.escape(f"no setting {section}.{key} in LIVE")):
            s.get(section, key)
    for caller in ("velocity.orchestrator", "velocity.riskless_orchestrator", "velocity.risk.x", "velocity.risk "):
        with pytest.raises(ConfigError):
            s.risk_contract_for_risk(caller)
    contract = s.risk_contract_for_risk("velocity.risk")
    assert contract.section["max_position_usd"] == Decimal("150") and contract.allow_list == (FAKE_ACCOUNT,)
    # whole values only: the repr's hex hashes and commit id may contain the digits 150 by chance (seen 2026-10-14)
    assert FAKE_ACCOUNT not in repr(s) and not re.search(r"(?<![0-9a-f])150(?![0-9a-f])", repr(s))
    assert s.get("portfolio", "max_positions") == 2


FORBIDDEN_NAMES = {"risk_contract_for_risk", "_risk", "RiskContract", "allow_list_for_risk", "risk_section_for_risk"}


def risk_leaks(source: str) -> list[str]:
    """Places where code outside velocity.risk / velocity.config reaches for the risk contract (ADR-002 rule 3)."""
    found = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Attribute) and node.attr in FORBIDDEN_NAMES:
            found.append(f"line {node.lineno}: .{node.attr}")
        elif isinstance(node, ast.Name) and node.id in FORBIDDEN_NAMES:
            found.append(f"line {node.lineno}: {node.id}")
        elif isinstance(node, ast.alias) and node.name in FORBIDDEN_NAMES:
            found.append(f"import {node.name}")
        elif isinstance(node, ast.Constant) and node.value in FORBIDDEN_NAMES:
            found.append(f"line {node.lineno}: {node.value!r}")  # getattr(s, "_risk")
        elif (isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Constant) and node.slice.value == "risk"
              and isinstance(node.value, ast.Attribute) and node.value.attr == "sections"):
            found.append(f"line {node.lineno}: sections['risk']")
    return found


def test_the_ast_check_catches_each_kind_of_leak() -> None:
    for snippet in ("s.risk_contract_for_risk('velocity.risk')", "s._risk.section", "getattr(s, '_risk')",
                    "from velocity.config import RiskContract", "s.sections['risk']"):
        assert risk_leaks(snippet), snippet
    assert not risk_leaks("s.get('portfolio', 'max_positions'); s.sections['portfolio']")


def test_no_module_outside_risk_and_config_reaches_the_risk_contract() -> None:
    allowed = {ROOT / "velocity" / "risk", ROOT / "velocity" / "config"}
    leaks = {}
    for folder in ("velocity", "scripts"):
        for path in (ROOT / folder).rglob("*.py"):
            if not any(a in path.parents for a in allowed):
                found = risk_leaks(path.read_text(encoding="utf-8"))
                if found:
                    leaks[str(path.relative_to(ROOT))] = found
    assert not leaks, leaks


# --- M3: the receipt never holds a full or recoverable account number ---------------------------------------------

def test_the_receipt_masks_with_redact_and_keys_the_allow_list_digest(cfg: Path, local: Path) -> None:
    rec = load_mode("LIVE", cfg, local).loaded_record()
    text = json.dumps(rec)
    assert FAKE_ACCOUNT not in text and rec["allow_list_masked"] == [mask_account(FAKE_ACCOUNT)] == ["U*****67"]
    assert hashlib.sha256(FAKE_ACCOUNT.encode()).hexdigest() not in text  # no plain hash to brute-force
    assert rec["allow_list_hmac"] == hmac.new(FAKE_KEY.encode(), FAKE_ACCOUNT.encode(), hashlib.sha256).hexdigest()
    other = load_mode("LIVE", cfg, local, secrets=secrets_with(key="another-fake-receipt-key-0123456789")).loaded_record()
    assert other["allow_list_hmac"] != rec["allow_list_hmac"]
    assert "allow_list_sha256" not in rec


def what_changed(previous: dict, current: dict) -> tuple[list[str], bool, bool]:
    change = changed_record(previous, current, risk_knobs=RISK_KNOB_NAMES)
    return change["changed_keys"], change["risk_hash_changed"], change["allow_list_changed"]


def test_changes_are_listed(cfg: Path, local: Path, tmp_path: Path) -> None:
    first = load_mode("LIVE", cfg, local).loaded_record()
    assert changed_record(first, first, risk_knobs=RISK_KNOB_NAMES) is None
    set_key(cfg, "live", "daily_halt_usd", '"12"')
    second = load_mode("LIVE", cfg, local).loaded_record()
    assert what_changed(first, second) == ([], True, False)  # risk values are never listed outside risk: a flag only
    set_key(cfg, "live", "client_id", "32")
    third = load_mode("LIVE", cfg, local).loaded_record()
    assert what_changed(second, third) == (["broker.client_id"], False, False)
    local.write_text('[account]\nlive_allow_list = ["U1234567", "U7654321"]\n', encoding="utf-8")
    fourth = load_mode("LIVE", cfg, local).loaded_record()
    assert what_changed(third, fourth) == ([], False, True)


def test_the_records_use_the_contract_field_names(cfg: Path, local: Path, tmp_path: Path,
                                                  monkeypatch: pytest.MonkeyPatch) -> None:
    """Juno R2-M1 and round-1 S4: the field names are DATA_CONTRACTS §3's and the ledger's. A commit-only change reads
    as no changed keys with two different commits, and the previous record is read back from the real ledger."""
    monkeypatch.setattr(loader, "_git_commit", lambda: "a" * 40)
    first = load_mode("LIVE", cfg, local).loaded_record()
    assert first["git_commit"] == "a" * 40 and "commit" not in first
    assert set(REQUIRED["config_loaded"]) <= set(first)
    with AppendLog.open(tmp_path / "ledger.jsonl") as log:
        log.append("config_loaded", first)
        previous = list(log.records("config_loaded"))[-1]
        monkeypatch.setattr(loader, "_git_commit", lambda: "b" * 40)
        second = load_mode("LIVE", cfg, local).loaded_record()
        change = changed_record(previous, second, risk_knobs=RISK_KNOB_NAMES)
        log.append("config_changed", change)
    assert change == {"kind": "config_changed", "mode": "LIVE",
                      "previous_config_hash": first["config_hash"], "config_hash": second["config_hash"],
                      "previous_git_commit": "a" * 40, "git_commit": "b" * 40, "changed_keys": [],
                      "changed_values": {}, "risk_hash_changed": False, "allow_list_changed": False,
                      # S14-P01: the old and new allow-list forms, null when the list did not change
                      "previous_allow_list_masked": None, "allow_list_masked": None,
                      "previous_allow_list_hmac": None, "allow_list_hmac": None}
    assert first["config_hash"] != second["config_hash"]


# --- Juno round 2: S-R2-2 a blank secret is missing; S-R2-3 a non-text secret refuses; S-R2-5 who makes risk_hash ---

def secrets_but(name: str, value: object):
    return lambda n: value if n == name else ALL_SECRETS(n)


@pytest.mark.parametrize("blank", ["", "   ", "\t\n"])
@pytest.mark.parametrize("name", SAFETY_SECRETS)
def test_a_blank_safety_secret_counts_as_missing(cfg: Path, local: Path, name: str, blank: str) -> None:
    """ADR-002 rule 7: a missing safety secret is never replaced by an empty string; blanks are empty too."""
    s = load_mode("PAPER", cfg, local, secrets=secrets_but(name, blank))
    assert not s.entries_allowed and s.missing_secrets == (name,)


def test_a_blank_receipt_key_refuses_to_start(cfg: Path, local: Path) -> None:
    with pytest.raises(ConfigError, match=f"{RECEIPT_KEY} is missing or shorter than 32"):
        load_mode("LIVE", cfg, local, secrets=secrets_but(RECEIPT_KEY, " " * 40))


@pytest.mark.parametrize("value", [FAKE_KEY.encode(), 98765432109876543210987654321098, ["x" * 40]],
                         ids=["bytes", "int", "list"])
@pytest.mark.parametrize("name", [RECEIPT_KEY, *SAFETY_SECRETS])
def test_a_secret_that_is_not_text_refuses_to_start(cfg: Path, local: Path, name: str, value: object) -> None:
    with pytest.raises(ConfigError, match=re.escape(f"{name}: a secret must be text")) as err:
        load_mode("LIVE", cfg, local, secrets=secrets_but(name, value))
    assert str(value) not in str(err.value) and FAKE_KEY not in str(err.value)  # the key is named, never the value


def test_the_risk_hash_is_made_by_config_as_the_contract_says(cfg: Path, local: Path) -> None:
    contracts = (ROOT / "docs" / "DATA_CONTRACTS.md").read_text(encoding="utf-8")
    loaded = contracts[contracts.index("### `config_loaded`"):contracts.index("### `config_changed`")]
    assert "`velocity.config` loads, checks and hashes them" in loaded and "written by `velocity.risk`" not in loaded
    s = load_mode("LIVE", cfg, local)
    section = s.risk_contract_for_risk("velocity.risk").section
    # S14-P01 (Kai's note for Juno): the RISK knobs enter risk_hash, never knob_values (ADR-002 rule 3)
    knobs = tomllib.loads((cfg / "knobs.toml").read_text(encoding="utf-8"))["knobs"]
    risk_knobs = {name: k["value"] for name, k in knobs.items() if k["owner"] == "RISK" or k["section"] in ("risk", "portfolio")}
    assert set(risk_knobs) == RISK_KNOB_NAMES == s.risk_knob_names  # the names changed_record hides (P3-1)
    assert s.risk_hash == loader._sha({"risk": dict(section), "portfolio": dict(s.sections["portfolio"]),
                                       "risk_knobs": risk_knobs})
    assert "the RISK knobs" in loaded and not set(risk_knobs) & set(s.loaded_record()["knob_values"])


# --- M2: captured logs and messages hold no account or token ------------------------------------------------------

def test_no_account_or_token_in_errors_logs_output_or_receipts(cfg: Path, local: Path, tmp_path: Path,
                                                               caplog: pytest.LogCaptureFixture,
                                                               capsys: pytest.CaptureFixture[str]) -> None:
    caplog.set_level(logging.DEBUG)
    seen: list[str] = []
    good = load_mode("LIVE", cfg, local)
    seen += [json.dumps(good.loaded_record()), repr(good), str(good.sections)]
    bad_locals = ['[account]\nlive_allow_list = ["U1234567x"]\n', '[account]\nlive_allow_list = ["DU1234567"]\n',
                  '[account]\nlive_allow_list = "U1234567"\n',
                  '[account]\nlive_allow_list = ["U1234567"]\nextra = "U1234567"\n']
    for text in bad_locals:
        p = tmp_path / "bad.toml"
        p.write_text(text, encoding="utf-8")
        with pytest.raises(ConfigError) as err:
            load_mode("LIVE", cfg, p)
        seen.append(str(err.value))
    with pytest.raises(ConfigError) as err:
        load_mode("LIVE", cfg, local, secrets=secrets_with(key="short"))
    seen.append(str(err.value))
    edit(cfg, "paper", 'host = "127.0.0.1"', 'host = "127.0.0.1"  # U1234567')
    with pytest.raises(ConfigError) as err:
        load_mode("PAPER", cfg, local)
    seen.append(str(err.value))
    out, errs = capsys.readouterr()
    seen += [caplog.text, out, errs]
    for text in seen:
        for secret in (FAKE_ACCOUNT, FAKE_TOKEN, FAKE_KEY, "1234567"):
            assert secret not in text, (secret, text)


# --- M4: CI ties every OPERATOR number to the D18 record --------------------------------------------------------

D18_RECORD = {  # the number for each constant, read from the D18 answer in planning/backlog.json
    "total_capital_usd": r"\$(\d+) total",
    "max_positions": r"at most (\d+) positions",
    "max_position_usd": r"positions of at most \$(\d+)",
    "planned_loss_per_trade_usd": r"planned loss at most \$(\d+) per trade",
    "total_halt_usd": r"halt at \$(\d+) total",
    "daily_halt_usd": r"or \$(\d+) in a day",
}


def test_operator_values_match_the_recorded_answers() -> None:
    """CI check of OPERATOR values (ADR-002 rule 2): every D18 constant equals the number on the D18 record, the $300
    is in the operator's own words, the LIVE share is derived from them, and live.toml equals or tightens each.

    The D18 split (S12-P02): the team's limits rest on the operator's own answer "it needs to be dynamic". The only
    OPERATOR value, the $300 total, must equal the recorded answer exactly in live.toml, since only the operator's
    words change it. The team's limits may tighten (their knobs, tests/velocity/test_knobs.py), the $50 total halt
    included: Claude set it as delegated, so a value at or under $50 passes (Juno's S12-P02 review, S3)."""
    plan = json.loads((ROOT / "planning" / "backlog.json").read_text(encoding="utf-8"))
    d18 = next(d for d in plan["decisions"] if d["id"] == "D18")
    operator_words = " ".join(n["text"] for n in d18.get("notes", []) if n["from"] == "You")
    assert "$300" in operator_words and f"${D18['total_capital_usd']}" in operator_words
    assert "it needs to be dynamic" in operator_words  # the operator's answer that lets the team tune D18_TEAM
    assert D18_OPERATOR == {"total_capital_usd"}  # the one number in the operator's own words
    assert {name for _, name in loader.LIVE_RISK_KNOBS} == D18_TEAM
    answer = d18["answer"]
    for key, pattern in D18_RECORD.items():
        match = re.search(pattern, answer)
        assert match, f"D18 answer no longer states {key}"
        assert Decimal(match[1]) == Decimal(D18[key]), key
    assert set(D18) == set(D18_RECORD) | {"max_position_pct"}
    assert D18["max_position_pct"] == D18["max_position_usd"] / D18["total_capital_usd"] == Decimal("0.5")
    check_live_file(tomllib.loads((ROOT / "config" / "live.toml").read_text(encoding="utf-8")))


def check_live_file(live: dict[str, Any]) -> None:
    """live.toml against D18: every value at or under its ceiling, and each OPERATOR value exactly on it."""
    for key, ceiling in D18.items():
        value = live["portfolio"][key] if key == "max_positions" else Decimal(live["risk"][key])
        assert value <= ceiling, key
        if key in D18_OPERATOR:
            assert value == ceiling, f"{key} is OPERATOR: only the operator's recorded words change it"


def test_the_team_may_lower_the_total_halt_but_not_the_operators_total() -> None:
    """Juno's S12-P02 review, S3: the CI check pinned live.toml's $50 total halt exactly, so the team could not even
    lower it to $40. Now a lower total halt passes (tighten-only), and only the $300 total must stay on its number."""
    live = tomllib.loads((ROOT / "config" / "live.toml").read_text(encoding="utf-8"))
    live["risk"]["total_halt_usd"] = "40"
    check_live_file(live)
    live["risk"]["total_halt_usd"] = "50.01"
    with pytest.raises(AssertionError, match="total_halt_usd"):
        check_live_file(live)
    live["risk"]["total_halt_usd"], live["risk"]["total_capital_usd"] = "50", "299"
    with pytest.raises(AssertionError, match="total_capital_usd is OPERATOR"):
        check_live_file(live)
