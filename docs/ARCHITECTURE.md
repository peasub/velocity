# Velocity architecture (S04)

**Status:** draft 2026-10-12. Reviewed 2026-10-12 (S04-P01, PASS WITH FIXES): `docs/reviews/S04-P01_REVIEW_2026-10-12.md`; §4 reviewed 2026-10-12 (S04-P03, PASS WITH FIXES): `docs/reviews/S04-P03_REVIEW_2026-10-12.md`. Revised in S04-P08 to close those findings (map in §7); the new order-path decisions are ADR-016. §5 is revised separately by S04-P09 (Juno's S04-P04 review).

**Requirements IDs** (SC-, RI-, OR-, RK-, EX-, DE-) refer to `docs/VELOCITY_REQUIREMENTS.md`. Choices with lasting effect are recorded as ADRs in `docs/DECISIONS.md`. Everything not marked **built** is PROPOSED design.

## 1. Shape

- **One Python package, `velocity/`, and one engine** (DE-4, ADR-006). Backtest, paper and live run the same engine loop, Orchestrator, risk and execution code. Only two parts differ:
  - the **Clock** (`velocity/engine/clock.py`, built): `SimClock` or `RealClock`;
  - the **Executor**, the engine's seam for "where orders go" (`velocity/engine/runner.py`, built). Layering (ADR-016):
    - backtest and DEV: `SimExecutor` (built) stands for execution and a simulated broker together;
    - paper and live: `LiveExecutor` (`velocity.execution`, S13) runs the order manager over a broker: `IbkrReader` for reads and, only where the mode allows it, `IbkrWriter` for writes (`velocity.broker`, S13).
- **Daily cadence** (SC-7): decisions are made once per trading day from closed daily bars. Intraday work is limited to sending orders, resting stops and recording fills.
- **The iMac** runs Velocity and IB Gateway. The live Gateway is localhost-only, with Read-Only API on until the gates pass (EX-5).

## 2. Components and boundaries (S04-P01)

"Built" means code exists in `velocity/` today; otherwise the sprint that builds it is named.

| Module | Status | Owns | Requirements | Never does |
|---|---|---|---|---|
| `velocity.config` | S12 | Typed, frozen settings per mode; the mode itself (§2.1); the knob registry (ADR-002, `docs/CONFIG_SCHEMA.md`) | SC-8, DE-4 (knob budget) | read secrets from files; default a mode; hand the `risk` section to any module except `velocity.risk`; reload settings after start |
| `velocity.data` | built | Daily bars and corporate actions with `known_at`; exchange calendars (ADR-003); the US universe with price and liquidity filters and conIds (ADR-009); the store (ADR-001); free sources only | DE-1, DE-2, SC-2, SC-5 | trade |
| `velocity.research` | built | `ResearchProvider`: tolerant BOT DATA intake, scores out of 10, version, price basis, operator-selected flag, a point-in-time archive with hashes, report requests | RI-1 to RI-7 | create orders |
| `velocity.market` | S11 (partly built as features: `features/trend.py`, `volatility.py`, `strength.py`) | Market condition: index trend, volatility regime, sector strength | OR-2, OR-5 | size positions |
| `velocity.orchestrator` | S11 | Per-candidate decisions (NO TRADE, WATCH, BUY, HOLD, TRIM, EXIT); levels re-derived from data; exit plans; a reason for every decision; returns `Proposal`s only | OR-1 to OR-8, RI-3 | call the broker or execution; build an approval; read data except through the views (§4.4) |
| `velocity.risk` | S12 | Independent review: approve, shrink or veto; its own view of exposure (§4.3); limits and halts; the kill switch (§3.2); the send-time checks (§3.1); the account and mode guard, including the startup agreement check (§2.1); its own `risk` section, which it alone loads, validates and hashes (ADR-002 rule 3), read once and frozen with no hot reload (a halt may only tighten); the **D18 test-dollar ceiling** (a code constant, ADR-002); vetoes any short sale and any contract that is not a USD stock on a US venue | RK-1 to RK-5, SC-1, SC-2, SC-6, SC-9 (the test cap) | import the Orchestrator's internals; trust a caller's portfolio |
| `velocity.execution` | S13 | `LiveExecutor`: the order manager and state machine (§5); intent ids; the intent record written before every send; resting stops; accepts only risk-issued approvals (§2.2) | EX-1 to EX-3, RK-4 | decide what to trade; retry `place` |
| `velocity.broker` | S13 (read-only checks built in `scripts/ibkr_check.py`) | `BrokerReader` and `BrokerWriter` (§4.2); `IbkrReader`, `IbkrWriter`; the Flex history read; the IBKR Canada account through IB Gateway | SC-3, EX-2 (history), EX-5 | hold state Velocity relies on |
| `velocity.ledger` | S11 (journal in memory today, `runner.py`) | The append-only decision ledger and order/fill journal; state snapshots | OR-6, DE-3 | change past records |
| `velocity.reconcile` | S14 | Reconciliation at startup and daily: IBKR is the truth for holdings, the ledger for intent; Flex for days before today | EX-1, EX-3 | fix a mismatch silently |
| `velocity.reporting` | S15 (`redact` built) | Daily summary, dashboard data, health states, Telegram (D19); notifier calls are fire-and-forget, except that a failed Gateway-down alert is itself a health state | DE-3, EX-4 | influence decisions (telemetry has no side effects) |
| `velocity.engine` | built | The one daily loop (`runner.py`, ADR-006); clocks and the OPEN/CLOSE timeline (`clock.py`); the look-ahead guard `MarketView` (`view.py`); simulated fills, IBKR Fixed commissions and cash-account accounting for the backtest (`fills.py`, `costs.py`, `portfolio.py`; long only, never short) | DE-4, SC-4, SC-1 (backtest) | decide what to trade |
| `velocity.features` | built | Versioned features known at a session's close, with a registry and a leakage test (S09) | DE-1 | create orders |
| `velocity.studies` | built | Controls and baselines, pre-registration records, study panels, statistics (ADR-004); the model registry when models arrive (S10, Gate D promotion) | SC-5 (survivorship statement) | run in the live process |

**Not owned by code:** SC-6 (the operator converts CAD to USD by hand) is enforced as a veto in `velocity.risk`: any FX (`CASH`) or non-USD contract is refused, so Velocity can never convert currency. DE-5 (Keychain secrets, hash-pinned dependencies, owner check) is a runtime and CI rule (§6, ADR-002).

### 2.1 Modes (SC-8, SC-9; ADR-002)

- **One explicit setting** chooses the mode: `environment.mode` in the mode's file, matching the command line (`docs/CONFIG_SCHEMA.md`). There is **no default**. A missing, misspelled or unknown mode refuses to start, and so does any disagreement between file, command line, `--live` flag, Gateway port, account kind and (LIVE) the allow-list.
- **Who checks what.** `velocity.config` checks the file's mode against the command line and `--live`. The startup agreement check on the Gateway port, the account kind and (LIVE) the allow-list is run by `velocity.risk` after startup reconciliation, using `BrokerReader.account()`. The allow-list holds full account ids in machine-local settings and is compared exactly (ADR-002 rule 2, `docs/CONFIG_SCHEMA.md`).
- **Settings are read once and frozen**, with no hot reload. Only `velocity.risk` loads the `risk` section; the Orchestrator never holds a copy.
- **Wiring per mode.** The wiring code, not a flag inside the broker, decides which objects exist (there is no `read_only` setting; the `broker`, `account` and `notify` sections are refused in DEV and BACKTEST):

| Mode | Clock | Executor | Broker objects that exist | Orders |
|---|---|---|---|---|
| DEV | `SimClock` | `SimExecutor` | none | simulated |
| BACKTEST | `SimClock` | `SimExecutor` | none | simulated |
| PAPER | `RealClock` | `LiveExecutor` | `IbkrReader`, `IbkrWriter` (paper account `DU…`, port 4002) | paper orders |
| LIVE_READ_ONLY | `RealClock` | `LiveExecutor` in read-only form | `IbkrReader` only (live account, not `DU…`, port 4001); **no writer object is constructed** | none: decisions and risk reviews are recorded with `mode=LIVE_READ_ONLY`; send-time checks 1-3 run; no intent id is allocated and no `order_intent` is written |
| LIVE | `RealClock` | `LiveExecutor` | `IbkrReader`, `IbkrWriter` (live account on the allow-list, port 4001) | real orders, under the D18 ceiling until Gate J |

- LIVE_READ_ONLY therefore has **two independent guards**: IBKR's Read-Only API switch, and the absence of any object with `place` or `cancel` in Velocity. Turning the Gateway switch off for S16 cannot make a read-only run send.
- Every approval carries the mode it was issued in, and execution refuses an approval from another mode (§2.2). A read-only run's approvals can never be sent after a switch to LIVE. Read-only records check the plumbing. They are not a shadow stage and not edge evidence (D12).
- LIVE is reached only through the steps of SC-9: paper (S17, Gate I), live read-only, the small-dollar test under the D18 cap (S16), and beyond it only Gate J plus the operator's written approval.

### 2.2 Who calls whom: risk cannot be skipped (OR-7, RK-1; ADR-016)

- **The engine loop is the only coordinator.** It calls the Orchestrator, then risk, then the Executor. The Orchestrator never holds a reference to risk, execution or the broker.
- **Execution accepts only a risk-issued approval.** `Executor.submit` takes `Approved | Shrunk` values (§4.1), never a proposal or a raw order request. An approval:
  - can be constructed only inside `velocity.risk` (its constructor checks a module-private token; a test fails any other module that builds one);
  - is recorded in the ledger as a `risk_review` with its `approval_id` before it is returned;
  - carries the decision id, the approved quantity, the price cap, the protective stop, `valid_for_session`, the mode and the risk-settings hash.
- **Execution re-checks every approval against the ledger** before writing an intent: the `approval_id` exists, belongs to this decision, is unused for this leg (consumption is per `(approval_id, leg)`), is valid for today's session, was issued in the current mode, and the intent's quantity and price are within it. Python cannot make a type truly unforgeable (INFERRED), so the ledger check is the real guard and the type is the first one; an S12 AST test also fails any module other than `velocity.risk` that appends a `risk_review` record.
- **Every stop re-place or ratchet gets a fresh approval** from `risk.confirm` (§3.1), because the original leg is already consumed.
- **The shared engine loop gets its risk step now, in every mode** (DE-4): `on_close → orchestrator.decide → risk.review → journal (decision + risk_review) → executor.submit(approvals)`. Until `velocity.risk` exists (S12), `runner.run()` takes an explicit `ApproveAllRisk` stub, named so in the journal, so the backtest prices the same seam live uses. Code change: S11 (with the Orchestrator rename, §4.1).

**Dependency direction:** `engine → {orchestrator, risk, execution}`; `execution → broker`; `execution → risk` (`confirm` only, §3.1); `risk → broker` (reads only) and `ledger`. `research`, `data` and `market` only feed the Orchestrator through the views (§4.4). `reporting` reads, and never writes, decision state.

## 3. Daily flow (exchange time; XNYS calendar)

```mermaid
flowchart TD
  A[T after close: data refresh] --> B[research intake] --> C[market condition]
  C --> D[ORCHESTRATOR.decide: proposals]
  D --> E[RISK.review: approve / shrink / veto, recorded]
  E --> F[approvals for T+1 in the ledger]
  F --> G[T+1 before open: startup reconciliation, must be CLEAN for entries]
  G --> H[per order: send-time checks 3.1]
  H -->|all pass| I[write + fsync intent] --> J[BrokerWriter.place once]
  H -->|any fails or uncertain| V[veto, recorded; protective orders still allowed per 3.2]
  J --> K[T+1 session: fills to journal; stop-presence check; no new decisions]
  K --> L[T+1 after close: daily reconciliation; P&L; outcomes incl. NO TRADE; summary]
```

A failed step acts through the policy table in §3.2. Resting stops at IBKR keep protecting open positions (RK-4).

### 3.1 Send-time checks, before every `place()` (RK-5, P01-2)

An approval from T is not enough at T+1. `LiveExecutor` runs these, in order, for every order, and stops at the first failure (a failure or an uncertain answer is a veto, recorded in the journal):

1. **Account and mode** (RK-5; owner `velocity.risk`): a fresh `BrokerReader.account()` read. The account kind matches the mode (`DU…` in PAPER; a live `U…` account in LIVE_READ_ONLY (any other prefix refuses); on the allow-list in LIVE, an exact match on the full id), and the snapshot is from this connection.
2. **Fresh risk check** (owner `velocity.risk`, `risk.confirm(approval)`): `halt_state()` read now, not at T; exposure rebuilt now (§4.3); remaining settled cash; in LIVE the **D18 test cap** (owner `velocity.risk`, code constant, ADR-002; configuration may only tighten it). Risk may shrink or veto; it never enlarges.
3. **Contract** (D1, SC-2, SC-6): `BrokerReader.contract(con_id)` confirms `STK`, `USD` and a US primary exchange (ADR-009), and that it matches the intent. The intent's `route` must be `SMART` or a named US venue (NYSE, NASDAQ, AMEX, ARCA, BATS); any other value is refused (D1).
4. **Intent written and fsynced** (§5 rule 1; DATA_CONTRACTS §4), with the results of checks 1-3.
5. **`BrokerWriter.place(intent)` once.** Its result is handled as in §4.2; it is never retried.

Protective stops pass checks 1 and 3 and an always-allowed form of check 2 (§3.2).

### 3.2 Halts and the kill switch (RK-3, requirements §7)

RK-3's four policies are **STOP_ENTRIES**, **CANCEL_PENDING_ENTRIES**, **REDUCE** and **FLATTEN**. Every trigger names one; the table below is the single source for §5 and for `velocity.risk`.

| Trigger | Policy | Entry orders | Protective stops (RK-4) |
|---|---|---|---|
| Daily loss halt (requirements §7) | STOP_ENTRIES; Telegram | no new ones | always allowed |
| Total loss halt (requirements §7) | STOP_ENTRIES; the operator reviews; Telegram | no new ones | always allowed |
| Reconciliation mismatch | CANCEL_PENDING_ENTRIES | none sent; working entries cancelled | always allowed for the quantity IBKR holds |
| Lost connection / Gateway down / weekly logout (EX-4) | CANCEL_PENDING_ENTRIES once connected again; no sends meanwhile | as left | resting stops stay at IBKR |
| Stale data, broken ledger chain, missing Telegram or Flex secret (ADR-002) | STOP_ENTRIES | no new ones | always allowed |
| A position's quantity above what risk approved (a duplicate or over-fill; RK-2, EX-2) | REDUCE: the engine turns the halt into an EXIT proposal for the excess shares only, reviewed by risk and sent through §3.1; Telegram | no new ones in that name | always allowed, sized to the shares held |
| A limit breached by price movement (RK-2: a position, industry or total value grows, or equity falls) | STOP_ENTRIES in that name (no adds); notify. The Orchestrator may propose a TRIM, which risk reviews as usual | no new ones in that name | always allowed |
| Operator's kill command | the policy the operator names; FLATTEN only on the operator's command | as named | removed only by FLATTEN |

- Risk never starts a sale on its own for a market-driven breach: that would be an exit rule no study has priced (OR-3, OR-4). The backtest's risk step applies the same table (DE-4).
- "Pending" means **entry** orders only (requirements §7 says the same since S04-P08); a resting stop is never cancelled by a halt, a mismatch or a disconnect. Placing, re-placing or ratcheting a stop is always allowed and still passes risk, which may only tighten it.
- The order-level detail (split-aware expected quantities, one seller per position, CANCEL_PENDING state) is S04-P09's scope (its F2 and F3); this table is the one it updates.

## 4. Interfaces (S04-P03)

Python `Protocol`s, type-checked in CI (S11 adds the check; P03-11). Value types are frozen dataclasses. Money is `Decimal`; quantities are `int` shares; every instant is a timezone-aware UTC `datetime` and a naive one raises (built: `as_utc`, S05-P10/P11); trading sessions are exchange-calendar `date`s (ADR-007, ADR-008).

**Built:**
- `Clock`: `now()`, `is_trading_day(day)`, `last_closed_session()` (`velocity/engine/clock.py`).
- `MarketData`: `bars(security_id, start, end, as_of)` (`velocity/data/store.py`); `corporate_actions(security_id, as_of)` is not built (`velocity/data/corporate.py` applies actions on read). Restricted to `data`, `engine` and `studies` (§4.4).
- `MarketView`: `bars_between(security_id, start, end)`, `history(security_id, sessions)`; no `as_of` from the caller (`velocity/engine/view.py`).
- `ResearchProvider`: `candidates(as_of) -> list[Candidate]`, `request_report(symbol, reason) -> ReportRequest` (`velocity/research/provider.py`). `candidates` also records first-seen arrivals (P03-10).
- `Strategy.on_close(ctx) -> list[OrderRequest]` and `Executor` (`on_open`, `submit`, `on_close`, `holdings`, `cash`) (`velocity/engine/runner.py`).

**Planned** (names in brackets are the master prompt's, §31):
- `Orchestrator` ("Strategy"/"PortfolioManager"): `decide(ctx: DecisionContext) -> list[Proposal]`. S11 renames `Strategy.on_close` to this and moves `OrderRequest` inside `Proposal.legs`, in the same change as the study strategies, so the engine never needs two adapters.
- `RiskEngine` ("RiskManager"): `review(proposal) -> Approved | Shrunk | Vetoed`; `confirm(approval) -> Approved | Shrunk | Vetoed` (send time, §3.1); `halt_state() -> HaltState`. Exposure comes from risk's own `ExposureSource` (§4.3), never from the caller.
- `BrokerReader` and `BrokerWriter` (§4.2).
- `ExecutionHistory`: `executions(start: date, end: date) -> list[Execution]`, Flex-backed (§4.2).
- `Ledger` ("DecisionLedger"): `append(record: LedgerRecord) -> LedgerRecord` (with `seq` and hash), `records(kind, since) -> Iterator[LedgerRecord]`; no update or delete.
- `Notifier`: `send(level, text) -> None`; never raises into the caller.

### 4.1 Value types

| Type | Fields | Made by |
|---|---|---|
| `DecisionContext` | session, now, `market: MarketView`, `research: ResearchView`, market condition, holdings, working orders, settled cash | engine |
| `Proposal` | decision_id, session, security_id, con_id, action (`NO_TRADE`…`EXIT`), legs (entry / protective stop / exit, each side, type, quantity, limit, stop, trail, TIF), reasons, research agree/disagree (RI-3), feature versions (DATA_CONTRACTS §3) | Orchestrator |
| `Approved`, `Shrunk` | approval_id, decision_id, security_id, con_id, approved quantity per leg, price cap, protective stop, `valid_for_session`, mode, reasons, limits checked, `risk_hash`; constructor private to `velocity.risk` | risk |
| `Vetoed` | decision_id, reasons, limits checked | risk |
| `ResearchView` | `candidates() -> list[Candidate]`, bound to the engine clock and the run's vintage (§4.4) | engine |
| `ExposureSource` | `exposure() -> Exposure`; wired into risk, never passed by a caller (§4.3) | engine wiring |
| `HaltState` | policy in force (§3.2), triggers, since, as_of | risk |
| `Exposure` | positions, working orders, approved-but-not-terminal intents, settled cash, as_of | risk (§4.3) |
| `OrderIntent` | intent_id (= IBKR `orderRef`), approval_id, decision_id, leg, purpose (`ENTRY`, `PROTECTIVE`, `EXIT`), con_id, security_id, `sec_type="STK"`, `currency="USD"`, primary_exchange, route (`SMART` or a US venue), side (BUY/SELL only), quantity, type, limit/stop/trail, TIF, `valid_for_session`, mode, send-check results | execution |
| `BrokerRef` | order_ref, order_id, client_id, perm_id (when known) | broker (IBKR identity detail: S04-P09 F6) |
| `PlaceResult` | `Acknowledged(broker_ref, at)` · `Rejected(code, text, at)` · `Refused(code, at)` · `Unknown(detail, at)` | broker |
| `AccountSnapshot` | account_id (masked outside `velocity.risk`), kind (`PAPER` if `DU…`, `LIVE` if `U…`; any other prefix is unknown and refuses, as `scripts/ibkr_check.account_kind` does: fail closed), currency, cash, settled cash, net liquidation, as_of | broker |
| `BrokerPosition` | con_id, symbol, quantity, average cost, as_of | broker |
| `BrokerOrder` | order_ref, broker_ref, con_id, side, type, quantity, filled, remaining, status, limit/stop, as_of | broker |
| `Execution` | exec_id, order_ref, broker_ref, con_id, side, quantity, price, commission (may arrive later), currency, executed_at | broker / Flex |
| `ContractDetails` | con_id, symbol, sec_type, currency, primary_exchange, min_tick | broker |
| `LedgerRecord` | kind, id, seq, known_at, payload, prev_hash, hash | ledger |

The ledger shapes of these records are in `docs/DATA_CONTRACTS.md` §§3-4.

### 4.2 Broker (ADR-005, ADR-016)

`BrokerReader` (every mode that talks to IBKR):
- `account() -> AccountSnapshot`; `positions() -> list[BrokerPosition]`; `open_orders() -> list[BrokerOrder]`;
- `completed_orders() -> list[BrokerOrder]` and `executions(since) -> list[Execution]`: **today only.** IBKR's API returns only the current day (research 10 §2.6). `executions(since)` raises `OutsideApiWindow` when `since` is before today's session start; it never answers "none" for a window it cannot see;
- `contract(con_id) -> ContractDetails`: the conId lookup that the US-only check in §3.1 uses. Contracts are qualified through the broker layer, never by symbol alone (master prompt l.2608).

`ExecutionHistory` (`velocity.broker.flex`, read by `velocity.reconcile`): `executions(start, end)` from the IBKR Flex Web Service (EX-2), using the Flex token from the Keychain (ADR-002). An `UNKNOWN` order older than today's API window stays blocked until Flex answers.

`BrokerWriter` (exists only in PAPER and LIVE, §2.1):
- `place(intent: OrderIntent) -> PlaceResult`:
  - **never raises for transport errors.** A timeout or disconnect after the request may have left returns `Unknown`, which puts the order in `UNKNOWN` (§5); only reconciliation resolves it;
  - `Rejected` only when IBKR refused the order. When Velocity refuses before sending, `place` returns `Refused(code, at)` (`DUPLICATE_INTENT`, `CONTRACT_MISMATCH`): this call sent nothing. A `Refused(DUPLICATE_INTENT)` never changes the state of the intent it names, which may be live at IBKR. A `Refused(CONTRACT_MISMATCH)` on an intent's first send ends it as `REJECTED` (provably never sent);
  - **never retried by its caller.** A new attempt is a new intent under a new id, and only after the old one is proven absent (S04-P09 F1);
  - refuses a second `place` for an `intent_id` it already sent in this process (defense beside the ledger check).
- `cancel(broker_ref) -> PlaceResult`, with the same rules, except one: a cancel that returned `Unknown` may be sent again once reconciliation shows the order still working, so CANCEL_PENDING_ENTRIES can always finish.
- `amend(intent) -> PlaceResult` (**PROPOSED, ADR-017**, for Juno's review): protective stops only. The daily ratchet modifies the same IBKR order (same order id and client id), never cancel-then-place. The amend is its own ledger intent naming the stop it changes; IBKR's `orderRef` stays the stop's. An `Unknown` amend may be sent again once reconciliation reads the stop's current price.
- **`orderRef` is unique by Velocity's own rule:** IBKR does not enforce it (research 10, [NT-IB]). The `intent_id` comes from `identity.SequenceAllocator`, keyed by `(decision_id, leg)`, with a persisted high-water mark, and the ledger confirms it unused before the send (DATA_CONTRACTS §4).

### 4.3 What risk sees (RK-1, RK-2)

Risk builds its own `Exposure` through an `ExposureSource` given to it at wiring time, never from the Orchestrator:
- **paper and live:** `BrokerReader.positions()` and `open_orders()`, plus approved intents in the ledger that are not terminal (including `UNKNOWN`);
- **backtest:** `SimExecutor`'s holdings and working orders (the same type);
- a working order counts as if filled for every limit; an `Exposure` older than the current session, or one that cannot be read, is a veto.

### 4.4 Decision code reads only clock-bound views (DE-1)

- The Orchestrator, `market` and features receive a `MarketView` and a `ResearchView` (`candidates()` with no `as_of`, bound to the engine clock and the run's vintage). The engine supplies `as_of` from `Clock.now()`.
- Only `data`, `engine` and `studies` may call `MarketData.bars(…, as_of)` or `ResearchProvider.candidates(as_of)` with an explicit time (for example `SimExecutor`'s market bar). A test in S11 fails any import of `BarStore` or `FileResearchProvider` from `orchestrator`, `market`, `risk` or `features`. Today `features/research.py` takes `now` from its caller; S11 moves it behind `ResearchView`.

### 4.5 Where the tested `resources/` modules plug in

| `velocity_resources` module | Used by |
|---|---|
| `indicators` (Decimal EMA, RSI, ATR, ADX …) | `features` (`trend.py`, `volatility.py`), `market`, `orchestrator` |
| `data.closed_bars`, `data.freshness` | not used: superseded by `engine/view.py`, `research/botdata.py` and `data/quality.py` (they take epoch floats; P03-9) |
| `persistence` (atomic writes, entry fence) | `ledger` snapshots, `execution` (a persistence failure blocks new risk); the append-only log is new (ADR-001) |
| `identity` (idempotent IDs with a persisted high-water mark) | `execution` (intent ids keyed by `(decision_id, leg)`, never reused) |
| `money.quantize` | `execution` (tick and lot rounding) |
| `stats.study_stats`, `stats.signal_combination` | `studies` |
| `ml.walk_forward_gate` | `studies` (model governance, S10) |
| `ops.process_supervisor` | runtime on the iMac |
| `ui` | dashboard |

## 5. Order and position state machine (S04-P04; revised by S04-P09)

**Order states:**
`PLANNED → INTENT_LOGGED → SUBMITTED → WORKING → PARTIALLY_FILLED → FILLED`.
- Terminal states: `CANCELLED`, `REJECTED`, `EXPIRED`.
- `UNKNOWN` follows a `PlaceResult.Unknown` (§4.2); only reconciliation resolves it.

**Rules:**
1. The intent record, with its never-reused intent ID used as IBKR's `orderRef`, is written **before** the broker call, after the send-time checks (§3.1). A failed write blocks the send.
2. An order in `SUBMITTED` or `UNKNOWN` is **never re-sent**. Reconciliation first searches IBKR's open and completed orders and its executions for that `orderRef`, and Flex for earlier days (§4.2).
3. Sizes and prices go through `money.quantize`, and are never above what risk approved.

**Position states:** `FLAT → ENTRY_PENDING → OPEN → EXIT_PENDING → FLAT`.
- **Invariant:** an `OPEN` position has exactly **one live protective stop resting at IBKR**, checked daily, because IBKR can cancel GTC orders on splits, large dividends and similar events (research 10 §2.5).

**Failure cases:**

| Case | Handling |
|---|---|
| Disconnect after send, before acknowledgement | `UNKNOWN`; reconcile by `orderRef`; no re-send until resolved |
| Partial fill, then a disconnect | Fills come from executions; the stop covers the filled quantity |
| IBKR cancels a resting stop | The daily stop check fails; re-place the stop (always allowed, §3.2); notify |
| Restart during the day | Startup reconciliation must be clean before any entry send |
| The operator trades by hand | A reconciliation mismatch: CANCEL_PENDING_ENTRIES until the operator confirms (§3.2) |
| The price gaps through the stop | The fill is recorded at the real price; the loss is counted against the halts (a stop cannot cap a gap) |
| Weekly Gateway logout | No sends; notify (EX-4); resting stops stay active at IBKR |
| Halt or kill switch | The trigger's policy in §3.2 |

## 6. Runtime and operations

- **Daily job on the iMac,** supervised (`ops.process_supervisor`). Logs and the ledger stay on the iMac and are never committed (AGENTS.md).
- **Secrets** live in the macOS Keychain (ADR-002, DE-5). **Dependencies** are pinned by version and hash (`requirements/*.txt`), and a new one needs its owning organization checked and Juno's review (DE-5, `docs/TEAM.md`).
- **Reporting:** a daily summary to Telegram and the dashboard; planning stays on the Trello board. A notifier failure is logged and never blocks or changes a decision.
- **Checks:** paper and live use `scripts/ibkr_check.py` for read-only checks.

## 7. Review closure (S04-P08)

| Finding | Closed in |
|---|---|
| P01-1 Modes, LIVE-READ-ONLY, fail closed | §2.1; ADR-002 rule 4; ADR-016 |
| P01-2 Send-time checks; D18 cap owner | §3.1; §2 (`velocity.risk` row) |
| P01-3 Risk bypassable by construction | §2.2; ADR-016 |
| P01-4 No risk step in the engine loop | §2.2 (stub now in design, code in S11) |
| P01-5 Broker vs Executor names | §1; §2.1 table; ADR-016 |
| P01-6 Halt and kill-switch policies | §3.2; §5 failure table |
| P01-7 Unowned requirements | §2 "Requirements" column and the note below it; §6 (DE-5) |
| P01-8, P01-11 (nits) | §2 "Status" column; §2 `reporting` row and §6 |
| P03-1 Orchestrator interface | §4 (planned), §4.1 `DecisionContext`, `Proposal` |
| P03-2 Untyped interfaces | §4.1 |
| P03-3 `place()` outcome; unique `orderRef` | §4.2; ADR-016 |
| P03-4 Risk sees working orders | §4.3 |
| P03-5 Decision code gets `as_of` | §4.4 |
| P03-7 Executions beyond today | §4.2 (`OutsideApiWindow`, `ExecutionHistory`) |
| P03-8 Contract (conId) lookup for US-only | §4.2 `contract`; §3.1 check 3; `OrderIntent` |
| P03-9, P03-11 (nits) | §4.5; §4 names and the CI type check |

Juno's review of this revision (`docs/reviews/S04-P08_REVIEW_2026-10-12.md`, PASS WITH FIXES): M1 (ADR-016 number), M2 (`Refused`, §4.2), M3 (REDUCE split, §3.2), M4 (read-only approvals, §2.1, §2.2) and S1-S6, S8 applied; S6 also edits requirements §7 and ADR-001 (S2). S7 (S11-S13 epics, P03-10 owner) is routed to Atlas.

Juno's S04-P10 review (`docs/reviews/S04-P10_REVIEW_2026-10-12.md`, PASS WITH FIXES): M2 (§2 `velocity.config` and `velocity.risk` rows, §2.1, §3.1 check 2), M1, M4 and S7 (§2.1) and the account-prefix nit (§4.1 `AccountSnapshot`) applied here; the rest in ADR-002 (its "Review closure"), `docs/CONFIG_SCHEMA.md` and `docs/DATA_CONTRACTS.md` §3.

Outside this package: P01-9 (model registry: one line in §2 `studies`; detail in S10); P01-10 and the order-level halt detail (S04-P09); P01-12 (the backlog no longer says "shadow, paper and live"); P03-6 (built in S05-P10/P11); P03-10 (one writer for `arrivals.json`): open, for Atlas to route.
