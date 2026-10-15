# VH-06 verdict results review (S08-P09; Juno, 2026-10-14)

Reviewer: ✅ Juno, on `wip/S08-P09r` from `origin/main` at `4691515`.

Scope:
- the verdict report `docs/studies/VH06_RESULT_VERDICT_2026-10-14.md`, committed unedited in `94b8009` (run at `b18aba3`);
- `VH06_PREREG.md` and its dated readings;
- the plain-English notes in `planning/backlog.json` (Quinn's 2026-10-14 note on S08-P09, Nova's session note);
- `SESSION_HANDOFF.md` and `PROJECT_STATE.json`;
- what the verdict means for ADR-019 and S11-P03.

Data: read-only DuckDB on `~/velocity-data`. No IBKR. Nothing was written to or re-run into `docs/studies`. The producer's `build()` was not run on the verdict period, so the one verdict run stays one run.

**Method.** My own code ran in the session scratchpad, outside the repo: `vh06v/juno_verdict.py`, `agg.py`, `desc.py` and `cover.py`.
- **Shared with the producer**, and reviewed before:
  - VH_COMMON's `_ids`, `load_panel`, `split_series` and `add_features`;
  - the pinned `next_release`, imported from a `git archive` of `b18aba3`.
- **My own:**
  - the CIK map (the log, then the SI2601 table, then con_id renames);
  - the SQL release load and the time correction;
  - the publicity cut and the actual reaction sessions;
  - the XNYS calendar and its ISO-week ends;
  - the blackout counts for B and B10, and C's exit;
  - gaps and hits, costs and the estimate error;
  - a numpy moving-block bootstrap with its own random number generator;
  - Holm and the C′ draw.

## Summary

The run's provenance holds. Both verdict lines follow the prereg's bars, and every headline number reproduces from my own code. The verdicts stand:
- B (blackout over the hold): **INCONCLUSIVE**;
- C (exit before): **INCONCLUSIVE**.

In both arms the earnings-hit cut passed its bar by a wide margin. The cost landed between the pass line (10 bp) and the fail line (30 bp).

I found no P0 or P1 issue. The fixes concern how the result is read:
- the plain-English notes say "per trade" for a within-week figure, and the pooled per-trade gap is −34 bp, which is past the fail line;
- they do not say that most of B's cost comes from the date-unknown stocks B keeps (live trading blocks them);
- they do not say that ADR-019's interim window of 10 leaves about half of the earnings-hits;
- C's cost is mostly market timing in 2020 and fewer sessions held.

## Findings (ranked)

### P2 (research validity)

- **F1. The plain-English notes give the cost in the wrong unit and do not say what INCONCLUSIVE means.** PROVEN (my recompute; the report).
  - **Where:**
    - `planning/backlog.json`, S08-P09, Quinn's 2026-10-14 note: "at a cost of about 0.15% per trade (per signal week)", and "about 0.23%" for C;
    - Nova's 2026-10-14 session note: "it cost about 0.15% per trade".
  - **The unit.** The registered figure is a within-week comparison. Each week it takes B's mean net over the signals B keeps, minus A's mean over every signal, and then averages those weekly differences. The report's own table invites the plain per-trade reading: B 0.28% minus A 0.62% is **−33.7 bp per trade**, beyond the 30 bp FAIL line. The weighting moves B's cost a lot:

    | How B's cost is weighted | B minus A |
    |---|---|
    | Every week counts the same (registered) | −15.4 bp |
    | Weeks weighted by A's signals | −14.4 bp |
    | Weeks weighted by B's kept signals | −7.7 bp |
    | Pooled per trade | −33.7 bp |

    The pooled figure differs because the blackout also changes *which weeks* it trades. B keeps 23% to 96% of a week's signals, depending on where the week sits in the earnings season.
  - **The bars.** The registered equal-week reading is the right one for the verdict, because comparing within the week removes calendar timing. The verdict lines are therefore correct. But a note that says "0.15% per trade" will be checked against the report's 0.62% and 0.28% and look wrong, and it hides that the portfolio-level cost is not small under another weighting.
  - **What INCONCLUSIVE means here:**
    - the cut in earnings-hits passed clearly: 93.2% against a 50% bar (C: 85.8%);
    - the cost neither passed (at most 10 bp) nor failed (more than 30 bp);
    - so no edge is claimed, and a small cost is not shown either. B's interval, −28.9 to −0.2 bp, only just excludes zero; my own bootstrap gives −28.8 to −0.8. C's interval, −52.7 to +7.4 bp, includes zero;
    - by the prereg, ADR-019 stays a risk rule, not an edge claim. The notes say this part correctly.
  - **Smaller wording points:**
    - "cut the trades hit … by 93%" is a cut in the *rate*; counted as trades removed, it is 95.5% (10,876 hits in A, 484 left in B);
    - "20-day hold" means 20 trading sessions, and the window that blocks it is 21 (the entry session plus the hold).
  - **Fix:** a new dated note on S08-P09 and a corrected session note; never edit the old ones. Suggested text: "about 0.15% less per trade than buying every signal *in the same week* (the study's measure); a plain average over all trades gives 0.34%, because the blackout also shifts which weeks it trades. The cut in earnings-hits passed easily; the cost was too high to pass and too low to fail, so the cost is not settled." The report stays as written.

