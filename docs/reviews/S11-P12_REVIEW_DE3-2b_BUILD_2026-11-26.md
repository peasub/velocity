# Review: S11-P12 DE3-2 (b) build, round 1

- **Reviewer:** Juno (velocity-reviewer), 2026-11-26. I did not write the design or the build. No IBKR, no orders, no Trello writes, no secrets, no V1.
- **Under review:** Kai's `8755df3` on `wip/S11-P12` ("DE3-2 (b) build: outcomes for HOLD, TRIM and EXIT"), against the design `docs/designs/S11-P12_DE3-2b_HELD_OUTCOMES.md` and my round 2 (`docs/reviews/S11-P12_REVIEW_DE3-2b_ROUND2_2026-11-25.md`, PASS at `188975e`).
- **Read:** every changed line of the 6 production files (`velocity/ledger/outcome.py`, `velocity/engine/outcomes.py`, `journal.py`, `outcome_writer.py`, `runner.py`, `velocity/orchestrator/types.py`), the new test file, the 5 edited tests, and the DATA_CONTRACTS, PARITY and design edits.
- **Method:** my own scripts, in my scratchpad (not committed):
  - `juno_build_known.py`: the known answers, with no Velocity import (my own IBKR Fixed costs, my own HOLD walk, the XNYS calendar from `exchange_calendars`);
  - `juno_compare.py`: compares them with the builder's records;
  - `juno_mutants.py`, `juno_mutants2.py`: mutants, run on a `git archive` copy of `8755df3`;
  - `juno_parity.py`: HOLD outcomes against the simulator, with the real exit.v1;
  - `juno_probe_*.py`: one record per finding.

## Verdict: PASS WITH FIXES

- **No P0, P1 or P2.**
  - K0 to K6 are built as the design says.
  - Every K1 figure and all 13 K3 cases match my own code.
  - HOLD outcomes match the simulator's own sales.
  - No new look-ahead; the money is all Decimal; the order path is untouched.
  - Both suites pass.
- **Five P3s (below).**
  - Kai applies them on this branch, with no design round.
  - I diff-check them, and then the branch may merge.
  - The most important is P3-B2 (6): the commonest real HOLD state, a stop raised above the current close, has no test.
- **Kai's four deviations: all confirmed** (below). The first and second each come with one P3 (B3 and B1).

## Known answers: recomputed (PROVEN)

- **Method:** `juno_build_known.py`, with no Velocity code:
  - costs: IBKR Fixed as `costs.py` documents it (0.005 a share, $1.00 minimum, 1% cap; SEC, TAF outside the holiday, CAT; slippage the larger of 10 bp and half a tick);
  - `held_return`: (q × sale after slippage − fees) / (q × mark) − 1, rounded half up to 6 places;
  - the HOLD walk: step 1's as_of ratchet; then at each session the time limit or the last open, the stop (gap at the open, else at the level on the low), and the close ratchet;
  - the time limit's session: found by stepping exit.v1's closes, not by the design's formula.
- **K1** (`held_return`, mark 100.00), all equal to the design and the build:
  - q 10: 0.097880 at 110 on 02-06, −0.022000 at 98 on 02-03, −0.031990 at a 97 stop on 02-04, −0.071950 through a gap at 93;
  - q 4: −0.023505 at 98, 0.096375 at 110.
- **K3:** all 13 of the build's cases equal mine, path and three returns (`juno_compare.py`: 0 mismatches), including:
  - **the time limit:** STP 95, plan 20, `sessions` 18: TIME_LIMIT at 101.00 on 02-05, **0.007970**;
    - `sessions` 17: TIME_LIMIT on 02-06, 0.097880;
    - `sessions` 10: the limit falls on 2026-02-18, past the window: HORIZON, 0.097880;
    - `sessions` 20: at the limit (refused).
  - **the as_of ratchet:** TRAIL 93/5, S1 low 94.50: STOP at 95.00 on 02-03, **−0.051970**. With step 1 skipped: 97.00 on 02-04, −0.031990.
  - TRAIL 95/5: STOP 97 on 02-04, −0.031990. STP 95: HORIZON 0.097880.
  - The gap: 93.00 on 02-03, −0.071950, equal to `sell_next_open`'s.
  - STP 95 with 02-06's low at 94: HORIZON 0.097880.
  - EXIT: −0.022000 / −0.022000 / 0.097880. TRIM of 4: −0.023505 / −0.023505 / 0.096375.
  - The kept censorings: NEXT_OPEN −0.022000, STOP −0.031990, TIME_LIMIT 0.007970.
