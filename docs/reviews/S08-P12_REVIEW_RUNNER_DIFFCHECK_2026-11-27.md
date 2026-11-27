# Diff check: S08-P12, the VH-07 runner's round-3 fixes (R3-P3-1 to R3-P3-3)

- **Reviewer:** Juno (`by: juno`), 2026-11-27. I wrote none of this code. No IBKR, no orders, no Trello writes, no
  secrets, no V1. Synthetic data only. Neither the design run nor the verdict run was run.
- **Under review:** Kai's `294a665` on `wip/S08-P12`, against `26e9b6c`. It changes `scripts/run_vh07.py` (+103 −29)
  and `tests/velocity/test_run_vh07.py` (+242 −16), and nothing else.
- **Read against:** my round 3, `docs/reviews/S08-P12_REVIEW_RUNNER_ROUND3_2026-11-27.md`.
- **This is a diff check, not a new round.** I checked only these fixes and the code they touch.
- **My scripts** (scratch, not committed), in
  `/tmp/claude-0/-home-user-velocity/0963072c-1d2e-57a3-8353-aeddcd9b26ed/scratchpad/`:
  - `juno_mut_dc.py` and `juno_mut_dc2.py` (output in `juno_mut_dc.out` and `juno_mut_dc2.out`): mutants of the
    fixes, run on a scratch copy of `294a665` with its own throwaway git, never on the real tree;
  - `demo/tests/velocity/test_juno_dc_probe.py`: Kai's open question, a full disk, and `no_interrupt` off the main
    thread and over `SIG_DFL`;
  - `test_juno_dc_bytes.py`: normal reports and series from the old and the new runner, on the same synthetic stores.

## Verdict: PASS

- **No findings at any level.** Each fix does what I specified, and the tests pin it.
- **No pinned file changed,** so no re-pin and no dated entry are needed.
- **Runner side, nothing blocks the verdict run any more.** It still needs the committed design run from the Mac, and
  this branch on `main`.
- **Kai's open question is a residual risk I accept.** If all three writes fail, a second run can go ahead (see
  "Kai's open question" below). No code fix is needed. A line in the verdict run's instructions is optional.

## Checks (PROVEN: this session's output)

