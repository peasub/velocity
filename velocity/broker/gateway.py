"""The one Gateway connection of a PAPER, LIVE_READ_ONLY or LIVE process (S13-P05; ADR-017 rules 1, 7 and 9, ADR-014
rules 3 and 4, ADR-002 rule 4; ARCHITECTURE §2.1, §5.1 rule 5, §5.4).

- **The right Gateway for the mode, or no start** (`spec_for`, `GatewayConnection.connect`): the settings must be the
  ones ``load()`` returned; PAPER reaches only port 4002 and a paper (``DU…``) account, LIVE_READ_ONLY and LIVE only
  port 4001 and a live (``U…``) account, always on a loopback address and under the mode's one ``broker.client_id``
  (paper 21, live 31; never 0 or 17). After the socket opens, the client must show that host, port and client id and
  exactly one account of the mode's kind; anything else disconnects and raises `GatewayRefused`, so the process
  stops. Paper and live are separate Gateways, ports and mode files that must all agree: going live is never one
  switch. Whether the live account is on ``live_allow_list`` is risk's check (ADR-002 rule 4: the startup agreement
  check after reconciliation, and §3.1 check 1 before every send), since only risk holds the list (rule 3).
- **One connection owner per process** (ADR-014 rule 4): one `GatewayConnection` at a time, holding the one ib_async
  ``IB``. Its `Broker` is built once and kept across reconnects (one writer per client, S13-P04 review P3-4), and
  the daily bar refresh reads through `GatewayConnection.history`, never a connection of its own.
- **Link state** (`velocity.broker.link`): IBKR's 1100, 1101 and 1102 and the socket's end move the state; the reader
  reads only while the link is readable and the writer sends only while it is ``CONNECTED`` (rule 5). The link
  reads down when the client is no longer on this Gateway (another host, port or client id) or its socket is gone,
  whatever the last event said (S13-P04's note: the reader cannot see such a reconnect itself). `status()` is what
  the executor records (``open_orders_read.link``: the state and ``last_reconnect_at``).
- **Reconnects** (`ensure`): a ``DOWN`` link is retried at most every `RETRY_SECONDS`; a 1101 starts a new session
  (disconnect, then connect: handled like a restart); a 1100 is left to the Gateway, which restores its own link
  (1102). After any reconnect or 1102, `fresh_read` (every client's open orders) opens sends again.
- **No order here:** nothing in this module places, changes or cancels an order. ``readonly=True`` is passed to
  ib_async in every mode: in ib_async 2.1.0 it only skips the startup download of this client's open and completed
  orders (``IB.connectAsync``; PROVEN in its source), so the one order sync is the fresh read of every client's open
  orders that sends wait for. It guards nothing: the guards are the wiring (no writer in LIVE_READ_ONLY) and IBKR's
  Read-Only API switch on the live Gateway (ADR-016 rule 2, ADR-017 rule 2).
- ib_async is imported lazily, by `velocity.broker.ibkr._api` only (ADR-015 rule 4a); tests inject a fake client.
- Every error text passes through `velocity.reporting.redact` and never names an account (ADR-002 rule 7).
"""

from __future__ import annotations

import datetime as dt
import weakref
from dataclasses import dataclass
from typing import Any, Callable

from velocity.broker.ibkr import WRITER_MODES, _api
from velocity.broker.link import SYSTEM_CODES, LinkMonitor, LinkState, LinkStatus
from velocity.broker.types import BrokerOrder, account_kind, client_id_ok, utc
from velocity.broker.wiring import Broker, BrokerWiringError, broker_for
from velocity.config.loader import PORTS, Mode, Settings, is_loaded, is_loopback
from velocity.reporting.redact import redact

KINDS = {Mode.PAPER: "PAPER", Mode.LIVE_READ_ONLY: "LIVE", Mode.LIVE: "LIVE"}  # the account kind each mode serves
SHAPES = {"PAPER": "DU…", "LIVE": "U…"}
CONNECT_TIMEOUT_SECONDS = 10.0  # INFERRED: ib_async's default is 4 s; the Gateway's first sync can take longer
REQUEST_TIMEOUT_SECONDS = 30.0  # ib_async's RequestTimeout: 0 would wait for ever, so a read never hangs (INFERRED)
RETRY_SECONDS = 60.0  # a DOWN link is tried again at most once a minute (the Gateway restarts nightly; V13-03)


