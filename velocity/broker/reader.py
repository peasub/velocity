"""The `BrokerReader` seam (S13-P04; ARCHITECTURE §4.2, ADR-016 rules 2 and 6). Every mode that talks to IBKR has one.

A reader only reads: it has no method that places, changes or cancels an order, so a mode wired with a reader and no
writer (LIVE_READ_ONLY) cannot send, whatever IBKR's Read-Only API switch says (ADR-016 rule 2, ADR-017 rule 2).
"""

from __future__ import annotations

import datetime as dt
from typing import Protocol

from velocity.broker.types import (AccountSnapshot, BrokerOrder, BrokerPosition, ContractDetails, DelayedPrice,
                                   Execution, PriceIncrement)


class BrokerReader(Protocol):
    def account(self) -> AccountSnapshot:
        """The connected account: id (full, for risk only), cash, settled cash, net liquidation."""
        ...

    def positions(self) -> list[BrokerPosition]:
        ...

    def open_orders(self) -> list[BrokerOrder]:
        """Open orders of **all** clients, the operator's manual orders included (§5.3 reconciliation)."""
        ...

    def completed_orders(self) -> list[BrokerOrder]:
        """Today's completed orders (filled, cancelled, inactive): IBKR's API shows only the current day."""
        ...

    def executions(self, since: dt.datetime) -> list[Execution]:
        """Executions at or after ``since``. Raises `OutsideApiWindow` when ``since`` is before today's session start:
        the API cannot see it, so the answer is never "none" (ADR-016 rule 6)."""
        ...

    def contract(self, con_id: int) -> ContractDetails | None:
        """The contract for ``con_id``, or None when IBKR knows none (risk then vetoes, §3.1 check 3). It names the
        ``SMART`` route's market rule id, without the bands (`market_rule`; S13-P06)."""
        ...

    def contracts_by_id(self, id_type: str, id_value: str) -> list[ContractDetails]:
        """Every stock contract IBKR lists under an ISIN or a CUSIP (``id_type`` in ``types.ID_TYPES``), at any venue
        and in any currency, so that a Canadian listing or a second US one is seen and refused by the caller
        (`velocity.broker.contracts.qualify`, S13-P06); an empty list when IBKR knows none. Each record's ``as_of`` is
        when the answer arrived (a mapping's ``known_at``). An ``id_type`` outside ``ID_TYPES``, or an empty value, is
        a ValueError."""
        ...

    def market_rule(self, rule_id: int) -> tuple[PriceIncrement, ...]:
        """IBKR's market rule as price bands, lowest edge first, for S13-P08's tick rounding (S13-P06); ``()`` when
        IBKR does not answer it or it cannot be read: the tick is then unknown, never guessed."""
        ...

    def delayed_price(self, con_id: int) -> DelayedPrice | None:
        """IBKR's free delayed last trade for ``con_id`` (S13-P05; D5, D6), labelled delayed with the time it arrived
        (``known_at``); None when IBKR shows no trade. Never a live quote (ARCHITECTURE §5.2 rule P, N5)."""
        ...
