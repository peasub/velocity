# VH-01 trend permission: design period (2007-01-01 to 2018-12-31)

Run 2026-10-14 by `scripts/run_vh_studies.py`. Pre-registration: `docs/studies/VH01_PREREG.md` (SHA-256 741b3316156373f10a1e4723c5e0c2c515cc3fb1f88545f801d8383e381df4a9); shared design `VH_COMMON.md` (SHA-256 3a39ae789c26e7b312af90726b278ce45f457fd608b6772a2b415e5dc3a5e0b4).
2,159 stocks; 647,263 eligible weekly signals (396,952 in an uptrend) in 585 weeks.
**Caveats:** survivorship (current listings only; S05-P08 measured -0.05 pp per 20-session trade, 95% interval -0.07 to -0.02, a conservative bound, likely under 0.2 pp in truth: docs/studies/S05-P08_SURVIVORSHIP_RESULT_2026-10-14.md); price returns only (no dividends); split-adjusted prices: IBKR restates the whole bar history after every split, so earlier days are seen on the scale of the latest split (a look-ahead in price scale). The $5 price floor (where a study uses one) and the per-share commission (USD 0.005 a share, min USD 1, max 1%) are applied to these adjusted prices, not to the prices traded that day: before a later reverse split a stock can pass the floor while it traded below $5, and its commission is understated; before a later forward split the commission is overstated. Not corrected until a raw-price source with split history exists (ADR-001).

| Comparison | Weeks | Mean weekly difference (net) | 95% interval | p | At 2× slippage |
|---|---|---|---|---|---|
| UP (close > SMA200), primary vs all | 585 | -0.25% | -0.44% to -0.09% | 0.004 | -0.25% (-0.43% to -0.09%) |
| SMA50 > SMA200 vs all | 585 | -0.26% | -0.44% to -0.11% | 0.004 | -0.26% (-0.44% to -0.11%) |
| 12-1 momentum > 0 vs all | 585 | -0.18% | -0.35% to -0.04% | 0.027 | -0.18% (-0.35% to -0.04%) |

**Primary verdict: design run, no verdict**

Secondary analyses, Holm-adjusted p: SMA50 > SMA200 0.008; 12-1 momentum > 0 0.027
