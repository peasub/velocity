# VH-04 pre-registration: a market-condition risk filter (S08-P05)

**Registered:** 2026-10-12, before any outcome. Shared design: `docs/studies/VH_COMMON.md`.

- **Entries:** the VH-01 primary UP signals.
- **The filter (OR-2, OR-5):** take new entries only when SPY's close is above its 200-session SMA at the signal close.
- **The portfolio** (one per arm, built from the same signals):
  - equal weight;
  - at most 20 open positions, filled in a fixed random order (seeded per week);
  - each held 20 sessions;
  - cash earns nothing;
  - IBKR costs.
- **Arms:** unfiltered against filtered.
- **Primary metrics** (out of sample), both required:
  1. the maximum drawdown of the filtered portfolio is at least 25% smaller (relative) than the unfiltered one's;
  2. the filtered annualised return is no more than 1 percentage point below the unfiltered one, as a point estimate. The 95% block-bootstrap interval of the difference (resampling 4-week blocks) is reported next to it.
- **PASS:** both metrics hold, also at 2× slippage. **FAIL:** the drawdown cut is under 10%, or the return cost is over 3 points. **Otherwise:** INCONCLUSIVE.
- **Secondary analyses** (Holm; trial budget 2 in total): the same with VIX < 25 at the signal close as the filter (CBOE VIX history, free; S05-P06).
