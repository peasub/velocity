# VH-02 exit shape: verdict period (2019-01-01 to 2026-12-31)

Run 2026-10-14 20:33 UTC by `scripts/run_vh_studies.py`. Pre-registration: `docs/studies/VH02_PREREG.md` (SHA-256 a634809d225304c144bda0354f7bcd4fecfbf2e621b12a01a61346394d9ddb06); shared design `VH_COMMON.md` (SHA-256 ad877f1b8f9f7328176303b27eeb9526affe8b602b6906e938c50b70db05cb06). Code: commit `0ac2c03`; stores: `broad.duckdb` and `bars.duckdb` (SPY) read at vintage 2026-10-14T01:00:00+00:00; VIX `VIX_History_20261014T152839Z.csv` (SHA-256 75d688f9e8233d34…); intervals: moving blocks of 4 weeks.
3,911 stocks; 746,865 eligible weekly signals (425,379 in an uptrend) in 402 weeks.
**Caveats:** survivorship (current listings only; S05-P08: adding delisted stocks raised the hold-20 control's mean by 0.05 pp per 20-session trade, sign not established (resampled interval about -0.01 to +0.09); a rule's excess over its control was not measured: docs/studies/S05-P08_SURVIVORSHIP_RESULT_2026-10-14.md); volume: IBKR's round-lot count read with the lot in force at each pull (velocity/data/volume.py), 1.04 to 2.69 times below the consolidated tape on a 48-stock sample of one month (2026-09-14 to 2026-10-12), not verified for other periods; there the $5M floor was roughly $10M of consolidated volume; price returns only (no dividends); split-adjusted prices: IBKR restates the whole bar history after every split, so earlier days are seen on the scale of the latest split (a look-ahead in price scale). The $5 price floor (where a study uses one) and the per-share commission (USD 0.005 a share, min USD 1, max 1%) are applied to these adjusted prices, not to the prices traded that day: before a later reverse split a stock can pass the floor while it traded below $5, and its commission is understated; before a later forward split the commission is overstated. Not corrected until a raw-price source with split history exists (ADR-001).

| Comparison | Weeks | Mean weekly difference (net) | 95% interval | p | At 2× slippage |
|---|---|---|---|---|---|
| A: 3×ATR trail + 40 sessions vs hold 20 (primary) | 398 | 0.04% | -0.39% to 0.59% | 0.859 | 0.04% (-0.39% to 0.59%) |
| B: +10% / −5% bracket vs hold | 398 | -0.71% | -1.40% to 0.00% | 0.051 | -0.71% (-1.40% to 0.00%) |
| A with 2×ATR vs hold | 398 | -0.44% | -0.95% to 0.16% | 0.132 | -0.44% (-0.95% to 0.16%) |

Worst 5% of trades, on the 418,286 entries that have both: A -16.15%, hold -19.22%.
Average sessions held: A 22.0, B 13.2, A2 13.6, hold 20.
Return per session held (mean net / mean sessions, each arm over its own trades): A 2.0 bp, B 0.2 bp, A2 0.2 bp, hold 2.7 bp (A's entries).
Control (buy at the next open, sell 20 sessions later): mean net 0.48% per trade; SPY over the same sessions 1.11% (gross, price only).

**Primary verdict: INCONCLUSIVE** (evidence: PROVEN on this universe from 2019-01-01, out of sample; INFERRED beyond it, under the caveats above)

Secondary analyses, Holm-adjusted p: B: +10% / −5% bracket vs hold 0.102; A with 2×ATR vs hold 0.132
