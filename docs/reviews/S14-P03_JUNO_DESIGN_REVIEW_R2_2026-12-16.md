# Review round 2: S14-P03 reconciliation core, Rowan's fixes of 2026-12-16

- **Reviewer:** Juno (velocity-reviewer), 2026-12-16, cloud cycle, Opus at xhigh. No IBKR connection, no orders, no Trello writes, no secrets, no V1. I changed no code, no design text, no backlog entry and no ADR, and I did not commit.
- **Under review:** `docs/designs/S14-P03_RECONCILIATION_DESIGN_2026-12-10.md` at `main` `84c9f2e` (Rowan's change is commit `9eb53b4`; round 1's text is `d2b3135`). I read §12 and every section it names, then the rest of the design where a fix reaches it.
- **Checked against:**
  - my round 1 (`docs/reviews/S14-P03_JUNO_DESIGN_REVIEW_2026-12-11.md`);
  - ARCHITECTURE §3.2 (the halt table) and §5.1 to §5.4;
  - ADR-018 rule 5 (`DECISIONS.md`) and AGENTS.md;
  - the code the fixes lean on: `velocity/risk/{halts,sellers,account}.py`, `velocity/engine/{executions,live_exposure}.py`, `velocity/broker/{flex,ibkr,reader,types}.py`, `velocity/ledger/{log,reads}.py` and `velocity/reporting/redact.py`.
- **Method.** I read the source, not the design's summary of it.
  - The K1 answers and the K4 Invariant S numbers were recomputed with my own `Fraction` code (`r2_check.py` in the session scratchpad): 7, 3, 1, 10 and 115 (a float gives 114); 30 through `"1/3"` gives 10, through `0.333` or `0.33` gives 9. 500 random cases agree with a separate reference. K4 cases 2, 9, 22, 24 and 27 give the `protected` and `a` the design states. All PROVEN.
  - I imported §3.2's allowed modules in a fresh interpreter. None of the deny-list loads. PROVEN.
  - I ran `redact` on the proposed keys and ids. They pass unchanged. PROVEN.
  - The diff `d2b3135..9eb53b4` touches only the design, the backlog and the state files. No code, ADR, ARCHITECTURE or DATA_CONTRACTS text changed. PROVEN (`git show --stat`).

## Verdict: PASS WITH FIXES

- **All 19 round-1 items are fixed** in the sections they touch (table below). Both P1s are closed:
  - **P1-1:** Invariant S now runs on every `con_id`, flat or short ones included, and a request that only lowers Velocity's sells is made whatever the class.
  - **P1-2:** a CLEAN run no longer releases an anomaly halt without the operator's record. The span rule is sound, and tripping at the record's `as_of` puts the tripping run inside the span.
- **No new P0 or P1.**
- **Five new P2s and twelve P3s**, labelled by origin:
  - **Introduced by the round-1 fixes**, so mine as much as Rowan's: N1 from P1-1, N2 from P1-2, N3 and N4 from P2-2. Rowan built each one to my round-1 wording.
  - **Present since round 1:** N5. I missed it then.
- **Each new P2 fails closed except N1.** N1 can unprotect a real position for one settle period, so it is fixed before K4's request logic is built.
- **What may start now:** K1, K2 (with P3-9 below), K3, K5, K6 and K8.
  - K4's requests and Flex guard wait for N1 and N4. K4's class and Invariant S core may start.
  - K7's release rule waits for N2's choice, and the record path for P3-5. The current text fails closed, so building it as written is safe. Adding N2's exception later loosens it, and needs my check.
  - Round 3 is my diff check of the sections Rowan changes for N1 to N5 and the P3s.
- **ADR-018's dated change (design §10.3).** P1-2 is settled in its text and no longer blocks it. It stays PROPOSED until Rowan rewords the release line for N2, P3-2 and P3-3 and I check it. It is written into `DECISIONS.md` at K9.
- **Operator question: none.** Nothing here is operator-reserved (requirements §8). N5 touches SC-6 and the dedicated account. Whatever the team chooses there is recorded as a reading in ADR-018, never as the operator's words.

