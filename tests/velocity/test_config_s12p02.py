"""S12-P02's loader items from Juno's S12-P01 review round 2 (docs/reviews/S12-P01_REVIEW_2026-10-21.md):

- **S-R2-1:** DEV, BACKTEST and PAPER risk numbers stay inside requirements §7, relative to ``total_capital_usd``
  (one position 10%, planned loss 0.5%, daily halt 2%, total halt 10%, at most 8 positions), as D18 bounds LIVE.
  The numbers are written out from requirements §7 here, not imported, so shrinking a constant cannot shrink a test.
- **data_dir, Rowan's rule 1 (2026-10-28):** ``environment.data_dir`` is one value in all five mode files, checked
  at every start after ``~`` expansion; the machine-local file keeps its fixed path and never follows it.
- **S2, Rowan's rule 2 (2026-10-28):** the allow-list is split by kind. ``paper_allow_list`` takes only ``DU`` ids
  and may be empty; ``live_allow_list`` takes only ``U`` ids and must not be empty in LIVE_READ_ONLY and LIVE. Both
  are checked in every connected mode; each mode hands risk only its own list (docs/CONFIG_SCHEMA.md).

All account ids and keys are obvious fakes (placeholders ``DU1234567`` and ``U1234567``).
"""

from __future__ import annotations

import hashlib
import hmac
import importlib.util
import inspect
import json
import re
import shutil
from decimal import Decimal
from pathlib import Path

import pytest

from velocity.config import ConfigError, Mode, load
from velocity.config.loader import LOCAL_SETTINGS, NON_LIVE_MAX_POSITION_PCT, RECEIPT_KEY
from velocity.data.sources import sec
from velocity.reporting.redact import mask_account
from velocity.risk import ceiling

ROOT = Path(__file__).resolve().parents[2]
FAKE_KEY = "fake-receipt-key-for-tests-only-0123456789"
SECRETS = (lambda name: FAKE_KEY if name == RECEIPT_KEY else "fake-secret-value")
SECTION_7 = {"max_position_usd": Decimal("0.10"), "planned_loss_per_trade_usd": Decimal("0.005"),
             "daily_halt_usd": Decimal("0.02"), "total_halt_usd": Decimal("0.10")}


@pytest.fixture()
def cfg(tmp_path: Path) -> Path:
    d = tmp_path / "config"
    shutil.copytree(ROOT / "config", d)
    return d


def local(tmp_path: Path, *, paper: tuple[str, ...] | None = None, live: tuple[str, ...] | None = None,
          name: str = "settings.toml") -> Path:
    """The machine-local file with the lists given (None leaves a key out)."""
    lines = ["[account]"] + [f"{name} = [" + ", ".join(f'"{a}"' for a in ids) + "]"
                             for name, ids in (("paper_allow_list", paper), ("live_allow_list", live)) if ids is not None]
    p = tmp_path / name
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return p


def set_key(cfg: Path, mode: str, key: str, literal: str) -> None:
    path = cfg / f"{mode}.toml"
    text, n = re.subn(rf"(?m)^{key} = .*$", lambda _: f"{key} = {literal}", path.read_text(encoding="utf-8"))
    assert n == 1, key
    path.write_text(text, encoding="utf-8")


def load_mode(mode: str, cfg: Path, local_path: Path):
    return load(mode, live_flag=mode == "LIVE", config_dir=cfg, local_path=local_path, secrets=SECRETS)


def capital(cfg: Path, mode: str) -> Decimal:
    return Decimal(re.search(r'(?m)^total_capital_usd = "(\d+)"', (cfg / f"{mode}.toml").read_text())[1])


# --- S-R2-1: requirements §7 for every mode outside the live test ------------------------------------------------

