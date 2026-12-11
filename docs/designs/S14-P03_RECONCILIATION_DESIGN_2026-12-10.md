# S14-P03 · Reconciliation core: design

- **By:** Rowan (architect), 2026-12-10, cloud cycle. **Status: PROPOSED** until Juno's check. Design only: no code in `velocity/`, no IBKR connection, no order, no secret.
- **Package:** S14-P03, branch `wip/S14-P03`. Kai builds from §9 once Juno has checked this note. It is money-path code: Opus, `xhigh` (`docs/team/MODEL_POLICY.md`).
- **Closes, once built and reviewed:** S14-P03 tasks 1-10 and its three acceptance tests; Juno's S12-P05 review P3-5 (the resolver of an accounting error).
- **Inputs read** (at `8d8bdd1`):
  - the backlog entries S13-P02 and S14-P01 to S14-P07;
  - ARCHITECTURE §2, §2.2, §3.2, §4.2, §5.1 to §5.4; DATA_CONTRACTS §1, §3, §4 (`fill`, `open_orders_read`) and §5; ADR-018;
  - Remy's note (`docs/research/S13-P02_STOP_PRACTICE_2026-11-20.md` (c) and (d)), Juno's S12-P05 review P3-5, and Finch's scout (`docs/research/V1_SAFETY_CODE_SCOUT_2026-10-12.md`, S5);
  - code: `velocity/broker/{reader,types,flex,link,fake}.py`, `velocity/data/corporate.py`, `velocity/ledger/{log,reads}.py`, `velocity/risk/{halts,sellers}.py`, `velocity/engine/{executions,live_exposure,link_halt}.py` and `velocity/reporting/alerts.py`.
- **Lasting choices:** four (§1, items 2, 4, 6 and 8). They go in as a dated change to ADR-018 rule 5 (§10.3), PROPOSED until Juno's check.
- **Operator question:** none. Everything here is an engineering choice inside the requirements (requirements §8), and no risk number for real money changes.

## 1. Summary

1. **`velocity.reconcile` reads and classifies. It never sends anything.** It reads IBKR only through a `BrokerReader`, and its constructor refuses any object that has `place`, `cancel` or `amend`. It reads the ledger, and Flex for earlier days, and it books missing fills through S13-P10's `ExecutionBook`, the one owner of fill bookkeeping.
2. **The engine applies the result, as `LinkHalt` does today.** A new `velocity.engine.reconcile_halts` trips and releases halts in risk's book, registers and resolves accounting errors, and passes action requests to the executor. A request is a hint only: the executor re-reads for itself (its own `open_orders_read`) and sends through `risk.confirm` and `velocity.broker`.
3. **`expected` uses exact arithmetic.** Velocity's booked fills (the newest row of each `exec_id_base`) are carried through each `SPLIT` known at `as_of` whose ex-date session has opened, in time order. At each ex-date the running total is multiplied by the split's ratio as an exact `Fraction` and rounded down once.
4. **Classes, decided per `con_id` against `expected` after the back-fill.** Nothing is ever rounded, and nothing has a tolerance:
   - `held` = `expected` → `KNOWN`, or `KNOWN_QTY_DIFF` when the back-fill changed `expected`;
   - `held` ≠ `expected` with no Velocity shares → `ORPHAN_POSITION`;
   - any other difference → `UNEXPLAINED_QTY`.
   - Orders, executions and intents are matched by `orderRef`, then the recorded `order_id` + `client_id`, then `permId`. A match by `permId` alone never explains a quantity.
5. **Remy's formula (Park 12 a) sizes the stop the reconciliation checks:** `(a) = max(0, min(protected − TRIM, held − TRIM − unmatched))`, where `protected` is `min(held, expected)` while an `UNEXPLAINED_QTY` is open.
6. **A run is CLEAN only when all of these hold:** every item is `KNOWN` once the back-fill is done (a `KNOWN_QTY_DIFF` counts as known then); no problem was found; the settle period has passed; Invariant S holds on every Velocity position; and no Velocity intent is `UNKNOWN`, `ERROR` or `SUBMISSION_PENDING`. Anything else is a MISMATCH, which lists its classes and its problems.
7. **A MISMATCH trips `RECONCILIATION_MISMATCH`** (CANCEL_PENDING_ENTRIES). The existing cancel path then cancels entry orders only, never a stop. Each `con_id` that newly shows `UNEXPLAINED_QTY` also trips `UNEXPLAINED_QTY` (urgent).
8. **Halts release only through a CLEAN reconciliation.** The halt table gets `released_by="reconciliation"` for both triggers above, as `CONNECTION_LOST` already has.
9. **The accounting error now has a resolver (P3-5).** When IBKR's execution rows contradict each other, the bookkeeping refuses them, and the engine registers a pending result with no bounded worst case. It ends only through `"reconciliation"`: a later run whose back-fill books every execution in the same time span once. That run lifts the fence from the next decision session. A commission is still resolved only by `commissionReport` or `flex` (Finch's S5 rule 2, unchanged).
10. **The record goes into the ledger.** The whole `velocity.reconciliation.v1` record is one fsynced ledger line: atomic, hash-chained, never overwritten, and in order with the intents and fills it classifies. It is appended before any halt changes. It carries what S13-P08's read needs to use the reconciliation as its baseline.

## 2. What exists today

All PROVEN by reading the code at `8d8bdd1`, unless labelled otherwise.

