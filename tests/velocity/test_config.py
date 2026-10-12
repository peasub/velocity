"""Settings that fail closed (S12-P01; ADR-002, docs/CONFIG_SCHEMA.md; Juno's S04-P10 review S5 named tests)."""

from __future__ import annotations

import json
import re
import shutil
from decimal import Decimal
from pathlib import Path

import pytest

from velocity.config import ConfigError, Mode, load
from velocity.config.loader import changed_record
from velocity.risk.ceiling import D18

ROOT = Path(__file__).resolve().parents[2]
ALL_SECRETS = lambda name: "set"  # noqa: E731


@pytest.fixture()
def cfg(tmp_path: Path) -> Path:
    d = tmp_path / "config"
    shutil.copytree(ROOT / "config", d)
    return d


@pytest.fixture()
def local(tmp_path: Path) -> Path:
    p = tmp_path / "settings.toml"
    p.write_text('[account]\nallow_list = ["U1234567"]\n', encoding="utf-8")
    return p


def edit(cfg: Path, mode: str, old: str, new: str) -> None:
    path = cfg / f"{mode}.toml"
    text = path.read_text(encoding="utf-8")
    assert old in text, old
    path.write_text(text.replace(old, new, 1), encoding="utf-8")


def test_every_committed_mode_file_loads(cfg: Path, local: Path) -> None:
    for mode in Mode:
        s = load(mode, live_flag=mode is Mode.LIVE, config_dir=cfg, local_path=local, secrets=ALL_SECRETS)
        assert s.mode is mode and s.entries_allowed and len(s.config_hash) == 64


@pytest.mark.parametrize("old, new, words", [
    ('max_position_usd = "30000"', 'max_postion_usd = "30000"', "unknown key(s) risk.max_postion_usd"),
    ('daily_halt_usd = "6000"\n', '', "missing required key risk.daily_halt_usd"),
    ("client_id = 21", "client_id = 17", "never 17"),
    ('max_position_usd = "30000"', 'max_position_usd = 30000.5', "write money and fractions as strings"),
    ("port = 4002", "port = 4001", "broker.port must be 4002"),
    ('mode = "PAPER"', 'mode = "LIVE"', "says mode LIVE, the command line says PAPER"),
    ("telegram = true", "telegram = false", "notify.telegram must be true"),
    ('data_dir = "~/velocity-data"', f'data_dir = "{ROOT}/runtime"', "outside the repo"),
    ("[environment]", "[enviroment]", "unknown section(s) enviroment"),
])
def test_bad_paper_settings_refuse_to_start_and_name_the_problem(cfg: Path, local: Path, old: str, new: str, words: str) -> None:
    edit(cfg, "paper", old, new)
    with pytest.raises(ConfigError, match=re.escape(words)):
        load("PAPER", config_dir=cfg, local_path=local, secrets=ALL_SECRETS)


@pytest.mark.parametrize("key, value", [("max_position_usd", "150.01"), ("total_capital_usd", "300.01"),
                                         ("planned_loss_per_trade_usd", "5.01"), ("daily_halt_usd", "15.01")])
def test_d18_plus_one_cent_refuses_in_live(cfg: Path, local: Path, key: str, value: str) -> None:
    text = (cfg / "live.toml").read_text()
    (cfg / "live.toml").write_text(re.sub(rf'{key} = "[^"]*"', f'{key} = "{value}"', text))
    with pytest.raises(ConfigError, match="above the D18 ceiling"):
        load("LIVE", live_flag=True, config_dir=cfg, local_path=local, secrets=ALL_SECRETS)


def test_the_mode_must_agree_everywhere(cfg: Path, local: Path) -> None:
    with pytest.raises(ConfigError, match="--live"):
        load("LIVE", live_flag=False, config_dir=cfg, local_path=local)
    with pytest.raises(ConfigError, match="--live"):
        load("PAPER", live_flag=True, config_dir=cfg, local_path=local)
    with pytest.raises(ConfigError, match="unknown mode"):
        load("SHADOW", config_dir=cfg, local_path=local)
    edit(cfg, "backtest", "[portfolio]", '[broker]\nhost = "x"\nport = 4002\nclient_id = 5\n\n[portfolio]')
    with pytest.raises(ConfigError, match=r"section \[broker\] is not allowed in BACKTEST"):
        load("BACKTEST", config_dir=cfg, local_path=local)


