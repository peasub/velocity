# Review: S11-P07 task 5, outcome records (DE-3), round 2 (diff only)

- **Reviewer:** Juno (velocity-reviewer), 2026-11-19. I did not write the change. No IBKR, no orders, no Trello writes, no secrets, no V1.
- **Under review:** `origin/wip/S11-P07-fixes` at `e31773b` (one commit, by Kai), against `main` at `f1a6ec6`, which is also the merge base.
- **Round 1:** `docs/reviews/S11-P07_REVIEW_OUTCOMES_2026-11-19.md` (at `4404b14`): PASS WITH FIXES, with findings DE3-1 to DE3-8.
- **Files in the diff:**
  - `velocity/engine/outcomes.py`: `censor`, `OutcomeRefused.reason`, `_record`;
  - `velocity/ledger/outcome.py`: `status`, `censored`, `_censored`, `_agree`, `run_schedule`, the `floor`, `_keys`;
  - `velocity/ledger/log.py`: the `config_loaded` index and the cost floor;
  - three test files, one of them new (`tests/velocity/test_outcome_review_s11_p07.py`);
  - `docs/DATA_CONTRACTS.md` §3 `outcome`, `docs/ARCHITECTURE.md` §4;
  - `planning/backlog.json` (two tasks and Kai's note), `SPRINT_DASHBOARD.md`.
- **Repo changes:** this file only.

## Verdict: PASS WITH FIXES

- **All eight round-1 findings are closed** (below). I checked each with my own mutants, probes and a fuzz, not with Kai's scripts.
- **No P0 and no P1.**
  - Nothing in `velocity/` or `scripts/` appends an outcome or calls `censor` yet (PROVEN, grep).
  - Outcomes feed no decision, size, level or veto, so no order path changes.
  - The money is untouched: this diff does not change the fill walk (`_trade`), `net_return` or `velocity/engine/costs.py` (PROVEN, read).
- **New findings:** one P2 (R2-1) and four P3s (R2-2 to R2-5).
- **Can a `CENSORED` outcome hide a loss?** Not silently: every censoring is a record with its reason, the refusal's words and the last session with a bar. Beyond the documented limits, one gap remains (R2-1): a censoring drops a decision's return even when the bars before the gap already fix it, a stop-out's loss included.
- **The PAPER fail-closed `config_loaded` rule is sound** (section below).
- **Merge and tick:**
  - The branch may merge.
  - The DE-3 task may be ticked once R2-1 is fixed, or at least written into DATA_CONTRACTS §3 and task DE3-2 (a). The tick note must say what was built (R2-5).
  - R2-2 to R2-4 can go with the writer job. R2-3 is one test line.
  - A code fix for R2-1 or R2-2 needs a diff-only check, by me or by Vera's mutants. Text-only fixes need none.

## Round-1 findings

### DE3-1 (P2), censoring: CLOSED

- **What was built:**
  - An outcome `status`, `MEASURED` or `CENSORED`.
  - A censoring carries `censored.reason` (`MISSING_BAR`, `BAR_NOT_OK` or `BRACKET_REFUSED`), `detail` and `last_bar_session`, and null money fields (`velocity/ledger/outcome.py:301-325`).
  - `censor` measures first (`velocity/engine/outcomes.py:316-344`). It never censors a measurable window, and it raises a refusal that has no reason again.
  - Measured and censored outcomes share one chain per decision and horizon.
- **Evidence (PROVEN):**
  - 10 censoring mutants of my own (C1 to C10), all caught.
  - Fuzz, 3,300 cases: 821 refusals with a reason (527 `MISSING_BAR`, 194 `BAR_NOT_OK`, 100 `BRACKET_REFUSED`). Each one was censored and accepted by `check_outcome`.
  - 0 refusals without a reason. 0 censorings of a window `measure` could measure.
- **What remains:** R2-1, R2-2 and R2-4 below.

### DE3-2 (P2), the writer job and HOLD, TRIM and EXIT outcomes: CLOSED as a plan item

- Two tasks were added: `planning/backlog.json:7617` (a, the writer job) and `:7621` (b, the HOLD, TRIM and EXIT design).
- Task (a) carries everything round 1 asked for:
  - `Schedule.from_settings` of the decision's run;
  - "not yet" for `OutcomeNotYet` and for a missing end bar soon after the close;
  - a censoring once the job gives up;
  - a count that reconciles: past horizon = measured + censored + not yet. Censorings are counted by reason, and those that supersede a measured outcome are shown apart.
- Where these tasks should sit: R2-5.

### DE3-3 (P3), surviving mutants M1 and M2: CLOSED

- I rewrote both mutants my own way (`juno_r2_mutants.py`):
  - **M1** (the stop checked before the horizon sale on END) is caught by `test_a_stop_reached_on_the_last_session_is_not_sold_there_known_answer`;
  - **M2** (a trailing stop ratcheting before its entry fills) is caught by `test_a_trailing_stop_under_a_gtc_limit_starts_from_the_decisions_close_known_answer` and by the new engine-parity case `test_the_decision_path_fills_as_the_engines_simulator_does[legs5-prices5]`.
- I checked the known answer by hand: 647.89 / 4851.00 = 0.13355803 gives 0.133558.
- The ledger refuses a `STOP` sold on `end_session` (`outcome.py:228-229`). My mutant L1 is caught.

### DE3-4 (P3), paths that read one bar's open: CLOSED

- `_agree` (`outcome.py:328-347`) makes these paths agree with the next-open control:
  - an entry at `entry_session`'s open (`open` or `gap`) pays the control's price;
  - a sale at `end_session`'s open gets the control's price;
  - a stop that gaps on its entry's own session sells at the entry's fill.
- My mutants L2, L3, L4 and L6 are caught.
- The R3 gap rule holds for every way the engine fills an entry:
  - an `open` or `gap` entry fills at the bar's open;
  - an entry filled inside the bar (`limit`, `stop`) replaces the bar's open with its fill (`outcomes.py:152-153`).
  - The fuzz agrees: 688 `STOP` paths, all accepted.
- **Gap:** mutant L5 survives (R2-3). The code is right there.

### DE3-5 (P3), net of costs: CLOSED

- Outside DEV and BACKTEST, the ledger refuses a measured outcome whose costs are cheaper than the run's schedule in any field. It reads that schedule from the `config_loaded` records of the decision's `config_hash`, and fails closed when there are none (`log.py:646-650`, `outcome.py:172-189`, `:409-412`).
- My mutants F1 to F7 are all caught.
- Probe Q6 below shows the rule mode by mode.

### DE3-6 (P3), control sizes across decisions: CLOSED

- `DATA_CONTRACTS.md:179` and `outcomes.py:25-30` say that control returns compare only within a decision, and that across decisions you use differences.
- The 0.97 percentage points quoted are my round-1 figures: -0.011928 against -0.002219.

### DE3-7 (P3), non-text keys: CLOSED

- `_keys` compares sets and requires `type(k) is str` (`outcome.py:153-158`). The tests cover six places.
- My probe Q5 adds two more: an int key inside `censored`, and an int key at the top level of a censoring. Both give `LedgerRefused`, never `TypeError`.
- Mutant K1 (sorting again) is caught.

### DE3-8 (P3), contract wording: CLOSED

- `DATA_CONTRACTS.md:188` lists every refusal for data or for the bracket, and the ones that carry no reason.
- "At or after that close" is at `:186`.
- `ARCHITECTURE.md:215` now says an outcome must hold together with its decision.
- `test_the_contract_states_the_fixes` pins the words.

## Can a `CENSORED` outcome hide a loss?

- **Not silently.** Every censoring is a ledger record. It names its reason and the refusal's words, and `last_bar_session` tells a delisting (data stops before `end_session`) from a halt or vendor gap (data resumes).
- **The documented limits hold as written** (`DATA_CONTRACTS.md:174-175`, `outcome.py` docstring "Not checked here"). My probes confirm each one, all ACCEPTED, as documented:
  - **Q3b:** a censoring built from a view that lacks a bar is accepted even when the real data is complete. The ledger cannot see bars.
  - **Q3:** a censoring supersedes a measured -10.04% loss. This is documented for a bar flagged later. The writer's counts (task a) are the guard. R2-4 narrows it.
  - **Q4:** a `MISSING_BAR` censoring at END's close, before a PAPER-like late END bar arrives. This is the writer's retry policy (task a), and it can be undone: a later measure supersedes it.
- **`BAR_NOT_OK` does not depend on how big a move is** (PROVEN, `velocity/data/quality.py:60-63`). Quality is `SUSPECT` only for IMPOSSIBLE, NEGATIVE_VOLUME, DUPLICATE and LOOK_AHEAD. So a crash day is never censored for being a crash.
- **Not documented: R2-1** (below).

## The PAPER fail-closed `config_loaded` rule: sound

- **Who it covers.** The floor applies to every `MEASURED` outcome of a PAPER, LIVE_READ_ONLY or LIVE decision (`log.py:647`).
  - The mode is the stored decision's. The outcome must repeat it, and the file is bound to one mode.
  - So an outcome cannot escape the floor by naming DEV (PROVEN, read `outcome.py:357-359` and the mode binding).
- **It fails closed** (PROVEN, probe Q6, PAPER, LIVE_READ_ONLY and LIVE alike). The outcome is refused when there is:
  - no record of the hash;
  - only a record of another hash;
  - a record with no `values` or no slippage;
  - or records of one hash that disagree.
  - Mutants F4, F5 and F7 are caught.
- **The floor is what the executor books:**
  - `Schedule.from_settings` of the recorded values (`costs.py:75`). The executor, risk and the entry rules must all build their schedule there.
  - Every other field is the code's default, as for the executor.
  - `cheaper_fields` compares every field, `min_slippage_ticks` and `minimum_floor` included (`costs.py:99`). So a config with 0 bps of slippage still floors at half a tick (probe Q6b: REFUSED in `min_slippage_ticks`).
- **Order does not matter:**
  - a `config_loaded` record written after the decision (a restart) also sets the floor (Q6b);
  - the index is rebuilt on reopen by the shared `_index` (`log.py:472-475`, `:511-513`). Mutant F6, which keeps only the first record, is caught.
- **A costlier schedule passes.** Probe Q6 with `minimum_floor=True`, and the test's 20/30 bps, both append.
- **A censoring needs no floor.** It cannot carry costs (C7 caught), and `censor` never censors a measurable window (C1 and C2 caught; fuzz: 0).
- **What it depends on:**
  - Nothing writes `config_loaded` to a ledger yet (PROVEN, grep). S14-P01 owns the startup wiring.
  - Until then, every PAPER measured outcome is refused. That fails closed, and nothing appends outcomes anyway.
  - The test builds the record from a real PAPER `Settings.loaded_record()` (`test_outcome_review_s11_p07.py:189-199`, `:215`). If S14-P01 reshapes the record (its `knob_values` task), that test fails, so PAPER outcomes cannot stall silently.
- **Not proof against a deliberate edit (INFERRED, no fix asked).**
  - A single `config_loaded` record with the right hash and lower values would set a low floor.
  - The ledger cannot recompute `config_hash`: the risk values are not in the record.
  - This is the same class as the unkeyed ledger hash (DATA_CONTRACTS §3).

## New findings

### R2-1 (P2, research validity: informative censoring): a censoring drops a decision return the bars already fix, a stop-out's loss included

- **Where:**
  - `velocity/engine/outcomes.py:253-262`: any missing or not-OK session of the window refuses all three returns;
  - `:316-344`: `censor` then records no returns at all;
  - `DATA_CONTRACTS.md:172-173`: a censoring is "a window that can never be measured", with null returns.
- **Evidence (PROVEN, probe Q2, `NO_SLIP`, BUY 100 at the next open with a stop at 45):**
  1. S1 opens at 50.00 and trades down to 40. The stop sells at 45.00 on S1.
  2. With full data the record is `decision` **-0.100398** (`STOP` on S1) and `buy_next_open` **-0.240368**.
  3. If S3 has no bar (a halted session after the stop-out), `censor` records `CENSORED`, `MISSING_BAR`, `last_bar_session` 2026-10-21, `returns` null.
  4. If the data stops after S1 (a delisting), it records `CENSORED`, `last_bar_session` 2026-10-16, `returns` null.
  5. The decision's -10.04% was fixed by S1's bar alone. The record drops it.
- **Why it matters (INFERRED):**
  - Halts and delistings come with large moves.
  - A decision whose stop or time limit sold before the gap is where decision and control differ most (here -10.04% against -24.04%).
  - A summary over measured outcomes drops these cases. The count of censorings shows that some decisions were dropped. It does not show that the decision's own result was known, nor its sign.
  - Free data has vendor gaps that no repair fills (D5, D6). So `MISSING_BAR` censorings may be common, and each one discards decision returns that were already determined.
  - OR-6 ("every decision … the later outcome") is met in form, not in content, for these cases.
  - No money is misstated: the account's P&L comes from fills.
- **Fix (choose one):**
  - **(a) preferred:** when the decision's own path ended before the first missing or not-OK session (`STOP`, `TIME_LIMIT`, or a market-on-open or DAY entry that did not fill), the censoring keeps that path: its fills and its return. For example, `censored.decision` with `costs` kept for it, priced again by the ledger with `net_return`, under the floor outside DEV and BACKTEST. The controls stay null.
  - **(b) at least:** DATA_CONTRACTS §3 says that a censoring may drop a decision return the bars already fix, and task DE3-2 (a) counts these censorings apart. A replay can price the decision path up to its exit.
  - Do (b) before the DE-3 tick, and (a) or (b) before the writer job appends any outcome.

### R2-2 (P3, liveness): `censor` can build a censoring the ledger refuses

- **Where:**
  - `velocity/ledger/outcome.py:318-321`: a censoring's `bars_known_at` must be at or after `last_bar_session`'s close;
  - `velocity/engine/outcomes.py:344`: `censor` sets it to the newest `known_at` of the bars it read.
- **Evidence (PROVEN, probe Q7):**
  1. END's bar is stored with `known_at` at 19:00 UTC, an hour before its close, with quality `SUSPECT` (the LOOK_AHEAD gate, `quality.py:42-43`, `:62`).
  2. `measure` refuses: `BAR_NOT_OK`.
  3. `censor` builds a record with `last_bar_session` 2026-10-21 and `bars_known_at` 19:00Z.
  4. The ledger refuses it: "at or after 2026-10-21's close".
  5. With the same early bar on S3 instead, the censoring appends, because END's bar sets `bars_known_at`.
- **Failure scenario (INFERRED):**
  - A pull taken before the close stores the day's bar, flagged LOOK_AHEAD.
  - Until a later pull stores a version known after the close, the decision can be neither measured nor censored.
  - The writer's count (measured + censored + not yet) has no bucket for it, unless the writer treats this `LedgerRefused` as "not yet".
  - It fails closed: nothing wrong is written.
- **Fix, either one:**
  - (i) for a censoring, check only the upper bound (`bars_known_at` no later than `measured_at` or the vintage). The lower bound guards prices, and a censoring has none;
  - (ii) `censor` raises `OutcomeNotYet` when the newest bar was known before its own close.
  - Add a test either way.

### R2-3 (P3, tests): no test pins `_agree` on the hold control alone

- **Evidence (PROVEN):**
  - My mutant L5 makes `_agree` check only `paths.decision`. All 380 outcome and ledger tests still pass.
  - The code is right. Probe Q1 takes the `buy_stop` case (the decision `STOP` on S1) and reprices a hold control sold at END's open at 70 while the next-open control's open is 55. It is REFUSED: "paths.hold_to_horizon sells at 2026-10-21's open at 70; the next-open control's open is 55.000000".
  - Every DE3-4 mutant in the tests also changes the decision path, so the decision's check catches it first.
- **Fix:** add one `MUTANTS` entry, for example `("hold control sold over the end's open", "buy_stop", _then(_set("paths.hold_to_horizon.exit.price", D("70")), _repriced("hold_to_horizon")), "paths.hold_to_horizon sells at")`.

### R2-4 (P3, hardening, optional): outside DEV and BACKTEST, a `MISSING_BAR` censoring can supersede a measured outcome, though a genuine `censor` cannot build one

- **Where:** `velocity/ledger/log.py:659-680`. Any status may supersede any status.
- **Evidence:**
  - The bar store is append-only, and a read returns the newest version known at the time (PROVEN, `velocity/data/store.py:1-4`, `:80-89`).
  - So a bar `measure` read is still there at any later time.
  - PAPER and live never read with a vintage (`outcomes.py:236-238`).
  - So in PAPER, LIVE_READ_ONLY or LIVE, a `MISSING_BAR` censoring after a measure can only come from another store (a rebuilt or wrong data folder) or a hand-built record (INFERRED).
  - Probe Q3 shows that the ledger accepts one in place of a measured -10.04% loss.
- **Fix:**
  - Outside DEV and BACKTEST, refuse a `CENSORED` outcome with reason `MISSING_BAR` that supersedes a `MEASURED` one.
  - `BAR_NOT_OK` (a bar flagged later) and `BRACKET_REFUSED` (the decision's close corrected) stay allowed, as documented.
  - This narrows "a loss censored away" (`DATA_CONTRACTS.md:174`) to the two reasons that can really happen.
  - The writer's counts (task a) stay the main guard.

### R2-5 (P3, plan): where the DE3-2 tasks sit, and the DE-3 tick

- Both DE3-2 tasks sit in S11-P07 (`backlog.json:7617`, `:7621`), with "Atlas places it". S11-P07 cannot be DONE while they are open there.
- Atlas moves:
  - (a) into S13, S14 or S17;
  - (b) into a design package for Rowan;
  - and leaves a "moved to" marker, as S11-P02 does for the DE-3 task (`backlog.json:6946`).
- The DE-3 task (`backlog.json:7585`) may be ticked once R2-1 is handled as above. Its note says what was built:
  - the record (measured and censored);
  - its builders (`measure`, `censor`);
  - the ledger's checks, including the cost floor;
  - and that the job and the HOLD, TRIM and EXIT outcomes are DE3-2 (a) and (b).
- The round-1 review's task line (`backlog.json:7613`) may be ticked now.

## Nothing regressed

- **Full suite**, `pytest tests resources -q` (2026-11-19, cloud, Linux, `.venv`, Python 3.12), in detached worktrees:
  - `e31773b`: **3752 passed, 13 skipped**, 0 failed. This matches Kai's count.
  - `main` (`f1a6ec6`): **3702 passed, 13 skipped**.
  - The difference is +50 tests, and no test was removed.
- **Outcome and ledger tests, by file:**

  | File | `main` | `e31773b` |
  | --- | --- | --- |
  | `test_outcomes_s11_p07.py` | 38 | 41 |
  | `test_outcome_ledger_s11_p07.py` | 94 | 103 |
  | `test_outcome_review_s11_p07.py` | (new) | 38 |
  | `test_ledger.py` | 198 | 198 |
  | **Total** | | **380 passed** |

- **Two round-1 ledger mutants were edited** ("control stopped" and "limit at the open") so that the new DE3-4 rule does not catch them first. I read both: each still reaches and tests its own check.
- **`py_compile`** of the six changed Python files is clean.
- **A fresh import** of `velocity.ledger`, `velocity.ledger.outcome`, `velocity.engine.outcomes`, `velocity.engine.runner`, `velocity.risk` and `velocity.broker` works: no import cycle.
- **`trello_sync.py --check`:** "backlog OK: 204 cards, 10 labels".
- **CI** collects the new test file by directory (`.github/workflows/tests.yml:98`).
- **`censor` reads one snapshot.** It reads the view twice, after `measure`, and both engine clocks hold `now` at the event's time (`velocity/engine/view.py:57-60`, `:107-111`). So both reads see the same bars, and there is no race.

## Probes (scratchpad, not committed)

- **`juno_r2_mutants.py`:** 26 mutants of my own across the engine, the ledger check and the log.
  - 25 are caught: M1, M2, L1 to L4, L6, F1 to F7, C1 to C10 and K1.
  - L5 survives (R2-3).
- **`juno_r2_probes.py`:**
  - Q1, the hold control's exit;
  - Q2, a stop-out before a halt or a delisting;
  - Q3 and Q3b, censorings the ledger cannot tell from genuine ones;
  - Q4, an early censoring;
  - Q5, non-text keys;
  - Q6 and Q6b, the cost floor by mode.
- **`juno_r2_probe_lookahead.py`:** Q7.
- **`juno_r2_fuzz.py`:** seeds 21 (300 cases), 22 (1,500) and 23 (1,500), with random decisions, brackets, plans, schedules, horizons of 1 to 8, and missing, delisted or suspect bars.
  - 3,300 cases = 2,409 measured + 821 censored + 70 proposals the types refuse.
  - Measured path ends: HORIZON 482, NOT_FILLED 418, NO_ORDER 621, STOP 688, TIME_LIMIT 200.
  - Every record was accepted by `check_outcome`.
- I did not use Kai's scratch scripts in the shared scratchpad (`mutate.py`, `mutate_ledger.py`).

## Evidence labels

- **PROVEN:** every command, probe, mutant, fuzz count, grep and line named above, run or read by me at `e31773b` (and `main` at `f1a6ec6` for the counts).
- **INFERRED:**
  - R2-1's frequency and bias with free data;
  - R2-2's pull-before-close scenario;
  - R2-4's other-store scenario;
  - that a deliberately edited `config_loaded` record could lower the floor.
- **PROPOSED:**
  - R2-1 (a) and (b);
  - R2-2 (i) and (ii);
  - R2-3's test;
  - R2-4's guard;
  - R2-5's routing.
