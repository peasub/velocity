"""Regression tests from Juno's round-2 review of S12-P01 (docs/reviews/S12-P01_REVIEW_2026-10-21.md).

Each test pins a gap found by mutation on a scratch copy: with the named check weakened, every test in
test_config.py still passed. They pass on the current loader. The names and numbers are written out from ADR-002
and docs/CONFIG_SCHEMA.md rather than imported from the loader, so shrinking a loader constant cannot shrink the test.

One test is a strict xfail: the ``config_loaded`` and ``config_changed`` records are refused by the ledger today
(review R2-M1). When the fix lands it will XPASS, and strict mode turns that into a failure, so the marker must be
removed in the same commit. All account ids and keys are obvious fakes.
"""

from __future__ import annotations

import re
import shutil
import tomllib
from pathlib import Path

import pytest

from velocity.config import ConfigError, Mode, load
from velocity.config.loader import RECEIPT_KEY, SAFETY_SECRETS, changed_record
from velocity.ledger.log import AppendLog, LedgerRefused

ROOT = Path(__file__).resolve().parents[2]
FAKE_ACCOUNT = "U1234567"
FAKE_KEY = "fake-receipt-key-for-tests-only-0123456789"
# ADR-002 rule 7: Telegram bot token, Telegram chat id, IBKR Flex token; "no new entries" when any is missing.
ADR_SAFETY_SECRETS = ("velocity-telegram-token", "velocity-telegram-chat", "velocity-flex-token")


def _secrets(missing: str | None = None, key: str | None = FAKE_KEY):
    def lookup(name: str) -> str | None:
        if name == RECEIPT_KEY:
            return key
        return None if name == missing else "fake-secret-value"
    return lookup


@pytest.fixture()
def cfg(tmp_path: Path) -> Path:
    d = tmp_path / "config"
    shutil.copytree(ROOT / "config", d)
    return d


@pytest.fixture()
def local(tmp_path: Path) -> Path:
    p = tmp_path / "settings.toml"
    p.write_text(f'[account]\nallow_list = ["{FAKE_ACCOUNT}"]\n', encoding="utf-8")
    return p


def _set(cfg: Path, name: str, key: str, literal: str) -> None:
    path = cfg / f"{name}.toml"
    text, n = re.subn(rf"(?m)^{key} = .*$", lambda _: f"{key} = {literal}", path.read_text(encoding="utf-8"))
    assert n == 1, (name, key)
    path.write_text(text, encoding="utf-8")


def _load(mode: Mode | str, cfg: Path, local: Path, secrets=None):
    mode = Mode(mode)
    return load(mode, live_flag=mode is Mode.LIVE, config_dir=cfg, local_path=local, secrets=secrets or _secrets())


# --- the LIVE legs of the safety checks (mutation: "PAPER only" survived for each) --------------------------------

def test_live_refuses_with_telegram_off(cfg: Path, local: Path) -> None:
    """D19: halts message the operator. The check names PAPER and LIVE; only PAPER had a test."""
    _set(cfg, "live", "telegram", "false")
    with pytest.raises(ConfigError, match=re.escape("notify.telegram must be true in LIVE")):
        _load("LIVE", cfg, local)


@pytest.mark.parametrize("mode, wrong_port, right_port", [("LIVE", 4002, 4001), ("LIVE_READ_ONLY", 4002, 4001)])
def test_live_modes_refuse_the_paper_gateway_port(cfg: Path, local: Path, mode: str, wrong_port: int,
                                                  right_port: int) -> None:
    """ADR-002 rule 4: 4002 paper, 4001 live. Only PAPER's port had a test."""
    _set(cfg, mode.lower(), "port", str(wrong_port))
    with pytest.raises(ConfigError, match=re.escape(f"broker.port must be {right_port} in {mode}")):
        _load(mode, cfg, local)


def test_the_safety_secret_list_is_the_adr_list() -> None:
    assert tuple(SAFETY_SECRETS) == ADR_SAFETY_SECRETS


@pytest.mark.parametrize("mode", ["PAPER", "LIVE"])
@pytest.mark.parametrize("missing", ADR_SAFETY_SECRETS)
def test_each_missing_safety_secret_blocks_entries_in_paper_and_live(cfg: Path, local: Path, mode: str,
                                                                   missing: str) -> None:
    """ADR-002 rule 7: each of the three blocks new entries. Only the Flex token in PAPER had a test."""
    s = _load(mode, cfg, local, secrets=_secrets(missing=missing))
    assert not s.entries_allowed and s.missing_secrets == (missing,)


# --- the receipt key (ADR-002 rule 7: 32+ characters, any mode with a non-empty allow-list) ----------------------

