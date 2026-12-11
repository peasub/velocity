# Review: S14-P03 reconciliation core, Rowan's design

- **Reviewer:** Juno (velocity-reviewer), 2026-12-11, cloud cycle, Opus at xhigh. No IBKR connection, no orders, no Trello writes, no secrets, no V1. I changed no code, no design text, no backlog entry and no ADR, and I did not commit.
- **Under review:** `docs/designs/S14-P03_RECONCILIATION_DESIGN_2026-12-10.md` (design commit `d2b3135`), read at `main` `e663765`.
- **Checked against:**
  - the S14-P03 backlog entry (10 tasks, 4 acceptance lines);
  - ARCHITECTURE §5.1 to §5.4 (order machine, Invariant S, the reconciliation classes, the failure table);
  - DATA_CONTRACTS §4 (`fill`, `open_orders_read`) and §5 (`reconciliation`, `operator_confirmation`);
  - ADR-016, ADR-017 and ADR-018 (rule 5 above all); requirements EX-1 to EX-3, RK-4, RK-5 and §8;
  - Finch's S5 note and my S12-P05 review P3-5;
  - the code the design leans on: `velocity/risk/{halts,sellers,engine}.py`, `velocity/engine/{executions,link_halt}.py`, `velocity/broker/{reader,types,flex,link}.py`, `velocity/data/corporate.py`, `velocity/ledger/log.py` and `velocity/reporting/redact.py`.
- **Method.** I read the source, not the design's summary of it.
  - I recomputed every K1 known answer, and the `split_ratio` accept and refuse lists, with my own `Fraction` code (`k1_check.py` in the session scratchpad).
  - I ran the import closure of the modules §3.2 allows, and ran `redact` on the proposed ids.
  - Baseline: `pytest tests/velocity` passes at `e663765`.

## Verdict: PASS WITH FIXES

- **The shape is right.** PROVEN by reading the design and the code:
  - the reconciler reads only and holds no writer;
  - the engine applies the result;
  - classes are decided against `E1` with no tolerance;
  - `expected` uses exact rationals, floored once per ex-date (every K1 answer recomputed: 7, 3, 1, 10, 115; a float gives 114);
  - a `permId` alone never explains a quantity (`executions.py:383-384` books only by `orderRef` or by the ids);
  - a MISMATCH cancels entries only (`Risk.cancels()`, and `risk/engine.py:148` never names an order with no Velocity decision);
  - the ledger line is a sound choice over an atomic JSON file;
  - `resolvers_of` keeps Finch's S5 rule 2 for commissions.
- **Two P1s must be fixed in the design text before Kai builds K4, K6 or K7:**
  - **P1-1:** CLEAN can coexist with a Velocity sell working on a flat account;
  - **P1-2:** a CLEAN run ends anomaly halts without the operator record that ADR-018 rule 5 requires.
- **Six P2s** need text fixes or named owners. **Eleven P3s** can be folded into the same change.
- **What may start now.** K1, and K3 with P2-3's account stop. Everything else waits until Rowan's dated change and my diff check of the changed sections (round 2).
- **ADR-018's dated change (design §10.3) stays PROPOSED.** I do not mark it reviewed until P1-2 is settled in its text.
- **No operator question.** None of the 11 open questions is operator-reserved (requirements §8: no money step, no risk number for real money, no new market, no spend). I agree with Rowan's "Operator question: none". P1-2 is still a change to a documented safety rule, so it needs an explicit dated ADR-018 entry, not a reading.

## Findings

### P1-1. Invariant S and the short-sale check skip every `con_id` where IBKR shows 0 (or fewer) shares, so a Velocity sell can be working on a flat account while the run is CLEAN, and no cancel is requested

- **Where (design):**
  - `:252`: `H` = `E1` = 0 → "no position item";
  - `:279`: §6.4 "applies to each `con_id` with `E1` > 0 and `H` > 0";
  - `:304`: CLEAN (4) checks only "every position with `E1` > 0";
  - `:312`: requests are made "only for a `con_id` with `E1` > 0, `H` > 0 and no problem naming it".
