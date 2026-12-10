# Diff check: S13-P07 F2 design, Rowan's `7a69bbf` (R2-1 to R2-4, O-1) and the constant 2 (O-6)

- **Reviewer:** Juno (velocity-reviewer), 2026-12-10, cloud cycle, Opus at xhigh. This is a diff check against my round 2, not a new round. No IBKR connection, no orders, no Trello writes, no secrets, no V1. I changed no design, ADR or code text.
- **Under review:** `7a69bbf` on `main` (docs only, PROVEN: `git diff --stat 7a69bbf^ 7a69bbf -- velocity/ tests/ resources/` is empty): `docs/designs/S13-P07_F2_F3_DESIGN_2026-12-09.md` (SPR-0 to SPR-3, the record, §2.3, §2.4, §2.6 tests 3, 8, 12 and 13, §4 A1, §4.1, §6), ADR-020 (`docs/DECISIONS.md:685-752`), ARCHITECTURE §3.2's P2-2 line, and the S13-P08 contract task in `planning/backlog.json`. Nova's `5af4531` is checked where R2-1 (c) depends on it.
- **Measured against:** my round 2 (`docs/reviews/S13-P07_JUNO_ROUND2_2026-12-10.md`) and Remy's O-1 sign-off (`docs/reviews/S13-P07_REMY_O1_SIGNOFF_2026-12-10.md`).
- **Baseline:** `pytest tests/velocity/test_s13_p07_*.py tests/velocity/test_risk_s12p07.py` gives **443 passed, 1 xfailed** (the strict xfail P2-2 pins); `trello_sync.py --check` OK (PROVEN, `.venv`, Python 3.12).
- **Method.** I wrote fresh scripts and did not reuse round 2's. They are in the session scratchpad:
  - `t12_decimal.py`: test 12, from first principles in Decimal; no `velocity` import;
  - `chl_cost_recheck.py`: R2-2's cost and Remy's bind rates, under round 1's model and Remy's variant (ii), 3 seeds each;
  - `chl_k_sensitivity.py`: the same at 20,000 trials, and the lower bound against the constant k;
  - `r23_check.py`: R2-3's pins through the real `costs.cost`;
  - `t8_restate.py` and `t2_staircase.py`: test 8's restatement and test 2's claim.

## Verdict: PASS WITH FIXES. No P0, P1 or P2. Kai may build F2 now

- Every round 2 item and O-1 is applied as asked. R2-2's numbers and test 12's values reproduce independently.
- **O-6: `SPREAD_LOWER_BOUND_SE = 2` is method, not a knob**, under three conditions (below). The knob budget stays at 24 of 25. There is no operator question.
- **The three P3s (D-1 to D-3) block nothing.**
  - D-1 and D-2 are test details Kai builds to this text.
  - D-3 is text for Nova. Nova checks it against this file; no further Juno round is needed.
- **ADR-020 has no open must-fix.** It may be marked "reviewed by Juno (round 2 and the F2 diff check, 2026-12-10)". It involves no operator-reserved subject, so the team may accept it. I recommend accepting it at F2's merge, so that its code facts are true when it is accepted.

## The checks

