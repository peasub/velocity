# Review, round 2: S08-P12, the VH-07 runner fixes (diff only)

- **Reviewer:** Juno (`by: juno`), 2026-11-27. I wrote none of this code. No IBKR, no orders, no Trello writes, no
  secrets, no V1. I ran only synthetic data. I did not rerun the 21-minute pinned guard (see "The pinned guard").
- **Under review:** commit `24b7660` on `wip/S08-P12`, against `2ee9067` (my round 1):
  - `velocity/studies/vh07.py` +162 −7, `scripts/run_vh07.py` +419 −237;
  - `tests/velocity/test_vh07.py` +205 −12, `tests/velocity/test_run_vh07.py` +345 −38;
  - the merge `01688d3` between them changes no file (`git diff 2ee9067 01688d3` is empty).
- **Read against:** my round 1, `docs/reviews/S08-P12_REVIEW_RUNNER_2026-11-26.md` (P2-1, P3-1 to P3-7), and
  `docs/studies/VH07_PREREG.md` at SHA-256 `9daef03e…c71c`.
- **Method:**
  - I read the diff, and compared the moved wiring line by line with the runner code I reviewed in round 1.
  - My own scripts (scratch, not committed) are in
    `/tmp/claude-0/-home-user-velocity/e73489be-6248-59a3-b315-af2f3d71223f/scratchpad/`:
    - `juno_mut_r1_again.py`: my ten round-1 survivors, re-run;
    - `juno_mut_r2.py`: 21 new mutants of this round's code;
    - `juno_tail_run.py`: a design run whose span ends at the data's end, with my own count of the causes;
    - `juno_stopped.py`: what a stopped verdict report keeps.
  - The mutants ran in a scratch copy, which got its own throwaway git repository. After each mutation the copy's
    `RULES_SHA256` was set to the mutated files, so only logic tests could catch a mutant.

## Verdict: PASS

- **P2-1 is fixed.** The verdict's wiring now lives in the pinned `vh07` module (`price_signals`, `weeks_of`,
  `analyse`, `decide`). `velocity.studies.vh`, `velocity.data.volume` and `scripts/run_vh05.py` are pinned too. All
  five round-1 mutants of the wiring now fail a logic test.
- **P3-1 to P3-7 are fixed.** P3-1's five mutants now fail a logic test.
- **The pins are right.** All eight `RULES_SHA256` entries equal the files' SHA-256. Since `bf5b730`, `vh07.py` is the
  only pinned file that changed.
- **The pinned `REVIEWED_GUARD` equals my round-1 numbers on all 24 fields.**
- **The pre-registration is unchanged:** SHA-256 `9daef03e854638ec2eb8b035c54b2547533d6079693e1b435f694f8187adc71c`.
  The file is not in the diff.
- **No P0, P1 or P2. Four new P3s:** three are test gaps, one is a gap in the crash path.
  - None of them touches a pinned module, so their fixes need no re-pin.
  - None blocks the design run. Fix them before the verdict run.
- **No item needs a dated entry from Quinn.**

## Suites and checks run (PROVEN: this session's output)

| What | Result |
|---|---|
| `tests/velocity/test_vh07.py`, `test_run_vh07.py` | 100 passed |
| `tests/velocity` | 3,502 passed, 11 skipped |
| `tests/` without `tests/velocity` | 398 passed, 2 skipped |
| `resources/tests` | 292 passed, 1 skipped |
| `trello_sync.py --check` | backlog OK: 206 cards, 10 labels |
| `py_compile` of the four files | clean |
| `sha256` of `VH07_PREREG.md` | `9daef03e…c71c` = `PREREG_SHA256` |
| `sha256` of the eight rule files | each equals its `RULES_SHA256` entry |

These match the counts in Kai's commit message.

## Round-1 findings, one by one

| Finding | Fixed? | Evidence |
|---|---|---|
| **P2-1:** the verdict's wiring is outside the pins | **Yes** | See the notes below this table |
| **P3-1:** five `vh07` rule mutants pass | **Yes** | M20, M21, M25, M35 and M37 now fail a logic test each (below). M25 is checked against a fixed t table, not against the code under test |
| **P3-2:** the verdict does not pin the reviewed guard | **Yes** | See the notes below this table |
| **P3-3:** the design condition has no L, no pins, and no check that a design run exists | **Yes** | See the notes below this table |
| **P3-4:** fallible reads run after the numbers exist | **Yes**, with a residual gap (R2-P3-4) | SPY, the trials and N are read before `analyse`. Kai's ordering test checks this. A crash or Ctrl-C after the words still writes them. |
| **P3-5:** N is hard-coded | **Yes** | `trial_count(N_TRIALS) = 13 + 3 = 16`, printed with its source. A test changes `N_TRIALS` to 14 and gets 17 |
| **P3-6:** the label says "out of sample" | **Yes** | The label quotes `:22`'s "the verdict weeks are not untouched. This is a further hypothesis on them", accurately |
| **P3-7:** counts and data holes | **Yes** | See the notes below this table |

