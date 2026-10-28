"""Messages to the operator (D19) and the Keychain reader (ADR-002 rule 7). Fakes only: no network, no Keychain.

The credentials below are made up for the test; real ones live only in the operator's Keychain.
"""

from __future__ import annotations

import datetime as dt
import http.client
import subprocess
import urllib.error
import urllib.parse
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Iterator

import pytest

from velocity.config.keychain import read_secret
from velocity.reporting.notify import TELEGRAM_CHAT, TELEGRAM_TOKEN, NotifyError, TelegramNotifier
from velocity.reporting.redact import clear_secrets, redact
from velocity.research.requests import RequestList, deliver

FAKE_TOKEN = "fake-bot-token-for-tests"
FAKE_CHAT = "fake-chat-for-tests"
UTC = dt.timezone.utc


@pytest.fixture(autouse=True)
def forget_secrets() -> Iterator[None]:
    yield
    clear_secrets()


class Transport:
    def __init__(self, reply: bytes = b'{"ok": true, "result": {}}', error: Exception | None = None) -> None:
        self.reply, self.error = reply, error
        self.calls: list[tuple[str, dict[str, list[str]], float]] = []

    def __call__(self, url: str, body: bytes, timeout: float) -> bytes:
        self.calls.append((url, urllib.parse.parse_qs(body.decode("utf-8")), timeout))
        if self.error is not None:
            raise self.error
        return self.reply


def test_a_message_is_posted_redacted_to_the_bots_send_method() -> None:
    wire = Transport()
    TelegramNotifier(FAKE_TOKEN, FAKE_CHAT, transport=wire).send("PACB please; account DU1234567")
    [(url, form, timeout)] = wire.calls
    assert url == f"https://api.telegram.org/bot{FAKE_TOKEN}/sendMessage" and timeout == 10.0
    assert form["chat_id"] == [FAKE_CHAT] and form["text"] == ["PACB please; account DU*****67"]


@pytest.mark.parametrize("error", [
    urllib.error.URLError("no route"),
    urllib.error.HTTPError(f"https://api.telegram.org/bot{FAKE_TOKEN}/sendMessage", 403, "Forbidden",
                           None, None),  # type: ignore[arg-type]
    TimeoutError("timed out"),
    http.client.IncompleteRead(b"{\"ok\": tr"),  # the reply was cut off: not an OSError
])
def test_a_failed_send_raises_without_the_token(error: Exception) -> None:
    notifier = TelegramNotifier(FAKE_TOKEN, FAKE_CHAT, transport=Transport(error=error))
    with pytest.raises(NotifyError) as caught:
        notifier.send("hello")
    text = f"{caught.value!s} {caught.value!r} {caught.value.args}"
    assert FAKE_TOKEN not in text and FAKE_CHAT not in text
    assert caught.value.__cause__ is None and caught.value.__suppress_context__  # the URL holds the token


@pytest.mark.parametrize("reply", [b'{"ok": false, "description": "chat fake-chat-for-tests not found"}',
                                   b"<html>bad gateway</html>", b"[]"])
def test_a_refused_or_garbled_reply_raises(reply: bytes) -> None:
    with pytest.raises(NotifyError) as caught:
        TelegramNotifier(FAKE_TOKEN, FAKE_CHAT, transport=Transport(reply)).send("hello")
    assert FAKE_CHAT not in str(caught.value)


def test_the_notifier_never_shows_its_credentials() -> None:
    notifier = TelegramNotifier(FAKE_TOKEN, FAKE_CHAT, transport=Transport())
    assert FAKE_TOKEN not in repr(notifier) and FAKE_CHAT not in repr(notifier)
    assert redact(f"token {FAKE_TOKEN} chat {FAKE_CHAT}") == "token [secret] chat [secret]"


def test_credentials_come_from_the_keychain_or_nothing_is_sent() -> None:
    store = {TELEGRAM_TOKEN: FAKE_TOKEN, TELEGRAM_CHAT: FAKE_CHAT}
    assert isinstance(TelegramNotifier.from_keychain(store.get), TelegramNotifier)
    for missing in (TELEGRAM_TOKEN, TELEGRAM_CHAT):
        assert TelegramNotifier.from_keychain({k: v for k, v in store.items() if k != missing}.get) is None
    with pytest.raises(ValueError):
        TelegramNotifier("", FAKE_CHAT)


def test_delivery_through_telegram_marks_only_what_was_sent(tmp_path: Path) -> None:
    at = dt.datetime(2026, 10, 12, 14, tzinfo=UTC)
    asks = RequestList(tmp_path / "requests.jsonl", universe={"PACB"}, clock=lambda: at)
    asks.request_report("PACB", "report is 7 days old")
    down = Transport(error=urllib.error.URLError("offline"))
    assert deliver(asks, TelegramNotifier(FAKE_TOKEN, FAKE_CHAT, transport=down)).sent == ()
    assert len(asks.pending()) == 1
    up = Transport()
    assert len(deliver(asks, TelegramNotifier(FAKE_TOKEN, FAKE_CHAT, transport=up)).sent) == 1
    assert "PACB: report is 7 days old" in up.calls[0][1]["text"][0] and asks.pending() == []
    assert FAKE_TOKEN not in (tmp_path / "requests.jsonl").read_text(encoding="utf-8")


# --------------------------------------------------------------------------- the Keychain reader


def runner(returncode: int = 0, stdout: str = "", error: Exception | None = None) -> Any:
    calls: list[list[str]] = []

    def run(args: list[str], **kwargs: Any) -> Any:
        calls.append(args)
        if error is not None:
            raise error
        return SimpleNamespace(returncode=returncode, stdout=stdout)

    run.calls = calls  # type: ignore[attr-defined]
    return run


def test_off_macos_every_secret_is_missing_and_the_keychain_is_not_asked() -> None:
    run = runner(stdout=FAKE_TOKEN)
    assert read_secret(TELEGRAM_TOKEN, run=run, platform="linux") is None and run.calls == []


def test_a_secret_read_is_registered_for_redaction() -> None:
    run = runner(stdout=FAKE_TOKEN + "\n")
    assert read_secret(TELEGRAM_TOKEN, run=run, platform="darwin") == FAKE_TOKEN
    assert run.calls == [["security", "find-generic-password", "-s", TELEGRAM_TOKEN, "-w"]]
    assert redact(f"oops {FAKE_TOKEN}") == "oops [secret]"


@pytest.mark.parametrize("run", [runner(returncode=44), runner(stdout="  \n"),
                                 runner(error=OSError("no security tool")),
                                 runner(error=subprocess.TimeoutExpired("security", 10))])
def test_a_missing_or_unreadable_secret_is_none_never_empty(run: Any) -> None:
    assert read_secret(TELEGRAM_CHAT, run=run, platform="darwin") is None
