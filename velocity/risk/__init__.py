"""The independent risk engine (S12; RK-1 to RK-5, ADR-002, ADR-016). Risk has the final say on every order.

- ``engine.Risk``: review(proposal) -> Approval (APPROVED or SHRUNK) or Vetoed, recorded in the ledger first;
- ``approval``: the only way to make an approval (``issue``, ``verify``, process-unique ids);
- ``limits`` and ``ceiling``: the limits risk runs with, under the D18 ceiling (live) or requirements §7 (paper);
- ``account``: the account and mode guard (RK-5); ``sources``: what risk reads, wired in at start;
- ``record``: the ``risk_review`` record, made only here; ``stub``: the DEV and BACKTEST approve-all stand-in.
"""
