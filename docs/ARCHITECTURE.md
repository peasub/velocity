# Velocity architecture (S04)

**Status:** draft 2026-10-12. Reviewed 2026-10-12 (S04-P01, PASS WITH FIXES): `docs/reviews/S04-P01_REVIEW_2026-10-12.md`; §4 reviewed 2026-10-12 (S04-P03, PASS WITH FIXES): `docs/reviews/S04-P03_REVIEW_2026-10-12.md`. Revised in S04-P08 to close those findings (map in §7); the new order-path decisions are ADR-016. §5 was revised in S04-P09 to close Juno's S04-P04 review (map in §8; ADR-018).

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
| `velocity.risk` | S12 (review spine built in S12-P02: `engine.py`, `limits.py`, `account.py`, `sources.py`, `record.py`; `confirm`, halts and the kill switch to come) | Independent review: approve, shrink or veto; its own view of exposure (§4.3); limits and halts; the kill switch (§3.2); the send-time checks (§3.1); the account and mode guard, including the startup agreement check (§2.1); its own `risk` section, which only it receives from `velocity.config` (loaded, validated and hashed there, never parsed again; ADR-002 rule 3), read once and frozen with no hot reload (a halt may only tighten); the **D18 test-dollar ceiling** (a code constant, ADR-002); vetoes any short sale and any contract that is not a USD stock on a US venue | RK-1 to RK-5, SC-1, SC-2, SC-6, SC-9 (the test cap) | import the Orchestrator's internals; trust a caller's portfolio |
| `velocity.execution` | S13 | `LiveExecutor`: the order manager and state machine (§5); intent ids; the intent record written before every send; resting stops; accepts only risk-issued approvals (§2.2) | EX-1 to EX-3, RK-4 | decide what to trade; retry `place` |
| `velocity.broker` | S13 (read-only checks built in `scripts/ibkr_check.py`) | `BrokerReader` and `BrokerWriter` (§4.2); `IbkrReader`, `IbkrWriter`; the Flex history read; the IBKR Canada account through IB Gateway | SC-3, EX-2 (history), EX-5 | hold state Velocity relies on |
| `velocity.ledger` | S11 (journal in memory today, `runner.py`) | The append-only decision ledger and order/fill journal; state snapshots | OR-6, DE-3 | change past records |
| `velocity.reconcile` | S14 | Reconciliation at startup and daily: IBKR is the truth for holdings, the ledger for intent; Flex for days before today | EX-1, EX-3 | fix a mismatch silently |
| `velocity.reporting` | S15 (`redact` and the Telegram notifier built) | Daily summary, dashboard data, health states, Telegram (D19); notifier calls are fire-and-forget, except that a failed Gateway-down alert is itself a health state | DE-3, EX-4 | influence decisions (telemetry has no side effects) |
| `velocity.engine` | built | The one daily loop (`runner.py`, ADR-006); clocks and the OPEN/CLOSE timeline (`clock.py`); the look-ahead guard `MarketView` (`view.py`); simulated fills, IBKR Fixed commissions and cash-account accounting for the backtest (`fills.py`, `costs.py`, `portfolio.py`; long only, never short) | DE-4, SC-4, SC-1 (backtest) | decide what to trade |
| `velocity.features` | built | Versioned features known at a session's close, with a registry and a leakage test (S09) | DE-1 | create orders |
| `velocity.studies` | built | Controls and baselines, pre-registration records, study panels, statistics (ADR-004); the model registry when models arrive (S10, Gate D promotion) | SC-5 (survivorship statement) | run in the live process |

**Not owned by code:** SC-6 (the operator converts CAD to USD by hand) is enforced as a veto in `velocity.risk`: any FX (`CASH`) or non-USD contract is refused, so Velocity can never convert currency. DE-5 (Keychain secrets, hash-pinned dependencies, owner check) is a runtime and CI rule (§6, ADR-002).

### 2.1 Modes (SC-8, SC-9; ADR-002)

- **One explicit setting** chooses the mode: `environment.mode` in the mode's file, matching the command line (`docs/CONFIG_SCHEMA.md`). There is **no default**. A missing, misspelled or unknown mode refuses to start, and so does any disagreement between file, command line, `--live` flag, Gateway port, account kind and (LIVE) the allow-list.
- **Who checks what.** `velocity.config` checks the file's mode against the command line and `--live`. The startup agreement check on the Gateway port, the account kind and (LIVE) the allow-list is run by `velocity.risk` after startup reconciliation, using `BrokerReader.account()`. The allow-list holds full account ids in machine-local settings and is compared exactly (ADR-002 rule 2, `docs/CONFIG_SCHEMA.md`).
- **Settings are read once and frozen**, with no hot reload. `velocity.config` loads the `risk` section and hands it only to `velocity.risk`; the Orchestrator never holds a copy.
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
- LIVE is reached only through the steps of SC-9: paper (S17, Gate I), live read-only, the small-dollar test under the D18 cap (S16), and beyond it only Gate J plus the operator's written approval. What authorizes the first test order is ADR-012.

### 2.2 Who calls whom: risk cannot be skipped (OR-7, RK-1; ADR-016)