- **F2. Most of B's cost comes from the date-unknown stocks it keeps, which live trading blocks.** PROVEN (my recompute). Post hoc and descriptive only: no verdict, no trial.
  - **The split.** Arm B keeps every date-unknown signal, as registered. They are 14.4% of A's signals but 21.9% of B's kept signals. Those signals earned **0.06% per trade** (pooled), against 0.71% for signals with a date. Within the week they trail A by **−47.9 bp**.
  - **Among stocks with a date:**
    - the blackout's within-week cost is **−3.2 bp** (kept against every dated signal); the report's "B, date unknown dropped" line reads +5.3 bp against A;
    - the dated signals B blocks beat every dated signal by +9.3 bp within the week. That is a small earnings premium, and it is the part of the cost that belongs to the blackout itself.
  - **The pooled view disagrees.** "B, date unknown dropped" is −27.6 bp per trade pooled against +5.3 bp by week, for the timing reason in F1. So the live rule's cost (window 21, unknown blocked) is **not established in either direction**. It lies somewhere from about +5 bp to −28 bp, depending on the weighting.
  - **Unknown names also gap more:** a 10% down gap in the hold for 4.35% of their signals, against 3.40% for dated stocks. The earnings-hit metric cannot see whether those gaps are earnings (the report's caveat says so). This is descriptive support for ADR-019's fail-closed rule on unknown dates; it is not a test.
  - **Scenario:** ADR-019 or S11-P03 records "the blackout costs 0.15% per trade". That figure is mostly the price of trading stocks the live rule already refuses, so the blackout's own cost is mis-stated. Or someone sees the +5.3 bp line and records the live rule as free.
  - **Fix:** ADR-019's VH-06 record says: "cost not settled: within-week about −3 bp among stocks with a date, −15 bp as registered (unknown kept), −28 to −34 bp pooled; post hoc, descriptive". S11-P03 does not budget the blackout as free.

- **F3. ADR-019's interim window (10) leaves about half of the earnings-hits; the 21-session window removes 93%.** PROVEN (my recompute). Post hoc for the splits; B10 itself is a registered secondary with no verdict.
  - **The figures:**

    | Window | Earnings-hit cut, as reported (unknowns counted as unhit) | Cut among stocks with a date | Cut with unknown dates blocked (the live rule), against A's rate |
    |---|---|---|---|
    | 10 (B10) | 51.3% | **49.5%** | **41.2%** |
    | 21 (B) | 93.2% | 93.0% | 91.8% |

    Residual earnings-hit rate: 0.71% at 10 against 0.10% at 21. Hits left: 4,277 at 10 against 484 at 21, of 10,876.
  - **Why B10 shows 51.3%.** It clears 50% only because date-unknown signals, which the study cannot score (0.03% hit), count as unhit in both rates.
  - **The cost of the longer window:** B10 is −4.7 bp and B −15.4 bp (registered). Among stocks with a date it is −1.7 bp at 10 and −3.2 bp at 21. The B-against-B10 difference was never a registered test.
  - **Scenario:** the live knob stays at 10 because "B10 passed the 50% bar". It did not pass among the stocks it can date, and with unknowns blocked, as live trading does, it removes 41%.
  - **Fix:** see the ADR-019 proposals below. Any statement about B10 says "about half, not established above 50%".

### P3 (hygiene, reading)

- **F4. C's cost is mostly 2020 market timing and fewer sessions held, not earnings.** The numbers are PROVEN (my recompute); the explanations in brackets are INFERRED. Post hoc and descriptive.
  - **Its extreme weeks:**
    - the five worst are 2020-W41 to W43 (−6% to −8% a week: C sold before late-October 2020 earnings and missed November's rally), 2020-W17 and 2025-W15;
    - the best are 2020-W06 to W08 (+8% to +13%: C sold before February 2020's earnings and missed the crash).
  - **By period:** 2020 alone averages −75 bp a week. The 19 crash weeks (2020-02-15 to 2020-06-30) contribute −5.5 bp of the −23.0. Without them C is −18.4 bp.
  - **C′ (the registered control):** holding fewer sessions accounts for −16.8 bp. C net of C′ is −6.2 bp, and C′'s own interval, −115.9 to +15.7, is very wide.
  - **B is different:** it barely moves without the crash weeks (−15.3 bp). It is negative in 7 of 8 years, all but 2021 (B\* also 7 of 8).
  - **Fix:** the reading says "C's cost is mainly time out of the market (2020 dominates), not a measured earnings effect". C's INCONCLUSIVE stands.

- **F5. The report puts a pooled per-trade mean beside a per-week difference with no warning that the two do not subtract.** PROVEN.
  - **Where:** the table's "Mean net per trade" column against "Difference vs A". The text above the table says the differences are per signal week, but B's 0.28% − 0.62% ≠ −15.4 bp.
  - **Fix:** the report is never edited. Instead:
    - the S11-P03 reading (`docs/studies/VH_VERDICT_READING_2026-10-14.md` or a VH-06 addendum) explains the gap;
    - later VH reports print the pooled difference beside the registered one and say which one the bar reads. This is the same lesson as F1 of the VH-01 to VH-04 results review.

## What the verdict means for ADR-019 and S11-P03 (PROPOSED; for Quinn, Rowan and Remy)

1. **ADR-019 records VH-06** with the prereg's own words: B and C INCONCLUSIVE, so "ADR-019 then stays as a risk rule, not an edge claim". The record:
   - cites the report and its SHA-256 (`11af2deb…f5`);
   - labels the earnings-hit cut PROVEN on this universe from 2019, out of sample (93.2%; B\* 100%);
   - says the cost is not settled (F1, F2).
2. **Window: tie it to the planned hold, not 10.**
   - Set `EARNINGS_BLACKOUT_SESSIONS` to the longest planned hold plus the entry session: 21 for a 20-session hold.
   - **Why:** at 10 the blackout removes about half of the earnings-hits (41% to 51%, F3); at 21 it removes 92% to 93%.
   - **Cost:** about 11 bp (−4.7 against −15.4, registered), or about 1.5 bp among stocks with a date. This is descriptive: B against B10 was never tested.
   - **Knob budget:** owner Rowan, evidence this review and the report, rollback to 10.
   - If S11-P03's holds are shorter or vary by exit level, the window follows the longest hold the plan allows.
   - INFERRED for holds other than 20 sessions.
3. **Unknown dates stay blocked (fail closed).** Nothing in VH-06 argues for letting them through: they earned 0.06% per trade and gapped more (F2; descriptive). S11-P03's option to buy them at a smaller size on purpose needs its own evidence first.
4. **Exit policy for held names: keep ADR-019's PROPOSED default as a risk rule.** The default sells at the open of the session before an expected reaction. Under a hold-length entry blackout, a held name meets a release only in these cases:
   - it is held past its plan;
   - a calendar date arrives earlier than the estimate (75.7% of actual reactions came *later* than the estimate, so earlier ones are the minority);
   - its release turns OVERDUE.

   C's numbers (85.8% cut, −23.0 bp, mostly time out of the market, F4) neither support nor rule out the default. No edge is claimed for it.
5. **Cost line in S11-P03.** State it as "not settled: from about +5 bp to −34 bp per trade, depending on the weighting and on whether unknown dates are kept; −15.4 bp as registered", never as "0.15%" or "free". Under D18 the tail argument (one 10% gap is more than the $15 daily halt) is the reason for the rule, not returns.
6. **Opportunity.** A 21-session blackout with unknown dates blocked keeps 51% of the candidate entries (B10 with unknowns blocked keeps 66%). S11-P03's ranking and the $300 test budget should expect about half the candidates. This is descriptive and needs no test.
7. **The S08-P09 task "Replace ADR-019's interim rule with the verdict (keep, change the window, or exit-before)":** close it with items 1 to 4 once Rowan or Quinn writes the ADR change and I review it. VH-06 is never re-run. A test of the window or of the exit as an *edge* would be a new pre-registration with a fresh trial budget.

## Checks that passed

### Provenance (PROVEN)
- **Prereg hash.** At `b18aba3` and at HEAD, `VH06_PREREG.md` hashes to `7c2716fe10a58f3f2f8addf0cd112206421cc5d63771485f4aaa186ae77ee6d1`, and `VH_COMMON.md` to `ad877f1b…6cb06`. Both match the report.
- **Function pins.** On a `git archive` of `b18aba3`, all 9 function pins match (`reaction_session`, `scheduled_reaction`, `estimated_next`, `expected_after_last`, `_overdue`, `next_release`, `true_acceptance`, `release_times`, `blackout`), and each is defined once.
- **Data pins.** `accept_check.csv` (`aed4109d…`), `sec_events.log` (`7e93859d…6830`) and `SEC_COVERAGE_2026-10-12.md` (`e9a6140a…6e26d366`) all match their pins.
- **The commit and the timing.** The main repo's reflog shows HEAD at `b18aba3` from 21:06:53 to 21:13:04 UTC. The report's run time, 21:12 UTC, falls inside that span.
  - The report was first committed as `51f1c2d`, then rebased onto two cloud commits (`566c7a4`, `111a982`) as `94b8009`.
  - The file is byte-identical in both (SHA-256 `11af2deb73820d4aec07f16ca2fcfa63207acc8f899b8be86e8a5e4e0af713f5`) and is untouched since.
  - The two cloud commits touch only `trello_sync.py`, its tests, and plan, docs and agent files, nothing on the VH-06 path. `velocity/` and `scripts/run_vh06.py` are unchanged from `b18aba3` to HEAD.
- **Clean tree.** INFERRED: this cannot be proven after the fact. The runner's guard refuses a dirty tree, and the report carries no "(with uncommitted changes)" mark.
- **One run.** Exactly one VH-06 verdict file exists in any branch's history.

### The verdict lines follow the bars (PROVEN)
- **B.** The cut, 93.2%, is above both 50% and 25%. The cost, −15.4 bp, is below −10 and above −30, so the verdict is INCONCLUSIVE. The 2× rule does not come into play, because 1× already misses PASS.
- **C.** 85.8%, −23.0 bp: INCONCLUSIVE, by the same rule.
- **Holm.** The correction runs over the registered two secondaries (B10's cost and B's weekly 5%-gap difference). The trial budget of 3 is spent on B, C and B10. The evidence label matches PROTOCOL.md.

### Headline numbers: my code against the report (PROVEN)

| Item | Report | Mine |
|---|---|---|
| Signals, series, stocks, weeks | 746,865; 3,911; 3,910; 402 | the same (first 2019-01-04, last 2026-09-11) |
| Date unknown | 14.4% | 14.36% |
| No CIK; never filed; filers; unchecked | 4 (HIFS, IRLA, NBN, TOWN); 796; 3,100; 0 | the same |
| A: earnings-hit, any gap, mean | 1.46%, 3.54%, 0.62% | 1.456%, 3.54%, 0.616% |
| B: trades, hit, cut, weekly difference, 2× | 490,038; 0.10%; 93.2%; −15.4 (−28.9 to −0.2); −15.3 | 490,038; 0.099%; 93.22%; −15.36 (−28.8 to −0.8); −15.33 |
| C: hit, cut, weekly difference, 2× | 0.21%; 85.8%; −23.0 (−52.7 to +7.4); −21.5 | 0.206%; 85.85%; −22.99 (−52.6 to +7.5); −21.51 |
| B\*: trades, difference | 540,058; −18.1 (−29.1 to −7.6) | 540,058; −18.07 (−29.0 to −7.7) |
| B10: trades, cut, difference, Holm p | 603,142; 51.3%; −4.7 (−11.3 to +1.8); 0.165 | 603,142; 51.30%; −4.73 (−11.4 to +2.0); 0.161 |
| B with unknown dates dropped | 382,792; 91.8%; +5.3 | 382,792; 91.84%; +5.35 |
| 5% gap: A, B, C; B minus A; Holm p | 3.84%, 0.21%, 0.48%; −3.52%; 0.001 | 3.840%, 0.211%, 0.479%; −3.52%; 0.001 |
| C′: pool, difference; fewer sessions; C net of C′ | 376,497; −50.1; −16.8; −6.2 | 376,497; −50.1; −16.8; −6.2 |
| C shortens | 33.5% | 33.47% |
| Estimate error, all / ESTIMATED / OVERDUE | 623,397 m3 p90 16, 41.4% within 1 / 582,164 m2 p90 15 / 41,233 m15 p90 52 | the same |
| Control mean; SPY over the same sessions | 0.62%; 1.33% | 0.616%; 1.329% |

- Point estimates match to the decimal shown.
- Intervals and p-values differ by at most 0.6 bp and 0.004, which is bootstrap noise: my resampling uses a different random number generator.

### Other checks
- **Not findings:**
  - Holds spanning more than 21 XNYS sessions (missing bars): 0.024%.
  - C over bought trades only: 84.8% (7.12% are never bought). This is the registered reading, and it is well above 50%.
  - The SPY line leaves out the last signal week (2026-09-11: SPY's bars end before its hold does). That is 0.3% of signals, and both figures match.
- **No leakage seen.** The checks:
  - publicity cuts on the stored time;
  - the estimate uses only releases public at the signal close;
  - actual reactions, B\*, C′ and the estimate error are outcomes or controls, not decision inputs.
- **Tests.** `pytest -q tests` in this worktree: **935 passed**, 0 failed. `py_compile` is clean on `vh06.py`, `run_vh06.py` and `earnings.py`.
- **Safety.** No secrets in the report, the notes or my scripts. No IBKR or network use. The SEC contact was not read.

verdict: PASS WITH FIXES