@pytest.mark.parametrize("mode", ["PAPER", "LIVE_READ_ONLY", "LIVE"])
def test_an_allow_list_without_the_receipt_key_refuses_in_every_connected_mode(cfg: Path, tmp_path: Path,
                                                                                mode: str) -> None:
    p = tmp_path / "local.toml"
    p.write_text(f'[account]\nallow_list = ["{"DU7654321" if mode == "PAPER" else FAKE_ACCOUNT}"]\n', encoding="utf-8")
    with pytest.raises(ConfigError, match=f"{RECEIPT_KEY} is missing or shorter than 32"):
        _load(mode, cfg, p, secrets=_secrets(key=None))


def test_the_receipt_key_needs_32_characters(cfg: Path, local: Path) -> None:
    with pytest.raises(ConfigError, match=f"{RECEIPT_KEY} is missing or shorter than 32"):
        _load("LIVE", cfg, local, secrets=_secrets(key="k" * 31))
    assert _load("LIVE", cfg, local, secrets=_secrets(key="k" * 32)).allow_list_hmac


def test_the_allow_list_digest_does_not_depend_on_order(cfg: Path, tmp_path: Path) -> None:
    """The HMAC is over the sorted ids, so reordering the file is not reported as an allow-list change."""
    a, b = tmp_path / "a.toml", tmp_path / "b.toml"
    a.write_text('[account]\nallow_list = ["U1234567", "U7654321"]\n', encoding="utf-8")
    b.write_text('[account]\nallow_list = ["U7654321", "U1234567"]\n', encoding="utf-8")
    assert _load("LIVE", cfg, a).allow_list_hmac == _load("LIVE", cfg, b).allow_list_hmac


# --- LIVE_READ_ONLY carries LIVE's whole contract, portfolio included ---------------------------------------------

def test_live_read_only_must_carry_the_live_portfolio_limit(cfg: Path, local: Path) -> None:
    _set(cfg, "live_read_only", "max_positions", "1")
    with pytest.raises(ConfigError, match="must equal live.toml"):
        _load("LIVE_READ_ONLY", cfg, local)


# --- knob ranges with only one side tested -----------------------------------------------------------------------

def _knob(cfg: Path, name: str, literal: str) -> None:
    path = cfg / "knobs.toml"
    text = path.read_text(encoding="utf-8")
    block = text.index(f"[knobs.{name}]")
    path.write_text(text[:block] + re.sub(r"(?m)^value = .*$", f"value = {literal}", text[block:], count=1),
                    encoding="utf-8")


@pytest.mark.parametrize("knob, literal, words", [
    ("research_stale_days", "61", "research.stale_days: 61 is out of range"),
    ("slippage_bps", '"-1"', "execution.slippage_bps: '-1' is out of range"),
])
def test_the_other_end_of_each_knob_range_refuses(cfg: Path, local: Path, knob: str, literal: str, words: str) -> None:
    _knob(cfg, knob, literal)
    with pytest.raises(ConfigError, match=re.escape(words)):
        _load("PAPER", cfg, local)


# --- ADR-002 rule 3: the AST check also covers the dashboard and the resources package ----------------------------

def test_dashboard_and_resources_do_not_reach_the_risk_contract() -> None:
    from test_config import risk_leaks  # the same check test_config.py runs on velocity/ and scripts/

    leaks = {}
    for folder in ("dashboard", "resources/velocity_resources"):
        for path in (ROOT / folder).rglob("*.py"):
            found = risk_leaks(path.read_text(encoding="utf-8"))
            if found:
                leaks[str(path.relative_to(ROOT))] = found
    assert not leaks, leaks


# --- CONFIG_SCHEMA: environment.data_dir "may differ by mode: no" ------------------------------------------------

def test_the_committed_mode_files_share_one_data_dir() -> None:
    """Pins the committed files only; the loader does not enforce this yet (review R2, should-fix)."""
    dirs = {m.value: tomllib.loads((ROOT / "config" / m.file).read_text(encoding="utf-8"))["environment"]["data_dir"]
            for m in Mode}
    assert len(set(dirs.values())) == 1, dirs


# --- R2-M1: the receipts must fit the ledger they are written to (DATA_CONTRACTS §3, ledger REQUIRED) -------------

@pytest.mark.xfail(strict=True, raises=LedgerRefused,
                   reason="R2-M1: loaded_record() and changed_record() use commit/from/to/keys; the ledger requires "
                          "git_commit, previous_config_hash, config_hash and changed_keys (velocity/ledger/log.py)")
def test_config_records_are_accepted_by_the_ledger(cfg: Path, local: Path, tmp_path: Path) -> None:
    first = _load("LIVE", cfg, local).loaded_record()
    _set(cfg, "live", "client_id", "32")
    second = _load("LIVE", cfg, local).loaded_record()
    change = changed_record(first, second)
    assert change is not None
    with AppendLog.open(tmp_path / "ledger.jsonl") as log:
        log.append("config_loaded", first)
        log.append("config_loaded", second)
        log.append("config_changed", change)
