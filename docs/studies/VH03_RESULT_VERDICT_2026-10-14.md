# VH-03 entry level: verdict period (2019-01-01 to 2026-12-31)

Run 2026-10-14 20:33 UTC by `scripts/run_vh_studies.py`. Pre-registration: `docs/studies/VH03_PREREG.md` (SHA-256 32b40648e96f6efaee977cd8a308cb4e7816412a572ad9f69f23d5e55acec0f9); shared design `VH_COMMON.md` (SHA-256 ad877f1b8f9f7328176303b27eeb9526affe8b602b6906e938c50b70db05cb06). Code: commit `0ac2c03`; stores: `broad.duckdb` and `bars.duckdb` (SPY) read at vintage 2026-10-14T01:00:00+00:00; VIX `VIX_History_20261014T152839Z.csv` (SHA-256 75d688f9e8233d34…); intervals: moving blocks of 4 weeks.
3,911 stocks; 746,865 eligible weekly signals (425,379 in an uptrend) in 402 weeks.
**Caveats:** survivorship (current listings only; S05-P08: adding delisted stocks raised the hold-20 control's mean by 0.05 pp per 20-session trade, sign not established (resampled interval about -0.01 to +0.09); a rule's excess over its control was not measured: docs/studies/S05-P08_SURVIVORSHIP_RESULT_2026-10-14.md); volume: IBKR's round-lot count read with the lot in force at each pull (velocity/data/volume.py), 1.04 to 2.69 times below the consolidated tape on a 48-stock sample of one month (2026-09-14 to 2026-10-12), not verified for other periods; there the $5M floor was roughly $10M of consolidated volume; price returns only (no dividends); split-adjusted prices: IBKR restates the whole bar history after every split, so earlier days are seen on the scale of the latest split (a look-ahead in price scale). The $5 price floor (where a study uses one) and the per-share commission (USD 0.005 a share, min USD 1, max 1%) are applied to these adjusted prices, not to the prices traded that day: before a later reverse split a stock can pass the floor while it traded below $5, and its commission is understated; before a later forward split the commission is overstated. Not corrected until a raw-price source with split history exists (ADR-001).

| Comparison | Weeks | Mean weekly difference (net) | 95% interval | p | At 2× slippage |
|---|---|---|---|---|---|
| Limit at close − 1×ATR (5 sessions) vs next open, intention to treat (primary) | 402 | -0.44% | -0.97% to 0.07% | 0.101 | -0.34% (-0.86% to 0.17%) |
| Limit at close − 0.5×ATR vs next open | 402 | -0.24% | -0.57% to 0.08% | 0.159 | -0.18% (-0.51% to 0.13%) |

Fill rate: 1×ATR 47.8%, 0.5×ATR 70.7%.
Signals the 1×ATR level never filled earned 3.46% on average at the next open (what the level missed).
Control (buy at the next open, sell 20 sessions later): mean net 0.48% per trade; SPY over the same sessions 1.11% (gross, price only).

**Primary verdict: FAIL** (evidence: PROVEN on this universe from 2019-01-01, out of sample; INFERRED beyond it, under the caveats above)

Secondary analysis, 0.5×ATR: p = 0.159 (Holm with one secondary: unchanged).
SI2601-zone limit (descriptive): not run; BOT DATA's 16 runs begin in 2026-08, too few holds have finished (VH_COMMON Changes, 2026-10-14).
