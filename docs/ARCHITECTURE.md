# Velocity architecture (S04)

**Status:** draft 2026-10-12. Reviewed 2026-10-12 (S04-P01, PASS WITH FIXES): `docs/reviews/S04-P01_REVIEW_2026-10-12.md`; §4 reviewed 2026-10-12 (S04-P03, PASS WITH FIXES): `docs/reviews/S04-P03_REVIEW_2026-10-12.md`.

**Requirements IDs** (SC-, RI-, OR-, RK-, EX-, DE-) refer to `docs/VELOCITY_REQUIREMENTS.md`. Choices with lasting effect are recorded as ADRs in `docs/DECISIONS.md`.

## 1. Shape

- **One Python package, `velocity/`, and one engine.** Backtest, paper and live run the same Orchestrator, risk and execution code (DE-4). The only differences are two parts:
  - the **Clock**: simulated or real;
  - the **Broker**: `SimBroker` or `IbkrBroker`, paper or live.
- **Daily cadence** (SC-7): decisions are made once per trading day from closed daily bars. Intraday work is limited to sending orders, resting stops and recording fills.
- **The iMac** runs Velocity and IB Gateway. The live Gateway is localhost-only, with Read-Only API on until the gates pass (EX-5).

## 2. Components and boundaries (S04-P01)

| Module | Owns | Never does |
|---|---|---|
| `velocity.config` | Typed settings per mode; the knob registry (ADR-002) | read secrets from files |
| `velocity.data` | Daily bars and corporate actions; exchange calendars (ADR-003); the US universe with price and liquidity filters (SC-2, DE-2); the store (ADR-001) | trade |
| `velocity.research` | `ResearchProvider`: tolerant BOT DATA intake, scores out of 10, version, price basis, operator-selected flag, a point-in-time archive with hashes, and report requests (RI-1 to RI-7) | create orders |
| `velocity.market` | Market condition: index trend, volatility regime, sector strength (OR-2, OR-5) | size positions |
| `velocity.orchestrator` | Per-candidate decisions (NO TRADE, WATCH, BUY, HOLD, TRIM, EXIT); levels re-derived from data; exit plans; the reason for every decision (OR-1 to OR-8) | call the broker; skip risk |
| `velocity.risk` | Independent review: approve, shrink or veto; limits and halts; the kill switch; the account and mode guard (RK-1 to RK-5) | import the Orchestrator's internals |
| `velocity.execution` | The order manager and state machine (§5); idempotent IDs; the intent log written before every send; resting stops (EX-1 to EX-3) | decide what to trade |
| `velocity.broker` | The `Broker` interface; `SimBroker`; `IbkrBroker` (reads through `ib_async`; the order path is decided in S13-P01) | hold state Velocity relies on |
| `velocity.ledger` | The append-only decision ledger and order/fill journal; state snapshots | change past records |
| `velocity.reconcile` | Reconciliation at startup and daily: IBKR is the truth for holdings, the ledger for intent; a mismatch stops new orders | fix a mismatch silently |
| `velocity.reporting` | The daily summary, dashboard data, health states, Telegram (D19) | influence decisions (telemetry has no side effects) |
| `velocity.engine` | The one daily loop shared by backtest, paper and live (`runner.py`, ADR-006); clocks and the OPEN/CLOSE timeline (`clock.py`); the look-ahead guard `MarketView` (`view.py`); simulated fills, IBKR Fixed costs and cash-account portfolio accounting for the backtest (`fills.py`, `costs.py`, `portfolio.py`) | decide what to trade |
| `velocity.features` | Versioned features known at a session's close (trend, volatility, relative strength, research), with a registry and a generic leakage test (S09) | create orders |
| `velocity.studies` | The controls and baselines, pre-registration records, study panels and evaluation statistics (ADR-004) | run in the live process |

**Dependency direction:** `orchestrator → risk → execution → broker`.
- `research`, `data` and `market` only feed the Orchestrator.
- `reporting` reads, and never writes, decision state.

### Modes and starting safely (ADR-002)

- There are five mode files.
- The process starts only when all of these agree: the file's mode, the command-line mode, the `--live` flag (LIVE only), the Gateway port, the account kind at connect, and (for LIVE) the machine-local allow-list.
- Settings are read once and frozen. Risk alone loads the risk section, under a D18 ceiling held in code.
- Going live is never one switch.

## 3. Daily flow (exchange time; XNYS calendar)

```
T after close   data refresh ─► research intake ─► market condition ─► ORCHESTRATOR proposals
                                                                      │
                                                     RISK review (approve / shrink / veto)
                                                                      │
                                         planned orders for T+1 written to the ledger (intent)
T+1 before open startup reconciliation (must be clean) ─► EXECUTION sends: entries, time exits,
                resting GTC stops; every send preceded by its intent record
T+1 session     fills ─► journal; stop-presence check; no new decisions
T+1 after close daily reconciliation ─► P&L, outcomes of every decision (incl. NO TRADE) ─► summary
```