class GatewayRefused(RuntimeError):
    """The Gateway or its account does not match the mode: the process must not start, or stops (ADR-002 rule 4)."""


@dataclass(frozen=True)
class GatewaySpec:
    """Where a mode's process connects: from its loaded settings only (`spec_for`)."""

    mode: Mode
    host: str
    port: int
    client_id: int

    @property
    def account_kind(self) -> str:
        return KINDS[self.mode]


def spec_for(settings: Settings) -> GatewaySpec:
    """The Gateway of ``settings``' mode, checked again here (the loader checked it first): any doubt refuses."""
    if type(settings) is not Settings or type(settings.mode) is not Mode or not is_loaded(settings):
        raise GatewayRefused("a Gateway connection is built only from the Settings load() returned, unchanged "
                             "(SC-8, ADR-002 rule 4)")
    mode = settings.mode
    if mode not in KINDS:
        raise GatewayRefused(f"{mode.value} never connects to IBKR (ARCHITECTURE §2.1)")
    host, port = settings.get("broker", "host"), settings.get("broker", "port")
    client_id = settings.get("broker", "client_id")
    if port != PORTS[mode]:
        raise GatewayRefused(f"{mode.value} connects only to port {PORTS[mode]} (ADR-002 rule 4)")
    if not is_loopback(host):
        raise GatewayRefused(f"{mode.value} reaches only a Gateway on its own machine: broker.host must be a loopback "
                             "address (ADR-014 rule 3, ADR-017 rule 1)")
    if not client_id_ok(client_id):
        raise GatewayRefused("broker.client_id must be 1-999 and never 17 (ADR-017 rule 7)")
    return GatewaySpec(mode, host, port, client_id)


# The live connection of this process (ADR-014 rule 4): a second one is refused while the first is open.
_OWNER: list[weakref.ref[GatewayConnection]] = []


def _owner() -> GatewayConnection | None:
    found = _OWNER[0]() if _OWNER else None
    return found if found is not None and not found.closed else None


class HistoryClient:
    """``reqHistoricalData`` over the process's connection and nothing else (ADR-014 rule 4), for
    `velocity.data.sources.ibkr_history.fetch`. It reads only while the link is readable: otherwise ConnectionError."""

    __slots__ = ("_call", "_status")

    def __init__(self, call: Callable[..., Any], status: Callable[[], LinkStatus]) -> None:
        object.__setattr__(self, "_call", call)
        object.__setattr__(self, "_status", status)

    def __setattr__(self, name: str, value: Any) -> None:
        raise AttributeError("the history client cannot be changed")

    def reqHistoricalData(self, *args: Any, **kw: Any) -> Any:
        """IBKR's bars, only from a request that started and ended on a readable link with no link event between
        (ib_async may hand back a partial or empty list after an 1100): otherwise ConnectionError, never a batch."""
        before = self._status()
        if not before.readable:
            raise ConnectionError("no link to IBKR: no history is read from a stale session")
        bars = self._call(*args, **kw)
        after = self._status()
        if not after.readable or after.epoch != before.epoch:
            raise ConnectionError("the IBKR link changed during the history request: its answer is not kept")
        return bars


