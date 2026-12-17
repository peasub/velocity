"""Reconciliation core (S14-P03; Rowan's design, docs/designs/S14-P03_RECONCILIATION_DESIGN_2026-12-10.md). It reads
IBKR only through a ``BrokerReader`` and the ledger, and never places, changes or cancels an order.

Built so far: ``expected.counted_fills`` (K2), the ledger's fills one row per execution; ``reads`` (K3), the ordered
broker read with its link, freshness, torn-read and account checks, the reconciler's reader and Flex-history checks, and
the Flex read; ``types.Problem`` and the problem codes. Orders are matched by the one matcher,
``velocity.broker.keys``. K4 to K8 add ``expected`` per ``con_id``, the classes, Invariant S, the record and the run
(design §3.1, §9).
"""
