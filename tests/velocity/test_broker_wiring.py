"""Read-only wiring and the loopback rule (S13-P04 acceptance 1 and 2; ARCHITECTURE §2.1; ADR-016 rule 2, ADR-017
rule 2, ADR-014 rule 3, ADR-002 rule 4).

- DEV, BACKTEST and LIVE_READ_ONLY build no writer object; PAPER and LIVE build one, only through
  `velocity.broker.wiring` (the AST half is in test_broker_imports.py).
- PAPER, LIVE and LIVE_READ_ONLY refuse a non-loopback ``broker.host`` when the settings load (PAPER since S13-P05,
  Juno's S13-P04 review R2-5); the wiring checks the connection's own host, port and client id, and every writer
  needs a loopback host (Juno's review, P2-1, P2-2).
- The wiring gives the reader the link state and the writer the send gate (P1-1; S13-P05), takes only Settings that
  load() returned (P2-3) and gives the reader the client's read calls only (P2-4).
- LIVE is never the default: a missing or ambiguous mode fails closed.

Account ids are made up; the receipt key is a fake (ADR-002 rule 7). Nothing connects: the client is fake_ib.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import inspect
import re
import shutil
from decimal import Decimal
from pathlib import Path
from types import MappingProxyType, SimpleNamespace

import pytest
from fake_ib import API, FakeIB

from velocity.broker import ibkr, wiring
from velocity.broker import types as t
from velocity.broker.ibkr import IbkrReader, IbkrWriter, ReadOnlyIB
from velocity.config import ConfigError, Mode, load, loader
from velocity.config.loader import LOOPBACK_MODES, PORTS, RECEIPT_KEY, is_loaded, is_loopback

ROOT = Path(__file__).resolve().parents[2]
UTC = dt.timezone.utc
NOW = dt.datetime(2026, 10, 12, 15, 0, tzinfo=UTC)
OPEN = dt.datetime(2026, 10, 12, 13, 30, tzinfo=UTC)
SECRETS = (lambda name: "fake-receipt-key-for-tests-only-0123456789" if name == RECEIPT_KEY else "fake-secret-value")
CLIENT_IDS = {Mode.PAPER: 21, Mode.LIVE_READ_ONLY: 31, Mode.LIVE: 31}  # config/*.toml


@pytest.fixture()
def cfg(tmp_path: Path) -> Path:
    d = tmp_path / "config"
    shutil.copytree(ROOT / "config", d)
    return d


@pytest.fixture()
def local(tmp_path: Path) -> Path:
    p = tmp_path / "settings.toml"
    p.write_text('[account]\npaper_allow_list = ["DU0000001"]\nlive_allow_list = ["U0000001"]\n', encoding="utf-8")
    return p


def settings(mode: Mode, cfg: Path, local: Path):
    return load(mode, live_flag=mode is Mode.LIVE, config_dir=cfg, local_path=local, secrets=SECRETS)


def set_host(cfg: Path, mode: Mode, host: str) -> None:
    path = cfg / mode.file
    text, n = re.subn(r'(?m)^host = .*$', lambda _: f'host = "{host}"', path.read_text(encoding="utf-8"))
    assert n == 1
    path.write_text(text, encoding="utf-8")


@pytest.fixture()
def built(monkeypatch: pytest.MonkeyPatch) -> list[object]:
    """Every IbkrWriter constructed while the test runs."""
    made: list[object] = []
    original = IbkrWriter.__post_init__

    def counting(self: IbkrWriter) -> None:
        made.append(self)
        original(self)

    monkeypatch.setattr(IbkrWriter, "__post_init__", counting)
    return made


def up() -> bool:
    return True


def wire(s: object, client: object | None = None, connected: object = up):
    """The wiring over ``client``, with ``connected`` as the reader's link state and, in PAPER and LIVE, the writer's
    send gate."""
    gate = connected if client is not None and getattr(s, "mode", None) in wiring.WRITER_MODES else None
    return wiring.broker_for(s, client=client, now=lambda: NOW, session_start=lambda: OPEN,  # type: ignore[arg-type]
                             connected=connected if client is not None else None, send_ready=gate,  # type: ignore
                             api=API)


def gateway(mode: Mode, **kw: object) -> FakeIB:
    """A fake client connected as the mode's settings say: loopback, the mode's port and client id."""
    base: dict[str, object] = dict(client_id=CLIENT_IDS[mode], host="127.0.0.1", port=PORTS[mode])
    base.update(kw)
    return FakeIB(**base)  # type: ignore[arg-type]


def loopback_settings(mode: Mode, cfg: Path, local: Path):
    """The mode's settings with broker.host at 127.0.0.1 (every committed connected file names it since S13-P05)."""
    set_host(cfg, mode, "127.0.0.1")
    return settings(mode, cfg, local)