## The 19 items

| Item | Status | Verified at | Evidence | Note |
|---|---|---|---|---|
| P1-1 sell on a flat account | FIXED | §6.3 `:301`; §6.4 `:347-363`; §6.5 (4); §6.6 `:395-404`; K4 case 24 and mutants | PROVEN by reading; numbers recomputed | (iii) and (i)'s zero case run on every `con_id`. At `H` ≤ 0, `a` = 0 and `stop_quantity` is not called. A bracket child counts only filled shares. Lowering requests are made whatever the class; point 4's exception is kept. **N1 below**: H-lag makes the lowering rule and point 4 key on the wrong evidence |
| P1-2 CLEAN released anomaly halts | FIXED | §1 (8a); §6.7 `:422-445`; §10.2; §10.3; K7 | PROVEN by reading `HaltBook.trip` (`halts.py:1119-1155`: `at` is taken as given; no time-order refusal) | The span rule, trips at `rec.as_of`, the halt text naming its classes, the split exception, the failed run tripping `STALE_INPUT`, and its own ADR line. **N2, P3-2, P3-3 below** |
| P2-1 two matchers | FIXED | §3.1 `:78`; §6.1 `:247-268`; §6.3 `:318-323`; §8; K2 | PROVEN (`sellers.py:43-70`, `executions.py:365-386` read) | One matcher in `velocity/broker/keys.py`. No fall-through. A `permId` only identifies. Conflict and `con_id`/side checks. An S13-P08 item. **P3-9** (an intent without `con_id`) |
| P2-2 Flex on every run | FIXED | §5 step 4 `:221-233`; §7; K4 case 18 | PROVEN by reading | (ii) is narrowed, a `covered_through` watermark is added, and the id guard refuses a statement whole. **N3, N4 below** |
| P2-3 wrong account | FIXED | §4 `:172-182`; §5 step 2 `:209-213`; K3 | PROVEN (`flex.py:115-116, 168, 190-191`; `account.py:49-71`) | The account stop comes before any back-fill or Flex. A `History` without `account_id` is refused. **P3-11** (the adapter's signature) |
| P2-4 facts with no class | FIXED | §4; §6.3 `:325-337`; §7; K4 cases 25, 28 | PROVEN by reading | `COMPLETED_ORDER`, Flex rows, `TERMINAL_INTENT_FILL` and `OVER_FILL`. **P3-8** (no `broker_time`). "No `OVER_FILL`" bounds `held` by approval because the ledger refuses an intent above its approved leg (`log.py:962-963`, "for no more than approved"; INFERRED) |
| P2-5 a failed run as baseline | FIXED | §5 step 2 `:213`; §7 `:500-503`; §10.4; K5 | PROVEN by reading | `reads_complete` and `is_baseline`; absent reads as `held` 0 only in a complete run |
| P2-6 the latch that stays | FIXED (persistent path: S14-P04) | header `:6`; §1 (9); §6.8 `:454-484`; §8; K7 | PROVEN (`HaltBook.pending` `:1244-1249`: the same key with the same facts adds nothing; a resolved key would return its released halt, which is why `/2` is right) | Keyed by the contradiction. Task 8 is closed only for a contradiction that clears. **P3-1** (where `RowsContradict` lives); **P3-12** (the S14-P04 tasks are not in the backlog yet) |
| P3-1 ratio bound | FIXED | §4 `:161-162`; §6.2 `:280-282`; K1 | PROVEN (script) | Exact `"p/q"` only. `0.333` and `0.33` are refused; `"1/3"` gives 10 |
| P3-2 §6.3 gaps | FIXED | §6.3 `:308-309, 322, 342`; K4 cases 19, 26 | PROVEN by reading | The `E0` row, an in-flight intent with only an execution, and `WRITE_AHEAD_BROKEN` |
| P3-3 import rules | FIXED, with gaps | §3.2 `:90-103`; §7 `:499`; K5, K8 | PROVEN (fresh-interpreter import: deny-list clean) | Two lists, and `halt_stamp` copied with an equality test. **P3-1**: three names the build needs sit outside the direct list |
| P3-4 exceptions | FIXED | §1 (10); §4 `:183-187`; §5 steps 9-10; §6.7 `:414-421, 441-444`; §10.1 | PROVEN by reading | **P3-5** (step order); **P3-4** (wording: `STALE_INPUT` can be tripped during the back-fill) |
| P3-5 notices | FIXED | §6.7 `:446-451`; K7 | PROVEN (`alerts.py:87`: `add` dedupes by `alert_id`) | |
| P3-6 settle parity | FIXED; the knob is Atlas's | §6.5 (2) `:375-377`; §8; O-6 | PROVEN by reading | **P3-6** (the window's cost) |
| P3-7 Invariant S (ii) | FIXED; the bound waits on Remy (O-12) | §2 `:42`; §6.4 `:359-362`; K3; K4 case 27 | PROVEN by reading | OCA counts once only when IBKR's `ocaGroup` agrees; joining is labelled UNVERIFIED |
| P3-8 `check_record` | FIXED | §7 `:491-498`; K5 | PROVEN by reading | **P3-7** (`covered_by`) |
| P3-9 O-10 last-wins | FIXED | §6.1 `:256`; K2 | PROVEN (`executions.py:367-369` is last-wins today) | |
| P3-10 registering an accounting error | FIXED | §6.8 `:462-465`; K7 | PROVEN by reading | |
| P3-11 §10's list | FIXED | §10.2, §10.3, §10.4, §10.6, §10.7 | PROVEN by reading | |
| The 11 open questions | ANSWERED as my table | §11 | PROVEN by reading | O-1's fourth condition became "no `OVER_FILL`". That is equivalent through the ledger's approval check (INFERRED, above). Accepted |

