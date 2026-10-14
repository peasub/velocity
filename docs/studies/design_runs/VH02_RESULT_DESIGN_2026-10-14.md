# VH-02 exit shape: design period (2007-01-01 to 2018-12-31)

Run 2026-10-14 by `scripts/run_vh_studies.py`. Pre-registration: `docs/studies/VH02_PREREG.md` (SHA-256 a634809d225304c144bda0354f7bcd4fecfbf2e621b12a01a61346394d9ddb06); shared design `VH_COMMON.md` (SHA-256 3a39ae789c26e7b312af90726b278ce45f457fd608b6772a2b415e5dc3a5e0b4).
2,159 stocks; 647,263 eligible weekly signals (396,952 in an uptrend) in 585 weeks.
**Caveats:** survivorship (current listings only; S05-P08 measured -0.05 pp per 20-session trade, 95% interval -0.07 to -0.02, a conservative bound, likely under 0.2 pp in truth: docs/studies/S05-P08_SURVIVORSHIP_RESULT_2026-10-14.md); price returns only (no dividends); split-adjusted prices: IBKR restates the whole bar history after every split, so earlier days are seen on the scale of the latest split (a look-ahead in price scale). The $5 price floor (where a study uses one) and the per-share commission (USD 0.005 a share, min USD 1, max 1%) are applied to these adjusted prices, not to the prices traded that day: before a later reverse split a stock can pass the floor while it traded below $5, and its commission is understated; before a later forward split the commission is overstated. Not corrected until a raw-price source with split history exists (ADR-001).

| Comparison | Weeks | Mean weekly difference (net) | 95% interval | p | At 2× slippage |
|---|---|---|---|---|---|
| A: 3×ATR trail + 40 sessions vs hold 20 (primary) | 585 | -0.25% | -0.47% to -0.02% | 0.033 | -0.24% (-0.47% to -0.02%) |
| B: +10% / −5% bracket vs hold | 585 | 0.00% | -0.27% to 0.29% | 0.982 | 0.00% (-0.27% to 0.29%) |
| A with 2×ATR vs hold | 585 | -0.42% | -0.67% to -0.17% | 0.001 | -0.42% (-0.67% to -0.17%) |

Worst 5% of trades: A -11.41%, hold -13.68%.
Average sessions held: A 22.5, B 18.3, A2 14.0, hold 20.

**Primary verdict: design run, no verdict**

Secondary analyses, Holm-adjusted p: B: +10% / −5% bracket vs hold 0.982; A with 2×ATR vs hold 0.003