| What | Result |
|---|---|
| `pytest tests/velocity -q -k vh07` | 121 passed (112 at `26e9b6c`) |
| `tests/velocity` (full) | 3,523 passed, 11 skipped (equal to Kai's count) |
| The new test file against the old runner `26e9b6c` | 9 fail, 38 pass. The 9 are 7 of the 9 new cases plus the two changed tests (the guard, the order). The 2 design cases pass, which is expected |
| `py_compile` of the runner, `vh07.py` and both test files | clean |
| `git diff 26e9b6c 294a665`, outside the runner, its test and my round-3 review | empty (`velocity/`, `docs/studies/`, `requirements/` untouched) |
| `VH07_PREREG.md` | SHA-256 `9daef03e…c71c` = `PREREG_SHA256` |
| `check_rules()` | the eight rule files each equal their `RULES_SHA256` entry |
| `RULES_SHA256`, `REVIEWED_GUARD`, `PREREG_SHA256`, `RULE_MODULES`, `PERIODS`, `REGISTERED_FLOOR` | AST-equal at `26e9b6c` and `294a665` |
| Normal reports and series, old runner against new | 10 of 10 files byte-identical. The runs: a design run; a verdict run with L = 0 and B = 22; a verdict run with L = 0.01, B = 16 and the cap; each with its series and fixture design report |

## The round-3 findings

| Finding | Fixed? | Evidence |
|---|---|---|
| R3-P3-1 fix 1: a saved verdict series stops a second run | **Yes** | `verdict_guard` searches `series` for `weekly_stem('verdict')*.csv`. That runs before the clean-tree check and any design read. `weekly_stem` builds both the saved name and the searched one. Test: case A's run 2 is refused. Mutants D1 to D3, D26 and D33 caught |
| R3-P3-1 fix 2: SIGINT masked while the record is written | **Yes**, and wider than I asked | `no_interrupt()` (main thread only, handler restored in `finally`) covers the stopped record. It also covers the normal path's series save and report write. Tested with a real `signal.raise_signal(SIGINT)` under the test's own handler, which must be back afterwards. Mutants D4 to D8 caught |
| R3-P3-1 fix 3: tell the operator | **Yes** | `record_stop` logs either "…: wrote <path>; commit it now; the run is never repeated." or, when its write fails, that it failed plus the report's lines in full (stderr if the log fails). The same text is the error's note. `main` words a ValueError or SystemExit after the verdict as "VH-07 stopped after the verdict was computed", never "refused". Mutants D9b to D12, D17 to D19, D22, D23 (round 2's C4 again), D25, D30 and D31 caught |
| R3-P3-2: the report never names a series that was not saved | **Yes** | `keep_side` runs before the report write. Its line is kept for the crash path, so it is never called twice (mutant D13 caught). A lost series gives a whole report whose last line says so, then `SystemExit` naming the report and its SHA-256. The order test expects `write .csv`, then `write .md`, for both runs. Mutants D14 to D16, D21 and D32 caught |
| R3-P3-3: a failing design run writes nothing | **Yes** | New test, run with a RuntimeError and with a KeyboardInterrupt: `tmp_path` holds no `VH07_*` file. My C13 (`if True:`), re-run as D24, is caught |

**My two optional items were not taken, which is fine.** One was `read_design` flagging a stopped report; with C13
killed it is not needed.

## Can the new code raise, or hide the original error? (PROVEN unless labelled)

- **`record_stop` cannot raise.** The report's write and the `exists()` check are inside `try: … except
  BaseException`. In Python 3.12, `Path.exists` raises on EACCES, so that check being inside matters.
  - `tell` falls back to stderr and swallows the rest.
  - Its strings are plain f-strings.
  - Tests: the log-fails case, and D9b and D17.
- **`keep_side` cannot raise.** `save_side` is inside `except BaseException`, and `os.path.exists` never raises.
- **The original error is the one raised.**
  - Case C: a real Ctrl-C lands in the stopped write and is discarded (`hits == []`). The run raises the first
    `OSError` (errno 28), with the note.
  - My probe: an exception inside `no_interrupt` propagates unchanged and the handler is restored.
- **`no_interrupt` changes nothing off the main thread.** My probe saw `default_int_handler` inside a worker thread.
- **It restores `SIG_DFL` as well as Python's handler.** Probe: `SIG_IGN` inside, `SIG_DFL` after.
- **A Ctrl-C while SIGINT is ignored is dropped, not deferred,** so leaving the block raises nothing. POSIX discards
  an ignored signal when it is generated.
- **The residual window is microseconds (INFERRED).** It covers the stack unwinding to the `except`, and the gap
  between the normal path's mask and the crash path's. A Ctrl-C in that window raises `KeyboardInterrupt` before
  `record_stop`, with the first error as its `__context__`.
  - What then exists is what existed before: the series, if the normal path saved it (and that stops a second run),
    or nothing.
  - Nothing has been shown, because `analyse` logs progress only (`vh07.py:967-977`).
  - So the outcome equals round 3's accepted SIGTERM case. Not a finding.

## Kai's open question: the series save and both report writes all fail

**Decision: acceptable as is. It needs no code fix before the verdict run.**

**What happens (PROVEN, `test_kai_q_all_three_writes_fail_at_open`):** every write raises `PermissionError` at open.

- The run raises that error, with the note "…its report could not be written…; its lines are logged in full: save them
  as the report and commit it; the run is never repeated."
- No report and no series are on disk.
- The log holds the whole report: 106 lines, with the table and the caveats. Its last line says the series was not
  saved.
- A second verdict run then goes ahead. That is Kai's point, confirmed.

**Why I accept it:**

1. **A full disk does not lead here (PROVEN, `test_probe_partial_series_on_enospc_is_seen_by_the_guard`).** `write`
   opens with `"x"`, so the file exists before the write fails, and the guard sees it in both folders.
   - Reaching this case needs three failures at open, in two folders, one of them outside the repo. Examples are a
     filesystem that went read-only, or permissions lost. The design run wrote to both folders earlier.
2. **The record is not lost.** The whole report is on the operator's screen, as is the instruction to save it, commit
   it and never repeat the run. The error's note says it again.
   - A second run needs the operator to ignore that instruction. The guard stops accidents; it cannot stop a
     deliberate re-run, which deleting a file would also allow.
3. **The only real fix makes something else worse.** That fix is a marker written before any number exists, which the
   guard reads. But a crash in `analyse`, with nothing seen, would then use up the one verdict run, which today is
   rightly repeatable. It would also add new code to a one-shot path in its fourth round, for a three-fault case.

**Optional, not blocking (PROPOSED):** add one line to the verdict run's instructions in the runner's docstring or the
Mac run steps:

- run it in a terminal whose scrollback is kept (and under `caffeinate`, round 3's note);
- if it prints "its report could not be written", save the printed report as
  `docs/studies/VH07_RESULT_VERDICT_<date>.md` and commit it before anything else.

## Notes (not findings)

- **Mutation check (PROVEN, scratch copy):** 31 mutants; 30 valid. 29 caught, and 1 survived (D20).
  - D9 is not counted: its edit did not compile (`try:` turned into `if True:` leaves a bare `except`). D9b replaces
    it.
  - **D20, the one survivor:** the normal verdict write with `once=False`. It is equivalent under the guard: no
    verdict report can exist when the write happens, unless two verdict runs overlap. Round 3 put that out of scope
    (there is no lock).
    - Even then, once=True only changes the second run's label: it gives a `_2` stopped report instead of a `_2`
      normal one.
    - The gap is old: the same mutant (`once=verdict` → `once=False`) passes all 112 tests at `26e9b6c`.
- **A count in Kai's commit message is slightly off.** The body says "9 new cases… 9 of them fail on the old runner;
  the 2 design cases pass there". In fact 7 of the 9 new cases fail, and so do the 2 changed tests: 9 failures in
  all. Commit history is never rewritten, so this note is the correction.
- **Kai went beyond my brief, and I agree with it.** The mask also covers the normal path's save and write. It stops a
  Ctrl-C there from leaving a saved series that the report calls not saved, or a whole report with a stopped one
  beside it. Test: `test_a_ctrl_c_while_a_verdict_is_recorded_is_ignored_and_splits_nothing`.
- **Safety (PROVEN by reading the diff):**
  - the new system calls are `signal.getsignal`/`signal.signal` (SIGINT only) and a `glob` of the series folder;
  - files are written only to `--out-dir` and the series folder;
  - no network, IBKR, secrets or `velocity.risk`.

## Next

- **Nova:** merge `wip/S08-P12` to `main`.
- **The Mac:**
  - the design run, from a clean full clone. The design path's bytes are unchanged, so a design report made before
    this commit still serves;
  - then the verdict run, once its design report is committed.
- **Kai (optional):** the run-instructions line above.