# -- acceptance 1: who builds a writer ----------------------------------------------------------------------------


@pytest.mark.parametrize("mode", [Mode.DEV, Mode.BACKTEST])
def test_dev_and_backtest_build_no_broker_object(mode: Mode, cfg: Path, local: Path, built: list[object]) -> None:
    b = wire(settings(mode, cfg, local))
    assert (b.mode, b.reader, b.writer) == (mode, None, None)
    assert built == []


@pytest.mark.parametrize("mode", [Mode.DEV, Mode.BACKTEST])
def test_dev_and_backtest_refuse_a_client(mode: Mode, cfg: Path, local: Path, built: list[object]) -> None:
    with pytest.raises(wiring.BrokerWiringError, match="never connects"):
        wire(settings(mode, cfg, local), FakeIB())
    with pytest.raises(wiring.BrokerWiringError, match="never connects"):
        wiring.broker_for(settings(mode, cfg, local), connected=up)
    with pytest.raises(wiring.BrokerWiringError, match="never connects"):
        wiring.broker_for(settings(mode, cfg, local), send_ready=up)
    assert built == []


def test_live_read_only_builds_a_reader_and_no_writer(cfg: Path, local: Path, built: list[object]) -> None:
    ib = gateway(Mode.LIVE_READ_ONLY)
    b = wire(settings(Mode.LIVE_READ_ONLY, cfg, local), ib)
    assert isinstance(b.reader, IbkrReader) and b.writer is None
    assert built == []  # not built and thrown away: never constructed
    for name in ("place", "cancel", "amend"):
        assert not hasattr(b.reader, name) and not hasattr(b, name)
    assert ib.sent == []


@pytest.mark.parametrize("mode", [Mode.PAPER, Mode.LIVE])
def test_paper_and_live_build_one_writer_through_the_wiring(mode: Mode, cfg: Path, local: Path,
                                                            built: list[object]) -> None:
    ib = gateway(mode)
    b = wire(loopback_settings(mode, cfg, local), ib)
    assert isinstance(b.reader, IbkrReader) and isinstance(b.writer, IbkrWriter)
    assert built == [b.writer]
    assert b.writer.client_id == CLIENT_IDS[mode] and b.writer.contract_of == b.reader.contract
    assert b.writer.mode is mode and b.reader.connected is up and b.writer.connected is up
    assert ib.sent == []  # building sends nothing


@pytest.mark.parametrize("mode", [Mode.PAPER, Mode.LIVE_READ_ONLY, Mode.LIVE])
def test_a_connection_on_another_client_id_is_refused(mode: Mode, cfg: Path, local: Path, built: list[object]) -> None:
    with pytest.raises(wiring.BrokerWiringError, match="client_id"):
        wire(loopback_settings(mode, cfg, local), gateway(mode, client_id=17))
    assert built == []


