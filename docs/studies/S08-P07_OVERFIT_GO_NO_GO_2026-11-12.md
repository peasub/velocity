# S08-P07: overfitting checks and the Gate D go/no-go report (2026-11-12)

**By:** 📊 Quinn (quant), cloud session, on top of commit `6e737e1`.

**What this file is:** a new report built from the verdict reports of 2026-10-14. It reads no market data and changes
no verdict. The verdict reports are never edited (PROTOCOL.md §3): `VH01`–`VH04_RESULT_VERDICT_2026-10-14.md` (one
run at `0ac2c03`) and `VH06_RESULT_VERDICT_2026-10-14.md` (one run at `b18aba3`), with the readings in
`VH_VERDICT_READING_2026-10-14.md` and `VH06_VERDICT_READING_2026-10-15.md`.

**Gate D is the operator's decision** (PROTOCOL.md §4; ADR-012). This report gives the evidence and the team's
recommendation. It does not pass or fail the gate.

## For the operator, in plain words

- **No rule we tested beat the simple control.** Of 6 main results, 0 passed, 4 were INCONCLUSIVE and 2 FAILed.
  PROVEN: the reports.
- **The best-looking number does not survive the overfitting check.** We tried 13 variants. The best one is a side
  test, and its deflated Sharpe ratio is 0.54; the bar for using a rule is 0.95. PROVEN: arithmetic on the reported
  intervals.
- **At the $300 test's size, costs swamp the return.** A $150 trade costs about 1.1 to 2.4 points more per round trip
  than the studies' $10,000 trade. The simple control earned +0.48% to +0.62% per trade at $10,000. At $150 it would
  lose about 0.5% to 2% per trade. INFERRED: the cost arithmetic is exact, but the mix of stock prices in the signals
  is not known here.
- **VH-05, the study of whether SI2601's picks are better, has not started measuring.** It needs your Mac's price
  database, which has been missing since 2026-11-11.
- **The team recommends NO-GO on Gate D.** Under ADR-012 this keeps the $300 live test (S16) on hold. Paper trading
  work (S17) can go on, because paper tests plumbing, not profit. The decision is yours.
- **Corrected 2026-11-12, after Juno's round-1 review (P2-1, P2-2; the bullets above stay as first written):**
  - $150 is D18's largest trade, so the cost figures above are its cheapest case. Checked at every cent from $5 to
    $150, the extra cost runs from 1.12 to 2.60 points, not 2.4. PROVEN arithmetic; the top end assumes IBKR's $1
    minimum applies under $100 of value, which is UNVERIFIED. At $150 the control would then lose about 0.5% to 2.1%
    per trade (INFERRED).
  - D18 also caps the loss at the stop at $5 after costs. So a stop 3% to 8% away gives a $40 to $90 position on a
    $10 stock, and the round trip costs about 2.2%, or 2.4% to 6.6% if the $1 minimum always applies. PROVEN
    arithmetic on the risk engine's rule; how far away the signals' stops are is not known here. At the test's real
    sizes the expected loss per trade is larger than 0.5% to 2% (INFERRED).

## 1. What was checked

- **Inputs:** the mean weekly net difference and its 95% interval (moving blocks of 4 weeks) for every registered
  comparison on the verdict period, 2019-01-01 onwards. Each number is copied with its file and line into `TRIALS`
  in `scripts/run_overfit_checks.py`. `tests/velocity/test_overfit_checks.py` checks every copy against its line.
- **Methods** (`velocity/studies/overfit.py`, written in-house from the papers, as ADR-004 asks):
  - **Effective Sharpe ratio:** each interval gives a standard error, se = width / (2 × 1.96). The weekly Sharpe ratio
    is then mean / (se × √weeks). With block intervals this is the Sharpe ratio an independent series with the same
    t statistic would have, so the overlap of 20-session holds stays counted.
  - **Probabilistic Sharpe ratio (PSR)** against 0 (Bailey and López de Prado 2012).
  - **Deflated Sharpe ratio (DSR)** (Bailey and López de Prado 2014). It uses N = 13 trials and two choices of V, the
    variance of the trials' Sharpe ratios:
    - **null V:** 1/(weeks − 1), the variance with no skill;
    - **empirical V:** the 11 trials' own spread, which is larger and so stricter.
  - **PBO by CSCV** (Bailey, Borwein, López de Prado and Zhu 2017): built and tested, but not computed (§4).
