# Review: S08-P06, the VH-05 runner (`scripts/run_vh05.py`, `tests/velocity/test_run_vh05.py`)

- **Reviewer:** Juno (velocity-reviewer), 2026-11-15. I wrote none of this code. No IBKR connection, no orders, no Trello writes, no secrets, no V1.
- **Under review:** `wip/S08-P06-run` at `479ad26` (Quinn, "VEL-S08-P06: VH-05 runner script"): `scripts/run_vh05.py` (398 lines) and `tests/velocity/test_run_vh05.py` (327 lines, 43 tests).
- **Checked against:**
  - `docs/studies/VH05_PREREG.md` and its two dated Changes entries, mainly "Reports" (F9), "Known time" (F8) and "Looks";
  - `docs/studies/PROTOCOL.md` §§1-3;
  - `AGENTS.md` (immutable results, no silent overwrite, fail closed, no leakage);
  - round 2's R2-5 (`docs/reviews/S08-P06_REVIEW_2026-11-04.md`).
- **Method.** My own scripts, in the session scratchpad and outside the repo. None of them uses the runner to compute an expected answer.
  - `mutate.py`: 22 mutants applied one at a time to a `tar` copy of the tree (never the review checkout), with the 43 tests rerun for each and the file restored byte for byte.
  - `stale_probe.py`: synthetic DuckDB stores built from the test's own bar generator: one complete, one with uneven freshness.
  - `append_probe.py`: `append_run` on temporary copies of `VH05_RUNS.csv`.
  - The rebuild's load order was read from `scripts/load_history.py` and `velocity/data/sources/ibkr_history.py`.

## Verdict: PASS WITH FIXES