- **K5 and K2's other figures** (by hand):
  - the writer test's HOLD 0.099778, EXIT −0.000220 and TRIM −0.000520 (no slippage, TAF holiday);
  - the parity HOLD at S1, −0.050971 (968.01 / 1020.00).

## K0 to K6 against the design

- **K0 (PROVEN, my own grep):**
  - nothing outside tests calls `write_outcomes`;
  - outside tests, `AppendLog.append` is called only at `velocity/risk/engine.py:407` (`KIND` = `"risk_review"`), `velocity/ledger/log.py:550` (`"ledger_adopted"`) and `velocity/engine/outcome_writer.py:240` (`"outcome"`);
  - `scripts/trello_sync.py:1149`'s `self.log` is a list.
  - So the dated v1 amendment is right. The ledger refuses a repeated `decision_id` (`log.py:60`), so the writer's new `total == past + before` is safe.
- **K1:** `held_return` shares `_proceeds` with `net_return`, and `net_return` is unchanged. A mark of 0, below 0, or NaN is refused.
- **K2:**
  - `WorkingOrder.level` is the last field, defaulting to None. `SimExecutor.working_orders` fills it from `stop_level`.
  - `position_of` is called in `run()` before `risk.review`, and reads only `ctx`.
  - The level is the one before the ratchet, since `working_orders()` builds `ctx` before `submit` and `on_close` (`runner.py:877-910`, read).
  - Only `SimExecutor` builds a `WorkingOrder`. Nothing but the journal reads `level`, so decision state is unchanged.
- **K3:**
  - `_terms` runs before any bar is read, so a limit is never censored.
  - `_hold` follows the design's steps 1 to 4. `limit_at = hold_sessions − sessions` is the window index of the open `hold_sessions − sessions + 1` sessions after `as_of` (checked against exit.v1, `exits.py:158-166`).
  - The mark bar is in `_whole`, and in `bars_known_at`.
- **K4:**
  - The `HELD_ON_BARS` branch implements rules 1 to 11.
  - The `PROPOSED_LEGS_ON_BARS` branch refuses a `mark` or a `position`.
  - `FIELDS`, and so `REQUIRED["outcome"]`, gains `mark` and `position`. `REQUIRED["decision"]` is unchanged, as §3a asks.
- **K5:**
  - `Tally.by_action` reconciles each action and their sum.
  - `waiting` reads the mark bar for a held decision. A missing mark is `AWAITING_REPAIR`, never `END_BAR_PENDING` (CCC in the test).
  - `Defect.limit` names the limit.
- **K6:** DATA_CONTRACTS §3, the three module docstrings and PARITY.md match the code. See P3-B4 for the stale lines.

## Round 2's P3s: closed

- **P3-R2-1:** closed.
  - `position_of` names what it could not read in `unreadable`.
  - A null working sell is refused, never skipped. A plan it cannot copy is "unreadable", never "no plan", and a missing `Held` makes the plan unreadable too.
  - The builder and the ledger both refuse such a snapshot; tested.
- **P3-R2-2:** closed.
  - The reader contract (a finite Decimal or None) is in `WorkingOrder`'s docstring and PARITY.md.
  - The test asserts that None hashes and a float is refused.

## Kai's four deviations

