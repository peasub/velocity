"""Which broker objects exist in each mode (S13-P04; ARCHITECTURE §2.1's wiring table; ADR-016 rule 2, ADR-017
rule 2, ADR-002 rule 4, ADR-014 rule 3).

| Mode | Reader | Writer |
|---|---|---|
| DEV, BACKTEST | none (no client may be given) | none |
| PAPER | `IbkrReader` | `IbkrWriter` |
| LIVE_READ_ONLY | `IbkrReader` | **none: no writer object is constructed** |
| LIVE | `IbkrReader` | `IbkrWriter` |

- This is the one place an `IbkrWriter` is built: an AST test fails any other module outside ``velocity/broker``
  that names it, and any module but ``ibkr.py`` that calls an order method (tests/velocity/test_broker_imports.py).
- The mode comes only from the loaded, frozen `Settings` (ADR-002 rule 4: the file, the command line and, for LIVE,
  ``--live`` already agree there). There is no mode argument, no default and no ``read_only`` flag; anything that is
  not a `Settings` with a known `Mode` fails closed.
- Read-only never rests on IBKR's switch alone: in LIVE_READ_ONLY the Read-Only API switch is on at the Gateway
  **and** Velocity holds no object that can send (ARCHITECTURE §2.1's two guards).
- Defence in depth: the loopback host (ADR-014 rule 3) and the mode's one ``broker.client_id`` (ADR-017 rule 7) are
  checked again here against the connection handed in.
- Nothing here connects: ``client`` is the connected ib_async ``IB`` the Gateway connection (S13-P05) owns.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from typing import Any, Callable

from velocity.broker.ibkr import IbkrReader, IbkrWriter
from velocity.broker.reader import BrokerReader
from velocity.broker.writer import BrokerWriter
from velocity.config.loader import LOOPBACK_MODES, Mode, Settings, is_loopback

READER_MODES = frozenset({Mode.PAPER, Mode.LIVE_READ_ONLY, Mode.LIVE})
WRITER_MODES = frozenset({Mode.PAPER, Mode.LIVE})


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
               api: Any = None) -> Broker:
    """The reader and writer the mode allows, over ``client`` (§2.1). Raises `BrokerWiringError` on any doubt."""
    if type(settings) is not Settings or type(settings.mode) is not Mode:
        raise BrokerWiringError("broker objects are built only from loaded Settings with a known mode (SC-8)")
    mode = settings.mode
    if mode not in READER_MODES:
        if client is not None:
            raise BrokerWiringError(f"{mode.value} never connects to IBKR, yet a client was given")
        return Broker(mode, None, None)
    if client is None or now is None or session_start is None:
        raise BrokerWiringError(f"{mode.value} needs the Gateway client, a clock and the session start")
    if mode in LOOPBACK_MODES and not is_loopback(settings.get("broker", "host")):
        raise BrokerWiringError(f"{mode.value} reaches only a Gateway on its own machine (ADR-014 rule 3)")
    client_id = settings.get("broker", "client_id")
    if getattr(getattr(client, "client", None), "clientId", None) != client_id:
        raise BrokerWiringError(f"the connection does not use {mode.value}'s broker.client_id (ADR-017 rule 7)")
    reader = IbkrReader(client, now=now, session_start=session_start, api=api)
    if mode not in WRITER_MODES:
        return Broker(mode, reader, None)  # LIVE_READ_ONLY: no writer object exists (ADR-016 rule 2)
    writer = IbkrWriter(client, client_id, contract_of=reader.contract, now=now, connected=connected, api=api)
    return Broker(mode, reader, writer)
