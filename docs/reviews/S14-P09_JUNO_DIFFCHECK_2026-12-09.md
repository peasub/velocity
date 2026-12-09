# Review: S14-P09, diff check of `60a6352` against round 5 (R5-P3-1 to R5-P3-5)

- **Reviewer:** Juno (velocity-reviewer), 2026-12-09, cloud. A diff check, not a new full round. I wrote none of the code under review. No IBKR connection, no orders, no Trello writes, no secrets, no V1. I changed no production code and no plan file; my `team.log` line and card note belong to the session that records this review.
- **Under review:** `origin/wip/S14-P09` at `ecb5c75`: Kai's `60a6352` (round 5's leftovers) and `ecb5c75`, a merge with the `ours` strategy that keeps three stale 2026-11-28 commits. Its tree equals `60a6352`'s (`8d15d26`), and `git cherry` shows all three on `main` by patch. Base: `main` at `7dbf4b6`.
- **Checked against:** my round 5 (`docs/reviews/S14-P09_REVIEW_2026-12-05.md`); ARCHITECTURE §3.2's table; `velocity.risk.halts` (`TABLE`, `_refused`, `HaltBook.release`, `resolve`); AGENTS.md (risk final, fail closed).
- **Method:** scripts in this session's scratchpad, outside the repo, on `git archive` copies. I wrote each expected verdict in the script before it ran, and took the expected release table from ARCHITECTURE §3.2 and the `Ends` docstrings, not from `releasers()`.
  - `probe_r5.py`: E1, my own table against the ledger (10 triggers × 8 makers); E2, every release the halt book makes, recorded as `Risk._record_history` does and read back; E3, forged and legacy records in the history; E4, the real tool.
  - `probe_floor.py`: R5-P3-1's contract when the first registration was floored.
  - `mutate.py`: 14 mutants, each on a fresh `git archive` copy, never the worktree. Each run checks that the copy's own `velocity` was imported.

## Tests (PROVEN, run 2026-12-09, `.venv`, Python 3.12.3)

| Check | Result |
|---|---|
| `pytest tests/velocity -q` | **4408 passed, 12 skipped** (257 s), as Kai's commit says |
| `pytest tests -q --ignore=tests/velocity` | 402 passed, 2 skipped |
| `resources`: `pytest tests -q` | 292 passed, 1 skipped |
| `py_compile` (3 changed modules, the test file) | clean |
| `trello_sync.py --check`; `project_map.py --check` | backlog OK (210 cards); project map current |
| The new test file run against `main`'s code | fails to import (`HALT_RELEASERS`, `releasers` missing); mutants L1, H1 and H2 show that each part of the fix has a test that fails without it |
| Diff scan | no account number, token, order call or network call |

## Verdict: PASS WITH FOLLOW-UPS (no P0, P1 or P2)

Kai's fixes close round 5's R5-P3-2, R5-P3-4 and R5-P3-5, and his part of R5-P3-1 and R5-P3-3. My five new items are all P3 (R6-P3-1 to R6-P3-5). None loosens a halt: each either blocks entries for longer than needed, or is a doc or test gap. S14-P09 stays open for Atlas's routing (round 4's P2-5; R5-P3-1's S13-P10 contract) and Rowan's sign-off on the runbook.

## The questions I was asked

- **The release table matches the halt semantics** (PROVEN, E1, E2, E4).
  - Ledger and history allow: a daily halt, nobody; a total halt and a kill, only `operator`; a lost connection, only `reconciliation`; a pending result, only `commissionReport` or `flex`; the five other triggers, any maker.
  - This equals ARCHITECTURE §3.2 (the total halt "the operator reviews"; RK-3; a lost connection "ends only through a CLEAN reconciliation"; a pending result "until its commission report or Flex statement resolves it").
  - It also equals what `_refused` and `HaltBook.release` allow. Kai's test cross-checks `_refused` for every trigger and maker; my E1 ran a separate table of my own (80 cases, including `Operator` and ` operator`). The result was 0 mismatches.
