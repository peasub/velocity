"""The `BrokerWriter` seam (ARCHITECTURE §4.2, ADR-016, ADR-017). Exists only in PAPER and LIVE (§2.1)."""

from __future__ import annotations

from typing import Protocol

from velocity.broker.types import BrokerRef, OrderIntent, PlaceResult


class BrokerWriter(Protocol):
    def place(self, intent: OrderIntent) -> PlaceResult:
        """Send a new order once. Never raises for transport errors (returns `Unknown`); refuses an intent id
        it already sent (`Refused(DUPLICATE_INTENT)`); never retried by its caller."""
        ...

    def cancel(self, broker_ref: BrokerRef) -> PlaceResult:
        """Cancel one of Velocity's own orders. Never used on a FOREIGN_ORDER (ARCHITECTURE §5.3)."""
        ...

    def amend(self, intent: OrderIntent) -> PlaceResult:
        """Modify a working protective stop in place: same IBKR order id, same client id, same `orderRef`.

        Protective stops only (`intent.amends` names the stop's intent id). Never cancels first. Refuses
        (sends nothing) when the target is not a working stop of this client, or when the new stop price is
        below the working one: an amend may only tighten. Quantity may change, to keep stop = shares held
        less working TRIM sells (§5.2). Unlike `place`, the same amend may be sent again after an `Unknown`,
        because setting the same price and quantity twice is harmless.
        """
        ...