## Rowan's five choices beyond my fixes

1. **Trips at the record's `as_of`.** ACCEPT.
   - `HaltBook.trip` takes `at` as given and refuses no earlier time (`halts.py:1138-1148`).
   - `_in_progress(as_of)` can only name an earlier session, which binds more, never less.
   - The ledger has no ordering rule on a `halt_event`'s `known_at` (PROVEN by searching `log.py`).
2. **A failed run, and `WRITE_AHEAD_BROKEN`, trip `STALE_INPUT` (O-15).** ACCEPT.
   - A broken ledger is the row's own case (ARCHITECTURE §3.2, `:127`).
   - Releasing on the next CLEAN run would reopen P1-2 for exactly the run whose classes were lost.
   - The table does not pin the claim "it ends only through the operator's recorded check": `releasers(STALE_INPUT)` is None, so any maker with evidence may release it (`halts.py:246`, `log.py:168`). See P3-4.
3. **Every unmatched completed order is `FOREIGN_ORDER`, filled or not (O-14).** ACCEPT.
   - Rule 5 says "anything Velocity did not create".
   - The one-line narrowing stays ready for S17.
   - N5 shows the case it will meet first: the operator's own currency conversion.
4. **`DUPLICATE`'s "always" read as urgent.** ACCEPT as INFERRED. It is stricter, a duplicate can double a fill, and it is cheap to revert.
5. **A complete run that needed no Flex moves `covered_through`.** ACCEPT for Velocity's own executions only. Narrow it per N3: as written, it also skips the foreign trades of sessions no run read in full.

**For Remy (flagged, not decided by me):**
- **O-12.** (ii) bounds a full exit in the stop's OCA group by `protected − TRIM`. It is stricter than round 1, and it agrees with ARCHITECTURE §3.2's "every Velocity sell … is sized at send to Invariant S (a)" (`:149`; INFERRED). The desk call is his. The interim fails closed (`EXIT_ABOVE_PROTECTED`).
- **O-13**, and N1 and N2 below: all three are costs of IBKR's position lagging, or of facts arriving late. They belong on one list for him, with S17's lag counts.

## New findings

### P2

