# Review, round 4 (diff check): S08-P06, Quinn's R3-1 fix to the VH-05 runner (`39c198d`)

- **Reviewer:** Juno (velocity-reviewer), 2026-11-16, cloud session. I wrote none of this code. No IBKR, no orders, no Trello writes, no secrets, no V1.
- **Under review:** `39c198d` against its parent `142e049`, in three files: `scripts/run_vh05.py`, `tests/velocity/test_run_vh05.py`, and `docs/studies/VH05_PREREG.md` (its third Changes entry).
  - The branch head `23e4b80` merges `main`. It leaves all three files byte-identical to `39c198d`.
- **Checked against:** round 3 (`docs/reviews/S08-P06_RUNNER_REVIEW_ROUND3_2026-11-15.md`, R3-1 and R3-2, plus round 1's F2) and `AGENTS.md`.
- **Method.** My own scripts, kept in the scratchpad, outside the repo. None of them calls the runner to compute an expected answer.
  - `probe4.py` builds its own stores with its own pull model: a pull keeps the sessions closed before it. It computes each run's members, reach, stale count, cut, status and the order rule from the text of Changes #3. It finds each signal session itself with `exchange_calendars`. Its d reference is `vh05.measure` (pinned rule code) on the store cut at my cut.
  - `mutate4.py` applies 9 mutants, one at a time, to a `git archive` copy of `39c198d`. It restores the file byte for byte after each.
  - I also ran the new tests against the round-3 runner and pre-registration (`142e049`), in a scratch copy.

## Verdict: PASS WITH FIXES. No P1. One P2 (R4-1) to settle before the first real `report`

### The asked checks

- **R3-1 is fixed** (PROVEN).
  - **The new tests fail on the old code.** On the round-3 runner, probe A's run (`test_a_run_whose_stocks_were_not_pulled_since_its_signal_waits_and_says_why`, `test_run_vh05.py:462`) is "measured". It is now pending, with "2026-11-30 (300 of 300, 270 stale)".
  - The 3-versus-4 boundary test (`:488`) fails there too: the old runner gave "2027-01-15 (297 of 297)" and "(296 of 296)", both measured.
  - **Independent probe, 24 random kept stores.** They mix stale groups, partial re-pulls, stocks that end and are pulled after they end, late listings, and 3 ids outside the universe.
    - 384 of 384 cut cells equal mine exactly, stale and ended counts included; 124 of the cells have stale stocks.
    - 384 of 384 statuses match, among them 9 held runs.
    - 160 of 160 measured runs have d20 and d20 at 2x exactly equal to `vh05.measure` on the store cut at my cut.
    - In all 24 stores, no run is measured after a pending one.
  - My first pass disagreed on 2 of 192 stale counts. The fault was mine: in my probe, a pull landing exactly on a signal's close covered that session. The runner's rule is consistent with the pull model: a pull at a close does not include that close.
  - **Mutants: 9 of 9 killed.** They were:
    - members back to "a bar on the signal session" (R3-1 itself);
    - R3-7's L08b (every run at the latest cut) and L04 (the oldest pull);
    - no exclusion of stocks that stopped before the signal (R2-1 comes back);
    - the hold not applied;
    - a held run keeping its d20;
    - pending v2.1 runs holding v2.3+ runs;
    - the stale count dropped from the cell;
    - the second-record guard off.
- **The stale count is printed** (PROVEN). The cut cell reads ", N stale", and both the tests and the probe check it.
- **R3-2 and F2 are handled** (PROVEN).
  - **A dated entry, not a silent edit.** Changes #3 is dated 2026-11-16 and is appended only. The parent's file is a byte prefix of the new one (12,943 of 18,879 bytes).
  - **The hash chain is consistent.**
    - The entry's "Previous SHA-256" `9a8ae182…` is the SHA-256 of the parent's file.
    - The new `3fb388dc…` is the hash of the file at HEAD. It equals the runner's pin (`run_vh05.py:79`), the test's assertion and the S08-P06 note.
    - The registration hash `a4a8882b…` is still in the original backlog note. The chain runs a4a8882b → cda6fa4e → 9a8ae182 → 3fb388dc.
  - **The entry's rules match the code:** members, reach and "ended", stale, the per-run 99% cut, signal holes, the order rule, the printed counts, and the freeze. The freeze is not built, so the runner refuses a second record (`:598`), and a test covers that refusal.
  - **Facts the entry states:**
    - 63 of 63 picks are in the universe file;
    - no `VH05_RESULT_*` file appears in this clone's history (shallow, from 2026-11-13) or on disk.
- **Nothing is weakened** (PROVEN).
  - `vh05.py`, `stats.py`, `panel.py` and `study_stats.py` hash to their pins, and the diff touches nothing under `velocity/` or `resources/`. Controls, costs, the unit and the looks are untouched.
  - Bars are still read at the vintage (the known-at filter in `load_panel` is unchanged).
  - Members only set a run's cut; they never choose controls.
  - The new rules only make runs wait (fail closed). The order rule closes the out-of-order path that per-run cuts opened.
- **Runs:** `tests/velocity/test_run_vh05.py` gives 68 passed. `py_compile` is clean on both files. Nova runs the full suite.

## Findings (ranked)

**R4-1 · P2 · mechanism PROVEN, timing INFERRED, IBKR's answer for a dead conId UNVERIFIED: the R3-1 fix turns R3-3 (kept store) into a stall before the 26-run look** (`run_vh05.py:348-357`; `scripts/load_history.py:66-74`).
- **What changed.**
  - A stock with no pull since before a run's signal is now stale, for that run and for every later one.
  - A stock that stops trading and is then refused (`unknown_contract`) gets no new pull, because the loader stores nothing for it. So does one that gets an empty answer. Either way it is stale for good.
  - Round 3's code dropped such a stock from later runs. Now these stocks pile up.
  - The boundary test shows the mechanism: 4 stocks without a re-pull hold the run.
- **When it binds** (INFERRED).
  - The margin is 54 of 5,495 stocks per run.
  - At round 3's estimate of about 0.4% a month (about 22 stocks), a kept store fills that margin about 2.5 months after its rebuild (started 2026-11-13), so by late January 2027.
  - Run 26 (2027-02-28, exit about 2027-03-30) would then carry about 75 stale stocks and wait for good. Under the order rule, so does every run after the first run that is stuck.
  - So the first look is never read.
  - A fresh rebuild hits presence instead, and earlier (R3-3, the fixed denominator).
- **Why now.**
  - The stall fails closed and shows in the report (pending, "N stale"), and the entry's known limits name it.
  - But the same entry says a remedy that changes which stocks count needs its own dated entry before any d. That puts the remedy on the critical path to the first real report.
- **Fix.**
  - The loader records each refused or empty answer with its fetch time, for example in a pull log.
  - The runner counts such an answer after the signal's close as "ended at its last bar", the same credit a pull with no later bar gets. Presence uses the same record.
  - Write a fourth dated Changes entry, reviewed and pinned, before the first real `report`.
  - Tests: 4 stocks refused after the signal leave the run measured; 4 stocks never pulled make it wait.
  - Add it as a task on S08-P06.

**R4-2 · P3 · PROVEN: a held run still shows its H = 20 exit and picks used** (`run_vh05.py:360-376`).
- `hold_after_pending` clears only `d20`, `d20_2x` and `matured20`.
- In probe store 1, run 2026-10-18 reads "held | 9 of 9 | n/a | n/a" with exit 2026-11-17. Its block row is `2026-10-18,held,…,2026-11-17,2026-12-04,9,,,…`.
- Changes #3 freezes "entry, exit, picks used … once it exists" at the first recorded report. So a held run's exit and picks used could be frozen from one vintage, and its d20 taken from a later one.
- No effect today: a second record is refused.
- **Fix:** blank `exit20` and `n_used` for held runs. Or make the freeze's own entry say that a held run's H = 20 numbers freeze with its status.

**R4-3 · P3 · PROVEN: hygiene.**
- **The pin comment.** At `run_vh05.py:75-78` it still says "Juno's diff-check of it is due before any real report". Point it to this review.
- **S08-P06 has no tasks for:**
  - building the F2 freeze (reviewed, with a new pin) before a second recorded report;
  - R4-1 (with R3-3);
  - R3-4 to R3-6, still open.
- **`SESSION_HANDOFF.md`** still stands at round 3. Update it on merge (R3-8).

Scratch evidence, not committed, in `/tmp/claude-0/-home-user-velocity/7141d04f-e037-5c6f-ae9f-e9091b6f3e40/scratchpad/r4/`: `probe4.py`, `probe4.log`, `mutate4.py`, `old/` (the round-3 runner with the new tests) and `mut/`.
