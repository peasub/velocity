"""Broker seam (ARCHITECTURE §4.2; ADR-016, ADR-017, ADR-018).

- S04-P09: the order-path value types, the `BrokerWriter` Protocol and an in-memory fake for tests.
- S13-P04: the read records and the `BrokerReader` Protocol (`types.py`, `reader.py`), `FakeReader` over the same
  `FakeAccount` as `FakeWriter`; the IBKR adapters `IbkrReader` and `IbkrWriter` (`ibkr.py`, over ib_async, ADR-017
  rule 8), the Flex history (`flex.py`) and the per-mode wiring (`wiring.py`: DEV, BACKTEST and LIVE_READ_ONLY build
  no writer).
- S13-P06: ISIN/CUSIP qualification to one US-listed contract and the conId map (`contracts.py`), the reader's
  ``contracts_by_id`` lookup, and the market rule on ``ContractDetails``.
- S14-P03: the one matcher (`keys.py`), which risk's sellers, the fill book and the reconciler share; `RowsContradict`
  and `newest_rows` in `types.py`.

Only `ibkr.py` and `flex.py` may reach IBKR; every other module here opens no connection (tests/velocity/
test_broker_fake.py). Nothing in this package connects by itself: the adapters take a client that the Gateway
connection (S13-P05) hands them.
"""