class GatewayConnection:
    """The process's one connection to its mode's IB Gateway. See the module text.

    ``now`` is the wall clock (UTC-aware). ``api`` is ib_async (imported lazily when None) or a test double with
    ``IB``, ``Contract`` and ``Order``; ``ib`` is a client to use instead of ``api.IB()`` (tests)."""

    def __init__(self, settings: Settings, *, now: Callable[[], dt.datetime], api: Any = None, ib: Any = None) -> None:
        self.spec = spec_for(settings)
        if _owner() is not None:
            raise GatewayRefused("this process already has its Gateway connection: one connection owner per process "
                                 "(ADR-014 rule 4)")
        self._settings = settings
        self.now = lambda: utc(now(), "now")
        self.api = api if api is not None else _api()
        self.ib = ib if ib is not None else self.api.IB()
        self.ib.RequestTimeout = REQUEST_TIMEOUT_SECONDS
        self.ib.RaiseRequestErrors = True  # a failed request raises, never answers empty (ib_async's default is False)
        self._link = LinkMonitor(self.now())
        self._broker: Broker | None = None
        self._session_start: Callable[[], dt.datetime] | None = None
        self._connecting: list[int] | None = None  # system codes that came while a connect was running
        self._last_attempt: dt.datetime | None = None
        self.last_error: str | None = None
        self.closed = False
        self.ib.errorEvent += self._on_error
        self.ib.disconnectedEvent += self._on_disconnected
        _OWNER[:] = [weakref.ref(self)]

    # -- the link -----------------------------------------------------------------------------------------------
    def _on_gateway(self) -> bool:
        """The client's socket is up and on this mode's Gateway, under its client id."""
        session = getattr(self.ib, "client", None)
        where = (getattr(session, "host", None), getattr(session, "port", None), getattr(session, "clientId", None))
        return where == (self.spec.host, self.spec.port, self.spec.client_id) and bool(self.ib.isConnected())

    def _settle(self) -> None:
        """A link the monitor does not read as ``DOWN``, while the client is gone or elsewhere, is down from now
        (sticky): so a socket that ends during an 1100 or a 1101 with no event is still seen, and reconnected."""
        if self._link.status().state is not LinkState.DOWN:
            try:
                here = self._on_gateway()
            except Exception:
                here = False
            if not here:
                self._link.disconnected(self._at())

    def status(self) -> LinkStatus:
        self._settle()
        return self._link.status()

    def readable(self) -> bool:
        """The reader's link state: reads only while the Gateway is linked to IBKR (not 1100 or 1101) and the client is
        on this Gateway. A check that raises is a broken link."""
        try:
            return self.status().readable
        except Exception:
            return False

    def sendable(self) -> bool:
        """The writer's send gate: ``CONNECTED`` only (ARCHITECTURE §5.1 rule 5). The link's permission only (§4.2): it cancels nothing already working at IBKR."""
        try:
            return self.status().sendable
        except Exception:
            return False

    def _at(self) -> dt.datetime:
        """Now, or the link's last known time when the clock itself fails: a move to ``DOWN`` is never lost to it."""
        try:
            return self.now()
        except Exception:
            return self._link.status().since

    def _on_error(self, req_id: Any, code: Any, text: Any = "", contract: Any = None) -> None:
        """ib_async's ``errorEvent`` (reqId, errorCode, errorString, contract): only IBKR's system codes count."""
        try:
            number = int(code)
        except (TypeError, ValueError):
            return
        if number not in SYSTEM_CODES:
            return
        if self._connecting is not None:
            self._connecting.append(number)  # applied once the connect has passed its checks
            return
        try:
            self._link.system(number, self.now())
        except Exception:  # a code that cannot be stamped is never ignored: down (fail closed)
            self._link.disconnected(self._at())

    def _on_disconnected(self) -> None:
        self._link.disconnected(self._at())

    # -- connecting ---------------------------------------------------------------------------------------------
    def _check_session(self) -> None:
        if not self.ib.isConnected():  # the socket closed during the first sync: down, tried again, not a mismatch
            raise ConnectionError("the Gateway closed the socket during the connect")
        if not self._on_gateway():
            raise GatewayRefused(f"the client is not on {self.spec.mode.value}'s Gateway (broker.host, broker.port and "
                                 "broker.client_id must all agree; ADR-002 rule 4, ADR-017 rule 7)")
        accounts = list(self.ib.managedAccounts())
        if len(accounts) != 1:  # the account is dedicated to Velocity (S04-P09): one, never a pick among several
            raise GatewayRefused(f"{len(accounts)} accounts are visible on this Gateway; Velocity expects one")
        kind, want = account_kind(accounts[0]), self.spec.account_kind
        if kind != want:
            seen = f"a {kind.lower()} ({SHAPES[kind]})" if kind else "an unknown kind of"
            raise GatewayRefused(f"{self.spec.mode.value} needs a {want.lower()} ({SHAPES[want]}) account; the Gateway on "
                                 f"port {self.spec.port} serves {seen} account (RK-5, ADR-002 rule 4)")

    def _drop(self) -> None:
        try:
            self.ib.disconnect()
        except Exception:
            pass
        self._link.disconnected(self._at())

    def connect(self) -> LinkStatus:
        """Connect to the mode's Gateway and check it (see the module text). A Gateway that does not answer leaves the
        link ``DOWN`` with `last_error` set; a Gateway or account that does not match the mode disconnects and raises
        `GatewayRefused`. A readable link, or an 1100 (the Gateway restores its own link), is left as it is."""
        if self.closed:
            raise GatewayRefused("this connection is closed")
        status = self.status()
        if status.state in (LinkState.AWAITING_READ, LinkState.CONNECTED, LinkState.LINK_LOST):
            return status
        if self.ib.isConnected():
            self._drop()  # a new session (after a 1101, or a link that reads down)
        self._last_attempt, pending = self.now(), []
        self._connecting = pending
        try:
            try:
                self.ib.connect(self.spec.host, self.spec.port, clientId=self.spec.client_id,
                                timeout=CONNECT_TIMEOUT_SECONDS, readonly=True, raiseSyncErrors=True)
                self._check_session()
            finally:
                self._connecting = None  # whatever happened, later codes move the link at once
        except GatewayRefused as exc:  # the Gateway or its account disagrees with the mode: the process stops
            self.last_error = redact(str(exc))[:200]
            self._drop()
            raise
        except Exception as exc:  # refused, timed out, or the first sync failed: the Gateway is down or logged out
            self.last_error = redact(f"{type(exc).__name__}: {exc}")[:200]
            self._drop()
            return self.status()
        at = self.now()
        self._link.connected(at)
        for code in pending:  # an 1100 during the first sync still blocks
            self._link.system(code, at)
        self.last_error = None
        return self.status()

    def ensure(self) -> LinkStatus:
        """Bring the link back where the connection can: connect when ``DOWN`` (at most every `RETRY_SECONDS`), and
        start a new session after a 1101. A 1100 is left alone: the Gateway restores its own link and says 1102. A
        closed connection only reports its status."""
        if self.closed:
            return self.status()
        state = self.status().state
        if state is LinkState.RESTART_NEEDED:
            self._drop()
            return self.connect()
        due = self._last_attempt is None or (self.now() - self._last_attempt).total_seconds() >= RETRY_SECONDS
        if state is LinkState.DOWN and due:
            return self.connect()
        return self.status()

    def close(self) -> None:
        """Disconnect and give up ownership; resting stops stay at IBKR."""
        if not self.closed:
            try:
                self._drop()
            finally:
                self.closed = True

    # -- what the process uses ----------------------------------------------------------------------------------
    def broker(self, session_start: Callable[[], dt.datetime]) -> Broker:
        """The mode's reader and writer over this connection (`velocity.broker.wiring.broker_for`), built once, after
        the first connect, and kept across reconnects. The reader reads while the link is readable; the writer sends
        only while it is ``CONNECTED``."""
        if self._broker is None:
            if not self.readable():
                raise BrokerWiringError("connect first: the broker objects are built over a connected client")
            send_ready = self.sendable if self.spec.mode in WRITER_MODES else None
            self._broker = broker_for(self._settings, client=self.ib, now=self.now, session_start=session_start,
                                      connected=self.readable, send_ready=send_ready, api=self.api)
            self._session_start = session_start
        elif session_start is not self._session_start:
            raise BrokerWiringError("the broker is built once: pass the same session_start (a function of the day) "
                                    "every time")
        return self._broker

    def fresh_read(self) -> list[BrokerOrder]:
        """Every client's open orders, read through this connection's reader; when it came back with no link event
        while it ran, and started after the last reconnect, sends open (``CONNECTED``). Raises as the read does."""
        if self._broker is None or self._broker.reader is None:
            raise BrokerWiringError("build the broker first: the fresh read is the reader's")
        return self._link.fresh_read(self._broker.reader.open_orders, self.now)

    def history(self) -> HistoryClient:
        """The daily bar refresh's read, through this connection (ADR-014 rule 4)."""
        return HistoryClient(self.ib.reqHistoricalData, self.status)