@pytest.mark.parametrize("mode", ["dev", "backtest", "paper"])
@pytest.mark.parametrize("key", sorted(SECTION_7))
def test_a_risk_number_one_cent_above_section_7_refuses(cfg: Path, tmp_path: Path, mode: str, key: str) -> None:
    bound = SECTION_7[key] * capital(cfg, mode)
    set_key(cfg, mode, key, f'"{bound + Decimal("0.01")}"')
    with pytest.raises(ConfigError, match=rf"risk\.{key} = {re.escape(str(bound + Decimal('0.01')))} is above "
                                          r"requirements §7"):
        load_mode(mode.upper(), cfg, local(tmp_path, paper=("DU0000001",)))


@pytest.mark.parametrize("mode", ["dev", "backtest", "paper"])
def test_the_committed_files_sit_exactly_on_section_7_and_load(cfg: Path, tmp_path: Path, mode: str) -> None:
    s = load_mode(mode.upper(), cfg, local(tmp_path, paper=("DU0000001",)))
    section = s.risk_contract_for_risk("velocity.risk").section
    for key, share in SECTION_7.items():
        assert section[key] <= share * section["total_capital_usd"], key


@pytest.mark.parametrize("key, value", [  # Juno's round-2 probe values (S-R2-1), all on $300,000 of paper capital
    ("total_halt_usd", '"300000"'), ("total_halt_usd", '"1E+9"'), ("daily_halt_usd", '"30000"'),
    ("planned_loss_per_trade_usd", '"30000"'), ("max_positions", "20"), ("max_positions", "9")])
def test_juno_s_paper_typos_refuse_to_start(cfg: Path, tmp_path: Path, key: str, value: str) -> None:
    set_key(cfg, "paper", key, value)
    with pytest.raises(ConfigError, match="above requirements §7"):
        load_mode("PAPER", cfg, local(tmp_path, paper=("DU0000001",)))


def test_the_loader_and_risk_share_one_definition_of_section_7() -> None:
    assert NON_LIVE_MAX_POSITION_PCT is ceiling.SECTION_7_MAX_POSITION_PCT == Decimal("0.10")
    assert dict(ceiling.SECTION_7_SHARES) == SECTION_7 and ceiling.SECTION_7_MAX_POSITIONS == 8


def test_live_numbers_are_not_held_to_the_paper_shares(cfg: Path, tmp_path: Path) -> None:
    """D18 is $150 of $300 (50%) for one position: the live test has its own ceiling, not §7's paper shares."""
    s = load_mode("LIVE", cfg, local(tmp_path, live=("U0000001",)))
    assert s.risk_contract_for_risk("velocity.risk").section["max_position_usd"] == Decimal("150")


# --- data_dir, Rowan's rule 1: one value in all five mode files, checked at every start -----------------------

def test_the_committed_files_load_with_one_shared_data_dir(cfg: Path, tmp_path: Path) -> None:
    both = local(tmp_path, live=("U1234567",))
    for mode in Mode:
        assert load_mode(mode.value, cfg, both).get("environment", "data_dir") == Path.home() / "velocity-data"


@pytest.mark.parametrize("odd", list(Mode), ids=lambda m: m.file)
def test_a_data_dir_differing_in_one_mode_file_refuses_every_mode(cfg: Path, tmp_path: Path, odd: Mode) -> None:
    set_key(cfg, odd.file.removesuffix(".toml"), "data_dir", '"~/velocity-data-elsewhere"')
    both = local(tmp_path, live=("U1234567",))
    for mode in Mode:
        with pytest.raises(ConfigError) as err:
            load_mode(mode.value, cfg, both)
        message = str(err.value)
        assert "environment.data_dir" in message and odd.file in message and " differ on " in message, message
        assert mode.file in message, message  # both files are named: the loading one and the one that differs


def test_a_missing_data_dir_in_another_mode_file_refuses_naming_both_files(cfg: Path, tmp_path: Path) -> None:
    path = cfg / "dev.toml"
    path.write_text(path.read_text(encoding="utf-8").replace('data_dir = "~/velocity-data"\n', ""), encoding="utf-8")
    with pytest.raises(ConfigError, match=re.escape("dev.toml has no environment.data_dir; it must equal paper.toml's")):
        load_mode("PAPER", cfg, local(tmp_path))