- **No maker can end a halt it should not** (PROVEN, E3).
  - A v2 or v1 TOTAL_LOSS release by `velocity` ends nothing, and the history becomes a problem.
  - A v2 release that names another trigger under the total halt's id does not end the total halt: facts, not ids.
  - A DAILY_LOSS release makes the history a problem.
  - The ledger refuses all of them first (E1), with `LedgerRefused`, so the ledger is not broken (`log.py:744-745`).
- **No legitimate release is blocked** (PROVEN, E2, E4).
  - The ledger takes every halt and release the halt book itself makes: the total halt released by `operator`, a kill by `operator`, CONNECTION_LOST by `reconciliation`, a pending result resolved by `flex`, and the other triggers by `operator`, `reconnect`, `velocity` and `reconciliation`. That is 10 halts (the daily halt included) and 9 releases.
  - The history then reads with no problem. Every halt but the daily one is still required on NEXT, and nothing lacks after the releases pass.
  - The real tool releases a RECONCILIATION_MISMATCH halt (exit 0, "records it too") and refuses a CONNECTION_LOST one (exit 2).
- **Fail-closed** (PROVEN): every path the code adds raises `ValueError` inside `read`'s `try`, so the result is `problem`, and every entry waits.
  - A trigger `releasers` cannot map is impossible in practice: `_ref` has already parsed it, and the equality test pins `HALT_RELEASERS`'s keys to `Trigger`.
  - The cost of failing closed is R6-P3-3 and R6-P3-4.
- **Kai's choice to leave `pending()`'s date unchanged is sound** (INFERRED from code and tests). It is the fix I asked for in R5-P3-1: Kai states the contract, and Atlas routes it.
  - Clamping `since` would change `_in_progress`'s floor at the newest close. My mutant P1, which removes the floor, is caught by Kai's new test on its own, besides the older tests.
  - The mismatch it leaves fails closed: entries wait, and nothing loosens.
  - The contract as written is necessary but not sufficient: see R6-P3-2.
- **The new tests kill the mutants** (PROVEN): 13 of 14 caught (below).
- **The docs match the code:** yes, except R6-P3-1 (runbook item 2) and R6-P3-4 (a runbook row this change widens).
  - DATA_CONTRACTS `:181` lists exactly `log.py:529-533`'s rule.
  - ARCHITECTURE `:152` is accurate on ids, as R5-P3-5 asked.
  - The tool's lines that the runbook quotes ("records it too", "did not record it as well") are `velocity_kill.py:234-236`.

## Round 5, item by item

- **R5-P3-1:** Kai's part is closed: the docstring (`halts.py:1211-1217`), DATA_CONTRACTS `:184`, choice 2 (`:189`) and a test of U1, U2 and the floor. The contract needs one more clause (R6-P3-2). Atlas's routing is open: S13-P10's acceptance does not carry it yet (checked by grep).
- **R5-P3-2: closed** (PROVEN, E1 to E3; mutants L1 to L4, H1, H2 and R1 to R3 caught).
- **R5-P3-3:**
  - (a) closed: item 1 asks for the ledger line, with a way out.
  - (b) closed, apart from one wrong trigger (R6-P3-1).
  - (c) closed: the alert and the lacks row say a REDUCE sells once (mutant H6 caught).
  - Rowan's sign-off is still open.
- **R5-P3-4: closed:** mutant N9 (my H4) is caught by `test_a_v1_and_a_v2_release_of_one_halt_keep_the_longer_bind`.
- **R5-P3-5: closed.**

## Mutants (14; PROVEN)

Targets: `test_halt_history_s14p09.py`, `test_kill_command_s14p09.py`, `test_halts_s12p05.py`, `test_risk_s12p07.py` (455 pass on the control copy).

