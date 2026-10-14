# VH-01 to VH-04: verdict results review (Juno, 2026-10-14)

Reviewer: Juno (velocity-reviewer), on `wip/S08-P02r` from `origin/main` at `9f726d3`. Read-only DuckDB on
`~/velocity-data`; no IBKR; nothing written to or re-run into `docs/studies`. The independent recomputation ran in the
session scratchpad (outside the repo), with my own SQL, series split, features, week ends, costs, trade paths,
bootstrap and portfolio. It imports nothing from `velocity.studies` or the runner; it reuses only
`velocity.data.volume.lot_factors` (reviewed in S08-P10) for the volume unit.

Scope: the four verdict reports committed unedited in `6511937` (run at `0ac2c03`, 2026-10-14 20:33 UTC), the four
pre-registrations and `VH_COMMON.md`, `scripts/run_vh_studies.py` and `velocity/studies/{vh,panel,paths,stats}.py`, and
the plain-English readings in `planning/backlog.json` (S08-P02 to P05), the dashboard's session note,
`SESSION_HANDOFF.md` and `PROJECT_STATE.json`.

**Summary.** The run's provenance holds; every verdict line follows its prereg; every headline number reproduces
from my own code. The four verdicts stand: VH-01 INCONCLUSIVE, VH-02 INCONCLUSIVE, VH-03 FAIL, VH-04 FAIL (VIX FAIL).
No P0 or P1 finding. The fixes are to how the results are read: the plain-English notes say "per trade" for a
per-week figure (for VH-01 the per-trade sign is the opposite), state two FAILs as proven harm, quote one random
portfolio path as exact, and leave out that 19 weeks of the 2020 crash drive the point estimates.

## Findings (ranked)

### P2 (research validity)

- **F1. The plain-English notes overstate or mislabel the results** (`planning/backlog.json`, the 2026-10-14 Quinn
  notes on S08-P02 to P05; the dashboard session note). PROVEN (my recomputation and the reports).
  - **"Per trade" is the wrong unit.** Every registered metric is the mean, over signal weeks, of a within-week
    difference. For VH-01 the per-trade (pooled) comparison has the opposite sign: UP signals netted 0.483% per trade
    and all signals 0.616% (not-UP 0.792%), so UP was 0.13 pp *worse* per trade, while the registered week-averaged
    difference is +0.13 pp. The two differ because UP signals are scarce in the weeks where everything rebounded
    (2020-03 to 2020-06, mid-2022). The note "did 0.13% better per trade than buying every signal" should read "0.13%
    better per signal week, on average, within the same week". The VH-02 and VH-03 notes have the same "per trade".
  - **Two FAIL notes claim proven harm.** VH-03 "did worse than buying at the next open (-0.44% per trade)": the
    interval is -0.97% to +0.07% (p 0.10), so the level failed its bar (no gain; point estimate negative), not proven
    worse. VH-04 "made things worse ... yearly return -1.0% vs +5.5%": the return difference's interval is -17.0% to
    +3.3%. The FAIL labels are right; the wording should say "failed its bar: no gain shown, point estimate negative".
    The INCONCLUSIVE notes are right to say "no proven edge".
  - **Missing context for the operator:** none of these is measured against the market. The control itself (UP
    signals, buy at the next open, hold 20) netted 0.48% per 20-session trade while SPY gained 1.11% (gross, price
    only) over the same sessions (VH-02/03 control lines; reproduced: 0.483% and 1.113%). "None beat the simple
    baseline" must not be read as "the baseline works".
  - Fix: a new dated note on each of S08-P02 to P05 (never an edit of the old one) and a corrected dashboard line; the
    reports stay as written.

- **F2. VH-04's numbers are one random 20-stock path; the FAIL is robust, the magnitudes are not**
  (`scripts/run_vh_studies.py`:249, one seed per entry day; prereg: "filled in a fixed random order (seeded per
  week)"). PROVEN (my code, 10 shuffle seeds per arm, same bars, same rules, float costs).
  - Unfiltered CAGR ranged 6.3% to 14.2% (median 9.5%) and worst drawdown -31.3% to -38.6%; SPY-filtered CAGR -0.5%
    to 7.6% (median 2.4%), drawdown -33.7% to -50.7%; VIX-filtered CAGR -2.6% to 8.4%, drawdown -31.3% to -57.2%. The
    spread between seeds (about 8 CAGR points) is larger than the bars it is judged against (1 and 3 points).
  - The FAIL held on all 10 seeds for both filters (the drawdown cut was under 10% every time). The SPY filter's
    CAGR was lower on 10 of 10 seeds and its drawdown deeper on 8 of 10.
  - My seed 0 uses the runner's seed scheme and comes close to the report (-0.45% / -50.7% filtered, 6.30% / -38.6%
    unfiltered, against -0.99% / -52.8% and 5.47% / -40.0%): the report is a faithful single draw, at the pessimistic
    end for the filtered arm.
  - Fix: the notes quote the report's numbers as "one simulated portfolio"; any later portfolio study pre-registers
    the median over many seeds (or an all-signals equal-weight book) before it runs.