| Item | Status | Evidence |
|---|---|---|
| **R2-1 (a)** `confirm` reads the closes and industries afresh for each call | **Applied.** Design §2.3 `:114-120` gives the build spec. Review keeps its per-session cache (`:120`), as round 2 scoped it. | Text against round 2 R2-1 (a) |
| **R2-1 (b)** the docstring and §3.1 text | **Applied word for word**, twice (§2.3 `:113`, §2.6 docs list `:209`). `_begin`'s docstring was added to the list. | Exact string match (PROVEN) |
| **R2-1 (c)** the false sentence and the two replacements | **Applied.** "the spread is read again; the other decision inputs are not" now stands only in §6's history (`:375`, `:403`) and in §2.3's instruction not to write it (`:118`). ADR-020 item 5 (`DECISIONS.md:704`) and SPR-0 (`:52`) carry Nova's replacements from `5af4531`, now recorded in the ADR's change line (`:746`). | `git show 5af4531` word diff; exact string match |
| **R2-1 (d)** test 13 | **Applied.** It uses my probe's setup and numbers: 75 at review, 65 at both CONFIRMs on $13,000, 75 for both without a restatement, and the mutant. With 21 flat sessions SPR cannot bind on AAA: the floor's half is 2.5 bps at $20, and `d` = 2.5%. | Round 2's `o3_probe.py` table |
| **R2-2** the cost figure | **Applied word for word** in ADR-020 `:716`, design SPR-1 `:59` and A1 `:338`. **Recomputed independently** (table below). | Exact string match; `chl_cost_recheck.py`, `chl_k_sensitivity.py` |
| **R2-3** test 3's region | **Applied:** the rule, the reach and the four pins (`:157-161`). **Recomputed to the cent** with `costs.cost`: 6.09 → 8.19, 10.26 → 10.51, 10.25 and 10.78 unchanged. This holds only outside FINRA's fee holiday: **D-1**. | `r23_check.py` |
| **R2-4** `entry_price` and `stop` | **Applied.** They are in the record (`:88`); SPR-2 uses `_size`'s own price and stop (`:70`); test 8 pins the equality at review, at both CONFIRMs and with a DEV trailing guard (`:188`). | — |
| **O-1** against Remy's sign-off | **Applied point by point.** SPR-1 uses `lower`, SPR-2 uses the point estimate, and the record says so (`used`). There is a noisy-bar test (12), and the auction-print caveat is in A1, SPR-1 and the ADR's Evidence. Sage's and S17's items are routed in §2.7, and Remy's fallback is recorded. Rowan's SPR-0 `:47` is more exact than the sign-off: on S2's staircase `se > 0`, but the mean is negative, so both forms sit at the floor. | `t2_staircase.py`: mean −0.0000534, se 0.0000024, mean − 2se < 0 (PROVEN) |
| `lower ≤ estimate` always (SPR-0 `:45`) | **True.** It holds because `k ≥ 0` and `se ≥ 0`, and the ceiling and the floor are both monotone. | Algebra |
| The P2-2 contract (ARCHITECTURE §3.2; the S13-P08 task) | **Matches** my F3 review round 1, P2-2 item 1. It names the strict xfail test and says what happens to it if the executor does the sizing. | — |

### R2-2 recomputed (PROVEN under round 1's model: a random walk, 390 prints a day at mid ± s/2, 21 sessions, true spread 0.05%, extra slippage over the 10 bps knob where SPR-1 binds)

| Daily σ | Run | Binds | median | p95 | Text |
|---|---|---|---|---|---|
| 2% | 3 seeds × 4,000 | 48.2-48.6% | 33.0-34.5 bps | 65.0-65.8 bps | 33 and 65 |
| 2% | 20,000 | 48.6% | 33.5 | 65.0 | |
| 4% | 3 seeds × 4,000 | 49.2-49.9% | 74.5-77.5 | 139.0-140.6 | 76 and 142 |
| 4% | 20,000 | 49.6% | 75.5 | 139.0 | |

- The text's figures reproduce. The p95 at σ 4% comes out at 139-141 against 142, about 2%, which is within the noise of one 4,000-trial run. No text change is needed.
- My round 2's p99 at σ 4% (170) comes out at 162-165 here. That figure is in no design or ADR text, so nothing changes.
- **Remy's numbers reproduce too** (variant (ii), 25% of the variance overnight, 3 seeds):

  | True spread | Lower bound binds, σ 2% / σ 4% | Remy | Point estimate binds, σ 2% / σ 4% | Remy |
  |---|---|---|---|---|
  | 0.05% | 2.4-2.7% / 2.5-2.9% | 2.1% / 2.6% | 48.0-51.5% (both σ) | 47.9% / 49.1% |
  | 1% | 9.2-10.4% / 3.9-4.2% | 9.9% / 3.9% | 75.5-76.9% / 57.3-59.8% | 75% / 59% |

  ADR-020's "2.1-2.6%" sits within the noise of my 2.4-2.9%, and "about 2-3% of entries" holds.