1. **TRIM and EXIT refused only when their shares are unreadable (`EXIT_READS`): confirmed.**
   - The design's §2 says "a snapshot field it needs", and §3a's "Until S14" names only HOLDs.
   - A TRIM's or EXIT's measure reads nothing of the snapshot but `quantity`, so no null can be misread as "no stop" or "no plan" in the measure. That was P3-R2-1's concern.
   - It keeps PAPER exits measurable before S14 (OR-3's evidence on the exit rules).
   - The condition: the misreading moves to summaries (P3-B3).
2. **The ledger holds a HOLD to the builder's limits: confirmed.**
   - It fails closed, and it accepts every record the builder makes (the 13 measured and 6 censored test records all append).
   - The same principle is not applied to a TRIM's or EXIT's leg shape in a censoring (P3-B1).
3. **Named limit codes (`HELD_LIMITS`, `OutcomeRefused.limit`, `Defect.limit`): confirmed.**
   - The codes are validated: a limit is never given with a censoring reason.
   - `STOP_FIRED_WORKING` is told apart by code, as P3-6 asked.
   - All 9 codes are reachable and tested.
4. **The new `Tally` shape (`total`, `by_action`, `OTHER`; `held` removed): confirmed.**
   - It is §4d's shape, with `total` made explicit (my P3-5).
   - Nothing outside the writer and its tests reads `Tally.held` (grep).

## Mutants (PROVEN, `juno_mutants.py`, `juno_mutants2.py`)

- **102 applied; 94 killed. 8 survived:**
  - 6 are real test gaps, listed in P3-B2;
  - 1 repeats one of those (the bool quantity);
  - 1 is equivalent: `_as_stored`'s refusal. An unstorable value never equals the decision's stored snapshot, so the next check refuses it anyway.
- **What I killed:**
  - all 40 removals of a new `_need` check in the ledger;
  - all 13 `_terms` refusals made no-ops;
  - 8 of 11 conjunct and off-by-one mutants in the ledger (for example: one stop only; exact shares; level set; `sessions < hold` made `<=`; the limit's index off by one; a HOLD's unreadable narrowed to its shares);
  - 11 of 14 builder mutants (for example: step 1 skipped; no daily ratchet; no time limit; the TIME_LIMIT label; the limit off by one; `>=` made `>`; the mark bar not checked; other sells ignored; `stop_fired` not refused);
  - 7 of 7 in the snapshot (for example: a mutant that lets `position_of` raise; a float kept; a missing `Held` or unreadable plan not named; buys counted as sells);
  - 2 of 2 in the runner (no `level`; no snapshot);
  - 8 of 8 in the writer (the mark in `waiting`, `limit` dropped, each `by_action` count, each part of `reconciles`).
- Kai's "all 42 removal mutants killed" holds for whole-check removals. The survivors are single conditions inside a check, which the design's K4 also covers ("a mutant that removes any one check fails a test").

## Parity with the simulator (PROVEN, `juno_parity.py`)

- **The setup:** a backtest with the real `ExitRules` (exit.v1, plan of 6 sessions, TRAIL 4.00) deciding every held close. Each HOLD and EXIT is measured at horizons 3 and 10.
- **Rising market:** exit.v1 sells at the time limit, at 127.50 on 02-11.
  - Every HOLD whose window reaches 02-11 is measured `TIME_LIMIT` at that open, that price. The others are `HORIZON`.
  - The EXIT is `NEXT_OPEN` at the same fill.
- **Rise, then fall:** the trailing stop sells at 121.00 on 02-10.
  - Every HOLD whose window holds 02-10 before its last session is measured `STOP` at that fill.
  - One HOLD whose `end_session` is 02-10 is sold at that open instead (HORIZON, 122.00), as DE3-3 says. My first checker flagged it: my checker's error, not the code's.
- So the HOLD's path is the account's path, stop and time limit alike, including stops raised by earlier, higher closes. The suite has no such case (P3-B2, item 6).

## Leakage, money, safety

- **Leakage (PROVEN by reading, and by tests):**
  - the snapshot is a copy of the close's `ctx`, known at `created_at`, and its `level` is before that close's ratchet;
  - the mark is the decision's own close;
  - the mark bar's `known_at` joins `bars_known_at` (my probe: a mark bar corrected later is named there);
  - no outcome is measured before `end_session` closes.
- **Money (PROVEN):**
  - every price and return is a Decimal; `held_return` quantizes half up to 6 places;
  - the snapshot keeps Decimals as text, nulls a float (named in `unreadable`), and the state ref refuses a float.
- **Safety (PROVEN):**
  - no change to `velocity.broker`, risk, approvals or submit;
  - `position_of` never raises (tested with a raising `_snapshot`; my mutant that narrows its `except` is killed);
  - the REDUCE sale at the same close is still reviewed and submitted (K2 test);
  - the snapshot refuses account-shaped text, through `canonical`;
  - nothing here places, changes or cancels an order. No P0.

## Suites (PROVEN, run on `8755df3`)

- `tests/`: 3791 passed, 13 skipped (4:18).
- `resources/tests`: 292 passed, 1 skipped.
- `py_compile` is clean on the 7 changed Python files. `trello_sync.py --check`: backlog OK.

## Findings (all P3)

### P3-B1: the ledger checks a TRIM's or EXIT's legs only when a return is priced

- **Where:** `velocity/ledger/outcome.py:564-571` (`_held_size`), called only for a measured outcome or a kept path (`:668`, `:643`). A censoring that keeps no path checks only `_position` (`:733-734`).
- **Failure scenario:**
  - A hand-built or mis-wired censoring, with no kept path, of a decision the builder refuses as a named defect is accepted: a TRIM of every share, an EXIT of fewer, a LMT EXIT, or an EXIT with two legs.
  - The defect becomes a censoring, counted by reason. §2 says "never a censoring; fail loud", and this is the case Kai's deviation 2 closes for HOLDs.
  - The builder never makes such a record, so only an edited record reaches it.
- **Evidence:** PROVEN (`juno_probe_censor.py`). The builder refuses all four (`EXIT_SIZE`, `EXIT_NOT_MOO`, `EXIT_LEGS`), and `check_outcome` accepts all four as `CENSORED`.
- **Fix:**
  - Move the exit-leg checks (one MOO exit leg; an EXIT's quantity is `position.quantity`; a TRIM's is below it) into `_position`, which runs for every held record, so `_held_size` keeps only the record's own quantity and basis.
  - Add one test with the four cases.

### P3-B2: six single conditions have no test (mutants survive; the code is right)

Each mutant passed both test files. My probes show the code refuses or computes the right thing today, so nothing is wrong now, but a regression would pass CI.

1. **`held_return`'s int check** (`ledger/outcome.py:193`).
   - A bool quantity (`True == 1`) passes `_held_size`'s `quantity == held` for a 1-share position, and is refused only here.
   - Test: `held_return(True, …)` raises.
2. **"Protective only"** in the ledger's HOLD limits (`:537`).
   - A single `exit`- or `stop_fired`-leg STP with a level, for exactly the shares held, is refused only by `s["leg"] == "protective"`. The test's `fired` sell also has kind MOO and no level, so other conditions catch it.
   - Test: that one sell.
3. **A STP's `stop` sale exactly at its level** (`:627`).
   - "stp sold over its level" is caught by `<= level`. A `stop` sale under the level (96.50 at a 97.00 stop) is refused only by the exactness check (my probe: refused).
   - Test: that sale.
4. **The mark bar's `known_at` in `bars_known_at`** (`outcomes.py:513`, my round-1 P3-2).
   - Every fixture's mark is known before `end_session`'s close.
   - Test: a T bar corrected at 02-09's close, read at 02-09 (my probe: `bars_known_at` = 2026-02-09 21:00 UTC).
5. **A held EXIT or TRIM censored with `entry_session`'s bar missing** (`outcomes.py:525`).
   - Without the guard, `_sale` reads a None bar, an `AttributeError` that would end the writer's run.
   - Test: an EXIT with 02-03 missing censors as `MISSING_BAR`, keeping nothing, mark null (my probe: so it does).
6. **A high-water mark above the mark's close** (`outcomes.py:387`, `high_water = level + trail`). **Do this one first.**
   - In every fixture `level + trail` is at or below T's close, so step 1's `max` hides a wrong high-water.
   - In real HOLDs a stop raised by an earlier, higher close is the common case (a pullback). My parity run covers it; the suite does not.
   - Known answer (mine, equal to the build's): TRAIL level 97.50, trail 5.00, the base fixture. The stop rests at 97.50 and S1's low of 96.00 sells there: STOP at 97.50 on 02-03, **−0.026995**. The mutant gives 97.00 on 02-04, −0.031990.
   - Better still, add a version of `juno_parity.py`'s exit.v1 backtest (rise, then fall) to the suite.

### P3-B3: in a measured TRIM or EXIT, `plan: null` no longer means only "no plan"

- **Where:** DATA_CONTRACTS §3, `position`: "`plan` (that BUY's exit plan, null only when it carried none)", and the "For summaries" bullet. Design §3a: "a study can filter on it".
- **Failure scenario:**
  - With deviation 1, a TRIM or EXIT is measured with `opened_by`, `sessions` or `plan` unreadable: null, and named in `position.unreadable`. The build's own test shows it, a PAPER executor before S14.
  - A summary that reads `plan` null as `NO_EXIT_PLAN`, or `sessions` null as "not known to the rules", misclassifies those exits. This is P3-R2-1's confusion, moved from the measure to the summary.
- **Evidence:** PROVEN (`test_a_trim_or_exit_reads_only_its_shares_of_the_snapshot_p3_r2_1` measures such an EXIT and TRIM); the misreading is INFERRED.
- **Fix:**
  - DATA_CONTRACTS: "`plan` … null and not named in `unreadable` only when it carried none".
  - Add one rule for Quinn (DATA_CONTRACTS "For summaries", design §5): a field named in `position.unreadable` is unknown, never absent. Clustering falls back to `security_id`, and a filter on `plan` or `sessions` excludes or flags those records.

### P3-B4: stale text

- **The design's header** (lines 3-4) still says "Status: PROPOSED … her diff check is pending. Nothing here is built" and "Scope: design only", while §9 records round 2's PASS and the build.
  - Fix: add one dated status line under the header (round 2 PASS at `188975e`; built at `8755df3`; build review round 1 PASS WITH FIXES, this file), and a matching §9 entry, so nothing is edited silently.
- **The K0 hand-read list** (design §9's build entry) cites `velocity/engine/outcome_writer.py:222`. After the build that append is at `:240`.
  - Fix: name the commit the lines were read at, or `:240`.
- **The writer's docstring** has two unwrapped lines: `outcome_writer.py:25` (218 characters) and `:37` (178). `outcomes.py:78-79` breaks a sentence mid-line.
  - Fix: rewrap; no meaning changes.

### P3-B5: no finding, a note for S17's replay

- **What changes:** `portfolio_state_ref` now hashes each working stop's `level`, which changes at every close.
  - Until S14 gives PAPER a `level`, paper's state ref will differ from the replay's wherever a stop works, even when every fill agrees.
  - PARITY.md already says the replay compares `position` field by field and explains a `level` difference.
- **The note:** the S17 replay should recompute the state ref with `level` nulled before calling a mismatch a defect. Otherwise every paper day with a stop is a hash mismatch.
- **Fix:** none here. Atlas may add a one-line acceptance note to S17's replay task.

## Evidence labels

- **PROVEN:**
  - every known answer above (my own code), and the build's equality with it;
  - K0 (grep);
  - the 102 mutants and their results;
  - the exit.v1 parity run;
  - P3-B1's four accepted records;
  - P3-B2's probes;
  - both suites, `py_compile` and `--check`, run on `8755df3`.
- **INFERRED:**
  - P3-B3's summary misreading;
  - P3-B5's replay mismatch;
  - that P3-B1 is reachable only by an edited record (the builder's `_terms` runs before `censor` builds anything).
- **PROPOSED:** every fix.
- **UNVERIFIED (unchanged):** IBKR's open-orders read of a resting STP's price (S13, S17).