@pytest.mark.parametrize("mode", [Mode.PAPER, Mode.LIVE_READ_ONLY, Mode.LIVE])
def test_a_connected_mode_without_a_client_clock_or_link_state_is_refused(mode: Mode, cfg: Path, local: Path,
                                                                          built: list[object]) -> None:
    s = loopback_settings(mode, cfg, local)
    ok = dict(client=gateway(mode), now=lambda: NOW, session_start=lambda: OPEN, connected=up, api=API)
    if mode in wiring.WRITER_MODES:
        ok["send_ready"] = up
    for missing in ("client", "now", "session_start", "connected") + (("send_ready",) if "send_ready" in ok else ()):
        with pytest.raises(wiring.BrokerWiringError, match="needs"):
            wiring.broker_for(s, **{**ok, missing: None})  # type: ignore[arg-type]
    for value_not_state in ("connected", "send_ready"):
        if value_not_state in ok:
            with pytest.raises(wiring.BrokerWiringError, match="needs"):
                wiring.broker_for(s, **{**ok, value_not_state: True})  # type: ignore[arg-type]  # not the live state
    if mode not in wiring.WRITER_MODES:
        with pytest.raises(wiring.BrokerWiringError, match="no writer, so it takes no send gate"):
            wiring.broker_for(s, **{**ok, "send_ready": up})  # type: ignore[arg-type]
    assert built == []
    assert wiring.broker_for(s, **ok).reader is not None  # type: ignore[arg-type]  # the full set wires


def test_only_loaded_settings_with_a_known_mode_wire(cfg: Path, local: Path, built: list[object]) -> None:
    """There is no mode argument and no default (ADR-002 rule 4): an object that only looks like settings fails."""
    s = settings(Mode.LIVE, cfg, local)
    look_alike = type("Settings", (), {"mode": Mode.LIVE, "get": s.get})()
    for bad in (None, "LIVE", Mode.LIVE, look_alike, dataclasses.replace(s, mode="LIVE")):
        with pytest.raises(wiring.BrokerWiringError):
            wire(bad, gateway(Mode.LIVE))
    assert built == []
    params = inspect.signature(wiring.broker_for).parameters
    assert params["settings"].default is inspect.Parameter.empty and "mode" not in params


def test_only_the_settings_load_returned_wire(cfg: Path, local: Path, built: list[object]) -> None:
    """Juno's review, P2-3: a copy of loaded settings with the mode changed would wire a LIVE writer that never passed
    load()'s checks (no --live). Any copy, even an unchanged one, and any overwritten field are refused."""
    paper = loopback_settings(Mode.PAPER, cfg, local)
    live = settings(Mode.LIVE, cfg, local)
    assert is_loaded(paper) and is_loaded(live)
    as_live = dataclasses.replace(paper, mode=Mode.LIVE)
    assert type(as_live.mode) is Mode and not is_loaded(as_live)
    sections = dict(live.sections)
    sections["broker"] = MappingProxyType({**live.sections["broker"], "host": "10.0.0.238"})
    for bad in (as_live, dataclasses.replace(live), dataclasses.replace(live, sections=MappingProxyType(sections))):
        with pytest.raises(wiring.BrokerWiringError, match="load"):
            wire(bad, gateway(Mode.LIVE))
    overwritten = settings(Mode.PAPER, cfg, local)
    object.__setattr__(overwritten, "mode", Mode.LIVE)
    with pytest.raises(wiring.BrokerWiringError, match="load"):
        wire(overwritten, gateway(Mode.LIVE))
    assert built == []
    assert isinstance(wire(live, gateway(Mode.LIVE)).writer, IbkrWriter)  # the loaded object itself wires


@pytest.mark.parametrize("equal", [True, False])
def test_overwritten_sections_on_loaded_settings_are_refused(equal: bool, cfg: Path, local: Path,
                                                             built: list[object]) -> None:
    """Juno's review, R2-3 (G3): is_loaded compares the sections object too, so overwritten sections are refused, an
    equal copy as well as one that moves broker.host (its docstring: only mode and sections are compared)."""
    live = settings(Mode.LIVE, cfg, local)
    sections = dict(live.sections)
    if not equal:
        sections["broker"] = MappingProxyType({**live.sections["broker"], "port": 4002})
    object.__setattr__(live, "sections", MappingProxyType(sections))
    assert not is_loaded(live)
    with pytest.raises(wiring.BrokerWiringError, match="load"):
        wire(live, gateway(Mode.LIVE, port=live.get("broker", "port")))
    assert built == []