- **Nothing in Velocity computes `expected` yet,** and `velocity/reconcile/` does not exist. The ledger has no `reconciliation` kind and no `operator_confirmation` kind (`REQUIRED` in `velocity/ledger/log.py`).
- **The reader** (`velocity/broker/reader.py`) gives `account`, `positions`, `open_orders` (all clients), `completed_orders` and `executions(since)` (today only, `OutsideApiWindow` before today's start). Its records:
  - `BrokerOrder.side` is IBKR's text (`BUY`, `SELL` …); `Execution.side` is `BOT` or `SLD`;
  - `BrokerOrder` has no `completedTime` and no `ocaGroup` yet;
  - an empty list carries no read time, so the caller stamps its own (as `LiveExposure` does).
- **Flex rows** (`velocity/broker/flex.py`) carry `orderReference` as `order_ref` and `ibOrderID` as `perm_id`, with `order_id` = `client_id` = 0. That `ibOrderID` is the API's `permId` is UNVERIFIED until S17-P07.
- **`ExecutionBook.ingest`** (`velocity/engine/executions.py`):
  - it checks every row before changing anything, and raises `BrokerDataError` when the rows contradict each other (the same id with another security, side or quantity; rows of one base that differ);
  - it raises `ExecutionsRefused` for the other failures;
  - it appends a `fill` only for an execution whose `orderRef`, or whose non-zero `order_id` + `client_id`, names an intent. A foreign execution is "left to reconciliation (S14)".
  - Its key index is last-wins when two intents share `order_id` + `client_id` (§11, O-10).
- **`velocity.risk.sellers`** has `_index` and `_match` (`orderRef`, then `order_id` + `client_id`; an amend resolves to its stop; a key two intents share matches neither), `working_orders`, `stop_quantity` (Park 12 a) and `read_stop_inputs`.
- **The halt table** (`velocity/risk/halts.py`):
  - `RECONCILIATION_MISMATCH`: CANCEL_PENDING_ENTRIES, account-wide, `released_by` None;
  - `UNEXPLAINED_QTY`: the same, urgent;
  - `KNOWN_QTY_DIFF`: REDUCE, one security;
  - `CONNECTION_LOST`: `released_by="reconciliation"`.
  - An account-wide halt refuses a `security_id` (`Halt.__post_init__`).
  - `RESOLVERS = ("commissionReport", "flex")`. A `Pending` with `estimate` None is "an accounting error: the figure is then unknown", and `resolve()` takes only `RESOLVERS`. The ledger keeps a copy of the releasers (`HALT_RELEASERS`), and a test keeps the two equal.
- **`LinkHalt.reconciled`** (`velocity/engine/link_halt.py`) already ends `CONNECTION_LOST`. It does so on a mapping with `reconciliation_id`, `as_of` (a UTC datetime), `trigger` (`RECONNECT` or `STARTUP`) and `result` `CLEAN`.
- **`corporate.py`:**
  - `CorporateAction(kind="SPLIT", value=Decimal)` gives new shares per old share;
  - `pull_side(known_at, ex_date)` says `before`, `ambiguous` or `after`;
  - **no loader and no table exist** (DATA_CONTRACTS §1), so today the split source is empty.
- **No V1 reconciliation code is reusable:** V1's is tied to KuCoin, and Finch's scout brought none into `resources/`. Reused instead: `sellers` (keys, Invariant S), `ExecutionBook` (back-fill), `pull_side`, `LiveExposure`'s freshness test, `LinkHalt`'s pattern and `redact`.

## 3. Module layout

### 3.1 Files

Budget: each file stays under 300 lines.

| File | Owns | Pure? |
|---|---|---|
| `velocity/data/corporate.py` (add) | `split_ratio(value) -> Fraction`; `shares_through_splits(moves, splits, as_of)`: the exact share arithmetic (§6.2). Data layer, so the executor's read builder (S13-P08) can use it too | yes |
| `velocity/reconcile/__init__.py` | the public names only | n/a |
| `velocity/reconcile/types.py` | the enums and frozen records of §4 | yes |
| `velocity/reconcile/keys.py` | `IntentIndex`: intents, their latest state, and the three match keys (§6.1) | yes |
| `velocity/reconcile/expected.py` | ledger fills to `Move`s (newest row per base, con_id checks), then `expected` per `con_id` | yes |
| `velocity/reconcile/reads.py` | `read_broker(...)`: the five reads in order, stamped, link and freshness checks, one retry on a torn read (§5 step 2) | no (calls the reader) |
| `velocity/reconcile/classify.py` | `classify(snapshot) -> Outcome`: items, per-security views, problems, requests, result (§6.3 to §6.6). No clock and no I/O | yes |
| `velocity/reconcile/invariant.py` | protected, (a) and the Invariant S check for one position (§6.4), over `sellers.working_orders` and `stop_quantity` | yes |
| `velocity/reconcile/record.py` | `to_record(...)`, `check_record(...)` and the ledger kind's fields (§7) | yes |
| `velocity/reconcile/run.py` | `Reconciler.run(trigger)`: ledger snapshot, reads, back-fill, Flex if needed, classify, append the record (§5) | no |
| `velocity/engine/reconcile_halts.py` | `ReconcileHalts.applied(record)`: trips and releases, the accounting error, alerts, requests to the executor (§6.7, §6.8) | no |

### 3.2 Dependency rules

PROPOSED; an import-scan test pins them.

- **`velocity.reconcile` may import:**
  - `velocity.broker.reader` and `velocity.broker.types` (the Protocol and the records);
  - `velocity.broker.link` (`LinkStatus` and `LinkState` only) and `velocity.broker.flex` (exception types only);
  - `velocity.ledger.log` (constants) and `velocity.data.corporate` / `velocity.data.calendar`;
  - `velocity.risk.sellers` (pure helpers) and `velocity.reporting.redact`.
- **It may never import:** `velocity.broker.{writer,ibkr,wiring,gateway,fake}`, `velocity.risk.{engine,halts,approval}`, `velocity.engine` or `velocity.orchestrator`.
- **The engine coordinates:** `engine.reconcile_halts → {reconcile, risk}`.
- **The executor's read builder (S13-P08) may import** `velocity.data.corporate` and `velocity.reconcile.expected` (pure, read-only).

```mermaid
flowchart TD
  L0[ledger snapshot L0] --> R[read_broker: account, open orders, positions, completed, executions]
  R -->|failed / torn twice| P[problem: READ_*]
  R --> B1[backfill today's executions: ExecutionBook.ingest]
  B1 --> E1[expected per con_id from L1a]
  E1 -->|difference, old intent in doubt, or open accounting error| F[Flex executions, from..yesterday] --> B2[backfill Flex rows] --> L1[ledger snapshot L1]
  E1 -->|nothing needs Flex| L1
  L1 --> C[classify: match, expected E0/E1, classes, Invariant S, problems, requests]
  P --> C
  C --> REC[append velocity.reconciliation.v1 to the ledger, fsynced]
  REC --> H[engine.reconcile_halts: trip / release, accounting error, alerts]
  REC --> LH[LinkHalt.reconciled: CONNECTION_LOST]
  H --> X[requests to the executor: re-read, risk.confirm, velocity.broker]
```

## 4. Types and interfaces

PROPOSED. These are signatures for Kai, not code to copy.

```python
class Trigger(str, Enum): STARTUP = "STARTUP"; RECONNECT = "RECONNECT"; DAILY = "DAILY"
class ItemClass(str, Enum): KNOWN; KNOWN_QTY_DIFF; UNEXPLAINED_QTY; ORPHAN_POSITION; FOREIGN_ORDER; DUPLICATE; MISSING_AT_BROKER
class ItemKind(str, Enum): POSITION; OPEN_ORDER; EXECUTION; INTENT
class MatchKey(str, Enum): ORDER_REF; ORDER_ID_CLIENT_ID; PERM_ID
class Result(str, Enum): CLEAN; MISMATCH
class RequestKind(str, Enum): AMEND_STOP; CANCEL_STOP_AT_ZERO; PLACE_STOP; FIX_SELLERS; CANCEL_DUPLICATE; REDUCE_EXCESS  # last two: S14-P05, S14-P06

@dataclass(frozen=True) class Split:   security_id: str; ex_date: date; ratio: Fraction; known_at: datetime
@dataclass(frozen=True) class Move:    exec_id_base: str; executed_at: datetime; session: date; shares: int   # + buy, - sell
@dataclass(frozen=True) class Match:   intent_id: str; key: MatchKey            # an amend is resolved to its stop
@dataclass(frozen=True) class Problem: code: str; con_id: int | None; detail: str   # detail passes redact
@dataclass(frozen=True) class Item:    kind: ItemKind; con_id: int; cls: ItemClass; broker_ref: BrokerRef | None;
                                       intent_id: str | None; matched_by: MatchKey | None; explained_by: tuple[str, ...];
                                       action: str; covered_by: str | None; detail: str
@dataclass(frozen=True) class Request: kind: RequestKind; con_id: int; intent_id: str | None; quantity: int | None; why: str
@dataclass(frozen=True) class Security: con_id: int; names: tuple[str, ...]; held: int; expected: int | None;
                                        expected_before: int | None; splits_applied: tuple[Split, ...];
                                        splits_pending: tuple[Split, ...]; protected: int | None; trim: int;
                                        unmatched: int; unmatched_sells: tuple[BrokerOrder, ...];
                                        stop: BrokerOrder | None; velocity_sells: tuple[BrokerOrder, ...];
                                        invariant_a: int | None; invariant_ok: bool | None; invariant_why: tuple[str, ...];
                                        security_block: bool; block_reasons: tuple[str, ...]
@dataclass(frozen=True) class Reconciliation: reconciliation_id: str; mode: str; trigger: Trigger; as_of: datetime;
                                              ... (§7); result: Result

class SplitSource(Protocol):
    def splits(self, security_ids: Collection[str], as_of: datetime) -> list[CorporateAction]: ...   # empty until D2's loader
class Backfill(Protocol):
    def __call__(self, executions: Sequence[Execution]) -> None: ...   # ExecutionBook.ingest, the one bookkeeping owner
class History(Protocol):   # velocity.broker.flex.ExecutionHistory
    def executions(self, start: date, end: date) -> list[Execution]: ...
class FoundSplits(Protocol):  # rule P's f, not yet in the data (S13-P09 records it); default: none
    def __call__(self, con_id: int) -> Fraction | None: ...

class Reconciler:
    def __init__(self, *, mode: str, reader: BrokerReader, ledger: Ledger, link: Callable[[], LinkStatus],
                 now: Callable[[], datetime], session_start: Callable[[], datetime], calendar: MarketCalendar,
                 splits: SplitSource, backfill: Backfill, history: History | None, securities: Mapping[int, str],
                 settle_seconds: int, found_splits: FoundSplits = lambda c: None) -> None:
        # TypeError if `reader` has place, cancel or amend; ValueError outside PAPER, LIVE_READ_ONLY and LIVE
    def run(self, trigger: Trigger) -> Reconciliation:
        # never raises for a broker, Flex or back-fill failure: it is recorded as a MISMATCH with its problem.
        # Raises ReconciliationNotRecorded only when the ledger append failed.

@dataclass
class ReconcileHalts:                                        # velocity/engine/reconcile_halts.py
    risk: Risk; alerts: AlertSink; requests: Callable[[Request], None]; ledger: LedgerReader
    def applied(self, rec: Reconciliation, *, at: datetime) -> Applied   # (tripped, released, pending, resolved, alerts, requests)
    def not_recorded(self, why: str, *, at: datetime) -> Halt            # trips RECONCILIATION_MISMATCH
```

## 5. The run, step by step

0. **Preconditions.**
   - The engine's one loop calls `run()` and sends nothing until it returns (A1, INFERRED from ADR-006; S14-P07 pins it with a test).
   - Every time comes from `now()` (`RealClock.wall`); `classify` reads no clock at all.
1. **Ledger snapshot L0:** the `order_intent`, `order_event`, `fill` and `decision` records (`decision` for TRIM vs EXIT), the newest `reconciliation`, and the newest `open_orders_read` per `con_id`.
   - It is taken before any broker read. Because Velocity writes every intent before sending it, every Velocity order IBKR can show is already in L0 (§5.1 rule 1 with A1; INFERRED).
2. **Broker reads** (`reconcile/reads.py`).
   - **The link:** it must be `CONNECTED` (`sendable`), with `fresh_read_at` set. Otherwise the problem is `LINK_NOT_CONNECTED` and nothing is read.
   - **The order of reads:** account, then open orders, then positions, then completed orders, then `executions(session_start())`. The last four are Park 9's order, as P1-4 fixed it: a fill between two reads is then counted as still open or as not yet held.
   - **Stamps:** before each request, `t_i = now()`. Every record must be stamped at or after its `t_i`, and at most `READ_MAX_AGE` (2 minutes) before the end, as `LiveExposure._fresh` checks. The link must be `CONNECTED` after the reads, with the same `epoch`. Otherwise the problem is `READ_STALE` or `LINK_EVENT_DURING_READ`.
   - **`as_of` is `t_account`,** the earliest stamp: the strictest time for every freshness test.
   - **The account:** only its masked id and `kind` are kept. A kind that does not match the mode is the problem `ACCOUNT_KIND`. The allow-list stays risk's check (§2.1).
   - **A torn read:** an execution timed at or after `t_orders − CLOCK_ALLOWANCE` means a fill came during the reads. All five are read again, once; a second torn read is the problem `READS_TORN`.
     - Velocity's own orders fill only in regular hours, so a pre-open STARTUP run or an after-close DAILY run cannot be torn by them (A2, INFERRED).
     - `CLOCK_ALLOWANCE` is S13-P07's planned constant, not built yet. Until it exists, `reconcile/reads.py` sets it to 5 s. It is a safety bound, not a knob: a larger value only refuses more. S17 measures the real offset.
   - **A reader that raises** (`ConnectionError`, `BrokerDataError`, `OutsideApiWindow`) gives the problem `READ_FAILED`, with its text redacted. The run then records a MISMATCH with no items, and never raises.
3. **Back-fill today's executions:** `backfill(executions)`, the injected `ExecutionBook.ingest`.
   - `BrokerDataError` (the rows contradict each other) gives the problem `BACKFILL_REFUSED`, which is an accounting error (§6.8).
   - `ExecutionsRefused` gives `BACKFILL_INCOMPLETE`: those failures already have their own fence (`STALE_INPUT`, or a pending result), so they register no accounting error.
4. **Flex, read only when needed.** From snapshot L1a, compute `expected` per `con_id` (§6.2). Flex is needed when any of these holds:
   - (i) some `con_id` has `held` ≠ `expected`;
   - (ii) a Velocity intent first sent before `session_start` is not terminal in L1a;
   - (iii) an accounting error from a reconciliation is still pending (§6.8).

   The range runs `from` → `to`. `from` is the earliest of: the session of the previous reconciliation's `as_of` (with none, the session of the ledger's first `order_intent`), the send sessions of (ii), and the sessions of (iii). `to` is the session before today.
   - When `from` ≤ `to`, Velocity calls `history.executions(from, to)`, then `backfill(rows)`, then takes snapshot L1.
   - `FlexUnavailable`, `OutsideStatement`, or a `BrokerDataError` from the statement, is the problem `FLEX_UNREADABLE`. A `BrokerDataError` from the back-fill is `BACKFILL_REFUSED`.
   - When nothing needs Flex, Flex is never called, so a missing Flex token blocks nothing.