def test_live_read_only_must_carry_the_live_risk_contract(cfg: Path, local: Path) -> None:
    edit(cfg, "live_read_only", 'max_position_usd = "150"', 'max_position_usd = "100"')
    with pytest.raises(ConfigError, match="must equal live.toml"):
        load("LIVE_READ_ONLY", config_dir=cfg, local_path=local)


def test_account_numbers_never_sit_in_a_committed_file(cfg: Path, local: Path) -> None:
    edit(cfg, "paper", 'host = "10.0.0.238"', 'host = "10.0.0.238"  # account DU1234567')
    with pytest.raises(ConfigError, match="account-number-shaped"):
        load("PAPER", config_dir=cfg, local_path=local, secrets=ALL_SECRETS)


def test_the_allow_list_rules(cfg: Path, tmp_path: Path) -> None:
    bad = tmp_path / "bad.toml"
    bad.write_text('[account]\nallow_list = ["DU1234567"]\n')
    with pytest.raises(ConfigError, match="paper"):
        load("LIVE", live_flag=True, config_dir=cfg, local_path=bad)
    typo = tmp_path / "typo.toml"
    typo.write_text('[botdat]\nsource = "x"\n')
    with pytest.raises(ConfigError, match=r"unknown section \[botdat\]"):
        load("PAPER", config_dir=cfg, local_path=typo)


def test_a_missing_safety_secret_blocks_new_entries(cfg: Path, local: Path) -> None:
    s = load("PAPER", config_dir=cfg, local_path=local, secrets=lambda name: None if "flex" in name else "set")
    assert not s.entries_allowed and s.missing_secrets == ("velocity-flex-token",)
    assert load("BACKTEST", config_dir=cfg, local_path=local).entries_allowed  # backtests need no secret


def test_only_risk_reads_the_risk_section_and_the_allow_list(cfg: Path, local: Path) -> None:
    s = load("LIVE", live_flag=True, config_dir=cfg, local_path=local, secrets=ALL_SECRETS)
    with pytest.raises(ConfigError):
        s.get("risk", "max_position_usd")
    with pytest.raises(ConfigError):
        s.risk_section_for_risk("velocity.orchestrator")
    assert s.risk_section_for_risk("velocity.risk.review")["max_position_usd"] == Decimal("150")
    assert s.allow_list_for_risk("velocity.risk") == ("U1234567",)


def test_the_receipt_never_holds_a_full_account_number_and_changes_are_listed(cfg: Path, local: Path) -> None:
    first = load("LIVE", live_flag=True, config_dir=cfg, local_path=local, secrets=ALL_SECRETS).loaded_record()
    assert "U1234567" not in json.dumps(first) and first["allow_list_masked"] == ["U1***567"]
    edit(cfg, "live", 'daily_halt_usd = "15"', 'daily_halt_usd = "12"')
    second = load("LIVE", live_flag=True, config_dir=cfg, local_path=local, secrets=ALL_SECRETS).loaded_record()
    change = changed_record(first, second)
    assert change and change["keys"] == ["risk.daily_halt_usd"]
    assert changed_record(second, second) is None


def test_operator_values_match_the_recorded_answers() -> None:
    """CI check of OPERATOR values (ADR-002 rule 2): live.toml sits at or under the D18 ceiling, and the $300 total
    is the operator's own number on the D18 card."""
    plan = json.loads((ROOT / "planning" / "backlog.json").read_text(encoding="utf-8"))
    d18 = next(d for d in plan["decisions"] if d["id"] == "D18")
    words = " ".join([d18.get("answer", "")] + [n["text"] for n in d18.get("notes", []) if n["from"] == "You"])
    assert "300" in words
    import tomllib

    live = tomllib.loads((ROOT / "config" / "live.toml").read_text(encoding="utf-8"))
    assert Decimal(live["risk"]["total_capital_usd"]) == D18["total_capital_usd"] == Decimal("300")
    for key, ceiling in D18.items():
        value = live["portfolio"][key] if key == "max_positions" else Decimal(live["risk"][key])
        assert value <= ceiling, key