@pytest.mark.parametrize("mode, change", [
    (Mode.LIVE, dict(host="10.0.0.238")), (Mode.LIVE, dict(host="127.0.0.2")), (Mode.LIVE, dict(port=4002)),
    (Mode.LIVE_READ_ONLY, dict(host="10.0.0.238")), (Mode.LIVE_READ_ONLY, dict(port=4002)),
    (Mode.PAPER, dict(port=4001)), (Mode.PAPER, dict(host="10.0.0.238")),
])
def test_the_connection_handed_in_must_be_the_settings_gateway(mode: Mode, change: dict[str, object], cfg: Path,
                                                               local: Path, built: list[object]) -> None:
    """Juno's review, P2-1: the host and port are checked against the client, not only the settings. LIVE over a LAN
    client, or PAPER over the live port 4001, builds nothing."""
    ib = gateway(mode, **change)
    with pytest.raises(wiring.BrokerWiringError, match="broker.host and broker.port"):
        wire(loopback_settings(mode, cfg, local), ib)
    assert built == [] and ib.sent == []


@pytest.mark.parametrize("mode", [Mode.PAPER, Mode.LIVE_READ_ONLY, Mode.LIVE])
def test_a_connected_mode_refuses_a_lan_client_even_if_it_matched(mode: Mode, cfg: Path, local: Path,
                                                                  built: list[object],
                                                                  monkeypatch: pytest.MonkeyPatch) -> None:
    """The loopback check reads the connection's own host: were the loader's check missed (here switched off for the
    load only), a LAN client still fails. PAPER too since S13-P05 (Juno's S13-P04 review P2-2 and R2-5): ADR-017 rule
    1 keeps every order path on the Gateway's own machine."""
    monkeypatch.setattr(loader, "LOOPBACK_MODES", frozenset())
    set_host(cfg, mode, "10.0.0.238")
    s = settings(mode, cfg, local)
    monkeypatch.undo()
    ib = gateway(mode, host="10.0.0.238")
    with pytest.raises(wiring.BrokerWiringError, match=f"{mode.value} reaches only a Gateway on its own machine"):
        wire(s, ib)
    assert built == [] and ib.sent == []


def test_a_writer_refuses_a_lan_client_by_itself() -> None:
    """Juno's S13-P04 review, P2-2: the writer's own check, behind the loader's and the wiring's."""
    ib = gateway(Mode.PAPER, host="10.0.0.238")
    with pytest.raises(ValueError, match="loopback"):
        IbkrWriter(ib, client_id=21, mode=Mode.PAPER, contract_of=lambda c: None, now=lambda: NOW, connected=up,
                   api=API)
    assert ib.sent == []