- **Caught (13):**
  - L1, the ledger check removed;
  - L2, `allowed is not None` changed to `allowed` (a daily release taken);
  - L3, the ledger's copy lets `velocity` release TOTAL_LOSS;
  - L4, the copy lets any maker release CONNECTION_LOST;
  - H1, the history's v2 maker check removed;
  - H2, the v1 maker check removed;
  - H4, N9 (`max` changed to `min`);
  - H5, the v1 maker check also applied to a shared id (stricter; this pins the design choice);
  - H6, the alert without "a REDUCE sells once";
  - R1, `releasers` lets any maker release a pending result;
  - R2, `releasers` lets `velocity` end the operator's rows;
  - R3, `releasers` lets any maker release a daily halt;
  - P1, `_in_progress`'s floor at the newest close removed.
- **Survived (1):** H3, `_allowed`'s `allowed is not None` changed to `allowed` (R6-P3-5).

## Findings (all P3)

### R6-P3-1. Runbook item 2 says a reconciliation mismatch never ends by `release`. The code lets the operator release it (`docs/runbooks/KILL_COMMAND.md:117`)
- **Text:** "A pending result, a lost connection and a reconciliation mismatch end only through their resolver while the engine runs, never by `release`."
- **Code:** `RECONCILIATION_MISMATCH` has `released_by=None` (`halts.py:233-234`), so `HaltBook.release(by="operator")` takes it, and so does the ledger (`HALT_RELEASERS` `None`). The same holds for UNEXPLAINED_QTY, STALE_INPUT, KNOWN_QTY_DIFF and PRICE_BREACH. ARCHITECTURE §5.3 has the operator's record end a mismatch.
- **Evidence (PROVEN, E4):** `velocity_kill.py --mode PAPER release RECONCILIATION_MISMATCH-…` exits 0 and prints "records it too".
- **Failure scenario:** the engine ran on the restored copy and tripped a mismatch. The operator, told it cannot be released, either keeps the restored copy and asks, or puts back the newer copy with the mismatch still open. In the second case the mismatch is lacking for good, and every entry waits until a copy that holds it is put back. This fails closed and loosens nothing; the cost is blocked sessions and a confused operator.
- **Fix (Rowan):** name exactly what `release` refuses: a daily halt (needs nothing), a pending result (its resolver) and a lost connection (the reconciliation). For a mismatch, say whether the operator may release it here, and when: after the CLEAN re-check of §5.3. If Rowan wants the table itself narrowed, R6-P3-3 applies first.

### R6-P3-2. R5-P3-1's contract is necessary, not sufficient: the first registration can be floored too (`velocity/risk/halts.py:1211-1217`; DATA_CONTRACTS `:184`)
- **The text says** a pending result registered again has the lost one's facts "only when registered with the execution's own time from IBKR, before the book observes a later close". That describes the replay only.
- **Evidence (PROVEN, `probe_floor.py`):**
  - The first registration uses the execution's own time (2 h before DAY's close), but is made after DAY's close was observed. It gets `since` 2026-09-04.
  - An older copy is put back, and the replay uses the same execution time, before any observe. It gets `since` 2026-09-03.
  - The facts differ, so the ledger's halt is lacking (`UNKNOWN_RESULT-e1`).
- **Failure scenario:** the engine is down over a close. At restart S13-P10 observes the close before the executor replays IBKR's executions, so the registration is floored. The halt file is later restored, and the next restart replays before observing. Every entry then waits until a copy that holds the halt is back. This fails closed.
- **Fix:**
  - *Kai:* one clause in the docstring and DATA_CONTRACTS: both registrations use the execution's time, in the same order relative to observing a close later than the execution's decision session.
  - *Atlas:* S13-P10's contract test includes a restart that was down over a close.
  - *Rowan, optional:* identify an `UNKNOWN_RESULT` halt by its key without `since`, since the key names one execution. That is a design change, not a small fix.

