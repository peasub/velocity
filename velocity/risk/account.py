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

**Before every send** (S13-P07 task 4; ARCHITECTURE §3.1 check 1, RK-5): ``account_at_send(mode, snapshot, …)`` takes
the executor's fresh ``BrokerReader.account()`` read and answers None or the refusal. Besides ``account_mismatch``, the
snapshot must be from this connection and fresh: an ``AccountSnapshot``, taken while the link is ``CONNECTED``, at or
after the link's last (re)connect and its fresh read (a read from before a reconnect may name the account another
Gateway served), not after ``now`` and at most ``SEND_READ_MAX_AGE`` before it. ``Risk.check_account`` runs it with
risk's own mode and allow-list, so the executor never holds the list.
"""

from __future__ import annotations

import datetime as dt
import re

from velocity.broker.types import AccountSnapshot
from velocity.orchestrator.types import Reason
from velocity.risk.approval import SIM_MODES
from velocity.risk.limits import LIVE_MODES

ACCOUNT_ID = re.compile(r"(DU|U)\d+")  # the loader's pattern (a test keeps them equal), used with fullmatch
# How old the account read may be at the send it backs (PROPOSED, S13-P07; the ledger's READ_MAX_AGE for the
# open-orders read, velocity.ledger.reads). A safety bound, not a knob: shorter only refuses more, and the executor
# then reads again. §3.1 runs check 1, the read, check 2 and the intent in one pass.
SEND_READ_MAX_AGE = dt.timedelta(minutes=2)
CONNECTED = "CONNECTED"  # velocity.broker.link.LinkState.CONNECTED (risk reads the link's state as text)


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


def _aware(value: object) -> dt.datetime | None:
    return value if isinstance(value, dt.datetime) and value.utcoffset() is not None else None


def account_at_send(mode: str, snapshot: object, allow_list: tuple[str, ...], *, now: dt.datetime,
                    link: object) -> Reason | None:
    """ARCHITECTURE §3.1 check 1, before every ``place()``, ``amend()`` and re-place (RK-5; ADR-002 rule 4): None when
    ``snapshot``, the executor's fresh ``BrokerReader.account()`` read, may back a send in ``mode``; else the refusal.
    ``link`` is the connection's ``LinkStatus`` now (``velocity.broker.link``), read as text: ``state`` must be
    ``CONNECTED``, and the snapshot taken at or after ``last_reconnect_at`` and ``fresh_read_at`` (from this
    connection). ``now`` is the executor's wall clock (``RealClock.wall``). Any doubt refuses (fail closed); no reason
    text holds the account id (ADR-002 rule 7)."""
    if type(snapshot) is not AccountSnapshot:
        return Reason("ACCOUNT_UNREADABLE", "no account read to check: a send needs a fresh BrokerReader.account() "
                                            "read (ARCHITECTURE §3.1 check 1)")
    now_utc = _aware(now)
    if now_utc is None:
        raise ValueError("now is a timezone-aware datetime (ADR-008)")
    state = getattr(getattr(link, "state", None), "value", getattr(link, "state", None))
    reconnect, fresh = _aware(getattr(link, "last_reconnect_at", None)), _aware(getattr(link, "fresh_read_at", None))
    if state != CONNECTED or reconnect is None or fresh is None:
        return Reason("ACCOUNT_LINK_NOT_CONNECTED", f"the link is {state or 'unknown'}, not CONNECTED after a fresh read: "
                                                    "nothing is sent (ARCHITECTURE §5.1 rule 5, §3.1 check 1)")
    if snapshot.as_of < max(reconnect, fresh):
        return Reason("ACCOUNT_READ_BEFORE_RECONNECT", "the account was read before the link's last reconnect or its "
                                                       "fresh read: it is not from this connection (§3.1 check 1)")
    if snapshot.as_of > now_utc or now_utc - snapshot.as_of > SEND_READ_MAX_AGE:
        return Reason("ACCOUNT_READ_STALE", f"the account read is from {snapshot.as_of.isoformat()}, not within "
                                            f"{int(SEND_READ_MAX_AGE.total_seconds())} s before the send at "
                                            f"{now_utc.isoformat()}: read it again (§3.1 check 1)")
    return account_mismatch(mode, snapshot.account_id, allow_list)