- **Known-answer tests** (`tests/velocity/test_overfit.py`):
  - the paper's own example gives DSR 0.9004 and SR0 0.1132;
  - the expected maximum of 2 and 3 normal draws matches its closed form;
  - PBO matches values counted by hand on small matrices;
  - 7 hand-made mutants of the module are each caught.
- **Reproduce:** `.venv/bin/python scripts/run_overfit_checks.py` prints every table in §§2, 3 and 5.

## 2. Trial count and budget

Spent on the verdict period (PROVEN: the preregs' budgets and the reports' rows):

| Study | Budget | Spent | Note |
|---|---|---|---|
| VH-01 | 3 | 3 | primary + 2 secondaries |
| VH-02 | 3 | 3 | primary + 2 secondaries |
| VH-03 | 3 | 2 | the SI2601-zone limit was not run (too few finished holds) |
| VH-04 | 2 | 2 | SPY filter + VIX filter |
| VH-06 | 3 | 3 | B, C and B10; the 5%-gap hit rate and the date-unknown share are in the family, not the budget |
| All | 14 | 13 | 14 registered tests in all |

- **The count:** 13 registered return comparisons, plus one registered test that is not about returns (VH-06's 5%-gap
  hit rate, Holm p 0.001). No study went over its budget.
- **Against PRODUCT.md's caps:**
  - broad history allows at most 30 variants, and 13 are used, so 17 are left;
  - SI2601 allows at most 5 confirmatory analyses. VH-05 registers 4, and none has run.
- **Other looks at the same verdict data.** None of these is a trial, and none decides anything. Picking one of them
  later would be selection, so the sensitivity in §3 goes up to N = 30. They are:
  - VH-06's descriptive rows: B* (the actual dates, which cannot be traded), B with date-unknown stocks dropped, and
    the C′ placebo;
  - Juno's results reviews: VH-01 to VH-03 without the 19 crash weeks of 2020; VH-04 on 10 seeds × 2 filters; VH-01
    per trade; and VH-06's reweightings.
- **The design period (2007–2018)** ran the same variants to check the code. After seeing it, two method changes
  were made, both in the stricter direction:
  - the one-share rule, so that losing trades are no longer dropped;
  - blocks of 4 weeks, which widened the intervals.

  No rule's setting changed. INFERRED: no selection effect.

## 3. Deflated Sharpe ratio

| Study | Arm | Role | Weeks | Mean weekly difference | 95% interval | Implied t | PSR vs 0 | DSR, N=13, null V | DSR, N=13, empirical V |
|---|---|---|---|---|---|---|---|---|---|
| VH-01 | UP (close > SMA200) vs all | primary | 402 | 0.13% | -0.14% to 0.39% | 0.96 | 0.831 | 0.229 | 0.061 |
| VH-01 | SMA50 > SMA200 vs all | secondary | 402 | 0.23% | -0.08% to 0.51% | 1.53 | 0.936 | 0.430 | 0.163 |
| VH-01 | 12-1 momentum > 0 vs all | secondary | 402 | 0.25% | -0.03% to 0.51% | 1.81 | 0.965 | 0.543 | 0.243 |
| VH-02 | A: 3xATR trail + 40 sessions vs hold 20 | primary | 398 | 0.04% | -0.39% to 0.59% | 0.16 | 0.563 | 0.061 | 0.010 |
| VH-02 | B: +10% / -5% bracket vs hold | secondary | 398 | -0.71% | -1.40% to 0.00% | -1.99 | 0.024 | 0.000 | 0.000 |
| VH-02 | A with 2xATR vs hold | secondary | 398 | -0.44% | -0.95% to 0.16% | -1.55 | 0.061 | 0.001 | 0.000 |
| VH-03 | limit at close - 1xATR vs next open (ITT) | primary | 402 | -0.44% | -0.97% to 0.07% | -1.66 | 0.049 | 0.000 | 0.000 |
| VH-03 | limit at close - 0.5xATR vs next open | secondary | 402 | -0.24% | -0.57% to 0.08% | -1.45 | 0.074 | 0.001 | 0.000 |
| VH-04 | pause buys while SPY < SMA200 (portfolio) | primary | n/a | n/a (drawdown bar) | n/a | n/a | n/a | n/a | n/a |
| VH-04 | pause buys while VIX >= 25 (portfolio) | secondary | n/a | n/a (drawdown bar) | n/a | n/a | n/a | n/a | n/a |
| VH-06 | B: no buy into a release within 21 sessions | primary | 402 | -15.4 bp | -28.9 bp to -0.2 bp | -2.10 | 0.018 | 0.000 | 0.000 |
| VH-06 | C: sell at the open before the release | primary | 402 | -23.0 bp | -52.7 bp to +7.4 bp | -1.50 | 0.067 | 0.001 | 0.000 |
| VH-06 | B10: blackout of 10 sessions | secondary | 402 | -4.7 bp | -11.3 bp to +1.8 bp | -1.41 | 0.080 | 0.001 | 0.000 |

