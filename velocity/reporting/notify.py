"""Messages to the operator (D19: "telegram works for me", operator, 2026-10-11). Telemetry only: a message never
changes decision state (ARCHITECTURE §1).

- ``Notifier`` is the interface: ``send(text)`` returns when the message was accepted and raises ``NotifyError``
  when it was not, so a caller marks something delivered only after a send returned.
- ``TelegramNotifier`` sends through the Telegram Bot API (``sendMessage``). The bot token and the chat id come
  only from the macOS Keychain at runtime (``velocity-telegram-token``, ``velocity-telegram-chat``; ADR-002 rule 7),
  never from a file, the environment or an argument written in the repo. Both are registered for redaction, every
  message passes through ``redact`` before it leaves (ADR-002 rule 7), and no error or ``repr`` carries the token
  or the request URL, which holds it.
- Tests use a fake transport or a fake notifier: no network.
"""

from __future__ import annotations

import http.client
import json
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Callable, Protocol

from velocity.reporting.redact import redact, registered

TELEGRAM_API = "https://api.telegram.org"
TELEGRAM_TOKEN = "velocity-telegram-token"  # Keychain service names (velocity.config.loader.SAFETY_SECRETS)
TELEGRAM_CHAT = "velocity-telegram-chat"
TELEGRAM_MAX_CHARS = 4096
TIMEOUT_SECONDS = 10.0

Transport = Callable[[str, bytes, float], bytes]  # (url, form body, timeout) -> response body


class NotifyError(RuntimeError):
    """The message was not accepted; nothing may be marked delivered. Its text never holds a secret."""


class Notifier(Protocol):
    channel: str

    def send(self, text: str) -> None: ...


def _post(url: str, body: bytes, timeout: float) -> bytes:
    import ssl
    ctx = ssl.create_default_context(cafile="/etc/ssl/cert.pem") if Path("/etc/ssl/cert.pem").exists() else None
    request = urllib.request.Request(url, data=body, method="POST",
                                     headers={"Content-Type": "application/x-www-form-urlencoded"})
    with urllib.request.urlopen(request, timeout=timeout, context=ctx) as response:
        return response.read()


class TelegramNotifier:
    channel = "telegram"

    def __init__(self, token: str, chat_id: str, *, transport: Transport = _post,
                 timeout: float = TIMEOUT_SECONDS) -> None:
        if not token or not chat_id:
            raise ValueError("Telegram needs a bot token and a chat id from the Keychain")
        self._token = registered(token)
        self._chat_id = registered(chat_id)
        self._transport = transport
        self._timeout = timeout

    def __repr__(self) -> str:
        return "TelegramNotifier(token=[secret], chat_id=[secret])"

    @classmethod
    def from_keychain(cls, read: Callable[[str], str | None] | None = None) -> "TelegramNotifier | None":
        """The notifier, or None when either Keychain item is missing (the caller then delivers nothing)."""
        if read is None:
            from velocity.config.keychain import read_secret
            read = read_secret
        token, chat_id = read(TELEGRAM_TOKEN), read(TELEGRAM_CHAT)
        return cls(token, chat_id) if token and chat_id else None

    def send(self, text: str) -> None:
        body = urllib.parse.urlencode({"chat_id": self._chat_id,
                                       "text": redact(text)[:TELEGRAM_MAX_CHARS]}).encode("utf-8")
        try:
            reply = json.loads(self._transport(f"{TELEGRAM_API}/bot{self._token}/sendMessage", body, self._timeout))
        except (OSError, ValueError, http.client.HTTPException) as exc:
            # OSError: URLError, HTTPError, timeouts; HTTPException: a cut-off reply; ValueError: a reply not JSON
            raise NotifyError(f"Telegram did not take the message ({type(exc).__name__})") from None
        if not isinstance(reply, dict) or reply.get("ok") is not True:
            said = reply.get("description") if isinstance(reply, dict) else None
            raise NotifyError(redact(f"Telegram refused the message: {str(said or 'no reason given')[:200]}"))
