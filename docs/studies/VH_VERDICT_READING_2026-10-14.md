# VH-01 to VH-04: how to read the verdicts (2026-10-14)

**By:** 📊 Quinn, after Juno's review of the results (`docs/reviews/VH_VERDICT_RESULTS_REVIEW_2026-10-14.md`, PASS WITH FIXES).

**What this file is:** a plain reading of the four verdict reports. The reports are never edited
(`docs/studies/VH0?_RESULT_VERDICT_2026-10-14.md`; one run at `0ac2c03`). This file replaces the first plain-English
notes of 2026-10-14, which overstated the results (Juno's F1).

## The verdicts (PROVEN: the reports, reproduced by Juno's own code)

| Study | Verdict | Primary metric, 2019 to 2026 (weekly difference, 95% interval from 4-week blocks) |
|---|---|---|
| VH-01 trend permission | INCONCLUSIVE | UP signals minus all signals, per signal week: +0.13% (-0.14% to +0.39%) |
| VH-02 exit shape | INCONCLUSIVE | 3×ATR trailing stop minus holding 20 sessions: +0.04% (-0.39% to +0.59%) |
| VH-03 entry level | FAIL | a limit at close − 1×ATR minus buying at the next open: -0.44% (-0.97% to +0.07%) |
| VH-04 market filter | FAIL | pausing new buys while SPY is below its SMA200 did not cut the worst drawdown (the cut was -31.9%, against a bar of 10%) |

## How to read them

- **"Per signal week", not "per trade".** Each figure is a mean of weekly differences. Per trade, VH-01's sign is the
  other way: UP signals averaged 0.48% net and all signals 0.62% (Juno, F1).
- **INCONCLUSIVE means no proven edge.** It does not show that there is no edge. VH-01 and VH-02 neither pass nor fail.
- **FAIL follows each prereg's rule.** VH-03 fails because its metric is ≤ 0. Its interval still includes 0, so
  "the limit costs money" is not PROVEN either. VH-04 fails on its drawdown bar: in this window the filter did not
  cut the worst drawdown.
- **The control trailed SPY.** Buying every signal at the next open and holding 20 sessions earned 0.48% net per
  trade, while SPY earned 1.11% gross over the same sessions (VH-02's report).
- **VH-04's numbers are one simulated portfolio.** Re-shuffled with 10 seeds, the yearly return moved by about 8
  points from seed to seed. That spread is larger than the 1- and 3-point bars. The FAIL held on all 10 seeds, for
  both the SPY and the VIX filter. The quoted -0.99% vs +5.47% is one draw (Juno, F2).
- **The 2020 crash weeks drive the averages** (post hoc, descriptive; Juno, F3).
  - 19 of 402 weeks (2020-02-15 to 2020-06-30) carry most of each average.
  - Without them: VH-01 +0.08%, VH-02 -0.20% and VH-03 -0.21%. Every interval includes 0.
  - So the trailing stop's small plus came from its protection in the 2020 crash. In other weeks it trailed simple
    holding.
- **SI2601's picks:**
  - 6 of the 34 picks that matched a signal week were in an uptrend.
  - Across all 63 picks from 2026-08-26 to 2026-10-04, 20 (32%) closed above their SMA200 on the signal session.
  - 27 picks came after the last signal week whose hold had finished (Juno, F4).

## What it means for the Orchestrator (S11-P03): PROPOSED, not findings

1. **Entry:** buy at the next open, not at a pullback limit. The level missed the stocks that never came down; they
   rose 3.46% on average.
2. **Trend:** do not require an uptrend as an edge rule. It is unproven, and it would block about two-thirds of
   SI2601's picks.
3. **Exit:** the 3×ATR trailing stop may stay as a risk control (it cut the worst 5% of trades from -19.2% to -16.2%
   in this window), not as a return edge. There is no case for the tight 2×ATR stop or the +10% / -5% bracket.
4. **Market pause:** no SPY or VIX pause on new buys. Drawdown control stays with the independent risk engine.
5. **Claims:** none of these rules has a proven edge, and the control trailed SPY. Gate D (the edge test) is not met.

## For the next studies (Juno's P3 items; none changes a verdict)

- **Portfolio studies:** pre-register the median over many seeds, or an all-signals equal-weight book (F2).
- **Holm family:** say whether the family includes the primary. Here Holm ran over the 2 secondaries. With the
  primary included, the smallest adjusted p would be 0.15 to 0.22, so no verdict changes (F5).
- **VH-03's costs:** they charge slippage on a limit filled at its level, the conservative side. Without that
  slippage the result is -0.40%, still FAIL (F6).
- **VH-04's filter:** it fails open when SPY has no bar on a signal day. No signal day lacked one in this window. A
  live rule fails closed (F7).
- **VH-04's report:** it omits its 2× slippage figures and its seed scheme. A later report states both.