5. **Match:** build `IntentIndex` from L1 (§6.1), then match every open order, completed order, today's execution and in-flight intent.
6. **Expected:** `E0` from L0 and `E1` from L1, per `con_id` (§6.2).
7. **Classify, then size and check each position** (§6.3, §6.4).
8. **Result and requests** (§6.5, §6.6).
9. **Record:** `to_record`, then `check_record`, then `ledger.append("reconciliation", record)` (one fsynced line). A failed append raises `ReconciliationNotRecorded`. The engine then calls `ReconcileHalts.not_recorded`, which trips `RECONCILIATION_MISMATCH` and releases nothing.
10. **The engine applies it** (`ReconcileHalts.applied`, §6.7, §6.8), and passes the same in-memory record to `LinkHalt.reconciled`.

## 6. Exact rules

### 6.1 Match keys

PROPOSED, from §5.1 rule 4 and the S14-P03 task.

- **The index**, built from L1's intents:
  - `by_ref` maps `intent_id` to its intent. An amend resolves to the stop it `amends`, since IBKR keeps the stop's `orderRef`.
  - `by_ids` maps (`order_id`, `client_id`), both whole numbers and `order_id` > 0, to an intent. A pair two intents share maps to None: it matches neither (as `sellers._index` does).
  - `by_perm` maps the `perm_id` of every `order_event` and `fill` under a Velocity intent. A `permId` two intents share maps to None.