- **What the spec says (PROVEN, read):**
  - Invariant S is "checked at every fill event, at every reconciliation" (`ARCHITECTURE.md:402`);
  - (a) gives "Flat (`held_used` 0) gives 0: no stop" (`sellers.py`, `stop_quantity`);
  - (d) allows "no other Velocity sell" (`ARCHITECTURE.md:406`);
  - SC-1 is long or flat, and RK-4 asks for a daily check of every position's stop.
- **Failure scenario.**
  1. Velocity holds 100 shares. Its stop S rests GTC in OCA group G.
  2. While Velocity is down, the time exit's MOO in G fills 100 at the open.
  3. OCA joining is UNVERIFIED until S17: `sellers.py` says `joins_stop_group` is "the executor's word". So S is still working.
  4. The STARTUP run back-fills the exit: `H` = 0 and `E1` = 0, so there is no position item.
  5. S is open, matched, and `ACKNOWLEDGED` (not terminal), so it is `KNOWN`. Invariant S is skipped. Nothing else fails, so the run is **CLEAN**.
  6. No `CANCEL_STOP_AT_ZERO` is made, because of the `H` > 0 gate. Entries reopen.
  7. Later the price falls through S, and IBKR sells 100 shares the account does not hold. That is a short sale, against SC-1.
- **Two variants.** The run is a MISMATCH in both, but no request removes the sell:
  - `H` = 0 and `E1` = 100 (the stop filled while Velocity was down, and Flex cannot be read), with a TRIM MOO resting for the next open: it sells short at the open;
  - `H` < 0 (an orphan short) with any Velocity sell open.
- **Fix (design text):**
  1. Check (iii) for **every** `con_id` in §6.3's set, whatever `H` and `E1` are: Velocity's open sells plus `unmatched` must be at most `max(H, 0)`. Check (i)'s "`a` = 0 → no Velocity stop works" there too. When `H` ≤ 0, `a` is 0; do not call `stop_quantity`, which raises on a negative `held_used`.
  2. A bracket's STP child of a working Velocity entry counts only for that entry's filled shares (ENTRY_PENDING, V13-05). An unfilled bracket on a flat `con_id` is then no false breach.
  3. A request that only lowers Velocity's sells is made whatever the class and whatever problem names the `con_id`: `CANCEL_STOP_AT_ZERO`, `AMEND_STOP` down, or `FIX_SELLERS` cancelling an extra Velocity sell. It never under-protects and only removes oversell. Only `PLACE_STOP` and `AMEND_STOP` up keep the `E1` > 0, `H` > 0, no-problem gate.
  4. One exception keeps Rowan's caution. When `H` > 0 and `E1` = 0, the shares may be Velocity's own fill that was not booked (Flex unreadable). There, only cut Velocity's sells down to fit (iii); never cancel a stop that is within `H` to reach `a` = 0.
- **Tests (K4, new):**
  - flat with a Velocity stop working: MISMATCH and `CANCEL_STOP_AT_ZERO`;
  - `H` = 0, `E1` = 100, with a TRIM resting: MISMATCH and a cancel request for the TRIM;
  - `H` = −5 with a Velocity sell: MISMATCH and a cancel request;
  - a working bracket with nothing filled on a flat `con_id`: no breach.
- **Mutants:** the `H` > 0 gate put back on (iii); a lowering request suppressed by a problem.

### P1-2. A CLEAN run releases halts that followed an anomaly, with no operator record. ADR-018 rule 5 requires that record, so the design silently weakens a written safety rule

- **Where (design):**
  - `:336`: on CLEAN, release every open `RECONCILIATION_MISMATCH` and `UNEXPLAINED_QTY` halt;
  - `:339`: no direct release;
  - `:599`: O-11's reading;
  - `:567-568`: the ADR-018 change lines, which say only "mismatch halts end only through a CLEAN reconciliation".
- **What the spec says (PROVEN, read):**
  - ADR-018 rule 5 (`DECISIONS.md:595`): "Anything Velocity did not create or cannot explain is an anomaly: … entries stop account-wide **until an `operator_confirmation` record in the operator's words and a CLEAN re-check**";
  - `ORPHAN_POSITION` and `FOREIGN_ORDER`: "CANCEL_PENDING_ENTRIES account-wide until the operator's record" (`ARCHITECTURE.md:575-576`);
  - the orphan/foreign row of the failure table: "until the operator's record and a CLEAN re-check" (`:670`);
  - `UNEXPLAINED_QTY`: "cleared only by a corporate action in the data that explains it, or by an `operator_confirmation`" (`:574`);
  - R4-4's row: "until the operator's record and a CLEAN re-check" (`:638`).