@pytest.mark.parametrize("damage, words", [("missing", "missing settings file"), ("broken", "dev.toml: not valid TOML")])
def test_a_missing_or_broken_dev_file_stops_live_from_starting(cfg: Path, tmp_path: Path, damage: str,
                                                               words: str) -> None:
    """Juno's S12-P02 review N5: every start reads all five mode files (Rowan's rule 1), so a broken or missing
    dev.toml stops LIVE. That fails closed, and docs/CONFIG_SCHEMA.md says so."""
    dev = cfg / "dev.toml"
    if damage == "missing":
        dev.unlink()
    else:
        dev.write_text("[environment\n", encoding="utf-8")
    with pytest.raises(ConfigError, match=re.escape(words)):
        load_mode("LIVE", cfg, local(tmp_path, live=("U1234567",)))


def test_a_bad_data_dir_in_another_mode_file_refuses_naming_both_files(cfg: Path, tmp_path: Path) -> None:
    set_key(cfg, "backtest", "data_dir", '"relative/data"')
    with pytest.raises(ConfigError, match=r"backtest\.toml: environment\.data_dir: must be an absolute path .*"
                                          r"\(it must equal paper\.toml's\)"):
        load_mode("PAPER", cfg, local(tmp_path))


def test_the_home_path_written_with_a_tilde_or_in_full_is_one_value(cfg: Path, tmp_path: Path) -> None:
    for name in ("dev", "live"):
        set_key(cfg, name, "data_dir", f'"{Path.home() / "velocity-data"}"')
    both = local(tmp_path, live=("U1234567",))
    for mode in Mode:
        assert load_mode(mode.value, cfg, both).get("environment", "data_dir") == Path.home() / "velocity-data"


def test_the_machine_local_file_has_one_fixed_path_that_never_follows_data_dir() -> None:
    """Rowan's rule 1: a committed mode file can never move where the allow-lists are read from; the research
    readers use the same fixed path."""
    spec = importlib.util.spec_from_file_location("mirror_botdata_settings", ROOT / "scripts" / "mirror_botdata.py")
    mirror = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mirror)
    fixed = Path.home() / "velocity-data" / "settings.toml"
    assert LOCAL_SETTINGS == sec.SETTINGS == mirror.SETTINGS == fixed
    assert inspect.signature(load).parameters["local_path"].default == LOCAL_SETTINGS


# --- S2, Rowan's rule 2: the allow-list split by kind ------------------------------------------------------------

CONNECTED = ["PAPER", "LIVE_READ_ONLY", "LIVE"]
LIVE_CONTRACT = ["LIVE_READ_ONLY", "LIVE"]
REFUSED_LISTS = [  # (paper list, live list, the words); each also carries a good list for the other key
    (("U1234567",), ("U1234567",), "account.paper_allow_list holds a live account id"),
    (("DU1234567", "U1234567"), ("U1234567",), "account.paper_allow_list holds a live account id"),
    (("DU1234567",), ("DU1234567",), "account.live_allow_list holds a paper account id"),
    (("DU1234567",), ("U1234567", "DU1234567"), "account.live_allow_list holds a paper account id"),
    (("X1234567",), ("U1234567",), "account.paper_allow_list holds a value that is not a full IBKR account id"),
    (("DU1234567x",), ("U1234567",), "account.paper_allow_list holds a value that is not a full IBKR account id"),
    (("DU1234567",), ("F1234567",), "account.live_allow_list holds a value that is not a full IBKR account id"),
    (("DU1234567",), ("U1234567 ",), "account.live_allow_list holds a value that is not a full IBKR account id"),
]


def raw_local(tmp_path: Path, text: str) -> Path:
    p = tmp_path / "settings.toml"
    p.write_text(text, encoding="utf-8")
    return p