- **The engine loop is the only coordinator.** It calls the Orchestrator, then risk, then the Executor. The Orchestrator never holds a reference to risk, execution or the broker.
- **Execution accepts only a risk-issued approval.** `Executor.submit` takes `Approved | Shrunk` values (§4.1), never a proposal or a raw order request. An approval:
  - is made only by `velocity.risk.approval.issue()`: the constructor works only while `issue()` runs, `verify()` checks a digest of every field before any executor queues it, and an AST test fails any other module that reaches `issue` (§4, Built);
  - is recorded in the ledger as a `risk_review` with its `approval_id` before it is returned;
  - carries the decision id, the approved quantity, the price cap, the protective stop, `valid_for_session`, the mode and the risk-settings hash.
  - Review changes quantities only: every price passes through unchanged (`_check_verdict`). S12-P02 keeps it so and proposes that it stay so at review (PROPOSED, `docs/DECISIONS.md` deferred decisions); tightening a stop belongs to `risk.confirm` at send time under rule P (§3.1, §5.2; Juno's S11-P01 review round 2, N7).
- **The ledger binds every intent to its exact approval** when the intent is appended, in the same step as the write (`AppendLog`, S11-P07; Juno's S11-P07 review, should-fix 5): the `approval_id` was recorded by risk as APPROVED or SHRUNK (once), belongs to this decision and its security, was issued in the intent's mode (and the file is that mode's ledger), is not the approve-all stub's outside DEV and BACKTEST, and was not revoked by a later VETOED review of the decision at either stage (a second review of a decision is such a veto, so it revokes the first: fail closed); the intent's leg is one of the approval's, unused (consumption is per `(approval_id, leg index)`), on the same side and for no more shares than approved; only BUY, TRIM and EXIT decisions get intents. **Not checked by the ledger yet** (S13's executor, with its tests): that the approval is valid for today's session, that the intent's prices are within the approved ones, and a CONFIRM approval at send time (§3.1). Python cannot make a type truly unforgeable (INFERRED), so for what it checks the ledger is the guard that does not depend on the process, and the type is the first one; an AST test (S12-P02, `tests/velocity/seam_scan.py` `scan_approvals`) also fails any module outside `velocity/risk` that builds or writes a `risk_review` record (a call argument, keyword, dict value or assignment of the kind; comparing it, a dict key or index, and `records("risk_review")` are reads).
- **Every stop re-place or ratchet gets a fresh approval** from `risk.confirm` (§3.1), because the original leg is already consumed.
- **The shared engine loop gets its risk step now, in every mode** (DE-4): `on_close → orchestrator.decide → risk.review → journal (decision + risk_review) → executor.submit(approvals)`. `runner.run()` takes the risk engine explicitly: `velocity.risk.engine.Risk` (S12-P02), or the `ApproveAllRisk` stub in DEV and BACKTEST, named so in the journal, so the backtest prices the same seam live uses. Code change: S11 (with the Orchestrator rename, §4.1); the engine S12-P02.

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

1. **Account and mode** (RK-5; owner `velocity.risk`): a fresh `BrokerReader.account()` read. The account kind matches the mode (`DU…` in PAPER, and on `paper_allow_list` when it names any; a live `U…` account on `live_allow_list` in LIVE_READ_ONLY and LIVE, an exact match on the full id; any other prefix refuses), and the snapshot is from this connection.
2. **Fresh risk check** (owner `velocity.risk`, `risk.confirm(approval)`): `halt_state()` read now, not at T; exposure rebuilt now (§4.3); remaining settled cash; in LIVE the **D18 test cap** (owner `velocity.risk`, code constant, ADR-002; configuration may only tighten it). Risk may shrink or veto; it never enlarges.
3. **Contract** (D1, SC-2, SC-6): `BrokerReader.contract(con_id)` confirms `STK`, `USD` and a US primary exchange (ADR-009), and that it matches the intent. The intent's `route` must be `SMART` or a named US venue (NYSE, NASDAQ, AMEX, ARCA, BATS); any other value is refused (D1).
4. **Intent written and fsynced** (§5 rule 1; DATA_CONTRACTS §4), with the results of checks 1-3.
5. **`BrokerWriter.place(intent)` once.** Its result is handled as in §4.2; it is never retried.

Protective stops (a place, a re-place or an amend) and a stop that fires as a sale (rule P, §5.2: the position's stop leg, under that leg's approval) pass checks 1 and 3 and an always-allowed form of check 2: no halt blocks them (§3.2), but risk checks the quantity against Invariant S and the price against the stop price rule P (§5.2), and may only tighten it. Rule P's clamp inside the margin is the one bounded exception (review S04-P09 round 3, R6).

### 3.2 Halts and the kill switch (RK-3, requirements §7)

RK-3's four policies are **STOP_ENTRIES**, **CANCEL_PENDING_ENTRIES**, **REDUCE** and **FLATTEN**. Every trigger names one; the table below is the single source for §5 and for `velocity.risk`.

| Trigger | Policy | Entry orders | Protective stops (RK-4) |
|---|---|---|---|
| Daily loss halt (requirements §7) | STOP_ENTRIES; Telegram | no new ones | always allowed |
| Total loss halt (requirements §7) | STOP_ENTRIES; the operator reviews; Telegram | no new ones | always allowed |
| Reconciliation mismatch (§5.3; quantities split-adjusted) | CANCEL_PENDING_ENTRIES | none sent; working entries cancelled | always allowed, for the quantity Invariant S protects (§5.2) |
| Unexplained quantity (`UNEXPLAINED_QTY`, §5.3: no Velocity execution explains `held` ≠ `expected`) | CANCEL_PENDING_ENTRIES (a MISMATCH); never REDUCE; Telegram, urgent | none; none in that name until it is explained (§5.3 security block) | always allowed, for `min(held, expected)` at a rule-P price |
| Lost connection / Gateway down / weekly logout (EX-4) | CANCEL_PENDING_ENTRIES once connected again; no sends meanwhile | as left | resting stops stay at IBKR |
| Stale data, broken ledger chain, missing Telegram or Flex secret (ADR-002) | STOP_ENTRIES | no new ones | always allowed |
| A position's quantity above what risk approved, the excess **explained by Velocity's own executions** (a duplicate or over-fill, `KNOWN_QTY_DIFF`; RK-2, EX-2) | REDUCE: the engine turns the halt into an EXIT proposal for the explained excess only, reviewed by risk and sent through §3.1 as a MOO before the open, like a TRIM (§5.2 rule c); Telegram | no new ones in that name | always allowed, sized to the shares held |
| A limit breached by price movement (RK-2: a position, industry or total value grows, or equity falls) | STOP_ENTRIES in that name (no adds); notify. The Orchestrator may propose a TRIM, which risk reviews as usual | no new ones in that name | always allowed |
| Operator's kill command | the policy the operator names; FLATTEN only on the operator's command | as named | removed only by FLATTEN |

- Velocity never REDUCEs or sells shares its own executions do not explain (§5.3 `UNEXPLAINED_QTY`, review S04-P09 M1).
- A stop the price has already gone through (rule P, §5.2) is sold as the stop firing: that is the approved protective leg, not a sale started by risk (review S04-P09 round 2, N1).
- Risk never starts a sale on its own for a market-driven breach: that would be an exit rule no study has priced (OR-3, OR-4). The backtest's risk step applies the same table (DE-4).
- "Pending" means **entry** orders only (requirements §7 says the same since S04-P08); a resting stop is never cancelled by a halt, a mismatch or a disconnect. Placing, re-placing or ratcheting a stop is always allowed and still passes risk, which may only tighten it and checks its price against a fresh reference (§5.2 rule P).
- The order-level detail is §5: split-aware expected quantities (§5.2), one seller per position (Invariant S), `CANCEL_PENDING`, and the reconciliation classes (§5.3).

## 4. Interfaces (S04-P03)

Python `Protocol`s, type-checked in CI (S11 adds the check; P03-11). Value types are frozen dataclasses. Money is `Decimal`; quantities are `int` shares; every instant is a timezone-aware UTC `datetime` and a naive one raises (built: `as_utc`, S05-P10/P11); trading sessions are exchange-calendar `date`s (ADR-007, ADR-008).

**Built:**
- `Clock`: `now()`, `is_trading_day(day)`, `last_closed_session()` (`velocity/engine/clock.py`).
- `MarketData`: `bars(security_id, start, end, as_of)` (`velocity/data/store.py`); `corporate_actions(security_id, as_of)` is not built (`velocity/data/corporate.py` applies actions on read). Restricted to `data`, `engine` and `studies` (§4.4).
- `MarketView`: `bars_between(security_id, start, end)`, `history(security_id, sessions)`; no `as_of` from the caller, and no reachable store or clock (`velocity/engine/view.py`; Juno's S11-P01 review, F6).
- `ResearchProvider`: `candidates(as_of) -> list[Candidate]` (`velocity/research/provider.py`). It only reads: first-seen times have one writer, the mirror job (`velocity/research/archive.py`, P03-10, closed in S06-P02).
- `ReportRequester`: `request_report(symbol, reason) -> ReportRequest | None` (`velocity/research/requests.py`, S06-P02; RI-7). For the engine, never decision code: PAPER and LIVE get a `RequestList`, every other mode `NoRequests`, which records nothing (`velocity/engine/wiring.py` `requester_for`, S11-P03). `run(…, requests=…)` asks it, after each close's approvals are submitted, for a fresh report wherever a decision carries one of the seam's `REQUEST_CODES` (`velocity/orchestrator/types.py`: provisional, doubted, or a newer run rejected; the engine imports no rule module); a failed request is logged and the run goes on, whatever it raises (`ValueError`, `ClockBehind`, `FileNotFoundError`, `LockBusy` and any `OSError` are also recorded in `Asked.error`; Juno's S11-P03 review, P2-1 and P3-7). `run()` refuses any requester but `NoRequests` unless the executor is PAPER or LIVE. `deliver(list, notifier)` sends pending requests to the operator through a `Notifier` (`velocity/reporting/notify.py`: `TelegramNotifier`, credentials from the Keychain only) and marks them delivered only after the send.
- `Orchestrator.decide(ctx: DecisionContext) -> list[Proposal]` (`velocity/orchestrator/types.py`, S11-P01). `Strategy.on_close` and `OrderRequest` are retired; order requests are `Proposal.legs` (`Leg`).
  - **Entry rules** (`velocity/orchestrator/entry.py`, `EntryRules`, `entry.v1`; S11-P03, PROPOSED until Juno's review): one decision per fresh SI2601 run's security per close, NO TRADE, WATCH, HOLD (held: no adds) or BUY, each with its reason codes, and each code with its evidence in `entry.EVIDENCE` (a study verdict, the control, or a constraint). A BUY needs a FRESH run (RI-4) whose security id matches, served by `research_features` with the ISIN alone (stricter than with the IBKR name) and named in `Proposal.research`; no doubt, ISIN conflict or rejected newer run; SI2601's verdict a buy (PROPOSED); 252 sessions of history, with OK bars in the 20 sessions the liquidity floor and ATR(14) read (an older SUSPECT bar does not block, while the round lot reads all 252 closes; Juno's S11-P03 review, P3-5); the liquidity floor in shares (`velocity.data.volume`'s round lot); ADR-019's blackout CLEAR. The BUY is a market-on-open entry (the control, OR-4) with a 3 × ATR(14) trailing stop (VH-02, a risk control); SI2601's levels are recorded as agree or disagree only (RI-3). It asks for at most the whole shares an even split of the cash pays for at the close, slippage and fees included (`EntryRules(fees=…)`, the executor's schedule; P1-1). Risk sizes it, and vetoes it in PAPER and LIVE as `ENTRY_UNBOUNDED` until a bounded next-open entry is pre-registered.
  - `Leg` is long or flat (SC-1): an entry is a BUY, and an exit or protective leg is a SELL; a protective leg is a stop or a trailing stop. A leg carries only its kind's price, a finite `Decimal` above zero. An entry is DAY unless set otherwise; stops and exits are GTC.
  - **Exit rules** (`velocity/orchestrator/exits.py`, `ExitRules`, `exit.v1`; S11-P04, PROPOSED until Juno's review): one decision per held security per close, HOLD or EXIT, from the plan recorded at its entry and nothing else (never research or prices: no new opinion mid-trade, PRODUCT §6). The plan (`ExitPlan`) is the BUY's 3 × ATR(14) trailing stop, which rests from the first fill, a time limit of 20 sessions sold at the open (the study control's horizon; ADR-019's window is it + 1) and the sale at the open before an expected release (ADR-019's PROPOSED default; read through `EventsView.reacts_within`), a risk rule for dates that move or are learned after entry: VH-06's arm C decided once at entry, on signals with no blackout, so its figures do not price this form (Juno's S11-P04 review, P2-2). An unknown date, or earnings data that cannot be read (`LookupError`, `ValueError`; any other error stops the run), is held and said so; a position without a plan is held under its stop and flagged. exit.v1 never proposes a TRIM. Each code has its evidence in `exits.EVIDENCE`. `TradePlan(EntryRules())` is the rules as traded: exits decide every held name, the entry rules' decisions on those are dropped, and every BUY carries the plan; entry rules run alone hold until the trail fires (Juno's S11-P03 review, P2-3).
  - `Proposal`: a BUY carries an entry leg and at most one protective stop, never an exit leg; its exit plan is `Proposal.plan` (OR-1), which only a BUY may carry. TRIM and EXIT carry exit legs only, and a TRIM's are market-on-open (ADR-018 rule 3).
  - `DecisionContext` has `working` (orders still working, by security) besides holdings and cash, and `positions` (S11-P04): each held position as `Held`, with the BUY that opened it, the session of its first fill, the sessions held (that session counted as one) and the plan of that BUY, recorded when risk approved it (risk reviews the legs, never the plan). The engine builds it from `Executor.opened()` and the plans of approved BUYs; decision code never counts sessions itself. The market condition and settled cash are not built yet; `cash` is total cash (F4, F5).
- **The engine loop's risk step** (`velocity/engine/runner.py` `run(…, orchestrator, executor, risk, research)`): decide → `risk.review` for every proposal with legs → journal (`decision` and `risk_review` lines) → `Executor.submit(approvals)`. `risk` is a required argument: the risk engine `velocity.risk.engine.Risk` (below), or `velocity.risk.stub.ApproveAllRisk(mode)`: DEV or BACKTEST only, with no default, read-only, and every review marked `STUB`. The journal's `risk_review` line comes from `velocity.risk.record.review_line`; the loop builds none itself. The loop fails closed with `SeamError` (Juno's S11-P01 review, F2, F3, F7):
  - the views must read on the run's clock;
  - an orchestrator that prices its BUYs with a cost schedule (`EntryRules.fees`) must use the one the simulator books (`SimExecutor.schedule`), checked before the first event; an executor without a schedule (paper and live) is not compared, and neither is risk's (Juno's S11-P03 round-2 review, R2-1);
  - each close's proposals are listed before any review, and only real `Proposal`s pass;
  - a repeated `decision_id` is refused;
  - a verdict must answer its own proposal: same ids and session, the same legs and prices, and quantities no larger. APPROVED means identical; SHRUNK means at least one leg smaller;
  - the stub may drive only a DEV or BACKTEST executor.
- `Approval` / `Vetoed` (`velocity/risk/approval.py`): an approval exists only if `issue()` made it (F1):
  - the constructor works only while `issue()` runs, so `Approval(...)` and `dataclasses.replace` raise;
  - copying, pickling and subclassing raise;
  - `issue()` records each approval's digest, one approval per `approval_id`, and `verify()` checks the exact type and that digest, so a value built around the constructor or changed afterwards is refused;
  - the digest takes exact built-in types only: an `int`, `Decimal` or `str` subclass can print one value and hold another, so it is refused. `Approval` also checks that its mode is a known one and its session a date (round 2, N6);
  - `verify()` refuses a stub approval outside DEV and BACKTEST, whatever its mode label says. It checks each of the stub's three marks on its own: a `STUB` reason, `risk_hash` "stub" and an id starting `STUB-`. So relabelling the stub takes more than changing its mode, or its reason constant as well (N6; S11-P11 review, J5). A stub rewritten in memory is out of reach of `verify`; the ledger still refuses its intent, because the stub never records a review and an intent needs one, and the ledger refuses the stub's marks in any approval outside DEV and BACKTEST (S11-P07). S13's executors call `verify` too;
  - the digest registry lives as long as the process and is never emptied, so an id must be unique in the process. S12-P02 makes it so: every issuer takes its id from `new_approval_id(prefix, decision_id)`, one process-wide counter, and the risk engine also skips any id its ledger already holds, so a restarted process never reuses one (N6; S11-P11 review, J6);
  - an AST test fails any module outside the `velocity/risk` folder (matched by path, not substring), in `velocity/`, `scripts/` or `dashboard/`, that imports or reaches `issue` or the issuing internals (by name, alias, relative import, star import, attribute, string, `getattr` or `vars`) or subclasses `Approval`, or that reaches a private member of a `velocity.risk` class on another object (`r._size`, `Risk._new_id`; Juno's S12-P02 review, N1). It is a lint; `verify()` is the runtime check (N5; S11-P11 review, J2). Inside `velocity/risk`, `issue` is called only from a `review` method, so no private method returns an approval that skipped the ledger, and `Risk` cannot be subclassed to override a check (N1; tests pin both, and the scan also flags a subclass outside `velocity/risk`).

  The ledger's binding of every intent to its recorded approval (§2.2; S11-P07) is the guard outside the process; S13 adds the session, price and CONFIRM checks.
- `ResearchView` (`velocity/engine/view.py`): `candidates()` and `now()`, bound to the engine clock. `features.research.research_features(view, ticker, isin=…)` is the decision-code entry; `research_features_at(provider, ticker, now, …)` stays for engine, studies and tests.
- `EventsView` (`velocity/engine/view.py`, S11-P11): `next_release(security_id)` and `in_blackout(security_id)`, read through `velocity.data.earnings` at the engine clock; `reacts_within(security_id, sessions)` (S11-P04) gives the same three-way answer with the caller's window, for a held name's exit (`NoEarnings` raises). A past release counts from its SEC filing time, and a calendar row from when it was fetched (ADR-019). `run(…, earnings=…)` hands it to decisions as `DecisionContext.events`, and refuses one bound to another clock (round 2, N4). Juno's S11-P11 review:
  - both reads take the seam's id (`NYSE:LHX`); `universe.ticker_of` maps it to the calendar's ticker in one tested place, and any other form raises, so an id it cannot key never reads as "no release" (J7);
  - without an earnings view, `ctx.events` is `NoEarnings`: every new entry is in blackout and `next_release` raises (ADR-019 fails closed; J8). `DecisionContext` puts it in place of a missing view, so a rule never sees None. A view with no data for a stock answers UNKNOWN, which blocks by default; S11-P03's wiring (`velocity/engine/wiring.py` `sec_releases`, `events_view`) raises `LookupError` for a security it cannot map, which the entry rules read as no data, never as "no release" (round 2, K1).
- `Executor` (`on_open`, `submit(approvals, session)`, `on_close`, `holdings`, `cash`, `working_orders`) and `SimExecutor` (`velocity/engine/runner.py`). `SimExecutor(portfolio, schedule, store=…, mode=…)` reads the simulated market from its own store and holds no decision view. If an executor does read through a view, `run()` refuses it unless it is on the run's clock. Juno's S11-P01 review, rounds 1 and 2:
  - **`submit` is all or nothing:** every order, a trailing stop's starting close included, is built before anything is recorded. Each approval must pass `verify`, match the executor's mode and session, and be unused for that leg.
  - **Brackets:** a protective leg is a GTC child of the entry in its approval, for exactly the entry's quantity. It works only after the entry fills, for the shares filled so far, and never for more than approved. On the bar its entry fills inside the bar (a limit or a stop fill), it is matched from that fill price, so it never sells above the entry. It is re-armed for later fills only while the entry still works, and dropped when the entry ends unfilled. A stop at or above a limit entry's price is refused (`Proposal`), and so is a trailing stop that would start there (`submit`, which knows the starting close; S11-P10 review round 2, N4). There is one protective stop per position (S11-P10 review, R1-R3, R5, R8).
  - **One seller:** on each bar, market-on-open orders trade first (the auction), then the auction's amends, then sell stops, then the rest. A sell is cut to the shares held, a stop never exceeds the shares held, and at FLAT every leftover sell is cancelled (ADR-018; R4, R7).
  - **OCA, TRIM, cancel and modify** (S11-P04; ADR-018 rule 3, §5.2; S04-P04 review F3): each position has one OCA group (`<security>#<n>`). Its stop and a full exit are in it, and a fill of either, a partial one too, cancels the other (`ocaType=1`; UNVERIFIED for a partial fill until S17); a stop so cancelled is re-placed at once for the shares left, at its level, in the group. A full exit also cancels the security's working entry, so an EXIT leaves the position flat (R9 closed). An exit of part of the position is a TRIM, market-on-open only: the stop is amended down by its size at submit and back to the shares held after the auction (Invariant S a; Juno's S11-P10 review round 2, N2). `cancel(order_id)` takes a working entry or exit out, never a stop while shares are held; `modify(order_id, quantity=, stop=)` amends a protective stop in place: its price only up (`WOULD_LOOSEN`; the same level changes nothing), its size exactly Invariant S (a), the shares held less any working TRIM (never fewer while shares are held: a smaller stop waits for S13, which knows the sell orders Velocity cannot match), and 0 cancels it only when (a) is 0 (Juno's S11-P04 review, P1-1). A TRIM cancelled before the open gives its stop back at once. The simulator's `modify` has no compare-and-set; S13's `BrokerWriter.amend` has it (`AMEND_STALE`). An entry and a full exit on one security at one close are refused, and so is an entry while a full exit works (Juno's S11-P04 review, P3-3). `opened()` names, per held security, the decision whose entry opened the position and the first fill's session. These are on the `Executor` seam, which S13's IBKR executor implements too.
  - **No stacking:** one working entry and one working exit per security, and an exit may not sell more than is held.
  - **DAY orders end with their session,** even when the stock has no bar that day.
  - **Ticks:** the simulator fills at any decimal price, because backtests run on adjusted history, which is off the tick grid. S13 owns tick rounding: it rounds each price to the contract's minimum tick at send, in the safe direction (a BUY limit down, a SELL limit up, a stop up), and refuses a price it cannot round (PROPOSED; round 2, N7). PARITY.md lists the difference.

- `Risk` (`velocity/risk/engine.py`, S12-P02; "RiskManager", master prompt §31): `review(proposal) -> Approval | Vetoed` (APPROVED or SHRUNK), appended to the ledger as a `risk_review` record before it is returned (`record.review_record`). Built with `Risk.from_settings(settings, …)` or directly, with its own sources (`velocity/risk/sources.py`, §4.3): `ExposureSource` (`SimExposure` over the simulator in a backtest), `MarketView`, `ResearchView`, `ContractSource` (`KnownContracts` in a backtest), `ReviewLedger` (`AppendLog`), and in PAPER, LIVE_READ_ONLY and LIVE an `AccountSource`, read for every review. `run()` refuses a `Risk` whose market or research view reads on another clock than the run's (`Risk.bound_to`; Juno's S12-P02 review S1), as it does for the other views, and any risk engine but the approve-all stub that has no `bound_to`, so a wrapper cannot hide the check. Rules:
  - **vetoes for every proposal:** the account does not match the mode (`risk.account`: PAPER needs `DU…`, and one of the `paper_allow_list` ids when it names any; LIVE_READ_ONLY and LIVE a `U…` id on `live_allow_list`; each mode is handed only its own list, `docs/CONFIG_SCHEMA.md`; RK-5); a non-US listing id, or a contract that is unknown, not `STK`, not USD, not on a US venue or not the one proposed (SC-1, SC-2, SC-6, D1); an exposure that cannot be read or is for another session; a decision already reviewed (also across a restart, from the ledger); a sale of more than is held, counting working exits and exits approved at this close (SC-1);
  - **for a BUY only** (an exit is never blocked by these): no valid, fresh SI2601 run for the security in the research view at decision time, or only provisional runs (ADR-013 rule 4, RI-4); a fresh run of the security that another fresh run may have replaced without Velocity being able to tell, checked for every fresh run of the security, not only the newest (`RESEARCH_AMBIGUOUS`: another company key on its ticker and framework, as new or newer, that may be the same company; `research.provider.possible_replacements`, the rule the research features read, compared with no company name, so a run with another valid ISIN on its ticker and framework, as new or newer, counts whatever its name: ADR-010 point 8 as changed on 2026-11-04), or fresh runs of the security on one framework that carry different valid ISINs (one is wrong, or it changed; ADR-010 amendment of 2026-10-29, points 3 and 8, S06-P11); new entries blocked by the settings (`entries_allowed`); in PAPER, LIVE_READ_ONLY and LIVE, an entry that is not a LIMIT (`ENTRY_UNBOUNDED`: a market-on-open or buy-stop entry has no price bound, so a gap at the open would break the position cap and the planned loss; DEV and BACKTEST keep both, since "buy at the next open" is the required study control; Juno's S12-P02 review M1, S11-P08 must-fix 1); no protective stop, a stop not below the entry's reference price, or no price to size the entry by (a trailing buy, or no close in 31 days);
  - **sizing:** the largest whole quantity inside one position (`max_position_usd`, and `max_position_pct` of equity: the smaller), the total invested (`total_capital_usd`), the position count (`max_positions`) and the planned loss at the stop after IBKR's costs (`planned_loss_per_trade_usd`). A working entry, and an approval issued earlier at the same close, count as filled; in PAPER, LIVE_READ_ONLY and LIVE a working entry that is not a LIMIT (placed before M1, or by hand) has no bound to value it by, so new entries wait (`NO_MARK`). Entry and stop shrink together; 0 is a veto. The record names the limits checked with their values;
  - **limits:** `risk.limits.check_limits` refuses, on its own, limits above D18 in LIVE and LIVE_READ_ONLY and outside requirements §7 in PAPER; DEV and BACKTEST take any consistent limits, so a backtest wired in code can model the $300 test (a mode file cannot: the loader keeps it inside §7);
  - **reference prices:** the newest close is the newest bar within 31 days, the simulator's trail window, read once per close (a failed read is no price, so a veto); a LIMIT entry at its limit, the most it can pay; in DEV and BACKTEST only, a market-on-open entry at the newest close and a buy stop at the higher of its stop and the newest close, where a gap at the open can exceed a cap by the gap (simulation only; a send-time `confirm` could not bound them, because the opening price does not exist when the order is sent); a trailing protective stop starts at the newest close minus the trail. Planned losses use `execution.slippage_bps` (`Risk.from_settings`);
  - **exits** pass the account and contract checks like every order (§3.1 checks 1 and 3); the short-sale check does not count the position's own protective stop, which execution cancels or resizes before an exit is sent (ADR-018, §5.2).

**Planned** (names in brackets are the master prompt's, §31):
- `RiskEngine` ("RiskManager"): `confirm(approval) -> Approved | Shrunk | Vetoed` (send time, §3.1); `halt_state() -> HaltState` (S12-P05). Exposure comes from risk's own `ExposureSource` (§4.3), never from the caller.
- `BrokerReader` and `BrokerWriter` (§4.2).
- `ExecutionHistory`: `executions(start: date, end: date) -> list[Execution]`, Flex-backed (§4.2).
- `Ledger` = `velocity.ledger.AppendLog` (S11-P02, S11-P07):
  - `AppendLog.open(path, mode=None, adopt=None)` locks the file, then verifies the chain and the head anchor; `mode` refuses a file that holds another mode's records; `adopt=Adoption(reason, operator_words)` is the runbook's operator step for a log that never had an anchor (`docs/runbooks/LEDGER_REPAIR.md`);
  - `append(kind, record, now=)` returns the stored record with `seq`, `prev_hash`, `hash` and `written_at`;
  - `records(kind)` iterates copies; `approval(approval_id)` is the recorded, unrevoked approval or None; `mode` is the file's mode;
  - there is no update or delete.
  - **One file per mode** (`persistence.ledger_path`) holds every kind: decisions, risk reviews, config records, intents, order events, fills and outcomes. The first record that names a mode binds the file to it, and a record of another mode is refused. The one-time-id and cross-record checks (an intent bound to its decision and approval, §2.2; a fill, an order event and an outcome need their intent or decision) therefore run on one file. `journal_path` is reserved and unused.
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
| `OrderIntent` | intent_id (= IBKR `orderRef`), approval_id, decision_id, leg, purpose (`ENTRY`, `PROTECTIVE`, `EXIT`), con_id, security_id, `sec_type="STK"`, `currency="USD"`, primary_exchange, route (`SMART` or a US venue), side (BUY/SELL only), quantity, type (`MOO`, `LMT`, `STP`, `TRAIL`: the engine's set), limit/stop/trail, TIF (`DAY`, `GTC`, `GTD`), `valid_for_session`, mode, `client_id`, planned `order_id`, `oca_group`, `amends` (an amend's target stop), `from_stop` and `from_quantity` (an amend's starting values, for the compare-and-set in §4.2), send-check results. Built in part: `velocity/broker/types.py` (S04-P09) | execution |
| `BrokerRef` | order_ref, order_id, client_id, perm_id (when known); match keys in that order (§5.1 rule 4). Built: `velocity/broker/types.py` | broker |
| `PlaceResult` | `Acknowledged(broker_ref, at)` · `Rejected(code, text, at)` · `Refused(code, at)` · `Unknown(detail, at)` | broker |
| `AccountSnapshot` | account_id (masked outside `velocity.risk`), kind (`PAPER` if `DU…`, `LIVE` if `U…`; any other prefix is unknown and refuses, as `scripts/ibkr_check.account_kind` does: fail closed), currency, cash, settled cash, net liquidation, as_of | broker |
| `BrokerPosition` | con_id, symbol, quantity, average cost, as_of | broker |
| `BrokerOrder` | order_ref, broker_ref, con_id, side, type, quantity, filled, remaining, status, limit/stop, as_of | broker |
| `Execution` | exec_id, order_ref, broker_ref, con_id, side, quantity, price, commission (may arrive later), currency, executed_at | broker / Flex |
| `ContractDetails` | con_id, symbol, sec_type, currency, primary_exchange, min_tick | broker |
| ledger record | a flat JSON object: the kind's fields (DATA_CONTRACTS §§3-4) plus `kind`, `seq`, `prev_hash`, `written_at` and `hash` | ledger |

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
  - `Rejected` only when IBKR refused the order. When Velocity refuses before sending, `place` returns `Refused(code, at)` (`DUPLICATE_INTENT`, `CONTRACT_MISMATCH`, `NOT_CONNECTED`, `CLIENT_ID_MISMATCH`, `IS_AN_AMEND`): this call sent nothing. A `Refused(DUPLICATE_INTENT)` never changes the state of the intent it names, which may be live at IBKR. Any other `Refused` on an intent's first send ends it as `REJECTED` (provably never sent);
  - **never retried by its caller.** A new attempt is a new intent under a new id, and only after the old one is proven absent (S04-P09 F1);
  - refuses a second `place` for an `intent_id` it already sent in this process (defense beside the ledger check).
- `cancel(broker_ref) -> PlaceResult`, with the same rules, except one: a cancel that returned `Unknown` may be sent again once reconciliation shows the order still working, so CANCEL_PENDING_ENTRIES can always finish.
- `amend(intent) -> PlaceResult` (ADR-017 rule 6, ADR-018; Protocol and reference fake built in `velocity/broker/writer.py`, `fake.py`, S04-P09): **protective stops only**. It modifies the same IBKR order (same `order_id`, `client_id`, `orderRef` and `permId`) and never cancels first. The amend is its own ledger intent: `amends` names the stop's intent id, `from_stop` and `from_quantity` record the working stop it was computed from, and `stop` and `quantity` are its targets.
  - It refuses, sending nothing: when `amends` is empty (`NOT_AN_AMEND`); when the target is not exactly one working SELL STP with that `orderRef` and `order_id` (`AMEND_TARGET_UNKNOWN`); when the stop belongs to another client id (`CLIENT_ID_MISMATCH`); **when the working stop equals neither the from-values (a first send) nor the targets (a re-send of the same amend)** (`AMEND_STALE`, compare-and-set, review S04-P09 M3); when the new stop price is lower (`WOULD_LOOSEN`); or without the IBKR link (`NOT_CONNECTED`).
  - Quantity may change, to keep Invariant S (§5.2). The price must pass rule P (§5.2), which risk checks before the send.
  - A failed or `Unknown` amend leaves the old stop working.
  - **Re-send after `Unknown`** is the one exception to §5.1 rule 2 (b): the same amend may be sent again under its own id only while it is the latest amend for that stop and `held` is unchanged since it was computed. Otherwise execution reads the stop and `held` again and computes a new amend (a new intent id). The compare-and-set is the writer's own guard if that rule is missed: a re-send after the stop changed is `AMEND_STALE`, never applied (`test_a_stale_amend_is_refused_not_applied`, Juno's reproduction), unless the stop changed back (ABA): only the executor rule catches that (§5.4; review S04-P09 round 3, R5).
  - `place` refuses an amend intent (`IS_AN_AMEND`) and `amend` refuses a new one (`NOT_AN_AMEND`).
- **`orderRef` is unique by Velocity's own rule:** IBKR does not enforce it (research 10, [NT-IB]). The `intent_id` comes from `identity.SequenceAllocator`, keyed by `(decision_id, leg)`, with a persisted high-water mark, and the ledger confirms it unused before the send (DATA_CONTRACTS §4).

### 4.3 What risk sees (RK-1, RK-2)

Risk builds its own `Exposure` through an `ExposureSource` given to it at wiring time, never from the Orchestrator:
- **paper and live:** `BrokerReader.positions()` and `open_orders()`, plus approved intents in the ledger that are not terminal (including `UNKNOWN`);
- **backtest:** `SimExecutor`'s holdings and working orders (the same type);
- a working order counts as if filled for every limit; an `Exposure` older than the current session, or one that cannot be read, is a veto.

### 4.4 Decision code reads only clock-bound views (DE-1)

- The Orchestrator, `market` and features receive a `MarketView` and a `ResearchView` (`candidates()` with no `as_of`, bound to the engine clock and the run's vintage). The engine supplies `as_of` from `Clock.now()`.
- Only `data`, `engine` and `studies` may call `MarketData.bars(…, as_of)`, `ResearchProvider.candidates(as_of)` or `earnings.next_release(…, as_of)` with an explicit time (for example `SimExecutor`'s market bar). `features/research.py` reads research through `ResearchView`, and decision code reads earnings through `EventsView`.
- `tests/velocity/test_orchestrator_seam.py` (scans in `tests/velocity/seam_scan.py`) holds decision code (`orchestrator`, `market`, `risk`, `features`) to an **import allowlist** (Juno's S11-P01 review, F6; round 2, N4, N5; S11-P11 review, J1-J3):
  - a short list of standard modules; the decision packages; named types and pure helpers from `engine.fills`, `engine.view`, `data.bars`, `data.universe`, `data.earnings` (`NextRelease` only), `research.botdata` and `research.provider`; and the tested indicators in `resources/`. Anything else fails, a new point-in-time reader included, until someone adds it on purpose (relative imports resolved);
  - Velocity modules come only as `from <module> import <Name>`: a plain `import velocity.x` binds `velocity`, and through it every loaded module, so it fails, and so does any use of the name `velocity`. A star import fails. A module allowed to give "any name" gives only what it defines itself, an allowed submodule, or a re-export another allowed module gives; never a name it merely imported (`strength.Path`, `strength.csv`), whether imported or reached as an attribute (J1);
  - only files named in `FILE_READERS` may read a file (`pathlib`, `csv`, `open`, or a `.read_text()`, `.open()`, `.glob()` call), each for a stated reason: today `features/strength.py`, for the sector map (a classification, with no prices or dates);
  - it also fails any read of `.store`, `.clock` or a view's private fields, also named as a string (`getattr`, `vars`, `object.__setattr__`); any dunder attribute except `__name__`, `__class__`, `__init__` and `object.__setattr__` in a frozen dataclass (`__globals__`, `__getstate__`, `__reduce_ex__`, `__dict__`: J3); frame and annotation routes (`gi_frame`, `f_back`, `f_locals`, `get_type_hints`); a file method used as a reference (`read = p.read_text`); a module reached through a chain (`registry.strength.Path`, checked link by link); an assignment to a module's attribute (`approval.SIM_MODES = …`); and any use of `vars`, `globals`, `locals`, `builtins`, `__import__`, `eval`, `exec`, `compile`, `setattr`, `delattr` or `open` (round 2, K2). A name a function rebinds (a parameter called `strength`) is not read as the module alias (K3).

  The scan is tested on planted copies in a temporary folder. It is a lint against mistakes, not a sandbox: a computed attribute name, or other deliberate introspection it has no rule for, gets past it, and review catches that (round 2, K2). At run time the views are bound to the clock (`bound_to`). Risk is decision code too: S12-P02 added, on purpose and with a reason in `seam_scan.py`, `velocity.engine.costs` (`Schedule`, `cost`: a fixed fee schedule, no data, no time) and `US_VENUES` from `velocity.data.universe`. Risk reads time only through `MarketView.now()` and holds no clock or store (N5).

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

Closes Juno's S04-P04 review (`docs/reviews/S04-P04_REVIEW_2026-10-12.md`; map in §8). The lasting choices are ADR-018. Everything here is PROPOSED design; nothing sends orders until S13. The writer contract (`place`, `cancel`, `amend`) has an in-memory reference fake with tests (`velocity/broker/`, built in S04-P09; it opens no connection).

**Names** follow master prompt §27 (review F12). `CANDIDATE` to `RISK_APPROVED` are decision-ledger records (`decision`, `risk_review`), not order states. Old §5 names: `PLANNED` = an unused approval, `INTENT_LOGGED` = `ORDER_INTENT`, `WORKING` = `ACKNOWLEDGED`. `OPEN_POSITION`, `EXIT_PENDING` and `CLOSED` are position states (§5.2); a never-opened or closed position is `FLAT`. `UNKNOWN`, `EXPIRED`, `ABANDONED`, `ENTRY_PENDING`, `UNPROTECTED` and `FLAT` are Velocity's **additions** to master prompt §27.

### 5.1 Order machine

**States:** `ORDER_INTENT` · `SUBMISSION_PENDING` · `SUBMITTED` · `ACKNOWLEDGED` · `PARTIALLY_FILLED` · `CANCEL_PENDING` · `UNKNOWN` · `ERROR`; terminal: `FILLED` · `CANCELLED` · `REJECTED` · `EXPIRED` · `ABANDONED`. `UNKNOWN` and `ERROR` block entries in that security until reconciliation resolves them.

| From | Event | Guard | To | Record written |
|---|---|---|---|---|
| (none) | approval passes §3.1 checks 1-3 | approval unused for the leg; `valid_for_session` = today; id allocated (rule 4) | `ORDER_INTENT` | `order_intent` with intent id, planned `order_id`, `client_id`, leg (fsynced) |
| `ORDER_INTENT` | about to call the broker | link state `CONNECTED` (rule 5); before the session's send cutoff | `SUBMISSION_PENDING` | `order_event`, fsynced **immediately before** `place()`; then `place()` once |
| `ORDER_INTENT` | session cutoff passes, or a re-run check fails | none | `EXPIRED` | never sent (review F8) |
| `SUBMISSION_PENDING` | `Acknowledged` | none | `SUBMITTED` | `broker_ref` (order id, client id) |
| `SUBMISSION_PENDING` | `Rejected`, or `Refused` on first send (`CONTRACT_MISMATCH`, `NOT_CONNECTED`, `CLIENT_ID_MISMATCH`, `IS_AN_AMEND`) | none | `REJECTED` | code and text; nothing is working |
| `SUBMISSION_PENDING` | `Unknown`, or found at restart without a broker acknowledgement | none | `UNKNOWN` | detail |
| `SUBMITTED` | IBKR `PreSubmitted`/`Submitted` with a `permId` | none | `ACKNOWLEDGED` | `perm_id` |
| `SUBMITTED`, `ACKNOWLEDGED`, `PARTIALLY_FILLED` | execution | remaining > 0 / = 0 | `PARTIALLY_FILLED` / `FILLED` | `fill` (keyed on the exec-id base, DATA_CONTRACTS §4) |
| `ACKNOWLEDGED`, `PARTIALLY_FILLED` | IBKR `Cancelled`/`Inactive` (DAY end, GTD expiry, IBKR's GTC auto-cancel on a corporate action) | none | `CANCELLED` (filled quantity kept) | status; a protective stop makes its position `UNPROTECTED` (§5.2) |
| `ACKNOWLEDGED`, `PARTIALLY_FILLED` | Velocity cancels (own `orderRef` only) | not a `FOREIGN_ORDER` | `CANCEL_PENDING` | `order_event` |
| `CANCEL_PENDING` | execution before the confirmation (late fill) | none | `CANCEL_PENDING`, or `FILLED` if none remains | `fill`; the position follows §5.2 |
| `CANCEL_PENDING` | IBKR `Cancelled` | none | `CANCELLED` | status |
| `CANCEL_PENDING` | cancel returned `Unknown` | reconciliation shows it still working | `CANCEL_PENDING`; the cancel may be sent again (§4.2) | `order_event` |
| `ACKNOWLEDGED` (protective stop) | `amend` acknowledged | the working stop equals the amend's from-values (or its targets on a re-send); new stop ≥ old and passes rule P; same `order_id` and `client_id`; quantity per §5.2 | `ACKNOWLEDGED` (price, quantity updated) | the amend's own `order_intent` (`amends` = the stop's id) and `order_event` |
| `ACKNOWLEDGED` (protective stop) | `amend` `Rejected`, `Refused` or `Unknown` | none | unchanged: the old stop keeps working | alert. An `Unknown` amend is re-sent only while it is the latest amend for that stop and `held` is unchanged (§4.2); otherwise, and after `Refused(AMEND_STALE)`, a new amend is computed from a fresh reading |
| `UNKNOWN` | reconciliation finds it (`orderRef`, else `order_id` + `client_id`, else `permId`; Flex for earlier days) | none | the state IBKR shows | missing events back-filled (crash after the acknowledgement) |
| `UNKNOWN` | reconciliation proves it absent | rule 2 (c) | `ABANDONED` | `reconciliation` record with the evidence |
| a terminal state | a broker fill or status for it | none | `ERROR` | alert; entries in that security blocked; resolved by reconciliation and an operator record (§5.3) |
| `ERROR` | a Velocity-owned SELL found working that breaks Invariant S (for example an `ABANDONED` stop that surfaces) | Velocity's `orderRef` or `order_id` + `client_id` | `CANCEL_PENDING` (always allowed) | alert; the position follows §5.2 |
| any | an event this table does not allow, or a ledger write fails | none | `ERROR` | alert; no further sends for that intent |

**Rules:**
1. **Write-ahead.** `ORDER_INTENT` is written after the send-time checks (§3.1); `SUBMISSION_PENDING` is written and fsynced immediately before `place()` (durability: P02-6). A failed write blocks the send.
2. **Restart and re-send** (review F1):
   - (a) at startup, every intent in `SUBMISSION_PENDING` or later with no broker acknowledgement in the journal is `UNKNOWN`. An intent still in `ORDER_INTENT` was provably never sent (rule 1); it is sent only if its `valid_for_session` is today and the §3.1 checks pass again, otherwise it is `EXPIRED`;
   - (b) **an intent is never sent twice under its own id**, whatever its state. Only an amend re-uses a stop's IBKR order, as its own intent (§4.2). The one exception: an amend that returned `Unknown` may be re-sent under its own id while it is the latest amend for its stop and `held` is unchanged; the writer's compare-and-set refuses it (`AMEND_STALE`) if the stop changed meanwhile, unless it changed back (ABA), which only the executor rule catches (§5.4);
   - (c) a trade still wanted after an `UNKNOWN` needs a new decision and a new intent, and only after the old one is `ABANDONED` on positive evidence: the link is `CONNECTED` and the settle period (rule 5, from the later of the last reconnect and this intent's last send) has passed; a fresh read of open orders (all clients), completed orders and executions finds nothing by `orderRef` or by the recorded `order_id` + `client_id`; **for a sell intent, no open sell order Velocity cannot match is left in that `con_id`**, since it may be that intent (§5.2 rule P; review S04-P09 round 5, R11); for sends before today's API window, Flex finds nothing in a statement whose date range covers the send date; and **the position agrees**: `held` = `expected` for that `con_id`, from a `held` that agrees with today's executions (§5.2 one-seller guard, round 5, R13), any difference resolved first (§5.3; review S04-P09 F6). The `reconciliation` record lists every source read, with its read time and the Flex statement's dates. This never holds up protection or the operator's exit: a stop re-place, a sale as the stop firing and the operator's FLATTEN wait only for §5.2's one-seller guard, while `ABANDONED` still gates every new decision and entry in that `con_id` (review S04-P09 round 4, R7).
3. Sizes and prices go through `money.quantize` and never exceed what risk approved.
4. **Identity** (review F6, F7):
   - `intent_id` = IBKR `orderRef`, from `identity.SequenceAllocator` in a namespace per mode (`velpaper`, `vellive`), so paper and live ids never meet. Before its first `assign`, the allocator `observe()`s every intent id in the ledger.
   - The planned `order_id` (strictly increasing from IBKR's `nextValidId`) and the `client_id` are written in the intent before the send: the second match key if `orderRef` does not round-trip on a retail account (V13-04).
   - The writer uses the mode's one fixed `broker.client_id` (`config/paper.toml` 21, `live.toml` 31; never 0 or 17; ADR-017 rule 7), so a restarted Velocity can still amend its stops. Reconciliation reads all clients' open orders.
   - **Single instance:** startup takes an exclusive `flock` on `<runtime>/velocity.lock` and refuses to start without it (the ledger's own lock, DATA_CONTRACTS §3, guards one file; this guards the process and the allocator state). The fake broker test shows why: IBKR accepts two orders with one `orderRef`.
5. **Connection** (review F9; research 10 l.98 [T-SYSMSG] and §2.5 [T-RESUB]): sends of any kind, protective amends included, need link state `CONNECTED`. `1100` (link lost: the Gateway would queue the order locally and resubmit it later) and `1101` (restored, data lost) block every send; `1101` is then handled like a restart. After `1102` (restored, data kept), or any reconnect, sends resume only after a fresh read of open orders, and "absent" evidence (rule 2 c, and §5.2's one-seller read) counts only after a settle period: PROPOSED knob `broker.reconnect_settle_seconds` (OPERATOR; 120 s until V13-15 measures it in paper), registered in `config/knobs.toml` by S13 with its evidence and rollback (ADR-002). **The settle period runs from the later of the last reconnect and the last send of the order in question that returned `Unknown`** (a place or a cancel): a timeout with the link up can leave an order queued too (review S04-P09 round 5, R12). Resting stops keep protecting at IBKR meanwhile.

### 5.2 Position machine and the one-seller invariant (review F2, F3, F5)

Per `con_id`. `held` is the quantity IBKR reports; `expected` is the ledger's booked fills, multiplied by the ratio of every `SPLIT` with an ex-date after the fill (`velocity/data/corporate.py`), so a split is explained, not reported as a mismatch.

**Invariant S** (ADR-018), checked at every fill event, at every reconciliation and before every send, in `OPEN_POSITION`, `UNPROTECTED` and `EXIT_PENDING`. During `ENTRY_PENDING` the bracket's STP child counts as the stop for the filled quantity, and IBKR holds its unfilled part inactive (UNVERIFIED, V13-05; review S04-P09 F8).
- (a) exactly one protective stop: a SELL STP GTC in the position's OCA group (`ocaType=1`), with **quantity = `protected` − the working TRIM quantity − the open quantity of any sell order Velocity cannot match** (rule P; never below 0, and at 0 Velocity has no stop on the position), where `protected` = `held`, or `min(held, expected)` while an `UNEXPLAINED_QTY` is open (§5.3). Wherever this document sizes a stop to `held` or to the shares held, it means this quantity. The OCA group name is fixed per position, `<namespace>-<con_id>-<position_seq>` (`position_seq` counts the positions opened in that `con_id`, from the ledger), so every stop, re-place and exit of one position carries the same group (review S04-P09 F4);
- (b) a full exit (time exit, Orchestrator `EXIT`) is placed **in that OCA group** with quantity ≤ `held`, so IBKR lets only one of stop and exit sell ("with block": overfill protection);
- (c) a TRIM of `k` shares (a REDUCE follows this rule too) is a **MOO sent before the open**, and only after the stop has been amended down to `held − k` and acknowledged; outside the OCA group, the TRIM sells plus the stop never exceed `held`. If it has not filled by the end of the opening auction, the stop is amended back to `held` at once. A TRIM in `UNKNOWN` counts as working for (a) until it ends (any terminal state, `ABANDONED` included) or until a connected, settled read (§5.1 rule 5) of all clients' open orders shows no sell order in the `con_id` that Velocity can match other than the position's stop (one it cannot match, which may be the TRIM, is subtracted instead, rule P); the stop is then amended back, while `ABANDONED` still gates entries (review S04-P09 F5; round 5, R14; PROPOSED: this narrows OR-1, which allowed a `LMT` TRIM);
- (d) no other Velocity sell may work on the security. A breach is fixed by amending the stop or cancelling Velocity's extra sell, never by sending another order.

**Stop price rule P** (review S04-P09 M2; owner `velocity.risk`; checked in §3.1 check 2 for every stop place, re-place and amend):
- The stop must sit below a **fresh reference price** by at least one tick plus a margin: `stop ≤ reference × (1 − risk.stop_reference_margin_pct) − min_tick`. Fresh means a regular-hours trade from `BrokerReader` in today's session, or after the close that session's close on IBKR's split-adjusted `TRADES` bars. Before the open, the previous close counts only if nothing changed overnight: IBKR did not cancel the stop, no corporate action is in the data, and `held` = `expected`.
- A stop that fails P is refused (never sent), and Telegram is urgent. "Risk may only tighten" is judged on the adjusted price below, never on the ledger's nominal price.
- **Re-place after IBKR cancelled the stop** (GTC auto-cancel on a split, stock distribution, dividend over 3% or special dividend; ADR-017 evidence 6). The old price is adjusted first, then checked by P:
  - a `SPLIT` in the data: `old_stop × split factor`;
  - a cash distribution in the data: `old_stop × (1 − amount / last_close_before_ex)`;
  - no action in the data (the free feed is late, or the cause is unknown): wait for the session's first regular-hours trade (a stop with `outsideRth=false` could not trigger before it anyway), then `old_stop × (reference / last_close_before_ex)`. **Trade-off** (review S04-P09 round 2, N3): the ratio counts the whole overnight move as the corporate action, so news on the same morning keeps the stop's distance below the new price and the planned stop-out does not happen (about one stop distance of extra loss at most); the unadjusted price would instead sell at fair value on a purely mechanical drop (commissions and the rest of the trade, no capital). Remy and Quinn choose before S13; one option is to keep the ratio but cap it at the largest drop the known causes explain, and escalate to the operator beyond that;
  - if the adjusted price still fails P (review S04-P09 round 2, N1: a fallback must never loosen a stop that would have fired):
    - **the adjusted stop is at or above the fresh reference** (the price has gone through it: the stop would have fired): it is treated as the stop firing. The executor sends a sale of Invariant S (a)'s quantity (`protected` less the working TRIM and any sell order Velocity cannot match) as the position's stop leg (leg `STOP_FIRED`, under the stop leg's approval; §3.1's always-allowed check 2), in the position's OCA group, as a MOO before the open or a marketable limit in the session. This is the approved protective leg the position already had, not a new sale started by risk (OR-3, OR-4); risk only checks it. It matches the backtest, where a gap through a stop fills at the open (`velocity/engine/fills.py`). It is sent only under the one-seller guard below (review S04-P09 round 3, R1; round 4, R7);
    - **the adjusted stop is below the reference but inside the margin:** it is clamped to the highest price P allows: the highest price on the tick grid at or below `reference × (1 − risk.stop_reference_margin_pct) − min_tick` (`money.q_down`; the smallest loosening). It is rounded **down**, the one exception to S13's "stops up" tick rule: rounded up it would fail P (review S04-P09 round 3, R4);
    - **no usable old price at all:** `reference × (1 − risk.stop_fallback_pct)`;
    - the operator is flagged in every case.
- The same holds whenever the price falls through the old stop **as adjusted by rule P** (split, dividend or ratio; the ratio only when IBKR cancelled the stop and no cause is in the data, otherwise only an action in the data adjusts it; review S04-P09 round 3, R2; round 4, R9) while the position is `UNPROTECTED` for any reason, not only after a corporate action: the stop is treated as having fired, under the same guards.
- **A ratchet the price has already gone through** (round 3, R3): the target of a stop raise is at or above the fresh reference (for example a raise from 100 to 105 and an open at 104). The backtest sells at that open, so live takes the same branch: sold as the stop firing, under the same guards. The old stop still works in the same OCA group, so until S17 verifies OCA joining the sale goes through ADR-018's rollback (cancel the old stop first, confirmed, then sell). When no sale can be sent, the raise is clamped to the highest price P allows, still a tightening from the old stop. Remy confirms the execution practice before S13.
- **One-seller guard** (review S04-P09 round 3, R1; round 4, R7, R8): a stop re-place, a sale as the stop firing and the exit of the operator's FLATTEN are never sent beside another Velocity sell order on the position that may still be working (`UNKNOWN`, `CANCEL_PENDING` or `ERROR`): two sellers could sell twice and short the account (SC-1).
  - **The wait ends** when every such order has reached a terminal state (`CANCELLED`, `FILLED`, `REJECTED`, `EXPIRED` or `ABANDONED`; a `CANCEL_PENDING` order ends `CANCELLED` or `FILLED`, never `ABANDONED`), or earlier, once the link is `CONNECTED`, the settle period (§5.1 rule 5, from the later of the last reconnect and the last `Unknown` send of each order waited on; round 5, R12) has passed and a fresh read of all clients' open orders shows **no sell order in that `con_id` that Velocity can match**; a sell order it cannot match, which may be the order waited on, is subtracted from (a) instead ("A sell order Velocity cannot match" below; round 5, R11). The order then goes for Invariant S (a)'s quantity from a `held` read after that point that agrees with today's executions: any fill of the other order is then in it, and a sell execution in the `con_id` that `held` does not show yet makes the send wait (UNVERIFIED that IBKR updates the position before it drops a filled order: an S17 paper check; round 5, R13). A TRIM the read did not find no longer counts as working (rule c).
  - **`ABANDONED` still gates entries.** An `UNKNOWN` order stays `UNKNOWN` until reconciliation finds it or proves it absent (rule 2 c), and every new decision and entry in that `con_id` waits for that. If it surfaces later, it is cancelled (Invariant S d; once `ABANDONED`, `ERROR` → `CANCEL_PENDING`, §5.1). INFERRED: the read is as safe against two sellers as `ABANDONED`, whose extra evidence (completed orders, executions, Flex, `held` = `expected`) is about past fills, which `held` shows once it agrees with today's executions (R13); the read sees every open sell (one Velocity can match blocks it; one it cannot match, which may be the order in doubt, is subtracted), and a queued order is covered by `CONNECTED` and the settle period counted from its last send (R12), as in rule 2 (c).
  - **One rule before and after S17:** the guard relies on no OCA behaviour. Separately, until S17 verifies OCA joining, a sale beside a Velocity stop that still works (a ratchet's old stop, a stop of the wrong size) goes through ADR-018's rollback: that stop is cancelled first, the sale waits under this guard until the cancel ends, then sells what is still held.
  - **Escalation:** while the wait lasts and no Velocity stop is found working at IBKR, the position is escalated as under "No fresh reference price" below; the message says that no Velocity stop was found at IBKR, names any sell order in the security that Velocity cannot match (next bullet), and says what the stop, the sale or FLATTEN waits for.
- **A sell order Velocity cannot match** (review S04-P09 round 5, R11; PROPOSED): an open sell order in the `con_id` with no Velocity `orderRef` and no recorded `order_id` + `client_id` (a `FOREIGN_ORDER`, §5.3): the operator's manual order, perhaps placed after the escalation above, or Velocity's own lost order whose keys did not come back (V13-04). Velocity never cancels or changes it, and never sells beside it more than the shares it leaves:
  - **counted like a working TRIM:** its open quantity is subtracted from Invariant S (a), and so from every Velocity sell (a stop place, re-place or amend, a sale as the stop firing, an exit, a TRIM, FLATTEN's exit), whether the guard lifted by a terminal state or by the read, or no order was in doubt. When nothing is left, nothing is sent. A working Velocity stop larger than (a) is amended down to it, or cancelled when (a) is 0 (Invariant S d): as in the guard, SC-1 comes before protection;
  - **a Velocity sell intent in doubt stays `UNKNOWN`** while such an order is open, because it may be that order (§5.1 rule 2 c): no `ABANDONED`, so new decisions and entries in that `con_id` stay blocked;
  - **escalated** (Telegram, urgent) when found and whenever it changes: the message names the order (quantity, type, price, client id, `permId`) and says that Velocity counts it, never cancels it, and what Velocity's own stop, sale or FLATTEN then covers;
  - **its owner may cancel or change it**, which would leave shares without a stop, or two sellers. While it is open, Velocity re-reads all clients' open orders every `risk.unprotected_alert_minutes` and at every reconciliation, and brings its stop to (a) at once, from a `held` that agrees with today's executions (R13): an amend, or a re-place under the guard. If the order turns out to be Velocity's own (found by key), it is cancelled (Invariant S d) and still subtracted until the cancel ends. Between a change and the next read the risk is residual (INFERRED); S13 checks whether the Gateway's master API client id setting streams such changes to Velocity (UNVERIFIED);
  - **open item:** Remy confirms this choice before S13, or switches to Juno's other option: no Velocity sell is sent while such an order is open. The trade-off: subtracting never oversells, but shares that a manual limit sell covers keep no stop below them; sending nothing keeps a Velocity stop already working beside such an order, so both could sell.
- **No fresh reference price** (data missing or stale, or the link down): no stop is sent on a guessed price. The position stays `UNPROTECTED`, and that is escalated, never silent:
  - Telegram, urgent, at once and again every `risk.unprotected_alert_minutes` while it lasts;
  - red on the dashboard and in the daily summary; reconciliation is not CLEAN (Invariant S fails), so entries stop account-wide;
  - the stop is placed at the first fresh price; the operator may command FLATTEN (§3.2).
- The three knobs are PROPOSED (owner `velocity.risk`; registered in S13 with evidence and rollback, ADR-002): `risk.stop_reference_margin_pct` (0.5 %), `risk.stop_fallback_pct` (8 %, about the strategy's usual stop distance; UNVERIFIED until S08), `risk.unprotected_alert_minutes` (15).

| From | Event | To | Action |
|---|---|---|---|
| `FLAT` | entry (bracket: limit parent + STP child, ADR-017) `ACKNOWLEDGED` | `ENTRY_PENDING` | none |
| `ENTRY_PENDING` | entry `CANCELLED`/`EXPIRED`/`REJECTED`/`ABANDONED` with 0 filled | `FLAT` | cancel the unused child if still working |
| `ENTRY_PENDING` | first fill | `OPEN_POSITION` if the stop works at `held`, else `UNPROTECTED` | amend the stop to `held` (bracket child on partial fills: V13-05) |
| `OPEN_POSITION` | more entry fills, or the entry's remainder expires | `OPEN_POSITION` | stop amended to `held` |
| `OPEN_POSITION` | stop missing (IBKR GTC auto-cancel), or stop quantity ≠ (a) | `UNPROTECTED` | none yet |
| `UNPROTECTED` | stop placed or amended to (a), at a rule-P price, and acknowledged | `OPEN_POSITION` | **always allowed**, also during a halt, a mismatch or after a reconnect (§3.2); risk may only tighten it (on the adjusted price); a stop the price has gone through is sold as the stop firing (rule P), never loosened |
| `UNPROTECTED` | another Velocity sell order on the position may still be working (`UNKNOWN`, `CANCEL_PENDING` or `ERROR`) | `UNPROTECTED` | not re-placed beside it; re-placed at (a) and a rule-P price as soon as rule P's one-seller guard lifts (that order ended, or a connected, settled read of all clients' open orders shows no sell order in the security that Velocity can match; one it cannot match is subtracted from (a)), before and after S17; meanwhile escalated (review S04-P09 F4; round 4, R7; round 5, R11) |
| `UNPROTECTED` | no fresh reference price | `UNPROTECTED` | no send; escalation per rule P |
| `OPEN_POSITION` | split or distribution known (`corporate_action`) | `OPEN_POSITION` | `expected` × ratio (splits); if IBKR cancelled the stop, `UNPROTECTED` → re-placed at `held` and the adjusted price (rule P) |
| `OPEN_POSITION` | TRIM approved | `OPEN_POSITION` | rule (c): MOO before the open; fills → smaller `held`; not filled by the end of the opening auction → stop amended back to `held` at once |
| `OPEN_POSITION` | TRIM `UNKNOWN` | `OPEN_POSITION` | counted as working for (a); alert; stop amended back once the TRIM ends, or once a connected, settled read of all clients' open orders shows no sell order in the security that Velocity can match other than the stop (rule c; round 5, R14); `ABANDONED` still gates entries |
| `OPEN_POSITION` | the stop fills while a TRIM still works, `held` > 0 | `UNPROTECTED` | cancel the TRIM (`CANCEL_PENDING`), then place a stop for the shares still held (rule P) |
| `OPEN_POSITION` | full exit `ACKNOWLEDGED` in the OCA group | `EXIT_PENDING` | none |
| `EXIT_PENDING`, `OPEN_POSITION` | exit or stop fills, `held` = 0 | `FLAT` (master prompt `CLOSED`) | every still-working Velocity sell on the security is cancelled (`CANCEL_PENDING`) and watched for late fills |
| `EXIT_PENDING` | exit cancelled or expired with shares held | `OPEN_POSITION`, or `UNPROTECTED` if the OCA cancelled the stop on a partial exit fill | re-place the stop at `held` |
| any | the operator's `FLATTEN` command | `EXIT_PENDING` | the only path that removes a stop without an exit fill; its exit waits under rule P's one-seller guard, like any sale (round 4, R7) |

OCA joining an existing stop, and OCA behaviour on a partial fill, are UNVERIFIED (paper, beside V13-05); the fallback is in ADR-018.

### 5.3 Reconciliation and its classes (review F4, F10)

Runs at every start, after every reconnect (rule 5) and daily after the close (master prompt §28): account, positions, open orders of all clients, completed orders, today's executions; Flex for earlier days. **The account is dedicated to Velocity** (operator, S04-P09, 2026-10-12: "this account will be dedicated to this bot"), so anything Velocity did not create is an anomaly to report, never traded.

| Class | Condition | Velocity's action | Notice |
|---|---|---|---|
| `KNOWN` | broker order, position or execution matches a ledger intent; `held` = `expected` | none | none |
| `KNOWN_QTY_DIFF` | matched; `held` ≠ `expected` after split adjustment, and the difference is **fully explained** by executions carrying Velocity's `orderRef` or recorded `order_id` + `client_id` (a partial or late fill, a corrected execution, a duplicate or over-fill) | book those fills from executions or Flex, so `expected` = `held`; amend the stop to Invariant S; quantity above the approved one → REDUCE of that explained excess only (§3.2) | Telegram |
| `UNEXPLAINED_QTY` | `held` ≠ `expected` after split adjustment and back-filling, and Velocity's executions do not explain the difference (a split or stock distribution the free data does not show yet, a spin-off, an orphan merged into a Velocity position, a manual trade) | **never adopted, never REDUCEd or sold** by Velocity; the stop covers `min(held, expected)` at a rule-P price (§5.2); entries in that `con_id` blocked (security block below) and account-wide (a MISMATCH); cleared only by a corporate action in the data that explains it, or by an `operator_confirmation` | Telegram, urgent |
| `ORPHAN_POSITION` | a position with no Velocity intent | never traded or protected by Velocity; CANCEL_PENDING_ENTRIES account-wide until the operator's record; security block | Telegram, urgent |
| `FOREIGN_ORDER` | an open order with no Velocity `orderRef` and no recorded `order_id` + `client_id` | never cancelled or modified by Velocity; CANCEL_PENDING_ENTRIES account-wide until the operator's record; a foreign **sell** on a Velocity position is counted: its open quantity is subtracted from Invariant S (a) and from every Velocity sell, so Velocity never sells beside it more than the shares it leaves (§5.2 rule P; round 5, R11); security block | Telegram, urgent |
| `DUPLICATE` | two or more broker orders (distinct `permId`) for one intent id | cancel the newer unfilled ones; any fill → `KNOWN_QTY_DIFF` (it carries Velocity's `orderRef`); entries in that security blocked | Telegram, always |
| `MISSING_AT_BROKER` | a ledger intent past `SUBMISSION_PENDING`, not terminal, not found | `UNKNOWN` → §5.1 rule 2: adopted when found, `ABANDONED` when proven absent; a missing stop makes the position `UNPROTECTED` → re-placed per §5.2 as soon as rule P's one-seller guard lifts, without waiting for `ABANDONED` (round 4, R7) | Telegram |

- **CLEAN** means every broker position, open order and today's execution is `KNOWN` (after back-filling), quantities match exactly (integer shares, no tolerance), every position satisfies Invariant S, and no intent is `UNKNOWN` or `ERROR`; or the difference is covered by an operator confirmation record. Anything else is MISMATCH, with its classes listed.
- **The operator's confirmation** is a ledger record, `operator_confirmation` (DATA_CONTRACTS §5): the operator's own words, the securities and classes it covers, the reconciliation it answers, and when and through which channel it came. It clears only the account-wide entry stop for those securities. It never makes Velocity trade an orphan or touch a foreign order. For an `UNEXPLAINED_QTY` it states a `resolution`:
  - `CORPORATE_ACTION` (the operator names the action): Velocity adopts `held`, and the stop is resized and its price adjusted per rule P;
  - `NOT_VELOCITY`: the extra shares stay outside Velocity. The stop keeps covering Velocity's own quantity only, and the security block stays until they are gone.
- **Security block** (review S04-P09 M1): Velocity never enters a `con_id` that holds an `ORPHAN_POSITION`, a `FOREIGN_ORDER` or an open `UNEXPLAINED_QTY`, **even after an operator confirmation**. The block lifts only when a reconciliation shows the orphan or foreign order gone and `held` = `expected`. So a confirmed orphan can never merge into a new Velocity position.
- S13 records which accounts the dedicated-account rule covers (paper `DU…`, live `U…`, masked), beside the live allow-list (review S04-P09 nit 13).
- Entries reopen only when the **next** reconciliation after that record is CLEAN (V1's quarantine-then-prove pattern, `05_…` l.52).
- A MISMATCH applies §3.2: CANCEL_PENDING_ENTRIES (entry orders only). Protective stops are always allowed.

### 5.4 Failure cases (each row becomes a fake-broker test in S13, review F13)

| Case | Handling |
|---|---|
| Crash after `ORDER_INTENT`, before `SUBMISSION_PENDING` | never sent (rule 1): re-checked and sent today, or `EXPIRED` |
| Crash after `SUBMISSION_PENDING`, before or after `place` | `UNKNOWN` (rule 2 a); never re-sent; found → adopted, absent → `ABANDONED` |
| Crash after IBKR's acknowledgement, before the ledger update | `UNKNOWN` → found by `orderRef` or `order_id` + `client_id`; events back-filled |
| Partial entry fill, the rest expires | position `OPEN_POSITION` at `held`; stop amended to `held` |
| Partial fill, then a disconnect | fills from executions (Flex for earlier days); stop amended to `held` once connected |
| Second Velocity process, or a reused id after a crash | refused at start (lock); allocator observes the ledger first (rule 4) |
| Late fill after a cancel | `CANCEL_PENDING` books it; `KNOWN_QTY_DIFF` (explained by Velocity's execution); stop amended |
| A quantity change no Velocity execution explains (a late split record: IBKR 100, ledger 50) | `UNEXPLAINED_QTY`: never adopted or REDUCEd; the stop covers `min(held, expected)` at a rule-P price; entries in that `con_id` blocked; Telegram, urgent (review S04-P09 M1) |
| An orphan confirmed by the operator, then the Orchestrator proposes the same stock | entry refused by the security block (§5.3), whatever the confirmation says; a merged orphan would be `UNEXPLAINED_QTY`, never sold |
| Stop and exit both working | one OCA group (Invariant S b); a TRIM only after the stop is amended down (c) |
| TRIM not filled at the open, or `UNKNOWN` | stop amended back to `held` right after the opening auction; an `UNKNOWN` TRIM counts as working until it ends or a connected, settled read shows no sell order in the security that Velocity can match other than the stop (§5.2 rule c; round 5, R14) |
| The stop fills while a TRIM still works | cancel the TRIM, then a stop for the shares still held (§5.2) |
| IBKR cancels a resting stop (split, large dividend) | `UNPROTECTED` → re-placed at `held` and the adjusted price (rule P: split factor or dividend factor); never at or above a fresh reference price; always allowed; notify |
| Stop cancelled by a corporate action the data does not know yet (late split, special dividend, spin-off) | wait for the first regular-hours trade; re-place at `old_stop × (reference / last_close_before_ex)`, checked by rule P, else rule P's fallbacks (sold as the stop firing, clamped inside the margin, or the fallback price with no usable old price) and an operator flag; a changed `held` is `UNEXPLAINED_QTY`; Telegram, urgent (review S04-P09 M2) |
| The price has gone through the (adjusted) stop while the position is `UNPROTECTED` (a gap overnight, a cancelled stop) | treated as the stop firing: Invariant S (a)'s quantity sold as the stop leg in the OCA group, as a MOO before the open or a marketable limit in the session; never a looser stop; operator flagged; matches the backtest's gap fill (review S04-P09 round 2, N1; round 3, R1) |
| The same, while another Velocity sell order on the position may still be working (`UNKNOWN`, `CANCEL_PENDING` or `ERROR`) | no sale beside it (a second seller could short the account); sold as the stop firing as soon as rule P's one-seller guard lifts (that order ended, or a connected, settled read of all clients' open orders shows no sell order in the security that Velocity can match), for (a)'s quantity from a `held` read after it; meanwhile escalated: urgent, repeated, "no Velocity stop found at IBKR", naming any sell order Velocity cannot match (review S04-P09 round 3, R1; round 4, R7; round 5, R11) |
| The order blocking a stop-fired sale ends `CANCELLED` or `FILLED` (for example the old stop's cancel in ADR-018's rollback, confirmed or beaten by a fill at the open) | the wait ends at once; it never waits for `ABANDONED`, which a `CANCEL_PENDING` order cannot reach. Sold as the stop firing for (a)'s quantity from a `held` read now that agrees with today's executions (round 5, R13): a fill of the blocking order is then in it, and at `held` = 0 the position is `FLAT` and nothing is sent (round 4, R7) |
| A stop raise whose target the price has already gone through (raise 100 → 105, open at 104) | sold as the stop firing, under the same guards, through ADR-018's rollback (cancel the old stop, confirmed, then sell) until S17 verifies OCA joining; if no sale can be sent, the raise is clamped to the highest rule-P price (review S04-P09 round 3, R3) |
| A clamp inside the margin | rounded down to the tick (`money.q_down`), never up: rounded up it fails rule P (review S04-P09 round 3, R4) |
| An `Unknown` amend re-sent after a later amend restored its from-values (ABA) | refused by the executor, which re-sends only the latest amend with `held` unchanged; the writer's `AMEND_STALE` cannot see this case, so S13 tests the executor rule (review S04-P09 round 2, N2) |
| No fresh reference price for a stop | no send on a guessed price; `UNPROTECTED` escalated: urgent Telegram, repeated, dashboard red, entries stopped; the stop is placed at the first fresh price (rule P) |
| A stop re-placed while the previous stop intent is `UNKNOWN` | not re-placed beside it; re-placed as soon as rule P's one-seller guard lifts, before and after S17; meanwhile escalated. If the old stop surfaces later, it is cancelled: found while `UNKNOWN`, by Invariant S (d); after `ABANDONED`, `ERROR` → `CANCEL_PENDING` (§5.1) |
| An `UNKNOWN` stop is not found, but `ABANDONED` cannot be proven yet (an open `UNEXPLAINED_QTY`, or no Flex answer for an earlier day's send) | protection does not wait for `ABANDONED`: once a connected, settled read of all clients' open orders shows no sell order in the security that Velocity can match, the stop is re-placed for (a)'s quantity (`min(held, expected)` while the `UNEXPLAINED_QTY` is open, less any sell order Velocity cannot match) at a rule-P price, or sold as the stop firing if the price is through it. The intent stays `UNKNOWN`, and entries in that `con_id` stay blocked until rule 2 (c) holds (round 4, R7) |
| A sell order Velocity cannot match is open in the security (`FOREIGN_ORDER`): (1) the operator's manual stop for all 100 shares, placed after a "no Velocity stop found" escalation; (2) Velocity's own lost stop re-place, which reached IBKR under an `orderRef` and order id that did not come back | never cancelled or changed by Velocity; its open quantity is subtracted from Invariant S (a) and every Velocity sell (rule P). (1): (a) is 0, so nothing is sent, whether a lost re-place is still `UNKNOWN` (it stays so while the manual stop is open, rule 2 c) or no order is in doubt. (2): rule 2 (c) cannot make the re-place `ABANDONED` while its own order is open; the read finds no sell it can match, but (a) is 0, so nothing is re-placed beside it, and entries stay blocked. An order for part of the position leaves a Velocity stop for the rest. Escalated, urgent, naming the order; re-read every `risk.unprotected_alert_minutes` and at every reconciliation, the stop brought to (a) once it ends or changes (review S04-P09 round 5, R11; Remy confirms subtracting, or switches to sending nothing, before S13) |
| Stop ratchet fails or is unknown | the old stop keeps working; alert; the same amend is re-sent only while it is the latest and `held` is unchanged, else a new amend from a fresh reading (never cancel first) |
| A stale amend re-sent after the stop changed (Juno's reproduction) | `Refused(AMEND_STALE)`, nothing sent; read the stop and compute a new amend (built and tested: `test_a_stale_amend_is_refused_not_applied`) |
| Restart under another client id | the writer refuses the amend (`CLIENT_ID_MISMATCH`); the fixed client id per mode prevents it (rule 4). If it happens anyway, it is an **operator procedure**: restart Velocity under the mode's client id. Velocity never adds a second stop beside one it cannot cancel (review S04-P09 nit 9) |
| An intent looks absent, but the position shows its shares (`orderRef` not round-tripping, a different `order_id`) | not `ABANDONED`: rule 2 (c) needs `held` = `expected` first (review S04-P09 F6) |
| Gateway link lost (`1100`) | no sends; on reconnect, settle period and fresh read before any "absent" verdict (rule 5) |
| Weekly Gateway logout | no sends; notify (EX-4); resting stops stay at IBKR; reconciliation after login |
| A stale intent (sends missed for a session) | `EXPIRED` at its session's cutoff; a new decision is needed (review F8) |
| Execution correction (new exec-id suffix) | supersedes the earlier fill; not booked twice (review F11) |
| Orphan position or foreign order | §5.3 classes; never traded; entries stopped until the operator's record and a CLEAN re-check |
| The price gaps through the stop | the fill is recorded at the real price; the loss counts against the halts |
| Halt or kill switch | the trigger's policy in §3.2 |

## 6. Runtime and operations

- **Daily job on the iMac,** supervised (`ops.process_supervisor`); one instance only, by an exclusive lock on the runtime folder (§5.1 rule 4). Logs and the ledger stay on the iMac and are never committed (AGENTS.md).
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

Outside this package: P01-9 (model registry: one line in §2 `studies`; detail in S10); P01-10 and the order-level halt detail (S04-P09); P01-12 (the backlog no longer says "shadow, paper and live"); P03-6 (built in S05-P10/P11); P03-10 (one writer for `arrivals.json`): routed to S06-P02 and built there; the mirror job is the only writer of first-seen times, and `arrivals.json` is retired.

## 8. Review closure (S04-P09: Juno's S04-P04 review)

| Finding | Closed in |
|---|---|
| F1 Unacknowledged intent at restart; re-send | §5.1 table (`SUBMISSION_PENDING`, `ABANDONED`), rules 1-2; DATA_CONTRACTS §4 `order_event` |
| F2 Halts and mismatches could block or cancel the stop | §3.2 (entries only, already in S04-P08); §5.2 `UNPROTECTED` row (always allowed); split-adjusted `expected` (§5.2); DATA_CONTRACTS §5 |
| F3 Two sellers on one position; stop size | §5.2 Invariant S (OCA group, TRIM after the stop is amended down, cancel leftover sells at `FLAT`); ADR-018. Engine seam (`cancel`/`modify`/OCA on `Executor`): deferred to S11-P04 (task added), so the backtest prices the same contract (it has no broker orders to protect today); built in `SimExecutor` on branch `wip/S11-P04` (2026-11-05, PROPOSED until Juno's review; §4) |
| F4 Unowned positions and orders | §5.3 classes with the dedicated-account rule (operator, 2026-10-12); ADR-018; DATA_CONTRACTS §5 |
| F5 Transition tables; `CANCEL_PENDING`, `ERROR` (P01-10) | §5.1 and §5.2 tables |
| F6 IBKR identity, client id | §5.1 rule 4; §4.1 `OrderIntent`, `BrokerRef`; `amend` refuses another client id (`velocity/broker/fake.py`, tested) |
| F7 Second process; id reuse after a crash | §5.1 rule 4 (runtime lock, `observe()` first, namespace per mode); §6. Code: S13 (no runtime exists yet) |
| F8 Stale intents | §5.1 (`ORDER_INTENT` → `EXPIRED`; rule 2 a) |
| F9 Orders queued in a disconnected Gateway | §5.1 rule 5 (`1100`/`1101` block sends; settle period knob, PROPOSED, registered in S13) |
| F10 CLEAN; operator confirmation | §5.3; DATA_CONTRACTS §5 `operator_confirmation` |
| F11 Exec-id corrections | DATA_CONTRACTS §4 `fill` (keyed on the exec-id base, superseding rows) |
| F12 Names | §5 "Names"; `OrderType` = the engine's set (a test keeps them equal) |
| F13 Failure rows as tests | §5.4; carried into the S13 epic in `planning/backlog.json`. Writer-contract rows already tested: `tests/velocity/test_broker_fake.py` |
| Amend task (ADR-017) | §4.2; `velocity/broker/` Protocol and fake with 39 tests (the writer contract only: one process, no ledger, OCA or fills); no connection (AST test) |

Juno's review of this revision (`docs/reviews/S04-P09_REVIEW_2026-10-12.md`, PASS WITH FIXES):

| Finding | Closed in |
|---|---|
| M1 Unexplained quantity adopted and REDUCEd | §5.3 `KNOWN_QTY_DIFF` (explained by Velocity's executions only) and new `UNEXPLAINED_QTY`; the security block; `resolution` in the operator's record; §3.2 rows; Invariant S (a) `protected`; §5.4 rows; DATA_CONTRACTS §5 |
| M2 No stop price sanity after a corporate action | §5.2 rule P (fresh reference, adjusted price, fallback, escalation without a fresh price); §3.1; §3.2; §5.2 and §5.4 rows; three PROPOSED knobs for S13; DATA_CONTRACTS §4 send-check results |
| M3 Stale amend re-send | §4.2 compare-and-set (`from_stop`, `from_quantity`, `AMEND_STALE`) and the re-send rule; §5.1 rule 2 (b) exception and rows; ADR-017 rule 6; code: `velocity/broker/types.py`, `fake.py`, `writer.py`; Juno's reproduction is a test |
| F4 Two stops after an `UNKNOWN` stop; `ERROR` cannot cancel | fixed OCA group name (Invariant S a); no re-place beside a sell order that may still be working (§5.2 rule P's one-seller guard; round 4, R7); a sell order Velocity cannot match is subtracted from every Velocity sell, and keeps a sell intent `UNKNOWN` (rule P, rule 2 c; round 5, R11); §5.1 `ERROR` → `CANCEL_PENDING` row |
| F5 TRIM left to an order that may not fill | Invariant S (c): TRIM and REDUCE are MOO before the open, stop amended back after the auction; `UNKNOWN` TRIM and "stop fills while a TRIM works" rows; ADR-018 rollback relabelled |
| F6 `ABANDONED` without a position check | §5.1 rule 2 (c); DATA_CONTRACTS §5 |
| F7 Claims beyond the evidence | ADR-018 evidence and rollback; this table's "writer contract only"; the S04-P09 goal in `planning/backlog.json` ("designed so that…"). The pushed commit message cannot be changed (no history rewrites) |
| F8 Invariant S breaks bracket entries | Invariant S scope (§5.2) |
| Nit 9 Restart under another client id | §5.4 row (operator procedure) |
| Nit 10 `place` refusals without a row | `IS_AN_AMEND` (code, §4.2); §5.1 `REJECTED` row |
| Nit 11 Fake `cancel` keyed on `permId` | `fake.py` looks up `(client_id, order_id)`; cancel-outcome tests added |
| Nit 12 Names; test citation; S13/S14 order; F13 carry | §5 "Names"; test docstring fixed. Deferred to Atlas when the S13 epic is split: the S13/S14 class-test order and F13 as a real acceptance criterion |
| Nit 13 Which accounts the dedicated rule covers | §5.3 last bullet; recorded in S13 |
