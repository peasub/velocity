# Review, round 7 (diff check): S08-P06, Quinn's R6-1..R6-3 fixes (`a07363b`)

- **Reviewer:** Juno (`by: juno`), 2026-11-16, cloud session. I wrote none of this code. No IBKR, no orders, no Trello writes, no secrets, no V1.
- **Under review:** `a07363b` against its parent `bbe81c8`, on `main`:
  - `scripts/run_vh05.py` and `tests/velocity/test_run_vh05.py`;
  - `docs/studies/VH05_PREREG.md` (Changes #6) and `docs/DATA_CONTRACTS.md`;
  - the backlog, the handoff and the dashboard.
  - The later commits `30ccf0d` and `cb85002` touch only the claim file.
  - `origin/wip/S08-P06-r7` (`01c2ffb`) has the same tree and parent as `a07363b`.
- **Checked against:** round 6 (`docs/reviews/S08-P06_RUNNER_REVIEW_ROUND6_2026-11-16.md`: R6-1 to R6-3) and `AGENTS.md`.
- **Method.** My own scripts, kept in the scratchpad, outside the repo. None of them calls the producer to compute an expected answer.
  - `claims7.py` recomputes every number in Changes #6 from the raw universe CSV.
  - `probe7.py` checks the runner against my own reading of Changes #5 and #6, on the real file:
    - for `check_refusals`, the stop, the cap, the longest stretch with its group and ends, and the counts by group;
    - for `read_answers`, the case with no universe bar.
  - `mutate7.py` (16 mutants) and `mutate7b.py` (3 variants: the R6-1 stop turned off, with the report text kept) run against a `git archive` copy of `a07363b`. Each restores the file byte for byte.

## Verdict: PASS. R6-1 to R6-3 are closed. No P1, no P2. Three P3 notes; none blocks a report and none needs a new dated entry

### The asked checks

- **Changes #6 is dated and appended only, not a silent edit** (PROVEN).
  - The parent's file (29,673 bytes, SHA-256 `a5173429…`) is a byte prefix of the new one (34,391 bytes).
  - The new text begins with the dated header "2026-11-16 (sixth entry), before any VH-05 outcome was computed … by 📊 Quinn" (`VH05_PREREG.md:218`). It ends with "Previous SHA-256 `a5173429…`" (`:234`).
  - The SHA-256 at HEAD is `a760e7c37add2d9429ac32d2f86e3f05f2eecd1cd5de6eae30f010c41fdfeacc`. It equals:
    - the runner's pin (`run_vh05.py:94`);
    - the test (`test_run_vh05.py:1015`), which now also checks that the fifth entry's text, hashing to `a5173429…`, is a prefix;
    - Quinn's S08-P06 note.
  - The chain, from git history: 9a8ae182 (`5983b93`) → 3fb388dc → 443eadb1 → a5173429 → a760e7c3 (`a07363b`).
    - Each committed version is a byte prefix of the next.
    - The earlier links (a4a8882b → cda6fa4e) predate this shallow clone; round 6 records them.
  - No `VH05_RESULT_*` file has ever been added in this shallow clone's history, on any branch (`git log --all`: 0).
  - Nothing under `velocity/` changed: 0 diff lines, so the rule pins hold.
- **Every number in Changes #6 matches the raw file** (PROVEN, `claims7.py`).
  - The file:
    - 5,495 rows, all `US`, unique, each with a colon;
    - types: 4,948 COMMON, 364 ADR, 183 REIT, none blank;
    - exchanges: NASDAQ 3,412, NYSE 1,843, AMEX 239, BATS 1.
  - It starts with 3,410 NASDAQ stocks. After them comes NYSE, AMEX and BATS, sorted by symbol, and the two other NASDAQ stocks (AXNX, RNTZ) close the file.
  - Longest stretch of one exchange: NYSE 43, AMEX 4. Of one type: ADR 4, REIT 3. NASDAQ and NYSE are 95.6% of the file.
  - Each exchange-and-type group, refused whole, in a row of its exchange's or its type's stocks:
    - AMEX's 226 common stocks make 42 in a row of AMEX;
    - in a row of their type: NASDAQ ADRs 190, NYSE ADRs 48, NYSE REITs 44, NASDAQ REITs 28, NYSE common 37, NASDAQ common 3,192;
    - the groups under 10 are AMEX ADRs (7), AMEX REITs (6) and BATS (1).
  - 238 names contain "ACQ", all COMMON. They make at most 3 in a row of the file, of one exchange's stocks or of the common stocks.
    - My round 6 said "about 241" (with "ACQUISITION"); the file gives 238 either way, so Changes #6 is right.
  - The cap reaches REITs on 2027-01-20 (100 days), AMEX on 2027-02-20 (131) and ADRs on 2027-04-29 (199).
  - The caps in the tests:
    - 256 on 2027-03-01 and 368 on 2027-05-01;
    - 14 of 300 on 2027-03-01 for the synthetic store.
  - The chance of a false stop: 5,495 × 0.12^10 = 3.4 × 10^-6 for each partition, 1.0 × 10^-5 for the three.
- **R6-1: the run is read per exchange and per type, in the file's order** (PROVEN).
  - `universe_parts` (`run_vh05.py:340-357`) builds the groups in the file's order. My own partition of the CSV equals it exactly.
  - `check_refusals` (`:460-493`) reads the file, then each exchange, then each type. It stops at 10 in a row of any group.
  - It stops when the type column or a stock's type is missing.
  - `refusal_text` (`:689`) prints:
    - the cap;
    - the confirmed refusals by exchange and by type, as "k of n";
    - the longest stretch of the file, of one exchange's stocks and of one type's stocks, with the group and the first and last stock.
  - Rendered on the real file, the line reads correctly. A tie (COMMON 5, REIT 5) goes to the first group by name, as the docstring says.
- **Probe: 0 mismatches.** The probe compared the full result: the stop and its message (kind, group, length, ends), or the cap, the longest stretches and the counts.

  | What | Random trials | Of which |
  |---|---|---|
  | `check_refusals` on the real file | 3,000 | 188 cap stops, 699 run stops, 2,113 passes |
  | `read_answers` with no universe bar (R6-3 c) | 2,000 | |

  - The check_refusals inputs included scattered refusals, runs of 1 to 13 in the file and in one group, equal runs in two groups (the tie), whole exchange-and-type groups, and times from 2026-10 to 2032 at five UTC offsets.
- **R6-1's tests fail without the fix** (PROVEN, `mutate7b.py`).
  - With the R6-1 stop turned off and the report text kept, 6 tests fail:
    - the AMEX, REIT and ADR faults on the real file;
    - every group of 10 or more;
    - the AMEX-wide and REIT-wide end-to-end runs at 2027-03-01.
  - With only the type stop off, 4 fail. With only the exchange stop off, 3 fail.
  - The end-to-end stops write nothing. "9 of AMEX" passes and prints.
- **R6-2** (PROVEN). The case refused, empty, refused, empty, refused (`test_run_vh05.py:548`) expects (0, 4, 4). My round-6 mutant M11 (the oldest empty answer) is now killed by exactly that case.
- **R6-3 c** (PROVEN).
  - With no universe bar, `read_answers` (`:414-417`) counts every answer. The report then stops on presence's "the store holds bars for 0 of 300 universe stocks" (`test_run_vh05.py:818`).
  - Reverting the guard brings back the pandas error and fails that test.
- **R6-3 a and b are recorded, open, as local tasks** (PROVEN).
  - In the backlog (S08-P06, both `done: false`):
    - a: count the rebuild's `unknown_contract` stocks against `refusal_cap`, and by exchange and type against the run stop, and record the margin;
    - b: a second `--skip-loaded` pass at least a day after the rebuild's refusals.
  - The handoff has the same line. `scripts/broad_rebuild_when_ready.sh:40-41` does run the loader with `--skip-loaded`.
  - Not required in this cloud round.
- **Mutants: 15 of 16 killed; 1 survives (R7-2).** Killed:
  - partitions dropped (both, exchange only, type only);
  - `>` for `>=`;
  - a missing type defaulted, and a missing column passed;
  - R6-3 c reverted;
  - the oldest empty answer;
  - groups sorted by id, or in reverse order;
  - the exchange as the whole id;
  - counts as group sizes;
  - the stretch not printed;
  - lower-cased types;
  - the type stop cut to 9 stocks.
- **Runs:**
  - The runner's tests: 103 passed.
  - `tests/`: 3,125 passed, 12 skipped.
  - `resources/`: 297 passed, 1 skipped from the repo root (the commit's count); 292 from inside `resources/`.
  - `py_compile` is clean, and `trello_sync.py --check` is OK.

### The sentence correction (round 5's "a fault that hits an exchange … comes in a run")

It is accurate for the file's groups:
- A fault hitting NASDAQ or NYSE makes a run of the file (3,410, 43).
- AMEX, ADRs and REITs make runs only inside their own group.
- "96% of the file" is 95.6%.

It needs one qualification (R7-1).

## Findings (ranked)

**R7-1 · P3 · INFERRED: "a run of the file" holds for a pass over every stock, not for a `--skip-loaded` pass** (`VH05_PREREG.md:224`; `load_history.py:51-53`, `:65`).
- **What is wrong.** Changes #6 says that a contract-data outage, or "a Gateway that stays up but answers with errors", writes refusals "in pull order, a run of the file".
  - A `--skip-loaded` pass pulls only the stocks with no bar. Those are scattered through the file.
  - So a fault during such a pass writes refusals that `check_refusals` reads as scattered.
- **Why the effect is bounded:**
  - Only stocks with no bar are pulled, so only presence's denominator can shrink. The stale guard is not touched.
  - The cap bounds it, the known limit Changes #5 states for scattered faults.
  - Confirmation needs two refusals a day apart. So one faulty pass confirms only stocks that were already refused before.
- **Where it matters.** R6-3 b's second pass is exactly such a pass.
- **Fix** (no new dated entry needed now):
  - Add to the R6-3 b local task: after the second pass, check that the stocks which answered empty in the rebuild were qualified again (bars or an empty answer). If they were refused, the Gateway was at fault, and no report should be recorded until a clean pass.
  - Qualify the sentence in the next dated entry, whenever one is needed for another reason.

**R7-2 · P3 · PROVEN: the tie-break of the printed group is not tested** (`run_vh05.py:480-483`).
- Mutant M9 survives the whole runner suite. It prints the last group by name instead of the first when two stretches are as long.
- The stop and its length are unchanged. Only which group the report names changes.
- The probe confirms the code does what its docstring says (the tie trials, 0 mismatches).
- **Fix (optional):** one assertion with equal stretches in two groups.

**R7-3 · P3 · PROVEN: branch hygiene in the handoff** (`SESSION_HANDOFF.md:19`, the backlog's round-6 task).
- **What they say.** Both say the fix is "on `wip/S08-P06` (pushed as `wip/S08-P06-r7`)".
- **Where the fix is.** It is on `main` as `a07363b`. `01c2ffb`, the r7 head, has the same tree.
- **The branches.** Both remote branches still exist. They hold no code that `main` lacks (`origin/wip/S08-P06` against `a07363b^`: no diff under `scripts`, `tests`, `docs/studies` or `velocity`).
- `AGENTS.md` says to merge fast-forward and delete.
- **Fix:**
  - name `a07363b` on `main` in the next handoff line;
  - a local session deletes the two remote branches.

Scratch evidence, not committed, in `/tmp/claude-0/-home-user-velocity/6c5305ce-a2d1-5860-b1eb-e01a513dec43/scratchpad/r7/`:
- `claims7.py`, `probe7.py`, `mutate7.py`, `mutate7b.py`;
- `mutants.out`;
- `copy/`, the `git archive` copy, restored.
