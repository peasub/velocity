# VH-03 entry level: design period (2007-01-01 to 2018-12-31)

Run 2026-10-14 15:39 UTC by `scripts/run_vh_studies.py`. Pre-registration: `docs/studies/VH03_PREREG.md` (SHA-256 32b40648e96f6efaee977cd8a308cb4e7816412a572ad9f69f23d5e55acec0f9); shared design `VH_COMMON.md` (SHA-256 fe4f4684c38322a801be307a3b0a907028140bb65536fa99a3d880cf7462d5a7). Code: commit `d7cef3b` (with uncommitted changes); stores: `broad.duckdb` and `bars.duckdb` (SPY) read at vintage 2026-10-14T01:00:00+00:00; intervals: moving blocks of 4 weeks.
2,159 stocks; 647,263 eligible weekly signals (396,952 in an uptrend) in 585 weeks.
**Caveats:** survivorship (current listings only; S05-P08: adding delisted stocks raised the hold-20 control's mean by 0.05 pp per 20-session trade, sign not established (resampled interval about -0.01 to +0.09); a rule's excess over its control was not measured: docs/studies/S05-P08_SURVIVORSHIP_RESULT_2026-10-14.md); volume: IBKR's round-lot count read with the lot in force at each pull (velocity/data/volume.py), 1.04 to 2.69 times below the consolidated tape on a 48-stock sample of 2026-09-14 to 2026-10-12, so the $5M floor is roughly $10M of consolidated volume; price returns only (no dividends); split-adjusted prices: IBKR restates the whole bar history after every split, so earlier days are seen on the scale of the latest split (a look-ahead in price scale). The $5 price floor (where a study uses one) and the per-share commission (USD 0.005 a share, min USD 1, max 1%) are applied to these adjusted prices, not to the prices traded that day: before a later reverse split a stock can pass the floor while it traded below $5, and its commission is understated; before a later forward split the commission is overstated. Not corrected until a raw-price source with split history exists (ADR-001).

| Comparison | Weeks | Mean weekly difference (net) | 95% interval | p | At 2× slippage |
|---|---|---|---|---|---|
| Limit at close − 1×ATR (5 sessions) vs next open, intention to treat (primary) | 585 | 0.16% | -0.16% to 0.49% | 0.343 | 0.27% (-0.06% to 0.59%) |
| Limit at close − 0.5×ATR vs next open | 585 | 0.13% | -0.06% to 0.33% | 0.187 | 0.19% (0.00% to 0.38%) |

Fill rate: 1×ATR 47.2%, 0.5×ATR 70.8%.
Signals the 1×ATR level never filled earned 2.32% on average at the next open (what the level missed).
Control (buy at the next open, sell 20 sessions later): mean net 0.29% per trade; SPY over the same sessions 0.56%.

**Primary verdict: design run, no verdict**

Secondary analysis, 0.5×ATR: p = 0.187 (Holm with one secondary: unchanged).
SI2601-zone limit (descriptive): not run; BOT DATA's 16 runs begin in 2026-08, too few holds have finished (VH_COMMON Changes, 2026-10-14).
