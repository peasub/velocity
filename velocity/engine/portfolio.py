"""Portfolio accounting for a cash account, long or flat (S07-P04; SC-1, ADR-007, V1 lesson 7).

- **Decimal throughout.** Cash moves by the fill price times quantity, plus fees. Nothing is rounded except
  the fees, which the broker charges in cents.
- **Buys** add their fees to the position's cost basis.
- **Sells** take out basis at the average cost and book realised P&L net of the sale's fees.
- **Refused, and never silently adjusted:** a cash account cannot borrow, and Velocity never sells short, so a
  buy without the cash or a sale of more than is held raises an error.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Mapping

from velocity.engine.costs import Cost
from velocity.engine.fills import Fill, Side

ZERO = Decimal("0")


class AccountingError(ValueError):
    """A fill that a long-only cash account cannot take."""


@dataclass
class Position:
    security_id: str
    quantity: int = 0
    cost_basis: Decimal = ZERO  # what the shares held cost, buy fees included

    @property
    def average_cost(self) -> Decimal:
        return self.cost_basis / self.quantity if self.quantity else ZERO


@dataclass(frozen=True)
class Realised:
    security_id: str
    session: dt.date
    quantity: int
    proceeds: Decimal  # after the sale's fees
    basis: Decimal
    pnl: Decimal


@dataclass
class Portfolio:
    cash: Decimal
    positions: dict[str, Position] = field(default_factory=dict)
    realised: list[Realised] = field(default_factory=list)
    fees_paid: Decimal = ZERO
    slippage_paid: Decimal = ZERO

    @staticmethod
    def outlay(fill: Fill, cost: Cost) -> Decimal:
        """What a buy takes from cash: the shares at ``cost.price`` (after slippage), plus the fees."""
        return Decimal(fill.quantity) * cost.price + cost.fees

    def apply(self, fill: Fill, cost: Cost) -> None:
        """Book one fill at ``cost.price`` (the price after slippage) with its fees. A buy the cash cannot pay for
        raises before anything changes."""
        position = self.positions.get(fill.security_id) or Position(fill.security_id)  # stored only once booked
        value = Decimal(fill.quantity) * cost.price
        if fill.side is Side.BUY:
            outlay = self.outlay(fill, cost)
            if outlay > self.cash:
                raise AccountingError(f"{fill.security_id}: a buy of {outlay} with {self.cash} cash; a cash account cannot borrow")
            self.cash -= outlay
            position.quantity += fill.quantity
            position.cost_basis += outlay
        else:
            if fill.quantity > position.quantity:
                raise AccountingError(f"{fill.security_id}: selling {fill.quantity} with {position.quantity} held; "
                                      "Velocity never sells short")
            proceeds = value - cost.fees
            basis = position.cost_basis * fill.quantity / position.quantity
            self.cash += proceeds
            position.quantity -= fill.quantity
            position.cost_basis -= basis
            self.realised.append(Realised(fill.security_id, fill.session, fill.quantity, proceeds, basis, proceeds - basis))
            if position.quantity == 0:
                position.cost_basis = ZERO
        self.fees_paid += cost.fees
        self.slippage_paid += cost.slippage
        if position.quantity:
            self.positions[fill.security_id] = position
        else:
            self.positions.pop(fill.security_id, None)

    def held(self, security_id: str) -> int:
        position = self.positions.get(security_id)
        return position.quantity if position else 0

    def market_value(self, prices: Mapping[str, Decimal]) -> Decimal:
        missing = [s for s in self.positions if s not in prices]
        if missing:
            raise KeyError(f"no price for {', '.join(missing)}")  # never value a holding at zero by accident
        return sum((Decimal(p.quantity) * prices[s] for s, p in self.positions.items()), ZERO)

    def equity(self, prices: Mapping[str, Decimal]) -> Decimal:
        return self.cash + self.market_value(prices)

    def unrealised(self, prices: Mapping[str, Decimal]) -> Decimal:
        return self.market_value(prices) - sum((p.cost_basis for p in self.positions.values()), ZERO)

    @property
    def realised_pnl(self) -> Decimal:
        return sum((r.pnl for r in self.realised), ZERO)