**P2-1:**

- `decide` is the old runner's `analyse` tail, moved without a change of logic. The old test `"1%" in r` became
  membership of `LIFTED`, which is the same set.
- L is subtracted from both readings of every variant and from the 1%-cap look. It is never subtracted from e or from
  the $10,000 look.
- The guard's B is used for every test. Holm runs over the secondaries' 10-bps p values, after L. The cap applies to
  every word.
- `price_signals` sizes q once, at 10 bps.

**P3-2:**

- The table in `REVIEWED_GUARD` equals my round-1 table exactly. I parsed my committed review to compare them:
  - per model, the mean t and the size and rule share at 22, 16, 11 and 8 (18 numbers);
  - one round, L = 0, B = 22, no cap, lost power on G, no lean against the pause (6 more fields).
- `check_guard` runs before any data is read. A test covers each kind of difference.
- I ran a small real guard (6 paths). Its outcome has REVIEWED_GUARD's keys and its integer B keys, so the
  comparison can pass on the Mac.

**P3-3:**

- The verdict run needs a committed design report. That report must have:
  - the registered design period and counts;
  - the reviewed pre-registration;
  - the pinned rules;
  - a clean tree;
  - the same store;
  - its saved series, whose SHA-256 is checked.
- The verdict report restates the design condition as the design's mean d^c − L. Kai's test reads `+0.4900` = 0.5 −
  0.01.

**P3-7:**

- The books' dropped count is now worded as "none by construction".
- The signals without an exit are split three ways. My `juno_tail_run.py` puts 64 of 227 signals in "bars end first",
  0 late and 0 holes. That agrees with the report, on the panel's own dtypes.
- VH-05's thin-signal rule is reported for the design run and stops the verdict run before any outcome exists.

### The pinned guard (not rerun, as asked)

- **PROVEN by an AST comparison of `vh07.py` at `bf5b730` and at `24b7660`:**
  - `stock_signals` is the only existing function or class that changed. It gained the `series_end` column.
  - The null guard's code is the code I ran in round 1:
    - `null_books`, `null_series`, `null_market`, `shuffle_perms`, `blocks`, `centring`, `model_check`, `guard`,
      `size_band`, `rule_cap`, `b_steps`;
    - and the null pins.
  - The other seven pinned files are byte-identical to `bf5b730`.
- **INFERRED:** at the same Python and numpy, the guard still gives my round-1 numbers. Kai reports a reproduction at
  the pins, from a clean clone (G +0.0066, I +0.0123). I did not repeat that run (UNVERIFIED by me this round).
- **On the Mac:** the guard must reproduce to 3 decimals, or the verdict run stops. That fails closed.
  - `requirements/data.txt` pins numpy 2.5.4, the version of Kai's run and mine.
  - If the Mac has another numpy, the run stops until the guard is reviewed and pinned again.

## Mutation check (PROVEN: a scratch copy, never the real tree)

**My ten round-1 survivors, re-run on this commit:** all ten fail a logic test now.

| Mutant | Caught by |
|---|---|
| M7 L only on the primary; M8 e not at the guard's B; M9 the secondaries ignore the cap | `test_decide_applies_the_guard_s_l_b_and_cap_to_every_variant_and_reading` |
| M19 Holm not gating | `test_decide_lets_holm_gate_a_secondary_and_the_design_run_reads_b_from_w` |
| M26 the 2× reading re-sized at 20 bps | `test_every_reading_prices_the_q_sized_at_10_bps` |
| M20 check 3 without e at 20 bps; M37 the lean read at 20 bps | `test_check_3_reads_e_and_d_c_at_20_bps_and_the_lean_reads_d_c_at_10_bps` |
| M21 singles shuffled before pairs | `test_the_pairs_then_each_slot_s_singles_are_shuffled_in_that_order_by_one_generator` |
| M25 check 2's critical value at the first B only | `test_check_2_s_size_at_each_b_uses_that_b_s_critical_value` |
| M35 a slot not free on an exit at the close | `test_a_slot_whose_exit_is_a_signal_close_buys_again_at_that_close` |

