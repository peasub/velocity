# VH-01 pre-registration: trend permission (S08-P02)

**Registered:** 2026-10-12, before any outcome. Shared design: `docs/studies/VH_COMMON.md`.

- **Hypothesis:** entries limited to stocks in an uptrend earn a higher net 20-session return than entries in all eligible stocks.
- **Primary rule (UP):** close > 200-session simple moving average, using closes known at the signal.
- **Control:** every eligible signal (the "buy at next open, hold to horizon" control on the same weeks).
- **Primary metric:** out-of-sample mean of (mean net return of UP signals − mean net return of all signals), per signal week, at H = 20.
- **PASS:** metric > 0, the 95% week-clustered lower bound > 0, and it holds at 2× slippage.
- **FAIL:** metric ≤ 0, or the interval is entirely below 0.
- **Otherwise:** INCONCLUSIVE.
- **Secondary analyses** (Holm; trial budget 3 in total):
  1. 50-session SMA above the 200-session SMA;
  2. 12-1 month momentum > 0 (the return from 252 to 21 sessions ago).
- **Also reported, with no verdict:** the share of SI2601's weekly picks (`docs/studies/VH05_RUNS.csv`) that were UP on their signal session.
