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


## Addendum 2026-11-14 (S12-P08, Finch): newer revision, and what Velocity takes from it

**Provenance.** `exit_accounting.py` is V1 commit `a454538f` (2026-10-04, 429 lines).
`exit_accounting_ed25d9b4.py` is the same V1 file at commit `ed25d9b4` (2026-10-10, 490 lines),
read with `git show` from V1's committed bytes; V1 was not run or changed. This is the revision
the S12-P08 scout read. Verbatim; reference only, not imported, not run. V1's HEAD on 2026-11-14
(`1da6cf4b`) is later still (511 lines): look again before building.

**What changed between the two copies (S195 / FX-24).** `_assert_unbooked_order_inventory`:
each close order has exactly one accounting owner. A take-profit leg already booked by the trade
ledger (the `TP_FILL` rows) must not be counted again by the outbox. The ledger is read strictly:
if it is unreadable, malformed or a symlink, that is uncertainty and the outcome stays
`SettlementPending`, never "include the fill again". Also a guard that a zero closed quantity
cannot carry a non-zero weighted sum. This is the "applied twice" defect, found in V1 after the
first copy.

**Take this pattern (and nothing else):**
- **S13, executions and Flex:**
  - one booking per `exec_id_base` (DATA_CONTRACTS `fill`): a correction supersedes, never adds;
  - a trade's net P&L is complete only when every `Execution` has its `commission` (from
    `commissionReport`, else the next day's Flex); until then it is PENDING, never zero;
  - the persisted record is validated strictly and read back before it is applied;
  - any cap on orders per trade is sized from the order lifecycle (S193), not guessed.
- **S12-P05, loss halts:**
  - a halt counter takes each trade's net result once, from a source that can tell "known" from
    "pending";
  - a pending result fences new entries (see the 2026-11-14 section of
    `docs/research/V1_SAFETY_CODE_SCOUT_2026-10-12.md` for the way out of the fence);
  - stops and open positions stay managed while the fence is up.

**Do not copy:** the asyncio and KuCoin order and fee reading, the `ml37_fill_evidence` helpers,
V1's CSV trade ledger and `BotState` fields. The outbox idea needs Velocity's own store
(`velocity.persistence`), not V1's `state_save`.
