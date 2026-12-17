"""Reconciliation core (S14-P03; Rowan's design, docs/designs/S14-P03_RECONCILIATION_DESIGN_2026-12-10.md). It reads
IBKR only through a ``BrokerReader`` and the ledger, and never places, changes or cancels an order.

Built so far (K2): ``expected.counted_fills``, the ledger's fills one row per execution. Orders are matched by the one
matcher, ``velocity.broker.keys``. K3 to K8 add the reads, ``expected`` per ``con_id``, the classes, Invariant S, the
record and the run (design §3.1, §9).
"""