- **The thresholds:** the empirical V is 0.005418, so SR0 = 0.1254 a week. Under the null, SR0 = 0.0851 a week, which
  is t = 1.70.
- **VH-04 has no Sharpe row.** Its bar is a drawdown cut, which failed. Its return difference was negative
  (CAGR −0.99% against +5.47%), and both of its trials count in N.

Sensitivity of the largest result (VH-01's 12-1 momentum, a secondary) to the number of trials:

| Trials N | E[max z], approximation | E[max z], exact | DSR of the largest, null V |
|---|---|---|---|
| 1 | 0.000 | 0.000 | 0.965 |
| 3 | 0.853 | 0.846 | 0.831 |
| 13 | 1.703 | 1.668 | 0.543 |
| 16 | 1.800 | 1.766 | 0.505 |
| 30 | 2.073 | 2.043 | 0.397 |

The weekly series' skewness and kurtosis were not saved. Across skewness −3 to 3 and raw kurtosis 3 to 30, that DSR
stays between 0.538 and 0.551.

**Reading:**
- **No comparison reaches DSR ≥ 0.95,** the bar for a rule promoted to the strategy (PROTOCOL.md §1). PROVEN: the
  arithmetic on the reported intervals. Every primary is at 0.229 or below.
- **Without any deflation (N = 1), only the 12-1 momentum secondary clears 0.95.** It is a secondary, and the prereg
  never lets a secondary pass on its own. Its Holm-adjusted p is already 0.145. Per trade, VH-01's sign runs the
  other way (Juno's F1). Counting only VH-01's own 3 trials gives 0.83.
- **The conclusion does not depend on N or on the tails.** The 13 trials are correlated, so fewer than 13 are
  independent, and BLdP's N should be smaller. The table shows the answer is the same from N = 3 to N = 30.
- **Limits of the method (INFERRED):**
  - the effective Sharpe ratio is backed out of percentile intervals rounded to 0.01% or 0.1 bp, so t moves by up to
    about ±0.05;
  - a percentile interval need not be symmetric.

  Neither changes any reading above.

## 4. PBO: not computed (UNVERIFIED)

- **What PBO needs:** one value per week for every variant, a matrix of T weeks by N variants.
- **Why it cannot run here.** The verdict runners write only their Markdown summaries (PROVEN:
  `scripts/run_vh_studies.py:402`, `scripts/run_vh06.py:311`). The price stores are not in the cloud, and the Mac's
  `broad.duckdb` has been missing since 2026-11-11 (Nova's S08-P06 note).
- **What it would add to Gate D:** nothing that changes the answer (INFERRED). PBO measures how often the variant that
  looked best in-sample is the overfit one. Here no variant was chosen, because none passed.
- **Next:** `pbo_cscv` is built and tested. The D18 re-report (§5.4) saves the weekly series, so that PBO can be
  computed over the 11 weekly variants there.

## 5. At the D18 test size ($150 a trade; Juno's S11-P08 review, finding 2a)

### 5.1 Costs

| Price | Shares at $150 | Position | Cost at $150 | Cost at $150 if the $1 minimum always applies | Cost at $10,000 | Extra at $150 (points) |
|---|---|---|---|---|---|---|
| $5 | 30 | $150 | 1.53% | 1.53% | 0.40% | 1.12 to 1.12 |
| $10 | 15 | $150 | 1.53% | 1.53% | 0.30% | 1.23 to 1.23 |
| $20 | 7 | $140 | 1.62% | 1.62% | 0.25% | 1.36 to 1.36 |
| $30 | 5 | $150 | 1.52% | 1.52% | 0.24% | 1.29 to 1.29 |
| $50 | 3 | $150 | 1.52% | 1.52% | 0.22% | 1.30 to 1.30 |
| $60 | 2 | $120 | 1.85% | 1.85% | 0.22% | 1.63 to 1.63 |
| $75 | 2 | $150 | 1.52% | 1.52% | 0.22% | 1.30 to 1.30 |
| $80 | 1 | $80 | 2.18% | 2.66% | 0.22% | 1.95 to 2.44 |
| $100 | 1 | $100 | 2.18% | 2.18% | 0.22% | 1.95 to 1.95 |
| $120 | 1 | $120 | 1.85% | 1.85% | 0.22% | 1.63 to 1.63 |
| $150 | 1 | $150 | 1.52% | 1.52% | 0.22% | 1.30 to 1.30 |
| $200 | 1 | $200 (D18 refuses: one share is above $150) | 1.19% | 1.19% | 0.22% | 0.97 to 0.97 |

- **How the costs were computed:** a round trip with no price move, 10 bps slippage a side, sold after FINRA's TAF
  holiday. The code is `velocity.studies.panel.costs_round_trip`, the cost code the verdicts used.
- **What is PROVEN and what is not.** The arithmetic is PROVEN. IBKR's rule when 1% of the value is under $1 is
  UNVERIFIED (S11-P08 review, should-fix 2), so the table shows both readings.
- **The extra cost at $150:** 1.12 to 2.44 points a round trip for prices from $5 to $150.
  - Juno's 1.1 to 1.4 points holds where $150 buys a round number of shares.
  - Whole shares push it up to about 2 points for stocks priced from $60 to $120.

### 5.2 What it means for each result (INFERRED; not computed on data)

- **The control turns negative.** At $10,000 it earned +0.48% (VH-02 and VH-03's sample) and +0.62% (VH-01 and VH-06's
  sample) net per trade. At $150 that becomes about −0.64% to −1.96% and −0.50% to −1.82%. Measured against SPY, it
  already trailed: SPY made 1.11% and 1.33% gross over the same sessions (PROVEN: the reports).
- **Fees alone:** at zero gross profit they use up D18's $50 total halt after about 22 full-size round trips (Juno's
  arithmetic, finding 2a).
- **VH-02, and VH-06's arm C:**
  - both arms trade the same entries with the same share counts, and each makes one round trip;
  - so the extra cost cancels, except for the exit commission on a position that fell under $100;
  - so the verdict words should not change.
- **VH-01, and VH-06's B and B10:** each compares a subset with all signals.
  - The difference moves by the gap between the subset's average extra cost and the average over all signals. That
    gap depends on the mix of stock prices.
  - Its sign is unknown here. It is small unless the subset's prices differ a lot from the rest.
- **VH-03:** the limit arm leaves 52.2% of signals in cash (intention to treat), so it skips their extra cost.
  - That moves its difference by about +0.59 to +1.27 points in its favour, enough to turn −0.44% positive.
  - The gain comes from trading less, not from a better level.
  - The verdict was run once and stays FAIL. A re-report must show each arm's own net per trade beside the
    difference, so that this is never read as an edge.
- **VH-04:** a portfolio of equal slots on a $10,000-scale book does not carry over to $300 with at most 2 positions.
  A test at that size needs its own pre-registration.
- **D18 refuses any entry where one share costs more than $150,** so the tradable signals change. How many signals
  that removes is unknown here.

### 5.3 Why the D18 re-run is not done here

- **No data here.** The cloud has no price stores (PROVEN: no `~/velocity-data`), and the Mac's `broad.duckdb` is
  missing (Nova, S08-P06 note, 2026-11-12).
- **The runners refuse a second verdict run, by design,** and their report names are fixed. A D18 re-report needs its
  own mode and its own report name.

### 5.4 The D18 re-report, specified now, before any $150 number exists

This section is fixed by this file's SHA-256 in the S08-P07 backlog note. Any later change is a dated entry below it.

- **Owner and timing:** Quinn owns it; Kai builds the runner mode. It runs on the Mac once `broad.duckdb` is restored
  or rebuilt, with the vintage stated.
- **Unchanged from the verdict runs:** the signals, the verdict period, the arms, the 4-week blocks, the seeds, and
  the 2× slippage figures.
- **Changed:**
  - notional $150 a trade;
  - two populations: (a) as registered, with at least one share; (b) D18's population, with a next-open price of
    $150 or less;
  - IBKR's rule under $100 read both ways: the 1% cap, and the $1 minimum.
- **Reported per arm:** the absolute mean net per trade, the registered weekly difference with its interval, and the
  2× slippage figures.
- **Also saved:** each variant's weekly series beside the stores (`~/velocity-data/studies/`, never committed), for
  PBO and the DSR moments.
- **Labels:** each report is named "re-report at D18 size". The 2026-10-14 verdict words stand. There are no new
  arms and no retuning; the variants are the same at a different cost, so N stays 13.

#### Dated entries below §5.4

- **2026-11-12, before any $150 number exists (Juno's S08-P07 round 1, P2-2 and P2-3; by 📊 Quinn).** The text
  above is unchanged. This entry adds a sized population, names the primary reading, fixes how §7's cost criterion
  reads, and defines the PBO matrix.
  - **Population (c), sized as D18 sizes.** For each signal the shares are the largest whole number q with both:
    - q × close ≤ $150;
    - q × (close − stop) + the buy's and the stop-out sale's costs ≤ $5. Here stop = close − 3 × ATR(14) at the
      signal close: VH-02 arm A's registered stop, with ATR as the studies compute it (the simple mean of 14 true
      ranges). The costs are `velocity.engine.costs` at the reading's slippage.

    This is how `velocity.risk.engine` (`Risk._size`) sizes POSITION_CAP and PLANNED_LOSS for one position in a fresh
    $300 account, where the total and count limits do not bind. A signal with q = 0 is not traded; the report counts
    these signals and shows their mean net at $10,000 (descriptive). Every arm of a study buys the same q at the next
    open, whatever the gap.
  - **The primary reading:** population (c), with IBKR's $1 minimum always applied, for sizing and returns alike, at
    10 bps slippage. That rule is the worse of the two: it never costs less than the 1% cap. Every other reading
    (populations (a) and (b), and the 1%-cap rule) is sensitivity and carries no verdict weight. The 2× slippage
    figures are reported for every reading.
  - **§7's cost criterion reads on the primary:** the arm proposed for the test has a mean net per trade above 0, and
    the lower bound of its 95% interval (4-week blocks) is above 0, at 10 bps and at 20 bps.
  - **The PBO matrix, one per study, never pooled:**
    - rows: signal weeks, kept only where every column has a value;
    - columns: the control and each registered arm, each as the weekly mean absolute net per trade of the trades
      entered that week:
      - VH-01: all signals, UP, SMA50 > SMA200, and 12-1 momentum;
      - VH-02: hold 20, A, B and A2, on the same entries;
      - VH-03: the next open, 1×ATR and 0.5×ATR, with unfilled signals at 0;
      - VH-06: A, B, C and B10;
    - VH-04 is left out, because its book does not carry over to $300 (§5.2);
    - S = 16 blocks of equal size, the earliest leftover weeks dropped, and the Sharpe-ratio metric (the defaults of
      `pbo_cscv`);
    - computed on the primary reading, and at the registered $10,000 as a reference.

    With 3 or 4 columns, a study's PBO is coarse: the chosen column's rank can take only 3 or 4 values.
  - **N stays 13:** population (c) and the readings re-price the same variants and add none.

## 6. VH-05 and Gate D

- **What VH-05 is:** the only study of the project's premise, that SI2601's picks beat matched non-picked stocks
  with the rules held constant.
- **Its status, PROVEN:**
  - pre-registered (`VH05_PREREG.md`);
  - its code is built and passed Juno's round 3 (2026-11-07);
  - it has not run. The runner and the prices are on the Mac (S08-P06, last task open).
- **When it could first decide, INFERRED:**
  - `VH05_RUNS.csv` holds 7 runs, the last of 2026-10-04, and 5 of them are v2.3 or later (PROVEN: the file);
  - the first look needs 26 matured v2.3+ runs;
  - at one run a week from 2026-09-06, the 26th run is about 2027-02-28 and matures about 20 sessions later, near the
    end of March 2027;
  - that is after Gate D's due date, 2027-01-24, unless the always-valid monitor crosses first.
- **Its power is low** (prereg, Changes): a real +1% per hold edge passes in only 7–13% of paths. So it can find only
  a large edge.
- **What it means for Gate D:**
  - SI2601's value is UNVERIFIED, so it cannot support a GO.
  - The NO-GO above does not depend on VH-05. Even a VH-05 PASS would show stock selection, not that Velocity's entry,
    exit or filter rules beat the control. None of those rules has.
  - A VH-05 PASS, at 1× and at 2× slippage, would be the first pre-registered evidence of an edge. It would be a
    reason to reopen Gate D.

## 7. Go / no-go for Gate D: NO-GO recommended (PROPOSED; the operator decides)

- **Gate D's criterion** (`planning/backlog.json`): "Pre-registered studies beat their controls net of costs, after
  overfitting checks. If not: stop and rethink."
- **The evidence:**
  - **PROVEN** (the reports): 0 of 6 primary verdicts passed. VH-01, VH-02, VH-06 B and VH-06 C are INCONCLUSIVE;
    VH-03 and VH-04 FAILed.
  - **PROVEN** (§3, arithmetic on the reports): the largest DSR is 0.54 at N = 13, and every primary's is 0.23 or
    below. The bar is 0.95.
  - **PROVEN** (the reports): the control trailed SPY in both samples.
  - **INFERRED** (§5): at $150 a trade the control loses about 0.5% to 2% per trade on costs.
  - **UNVERIFIED:** PBO, VH-05, and the D18 re-run on data.
- **What a NO-GO does:**
  - It is recorded on GATE-D as BLOCKED, with the operator's verdict (`docs/TEAM.md`, "Gates").
  - The $300 live test (S16) does not start, because ADR-012 rule 2a needs Gate D passed.
  - Paper trading (S17) goes on: it tests plumbing, not profit (D4).
  - "No trade" is a valid answer.
- **"Stop and rethink": the team proposes (PROPOSED):**
  1. run VH-05 once the Mac's prices are back;
  2. run the D18 re-report in §5.4;
  3. give any new rule idea a new pre-registration on the broad universe, within the 17 variants left of 30.
- **What would change the verdict to GO:** a pre-registered primary that meets all of these:
  - mean > 0 and lower bound > 0, at 1× and at 2× slippage;
  - DSR ≥ 0.95 at the trial count of the day;
  - PBO ≤ 0.2;
  - a positive absolute net per trade at the test's $150 size.

  A VH-05 PASS would also be enough to reopen the question.

None of this shows that Velocity makes or loses money as built. It shows that no rule tested so far adds value over
buying at the next open and holding, and that this simple control trailed SPY.

## 8. ADR-004 housekeeping (PROPOSED, for Juno)

- **The deflated and probabilistic Sharpe ratios and PBO are now built** (`velocity/studies/overfit.py`; ADR-004's
  "Not built yet" item).
- **Two bootstraps and two Holm helpers remain.** A registered study keeps its own methods. New studies use:
  - `velocity.studies.stats` (`week_bootstrap` with blocks, or `ewc_test`);
  - the `resources` `holm`.

  `scripts/run_vh_studies.py`'s `holm` stays only for VH-01 to VH-04's record.

## Caveats on every number above (from the verdict reports)

- **Survivorship:** current listings only (S05-P08).
- **Price returns only:** no dividends.
- **Split basis:** the $5 floor and the per-share commission read split-adjusted prices, not the prices traded that
  day (ADR-001).
- **Volume:** the $5M floor reads IBKR's volume, which on one month's 48-stock sample was 1.04 to 2.69 times below
  the consolidated tape (S08-P10).

The full wording is in each verdict report's caveat line.

## Changes

- **2026-11-12, after Juno's round-1 review (`docs/reviews/S08-P07_REVIEW_2026-11-12.md`, PASS WITH FIXES; by 📊
  Quinn).** The text above stays as first written and hashed (SHA-256 `5d527ea1…24be`, in the first S08-P07 note).
  Where it is wrong or incomplete, this entry corrects it, and the new hash is in a new S08-P07 note.
  `scripts/run_overfit_checks.py` now prints the corrected figures.
  - **P2-1, the cost range (§5.1, §5.2, the plain words).** "1.12 to 2.44 points for prices from $5 to $150" held
    only at the 12 grid prices. Scanned at every cent:
    - the extra cost runs from 1.12 points (at $5.00) to 2.60 (at $75.01: one share, under the $1-floor reading);
    - under the 1%-cap reading it is at most 1.96 (at $75.58);
    - PROVEN arithmetic, pinned in `tests/velocity/test_overfit_checks.py`.

    So, INFERRED: the control at $150 becomes about −0.64% to −2.12% (VH-02 and VH-03's sample) and −0.50% to −1.98%
    (VH-01 and VH-06's sample), and VH-03's mechanical shift is +0.59 to +1.36 points, not +1.27.
  - **P2-2, D18 sizes by the planned loss (§5).** "$150 a trade" is D18's cap and its cheapest case, not its usual
    trade. D18 caps the loss at the stop, after costs, at $5 (`velocity/risk/ceiling.py`), so a wider stop buys fewer
    shares. The risk engine's rule (`Risk._size`), in whole shares:

    | Price | Stop distance | Shares (1%-cap) | Position | Round trip | Extra vs $10,000 | Shares ($1 floor) | Position | Round trip | Extra vs $10,000 |
    |---|---|---|---|---|---|---|---|---|---|
    | $10 | 1.8% | 14 | $140 | 1.62% | 1.32 | 14 | $140 | 1.62% | 1.32 |
    | $10 | 3.0% | 9 | $90 | 2.18% | 1.87 | 9 | $90 | 2.39% | 2.09 |
    | $10 | 5.0% | 7 | $70 | 2.18% | 1.87 | 5 | $50 | 4.11% | 3.81 |
    | $10 | 8.0% | 4 | $40 | 2.18% | 1.87 | 3 | $30 | 6.64% | 6.34 |
    | $10 | 12.0% | 3 | $30 | 2.18% | 1.87 | 2 | $20 | 9.71% | 9.40 |
    | $40 | 3.0% | 2 | $80 | 2.18% | 1.95 | 2 | $80 | 2.66% | 2.44 |
    | $40 | 5.0% | 1 | $40 | 2.18% | 1.95 | 1 | $40 | 5.07% | 4.84 |
    | $40 | 8.0% | 1 | $40 | 2.18% | 1.95 | 0 (no trade) | n/a | n/a | n/a |
    | $40 | 12.0% | 0 (no trade) | n/a | n/a | n/a | 0 (no trade) | n/a | n/a | n/a |

    - **PROVEN:** the arithmetic, through `velocity.engine.costs`.
    - **Juno's figures:** her $96, $69 and $49 at 3%, 5% and 8% on a $10 stock were continuous approximations. Whole
      shares give $90, $70 and $40.
    - **UNVERIFIED:** how far away the signals' stops are. 3×ATR(14) was not saved per signal. A 3×ATR stop is
      commonly several percent of the price and can pass 10% (general knowledge, not measured here).
    - **So:** at the test's real sizes, the round trip costs about 2.2% under the 1%-cap reading and up to about 10%
      under the $1-floor reading. The expected loss per trade is larger than §5.2 says (INFERRED). The dated entry
      below §5.4 adds this population and makes it the primary reading.
  - **P2-3:** the dated entry below §5.4 names §5.4's primary reading, fixes §7's reading and defines the PBO matrix.
  - **§7, the GO criterion's reading.** "A positive absolute net per trade at the test's $150 size" reads on §5.4's
    primary reading: D18-sized, the $1-floor rule, 10 bps. It means a mean net per trade above 0, and the lower bound
    of its 95% interval above 0, at 10 bps and at 20 bps.
  - **P3-1, rounding (§3).** Over every rounding of the printed mean and interval ends, t moves by up to about ±0.07,
    not ±0.05. For the largest result, VH-01's 12-1 momentum, t runs from 1.75 to 1.89 and its DSR at N = 13 from
    0.516 to 0.571. No reading changes.
  - **P3-2, Juno's F1 (§3).** F1 measured the per-trade sign for VH-01's primary (UP), not for the 12-1 momentum
    secondary. The sentence should read: "Per trade, VH-01's primary runs the other way."
  - **P3-6, the 7 mutants (§1):** they are listed in the docstring of `tests/velocity/test_overfit.py`. Juno's own 17
    are in her review.
  - **P3-7, the budget table's "All" row (§2).** Its two 14s are different counts: the budgets add to 14, and the 14
    registered tests are 13 return comparisons plus 1 hit-rate test. The script now prints "13 return comparisons + 1
    hit-rate test".
  - **The Gate D note (Juno's P3-5):** the question on GATE-D is restated with evidence labels in a new note.
