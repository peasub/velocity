"""Read-only wiring and the loopback rule (S13-P04 acceptance 1 and 2; ARCHITECTURE §2.1; ADR-016 rule 2, ADR-017
rule 2, ADR-014 rule 3, ADR-002 rule 4).

- DEV, BACKTEST and LIVE_READ_ONLY build no writer object; PAPER and LIVE build one, only through
  `velocity.broker.wiring` (the AST half is in test_broker_imports.py).
- LIVE and LIVE_READ_ONLY refuse a non-loopback ``broker.host`` when the settings load.
- LIVE is never the default: a missing or ambiguous mode fails closed.

Account ids are made up; the receipt key is a fake (ADR-002 rule 7). Nothing connects: the client is fake_ib.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import inspect
import re
import shutil
from pathlib import Path
from types import MappingProxyType

import pytest
from fake_ib import API, FakeIB

from velocity.broker import ibkr, wiring
from velocity.broker.ibkr import IbkrReader, IbkrWriter
from velocity.config import ConfigError, Mode, load
from velocity.config.loader import LOOPBACK_MODES, RECEIPT_KEY, is_loopback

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


def wire(s: object, client: object | None = None):
    return wiring.broker_for(s, client=client, now=lambda: NOW, session_start=lambda: OPEN,  # type: ignore[arg-type]
                             api=API)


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
    assert built == []


def test_live_read_only_builds_a_reader_and_no_writer(cfg: Path, local: Path, built: list[object]) -> None:
    ib = FakeIB(client_id=31)
    b = wire(settings(Mode.LIVE_READ_ONLY, cfg, local), ib)
    assert isinstance(b.reader, IbkrReader) and b.writer is None
    assert built == []  # not built and thrown away: never constructed
    for name in ("place", "cancel", "amend"):
        assert not hasattr(b.reader, name) and not hasattr(b, name)
    assert ib.sent == []


@pytest.mark.parametrize("mode", [Mode.PAPER, Mode.LIVE])
def test_paper_and_live_build_one_writer_through_the_wiring(mode: Mode, cfg: Path, local: Path,
                                                            built: list[object]) -> None:
    ib = FakeIB(client_id=CLIENT_IDS[mode])
    b = wire(settings(mode, cfg, local), ib)
    assert isinstance(b.reader, IbkrReader) and isinstance(b.writer, IbkrWriter)
    assert built == [b.writer]
    assert b.writer.client_id == CLIENT_IDS[mode] and b.writer.contract_of == b.reader.contract
    assert ib.sent == []  # building sends nothing


@pytest.mark.parametrize("mode", [Mode.PAPER, Mode.LIVE_READ_ONLY, Mode.LIVE])
def test_a_connection_on_another_client_id_is_refused(mode: Mode, cfg: Path, local: Path, built: list[object]) -> None:
    with pytest.raises(wiring.BrokerWiringError, match="client_id"):
        wire(settings(mode, cfg, local), FakeIB(client_id=17))
    assert built == []


@pytest.mark.parametrize("mode", [Mode.PAPER, Mode.LIVE_READ_ONLY, Mode.LIVE])
def test_a_connected_mode_without_a_client_or_clock_is_refused(mode: Mode, cfg: Path, local: Path) -> None:
    s = settings(mode, cfg, local)
    with pytest.raises(wiring.BrokerWiringError):
        wiring.broker_for(s, client=None, now=lambda: NOW, session_start=lambda: OPEN)
    with pytest.raises(wiring.BrokerWiringError):
        wiring.broker_for(s, client=FakeIB(client_id=CLIENT_IDS[mode]), session_start=lambda: OPEN)


def test_only_loaded_settings_with_a_known_mode_wire(cfg: Path, local: Path, built: list[object]) -> None:
    """There is no mode argument and no default (ADR-002 rule 4): an object that only looks like settings fails."""
    s = settings(Mode.LIVE, cfg, local)
    look_alike = type("Settings", (), {"mode": Mode.LIVE, "get": s.get})()
    for bad in (None, "LIVE", Mode.LIVE, look_alike, dataclasses.replace(s, mode="LIVE")):
        with pytest.raises(wiring.BrokerWiringError):
            wire(bad, FakeIB(client_id=31))
    assert built == []
    params = inspect.signature(wiring.broker_for).parameters
    assert params["settings"].default is inspect.Parameter.empty and "mode" not in params


def test_the_wiring_checks_the_loopback_host_again(cfg: Path, local: Path, built: list[object]) -> None:
    s = settings(Mode.LIVE, cfg, local)
    sections = dict(s.sections)
    sections["broker"] = MappingProxyType({**s.sections["broker"], "host": "10.0.0.238"})
    with pytest.raises(wiring.BrokerWiringError, match="own machine"):
        wire(dataclasses.replace(s, sections=MappingProxyType(sections)), FakeIB(client_id=31))
    assert built == []


def test_the_mode_tables_agree() -> None:
    assert wiring.WRITER_MODES < wiring.READER_MODES == frozenset(m for m in Mode if m.connects)
    assert wiring.WRITER_MODES == {Mode.PAPER, Mode.LIVE}
    assert LOOPBACK_MODES == {Mode.LIVE_READ_ONLY, Mode.LIVE} == {m for m in Mode if m.live_contract}


# -- acceptance 2: the loopback rule at load ----------------------------------------------------------------------


@pytest.mark.parametrize("mode", [Mode.LIVE_READ_ONLY, Mode.LIVE])
@pytest.mark.parametrize("host", ["10.0.0.238", "192.168.1.20", "0.0.0.0", "localhost", "127.0.0.1 ", "imac.local",
                                  "::ffff:10.0.0.1", "8.8.8.8"])
def test_live_modes_refuse_a_non_loopback_host_at_load(mode: Mode, host: str, cfg: Path, local: Path) -> None:
    set_host(cfg, mode, host)
    with pytest.raises(ConfigError, match="broker.host must be a loopback address"):
        settings(mode, cfg, local)


@pytest.mark.parametrize("mode", [Mode.LIVE_READ_ONLY, Mode.LIVE])
@pytest.mark.parametrize("host", ["127.0.0.1", "::1", "127.0.0.2"])
def test_live_modes_take_a_loopback_host(mode: Mode, host: str, cfg: Path, local: Path) -> None:
    set_host(cfg, mode, host)
    assert settings(mode, cfg, local).get("broker", "host") == host


def test_paper_keeps_its_lan_host_until_s17(cfg: Path, local: Path) -> None:
    """ADR-014 rule 3 (PROPOSED): the paper Gateway accepts the laptop for read-only research until S17."""
    assert not is_loopback(settings(Mode.PAPER, cfg, local).get("broker", "host"))  # config/paper.toml today


def test_the_committed_live_files_are_loopback(cfg: Path, local: Path) -> None:
    for mode in (Mode.LIVE_READ_ONLY, Mode.LIVE):
        assert is_loopback(settings(mode, cfg, local).get("broker", "host"))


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