**21 new mutants of this round's code:** 11 were caught and 10 survived.

| Caught (11) | Survived (10) |
|---|---|
| J1 L also on e; J2 L only at 10 bps; J3 the primary Holm-gated; J4 the design's B fixed at 22; J5 Holm on the 20-bps p; J7 the 1%-cap look at 20 bps; J16 the design condition adds L; J18 the oldest serving design report; J19 no stopped report on an interrupt; J21 the books line not checked; J22 the thin stop dropped | **R2-P3-1:** J8 q = 0 offered; J9 the pick list not sorted; J10 exit ties ranked in reverse; J11 `series_end` set to the signal day; J12 holes need bars past the exit; J20 the as-built look paused on 20 bps. **R2-P3-2:** J14 `read_design` skips the pre-registration pin; J15 the verdict run skips `check_rules`. **R2-P3-3:** J13 the design condition reads raw d. **Note:** J6, q sized with the exit's TAF |

- **J6 is equivalent in practice:**
  - The two TAF flags differ only when the signal close and the exit fall on either side of the TAF holiday
    (2026-10-01 to 2026-12-31, `velocity/engine/costs.py:48`). That happens only for the last verdict weeks.
  - Even then, q changes only when the planned loss is within q × TAF (at most a few cents) of $5.
  - The code sizes at the signal close's TAF, which is what is known then.
- **J9 is masked upstream:**
  - `vh._ids` returns sorted ids, and `load_signals` appends each batch's stocks in that order.
  - So each day's rows already arrive sorted, on real data too.
- **Today's code is right on every survivor.**
  - I read each line.
  - For `weeks_of`, I also rebuilt its output independently from a shuffled frame that holds q = 0 rows (40 of 111).
    The ids, rows, closes, ranks and entries all equal.

## Findings

No P0, P1 or P2. Four P3s. None needs a Quinn entry, and none touches a pinned module.

### R2-P3-1. Rules now under the pin, with no test: `weeks_of`, `series_end`, the holes boundary, the as-built look

- **Where:**
  - `velocity/studies/vh07.py:352`, where q = 0 is never offered (:41);
  - `:350`, exit ties ranked by security id (:51-52);
  - `:353`, the pick list sorted by id (:45);
  - `:215` and `:227`, `series_end`;
  - `scripts/run_vh07.py:722`, `>=` at the holes boundary;
  - `:934`, the as-built look paused on the 10-bps results.
- **Evidence:** mutants J8 to J12 and J20 pass all 100 tests.
  - `test_vh07.py` builds its weeks with its own helper, so `weeks_of` runs only inside the design-run test. That test
    compares `analyse` with `vh07` on the same `weeks_of` output, so it cannot see a fault there.
  - The cause split is tested on a hand-built frame, so `stock_signals`' `series_end` is never checked.
- **Failure scenario:** an edit to `weeks_of` lets q = 0 signals into the pick lists (J8). The edit is reviewed as a
  refactor and pinned again, and the tests pass. Books then buy 0-share trades, which cost the $1 minimum each way, and
  the verdict prices trades that the text never offers.
- **Fix (tests only, no re-pin):**
  1. A `weeks_of` test on a shuffled frame with q = 0 rows and unsorted ids: each week's ids are its q ≥ 1 ids,
     sorted, with their rows, and `tie` is the id's rank.
  2. A `stock_signals` test where `series_end` is the series' last bar.
  3. A `signal_lines` case with `series_end` equal to the calendar exit.
  4. An as-built check against `build_books(..., pause=(PRIMARY, net10))`.

### R2-P3-2. Two guards in the unpinned runner have no run-level test

- **Where:**
  - `scripts/run_vh07.py:855`, where `run_study` calls `check_rules(rules)`;
  - `:211-212`, where `read_design` checks the design report's pre-registration hash.
- **Evidence:**
  - J15 (no `check_rules` in the verdict run) and J14 (no pre-registration check in `read_design`) pass all tests.
  - `check_rules` is tested only directly (`test_run_vh07.py:148-160`).
  - The spoiled-report cases (`:239-243`) leave out the pre-registration.
  - The gap predates this diff: round 1's runner had the same untested call, and I missed it then.
