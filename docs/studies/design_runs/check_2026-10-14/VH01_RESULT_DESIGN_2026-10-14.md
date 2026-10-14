# VH-01 trend permission: design period (2007-01-01 to 2018-12-31)

Run 2026-10-14 15:39 UTC by `scripts/run_vh_studies.py`. Pre-registration: `docs/studies/VH01_PREREG.md` (SHA-256 741b3316156373f10a1e4723c5e0c2c515cc3fb1f88545f801d8383e381df4a9); shared design `VH_COMMON.md` (SHA-256 fe4f4684c38322a801be307a3b0a907028140bb65536fa99a3d880cf7462d5a7). Code: commit `d7cef3b` (with uncommitted changes); stores: `broad.duckdb` and `bars.duckdb` (SPY) read at vintage 2026-10-14T01:00:00+00:00; intervals: moving blocks of 4 weeks.
2,159 stocks; 647,263 eligible weekly signals (396,952 in an uptrend) in 585 weeks.
**Caveats:** survivorship (current listings only; S05-P08: adding delisted stocks raised the hold-20 control's mean by 0.05 pp per 20-session trade, sign not established (resampled interval about -0.01 to +0.09); a rule's excess over its control was not measured: docs/studies/S05-P08_SURVIVORSHIP_RESULT_2026-10-14.md); volume: IBKR's round-lot count read with the lot in force at each pull (velocity/data/volume.py), 1.04 to 2.69 times below the consolidated tape on a 48-stock sample of 2026-09-14 to 2026-10-12, so the $5M floor is roughly $10M of consolidated volume; price returns only (no dividends); split-adjusted prices: IBKR restates the whole bar history after every split, so earlier days are seen on the scale of the latest split (a look-ahead in price scale). The $5 price floor (where a study uses one) and the per-share commission (USD 0.005 a share, min USD 1, max 1%) are applied to these adjusted prices, not to the prices traded that day: before a later reverse split a stock can pass the floor while it traded below $5, and its commission is understated; before a later forward split the commission is overstated. Not corrected until a raw-price source with split history exists (ADR-001).

| Comparison | Weeks | Mean weekly difference (net) | 95% interval | p | At 2× slippage |
|---|---|---|---|---|---|
| UP (close > SMA200), primary vs all | 585 | -0.26% | -0.55% to 0.03% | 0.082 | -0.26% (-0.55% to 0.03%) |
| SMA50 > SMA200 vs all | 585 | -0.27% | -0.56% to -0.01% | 0.066 | -0.27% (-0.56% to -0.01%) |
| 12-1 momentum > 0 vs all | 585 | -0.19% | -0.47% to 0.06% | 0.161 | -0.18% (-0.47% to 0.06%) |

**Primary verdict: design run, no verdict**

Secondary analyses, Holm-adjusted p: SMA50 > SMA200 0.132; 12-1 momentum > 0 0.161

Control (buy at the next open, sell 20 sessions later): mean net 0.26% per trade; SPY over the same sessions 0.49%.
SI2601 picks that were UP: no picks in this period.
