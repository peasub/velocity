# VH-03 entry level: design period (2007-01-01 to 2018-12-31)

Run 2026-10-14 by `scripts/run_vh_studies.py`. Pre-registration: `docs/studies/VH03_PREREG.md` (SHA-256 32b40648e96f6efaee977cd8a308cb4e7816412a572ad9f69f23d5e55acec0f9); shared design `VH_COMMON.md` (SHA-256 3a39ae789c26e7b312af90726b278ce45f457fd608b6772a2b415e5dc3a5e0b4).
2,159 stocks; 647,263 eligible weekly signals (396,952 in an uptrend) in 585 weeks.
**Caveats:** survivorship (current listings only; S05-P08 measured -0.05 pp per 20-session trade, 95% interval -0.07 to -0.02, a conservative bound, likely under 0.2 pp in truth: docs/studies/S05-P08_SURVIVORSHIP_RESULT_2026-10-14.md); price returns only (no dividends); split-adjusted prices: IBKR restates the whole bar history after every split, so earlier days are seen on the scale of the latest split (a look-ahead in price scale). The $5 price floor (where a study uses one) and the per-share commission (USD 0.005 a share, min USD 1, max 1%) are applied to these adjusted prices, not to the prices traded that day: before a later reverse split a stock can pass the floor while it traded below $5, and its commission is understated; before a later forward split the commission is overstated. Not corrected until a raw-price source with split history exists (ADR-001).

| Comparison | Weeks | Mean weekly difference (net) | 95% interval | p | At 2× slippage |
|---|---|---|---|---|---|
| Limit at close − 1×ATR (5 sessions) vs next open, intention to treat (primary) | 585 | 0.15% | -0.07% to 0.37% | 0.193 | 0.26% (0.04% to 0.47%) |
| Limit at close − 0.5×ATR vs next open | 585 | 0.13% | -0.02% to 0.27% | 0.082 | 0.18% (0.04% to 0.32%) |

Fill rate: 1×ATR 47.2%, 0.5×ATR 70.8%.
Signals the 1×ATR level never filled earned 2.33% on average at the next open (what the level missed).

**Primary verdict: design run, no verdict**

Secondary analysis, 0.5×ATR: p = 0.082 (Holm with one secondary: unchanged).
