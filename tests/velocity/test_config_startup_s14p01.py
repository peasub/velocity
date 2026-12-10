"""S14-P01: every start writes complete settings records (DATA_CONTRACTS.md §3; ADR-002 rules 2, 3, 5, 6 and 7;
ARCHITECTURE §6; Juno's S12-P01 review round 2, S5).

The acceptance test writes the records for an unchanged start, a changed knob and a changed allow-list, each with
every §3 field, into a test PAPER ledger; the allow-list shows only masked forms and HMACs, and ``alert_sent`` is true
on an allow-list change. Fakes only: a fake Keychain (``read_secret`` with a fake ``security`` runner), a fake
Telegram transport, made-up account ids and credentials. No network, no Keychain, no IBKR.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import functools
import hashlib
import hmac
import json
import logging
import re
import shutil
import tomllib
import urllib.parse
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Iterator

import pytest

from velocity.config import ConfigError, Mode, load, loader
from velocity.config.keychain import read_secret
from velocity.config.loader import RECEIPT_KEY
from velocity.config.startup import StartupRecords, allow_list_alert, startup_records
from velocity.ledger.log import AppendLog
from velocity.reporting.notify import TELEGRAM_CHAT, TELEGRAM_TOKEN, NotifyError, TelegramNotifier
from velocity.reporting.redact import clear_secrets

ROOT = Path(__file__).resolve().parents[2]
UTC = dt.timezone.utc
START = dt.datetime(2026, 12, 9, 11, 0, tzinfo=UTC)
ENGINE = "0" * 40  # a made-up commit standing for the release
COMMIT = "c" * 40
PAPER_ONE, PAPER_TWO = "DU1234567", "DU7654321"  # made-up paper ids
FAKE_KEY = "fake-receipt-key-for-tests-only-0123456789"
FAKE_TOKEN = "fake-bot-token-for-tests"
FAKE_CHAT = "fake-chat-for-tests"
KEYCHAIN = {RECEIPT_KEY: FAKE_KEY, TELEGRAM_TOKEN: FAKE_TOKEN, TELEGRAM_CHAT: FAKE_CHAT,
            "velocity-flex-token": "fake-flex-token-for-tests"}

# DATA_CONTRACTS §3, field by field (the test below checks each name is written there too)
LOADED_FIELDS = {"mode", "mode_file", "git_commit", "engine_version", "config_hash", "risk_hash", "knob_values",
                 "allow_list_masked", "allow_list_hmac", "created_at"}
CHANGED_FIELDS = {"previous_config_hash", "config_hash", "previous_git_commit", "git_commit", "changed_keys",
                  "changed_values", "risk_hash_changed", "allow_list_changed", "previous_allow_list_masked",
                  "allow_list_masked", "previous_allow_list_hmac", "allow_list_hmac", "alert_sent", "created_at"}


@pytest.fixture(autouse=True)
def forget_secrets() -> Iterator[None]:
    yield
    clear_secrets()


@pytest.fixture(autouse=True)
def fixed_commit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(loader, "_git_commit", lambda: COMMIT)  # only the settings change between starts here


@pytest.fixture()
def cfg(tmp_path: Path) -> Path:
    d = tmp_path / "config"
    shutil.copytree(ROOT / "config", d)
    return d


def fake_keychain(items: dict[str, str]):
    """``read_secret`` as it runs on the Mac, with a fake ``security`` command: each value it returns is registered
    for redaction, as a real read is."""
    def security(cmd: list[str], **_: Any) -> SimpleNamespace:
        value = items.get(cmd[cmd.index("-s") + 1])
        return SimpleNamespace(returncode=0 if value else 44, stdout=(value or "") + "\n")
    return functools.partial(read_secret, run=security, platform="darwin")


def local_file(tmp_path: Path, *ids: str) -> Path:
    p = tmp_path / "settings.toml"
    p.write_text("[account]\npaper_allow_list = [" + ", ".join(f'"{a}"' for a in ids) + "]\n", encoding="utf-8")
    return p


def set_knob(cfg: Path, name: str, literal: str) -> None:
    path = cfg / "knobs.toml"
    text = path.read_text(encoding="utf-8")
    block = text.index(f"[knobs.{name}]")
    path.write_text(text[:block] + re.sub(r"(?m)^value = .*$", f"value = {literal}", text[block:], count=1),
                    encoding="utf-8")


class Wire:
    """A fake Telegram transport: records each post; replies ok, or raises ``error``."""

    def __init__(self, error: Exception | None = None) -> None:
        self.error, self.texts = error, []

    def __call__(self, url: str, body: bytes, timeout: float) -> bytes:
        self.texts.append(urllib.parse.parse_qs(body.decode("utf-8"))["text"][0])
        if self.error is not None:
            raise self.error
        return b'{"ok": true, "result": {}}'


def notifier(wire: Wire, keychain=None) -> TelegramNotifier:
    read = keychain or fake_keychain(KEYCHAIN)
    return TelegramNotifier(read(TELEGRAM_TOKEN), read(TELEGRAM_CHAT), transport=wire)


def paper(cfg: Path, local: Path, keychain=None):
    return load(Mode.PAPER, config_dir=cfg, local_path=local, secrets=keychain or fake_keychain(KEYCHAIN))


def start(settings, previous, wire: Wire | None = None, **kw: Any) -> StartupRecords:
    return startup_records(settings, previous, engine_version=ENGINE, created_at=START,
                           notifier=notifier(wire or Wire()), **kw)


def newest(log: AppendLog) -> dict[str, Any] | None:
    found = list(log.records("config_loaded"))
    return found[-1] if found else None


def append(log: AppendLog, records: StartupRecords) -> None:
    log.append("config_loaded", records.loaded, now=START)
    if records.changed is not None:
        log.append("config_changed", records.changed, now=START)


def hmac_of(*ids: str) -> str:
    return hmac.new(FAKE_KEY.encode(), ",".join(sorted(ids)).encode(), hashlib.sha256).hexdigest()


# --- acceptance: an unchanged start, a changed knob and a changed allow-list, each with every §3 field -----------

def test_unchanged_start_changed_knob_and_changed_allow_list_write_every_field(cfg: Path, tmp_path: Path,
                                                                             knob_constant) -> None:
    local = local_file(tmp_path, PAPER_ONE)
    wire = Wire()
    with AppendLog.open(tmp_path / "ledger" / "paper.jsonl", mode="PAPER") as log:
        first = start(paper(cfg, local), newest(log), wire)  # the first start: no previous record, no change
        assert first.changed is None
        append(log, first)

        same = start(paper(cfg, local), newest(log), wire)  # unchanged: a complete config_loaded, no config_changed
        assert same.changed is None and LOADED_FIELDS <= set(same.loaded)
        assert same.loaded["config_hash"] == first.loaded["config_hash"]
        append(log, same)

        # A knob no mode file names (only knobs.toml changes), and one the loader reads, so the value recorded is the
        # value the run uses (Juno's S14-P01 review, P2-2 (c)). It changes with its constant, as one commit would
        # change both: a registry value alone refuses to start (ADR-002 rule 6, change of 2026-12-10; K1).
        set_knob(cfg, "slippage_bps", '"8"')
        with pytest.raises(ConfigError, match=r"knobs\.slippage_bps = 8, but the code runs "):
            paper(cfg, local)
        knob_constant("slippage_bps", Decimal("8"))
        settings = paper(cfg, local)
        assert settings.get("execution", "slippage_bps") == Decimal("8")
        knob = start(settings, newest(log), wire)
        assert knob.changed is not None and CHANGED_FIELDS <= set(knob.changed)
        assert knob.changed["changed_keys"] == ["execution.slippage_bps", "knobs.slippage_bps"]
        assert knob.changed["changed_values"] == {"execution.slippage_bps": {"old": "10", "new": "8"},
                                                  "knobs.slippage_bps": {"old": "10", "new": "8"}}
        assert knob.changed["git_commit"] == knob.changed["previous_git_commit"] == COMMIT  # the knob, not the commit
        assert not knob.changed["risk_hash_changed"] and not knob.changed["allow_list_changed"]
        assert knob.changed["alert_sent"] is False and wire.texts == []  # no alert is due
        assert [knob.changed[k] for k in ("previous_allow_list_masked", "allow_list_masked",
                                          "previous_allow_list_hmac", "allow_list_hmac")] == [None] * 4
        append(log, knob)

        allow = start(paper(cfg, local_file(tmp_path, PAPER_ONE, PAPER_TWO)), newest(log), wire)
        assert allow.changed is not None and CHANGED_FIELDS <= set(allow.changed)
        assert allow.changed["changed_keys"] == [] and allow.changed["allow_list_changed"]
        assert allow.changed["previous_allow_list_masked"] == ["DU*****67"]
        assert allow.changed["allow_list_masked"] == ["DU*****67", "DU*****21"]
        assert allow.changed["previous_allow_list_hmac"] == hmac_of(PAPER_ONE)
        assert allow.changed["allow_list_hmac"] == hmac_of(PAPER_ONE, PAPER_TWO)
        assert allow.changed["alert_sent"] is True and len(wire.texts) == 1
        append(log, allow)

        stored = list(log.records())
    assert [r["kind"] for r in stored] == ["config_loaded"] * 3 + ["config_changed", "config_loaded", "config_changed"]
    for rec in stored:  # each field as the contract says, read back from the ledger
        assert (LOADED_FIELDS if rec["kind"] == "config_loaded" else CHANGED_FIELDS) <= set(rec)
        assert rec["created_at"] == START.isoformat() and rec["mode"] == "PAPER"
        if rec["kind"] == "config_loaded":
            assert rec["engine_version"] == ENGINE and rec["mode_file"] == str((cfg / "paper.toml").resolve())
    text = json.dumps(stored) + "".join(wire.texts)
    for clear in (PAPER_ONE, PAPER_TWO, "1234567", "7654321", FAKE_KEY, FAKE_TOKEN, FAKE_CHAT):
        assert clear not in text, clear  # masked forms and HMACs only, never an id; no secret anywhere
    assert hashlib.sha256(",".join(sorted((PAPER_ONE, PAPER_TWO))).encode()).hexdigest() not in text  # no plain hash
    assert "DU*****67, DU*****21" in wire.texts[0] and hmac_of(PAPER_ONE) not in wire.texts[0]


def test_every_field_the_test_checks_is_named_in_data_contracts() -> None:
    contracts = (ROOT / "docs" / "DATA_CONTRACTS.md").read_text(encoding="utf-8")
    loaded = contracts[contracts.index("### `config_loaded`"):contracts.index("### `config_changed`")]
    changed = contracts[contracts.index("### `config_changed`"):contracts.index("### `outcome`")]
    assert not [f for f in LOADED_FIELDS if f not in loaded] and not [f for f in CHANGED_FIELDS if f not in changed]
    assert "Still to come with the startup wiring" not in changed  # S14-P01 closed that line
    # Juno's S14-P01 review: P3-2 says exactly what stays out and what is listed; P2-2 (c) which knob values run
    assert "the `risk` section and the RISK knobs stay out of the record" in loaded
    assert "the `portfolio` section is listed in `values` and also hashed in `risk_hash`" in loaded
    assert "Those equal the registry value at every start" in loaded  # K1 (ADR-002 rule 6, 2026-12-10)
    assert "but not after an uncommitted edit of `knobs.toml`" not in loaded
    assert "but only the two slippages run from there" in loaded
    assert "so their recorded value is the one that runs" not in loaded  # diff-check F1
    assert "The risk values are not in the record" not in loaded


# --- the records' content ------------------------------------------------------------------------------------------

def test_knob_values_list_every_knob_but_the_risk_ones_which_only_risk_hash_carries(cfg: Path, tmp_path: Path,
                                                                                   knob_constant) -> None:
    """ADR-002 rule 3 (Kai's decision for Juno, S14-P01): the RISK knobs (owner RISK, or the risk or portfolio section) are not in
    knob_values and never in changed_keys; a change to one shows only as risk_hash_changed."""
    local = local_file(tmp_path)
    before = start(paper(cfg, local), None).loaded
    registry = tomllib.loads((cfg / "knobs.toml").read_text(encoding="utf-8"))["knobs"]
    risk = {n for n, k in registry.items() if k["owner"] == "RISK" or k["section"] in ("risk", "portfolio")}
    assert risk and set(before["knob_values"]) == set(registry) - risk
    assert before["knob_values"]["slippage_bps"] == "10" and before["knob_values"]["research_stale_days"] == 14
    for name, literal in (("live_max_position_usd", '"140"'), ("pending_result_alert_minutes", "20")):
        set_knob(cfg, name, literal)  # PAPER does not check the live_* knobs, so it loads
        if name == "pending_result_alert_minutes":
            knob_constant(name, 20)  # a code knob changes with its constant (ADR-002 rule 6, 2026-12-10)
        records = start(paper(cfg, local), before)
        change = records.changed
        assert change is not None and change["risk_hash_changed"] and change["changed_keys"] == []
        assert name not in json.dumps(change, default=str) and name not in json.dumps(records.loaded, default=str)
        before = records.loaded


def test_a_knob_that_feeds_a_setting_lists_both_names_with_old_and_new(cfg: Path, tmp_path: Path,
                                                                      knob_constant) -> None:
    local = local_file(tmp_path)
    before = start(paper(cfg, local), None).loaded
    set_knob(cfg, "fill_participation", '"0.05"')
    knob_constant("fill_participation", Decimal("0.05"))
    change = start(paper(cfg, local), before).changed
    assert change["changed_keys"] == ["execution.participation", "knobs.fill_participation"]
    assert change["changed_values"] == {"execution.participation": {"old": "0.10", "new": "0.05"},
                                        "knobs.fill_participation": {"old": "0.10", "new": "0.05"}}
    assert not change["risk_hash_changed"]


def test_a_risk_value_in_the_mode_file_shows_only_as_the_flag(cfg: Path, tmp_path: Path) -> None:
    local = local_file(tmp_path)
    before = start(paper(cfg, local), None).loaded
    path = cfg / "paper.toml"
    text, n = re.subn(r'(?m)^daily_halt_usd = .*$', 'daily_halt_usd = "5000"', path.read_text(encoding="utf-8"))
    assert n == 1
    path.write_text(text, encoding="utf-8")
    change = start(paper(cfg, local), before).changed
    assert change["risk_hash_changed"] and change["changed_keys"] == [] and change["changed_values"] == {}
    assert "5000" not in json.dumps(change, default=str) and "daily_halt" not in json.dumps(change, default=str)


def test_a_previous_record_holding_risk_values_never_has_them_named(cfg: Path, tmp_path: Path) -> None:
    """Juno's S14-P01 review, P3-1: a previous record written by an older build or by hand may hold a ``risk``
    section or a RISK knob; the change record still never names one, while a non-risk knob that left the registry is
    still listed with its old value (hiding is by name, not by absence)."""
    local = local_file(tmp_path)
    settings = paper(cfg, local)
    current = start(settings, None).loaded
    previous = {**current, "config_hash": "0" * 64,
                "values": {**current["values"], "risk": {"daily_halt_usd": "6000"}},
                "knob_values": {**current["knob_values"], "live_max_position_usd": "140",
                                "pending_result_alert_minutes": 20, "retired_knob": 3}}
    for change in (start(settings, previous).changed,
                   loader.changed_record(previous, current, risk_knobs=settings.risk_knob_names)):
        assert change["changed_keys"] == ["knobs.retired_knob"]
        assert change["changed_values"] == {"knobs.retired_knob": {"old": 3, "new": None}}
        text = json.dumps(change, default=str)
        for hidden in ("daily_halt", "6000", "live_max_position_usd", "140", "pending_result_alert_minutes"):
            assert hidden not in text, hidden


def test_the_portfolio_section_is_listed_and_hashed_but_its_risk_knob_is_not(cfg: Path, tmp_path: Path) -> None:
    """Juno's S14-P01 review, P3-2 (DATA_CONTRACTS §3): ``portfolio`` is in ``Settings.sections``, so a change to
    ``portfolio.max_positions`` is listed with its old and new values and also flips ``risk_hash_changed``; the
    portfolio-section RISK knob ``live_max_positions`` shows only as the flag."""
    local = local_file(tmp_path)
    before = start(paper(cfg, local), None).loaded
    path = cfg / "paper.toml"
    text, n = re.subn(r"(?m)^max_positions = .*$", "max_positions = 5", path.read_text(encoding="utf-8"))
    assert n == 1
    path.write_text(text, encoding="utf-8")
    records = start(paper(cfg, local), before)
    assert records.changed["changed_keys"] == ["portfolio.max_positions"] and records.changed["risk_hash_changed"]
    assert records.changed["changed_values"] == {"portfolio.max_positions": {"old": 8, "new": 5}}
    set_knob(cfg, "live_max_positions", "1")
    change = start(paper(cfg, local), records.loaded).changed
    assert change["changed_keys"] == [] and change["risk_hash_changed"]
    assert "live_max_positions" not in json.dumps(change, default=str)


@pytest.mark.parametrize("section, owner, literal, constant", [("risk", "OPERATOR", '"300"', Decimal("300")),
                                                               ("portfolio", "RESEARCH", "3", 3),
                                                               ("execution", "RISK", "3", 3)])
def test_a_risk_value_knob_is_hidden_by_its_owner_or_by_its_section(cfg: Path, tmp_path: Path, knob_constant,
                                                                    section: str, owner: str, literal: str,
                                                                    constant: Any) -> None:
    """Juno's S14-P01 review, P3-5: a knob is a risk value when RISK owns it, whatever its section, or when it is in
    the risk or portfolio section, whoever owns it (a future OPERATOR-owned risk limit). It enters only risk_hash.
    An OPERATOR knob outside those sections (``ibkr_volume_lot``) is listed. The made-up knob names a made-up code
    constant, which changes with it (every knob has a code or a ceiling reference: ADR-002 rule 6, K1)."""
    with (cfg / "knobs.toml").open("a", encoding="utf-8") as f:
        f.write(f'\n[knobs.made_up_limit]\nsection = "{section}"\nowner = "{owner}"\nvalue = {literal}\n'
                'code = "velocity.risk.limits:MADE_UP_LIMIT"\n')
    knob_constant("made_up_limit", constant, registry=cfg / "knobs.toml", new=True)
    local = local_file(tmp_path)
    settings = paper(cfg, local)
    assert "made_up_limit" in settings.risk_knob_names and "made_up_limit" not in settings.knob_values
    assert "ibkr_volume_lot" in settings.knob_values and "ibkr_volume_lot" not in settings.risk_knob_names
    before = start(settings, None).loaded
    set_knob(cfg, "made_up_limit", '"250"')
    knob_constant("made_up_limit", Decimal("250"), registry=cfg / "knobs.toml")
    after = paper(cfg, local)
    assert after.risk_hash != settings.risk_hash and after.config_hash != settings.config_hash
    records = start(after, before)
    assert records.changed["changed_keys"] == [] and records.changed["risk_hash_changed"]
    assert "made_up_limit" not in json.dumps([records.loaded, records.changed], default=str)


def test_a_non_risk_setting_lists_old_and_new(cfg: Path, tmp_path: Path) -> None:
    local = local_file(tmp_path)
    before = start(paper(cfg, local), None).loaded
    path = cfg / "paper.toml"
    text, n = re.subn(r"(?m)^client_id = .*$", "client_id = 32", path.read_text(encoding="utf-8"))
    assert n == 1
    old = int(re.search(r"(?m)^client_id = (\d+)", (ROOT / "config" / "paper.toml").read_text())[1])
    path.write_text(text, encoding="utf-8")
    change = start(paper(cfg, local), before).changed
    assert change["changed_keys"] == ["broker.client_id"]
    assert change["changed_values"] == {"broker.client_id": {"old": old, "new": 32}}


def test_the_knob_values_enter_config_hash(cfg: Path, tmp_path: Path, knob_constant) -> None:
    """ADR-002 rule 6: every knob's effective value goes into config_hash, so a knob edit with the same commit is a
    change (the RISK knobs through risk_hash)."""
    local = local_file(tmp_path)
    one = paper(cfg, local)
    set_knob(cfg, "slow_publish_minutes", "30")
    knob_constant("slow_publish_minutes", 30)
    two = paper(cfg, local)
    assert one.config_hash != two.config_hash and one.risk_hash == two.risk_hash


def test_a_float_knob_is_kept_as_its_text_and_a_table_or_list_refuses(cfg: Path, tmp_path: Path) -> None:
    local = local_file(tmp_path)
    set_knob(cfg, "earnings_blackout_sessions", "21.0")
    assert paper(cfg, local).loaded_record()["knob_values"]["earnings_blackout_sessions"] == "21.0"
    set_knob(cfg, "earnings_blackout_sessions", "[21]")
    with pytest.raises(ConfigError, match=r"knobs\.earnings_blackout_sessions: a value must be text"):
        paper(cfg, local)
    set_knob(cfg, "earnings_blackout_sessions", "21")
    path = cfg / "knobs.toml"
    text = path.read_text(encoding="utf-8")
    block = text.index("[knobs.slow_publish_minutes]")  # a knob no setting reads: only the new check sees it
    path.write_text(text[:block] + re.sub(r"(?m)^value = .*\n", "", text[block:], count=1), encoding="utf-8")
    with pytest.raises(ConfigError, match=r"knobs\.slow_publish_minutes must be a table with a value"):
        paper(cfg, local)


# --- the allow-list: masked forms and keyed HMACs only; no key, no start (ADR-002 rules 2 and 7) ------------------

def test_an_allow_list_without_the_receipt_key_in_the_keychain_refuses_to_start(cfg: Path, tmp_path: Path) -> None:
    no_key = fake_keychain({k: v for k, v in KEYCHAIN.items() if k != RECEIPT_KEY})
    with pytest.raises(ConfigError, match=f"{RECEIPT_KEY} is missing or shorter than 32"):
        paper(cfg, local_file(tmp_path, PAPER_ONE), no_key)
    empty = paper(cfg, local_file(tmp_path), no_key)  # an empty list needs no key
    assert empty.allow_list_hmac is None and empty.loaded_record()["allow_list_masked"] == []


def test_the_receipt_key_read_from_the_keychain_is_hidden_in_every_log(cfg: Path, tmp_path: Path,
                                                                     caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    local = local_file(tmp_path, PAPER_ONE)
    before = start(paper(cfg, local), None).loaded

    class Leaky:  # a notifier that breaks its contract and puts secrets and ids in its error
        channel = "telegram"

        def send(self, text: str) -> None:
            raise RuntimeError(f"boom {FAKE_KEY} {FAKE_TOKEN} {PAPER_TWO}")

    change = startup_records(paper(cfg, local_file(tmp_path, PAPER_ONE, PAPER_TWO)), before, engine_version=ENGINE,
                             created_at=START, notifier=Leaky()).changed
    assert change["alert_sent"] is False and "was not sent" in caplog.text
    for clear in (FAKE_KEY, FAKE_TOKEN, PAPER_TWO, "7654321"):
        assert clear not in caplog.text, clear


# --- the alert: telemetry only (ARCHITECTURE §6) --------------------------------------------------------------------

@pytest.mark.parametrize("failure", ["refused", "network", "contract", "no notifier"])
def test_a_failed_alert_is_logged_and_changes_nothing_else(cfg: Path, tmp_path: Path, failure: str,
                                                           caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.WARNING)
    before = start(paper(cfg, local_file(tmp_path, PAPER_ONE)), None).loaded
    after = paper(cfg, local_file(tmp_path, PAPER_ONE, PAPER_TWO))
    sent = startup_records(after, before, engine_version=ENGINE, created_at=START, notifier=notifier(Wire()))

    class Broken:
        channel = "telegram"

        def send(self, text: str) -> None:
            raise ValueError("a notifier that breaks its contract")

    failing = {"refused": notifier(Wire(NotifyError("Telegram refused the message: chat not found"))),
               "network": notifier(Wire(OSError("no route"))),  # TelegramNotifier turns it into NotifyError
               "contract": Broken(), "no notifier": None}[failure]
    failed = startup_records(after, before, engine_version=ENGINE, created_at=START, notifier=failing)
    assert sent.changed["alert_sent"] is True and failed.changed["alert_sent"] is False
    assert {**failed.changed, "alert_sent": True} == sent.changed and failed.loaded == sent.loaded
    assert after.entries_allowed  # the failed alert never blocks entries
    assert "allow-list" in caplog.text and "not sent" in caplog.text


def test_no_alert_when_only_other_settings_change(cfg: Path, tmp_path: Path, knob_constant) -> None:
    local = local_file(tmp_path, PAPER_ONE)
    before = start(paper(cfg, local), None).loaded
    set_knob(cfg, "slow_publish_minutes", "30")
    knob_constant("slow_publish_minutes", 30)
    wire = Wire()
    change = start(paper(cfg, local), before, wire).changed
    assert change["alert_sent"] is False and wire.texts == [] and not change["allow_list_changed"]


def test_the_alert_names_masked_forms_only() -> None:
    text = allow_list_alert({"mode": "PAPER", "previous_allow_list_masked": [],
                             "allow_list_masked": ["DU*****67"]})
    assert text.startswith("Velocity PAPER: the account allow-list changed") and "Before: empty" in text
    assert "Now: DU*****67" in text and "~/velocity-data/settings.toml" in text


# --- refusals: settings records are built only from a real load, at a UTC time, with an engine version ----------

@pytest.mark.parametrize("engine_version, created_at, words", [
    ("", START, "engine_version must name"), ("   ", START, "engine_version must name"),
    (None, START, "engine_version must name"),
    (ENGINE, START.replace(tzinfo=None), "created_at must be a UTC datetime"),
    (ENGINE, START.astimezone(dt.timezone(dt.timedelta(hours=-5))), "created_at must be a UTC datetime"),
    (ENGINE, START.isoformat(), "created_at must be a UTC datetime"),
])
def test_a_start_without_its_version_or_a_utc_time_refuses(cfg: Path, tmp_path: Path, engine_version: Any,
                                                           created_at: Any, words: str) -> None:
    with pytest.raises(ConfigError, match=words):
        startup_records(paper(cfg, local_file(tmp_path)), None, engine_version=engine_version,
                        created_at=created_at, notifier=None)


def test_a_copy_of_the_settings_or_another_modes_previous_record_refuses(cfg: Path, tmp_path: Path) -> None:
    settings = paper(cfg, local_file(tmp_path))
    with pytest.raises(ConfigError, match="only from the Settings velocity.config.load returned"):
        start(dataclasses.replace(settings, entries_allowed=True), None)
    backtest = start(load(Mode.BACKTEST, config_dir=cfg, local_path=tmp_path / "absent.toml"), None).loaded
    with pytest.raises(ConfigError, match="is not a PAPER record"):
        start(settings, backtest)


def test_records_read_back_from_the_ledger_compare_as_unchanged(cfg: Path, tmp_path: Path) -> None:
    """The previous record comes back from the ledger in its stored form (Decimals and times as text): an unchanged
    start must still read as unchanged, field by field."""
    local = local_file(tmp_path, PAPER_ONE)
    with AppendLog.open(tmp_path / "paper.jsonl", mode="PAPER") as log:
        append(log, start(paper(cfg, local), None))
        stored = newest(log)
        again = start(paper(cfg, local), stored)
    assert again.changed is None
    hidden = paper(cfg, local).risk_knob_names
    assert loader.changed_record({**stored, "config_hash": "0" * 64}, again.loaded,
                                 risk_knobs=hidden)["changed_keys"] == []
