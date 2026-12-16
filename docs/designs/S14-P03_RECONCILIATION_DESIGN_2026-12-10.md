# S14-P03 · Reconciliation core: design

- **By:** Rowan (architect), 2026-12-10, cloud cycle. **Status: PROPOSED** until Juno's check. Design only: no code in `velocity/`, no IBKR connection, no order, no secret.
- **Review:** Juno's round 1 (`docs/reviews/S14-P03_JUNO_DESIGN_REVIEW_2026-12-11.md`): PASS WITH FIXES, two P1, six P2, eleven P3. Rowan's fixes: 2026-12-16, one dated change, listed in §12 with the replaced wording. Round 2 (Juno's diff check of the changed sections) is pending. Until it passes, Kai may build K1 and K3 only (her "What may start now"; K3 with P2-3's account stop).
- **Package:** S14-P03, on `main` (the 2026-12-10 note named branch `wip/S14-P03`). Kai builds from §9 once Juno has checked this note. It is money-path code: Opus, `xhigh` (`docs/team/MODEL_POLICY.md`).
- **Closes, once built and reviewed:** S14-P03 tasks 1-7, 9 and 10 and its three acceptance tests. Task 8 (Juno's S12-P05 review P3-5, the resolver of an accounting error) closes only for a contradiction that clears; the case IBKR keeps returning is S14-P04's (§6.8, P2-6).
- **Inputs read** (at `8d8bdd1`):
  - the backlog entries S13-P02 and S14-P01 to S14-P07;
  - ARCHITECTURE §2, §2.2, §3.2, §4.2, §5.1 to §5.4; DATA_CONTRACTS §1, §3, §4 (`fill`, `open_orders_read`) and §5; ADR-018;
  - Remy's note (`docs/research/S13-P02_STOP_PRACTICE_2026-11-20.md` (c) and (d)), Juno's S12-P05 review P3-5, and Finch's scout (`docs/research/V1_SAFETY_CODE_SCOUT_2026-10-12.md`, S5);
  - code: `velocity/broker/{reader,types,flex,link,fake}.py`, `velocity/data/corporate.py`, `velocity/ledger/{log,reads}.py`, `velocity/risk/{halts,sellers}.py`, `velocity/engine/{executions,live_exposure,link_halt}.py` and `velocity/reporting/alerts.py`.
  - for the fixes of 2026-12-16 (at `c9787f5`): Juno's review; ARCHITECTURE §5.1, §5.3 and §5.4 again; DATA_CONTRACTS §3 `halt_event` and §4 `open_orders_read`; `velocity/risk/{halts,sellers,account}.py` (`trip`, `TABLE`, `halt_stamp`, `_match`, `account_mismatch`), `velocity/broker/flex.py` (`ExecutionHistory`, `parse_statement`'s account check), `velocity/engine/executions.py` (`_record`, `_settle`) and `velocity/ledger/reads.py` (`settle_floor`).
- **Lasting choices:** five (§1, items 2, 4, 6, 8 and 8a). They go in as a dated change to ADR-018 rule 5 (§10.3), PROPOSED until Juno's check.
- **Operator question:** none. Everything here is an engineering choice inside the requirements (requirements §8), and no risk number for real money changes.

## 1. Summary

1. **`velocity.reconcile` reads and classifies. It never sends anything.** It reads IBKR only through a `BrokerReader`, and its constructor refuses any object that has `place`, `cancel` or `amend`. It reads the ledger, and Flex for earlier days, and it books missing fills through S13-P10's `ExecutionBook`, the one owner of fill bookkeeping.
2. **The engine applies the result, as `LinkHalt` does today.** A new `velocity.engine.reconcile_halts` trips and releases halts in risk's book, registers and resolves accounting errors, and passes action requests to the executor. A request is a hint only: the executor re-reads for itself (its own `open_orders_read`) and sends through `risk.confirm` and `velocity.broker`.
3. **`expected` uses exact arithmetic.** Velocity's booked fills (the newest row of each `exec_id_base`) are carried through each `SPLIT` known at `as_of` whose ex-date session has opened, in time order. At each ex-date the running total is multiplied by the split's ratio as an exact `Fraction` and rounded down once.
4. **Classes, decided per `con_id` against `expected` after the back-fill.** Nothing is ever rounded, and nothing has a tolerance:
   - `held` = `expected` → `KNOWN`, or `KNOWN_QTY_DIFF` when the back-fill changed `expected`;
   - `held` ≠ `expected` with no Velocity shares → `ORPHAN_POSITION`;
   - any other difference → `UNEXPLAINED_QTY`.
   - **One matcher** (`velocity/broker/keys.py`, §6.1) decides for the reconciler, for risk's `sellers` and for `ExecutionBook`: `orderRef`, then the recorded `order_id` + `client_id`. Every key present must agree, and the matched intent's `con_id` and side must be the order's. A non-empty `orderRef` that names no intent never falls through to the ids. A `permId` only identifies an in-flight intent or a `DUPLICATE`: it never matches an open order and never explains a quantity.