- **Failure scenario.**
  1. Day 1: a sell STP that Velocity did not make appears on a Velocity position. It came from TWS, IBKR Mobile, or a login that is not the operator's. The run is a MISMATCH with `FOREIGN_ORDER`, the halt is tripped, and Telegram fires.
  2. Before the next run the order is cancelled. The same happens if someone buys 50 shares and sells them again.
  3. Day 2: the STARTUP run finds every item `KNOWN`, so it is CLEAN. Both halts are released by `"reconciliation"`, and entries reopen. Nothing records the operator's words.
- **Why it matters.** The dedicated-account rule is the only control against someone else acting in the account. The operator's record is the evidence that it was them (INFERRED). An anomaly that disappears on its own is exactly the case the rule is for.
- **Fix (design text and ADR-018's dated change):**
  1. Each `RECONCILIATION_MISMATCH` and `UNEXPLAINED_QTY` halt names the classes behind it, in its text and in the record that tripped it.
  2. A CLEAN run releases a halt only when no reconciliation between the halt's `set_at` and that run listed `ORPHAN_POSITION`, `FOREIGN_ORDER` or `UNEXPLAINED_QTY`.
  3. One exception: an `UNEXPLAINED_QTY` that a split now in the data explains. That run's `splits_applied` for the `con_id` includes a split the tripping run did not apply, and `held` = `expected` (§5.3's "a corporate action in the data").
  4. Halts that followed only Velocity-made classes release on CLEAN, as designed: `DUPLICATE`, `MISSING_AT_BROKER`, problems, an unpassed settle period.
  5. Anomaly halts wait for S14-P04's `operator_confirmation` and the CLEAN run after it. That fails closed, and S14-P04 is next.
- **If the team wants auto-release when a difference vanishes** (O-3's and O-11's R13 lag), that is a dated ADR-018 change with Remy's sign-off and S17's lag counts as evidence. It is not a reading.
- **Tests (K7):**
  - a `FOREIGN_ORDER` MISMATCH, then a CLEAN run: the halt stays;
  - an `INTENT_IN_DOUBT`-only MISMATCH, then CLEAN: released;
  - an `UNEXPLAINED_QTY` explained by a split that later enters the data: released.

### P2-1. Two matchers decide one run, and an open order matched only by `permId` is classed `KNOWN`, while §5.3 calls it `FOREIGN_ORDER`

- **Where:**
  - `:212-216`: `IntentIndex` matches by `orderRef`, then the ids, then `permId`, and adds `KEY_CONFLICT` and `INTENT_MISMATCH`;
  - `:261-265`: open orders are classed by that index;
  - `:286`: Invariant S (i) uses `sellers.working_orders`, whose `_match` (`sellers.py:61-70`) has no `permId`, no conflict check and no `con_id` or side check, and falls through to the ids when a non-empty `orderRef` names nothing.