### Test 12 recomputed (PROVEN, `t12_decimal.py`, Decimal at precision 28)

| Value | Mine | Design `:199-201` |
|---|---|---|
| `mean_product` | 0.000496269783642694… | 0.000496269… ✓ |
| `se` (n − 1, / √20) | 0.0000899908410182… | 0.0000899908… ✓ |
| `raw` → `estimate` | 0.0445542268990… → **0.0446** | ✓ |
| `lower_raw` → `lower` | 0.0355689809584… → **0.0356** | ✓ |
| `half_spread_bps` (lower), and the point estimate's half | **178.0**; 223.0 | ✓ |
| LIMIT 100, STP 95: `d` 0.05 | no `SPREAD_WIDE` (0.0446 < 0.05); the stop's sale at **178 bps** | ✓ |
| LIMIT 100, STP 96: `d` 0.04 | `SPREAD_WIDE` (0.0446 > 0.04 > 0.0356): **vetoed** | ✓ |

- **The swap mutant fails both cases.**
  - With STP 95 it prices the stop's sale at 223 bps, not 178.
  - With STP 96 it compares 0.0356 < 0.04, so it does not veto.
- **An n-denominator `se` mutant gives `lower` 0.0359 (179.5 bps).** The test's pinned `se` and its 178.0 catch it.
- The tick floor (0.0000990 at close 101) never binds.

## O-6: the constant 2 is method, not a knob (classification INFERRED from PROVEN facts)

1. **It was not tuned (PROVEN by the record).**
   - I named `mean − 2·se` in round 1 (P2-1 fix 4) as a standard two-standard-error one-sided bound, before any result for it existed.
   - Remy ran only k = 2 ("not tuned", his note).
   - No backtest P&L, fill or real-name count selected it.
2. **It behaves as its nominal level under the model (PROVEN in simulation; UNVERIFIED on real bars).**
   - P(mean − 2·se > true s²/4) was 1.6-2.9% across the 24 cells, against a nominal 2.3%.
   - Adjacent products overlap (they share η), but their lag-1 autocorrelation is about −0.05, so the iid standard error is adequate.
   - "About 97.7%" is therefore a fair label, but a nominal one (normal approximation).
3. **The decision-rights envelope.** For every k ≥ 0, the stop's priced slippage lies between two forms that are already classified:
   - k = 0, the point estimate: round 1's design, which I confirmed as an engineering choice inside requirements §8;
   - k → ∞: the knob, or half the tick floor in R2-3's region; never less than today's built rule, the knob alone.
   - SPR-2 and SPR-3 do not use k.
   - So no value of the constant moves a money limit or the stop, or loosens the planned loss below today's reviewed rule.
   - That is why it is not "a risk number for real money" in §8's sense. ADR-018 applies that phrase to an ATR multiplier, which sets the stop's own distance.
4. **The precedent is my round 1 ruling on A4.** The estimator, its rounding, the tick floor and the window are method; so are `GAP_DAYS` and `entry.py`'s "fixed by the studies … changing one is a new rule".
5. **But it is a strong dial (PROVEN, `chl_k_sensitivity.py`, variant (ii)).** On a true 0.05-0.2% spread:

   | k | 0 | 1 | 1.645 | 2 | 3 |
   |---|---|---|---|---|---|
   | Lower bound binds | 48-50% | 16-17% | 5% | 2.4-2.5% | 0.1-0.2% |

   That is far more leverage than the window has (21 → 252 sessions moves the point estimate's 48% only to 43-50%). So "method" holds only under these conditions; break any one and it is a knob, and Remy's fallback (a) applies, not the 25th slot:
   - **(i)** It is a code constant in `velocity/risk/spread.py` only: never in `knobs.toml`, a mode file or the settings. Test 4 pins `== 2`.
   - **(ii)** It is never chosen or changed from outcomes: backtest or paper P&L, fills, or SPR's shrink and veto counts. A change is a dated ADR-020 change with its evidence (for example S17's quote calibration) and my review, with a new classification. Choosing it to hit a bind or shrink rate, or a grid over k, makes it a fitted parameter, and a trial against the budget.
   - **(iii)** Every `spread` check records `lower_bound_se`, which the design's record already specifies.