- **F3. The 2020 crash weeks drive the VH-01 to VH-03 point estimates; for VH-02 they decide the sign.** PROVEN (my
  code; post hoc and descriptive, verdicts unchanged).
  - 19 signal weeks from 2020-02-15 to 2020-06-30 (of 402): VH-01 +1.26% a week, VH-02 A +4.84%, VH-03 -5.26%.
  - The other 383 weeks (379 for VH-02): VH-01 +0.08% (4-week blocks: -0.15% to +0.30%), VH-02 A **-0.20%** (-0.54% to
    +0.15%), VH-03 -0.21% (-0.64% to +0.27%).
  - So the trailing stop's +0.04% is its crash protection in 2020; in the other weeks it trailed the 20-session hold.
    The VH-02 note "did about the same as simply holding" should say so. S11-P03 should treat the stop as a risk
    control, not as a return edge (section 6).

### P3 (hygiene)

- **F4. VH-01's SI2601 line counts the window's end as "not eligible"** (`scripts/run_vh_studies.py`:170-185). PROVEN.
  The 63 picks run from 2026-08-26 to 2026-10-04. The last verdict signal week is 2026-09-11, because later holds had
  not finished. So the 27 picks of 2026-09-20, 09-27 and 10-04 could not match a signal row. Only 2 of the 29
  "not eligible" picks fell inside the signal window. The 6-of-34 count reproduces. But across all 63 picks, 20 (32%)
  closed above their 200-session SMA on the signal session; 14 of the 27 late picks did (my code; eligibility not
  checked for the late picks). The note "Only 6 of 34 SI2601 picks were in an uptrend" understates it. Fix: a dated
  note with the full count. The report stays as written.
- **F5. Holm ran over 2 secondaries, not the stated trial budget of 3** (`run_vh_studies.py`:164, 202; preregs
  "Holm; trial budget 3 in total"). PROVEN by arithmetic: with the primary in the family, the smallest adjusted p is
  0.153 (VH-02 B), 0.202 (VH-03 0.5xATR) and about 0.22 (VH-01 momentum). Nothing changes. Say which family is meant
  before the next study.
- **F6. VH-03 charges slippage on a limit filled at its level** (`velocity/studies/vh.py`:117-123), the conservative
  direction for the level arm. PROVEN: with no entry slippage on any fill the primary is -0.40% a week, still FAIL.
- **F7. The portfolio's filter fails open:** `allow.get(s["session"], True)` (`run_vh_studies.py`:240) buys when SPY
  has no bar on the signal session. It had no effect here: all 402 signal sessions have a SPY bar and a VIX close
  (PROVEN). Any reuse of this logic in the Orchestrator must fail closed.
- **F8. Small report gaps** (PROVEN): VH-04 does not print its 2x-slippage arms or its seed scheme (needed only for
  PASS, so no verdict changes); "3,911 stocks" counts series (3,910 contracts, one split at a gap longer than 31 days).

## 1. Provenance (PROVEN)

- **Commit and tree:** `6511937`'s parent is `0ac2c03` (2026-10-14 20:31 UTC), and the reports say 20:33 UTC. Between
  `0ac2c03` and `origin/main`, `docs/studies`, the runner, `velocity/studies`, `velocity/engine` and `velocity/data`
  changed only by the four added reports. No report carries "(with uncommitted changes)".
- **Hashes:** the reports' prereg hashes match the files at `0ac2c03` and now, and the backlog's registration notes:
  VH01 `741b3316…`, VH02 `a634809d…`, VH03 `32b40648…`, VH04 `1f8eea8c…`. VH_COMMON `ad877f1b…` matches the file at
  `0ac2c03` and now. Its last change was `581e189` (16:17 UTC), before the run, and each entry names the previous hash.
- **Stores and vintage:** `broad.duckdb` and `bars.duckdb` were last modified 2026-10-14 05:24 UTC, before the run, so
  my read sees the run's data. Vintage 2026-10-14 01:00 UTC. Broad bars end 2026-10-12 / 10-13 (5,466 of 5,476 ids);
  SPY ends 2026-10-09.
- **VIX:** `~/velocity-data/vix/` holds one file, `VIX_History_20261014T152839Z.csv`, SHA-256 `75d688f9e8233d34bdd2…`,
  matching the reports' prefix.
- **One run:** the only verdict files on this machine are the four in the main checkout and this worktree, with
  identical hashes. The run log in the session scratchpad shows one run (exit 0).

