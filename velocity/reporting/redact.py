"""One redaction rule for every log line, message, ledger record and error text (ADR-002, master prompt §32).

- **IBKR account numbers** (paper "DU…", live "U…", advisor "F…" with 5 or more digits) are masked to the
  last 3 digits, as `scripts/ibkr_check.mask` shows them.
- **Known secret values**, registered at startup from the Keychain, are replaced by "[secret]".
- **Token-shaped strings** (long hex or base64 runs) are replaced by "[token]".
"""

from __future__ import annotations

import re

_ACCOUNT = re.compile(r"\b(D?U|DF|F)(\d{2,})(\d{3})\b")
_TOKEN = re.compile(r"\b[A-Fa-f0-9]{32,}\b|\b[A-Za-z0-9_\-]{40,}\b")
_secrets: set[str] = set()


def register_secret(value: str) -> None:
    """Remember a secret so it is never printed, even inside other text."""
    if value and len(value) >= 6:
        _secrets.add(value)


def redact(text: object) -> str:
    out = str(text)
    for secret in sorted(_secrets, key=len, reverse=True):
        out = out.replace(secret, "[secret]")
    out = _ACCOUNT.sub(lambda m: f"{m.group(1)}{'*' * len(m.group(2))}{m.group(3)}", out)
    return _TOKEN.sub("[token]", out)
