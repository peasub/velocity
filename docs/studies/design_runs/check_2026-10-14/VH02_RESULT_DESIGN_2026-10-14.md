# VH-02 exit shape: design period (2007-01-01 to 2018-12-31)

Run 2026-10-14 15:39 UTC by `scripts/run_vh_studies.py`. Pre-registration: `docs/studies/VH02_PREREG.md` (SHA-256 a634809d225304c144bda0354f7bcd4fecfbf2e621b12a01a61346394d9ddb06); shared design `VH_COMMON.md` (SHA-256 fe4f4684c38322a801be307a3b0a907028140bb65536fa99a3d880cf7462d5a7). Code: commit `d7cef3b` (with uncommitted changes); stores: `broad.duckdb` and `bars.duckdb` (SPY) read at vintage 2026-10-14T01:00:00+00:00; intervals: moving blocks of 4 weeks.
2,159 stocks; 647,263 eligible weekly signals (396,952 in an uptrend) in 585 weeks.
**Caveats:** survivorship (current listings only; S05-P08: adding delisted stocks raised the hold-20 control's mean by 0.05 pp per 20-session trade, sign not established (resampled interval about -0.01 to +0.09); a rule's excess over its control was not measured: docs/studies/S05-P08_SURVIVORSHIP_RESULT_2026-10-14.md); volume: IBKR's round-lot count read with the lot in force at each pull (velocity/data/volume.py), 1.04 to 2.69 times below the consolidated tape on a 48-stock sample of 2026-09-14 to 2026-10-12, so the $5M floor is roughly $10M of consolidated volume; price returns only (no dividends); split-adjusted prices: IBKR restates the whole bar history after every split, so earlier days are seen on the scale of the latest split (a look-ahead in price scale). The $5 price floor (where a study uses one) and the per-share commission (USD 0.005 a share, min USD 1, max 1%) are applied to these adjusted prices, not to the prices traded that day: before a later reverse split a stock can pass the floor while it traded below $5, and its commission is understated; before a later forward split the commission is overstated. Not corrected until a raw-price source with split history exists (ADR-001).

| Comparison | Weeks | Mean weekly difference (net) | 95% interval | p | At 2× slippage |
|---|---|---|---|---|---|
| A: 3×ATR trail + 40 sessions vs hold 20 (primary) | 585 | -0.25% | -0.54% to 0.04% | 0.105 | -0.25% (-0.54% to 0.04%) |
| B: +10% / −5% bracket vs hold | 585 | 0.01% | -0.37% to 0.43% | 0.957 | 0.01% (-0.37% to 0.43%) |
| A with 2×ATR vs hold | 585 | -0.42% | -0.77% to -0.06% | 0.020 | -0.42% (-0.76% to -0.06%) |

Worst 5% of trades: A -11.44%, hold -13.72%.
Average sessions held: A 22.5, B 18.3, A2 14.0, hold 20.
Return per session held (mean net / mean sessions): A 0.01%, B 0.01%, A2 -0.01%, hold 0.01%.
Control (buy at the next open, sell 20 sessions later): mean net 0.29% per trade; SPY over the same sessions 0.56%.

**Primary verdict: design run, no verdict**

Secondary analyses, Holm-adjusted p: B: +10% / −5% bracket vs hold 0.957; A with 2×ATR vs hold 0.040