@pytest.mark.parametrize("mode", CONNECTED)
@pytest.mark.parametrize("paper, live, words", REFUSED_LISTS)
def test_both_lists_are_checked_by_kind_whatever_the_mode(cfg: Path, tmp_path: Path, mode: str,
                                                          paper: tuple[str, ...], live: tuple[str, ...],
                                                          words: str) -> None:
    with pytest.raises(ConfigError, match=re.escape(words)) as err:
        load_mode(mode, cfg, local(tmp_path, paper=paper, live=live))
    assert "settings.toml" in str(err.value) and "1234567" not in str(err.value)


@pytest.mark.parametrize("mode", CONNECTED)
@pytest.mark.parametrize("text, words", [
    ('[account]\npaper_allow_list = "DU1234567"\n', "account.paper_allow_list must be a list of full paper"),
    ('[account]\nlive_allow_list = [1234567]\n', "account.live_allow_list must be a list of full live"),
    ('[account]\nlive_allow_list = "U1234567"\n', "account.live_allow_list must be a list of full live"),
])
def test_a_list_that_is_not_a_list_of_text_refuses(cfg: Path, tmp_path: Path, mode: str, text: str,
                                                  words: str) -> None:
    with pytest.raises(ConfigError, match=re.escape(words)) as err:
        load_mode(mode, cfg, raw_local(tmp_path, text))
    assert "1234567" not in str(err.value)


@pytest.mark.parametrize("mode", ["DEV", "BACKTEST", *CONNECTED])
def test_the_old_single_allow_list_is_an_unknown_key(cfg: Path, tmp_path: Path, mode: str) -> None:
    with pytest.raises(ConfigError, match=re.escape("unknown key(s) account.allow_list")) as err:
        load_mode(mode, cfg, raw_local(tmp_path, '[account]\nallow_list = ["U1234567"]\n'))
    assert "rename it" in str(err.value) and "1234567" not in str(err.value)


@pytest.mark.parametrize("mode", LIVE_CONTRACT)
@pytest.mark.parametrize("paper, live", [(None, None), (None, ()), (("DU1234567",), ()), (("DU1234567",), None)])
def test_live_modes_need_a_non_empty_live_list(cfg: Path, tmp_path: Path, mode: str, paper, live) -> None:
    with pytest.raises(ConfigError, match=f"{mode} needs a non-empty account.live_allow_list"):
        load_mode(mode, cfg, local(tmp_path, paper=paper, live=live))


@pytest.mark.parametrize("mode", LIVE_CONTRACT)
def test_live_modes_without_a_local_file_refuse(cfg: Path, tmp_path: Path, mode: str) -> None:
    with pytest.raises(ConfigError, match=f"{mode} needs a non-empty account.live_allow_list"):
        load_mode(mode, cfg, tmp_path / "absent.toml")


@pytest.mark.parametrize("paper, live", [(None, None), ((), None), ((), ("U1234567",)), (None, ("U1234567",))])
def test_paper_loads_with_an_empty_or_missing_paper_list(cfg: Path, tmp_path: Path, paper, live) -> None:
    s = load_mode("PAPER", cfg, local(tmp_path, paper=paper, live=live))
    assert s.risk_contract_for_risk("velocity.risk").allow_list == ()


def test_paper_without_a_local_file_loads(cfg: Path, tmp_path: Path) -> None:
    assert load_mode("PAPER", cfg, tmp_path / "absent.toml").risk_contract_for_risk("velocity.risk").allow_list == ()


@pytest.mark.parametrize("mode, own", [("PAPER", ("DU1234567",)), ("LIVE_READ_ONLY", ("U1234567",)),
                                       ("LIVE", ("U1234567",))])
