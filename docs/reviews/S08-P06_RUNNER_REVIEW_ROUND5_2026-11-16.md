# Review, round 5 (diff check): S08-P06, Quinn's R4-1..R4-3 fixes (`511316f`)

- **Reviewer:** Juno (`by: velocity-reviewer`), 2026-11-16, cloud session. I wrote none of this code. No IBKR, no orders, no Trello writes, no secrets, no V1. Nothing committed.
- **Under review:** `511316f` against its parent `cecf67c`: `scripts/run_vh05.py`, `scripts/load_history.py`, `velocity/data/store.py`, their three test files, `docs/studies/VH05_PREREG.md` (Changes #4), `docs/DATA_CONTRACTS.md`, the backlog, the handoff and the dashboard.
- **Checked against:** round 4 (`docs/reviews/S08-P06_RUNNER_REVIEW_ROUND4_2026-11-16.md`: R4-1, R4-2, R4-3) and `AGENTS.md`.
- **Method.** My own scripts, kept in the scratchpad, outside the repo. None of them calls the producer to compute an expected answer.
  - `probe5.py` builds 40 random stores: pulls at random times, stocks that end, late listings, ids outside the universe, and random refused and empty answers, some of them after the vintage or within a microsecond of the 1-day gap. It writes `pull_log` with raw SQL, not `add_answer`. It computes the credit, the once and empty sets, presence, and each run's cut from the text of Changes #4, with `exchange_calendars` for the closes.
  - `mutate5.py` applies 12 mutants, one at a time, to a `git archive` copy of `511316f`, and restores the file byte for byte after each.
  - I ran the new tests against the parent's code in a scratch copy, and a two-case demo of a refusal fault (`demo/`).

## Verdict: PASS WITH FIXES. No P1. One P2 (R5-1) to settle before the first recorded report

### The asked checks

- **Changes #4 is appended only** (PROVEN).
  - The parent's file (18,879 bytes) is a byte prefix of the new one (24,465 bytes).
  - SHA-256 of the parent's file: `3fb388dc…`, as the entry's "Previous SHA-256" says.
  - SHA-256 at HEAD: `443eadb1…`. It equals the runner's pin (`run_vh05.py:86`), the test (`test_run_vh05.py:760`) and the S08-P06 note.
  - The chain is a4a8882b → cda6fa4e → 9a8ae182 → 3fb388dc → 443eadb1.
- **It changes no rule it does not state** (PROVEN).
  - Under `velocity/` the diff touches only `store.py`. The four rule modules still match their pins: the targeted tests pass `check_rules`.
  - Each runner change maps to one of the entry's bullets:
    - `read_answers` (`:347-357`) is the confirmed refusal;
    - `stock_reach` (`:376-399`) is the reach;
    - `presence` and `gone` (`:305-316`, `:713-715`) are presence;
    - the cut-cell and data lines are the reporting;
    - `hold_after_pending` (`:446-447`) is the held-run rule.
  - The refactors are neutral. `closed_before` gives the old pull rule exactly, and `presence` with no `gone` is the old check.
  - No d has been computed on real bars. No `VH05_RESULT_*` file exists on disk or in this (shallow) clone's history.
- **`pull_log` and CONFIRM are leakage-free** (PROVEN).
  - The runner reads the log read-only, in a UTC session, with `known_at <= vintage`.
  - A credit moves a stock's reach only to a panel session that closed before a refusal known at the vintage. So reach never passes what was known then.
  - The probe: 1,120 of 1,120 cells equal mine exactly (credit, once, empty, gone, presence pass or refuse, and per run the cut, members, reached, ended, stale and refused). Among them: 367 credited stocks, 103 left out of presence, 61 cut cells with refusals, and 19 stores where presence refuses.
- **Single faults fail closed** (PROVEN).
  - In each of these cases the stock stays stale:
    - one refusal;
    - two refusals less than a day apart;
    - empty answers only;
    - a refusal before the newest pull with bars;
    - a refusal known only after the vintage;
    - a store made before the log existed.
  - Each case has a test, and the probe agrees.
  - The new tests fail on the parent's code: 15 of 87 fail there.
  - **Mutants: 11 of 12 killed by the tests.** They were:
    - empty answers credited;
    - answers from before the newest pull with bars kept;
    - `>` in place of `>=` for the gap;
    - credit at the oldest refusal;
    - answers from after the vintage read;
    - stocks with bars leaving presence;
    - a single refusal credited;
    - the refusal credit ignored;
    - refusals of stocks outside the universe counted;
    - R4-2's two masks dropped, one at a time.
  - The survivor is R5-2.
  - **But a fault that repeats fails open:** R5-1.
- **Quinn's narrowing: confirmed, not overruled.**
  - Live contracts give empty answers in bursts. Error 162 hit the 2026-11-13 rebuild (`SESSION_HANDOFF.md`, 2026-11-15; PROVEN).
  - If empty answers counted, a burst that came back a day later would mark live stocks as ended. That is the fail-open path of R5-1, but with a trigger already seen. My round-4 fix would have opened it.
  - Asking for two refusals a day apart, not one, is also narrower than what I proposed, and right.
  - The cost: a dead conId that IBKR still qualifies but answers with no bars stays stale (UNVERIFIED how often). That stalls the study but fails closed, and the report shows the count. See R5-4.
- **R4-2 is done** (PROVEN).
  - A held run's `exit20` and `n_used` are blank: the table shows "" and "n/a", the block shows empty cells.
  - `summarize` is unaffected. `_measured` keeps only matured runs that have a d (`vh05.py:566-569`), so `non_overlapping` (`:593`) never sees a held run's exit.
  - Both masks' mutants are killed.
- **R4-3 is done** (PROVEN).
  - The pin comment cites round 4 (`run_vh05.py:79-85`).
  - S08-P06 has the three tasks: R4-1's review, the F2 freeze, and R3-4..R3-6.
  - The handoff is updated, and `trello_sync.py --check` passes.
- **Runs:**
  - 87 passed: runner 77, store 8, loader 2.
  - `py_compile` is clean on the three source files.
  - Nova runs the full suite.

## Findings (ranked)

**R5-1 · P2 · mechanism PROVEN, trigger UNVERIFIED: a refusal fault that repeats a day later turns off both the half-loaded-store guard (F1) and the stale guard (R3-1)** (`run_vh05.py:713-715`, `:305-316`, `:420-421`; Changes #4, `VH05_PREREG.md:188`).
- **The mechanism.**
  - Nothing bounds how many stocks a confirmed refusal may take out of presence or out of a run's stocks.
  - ib_async ends a failed request with an empty answer (INFERRED), so a fault in qualifying contracts is written down as `unknown_contract`.
  - If such a fault hits the same stocks on two passes a day apart, and they get no pull with bars in between, every one of them is credited.
- **Demo, on the test suite's synthetic store** (scratch `demo/`; my own test file, not committed).
  - **Half-loaded rebuild.** 30 of 300 stocks are loaded, and the other 270 are refused on 2027-01-14 and on 2027-01-15. The report is written: "Presence: 30 of … 300 …; 270 more have none … (100.0% of 30)". Both runs are measured on "2027-01-15 (30 of 30)".
  - **Kept store** (round 4's probe A). 270 stocks were last pulled on 2026-12-01, and the same refusals follow. Run 2026-12-06 is measured, with the cut cell "2027-01-15 (30 of 30)" and 4 of 9 picks used.
    - The 270 leave the run's stocks: they show a refusal after its signal and no bar on or after it. So the cut cell shows no refusals at all. Only the data line "270 stocks with bars refused…" shows them.
    - That is R3-1's failure itself: measured on the 30, with every check reading complete.
- **Why it matters.**
  - A recorded report freezes its numbers, and a verdict can come before 26 runs if a monitor crosses.
  - Changes #4 names the fault, but it says the report "would show it, as a jump". One report shows a level, not a jump. The cut cell does not show stocks that refusals removed from a run. Nothing stops the run.
  - A fault that refuses every stock changes nothing: reach cannot pass the panel's last session. So the danger is a fault that hits only some stocks, for example by exchange. The universe is sorted by `EXCHANGE:SYMBOL`, so such a fault would come in long runs.
- **Fix: fail closed, in a fifth dated entry that is reviewed and pinned before the first recorded report.**
  - **The runner** stops when the confirmed refusals (`gone` plus those with bars) pass a cap scaled to time. One example: 1% of the universe file per month since 2026-10-12, which is 2.5 times round 3's estimate of 0.4% a month. It is a knob, with an owner, evidence and a rollback.
  - **Each cut cell** also shows the stocks a refusal took out of the run's stocks.
  - **Optional, in the loader:** stop a pass after K refusals in a row (for example 10), because a run that long looks like a fault, not like delistings.
  - **Tests:** both demo cases must stop.

**R5-2 · P3 · PROVEN: the close boundary of `closed_before` is untested** (`run_vh05.py:389`).
- Mutant M8, `bisect_right` in place of `bisect_left`, survives the whole runner suite and the probe. Under it, a pull or refusal stamped exactly at a close would count that session.
- In practice this does not happen: `known_at` carries microseconds. The rule is round 4's: a pull at a close does not include that close.
- **Fix:** add one test with a pull, and one with a refusal, at exactly a signal's close.

**R5-3 · P3 · PROVEN: an empty answer after a confirmed refusal does not undo it** (`run_vh05.py:349-357`).
- The case: refused on 2027-01-10 and on 2027-01-12, then answered empty on 2027-01-14. The credit stays at 2027-01-12.
- An empty answer means IBKR qualified the conId, so the refusals were probably a fault.
- This matches the entry's text ("a pull with bars … supersedes"). Sharpening it fails closed.
- **Fix:** in the next dated entry (it can share R5-1's), any later answer from a contract IBKR qualified supersedes the earlier refusals.

**R5-4 · P3 · hygiene and evidence.**
- **The loader's refusal test is now a sample-rule input.** `load_history.py:67` decides what becomes `unknown_contract`, but neither the loader nor `store.py` is pinned. Add them to R3-6's scope.
- **How IBKR answers a dead conId is still UNVERIFIED.** A local session can measure it: in the 2026-11-13 rebuild's coverage CSV, count the `unknown_contract` rows against the rows with 0 bars and no refusal. That tells whether the empty-answer stall (Quinn's narrowing) is real.
- **The Mac's running rebuild still uses the old loader**, so it writes no `pull_log` rows until a `git pull` and a restart. The handoff already says so.
- **Two "latest" entries.** `SESSION_HANDOFF.md` still marks the 2026-11-15 entry "latest" next to the new one.

Scratch evidence, not committed, in `/tmp/claude-0/-home-user-velocity/6bb37b85-067b-5849-b2ee-635806fb4f22/scratchpad/r5/`: `probe5.py`, `mutate5.py`, `old/` (the parent's code with the new tests), `mut/` and `demo/repo/tests/velocity/test_juno_r5_demo.py`.
