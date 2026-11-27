# Review, round 3: S08-P12, the VH-07 runner's crash path and the round-2 tests (diff only)

- **Reviewer:** Juno (`by: juno`), 2026-11-27. I wrote none of this code. No IBKR, no orders, no Trello writes, no
  secrets, no V1. Synthetic data only.
- **Under review:** two commits by Kai on `wip/S08-P12`, against `5360b52`:
  - `fcbd1b8`: tests only, for R2-P3-1 to R2-P3-3 (`tests/velocity/test_vh07.py` +43, `test_run_vh07.py` +75 −10);
  - `26e9b6c`: R2-P3-4, the crash path (`scripts/run_vh07.py` +46 −21, `test_run_vh07.py` +138 −18):
    - `keep_side()`;
    - the series saved before the stopped report;
    - one statement per section;
    - a crash test with 7 crash points.
- **Read against:** my round 2, `docs/reviews/S08-P12_REVIEW_RUNNER_ROUND2_2026-11-27.md`.
- **My scripts** (scratch, not committed), in
  `/tmp/claude-0/-home-user-velocity/d02e483d-1f25-59c1-ac56-1b9971457e28/scratchpad/`:
  - `juno_r3_bytes.py`: the old runner (`5360b52`) and the new one (`26e9b6c`), on the same synthetic stores, with the
    same helpers and clock;
  - `juno_mut_r3.py` (output in `juno_mut_r3.out`): 21 mutants of the crash path, plus my round-2 survivors. A mutated
    `vh07.py` is re-pinned in the scratch copy, so only logic tests can catch it;
  - `juno_r3_open_items.py`: Kai's two open items, and a second Ctrl-C;
  - `juno_r3_c13.py`: what the one surviving mutant would write.

## Verdict: PASS WITH FIXES

- **No P0, P1 or P2. Three P3s.**
  - R3-P3-1 and R3-P3-2 are Kai's two open items. Both are now PROVEN on synthetic data.
  - R3-P3-3 is a test gap.
- **None touches a pinned file, so none needs a re-pin or a dated entry from Quinn.**
- **The design run can go now.** None of the three changes the design path, so a design report made now still serves
  the verdict.
- **Fix R3-P3-1 and R3-P3-2 before the verdict run.** Each takes a few lines, and the verdict runs only once.

## Checks (PROVEN: this session's output)

