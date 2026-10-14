# VH-04 market filter: verdict period (2019-01-01 to 2026-12-31)

Run 2026-10-14 20:33 UTC by `scripts/run_vh_studies.py`. Pre-registration: `docs/studies/VH04_PREREG.md` (SHA-256 1f8eea8c31c5b8da0c24d080c7882c54c5e4d89a38fa2f4f8ec00dec6f6c2fb9); shared design `VH_COMMON.md` (SHA-256 ad877f1b8f9f7328176303b27eeb9526affe8b602b6906e938c50b70db05cb06). Code: commit `0ac2c03`; stores: `broad.duckdb` and `bars.duckdb` (SPY) read at vintage 2026-10-14T01:00:00+00:00; VIX `VIX_History_20261014T152839Z.csv` (SHA-256 75d688f9e8233d34…); intervals: moving blocks of 4 weeks.
3,911 stocks; 746,865 eligible weekly signals (425,379 in an uptrend) in 402 weeks.
**Caveats:** survivorship (current listings only; S05-P08: adding delisted stocks raised the hold-20 control's mean by 0.05 pp per 20-session trade, sign not established (resampled interval about -0.01 to +0.09); a rule's excess over its control was not measured: docs/studies/S05-P08_SURVIVORSHIP_RESULT_2026-10-14.md); volume: IBKR's round-lot count read with the lot in force at each pull (velocity/data/volume.py), 1.04 to 2.69 times below the consolidated tape on a 48-stock sample of one month (2026-09-14 to 2026-10-12), not verified for other periods; there the $5M floor was roughly $10M of consolidated volume; price returns only (no dividends); split-adjusted prices: IBKR restates the whole bar history after every split, so earlier days are seen on the scale of the latest split (a look-ahead in price scale). The $5 price floor (where a study uses one) and the per-share commission (USD 0.005 a share, min USD 1, max 1%) are applied to these adjusted prices, not to the prices traded that day: before a later reverse split a stock can pass the floor while it traded below $5, and its commission is understated; before a later forward split the commission is overstated. Not corrected until a raw-price source with split history exists (ADR-001).

| Arm | CAGR | Worst drawdown |
|---|---|---|
| Unfiltered | 5.47% | -40.04% |
| Filtered (SPY > SMA200) | -0.99% | -52.80% |

Drawdown cut: -31.9% (relative). Return difference (filtered − unfiltered), annualised, 95% interval from 4-week blocks: -17.01% to 3.34%.
Entries not bought, at 10 bps: unfiltered: 4 split-adjusted price above one slot (mean net 5.12%), 1 order and fees above the cash left (mean net -4.46%); filtered: 1 split-adjusted price above one slot (mean net -3.38%), 0 order and fees above the cash left.

**Primary verdict: FAIL** (evidence: PROVEN on this universe from 2019-01-01, out of sample; INFERRED beyond it, under the caveats above)

Secondary, VIX < 25 at the signal close: CAGR 0.50%, worst drawdown -46.65%; drawdown cut -16.5%; 95% interval of the return difference -13.39% to 2.77%; secondary verdict: FAIL. VH-04 has no p-values, so Holm leaves this unchanged. Entries not bought, at 10 bps: filtered: 5 split-adjusted price above one slot (mean net -9.78%), 0 order and fees above the cash left.
