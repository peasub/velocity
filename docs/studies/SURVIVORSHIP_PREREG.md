# S05-P08 pre-registration: how much do missing delisted stocks flatter a backtest?

**Registered:** 2026-10-12, before any delisted price was downloaded, by 📊 Quinn (quant). Protocol: `docs/studies/PROTOCOL.md`.

**This is a measurement, not a pass/fail study.** Its number is reported next to every later result, as the survivorship caveat (S05-P01).

## Data

- **Population:**
  - delisted US common stocks from Alpha Vantage's `LISTING_STATUS` (state = delisted), restricted to NYSE, NASDAQ and AMEX listings with plain tickers;
  - warrants, units, rights, preferreds, notes and when-issued lines are excluded;
  - delisted from 2019-01-01 to 2026-09-30 (the VH studies' verdict period);
  - priceable on Tiingo's free plan without ticker reuse (Tiingo's end date within 10 days of the delisting date, and the ticker not reused since).
  - Result: **2,204** stocks.
- **Sample:**
  - 400 stocks drawn with seed 20261012, listed in `docs/studies/SURVIVORSHIP_SAMPLE_2026-10-12.csv`;
  - 400 is within Tiingo's 500 symbols a month (personal use: Tiingo's "Internal Use Only" licence).
- **Prices:** Tiingo daily adjusted open and close (split- and dividend-adjusted). The survivors' IBKR bars are price-only, so the delisted side earns dividends the survivors don't. That makes the measured bias **smaller** than the true one: a conservative estimate.
- **Survivors:** the broad universe (S08-P08), the stocks listed today.

## Measure

1. **Signals:** the shared VH design (`docs/studies/VH_COMMON.md`): eligible weekly signals (price ≥ $5, 20-session dollar volume ≥ $5M, at least 252 sessions of history), buy at the next open, sell 20 sessions later at the open, net of IBKR costs and 10 bps slippage a side.
2. **A delisting inside a hold:** the trade exits at the last available close (primary). Sensitivity: when that last close is below $1 (a proxy for a performance delisting), the exit is the last close × 0.70, the typical delisting loss in the academic literature (INFERRED, not tested here).
3. **Bias:** the mean net return per signal-week of (a) the survivors only, minus (b) the survivors plus the delisted sample. Each sampled delisted stock carries a weight of 2,204 / 400 = 5.51, so the sample stands for the whole delisted population of the period. Clustering is by signal week (`velocity/studies/stats.py`), with a 95% interval.
4. **Report:**
   - the bias in percentage points per 20-session trade, primary and sensitivity;
   - the share of signal-weeks in which a delisted stock was eligible;
   - the result is added to every VH result's caveat.

## Changes

- **2026-10-14, before any outcome was computed (the volume scale; S08-P10; by 📊 Quinn):** the survivors' volume is IBKR's round-lot count converted to shares (`velocity.data.volume.shares`), which ran a median 2.08 times below the consolidated tape on a 48-stock sample. Tiingo's volume is consolidated. To hold both groups to the same $5M floor, the delisted stocks' volume is divided by 2.08 (primary), and not divided (sensitivity). Prices stay as registered (Tiingo adjusted open and close). The run is `scripts/run_survivorship.py`. Previous SHA-256 `0e6b6c6660bcfe731db399afee1bdca433f154b93edbd120fa3da5f28fef1176`.
