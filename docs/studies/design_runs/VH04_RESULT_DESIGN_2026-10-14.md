# VH-04 market filter: design period (2007-01-01 to 2018-12-31)

Run 2026-10-14 by `scripts/run_vh_studies.py`. Pre-registration: `docs/studies/VH04_PREREG.md` (SHA-256 1f8eea8c31c5b8da0c24d080c7882c54c5e4d89a38fa2f4f8ec00dec6f6c2fb9); shared design `VH_COMMON.md` (SHA-256 3a39ae789c26e7b312af90726b278ce45f457fd608b6772a2b415e5dc3a5e0b4).
2,159 stocks; 647,263 eligible weekly signals (396,952 in an uptrend) in 585 weeks.
**Caveats:** survivorship (current listings only; S05-P08 measured -0.05 pp per 20-session trade, 95% interval -0.07 to -0.02, a conservative bound, likely under 0.2 pp in truth: docs/studies/S05-P08_SURVIVORSHIP_RESULT_2026-10-14.md); price returns only (no dividends); split-adjusted prices: IBKR restates the whole bar history after every split, so earlier days are seen on the scale of the latest split (a look-ahead in price scale). The $5 price floor (where a study uses one) and the per-share commission (USD 0.005 a share, min USD 1, max 1%) are applied to these adjusted prices, not to the prices traded that day: before a later reverse split a stock can pass the floor while it traded below $5, and its commission is understated; before a later forward split the commission is overstated. Not corrected until a raw-price source with split history exists (ADR-001).

| Arm | CAGR | Worst drawdown |
|---|---|---|
| Unfiltered | -4.08% | -59.84% |
| Filtered (SPY > SMA200) | 3.40% | -26.52% |

Drawdown cut: 55.7% (relative). Return difference (filtered − unfiltered), annualised, 95% interval from 4-week blocks: -1.82% to 16.55%.

**Primary verdict: design run, no verdict**
