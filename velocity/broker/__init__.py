"""Broker seam (ARCHITECTURE §4.2; ADR-016, ADR-017, ADR-018).

Built so far (S04-P09): the order-path value types, the `BrokerWriter` Protocol and an in-memory fake for tests.
`IbkrReader` / `IbkrWriter` come in S13. Nothing in this package opens a network connection.
"""