@pytest.mark.parametrize("mode", [Mode.PAPER, Mode.LIVE_READ_ONLY, Mode.LIVE])
def test_the_wired_objects_hold_the_link_state(mode: Mode, cfg: Path, local: Path) -> None:
    """Juno's review, P1-1: the client's isConnected() is still true during IBKR's 1100, so the wiring hands the link
    state to the reader as well as the writer. With it down, every read raises and nothing is sent."""
    ib = gateway(mode, values=[SimpleNamespace(account="DU0000001", tag=tag, value="5", currency="USD", modelCode="")
                               for tag in ("TotalCashValue", "SettledCash", "NetLiquidation")])
    link = [True]
    b = wire(loopback_settings(mode, cfg, local), ib, connected=lambda: link[0])
    assert b.reader is not None and b.reader.account().cash == 5
    link[0] = False
    assert ib.isConnected()  # the socket is up; IBKR is not
    for read in (b.reader.account, b.reader.positions, b.reader.open_orders, b.reader.completed_orders,
                 lambda: b.reader.executions(OPEN), lambda: b.reader.contract(4242)):
        with pytest.raises(ConnectionError):
            read()
    if b.writer is not None:
        stop = t.OrderIntent(
            intent_id="velpaper-I001", approval_id="A1", decision_id="D1", leg="stop", purpose=t.Purpose.PROTECTIVE,
            con_id=4242, security_id="NYSE:LHX", side=t.Side.SELL, quantity=50, order_type=t.OrderType.STOP,
            tif=t.TimeInForce.GTC, valid_for_session=dt.date(2026, 10, 13), mode=mode.value,
            client_id=CLIENT_IDS[mode], order_id=101, stop=Decimal("95.00"))
        assert b.writer.place(stop) == t.Refused(t.NOT_CONNECTED, NOW)
        assert b.writer.cancel(t.BrokerRef("velpaper-I001", 101, CLIENT_IDS[mode])) == t.Refused(t.NOT_CONNECTED, NOW)
    assert ib.sent == []  # nothing left


@pytest.mark.parametrize("mode", [Mode.PAPER, Mode.LIVE_READ_ONLY, Mode.LIVE])
def test_the_reader_gets_only_the_clients_read_calls(mode: Mode, cfg: Path, local: Path) -> None:
    """Juno's review, P2-4: ``broker.reader.ib.placeOrder`` must not be one attribute away (ARCHITECTURE §2.1)."""
    b = wire(loopback_settings(mode, cfg, local), gateway(mode))
    assert b.reader is not None and type(b.reader.ib) is ReadOnlyIB
    for name in ("placeOrder", "cancelOrder", "reqGlobalCancel", "client", "trades", "sleep", "__dict__"):
        assert not hasattr(b.reader.ib, name), name
    with pytest.raises(AttributeError):
        b.reader.ib.placeOrder = lambda *a: None  # type: ignore[attr-defined]
    with pytest.raises(AttributeError):
        b.reader.ib.isConnected = lambda: True  # type: ignore[method-assign]  # nor can a read call be swapped
    with pytest.raises(dataclasses.FrozenInstanceError):
        b.reader.ib = gateway(mode)  # type: ignore[misc]
    assert set(ibkr.READ_CALLS) == {"isConnected", "managedAccounts", "accountValues", "reqPositions",
                                    "reqAllOpenOrders", "reqCompletedOrders", "reqExecutions", "reqContractDetails",
                                    "reqMarketDataType", "reqTickers",  # pinned to free data (S13-P05)
                                    "ticker",  # a lookup of ib_async's cached Ticker, no request (S13-P05 review P2-1)
                                    "reqMarketRule"}  # a contract's price bands, reference data (S13-P06)


def test_one_connection_gets_one_writer(cfg: Path, local: Path, built: list[object]) -> None:
    """Juno's review, P3-4: a second writer over the same connection would start with an empty duplicate-intent set."""
    s = loopback_settings(Mode.PAPER, cfg, local)
    ib = gateway(Mode.PAPER)
    first = wire(s, ib)
    with pytest.raises(wiring.BrokerWiringError, match="already has a writer"):
        wire(s, ib)
    assert built[0] is first.writer and len(built) == 2  # the second one was refused while it was being built
    assert isinstance(wire(s, gateway(Mode.PAPER)).writer, IbkrWriter)  # another connection gets its own


def test_the_mode_tables_agree() -> None:
    assert wiring.WRITER_MODES is ibkr.WRITER_MODES  # one table: the wiring's and the writer's own refusal
    assert wiring.WRITER_MODES < wiring.READER_MODES == frozenset(m for m in Mode if m.connects)
    assert wiring.WRITER_MODES == {Mode.PAPER, Mode.LIVE}
    assert LOOPBACK_MODES == wiring.READER_MODES  # every connected mode loads only a loopback host (S13-P05)
    assert LOOPBACK_MODES | wiring.WRITER_MODES == wiring.READER_MODES  # so every wired connection is loopback