- **Failure scenario:**
  1. A design report is made under the reviewed rules.
  2. A later change to `vh07.py` is not reviewed.
  3. A refactor of `run_study` drops or moves `check_rules`.
  4. `read_design` compares the design's recorded hashes with the pins, not with the files on disk, so it passes. The
     one verdict run then executes unreviewed rules.

  The Code line would record the wrong hashes, but only after the run, and the run cannot be repeated. Two
  independent events are needed, so this is P3, not P2.
- **Fix (tests only):**
  - A verdict-run test whose design report records the pins, while the files hash differently, for example
    `RULE_MODULES` pointed at an edited copy. The run must stop with "the rules as code changed" before any data is
    read.
  - Add a spoiled pre-registration hash to the `spoiled` cases.

### R2-P3-3. The design-condition test cannot tell d from d^c

- **Where:** the `design_report` fixture (`tests/velocity/test_run_vh07.py:111`). It gives the series' d column the
  same mean as its d^c column.
- **Evidence:** J13 makes `design_condition` read `d|…` instead of `dc|…`, and it passes all tests. The second Changes
  entry (:196) makes the design period's agreement a test on d^c.
- **Fix (tests only):** give d a different mean from d^c in the fixture, for example `[dc + 3] * 4`.

### R2-P3-4. A stopped verdict report keeps the words but not their numbers or the series

- **Where:** `scripts/run_vh07.py:937-943` and `:953-956`, with `stopped_lines` (`:760`).
- **What happens:**
  - Every section is built in one `lines += [...]` statement. A failure anywhere in it adds nothing to `lines`:
    - in `result_lines`, `beside_lines`, `book_lines` or `control_lines`;
    - in `build_bar_lines`, including PBO raising anything but `ValueError`;
    - in `look_lines`, including the bootstrap;
    - in the as-built books or the S190 percentile just before it.
  - The stopped report then holds only the header, the guard, the words and the Holm p values.
  - `save_side` is not reached, so no weekly series is saved.
- **Evidence (`juno_stopped.py`, a synthetic verdict run with `look_lines` raising):**
  - The verdict report has "## The run stopped after the verdict was computed" and the primary's word.
  - It does not have "## The pause against random removal", the variants' table (mean d^c, its interval, p and e),
    "## Beside it" or the series line.
  - No `VH07_VERDICT_weekly_*.csv` was written.
- **Failure scenario:**
  - A descriptive step crashes on the real verdict data, for example a degenerate bootstrap or a PBO input.
  - VH-07's one verdict is then on record as a word, with no mean, interval or p behind it and no series to recompute
    them.
  - The guard forbids a second run.
  - An independent check of the verdict, mine included, becomes impossible from the record.
- **Fix (runner only, no re-pin):**
  - Right after `analyse`, append `result_lines(a, period, g)` and `beside_lines(a)` to `lines` in their own
    statement, before the descriptive steps run.
  - In the `except` branch, try `save_side` too, and record the series' SHA-256 in the stopped report. `series_text`
    is pure.
  - Extend the parametrised crash test to assert the variants' table and the series.

## Notes (not findings)

- **Safety (PROVEN by reading the diff):**
  - stores are read read-only;
  - git is called read-only, through `rv5`;
  - files are written only to `--out-dir` and `~/velocity-data/studies`;
  - no network, no IBKR, no secrets;
  - nothing reaches `velocity.risk`.
  - `run_overfit_checks.py`, now loaded at import, has no side effects at import time.
- **Leakage (PROVEN by reading):**
  - The design series is read before the guard. It is a design-period outcome, not verdict data.
  - Every verdict-period read still follows `check_guard`.
- **Not pinned, by design:**
  - `run_overfit_checks.py`: N must follow "the trial count of the day";
  - `velocity.data.calendar`.
  - A calendar change that moves the week count changes W = 404, so the guard check stops the run.
- **For later:** if `run_overfit_checks.N_TRIALS` ever comes to include VH-07's three trials, `trial_count` would
  count them twice. That is moot for the one verdict run, which happens first.

## Quinn: dated entries

None needed.

## Next

- **The Mac:** the design run can go now, from a clean full clone. None of my findings touches a pinned file, so a
  design report made now still serves the verdict.
- **Kai:** before the verdict run:
  - R2-P3-1 to R2-P3-3, tests only;
  - R2-P3-4, the runner's crash path and its test.
- **Juno:** a short diff-only check of R2-P3-4 before the verdict run.
- **Vera:** may check the test-only items.