5. **Remy's formula (Park 12 a) sizes the stop the reconciliation checks:** `(a) = max(0, min(protected − TRIM, held − TRIM − unmatched))`, where `protected` is `min(held, expected)` while an `UNEXPLAINED_QTY` is open. Invariant S is checked on **every** `con_id` the run sees, flat or short ones too: there `a` is 0, and Velocity's open sells plus `unmatched` may not exceed `max(held, 0)` (P1-1).
6. **A run is CLEAN only when all of these hold:** the reads were complete; every item is `KNOWN` once the back-fill is done (a `KNOWN_QTY_DIFF` counts as known then, under O-1's four conditions); no problem was found; the settle period has passed; Invariant S holds on every `con_id`; and no Velocity intent is `UNKNOWN`, `ERROR` or `SUBMISSION_PENDING`. Anything else is a MISMATCH, which lists its classes and its problems.
7. **A MISMATCH trips `RECONCILIATION_MISMATCH`** (CANCEL_PENDING_ENTRIES). The existing cancel path then cancels entry orders only, never a stop. Each `con_id` that newly shows `UNEXPLAINED_QTY` also trips `UNEXPLAINED_QTY` (urgent). A request that only lowers Velocity's sells (cancel a stop at `a` = 0, amend it down, cancel an extra Velocity sell) is made whatever the class (P1-1).
8. **Halts release only through a CLEAN reconciliation.** The halt table gets `released_by="reconciliation"` for both triggers above, as `CONNECTION_LOST` already has.
   - 8a. **An anomaly needs the operator's record** (ADR-018 rule 5; P1-2). A CLEAN run releases a halt only when no run since the halt was set listed `ORPHAN_POSITION`, `FOREIGN_ORDER` or `UNEXPLAINED_QTY`, unless an `operator_confirmation` (S14-P04) covers it or, for an `UNEXPLAINED_QTY`, a split now in the data explains it. An anomaly that disappears on its own still waits for the operator.
9. **The accounting error now has a resolver (P3-5).** When IBKR's execution rows contradict each other, the bookkeeping refuses them, and the engine registers a pending result with no bounded worst case, **keyed by the contradiction** (its `exec_id_base`s), so a repeat adds nothing. It ends only through `"reconciliation"`: a later run whose back-fill books every execution in the contradiction's sessions once. That run lifts the fence from the next decision session. A contradiction IBKR keeps returning ends through the same resolver once the operator's confirmation says which row counts: an S14-P04 task (§6.8, P2-6). A commission is still resolved only by `commissionReport` or `flex` (Finch's S5 rule 2, unchanged).
10. **The record goes into the ledger.** The whole `velocity.reconciliation.v1` record is one fsynced ledger line: atomic, hash-chained, never overwritten, and in order with the intents and fills it classifies. It is appended before any halt this run trips or releases (the back-fill's own commission pending results, which `ExecutionBook` registers and resolves as it does today, come before it). It carries what S13-P08's read needs to use the reconciliation as its baseline, and is a baseline only when its reads were complete (P2-5).

## 2. What exists today

All PROVEN by reading the code at `8d8bdd1`, unless labelled otherwise.

- **Nothing in Velocity computes `expected` yet,** and `velocity/reconcile/` does not exist. The ledger has no `reconciliation` kind and no `operator_confirmation` kind (`REQUIRED` in `velocity/ledger/log.py`).
- **The reader** (`velocity/broker/reader.py`) gives `account`, `positions`, `open_orders` (all clients), `completed_orders` and `executions(since)` (today only, `OutsideApiWindow` before today's start). Its records:
  - `BrokerOrder.side` is IBKR's text (`BUY`, `SELL` …); `Execution.side` is `BOT` or `SLD`;
  - `BrokerOrder` has no `completedTime` and no `ocaGroup` yet (K3 adds `oca_group`, P3-7);
  - an empty list carries no read time, so the caller stamps its own (as `LiveExposure` does).
- **Flex rows** (`velocity/broker/flex.py`) carry `orderReference` as `order_ref` and `ibOrderID` as `perm_id`, with `order_id` = `client_id` = 0. That `ibOrderID` is the API's `permId` is UNVERIFIED until S17-P07.
- **`ExecutionBook.ingest`** (`velocity/engine/executions.py`):
  - it checks every row before changing anything, and raises `BrokerDataError` when the rows contradict each other (the same id with another security, side or quantity; rows of one base that differ);
  - it raises `ExecutionsRefused` for the other failures;
  - it appends a `fill` only for an execution whose `orderRef`, or whose non-zero `order_id` + `client_id`, names an intent. A foreign execution is "left to reconciliation (S14)".
  - Its key index is last-wins when two intents share `order_id` + `client_id` (§11, O-10).
- **`velocity.risk.sellers`** has `_index` and `_match` (`orderRef`, then `order_id` + `client_id`; an amend resolves to its stop; a key two intents share matches neither), `working_orders`, `stop_quantity` (Park 12 a) and `read_stop_inputs`.
  - `_match` (`sellers.py:61-70`) has no `permId`, no conflict check and no `con_id` or side check, and a non-empty `orderRef` that names no intent falls through to the ids (Juno's P2-1).
  - `stop_quantity` raises on a negative `held_used`.
- **`ExecutionHistory.account_id` is optional** (`flex.py:168`): without it, a statement of another account is accepted (Juno's P2-3).
- **`RECONCILIATION_MISMATCH` is not urgent** in the halt table (`halts.py:237`); `UNEXPLAINED_QTY` is.
- **`halt_stamp`** lives in `velocity.risk.halts` (`halts.py:122`).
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
| `velocity/data/corporate.py` (add) | `split_ratio(terms: str) -> Fraction` (exact `"p/q"` only, P3-1); `shares_through_splits(moves, splits, as_of)`: the exact share arithmetic (§6.2). Data layer, so the executor's read builder (S13-P08) can use it too | yes |
| `velocity/broker/keys.py` (new) | **the one matcher** (P2-1): `IntentKeys` (intents by `orderRef` and by `order_id` + `client_id`, an amend resolved to its stop, a shared key matching nothing; `permId`s for identification only) and `match(...)`, with the conflict and the `con_id`/side checks (§6.1). Imports `velocity.broker.types` only. Used by `velocity.reconcile`, `velocity.risk.sellers` (its `_index`, `_match` and `_read_match` call it) and `velocity.engine.executions` (`ExecutionBook._record`, P3-9) | yes |
| `velocity/reconcile/__init__.py` | the public names only | n/a |
| `velocity/reconcile/types.py` | the enums and frozen records of §4 | yes |
| `velocity/reconcile/expected.py` | ledger fills to `Move`s (newest row per base, con_id checks), then `expected` per `con_id` | yes |
| `velocity/reconcile/reads.py` | `read_broker(...)`: the five reads in order, stamped, link and freshness checks, the account stop (P2-3), one retry on a torn read (§5 step 2) | no (calls the reader) |
| `velocity/reconcile/classify.py` | `classify(snapshot) -> Outcome`: items, per-security views, problems, requests, result (§6.3 to §6.6). No clock and no I/O | yes |
| `velocity/reconcile/invariant.py` | protected, (a) and the Invariant S check for one `con_id`, flat or not (§6.4), over the matcher's verdicts and `sellers.stop_quantity` | yes |
| `velocity/reconcile/record.py` | `to_record(...)`, `check_record(...)`, `is_baseline(record)` (P2-5) and the ledger kind's fields (§7); its own copy of `halt_stamp`, kept equal to `risk.halts.halt_stamp` by a test (P3-3) | yes |
| `velocity/reconcile/run.py` | `Reconciler.run(trigger)`: ledger snapshot, reads, back-fill, Flex if needed (with the id guard, P2-2), classify, append the record (§5) | no |
| `velocity/engine/reconcile_halts.py` | `ReconcileHalts.applied(record)`: trips and releases (with P1-2's span rule), the accounting error, alerts, requests to the executor; `failed(why)` (§6.7, §6.8) | no |
| `velocity/engine/executions.py` (change) | `_record` books through the one matcher (P3-9); a contradiction raises `RowsContradict(BrokerDataError)` naming its `exec_id_base`s (P2-6) | no |

### 3.2 Dependency rules

PROPOSED; an import-scan test pins them. Two lists, because the transitive closure cannot be kept clean (P3-3, PROVEN by Juno: importing the allowed set loads `velocity.engine.fills`, `velocity.engine.costs`, `velocity.orchestrator` and `velocity.orchestrator.types` through `sellers` and `ledger.log`).

- **Direct imports `velocity.reconcile` may make** (pinned by an AST scan of its own files):
  - `velocity.broker.reader`, `velocity.broker.types` and `velocity.broker.keys` (the Protocol, the records, the one matcher);
  - `velocity.broker.link` (`LinkStatus` and `LinkState` only) and `velocity.broker.flex` (exception types only);
  - `velocity.ledger.log` (constants) and `velocity.data.corporate` / `velocity.data.calendar`;
  - `velocity.risk.sellers` (`stop_quantity` only) and `velocity.reporting.redact`.
- **Never in its transitive closure** (pinned by importing `velocity.reconcile` in a fresh interpreter and reading `sys.modules`): `velocity.broker.{writer,ibkr,gateway,wiring,fake}`, `velocity.risk.{engine,halts,approval}` and `velocity.engine.executions`.
  - So `reconcile` cannot call `halt_stamp` from `risk.halts`: `record.py` keeps its own copy, and a test keeps the two equal (P3-3).
  - The allow-list check is risk's (`velocity.risk.account.account_mismatch`); the engine injects it as a callable (P2-3).
- **The engine coordinates:** `engine.reconcile_halts → {reconcile, risk}`.
- **The executor's read builder (S13-P08) may import** `velocity.data.corporate`, `velocity.broker.keys` and `velocity.reconcile.expected` (pure, read-only).

```mermaid
flowchart TD
  L0[ledger snapshot L0] --> A[read the account first]
  A -->|other kind, or not on the allow-list| STOP[problem ACCOUNT_*: no other read, no back-fill, no Flex]
  A --> R[read_broker: open orders, positions, completed, executions]
  R -->|failed / torn twice| P[problem: READ_*, reads_complete false]
  R --> B1[backfill today's executions: ExecutionBook.ingest]
  B1 --> E1[expected per con_id from L1a]
  E1 -->|difference, old intent not open or under-booked, or open accounting error| G[Flex executions, after covered_through..yesterday]
  G -->|a new exec id agrees with a booked fill| FX[problem FLEX_ID_MISMATCH: nothing booked]
  G --> B2[backfill Flex rows] --> L1[ledger snapshot L1]
  E1 -->|nothing needs Flex| L1
  FX --> L1
  STOP --> C
  L1 --> C[classify: one matcher, expected E0/E1, classes, Invariant S on every con_id, problems, requests]
  P --> C
  C --> REC[append velocity.reconciliation.v1 to the ledger, fsynced]
  REC -->|append or apply fails| FAIL[engine: failed, trips RECONCILIATION_MISMATCH and STALE_INPUT, releases nothing]
  REC --> H[engine.reconcile_halts: trip / release by the span rule, accounting error, alerts]
  REC --> LH[LinkHalt.reconciled: CONNECTION_LOST]
  H --> X[requests to the executor: re-read, risk.confirm, velocity.broker]
```

## 4. Types and interfaces

PROPOSED. These are signatures for Kai, not code to copy.

```python
class Trigger(str, Enum): STARTUP = "STARTUP"; RECONNECT = "RECONNECT"; DAILY = "DAILY"
class ItemClass(str, Enum): KNOWN; KNOWN_QTY_DIFF; UNEXPLAINED_QTY; ORPHAN_POSITION; FOREIGN_ORDER; DUPLICATE; MISSING_AT_BROKER
class ItemKind(str, Enum): POSITION; OPEN_ORDER; COMPLETED_ORDER; EXECUTION; INTENT   # COMPLETED_ORDER: P2-4
class MatchKey(str, Enum): ORDER_REF; ORDER_ID_CLIENT_ID; PERM_ID   # PERM_ID identifies only (§6.1), never matches
class Result(str, Enum): CLEAN; MISMATCH
class RequestKind(str, Enum): AMEND_STOP; CANCEL_STOP_AT_ZERO; PLACE_STOP; FIX_SELLERS; CANCEL_DUPLICATE; REDUCE_EXCESS  # last two: S14-P05, S14-P06

@dataclass(frozen=True) class Split:   security_id: str; ex_date: date; ratio: Fraction; known_at: datetime
@dataclass(frozen=True) class Move:    exec_id_base: str; executed_at: datetime; session: date; shares: int   # + buy, - sell
@dataclass(frozen=True) class Match:   intent_id: str; key: MatchKey            # an amend is resolved to its stop
@dataclass(frozen=True) class Problem: code: str; con_id: int | None; detail: str;   # detail passes redact
                                       refs: tuple[str, ...] = (); sessions: tuple[date, ...] = ()
                                       # refs: the exec_id_bases of BACKFILL_REFUSED / FLEX_ID_MISMATCH (P2-6)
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
                                              reads_complete: bool; covered_through: date | None;   # P2-5, P2-2
                                              ... (§7); result: Result

@dataclass(frozen=True) class SplitRow: security_id: str; ex_date: date; terms: str | None; known_at: datetime
                                        # terms: exact "p/q" (new shares / old shares); None (a decimal-only row) is refused (P3-1)
class SplitSource(Protocol):
    def splits(self, security_ids: Collection[str], as_of: datetime) -> list[SplitRow]: ...   # empty until D2's loader
class Backfill(Protocol):
    def __call__(self, executions: Sequence[Execution]) -> None: ...   # ExecutionBook.ingest, the one bookkeeping owner
class History(Protocol):   # velocity.broker.flex.ExecutionHistory
    account_id: Callable[[], str] | None   # must be set: the Reconciler refuses a History without it (P2-3)
    def executions(self, start: date, end: date) -> list[Execution]: ...
class FoundSplits(Protocol):  # rule P's f, not yet in the data (S13-P09 records it); default: none
    def __call__(self, con_id: int) -> Fraction | None: ...
AccountCheck = Callable[[AccountSnapshot], str | None]   # risk.account.account_mismatch, wired by the engine (P2-3)

class Reconciler:
    def __init__(self, *, mode: str, reader: BrokerReader, ledger: Ledger, link: Callable[[], LinkStatus],
                 now: Callable[[], datetime], session_start: Callable[[], datetime], calendar: MarketCalendar,
                 splits: SplitSource, backfill: Backfill, history: History | None, securities: Mapping[int, str],
                 settle_seconds: int, account_check: AccountCheck,
                 pending_keys: Callable[[], frozenset[str]],          # open accounting-error keys (§6.8)
                 found_splits: FoundSplits = lambda c: None) -> None:
        # TypeError if `reader` has place, cancel or amend; ValueError outside PAPER, LIVE_READ_ONLY and LIVE,
        # and ValueError for a `history` whose account_id is None (P2-3)
    def run(self, trigger: Trigger) -> Reconciliation:
        # never raises for a broker, Flex or back-fill failure that §5 lists: it is recorded as a MISMATCH with its
        # problem. Raises ReconciliationNotRecorded (carrying the built record, if any) when the ledger append failed.
        # Any other exception (LedgerRefused or LedgerCorrupt from the back-fill's `_record`, a bug in classify) is
        # not caught here: it propagates, and the engine treats it as a failed run (P3-4, §6.7).

@dataclass
class ReconcileHalts:                                        # velocity/engine/reconcile_halts.py
    risk: Risk; alerts: AlertSink; requests: Callable[[Request], None]; ledger: LedgerReader; calendar: MarketCalendar
    def applied(self, rec: Reconciliation, *, at: datetime) -> Applied   # (tripped, released, pending, resolved, alerts,
                                                                         #  requests); trips are made at rec.as_of (P1-2)
    def failed(self, why: str, *, at: datetime) -> tuple[Halt, ...]   # trips RECONCILIATION_MISMATCH and STALE_INPUT
```

## 5. The run, step by step

0. **Preconditions.**
   - The engine's one loop calls `run()` and sends nothing until it returns (A1, INFERRED from ADR-006; S14-P07 pins it with a test).
   - Every time comes from `now()` (`RealClock.wall`); `classify` reads no clock at all.
1. **Ledger snapshot L0:** the `order_intent`, `order_event`, `fill` and `decision` records (`decision` for TRIM vs EXIT), the newest `reconciliation` (and the newest `covered_through` any recorded run set, P2-2), and the newest `open_orders_read` per `con_id`.
   - It is taken before any broker read. Because Velocity writes every intent before sending it, every Velocity order IBKR can show is already in L0 (§5.1 rule 1 with A1; INFERRED).
2. **Broker reads** (`reconcile/reads.py`).
   - **The link:** it must be `CONNECTED` (`sendable`), with `fresh_read_at` set. Otherwise the problem is `LINK_NOT_CONNECTED` and nothing is read.
   - **The order of reads:** account, then open orders, then positions, then completed orders, then `executions(session_start())`. The last four are Park 9's order, as P1-4 fixed it: a fill between two reads is then counted as still open or as not yet held.
   - **Stamps:** before each request, `t_i = now()`. Every record must be stamped at or after its `t_i`, and at most `READ_MAX_AGE` (2 minutes) before the end, as `LiveExposure._fresh` checks. The link must be `CONNECTED` after the reads, with the same `epoch`. Otherwise the problem is `READ_STALE` or `LINK_EVENT_DURING_READ`.
   - **`as_of` is `t_account`,** the earliest stamp: the strictest time for every freshness test.
   - **The account stops the run when it is the wrong one** (P2-3). Only its masked id and `kind` are kept.
     - A kind that does not match the mode is the problem `ACCOUNT_KIND`.
     - An account the injected `account_check` refuses (risk's `account_mismatch`: the allow-list, ARCHITECTURE §2.1) is the problem `ACCOUNT_NOT_ALLOWED`, with risk's reason redacted.
     - Either way the run stops at once: no other read, no back-fill (`ExecutionBook.ingest` is never called, so no other account's execution reaches the halts' money) and no Flex. It records a MISMATCH with no items and `reads_complete` false.
   - **`reads_complete`** is true only when the link was `CONNECTED` before and after with one `epoch`, the account passed both checks, and all five reads returned, fresh and not torn (P2-5). Every problem of this step makes it false.
   - **A torn read:** an execution timed at or after `t_orders − CLOCK_ALLOWANCE` means a fill came during the reads. All five are read again, once; a second torn read is the problem `READS_TORN`.
     - Velocity's own orders fill only in regular hours, so a pre-open STARTUP run or an after-close DAILY run cannot be torn by them (A2, INFERRED).
     - `CLOCK_ALLOWANCE` is S13-P07's planned constant, not built yet. Until it exists, `reconcile/reads.py` sets it to 5 s. It is a safety bound, not a knob: a larger value only refuses more. S17 measures the real offset.
   - **A reader that raises** (`ConnectionError`, `BrokerDataError`, `OutsideApiWindow`) gives the problem `READ_FAILED`, with its text redacted. The run then records a MISMATCH with no items, and never raises.
3. **Back-fill today's executions:** `backfill(executions)`, the injected `ExecutionBook.ingest`.
   - `RowsContradict` (a `BrokerDataError`: the rows contradict each other) gives the problem `BACKFILL_REFUSED`, with the `exec_id_base`s involved in `refs` and their sessions in `sessions`. It is an accounting error (§6.8).
   - `ExecutionsRefused` gives `BACKFILL_INCOMPLETE`: those failures already have their own fence (`STALE_INPUT`, or a pending result), so they register no accounting error.
4. **Flex, read only when needed** (narrowed by P2-2). From snapshot L1a, compute `expected` per `con_id` (§6.2). Flex is needed when any of these holds:
   - (i) some `con_id` has `held` ≠ `expected`;
   - (ii) a Velocity intent sent before today's session, not terminal in L1a, that IBKR does not show open now (unless today's completed orders show it with an IBKR `filled` equal to its booked fills), or that IBKR shows open with a `filled` above its booked fills. A resting GTC stop seen open with nothing missing does not need Flex, so a stop resting for weeks no longer makes every run read Flex;
   - (iii) an accounting error from a reconciliation is still pending (`pending_keys`, §6.8).

   **The range** runs `from` → `to`; `to` is the session before today.
   - `from` is the session after the newest recorded `covered_through` (with none, the session of the ledger's first `order_intent`), or earlier when (iii)'s contradicting rows lie earlier (their `sessions`, read from the newest recorded problem with that key).
   - **`covered_through`** is a watermark in each record (P2-2). A run sets it to the newest session whose close is at or before its `as_of` when four things hold: its reads were complete; its back-fill raised nothing; Flex was either not needed or read over `from` → `to` with nothing refused; and no `FLEX_ID_MISMATCH` arose. Otherwise it carries the previous value forward (null when there is none). So a failed run never moves it, and a later run reads every day since the last complete back-fill: no day is skipped.
     - A complete run that needed no Flex counts as covering the earlier days too: nothing it could see was missing. A missed Velocity execution shows as `held` ≠ `expected` or as (ii) (INFERRED). This is what lets Flex stay unread when nothing needs it.
   - When `from` ≤ `to`, Velocity calls `history.executions(from, to)`, checks the rows (next bullet), then `backfill(rows)`, then takes snapshot L1.
   - **The id guard** (until S17-P07 shows that Flex's `ibExecID` equals the API's `execId`). The rows are refused as a whole, with nothing booked and the problem `FLEX_ID_MISMATCH` (`refs` naming both ids' bases), when a Flex row whose `exec_id_base` is not booked agrees with a booked fill on five things: its `perm_id` or `orderRef`, its `con_id`, its side, its quantity, and its time within `CLOCK_ALLOWANCE`. Otherwise one execution under two ids would become a second `fill` in an append-only ledger. Flex's time zone is UNVERIFIED too (`flex.py`), and S17-P07 checks both.
   - `FlexUnavailable`, `OutsideStatement`, or a `BrokerDataError` from the statement (another account's statement included: `parse_statement` compares the account, P2-3), is the problem `FLEX_UNREADABLE`. A `RowsContradict` from the back-fill is `BACKFILL_REFUSED`.
   - When nothing needs Flex, Flex is never called, so a missing Flex token blocks nothing.
5. **Match:** build `IntentKeys` from L1 (§6.1), then match every open order, completed order, today's execution and Flex row read, and identify every in-flight intent.
6. **Expected:** `E0` from L0 and `E1` from L1, per `con_id` (§6.2).
7. **Classify, then size and check each position** (§6.3, §6.4).
8. **Result and requests** (§6.5, §6.6).
9. **Record:** `to_record`, then `check_record`, then `ledger.append("reconciliation", record)` (one fsynced line). A failed append raises `ReconciliationNotRecorded`. The engine then calls `ReconcileHalts.failed` (§6.7), which trips `RECONCILIATION_MISMATCH` and `STALE_INPUT` and releases nothing.
10. **The engine applies it** (`ReconcileHalts.applied`, §6.7, §6.8), and passes the same in-memory record to `LinkHalt.reconciled`.
    - **Any other exception from `run()`** (`LedgerRefused` or `LedgerCorrupt` from the back-fill's `_record`, a bug in `classify`) reaches the engine, which handles it as a failed run (`failed`) (P3-4).
    - **When `applied()` fails part way,** the trips already made stay, and nothing more is released. `applied`'s order makes that so (§6.7): the lowering requests first, then every trip, then the accounting error and the alerts, then the releases, then the raising requests. A release already written stands, since each one met the rule on its own. The engine then calls `failed`, and the run's raising requests never reach the executor (P3-4).

## 6. Exact rules

### 6.1 Match keys

PROPOSED, from §5.1 rule 4 and the S14-P03 task. Revised by P2-1 and P3-9: **one matcher** decides for every reader, in `velocity/broker/keys.py`. Before, the reconciler had its own `IntentIndex` while Invariant S used `sellers._match`, and the two could disagree within one run.

- **Who uses it:**
  - `classify` and `invariant` here;
  - `risk.sellers` (`working_orders`, `matched_intents` and `read_stop_inputs`, so S13-P07's send-time check and S13-P08's read);
  - `ExecutionBook._record`.
  So a send never treats as Velocity's an order the reconciler calls foreign. S13-P08 gets a task for it (§8).
- **The index** (`IntentKeys`), built from the ledger's intents:
  - `by_ref` maps `intent_id` to its intent. An amend resolves to the stop it `amends`, since IBKR keeps the stop's `orderRef`.
  - `by_ids` maps (`order_id`, `client_id`), both whole numbers, `order_id` > 0 and `client_id` ≠ 0, to an intent, with an amend resolved to its stop. So a stop and its amends, which share the pair by design, map to the stop (P3-9: `_record`'s last-wins dict booked a stop's fills to its newest amend). A pair two different targets share maps to None: it matches neither (as `sellers._index` does).
  - `by_perm` maps the `perm_id` of every `order_event` and `fill` under a Velocity intent (an amend resolved to its stop). A `permId` two targets share maps to None.
- **`match(order_ref, order_id, client_id, con_id, side)`**, for an open order, a completed order, an API execution or a Flex row:
  1. A non-empty `orderRef` names X in `by_ref`, or nothing. **When it names nothing, the order is unmatched**, and the ids are not tried. This covers an `orderRef` of another mode's namespace (`velpaper` in a LIVE ledger) or of a hand-typed order.
  2. The ids (when `order_id` > 0 and `client_id` ≠ 0: a Flex row's 0, 0 never matches) name Y, or nothing.
  3. **Every key present must agree:** X and Y both found and different is `KEY_CONFLICT`, unmatched.
  4. The result is X, else Y. Its `con_id` and side must be the order's (`BUY`/`BOT` against a BUY intent, `SELL`/`SLD` against a SELL one; any other side matches nothing). Otherwise it is `INTENT_MISMATCH`, unmatched.
  - An unmatched order is foreign, and never touched. Its open sell quantity counts in `unmatched` (§5.2's "a sell order Velocity cannot match" covers Velocity's own lost order too).
- **`permId` identifies; it never matches** (P2-1, O-5).
  - `identify(perm_id)` gives the intent a `permId` names, for two uses: to find an in-flight intent (so it is not `MISSING_AT_BROKER`; S14-P05 acts on it), and to see a `DUPLICATE`.
  - An open order known only by its `permId` is `FOREIGN_ORDER`, as §5.3 defines it ("an open order with no Velocity `orderRef` and no recorded `order_id` + `client_id`"), with the intent it probably is named in its `detail`.
- **What explains a quantity.** Only an execution `match` accepts explains one (the S14-P03 task; ADR-018 rule 5). `ExecutionBook._record` books through the same `match`, so this falls out of `E1` itself. A `permId`-only execution is never booked: Flex's `ibOrderID` = `permId` is UNVERIFIED (§11, O-5).
- **`sellers` changes with it** (S13-P07's built code; money path). An unknown `orderRef`, a conflict and a `con_id` or side mismatch now make an order unmatched there too, so it is subtracted. Each of these only lowers what Velocity sells: it may under-protect, and it never oversells. S13-P07's tests stay as they are, unless one relied on the fall-through; Kai lists any he changes, with the reason.

### 6.2 `expected`

Exact arithmetic. PROPOSED, from §5.2 (Remy's CHANGE B, Juno's R4-5).

- **Moves:** take L1's `fill` records for the `con_id`, keeping the newest row per `exec_id_base` (`LiveExposure._counted_fills`, made public or shared).
  - Each becomes a `Move`: shares +q for a BUY and −q for a SELL, at `executed_at`, with `session` = its New York date.
  - A fill whose `con_id` differs from its intent's is the problem `EXPECTED_UNREADABLE` for both `con_id`s.
- **Splits:** the `SPLIT` actions of the security's names with `known_at` ≤ `as_of` and `pull_side(as_of, ex_date) == "after"`, meaning the ex-date session has opened by `as_of`.
  - A split known but not yet open (`before` or `ambiguous`) is listed in `splits_pending` and **not applied**.
  - In the ambiguous window, IBKR's position may show either count (UNVERIFIED, S17), and a count of either kind that differs is `UNEXPLAINED_QTY` until the ex-date opens. That fails closed: one false alarm. The next CLEAN run, which applies the split, releases it by P1-2's one exception (§6.7: a split now in the data explains it). Accepting either count was rejected: an operator's purchase plus the unprocessed split could pass as Velocity's shares and be put under Velocity's stop (M1).
- **`split_ratio(terms)`** takes only exact integer terms (P3-1). `SplitSource` gives each split as the text `"p/q"` (new shares per old share; DATA_CONTRACTS §4 already writes `f` so, R4-7), and `split_ratio` returns `Fraction(p, q)`, with `p` and `q` positive integers.
  - A row with no exact terms (a decimal-only value) is refused (`SplitRatioRefused`), and so is any other text. The refusal is `EXPECTED_UNREADABLE` (§11, O-4).
  - **Why no decimal is accepted.** Round 1 accepted a `Decimal` whose lowest terms were at most 1000. Juno showed that bound misses short truncations: `0.333` (333/1000) and `0.33` (33/100) pass, and 30 shares through `0.333` give 9 (Quinn's case). Every 1:k reverse split with k = 3, 6, 7, 12 or 15 is a repeating decimal. The split source is empty today, so nothing is lost by requiring `"p/q"` now.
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

**The run's `con_id`s** (P1-1, P3-2): every `con_id` that IBKR's positions, open orders (every client), today's completed orders, today's executions or the Flex rows read name, and every `con_id` with `E0` ≠ 0 or `E1` ≠ 0. Each gets the Invariant S check of §6.4, whatever its position row says.

**Positions.** For each of them: `H` = IBKR's quantity (0 when absent, and it may be negative). `E0` and `E1` are from §6.2, either may be None, and `E1` is always ≥ 0.

| Condition, in order | Class | `protected` | Notes |
|---|---|---|---|
| `E1` is None | `UNEXPLAINED_QTY` | None | with the problem `EXPECTED_UNREADABLE`; only requests that cut Velocity's sells to fit `max(H, 0)` (§6.6); a stop within `H` is left as it is |
| `H` = `E1` = `E0` = 0 | no position item | n/a | flat, and flat before the back-fill too. Invariant S (i)'s zero case and (iii) still run (§6.4) |
| `H` = `E1` = 0 ≠ `E0` | `KNOWN_QTY_DIFF` | 0 | the back-fill took the position to 0 (K4 case 19: a stop that filled while Velocity was down). Round 1's row "`H` = `E1` = 0 → no position item" hid this case (P3-2) |
| `H` = `E1` ≠ 0 and `E1` = `E0` | `KNOWN` | `H` | |
| `H` = `E1` ≠ 0 and `E1` ≠ `E0` | `KNOWN_QTY_DIFF` | `H` | `explained_by` = the `exec_id`s of the fills in L1 that are not in L0 for this `con_id`; Telegram (not urgent) |
| `H` ≠ `E1` and `E1` = 0 | `ORPHAN_POSITION` | 0 | Velocity holds no shares here; this includes `H` < 0 (a short: SC-1). S14-P04 builds the handling |
| `H` ≠ `E1`, `E1` > 0 | `UNEXPLAINED_QTY` | `min(max(H, 0), E1)` | never adopted, REDUCEd or sold; this includes `H` = 0 (a fall nothing explains) |

- **`protected` is capped further** at `floor(E1 × f)` when `found_splits(con_id)` gives `f` < 1. That is a reverse split rule P found that is not yet in the data. S13-P09 records `f`; until then it is None.
- **The comparison is with `E1`, never `E0`.** `E0` only tells `KNOWN` from `KNOWN_QTY_DIFF`. Comparing with `E0` would call a ledger catching up "known" while IBKR disagrees with the completed ledger.

**Open orders, every client** (one matcher, §6.1).
- No match, a `KEY_CONFLICT`, an `INTENT_MISMATCH`, or a `permId` alone → `FOREIGN_ORDER`. Its open sell quantity counts in `unmatched`. Its handling is S14-P04's.
- Two or more orders, open or completed, with distinct `permId`s for one intent → `DUPLICATE`, each of them. The handling is S14-P05's.
- A match to an intent the ledger shows terminal → `KNOWN`, plus the problem `TERMINAL_INTENT_OPEN` (§5.1: a broker fact for a terminal intent is `ERROR`; S14-P05).
- A match to an intent whose latest state is still `ORDER_INTENT` → `KNOWN`, plus the problem `WRITE_AHEAD_BROKEN`: §5.1 rule 1 writes `SUBMISSION_PENDING` before any send, so IBKR cannot show such an order unless a ledger line was lost (P3-2).
- Otherwise `KNOWN`.

**Today's completed orders, every client** (P2-4 a). Whether `reqExecutions` returns other clients' executions is UNVERIFIED (DATA_CONTRACTS §4), so a foreign order that filled and left the open list may show only here (A4).
- Matched (§6.1), or identified by `permId` as a Velocity intent → no item of its own. It serves the in-flight rules below and `DUPLICATE`.
- Not matched and not identified → `FOREIGN_ORDER`, item kind `COMPLETED_ORDER`, **whether it filled or not** (§11, O-14). For example, the operator buys 50 shares in TWS and sells them before the DAILY run. The position is back to `expected`, but someone other than Velocity acted in the dedicated account (ADR-018 rule 5).

**Executions: today's from the API, and the Flex rows read** (O-2).
- Matched and in L1 as a `fill` → `KNOWN`.
- Matched only by `permId`, or matched but not booked → `UNEXPLAINED_QTY`, item kind `EXECUTION`.
- No match → `FOREIGN_ORDER`, item kind `EXECUTION`. §5.3 names no class for an execution of an order Velocity did not make, so this is Rowan's reading (INFERRED; §11, O-2). Flex's unmatched rows count too: they are foreign trades on a day no run saw.

**Fills on intents that should have none** (P2-4 b; §5.1's "a terminal state | a broker fill or status for it | `ERROR`"). `ExecutionBook._record` books by key alone, whatever the intent's state, so the ledger can hold such a fill. Two problems, each with the intent and the `exec_id`s in its `detail`:
- **`TERMINAL_INTENT_FILL`:** a booked fill of an intent that was `REJECTED`, `EXPIRED` or `ABANDONED` (it never worked, or was proven absent). Also a booked fill of an intent `CANCELLED` whose `executed_at` is after the cancel's IBKR time (`broker_time`) by more than `CLOCK_ALLOWANCE`. A fill at or before that time is §5.4's late fill after a cancel, a `KNOWN_QTY_DIFF`.
- **`OVER_FILL`:** an intent's booked fills (the newest row per base) above the largest quantity it was sent or amended to.
- **How long they last.** Both stay while the fill stays, which is for good in an append-only ledger. They end only when the intent's `ERROR` and its resolution are recorded (S14-P05), with an `operator_confirmation` naming the intent (S14-P04), or, for an `OVER_FILL`, the REDUCE of the explained excess (S14-P06). Until then every run is a MISMATCH, and the problem's text names that way out.

**Velocity intents in flight.** These are intents whose latest state is `SUBMISSION_PENDING`, `SUBMITTED`, `ACKNOWLEDGED`, `PARTIALLY_FILLED`, `CANCEL_PENDING`, `UNKNOWN` or `ERROR`.
- Not seen open, not in today's completed orders and with no execution (API or Flex) → `MISSING_AT_BROKER`. S14-P05 acts on it. An intent that a `permId` identifies is not missing.
- In today's completed orders while the ledger is not terminal → `KNOWN`, plus the problem `EVENTS_TO_BACKFILL`. S14-P05 back-fills the events.
- Not open and not in today's completed orders, but with a booked execution from the API or Flex (K4 case 19's stop that filled yesterday) → `KNOWN`, plus the problem `EVENTS_TO_BACKFILL` (P3-2: round 1 had no rule for it).
- Any intent in `UNKNOWN`, `ERROR` or `SUBMISSION_PENDING` → the problem `INTENT_IN_DOUBT`.

### 6.4 `protected`, (a) and Invariant S

Remy's formula (Park 12 a) and ADR-018 rule 3. **This applies to every `con_id` of the run** (§6.3), whatever `H` and `E1` are (P1-1). Round 1 checked only `con_id`s with `E1` > 0 and `H` > 0. That let a Velocity stop keep working on a flat account in a CLEAN run: Juno's scenario, an exit MOO that filled while Velocity was down, with OCA joining UNVERIFIED. Later the stop sells shares the account does not hold (SC-1).

- **Velocity's sells** are the open orders the one matcher (§6.1) gives to a Velocity SELL intent. One kind counts for less than its `remaining`: **the STP child of a bracket whose entry is still working** counts only for the entry's filled shares (`ENTRY_PENDING`; IBKR holds the unfilled part inactive, V13-05 UNVERIFIED). Those shares are the larger of IBKR's `filled` on the entry order and the entry's booked fills, at most the child's `remaining`. So an unfilled bracket on a flat `con_id` counts 0 and is no false breach.
- **The quantities:**
  - `TRIM` is the remaining quantity of Velocity's open sells matched to an EXIT intent whose decision is a TRIM;
  - `unmatched` is the remaining quantity of every open order in the `con_id` that is unmatched and not a BUY (a side that is neither counts, fail closed);
  - `a`, by the first rule that applies:
    - `H` ≤ 0: `a` = 0, whatever `E1` is. `sellers.stop_quantity` is not called: it raises on a negative `held_used`;
    - `E1` is None: `a` is unknown, and only (iii) is checked;
    - otherwise: `a = sellers.stop_quantity(held_used=H, protected=protected, trim=TRIM, unmatched=unmatched)`. With `E1` = 0 (`protected` 0) this is 0.
- **Invariant S holds when all three of these hold:**
  - **(i)** with `a` = 0, no Velocity protective stop works (a bracket child counting 0 does not work); with `a` > 0, exactly one works (the matcher's `protective` stop, or during `ENTRY_PENDING` the bracket child of that decision), and the quantity it counts for equals `a`;
  - **(ii)** every other Velocity sell is either a TRIM (already in `TRIM`), or a full exit in the stop's OCA group whose remaining is at most `protected − TRIM` (Invariant S b; P3-7, PROPOSED, **Remy to confirm**). Round 1 bounded it by `H`, which would let an exit sell shares §5.3 says are never sold once S14-P04's `NOT_VELOCITY` exists.
    - "In the stop's OCA group" needs the exit intent's `oca_group` to equal the stop intent's, and IBKR's `ocaGroup` on both open orders to equal it (K3 adds `oca_group` to `BrokerOrder`, P3-7).
    - Whether IBKR then really lets only one of them fill is UNVERIFIED until S17 (OCA joining). Labelled so: the check reads IBKR's group, but it cannot prove the joining;
  - **(iii)** on every `con_id`: all open sells together are at most `max(H, 0)` (SC-1, long or flat). That is Velocity's sells, as counted above, plus `unmatched`. An exit and the stop count once, as the larger of the two, only when (ii)'s OCA test holds on both IBKR's and the ledger's word; otherwise both count.
- **Otherwise it fails,** with the reasons listed (`STOP_QUANTITY`, `NO_STOP`, `STOP_AT_ZERO`, `TWO_STOPS`, `EXIT_OUTSIDE_OCA`, `EXIT_ABOVE_PROTECTED`, `SELLS_ABOVE_HELD`, `NO_EXPECTED`). A failure on any `con_id` makes the run a MISMATCH (§6.5).
- **`EXIT_PENDING` with a stop-fired sale** belongs to S13-P09. Until it extends (ii), any such sell breaks (ii) and the run is a MISMATCH (fail closed; no such intent exists today).
- **Why `H` and not the read's `held_used`.** A reconciliation checks and requests; it never sends. Every send recomputes (a) from its own `open_orders_read`, whose `held_used` handles R13 (DATA_CONTRACTS §4: "a send never relies on a reconciliation's list").
  - IBKR's position lagging a sale makes this run's `H` too high. That gives a false `UNEXPLAINED_QTY` (or `ORPHAN_POSITION` when `E1` = 0). It fails closed and is urgent, and under P1-2 it now waits for the operator's record (§6.7; the cost is in §11, O-3 and O-13).
  - A request sized from that `H` is re-sized by the send's read, so it never oversells (INFERRED; R13's ordering UNVERIFIED, S17).
  - The record carries what S13-P08's read needs to use this run as its baseline (§7).

### 6.5 CLEAN or MISMATCH

**CLEAN** when all of these hold:
- (0) `reads_complete` is true (P2-5; it follows from (1), and is asserted anyway);
- (1) no problem;
- (2) `settle.passed` is true (Rowan's choice; §11, O-6). The settle period is S13-P07's, from one source (P3-6):
  - `seconds` is the same effective `broker.reconnect_settle_seconds` the read builder uses. The wiring passes one value to both, and a test checks it. It stays 120 until Atlas registers the knob (ARCHITECTURE §5.1 rule 5).
  - `start` is at least as strict as S13-P07's ledger check (`settle_floor`): the latest of the last reconnect, the last `Unknown` send of each in-flight Velocity intent, and the newest `order_event` or `fill` of any non-terminal Velocity order;
- (3) every item's class is `KNOWN` or `KNOWN_QTY_DIFF`, or `covered_by` an `operator_confirmation` (S14-P04; always None in S14-P03). A `KNOWN_QTY_DIFF` is known once back-filled (§5.3's "every … is KNOWN (after back-filling)"; §11, O-1), under O-1's four conditions:
  - its fills are in L1;
  - Invariant S holds;
  - no `TERMINAL_INTENT_FILL` names it;
  - no `OVER_FILL` names it. Per intent, this bounds the position's buys by its approved entries, so `held` is no larger than the approved quantity until S14-P06's REDUCE exists;
- (4) every `con_id` of the run passes Invariant S (§6.4), flat and short ones included (P1-1);
- (5) `H` = `E1` exactly, with `E1` not None, for every `con_id` (this follows from (3), and is asserted anyway).

Anything else is a **MISMATCH**. `classes` lists every class other than `KNOWN`, and `problems` lists every problem.

### 6.6 Requests

These are hints, never sends. PROPOSED; revised by P1-1.

- **Every request** names the run, and comes only from a run with `reads_complete` true (no `H` was read otherwise).
  - The executor (S13-P08/P09) re-reads and sends only through §3.1 and `risk.confirm`.
  - In LIVE_READ_ONLY the requests are only reported (no writer exists).
- **Requests that only lower Velocity's sells** are made **whatever the class, and whatever problem names the `con_id`** (P1-1). They never under-protect beyond (a), and they only remove oversell. Round 1 made every request only "for a `con_id` with `E1` > 0, `H` > 0 and no problem naming it", so a flat or short `con_id` with a Velocity sell got none.
  - `CANCEL_STOP_AT_ZERO(stop intent)`: `a` = 0 and a Velocity stop works (R11's "subtract", Park 2's third path). This covers a flat or short `con_id` (`H` ≤ 0), Juno's case. A bracket child that counts 0 (its entry unfilled, §6.4) does not work, so it is never named here: the entry's own cancel, if any, is the halt path's.
  - `AMEND_STOP(stop intent, a)` **down**: one Velocity stop works and its remaining is above `a` > 0.
  - `FIX_SELLERS(intents)`, cancelling only: (ii) or (iii) fails. It names the extra Velocity sells to cancel, so that Velocity's sells plus `unmatched` fit `max(H, 0)`; S13-P09's rules choose which.
    - With `H` > 0, the only working stop is never cancelled by it (Park 5, Park 11): `AMEND_STOP` down sizes the stop instead.
    - With `H` ≤ 0, every Velocity sell that counts above 0 is named, the TRIM of Juno's variant (`H` = 0, `E1` = 100) included.
  - **One exception keeps protection** (P1-1 point 4). When `E1` = 0 or `E1` is None, and `H` > 0, the shares may be Velocity's own fill that the ledger has not booked (Flex unreadable). There, the requests only cut Velocity's sells down to fit (iii): `AMEND_STOP` down to what fits, and `FIX_SELLERS` for the extra sells. A stop that is within `H` is never cancelled to reach `a` = 0. Invariant S (i) still fails (`STOP_AT_ZERO`), so the run is a MISMATCH.
- **Requests that raise protection** keep round 1's gate: only for a `con_id` with `E1` > 0, `H` > 0 and no problem naming it.
  - `AMEND_STOP(stop intent, a)` **up**: one Velocity stop works and its remaining is below `a`.
  - `PLACE_STOP(a)`: `a` > 0 and no Velocity stop works (`UNPROTECTED`). Rule P and the one-seller guard are the executor's.
- **Never:**
  - a sale, a REDUCE or an adoption for `UNEXPLAINED_QTY` or `ORPHAN_POSITION`;
  - anything on an order the one matcher does not give to a Velocity intent (so never on an order this run classed `FOREIGN_ORDER`: P2-1);
  - `CANCEL_DUPLICATE` (S14-P05) or `REDUCE_EXCESS` (S14-P06) from this package. The types are reserved so the record's shape is fixed now.

### 6.7 What the engine applies

`velocity/engine/reconcile_halts.py`. PROPOSED.

- **Order of steps:** the record is appended first, then these steps run, so a halt or release always names a recorded run:
  1. the lowering requests (§6.6) go to the executor;
  2. every trip;
  3. the accounting error (§6.8) and the alerts;
  4. the releases;
  5. the raising requests.

  A failure part way leaves every trip made and releases nothing more (§5 step 10; P3-4).
- **On MISMATCH:**
  - trip `RECONCILIATION_MISMATCH` (no security) unless one is open and unreleased. Its text names the run, the trigger, the classes and the problems (P1-2 point 1; the record that tripped it lists them too);
  - for each `con_id` with `UNEXPLAINED_QTY` that the newest earlier reconciliation did not list as unexplained (or every such `con_id` when no `UNEXPLAINED_QTY` halt is open), trip `UNEXPLAINED_QTY`, urgent by the table. Its text names the run, the `con_id`, the names, `held`, `expected`, `protected`, and "Velocity never sells or adopts these shares".
  - **Each trip is made at the record's `as_of`** (`HaltBook.trip(..., at=rec.as_of)`), so a halt's `set_at` is the `as_of` of the run that tripped it. That run is then inside the halt's span below (P1-2). With the engine's clock, `set_at` would fall after the tripping run, and the span would leave it out.
  - The halt is account-wide, so it cannot carry a `security_id` (PROVEN, `Halt.__post_init__`); the record links the `con_id` to the halt.
  - Risk's existing alerts tell the operator about each halt.
- **What a MISMATCH cancels.** CANCEL_PENDING_ENTRIES acts through the existing path: `Risk.cancels()` names working **entry** orders only, and the engine loop's cancel hook sends them through the executor. A resting stop is never cancelled by a mismatch (§3.2; `CANCELS`, `HaltCancel`).
- **On CLEAN: the release rule** (P1-2; ADR-018 rule 5; ARCHITECTURE §5.3's `UNEXPLAINED_QTY`, `ORPHAN_POSITION` and `FOREIGN_ORDER` rows, and §5.4's "Orphan position or foreign order" row). Round 1 released every open halt on CLEAN. That let an anomaly that went away by itself reopen entries with no operator record.
  - **The anomaly classes** are `ORPHAN_POSITION`, `FOREIGN_ORDER` and `UNEXPLAINED_QTY`: things Velocity did not create or cannot explain.
  - **A halt's span** is every recorded reconciliation whose `as_of` is at or after the halt's `set_at` and before this CLEAN run's. The tripping run is in it, and so is any later MISMATCH that found the halt already open and tripped nothing.
  - **The rule.** A CLEAN run releases an open `RECONCILIATION_MISMATCH` or `UNEXPLAINED_QTY` halt whose `set_at` ≤ its `as_of` only when every anomaly item listed in the halt's span is one of two things:
    - (a) covered by an `operator_confirmation` recorded after the run that listed it, whose scope names its `con_id` and class (S14-P04 defines "covers"; in S14-P03 the ledger refuses the kind, so nothing is covered);
    - (b) an `UNEXPLAINED_QTY` that a split now in the data explains: this CLEAN run's `splits_applied` for that `con_id` holds a split the listing run did not apply, and (as CLEAN requires) `held` = `expected` (§5.3's "a corporate action in the data that explains it"). No split explains an `ORPHAN_POSITION` (O-3).
  - **Velocity-made causes release on CLEAN, as before.** A halt whose span listed only Velocity-made classes and problems is released: `DUPLICATE`, `MISSING_AT_BROKER`, `INTENT_IN_DOUBT`, a settle period not passed, a failed read.
  - **Anomaly halts wait** for S14-P04's `operator_confirmation` and the CLEAN run after it. That fails closed, and S14-P04 is the next package.
  - **The words:** `reconciliation <id> (<trigger>, CLEAN, as of <as_of>)`, plus, where (a) or (b) applied, the confirmation ids or the splits that did.
  - **Auto-release when a difference vanishes** (O-3's and O-11's R13 lag) is not adopted. It would need a dated ADR-018 change with Remy's sign-off and S17's lag counts as evidence (§11, O-13).
  - As every release does, it still binds the decision session in progress and lifts from the next one (§3.2).
  - `CONNECTION_LOST` is ended by `LinkHalt.reconciled`, which the engine calls with the same record. P1-2's rule does not apply to it: a lost link is no anomaly of the account.
- **A failed run** (`failed(why, at)`: the append failed, `run()` raised something §5 does not list, or `applied()` failed part way; P3-4).
  - It trips `RECONCILIATION_MISMATCH` (unless one is open) and `STALE_INPUT`, and releases nothing.
  - Why `STALE_INPUT`: the failed run's classes are unknown, so it may have seen an anomaly that is gone by the next run, which is P1-2's case again. `STALE_INPUT` is the table's halt for a broken ledger, and it ends only through the operator's recorded check. The text names the run id, the failure, and "the operator checks the account and the ledger, then releases".
  - A recorded run with the problem `WRITE_AHEAD_BROKEN` trips `STALE_INPUT` too, for the same reason. A ledger that lacks a `SUBMISSION_PENDING` IBKR proves was sent is broken. S13-P08 gets the matching rule: an intent in `ORDER_INTENT` that IBKR already shows is never sent (§8).
- **The halt table** (§10.2): `released_by="reconciliation"` for `RECONCILIATION_MISMATCH` and `UNEXPLAINED_QTY`. No direct release then exists, not even the operator's. Entries reopen only through a CLEAN run under the rule above, after the operator's record where an anomaly was listed (§5.3). The ledger's `HALT_RELEASERS` copy changes with it.
- **Alerts** go to the outbox now (P3-5). Each carries no side effect on decision state, and each id makes a repeat a no-op:
  - **an `ORPHAN_POSITION`, a `FOREIGN_ORDER` or a `DUPLICATE` item**, urgent, when the newest earlier recorded run did not list it (same class, `con_id` and broker keys) or listed it with another quantity. Its id is `reconciliation/<id>/<class>/<con_id>/<item key>`. It names the quantity, type, price, client id and `permId`, never an account id.
    - Round 1 sent none: `RECONCILIATION_MISMATCH` is not urgent in the table (`halts.py:237`), so §5.3's urgent Telegram for orphans and foreign orders, and "always" for `DUPLICATE`, was not sent.
    - `DUPLICATE`'s "always" is read as urgent (Rowan's reading, INFERRED: a duplicate can double a fill);
  - **an open `UNEXPLAINED_QTY` whose `held` or `expected` changed** since the newest earlier run that listed it: urgent again, with the new numbers (`reconciliation/<id>/UNEXPLAINED_QTY/<con_id>`);
  - **a `KNOWN_QTY_DIFF` with no halt**: not urgent, once per run and `con_id` (`reconciliation/<id>/KNOWN_QTY_DIFF/<con_id>`).
- **Not here:** the `KNOWN_QTY_DIFF` REDUCE halt (S14-P06), `STOP_FIRED_UNSOLD` (S13-P09), the security block and confirmations (S14-P04), and the plain-English MISMATCH summary (S14-P07).

### 6.8 The resolver of an accounting error

Juno's S12-P05 review P3-5. PROPOSED.

- **What it is:** a run whose back-fill raised `RowsContradict` (`BACKFILL_REFUSED`): IBKR's execution rows contradict each other, so the money cannot be counted once. `ExecutionBook.ingest` raises it naming the `exec_id_base`s involved (a `BrokerDataError` subclass, so callers that catch the parent are unchanged; K2).
- **Registering it, keyed by the contradiction** (P2-6; round 1 keyed it by the run, so every later run that failed again added another pending result and the fence never ended):
  - `key` = `reconciliation/` + the sorted `exec_id_base`s joined by `+`. A base holds dots, so `redact` does not read the key as a token.
  - **A key already pending adds nothing.** A contradiction that returns after its key was resolved registers `<key>/2` (then `/3` …), the next free key: never a refused registration.
  - The call is `risk.halts.pending(key, security_id=<name>, session=<session>, worst=None, counted=0, why=<the redacted refusal, every con_id and base listed>, at=<the newest contradicting row's executed_at>)`. With no bounded worst case, the figure is unknown and entries stop (UNKNOWN_RESULT, STOP_ENTRIES).
  - **`session`** is the exchange session of the newest contradicting row, from the calendar (P3-10). Round 1 used the New York date of `as_of`, which can be a day with no session (a weekend STARTUP).
  - **`security_id`** is the name of the lowest `con_id` involved, by the same rule as `ExecutionBook.name`: the reconciler's `securities` name, else `CONID:<n>` for a Flex row whose `con_id` has no name (P3-10).
  - **`at`** is IBKR's time, not the engine's clock: a registration made again after a lost halt file then has the same facts (Juno's S14-P09 round 5, R5-P3-1).
- **Its resolver is `"reconciliation"`.** A later run ends it when three conditions hold:
  - (a) its back-fill raised nothing;
  - (b) its reads cover every session of the contradicting rows: today's API read for today's, else a Flex range that includes them (§5 step 4 (iii) widens `from` to the earliest);
  - (c) it is recorded.
- **How it ends:** `resolve(key, real=Decimal(0), by="reconciliation", words="reconciliation <id2> booked every execution it read once (API since …, Flex …)", at=…)`.
  - `real` is 0 because each execution's commission keeps its own pending result, keyed by its base, so nothing is counted twice.
  - A resolve lifts the fence from the next decision session (`HaltBook.resolve`, PROVEN).
- **Changes to the halts:**
  - `RESOLVERS = ("commissionReport", "flex", "reconciliation")`;
  - a new `resolvers_of(pending)` gives `("reconciliation",)` when `pending.estimate is None`, else `("commissionReport", "flex")`;
  - `resolve()` refuses a `by` outside `resolvers_of(pending)`, so Finch's S5 rule 2 still holds for commissions;
  - `releasers(UNKNOWN_RESULT)` is `frozenset(RESOLVERS)`, `HALT_RELEASERS["UNKNOWN_RESULT"]` gains `"reconciliation"`, and `velocity/engine/executions.RESOLVER` is unchanged.
- **A contradiction IBKR keeps returning** (P2-6; O-7). Flex rows are history: a contradiction in an earlier day's statement comes back on every read that covers that day, and (iii) forces that read while the result is pending. So the resolver above never fires for it. The task offers "the reconciliation that explains it, **or the operator's words**". The words come in through the existing confirmation record, and the resolver stays `"reconciliation"`:
  - an `operator_confirmation` scoped to the key names, in the operator's words, the executions and which row counts;
  - the next run books that row (through `ExecutionBook`, as an execution with the counted row's facts), records the confirmation's id as evidence in its words, and resolves the key.
  - This is a named S14-P04 task, with its test (§8: "S14-P04, new task"). The same path ends a `FLEX_ID_MISMATCH` that persists (§5 step 4).
  - The operator's words never resolve the fence directly: S5 rule 5 says a manual release is never a code path.
- **What S14-P03 closes of P3-5:** closed for a contradiction that clears; the case IBKR keeps returning is S14-P04's new task. Task 8 is not ticked as fully done until S14-P04 builds it.
- **Meanwhile** the fence holds with its exit named, and the overdue-pending alert (`PENDING_ALERT_MINUTES`) tells the operator, once per key. That is not V1's S193 latch: there, nothing could ever end the fence.

## 7. The record: `velocity.reconciliation.v1`

PROPOSED.

- **Where:** a ledger line of kind `reconciliation`. `REQUIRED` gains: `schema`, `reconciliation_id`, `mode`, `trigger`, `as_of`, `result`, `classes`, `problems`, `securities`, `items`, `requests`, `reads_complete`, `covered_through`, `created_at`.
- **What the ledger refuses.** The check lives in `velocity/ledger/` beside `reads.py`'s `check_read`, so `ledger.log` never imports `velocity.reconcile` (no cycle); `record.check_record` calls the same function:
  - a second record with the same id;
  - a `CLEAN` record with any `problems`, any class outside {`KNOWN`, `KNOWN_QTY_DIFF`} that is not covered, or an Invariant S failure;
  - a `CLEAN` record with `settle.passed` false, with `reads_complete` false, or with any security whose `expected` is null or whose `held` ≠ `expected` (P3-8);
  - a record whose `classes` differ from the sorted non-`KNOWN` classes of its `items`: `classes` is recomputed, never trusted (P3-8);
  - a class outside the seven;
  - stamps out of order;
  - a full account id (only the masked form is kept, §3's value rules).
- **The id:** `rec-<trigger lower>-<stamp(as_of)>`, where `stamp` is `record.py`'s copy of `risk.halts.halt_stamp` (P3-3), and a test keeps the two equal. The id is unique beyond the file, carries no account id, and contains a dot, so `redact` does not read it as a token.
- **A baseline only with complete reads** (P2-5; O-8).
  - `is_baseline(record)` is true exactly when `reads_complete` is true, whatever the result, CLEAN or MISMATCH. S13-P08's read takes "the last reconciliation" as its baseline only through it.
  - A run with `READ_FAILED`, `LINK_NOT_CONNECTED`, `READS_TORN`, `READ_STALE`, `LINK_EVENT_DURING_READ`, `ACCOUNT_KIND` or `ACCOUNT_NOT_ALLOWED` has no valid `held`. Its `securities` cannot tell "flat" from "not read".
  - In a complete run, a `con_id` absent from `securities` reads as `held` 0 (DATA_CONTRACTS §4, §10.4).

```text
schema "velocity.reconciliation.v1" · reconciliation_id · mode · trigger · as_of (= reads.account_as_of) · created_at
reads_complete: bool · covered_through: session date | null                                   # P2-5, P2-2
account: {masked, kind}                                     # never the full id (ADR-002 rule 7)
reads: {account_as_of < orders_as_of < positions_as_of < completed_as_of <= executions_as_of,   # null after an account stop
        executions_since, attempts (1 or 2),
        flex: null | {from, to, statement_from, statement_to, known_at, refused: null | "FLEX_ID_MISMATCH" | …},
        flex_needed: bool}
link: {states [...], last_reconnect_at, fresh_read_at}
settle: {seconds, start, passed}       # start = max(last reconnect, the last Unknown send of each in-flight Velocity
                                       #   intent, the newest order_event or fill of a non-terminal Velocity order: P3-6)
securities: [ {con_id, names [...], held, expected, expected_before,
               splits_applied [{ex_date, ratio "p/q", known_at}], splits_pending [...],
               protected, found_split "p/q"|null,
               orders [order rows, every client, open], completed [order rows, today],      # S13-P08's baseline
               stop {intent_id, quantity, stop_price} | null, velocity_sells [...],
               trim, unmatched_sell_open, unmatched_sells [{quantity, type, price, client_id, perm_id}],
               invariant_s {a, ok, why [...]}, reference_price null,                          # rule P's, in the CONFIRM
               stop_fired_unsold null,                                                        # S13-P09
               security_block {blocked, reasons [...]}} ]     # S14-P04 enforces it; S14-P03 records it
items: [ {kind (POSITION | OPEN_ORDER | COMPLETED_ORDER | EXECUTION | INTENT), con_id, class,
          broker_ref {order_ref, order_id, client_id, perm_id} | null,
          intent_id | null, matched_by | null, explained_by [exec ids], action, covered_by null, detail} ]
intents_resolved: []                                          # S14-P05
problems: [ {code, con_id | null, detail, refs [exec_id_bases], sessions [dates]} ]   # detail passes redact
requests: [ {kind, con_id, intent_id | null, quantity | null, why} ]
classes: [sorted non-KNOWN classes of items] · result "CLEAN" | "MISMATCH"
order row = {order_ref, order_id, client_id, perm_id, side, type, quantity, filled, remaining, status, oca_group,
             intent_id | null, counts_for}                    # counts_for: a bracket child's filled-entry shares (§6.4)
```

- **Problem codes** (each a MISMATCH): `LINK_NOT_CONNECTED`, `READ_STALE`, `LINK_EVENT_DURING_READ`, `READS_TORN`, `READ_FAILED`, `ACCOUNT_KIND`, `ACCOUNT_NOT_ALLOWED`, `BACKFILL_REFUSED`, `BACKFILL_INCOMPLETE`, `FLEX_UNREADABLE`, `FLEX_ID_MISMATCH`, `EXPECTED_UNREADABLE`, `KEY_CONFLICT`, `INTENT_MISMATCH`, `TERMINAL_INTENT_OPEN`, `TERMINAL_INTENT_FILL`, `OVER_FILL`, `WRITE_AHEAD_BROKEN`, `EVENTS_TO_BACKFILL`, `INTENT_IN_DOUBT`, `SETTLE_NOT_PASSED`. The ledger's check holds the list, and `velocity.reconcile.types` imports it from there.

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
| Reads, the one matcher (with `sellers` and `ExecutionBook` moved onto it), `expected`, the seven classes detected, CLEAN or MISMATCH, the record, Invariant S check on every `con_id`, requests | yes | |
| `RECONCILIATION_MISMATCH` and `UNEXPLAINED_QTY` trips and releases (P1-2's span rule), the failed-run path, the urgent alerts for anomalies and duplicates, and the accounting-error resolver for a contradiction that clears | yes | |
| `ORPHAN_POSITION` and `FOREIGN_ORDER` handling, the security block, `operator_confirmation` (and when it covers an anomaly in a halt's span, P1-2) | detected, recorded and alerted only | S14-P04 |
| The persistent accounting error and a persistent `FLEX_ID_MISMATCH`, ended through the operator's confirmation (P2-6) | the key per contradiction, the fence and the overdue alert | S14-P04 (new task) |
| `UNKNOWN` found or `ABANDONED`, events back-filled, `MISSING_AT_BROKER` and `DUPLICATE` handling, a terminal intent's `ERROR` (`TERMINAL_INTENT_FILL`) | detected only | S14-P05 |
| The REDUCE of an explained excess (`OVER_FILL`), rejects, partial and late fills | the `KNOWN_QTY_DIFF` class and the `OVER_FILL` problem only | S14-P06 |
| When each trigger runs, the start sequence, the Telegram summary, LIVE_READ_ONLY reporting | `run(trigger)` and the enum | S14-P07 |
| Acting on the requests: amend, place, cancel, under risk | | S13-P08, S13-P09 |

**Proposed backlog text, for Nova** (Rowan does not edit the backlog):
- **S14-P04, new task (P2-6):** "An `operator_confirmation` scoped to an accounting-error key (`reconciliation/<bases>`) or to a `FLEX_ID_MISMATCH` names, in the operator's words, the executions and which row counts. The next reconciliation books that row through `ExecutionBook`, records the confirmation's id as evidence, and resolves the key by `"reconciliation"`. Test: a contradiction Flex keeps returning ends this way, and never without the confirmation (S14-P03 design §6.8)."
- **S14-P04, new task (P1-2):** "Define when an `operator_confirmation` covers an anomaly item (`ORPHAN_POSITION`, `FOREIGN_ORDER`, `UNEXPLAINED_QTY`) listed in a halt's span, so the CLEAN run after it releases the halt (S14-P03 design §6.7). Tests: a `FOREIGN_ORDER` gone by itself is released only after a confirmation and a CLEAN run."
- **S13-P08, new items:** "The send's read and every order match use `velocity.broker.keys` (one matcher; S14-P03 P2-1), so a send never treats as Velocity's an order the reconciler calls foreign"; "a reconciliation is a baseline only when `reads_complete` (S14-P03 P2-5)"; "`settle.seconds` comes from the one value the reconciler also gets (S14-P03 P3-6)"; "an intent in `ORDER_INTENT` that IBKR already shows is never sent (`WRITE_AHEAD_BROKEN`)".
- **S14-P03 task 8:** closes only for a contradiction that clears; the persistent case is the S14-P04 task above.
- **Atlas:** register `broker.reconnect_settle_seconds` (P3-6; ARCHITECTURE §5.1 rule 5), and add O-9's end-to-end rename task.

## 9. Build list for Kai

Tests use fakes only (`FakeAccount`, `FakeReader`, an `AppendLog` in `tmp_path`, a fake Flex `History`). They open no network connection. An autouse fixture asserts `FakeAccount.events == []` after every reconciler test: nothing was placed, modified or cancelled. Mutants are run by hand and listed in the commit note, as in S14-P01.

**K1. Exact share arithmetic** (`velocity/data/corporate.py`; `tests/velocity/test_reconcile_expected_s14p03.py`).
- `split_ratio`, `Move`, `shares_through_splits`.
- **Tests, each with its known answer** (ratios as exact `"p/q"` terms, P3-1):
  - two fills of 3 (d1, d2), then 1:2 (`"1/2"`) ex d3, then a fill of 4 on d3 → **7** (§5.4 R4-5 row);
  - 3 + 3 through 1:2 → **3**, never 2;
  - 15 through 1:10 → **1**;
  - 7 through 3:2 → **10**;
  - 100 through `"23/20"` → **115** (a float of 1.15 gives 114);
  - 30 through 1:3 (`"1/3"`) → **10** (Quinn's case, which a truncated decimal gives as 9);
  - a fill on the ex-date is not scaled;
  - a split with `known_at` after `as_of`, or with `pull_side` `before` or `ambiguous`, is not applied and is listed as pending;
  - `split_ratio`: `"1/2"`, `"3/2"`, `"10/1"`, `"1/8"`, `"1/3"` and `"1/1000"` are accepted. Refused: a decimal-only row (`terms` None, whatever its value: `0.5`, `0.333`, `0.33`, `0.3333333333`), and the texts `"0.333"`, `"1/0"`, `"0/1"`, `"-1/2"`, `"1.5/1"` and `""`;
  - two splits with one ex-date are refused; sells above buys before a split are refused;
  - a seeded loop of 500 random cases agrees with a separate `Fraction` reference.
- **Mutants to kill:** floor per fill; `round` in place of `floor`; scaling fills on the ex-date; float arithmetic; `known_at` ignored; the ex-date date used in place of `pull_side == "after"`; a decimal value accepted when `terms` is None.

**K2. The one matcher** (`velocity/broker/keys.py`; `risk/sellers.py` and `engine/executions.py` moved onto it; `test_broker_keys_s14p03.py`, with `test_reconcile_keys_s14p03.py` for the parity) (P2-1, P3-9).
- **Tests:**
  - match by `orderRef`; by ids with an empty `orderRef`;
  - **a non-empty `orderRef` that names no intent is unmatched, even when the ids name one** (no fall-through); another namespace's `orderRef` likewise;
  - `orderRef` X with ids Y gives `KEY_CONFLICT`, unmatched;
  - a matched intent of another `con_id`, or of the other side (`SELL` order against a BUY intent; an Execution's `SLD` against a BUY intent), gives `INTENT_MISMATCH`, unmatched; a side that is neither matches nothing;
  - an amend's match resolves to its stop, by `orderRef` and by ids;
  - a Flex row (0, 0) never matches by ids; a client id 0 never matches by ids;
  - shared ids, or a shared `permId`, match nothing; a stop and its amends sharing ids still match the stop;
  - **`permId` never matches**: an open order known only by its `permId` is unmatched, and `identify` names the probable intent;
  - **parity** on one fixture holding each case above: `classify`'s Velocity/foreign verdicts equal `sellers.working_orders`' (an unmatched sell is an `exit` counted as unmatched there) and `read_stop_inputs`' split. K2's round 1 parity test against `sellers.matched_intents` could not hold once `permId` matched, and now holds by construction;
  - **`ExecutionBook._record`** (P3-9): with `orderRef` empty (V13-04), a fill of a stop that has two amends is booked to the stop, never to the newest amend; an execution with an unknown `orderRef` and Velocity's ids is not booked (left to reconciliation);
  - **`RowsContradict`** names the `exec_id_base`s of the contradicting rows, and is a `BrokerDataError`;
  - S13-P07's `sellers` tests stay green. Kai lists any he changes, each with the reason.
- **Mutants to kill:** ids matched with `order_id` 0 or `client_id` 0; last-wins on a shared key; a fall-through on an unknown `orderRef`; a conflict ignored; the `con_id` or side check dropped; an amend not resolved (in `keys` or in `_record`); `permId` allowed to match an open order or to explain.

**K3. The ordered read** (`velocity/reconcile/reads.py`; `test_reconcile_reads_s14p03.py`).
- **Tests:**
  - a recording reader shows account, open orders, positions, completed orders, then `executions(session_start)`, with stamps strictly increasing and present for empty lists;
  - the ledger snapshot is taken before the first broker call;
  - the link not `CONNECTED` before or after, or its `epoch` changed, gives a problem and a MISMATCH with no items;
  - a stale record gives `READ_STALE`;
  - an execution timed inside the reads gives one re-read, and a second gives `READS_TORN`;
  - `ConnectionError`, `BrokerDataError` and `OutsideApiWindow` each give `READ_FAILED`, recorded, never raised;
  - **the account stop** (P2-3): an account of the other kind gives `ACCOUNT_KIND`, and one the injected `account_check` refuses gives `ACCOUNT_NOT_ALLOWED`. Either way no other read is made, `backfill` is never called (a recording fake), Flex is never called, there are no items, and `reads_complete` is false;
  - a Flex fake whose statement is for another account gives `FLEX_UNREADABLE` (through `parse_statement`'s check), and nothing is booked;
  - the constructor refuses a `History` whose `account_id` is None (`ValueError`);
  - `reads_complete` is true only for a run with every read fresh and untorn and the link the same before and after;
  - the constructor refuses a `FakeWriter`, and any object with `place`, `cancel` or `amend` (`TypeError`);
  - **`BrokerOrder.oca_group`** (P3-7): the reader fills it from IBKR's `order.ocaGroup` (empty text → None), and `FakeReader` carries it.
- **Mutants to kill:** positions read before open orders; the link-after check dropped; no retry, or endless retries; the writer accepted; an exception left to escape; the back-fill run after `ACCOUNT_KIND`; a `History` without `account_id` accepted.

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
18. **Flex** (P2-2):
    - nothing needs it → a Flex fake that raises if called is never called;
    - **a resting GTC stop sent weeks ago, seen open with IBKR's `filled` equal to its booked fills, nothing else missing** → Flex is never called;
    - the same stop seen open with `filled` above its booked fills → Flex is called;
    - a difference → Flex is called once over [the session after the newest `covered_through`, yesterday];
    - **a `READ_FAILED` run in between** (yesterday's DAILY): it does not move `covered_through`, so today's range starts the day after the last complete run, and no day is skipped;
    - **one execution under two ids** (a Flex row with a new `exec_id` that agrees with a booked API fill on `perm_id`, `con_id`, side, quantity and time within `CLOCK_ALLOWANCE`) → `FLEX_ID_MISMATCH`, nothing from the statement booked (the ledger's `fill` count unchanged), `covered_through` not moved;
    - `FlexUnavailable` → `FLEX_UNREADABLE`, with the classes still computed.
19. **A stop filled yesterday while Velocity was down** (held 0, ledger 100, a Flex row with `orderReference` = the stop's id) → back-filled. `H` = `E1` = 0 ≠ `E0` = 100, so `KNOWN_QTY_DIFF` with `expected` 0, and `EVENTS_TO_BACKFILL` (the stop is not open and not in today's completed orders, but has a booked Flex execution: P3-2); MISMATCH until S14-P05.
20. **A rename** (one `con_id` named `NASDAQ:FB` in the intents and `NASDAQ:META` in the universe) → `KNOWN`, both names recorded, no problem (ADR-009 rule RN; §11, O-9).
21. **The settle period not passed** → MISMATCH (`SETTLE_NOT_PASSED`), every item `KNOWN`.
22. **R13 lag:**
    - a Velocity TRIM of 40 is in the executions while IBKR's position still shows 100 (ledger 100, so `E1` = 60) → `UNEXPLAINED_QTY` (fail closed), `protected` = `min(100, 60)` = 60, and no sell request;
    - with the whole 100 sold, `E1` = 0, so the same lag reads `ORPHAN_POSITION` (fail closed; O-3).
23. **Determinism:** the same snapshot gives the same record twice; `classify.py` reads no clock (an AST scan).
24. **Flat or short with a Velocity sell** (P1-1):
    - **Juno's scenario:** the time exit's MOO filled 100 while Velocity was down, and the STARTUP run back-fills it (`E0` 100, `E1` 0, `H` 0: `KNOWN_QTY_DIFF`), with Velocity's stop for 100 still open and `ACKNOWLEDGED` → Invariant S fails (`STOP_AT_ZERO`), MISMATCH, `CANCEL_STOP_AT_ZERO(stop)`. Never CLEAN. The same with the exit already booked (`E0` = 0: no position item) → the same failure and request;
    - **`H` = 0, `E1` = 100** (the stop filled while Velocity was down, Flex unreadable), with a TRIM MOO resting for the next open → MISMATCH (`UNEXPLAINED_QTY`, `FLEX_UNREADABLE`), and `FIX_SELLERS` cancelling the TRIM, though a problem names the `con_id`;
    - **`H` = −5** (an orphan short) with a Velocity stop working → MISMATCH (`ORPHAN_POSITION`), and `CANCEL_STOP_AT_ZERO`; `stop_quantity` is never called with a negative `held_used`;
    - **a working bracket with nothing filled on a flat `con_id`** (entry open, filled 0, child STP 100) → no breach: the child counts 0, (i) and (iii) hold. With the entry filled 40 and `H` 40, the child counts 40 = `a` (`ENTRY_PENDING`);
    - **`H` = 100, `E1` = 0** (Velocity's own fill not booked, Flex unreadable) with Velocity's stop for 100 → `ORPHAN_POSITION`, (i) fails (`STOP_AT_ZERO`), MISMATCH, and **no** `CANCEL_STOP_AT_ZERO`: the stop is within `H` (P1-1 point 4). With the stop for 120, `AMEND_STOP` down to 100 only.
25. **Completed orders and terminal intents** (P2-4):
    - an unmatched completed BUY of 50 and SELL of 50 today, the position back at `expected`, and `executions` showing neither (the API returns other clients' executions or not: UNVERIFIED) → two `FOREIGN_ORDER` items of kind `COMPLETED_ORDER`; MISMATCH. An unmatched completed order with `filled` 0 → `FOREIGN_ORDER` too (O-14);
    - a completed order identified only by a Velocity intent's `permId` → no foreign item;
    - a fill booked for a `CANCELLED` intent, executed 1 minute after the cancel's IBKR time → `TERMINAL_INTENT_FILL`; MISMATCH, even with the stop already amended (round 1 gave CLEAN). The same fill executed before the cancel's time → `KNOWN_QTY_DIFF` (§5.4's late fill), no problem;
    - a fill booked for an `EXPIRED` intent → `TERMINAL_INTENT_FILL`;
    - an entry for 100 with booked fills of 110 → `OVER_FILL`; MISMATCH. A stop amended up from 100 to 110 that fills 110 → no `OVER_FILL` (its largest sent quantity is 110).
26. **More gaps in §6.3** (P3-2): an order IBKR shows open with Velocity's `orderRef` for an intent still in `ORDER_INTENT` → `WRITE_AHEAD_BROKEN`; MISMATCH (and, in K7, `STALE_INPUT`).
27. **Invariant S (ii) and (iii) with OCA** (P3-7): a full exit for 100 in the stop's OCA group with `protected` 100 → CLEAN when IBKR's `oca_group` on both orders equals the intents'; the same with IBKR's `oca_group` None or another value → both counted, (iii) fails (`SELLS_ABOVE_HELD`), MISMATCH. An exit for 100 in the group while `protected` is 60 (`UNEXPLAINED_QTY`, `H` 100) → `EXIT_ABOVE_PROTECTED`.
28. **Foreign Flex rows:** an unmatched Flex row in the range read → `FOREIGN_ORDER`, kind `EXECUTION`.

**Mutants to kill (K4):**
- the `H` > 0 gate put back on (iii), or on (i)'s zero case (P1-1);
- a lowering request suppressed because a problem names the `con_id` (P1-1);
- a `CANCEL_STOP_AT_ZERO` made for a stop within `H` when `E1` = 0 (P1-1 point 4);
- a bracket child counted at its full `remaining` while its entry works;
- an unmatched completed order ignored; `TERMINAL_INTENT_FILL` or `OVER_FILL` dropped;
- the Flex id guard dropped, or `covered_through` moved by a failed run (P2-2);
- an OCA pair counted once on the ledger's word alone;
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
  - every DATA_CONTRACTS §5 field is present (per security and per item), `reads_complete` and `covered_through` included;
  - `check_record` refuses: a CLEAN with a problem or an uncovered non-`KNOWN` class; a class outside the seven; stamps out of order; non-integer quantities; a full account id;
  - `check_record` also refuses (P3-8): a CLEAN with `settle.passed` false, with `reads_complete` false, with a security whose `expected` is null, or with `held` ≠ `expected`; and any record whose `classes` differ from those its `items` give;
  - **`is_baseline`** (P2-5): a `READ_FAILED`, `LINK_NOT_CONNECTED`, `READS_TORN`, `READ_STALE`, `ACCOUNT_KIND` or `ACCOUNT_NOT_ALLOWED` run is never a baseline; a complete MISMATCH run is one;
  - the id: `record.py`'s stamp equals `risk.halts.halt_stamp` on a set of times (microseconds, a non-UTC zone given as UTC), in a test that imports both (P3-3);
  - the ledger takes the kind and refuses a duplicate id, another mode's record and an account number;
  - a `detail` holding a token comes out redacted;
  - `LinkHalt.reconciled` accepts the in-memory record.
- **Mutants to kill:** a CLEAN with a MISMATCH class passes; a duplicate id is accepted; an unmasked account is accepted; a CLEAN with `settle.passed` false or `held` ≠ `expected` passes; a failed-read run is a baseline; `classes` trusted as written.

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
  - `UNEXPLAINED_QTY` trips once per newly unexplained `con_id`; every trip's `set_at` is the tripping record's `as_of`;
  - a CLEAN run releases a halt whose span listed only Velocity-made causes, by `"reconciliation"`, never a halt set after `as_of`; entries stay held in the session in progress and reopen at the next one;
  - **P1-2's release rule:**
    - a `FOREIGN_ORDER` MISMATCH, then a CLEAN run (the order cancelled meanwhile) → the halt stays, and the operator's release of it is refused;
    - an `INTENT_IN_DOUBT`-only MISMATCH, then a CLEAN run → released;
    - an `INTENT_IN_DOUBT` MISMATCH (halt tripped), then a `FOREIGN_ORDER` MISMATCH that trips nothing (the halt is open), then CLEAN → the halt stays (the span holds the second run);
    - an `UNEXPLAINED_QTY` in the ambiguous window, then a CLEAN run that applies the split the first run listed as pending → released (point 3), with the split named in the words;
    - an `ORPHAN_POSITION` (`E1` = 0), then CLEAN → the halt stays: no split explains an orphan;
  - **a failed run** (`failed`): an append that fails, `run()` raising `LedgerCorrupt`, and `applied()` raising after its trips each trip `RECONCILIATION_MISMATCH` and `STALE_INPUT`, release nothing, and pass no raising request; the lowering requests made before the failure stand;
  - a `WRITE_AHEAD_BROKEN` record trips `STALE_INPUT`;
  - a CLEAN `RECONNECT` record ends `CONNECTION_LOST` through `LinkHalt.reconciled`;
  - **the accounting error** (P2-6, P3-10):
    - `BACKFILL_REFUSED` registers `reconciliation/<bases>`, at the newest contradicting row's `executed_at`, with the calendar's session of that row (a weekend STARTUP gives the Friday session, never the Saturday date) and `CONID:<n>` for an unnamed `con_id`;
    - a later run that hits the same contradiction adds nothing (one pending result, not two);
    - a later run with a clean back-fill over the rows' sessions resolves it; a later run that fails again, or whose reads do not cover the sessions, does not;
  - the ledger holds the `reconciliation` line before the `halt_event` lines it caused;
  - **alerts** (P3-5): a new `FOREIGN_ORDER`, `ORPHAN_POSITION` or `DUPLICATE` item gives one urgent alert, and the same item in the next run none; an open `UNEXPLAINED_QTY` whose `held` changes alerts again, urgent; a `KNOWN_QTY_DIFF` notice is recorded once and not urgent;
  - requests reach the sink, and in LIVE_READ_ONLY the sink only records them.
- **Mutants to kill:** a release on MISMATCH; a halt set after `as_of` released; a trip on every run; a resolve on a failing run; the urgent flags swapped; the bridge holding a writer; **a release on CLEAN with an anomaly in the span; the span started after the tripping run (a trip at the engine's clock); the split exception applied to an orphan; `failed` without `STALE_INPUT`; the accounting key per run; the session from the New York date of `as_of`.**

**K8. Seams** (`test_reconcile_seams_s14p03.py`).
- The import rules of §3.2 hold, as two tests (P3-3): an AST scan pins the direct imports of every file in `velocity/reconcile/`, and a fresh interpreter that imports `velocity.reconcile` shows none of the transitive deny-list in `sys.modules`.
- `velocity/broker/keys.py` imports nothing but `velocity.broker.types` and the standard library.
- There is no `.place(`, `.cancel(` or `.amend(` call in `velocity/reconcile/`, `velocity/broker/keys.py` or `velocity/engine/reconcile_halts.py`.
- There is no `datetime.now`, `time.time` or `date.today` in `velocity/reconcile/`.
- Every new test file is added to the CI job (it runs `tests/velocity` already: check).

**K9. Docs, written with the build** (Rowan writes them; Kai checks the names). The text is in §10.

## 10. Document changes at the build

1. **ARCHITECTURE §2, the row `velocity.reconcile`:**
   - "S14 (S14-P03: `reads`, `expected`, `classify`, `invariant`, `record`, `run`, over the one matcher `velocity.broker.keys`; the engine applies it through `velocity.engine.reconcile_halts`) | reads IBKR through `BrokerReader` only and the ledger; books missing fills through `ExecutionBook`; writes `velocity.reconciliation.v1` into the ledger; triggers STARTUP, RECONNECT, DAILY | EX-1, EX-3 | fix a mismatch silently; hold a writer; send, change or cancel any order; trip or release a reconciliation halt itself (the back-fill's `ExecutionBook` still registers and resolves commission pending results, as it does today: P3-4)".
   - **The dependency line gains:** `engine → reconcile`; `reconcile → broker (reader, keys), ledger, data, risk.sellers`; `risk.sellers → broker.keys`; `engine.executions → broker.keys`; `execution → reconcile.expected`.
2. **The halt table (§3.2) and `halts.TABLE`:**
   - the `RECONCILIATION_MISMATCH` and `UNEXPLAINED_QTY` rows say "ends only through a CLEAN reconciliation (`released_by`); after an `ORPHAN_POSITION`, `FOREIGN_ORDER` or `UNEXPLAINED_QTY`, only the CLEAN run after the operator's confirmation, save an unexplained quantity a split now in the data explains (S14-P03 design §6.7)";
   - the `UNKNOWN_RESULT` row adds "an accounting error: through the reconciliation that books it (§6.8 of the S14-P03 design)";
   - the `STALE_INPUT` row's owners add "a reconciliation that failed or found the write-ahead broken (S14-P03)".
3. **ADR-018, dated change (S14-P03; PROPOSED; Juno marks it reviewed only once P1-2 is settled in its text):**
   - rule 5 gains these lines, each its own:
     - the reconciler reads only, and the engine applies its result;
     - one matcher (`orderRef`, then the recorded ids, every key agreeing, `con_id` and side checked) decides for reconciliation, risk's one-seller check and the fill bookkeeping, and a `permId` alone never matches;
     - Invariant S is checked at every reconciliation on every `con_id`, flat or short ones too, and a request that only lowers Velocity's sells is made whatever the class;
     - a `KNOWN_QTY_DIFF` is known once back-filled, under four conditions (§6.5 (3));
     - mismatch halts end only through a CLEAN reconciliation;
     - **the release rule (P1-2), its own line:** "A CLEAN reconciliation releases a mismatch halt only when no reconciliation since the halt was set listed `ORPHAN_POSITION`, `FOREIGN_ORDER` or `UNEXPLAINED_QTY`, unless the operator's confirmation, recorded after that listing, covers it, or, for an `UNEXPLAINED_QTY`, a split now in the data explains it. An anomaly that is gone by the next run still waits for the operator's record. A reconciliation that could not be recorded or applied trips `STALE_INPUT`, the operator's recorded check";
     - the record is a ledger line, appended before any halt the run trips or releases.
   - The accounting-error resolver (keyed by the contradiction) is added to the context of rule 1, with Finch's S5 rule 2 kept for commissions.
   - Rollback: revert the change and the table rows. Reverting the release rule reopens P1-2 (an anomaly that vanished reopens entries with no operator record), so it is not reverted without Juno's review and, for an auto-release, Remy's sign-off.
4. **DATA_CONTRACTS:**
   - §5: `reconciliation` moves into the ledger (§3's list of kinds), with §7's shape (`reads_complete` and `covered_through` included);
   - `expected` gains "whose ex-date session has opened by `as_of` (`pull_side` `after`)";
   - `reference price for rule P` is null here (risk's CONFIRM records it);
   - each security lists its open and completed order rows (S13-P08's baseline);
   - **§4 `open_orders_read`'s `baseline`** (P2-5): "the `reconciliation_id` of the last reconciliation whose reads were complete (`reads_complete`), whatever its result", in place of "of the last reconciliation, whatever its result"; and "in a complete reconciliation, a `con_id` absent from `securities` has `held` 0";
   - §1 `corporate_action`: a split's ratio is given as exact `"p/q"` terms, and reconciliation refuses a decimal-only row (P3-1, O-4; the loader is D2's, Quinn and Sage).
5. **§5.4's row "A quantity change no Velocity execution explains"** names its test (K4 case 3). S14-P08's coverage test reads it.
6. **ARCHITECTURE §5.3** (P3-11):
   - the `ORPHAN_POSITION` condition reads "`held` ≠ `expected` with `expected` 0 after back-filling: Velocity holds no shares in the `con_id`, whatever older intents exist (O-3)", in place of "a position with no Velocity intent". Its action keeps "no cancel of a Velocity stop that is within `held`" (P1-1 point 4);
   - the `FOREIGN_ORDER` condition adds "or an unmatched completed order or execution of the day, or a Flex row" (O-2, P2-4);
   - the CLEAN bullet adds "the reads were complete" and "Invariant S holds on every `con_id`, flat ones included".
7. **ARCHITECTURE §5.2, Invariant S's scope** (P1-1): "checked at every fill event, at every reconciliation and before every send" gains "; at a reconciliation on every `con_id` it sees, where flat or short means (a) = 0 and no Velocity sell beyond `max(held, 0)`".

## 11. Open questions and assumptions

Each item lists its owner and the interim, which always fails closed. **Answers of 2026-12-16** (from Juno's round 1 positions table) are prepended in bold; each question is kept as asked. None of these is operator-reserved (requirements §8: no money step, no risk number for real money, no new market, no spend). **Operator question: none.**

- **O-1 (Juno):** **Settled: yes, with four conditions** (§6.5 (3)): the fills are in L1, Invariant S holds, no `TERMINAL_INTENT_FILL` and no `OVER_FILL` (which, until S14-P06's REDUCE, keeps `held` within the approved quantity). Does a `KNOWN_QTY_DIFF` count as `KNOWN` for CLEAN once back-filled?
  - This note reads §5.3's "(after back-filling)" so. Without it, every late fill would cost a session's entries.
  - The stricter reading (any `KNOWN_QTY_DIFF` is a MISMATCH) is a one-line change.
- **O-2 (Juno):** **Settled: accepted, and extended** to unmatched completed orders (kind `COMPLETED_ORDER`) and unmatched Flex rows (P2-4; §6.3). It keeps rule 5's seven classes. §5.3 names no class for a foreign execution. This note uses `FOREIGN_ORDER` (kind `EXECUTION`), which makes the run a MISMATCH.
- **O-3 (Juno, Remy):** **Settled: accepted, `E1` = 0 → `ORPHAN_POSITION`**, written into ARCHITECTURE §5.3 at the build (§10.6), with "no cancel of a Velocity stop within `held`" kept there (P1-1 point 4). Its R13 false alarm now needs the operator's record under P1-2 (O-13). Where does `ORPHAN_POSITION` end and `UNEXPLAINED_QTY` begin? Here, `E1` = 0 (Velocity holds no shares in the `con_id`) is an orphan, whatever older intents exist. Both stop entries, and neither is ever sold.
  - One cost: when IBKR's position lags Velocity's own full sale (R13), the run reads `ORPHAN_POSITION`, a false alarm (K4 case 22). Round 1 said "that the next CLEAN run ends", and left S14-P04 to decide "whether an orphan already gone by then still needs the operator's record". P1-2 decides it: it does.
- **O-4 (Quinn, Sage):** **Settled: exact terms only** (`"p/q"`; P3-1, §6.2). Round 1's bound of 1000 is withdrawn. Still open: whether IBKR's position shows a split before its ex-date opens (UNVERIFIED, S17). `CorporateAction.value` is a `Decimal`, which cannot hold 1/3; until D2's loader stores `"p/q"`, every split row is refused, and its `con_id` is a MISMATCH (the source is empty today).
- **O-5 (Juno, after S17-P07):** **Settled: kept**, and a `permId`-only open order is `FOREIGN_ORDER` (P2-1). Revisit only through an ADR change after S17-P07. A `permId`-only execution (Flex's `ibOrderID`) never explains a quantity, per the task's words.
- **O-6 (Juno):** **Settled: accepted, with one source** for `seconds` and S13-P07's start rule (P3-6, §6.5 (2)); registering the knob is Atlas's item. CLEAN needs the settle period to have passed. This is Rowan's choice, and it costs up to `broker.reconnect_settle_seconds` (120 s, PROPOSED, not yet registered) at start.
  - Interim: `settle_seconds` is a constructor argument, given as 120 from code until the knob is registered (Atlas and Juno's knob-budget decision, ARCHITECTURE §5.2). The same value goes to S13-P08's read builder, and a test checks it.
- **O-7 (Juno, Kai, S14-P04):** **Settled in design, built in S14-P04:** the confirmation names the executions and which row counts, and the next run books it and resolves by `"reconciliation"` with the confirmation as evidence (§6.8; P2-6). The question was how the operator's confirmation ends an accounting error while IBKR keeps returning contradictory rows, without booking a guess. Interim: the fence stays (one pending result per contradiction), and the overdue-pending alert and the runbook name it.
- **O-8 (Juno):** **Settled: "whatever its result", for runs with complete reads only** (P2-5, §7 `is_baseline`; DATA_CONTRACTS §4 at the build). Round 1 asked whether a reconciliation is a baseline "whatever its result" (DATA_CONTRACTS §4).
  - This note keeps that rule: a run whose `H` lagged leads the next read to `UNEXPLAINED`, sized from `held`, which under-protects and never oversells (§6.4).
  - The alternative is "not a baseline while `UNEXPLAINED_QTY`", the read's own rule.
- **O-9 (Atlas):** **Agreed: Atlas adds the task; it does not block this package.** Rowan's S14-P01 note asked for a task to follow a rename end to end. K4 case 20 covers the reconciler's part; the backlog task is still to add.
- **O-10 (Kai, a P3 finding):** **Settled: fixed in this package** through the one matcher (P3-9, K2). `ExecutionBook._record`'s `by_ids` is last-wins when two intents share `order_id` + `client_id`, where `sellers._index` matches neither. Juno: an amend re-uses its stop's ids by design, so this is the normal case when `orderRef` does not come back (V13-04).
- **O-11 (Juno):** **Rejected as written** (P1-2). ADR-018 rule 5 needs the operator's record and a CLEAN re-check for an anomaly, gone or not; §6.7's release rule now says so, with one exception, a split now in the data. A change would need a dated ADR entry with Remy's sign-off (O-13). Round 1's reading: a CLEAN run releases an `UNEXPLAINED_QTY` whose difference has gone with no operator record (for example, the operator bought 50 by hand on day 1 and sold them on day 1; day 2 is CLEAN). This note read §5.3's "cleared only by … or an `operator_confirmation`" as applying while the difference stays. S14-P04's security block lifts on the same evidence ("gone and `held` = `expected`"). The block is a separate rule; it does not release a halt.
- **O-12 (Remy; new, P3-7):** (ii) bounds a full exit in the stop's OCA group by `protected − TRIM`, not by `H`, so after S14-P04's `NOT_VELOCITY` an exit never sells shares §5.3 says are never sold. Remy to confirm. Interim: the stricter bound (a larger exit is `EXIT_ABOVE_PROTECTED`, a MISMATCH).
- **O-13 (Remy, Juno; new, P1-2's cost):** an R13 lag at a reconciliation (IBKR's position not yet showing Velocity's own sale) now stops entries until the operator's record, where round 1 ended it at the next CLEAN run.
  - How often: STARTUP runs pre-open and DAILY after the close, when Velocity's orders do not fill (A2), so mainly a RECONNECT in the session. INFERRED; S17 counts it.
  - A remedy is not adopted here: wait the settle period and read once more before classifying, when a difference equals Velocity's own executions of the last settle period. It changes no release rule, but it is a new timing rule. It would go to Juno and Remy with S17's lag counts. Auto-release itself would need the ADR change P1-2 names.
- **O-14 (Juno; new, P2-4):** an unmatched completed order is `FOREIGN_ORDER` **whether it filled or not**. Juno's fix named `filled` > 0. Rowan's reading is stricter: an order someone else placed and cancelled is still someone else acting in the dedicated account (rule 5: "anything Velocity did not create"). If it gives false alarms in S17 (for example, Velocity's own completed orders IBKR lists without `orderRef` or ids, and with a `permId` the ledger lacks), narrowing to `filled` > 0 is a one-line change.
- **O-15 (Juno; new, P3-4):** a failed run trips `STALE_INPUT` (the operator's recorded check) besides `RECONCILIATION_MISMATCH`, since its classes are unknown (§6.7). The alternative, release on the next CLEAN, reopens P1-2 for exactly the run whose anomalies were lost.
- **O-16 (Kai, Juno; new, routed):** `ExecutionMoney`'s own Flex read (S13-P10, for an earlier day's pending commission) ingests Flex rows too, and P2-2's id-identity risk applies there as well (INFERRED from `executions.py`'s module text: "while an earlier day's result is pending, the Flex statement for those days"). That read is outside S14-P03: it should get the same guard, or wait for S17-P07. Atlas routes it.
- **Assumptions:**
  - **A1:** the engine runs `run()` inside its one loop, with no Velocity send during the reads (INFERRED, ADR-006; S14-P07 tests it).
  - **A2:** Velocity's orders fill only in regular hours (INFERRED from `outsideRth=false`).
  - **A3:** `reqAllOpenOrders` shows orders from TWS, IBKR Mobile and Client Portal (UNVERIFIED, Park 5, S17).
  - **A4:** today's completed orders list manual orders (UNVERIFIED, S17).
  - **A5:** Flex's `orderReference` carries Velocity's `orderRef` (UNVERIFIED, S17-P07).

## 12. Changes

- **2026-12-16, round 1 fixes** (by Rowan, after Juno's review `docs/reviews/S14-P03_JUNO_DESIGN_REVIEW_2026-12-11.md`: PASS WITH FIXES, two P1, six P2, eleven P3). PROPOSED until her round 2, a diff check of the sections named. Made on `main`, not committed by Rowan (Nova commits).
  - The sections named were edited in place, and the replaced round 1 wording is quoted below. The whole round 1 text is commit `d2b3135`.
  - No code changed. No ADR, ARCHITECTURE or DATA_CONTRACTS text changed now: their changes stay in §10, written at the build (K9), as round 1 planned and as Juno's P3-11 lists them.
  - Nothing here is the operator's answer, and no operator question arises.

  | Item | Status | Sections | The fix, in one line |
  |---|---|---|---|
  | P1-1, a sell on a flat account | FIXED | §1 (5, 7), §6.3, §6.4, §6.5 (4), §6.6, K4 case 24 and mutants | Invariant S on every `con_id` (`a` = 0 at `H` ≤ 0); a bracket child counts only its entry's filled shares; lowering requests whatever the class or problem; no cancel of a stop within `H` when `E1` is 0 or None |
  | P1-2, CLEAN released anomaly halts | FIXED | §1 (8a), §6.7, §10.2, §10.3, K7 | the span rule; trips at the record's `as_of`; the split exception; a failed run trips `STALE_INPUT`; its own line in ADR-018's change |
  | P2-1, two matchers | FIXED | §1 (4), §3.1, §3.2, §6.1, §6.3, §8, K2 | one matcher, `velocity/broker/keys.py`, for reconcile, `sellers` and `ExecutionBook`; no fall-through; a `permId` identifies only; an S13-P08 item |
  | P2-2, Flex on every run | FIXED | §5 step 4, §7, K4 case 18 | (ii) narrowed; `covered_through` sets `from`; `FLEX_ID_MISMATCH` refuses the whole statement |
  | P2-3, the wrong account | FIXED | §4, §5 step 2, K3 | `ACCOUNT_KIND` or `ACCOUNT_NOT_ALLOWED` stops the run before any back-fill; a `History` without `account_id` is refused |
  | P2-4, facts with no class | FIXED | §4, §6.3, §7, K4 cases 25, 28 | `COMPLETED_ORDER` and Flex rows as `FOREIGN_ORDER`; `TERMINAL_INTENT_FILL`, `OVER_FILL` (stricter than asked: O-14) |
  | P2-5, a failed run as baseline | FIXED (DATA_CONTRACTS §4's text at the build, §10.4) | §5 step 2, §7, K5 | `reads_complete`; `is_baseline`; absent means `held` 0 in a complete run |
  | P2-6, the latch that stays | FIXED in this design; its persistent path is built in S14-P04 (new task, §8) | header, §1 (9), §6.8, K7 | one pending result per contradiction; `RowsContradict`; task 8 closes only for a contradiction that clears |
  | P3-1, ratio bound | FIXED | §4, §6.2, K1 | exact `"p/q"` only; the bound of 1000 withdrawn; 0.333 and 0.33 refused, 30 through `"1/3"` gives 10 |
  | P3-2, §6.3 gaps | FIXED | §6.3, K4 cases 19, 26 | the `E0` row; an in-flight intent with only an execution; `WRITE_AHEAD_BROKEN` |
  | P3-3, import rules | FIXED | §3.2, §7, K5, K8 | direct imports pinned, plus a transitive deny-list; `halt_stamp` copied with an equality test |
  | P3-4, exceptions | FIXED | §1 (10), §4, §5 steps 9-10, §6.7, §10.1 | any other exception and a part-way `applied()` fail into `failed`; the order of steps; "before any halt changes" reworded |
  | P3-5, notices | FIXED | §6.7, K7 | urgent alerts for new orphans, foreign orders and duplicates now; `UNEXPLAINED_QTY` alerts again on change |
  | P3-6, settle parity | FIXED; registering the knob DEFERRED to Atlas (his item, ARCHITECTURE §5.1 rule 5) | §6.5 (2), §8, §11 O-6 | one source for `seconds`; the start at least S13-P07's `settle_floor` |
  | P3-7, Invariant S (ii) | FIXED; the bound PROPOSED until Remy confirms (O-12) | §2, §6.4, K3, K4 case 27 | `protected − TRIM`; OCA counted once only when IBKR's `ocaGroup` agrees; labelled UNVERIFIED |
  | P3-8, `check_record` | FIXED | §7, K5 | refuses a CLEAN without settle, complete reads or `held` = `expected`; `classes` recomputed |
  | P3-9, O-10 | FIXED | §6.1, K2 | `_record` books through the one matcher, so an amend's fills go to its stop |
  | P3-10, registering an accounting error | FIXED | §6.8, K7 | the calendar's session of the newest row; `CONID:<n>` for an unnamed `con_id` |
  | P3-11, §10's list | FIXED | §10.2, §10.3, §10.4, §10.6, §10.7 | the `ORPHAN_POSITION` condition, the baseline rule, P1-2's own ADR line (and Invariant S's scope) |
  | The 11 open questions | ANSWERED as Juno's table | §11 | answers prepended; O-12 to O-16 added; "Operator question: none" kept |

  Nothing is deferred in substance. Two parts go to others: the knob registration (Atlas) and the persistent accounting-error path (S14-P04, as Juno's P2-6 asks).
- **The replaced wording** (round 1; "Was"), by section:
  - **Header.** "**Package:** S14-P03, branch `wip/S14-P03`." "**Closes, once built and reviewed:** S14-P03 tasks 1-10 and its three acceptance tests; Juno's S12-P05 review P3-5 (the resolver of an accounting error)." "**Lasting choices:** four (§1, items 2, 4, 6 and 8)."
  - **§1.**
    - Item 4: "Orders, executions and intents are matched by `orderRef`, then the recorded `order_id` + `client_id`, then `permId`. A match by `permId` alone never explains a quantity."
    - Item 6: "every item is `KNOWN` once the back-fill is done (a `KNOWN_QTY_DIFF` counts as known then); … Invariant S holds on every Velocity position".
    - Item 9: "It ends only through `"reconciliation"`: a later run whose back-fill books every execution in the same time span once."
    - Item 10: "It is appended before any halt changes. It carries what S13-P08's read needs to use the reconciliation as its baseline."
    - Items 5, 7 and 8a were added.
  - **§3.1.**
    - The row "`velocity/reconcile/keys.py` | `IntentIndex`: intents, their latest state, and the three match keys (§6.1)".
    - "`split_ratio(value) -> Fraction`".
    - `invariant.py` "over `sellers.working_orders` and `stop_quantity`".
  - **§3.2.** "PROPOSED; an import-scan test pins them." "`velocity.risk.sellers` (pure helpers)". "**It may never import:** `velocity.broker.{writer,ibkr,wiring,gateway,fake}`, `velocity.risk.{engine,halts,approval}`, `velocity.engine` or `velocity.orchestrator`."
  - **§4.**
    - `class ItemKind(str, Enum): POSITION; OPEN_ORDER; EXECUTION; INTENT`.
    - `def splits(...) -> list[CorporateAction]`.
    - The `Reconciler` without `account_check` and `pending_keys`, with "Raises ReconciliationNotRecorded only when the ledger append failed".
    - `def not_recorded(self, why: str, *, at: datetime) -> Halt  # trips RECONCILIATION_MISMATCH`.
  - **§5.**
    - Step 2: "A kind that does not match the mode is the problem `ACCOUNT_KIND`. The allow-list stays risk's check (§2.1)."
    - Step 4: "(ii) a Velocity intent first sent before `session_start` is not terminal in L1a;" and "`from` is the earliest of: the session of the previous reconciliation's `as_of` (with none, the session of the ledger's first `order_intent`), the send sessions of (ii), and the sessions of (iii)."
    - Step 5: "build `IntentIndex` from L1 (§6.1), then match every open order, completed order, today's execution and in-flight intent".
    - Step 9: "The engine then calls `ReconcileHalts.not_recorded`, which trips `RECONCILIATION_MISMATCH` and releases nothing."
  - **§6.1.**
    - "`by_ids` maps (`order_id`, `client_id`), both whole numbers and `order_id` > 0, to an intent."
    - "**Order:** `orderRef` first (when non-empty), then `order_id` + `client_id` (when both are non-zero: a Flex row's 0 never matches), then `permId`."
    - "A `permId`-only match identifies an order (for `MISSING_AT_BROKER` and `UNKNOWN`, S14-P05), but never explains a quantity".
    - "`ExecutionBook` already books only executions with the first two keys".
  - **§6.2.** "That fails closed: one false alarm, released by the next CLEAN run." "**`split_ratio(value)`:** `Fraction(value)` from the `Decimal`, exactly. It is refused (`SplitRatioRefused`) unless both terms, in lowest terms, are at most `MAX_RATIO_TERM` = 1000. That catches a repeating decimal such as `0.3333333333` for 1:3, whose floor would lose a share (Quinn's 30 → 9 case)."
  - **§6.3.**
    - "For each `con_id` in IBKR's positions ∪ {E1 ≠ 0} ∪ {a Velocity order is open}".
    - The rows "`E1` is None | … | with the problem `EXPECTED_UNREADABLE`; no request; the working stop is left as it is (a mismatch never cancels a stop)" and "`H` = `E1` = 0 | no position item | n/a | flat".
    - "No match, a `KEY_CONFLICT` or an `INTENT_MISMATCH` → `FOREIGN_ORDER`."
    - "**Today's executions, from the API.**"
    - "Not seen open, not in today's completed orders and with no execution → `MISSING_AT_BROKER`."
  - **§6.4.**
    - "This applies to each `con_id` with `E1` > 0 and `H` > 0."
    - (i) "exactly one works (`sellers.working_orders`'s `protective`) and its `remaining` = `a`".
    - (ii) "a full exit whose intent's `oca_group` equals the stop intent's and whose remaining is at most `H` (Invariant S b)".
    - (iii) "all open sells together (Velocity's, counting an exit in the stop's OCA group once with the stop, plus `unmatched`) are at most `H` (SC-1)".
    - "**`ENTRY_PENDING`** (a Velocity entry still working with fills): the entry's bracket child counts as the stop for the filled shares, and (i) is checked as "the child of that decision is working". V13-05 is UNVERIFIED; S13-P09 tightens this."
    - "That gives a false `UNEXPLAINED_QTY`: fail closed, urgent, and released by the next CLEAN run."
  - **§6.5.** "(4) every position with `E1` > 0 passes Invariant S;" "(5) `H` = `E1` exactly for every `con_id`". Items (0) and (2)'s source were added.
  - **§6.6.** "**When:** only for a `con_id` with `E1` > 0, `H` > 0 and no problem naming it. Each request names the run." "`AMEND_STOP(stop intent, a)`: one Velocity stop works, its remaining ≠ `a`, and `a` > 0." "`FIX_SELLERS(intents)`: (ii) or (iii) fails. S13-P09's rules choose what to cancel; the only working stop is never cancelled (Park 5, Park 11)." "anything on an order Velocity cannot match".
  - **§6.7.**
    - "**Order of steps:** the record is appended first, then these steps run. A halt or release therefore always names a recorded run."
    - "**On CLEAN:** release every open `RECONCILIATION_MISMATCH` and `UNEXPLAINED_QTY` halt whose `set_at` ≤ `as_of`, by `"reconciliation"`, with the words `reconciliation <id> (<trigger>, CLEAN, as of <as_of>)`."
    - "No direct release then exists, not even the operator's: entries reopen only through the next CLEAN run (§5.3)."
    - "**Alerts:** a `KNOWN_QTY_DIFF` with no halt goes to the outbox, not urgent, once per run and `con_id`, … The alerts carry no side effect on decision state."
  - **§6.8.** "a run whose back-fill raised `BrokerDataError`". "the engine calls `risk.halts.pending(key=f"reconciliation/{id}", security_id=<the first con_id's name>, session=<New York date of as_of>, worst=None, counted=0, why=<the redacted refusal>, at=as_of)`". "(b) its reads cover the failed run's span: today's API read when the failed run was today, else a Flex range that includes the failed run's session". "S14-P04's `operator_confirmation` may name the key in its scope. The run after it is then still the resolver, and it records the confirmation's id as evidence." "How that run books rows IBKR keeps contradicting is open (§11, O-7)."
  - **§7.**
    - `REQUIRED` without `reads_complete` and `covered_through`.
    - "**What the ledger refuses:**" (the list without P3-8's items).
    - "**The id:** `rec-<trigger lower>-<halt_stamp(as_of)>`."
    - `flex: null | {from, to, statement_from, statement_to, known_at} , flex_needed: bool`.
    - `problems: [ {code, con_id | null, detail} ]`.
    - `order row = {order_ref, order_id, client_id, perm_id, side, type, quantity, filled, remaining, status, intent_id | null}`.
    - `settle: {seconds, start, passed}       # start = max(last reconnect, the last Unknown send of each in-flight Velocity intent)`.
  - **§8.** "| Reads, match, `expected`, the seven classes detected, CLEAN or MISMATCH, the record, Invariant S check, requests | yes | |". "| `RECONCILIATION_MISMATCH` and `UNEXPLAINED_QTY` trips and releases, and the accounting-error resolver | yes | |". "| `ORPHAN_POSITION` and `FOREIGN_ORDER` handling, the security block, `operator_confirmation` | detected and recorded only | S14-P04 |". "| `UNKNOWN` found or `ABANDONED`, events back-filled, `MISSING_AT_BROKER` and `DUPLICATE` handling | detected only | S14-P05 |". "| The REDUCE of an explained excess, rejects, partial and late fills | the `KNOWN_QTY_DIFF` class only | S14-P06 |". The proposed backlog text was added.
  - **§9.**
    - K1: "`split_ratio`: `0.5` → 1/2, `1.5` → 3/2, `10` → 10, `0.125` → 1/8 and `0.001` → 1/1000 are accepted; `0.3333333333` and `0.0009` are refused"; "100 through `Decimal("1.15")` → **115**"; "1:2 (`Decimal("0.5")`)"; the mutant "the term bound dropped".
    - K2: "**K2. `IntentIndex`** (`velocity/reconcile/keys.py`; `test_reconcile_keys_s14p03.py`)", with "by `permId` (from an `order_event`) with neither", "a `permId`-only match is marked as not explaining" and "parity: on one fixture, the index's order matches equal `sellers.matched_intents`".
    - K3: "an account of the other kind gives `ACCOUNT_KIND`".
    - K4: case 18's "a difference → Flex is called once over [the previous run's session, yesterday]"; case 19's "→ back-filled, `KNOWN_QTY_DIFF`, `expected` 0, `EVENTS_TO_BACKFILL`; MISMATCH until S14-P05."
    - K5: "every DATA_CONTRACTS §5 field is present (per security and per item)".
    - K7: "`UNEXPLAINED_QTY` trips once per newly unexplained `con_id`"; "a CLEAN run releases both kinds by `"reconciliation"`, never a halt set after `as_of`"; "`BACKFILL_REFUSED` registers `reconciliation/<id>`; a later run with a clean back-fill over the span resolves it; a later run that fails again, or whose reads do not cover the span, does not"; "a failed append gives `not_recorded`, a trip and no release"; "a `KNOWN_QTY_DIFF` notice is recorded once and not urgent".
    - K8: "The import rules of §3.2 hold." and "no `.place(` … in `velocity/reconcile/` or `velocity/engine/reconcile_halts.py`".
    - K3 to K8 gained the tests and mutants listed in the table above.
  - **§10.**
    - Item 1: "(S14-P03: `reads`, `keys`, `expected`, …)", "trip or release a halt itself", and the dependency line "`reconcile → broker (reader), ledger, data, risk.sellers`".
    - Item 2: "the `RECONCILIATION_MISMATCH` and `UNEXPLAINED_QTY` rows say "ends only through a CLEAN reconciliation (`released_by`)"".
    - Item 3: "**ADR-018, dated change of 2026-12-10 (S14-P03; PROPOSED):**" "rule 5 gains four lines: the reconciler reads only, and the engine applies its result; a `KNOWN_QTY_DIFF` is known once back-filled; mismatch halts end only through a CLEAN reconciliation; the record is a ledger line, appended before any halt changes." and "Rollback: revert the change and the table rows."
    - Item 4: "§1 `corporate_action`: a split's ratio is refused unless it is exact with terms ≤ 1000, and a loader should store `"p/q"` (O-4)."
    - Items 6 and 7 were added.
  - **§11.** O-1 to O-11 keep their questions, with the answers prepended. Replaced:
    - O-3's "a false alarm that the next CLEAN run ends (K4 case 22). S14-P04 decides whether an orphan already gone by then still needs the operator's record (as O-11 asks for an unexplained quantity)";
    - O-4's "Until D2's loader stores `"p/q"`, a ratio whose terms exceed 1000 is refused, and its `con_id` is a MISMATCH.";
    - O-10's "Make it fail closed, using `IntentIndex` or a shared helper, with a test.";
    - O-11's "This note reads §5.3's "cleared only by … or an `operator_confirmation`" as applying while the difference stays."
    - O-12 to O-16 are new.
- **For Juno's round 2:**
  - **P1-1:** §6.4 and §6.6.
  - **P1-2:** §6.7 and §10.3 (ADR-018's change stays PROPOSED until you mark it).
  - **Five choices that go beyond or beside your fixes:**
    - trips at the record's `as_of`, so the span holds the tripping run;
    - a failed run, and `WRITE_AHEAD_BROKEN`, trip `STALE_INPUT` (O-15);
    - any unmatched completed order, filled or not, is `FOREIGN_ORDER` (O-14);
    - `DUPLICATE`'s "always" read as urgent;
    - a complete run that needed no Flex moves `covered_through` (§5 step 4, INFERRED).
  - **For Remy:** (ii)'s bound (O-12), and O-13's cost.
- **Rollback:** text only; each item reverts by a reviewed text change. Reverting P1-1 or P1-2 reopens a case Juno's review shows failing: a short sale against SC-1, or an anomaly released with no operator record. So neither is reverted without her review, and P1-2 not without Remy's sign-off for any auto-release.
