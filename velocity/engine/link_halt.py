"""The ``CONNECTION_LOST`` halt (S13-P07 task 9; ARCHITECTURE §3.2; ADR-017 rule 9, which the operator approved; EX-4;
Juno's S13-P05 review P2-2 and its round 2).

``LinkHalt`` watches the Gateway link (``velocity.broker.link.LinkStatus``) for the live executor, which holds both
the link and risk's halt book (S13-P08 wires it to the connection's monitor, risk and its own ``cancel``):

- **It trips once per outage.** When the link stops being readable after it was connected in this process, it trips
  ``CONNECTION_LOST`` (CANCEL_PENDING_ENTRIES on the whole account) in risk's halt book, unless one that is not
  released is already there: a flap before the reconciliation, or a process restarted on a persisted halt, adds none.
  The halt names the outage by ``down_since``, as the Gateway-down alert does (``velocity.reporting.login``). An
  outage that began and ended between two ``observe`` calls (a 1100 and its 1102 seconds apart) shows only as a new
  ``last_reconnect_at``: it trips the halt then, named by that reconnect, so no outage goes unseen. A link that never
  connected in this process trips nothing: the start sequence (S14-P07) holds entries until its own reconciliation is
  clean. Nothing is sent meanwhile: the link state stops every send (``velocity.broker.link``), and resting stops keep
  protecting at IBKR.
- **It cancels the pending entries once connected again.** At each ``observe`` with the link ``CONNECTED`` (after its
  fresh read), every working **entry** order that a ``CONNECTION_LOST`` halt binding the decision session in progress
  cancels (``Risk.cancels``, from risk's own fresh exposure: every client's open orders and the ledger's intents not
  terminal, ``UNKNOWN`` included) goes to ``cancel``, the executor's (True only when a request left), once per order
  and halt; one whose request did not leave is tried at the next ``observe``. Never a protective stop (RK-4) and never
  an exit: ``HaltCancel`` names an entry here, and protective stops stay allowed throughout (risk's confirm of a stop
  reads no halt, ARCHITECTURE §3.1).
- **It ends only through the reconciliation after the link is back** (``reconciled``): a ``reconciliation`` record
  (DATA_CONTRACTS §3) whose trigger is ``RECONNECT``, S14-P07's re-run after every reconnect, or ``STARTUP``, a new
  process's first connect (PROPOSED: the same reconciliation, so a halt a stopped process left behind can end), with
  result ``CLEAN``, taken with the link ``CONNECTED`` after its fresh read and after the halt was set, releases every
  such halt by ``reconciliation`` (``Row.released_by``): the halt book refuses any other release of it. As every
  release, it still binds the decision session in progress (a halt only tightens during a session, ARCHITECTURE
  §3.2), so the entries decided in that session are not sent, and its cancels go on until that session ends.

It reads no clock: every time is given (the wall time, ``RealClock.wall``), UTC-aware (ADR-008). It sends nothing
itself: a cancel goes through the executor's ``cancel``, and only for an entry.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping

from velocity.broker.link import LinkStatus
from velocity.data.bars import as_utc
from velocity.risk.engine import Risk
from velocity.risk.halts import TABLE, Halt, HaltCancel, Release, Trigger

LOST = Trigger.CONNECTION_LOST
RELEASER = TABLE[LOST].released_by  # "reconciliation": the only release the halt book takes for it
ENDS_IT = ("RECONNECT", "STARTUP")  # the reconciliation triggers that end it (DATA_CONTRACTS §3 ``reconciliation``)
CLEAN = "CLEAN"


@dataclass
class LinkHalt:
    """The link watch of one connected process (see the module text). ``cancel`` is the executor's cancel of one
    working order the halts cancel: True only when a request left."""

    risk: Risk
    cancel: Callable[[HaltCancel], bool]
    _sent: set[tuple[str, str]] = field(default_factory=set)  # (halt id, order id): a cancel request left
    _seen: dt.datetime | None = None  # the last reconnect this watch has seen, its outage accounted for

    def open_halts(self) -> tuple[Halt, ...]:
        """The ``CONNECTION_LOST`` halts in risk's book, read fresh, that no release has ended yet."""
        self.risk.halt_state()  # a fresh read of the halt file (and its record in the ledger)
        released = {r.halt_id for r in self.risk.halts.releases()}
        return tuple(h for h in self.risk.halts.halts() if h.trigger is LOST and h.halt_id not in released)

    def observe(self, status: LinkStatus, at: dt.datetime) -> tuple[HaltCancel, ...]:
        """Act on the link's state at ``at`` (the wall time): trip the halt once per outage while the link is not
        readable; cancel the halt's working entries once it is ``CONNECTED``. Returns the cancels sent now."""
        at = as_utc(at, "at")
        reconnect, seen = status.last_reconnect_at, self._seen
        self._seen = reconnect
        if not status.readable:
            if reconnect is not None and not self.open_halts():
                self._trip(f"the Gateway link stopped being readable at {(status.down_since or at).isoformat()} "
                           f"({status.state.value})", at)
            return ()
        if seen is not None and reconnect is not None and reconnect != seen and not self.open_halts():
            self._trip(f"the Gateway link was lost and came back between {seen.isoformat()} and "  # between observes
                       f"{reconnect.isoformat()}, unseen while it was down", at)
        if not status.sendable:  # reads only, until the fresh read: no cancel yet (ARCHITECTURE §5.1 rule 5)
            return ()
        if not any(h.trigger is LOST for h in self.risk.halt_state().halts):  # none binds: no broker read
            return ()
        sent: list[HaltCancel] = []
        for c in self.risk.cancels():
            keys = {(h.halt_id, c.order_id) for h in c.halts if h.trigger is LOST}
            if c.leg != "entry" or not keys or keys <= self._sent:
                continue
            if self.cancel(c):
                self._sent |= keys
                sent.append(c)
        return tuple(sent)

    def _trip(self, what: str, at: dt.datetime) -> None:
        self.risk.halts.trip(LOST, at=at, text=(
            f"{what}: nothing is sent until it is CONNECTED again; working entries are cancelled then, and the halt "
            "ends only through the reconciliation after it (ADR-017 rule 9)"))

    def reconciled(self, reconciliation: Mapping[str, Any], *, status: LinkStatus,
                   at: dt.datetime) -> tuple[Release, ...]:
        """End the open ``CONNECTION_LOST`` halts through ``reconciliation`` (see the module text), recorded at ``at``.
        Returns the releases, none when the reconciliation does not end them (a MISMATCH, another trigger, or one
        taken before the link's fresh read or a halt's start). ValueError for a record that names no id or time."""
        at = as_utc(at, "at")
        rid, as_of = reconciliation.get("reconciliation_id"), reconciliation.get("as_of")
        if not isinstance(rid, str) or not rid or not isinstance(as_of, dt.datetime) \
                or as_of.utcoffset() != dt.timedelta(0):
            raise ValueError("a reconciliation names its reconciliation_id and its as_of, a UTC datetime")
        trigger = reconciliation.get("trigger")
        if trigger not in ENDS_IT or reconciliation.get("result") != CLEAN or not status.sendable \
                or status.fresh_read_at is None or not status.fresh_read_at <= as_of <= at:
            return ()
        self._seen = status.last_reconnect_at  # this reconnect's outage is the one being ended
        words = f"reconciliation {rid} ({trigger}, {CLEAN}, as of {as_of.isoformat()})"
        return tuple(self.risk.halts.release(h.halt_id, by=RELEASER, words=words, at=at)  # type: ignore[arg-type]
                     for h in self.open_halts() if h.set_at <= as_of)