### R6-P3-3. Narrowing a trigger's releasers later would make every older ledger unreadable for good. This is not stated or pinned (DATA_CONTRACTS `:185`; `halt_history.py:213`, `:232-233`)
- **The mechanism:** `HaltHistory.read` checks every recorded release against today's `releasers`. The ledger is append-only and hash-chained, and no repair step exists. Narrowing a row (for example S14's reconciliation design giving `RECONCILIATION_MISMATCH` `released_by="reconciliation"`) would turn an operator's release, legal when written (E4), into a history problem at every start: every entry waits, for good, in that mode's ledger.
- **The same reasoning** is why trigger and policy values are append-only (`:185`; round 4, P3-3), but the releasers have no such rule.
- **Fix (Kai):**
  - Add "a trigger's releasers only widen" to `:185`.
  - Pin today's table as a floor in a test (each later `releasers(t)` ⊇ today's; `None` stays `None`), as `test_the_trigger_and_policy_values_a_ledger_names_are_append_only` does for the values.
  - A narrower rule goes to a new trigger, or the history applies the rule in force at the release's `known_at`.

### R6-P3-4. Runbook §4's "cannot be read" row covers only the halt file, and the history problem matches it (`docs/runbooks/KILL_COMMAND.md:95`; `halt_history.py:238`)
- **The two messages:** the engine's alert reads "the halt state cannot be trusted (the ledger's halt history cannot be read (…))". The row the operator matches says "the file is damaged", and steps 1 to 4 restore the halt file. That neither fixes a ledger problem nor is safe: an older copy can lose halts. `status` reads the halt file only, so it shows no PROBLEM.
- **This change adds a cause** (a forbidden-maker release, R5-P3-2) to the existing ones (another schema, a malformed record).
- **Today it is unreachable in practice:** the ledger refuses such a release since `60a6352`, and nothing outside the tests reads the halt file yet (runbook `:142`). INFERRED.
- **Fix (Rowan):**
  - Add a row, "the ledger's halt history cannot be read": do not restore the halt file or the ledger; keep the engine stopped; ask Claude and Juno.
  - List a ledger-side repair under "Not built yet".

### R6-P3-5. Mutant H3 survives (`velocity/risk/halt_history.py:164`)
- **What survives:** `allowed is not None` changed to `allowed` passes every target file, because no history test holds a DAILY_LOSS release.
- **Safety-equivalent today** (INFERRED; PROVEN by E3d for the real code):
  - a daily halt's `since` equals its `through`, and a release's `after` is never earlier, so no release can end it sooner;
  - a v2 release names a halt with `through` null, never the daily halt.
- **The gap:** DATA_CONTRACTS `:183` says such a release makes the history a problem, and no test pins that.
- **Fix (Kai):** a DAILY_LOSS case in `test_a_release_by_a_maker_the_halt_table_forbids_ends_nothing_and_the_history_is_a_problem`.

## Seen, no finding
- `ecb5c75` changes no file (same tree as `60a6352`). It keeps the stale wip history, so the push is a fast-forward and no force-push is needed.
- An unchanged behaviour that this change makes one step more reachable: a history with a problem has an empty `recorded`, so risk appends every halt and release of the file once more at each start (`engine.py:371-372`, `:909-934`). The ledger stays valid, and the history still reads as a problem. This is harmless.

## Still open
- **This diff check:** R6-P3-1 to R6-P3-5.
- **Atlas:** round 4's P2-5 (the restore step; the parity of the ledger path between the tool and the engine's wiring; S14-P09 in GATE-F's `depends`); P3-4 hygiene; R5-P3-1's contract into S13-P10's acceptance, with R6-P3-2's clause.
- **Rowan:** sign-off on the runbook (steps 3, 5 and 6, the lacks row, and item 2 with R6-P3-1) and ARCHITECTURE §3.2; the PROPOSED cancel design (DATA_CONTRACTS choice 1).
- **Gate F:** still not passable; F1's code fix stands.