def test_each_mode_hands_risk_only_its_own_list(cfg: Path, tmp_path: Path, mode: str, own: tuple[str, ...]) -> None:
    s = load_mode(mode, cfg, local(tmp_path, paper=("DU1234567",), live=("U1234567",)))
    assert s.risk_contract_for_risk("velocity.risk").allow_list == own
    record = s.loaded_record()
    assert record["allow_list_masked"] == [mask_account(own[0])]
    assert record["allow_list_hmac"] == hmac.new(FAKE_KEY.encode(), own[0].encode(), hashlib.sha256).hexdigest()
    assert "1234567" not in json.dumps(record)


def test_dev_and_backtest_never_read_the_lists(cfg: Path, tmp_path: Path) -> None:
    wrong = local(tmp_path, paper=("U1234567",), live=("DU1234567",))
    for mode in ("DEV", "BACKTEST"):
        assert load_mode(mode, cfg, wrong).risk_contract_for_risk("velocity.risk").allow_list == ()


def test_paper_with_an_empty_paper_list_needs_no_receipt_key_even_with_a_live_list(cfg: Path, tmp_path: Path) -> None:
    no_key = (lambda name: None if name == RECEIPT_KEY else "fake-secret-value")
    both = local(tmp_path, paper=(), live=("U1234567",))
    s = load(Mode.PAPER, config_dir=cfg, local_path=both, secrets=no_key)
    assert s.allow_list_hmac is None and s.loaded_record()["allow_list_masked"] == []
    with pytest.raises(ConfigError, match=f"{RECEIPT_KEY} is missing"):
        load(Mode.PAPER, config_dir=cfg, local_path=local(tmp_path, paper=("DU1234567",), name="paper.toml"),
             secrets=no_key)
    with pytest.raises(ConfigError, match=f"{RECEIPT_KEY} is missing"):
        load(Mode.LIVE, live_flag=True, config_dir=cfg, local_path=both, secrets=no_key)


def test_the_other_mode_s_list_does_not_change_the_receipt(cfg: Path, tmp_path: Path) -> None:
    """The HMAC and config_hash cover only the list handed to risk: editing the paper list is no LIVE change."""
    one = load_mode("LIVE", cfg, local(tmp_path, paper=("DU1234567",), live=("U1234567",)))
    two = load_mode("LIVE", cfg, local(tmp_path, paper=("DU7654321",), live=("U1234567",)))
    assert one.allow_list_hmac == two.allow_list_hmac and one.config_hash == two.config_hash


def test_no_allow_list_error_message_holds_an_account_id(cfg: Path, tmp_path: Path) -> None:
    """ADR-002 rule 7: every refusal names the file and key, never the id (placeholder digits 1234567)."""
    texts = [f"[account]\npaper_allow_list = {p}\nlive_allow_list = {v}\n" for p, v in (
        ('["U1234567"]', '["U1234567"]'), ('["DU1234567"]', '["DU1234567"]'), ('["DU1234567"]', '["DF1234567"]'),
        ('["DU1234567\\n"]', '["U1234567"]'), ('"DU1234567"', '["U1234567"]'), ('["DU1234567"]', '[1234567]'),
        ('["DU1234567"]', '[]'))] + ['[account]\nallow_list = ["U1234567"]\n']
    seen = []
    for text in texts:
        for mode in CONNECTED:
            try:
                load_mode(mode, cfg, raw_local(tmp_path, text))
            except ConfigError as err:
                seen.append(str(err))
    assert len(seen) >= 3 * len(texts) - 1  # PAPER loads only the last-but-one file (an empty live list)
    assert not [m for m in seen if "1234567" in m], seen


def test_the_loader_and_risk_agree_on_account_kinds() -> None:
    """The loader sorts ids by kind as risk's guard does (velocity.risk.account), without importing risk's engine."""
    from velocity.config.loader import _kind
    from velocity.risk.account import account_kind
    for value in ("DU1234567", "U1234567", "DF1234567", "F1234567", "DU", "U", "U1234567\n", " U1234567", "",
                  None, 1234567, "du1234567", "DU1234567U"):
        assert _kind(value) == account_kind(value), value
