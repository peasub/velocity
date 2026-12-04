"""The `BrokerWriter` seam (ARCHITECTURE §4.2, ADR-016, ADR-017). Exists only in PAPER and LIVE (§2.1)."""

from __future__ import annotations

from typing import Protocol

from velocity.broker.types import BrokerRef, OrderIntent, PlaceResult, Refused


class BrokerWriter(Protocol):
    def place(self, intent: OrderIntent) -> PlaceResult:
        """Send a new order once. Never raises for transport errors (returns `Unknown`); refuses an intent id
        it already sent (`Refused(DUPLICATE_INTENT)`); never retried by its caller."""
        ...

    def cancel(self, broker_ref: BrokerRef) -> PlaceResult:
        """Cancel one of Velocity's own orders. Never used on a FOREIGN_ORDER (ARCHITECTURE §5.3). `IbkrWriter`
        sends nothing while the order's cancel is pending (`Refused(CANCEL_PENDING)`; Juno's S13-P03 review, P3-5);
        `FakeWriter` has no pending state yet (S13-P08 brings it in line with `IbkrWriter`)."""
        ...

    def amend(self, intent: OrderIntent) -> PlaceResult:
        """Modify a working protective stop in place: same IBKR order id, same client id, same `orderRef`.

        Protective stops only (`intent.amends` names the stop's intent id). Never cancels first. Refuses
        (sends nothing) when the target is not a working stop of this client, or when the new stop price is
        below the working one: an amend may only tighten. Quantity may change, to keep stop = shares held
        less working TRIM sells (§5.2).

        Compare-and-set: the amend is applied only when the working stop equals its `from_stop` and
        `from_quantity` (first send) or its target `stop` and `quantity` (a re-send of the same amend);
        otherwise `Refused(AMEND_STALE)`. This is the writer's guard only: the caller re-sends an `Unknown`
        amend only while it is the latest amend for that stop and the shares held are unchanged, and otherwise
        computes a new amend from the current reading (ARCHITECTURE §4.2, §5.1 rule 2 b).
        """
        ...


def cancel_sent(result: PlaceResult) -> bool:
    """The engine loop's cancel answer (``velocity.engine.runner.Executor.cancel``) from a `BrokerWriter.cancel`
    result (Juno's S13-P03 review, P3-5): True when a cancel request left, whatever came back (`Acknowledged`;
    `Rejected`, IBKR's refusal of it; `Unknown`, the answer unseen); False only for `Refused`, when this call sent
    nothing (no link, another client's order, a cancel already pending). The loop writes one ``halt_cancel`` line per
    True, so its lines count the cancel requests that left, and the order's state is its ``order_event``."""
    return not isinstance(result, Refused)
