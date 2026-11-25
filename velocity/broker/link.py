"""The Gateway link state (S13-P05; ARCHITECTURE §5.1 rule 5, §5.4; ADR-017 rule 9). Pure: nothing here connects.

One `LinkMonitor` per process holds what IBKR's Gateway last said about its link, and gates reads and sends on it:

| State | What happened | Reads | Sends |
|---|---|---|---|
| ``DOWN`` | no socket to the Gateway: never connected, the Gateway shut, restarting, or logged out (the weekly login) | no | no |
| ``LINK_LOST`` | IBKR's 1100: the Gateway is up, its link to IBKR is not (it would queue an order and resubmit it later) | no | no |
| ``RESTART_NEEDED`` | IBKR's 1101: the link is back, the data is lost; handled like a restart (a new session) | no | no |
| ``AWAITING_READ`` | a (re)connect, or IBKR's 1102 (the link back, the data kept): reads only, until a fresh read | yes | no |
| ``CONNECTED`` | a fresh read of open orders came back after the last reconnect | yes | yes |

- **No send of any kind** outside ``CONNECTED``: entries, cancels and protective amends alike (rule 5). Resting stops
  keep protecting at IBKR meanwhile (ADR-017 rule 9).
- **Reads stop too** in ``LINK_LOST`` and ``RESTART_NEEDED``: ib_async would answer from its cached copy, which IBKR
  no longer updates (S13-P04 review P1-1).
- **A fresh read** (`LinkMonitor.fresh_read`) opens sends again: a read of every client's open orders that started
  after the last reconnect and saw no link event while it ran. "Absent" evidence still waits for the settle period
  (`broker.reconnect_settle_seconds`, S13-P08), which runs from ``last_reconnect_at`` (DATA_CONTRACTS §4).
- A 1101 holds until a new session: no later code (a 1100, then a 1102) undoes the restart (fail closed), and no code
  moves the state out of ``DOWN``: only the connection's own checked connect does (`velocity.broker.gateway`).

Times are UTC-aware (ADR-008). The IBKR code meanings are research 10's reading of IBKR's system message page
([T-SYSMSG], read 2026-10-10; not re-read since: docs/research/S13-P05_GATEWAY_FACTS_2026-11-22.md).
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from enum import Enum
from typing import Callable, TypeVar

from velocity.broker.types import utc

LINK_LOST = 1100  # the Gateway lost its link to IBKR
RESTORED_DATA_LOST = 1101  # the link is back; the session's data (market data subscriptions) is lost
RESTORED_DATA_KEPT = 1102  # the link is back; the data is kept
SYSTEM_CODES = frozenset({LINK_LOST, RESTORED_DATA_LOST, RESTORED_DATA_KEPT})

R = TypeVar("R")


class LinkState(str, Enum):
    DOWN = "DOWN"
    LINK_LOST = "LINK_LOST"
    RESTART_NEEDED = "RESTART_NEEDED"
    AWAITING_READ = "AWAITING_READ"
    CONNECTED = "CONNECTED"


READABLE = frozenset({LinkState.AWAITING_READ, LinkState.CONNECTED})


@dataclass(frozen=True)
class LinkStatus:
    """What the connection reports to the executor (ARCHITECTURE §5.1 rule 5; DATA_CONTRACTS §4 ``link``).

    ``since`` is when the state began; ``last_reconnect_at`` the last (re)connect or 1102, from which the settle period
    runs; ``fresh_read_at`` the start of the read that opened sends after it (None until then); ``down_since`` when the
    link last stopped being readable (None while it is readable); ``epoch`` counts link events."""

    state: LinkState
    since: dt.datetime
    last_reconnect_at: dt.datetime | None
    fresh_read_at: dt.datetime | None
    down_since: dt.datetime | None
    epoch: int

    @property
    def readable(self) -> bool:
        return self.state in READABLE

    @property
    def sendable(self) -> bool:
        """The link's permission to send only (ARCHITECTURE §4.2); it does not cancel or end any order working at IBKR."""
        return self.state is LinkState.CONNECTED


class LinkMonitor:
    """The link state machine of one Gateway connection. It starts ``DOWN`` at ``at``, unless built `up`."""

    def __init__(self, at: dt.datetime) -> None:
        at = utc(at, "at")
        self._status = LinkStatus(LinkState.DOWN, at, None, None, at, 0)

    @classmethod
    def up(cls, at: dt.datetime) -> LinkMonitor:
        """A link that connected and had its fresh read at ``at`` (the fake broker's default)."""
        monitor = cls(at)
        monitor.connected(at)
        monitor.fresh_read(lambda: None, at)
        return monitor

    # -- reading the state --------------------------------------------------------------------------------------
    def status(self) -> LinkStatus:
        return self._status

    def readable(self) -> bool:
        return self._status.readable

    def sendable(self) -> bool:
        return self._status.sendable

    # -- events -------------------------------------------------------------------------------------------------
    def _move(self, state: LinkState, at: dt.datetime, *, reconnect: bool = False) -> None:
        at, old = utc(at, "at"), self._status
        readable = state in READABLE
        down_since = None if readable else (old.down_since if not old.readable and old.down_since else at)
        self._status = LinkStatus(state, at, at if reconnect else old.last_reconnect_at,
                                  None if reconnect else old.fresh_read_at, down_since, old.epoch + 1)

    def connected(self, at: dt.datetime) -> None:
        """The connection's own connect passed its checks: reads may start, sends wait for a fresh read."""
        self._move(LinkState.AWAITING_READ, at, reconnect=True)

    def disconnected(self, at: dt.datetime) -> None:
        self._move(LinkState.DOWN, at)

    def system(self, code: int, at: dt.datetime) -> None:
        """One of IBKR's system codes (``errorEvent``); any other code changes nothing. ``DOWN`` stays ``DOWN``, and
        ``RESTART_NEEDED`` stays until a new session (`connected`): a 1100 and then a 1102 never undo a 1101."""
        state = self._status.state
        if code not in SYSTEM_CODES or state in (LinkState.DOWN, LinkState.RESTART_NEEDED):
            return
        if code == LINK_LOST:
            self._move(LinkState.LINK_LOST, at)
        elif code == RESTORED_DATA_LOST:
            self._move(LinkState.RESTART_NEEDED, at)
        else:
            self._move(LinkState.AWAITING_READ, at, reconnect=True)

    def fresh_read(self, read: Callable[[], R], now: dt.datetime | Callable[[], dt.datetime]) -> R:
        """Run ``read`` (every client's open orders) and, if it returned while the link stayed as it was, open sends.

        The read counts from the time taken before it (``now``), which must not be before the last reconnect; a read
        that raises, or during which any link event came, opens nothing. Returns what ``read`` returned."""
        before = self._status
        at = utc(now() if callable(now) else now, "now")
        result = read()
        after = self._status
        if (after.epoch == before.epoch and after.state is LinkState.AWAITING_READ and after.last_reconnect_at
                and at >= after.last_reconnect_at):
            self._status = LinkStatus(LinkState.CONNECTED, at, after.last_reconnect_at, at, None, after.epoch + 1)
        return result
