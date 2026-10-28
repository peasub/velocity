"""The Keychain reader (ADR-002 rule 7): the one way Velocity reads a secret at runtime.

- It asks the macOS Keychain (``security find-generic-password -s <service> -w``) and nothing else: Velocity reads
  no secret from a file or the environment (only board tooling may use the environment).
- Every value it returns is registered with ``velocity.reporting.redact``, so the value is replaced by "[secret]" in
  any log line, message or error text that passes through ``redact``.
- A missing secret is None, never an empty string. Off macOS (CI, the cloud) every secret is missing, so tests and
  DEV never touch the Keychain.
"""

from __future__ import annotations

import subprocess
import sys
from typing import Any, Callable

from velocity.reporting.redact import registered

Runner = Callable[..., Any]


def read_secret(service: str, *, run: Runner = subprocess.run, platform: str = sys.platform) -> str | None:
    """The secret stored under ``service``, registered for redaction; None when it is missing or unreadable."""
    if platform != "darwin":
        return None
    try:
        out = run(["security", "find-generic-password", "-s", service, "-w"],
                  capture_output=True, text=True, timeout=10, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    value = (out.stdout or "").strip() if out.returncode == 0 else ""
    return registered(value) if value else None