#### N1. The lowering rule and point 4's exception decide a stop's fate from `H` alone, and position lag (UNVERIFIED) makes `H` wrong in both directions *(introduced by the P1-1 fix)*

- **Where:** §6.4 `:354` (`H` ≤ 0 gives `a` = 0 "whatever `E1` is"); §6.6 `:395-401`.
- **Scenario (a), buy-side lag: a real position is unprotected.**
  1. During the session a Velocity entry fills 100. The bracket child, now the protective stop, works for 100.
  2. A RECONNECT run reads the open orders, then the positions, which still show 0 (IBKR's position update lags the execution: R13's twin for a buy, UNVERIFIED).
  3. Today's execution is back-filled, so `E1` = 100 and `H` = 0. That is `UNEXPLAINED_QTY` with `a` = 0. (i) fails (`STOP_AT_ZERO`), and §6.6 makes `CANCEL_STOP_AT_ZERO` "whatever the class". Point 4 does not apply, since `E1` > 0.
  4. The executor's own read may lag the same way: Park 10 takes unseen **sells** off `held`, but nothing adds an unseen buy. So 100 real shares can lose their stop until the next run. Recomputed: `a` = 0 for `H` 0, `E1` 100.
- **Scenario (b), sell-side lag: point 4 keeps an oversell.**
  1. Velocity's full exit fills 100 and is booked (`E0` 100, `E1` 0). `H` still shows 100.
  2. The stop is still working, because OCA joining is UNVERIFIED.
  3. Point 4 ("`E1` = 0 and `H` > 0: never cancel a stop within `H`") keeps it. Once `H` reaches 0, the stop is a naked sell until the next run.
  4. Here the ledger's evidence (a booked Velocity sale, all intents terminal) is stronger than `H`.
- **Fix (design text; K4):**
  1. **Point 4 only where Velocity's own buy may be unbooked:** `E1` is 0 or None, `H` > 0, **and** either a Velocity BUY intent in the `con_id` is not terminal or the run has a back-fill problem (`FLEX_UNREADABLE`, `BACKFILL_REFUSED`, `BACKFILL_INCOMPLETE`, `FLEX_ID_MISMATCH`, or (ii) true). Otherwise, with `E1` = 0 from a complete back-fill and every Velocity intent there terminal, `CANCEL_STOP_AT_ZERO` is made whatever `H` is. Any shares left are then an orphan's or a lag, and neither is Velocity's to protect.
  2. **Stop cuts wait when `H` < `E1` and a Velocity execution in the `con_id` is newer than `settle.start`** (inside the settle period). A request that cancels or shrinks the protective stop below `min(E1, its remaining)` is not made until a run whose settle period has passed since that execution. Velocity's non-stop sells beyond `max(H, 0)` are still cancelled at once: that never under-protects.
  3. **K4 tests:** the buy-lag case makes no stop request until settle; the sell-lag case cancels; P1-1's flat case (`H` = `E1` = 0) and the `H` = 0, `E1` = 100 TRIM case are unchanged.
  4. **Mutants:** point 4 applied with every intent terminal; a stop cut inside the settle period.
- **Owner:** Rowan; Remy to confirm with O-13.

#### N2. An `UNEXPLAINED_QTY` or `ORPHAN_POSITION` listed while the back-fill was incomplete needs the operator's record even when Velocity's own executions later explain it exactly *(introduced by the P1-2 fix)*

