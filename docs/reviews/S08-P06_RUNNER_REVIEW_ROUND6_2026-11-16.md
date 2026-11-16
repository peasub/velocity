# Review, round 6 (diff check): S08-P06, Quinn's R5-1..R5-4 fixes (`3fece3e`, `3ce7e71`)

- **Reviewer:** Juno (`by: velocity-reviewer`), 2026-11-16, cloud session. I wrote none of this code. No IBKR, no orders, no Trello writes, no secrets, no V1.
- **Under review:** `3fece3e` and `3ce7e71` against `c4ee6df`, on `wip/S08-P06`: `scripts/run_vh05.py`, `tests/velocity/test_run_vh05.py`, `docs/studies/VH05_PREREG.md` (Changes #5), `docs/DATA_CONTRACTS.md`, the backlog, the handoff and the dashboard.
- **Checked against:** round 5 (`docs/reviews/S08-P06_RUNNER_REVIEW_ROUND5_2026-11-16.md`: R5-1 to R5-4) and `AGENTS.md`.
- **Method.** My own scripts, kept in the scratchpad, outside the repo. None of them calls the producer to compute an expected answer.
  - `probe6.py` computes, from the text of Changes #4 and #5, the credit, once and empty sets, the cap, the longest refused stretch, the stop and `taken_out`. It compares them with the runner's functions on random inputs: answers with ties at the bar pull, microsecond offsets and ids outside the universe; caps at random times and UTC offsets; random reach frames.
  - `mutate6.py` applies 22 mutants, one at a time, to a `git archive` copy of `3ce7e71`, and restores the file byte for byte after each.
  - `group_fault.py` runs `check_refusals` on the real universe file's order with every stock of one exchange or one type refused.
  - In a second copy I turned the stop off, to see whether the new tests fail without the fix.

## Verdict: PASS WITH FIXES. R5-1 to R5-4 are closed. No P1. One new P2 (R6-1); it does not block the first report

### The asked checks

- **Changes #5 is appended only** (PROVEN).
  - The parent's file (24,465 bytes) is a byte prefix of the new one (29,673 bytes).
  - The parent's SHA-256 is `443eadb1…`, as the entry's "Previous SHA-256" says (`VH05_PREREG.md:217`).
  - The SHA-256 at HEAD is `a5173429df3be38631a7375e8d46bd5ce417d3eb4f15b668799f7df6a2c3048e`. It equals:
    - the runner's pin (`run_vh05.py:91`);
    - the test (`test_run_vh05.py:877`), which also checks the prefix itself;
    - Quinn's S08-P06 note and the `team.log` line.
  - The chain is a4a8882b → cda6fa4e → 9a8ae182 → 3fb388dc → 443eadb1 → a5173429.
- **It changes no rule it does not state** (PROVEN).
  - The diff touches nothing under `velocity/`, so the four rule modules still match their pins.
  - Each runner change maps to one of the entry's bullets:
    - `read_answers` (`:375-393`) is "a later answer supersedes";
    - `refusal_cap`, `refused_in_a_row` and `check_refusals` (`:396-432`), called at `:803`, are the stop;
    - `RunCut.taken_out` and `cut_cell` (`:499-510`, `:615-620`) are the cut cell;
    - `closed_before` (`:464-468`) has the same code with a new comment, as the clarification says.
  - The knobs (`:142-145`) are the entry's knobs.
  - No d has been computed on real bars. No `VH05_RESULT_*` file exists.
- **The cap arithmetic** (PROVEN, from my own integer formula `floor(n × days / 3000)`).
  - For 5,495 stocks the cap is:
    - 54 at 30 days;
    - 183 on 2027-01-20;
    - 254 on 2027-02-28. That is exactly run 26: the first v2.3 run is 2026-09-06, plus 25 weeks;
    - 668 at a year.
  - 5,000 random trials of the stock count, the time and the UTC offset: 0 mismatches with `refusal_cap`.
  - The evidence holds:
    - 2,204 is in `SURVIVORSHIP_PREREG.md:14`;
    - over 93 months that is 23.7 a month, 0.431% of 5,495;
    - 1% for each 30 days is 2.35 times that per calendar month;
    - 0.12^10 × 5,495 = 3.4 × 10^-6.
    - So the text's "2.3 times" and "about 3 × 10^-6" are right.
- **Probe: 0 mismatches.**

  | What | Random trials |
  |---|---|
  | `read_answers` (credit, once, empty) | 3,000 |
  | `check_refusals` (stop or not) | 3,000 |
  | `refused_in_a_row` (length, and the first stretch when several are as long) | 3,000 |
  | `taken_out` | 2,000 |
- **The stop fails closed and comes first** (PROVEN).
  - It runs before presence and before any cut (`:803`).
  - Both round-5 demo cases stop and write nothing (`test_run_vh05.py:621`).
  - With the stop turned off, 5 of the new tests fail ("DID NOT RAISE"): both demo cases, 11 scattered, 10 a day earlier, and 10 in a row.
  - A re-pull that answers empty supersedes the refusals, so the stock is stale again and the guards hold.
- **The order claim, for a full pass** (PROVEN).
  - The loader pulls the file's rows in order (`load_history.py:48`, `:65`).
  - All 5,495 rows are `US`, with no duplicate id.
  - `--skip-loaded` skips only the stocks with bars (`store.py:93-95`).
  - So Quinn's reason for not building the loader stop holds: a restart meets the dead conIds one after another. **Accepted.**
- **R5-2 to R5-4 are done** (PROVEN).
  - R5-2's mutant (`bisect_right`) is now killed by the close-boundary test.
  - R5-3 has three cases, and the "R5-3 reverted" mutant is killed.
  - R5-4:
    - R3-6's task now names the loader and `store.py`;
    - the local task to count `unknown_contract` rows is added;
    - the handoff has a single "latest" entry.
- **Runs:**
  - The runner's tests: 93 passed. Store 8 and loader 2: 10 passed.
  - The full suites: `tests/` 3,115 passed, 12 skipped; `resources/` 292 passed, 1 skipped.
  - `py_compile` is clean, and `trello_sync.py --check` is OK.
- **Mutants: 19 of 22 killed; 2 are equivalent; 1 survives (R6-2).**
  - **Equivalent:**
    - M10 (`>=` for a refusal at the same instant as an empty answer): `pull_log`'s key (security_id, known_at) cannot store both;
    - M22: the same expression.
  - **Killed:**
    - the cap's `>` and the run's `>=`;
    - `ceil` for `floor`;
    - the local date for the UTC date;
    - a cap that steps every 30 days;
    - a cap over stocks without bars only, or with bars only;
    - a run counter that never resets;
    - the run checked over loaded stocks only;
    - R5-3 reverted;
    - `taken_out` with `<=`, and `taken_out` not shown;
    - the stop moved after the report is written. My first version of this mutant left the early call in place and changed nothing; the corrected one is killed by 5 tests;
    - `bisect_right`;
    - `REFUSAL_FROM` a month early, and `REFUSAL_RUN` 11;
    - either check removed;
    - half of the file as `n`.

## Findings (ranked)

**R6-1 · P2 · mechanism PROVEN, trigger UNVERIFIED: the 10-in-a-row check misses a fault confined to AMEX, to ADRs or to REITs, because the universe file is not ordered by exchange** (`run_vh05.py:403-432`, `:137-139`; `VH05_PREREG.md:200-202`).
- **My round-5 premise was wrong, and this corrects it.** Round 5's R5-1 said "the universe is sorted by `EXCHANGE:SYMBOL`".
  - The file starts with NASDAQ: 3,410 of its 3,412 stocks in one stretch.
  - After that, NYSE, AMEX and BATS come mixed, by symbol.
  - The longest stretch of one exchange is 43 for NYSE and 4 for AMEX. Of one type, it is 4 for ADRs and 3 for REITs.
- **Demo** (`group_fault.py`: `check_refusals` on the real order, with every stock of the group credited).

  | Group | Stocks | Longest stretch | Passes both checks from |
  |---|---|---|---|
  | REIT | 183 | 3 | 2027-01-20 |
  | AMEX | 239 | 4 | 2027-02-20 |
  | ADR | 364 | 4 | 2027-04-29 |
  | NYSE | 1,843 | 43 | never: it stops at 43 in a row |
  | NASDAQ | 3,412 | 3,410 | never: it stops at 3,410 in a row |

  - These dates assume no real delistings. Real delistings use up part of the cap, so they push the dates later. At the evidence's 0.43% a month: REIT 2027-04-05, AMEX 2027-05-28, ADR 2027-09-24.
  - REIT and AMEX fall before the 52-run end (about 2027-08-29).
- **The text is wrong.** Changes #5 says "A fault that hits an exchange, or a lost connection, comes in a run".
  - That is true for NASDAQ and NYSE, which make up 96% of the file.
  - It is false for AMEX, and for any fault tied to a stock's type.
  - "A lost connection": a dropped socket stops the loader without writing answers. A Gateway that stays up but answers errors writes refusals in pull order, a run (INFERRED; ib_async is not installed in the cloud venv).
- **Effect, if it happens:** R5-1's, for the stocks hit.
  - The stale guard is off for them.
  - The report shows a count within the cap, and "taken out by refusal" in the cut cells, but nothing stops it.
- **Trigger:** UNVERIFIED. No IBKR behaviour is known that refuses one exchange's or one type's conIds through SMART. A fault tied to time, such as a contract-data outage, comes in pull order, and the check covers that.
- **Not blocking the first report.** Until 2027-01-20 the cap is below the smallest group (183).
- **Fix, in a sixth dated entry.** It is due before any report with a vintage on or after 2027-01-20, or before the F2 freeze, whichever comes first.
  - Also apply `REFUSAL_RUN` inside each exchange's and each type's part of the file, in file order.
    - The probability argument is the same.
    - Three partitions of 5,495 positions put a false stop near 1 × 10^-5.
  - Print the longest stretch, and the confirmed refusals by exchange and by type.
  - Correct the sentence.
  - Test: an AMEX-wide fault at a 2027-03-01 vintage stops.

**R6-2 · P3 · PROVEN: no test has two empty answers between refusals** (`run_vh05.py:384-386`).
- Mutant M11 survives the whole runner suite. It takes each stock's oldest empty answer instead of its newest.
- The case: refused, empty, refused, empty, then refused again more than a day after the second refusal.
  - The code leaves the stock "once", which is right.
  - The mutant credits it, which fails open.
- The probe agrees with the code: 0 of 3,000 mismatches.
- **Fix:** one more parametrized case (R, E, R, E, R), expecting counts (0, 4, 4).

**R6-3 · P3 · INFERRED: the first report's path and the cap's evidence.**
- **(a) The real refusal rate may be above the evidence's.**
  - The 2,204 are delisted US common stocks with plain tickers that Tiingo prices.
  - The universe also holds 364 ADRs, 183 REITs and about 241 names that look like SPACs ("ACQ" or "ACQUISITION" in IBKR's name).
  - A de-SPAC or a CUSIP change may come with a new conId, so the file's conId is refused while the stock trades on (UNVERIFIED).
  - That fails closed (the report stops), but it could stop the first report: the cap was 58 on 2026-11-13.
  - **Fix:** extend R5-4's local task: count the rebuild's `unknown_contract` rows against `refusal_cap` on their dates, and record the margin before the first recorded report.
- **(b) A dead conId needs two refusals a day apart before it leaves presence** (`load_history.py:51-53`, `:67-77`; `run_vh05.py:391`).
  - Each pass refuses it once. After a single pass with the new loader, such stocks are "once" and stay in presence's count.
  - Over about 55 of them (1%), presence refuses the first report.
  - The handoff does not say this.
  - **Fix:** a handoff or runbook line: before the first report, run the loader with `--skip-loaded` again, at least a day after the rebuild's refusals.
- **(c) An unclear error.** `read_answers` raises a pandas `TypeError` when no universe stock has a bar (`run_vh05.py:381`, an empty `pulled`). It fails closed, and it was the same in round 5. Let presence's message come first, or guard the empty case.
- **(d) The report omits the longest stretch.** It says "fewer than 10 in a row" but not the longest stretch found. Print it, with R6-1.

Scratch evidence, not committed, in `/tmp/claude-0/-home-user-velocity/cd81d700-5bea-5ece-842a-971852b11244/scratchpad/r6/`:
- `probe6.py`, `mutate6.py` and `group_fault.py`;
- `mut/`, the mutant copy;
- `m15/`, the corrected M15;
- `off/`, the stop turned off.