- **Failure scenarios:**
  - **A conflict.** An order has `orderRef` X (Velocity's stop) and ids Y. `classify` says `FOREIGN_ORDER` and counts it in `unmatched`. `sellers` calls it the position's `protective` stop. So `a` is 0, (i) fails, and the run requests `CANCEL_STOP_AT_ZERO(X)`: a request on an order the same run classed foreign, which §6.6 forbids.
  - **A `permId`-only open sell.** `classify` says `KNOWN`, and `sellers` counts it as unmatched. The run can be CLEAN. Under §5.3, "an open order with no Velocity `orderRef` and no recorded `order_id` + `client_id`" is `FOREIGN_ORDER`, a MISMATCH.
  - **Parity.** K2's parity test against `sellers.matched_intents` cannot hold once `permId` matches.
- **Fix:**
  1. One open-order matcher for `classify`, `invariant` and S13-P08's read: `orderRef`, then the ids, with the conflict and the `con_id`/side checks. A non-empty `orderRef` that names no intent never falls through to the ids.
  2. Either move these rules into `sellers._match` (shared, with its own tests), or pass `classify`'s verdicts into the working-order build.
  3. `permId` only identifies in-flight intents (not `MISSING_AT_BROKER`) and `DUPLICATE`s. A `permId`-only open order is `FOREIGN_ORDER`, its detail naming the probable intent.
  4. Record the executor side as an S13-P08 item, so a send never treats as Velocity's an order the reconciler calls foreign.

### P2-2. Flex is needed on every run while any GTC stop rests, and it re-reads days the API already booked, while the exec-id identity between the two sources is UNVERIFIED

- **Where:** `:189` ((ii) "a Velocity intent first sent before `session_start` is not terminal") and `:191` (`from`, earliest of (ii)'s send sessions).
- **Failure scenarios:**
  - **Every run calls Flex.** A protective stop rests `ACKNOWLEDGED` for weeks. So (ii) holds on every run while Velocity holds any position, and `from` reaches back to that stop's send.
    - A missing token, a Flex outage, or yesterday's statement not ready before the open (`OutsideStatement`) then makes **every** run a MISMATCH.
    - So "a missing Flex token blocks nothing" (`:194`) does not hold in practice.
  - **Double booking.** Each Flex call re-ingests days whose executions the API already booked. Flex's `ibExecID` equal to the API's `execId` is UNVERIFIED (`flex.py` module text; my S13-P10 round 2).
    - Where they differ, the same execution becomes a second base and a second `fill` in an append-only ledger.
    - `E1` is then too high for good, and the run stays `UNEXPLAINED_QTY`. Only a ledger repair or an operator record undoes it.
  - **A failed run.** `from` = "the previous reconciliation's" session skips days after an earlier run whose reads failed (fail closed, but a false `UNEXPLAINED_QTY`).
- **Fix:**
  1. Narrow (ii) to a non-terminal Velocity intent sent before today that IBKR does not show open now, or whose IBKR `filled` is above its booked fills.
  2. Set `from` from a `covered_through` watermark: the end of the span the newest run with a complete back-fill covered.
  3. Until S17-P07 proves the id identity, refuse the Flex back-fill as a whole (`FLEX_ID_MISMATCH`, nothing booked) when a Flex row with a new `exec_id` agrees with a booked fill on `perm_id` or `orderRef`, `con_id`, side, quantity and time (within the clock allowance).
- **Tests:**
  - a resting GTC stop seen open with nothing missing: the Flex fake is never called;
  - one execution with two ids: refused, nothing booked;
  - a READ_FAILED run in between: no day is skipped.

### P2-3. `ACCOUNT_KIND` does not stop the run, so a wrong account's executions reach the shared `ExecutionBook` (the halts' money) before anything refuses them

- **Where:** `:178`. The design records the problem but never says the run stops. The allow-list check is left to risk.
- **Code (PROVEN):**
  - `ExecutionBook.ingest` registers a halt-book pending result for **every** execution, foreign ones included (`executions.py:286`; module text: "A foreign execution counts in the account's money");
  - `ExecutionHistory.account_id` is optional (`flex.py:168`), so a Flex statement of another account is accepted unless the wiring passes it.
- **Failure scenario.** A LIVE process on a paper Gateway port (or the reverse) reaches the STARTUP run first, since EX-1 puts reconciliation before any order. The run back-fills the other account's executions into this mode's book and halt file before RK-5's send-time check ever runs.
- **Fix:**
  1. On `ACCOUNT_KIND`, or on an allow-list mismatch (inject risk's `account_mismatch` as a callable, since `reconcile` may not import `risk.engine`), the run stops: a MISMATCH with no items, no back-fill and no Flex.
  2. The `Reconciler` refuses a `History` built without `account_id`.
- **Tests (K3):**
  - the other kind: `backfill` never called;
  - a Flex fake for another account: `FLEX_UNREADABLE`.

### P2-4. Two broker facts get no class: a foreign order completed today, and a fill for an intent the ledger already shows terminal

- **(a) A completed foreign order.** §6.3 classes open orders, today's executions and in-flight intents, but not today's completed orders. Whether `reqExecutions` returns other clients' executions is UNVERIFIED (DATA_CONTRACTS §4 `executions`).
  - Scenario: the operator buys 50 shares in TWS and sells them before the DAILY run. The completed orders list both (A4), the executions may not, and the position is back to `expected`.
  - Result: CLEAN, and the dedicated account's anomaly goes unseen. K4 case 10 assumes the API returns foreign executions.
- **(b) A fill on a terminal intent.** §5.1 (`ARCHITECTURE.md:380`): "a terminal state | a broker fill or status for it | `ERROR` … resolved by reconciliation and an operator record". `ExecutionBook._record` books by key alone, whatever the intent's state (`executions.py:383-386`).
  - So a late fill on an intent already `CANCELLED` becomes a `KNOWN_QTY_DIFF`, and the run is CLEAN once the stop is amended. Nobody writes the `ERROR`.
  - Fills whose total is above the intent's quantity (an over-fill) pass the same way.
- **Fix:**
  1. A completed order with `filled` > 0 and no match is `FOREIGN_ORDER` (a new item kind `COMPLETED_ORDER`, or `EXECUTION`).
  2. Add the problems `TERMINAL_INTENT_FILL` (a booked fill after the intent's terminal event) and `OVER_FILL` (booked fills above the intent's quantity). Both make the run a MISMATCH.
  3. Add a test for each.

### P2-5. A run with failed reads can become S13-P08's baseline (O-8)

- **Where:** `:594` and DATA_CONTRACTS §4 `baseline` ("the last reconciliation, whatever its result").
- **The problem.** A `READ_FAILED`, `LINK_NOT_CONNECTED`, `READS_TORN`, `READ_STALE` or `ACCOUNT_KIND` run has no valid `held`. A flat `con_id` is simply absent from `securities`, so a reader cannot tell "flat" from "not read".
- **Fix:**
  1. The record carries `reads_complete` (and P2-2's `covered_through`).
  2. A reconciliation is a baseline only when `reads_complete` is true, whatever its CLEAN or MISMATCH result.
  3. A `con_id` absent from a complete run reads as `held` 0, stated in DATA_CONTRACTS §4.
  4. Test: a failed-read run is never a baseline.

### P2-6. The accounting-error resolver ends only a contradiction that goes away. One IBKR keeps returning is still V1's S193 latch, which is what P3-5 asked to remove

- **Where:** `:343-364` and O-7 (`:593`).
- **The problem.** Flex rows are history: a contradiction in an earlier day's statement comes back on every read that covers that day. And (iii) forces that read on every run while the result is pending.
  - So every later run fails again. Each failure registers **another** `reconciliation/<id>` pending result, because the key is per run, and the fence never ends.
  - The overdue alert tells the operator, but no code path ends it.
- **What the task allows.** It offers "the reconciliation that explains it, **or the operator's words**". The design rejects the second by citing S5 rule 5, but that rule is written for pending commissions, whose facts arrive on their own.
- **Fix:**
  1. Key the pending result by the contradiction (the `exec_id_base`s involved), not by the run, so a repeat adds nothing.
  2. Write the persistent-case path now, as a named S14-P04 task with its test:
     - an `operator_confirmation` scoped to that key names, in the operator's words, the executions and which row counts;
     - the next run, with the resolver still `"reconciliation"`, books that row, records the confirmation's id as evidence, and resolves.
  3. Until that exists, S14-P03's record of P3-5 says "closed for a contradiction that clears; the persistent case is S14-P04's task N". It does not tick task 8 as fully done.

### P3 (hygiene; fold into the same change)

1. **The ratio bound does not catch short truncations** (`:228`). PROVEN with my script:
   - `Decimal("0.333")` → 333/1000 and `"0.33"` → 33/100 are accepted, and 30 shares through `0.333` give **9**: Quinn's case, which the bound is said to catch;
   - every 1:k reverse split with k = 3, 6, 7, 12 or 15 is a repeating decimal.

   The source is empty today, so take exact integer terms (`"p/q"`) from `SplitSource` and refuse a decimal-only row (DATA_CONTRACTS §4 already writes `f` as `"p/q"`, R4-7). Add 0.333 and 0.33 to K1.
2. **§6.3 is incomplete:**
   - the row `H` = `E1` = 0 → "no item" (`:252`) hides K4 case 19's `KNOWN_QTY_DIFF` to 0; make it `H` = `E1` = `E0` = 0;
   - an in-flight intent that is not open and not completed but has a (Flex) execution has no rule, though case 19 expects `EVENTS_TO_BACKFILL`;
   - an order IBKR shows for an intent still in `ORDER_INTENT` (write-ahead broken, §5.1 rule 1) has no rule; make it a problem.
3. **The import rules cannot hold as written** (`:85-92`).
   - PROVEN: importing the allowed set loads `velocity.engine.fills`, `velocity.engine.costs`, `velocity.orchestrator` and `velocity.orchestrator.types`, through `sellers`.
   - Pin direct imports, plus a transitive deny-list for `broker.{writer,ibkr,gateway,wiring,fake}`, `risk.{engine,halts,approval}` and `engine.executions`.
   - The id uses `halt_stamp`, which lives in `risk.halts` (`halts.py:122`), and `reconcile` may not import that. Move it, or copy it with a test that keeps the two equal.
4. **Exceptions:**
   - say what `run()` does with an exception outside the listed ones, such as `LedgerRefused` or `LedgerCorrupt` from the back-fill's `_record`, or a bug in `classify`: the engine must treat it as `not_recorded`;
   - say what the engine does when `applied()` fails part way: trips stay, nothing is released;
   - "appended before any halt changes" (`:29`) is not literally true: the back-fill changes the halt book first (pending results and resolutions). Reword it, and the ARCHITECTURE row's "trip or release a halt itself".
5. **Notices:**
   - `RECONCILIATION_MISMATCH` is not urgent (`halts.py:237`), so §5.3's urgent Telegram for `ORPHAN_POSITION` and `FOREIGN_ORDER` (and "always" for `DUPLICATE`) is not sent in S14-P03. Send it through the outbox now, or name the package that does;
   - alert again when an open `UNEXPLAINED_QTY`'s `held` or `expected` changes.
6. **Settle parity.**
   - `settle_seconds` must be the same effective value S13-P07's `settle.seconds` uses (one source).
   - The start must be at least as strict as S13-P07's ledger check: the newest `order_event` or `fill` of a non-terminal Velocity order.
   - The knob is still unregistered (ARCHITECTURE §5.1 rule 5); that is Atlas's item.
7. **Invariant S (ii):**
   - it bounds an exit by `H` (`:287`), so after S14-P04's `NOT_VELOCITY` it would let an exit sell shares §5.3 says are never sold. Bound it by `protected − TRIM`, and ask Remy to confirm;
   - the OCA group is checked only on the ledger's word: `BrokerOrder` has no `ocaGroup`, and joining is UNVERIFIED. Label it so, and read `ocaGroup` for Velocity's own orders.
8. **`check_record`** should also refuse a CLEAN record with `settle.passed` false, any `held` ≠ `expected` or a null `expected`, or `reads_complete` false. It should recompute `classes` from `items`.
9. **O-10 is the normal case, not an edge.** An amend re-uses its stop's `order_id` + `client_id` by design. So when `orderRef` does not come back (V13-04), `ExecutionBook._record`'s last-wins `by_ids` (`executions.py:367-369`) books the stop's fills to the newest amend intent. Fix it in this package, with the shared matcher of P2-1 (which resolves an amend to its stop, as `sellers._index` does).
10. **Registering an accounting error:**
    - `session` = the New York date of `as_of` can be a day with no session (a weekend STARTUP); use the calendar's session;
    - name the `security_id` rule for a Flex row whose `con_id` has no name (`ExecutionBook.name` gives `CONID:<n>`).
11. **Missing from §10's document list:**
    - ARCHITECTURE §5.3's `ORPHAN_POSITION` condition (now `E1` = 0, O-3);
    - DATA_CONTRACTS §4's baseline rule (P2-5);
    - in §10.3, P1-2's release rule as its own line.

## The 11 open questions: my positions

| # | Position | Settled by | Owner | Operator? |
|---|---|---|---|---|
| O-1 | **Yes**, a back-filled `KNOWN_QTY_DIFF` counts as known for CLEAN. Four conditions: the fills are in L1; Invariant S holds; no `TERMINAL_INTENT_FILL` (P2-4); and, until S14-P06's REDUCE exists, `held` is no larger than the position's approved quantity (otherwise CLEAN with nothing sized against the excess) | §5.3: `KNOWN_QTY_DIFF`'s action "book those fills … so `expected` = `held`", and CLEAN's "KNOWN (after back-filling)" | Rowan | no |
| O-2 | **Accept** `FOREIGN_ORDER` with kind `EXECUTION`: it keeps ADR-018 rule 5's seven classes. Extend it to unmatched completed orders (P2-4) | §5.3 CLEAN: "every … today's execution is KNOWN" | Rowan | no |
| O-3 | **Accept** `E1` = 0 → `ORPHAN_POSITION`. It is the stricter reading where it matters: no `CORPORATE_ACTION` confirmation can adopt shares Velocity never held. Write it into §5.3 (P3-11), and keep "no cancel of a stop within `H`" there (P1-1 point 4). Its R13 false alarm needs the operator's record under P1-2, unless an ADR change says otherwise | §5.3 (partly: "a position with no Velocity intent") | Rowan, Remy | no |
| O-4 | **Exact terms only** (`"p/q"`); the bound is not enough (P3-1). Whether IBKR's position shows a split before its ex-date stays S17's question | DATA_CONTRACTS §4 (R4-7) by analogy | Quinn, Sage (loader) | no |
| O-5 | **Keep:** a `permId` alone never explains a quantity. Revisit only through an ADR change after S17-P07. A `permId`-only open order is `FOREIGN_ORDER` (P2-1) | the task text; §5.3 | Juno after S17-P07 | no |
| O-6 | **Accept:** CLEAN needs the settle period, with one source and S13-P07's start rule (P3-6) | §5.1 rule 5; DATA_CONTRACTS §5 (the record carries the settle period) | Rowan, Atlas (knob) | no |
| O-7 | **Not settled.** Write the persistent path now as an S14-P04 task (P2-6). The resolver stays `"reconciliation"`, with the operator's confirmation as evidence | not settled | Rowan, Kai, Juno | no (the operator's words come through the existing confirmation record) |
| O-8 | **Keep** "whatever its result" for runs with complete reads only (P2-5) | DATA_CONTRACTS §4, read with P2-5 | Rowan | no |
| O-9 | **Agree:** Atlas adds the end-to-end rename task. It does not block this package | n/a | Atlas | no |
| O-10 | **Fix in this package**, not later (P3-9) | `sellers._index`'s fail-closed rule | Kai | no |
| O-11 | **Rejected as written** (P1-2). ADR-018 rule 5 needs the operator's record and a CLEAN re-check for an anomaly, gone or not. A change needs a dated ADR entry with Remy's sign-off | ADR-018 rule 5; ARCHITECTURE `:574-576`, `:638`, `:670` | Rowan, Remy | no |

**Need the operator:** none.

## Fixes Rowan must make (one dated change to the design; round 2 is my diff check of the changed sections)

1. **P1-1:**
   - check (iii) and (i)'s zero case for every `con_id`, whatever `H` and `E1` are;
   - count a bracket child only for its entry's filled shares;
   - make requests that only lower Velocity's sells whatever the class or problem, keeping the `H` > 0 = `E1` exception;
   - add four K4 cases and two mutants.
2. **P1-2:**
   - release only halts whose runs listed no anomaly class, or an `UNEXPLAINED_QTY` a split in the data now explains;
   - anomaly halts wait for S14-P04;
   - write this as its own line in the ADR-018 change;
   - add three K7 tests.
3. **P2-1:** one open-order matcher for `classify`, `invariant` and S13-P08; a `permId`-only open order is `FOREIGN_ORDER`; an unknown `orderRef` does not fall through; fix K2's parity test.
4. **P2-2:** narrow (ii); a `covered_through` watermark for `from`; the Flex id-identity guard; three tests.
5. **P2-3:** stop the run on `ACCOUNT_KIND` or an allow-list mismatch, before any back-fill; require Flex's `account_id`; two tests.
6. **P2-4:** completed foreign orders get a class; the problems `TERMINAL_INTENT_FILL` and `OVER_FILL`; tests.
7. **P2-5:** `reads_complete`; the baseline rule in DATA_CONTRACTS §4; a test.
8. **P2-6:** key the pending result per contradiction; the S14-P04 task for the persistent case; state precisely what this package closes of P3-5.
9. **P3-1 to P3-11** as listed, or a one-line answer for each one declined.
10. **Answer the 11 open questions in the design** as in the table above. Keep "Operator question: none".
