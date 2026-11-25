"""The Gateway connection (S13-P05; ARCHITECTURE §2.1, §5.1 rule 5, §5.4; ADR-002 rule 4, ADR-014 rules 3-4, ADR-017
rules 1, 7 and 9).

- Acceptance 1, the §5.4 rows "Gateway link lost (1100)" and "Weekly Gateway logout", on both fakes (the ib_async
  double under the real reader and writer, and the reference fake broker): no send of any kind while the link is down
  or logged out, and a fresh read before sends resume.
- Acceptance 2: a port, host, client id or account kind that does not match the mode refuses to start.
- The link state machine, the one connection owner, the history read through it, free delayed data, and the weekly
  login reminder and Gateway-down alert.

Nothing here opens a connection: the client is ``fake_ib.FakeIB``. Account ids are made up (ADR-002 rule 7).
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import shutil
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fake_ib import API, Contract, FakeIB

from velocity.broker import gateway
from velocity.broker import types as t
from velocity.broker.fake import FakeAccount, FakeReader, FakeWriter
from velocity.broker.gateway import GatewayConnection, GatewayRefused, spec_for
from velocity.broker.ibkr import DELAYED, IbkrReader, ReadOnlyIB
from velocity.broker.link import LinkMonitor, LinkState
from velocity.broker.wiring import BrokerWiringError
from velocity.config import Mode, load, loader
from velocity.config.loader import PORTS, RECEIPT_KEY
from velocity.data.sources.ibkr_history import Pacer, fetch
from velocity.reporting import login
from velocity.reporting.alerts import Alerts
from velocity.reporting.notify import NotifyError

ROOT = Path(__file__).resolve().parents[2]
UTC = dt.timezone.utc
T0 = dt.datetime(2026, 11, 23, 14, 0, tzinfo=UTC)  # a Monday, 09:00 New York
OPEN = dt.datetime(2026, 11, 23, 14, 30, tzinfo=UTC)
SECRETS = (lambda name: "fake-receipt-key-for-tests-only-0123456789" if name == RECEIPT_KEY else "fake-secret-value")
PAPER_ACCOUNT, LIVE_ACCOUNT = "DU0000001", "U0000001"  # made up
CLIENT_IDS = {Mode.PAPER: 21, Mode.LIVE_READ_ONLY: 31, Mode.LIVE: 31}  # config/*.toml
ACCOUNTS = {Mode.PAPER: PAPER_ACCOUNT, Mode.LIVE_READ_ONLY: LIVE_ACCOUNT, Mode.LIVE: LIVE_ACCOUNT}
LHX = SimpleNamespace(contract=Contract(conId=4242, symbol="LHX", secType="STK", currency="USD",
                                        primaryExchange="NYSE"), minTick=0.01)


class Clock:
    def __init__(self, at: dt.datetime = T0) -> None:
        self.at = at

    def __call__(self) -> dt.datetime:
        return self.at

    def advance(self, **kw: float) -> dt.datetime:
        self.at += dt.timedelta(**kw)
        return self.at


@pytest.fixture(autouse=True)
def one_owner() -> Any:
    """Each test owns the process's one connection; it is given up after the test, pass or fail."""
    yield
    owner = gateway._owner()
    try:
        if owner is not None:
            owner.close()
    finally:
        gateway._OWNER.clear()


@pytest.fixture()
def cfg(tmp_path: Path) -> Path:
    d = tmp_path / "config"
    shutil.copytree(ROOT / "config", d)
    return d


@pytest.fixture()
def local(tmp_path: Path) -> Path:
    p = tmp_path / "settings.toml"
    p.write_text(f'[account]\npaper_allow_list = ["{PAPER_ACCOUNT}"]\nlive_allow_list = ["{LIVE_ACCOUNT}"]\n',
                 encoding="utf-8")
    return p


def settings(mode: Mode, cfg: Path, local: Path) -> Any:
    return load(mode, live_flag=mode is Mode.LIVE, config_dir=cfg, local_path=local, secrets=SECRETS)


def fake_ib(mode: Mode, **kw: Any) -> FakeIB:
    """A client not yet connected; the Gateway behind it serves the mode's account."""
    base: dict[str, Any] = dict(client_id=CLIENT_IDS[mode], port=PORTS[mode], connected=False,
                                accounts=[ACCOUNTS[mode]], details={4242: [LHX]})
    base.update(kw)
    return FakeIB(**base)


def open_connection(mode: Mode, cfg: Path, local: Path, **kw: Any) -> tuple[GatewayConnection, FakeIB, Clock]:
    clock, ib = Clock(), fake_ib(mode, **kw)
    return GatewayConnection(settings(mode, cfg, local), now=clock, api=API, ib=ib), ib, clock


def stop(mode: Mode = Mode.PAPER, **kw: Any) -> t.OrderIntent:
    base: dict[str, Any] = dict(
        intent_id="velpaper-I001", approval_id="A1", decision_id="D1", leg="stop", purpose=t.Purpose.PROTECTIVE,
        con_id=4242, security_id="NYSE:LHX", side=t.Side.SELL, quantity=50, order_type=t.OrderType.STOP,
        tif=t.TimeInForce.GTC, valid_for_session=dt.date(2026, 11, 23), mode=mode.value,
        client_id=CLIENT_IDS[mode], order_id=101, stop=Decimal("95.00"))
    base.update(kw)
    return t.OrderIntent(**base)


def amend_of(target: t.OrderIntent, **kw: Any) -> t.OrderIntent:
    fields: dict[str, Any] = dict(intent_id=target.intent_id + "-A", leg="stop-amend", amends=target.intent_id,
                                  from_stop=target.stop, from_quantity=target.quantity)
    fields.update(kw)
    return dataclasses.replace(target, **fields)


def no_send_of_any_kind(writer: Any, working: t.OrderIntent) -> None:
    """A new order, a cancel and a protective amend are all refused, sending nothing."""
    assert writer.place(stop(intent_id="velpaper-I009", order_id=109)).code == t.NOT_CONNECTED
    assert writer.cancel(t.BrokerRef(working.intent_id, working.order_id, working.client_id)).code == t.NOT_CONNECTED
    assert writer.amend(amend_of(working, stop=Decimal("96.00"))).code == t.NOT_CONNECTED


