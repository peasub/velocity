"""What risk reads, through sources wired in at start and never passed by a caller (S12-P02; ARCHITECTURE §4.3).

- ``ExposureSource.exposure()``: risk's own view of the account: shares held, orders still working, cash, the sales
  executed on the session it reflects (``Sale``: risk counts settled cash from them itself, S12-P04, ADR-007 rule 2)
  and that session. Backtest: ``velocity.engine.runner.SimExposure`` over the simulator's portfolio and its sale
  executions. Paper and live: ``velocity.engine.live_exposure.LiveExposure`` (S13-P07): the broker's positions, every
  client's open orders and today's executions, read fresh at each call, plus the ledger's approved, not yet terminal
  intents, and IBKR's settled-cash figure.
- ``ContractSource.contract(security_id)``: the contract facts the US-only and USD-only vetoes check (SC-2, SC-6),
  and the industry the PAPER industry cap groups by (S12-P04; requirements §7). Backtest: ``KnownContracts`` from the
  resolved universe; paper and live: ``QualifiedContracts`` (S13-P06), the conId IBKR qualified for the security by
  its ISIN or CUSIP and ``BrokerReader.contract(con_id)`` read fresh.
- ``AccountSource.account_id()``: the connected account, read fresh for every review in PAPER, LIVE_READ_ONLY and
  LIVE (RK-5). The full id stays inside ``velocity.risk``: no reason text or record ever holds it (ADR-002 rule 7).
- ``ReviewLedger``: the append-only ledger (``velocity.ledger.AppendLog``) that every review is written to before
  risk returns it (ADR-016 rule 3).
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Callable, Iterable, Iterator, Mapping, Protocol

from velocity.broker.types import ContractDetails
from velocity.orchestrator.types import WorkingOrder


@dataclass(frozen=True)
class Sale:
    """One sale's execution as risk counts its cash (S12-P04; ADR-007 rule 2): the session it traded on, the shares,
    and the cash it brought in after its fees. Risk decides from the session alone when that cash has settled. The
    proceeds may be below zero, a sale whose fees exceed its value (a stop that gapped to nothing): that sale brought
    no unsettled cash, and its fees left the cash at once."""

    security_id: str
    session: dt.date
    quantity: int
    proceeds: Decimal

    def __post_init__(self) -> None:
        if not isinstance(self.security_id, str) or type(self.session) is not dt.date:
            raise ValueError("a sale names its security and the session it traded on, as a date")
        if type(self.quantity) is not int or self.quantity <= 0:
            raise ValueError("a sale sells a whole number of shares, at least one")
        if type(self.proceeds) is not Decimal or not self.proceeds.is_finite():
            raise ValueError("a sale's proceeds are a finite Decimal (ADR-007)")


@dataclass(frozen=True)
class Exposure:
    """The account as risk sees it at a session's close. A working order counts as if filled for every limit.

    ``sales`` are the sale executions the account's cash already holds the proceeds of, at least every one on
    ``session``: risk counts their cash as unsettled until their settlement session (ADR-007 rule 2). The field has no
    default, so a source cannot leave it out and have unsettled cash read as settled (fail closed). A sale after the
    session the exposure reflects is refused: it cannot have happened yet."""

    session: dt.date
    holdings: Mapping[str, int]
    working: Mapping[str, tuple[WorkingOrder, ...]]
    cash: Decimal
    sales: tuple[Sale, ...]
    # IBKR's own settled-cash figure (S13-P07 task 3; ADR-007 rule 2's cross-check), None without a broker (the
    # simulator): risk's settled-cash check takes the smaller of its own count and this figure
    settled_cash: Decimal | None = None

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
        if self.settled_cash is not None and (type(self.settled_cash) is not Decimal
                                              or not self.settled_cash.is_finite()):
            raise ValueError("IBKR's settled cash is a finite Decimal, or None without a broker (ADR-007)")
        sales = tuple(self.sales)
        if not all(type(s) is Sale for s in sales):
            raise ValueError("an exposure's sales are Sale values")
        if any(s.session > self.session for s in sales):
            raise ValueError("a sale after the session the exposure reflects cannot have happened yet")
        object.__setattr__(self, "holdings", {s: q for s, q in held.items() if q})
        object.__setattr__(self, "working", working)
        object.__setattr__(self, "sales", sales)

    def held(self, security_id: str) -> int:
        return self.holdings.get(security_id, 0)

    def orders(self, security_id: str, leg: str) -> tuple[WorkingOrder, ...]:
        return tuple(o for o in self.working.get(security_id, ()) if o.leg == leg)


class ExposureSource(Protocol):
    def exposure(self) -> Exposure: ...


@dataclass(frozen=True)
class Contract:
    """The facts the contract vetoes need (ARCHITECTURE §3.1 check 3; ADR-009), and the industry the PAPER industry
    cap groups by (S12-P04; requirements §7). ``industry`` is a label, compared exactly after trimming; None, or
    blank, is unknown. Which classification fills it is the wiring's, PROPOSED: IBKR's contract-details ``category``
    ("Aerospace/Defense"), the column of that name in ``docs/research/SECTOR_MAP_SI2601.csv``, until SI2601's bot data
    carries its own industry. Not IBKR's field called ``industry``: that is a sector ("Industrial"), which would group
    more broadly and so cap more tightly (the safe direction, but not §7's industry)."""

    security_id: str
    sec_type: str
    currency: str
    primary_exchange: str
    con_id: int | None = None
    industry: str | None = None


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


@dataclass(frozen=True)
class QualifiedContracts:
    """The paper and live `ContractSource` (S13-P06; ARCHITECTURE §3.1 check 3, §4.3): qualified contracts, read fresh.

    - ``con_id_of(security_id)`` is the conId IBKR qualified for the security by its ISIN or CUSIP, the newest known
      now: the wiring's ``BarStore.qualified_con_id`` at the engine clock's now
      (`velocity.engine.wiring.qualified_contracts`). It reads only the conId map's rows that
      `velocity.broker.contracts.record` wrote (source ``IBKR:ISIN:`` or ``IBKR:CUSIP:``), never a conId from a bar
      pull or a universe file (``scripts/backfill_con_ids.py``, resolved by symbol and company name), so a security
      not yet qualified has no conId here and is vetoed ``CONTRACT_UNKNOWN`` (fails closed; Juno's S13-P06 round 1,
      P2-3, the option Juno recommended).
    - ``details_of(con_id)`` is IBKR's contract for it, read fresh at each call: the mode's ``BrokerReader.contract``.

    A security with no qualified conId is None, which risk vetoes (``CONTRACT_UNKNOWN``). A conId IBKR does not know
    is None from `FakeReader` (``CONTRACT_UNKNOWN``), but on the Gateway IBKR answers error 200 (INFERRED, Sage's
    check) and `IbkrReader.contract` raises (``CONTRACT_UNREADABLE``): a veto either way, only the reason code differs
    (Juno's S13-P06 round 2, R2-3). A read that fails, or an answer that is not the conId asked for, raises, which risk
    vetoes (``CONTRACT_UNREADABLE``). An unknown or unreadable contract is a veto (S12-P02). The contract is returned
    as IBKR gives it, under IBKR's own ``VENUE:SYMBOL``, and never filtered here, so each refusal is risk's, with its
    reason: a ticker changed since the mapping, or another venue, reads as another security (``CONTRACT_MISMATCH``), a
    Canadian or other venue, a non-USD contract or another type gets its own veto (``NOT_US_VENUE``, ``NOT_USD``,
    ``NOT_A_STOCK``). The industry is IBKR's ``category`` (PROPOSED, `Contract`'s note). It holds no store and no
    clock: both stay in the wiring's two functions (N5)."""

    con_id_of: Callable[[str], int | None]
    details_of: Callable[[int], ContractDetails | None]

    def contract(self, security_id: str) -> Contract | None:
        con_id = self.con_id_of(security_id)
        if con_id is None:
            return None
        if type(con_id) is not int or con_id < 1:
            raise ValueError(f"the conId map gave {security_id} a conId that is not one: {con_id!r}")
        details = self.details_of(con_id)
        if details is None:
            return None
        if type(details) is not ContractDetails or details.con_id != con_id:
            raise ValueError(f"IBKR's contract is not conId {con_id}, the one the map gives {security_id}")
        return Contract(details.security_id, details.sec_type, details.currency, details.primary_exchange,
                        con_id=details.con_id, industry=details.category)


class AccountSource(Protocol):
    def account_id(self) -> str: ...


class ReviewLedger(Protocol):
    def append(self, kind: str, record: Mapping[str, Any], *, now: dt.datetime | None = None) -> Any: ...

    def records(self, kind: str | None = None) -> Iterator[Mapping[str, Any]]: ...
