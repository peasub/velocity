"""What risk reads, through sources wired in at start and never passed by a caller (S12-P02; ARCHITECTURE §4.3).

- ``ExposureSource.exposure()``: risk's own view of the account: shares held, orders still working, cash, and the
  session it reflects. Backtest: ``velocity.engine.runner.SimExposure`` over the simulator. Paper and live (S13):
  the broker's positions and open orders plus the ledger's approved, not yet terminal intents.
- ``ContractSource.contract(security_id)``: the contract facts the US-only and USD-only vetoes check (SC-2, SC-6).
  Backtest: ``KnownContracts`` from the resolved universe; paper and live (S13): ``BrokerReader.contract(con_id)``.
- ``AccountSource.account_id()``: the connected account, read fresh for every review in PAPER, LIVE_READ_ONLY and
  LIVE (RK-5). The full id stays inside ``velocity.risk``: no reason text or record ever holds it (ADR-002 rule 7).
- ``ReviewLedger``: the append-only ledger (``velocity.ledger.AppendLog``) that every review is written to before
  risk returns it (ADR-016 rule 3).
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Iterable, Iterator, Mapping, Protocol

from velocity.orchestrator.types import WorkingOrder


@dataclass(frozen=True)
class Exposure:
    """The account as risk sees it at a session's close. A working order counts as if filled for every limit."""

    session: dt.date
    holdings: Mapping[str, int]
    working: Mapping[str, tuple[WorkingOrder, ...]]
    cash: Decimal

    def __post_init__(self) -> None:
        if type(self.session) is not dt.date:
            raise ValueError("an exposure names the session it reflects, as a date")
        held = dict(self.holdings)
        if not all(isinstance(s, str) and type(q) is int and q >= 0 for s, q in held.items()):
            raise ValueError("holdings are whole numbers of shares, never negative (SC-1)")
        working = {s: tuple(o) for s, o in self.working.items()}
        if not all(type(o) is WorkingOrder for orders in working.values() for o in orders):
            raise ValueError("working orders are WorkingOrder values")
        if type(self.cash) is not Decimal or not self.cash.is_finite():
            raise ValueError("cash is a finite Decimal (ADR-007)")
        object.__setattr__(self, "holdings", {s: q for s, q in held.items() if q})
        object.__setattr__(self, "working", working)

    def held(self, security_id: str) -> int:
        return self.holdings.get(security_id, 0)

    def orders(self, security_id: str, leg: str) -> tuple[WorkingOrder, ...]:
        return tuple(o for o in self.working.get(security_id, ()) if o.leg == leg)


class ExposureSource(Protocol):
    def exposure(self) -> Exposure: ...


@dataclass(frozen=True)
class Contract:
    """The facts the contract vetoes need (ARCHITECTURE §3.1 check 3; ADR-009)."""

    security_id: str
    sec_type: str
    currency: str
    primary_exchange: str
    con_id: int | None = None


class ContractSource(Protocol):
    def contract(self, security_id: str) -> Contract | None: ...


@dataclass(frozen=True)
class KnownContracts:
    """A fixed table of contracts, by security id: for backtests (built from the resolved universe) and tests."""

    contracts: Mapping[str, Contract] = field(default_factory=dict)

    @classmethod
    def of(cls, contracts: Iterable[Contract]) -> "KnownContracts":
        table: dict[str, Contract] = {}
        for c in contracts:
            if type(c) is not Contract or c.security_id in table:
                raise ValueError("one Contract per security id")
            table[c.security_id] = c
        return cls(table)

    def contract(self, security_id: str) -> Contract | None:
        return self.contracts.get(security_id)


class AccountSource(Protocol):
    def account_id(self) -> str: ...


class ReviewLedger(Protocol):
    def append(self, kind: str, record: Mapping[str, Any], *, now: dt.datetime | None = None) -> Any: ...

    def records(self, kind: str | None = None) -> Iterator[Mapping[str, Any]]: ...
