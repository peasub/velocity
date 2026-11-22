"""Which broker objects exist in each mode (S13-P04; ARCHITECTURE §2.1's wiring table; ADR-016 rule 2, ADR-017
rules 1 and 7, ADR-002 rule 4, ADR-014 rule 3).

| Mode | Reader | Writer |
|---|---|---|
| DEV, BACKTEST | none (no client may be given) | none |
| PAPER | `IbkrReader` | `IbkrWriter` |
| LIVE_READ_ONLY | `IbkrReader` | **none: no writer object is constructed** |
| LIVE | `IbkrReader` | `IbkrWriter` |

- This is the one place an `IbkrWriter` is built: an AST test fails any module but ``ibkr.py`` (which defines it)
  and this one that names it, and any module but ``ibkr.py`` that names an order method
  (tests/velocity/test_broker_imports.py).
- The mode comes only from `Settings` that ``load()`` returned, unchanged (``velocity.config.loader.is_loaded``;
  Juno's review, P2-3): ADR-002 rule 4's checks (the file, the command line and, for LIVE, ``--live``) ran on that
  very object, and a ``dataclasses.replace`` copy is refused. There is no mode argument, no default and no
  ``read_only`` flag; anything else fails closed.
- Read-only never rests on IBKR's switch alone: in LIVE_READ_ONLY the Read-Only API switch is on at the Gateway
  **and** Velocity holds no object that can send; the reader keeps only the client's read calls (`ReadOnlyIB`,
  review P2-4). These are ARCHITECTURE §2.1's two guards.
- **The connection handed in is checked against the settings** (review P2-1): its host and port must be the mode's
  ``broker.host`` and ``broker.port``, and its client id the mode's ``broker.client_id`` (ADR-017 rule 7).
- **Loopback** (ADR-014 rule 3, ADR-017 rule 1; review P2-2): every connected mode reaches only a Gateway on its own
  machine, and so does **every writer**. PAPER joined the loader's ``LOOPBACK_MODES`` in S13-P05 (Juno's S13-P04
  review R2-5): ``config/paper.toml`` names ``127.0.0.1``. The read-only research scripts connect themselves with
  ``readonly=True`` and their own ``--host``; they never read these settings.
- **The link state is required** in every connected mode (review P1-1): the client's ``isConnected()`` does not know
  IBKR's 1100 (the Gateway up, IBKR lost). The reader gets ``connected`` (the link readable) and, in PAPER and LIVE,
  the writer gets ``send_ready`` (the link ``CONNECTED``: after a reconnect or a 1102 only once a fresh read of open
  orders came back; ARCHITECTURE §5.1 rule 5, S13-P05). LIVE_READ_ONLY has no writer, so no send gate either.
- Nothing here connects: ``client`` is the connected ib_async ``IB`` the Gateway connection owns
  (`velocity.broker.gateway.GatewayConnection`, which calls this once and keeps its `Broker` across reconnects).
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from typing import Any, Callable

from velocity.broker.ibkr import WRITER_MODES, IbkrReader, IbkrWriter
from velocity.broker.reader import BrokerReader
from velocity.broker.writer import BrokerWriter
from velocity.config.loader import Mode, Settings, is_loaded, is_loopback

READER_MODES = frozenset({Mode.PAPER, Mode.LIVE_READ_ONLY, Mode.LIVE})  # WRITER_MODES (PAPER, LIVE) is ibkr's


class BrokerWiringError(RuntimeError):
    """The broker objects cannot be built for these settings; the process must not start."""


@dataclass(frozen=True)
class Broker:
    """The broker objects of one process. ``writer`` is None in every mode that may not send."""

    mode: Mode
    reader: BrokerReader | None
    writer: BrokerWriter | None


def broker_for(settings: Settings, *, client: Any = None, now: Callable[[], dt.datetime] | None = None,
               session_start: Callable[[], dt.datetime] | None = None, connected: Callable[[], bool] | None = None,
               send_ready: Callable[[], bool] | None = None, api: Any = None) -> Broker:
    """The reader and writer the mode allows, over ``client`` (§2.1). Raises `BrokerWiringError` on any doubt."""
    if type(settings) is not Settings or type(settings.mode) is not Mode or not is_loaded(settings):
        raise BrokerWiringError("broker objects are built only from the Settings load() returned, unchanged "
                                "(SC-8, ADR-002 rule 4)")
    mode = settings.mode
    if mode not in READER_MODES:
        if client is not None or connected is not None or send_ready is not None:
            raise BrokerWiringError(f"{mode.value} never connects to IBKR, yet a client or link state was given")
        return Broker(mode, None, None)
    if client is None or now is None or session_start is None or not callable(connected):
        raise BrokerWiringError(f"{mode.value} needs the Gateway client, its link state, a clock and the session start")
    if mode in WRITER_MODES and not callable(send_ready):
        raise BrokerWiringError(f"{mode.value} needs the link's send gate for its writer (S13-P05): after a reconnect "
                                "reads start before sends, which wait for a fresh read of open orders")
    if mode not in WRITER_MODES and send_ready is not None:
        raise BrokerWiringError(f"{mode.value} builds no writer, so it takes no send gate (ADR-016 rule 2)")
    session = getattr(client, "client", None)
    host, port = settings.get("broker", "host"), settings.get("broker", "port")
    if getattr(session, "host", None) != host or getattr(session, "port", None) != port:
        raise BrokerWiringError(f"the connection is not to {mode.value}'s broker.host and broker.port")
    # Every connected mode is a live one (LOOPBACK_MODES) or builds a writer (WRITER_MODES): each needs loopback.
    if not is_loopback(session.host):
        raise BrokerWiringError(f"{mode.value} reaches only a Gateway on its own machine (ADR-014 rule 3, ADR-017 "
                                "rule 1); a LAN address is for the read-only research scripts only")
    client_id = settings.get("broker", "client_id")
    if getattr(session, "clientId", None) != client_id:
        raise BrokerWiringError(f"the connection does not use {mode.value}'s broker.client_id (ADR-017 rule 7)")
    reader = IbkrReader(client, now=now, session_start=session_start, connected=connected, api=api)
    if mode not in WRITER_MODES:
        return Broker(mode, reader, None)  # LIVE_READ_ONLY: no writer object exists (ADR-016 rule 2)
    try:
        writer = IbkrWriter(client, client_id=client_id, mode=mode, contract_of=reader.contract, now=now,
                            connected=send_ready, api=api)  # type: ignore[arg-type]  # callable: checked above
    except ValueError as exc:  # the writer's own checks: loopback, one writer per connection
        raise BrokerWiringError(str(exc)) from None
    return Broker(mode, reader, writer)