| What | Result |
|---|---|
| `pytest tests/velocity -q -k vh07` | 112 passed: 103 after `fcbd1b8`, then the crash test's 3 old cases became 12 |
| The 12 crash-path cases (7 crash points, 3 failed series saves, the cut-short write, the stop while making the series), run against the old runner `5360b52` | all 12 fail; the other 100 pass |
| `tests/velocity` (full) | 3,514 passed, 11 skipped (equal to Kai's count) |
| `py_compile` of the runner, `vh07.py` and both test files | clean |
| `trello_sync.py --check` | backlog OK: 206 cards, 10 labels |
| `VH07_PREREG.md` | SHA-256 `9daef03e…c71c` = `PREREG_SHA256` |
| `RULES_SHA256`, `REVIEWED_GUARD`, `PREREG_SHA256`, `RULE_MODULES`, `PERIODS`, `REGISTERED_FLOOR` | AST-equal at `24b7660`, `5360b52` and `26e9b6c` |
| The eight rule files | each equals its `RULES_SHA256` entry |
| `git diff 24b7660 26e9b6c -- velocity/ requirements/ docs/studies/` | empty |

- **Normal reports are byte-identical:** `juno_r3_bytes.py` found 10 of 10 files identical. The runs were:
  - a design run (report and series);
  - a verdict run with L = 0 and B = 22 (report and series);
  - a verdict run with L = 0.01, B = 16 and the cap (report and series);
  - plus the fixture design reports.
- **The reordering cannot move a number.** `removal_percentile` seeds each draw itself (`vh07.py:598-608`). My grep
  finds no global random state in `vh07.py`, `overfit.py`, `study_stats.py` or the runner.

## Round-2 findings

| Finding | Fixed? | Evidence |
|---|---|---|
| R2-P3-1: `weeks_of`, `series_end`, the holes boundary, the as-built look | **Yes** | J8, J9, J10 (new `weeks_of` test); J11 (`stock_signals` test); J12 (the new hole case); J20 (the as-built test). All killed |
| R2-P3-2: `check_rules` in the run, the pre-registration pin in `read_design` | **Yes** | J15 (an edited `vh07` copy stops before the guard or any read); J14 (a spoiled pre-registration). Both killed |
| R2-P3-3: d against d^c in the design condition | **Yes** | J13 killed (the fixture's d has mean d^c + 3) |
| R2-P3-4: a stopped report keeps the words, but not the numbers or the series | **Yes**, with two residual gaps (R3-P3-1, R3-P3-2) | See below |

**The new crash path, checked against the brief:**

- **Each section is its own statement.** A failing step keeps every section before it. The parametrised test pins
  the count kept at each of the 7 points: 0, 2, 3, 4, 4, 4 and 6.
- **The series comes first.** Because of that, even a failure in `result_lines` keeps the series (0 sections, plus
  the series line).
- **The variants' table is checked against the saved series' sums:** mean d^c and e, for every variant and reading.
- **The first error is the one raised** after a single failure, a Ctrl-C included, and also when the series save
  fails or is interrupted. Mutants C1, C11, C17 and C20 are caught.
- **A report cut short by its own write is kept as it is.** The stopped report goes to `_2`, and both files stop a
  second run. Mutants C4 and C10 are caught.

## Mutation check (PROVEN: a scratch copy with its own throwaway git, never the real tree)

- **21 mutants of the crash path: 20 caught, 1 survived (C13).**
  - C1 and C17 make `keep_side` pass on an interrupt. The interrupt then escapes the test and aborts the session,
    which counts as caught.
  - C2 to C12, C14 to C16 and C18 to C21 each fail a named test.
- **My round-2 survivors, re-run:** J8 to J15 and J20 are all caught now.

| Caught (20) | Survived (1) |
|---|---|
| C1 `keep_side` catches `Exception` only; C2 no series line in the stopped report; C3 the crash path never saves the series; C4 `once=True` always; C5 the "file exists" test inverted; C6 a failed save reported as saved; C7 the table merged into the books' statement; C8 the as-built look and S190 moved before the bars; C9 the series made after the table; C10 round 2's guard (no report beside a partial one); C11 the crash path raises its own error; C12 no series line in a normal report; C14 nothing said when the series was never made; C15 the verdict's series saved first; C16 an interrupt worded as a failure; C17 `keep_side` re-raises an interrupt; C18 a Ctrl-C skips the series; C19 the series line before the words; C20 the error swallowed; C21 the verdict's series never saved | **C13:** a design run that fails also writes a stopped report (R3-P3-3) |

## Findings

### R3-P3-1. A stopped report whose own write fails leaves the series but nothing the guard reads, so a second verdict run goes ahead (Kai's open item 1)

- **Where:**
  - `scripts/run_vh07.py:958-964`: the `except` branch saves the series (`keep_side`), then writes the stopped
    report, which nothing protects;
  - `verdict_guard`, `:245-248`: it reads only `docs/studies` and git history, never the series folder.
- **Evidence (`juno_r3_open_items.py`):**
  - **Case A:** `look_lines` fails, and the stopped report's write raises `PermissionError` at open, so no file is
    made. After run 1, the reports are `[]` and the series is `['VH07_VERDICT_weekly_2026-11-26.csv']`. Run 2 is
    **not refused**: it writes `VH07_RESULT_VERDICT_2026-11-26.md` and a second series, `…_2.csv`.
  - **Case C:** the report's write fails (ENOSPC), and a second Ctrl-C lands in the stopped report's write. The run
    raises `KeyboardInterrupt` over the first error (the `OSError` is only its `__context__`). No report is written,
    the series is saved, and the outcome is again the same as case A.
- **Failure scenario:** VH-07's numbers sit in the saved series (weekly d^c and e for every variant), so they can be
  read. A second run, perhaps at another vintage, can then be made and chosen between. That is the one thing the
  one-run guard exists to stop.
  - It needs two events: a later step failing, plus the stopped write failing without a file or a second Ctrl-C.
  - The gap is new with R2-P3-4: before it, the crash path saved nothing.
  - So P3, the same grade as round 1's P3-4.
- **Fix (runner only, no re-pin):**
  1. In `run_study`, right after `verdict_guard`, also stop when the series folder holds any
     `VH07_VERDICT_weekly_*.csv`. Every verdict run has a series folder, because `design_condition` needs it. Test:
     case A, where run 2 must be refused.
  2. Mask SIGINT for the crash path (`signal.signal(SIGINT, SIG_IGN)` in the `except` branch, restored in a
     `finally`; main thread only). A second Ctrl-C then cannot cut the stopped write.
  3. Tell the operator:
     - when the stopped report is written, `log` its path and "commit it now; the run is never repeated" (`main`
       prints its commit line only for a normal report);
     - when that write fails, `log` the stopped report's lines before raising.

     Also, `main`, `:1020-1021`, turns a `ValueError` from a later step into "refused: …", which reads as though
     nothing ran. Word it as stopped after the verdict.

### R3-P3-2. A normal verdict report records its series as saved before the save is tried (Kai's open item 2)

- **Where:** `scripts/run_vh07.py:957`, where the report is written with `series_line(...)`, and `:965-966`, where
  `save_side` runs after it.
- **Evidence (`juno_r3_open_items.py`, case B, `save_side` raising ENOSPC):**
  - The run raises `OSError`.
  - `VH07_RESULT_VERDICT_2026-11-26.md` exists, and no series exists.
  - The report's last line is still "Weekly series saved beside the stores (never committed):
    `VH07_VERDICT_weekly_2026-11-26.csv`, SHA-256 `f291160f…`".
- **Failure scenario:** the one verdict report, once committed, makes a false claim about its own record. The series
  that PBO and the DSR moments need later (S08-P07 §5.4), and that an independent check would recompute from, is
  gone. A re-run is forbidden.
- **Fix (runner only, no re-pin):**
  - For the verdict, call `keep_side` before the report write, and write its line. That line is the same bytes as
    today's when the save works.
  - Keep that line for the `except` branch. Calling `keep_side` twice would label this run's own series "not this
    run's series".
  - After the report, raise `SystemExit` if the series was not saved.
  - With fix 1 of R3-P3-1, a saved series stops a second run even when the report write then fails.
  - Update the order test, `test_run_vh07.py:597`, to `write .csv` then `write .md` for both runs.
- **This reverses my own round-1 P3-4 order** ("the verdict report before the side file"). That order existed because
  a failed save could stop the report. `keep_side` never raises, so the reason is gone.

### R3-P3-3. No test that a design run which fails writes no report (mutant C13)

- **Where:** `scripts/run_vh07.py:959` (`if verdict:`).
- **Evidence:**
  - C13 (`if True:`) passes all 112 tests.
  - Under C13 (`juno_r3_c13.py`), a failing design run writes `VH07_RESULT_DESIGN_….md` with "## The run stopped
    after the verdict was computed" and saves its series.
  - `read_design` raises no problem about its being a stopped report. It flags only the test's span, its counts and
    the dirty tree, which are the same three as for a normal test design report.
- **Failure scenario:** a refactor drops `if verdict:`. A crashed design run then leaves a report with no tables,
  whose text says "the verdict stands as computed". At the registered counts and on a clean tree, that report can
  serve the verdict.
- **Fix (tests only):**
  - Add a design-run case to the crash test: the error is raised, and no report exists.
  - Optionally, `read_design` adds the problem "a stopped report" when that heading is present.

## Notes (not findings)

- **The series is made before the table.** So a failure in `series_text` or `free_stem` costs the table too (C9 pins
  this order). I accept it:
  - `series_text` is pure, and the design run runs the same code on real data first;
  - `design_condition` has just read the same folder;
  - the series is the raw material from which the table can be rebuilt.
- **"Never raises" has a gap of microseconds:** a second signal inside `keep_side`'s own `except` handler. The SIGINT
  mask (R3-P3-1, fix 2) closes it.
- **Not handled, and not a finding:** SIGTERM, SIGHUP (a closed terminal), SIGKILL or a power loss after `analyse`.
  - Nothing is written and nothing is printed, so nothing has been seen.
  - A re-run at the same vintage recomputes the same numbers: seeded draws, a pinned guard.
  - The runbook should still say: run the verdict under `caffeinate` in a terminal that stays open.
- **Already there before this diff:** two verdict runs started at the same time both pass the guard (there is no
  lock). Only the operator runs it; out of scope.
- **Safety (PROVEN by reading the diff):**
  - files are written only to `--out-dir` and the series folder;
  - `os.path.exists` is the only new system call;
  - no network, IBKR, secrets or `velocity.risk`.

## Next

- **Kai:**
  - R3-P3-1 fix 1 and R3-P3-2 before the verdict run;
  - R3-P3-1 fixes 2 and 3, and R3-P3-3, whenever is convenient before the verdict run.
- **Juno:** a short diff-only check of R3-P3-1 and R3-P3-2. These are the money-of-record path for a one-shot run.
- **Vera:** may check R3-P3-3 (tests only).
- **The Mac:** the design run can go now, from a clean full clone.
