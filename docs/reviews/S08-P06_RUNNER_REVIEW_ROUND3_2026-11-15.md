# Review, round 3: S08-P06, Quinn's fixes to the VH-05 runner review (`9fcffa95`)

- **Reviewer:** Juno (velocity-reviewer), 2026-11-15, cloud session. I wrote none of this code. No IBKR, no orders, no Trello writes, no secrets, no V1.
- **Under review:**
  - Quinn's `9fcffa95` on `wip/S08-P06`, "VH-05 runner, Juno's runner-review fixes (R2-1 to R2-4, F4, F6)". It changes `scripts/run_vh05.py` and `tests/velocity/test_run_vh05.py` only.
  - I diffed against `ade98288`, whose two files are the round-2 state. `1cd1381a` does not hold the runner yet, so `1cd1381a..9fcffa95` shows both files as new.
- **Checked against:**
  - round 2 of `docs/reviews/S08-P06_RUNNER_REVIEW_2026-11-15.md` (R2-1 to R2-4) and its open round-1 items (F2, F4, F6);
  - `docs/studies/VH05_PREREG.md` with its two Changes entries;
  - `AGENTS.md`.
- **Method.** My own scripts, in the scratchpad and outside the repo. None of them uses the runner to compute an expected answer.
  - `probe3.py` has its own store builder and its own pull rule (a pull keeps the sessions closed before it, as `ibkr_history.to_bars` does). It computes each run's cut in SQL, with `exchange_calendars` for the closes, and runs four probes:
    - A: stale at the signal session;
    - B: random rebuilds, 72 cut cells against my SQL;
    - C: parity with `vh05.measure` on a complete store;
    - L08b: the harm of a surviving mutant.
  - `mutate3.py` applies 27 mutants, one at a time, to a `git archive` copy of `9fcffa95`. It reruns the 62 tests for each and restores the file byte for byte.
  - `gitprobe/` is a throwaway repo for the clean-tree guard.
  - `run_vh05_fix.py` is a scratch prototype of the R3-1 fix, used only to show that the fix is feasible. It is not a patch.

## Verdict: PASS WITH FIXES. One P1 (R3-1) must be fixed, with its test, and diff-checked before any real `report`

- **What is fixed** (PROVEN, details under "The asked checks"):
  - R2-2, R2-3, R2-4, F4 and F6 are met.
  - The F6 pins are the reviewed files, checked before any git question.
  - R2-1's per-run cut computes exactly the rule it states: 72 of 72 cut cells match my SQL.
  - On a complete store it equals `vh05.measure` (7 of 7 runs).
  - `vh05.py` and the pre-registration are unchanged.
- **New P1 (R3-1).** The run's stocks are "the universe stocks with a bar on its signal session". So a stock last pulled before that session closed (stale) is silently left out of the run, instead of holding it back. A run can then be measured on the few stocks that were re-pulled, with every check reading complete. This is round 1's F1 again, moved to the signal session.
  - The design is the one I proposed in round 2 (R2-1's fix, and R2-4's K11 test), so the miss is mine. Quinn built it as I wrote it.
  - Round 2's global cut did not have this hole (probe A).
- **One P2 (R3-2).** The runner's sample-timing rules (the per-run 99% cut, the "ended" credit, the universe-only panel) are not in the pre-registration. They should be recorded in a dated Changes entry before the first real report, while no real d exists.
- **Six P3 items** (R3-3 to R3-8).
- **F2 is rightly left as a needed Changes entry** (below).

## Findings (ranked)

**R3-1 · P1 · PROVEN (mechanism, synthetic store) / INFERRED (how often): a run whose signal session falls after a stale group's last pull is measured on the re-pulled stocks only** (`run_vh05.py:328-335`, `:285-293`; the docstring claim at `:16-20`).
- **What the code does:**
  - `run_cut` takes as the run's stocks those with a bar on its signal session (`:329`).
  - A stale stock, last pulled before that session closed, has no bar there, so it is not one of the run's stocks and cannot hold the cut back.
  - `signal_coverage` counts as "trading then" only stocks with a bar on or after the session (`:293`), so the stale stock leaves that denominator too.
  - Presence counts any OK bar, so it passes.
  - The exclusion of stale stocks is right only for a stock a later pull shows had ended. A stock that has simply not been pulled since is unknown, not ended.
