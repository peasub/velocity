"""S12-P02's loader items from Juno's S12-P01 review round 2 (docs/reviews/S12-P01_REVIEW_2026-10-21.md):

- **S-R2-1:** DEV, BACKTEST and PAPER risk numbers stay inside requirements §7, relative to ``total_capital_usd``
  (one position 10%, planned loss 0.5%, daily halt 2%, total halt 10%, at most 8 positions), as D18 bounds LIVE.
  The numbers are written out from requirements §7 here, not imported, so shrinking a constant cannot shrink a test.
- **S2, the LIVE_READ_ONLY part:** its allow-list follows LIVE's rule (non-empty, no ``DU`` id). The PAPER part
  waits on Rowan's data_dir decision (one machine-local file serves every mode today); risk's account guard checks
  the connected paper account meanwhile (``velocity.risk.account``).

All account ids and keys are obvious fakes.
"""

from __future__ import annotations

import re
import shutil
from decimal import Decimal
from pathlib import Path

import pytest

from velocity.config import ConfigError, load
from velocity.config.loader import NON_LIVE_MAX_POSITION_PCT, RECEIPT_KEY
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


def local(tmp_path: Path, *accounts: str) -> Path:
    p = tmp_path / "settings.toml"
    p.write_text("[account]\nallow_list = [" + ", ".join(f'"{a}"' for a in accounts) + "]\n", encoding="utf-8")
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
        load_mode(mode.upper(), cfg, local(tmp_path, "DU0000001"))


@pytest.mark.parametrize("mode", ["dev", "backtest", "paper"])
def test_the_committed_files_sit_exactly_on_section_7_and_load(cfg: Path, tmp_path: Path, mode: str) -> None:
    s = load_mode(mode.upper(), cfg, local(tmp_path, "DU0000001"))
    section = s.risk_contract_for_risk("velocity.risk").section
    for key, share in SECTION_7.items():
        assert section[key] <= share * section["total_capital_usd"], key


@pytest.mark.parametrize("key, value", [  # Juno's round-2 probe values (S-R2-1), all on $300,000 of paper capital
    ("total_halt_usd", '"300000"'), ("total_halt_usd", '"1E+9"'), ("daily_halt_usd", '"30000"'),
    ("planned_loss_per_trade_usd", '"30000"'), ("max_positions", "20"), ("max_positions", "9")])
def test_juno_s_paper_typos_refuse_to_start(cfg: Path, tmp_path: Path, key: str, value: str) -> None:
    set_key(cfg, "paper", key, value)
    with pytest.raises(ConfigError, match="above requirements §7"):
        load_mode("PAPER", cfg, local(tmp_path, "DU0000001"))


def test_the_loader_and_risk_share_one_definition_of_section_7() -> None:
    assert NON_LIVE_MAX_POSITION_PCT is ceiling.SECTION_7_MAX_POSITION_PCT == Decimal("0.10")
    assert dict(ceiling.SECTION_7_SHARES) == SECTION_7 and ceiling.SECTION_7_MAX_POSITIONS == 8


def test_live_numbers_are_not_held_to_the_paper_shares(cfg: Path, tmp_path: Path) -> None:
    """D18 is $150 of $300 (50%) for one position: the live test has its own ceiling, not §7's paper shares."""
    s = load_mode("LIVE", cfg, local(tmp_path, "U0000001"))
    assert s.risk_contract_for_risk("velocity.risk").section["max_position_usd"] == Decimal("150")


# --- S2: LIVE_READ_ONLY's allow-list follows LIVE's rule --------------------------------------------------------

@pytest.mark.parametrize("accounts, words", [((), "LIVE_READ_ONLY needs a non-empty account.allow_list"),
                                             (("DU0000001",), r"a paper \(DU…\) account cannot be on the "
                                                               "LIVE_READ_ONLY allow-list"),
                                             (("U0000001", "DU0000001"), r"cannot be on the LIVE_READ_ONLY")])
def test_live_read_only_needs_a_live_allow_list(cfg: Path, tmp_path: Path, accounts: tuple[str, ...],
                                                words: str) -> None:
    with pytest.raises(ConfigError, match=words):
        load_mode("LIVE_READ_ONLY", cfg, local(tmp_path, *accounts))


def test_live_read_only_without_a_local_file_refuses(cfg: Path, tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="LIVE_READ_ONLY needs a non-empty account.allow_list"):
        load_mode("LIVE_READ_ONLY", cfg, tmp_path / "absent.toml")


def test_live_read_only_loads_with_a_live_account(cfg: Path, tmp_path: Path) -> None:
    s = load_mode("LIVE_READ_ONLY", cfg, local(tmp_path, "U0000001"))
    assert s.risk_contract_for_risk("velocity.risk").allow_list == ("U0000001",)


def test_paper_still_loads_a_shared_file_naming_the_live_account(cfg: Path, tmp_path: Path) -> None:
    """One machine-local file serves every mode until Rowan decides data_dir; risk checks the paper account at
    connect (velocity.risk.account: PAPER needs DU, and a listed DU id must match)."""
    assert load_mode("PAPER", cfg, local(tmp_path, "U0000001")).mode.value == "PAPER"