## 2. Verdict lines against the preregs (PROVEN by reading the code and the numbers)

- **VH-01:** +0.13%, lower bound -0.14% ≤ 0, not ≤ 0 overall and not wholly below 0 → INCONCLUSIVE. ✓
- **VH-02:** +0.04%, lower bound -0.39% → not PASS; FAIL needs a metric ≤ 0 → INCONCLUSIVE. ✓ The tail condition
  (needed only for PASS) uses the 418,286 paired entries: A's 5th percentile -16.15%, against the hold's -19.22%,
  so it would not have blocked a PASS. ✓
- **VH-03:** -0.44% ≤ 0 → FAIL. ✓ The 2x line (-0.34%, -0.86% to +0.17%) is less negative. That is expected under
  intention to treat: unfilled signals pay no costs. It is ≤ 0 too, so the FAIL also holds at 2x.
- **VH-04 (primary):** cut = 1 - (-52.80 / -40.04) = -31.9% < 10% → FAIL, and the cost of 6.46 points is over 3 → FAIL
  on both bars. The code handles a negative cut correctly: `judge` (`run_vh_studies.py`:298-307) takes "under 10%"
  as any value below 0.10. ✓
- **VH-04 (VIX < 25):** cut -16.5%, cost 4.97 points → FAIL. ✓
- **Holm:** the adjusted values in the reports reproduce (VH-01 0.145 / 0.145; VH-02 0.102 / 0.132; VH-03 unchanged
  with one secondary), but the family is 2, not 3 (F5). No conclusion changes.
- **Evidence labels:** each verdict line carries "PROVEN on this universe from 2019-01-01, out of sample; INFERRED
  beyond it". ✓

## 3. Independent recomputation (verdict period, scratch only)

The universe reproduces exactly (PROVEN): 746,865 signals, 425,379 UP, 3,911 series, 402 weeks (2019-01-04 to
2026-09-11). My intervals use my own 4-week moving-block bootstrap with a different random generator, so they match to
about ±0.02 pp.

| Headline | Report | Mine |
|---|---|---|
| VH-01 UP − all (2x) | 0.13%, -0.14..0.39, p 0.344 (0.13%) | 0.132%, -0.13..0.39, p 0.32 (0.132%) |
| VH-01 SMA50>SMA200 / 12-1 mom | 0.23% / 0.25% | 0.227% / 0.253% |
| VH-02 A − hold (2x) | 0.04%, -0.39..0.59 (0.04%) | 0.044%, -0.41..0.60 (0.044%) |
| VH-02 B / A2 | -0.71% / -0.44% | -0.708% / -0.436% |
| VH-02 worst 5%, A / hold, paired n | -16.15% / -19.22%, 418,286 | -16.15% / -19.22%, 418,286 |
| VH-02 sessions held A / B / A2; bp per session | 22.0 / 13.2 / 13.6; 2.0 / 0.2 / 0.2 / hold 2.7 | 21.96 / 13.15 / 13.60; 1.95 / 0.25 / 0.23 / 2.72 |
| VH-03 1xATR ITT − next open (2x) | -0.44%, -0.97..0.07 (-0.34%) | -0.444%, -0.98..0.05 (-0.337%) |
| VH-03 0.5xATR (2x) | -0.24% (-0.18%) | -0.238% (-0.178%) |
| VH-03 fill rates; missed signals | 47.8% / 70.7%; 3.46% | 47.79% / 70.71%; 3.46% |
| Control mean, all / UP; SPY | 0.62% / 0.48%; 1.33% / 1.11% | 0.616% / 0.483%; 1.329% / 1.113% |
| VH-04 unfiltered / SPY-filtered | 5.47%, -40.04% / -0.99%, -52.80% | seed 0: 6.30%, -38.62% / -0.45%, -50.67% (10 seeds: F2) |

- **VH-03, descriptive (PROVEN):** filled signals (203,278) netted +0.59% at the level, while the same signals bought at
  the next open lost -2.77%. The level buys about one ATR cheaper when it fills, but misses the +3.46% of the 52% that
  never come down, and intention to treat counts those as cash.
- **VH-04 code reading (PROVEN):** equal weight from the prior day's equity, at most 20 slots, exits at the exit open
  before entries, marks at daily closes, calendar = SPY sessions plus entry and exit sessions (2019-01-04 to
  2026-10-12). The filter reads SPY's close against its SMA200 at the signal close, known at the signal, not inverted.
  My filter share by year matches history: SPY on in 12% of 2022's signal weeks and 100% of 2021 and 2024.

## 4. What happened in the window (PROVEN unless marked)

- **The 2020 crash** dominates (F3). In 2020-W12 only 89 of 1,607 signals were UP, and the rebound weeks of May 2020
  are VH-01's worst (2020-W19/W20: UP − all about -9 to -10 pp).
