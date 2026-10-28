"""The account and mode guard (S12-P02; RK-5, ADR-002 rule 4, ARCHITECTURE §2.1 and §3.1 check 1).

``account_mismatch(mode, account_id, allow_list)`` answers None when the connected account may be used in ``mode``,
else the veto reason. Risk runs it for every review, from a fresh read, and the startup agreement check (S13 wiring)
runs the same function after reconciliation:
- DEV and BACKTEST never have an account: any account is a mismatch.
- PAPER needs a paper account (``DU…``). When its allow-list (``paper_allow_list``, the only list the loader hands
  PAPER) names accounts, it must be one of them (Rowan's rule 2, Juno's S12-P01 review round 2, S2;
  ``docs/CONFIG_SCHEMA.md``).
- LIVE_READ_ONLY and LIVE need a live account (``U…``) that is on their allow-list (``live_allow_list``), compared
  exactly on the full id; an empty list matches nothing.
- Any other prefix (``DF``, ``F``, …) or shape is unknown and refuses, as ``scripts/ibkr_check.account_kind`` does.

Reason texts never hold the id (ADR-002 rule 7).
"""

from __future__ import annotations

import re

from velocity.orchestrator.types import Reason
from velocity.risk.approval import SIM_MODES
from velocity.risk.limits import LIVE_MODES

ACCOUNT_ID = re.compile(r"(DU|U)\d+")  # the loader's pattern (a test keeps them equal), used with fullmatch


def account_kind(account_id: object) -> str | None:
    """PAPER for ``DU…``, LIVE for ``U…``, None for anything else (unknown fails closed)."""
    if not isinstance(account_id, str) or not ACCOUNT_ID.fullmatch(account_id):
        return None
    return "PAPER" if account_id.startswith("DU") else "LIVE"


def account_mismatch(mode: str, account_id: object, allow_list: tuple[str, ...]) -> Reason | None:
    if mode in SIM_MODES:
        if account_id is None:
            return None
        return Reason("ACCOUNT_IN_SIM_MODE", f"{mode} never trades an account, yet one is connected")
    kind = account_kind(account_id)
    if kind is None:
        return Reason("ACCOUNT_UNKNOWN", "the connected account id is missing or of an unknown kind (RK-5)")
    if mode == "PAPER":
        if kind != "PAPER":
            return Reason("ACCOUNT_MODE_MISMATCH", "PAPER needs a paper (DU) account; a live account is connected (RK-5)")
        paper = [a for a in allow_list if account_kind(a) == "PAPER"]
        if paper and account_id not in paper:
            return Reason("ACCOUNT_NOT_ALLOWED", "the connected paper account is not on the allow-list (ADR-002 rule 4)")
        return None
    if mode in LIVE_MODES:
        if kind != "LIVE":
            return Reason("ACCOUNT_MODE_MISMATCH", f"{mode} needs a live (U) account; a paper account is connected (RK-5)")
        if account_id not in allow_list:
            return Reason("ACCOUNT_NOT_ALLOWED", f"the connected live account is not on the allow-list for {mode} "
                                                 "(ADR-002 rule 4)")
        return None
    return Reason("MODE_UNKNOWN", f"unknown mode {mode!r}: fail closed (SC-8)")