- **No P0.** The runner is read-only on the store (every DuckDB connection is `read_only=True`) and has no IBKR, network or order path (PROVEN by reading; the test checks the store's bytes are unchanged).
- **R2-5 is met in code** (PROVEN, details below):
  - the decided-study guard runs before any data is read;
  - reports are created with exclusive create, so none is ever overwritten;
  - the pre-registration pin is the reviewed hash;
  - the append offset rules do what the commit says.
- **One P1 must be fixed before the first real `report`, dry run or record (F1).**
  - The 99% coverage guard counts stocks that have *any* bar. The multi-day, alphabetical rebuild now running will leave stocks ending on different sessions.
  - Runs whose exit falls in that spread are then reported as "measured" on whichever stocks loaded late. On synthetic data, one run's d flipped sign.
- **One P2 needs a dated Changes entry before the 26-run look, about 2027-03 (F2).** A later vintage can read a look that an earlier report already read.
- **Four P3 items (F3 to F6):**
  - five of my 22 mutants survive (F3); J09 and J13 should be closed with F1;
  - a shallow clone weakens the history guard (F4);
  - `append` accepts entries that silently move the sample (F5);
  - a verdict is frozen only once someone commits it, and the rules as code are not pinned (F6).

## Findings (ranked)

**F1 · P1 · PROVEN (synthetic store, and the loader's code): the coverage guard counts presence, not freshness, so runs are measured on a thinned cross-section** (`run_vh05.py:174-187`, `:348-351`; `velocity/studies/vh05.py:342`).
- **What the code does:**
  - `coverage()` counts universe stocks with a bar known at the vintage, on any session.
  - `_one_run` treats a run as matured once its exit session exists anywhere in the panel (`pos + 1 + h < len(sessions)`, over all stocks' sessions together).
  - A stock whose bars stop earlier has no exit row (`panel.forward`), and it is dropped without notice: a control leaves its pick's mean, and a pick goes to `no_result`.
- **Why the real store will look like this (PROVEN from code and notes):**
  - `load_history.py:48,65` loads stocks one at a time in the universe file's order, which is alphabetical (the file starts AACG, AACI).
  - Each pull asks for bars up to now (`endDateTime=""`, `ibkr_history.py:102`), so each stock ends at the last session before its own fetch.
  - The rebuild started 2026-11-13 and had loaded 665 of 5,495 stocks by 2026-11-15 (S08-P06 note).
  - `--skip-loaded` skips any stock that already has a bar (`store.loaded_ids`), so the only way to add new bars is another full reload, with the same spread.
- **Evidence (`stale_probe.py`).** Two synthetic stores of 300 stocks, all 300 in the universe file (100% coverage). In the stale one, stocks S000 to S149 end 10 sessions before the panel's last session.

  | Run | Full store: picks used, d20 | Stale store: picks used, d20 |
  |---|---|---|
  | 2026-11-29 | 9 of 9, +0.05781 | 9 of 9, +0.05781 |
  | 2026-12-06 | 9 of 9, **−0.02978** | 6 of 9, **+0.00839** |
  | 2026-12-13 | 9 of 9, +0.01356 | 7 of 9, +0.00552 |

  - The guard passes both stores, and both reports say "pending: 0; unmeasured for good: 0", with every run "measured".
  - In the stale store, only 150 of 300 stocks have a bar on the panel's last session. The report says nothing about it.
- **Scenario.**
  - Run 2026-10-18 buys at the 2026-10-20 open and sells at the open of **2026-11-17** (PROVEN, `calendar_signal` and the XNYS sessions). That date falls inside the rebuild's window.
  - Once that run is appended, the first real report measures it only on stocks fetched after the 2026-11-17 close, and records the result as measured.
  - Every later reload repeats the problem for the newest runs. A verdict reached on such a panel is frozen for good (R2-5).
  - The runs now in the file (to 2026-10-04, exit 2026-11-03) are not affected yet (PROVEN).
- **Fix.**
  - Apply `MIN_COVERAGE` at the panel's end. Take each covered stock's last session, and cut the panel at the latest session that at least 99% of the universe file reaches. Runs beyond the cut stay pending. Alternatively, refuse to run.
  - Print that session and its count in the data-vintage line.
  - Check each run's signal session the same way: a hole there thins the control pool.
  - Test: the probe above, asserting that the 2026-12-06 and 12-13 runs are pending (or the run is refused) and that the cut session is stated.

**F2 · P2 · PROVEN (code) / INFERRED (how often): a later vintage can read a look that an earlier report already read** (`run_vh05.py:325-364`; VH05_PREREG Changes #2, "Looks" and "Reports").
- **What the code does:**
  - Every report recomputes every past run from the newest bar versions.
  - Nothing compares the result with what earlier reports recorded. The freeze starts only once a verdict exists.
- **Why past d moves (INFERRED):**
  - F1's spread; F1's probe shows a sign flip.
  - A reload of the store.
  - IBKR's split restatement (ADR-001). It moves the $5 floor and the per-share costs, so the eligible pool changes, and the seeded draw from the pool changes with it.
- **Scenario.**
  - The 26-run report reads INCONCLUSIVE (one-sided p 0.003 against the 0.002 level) and is committed as progress.
  - A reload changes some controls. The next report reads the same first 26 runs as p 0.0015 and writes a VERDICT, "PASS at run 26".
  - The 26-run look has been read twice, and the second reading decided. The monitors can be re-read in the same way: a crossing can appear at a run that earlier reports showed as uncrossed.
- **The text.** The prereg says "A later vintage that changes past d is a new dated report, never a new verdict". The runner honours it only after a verdict.
- **Fix.** This needs a dated Changes entry first, because the prereg is silent on vintages before a verdict.
  - Each report carries its per-run d in a block a machine can read.
  - The next report shows the change for each run (the largest |Δd|).
  - A look that a committed report has read stays spent. Later reports carry its outcome forward, and only the monitors and the next look can decide.
  - Simpler alternative: freeze each run's d at the first report that measured it.
  - Due before the 26-run look, about 2027-03.

**F3 · P3 · PROVEN: five of my 22 mutants survive** (`mutate.py`; the tests kill the other 17).

| Mutant | Change in `run_vh05.py` | Result |
|---|---|---|
| **J09** | `run_report` skips `check_prereg` (the hash is hard-coded) | survives: the pin is tested only by calling `check_prereg` directly |
| **J13** | bars read at `now` instead of the vintage (`load_bars(..., now)`) | survives: no test runs a successful report at a vintage before a later bar version |
| J03 | `git log` without `--all` | survives: `FakeGit` ignores the arguments |
| J21 | `git status --porcelain --untracked-files=no` | survives: the same |
| J22 | `under()` accepts only `docs/studies` itself, not a subfolder | survives (minor) |

- Killed: J01, J02, J04 to J08 (R2-5 wiring), J10, J11, J12, J14 to J20.
- **Fixes:**
  - **J09:** a `run_report` test with `prereg=<edited copy>` that expects "reviewed", with no `rev-parse` call.
  - **J13** (the known-at path): store a restated version of some bars known one day after `LOADED`, report at a vintage between the two, and assert that "the newest bar read" is `LOADED` and that d equals the measurement at that vintage.
  - **J03 and J21:** make `FakeGit` assert the exact argv for `log` and `status`, or add one test on a real temporary git repo with a verdict on another branch and an untracked file.

**F4 · P3 · PROVEN: the history guard trusts a shallow clone** (`run_vh05.py:332`).
- This clone is shallow: 70 commits, and `.git/shallow` exists.
- A verdict report added and deleted before the shallow boundary is invisible to `git log --all`.
- **Fix:** refuse to `report` when `git rev-parse --is-shallow-repository` prints `true`.

**F5 · P3 · PROVEN: `append` accepts entries that silently move the sample** (`run_vh05.py:109-120`; `append_probe.py`).
- **Accepted:**
  - a known time a month after the run date (`2026-11-11T23:59-08:00` for run 2026-10-11, a one-digit slip);
  - a later run with an earlier known time than the run before it;
  - a ticker that is not in the universe file (`LXH`);
  - `2026-10-11T05:00Z`, which is 22:00 on 2026-10-10 in Vancouver, before the run date. The date check reads the calendar of the stated offset.
- **None of these leaks.** Each either moves the known time later, or (the UTC case, on a Sunday run) feeds the same Monday close.
- **Each moves the sample**, which the docstring says `append` refuses. The file is append-only, so fixing a slip later means a hand edit of a registered input.
- **Fix:**
  - refuse a known time more than 7 days after the run date, and one that is not after the previous run's known time;
  - check the run date in Vancouver time (−07:00 or −08:00) for a UTC entry too;
  - refuse a ticker that is not in `BROAD_UNIVERSE_2026-10-12.csv`, unless the operator passes an explicit flag.

**F6 · P3 · INFERRED: a verdict is frozen only once someone commits it, and the rules as code are not pinned** (`run_vh05.py:16-17`, `:342`, `:390-391`).
- **The uncommitted window:**
  - The record writes an untracked file and prints only `wrote <path>`. A `git clean -fd` before the commit erases the freeze without trace.
  - **Fix:** for a verdict, print a must-commit line with the file's SHA-256 (or commit it, as the push rules allow).
- **The code is not pinned:**
  - The pre-registration is pinned, but `vh05.py`, the rules as code, is not. A committed but unreviewed change to `_decide` would record a verdict with only a commit hash to show for it.
  - **Fix:** pin the reviewed blob hashes of `velocity/studies/vh05.py`, `stats.py` and `panel.py` next to `PREREG_SHA256`, or at least record them in the report.

**Nits (optional):**
- `append_run` does not `fsync` the temporary file before `os.replace`.
- `coverage()` counts a stock whose bars are all SUSPECT. `load_panel` reads `quality = 'OK'` only.

## The asked checks

- **Refuses to recompute a decided study (R2-5): met** (PROVEN).
  - `check_prereg` runs first. The decided guard comes next, before `rev-parse`, the store and the coverage query. The test points `--db` at a missing file and asserts no `rev-parse` call.
  - The guard finds a verdict three ways: on disk by name, on disk by the `Study status: DECIDED` line (a renamed report), and in `git log --all` history by name.
  - Other studies' verdicts do not block VH-05.
  - A dry run outside `docs/studies` that reaches a verdict writes nothing.
  - The record needs a clean tree (untracked files included) and the registered picks file.
  - `is_decided` makes INCONCLUSIVE final at 52 runs and not at 26.
  - J01, J02, J04 to J08 are killed. The gaps are F2, F4 and F6.
- **Pre-registration hash pin: correct** (PROVEN).
  - `sha256sum docs/studies/VH05_PREREG.md` gives `9a8ae1829f83d3a89a9646782a34e7acb9ca4cb0c6b3eda2a8cba201d53748c4`.
  - That equals `PREREG_SHA256` and the hash in the S08-P06 note of 2026-11-04 (round 2's R2-1).
  - A one-line edit is refused. The wiring into `run_report` is untested (J09).
- **Append offset rules: correct** (PROVEN).
  - Accepted: only −07:00, −08:00, `Z` and +00:00.
  - Refused: a naive time, a date alone, `PDT`, `-0700`, +07:00, −05:00 and a future time.
  - The whole new file must pass `vh05.load_runs` before `os.replace`. The engine label must match the run date, and the picks must be 9 distinct tickers.
  - J15 to J19 are killed. F5 lists what still gets through.
- **`MIN_COVERAGE = 0.99`: a sensible floor for presence, but not enough on its own** (PROVEN).
  - 0.99 of 5,495 needs at least 5,441 stocks.
  - The 2026-10-14 store held 5,476 (99.65%), and about 19 never load, so 100% cannot be reached. The margin is 35 stocks.
  - It refuses the current 665 of 5,495.
  - Keep 0.99, and also apply it at the panel's last session (F1).
- **Tests bite: mostly.**
  - 17 of my 22 mutants are killed, including every R2-5 guard mutant.
  - The two that matter are J09 (the pin's wiring) and J13 (the vintage of the bars read).

## Runs (PROVEN, this checkout at `479ad26`)

- `tests/velocity/test_run_vh05.py`: 43 passed.
- `tests/velocity`: 2,669 passed, 10 skipped.
- `py_compile` is clean on both files.
- `trello_sync.py --check`: backlog OK.
- CI installs duckdb (`requirements/data.txt:5`) and runs `tests/velocity`, so `importorskip("duckdb")` does not skip this file there.
- `git status` was clean after every run.

Scratch evidence, not committed: `mutate.py`, `stale_probe.py` and `append_probe.py` in `/tmp/claude-0/-home-user-velocity/02a35ee9-2019-5d81-b0fb-f6f2c5352051/scratchpad/mut/`.

## Round 2: the fixes at `b379fea` (2026-11-15)

- **Under review:** `git diff 479ad26..b379fea`. Quinn's "VEL-S08-P06: runner fixes after Juno's review (F1, F3, F5)" changes `scripts/run_vh05.py`, `tests/velocity/test_run_vh05.py`, the S08-P06 note and one team.log line. My round-1 commit `f9afd3e` sits inside that range and is not re-reviewed.
- **Method.** My own scripts in the scratchpad, run on two `git archive` copies of `b379fea` and never on the review checkout:
  - `r2/mutate2.py` applies 24 mutants: the five round-1 survivors again, plus 19 new ones on the cut, the signal check and the ticker check. It reruns the 50 tests for each and restores the file byte for byte.
  - `r2/probe2.py` holds three probes: my own SQL for the cut on the round-1 stale store, a whole-session hole, and four stocks that stop trading.
  - `r2/gitprobe/` is a throwaway git repo for the argv that `FakeGit` now pins.

### Verdict: PASS WITH FIXES

- **What is fixed** (PROVEN):
  - F1 is fixed for the case I raised.
  - J09, J13, J03, J21 and J22 are killed.
  - F5's ticker check works, and a real outside pick needs the explicit flag.
- **Severity:** no P0 and no P1.
- **New findings:**
  - One new P2 (R2-1) must be settled before the first real report. The cut is measured against a fixed list, the 2026-10-12 universe file, so a stock that stopped trading looks the same as one loaded early. On my synthetic store, 4 genuine endings out of 300 stocks put every run on hold for good.
  - I endorsed "keep 0.99" in round 1 without seeing this, and I suggested this cut, so the miss is mine as much as the author's.
  - Three P3 items (R2-2 to R2-4).
- **Still open from round 1,** tracked on the S08-P06 card (PROVEN from the note): F2 (P2, before the 26-run look), F4, F5's other three items, and F6.

### Round-1 items

**F1 (P1): fixed** (PROVEN).
- **How the cut works:**
  - `panel_cut` (`run_vh05.py:197-208`) takes each universe stock's last OK bar, read at the vintage.
  - It cuts the panel at the `ceil(0.99 × N)`-th latest of them, and the bars after the cut are dropped (`:390`).
  - So `vh05`'s maturity test (`pos + 1 + h < len(sessions)`) can no longer mature a run on the late-loaded stocks alone.
- **Probe on the round-1 stale store** (S000 to S149 end on 2026-12-31):
  - My own SQL gives a cut at 2026-12-31, with 300 of 300 stocks reaching it, and the report states the same.
  - Run 2026-11-29 keeps its d (+5.78%, 9 of 9 picks).
  - Runs 2026-12-06 and 2026-12-13 are pending. In round 1 they were measured on 6 and 7 of 9 picks, and one d had the opposite sign.
- **The data lines** now state the cut session, its count and the store's last session. The presence count now reads OK bars only, which closes the round-1 nit.
- **The signal-session check** (`:392-398`) refuses at 296 of 300 and passes at 297 of 300, the test's boundary; K09, K10 and K12 are killed.
  - A refusal stops every later report until that session is re-pulled, which means a full reload (round 1's `--skip-loaded` note). That fails closed, as intended.
- **Mutants:** K01 (cut not applied), K02 (cut at the freshest stock), K05, K07 and K08 are killed. K03 and K04 survive (R2-4).

**F3 J09: fixed** (PROVEN).
- `test_a_report_under_an_edited_prereg_stops_before_git_or_data` passes an edited pre-registration to `run_report` and asserts that git is never called.
- My J09 mutant fails it.

**F3 J13: fixed** (PROVEN).
- `test_bars_are_read_at_the_vintage_not_at_now` stores a restated pull known one day after `LOADED` and reports at a vintage between the two.
- It checks that the restatement moves d, and that each run's d equals the measurement on a store without the restated pull. Its expected values therefore come from a second store, not from the vintage filter under test.
- My J13 mutant fails it.

**F3 J03, J21, J22: fixed as far as the argv goes** (PROVEN).
- **The pinned argv:**
  - `FakeGit` now answers only the exact argv in `GIT_ARGV` (`test_run_vh05.py:101-119`).
  - Any other call raises an `AssertionError`, which no `pytest.raises(SystemExit)` swallows.
  - J03 and J21 fail the first test; J22 fails the clean-tree test.
  - A future call, such as F4's `rev-parse --is-shallow-repository`, will fail until the test pins it, which is the point.
- **On the throwaway repo:**
  - The pinned `git log --all --name-only --format= -- docs` lists two verdict files: one on another branch, and one added and then deleted on main.
  - Without `--all`, the branch one is missing.
  - The pinned `git status --porcelain` is weaker than it looks (R2-3).

**F5 ticker check: fixed** (PROVEN).
- `append_run` refuses a pick whose `ticker_key` is not in `BROAD_UNIVERSE_2026-10-12.csv` (`:133-136`), before it reads the picks file. `--allow-outside-universe` records such a pick (`:424-432`).
- Mutants K15 to K18 are killed: the check switched off, the flag ignored, the file read without `ticker_key`, and the CLI not passing the flag.
- The other F5 items stay open and are tracked on the card: a known time more than 7 days after the run date, one not after the previous run's, and UTC entries checked against Vancouver's date.
- The temporary file is now `fsync`ed before `os.replace` (round-1 nit).

### New findings (ranked)

**R2-1 · P2 · PROVEN (mechanism, synthetic store) / INFERRED (timing): the cut treats a stock that stopped trading as a stale one, so the study can stall for good** (`run_vh05.py:197-208`, `:66`).
- **What the code does:**
  - The denominator is the 2026-10-12 universe file, and it never changes.
  - A stock "reaches" a session only when it has a bar on or after that session.
  - So a stock taken over, merged or delisted after 2026-10-12 never reaches a later session, however fresh the store is.
- **Evidence** (`probe2.py`, P3). I used the tests' store, with 4 of 300 stocks (1.3%) ending on 2026-09-30.
  - Those 4 stocks were fetched with the others (known at 2027-01-18), so they ended; they are not stale.
  - The report cuts the panel at 2026-09-30 and lists all 7 runs as "pending" (exits from 2026-10-08 on), although 296 stocks reach 2027-01-15.
  - No later store can move the cut, because those 4 stocks never trade again.
- **Why it should happen on the real store** (INFERRED):
  - **The margin is about 33 stocks.** The 2026-10-14 store had bars for 5,476 of the 5,495 universe stocks. `vh._ids` keeps one id per contract (MIMI/AXNX, SKK/RNTZ), so about 5,474 stocks reach `panel_cut`, and 5,441 are needed. So about 33 stocks may end before the cut session.
  - **The margin should run out in about six weeks.** US listings turn over by several percent a year: takeovers, SPAC mergers and exchange delistings. At 5% a year, that is about 23 of the 5,495 stocks a month. So about six weeks after 2026-10-12, near the exit of the 2026-10-25 run, the cut would stop moving forward.
  - **A full rebuild hits the presence floor instead.** IBKR does not serve history for most delisted stocks (UNVERIFIED for its exact policy), so they would load no bars at all. That pushes the count of loaded stocks toward the 5,441 floor, and the runner then refuses every report as "half-loaded".
- **Why it matters:**
  - The runner fails closed, so it never writes a wrong number.
  - But the study cannot reach its 26-run look (about 2027-03) unless someone changes `MIN_COVERAGE` or the universe file after seeing the data.
  - Meanwhile the report calls runs "pending" that no reload can measure.
- **Fix** (the author's choice; due before the first real report):
  - **Judge each run on its own cross-section.** A run's exit counts as reached when at least 99% of the universe stocks with a bar on its signal session either have a bar on or after the exit session, or were fetched after the exit's close.
    - "Fetched after" means the stock's newest `known_at` is later. Each pull stores every bar again under its own `known_at` (`velocity/data/store.py:42-68`), so a pull that returned no later bar shows the stock ended, not that it is stale.
    - Only stocks that stop trading inside one 20-session hold then count against the 99%: about 0.4% a month at the rate above.
  - **Keep a separate floor against a half-loaded store,** on a denominator that does not shrink with time, for example the stocks the load log shows IBKR resolved. Print both counts.
  - **Tests:**
    - On my P3 store, every run is measured.
    - On the round-1 stale store, the late runs stay pending, once each half's `known_at` is set to its own fetch day. The current test gives both halves `LOADED`, which a real rebuild never does.

**R2-2 · P3 · PROVEN: a hole across a whole signal session skips the new check and drops the run for good** (`run_vh05.py:392-393`; `vh05.py:314-318`).
- **What the code does.** `signals` keeps only the signal sessions present in the panel (`if s in sessions`). When no stock has a bar on a run's signal session, `vh05` marks the run "unmeasured for good", and the check never sees it.
- **Evidence** (`probe2.py`, P2):
  - With 4 of 300 stocks missing on 2026-09-14, the report is refused ("296 of 300").
  - With all 300 missing, the report is written: run 2026-09-13 shows as "unmeasured", and its signal-coverage cell is blank.
- **Why it matters.** This is rare: it needs a gap in IBKR's data, or a calendar that opens a day the market was closed. But the worst hole passes where a smaller one is refused, and once a verdict is frozen, the run is lost.
- **Fix.** Check every signal session between the panel's first session and the cut, present or not; an absent session counts as 0 of the stocks trading then. Add the all-300-missing case to the hole test.

**R2-3 · P3 · PROVEN: the clean-tree check obeys the user's git config** (`run_vh05.py:373`; `test_run_vh05.py:101`).
- **What happens.** `git status --porcelain` hides untracked files when `status.showUntrackedFiles=no` is set.
  - In the throwaway repo, an untracked file under `docs/studies` disappears from the output; with `--untracked-files=all` it is back.
  - The record would then be written from a tree with untracked files, which the docstring forbids.
- **Where it applies.** This clone does not set the option; the operator's Mac is not known.
- **Fix:** call `git status --porcelain --untracked-files=all`, and pin that argv in `GIT_ARGV`.

**R2-4 · P3 · PROVEN: four of my 24 mutants survive where it matters.** The tests kill the other 18; the remaining two survivors are harmless (see below).

| Mutant | Change | Why it survives |
|---|---|---|
| K03 | the cut one rank deeper (`iloc[need]`) | the stale test has 150 stocks ending on one date, so ranks 296 to 298 all give 2026-12-31 |
| K04 | the cut one rank shallower (`iloc[need - 2]`) | the same |
| K06 | presence counts every id read, not only the universe's | every test store holds only universe stocks |
| K11 | the signal denominator is the whole universe file, not the stocks trading then | in every test store, all 300 stocks trade on every signal session |

- **Harmless survivors:**
  - K13 computes signal coverage on the uncut bars, which gives the same counts for any session up to the cut.
  - K19 takes "the newest bar read" after the cut, which is the same in every test.
  - Neither needs a fix.
- **Fixes:**
  - A 3-versus-4 boundary test for the cut, like the hole test: with 3 of 300 stocks ending 10 sessions early the cut stays at the store's end; with 4 it moves.
  - A store with a few stocks outside the universe file.
  - A signal session after some stocks' last bar, or before their first, whose count must leave those stocks out.

### Runs (PROVEN, this checkout at `b379fea`)

- `tests/velocity/test_run_vh05.py`: 50 passed.
- `tests/velocity`: 2,676 passed, 10 skipped.
- `py_compile` is clean on both files, and `trello_sync.py --check` reports the backlog OK.
- `git status` was clean before this review's commit.

Scratch evidence, not committed: `mutate2.py`, `probe2.py` and `gitprobe/`, in `/tmp/claude-0/-home-user-velocity/02a35ee9-2019-5d81-b0fb-f6f2c5352051/scratchpad/r2/`.