- **Year by year,** week-averaged (VH-01 / VH-02 A / VH-03 1xATR):
  - 2019: -0.17 / +0.13 / -0.57%;
  - 2020: +0.41 / +2.47 / -2.90%;
  - 2021: +0.10 / -1.20 / +0.34%;
  - 2022: -0.11 / -0.51 / +0.81%;
  - 2023: -0.07 / -0.22 / -0.16%;
  - 2024: +0.37 / -0.51 / -0.23%;
  - 2025: +0.28 / +0.42 / -0.43%;
  - 2026: +0.30 / -0.48 / -0.36%.

  No year-on-year pattern a rule could rely on (INFERRED).
- **VH-04's paths:** the unfiltered book's worst drawdown falls in the 2020 crash on some seeds, and from the 2021 peak
  to 2022-09, 2023-10 or 2025-04 on others. The SPY-filtered book's worst drawdown usually runs from 2019/2020 to
  2023-10: it sat out the 2020 and late-2022 rebounds, then bought into the 2023 small-cap slide (INFERRED from the
  dates).
- **The last weeks:** the last signal week is 2026-09-11. Its 20-session exits fall on 2026-10-12, after SPY's last
  bar (10-09), so SPY's comparison excludes 0.3% of signals. VH-02's 40-session arms have no result in 2026-W34 to W37
  (398 weeks, not 402), as intended: the tail check is paired. The SI2601 picks after 2026-09-11 have no signal rows
  (F4).
- **The universe grows** from about 1,500 signals a week in 2019 to about 2,340 in 2026, as expected from today's
  listings only (survivorship, stated in every report).

## 5. The plain-English notes

- **VH-01 and VH-02 notes:** they say "INCONCLUSIVE: no proven edge", which is right, but they use "per trade" (F1),
  and VH-02's "about the same as holding" leaves out F3. VH-01 cites 6 of 34 SI2601 picks; F4 gives the full count.
- **VH-03 and VH-04 notes:** "did worse" and "made things worse" go beyond the intervals (F1). "Verdict FAIL: buy at
  the next open" and "this market filter is dropped" are proposals for S11-P03 (INFERRED from FAILs), not findings.
  VH-04's numbers are one path (F2).
- **Dashboard session note** ("None beat the simple baseline ... we keep the simple entry and drop the market pause"):
  acceptable as a proposal, but it needs F1's missing context: the baseline trailed SPY, and no rule here has a
  proven edge.
- **`PROJECT_STATE.json` `next_action`** ("buy at the next open; no SPY-trend pause"): fine as an S11-P03 input,
  labelled PROPOSED.

## 6. What the verdicts imply for S11-P03, the Orchestrator's rules (PROPOSED)

1. **Entry:** default to buying a chosen stock at the next open (with a protective cap, not a pullback limit).
   - A -1xATR or -0.5xATR "right level" limit is not a default: VH-03 FAIL.
   - SI2601 zone levels stay untested (VH-03's descriptive arm was not run; VH-05 covers SI2601). Treat them as hints
     the Orchestrator may use only to skip a chase, not as a proven edge.
2. **Trend permission:** UP (close > SMA200), SMA50 > SMA200 and 12-1 momentum have no proven selection edge
   (INCONCLUSIVE). Do not hard-gate on UP as an edge rule. If kept, keep it as a stated risk preference, and note
   that it would block about two-thirds of SI2601's picks (20 of 63 were UP).
3. **Exit:** keep a 3xATR trailing stop with a time limit as a risk control. It lightened the worst 5% of trades
   (-16.2% against -19.2%) and protected in 2020, but showed no return edge (F3).
   - No tight 2xATR trail or +10% / -5% bracket as a default: both point negative (-0.44% and -0.71%; Holm p 0.13 and
     0.10).
4. **Market condition:** no SPY > SMA200 or VIX < 25 pause on new entries as a drawdown control (FAIL on all 10 of my
   seeds). Drawdown control belongs to the independent risk engine's limits: exposure, per-trade risk, daily and
   total loss.
5. **Claims:** none of these rules has a proven edge, and the control trailed SPY in 2019-2026. S11-P03's rules are
   reasoned defaults, not validated strategy; Gate D stays unmet. VH-05 (SI2601) and VH-06 (earnings blackout) are
   still to come.
6. **Sizing:** with about 20 equal-weight positions drawn from a large pool, path luck alone moved CAGR by about 8
   points across seeds (F2). Expect wide outcome spreads on a small book, and judge paper results accordingly.

## 7. Tests

`pytest -q tests` in this worktree (base `9f726d3`): **912 passed**, 1 warning (PROVEN, 2026-10-14). No code changed
in this review.

verdict: PASS WITH FIXES
