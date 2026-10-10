# exit_accounting.py (V1 `exit_accounting.py`, commit a454538f) - REFERENCE ONLY

Verbatim copy (429 lines). Imports V1 config, logger, state, protections, ledger and
`ml37_fill_evidence`; KuCoin order/fill field names throughout.

**What it is.** A durable **exit-accounting outbox** (RNA-B13): when an exit is acknowledged,
a validated `PENDING` record is persisted with every related order id; settlement is read from
exchange facts (exact order + physical fills; quantity and funds must reconcile to the unit,
fee receipts captured); risk state is committed ONCE (`APPLIED`), and the same frozen ledger row
is published until acknowledged. Uncertainty stays pending and fences new entries.

**Pattern worth reusing (V1 evidence: 43 of 43 complete-quantity trades matched exchange fills
within 0.1 bps, S194).** Build P&L from broker executions, never intended prices; outbox +
exactly-once application; strict schema validation of the persisted record; an order-id cap.
Velocity: IBKR `execDetails` + `commissionReport` as the physical facts.

**V1-specific - do not copy.** KuCoin margin trade types, KCS fee handling, V1 state fields.
The order cap (64) was raised after a maker-retry loop latched trading for 6.5 h (S193) - size
any cap from the order lifecycle, not a guess.