## Findings (all P3)

### D-1 (P3). Test 3's pinned totals hold only outside FINRA's fee holiday

- **Where:** design §2.6 test 3 (`:160`).
- **Scenario:** Kai dates the new test's sessions in the fee holiday (2026-10-01 to 2026-12-31, `costs.TAF_HOLIDAY`), say this month. Every pinned total is then $0.17 lower: 5.92 → 8.02, 10.09 → 10.34, 10.08 and 10.62. The deltas are unchanged. The test fails for a reason that has nothing to do with SPR.
- **Evidence:** PROVEN. `r23_check.py` through `costs.cost` gives exactly the design's totals at 2027-01-04 and these lower ones at 2026-12-09. The FINRA trading activity fee is 1,000 × $0.000166.
- **My error:** round 2's R2-3 table omitted the date.
- **Fix:** test 3 states a session date outside the holiday, as `test_risk_engine.py:41` does ("outside the FINRA TAF fee holiday"). Or it pins the per-share slippage (0.0009 → 0.0030) and the deltas (+2.10, +0.25, 0, 0). Kai applies it at build.

### D-2 (P3). Under O-1, one restated bar cannot make test 8's "smaller restatement" shrink from test 1's history

- **Where:** design §2.6 test 8 (`:186`): "(or a smaller restatement shrinks it)".
- **Evidence:** PROVEN, `t8_restate.py`. It searched every window bar against 7 ranges and 3 close positions.
  - From a base where `se = 0` (flat bars, or test 1's constant range), no single restated bar raises `lower`.
  - A wider outlier bar lowers it: it raises `se` faster than the mean. For example, 2 bars restated wider take test 1's 2.00% to 1.55%.
  - From test 12's noisy base, one bar can raise it: bar 2 restated to high 103, low 97, close 97 gives `lower` 0.0378, or 189 bps, against 178. The point estimate becomes 0.0464 (rounded up), still under `d` 0.05 for STP 95. So the CONFIRM shrinks wherever the planned-loss limit binds.
  - Several restated bars also raise it (5 of 21: 2.13%).
- **No safety effect.** A lower `lower` at CONFIRM can only cost less, and `_terms` never enlarges past the approval (PROVEN in round 2). SPR-2 still sees the larger mean.
- **Fix:** test 8's shrink case uses test 12's fixture, restating bar 2 as above, or restates several bars. It may not use a single bar over test 1's history.
- **Also say so in SPR-0:** one wide outlier session lowers SPR-1's bound, while SPR-2's point estimate rises.

### D-3 (P3). Text after this check: the ADR, the design and the backlog still say "for Juno to classify"

- **Where:**
  - ADR-020: item 1 (`:699`), item 6 (`:707`), its Consequences (`:717`) and its status (`:731`);
  - the design: the header (`:3`), §1 (`:13`, `:16`), SPR-0 (`:45-46`), SPR-1 (`:65`), §2.4 (`:127-129`) and §4.1 O-1 and O-6;
  - the backlog: S13-P07 task 10 still reads "Rowan designs the rule…". Its acceptance has F3's line but no F2 line (design §5's text is not applied yet), and N-1's task (design §3.6) is not yet in the backlog.
- **Fix:**
  - Nova (or Rowan) adds a dated change line to ADR-020 and the design's §6: O-1 was checked by Juno, the 2 is method under conditions (i) to (iii) of this file, and ADR-020 is reviewed with no open must-fix.
  - Nova or Piper applies §5's task 10 and F2 acceptance text before Kai claims the F2 build. Atlas adds the N-1 task.
  - Nova checks the replacements against this file. No Juno round is needed.

## Before the F2 build

1. Kai builds F2 to S1-S14, round 2's "Before the builds" item 3, tests 12 and 13, and D-1 and D-2 above. R2-1 is built in the same change.
2. The F2 code review checks those, plus conditions (i) and (iii) of O-6 in the code.
