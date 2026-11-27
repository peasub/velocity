"""One redaction rule for free text: log lines, Telegram messages and error text (ADR-002 rule 7, master prompt §32).

Scope: `redact` is for **free text only**. Structured ledger records never hold a secret: they are built from typed
fields, with account ids masked at the source, and they are **not** passed through `redact`. Their SHA-256 hashes
(`config_hash`, `risk_hash`, archive hashes) and git commits must stay intact, so this module never erases a plain
hex digest.

What is replaced:
- **Registered secret values** (and their URL-encoded forms) become "[secret]". The Keychain reader is the only way
  to read a secret, and it passes every value it returns through `registered()` (or `register_secret()`), so the
  shape rules below are only a backstop.
- **Clearly secret-shaped tokens** become "[token]": a Telegram bot token (`<digits>:<30+ chars>`), a run of 20 or
  more digits (IBKR Flex-style), a value labelled `token=`, `apikey=`, `api_key=`, `secret=`, `password=` or a
  URL's `t=`, a 16-character upper-case key mixing letters and digits (Alpha Vantage-style), and a long random run
  (a 20+ character segment that mixes upper case, lower case and digits). A lower-case hex digest has no upper
  case, so hashes and commits survive.
- **IBKR account numbers** (paper "DU…", live "U…", "DF…"/"F…" with 5 or more digits) are masked to the last
  2 digits exactly as `scripts/ibkr_check.mask` shows them ("DU1234567" -> "DU*****67"). They are caught after `_`
  and when glued to letters on either side; only a digit right before the prefix, or lying inside a 32+ character
  hex run (an upper-case digest), stops a match. ``account_numbers`` finds them by the same rule: the ledger refuses
  any record that holds one, so one detector serves free text and records (Juno's S11-P07 review, must-fix 4).

``mask_accounts`` masks the account numbers alone, by the same rule, and leaves every other character as it is. It is
for report and listing text that a record keeps as a name or an id (a run id, a framework, an IBKR listing name), whose
form must stay: ``redact`` would also turn a long random-looking run into "[token]" (S11-P03, the masking task; Juno's
S11-P03 round 4, R4-4).
"""

from __future__ import annotations

import re
from urllib.parse import quote, quote_plus

_TELEGRAM = re.compile(r"(?<![0-9])\d{6,12}:[A-Za-z0-9_\-]{30,}")
_LONG_DIGITS = re.compile(r"(?<![0-9])\d{20,}(?![0-9])")
_LABELLED = re.compile(r"(?i)((?<![A-Za-z])(?:api[_\-]?key|access[_\-]?key|token|secret|password|passwd)"
                       r"\s*[=:]\s*|[?&]t=)(?!\[)([^\s&\"',;]{6,})")
_AV_KEY = re.compile(r"(?<![A-Za-z0-9])(?=[A-Z0-9]*\d[A-Z0-9]*\d)(?=[A-Z0-9]*[A-Z][A-Z0-9]*[A-Z])[A-Z0-9]{16}"
                     r"(?![A-Za-z0-9])")
_RUN = re.compile(r"[A-Za-z0-9_\-]{20,}")
_SEGMENT = re.compile(r"[A-Za-z0-9]{20,}")
_ACCOUNT = re.compile(r"(?<![0-9])(DU|DF|U|F)(\d{5,})(?![0-9])")
ACCOUNT_PATTERN = _ACCOUNT  # public: the ledger names it (velocity.ledger.log.ACCOUNT_IN_CLEAR)
_HEX_RUN = re.compile(r"[0-9A-Fa-f]{32,}")
_secrets: set[str] = set()


def mask_account(account: str) -> str:
    """'DU1234567' -> 'DU*****67'; the same rule as `scripts/ibkr_check.mask` (a test keeps them equal)."""
    if len(account) <= 4:
        return "*" * len(account)
    head = 2 if account[:2].isalpha() else 1
    return account[:head] + "*" * (len(account) - head - 2) + account[-2:]


def register_secret(value: str) -> None:
    """Remember a secret, and its URL-encoded forms, so it is never printed, even inside other text."""
    value = (value or "").strip()
    if len(value) >= 6:
        _secrets.update({value, quote(value, safe=""), quote_plus(value)})


def registered(value: str) -> str:
    """Register a secret and hand it back: the Keychain reader returns `registered(<value read>)` for every read."""
    register_secret(value)
    return value


def clear_secrets() -> None:
    """Forget every registered secret (tests only; a running process never calls this)."""
    _secrets.clear()


def _accounts(text: str) -> list[re.Match[str]]:
    found = list(_ACCOUNT.finditer(text))
    if not found:  # the common case: no candidate, so no hex scan (the ledger checks every key and value)
        return []
    hex_spans = [m.span() for m in _HEX_RUN.finditer(text)]  # an upper-case hex digest is a hash, not an account
    return [m for m in found if not any(a <= m.start() and m.end() <= b for a, b in hex_spans)]


def account_numbers(text: str) -> list[str]:
    """The IBKR account numbers in clear in ``text``, by the rule ``redact`` masks them with (see the module doc)."""
    return [m.group(0) for m in _accounts(text)]


def mask_accounts(text: str) -> str:
    """``text`` with each IBKR account number in clear masked ("F1234567 Holdings" -> "F*****67 Holdings"), found by
    ``account_numbers``' rule, and nothing else changed (see the module doc). ``account_numbers`` finds none in the
    result: it masks again while it finds one, since a mask can shorten a hex run that hid another (each mask hides
    digits, so it ends)."""
    found = _accounts(text)
    while found:
        pieces, end = [], 0
        for m in found:
            pieces += [text[end:m.start()], mask_account(m.group(1) + m.group(2))]
            end = m.end()
        text = "".join(pieces) + text[end:]
        found = _accounts(text)
    return text


def _is_random(run: re.Match[str]) -> str:
    for seg in _SEGMENT.findall(run.group(0)):
        if any(c.isupper() for c in seg) and any(c.islower() for c in seg) and any(c.isdigit() for c in seg):
            return "[token]"
    return run.group(0)


def redact(text: object) -> str:
    """Free text with registered secrets, secret-shaped tokens and account numbers hidden (see the module doc)."""
    out = str(text)
    for secret in sorted(_secrets, key=len, reverse=True):
        out = out.replace(secret, "[secret]")
    out = _TELEGRAM.sub("[token]", out)
    out = _LABELLED.sub(lambda m: m.group(1) + "[token]", out)
    out = _LONG_DIGITS.sub("[token]", out)
    out = _AV_KEY.sub("[token]", out)
    out = _RUN.sub(_is_random, out)
    return mask_accounts(out)