- **Evidence** (`probe3.py`, probe A). 300 stocks, all pulled on 2027-01-30, so their bars end on 2027-01-29. 30 of them (Q270 to Q299, among them the run's 9 picks) were pulled again on 2027-05-03. The run is 2027-02-07: signal 2027-02-08, exit about 2027-03-11.

  | Runner | Run 2027-02-07 | Signal-session cell | Cut cell |
  |---|---|---|---|
  | round 2 (`ade98288`, one cut for the panel) | pending | (blank) | none: the panel is cut at 2027-01-29 |
  | **round 3 (`9fcffa95`)** | **measured: 5 of 9 picks, d20 −5.54%** | "30 of 30" | "2027-04-30 (30 of 30)" |
  | scratch prototype of the fix below | pending | "30 of 30" | "2027-01-29 (300 of 300)" |

  - The run's controls come from 6 distinct stocks, all among the 30.
  - The report says nothing about the other 270. Every printed check reads complete.
- **The same hole, inside a run's window** (probe L08b, run 2027-01-03, whose exit lies after 2027-01-29):
  - built as it is, that run waits, correctly;
  - under the surviving mutant L08b (R3-7), it is measured on 2 of 9 picks, with its cut cell unchanged.
- **Scenario** (INFERRED).
  - A reload covers only part of the universe, more than one hold (about four weeks) after the last full load. It could be aborted (a Gateway logout or the Mac asleep), resumed with `--skip-loaded`, or a subset load such as the picks.
  - A report then runs before the rest is re-pulled.
  - Every run whose signal falls between the two pulls, and whose exit the re-pulled stocks reach, is "measured" on the re-pulled stocks alone.
  - A verdict reached on that panel is frozen (R2-5). Before that, a later full reload changes those runs' d (F2).
  - A single pass shorter than four weeks cannot trigger it. The rebuild now running (started 2026-11-13) should not, if it finishes in one pass.
- **Fix:**
  - Take as a run's stocks the universe stocks with a bar on or before its signal session, minus those a pull after the signal's close shows had already stopped (last bar before the signal, reach by pull on or after it).
  - A stale stock then reaches a session before the signal. When over 1% of a run's stocks are stale, its cut falls before the signal and the run waits (`vh05` marks a signal beyond the panel as pending).
  - The signal-session check keeps its job: true holes in stocks pulled after the session.
  - My scratch prototype (`run_vh05_fix.py`, five lines in `run_cut`) passes all 62 tests and makes probe A's run pending.
  - Print the run's stale count next to its cut, so a pending run says why.
  - Correct the docstring at `:16-20`.
  - **Test:** probe A's store. 270 of 300 stocks last pulled before the signal's close, and 30 re-pulled after the exit: the run must be pending, and the cell must show the 270.

**R3-2 · P2 · INFERRED: the runner now decides when a run counts, and the pre-registration does not say how** (`run_vh05.py:16-21`, `:549`, `:561-562`; VH05_PREREG Changes #2, "Counts (F6)").
- **"No rule change" holds for the registered rules** (PROVEN):
  - `vh05.py`, `stats.py`, `panel.py`, `study_stats.py` and `VH05_PREREG.md` are untouched (the asked checks below).
  - Probe C: on a store pulled whole after its last close, the report's d20 and picks used equal `vh05.measure` on the whole store for 7 of 7 runs. That includes 5 stocks that stop trading inside holds, and a pick among them.
- **But the prereg's rule reads "pending while ... beyond the panel's last session", and the runner now picks each run's panel:**
  - the 99% share and its denominator;
  - the "ended" credit by pull time;
  - a universe-only panel, which also leaves out a pick that is in the store but not in the universe file. Today that changes nothing: all 63 picks are in the file (PROVEN), and the store is built from it.
- **Why it matters.** These rules decide which runs enter the first 26 and when. They are sample rules in the sense of PROTOCOL §1.
  - Round 2's global cut was the same kind of rule, and I accepted it without asking for this. That was my miss.
- **Fix:** a dated Changes entry, reviewed and pinned, that records these rules (after R3-1's fix) before the first real report. No real d exists yet, so it still precedes every outcome. It can be the same entry F2 needs.

**R3-3 · P3 · INFERRED: stocks IBKR no longer knows** (`run_vh05.py:92-99`; `scripts/load_history.py` since `222f08a3`).
- **A fresh rebuild.** Those stocks get no bars at all, so presence falls toward the 5,441 floor.
  - The code's comment says so and fails closed.
  - But the remedy ("the loader records the contracts IBKR no longer knows", PROPOSED) is not a task on S08-P06. It could block the first real report.
  - Any change to the denominator must be decided before a d is seen.
- **A kept store, reloaded.** A stock that delists between two pulls is refused at the next one.
  - The loader writes an `unknown_contract` row in its load report, and nothing in the store.
  - So the stock looks stale for good. It holds back every run whose exit lies after its last stored bar.
  - With weekly reloads and listings turning over by about 0.4% a month, such stocks take up an estimated 30 of a run's 55-stock margin.
  - A run held back for good shows as "pending" for ever, and it silently leaves the run-order sample.
- **Fix:**
  - store each unknown-contract answer with its time, so the runner can count the stock as ended;
  - or list, per pending run, the stocks that hold its cut back;
  - add a task for the fresh-store case.

**R3-4 · P3 · UNVERIFIED (IBKR's behaviour): the "ended" credit trusts every pull to be complete up to its fetch time** (`run_vh05.py:312-314`).
- **What happens:**
  - A pull credits every session that closed before it (`bisect_left`, the same rule as `to_bars`).
  - A pull a few minutes after a close, answered before IBKR has that day's bar (or a data-farm answer cut short), counts that session as reached by a stock that traded on it.
- **Effect:** small, within the 1% margin, and the next reload corrects it. But it leaks F1's failure through the "ended" door.
- **Fix:** credit only sessions that closed at least one session before the pull (`sessions[k - 2]`), or test the boundary.
- Mutant L03 (`bisect_right`) survives. It is equivalent unless a pull lands on a close to the microsecond.

**R3-5 · P3 · PROVEN: the clean-tree guard still trusts repo-local state** (`run_vh05.py:116-130`; `gitprobe/`).
- **On a throwaway repo,** with the runner's own `git()` and `STATUS_ARGV`, three things each give an empty status:
  - a path in `.git/info/exclude` hides an untracked file;
  - `update-index --assume-unchanged` hides an edit to a tracked file;
  - `--skip-worktree` does the same.
- **What is exposed.** The rule modules are pinned (F6), but `scripts/run_vh05.py` itself is not, nor are the modules in R3-6. The commit hash recorded would then not describe the code that ran.
- **Fix:**
  - refuse when `git ls-files -v` shows a lower-case tag or `S`;
  - list untracked files with `git ls-files --others --exclude-per-directory=.gitignore`, which ignores `info/exclude`;
  - pin both argvs.

**R3-6 · P3 · PROVEN: F6 pins four modules, but the measurement runs more rule-bearing code** (`run_vh05.py:74-82`).
- **Unpinned modules:**
  - `velocity/research/history.py`: `first_decision`, which sets every signal session. The file changed on 2026-11-11 (S06-P09), after the VH-05 code reviews. `first_decision` itself did not change (PROVEN, `git diff ca406e92 9fcffa95`).
  - `velocity/data/volume.py`: lot factors, then `adv20`, the $5M floor and the decile cells.
  - `velocity/data/calendar.py`: sessions and closes.
  - `velocity/studies/vh.py`: `_ids`.
  - `velocity/engine/costs.py`: `TAF_HOLIDAY`. It changed on 2026-11-12 and 11-13, with `TAF_HOLIDAY` unchanged.
- **Fix:** pin these files as well, or hash the source of the functions used (`inspect.getsource`). Record them in the report.

**R3-7 · P3 · PROVEN: three of my mutants survive where it matters** (`mutate3.py`).
- **L08b: every run measured at the latest run's cut.**
  - It survives because no test has two runs on different cuts.
  - It is harmful: probe L08b turns a pending run into "measured on 2 of 9 picks".
- **L08: every run at the earliest cut.** It survives for the same reason (the safe direction).
- **L04: `pulled` read as a stock's oldest pull.**
  - It survives because every test store has one pull per stock (the restated pull of the J13 test lies beyond its vintage).
  - In a kept store, it would bring back R2-1's stall.
- **Fix:**
  - a test with two runs whose cuts differ, each asserting its own cut and status;
  - a store with two pulls per stock, where the later one shows a stock had ended.
- **Harmless survivors:**
  - L03 (R3-4);
  - L13: presence counting every id read, which duplicates the upstream universe filter that L12 checks;
  - L21: the global config read, which the explicit flags override.

**R3-8 · P3 · PROVEN: docs.**
- The commit message points to "the handoff" for Quinn's 23 mutants. But `9fcffa95` changes only the two code files, and `SESSION_HANDOFF.md` and the S08-P06 note still list R2-1 to R2-4, F4 and F6 as open.
- Update both on merge, with R3-1 to R3-8.

## The asked checks

- **R2-1, "no rule change": met for the registered rules. The new cut has the hole R3-1 describes** (PROVEN).
  - **Rules and prereg unchanged:**
    - neither diff (`ade98288..9fcffa95`, `1cd1381a..9fcffa95`) touches `velocity/`, `resources/` or `docs/studies/`;
    - `sha256sum` gives the pinned hashes for `vh05.py` (`2ccd6d8e…`, the same blob as at round 3 of the code review, `ca406e92`), `stats.py`, `panel.py`, `study_stats.py` and `VH05_PREREG.md` (`9a8ae182…`).
  - **Last commits** (on a full clone: `rev-parse --is-shallow-repository` says `false`; 967 commits):
    - `vh05.py`: `c49b3f42`, 2026-11-04 (round 2's evidence-text fix);
    - `stats.py` and the prereg: `efe6a64a`, 2026-11-04;
    - `panel.py`: 2026-10-14;
    - `study_stats.py`: the initial commit.
  - **The cut is what it says:**
    - 72 of 72 cut cells equal my SQL, over 12 random rebuilds: pulls spread over 12 days, or 1 to 8 stocks pulled weeks early, with 6 or 8 stocks ending;
    - probe C gives parity on a complete store;
    - the R2-1 test's four ended stocks no longer hold any run back.
- **R2-2: met** (PROVEN).
  - Every signal session from the panel's first to the store's last is checked, present or not (`:555`).
  - The all-300-missing case is refused ("0 of 300"), and so is a session that no stock spans ("0 of 0").
  - L14 and L15 are killed.
- **R2-3: met for user and system config** (PROVEN).
  - `GIT_*` is stripped, the global and system config are replaced, `core.excludesFile` and `fsmonitor` are overridden, and the status argv is pinned.
  - The real-repo test with a hostile HOME, XDG ignore, local config and `GIT_DIR` passes. L20, L22 and L23 are killed.
  - Repo-local state remains (R3-5).
- **R2-4: met** (PROVEN).
  - K03 and K04 (L05, L06) are killed by the 3-versus-4 test.
  - K06's intent (L12, outside stocks as controls) is killed. K06 as written (L13) is now a duplicate.
  - K11 (L16) is killed.
- **F4: met** (PROVEN).
  - Only a plain `false` passes, so an old git's echo is refused. The check comes first.
  - A real `--depth 1` clone is refused. L17 is killed.
- **F6: met** (PROVEN).
  - **The pins.** Each of the four pins equals the SHA-256 of its file as imported, and `vh05.py`'s is the file in place at round 3 of the code review.
  - **The order.** `check_prereg`, then `check_rules`, then the shallow question. The test asserts no git call.
  - **The floor.** The `$5` / `$5M` check reads `panel`'s own names, bound at import, which are the values `add_features` uses.
  - **The report.** It records the four hashes.
  - **`main`.** It prints each report's SHA-256, plus a must-commit line for a verdict.
  - **Mutants.** L18, L19, L24 and L26 are killed.
  - Gaps: R3-6.
- **F2: rightly left as a needed Changes entry** (PROVEN for the code; the reasoning is INFERRED).
  - Nothing in the code freezes a run's d or spends a look. Either would change the registered decision procedure, so it needs a dated Changes entry, a review and a new pin. The runner cannot do it alone.
  - The prep is sound. The `vh05-runs v1` block carries every run's numbers at `.17g`, and the test reads them back exactly (L25 is killed).
  - Every report re-reads the monitors too, so the entry should cover them.
  - It is due before the 26-run look (about 2027-03). It is cheapest to write it together with R3-2 before the first real report.

## Mutants (PROVEN, `mutate3.py` on a `git archive` copy of `9fcffa95`; baseline 62 passed)

27 mutants: 21 killed, 6 survive, three of which matter (R3-7). L08b was run on its own, after the other 26.

| Killed (21) | Survive (6) |
|---|---|
| L01 reach ignores the pull; L02 one session too far; L05/L06 cut ±1 rank; L07 members = every stock; L09 no cut; L10 cut not applied; L11 ended `<=`; L12 no universe filter; L14 R2-2 reverted; L15 0-of-0 passes; L16 K11; L17 shallow; L18 rules after git; L19 floor; L20 `GIT_*` kept; L22 excludesFile; L23 untracked flag; L24 must-commit; L25 6 digits; L26 pins vs themselves | **L08b** (latest cut for all, harmful); **L08** (earliest cut for all); **L04** (oldest pull); L03 (`bisect_right`, equivalent); L13 (duplicate); L21 (duplicate) |

## Runs (PROVEN, this checkout at `9fcffa95`)

- `tests/velocity/test_run_vh05.py`: 62 passed.
- `tests/velocity`: 2,690 passed, 10 skipped.
- `tests`: 3,083 passed, 12 skipped.
- `resources/tests`: 292 passed, 1 skipped.
- These match the commit's counts. `py_compile` is clean on both files.
- `trello_sync.py --check`: backlog OK, 173 cards.
- `git status` was clean before this review's commit, which adds this file only.

Scratch evidence, not committed: `probe3.py`, `mutate3.py`, `run_vh05_fix.py` (the prototype) and `gitprobe/`, in `/tmp/claude-0/-home-user-velocity/cbe1c381-a422-5d85-b702-157e39bfe92a/scratchpad/r3/`.
