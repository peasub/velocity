from velocity.reporting.redact import redact, register_secret


def test_account_numbers_and_secrets_never_appear() -> None:
    register_secret("tg-bot-123456:ABCdef")
    text = redact("account DU1234567 and U7654321; token tg-bot-123456:ABCdef; key " + "a" * 40)
    assert "1234567" not in text and "7654321" not in text and "ABCdef" not in text
    assert "DU****567" in text and "U****321" in text and "[secret]" in text and "[token]" in text


def test_ordinary_text_is_untouched() -> None:
    assert redact("LHX bought 33 at 299.95 on 2026-10-09") == "LHX bought 33 at 299.95 on 2026-10-09"