# -- acceptance 2: the loopback rule at load ----------------------------------------------------------------------


@pytest.mark.parametrize("mode", [Mode.PAPER, Mode.LIVE_READ_ONLY, Mode.LIVE])
@pytest.mark.parametrize("host", ["10.0.0.238", "192.168.1.20", "0.0.0.0", "localhost", "127.0.0.1 ", "imac.local",
                                  "::ffff:10.0.0.1", "8.8.8.8"])
def test_connected_modes_refuse_a_non_loopback_host_at_load(mode: Mode, host: str, cfg: Path, local: Path) -> None:
    set_host(cfg, mode, host)
    with pytest.raises(ConfigError, match="broker.host must be a loopback address"):
        settings(mode, cfg, local)


@pytest.mark.parametrize("mode", [Mode.PAPER, Mode.LIVE_READ_ONLY, Mode.LIVE])
@pytest.mark.parametrize("host", ["127.0.0.1", "::1", "127.0.0.2"])
def test_connected_modes_take_a_loopback_host(mode: Mode, host: str, cfg: Path, local: Path) -> None:
    set_host(cfg, mode, host)
    assert settings(mode, cfg, local).get("broker", "host") == host


def test_the_committed_connected_files_are_loopback(cfg: Path, local: Path) -> None:
    """config/paper.toml names 127.0.0.1 since S13-P05 (Juno's S13-P04 review R2-5): a PAPER process wires only over
    loopback. The read-only research scripts take their own --host and never read it (ADR-014 rule 3)."""
    for mode in (Mode.PAPER, Mode.LIVE_READ_ONLY, Mode.LIVE):
        assert settings(mode, cfg, local).get("broker", "host") == "127.0.0.1"


@pytest.mark.parametrize("value", [None, 127, b"127.0.0.1", "", "127.1", "localhost"])
def test_is_loopback_takes_only_ip_literals(value: object) -> None:
    assert is_loopback(value) is False


# -- LIVE is never the default (ADR-002 rule 4) -------------------------------------------------------------------


@pytest.mark.parametrize("mode, live_flag", [("LIVE", False), ("LIVE_READ_ONLY", True), ("PAPER", True),
                                             (None, False), ("", False), ("live", True), ("LIVE ", True)])
def test_a_missing_or_ambiguous_mode_fails_closed(mode: object, live_flag: bool, cfg: Path, local: Path) -> None:
    with pytest.raises(ConfigError):
        load(mode, live_flag=live_flag, config_dir=cfg, local_path=local, secrets=SECRETS)  # type: ignore[arg-type]


def test_live_needs_its_file_to_say_live(cfg: Path, local: Path) -> None:
    path = cfg / "live.toml"
    path.write_text(path.read_text(encoding="utf-8").replace('mode = "LIVE"', 'mode = "LIVE_READ_ONLY"'),
                    encoding="utf-8")
    with pytest.raises(ConfigError, match="says mode LIVE_READ_ONLY"):
        load(Mode.LIVE, live_flag=True, config_dir=cfg, local_path=local, secrets=SECRETS)


def test_the_loader_has_no_default_mode() -> None:
    assert inspect.signature(load).parameters["mode"].default is inspect.Parameter.empty
    assert inspect.signature(load).parameters["live_flag"].default is False


def test_building_the_wiring_never_imports_ib_async_in_dev(cfg: Path, local: Path) -> None:
    """The lazy import (ADR-015, S13-P04): only an adapter built without an injected api imports the client."""
    called: list[bool] = []
    original = ibkr._api
    try:
        ibkr._api = lambda: called.append(True) or original()  # type: ignore[assignment]
        wiring.broker_for(settings(Mode.DEV, cfg, local))
    finally:
        ibkr._api = original  # type: ignore[assignment]
    assert called == []