- **Order:** `orderRef` first (when non-empty), then `order_id` + `client_id` (when both are non-zero: a Flex row's 0 never matches), then `permId`.
- **Every present key must agree.** If `orderRef` names X and the ids name Y, the problem is `KEY_CONFLICT`, and the order is treated as unmatched (`FOREIGN_ORDER`, never touched).
- **A matched order whose `con_id` or side differs from its intent's** is also unmatched, with the problem `INTENT_MISMATCH`. Both are fail closed: §5.2's "a sell order Velocity cannot match" covers Velocity's own lost order too.
- **What explains a quantity.** Only an execution matched by `orderRef` or by `order_id` + `client_id` explains one (the S14-P03 task; ADR-018 rule 5). A `permId`-only match identifies an order (for `MISSING_AT_BROKER` and `UNKNOWN`, S14-P05), but never explains a quantity: Flex's `ibOrderID` = `permId` is UNVERIFIED (§11, O-5). `ExecutionBook` already books only executions with the first two keys, so this falls out of `E1` itself (PROVEN, `_record`).
- **An order in another mode's namespace** (`velpaper` in a LIVE ledger) is not in `by_ref`, so it is foreign.

### 6.2 `expected`

Exact arithmetic. PROPOSED, from §5.2 (Remy's CHANGE B, Juno's R4-5).

- **Moves:** take L1's `fill` records for the `con_id`, keeping the newest row per `exec_id_base` (`LiveExposure._counted_fills`, made public or shared).
  - Each becomes a `Move`: shares +q for a BUY and −q for a SELL, at `executed_at`, with `session` = its New York date.
  - A fill whose `con_id` differs from its intent's is the problem `EXPECTED_UNREADABLE` for both `con_id`s.
- **Splits:** the `SPLIT` actions of the security's names with `known_at` ≤ `as_of` and `pull_side(as_of, ex_date) == "after"`, meaning the ex-date session has opened by `as_of`.
  - A split known but not yet open (`before` or `ambiguous`) is listed in `splits_pending` and **not applied**.
  - In the ambiguous window, IBKR's position may show either count (UNVERIFIED, S17), and a count of either kind that differs is `UNEXPLAINED_QTY` until the ex-date opens. That fails closed: one false alarm, released by the next CLEAN run. Accepting either count was rejected: an operator's purchase plus the unprocessed split could pass as Velocity's shares and be put under Velocity's stop (M1).
- **`split_ratio(value)`:** `Fraction(value)` from the `Decimal`, exactly. It is refused (`SplitRatioRefused`) unless both terms, in lowest terms, are at most `MAX_RATIO_TERM` = 1000. That catches a repeating decimal such as `0.3333333333` for 1:3, whose floor would lose a share (Quinn's 30 → 9 case). The refusal is `EXPECTED_UNREADABLE` (§11, O-4).
- **Two `SPLIT` rows with one ex-date for one security** are refused (`EXPECTED_UNREADABLE`). Fail closed: they are ambiguous data.
- **Arithmetic:**

```text
running = 0
for split in splits sorted by ex_date:
    running += sum(m.shares for m in moves if m.session < split.ex_date and m not yet applied)
    if running < 0: refuse (EXPECTED_UNREADABLE: long or flat, SC-1)
    running = floor(Fraction(running) * split.ratio)          # once per ex-date, never per fill
running += sum(m.shares for m in moves not yet applied)        # fills on or after the last ex-date, unscaled
if running < 0: refuse
return running
```

### 6.3 Classes

PROPOSED.

**Positions.** For each `con_id` in IBKR's positions ∪ {E1 ≠ 0} ∪ {a Velocity order is open}: `H` = IBKR's quantity (0 when absent, and it may be negative). `E0` and `E1` are from §6.2, either may be None, and `E1` is always ≥ 0.

| Condition, in order | Class | `protected` | Notes |
|---|---|---|---|
| `E1` is None | `UNEXPLAINED_QTY` | None | with the problem `EXPECTED_UNREADABLE`; no request; the working stop is left as it is (a mismatch never cancels a stop) |
| `H` = `E1` = 0 | no position item | n/a | flat |
| `H` = `E1` ≠ 0 and `E1` = `E0` | `KNOWN` | `H` | |
| `H` = `E1` ≠ 0 and `E1` ≠ `E0` | `KNOWN_QTY_DIFF` | `H` | `explained_by` = the `exec_id`s of the fills in L1 that are not in L0 for this `con_id`; Telegram (not urgent) |
| `H` ≠ `E1` and `E1` = 0 | `ORPHAN_POSITION` | 0 | Velocity holds no shares here; this includes `H` < 0 (a short: SC-1). S14-P04 builds the handling |
| `H` ≠ `E1`, `E1` > 0 | `UNEXPLAINED_QTY` | `min(max(H, 0), E1)` | never adopted, REDUCEd or sold; this includes `H` = 0 (a fall nothing explains) |

- **`protected` is capped further** at `floor(E1 × f)` when `found_splits(con_id)` gives `f` < 1. That is a reverse split rule P found that is not yet in the data. S13-P09 records `f`; until then it is None.
- **The comparison is with `E1`, never `E0`.** `E0` only tells `KNOWN` from `KNOWN_QTY_DIFF`. Comparing with `E0` would call a ledger catching up "known" while IBKR disagrees with the completed ledger.

**Open orders, every client.**
- No match, a `KEY_CONFLICT` or an `INTENT_MISMATCH` → `FOREIGN_ORDER`. Its open sell quantity counts in `unmatched`. Its handling is S14-P04's.
- Two or more orders, open or completed, with distinct `permId`s for one intent → `DUPLICATE`, each of them. The handling is S14-P05's.
- A match to an intent the ledger shows terminal → `KNOWN`, plus the problem `TERMINAL_INTENT_OPEN` (§5.1: a broker fact for a terminal intent is `ERROR`; S14-P05).
- Otherwise `KNOWN`.

**Today's executions, from the API.**
- Matched and in L1 as a `fill` → `KNOWN`.
- Matched only by `permId`, or matched but not booked → `UNEXPLAINED_QTY`, item kind `EXECUTION`.
- No match → `FOREIGN_ORDER`, item kind `EXECUTION`. §5.3 names no class for an execution of an order Velocity did not make, so this is Rowan's reading (INFERRED; §11, O-2).

**Velocity intents in flight.** These are intents whose latest state is `SUBMISSION_PENDING`, `SUBMITTED`, `ACKNOWLEDGED`, `PARTIALLY_FILLED`, `CANCEL_PENDING`, `UNKNOWN` or `ERROR`.
- Not seen open, not in today's completed orders and with no execution → `MISSING_AT_BROKER`. S14-P05 acts on it.
- In today's completed orders while the ledger is not terminal → `KNOWN`, plus the problem `EVENTS_TO_BACKFILL`. S14-P05 back-fills the events.
- Any intent in `UNKNOWN`, `ERROR` or `SUBMISSION_PENDING` → the problem `INTENT_IN_DOUBT`.

### 6.4 `protected`, (a) and Invariant S

Remy's formula (Park 12 a) and ADR-018 rule 3. This applies to each `con_id` with `E1` > 0 and `H` > 0.

- **The quantities:**
  - `TRIM` is the remaining quantity of Velocity's open sells matched to an EXIT intent whose decision is a TRIM;
  - `unmatched` is the remaining quantity of every open order in the `con_id` that is unmatched and not a BUY (a side that is neither counts, fail closed);
  - `a = sellers.stop_quantity(held_used=H, protected=protected, trim=TRIM, unmatched=unmatched)`.
- **Invariant S holds when all three of these hold:**
  - **(i)** with `a` = 0, no Velocity protective stop works; with `a` > 0, exactly one works (`sellers.working_orders`'s `protective`) and its `remaining` = `a`;
  - **(ii)** every other Velocity sell is either a TRIM (already in `TRIM`), or a full exit whose intent's `oca_group` equals the stop intent's and whose remaining is at most `H` (Invariant S b);
  - **(iii)** all open sells together (Velocity's, counting an exit in the stop's OCA group once with the stop, plus `unmatched`) are at most `H` (SC-1).
- **Otherwise it fails,** with the reasons listed (`STOP_QUANTITY`, `NO_STOP`, `TWO_STOPS`, `EXIT_OUTSIDE_OCA`, `SELLS_ABOVE_HELD`).
- **`ENTRY_PENDING`** (a Velocity entry still working with fills): the entry's bracket child counts as the stop for the filled shares, and (i) is checked as "the child of that decision is working". V13-05 is UNVERIFIED; S13-P09 tightens this.
- **`EXIT_PENDING` with a stop-fired sale** belongs to S13-P09. Until it extends (ii), any such sell breaks (ii) and the run is a MISMATCH (fail closed; no such intent exists today).
- **Why `H` and not the read's `held_used`.** A reconciliation checks and requests; it never sends. Every send recomputes (a) from its own `open_orders_read`, whose `held_used` handles R13 (DATA_CONTRACTS §4: "a send never relies on a reconciliation's list").
  - IBKR's position lagging a sale makes this run's `H` too high. That gives a false `UNEXPLAINED_QTY`: fail closed, urgent, and released by the next CLEAN run.
  - A request sized from that `H` is re-sized by the send's read, so it never oversells (INFERRED; R13's ordering UNVERIFIED, S17).
  - The record carries what S13-P08's read needs to use this run as its baseline (§7).

### 6.5 CLEAN or MISMATCH

**CLEAN** when all of these hold:
- (1) no problem;
- (2) `settle.passed` is true (Rowan's choice; §11, O-6);
- (3) every item's class is `KNOWN` or `KNOWN_QTY_DIFF` (a `KNOWN_QTY_DIFF` is known once back-filled: §5.3's "every … is KNOWN (after back-filling)"; §11, O-1), or `covered_by` an `operator_confirmation` (S14-P04; always None in S14-P03);
- (4) every position with `E1` > 0 passes Invariant S;
- (5) `H` = `E1` exactly for every `con_id` (this follows from (3), and is asserted anyway).

Anything else is a **MISMATCH**. `classes` lists every class other than `KNOWN`, and `problems` lists every problem.

### 6.6 Requests

These are hints, never sends. PROPOSED.

- **When:** only for a `con_id` with `E1` > 0, `H` > 0 and no problem naming it. Each request names the run.
  - The executor (S13-P08/P09) re-reads and sends only through §3.1 and `risk.confirm`.
  - In LIVE_READ_ONLY the requests are only reported (no writer exists).
- **The kinds:**
  - `AMEND_STOP(stop intent, a)`: one Velocity stop works, its remaining ≠ `a`, and `a` > 0.
  - `CANCEL_STOP_AT_ZERO(stop intent)`: `a` = 0 and a Velocity stop works (R11's "subtract", Park 2's third path).
  - `PLACE_STOP(a)`: `a` > 0 and no Velocity stop works (`UNPROTECTED`). Rule P and the one-seller guard are the executor's.
  - `FIX_SELLERS(intents)`: (ii) or (iii) fails. S13-P09's rules choose what to cancel; the only working stop is never cancelled (Park 5, Park 11).
- **Never:**
  - a sale, a REDUCE or an adoption for `UNEXPLAINED_QTY` or `ORPHAN_POSITION`;
  - anything on an order Velocity cannot match;
  - `CANCEL_DUPLICATE` (S14-P05) or `REDUCE_EXCESS` (S14-P06) from this package. The types are reserved so the record's shape is fixed now.

### 6.7 What the engine applies

`velocity/engine/reconcile_halts.py`. PROPOSED.

- **Order of steps:** the record is appended first, then these steps run. A halt or release therefore always names a recorded run.
- **On MISMATCH:**
  - trip `RECONCILIATION_MISMATCH` (no security; its text names the run, the trigger, the classes and the problems) unless one is open and unreleased;
  - for each `con_id` with `UNEXPLAINED_QTY` that the newest earlier reconciliation did not list as unexplained (or every such `con_id` when no `UNEXPLAINED_QTY` halt is open), trip `UNEXPLAINED_QTY`, urgent by the table. Its text names the `con_id`, the names, `held`, `expected`, `protected`, and "Velocity never sells or adopts these shares".
  - The halt is account-wide, so it cannot carry a `security_id` (PROVEN, `Halt.__post_init__`); the record links the `con_id` to the halt.
  - Risk's existing alerts tell the operator about each halt.
- **What a MISMATCH cancels.** CANCEL_PENDING_ENTRIES acts through the existing path: `Risk.cancels()` names working **entry** orders only, and the engine loop's cancel hook sends them through the executor. A resting stop is never cancelled by a mismatch (§3.2; `CANCELS`, `HaltCancel`).
- **On CLEAN:** release every open `RECONCILIATION_MISMATCH` and `UNEXPLAINED_QTY` halt whose `set_at` ≤ `as_of`, by `"reconciliation"`, with the words `reconciliation <id> (<trigger>, CLEAN, as of <as_of>)`.
  - As every release does, it still binds the decision session in progress and lifts from the next one (§3.2).
  - `CONNECTION_LOST` is ended by `LinkHalt.reconciled`, which the engine calls with the same record.
- **The halt table** (§10.2): `released_by="reconciliation"` for `RECONCILIATION_MISMATCH` and `UNEXPLAINED_QTY`. No direct release then exists, not even the operator's: entries reopen only through the next CLEAN run (§5.3). The ledger's `HALT_RELEASERS` copy changes with it.
- **Alerts:** a `KNOWN_QTY_DIFF` with no halt goes to the outbox, not urgent, once per run and `con_id`, with the id `reconciliation/<id>/KNOWN_QTY_DIFF/<con_id>`. The alerts carry no side effect on decision state.
- **Not here:** the `KNOWN_QTY_DIFF` REDUCE halt (S14-P06), `STOP_FIRED_UNSOLD` (S13-P09), the security block and confirmations (S14-P04), and the plain-English MISMATCH summary (S14-P07).

### 6.8 The resolver of an accounting error

Juno's S12-P05 review P3-5. PROPOSED.

- **What it is:** a run whose back-fill raised `BrokerDataError` (`BACKFILL_REFUSED`): IBKR's execution rows contradict each other, so the money cannot be counted once.
- **Registering it:** the engine calls `risk.halts.pending(key=f"reconciliation/{id}", security_id=<the first con_id's name>, session=<New York date of as_of>, worst=None, counted=0, why=<the redacted refusal>, at=as_of)`. With no bounded worst case, the figure is unknown and entries stop (UNKNOWN_RESULT, STOP_ENTRIES).
- **Its resolver is `"reconciliation"`.** A later run ends it when three conditions hold:
  - (a) its back-fill raised nothing;
  - (b) its reads cover the failed run's span: today's API read when the failed run was today, else a Flex range that includes the failed run's session (§5 step 4 (iii) widens `from` to it);
  - (c) it is recorded.
- **How it ends:** `resolve(key, real=Decimal(0), by="reconciliation", words="reconciliation <id2> booked every execution it read once (API since …, Flex …)", at=…)`.
  - `real` is 0 because each execution's commission keeps its own pending result, keyed by its base, so nothing is counted twice.
  - A resolve lifts the fence from the next decision session (`HaltBook.resolve`, PROVEN).
- **Changes to the halts:**
  - `RESOLVERS = ("commissionReport", "flex", "reconciliation")`;
  - a new `resolvers_of(pending)` gives `("reconciliation",)` when `pending.estimate is None`, else `("commissionReport", "flex")`;
  - `resolve()` refuses a `by` outside `resolvers_of(pending)`, so Finch's S5 rule 2 still holds for commissions;
  - `releasers(UNKNOWN_RESULT)` is `frozenset(RESOLVERS)`, `HALT_RELEASERS["UNKNOWN_RESULT"]` gains `"reconciliation"`, and `velocity/engine/executions.RESOLVER` is unchanged.
- **The operator's words.** They never resolve the fence directly: S5 rule 5 says a manual release is never a code path.
  - S14-P04's `operator_confirmation` may name the key in its scope. The run after it is then still the resolver, and it records the confirmation's id as evidence.
  - How that run books rows IBKR keeps contradicting is open (§11, O-7).
  - Meanwhile the fence holds with its exit named, and the overdue-pending alert (`PENDING_ALERT_MINUTES`) tells the operator. That is not V1's S193 latch: there, nothing could ever end the fence.

## 7. The record: `velocity.reconciliation.v1`

PROPOSED.

- **Where:** a ledger line of kind `reconciliation`. `REQUIRED` gains: `schema`, `reconciliation_id`, `mode`, `trigger`, `as_of`, `result`, `classes`, `problems`, `securities`, `items`, `requests`, `created_at`.
- **What the ledger refuses:**
  - a second record with the same id;
  - a `CLEAN` record with any `problems`, any class outside {`KNOWN`, `KNOWN_QTY_DIFF`} that is not covered, or an Invariant S failure;
  - a class outside the seven;
  - stamps out of order;
  - a full account id (only the masked form is kept, §3's value rules).
- **The id:** `rec-<trigger lower>-<halt_stamp(as_of)>`. It is unique beyond the file, carries no account id, and contains a dot, so `redact` does not read it as a token.

```text
schema "velocity.reconciliation.v1" · reconciliation_id · mode · trigger · as_of (= reads.account_as_of) · created_at
account: {masked, kind}                                     # never the full id (ADR-002 rule 7)
reads: {account_as_of < orders_as_of < positions_as_of < completed_as_of <= executions_as_of,
        executions_since, attempts (1 or 2),
        flex: null | {from, to, statement_from, statement_to, known_at} , flex_needed: bool}
link: {states [...], last_reconnect_at, fresh_read_at}
settle: {seconds, start, passed}       # start = max(last reconnect, the last Unknown send of each in-flight Velocity intent)
securities: [ {con_id, names [...], held, expected, expected_before,
               splits_applied [{ex_date, ratio "p/q", known_at}], splits_pending [...],
               protected, found_split "p/q"|null,
               orders [order rows, every client, open], completed [order rows, today],      # S13-P08's baseline
               stop {intent_id, quantity, stop_price} | null, velocity_sells [...],
               trim, unmatched_sell_open, unmatched_sells [{quantity, type, price, client_id, perm_id}],
               invariant_s {a, ok, why [...]}, reference_price null,                          # rule P's, in the CONFIRM
               stop_fired_unsold null,                                                        # S13-P09
               security_block {blocked, reasons [...]}} ]     # S14-P04 enforces it; S14-P03 records it
items: [ {kind, con_id, class, broker_ref {order_ref, order_id, client_id, perm_id} | null,
          intent_id | null, matched_by | null, explained_by [exec ids], action, covered_by null, detail} ]
intents_resolved: []                                          # S14-P05
problems: [ {code, con_id | null, detail} ]                   # detail passes redact
requests: [ {kind, con_id, intent_id | null, quantity | null, why} ]
classes: [sorted non-KNOWN classes] · result "CLEAN" | "MISMATCH"
order row = {order_ref, order_id, client_id, perm_id, side, type, quantity, filled, remaining, status, intent_id | null}
```

- **`security_block`** is true while the `con_id` holds an `UNEXPLAINED_QTY`, an `ORPHAN_POSITION` or a `FOREIGN_ORDER`. S14-P03 needs no enforcement of it: with no confirmation (S14-P04), a `con_id` like that cannot reach CLEAN, so the account-wide halt already covers it (INFERRED from §6.5).
- **Why the ledger, not an atomic JSON file** (DATA_CONTRACTS §5 today):
  - one fsynced line is atomic, and a torn write is detected;
  - the hash chain keeps the history, which an overwritten snapshot loses;
  - the record sits in order with the intents and fills it classifies, so S13-P08's baseline ("the last reconciliation") and the ledger's own read checks find it;
  - the ledger already refuses an account number.
  - A derived snapshot for the dashboard may be written after it, with no side effect.
  - Rejected: a file only (no chain, no order), and a file plus a ledger summary (two writes, and a crash between them).

## 8. Who builds what

| Item | Here (S14-P03) | Later |
|---|---|---|
| Reads, match, `expected`, the seven classes detected, CLEAN or MISMATCH, the record, Invariant S check, requests | yes | |
| `RECONCILIATION_MISMATCH` and `UNEXPLAINED_QTY` trips and releases, and the accounting-error resolver | yes | |
| `ORPHAN_POSITION` and `FOREIGN_ORDER` handling, the security block, `operator_confirmation` | detected and recorded only | S14-P04 |
| `UNKNOWN` found or `ABANDONED`, events back-filled, `MISSING_AT_BROKER` and `DUPLICATE` handling | detected only | S14-P05 |
| The REDUCE of an explained excess, rejects, partial and late fills | the `KNOWN_QTY_DIFF` class only | S14-P06 |
| When each trigger runs, the start sequence, the Telegram summary, LIVE_READ_ONLY reporting | `run(trigger)` and the enum | S14-P07 |
| Acting on the requests: amend, place, cancel, under risk | | S13-P08, S13-P09 |

## 9. Build list for Kai

Tests use fakes only (`FakeAccount`, `FakeReader`, an `AppendLog` in `tmp_path`, a fake Flex `History`). They open no network connection. An autouse fixture asserts `FakeAccount.events == []` after every reconciler test: nothing was placed, modified or cancelled. Mutants are run by hand and listed in the commit note, as in S14-P01.

**K1. Exact share arithmetic** (`velocity/data/corporate.py`; `tests/velocity/test_reconcile_expected_s14p03.py`).
- `split_ratio`, `Move`, `shares_through_splits`.
- **Tests, each with its known answer:**
  - two fills of 3 (d1, d2), then 1:2 (`Decimal("0.5")`) ex d3, then a fill of 4 on d3 → **7** (§5.4 R4-5 row);
  - 3 + 3 through 1:2 → **3**, never 2;
  - 15 through 1:10 → **1**;
  - 7 through 3:2 → **10**;
  - 100 through `Decimal("1.15")` → **115** (a float gives 114);
  - a fill on the ex-date is not scaled;
  - a split with `known_at` after `as_of`, or with `pull_side` `before` or `ambiguous`, is not applied and is listed as pending;
  - `split_ratio`: `0.5` → 1/2, `1.5` → 3/2, `10` → 10, `0.125` → 1/8 and `0.001` → 1/1000 are accepted; `0.3333333333` and `0.0009` are refused;
  - two splits with one ex-date are refused; sells above buys before a split are refused;
  - a seeded loop of 500 random cases agrees with a separate `Fraction` reference.
- **Mutants to kill:** floor per fill; `round` in place of `floor`; scaling fills on the ex-date; float arithmetic; `known_at` ignored; the ex-date date used in place of `pull_side == "after"`; the term bound dropped.

**K2. `IntentIndex`** (`velocity/reconcile/keys.py`; `test_reconcile_keys_s14p03.py`).
- **Tests:**
  - match by `orderRef`; by ids with an empty `orderRef`; by `permId` (from an `order_event`) with neither;
  - an amend's match resolves to its stop;
  - a Flex row (0, 0) never matches by ids;
  - shared ids, or a shared `permId`, match nothing;
  - `orderRef` X with ids Y gives `KEY_CONFLICT`; another namespace's `orderRef` is unmatched;
  - a `permId`-only match is marked as not explaining;
  - parity: on one fixture, the index's order matches equal `sellers.matched_intents`.
- **Mutants to kill:** ids matched with `order_id` 0; last-wins on a shared key; `permId` tried before `orderRef`; a conflict ignored; an amend not resolved; `permId` allowed to explain.

**K3. The ordered read** (`velocity/reconcile/reads.py`; `test_reconcile_reads_s14p03.py`).
- **Tests:**
  - a recording reader shows account, open orders, positions, completed orders, then `executions(session_start)`, with stamps strictly increasing and present for empty lists;
  - the ledger snapshot is taken before the first broker call;
  - the link not `CONNECTED` before or after, or its `epoch` changed, gives a problem and a MISMATCH with no items;
  - a stale record gives `READ_STALE`;
  - an execution timed inside the reads gives one re-read, and a second gives `READS_TORN`;
  - `ConnectionError`, `BrokerDataError` and `OutsideApiWindow` each give `READ_FAILED`, recorded, never raised;
  - an account of the other kind gives `ACCOUNT_KIND`;
  - the constructor refuses a `FakeWriter`, and any object with `place`, `cancel` or `amend` (`TypeError`).
- **Mutants to kill:** positions read before open orders; the link-after check dropped; no retry, or endless retries; the writer accepted; an exception left to escape.

**K4. Classify, `expected` per `con_id`, Invariant S** (`velocity/reconcile/{expected,classify,invariant}.py`; `test_reconcile_classify_s14p03.py`). Fake-broker cases, with the class, result and requests asserted:
1. **KNOWN:** held 100, fills 100, one Velocity stop for 100 → CLEAN.
2. **KNOWN_QTY_DIFF, late fill after a cancel:** the ledger holds 100, and today's executions add a Velocity fill of 10 that is not booked yet; held 110.
   - The fill is back-filled, the class is `KNOWN_QTY_DIFF` with `explained_by` = that exec id and `expected` 110.
   - The stop is still 100, so Invariant S fails: MISMATCH and `AMEND_STOP(110)`.
   - The same with the stop already at 110 → CLEAN, with the class listed.
3. **§5.4 "IBKR 100, ledger 50" (late split record)** → `UNEXPLAINED_QTY`, `protected` 50, the stop for 50 kept; no REDUCE or sell request; MISMATCH.
4. **A split explained by its ratio:** 50 bought before the ex-date, a 2:1 `SPLIT` known with its ex-date opened, IBKR 100 → `KNOWN`, `splits_applied` `"2/1"`, CLEAN. This is not a mismatch (acceptance 1).
5. **The same split, pre-open in the ambiguous window, IBKR already 100** → `UNEXPLAINED_QTY`, split pending, `protected` 50.
6. **15 through 1:10 with IBKR at 2 (an issuer's round-up)** → `UNEXPLAINED_QTY` by one share, `protected` 1.
7. **The R4-5 fills** (3, 3, 1:2, 4) with IBKR 7 → `KNOWN`.
8. **Orphans:** IBKR 40 in a `con_id` with no Velocity fills → `ORPHAN_POSITION`; −5 → `ORPHAN_POSITION`. Never `KNOWN`; MISMATCH.
9. **Foreign orders:**
   - an open SELL STP with an empty `orderRef` and client 0 on a Velocity position of 100 → `FOREIGN_ORDER`, `a` = 0, `CANCEL_STOP_AT_ZERO`;
   - held 200, expected 100 and a manual stop for 100 → `a` = 100 (Juno's case 7).
10. **A foreign buy and sale of 5 each today in a Velocity `con_id`** → two `FOREIGN_ORDER` execution items; MISMATCH.
11. **An ACKNOWLEDGED Velocity stop** not open, not completed and with no execution → `MISSING_AT_BROKER`; MISMATCH.
12. **Two open orders** with one `orderRef` and distinct `permId`s → `DUPLICATE`; MISMATCH.
13. **In-doubt intents:** an intent `UNKNOWN`, or `SUBMISSION_PENDING`, with everything else `KNOWN` → MISMATCH (`INTENT_IN_DOUBT`).
14. **No tolerance:** held 101, expected 100 → never CLEAN.
15. **Invariant S cases:**
    - stop 90 against 100 → `AMEND_STOP`;
    - no stop → `PLACE_STOP`;
    - two Velocity stops → `FIX_SELLERS`;
    - a TRIM of 30 with the stop at 70 → CLEAN;
    - a full exit in the stop's OCA group → CLEAN;
    - an exit outside it → MISMATCH.
16. **A `permId`-only execution** (a Flex row without `orderReference`) is not booked → `UNEXPLAINED_QTY`, never `KNOWN_QTY_DIFF`.
17. **A fill whose `con_id` differs from its intent's** → `EXPECTED_UNREADABLE`; MISMATCH.
18. **Flex:**
    - nothing needs it → a Flex fake that raises if called is never called;
    - a difference → Flex is called once over [the previous run's session, yesterday];
    - `FlexUnavailable` → `FLEX_UNREADABLE`, with the classes still computed.
19. **A stop filled yesterday while Velocity was down** (held 0, ledger 100, a Flex row with `orderReference` = the stop's id) → back-filled, `KNOWN_QTY_DIFF`, `expected` 0, `EVENTS_TO_BACKFILL`; MISMATCH until S14-P05.
20. **A rename** (one `con_id` named `NASDAQ:FB` in the intents and `NASDAQ:META` in the universe) → `KNOWN`, both names recorded, no problem (ADR-009 rule RN; §11, O-9).
21. **The settle period not passed** → MISMATCH (`SETTLE_NOT_PASSED`), every item `KNOWN`.
22. **R13 lag:**
    - a Velocity TRIM of 40 is in the executions while IBKR's position still shows 100 (ledger 100, so `E1` = 60) → `UNEXPLAINED_QTY` (fail closed), `protected` = `min(100, 60)` = 60, and no sell request;
    - with the whole 100 sold, `E1` = 0, so the same lag reads `ORPHAN_POSITION` (fail closed; O-3).
23. **Determinism:** the same snapshot gives the same record twice; `classify.py` reads no clock (an AST scan).

**Mutants to kill (K4):**
- CLEAN while Invariant S fails, or with `KNOWN_QTY_DIFF` and no back-fill;
- `H` compared with `E0`;
- `ORPHAN_POSITION` given when `E1` > 0;
- `protected` = `H` on `UNEXPLAINED_QTY`;
- a ±1 tolerance;
- foreign executions ignored;
- `INTENT_IN_DOUBT` or the settle check ignored;
- `permId` allowed to explain;
- a REDUCE or sell request on `UNEXPLAINED_QTY`;
- `unmatched` computed from Velocity's own sells;
- a split applied per fill.

**K5. The record and its ledger kind** (`velocity/reconcile/record.py`, `velocity/ledger/log.py`; `test_reconcile_record_s14p03.py`).
- **Tests:**
  - every DATA_CONTRACTS §5 field is present (per security and per item);
  - `check_record` refuses: a CLEAN with a problem or an uncovered non-`KNOWN` class; a class outside the seven; stamps out of order; non-integer quantities; a full account id;
  - the ledger takes the kind and refuses a duplicate id, another mode's record and an account number;
  - a `detail` holding a token comes out redacted;
  - `LinkHalt.reconciled` accepts the in-memory record.
- **Mutants to kill:** a CLEAN with a MISMATCH class passes; a duplicate id is accepted; an unmasked account is accepted.

**K6. The halts** (`velocity/risk/halts.py`, `velocity/ledger/log.py`; extend `test_halts_s12p05.py` and `test_halt_history_s14p09.py`, new `test_reconcile_resolver_s14p03.py`).
- `released_by="reconciliation"` for `RECONCILIATION_MISMATCH` and `UNEXPLAINED_QTY`; `RESOLVERS` and `resolvers_of` (§6.8).
- **Tests:**
  - the operator's release of either trigger is refused, and the reconciliation's is accepted;
  - **acceptance 3:** an accounting-error pending (`worst=None`) resolved by `"reconciliation"` with `real=0` lifts from the next decision session and binds the one in progress;
  - a commission pending resolved by `"reconciliation"` is refused, and an accounting error resolved by `"flex"` is refused;
  - `HALT_RELEASERS == releasers()`, and the `RESOLVERS` assertion is updated.
- **Mutants to kill:** `resolvers_of` dropped (either direction); the operator allowed to release; the releasers copy left out of step.

**K7. The engine bridge** (`velocity/engine/reconcile_halts.py`; `test_reconcile_halts_s14p03.py`).
- **Tests:**
  - **acceptance 2:** a MISMATCH trips one `RECONCILIATION_MISMATCH` (none added by a second MISMATCH while it is open), and `Risk.cancels()` then names the working entry only: the resting stop is never named, and the fake shows no cancel of it;
  - `UNEXPLAINED_QTY` trips once per newly unexplained `con_id`;
  - a CLEAN run releases both kinds by `"reconciliation"`, never a halt set after `as_of`; entries stay held in the session in progress and reopen at the next one;
  - a CLEAN `RECONNECT` record ends `CONNECTION_LOST` through `LinkHalt.reconciled`;
  - `BACKFILL_REFUSED` registers `reconciliation/<id>`; a later run with a clean back-fill over the span resolves it; a later run that fails again, or whose reads do not cover the span, does not;
  - the ledger holds the `reconciliation` line before the `halt_event` lines it caused;
  - a failed append gives `not_recorded`, a trip and no release;
  - a `KNOWN_QTY_DIFF` notice is recorded once and not urgent;
  - requests reach the sink, and in LIVE_READ_ONLY the sink only records them.
- **Mutants to kill:** a release on MISMATCH; a halt set after `as_of` released; a trip on every run; a resolve on a failing run; the urgent flags swapped; the bridge holding a writer.

**K8. Seams** (`test_reconcile_seams_s14p03.py`).
- The import rules of §3.2 hold.
- There is no `.place(`, `.cancel(` or `.amend(` call in `velocity/reconcile/` or `velocity/engine/reconcile_halts.py`.
- There is no `datetime.now`, `time.time` or `date.today` in `velocity/reconcile/`.
- Every new test file is added to the CI job (it runs `tests/velocity` already: check).

**K9. Docs, written with the build** (Rowan writes them; Kai checks the names). The text is in §10.

## 10. Document changes at the build

1. **ARCHITECTURE §2, the row `velocity.reconcile`:**
   - "S14 (S14-P03: `reads`, `keys`, `expected`, `classify`, `invariant`, `record`, `run`; the engine applies it through `velocity.engine.reconcile_halts`) | reads IBKR through `BrokerReader` only and the ledger; books missing fills through `ExecutionBook`; writes `velocity.reconciliation.v1` into the ledger; triggers STARTUP, RECONNECT, DAILY | EX-1, EX-3 | fix a mismatch silently; hold a writer; send, change or cancel any order; trip or release a halt itself".
   - **The dependency line gains:** `engine → reconcile`; `reconcile → broker (reader), ledger, data, risk.sellers`; `execution → reconcile.expected`.
2. **The halt table (§3.2) and `halts.TABLE`:** the `RECONCILIATION_MISMATCH` and `UNEXPLAINED_QTY` rows say "ends only through a CLEAN reconciliation (`released_by`)". The `UNKNOWN_RESULT` row adds "an accounting error: through the reconciliation that books it (§6.8 of the S14-P03 design)".
3. **ADR-018, dated change of 2026-12-10 (S14-P03; PROPOSED):**
   - rule 5 gains four lines: the reconciler reads only, and the engine applies its result; a `KNOWN_QTY_DIFF` is known once back-filled; mismatch halts end only through a CLEAN reconciliation; the record is a ledger line, appended before any halt changes.
   - The accounting-error resolver is added to the context of rule 1, with Finch's S5 rule 2 kept for commissions.
   - Rollback: revert the change and the table rows.
4. **DATA_CONTRACTS:**
   - §5: `reconciliation` moves into the ledger (§3's list of kinds), with §7's shape;
   - `expected` gains "whose ex-date session has opened by `as_of` (`pull_side` `after`)";
   - `reference price for rule P` is null here (risk's CONFIRM records it);
   - each security lists its open and completed order rows (S13-P08's baseline);
   - §1 `corporate_action`: a split's ratio is refused unless it is exact with terms ≤ 1000, and a loader should store `"p/q"` (O-4).
5. **§5.4's row "A quantity change no Velocity execution explains"** names its test (K4 case 3). S14-P08's coverage test reads it.

## 11. Open questions and assumptions

Each item lists its owner and the interim, which always fails closed.

- **O-1 (Juno):** does a `KNOWN_QTY_DIFF` count as `KNOWN` for CLEAN once back-filled?
  - This note reads §5.3's "(after back-filling)" so. Without it, every late fill would cost a session's entries.
  - The stricter reading (any `KNOWN_QTY_DIFF` is a MISMATCH) is a one-line change.
- **O-2 (Juno):** §5.3 names no class for a foreign execution. This note uses `FOREIGN_ORDER` (kind `EXECUTION`), which makes the run a MISMATCH.
- **O-3 (Juno, Remy):** where `ORPHAN_POSITION` ends and `UNEXPLAINED_QTY` begins. Here, `E1` = 0 (Velocity holds no shares in the `con_id`) is an orphan, whatever older intents exist. Both stop entries, and neither is ever sold.
  - One cost: when IBKR's position lags Velocity's own full sale (R13), the run reads `ORPHAN_POSITION`, a false alarm that the next CLEAN run ends (K4 case 22). S14-P04 decides whether an orphan already gone by then still needs the operator's record (as O-11 asks for an unexplained quantity).
- **O-4 (Quinn, Sage):** `CorporateAction.value` is a `Decimal`, which cannot hold 1/3. Until D2's loader stores `"p/q"`, a ratio whose terms exceed 1000 is refused, and its `con_id` is a MISMATCH. Also open: whether IBKR's position shows a split before its ex-date opens (UNVERIFIED, S17).
- **O-5 (Juno, after S17-P07):** a `permId`-only execution (Flex's `ibOrderID`) never explains a quantity, per the task's words. Revisit once S17 shows `ibOrderID` = `permId`.
- **O-6 (Juno):** CLEAN needs the settle period to have passed. This is Rowan's choice, and it costs up to `broker.reconnect_settle_seconds` (120 s, PROPOSED, not yet registered) at start.
  - Interim: `settle_seconds` is a constructor argument, given as 120 from code until the knob is registered (Atlas and Juno's knob-budget decision, ARCHITECTURE §5.2).
- **O-7 (Juno, Kai, S14-P04):** how the operator's confirmation ends an accounting error while IBKR keeps returning contradictory rows, without booking a guess. Interim: the fence stays, and the overdue-pending alert and the runbook name it.
- **O-8 (Juno):** a reconciliation is a baseline "whatever its result" (DATA_CONTRACTS §4).
  - This note keeps that rule: a run whose `H` lagged leads the next read to `UNEXPLAINED`, sized from `held`, which under-protects and never oversells (§6.4).
  - The alternative is "not a baseline while `UNEXPLAINED_QTY`", the read's own rule.
- **O-9 (Atlas):** Rowan's S14-P01 note asked for a task to follow a rename end to end. K4 case 20 covers the reconciler's part; the backlog task is still to add.
- **O-10 (Kai, a P3 finding):** `ExecutionBook._record`'s `by_ids` is last-wins when two intents share `order_id` + `client_id`, where `sellers._index` matches neither. Make it fail closed, using `IntentIndex` or a shared helper, with a test.
- **O-11 (Juno):** a CLEAN run releases an `UNEXPLAINED_QTY` whose difference has gone with no operator record (for example, the operator bought 50 by hand on day 1 and sold them on day 1; day 2 is CLEAN). This note reads §5.3's "cleared only by … or an `operator_confirmation`" as applying while the difference stays. S14-P04's security block lifts on the same evidence ("gone and `held` = `expected`").
- **Assumptions:**
  - **A1:** the engine runs `run()` inside its one loop, with no Velocity send during the reads (INFERRED, ADR-006; S14-P07 tests it).
  - **A2:** Velocity's orders fill only in regular hours (INFERRED from `outsideRth=false`).
  - **A3:** `reqAllOpenOrders` shows orders from TWS, IBKR Mobile and Client Portal (UNVERIFIED, Park 5, S17).
  - **A4:** today's completed orders list manual orders (UNVERIFIED, S17).
  - **A5:** Flex's `orderReference` carries Velocity's `orderRef` (UNVERIFIED, S17-P07).
