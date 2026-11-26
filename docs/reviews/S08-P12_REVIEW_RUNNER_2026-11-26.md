# Review: S08-P12, the VH-07 runner and null code (the check at VH07_PREREG :164)

- **Reviewer:** Juno (`by: juno`), 2026-11-26. I wrote none of this code. No IBKR, no orders, no Trello writes, no
  secrets, no V1. I ran only synthetic data; no price store exists in the cloud.
- **Under review:** commit `bf5b730` on `wip/S08-P12`, against its parent `6965888`:
  - `velocity/studies/vh07.py` (841 lines), `scripts/run_vh07.py` (822);
  - `tests/velocity/test_vh07.py` (703), `tests/velocity/test_run_vh07.py` (359): 82 tests;
  - `docs/PROJECT_MAP.*` (generated).
- **Read against:** `docs/studies/VH07_PREREG.md` at SHA-256 `9daef03e…c71c` (the registered text and both dated
  Changes entries), word for word, and my rounds 1 to 3 (`docs/reviews/S08-P12_REVIEW*_2026-11-18.md`, "For the
  runner check").
- **Method:** my own code, which imports nothing from `velocity.*`, rebuilt the books, the pause, the pairing, the
  permutations, the centring, d, d^c and e, the null models, the EWC t and checks 1 to 3 from the text. I compared it
  with Kai's code on the same inputs. I then ran Kai's `run_vh07.py null` at the pinned settings, and a mutation
  check of the tests in a copy of the repo. Scripts (scratch, not committed): `juno_indep.py`, `juno_compare.py`,
  `juno_checks.py`, `floor_effect.py`, `mutate.py`, `mutate2.py` in
  `/tmp/claude-0/-home-user-velocity/4a4f4324-abcc-58ec-97db-983c13eceedf/scratchpad/`.

## Verdict: PASS WITH FIXES

- **The code does what the pre-registration says.** Every pinned rule I checked matches the text, and my independent
  code reproduces Kai's numbers to float precision (below). That covers the hashes, books, picks, pause, pairing,
  permutations, centring, null paths, checks 1 to 3, the one-sided check 1, L, null2 and the B step-down.
- **The pinned null guard has run** (Kai's code, 2 × 1,000 paths, 1,000 books, M = 200, W = 404):
  - check 1 passes on both models: mean t of d^c +0.007 (G) and +0.012 (I), against a raw lean of −0.45 and −0.41;
  - L = 0, B = 22, no cap;
  - G's size, 2.70%, is below 3.62%, so it is reported as lost power.
  - My bug check (:223) found no bug, so the test stands. R3-P3-1's trigger, a mean t below −2 Monte Carlo SE, did
    not fire.
- **One P2:** the verdict's own wiring lives in the runner. That code is outside the rule pins, and five mutants of it
  pass every test (P2-1).
- **Seven P3s.**
- **No P0 or P1.**
- **No item needs a dated entry from Quinn** (see "Kai's open questions, judged").
- **Order of work:** fix P2-1 and P3-1 to P3-3, then a diff-only round 2 from me, then the re-pin, then the design run
  on the Mac.

## Suites and checks run (PROVEN: this session's output)

| What | Result |
|---|---|
| `tests/velocity/test_vh07.py`, `test_run_vh07.py` | 82 passed |
| `tests/velocity` | 3,484 passed, 11 skipped |
| `tests/` without `tests/velocity` | 398 passed, 2 skipped |
| `resources/tests` | 292 passed, 1 skipped |
| `trello_sync.py --check` | backlog OK: 206 cards, 10 labels |
| `py_compile` of the four files | clean |
| Pre-registration pin | `sha256` of `VH07_PREREG.md` = `9daef03e854638ec2eb8b035c54b2547533d6079693e1b435f694f8187adc71c` = `PREREG_SHA256` |
| Rule pins | match the files at `bf5b730` (`test_the_rules_as_code_are_the_pinned_files`) |

## The pre-registration, word for word (PROVEN by reading, and by the comparison below where marked)

| Text | Code | Result |
|---|---|---|
| Hash texts: UTF-8, "\|" joins, b without padding, `int(hexdigest, 16)` (item 6) | `vh07.seed` | Correct; compared |
| Phases u = SHA-256("VH07\|b\|phase\|j") mod 5 (:43) | `phase`; 44 books at (0, 3) and 39 at (1, 4), as round 3 counted | Correct; compared |
| Free slot: last exit on or before the close (:44) | `build_books`, `last[j] > wk.close` | Correct; compared (my real-like weeks put exits on later closes) |
| Pick: tradable signals the book neither holds nor picked at this close, by security id, index SHA-256("VH07\|b\|date\|j") mod count, slot 1 first (:45, item 6) | `_pick`, `build_books` | Correct; compared |
| "The next close" is the next week's last close (item 6) | the loop moves to the next week | Correct |
| q = 0 is never offered (:41) | `weeks_of` keeps `q > 0` | Correct |
| D18 sizing: q × close ≤ $150, q × (close − stop) + both sides' costs ≤ $5, stop = close − 3 ATR(14) (:37-41) | `d18_shares`; matches a Decimal sizing on 300 grid points | Correct, at flat bps (see the slippage floor below) |
| Costs: IBKR Fixed, $1 minimum always, 10 bps a side; 2× re-prices the same q (:78-79, item 8) | `fill`, `trade_net`, `price` | Correct; 400 trades match the Decimal engine |
| Loss below 0, known at the exit close; streak over P's trades in exit order, ties by security id; reset on a non-loss (:51-52) | `events`, `pause` | Correct; compared |
| Pause: no entry at x+1 to x+K; reset; a new trigger starts its own window (:53-56) | `pause` | Correct; compared |
| C, P (no refill), R through its exact mean (:58-62) | `read` | Correct; compared |
| d_w, e_w as means over books, the week of entry as the unit (:70-73) | `read`, `_by_week` | Correct; compared |
| Blocks: most shared sessions first, ties to the earlier slot-1 then slot-2 entry (second entry, item 4) | `blocks` | Correct; compared |
| Permutations: one `random.Random(SHA-256("VH07\|b\|shuf\|m"))` shuffles pairs, then single slot-1, then single slot-2; each result in its slot (first entry, item 1) | `shuffle_perms` | Correct; compared, with up to 5 singles per slot |
| c_b = mean over M of (k′/n_b) S_b − X′; d^c_w = d_w − c̄/W; its own c̄ per variant and reading (item 1) | `centring`, `read` | Correct; compared |
| Null models G and I, their pins and seeds "VH07\|null\|G\|p" (item 2) | `null_market`, `null_results` | Correct; compared to 1e-13 |
| Check 1 one-sided at +2 MC SE (second entry, item 1); checks 2 and 3 with their bands (item 2) | `model_check`, `size_band`, `rule_cap` | Correct; compared |
| L = max(0, the failing models' leans), subtracted from every d^c; null2 once, check 1 again, no second subtraction (second entry, item 2) | `guard` | Correct; compared |
| B steps 22, 16, 11, 8; the first B both models pass is used for every interval and p (item 2) | `b_steps`, `guard`, `analyse` | Correct |
| Pass and kill, with a test per branch (item 3); Holm gates a secondary (item 9) | `judge`, `analyse` | Correct (but see P2-1 for the wiring) |
| DSR: mean / (EWC se × √W) at B; null and empirical V; N = 16 and 30 (item 4) | `weekly_sharpe`, `dsr`, `build_bar_lines` | Correct; N is hard-coded (P3-5) |
| Reported items (item 1 "Reported beside", item 2 "Reported", second entry item 3, item 8, "Also reported") | the report's sections | All present |
| Guards: the pinned prereg, a clean tree, the commit before data, one verdict, `VH07_RESULT_<PERIOD>_<date>.md` (:158-162) | `check_prereg`, `verdict_guard`, `provenance`, `write(once=True)` | Correct |
| A verdict vintage at which the exit rule drops nothing (item 6) | `run_study`: `final_exit > last` stops | Correct |
| VH-05's presence rule for the verdict (:136) | `rv5.presence` after the read, before any outcome | Correct |

## My independent recomputation (PROVEN: equality on these inputs)

**1. The centring and everything it rests on** (`juno_compare.py`). My code and Kai's ran on the same inputs, for
N/K = 3/20, 2/20 and 3/10:

| Inputs | Books differing | Permutations differing | max \|diff\| of d, d^c, e, c̄ | k and k′ |
|---|---|---|---|---|
| Real-like weeks: W = 120, 40 books, M = 8. Each week has 0 to 5 of 12 ids (5% of weeks empty); 20% of holds end 1 to 4 sessions late, so exits land on later closes and slots wait | 0 of 40 | 0 | ≤ 1.3e-15 | equal |
| Null mechanics: W = 404, 20 books (161 to 162 entries each), M = 10, both models, both readings | 0 of 20 | 0 | ≤ 2.3e-14 | equal |

On the null mechanics, the null results themselves agree to 1.4e-13 on 3 paths per model. I rebuilt them from Kai's
docstring's draw order.

**2. Checks 1 to 3 and the cascade** (`juno_checks.py`). The settings: W = 404, 16 books, M = 6, 30 paths per model.
My EWC uses my own cosine sums and tabled t quantiles. Everything matches Kai's `guard`:

- the mean t, its sd and the dollar lean, on each model;
- check 1;
- the size and the whole-rule share at B = 22, 16, 11 and 8;
- the round count, L, B and the cap.

For example, G's mean t is +0.066820 in both, and I's size at B = 22 is 10.0% in both.

**3. The pinned guard** (Kai's `run_vh07.py null`, at the pinned settings: 1,000 books, M = 200, W = 404, 1,000 paths
per model; about 25 minutes on 4 processes here). The report has SHA-256 `40dbc6f9…d671` (scratch, not committed).

| Model | Mean t of d^c (MC SE) | Check 1 | Raw d's mean t | Lean (USD/book/week) | sd of t | Entries removed | Size / rule at B = 22 | 16 | 11 | 8 |
|---|---|---|---|---|---|---|---|---|---|---|
| G | +0.007 (0.031) | pass | −0.452 | −0.000227 | 0.982 | 14.3% | 2.70% / 1.00% | 3.00% / 1.10% | 3.30% / 1.10% | 2.90% / 1.00% |
| I | +0.012 (0.032) | pass | −0.407 | +0.000479 | 1.008 | 14.4% | 4.10% / 1.40% | 4.10% / 1.80% | 3.90% / 2.00% | 3.60% / 1.60% |

- **The result:** L = 0, B = 22, no cap.
- **It agrees with my round 3** (my own code, numpy seeds, M = 40), within Monte Carlo error (INFERRED):
  - the raw lean was −0.45 (G) and −0.41 (I);
  - the centred mean t was +0.009 on both;
  - the size was 2.2% (G) and 3.4% (I).
- **The centring works in the committed code at the pins:** it removes the raw lean of about −0.43 in t, to within
  0.4 Monte Carlo SE of 0 on both models. This is PROVEN on these synthetic paths, and INFERRED for market data.
- **The removal share** is 14.3% to 14.4%, close to the 14% that the registration and my round 2 give at p = 0.55.

**4. The bug check for G's low size** (item 2, :223: "Juno checks the null code for a bug; if there is none, the test
stands").

- Items 1 and 2 above reproduce the null code from the text, exactly.
- G's EWC t is cautious on GARCH paths: its sd is 0.98, below t(22)'s 1.05. My round 3 found the same with my own code.
- **No bug.** The test stands, and G's 2.70% is reported as lost power.
- **R3-P3-1:** neither model's mean t is below −2 Monte Carlo SE, so no centring-bug check is due.

**5. The slippage floor's size** (`floor_effect.py`, INFERRED). Over 200,000 synthetic signals (closes $5 to $150,
daily ATR 1% to 10%), the engine's half-tick floor changes D18's q on 58 of them, or 0.03%.

## Kai's open questions, judged

- **Slippage floor: flat 10 bps, accepted.**
  - **The text:** "10 bps of slippage a side" (:78).
  - **The house rule:** `docs/PARITY.md` (:54) has the studies keep flat bps unless a dated entry adopts the floor.
  - **The gap:** S08-P07's own D18 arithmetic uses the engine's default, which has the floor. The engine's planned
    loss charges more only on fills below $5.00, so here on a stop below $5.
  - **The effect:** 0.03% of synthetic q values change. The report's caveat states the reading.
  - **No entry needed.**
- **Null details: accepted.** Each is below the text's resolution and equal in distribution to it:
  - numpy's `default_rng` on the SHA-256 integer;
  - the draw order (market, then V, then the idiosyncratic normals);
  - GARCH starting at its long-run variance;
  - the idiosyncratic sum as one normal with sd 2.5% × √20;
  - V drawn on padding too.

  They are pinned by the rule pin and by the guard numbers above (P3-2). **No entry needed.**
- **B choice: accepted.**
  - Check 1 is read at ewc_df(W) = 22, because it comes before the step-down chooses B.
  - Checks 2 and 3 are read at each B of the step-down.
  - The B in use applies to every interval and p, and to the DSR's se.
  - The point is moot today, since B = 22. If a later guard steps down, report check 1 at the B in use too, as a
    descriptive figure. **No entry needed.**
- **L's scope: accepted.** L goes to:
  - every d^c of the three variants at both readings;
  - the null's d^c at 10 and 20 bps;
  - the 1%-cap look, but not the $10,000 look, which is in other dollars.

  That is :270 and my round-3 note. The design-period condition is P3-3. L = 0 today.
- **The design run without the null guard: accepted.**
  - The guard is pinned to the verdict period's weeks (:209), and the design numbers decide no verdict word.
  - The design run's intervals use B = ewc_df(626) = 29; they are descriptive.
  - See P3-3 for the build condition.
- **VH-05's stops: accepted.**
  - The refusal-fault stop runs on both periods. That is stricter than the text, which asks for it only for the
    verdict (:136).
  - VH-05's thin-signal hole stop is not adopted (P3-7).
- **Rule pins:** see P2-1.
- **Kai's leakage flag (signals with no exit bar read bars after the signal close): no leak into a decision.**
  - VH_COMMON's signal set already drops a signal without a 20-session hold (`velocity/studies/vh.py:70-72`), and
    VH-07's signals are VH_COMMON's (:33). The text therefore pins this by reference.
  - It is survivorship inside the hold. It is the same in every arm and every permutation, and the report discloses it.
  - The pause never reads a result before its exit's close (`events`; mutant M6 below).
  - In a universe of current listings, it mostly hits series cut by a gap of more than 31 days.
  - **No entry needed.** P3-7 improves the count.

## Mutation check of the tests (PROVEN: a scratch copy, never the real tree)

Each mutant ran against all 82 tests. The rule-pin test was left out, and in the second pass the pin check itself was
neutralised, so only logic tests could catch a mutant.

| Caught (19) | Survived (10) |
|---|---|
| M1 check 1 two-sided; M2 L signed; M3 streak over C; M4 old pairing; M5 no FAIL on mean e ≤ 0; M6 same-session exit before the entry; M10 null2 without L; M11 centring with k for k′; M12 c̄ not divided by W; M13 window includes x; M14 pick hash slot; M15 phase hash slot; M16 B step-down picks the last; M22 no verdict-vintage stop; M23 presence not enforced; M27 guard skipped; M34 exit a session early; M36 check 1 on 20 bps; M38 pick excludes nothing | **Runner (P2-1):** M7 L only on the primary; M8 e not at the guard's B; M9 secondaries ignore the cap; M19 Holm not gating; M26 the 2× reading re-sized at 20 bps. **vh07 (P3-1):** M20 check 3 without e at 20 bps; M21 singles shuffled before pairs; M25 check 2's critical value at B = 22 only; M35 slot not free on an exit at the close; M37 the lean read at 20 bps |

- **M33** (the stop not floored at $0) is equivalent: at a close of $5 or more, a stop at or below $0 never fits $5.
- **In the first pass, M20, M21 and M25 failed only through the rule pin.** That stops an unreviewed verdict run, but
  it does not test the logic.

## Findings

No P0 or P1. One P2, seven P3s. None needs a Quinn entry.

### P2-1. The verdict's wiring is outside the rule pins, and five mutants of it pass every test

- **Where:**
  - `scripts/run_vh07.py:392-423` (`analyse`) applies L to every d^c, the guard's B to every interval, Holm, the cap
    and the words;
  - `:308-325` (`price`) fixes q at 10 bps for both readings;
  - `:328-343` (`weeks_of`) builds the pick lists.
  - `RULES_SHA256` (`:76-83`) pins `vh07`, `stats`, `overfit`, `panel` and `study_stats`, but not `run_vh07.py`. It
    also leaves out the modules the runner imports for rules: `velocity.studies.vh` (`_ids`), `velocity.data.volume`
    (the floor's volume) and `scripts/run_vh05.py` (presence, refusals, git guards).
- **Evidence:** mutants M7, M8, M9, M19 and M26 (above) pass all 82 tests and the pins.
  - The verdict-run test (`test_run_vh07.py:290`) checks the primary's L shift and the header's B only.
  - The design-run test compares the primary at 10 bps only.
- **Failure scenario:** after this review, someone refactors `analyse` and drops `capped=capped` or `lift` for the
  secondaries, or `holm_p`, or re-sizes the 2× reading. The tests and the pins pass. The one verdict run then prints:
  - a secondary PASS that the guard capped; or
  - Holm p values on d^c without L; or
  - a 2× reading that changes which trades exist, against item 8.

  That run can never be repeated (:161).
- **Why P2 and not VH-05's accepted F6:** VH-05's verdict word is computed in the pinned `vh05` module. VH-07's is
  computed in the unpinned runner.
- **Today's code is right.** I read it, and the design-run test plus my comparison cover the primary's numbers.
- **Fix:**
  1. Move the verdict wiring into `vh07.py`, so the pin covers it: one pure function from the readings and the guard
     to the tests, Holm and the words. Leave the runner as I/O. Alternatively, pin `run_vh07.py` through a sidecar
     file of hashes that the verdict run checks (a file cannot hold its own hash).
  2. Add `velocity.studies.vh`, `velocity.data.volume` and `scripts/run_vh05.py` to the pins.
  3. Add tests that kill M7, M8, M9, M19 and M26. For example, give a verdict run a capped guard with L > 0 and B ≠
     ewc_df(W), then check each secondary's word, d^c shift, e interval and Holm input; and check that `net20` uses
     the 10-bps q.

### P3-1. Five rule mutants in `vh07.py` pass the logic tests

- **M20, check 3's e at 20 bps:** the test helper sets e20 = e10.
- **M21, the shuffle order:** the null books have at most one single per slot, and shuffling a list of one draws
  nothing. My real-like comparison shows that Kai's order is right.
- **M25, check 2's critical value per B:** the test's expectations come from the code under test.
- **M35, a slot freed by an exit at the close itself:** 5-session weeks with 21-session exits never coincide.
- **M37, the lean at 10 bps:** dc20 = dc10 in the helper.
- **Fix:** one test each. For example: a series with e20 ≠ e10 and dc20 ≠ dc10; a schedule with two or more singles
  per slot, checked against a plain list shuffle; a size at each B against a fixed t table; an exit that lands on a
  later signal close.

### P3-2. The verdict run does not pin the reviewed guard (R3-P3-1, :223)

- **What happens:** `run_study` recomputes the guard (`run_vh07.py:720-725`) and reads the data straight after. If the
  guard flags lost power or a lean against the pause, the verdict goes on without the null-code check that item 2
  and R3-P3-1 ask for before the verdict.
- **Today:** I ran the guard and did the check (above).
- **The risk:** code changes after this review, P2-1's included, could change the guard, and nobody would look.
- **Fix:** pin this review's guard outcome in the runner: one round, L = 0, B = 22, no cap, and both models' mean t
  and sizes at 3 decimals. The verdict run stops if its recomputed guard differs, or if a flag appears, until a new
  review and pin. The guard is deterministic for a given Python and numpy, and the report records both.

### P3-3. The design run feeds a build condition without L, without the pins and without being required

- **L:** `build_bar_lines` (`run_vh07.py:586-592`) prints the design condition without L. Yet "L is subtracted from
  every d^c_w, real and null" (:270). L = 0 today, so nothing changes.
- **The pins:** the design run checks only the floor (`:703`), so its report can come from a dirty tree and unpinned
  code. It records both.
- **Order:** the verdict run does not check that a design run exists, although the design "runs first" (:85).
- **Fix:**
  - The verdict report restates the design condition as the design's mean d^c − L, read from the saved design series.
  - The verdict guard needs a committed `VH07_RESULT_DESIGN_*.md` whose rule hashes are the pinned ones and whose tree
    was clean.

### P3-4. Fallible reads run after the verdict numbers exist (`run_vh07.py:744-787`)

- **What happens:** the SPY store read, `run_overfit_checks`' trials, PBO and `save_series` all run after `analyse`.
  A crash there writes no report, so the "one verdict run" guard would allow a second computation. It would happen
  after the first was computed, though not printed.
- **Fix:** read SPY and every other input before `analyse`, and write the verdict report before the side file.

### P3-5. The trial count is hard-coded (`vh07.py:92`)

- **What the text says:** N is "the trial count of the day (16 once this study has run)" (:104; item 4).
- **What the code does:** `TRIALS = 16`. If another study runs first, the DSR's N is too small.
- **Fix:** derive N as `run_overfit_checks.N_TRIALS` plus VH-07's three, and print where it comes from.

### P3-6. The verdict label says "out of sample" (`run_vh07.py:458`, through `run_vh_studies.label`)

- **The problem:** VH-07's verdict weeks are not untouched. The text says they are "not untouched" and calls this "a
  further hypothesis on them" (:18-22).
- **Fix:** add the text's own words to VH-07's label.

### P3-7. Counts and data holes (`run_vh07.py:503-506`, `:596-616`)

- **The dropped count:** `Books.dropped` is 0 by construction, because signals without an exit are removed in
  `price` before the books exist. The line "entries not made because the exit falls after the vintage's last closed
  session: 0" therefore reads like a check that never runs.
- **Late exits:** a signal whose exit missing bars push past the vintage is counted as "bars end first".
- **Missing sessions:** the week ends come from the calendar (VH_COMMON's come from the batch's sessions). So a
  session missing from the store gives a week with no signals, and nothing stops the run, unlike VH-05's thin-signal
  stop.
- **Fix:**
  - word the dropped count as 0 by construction, or count it in `price`;
  - report the weeks whose tradable count is far below the median, or adopt `rv5.thin_signals` for the verdict.

## Notes (not findings)

- **Safety (PROVEN by reading):**
  - every store is opened `read_only=True`;
  - git is called read-only;
  - no network, no IBKR, no secrets;
  - files are written only to `--out-dir` and `~/velocity-data/studies`;
  - nothing reaches `velocity.risk`.
- **Leakage (PROVEN by reading):**
  - features use closed bars;
  - the loads are vintage-bound, up to the last closed session;
  - entries are made at the next open;
  - q, eligibility, picks and phases use the signal close or hashes;
  - the streak counts P's trades only (M3), and R's whole-period k_b/n_b enters only the control.
- **Compute:** the pinned guard took about 25 minutes on 4 processes here, so run the verdict with `--workers 4`. At
  the default of 1 it takes about 1.5 hours.

## Quinn: dated entries

- **None needed.** Each open question above is settled by the text, PARITY.md or VH_COMMON.
- **Optional, only if another entry is ever written:** one line naming the flat-bps sizing reading, and one naming
  check 1's B.

## Next

- **Kai:** P2-1 and P3-1 to P3-3 before the design run; P3-4 to P3-7 before the verdict run. Then re-pin the rules
  and the guard outcome (P3-2).
- **Juno:** a diff-only round 2 on those fixes. That round checks that the guard numbers above reproduce.
- **The Mac:** the design run, then the verdict run, from a clean full clone.