Any failed step (stale data, a reconciliation mismatch, a halt, the Gateway down) stops new entries. Resting stops at IBKR keep protecting open positions (RK-4).

## 4. Interfaces (S04-P03)

Python `Protocol`s. Money is `Decimal`; every instant is a timezone-aware UTC `datetime`, and trading sessions are exchange-calendar `date`s (ADR-007, ADR-008).

- `Clock`: `now()`, `is_trading_day(day)`, `last_closed_session()` (`velocity/engine/clock.py`).
- `MarketData`: `bars(security_id, start, end, as_of)`, `corporate_actions(security_id, as_of)` (keyed by `security_id`, ADR-009; `bars` is built in `velocity/data/store.py`; corporate actions are applied on read by `velocity/data/corporate.py`, and the provider method is not built yet).
- `ResearchProvider`: `candidates(as_of) -> list[Candidate]`, `request_report(symbol, reason) -> ReportRequest` (`velocity/research/provider.py`).
- `Broker`:
  - reads: `account()`, `positions()`, `open_orders()`, `completed_orders()`, `executions(since)`;
  - writes: `place(intent) -> BrokerRef`, `cancel(broker_ref)`.
- `RiskEngine`: `review(proposal, portfolio) -> Approved | Shrunk | Vetoed`, `halt_state()`.
- `Ledger`: `append(record)`, `records(kind, since)`.
- `Notifier`: `send(level, text)`.

**Where the tested `resources/` modules plug in:**

| `velocity_resources` module | Used by |
|---|---|
| `indicators` (Decimal EMA, RSI, ATR, ADX …) | `features` (`trend.py`, `volatility.py`), `market`, `orchestrator` |
| `data.closed_bars`, `data.freshness` | `data`, `research` (look-ahead and staleness guards) |
| `persistence` (atomic writes, entry fence) | `ledger`, `execution` (a persistence failure blocks new risk) |
| `identity` (idempotent IDs with a persisted high-water mark) | `execution` (intent IDs, never reused) |
| `money.quantize` | `execution` (tick and lot rounding) |
| `stats.study_stats`, `stats.signal_combination` | `studies` |
| `ml.walk_forward_gate` | `studies` (model governance, later) |
| `ops.process_supervisor` | runtime on the iMac |
| `ui` | dashboard |

## 5. Order and position state machine (S04-P04)

**Order states:**
`PLANNED → INTENT_LOGGED → SUBMITTED → WORKING → PARTIALLY_FILLED → FILLED`.
- Terminal states: `CANCELLED`, `REJECTED`, `EXPIRED`.
- `UNKNOWN` follows a disconnect between send and acknowledgement; only reconciliation resolves it.

**Rules:**
1. The intent record, with its never-reused intent ID used as IBKR's `orderRef`, is written **before** the broker call. A failed write blocks the send.
2. An order in `SUBMITTED` or `UNKNOWN` is **never re-sent**. Reconciliation first searches IBKR's open and completed orders and its executions for that `orderRef`.
3. Sizes and prices go through `money.quantize`, and are never above what risk approved.

**Position states:** `FLAT → ENTRY_PENDING → OPEN → EXIT_PENDING → FLAT`.
- **Invariant:** an `OPEN` position has exactly **one live protective stop resting at IBKR**, checked daily, because IBKR can cancel GTC orders on splits, large dividends and similar events (research 10 §2.5).

**Failure cases:**

| Case | Handling |
|---|---|
| Disconnect after send, before acknowledgement | `UNKNOWN`; reconcile by `orderRef`; no re-send until resolved |
| Partial fill, then a disconnect | Fills come from executions; the stop covers the filled quantity |
| IBKR cancels a resting stop | The daily stop check fails; re-place the stop; notify |
| Restart during the day | Startup reconciliation must be clean before any send |
| The operator trades by hand | A reconciliation mismatch stops new orders until the operator confirms |
| The price gaps through the stop | The fill is recorded at the real price; the loss is counted against the halts (a stop cannot cap a gap) |
| Weekly Gateway logout | No sends; notify (EX-4); resting stops stay active at IBKR |
| Halt or kill switch | Stop new entries; cancel pending orders; flatten only on the operator's command (§7 of the requirements) |

## 6. Runtime and operations

- **Daily job on the iMac,** supervised (`ops.process_supervisor`). Logs and the ledger stay on the iMac and are never committed (AGENTS.md).
- **Secrets** live in the macOS Keychain (ADR-002).
- **Reporting:** a daily summary to Telegram and the dashboard; planning stays on the Trello board.
- **Checks:** paper and live use `scripts/ibkr_check.py` for read-only checks.