def no_read(reader: Any) -> None:
    for read in (reader.account, reader.positions, reader.open_orders, reader.completed_orders,
                 lambda: reader.contract(4242), lambda: reader.delayed_price(4242)):
        with pytest.raises(ConnectionError):
            read()


# -- the link state machine -----------------------------------------------------------------------------------------


def test_the_link_starts_down_and_a_connect_opens_reads_before_sends() -> None:
    link = LinkMonitor(T0)
    assert (link.status().state, link.readable(), link.sendable(), link.status().down_since) == (
        LinkState.DOWN, False, False, T0)
    link.connected(T0 + dt.timedelta(seconds=5))
    s = link.status()
    assert (s.state, s.readable, s.sendable, s.last_reconnect_at, s.down_since) == (
        LinkState.AWAITING_READ, True, False, T0 + dt.timedelta(seconds=5), None)
    assert link.fresh_read(lambda: ["orders"], T0 + dt.timedelta(seconds=6)) == ["orders"]
    s = link.status()
    assert (s.state, s.sendable, s.fresh_read_at) == (LinkState.CONNECTED, True, T0 + dt.timedelta(seconds=6))


@pytest.mark.parametrize("code, state", [(1100, LinkState.LINK_LOST), (1101, LinkState.RESTART_NEEDED),
                                         (1102, LinkState.AWAITING_READ)])
def test_ibkrs_system_codes_move_the_link(code: int, state: LinkState) -> None:
    link = LinkMonitor.up(T0)
    later = T0 + dt.timedelta(minutes=1)
    link.system(code, later)
    s = link.status()
    assert s.state is state and not s.sendable
    assert s.readable is (state is LinkState.AWAITING_READ)
    assert s.last_reconnect_at == (later if code == 1102 else T0)  # a 1102 restarts the settle period
    assert s.down_since == (None if s.readable else later)


def test_a_1102_never_undoes_a_1101_and_codes_never_lift_down() -> None:
    link = LinkMonitor.up(T0)
    link.system(1101, T0)
    link.system(1102, T0)
    assert link.status().state is LinkState.RESTART_NEEDED  # the restart still runs
    down = LinkMonitor(T0)
    for code in (1100, 1101, 1102):
        down.system(code, T0)
    assert down.status().state is LinkState.DOWN  # only the connection's own checked connect lifts DOWN


def test_a_1101_holds_through_a_later_1100_and_1102() -> None:
    link = LinkMonitor.up(T0)
    for code in (1101, 1100, 1102):
        link.system(code, T0)
    assert link.status().state is LinkState.RESTART_NEEDED  # only a new session ends it
    link.connected(T0)
    assert link.status().state is LinkState.AWAITING_READ


def test_other_codes_change_nothing() -> None:
    link = LinkMonitor.up(T0)
    before = link.status()
    for code in (0, 202, 2104, 2106, 10167, 1300):
        link.system(code, T0 + dt.timedelta(minutes=1))
    assert link.status() == before


def test_down_since_is_kept_across_unreadable_states() -> None:
    link = LinkMonitor.up(T0)
    link.system(1100, T0 + dt.timedelta(minutes=1))
    link.disconnected(T0 + dt.timedelta(minutes=5))
    assert link.status().down_since == T0 + dt.timedelta(minutes=1)  # one outage, from its start
    link.connected(T0 + dt.timedelta(minutes=9))
    assert link.status().down_since is None


def test_a_fresh_read_opens_sends_only_if_nothing_moved_while_it_ran() -> None:
    link = LinkMonitor(T0)
    link.connected(T0 + dt.timedelta(minutes=1))

    def read_with_1100() -> list[str]:
        link.system(1100, T0 + dt.timedelta(minutes=2))
        return []

    link.fresh_read(read_with_1100, T0 + dt.timedelta(minutes=2))
    assert link.status().state is LinkState.LINK_LOST
    link.system(1102, T0 + dt.timedelta(minutes=3))
    link.fresh_read(lambda: [], T0 + dt.timedelta(minutes=2))  # started before the last reconnect
    assert link.status().state is LinkState.AWAITING_READ

    def failing() -> list[str]:
        raise ConnectionError("no answer")

    with pytest.raises(ConnectionError):
        link.fresh_read(failing, T0 + dt.timedelta(minutes=4))
    assert link.status().state is LinkState.AWAITING_READ
    link.fresh_read(lambda: [], T0 + dt.timedelta(minutes=4))
    assert link.status().state is LinkState.CONNECTED


def test_a_1100_and_a_1102_inside_the_read_at_one_clock_reading_open_nothing() -> None:
    """Juno's S13-P05 review, P3-4 (her surviving mutant M4): with the clock frozen, a 1100 and then a 1102 during the
    read leave the state ``AWAITING_READ`` and ``last_reconnect_at`` at the read's start, so only the event count
    (``epoch``) shows that the link moved while the read ran."""
    link = LinkMonitor(T0)
    link.connected(T0)

    def read_with_a_blip() -> list[str]:
        link.system(1100, T0)
        link.system(1102, T0)
        return []

    link.fresh_read(read_with_a_blip, T0)
    status = link.status()
    assert (status.state, status.last_reconnect_at, status.fresh_read_at) == (LinkState.AWAITING_READ, T0, None)
    assert not link.sendable()


def test_link_times_are_utc_aware() -> None:
    with pytest.raises(ValueError):
        LinkMonitor(dt.datetime(2026, 11, 23, 14, 0))
    with pytest.raises(ValueError):
        LinkMonitor.up(T0).system(1100, dt.datetime(2026, 11, 23, 14, 0))


# -- acceptance 2: the right Gateway for the mode, or no start ------------------------------------------------------


