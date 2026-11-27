"""`velocity.reporting.redact` (ADR-002 rule 7): free text loses secrets and account numbers, keeps hashes."""

from __future__ import annotations

import hashlib
import importlib.util
import sys
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import quote

import pytest

from velocity.reporting import redact as rd
from velocity.reporting.redact import redact, register_secret, registered

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def _no_leftover_secrets() -> Iterator[None]:
    rd.clear_secrets()
    yield
    rd.clear_secrets()


def test_account_numbers_and_secrets_never_appear() -> None:
    register_secret("tg-bot-123456:ABCdef")
    text = redact("account DU1234567 and U7654321; token tg-bot-123456:ABCdef; key aB3" + "x" * 40)
    assert "1234567" not in text and "7654321" not in text and "ABCdef" not in text
    assert "DU*****67" in text and "U*****21" in text and "[secret]" in text and "[token]" in text


def test_ordinary_text_is_untouched() -> None:
    assert redact("LHX bought 33 at 299.95 on 2026-10-09") == "LHX bought 33 at 299.95 on 2026-10-09"
    long_name = "test_the_study_panel_and_the_engine_share_one_liquidity_floor"
    assert redact(long_name) == long_name


def test_hashes_and_git_commits_survive() -> None:
    """Review S04-P10 M3: config_hash, risk_hash, archive SHA-256 and commits must stay intact."""
    digest = hashlib.sha256(b"velocity").hexdigest()
    commit = hashlib.sha1(b"velocity").hexdigest()
    assert len(digest) == 64 and len(commit) == 40
    for text in (f"config_hash={digest}", f"risk_hash: {digest}", f"commit {commit}", digest, commit,
                 f"sha256={digest.upper()}"):
        assert redact(text) == text


@pytest.mark.parametrize("text, hidden", [
    ("positions_DU1234567.json", "1234567"),
    ("accountU7654321", "7654321"),
    ("U7654321a", "7654321"),
    ("DF9876543-report", "9876543"),
    ("(F1234567)", "1234567"),
])
def test_account_numbers_are_caught_in_awkward_places(text: str, hidden: str) -> None:
    out = redact(text)
    assert hidden not in out and hidden[-2:] in out


def test_the_account_mask_matches_ibkr_check() -> None:
    spec = importlib.util.spec_from_file_location("ibkr_check_for_redact", ROOT / "scripts" / "ibkr_check.py")
    ic = importlib.util.module_from_spec(spec)
    sys.modules["ibkr_check_for_redact"] = ic
    spec.loader.exec_module(ic)
    for account in ("DU1234567", "U7654321", "DF12345", "F123456", "U12345"):
        assert rd.mask_account(account) == ic.mask(account)
        assert redact(account) == ic.mask(account)


@pytest.mark.parametrize("secret", [
    "123456789:AAHdqTcvCH1vGWJxfSeofSAs0K5PALDsaw8",  # Telegram-style bot token, 35-character tail
    "123456789012345678901234",                      # IBKR Flex-style 24-digit token
    "Q7RZ4K2M9XWB1T8N",                              # Alpha Vantage-style 16-character key
    "Zx9_aLq2-Rt7Yb3Vn8Kw4Mc6Pd1Gh5Jf0Ue",           # long random run with separators
])
def test_unregistered_secret_shapes_are_caught(secret: str) -> None:
    out = redact(f"sending with {secret} now")
    assert secret not in out and "[token]" in out


def test_labelled_and_url_values_are_caught() -> None:
    out = redact("GET https://www.alphavantage.co/query?function=X&apikey=demo1234&symbol=LHX "
                 "and flex?t=abcdef123&q=1 and telegram_token=shortish99")
    assert "demo1234" not in out and "abcdef123" not in out and "shortish99" not in out
    assert "symbol=LHX" in out


def test_registered_secrets_redact_even_url_encoded() -> None:
    secret = "p@ss word/with:odd&chars"
    assert registered(secret) == secret
    for text in (secret, quote(secret, safe=""), f"url?x={quote(secret, safe='')}&y=1"):
        out = redact(text)
        assert "odd" not in out and "[secret]" in out


def test_a_registered_token_that_no_shape_rule_matches_still_redacts() -> None:
    plain = "lowercaseonlysecret"
    assert redact(plain) == plain  # no shape rule would catch it
    registered(plain)
    assert redact(f"key in use: {plain}") == "key in use: [secret]"


def test_secrets_do_not_leak_between_tests() -> None:
    assert rd._secrets == set()


def test_an_upper_case_digest_containing_an_account_shape_survives() -> None:
    digest = "AB" + "F1234567" + "C" * 54
    assert redact(f"sha256={digest}") == f"sha256={digest}"


def test_mask_accounts_masks_account_numbers_alone() -> None:
    """S11-P03, the masking task: run ids, frameworks and IBKR listing names keep their form in a record; only an
    account number is masked, exactly as ``redact`` masks it. What ``redact`` would hide as a token or a registered
    secret stays: it is a name or an id, never a secret (secrets never reach a record)."""
    register_secret("lowercaseonlysecret")
    for text in ("20260912T000000Z_LHX_S2601", "Zx9_aLq2-Rt7Yb3Vn8Kw4Mc6Pd1Gh5Jf0Ue", "lowercaseonlysecret",
                 "123456789012345678901234", "AB" + "F1234567" + "C" * 54, "TELIX PHARMACEUTICALS-ADR", ""):
        assert rd.mask_accounts(text) == text
    assert rd.mask_accounts("U1234567 HOLDINGS") == "U*****67 HOLDINGS" == redact("U1234567 HOLDINGS")
    assert rd.mask_accounts("F1234567_LHX_DU123456") == "F*****67_LHX_DU****56"
    for account in ("DU1234567", "U7654321", "DF12345", "F123456", "U12345"):
        assert rd.mask_accounts(f"({account})") == f"({rd.mask_account(account)})"


def test_mask_accounts_leaves_none_where_a_mask_shortens_a_hex_run_that_hid_one() -> None:
    """F123456 ends a 32-character hex run, so it reads as part of a digest; masking U12345 shortens that run, and the
    second account number is masked too, so the ledger's check finds none in the result."""
    text = "U12345" + "abcdef" * 3 + "ab" + "F123456"
    assert rd.account_numbers(text) == ["U12345"]
    out = rd.mask_accounts(text)
    assert out == "U***45" + "abcdef" * 3 + "ab" + "F****56" and rd.account_numbers(out) == []
    assert rd.mask_accounts(out) == out
