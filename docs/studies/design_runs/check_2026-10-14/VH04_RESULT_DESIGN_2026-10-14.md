# VH-04 market filter: design period (2007-01-01 to 2018-12-31)

Run 2026-10-14 15:39 UTC by `scripts/run_vh_studies.py`. Pre-registration: `docs/studies/VH04_PREREG.md` (SHA-256 1f8eea8c31c5b8da0c24d080c7882c54c5e4d89a38fa2f4f8ec00dec6f6c2fb9); shared design `VH_COMMON.md` (SHA-256 fe4f4684c38322a801be307a3b0a907028140bb65536fa99a3d880cf7462d5a7). Code: commit `d7cef3b` (with uncommitted changes); stores: `broad.duckdb` and `bars.duckdb` (SPY) read at vintage 2026-10-14T01:00:00+00:00; intervals: moving blocks of 4 weeks.
2,159 stocks; 647,263 eligible weekly signals (396,952 in an uptrend) in 585 weeks.
**Caveats:** survivorship (current listings only; S05-P08: adding delisted stocks raised the hold-20 control's mean by 0.05 pp per 20-session trade, sign not established (resampled interval about -0.01 to +0.09); a rule's excess over its control was not measured: docs/studies/S05-P08_SURVIVORSHIP_RESULT_2026-10-14.md); volume: IBKR's round-lot count read with the lot in force at each pull (velocity/data/volume.py), 1.04 to 2.69 times below the consolidated tape on a 48-stock sample of 2026-09-14 to 2026-10-12, so the $5M floor is roughly $10M of consolidated volume; price returns only (no dividends); split-adjusted prices: IBKR restates the whole bar history after every split, so earlier days are seen on the scale of the latest split (a look-ahead in price scale). The $5 price floor (where a study uses one) and the per-share commission (USD 0.005 a share, min USD 1, max 1%) are applied to these adjusted prices, not to the prices traded that day: before a later reverse split a stock can pass the floor while it traded below $5, and its commission is understated; before a later forward split the commission is overstated. Not corrected until a raw-price source with split history exists (ADR-001).

| Arm | CAGR | Worst drawdown |
|---|---|---|
| Unfiltered | -4.08% | -59.84% |
| Filtered (SPY > SMA200) | 3.40% | -26.52% |

Drawdown cut: 55.7% (relative). Return difference (filtered − unfiltered), annualised, 95% interval from 4-week blocks: -1.82% to 16.55%.

**Primary verdict: design run, no verdict**

Secondary, VIX < 25 at the signal close: CAGR 1.47%, worst drawdown -32.98%; drawdown cut 44.9% (relative to unfiltered -59.84%).