@pytest.mark.parametrize("mode", [Mode.PAPER, Mode.LIVE_READ_ONLY, Mode.LIVE])
def test_each_mode_connects_only_to_its_own_gateway(mode: Mode, cfg: Path, local: Path) -> None:
    conn, ib, _ = open_connection(mode, cfg, local)
    assert (conn.spec.host, conn.spec.port, conn.spec.client_id) == ("127.0.0.1", PORTS[mode], CLIENT_IDS[mode])
    status = conn.connect()
    assert status.state is LinkState.AWAITING_READ
    assert ib.connects == [dict(host="127.0.0.1", port=PORTS[mode], clientId=CLIENT_IDS[mode], timeout=10.0,
                                readonly=True, raiseSyncErrors=True)]
    assert (ib.RequestTimeout, ib.RaiseRequestErrors) == (30.0, True)  # a read never hangs or answers empty
    assert ib.sent == []


@pytest.mark.parametrize("mode, account", [
    (Mode.PAPER, LIVE_ACCOUNT), (Mode.LIVE, PAPER_ACCOUNT), (Mode.LIVE_READ_ONLY, PAPER_ACCOUNT),
    (Mode.PAPER, "DF1234567"), (Mode.LIVE, "X"),
])
def test_an_account_of_the_wrong_kind_refuses_to_start(mode: Mode, account: str, cfg: Path, local: Path) -> None:
    conn, ib, _ = open_connection(mode, cfg, local, accounts=[account])
    with pytest.raises(GatewayRefused, match="account") as err:
        conn.connect()
    assert account not in str(err.value) and account not in (conn.last_error or "")  # ADR-002 rule 7
    assert not ib.connected and conn.status().state is LinkState.DOWN and ib.sent == []
    with pytest.raises(BrokerWiringError):
        conn.broker(lambda: OPEN)  # nothing can be built over it


def test_two_accounts_on_one_gateway_refuse_to_start(cfg: Path, local: Path) -> None:
    conn, ib, _ = open_connection(Mode.PAPER, cfg, local, accounts=[PAPER_ACCOUNT, "DU0000002"])
    with pytest.raises(GatewayRefused, match="2 accounts"):
        conn.connect()
    assert not ib.connected


@pytest.mark.parametrize("lands_on", [dict(port=4001), dict(port=4002, host="10.0.0.238"), dict(clientId=17),
                                      dict(clientId=0)])
def test_a_client_that_lands_elsewhere_refuses_to_start(lands_on: dict[str, Any], cfg: Path, local: Path) -> None:
    """The client's own host, port and client id after the connect, not only the settings, must be the mode's."""
    conn, ib, _ = open_connection(Mode.PAPER, cfg, local)
    real = ib.connect

    def connect(host: str, port: int, **kw: Any) -> FakeIB:
        real(host, port, **kw)
        ib.client = SimpleNamespace(**{**vars(ib.client), **lands_on})
        return ib

    ib.connect = connect  # type: ignore[method-assign]
    with pytest.raises(GatewayRefused, match="not on PAPER's Gateway"):
        conn.connect()
    assert not ib.connected and conn.status().state is LinkState.DOWN