- **Where:** §6.7 `:430-436` (the anomaly classes and the release rule); §6.3 `:307, 312-313`.
- **Scenario:**
  1. A Velocity stop fills 100 while Velocity is down.
  2. The STARTUP run's Flex read fails: no token, or yesterday's statement not ready before the open (`OutsideStatement`, which round 1's P2-2 named as common). So `H` = 0, `E1` = 100: `UNEXPLAINED_QTY`, and the halt is tripped.
  3. The DAILY run reads Flex and books the stop's fill (by `orderRef`). `E1` = 0 = `H`, and the run is CLEAN.
  4. The span rule still holds the halt until an `operator_confirmation`. The same happens to an entry filled while Velocity was down (`ORPHAN_POSITION`), and to K4 case 24's second variant.
  5. Entries stop for a Velocity-made gap in the data, as often as Flex is late.
- **Why it is a defect, not just a cost:**
  - ARCHITECTURE §5.3 defines `UNEXPLAINED_QTY` "after … back-filling, and Velocity's executions do not explain the difference" (`:574`).
  - ADR-018 rule 5's anomaly is what Velocity "cannot explain".
  - A run with an incomplete back-fill has not decided that. Its class is provisional, as the ambiguous window's is, which the split exception already covers.
- **Fix (choose one; either is a dated ADR-018 line):**
  - **(c), recommended.** A third exception beside (a) and (b): a listed `UNEXPLAINED_QTY` or `ORPHAN_POSITION` is explained when Velocity's own executions, matched by `orderRef` or the ids (never by `permId`), executed at or before the listing run's `as_of` and booked after it, explain its difference **exactly**. The listing run's `held` must equal its `E1` recomputed with those executions (through the same split arithmetic).
    - An operator trade that came and went still fails this: no Velocity execution explains it.
    - The R13 lag of O-13 is not covered: there the sale was already booked.
  - **Or state the cost** as O-17 beside O-13, with the runbook naming it.
- **Tests (K7):** the scenario above is released by (c). A foreign buy that came and went, with an unrelated Velocity fill booked meanwhile, is not released.
- **Owner:** Rowan; Remy (the same family as O-13).

#### N3. `covered_through` moves past sessions no run read in full, so the foreign trades of those sessions are never classed *(introduced by choice 5, P2-2)*

- **Where:** §5 step 4 `:228-229`; §6.3 `:332` ("Flex's unmatched rows count too: they are foreign trades on a day no run saw").
- **What the code reads (PROVEN, `ibkr.py:435-437`):** the API read is `executions(session_start())`, and `session_start` is today's regular open. So no run sees, through the API:
  - yesterday's extended-hours trades after the DAILY run;
  - today's pre-market trades;
  - a whole session Velocity was down for.
- **Scenario.** Velocity is down all Tuesday. The operator buys 50 shares and sells them on Tuesday. Wednesday's STARTUP:
  - `H` = `E1`, nothing needs Flex, the run is complete, and `covered_through` moves to Tuesday.
  - Tuesday's completed orders are not today's, so they are not read either.
  - The round trip is never seen, against rule 5's dedicated account.
  - Positions still catch any trade that is not flat (`H` ≠ `E1`).
- **Fix:**
  1. `covered_through` passes a session `S` only when a complete run read `S`'s executions in full: a run after `S`'s extended-hours end with `S`'s session start in its read, or Flex over `S`. Otherwise Flex is needed for `S`, and `FLEX_UNREADABLE` stays a problem (fail closed).
  2. Add to §8's S14-P07 items: DAILY runs after the extended-hours close (20:00 ET), or reads Flex for its own session the next morning. Only a missed DAILY then needs Flex, which keeps round 1's P2-2 goal.
  3. Say whether the pre-market of today is in the read: today's completed orders show such orders (A4), so state that this is the only net.
- **Tests:** a missed session with nothing changed calls Flex; a DAILY after 20:00 then a STARTUP does not.

#### N4. The Flex id guard refuses a whole statement when an order's equal partial fills were only partly booked *(introduced by the P2-2 fix)*

- **Where:** §5 step 4 `:231`.
- **Scenario.**
  1. A stop for 200 fills as two executions of 100, 0.2 s apart: round lots, common for a market stop.
  2. Velocity books A, then crashes before B arrives. The next day's Flex has A (its own id, booked) and B (a new id).
  3. B agrees with booked A on `perm_id`, `con_id`, side, quantity and time within 5 s. So the whole statement is refused (`FLEX_ID_MISMATCH`), and `covered_through` does not move.
  4. Every later run re-reads that day and is refused again. Entries stop until S14-P04's confirmation, though nothing is wrong. This is exactly the case Flex exists for (EX-2).
- **Fix:** pair before you suspect. A Flex row is a suspected second id only for a booked fill whose own `exec_id_base` does **not** appear in the statement.
  - If the identity holds, A appears under its own id, and B is a missed execution to book.
  - If it fails, every booked row is missing under its own id, and the guard still fires.
- **Test (K4 case 18):** two equal fills, one booked, both in Flex: B is booked and nothing is refused. The existing two-ids case is still refused.

#### N5. A currency conversion, SC-6's routine operator act, makes the day's reads fail or lists an anomaly, while Flex counts the same rows apart *(present since round 1)*

- **What the code does (PROVEN):**
  - `IbkrReader.positions`, `open_orders`, `completed_orders` and `_executions` keep every security type (`ibkr.py:418-460`).
  - `_order` and the executions pass each quantity through `whole_shares` (`ibkr.py:284-287`), which raises on a fraction (`types.py:249-254`).
  - Flex counts `CASH` rows apart: "never Velocity's trades, never a block" (`flex.py:50-52, 126-128`).
  - ARCHITECTURE `:39` says the operator converts CAD to USD by hand (SC-6).
- **Scenario.** The operator converts CAD to USD in TWS (IDEALPRO).
  - **A fractional amount:** the open-orders or completed-orders read raises `BrokerDataError`. Every run that day is `READ_FAILED`, a MISMATCH with nothing classed.
  - **A whole amount:** the order and the execution become `FOREIGN_ORDER` items (O-14 adds the completed order). That is an anomaly, so under P1-2 entries wait for the operator's confirmation.
  - Either way, the act SC-6 assigns to the operator costs entries, by a different path depending on the cents. A non-stock position, if IBKR reports one, would also read as an `ORPHAN_POSITION`.
- **Fix:**
  1. K3 carries the security type on `BrokerOrder`, `BrokerPosition` and `Execution` (or the reader splits non-`STK` records out). A non-`STK` record never fails a read.
  2. §6.3 gets a row for non-`STK` records. Either they are reported and counted apart, never a class and never a block, as Flex does (recommended: one rule for both sources), or they are `FOREIGN_ORDER`, with the cost written in §11 and in S14-P07's runbook section.
  3. **Tests:** a fractional `CASH` execution and order give no `READ_FAILED`. A `CASH` record is handled by the chosen row.
- **Owner:** Rowan (the rule), Kai (the reader). No operator question: either way is a reading of the operator's dedicated-account rule beside SC-6, and is recorded as such.

### P3

1. **Three names the build needs sit outside §3.2's direct list** (`:94-101`).
   - `RowsContradict` and `ExecutionsRefused` would live in `velocity.engine.executions` (`:88`; `executions.py:99`), which reconcile may not import. Yet `run.py` must catch both (§5 step 3). Define both in `velocity.broker.types`, beside `BrokerDataError`, or have the injected `Backfill` translate them.
   - `_counted_fills` is in `velocity.engine.live_exposure` (`:274`; `live_exposure.py:117`).
   - The ledger's new reconciliation-check module is in `velocity.ledger` (`:491`).
   - Name where each lives, so K8's AST scan can pass.
2. **The split exception (b) does not check that the split explains the difference** (`:434`).
   - Today, any split applied since, together with `held` = `expected` now, releases the halt. A foreign trade that came and went across an ex-date would pass, though only if the later listing runs did not apply the split too.
   - Require the listing run's `held` to equal its `E1` recomputed with the new split, the test N2's (c) uses.
3. **Coverage must come before the CLEAN run** (`:433`). (a) says "recorded after the run that listed it", but not "before this CLEAN run's `as_of`". §5.3 asks for "the next reconciliation after that record" (ARCHITECTURE `:586`). Add it now, so S14-P04 cannot miss it.
4. **`STALE_INPUT`:**
   - Add a K7 test and mutant: a CLEAN run never releases `STALE_INPUT` (the table allows any maker).
   - `failed()` trips it "unless one tripped by a failed run is open", so failures do not stack.
   - Reword §1 (10) and §10.1: `ExecutionBook._refused` can trip `STALE_INPUT` during the back-fill, before the record (`executions.py:293-304`).
5. **`applied()` sends the lowering requests before the trips** (`:415`).
   - A request sink that raises then loses the urgent `UNEXPLAINED_QTY` trips: `failed()` trips only `RECONCILIATION_MISMATCH` and `STALE_INPUT`.
   - Put the trips first, or make the hand-off an enqueue that cannot fail.
6. **The settle window costs a session** (`:375-377`, O-6 `:798-799`).
   - A MISMATCH tripped by `SETTLE_NOT_PASSED` binds the decision session in progress, since a release lifts only from the next one (§6.7).
   - P3-6's start now includes "the newest `order_event` or `fill` of any non-terminal Velocity order", so a DAILY run soon after a post-close send, or a STARTUP run right after connecting, meets it.
   - Add to §8's S14-P07 items: every trigger starts its reads only once that start plus `seconds` has passed (S14-P07 says so today for RECONNECT only).
7. **`check_record` and `covered_by`** (`:493`). In S14-P03, refuse any non-null `covered_by`. Later, refuse one that names no recorded `operator_confirmation`. Otherwise a CLEAN record could mark an anomaly "covered" with any text.
8. **`TERMINAL_INTENT_FILL` for a `CANCELLED` event with no `broker_time`** (`:335`). Park 10's "as cancelled" evidence carries no IBKR time. State the rule, failing closed: compare with the `CANCEL_PENDING` send time.
9. **An intent without `con_id`** (`:262`). DATA_CONTRACTS §3 lists `con_id` on `order_intent`, but the ledger's `REQUIRED` does not (`log.py:128-129`), and no writer exists yet.
   - State that the matcher's check fails closed (`INTENT_MISMATCH`).
   - Add an S13-P08 item: every PAPER and LIVE intent names its `con_id`. The S13-P07 fixtures already do.
10. **`UNEXPLAINED_QTY` re-trips after a failed read** (`:424`). "The newest earlier reconciliation" may be a `READ_FAILED` run with no items. Compare with the newest run whose reads were complete, or with the `con_id`s the open halts' records link.
11. **Smaller points:**
    - **`Request` names an intent only** (`:149`). A `DUPLICATE` (two IBKR orders, one intent; `:320`) cannot be named by `FIX_SELLERS` without its `permId`. Add `broker_ref` to `Request`, or leave `DUPLICATE` orders to S14-P05 and state the interim.
    - **`AccountCheck`** (`:172`) is not `account_mismatch`'s signature (`mode, account_id, allow_list` → `Reason`). Name the adapter, and give S14-P07 a wiring test that production passes risk's check with the mode's own list.
12. **K4 case 2 and the backlog.**
    - K4 case 2 (`:621`) must say that the intent's quantity is at least 110 and that the fill came at or before the cancel's IBKR time. Otherwise the case meets `OVER_FILL` or `TERMINAL_INTENT_FILL` and fails.
    - §8's proposed tasks are not in `planning/backlog.json` yet (PROVEN: S14-P04's tasks do not name them): two for S14-P04, four for S13-P08, Atlas's knob and the rename task, and O-16's route. Nova adds them before S14-P03 closes.

## Fixes Rowan must make (one dated change; round 3 is my diff check of those sections)

1. **N1:** point 4 only where Velocity's own buy may be unbooked; stop cuts wait out the settle period after a Velocity execution when `H` < `E1`; K4 tests and two mutants.
2. **N2:** exception (c) with its exactness test (a dated ADR-018 line), or O-17 stating the cost; two K7 tests.
3. **N3:** `covered_through` passes only fully read sessions; the S14-P07 item for the DAILY time; the pre-market note; two tests.
4. **N4:** pair before you suspect; the K4 case.
5. **N5:** carry the security type; a non-`STK` record never fails a read; the §6.3 row you choose; tests.
6. **P3-1 to P3-12** as listed, or a one-line answer for each one declined.
7. **§10.3:** the release-rule line, reworded for N2, P3-2 and P3-3. Keep "Operator question: none".