@pytest.mark.parametrize("mode, patch, value, match", [
    (Mode.PAPER, "PORTS", {Mode.PAPER: 4001, Mode.LIVE_READ_ONLY: 4001, Mode.LIVE: 4001}, "port 4002"),
    (Mode.LIVE, "PORTS", {Mode.PAPER: 4002, Mode.LIVE_READ_ONLY: 4002, Mode.LIVE: 4002}, "port 4001"),
    (Mode.PAPER, "LOOPBACK_MODES", frozenset(), "own machine"),
    (Mode.LIVE, "LOOPBACK_MODES", frozenset(), "own machine"),
])
def test_the_connection_checks_port_and_host_again(mode: Mode, patch: str, value: Any, match: str, cfg: Path,
                                                   local: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Were the loader's checks missed (switched off here for the load only), the connection still refuses: the paper
    Gateway's port with live settings, or a LAN address in any mode, never starts."""
    path = cfg / mode.file
    text = path.read_text(encoding="utf-8")
    if patch == "PORTS":
        text = text.replace(f"port = {PORTS[mode]}", f"port = {value[mode]}")
    else:
        text = text.replace('host = "127.0.0.1"', 'host = "10.0.0.238"')
    path.write_text(text, encoding="utf-8")
    monkeypatch.setattr(loader, patch, value)
    s = settings(mode, cfg, local)
    monkeypatch.undo()
    with pytest.raises(GatewayRefused, match=match):
        spec_for(s)
    with pytest.raises(GatewayRefused, match=match):
        GatewayConnection(s, now=Clock(), api=API, ib=fake_ib(mode))


@pytest.mark.parametrize("mode", [Mode.DEV, Mode.BACKTEST])
def test_dev_and_backtest_never_connect(mode: Mode, cfg: Path, local: Path) -> None:
    with pytest.raises(GatewayRefused, match="never connects"):
        GatewayConnection(settings(mode, cfg, local), now=Clock(), api=API, ib=FakeIB())


def test_only_the_settings_load_returned_connect(cfg: Path, local: Path) -> None:
    s = settings(Mode.LIVE, cfg, local)
    for bad in (None, dataclasses.replace(s), dataclasses.replace(s, mode=Mode.PAPER)):
        with pytest.raises(GatewayRefused, match="load"):
            spec_for(bad)  # type: ignore[arg-type]


# -- one connection owner per process (ADR-014 rule 4) --------------------------------------------------------------


def test_one_connection_per_process(cfg: Path, local: Path) -> None:
    conn, _, _ = open_connection(Mode.PAPER, cfg, local)
    with pytest.raises(GatewayRefused, match="one connection owner"):
        GatewayConnection(settings(Mode.PAPER, cfg, local), now=Clock(), api=API, ib=fake_ib(Mode.PAPER))
    conn.close()
    GatewayConnection(settings(Mode.PAPER, cfg, local), now=Clock(), api=API, ib=fake_ib(Mode.PAPER))  # now free
    with pytest.raises(GatewayRefused, match="closed"):
        conn.connect()


def test_the_broker_is_built_once_and_kept_across_reconnects(cfg: Path, local: Path) -> None:
    conn, ib, clock = open_connection(Mode.PAPER, cfg, local)

    def session_start() -> dt.datetime:
        return OPEN

    with pytest.raises(BrokerWiringError, match="connect first"):
        conn.broker(session_start)
    conn.connect()
    broker = conn.broker(session_start)
    assert broker.writer is not None and broker.writer.connected == conn.sendable  # the send gate
    assert broker.reader is not None and broker.reader.connected == conn.readable
    ib.close_socket()
    ib.gateway_up = True
    clock.advance(seconds=61)
    conn.ensure()
    assert conn.broker(session_start) is broker  # one writer for the client, its duplicate guard intact
    with pytest.raises(BrokerWiringError, match="same session_start"):
        conn.broker(lambda: OPEN)  # another function would be ignored: refused instead


def test_live_read_only_gets_no_writer_and_no_send_gate(cfg: Path, local: Path) -> None:
    conn, ib, _ = open_connection(Mode.LIVE_READ_ONLY, cfg, local)
    conn.connect()
    broker = conn.broker(lambda: OPEN)
    assert broker.writer is None and isinstance(broker.reader, IbkrReader)
    conn.fresh_read()
    assert conn.sendable() and ib.sent == []  # CONNECTED, and still nothing can send


def test_the_daily_bar_refresh_reads_through_the_connection(cfg: Path, local: Path) -> None:
    conn, ib, _ = open_connection(Mode.PAPER, cfg, local)
    history = conn.history()
    assert not hasattr(history, "placeOrder") and not hasattr(history, "client")
    with pytest.raises(AttributeError):
        history.anything = 1  # type: ignore[attr-defined]
    calendar = SimpleNamespace(close_utc=lambda session: T0)
    pacer = Pacer(clock=lambda: 0.0, sleep=lambda s: None)
    with pytest.raises(ConnectionError):
        fetch(history, Contract(conId=4242, symbol="LHX"), "NYSE:LHX", 1, calendar, pacer, now=lambda: T0)
    assert ib.history_calls == 0  # no read from a stale session
    conn.connect()
    batch = fetch(history, Contract(conId=4242, symbol="LHX"), "NYSE:LHX", 1, calendar, pacer, now=lambda: T0)
    assert batch.source == "IBKR:TRADES" and ib.history_calls == 1  # one connection owner (ADR-014 rule 4)

    def flapping(contract: Any, **kw: Any) -> list[Any]:
        ib.system(1100)
        ib.system(1102)  # back before the answer: still not kept, the answer may be partial
        return []

    ib.reqHistoricalData = flapping  # type: ignore[method-assign]
    with pytest.raises(ConnectionError, match="changed during the history request"):
        fetch(conn.history(), Contract(conId=4242, symbol="LHX"), "NYSE:LHX", 1, calendar, pacer, now=lambda: T0)


# -- acceptance 1 on the real reader and writer: §5.4 "Gateway link lost (1100)" ---------------------------------


@pytest.fixture()
def connected(cfg: Path, local: Path) -> tuple[GatewayConnection, FakeIB, Clock, Any]:
    """PAPER connected, its fresh read done and a protective stop working at IBKR."""
    conn, ib, clock = open_connection(Mode.PAPER, cfg, local)
    conn.connect()
    broker = conn.broker(lambda: OPEN)
    conn.fresh_read()
    assert conn.status().state is LinkState.CONNECTED
    assert isinstance(broker.writer.place(stop()), t.Acknowledged)
    return conn, ib, clock, broker


def test_1100_blocks_every_send_and_read_until_1102_and_a_fresh_read(connected: Any) -> None:
    conn, ib, clock, broker = connected
    sent = list(ib.sent)
    ib.system(1100)
    assert conn.status().state is LinkState.LINK_LOST and ib.isConnected()  # the socket is up; IBKR is not
    no_send_of_any_kind(broker.writer, stop())
    no_read(broker.reader)
    clock.advance(minutes=5)
    assert conn.ensure().state is LinkState.LINK_LOST and len(ib.connects) == 1  # left to the Gateway
    ib.system(1102)
    status = conn.status()
    assert status.state is LinkState.AWAITING_READ and status.last_reconnect_at == clock()
    assert broker.reader.open_orders()  # reads work again (the stop is still at IBKR)
    no_send_of_any_kind(broker.writer, stop())  # sends wait for the fresh read
    assert ib.sent == sent  # nothing left during the outage, nor after it
    [working] = conn.fresh_read()
    assert working.order_ref == "velpaper-I001" and conn.status().fresh_read_at == clock()
    result = broker.writer.amend(amend_of(stop(), stop=Decimal("96.00")))
    assert isinstance(result, t.Acknowledged)  # the protective amend goes after the fresh read
    assert ib.sent == sent + [("modify", 101)]


def test_a_1100_during_the_fresh_read_keeps_sends_shut(cfg: Path, local: Path) -> None:
    conn, ib, _ = open_connection(Mode.PAPER, cfg, local)
    real = ib.reqAllOpenOrders

    def read_then_lose() -> list[Any]:
        out = real()
        ib.system(1100)  # arrives while IBKR's answer is read
        return out

    ib.reqAllOpenOrders = read_then_lose  # type: ignore[method-assign]
    conn.connect()
    conn.broker(lambda: OPEN)
    conn.fresh_read()
    assert conn.status().state is LinkState.LINK_LOST and not conn.sendable()


def test_1101_is_handled_like_a_restart(connected: Any) -> None:
    conn, ib, clock, broker = connected
    sent = list(ib.sent)
    ib.system(1101)
    assert conn.status().state is LinkState.RESTART_NEEDED
    ib.system(1102)
    assert conn.status().state is LinkState.RESTART_NEEDED  # data lost: still a restart
    no_send_of_any_kind(broker.writer, stop())
    no_read(broker.reader)
    clock.advance(seconds=1)
    status = conn.ensure()  # a new session: disconnect, then connect
    assert status.state is LinkState.AWAITING_READ and status.last_reconnect_at == clock()
    assert len(ib.connects) == 2 and ib.sent == sent
    no_send_of_any_kind(broker.writer, stop())
    conn.fresh_read()
    assert isinstance(broker.writer.place(stop(intent_id="velpaper-I010", order_id=110)), t.Acknowledged)


def test_a_socket_closed_during_the_connect_is_down_not_a_mismatch(cfg: Path, local: Path) -> None:
    """The Gateway's nightly restart or the weekly logout can end the socket during the first sync: that is a
    Gateway that is not there yet, tried again later, never GatewayRefused (which stops the process)."""
    conn, ib, _ = open_connection(Mode.PAPER, cfg, local)
    real = ib.connect

    def connect_then_drop(*args: Any, **kw: Any) -> FakeIB:
        real(*args, **kw)
        ib.connected = False
        return ib

    ib.connect = connect_then_drop  # type: ignore[method-assign]
    assert conn.connect().state is LinkState.DOWN
    assert conn.last_error == "ConnectionError: the Gateway closed the socket during the connect"


def test_a_failed_account_read_at_connect_is_down_not_a_start(cfg: Path, local: Path) -> None:
    """A check that fails (not a disagreement) leaves the link down and the socket closed, to be tried again."""
    conn, ib, _ = open_connection(Mode.PAPER, cfg, local)

    def broken() -> list[str]:
        raise TimeoutError("no answer")

    ib.managedAccounts = broken  # type: ignore[method-assign]
    assert conn.connect().state is LinkState.DOWN and not ib.connected
    assert conn.last_error == "TimeoutError: no answer"


def test_an_interrupted_connect_never_swallows_later_codes(cfg: Path, local: Path) -> None:
    """Codes are held back only while a connect runs: after one that was interrupted, a 1100 still moves the link."""
    conn, ib, _ = open_connection(Mode.PAPER, cfg, local)
    real = ib.connect

    def interrupted(*args: Any, **kw: Any) -> FakeIB:
        raise KeyboardInterrupt

    ib.connect = interrupted  # type: ignore[method-assign]
    with pytest.raises(KeyboardInterrupt):
        conn.connect()
    ib.connect = real  # type: ignore[method-assign]
    conn.connect()
    ib.system(1100)
    assert conn.status().state is LinkState.LINK_LOST


def test_a_1100_during_the_connect_still_blocks(cfg: Path, local: Path) -> None:
    conn, ib, _ = open_connection(Mode.PAPER, cfg, local)
    real = ib.connect

    def connect(*args: Any, **kw: Any) -> FakeIB:
        out = real(*args, **kw)
        ib.system(1100)  # arrives during the first sync
        return out

    ib.connect = connect  # type: ignore[method-assign]
    assert conn.connect().state is LinkState.LINK_LOST


# -- acceptance 1 on the real reader and writer: §5.4 "Weekly Gateway logout" --------------------------------------


def test_the_weekly_logout_sends_nothing_and_a_login_needs_a_fresh_read(connected: Any, tmp_path: Path) -> None:
    conn, ib, clock, broker = connected
    sent, book = list(ib.sent), {k: v.live for k, v in ib.book.items()}
    ib.close_socket()  # IBKR ends the session; the Gateway waits for the 2FA login
    status = conn.status()
    assert status.state is LinkState.DOWN and status.down_since == clock()
    no_send_of_any_kind(broker.writer, stop())
    no_read(broker.reader)
    clock.advance(seconds=61)
    assert conn.ensure().state is LinkState.DOWN and conn.last_error and "ConnectionRefusedError" in conn.last_error
    clock.advance(seconds=30)
    conn.ensure()
    assert len(ib.connects) == 2  # not retried within RETRY_SECONDS
    alerts = Alerts("PAPER", tmp_path / "alerts.jsonl")
    clock.advance(minutes=10)
    assert login.login_alerts(conn.status(), clock(), alerts) == [f"ibkr-gateway-down-{T0:%Y%m%dT%H%M%SZ}"]
    ib.gateway_up = True  # the operator logged in
    status = conn.ensure()
    assert status.state is LinkState.AWAITING_READ and not conn.sendable()
    no_send_of_any_kind(broker.writer, stop())
    conn.fresh_read()
    assert conn.sendable() and ib.sent == sent
    assert {k: v.live for k, v in ib.book.items()} == book  # the resting stop stayed at IBKR throughout
    assert login.login_alerts(conn.status(), clock(), alerts) == []  # linked again: nothing new


def test_a_reconnect_to_another_gateway_reads_down(connected: Any) -> None:
    """S13-P04's note: the reader cannot see the client reconnect elsewhere; the connection's link state reads down
    after one, and stays down until its own checked connect."""
    conn, ib, clock, broker = connected
    ib.disconnectedEvent.handlers.clear()  # the event is missed: only the client's own host and port show the move
    ib.disconnect()
    ib.connect("127.0.0.1", 4001, clientId=21)  # someone else's connect, to the live port
    assert not conn.readable() and conn.status().state is LinkState.DOWN
    no_read(broker.reader)
    no_send_of_any_kind(broker.writer, stop())


def test_a_socket_gone_during_an_1100_is_still_reconnected(connected: Any) -> None:
    """The Gateway dies while IBKR's link is lost, and no disconnectedEvent comes: the link reads down, so ensure()
    reconnects instead of waiting for a 1102 that never comes."""
    conn, ib, clock, broker = connected
    ib.system(1100)
    ib.connected = False
    assert conn.status().state is LinkState.DOWN
    clock.advance(seconds=61)
    assert conn.ensure().state is LinkState.AWAITING_READ and len(ib.connects) == 2


def test_a_connect_during_an_1100_leaves_the_session(connected: Any) -> None:
    conn, ib, _, _ = connected
    ib.system(1100)
    assert conn.connect().state is LinkState.LINK_LOST and len(ib.connects) == 1 and ib.connected


def test_a_closed_connection_only_reports(connected: Any) -> None:
    conn, ib, clock, _ = connected
    conn.close()
    clock.advance(seconds=61)
    assert conn.ensure().state is LinkState.DOWN and len(ib.connects) == 1


def test_a_socket_gone_without_an_event_reads_down(connected: Any) -> None:
    conn, ib, _, broker = connected
    ib.connected = False  # no disconnectedEvent came
    assert not conn.sendable() and conn.status().state is LinkState.DOWN
    ib.connected = True  # a socket that comes back by itself does not lift DOWN
    assert not conn.readable()


def test_a_clock_failure_in_an_event_fails_closed(connected: Any) -> None:
    conn, ib, clock, broker = connected

    def broken() -> dt.datetime:
        raise RuntimeError("clock")

    conn.now = broken  # type: ignore[method-assign]
    ib.system(1100)
    assert conn._link.status().state is LinkState.DOWN  # never left CONNECTED by an event it could not stamp


# -- acceptance 1 on the reference fake broker (velocity/broker/fake.py) --------------------------------------------


@pytest.fixture()
def fake_broker() -> tuple[FakeAccount, FakeWriter, FakeReader, Clock]:
    clock = Clock()
    account = FakeAccount(link=LinkMonitor.up(T0))
    writer, reader = FakeWriter(account, 21, now=clock), FakeReader(account, now=clock, session_start=lambda: OPEN)
    assert isinstance(writer.place(stop()), t.Acknowledged)
    return account, writer, reader, clock


def test_fake_1100_no_send_then_a_fresh_read(fake_broker: Any) -> None:
    account, writer, reader, clock = fake_broker
    events = list(account.events)
    account.lose_link(clock.advance(minutes=1))
    no_send_of_any_kind(writer, stop())
    no_read(reader)
    account.restore_link(clock.advance(minutes=1))
    assert reader.open_orders()  # reads come back first
    no_send_of_any_kind(writer, stop())
    assert account.events == events
    account.link.fresh_read(reader.open_orders, clock)
    assert isinstance(writer.amend(amend_of(stop(), stop=Decimal("96.00"))), t.Acknowledged)


def test_fake_an_order_queued_during_1100_is_resubmitted_after_1102(fake_broker: Any) -> None:
    """IBKR's Gateway queues an order that reaches it while its link is down and resubmits it later ([T-RESUB]): the
    send is Unknown, the order is absent during the outage, and the fresh read after 1102 shows it working."""
    account, writer, reader, clock = fake_broker
    writer.next_outcome = "queued"
    assert isinstance(writer.place(stop(intent_id="velpaper-I002", order_id=102, quantity=10)), t.Unknown)
    assert account.link.status().state is LinkState.LINK_LOST
    assert [o.order_ref for o in account.working()] == ["velpaper-I001"]  # not at IBKR yet
    account.restore_link(clock.advance(minutes=2))
    assert writer.place(stop(intent_id="velpaper-I003", order_id=103)).code == t.NOT_CONNECTED  # no fresh read yet
    refs = [o.order_ref for o in account.link.fresh_read(reader.open_orders, clock)]
    assert refs == ["velpaper-I001", "velpaper-I002"]  # resubmitted: never "absent"
    assert isinstance(writer.place(stop(intent_id="velpaper-I003", order_id=103)), t.Acknowledged)


def test_fake_a_queued_order_is_deleted_if_the_gateway_closes_first(fake_broker: Any) -> None:
    account, writer, reader, clock = fake_broker
    writer.next_outcome = "queued"
    assert isinstance(writer.place(stop(intent_id="velpaper-I002", order_id=102)), t.Unknown)
    account.log_out(clock.advance(minutes=1))  # the Gateway closed while it held the order
    account.log_in(clock.advance(hours=1))
    refs = [o.order_ref for o in account.link.fresh_read(reader.open_orders, clock)]
    assert refs == ["velpaper-I001"]


def test_fake_weekly_logout_no_send_resting_stop_stays(fake_broker: Any) -> None:
    account, writer, reader, clock = fake_broker
    events = list(account.events)
    account.log_out(clock.advance(minutes=1))
    assert account.link.status().state is LinkState.DOWN
    no_send_of_any_kind(writer, stop())
    no_read(reader)
    assert [o.status for o in account.orders.values()] == ["Submitted"]  # the stop rests at IBKR
    account.log_in(clock.advance(hours=20))
    no_send_of_any_kind(writer, stop())  # a login opens reads, not sends
    account.link.fresh_read(reader.open_orders, clock)
    assert isinstance(writer.place(stop(intent_id="velpaper-I004", order_id=104)), t.Acknowledged)
    assert account.events == events + [("place", account.working()[-1].perm_id)]


def test_fake_1101_needs_the_restart(fake_broker: Any) -> None:
    account, writer, reader, clock = fake_broker
    account.lose_link(clock.advance(minutes=1))
    account.restore_link(clock.advance(minutes=1), data_kept=False)
    assert account.link.status().state is LinkState.RESTART_NEEDED
    no_read(reader)
    no_send_of_any_kind(writer, stop())
    account.log_in(clock.advance(seconds=5))  # the restart's new session
    account.link.fresh_read(reader.open_orders, clock)
    assert account.sendable()


def test_fake_queued_is_for_new_orders_only(fake_broker: Any) -> None:
    account, writer, _, _ = fake_broker
    writer.next_outcome = "queued"
    with pytest.raises(ValueError, match="new order only"):
        writer.cancel(t.BrokerRef("velpaper-I001", 101, 21))


# -- free delayed data (D5, D6) -------------------------------------------------------------------------------------


def delayed_quote(last: float, stamp: dt.datetime | None, kind: int = 3) -> dict[str, Any]:
    """IBKR's answer to one snapshot: tick 68 (``last``), tick 88 (``delayedLastTimestamp``) when ``stamp`` is given,
    and the data type report."""
    ticks: dict[str, Any] = dict(last=last, marketDataType=kind)
    if stamp is not None:
        ticks["delayedLastTimestamp"] = stamp
    return ticks


def reader_over(ib: FakeIB, link: list[bool] | None = None, clock: Clock | None = None) -> IbkrReader:
    state = link if link is not None else [True]
    return IbkrReader(ib, now=clock or Clock(), session_start=lambda: OPEN, connected=lambda: state[0], api=API)


def test_the_reader_asks_for_delayed_data_and_labels_it() -> None:
    traded = T0 - dt.timedelta(minutes=16)
    ib = FakeIB(quotes={4242: delayed_quote(101.25, traded)})
    price = reader_over(ib).delayed_price(4242)
    assert price is not None
    assert (price.price, price.trade_time, price.known_at, price.ibkr_data_type) == (
        Decimal("101.25"), traded, T0, 3)
    assert price.delayed and price.source == "IBKR:DELAYED" and price.age(T0) == dt.timedelta(minutes=16)
    assert ib.data_types == [DELAYED] == [3] and ib.snapshots == [(4242, False)]  # free: no regulatory snapshot


@pytest.mark.parametrize("last", [float("nan"), -1.0, 0.0])
def test_no_last_trade_is_no_price(last: float) -> None:
    assert reader_over(FakeIB(quotes={4242: delayed_quote(last, None)})).delayed_price(4242) is None


def test_a_live_tick_is_still_labelled_delayed() -> None:
    """ib_async writes IBKR's live and delayed last trade into one field: the record never claims a live quote. A live
    trade's time (tick 45) is never taken as the price's (Juno's S13-P05 review, P2-1): without tick 88 it has no age."""
    ib = FakeIB(quotes={4242: dict(last=100.0, lastTimestamp=T0, marketDataType=1)})
    price = reader_over(ib).delayed_price(4242)
    assert price is not None and price.delayed and price.ibkr_data_type == 1
    assert price.trade_time is None and price.age(T0) is None  # no fresh reference (rule P)


def test_an_earlier_snapshot_s_price_is_never_read_as_this_one_s() -> None:
    """Juno's S13-P05 review, P2-1 (her probe over ib_async's own ``Wrapper``): ib_async keeps one ``Ticker`` per
    conId for the session, and a snapshot updates only the fields IBKR sends. At 10:00 New York IBKR sends tick 68
    (100.00) and tick 88 (09:44); at 14:00 the snapshot ends with no tick. The second read is None, not 100.00 traded
    at 09:44 and received at 14:00, with the first answer's data type."""
    clock = Clock(dt.datetime(2026, 11, 23, 15, 0, tzinfo=UTC))  # 10:00 New York
    traded = dt.datetime(2026, 11, 23, 14, 44, tzinfo=UTC)  # 09:44 New York
    ib = FakeIB(quotes={4242: delayed_quote(100.0, traded)})
    reader = reader_over(ib, clock=clock)
    first = reader.delayed_price(4242)
    assert first is not None
    assert (first.price, first.trade_time, first.known_at, first.ibkr_data_type) == (Decimal("100"), traded, clock(), 3)
    held = ib.tickers[4242]
    clock.advance(hours=4)  # 14:00 New York
    ib.quotes[4242] = {}  # the snapshot ends with no tick
    assert reader.delayed_price(4242) is None
    ib.quotes[4242] = dict(marketDataType=3)  # a data type report alone is no tick either
    assert reader.delayed_price(4242) is None
    assert ib.tickers[4242] is held  # the fake reuses the one ticker, as ib_async does
    later = clock() - dt.timedelta(minutes=16)
    ib.quotes[4242] = dict(last=101.5, delayedLastTimestamp=later)  # ticks 68 and 88, no data type report
    again = reader.delayed_price(4242)
    assert again is not None
    assert (again.price, again.trade_time, again.known_at, again.ibkr_data_type) == (
        Decimal("101.5"), later, clock(), None)  # the 10:00 answer's type 3 is not carried over


def test_a_new_trade_time_never_pairs_with_an_earlier_price() -> None:
    """P2-1's variant that would not fail closed: a snapshot carrying IBKR's trade time (tick 88) but no price (tick
    68). Paired with the ticker's earlier price, a price 4.5 hours old would read as 15 minutes old, a stale reference
    for rule P's clamp of a protective stop. It is no price."""
    clock = Clock(dt.datetime(2026, 11, 23, 15, 0, tzinfo=UTC))
    ib = FakeIB(quotes={4242: delayed_quote(100.0, clock() - dt.timedelta(minutes=16))})
    reader = reader_over(ib, clock=clock)
    assert reader.delayed_price(4242) is not None
    clock.advance(hours=4, minutes=30)
    ib.quotes[4242] = dict(delayedLastTimestamp=clock() - dt.timedelta(minutes=15), marketDataType=3)
    assert reader.delayed_price(4242) is None


def test_a_price_without_a_trade_time_has_no_age_after_one_with_it() -> None:
    """Juno's S13-P05 round 2, R2-P3-1: the trade time is cleared before each snapshot, so a 14:00 price sent without
    tick 88 does not carry the 09:44 trade time of the earlier answer (it has no age, rule P)."""
    clock = Clock(dt.datetime(2026, 11, 23, 15, 0, tzinfo=UTC))
    ib = FakeIB(quotes={4242: delayed_quote(100.0, clock() - dt.timedelta(minutes=16))})
    reader = reader_over(ib, clock=clock)
    assert reader.delayed_price(4242) is not None
    clock.advance(hours=4)
    ib.quotes[4242] = dict(last=101.0, marketDataType=3)  # tick 68, no tick 88
    again = reader.delayed_price(4242)
    assert again is not None and again.trade_time is None and again.age(clock()) is None


def test_a_reconnect_starts_with_no_tickers() -> None:
    """ib_async's ``Wrapper.reset`` at a disconnect drops every ticker; the fake does too."""
    ib = FakeIB(quotes={4242: delayed_quote(100.0, T0)})
    assert reader_over(ib).delayed_price(4242) is not None and ib.ticker(Contract(conId=4242)) is not None
    ib.disconnect()
    assert ib.ticker(Contract(conId=4242)) is None


def test_a_price_without_a_trade_time_has_no_age() -> None:
    price = reader_over(FakeIB(quotes={4242: delayed_quote(100.0, None)})).delayed_price(4242)
    assert price is not None and price.trade_time is None and price.age(T0) is None  # no fresh reference (rule P)


def test_a_naive_trade_time_fails_closed() -> None:
    ib = FakeIB(quotes={4242: delayed_quote(100.0, dt.datetime(2026, 11, 23, 14, 0))})
    with pytest.raises(t.BrokerDataError):
        reader_over(ib).delayed_price(4242)


def test_no_delayed_price_without_the_link() -> None:
    ib, link = FakeIB(quotes={4242: delayed_quote(100.0, T0)}), [False]
    with pytest.raises(ConnectionError):
        reader_over(ib, link).delayed_price(4242)
    assert ib.snapshots == [] and ib.data_types == []


def test_a_link_lost_during_the_snapshot_answers_nothing() -> None:
    ib, link = FakeIB(quotes={4242: delayed_quote(100.0, T0)}), [True]
    real = ib.reqTickers

    def lose(*contracts: Any, regulatorySnapshot: bool = False) -> list[Any]:
        link[0] = False  # an 1100 while the snapshot ran
        return real(*contracts, regulatorySnapshot=regulatorySnapshot)

    ib.reqTickers = lose  # type: ignore[method-assign]
    with pytest.raises(ConnectionError):
        reader_over(ib, link).delayed_price(4242)


def test_the_read_only_client_can_ask_only_for_free_data() -> None:
    ib = FakeIB()
    ro = ReadOnlyIB(ib)
    with pytest.raises(TypeError):
        ro.reqMarketDataType(1)  # type: ignore[call-arg]  # live (paid) data cannot even be asked for
    with pytest.raises(TypeError):
        ro.reqTickers(Contract(conId=4242), regulatorySnapshot=True)  # type: ignore[call-arg]
    ro.reqMarketDataType()
    assert ib.data_types == [3]


def test_delayed_price_records_refuse_bad_values() -> None:
    with pytest.raises(ValueError):
        t.DelayedPrice(4242, Decimal("100"), None, dt.datetime(2026, 11, 23, 14, 0))  # naive known_at
    with pytest.raises(ValueError):
        t.DelayedPrice(4242, Decimal("0"), None, T0)
    with pytest.raises(ValueError):
        t.DelayedPrice(4242, 100.0, None, T0)  # type: ignore[arg-type]  # Decimal only (ADR-007)


def test_the_fake_reader_gives_delayed_prices_too() -> None:
    account = FakeAccount(prices={4242: (Decimal("99.10"), T0 - dt.timedelta(minutes=15))})
    price = FakeReader(account, now=lambda: T0).delayed_price(4242)
    assert price is not None and price.delayed and price.known_at == T0
    assert FakeReader(account, now=lambda: T0).delayed_price(7) is None


# -- the weekly login reminder and the Gateway-down alert (D3, D19) ------------------------------------------------


@pytest.mark.parametrize("now, due", [
    (dt.datetime(2026, 11, 23, 1, 0, tzinfo=UTC), dt.datetime(2026, 11, 23, 1, 0, tzinfo=UTC)),  # Sun 17:00 PST
    (dt.datetime(2026, 11, 23, 12, 59, tzinfo=UTC), dt.datetime(2026, 11, 23, 1, 0, tzinfo=UTC)),  # Mon 04:59 PST
    (dt.datetime(2026, 11, 23, 13, 0, tzinfo=UTC), None),  # the window is over
    (dt.datetime(2026, 11, 23, 0, 59, tzinfo=UTC), None),  # Sunday 16:59 PST: not yet
    (dt.datetime(2026, 7, 13, 0, 0, tzinfo=UTC), dt.datetime(2026, 7, 13, 0, 0, tzinfo=UTC)),  # Sun 17:00 PDT
    (dt.datetime(2026, 7, 15, 0, 0, tzinfo=UTC), None),  # a Tuesday
])
def test_the_reminder_is_due_from_sunday_17_00_pacific(now: dt.datetime, due: dt.datetime | None) -> None:
    assert login.reminder_due(now) == due


class FakeNotifier:
    channel = "fake"

    def __init__(self, fail: bool = False) -> None:
        self.fail, self.texts = fail, []

    def send(self, text: str) -> None:
        if self.fail:
            raise NotifyError("down")
        self.texts.append(text)


def test_the_reminder_is_sent_once_a_week(tmp_path: Path) -> None:
    alerts, notifier = Alerts("PAPER", tmp_path / "alerts.jsonl"), FakeNotifier()
    up = LinkMonitor.up(T0).status()
    sunday = dt.datetime(2026, 11, 23, 2, 0, tzinfo=UTC)
    assert login.login_alerts(up, sunday, alerts, notifier) == ["ibkr-weekly-login-2026-11-22"]
    assert login.login_alerts(up, sunday + dt.timedelta(hours=1), alerts, notifier) == []
    assert len(notifier.texts) == 1 and "IBKR weekly login due" in notifier.texts[0]
    assert login.login_alerts(up, sunday + dt.timedelta(days=7), alerts) == ["ibkr-weekly-login-2026-11-29"]


def test_the_down_alert_waits_and_is_told_once_per_outage(tmp_path: Path) -> None:
    alerts = Alerts("LIVE", tmp_path / "alerts.jsonl")
    link = LinkMonitor.up(T0)
    link.system(1100, T0)
    assert login.login_alerts(link.status(), T0 + dt.timedelta(minutes=9), alerts) == []  # a nightly restart passes
    first = login.login_alerts(link.status(), T0 + dt.timedelta(minutes=10), alerts)
    assert first == [f"ibkr-gateway-down-{T0:%Y%m%dT%H%M%SZ}"]
    assert login.login_alerts(link.status(), T0 + dt.timedelta(minutes=30), alerts) == []
    [alert] = alerts.all()
    assert alert.urgent and "1100" in alert.text and "resting stops stay at IBKR" in alert.text
    link.system(1102, T0 + dt.timedelta(minutes=40))
    assert login.login_alerts(link.status(), T0 + dt.timedelta(hours=2), alerts) == []  # readable: no alert
    later = T0 + dt.timedelta(hours=3)
    link.disconnected(later)
    assert login.login_alerts(link.status(), later + dt.timedelta(minutes=10), alerts) == [
        f"ibkr-gateway-down-{later:%Y%m%dT%H%M%SZ}"]  # a new outage, a new alert


def test_a_failed_delivery_never_raises_and_keeps_the_alert(tmp_path: Path) -> None:
    alerts = Alerts("PAPER", tmp_path / "alerts.jsonl")
    down = LinkMonitor(T0).status()
    assert login.login_alerts(down, T0 + dt.timedelta(minutes=15), alerts, FakeNotifier(fail=True))
    assert [a.alert_id for a in alerts.pending()] == [f"ibkr-gateway-down-{T0:%Y%m%dT%H%M%SZ}"]
    sim = Alerts("DEV")
    assert login.login_alerts(down, T0 + dt.timedelta(minutes=15), sim, FakeNotifier())  # deliver refuses DEV: no raise
