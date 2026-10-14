# Volume units: stored IBKR volume against Nasdaq's share volume (S08-P10, 2026-10-14)

🔎 Sage, with 🔧 Kai. Found while writing the S08-P08 coverage report: the $5M dollar-volume floor (ADR-009, `VH_COMMON.md`) let through only about 100 stocks a year.

## Measurement (PROVEN on this sample)

The stored daily `volume` from IBKR `TRADES` bars (`useRTH=True`, `velocity/data/sources/ibkr_history.py`) was compared with the daily share volume on Nasdaq's public quote API (`api.nasdaq.com/api/quote/<symbol>/historical`). The sample is 20 stocks over 2026-09-14 to 2026-10-12, about 21 sessions each. The ratio is Nasdaq shares divided by stored IBKR volume:

| Stock | Median ratio | Min | Max |
|---|---|---|---|
| NYSE:VRT | 62.8 | 55.4 | 87.4 |
| NASDAQ:AAPL | 71.1 | 62.3 | 116.6 |
| NYSE:ETN | 71.4 | 61.1 | 117.1 |
| NASDAQ:MSFT | 73.8 | 59.8 | 130.3 |
| NYSE:LHX | 73.9 | 59.3 | 125.1 |
| NYSE:HII | 79.3 | 66.4 | 210.3 |
| NYSE:PWR | 83.6 | 70.2 | 122.3 |
| NASDAQ:PACB | 109.1 | 105.3 | 176.7 |
| AMEX:USAS | 114.5 | 106.9 | 149.8 |
| NASDAQ:DFLI | 116.2 | 106.1 | 150.8 |
| NYSE:SMR | 119.0 | 112.7 | 161.8 |
| NASDAQ:CODX | 120.6 | 108.1 | 253.5 |
| NYSE:VG | 134.4 | 119.9 | 239.6 |
| NASDAQ:ABUS | 136.3 | 118.0 | 369.0 |
| NYSE:F | 137.2 | 123.0 | 243.0 |
| NASDAQ:ARRY | 139.9 | 121.5 | 168.6 |
| NASDAQ:TMDX | 187.6 | 160.8 | 425.5 |
| NASDAQ:PODD | 202.7 | 167.3 | 541.6 |
| NASDAQ:KO | 203.2 | 160.7 | 331.3 |
| NYSE:RTX | 228.8 | 189.0 | 310.1 |

(KO is NYSE-listed; the row label follows the store's id.)

## What it means

- **The stored volume is not in shares** (DATA_CONTRACTS §1 says shares). It is not a clean lot of 100 either: the ratio runs from about 63 to 229 across stocks, and up to 3 times within one stock.
- **No single factor can fix it.** A factor of 100 would overstate the large caps' volume (ratio about 63-84) and understate the rest.
- **What IBKR's daily `TRADES` volume counts is UNVERIFIED:** possibly round lots of 100 on part of the tape. Its documentation must be read before any use (Sage, next).
- **Nothing used it yet (PROVEN):** no VH result exists. The floor is applied in `velocity/studies/panel.py` and counted in `docs/research/BROAD_COVERAGE_2026-10-14.md`, which carries a warning. `velocity/engine/fills.py` caps fills at 10% of the bar's volume, so simulated fills of larger orders are cut too early (INFERRED; the $150 test size is far below it).

## Options for the fix (PROPOSED; Quinn and Kai decide, then Juno reviews)

1. **Daily share volume from a free consolidated source**, stored beside IBKR's bars with its own `known_at`:
   - Nasdaq's quote API (public but undocumented: it may change or block);
   - a free-tier API with a key in the Keychain, as with Alpha Vantage (D5, D6: free data, no subscriptions).
2. **Keep IBKR's number, and set the floor on IBKR's own scale**, calibrated on a sample like this one. It is simpler, but the scale differs by stock, so the floor would not mean "$5M traded".
3. **Liquidity from price and IBKR's volume rank**, a relative floor. It needs a new pre-registered choice before any VH run.

Every VH verdict run (S08-P02 to S08-P06, S08-P09) waits on this.

## IBKR's documentation, and the fix chosen (2026-10-14)

- **What IBKR says** (TWS API documentation, "Historical Volume Scaling", read through a web search summary; the page does not load for scripts): historical volume comes back in round lots while the Gateway's "Send market data in lots for US stocks for dual-mode API clients" setting is on, and in shares when it is off. Our numbers fit lots (UNVERIFIED that the iMac Gateway has the setting on; the measured scale says so).
- **Fix (📊 Quinn and 🔧 Kai, PROPOSED until Juno's review):**
  - `ibkr_history.to_bars` multiplies by `VOLUME_LOT` (100; knob `ibkr_volume_lot`, owner OPERATOR, because it follows the Gateway setting; 1 if the operator turns the setting off);
  - `scripts/migrate_volume_lots.py` converts the rows already stored, once per store, recorded in `store_migration`: 15,302,236 rows in `broad.duckdb` and 128,477 in `bars.duckdb`;
  - DATA_CONTRACTS §1 states the conversion and the remaining gap.
- **What stays approximate:** after the conversion, Nasdaq's share volume is 0.6 to 2.3 times IBKR's on this sample, which is option 1's gap. A $5M dollar-volume floor is therefore a rough line: it is somewhat stricter for small caps and looser for large caps. Studies state this beside the floor. A consolidated free source (option 1) can replace it later if a study needs precision.

## Juno's review (S08-P10 round 1, 2026-10-14): the gap is larger than this note said

- On 14 stocks spread more widely by price, Nasdaq's share volume divided by the converted IBKR volume ran from **0.14 (AZO, MELI) and 0.23 (NVR)** to **2.04 (KO) and 2.29 (RTX)** (PROVEN, `docs/reviews/S08-P10_REVIEW_2026-10-14.md`).
  - High-priced stocks are overstated 4 to 7 times; some large caps are understated 1.5 to 2.3 times. The error depends on the stock, not only on its size.
  - On the monthly options expiry Friday the ratio rose for all 14. INFERRED: IBKR's regular-hours bar misses much of the closing auction.
- So "0.6 to 2.3 times" above understated the spread, and the converted number is **not** share volume. Next (📊 Quinn, before any VH verdict run): re-sample about 50 stocks spread by price, then choose a consolidated free source or a floor pre-registered on IBKR's scale.

## Quinn's sample by price, and the cause (2026-10-14)

48 stocks, six per price band where available, drawn with a fixed seed from the stocks with a bar on 2026-10-12. The ratio is Nasdaq's share volume divided by the stored IBKR volume (lots × 100), 2026-09-14 to 2026-10-12 (PROVEN; script kept in the session scratchpad):

| Price band | Stocks | Median of medians | Range |
|---|---|---|---|
| $0 to $5 | 6 | 1.326 | 1.043 to 1.504 |
| $5 to $250 | 24 | 2.176 | 0.671 to 2.691 |
| $250 to $1,000 | 12 | 0.923 | 0.672 to 2.243 |
| $1,000 to above | 6 | 0.239 | 0.142 to 0.957 |

**The cause** (PROVEN for the rule, INFERRED for IBKR's use of it): since November 2025 the SEC defines a round lot by price, from a stock's average close in the prior month (Reg NMS Rule 600(b)(93)):
- 100 shares up to $250;
- 40 shares from $250.01 to $1,000;
- 10 shares from $1,000.01 to $10,000;
- 1 share above.

This explains most of the pattern, though not all of it: MCD ($236) is overstated, VLO and MPC (about $440) are understated about 2 times, and EQIX and LLY (just above $1,000) behave like the 40-share tier, perhaps because the prior month's average set their tier. IBKR's "lots" for a $2,900 stock are 10 shares, so ×100 overstates it about 10 times, less the odd lots IBKR leaves out. Below $250, IBKR's round-lot count leaves out odd-lot trades, so it understates by about 1.1 to 2.7 times. Before November 2025 every lot was 100 shares, so the scale changes over time for stocks above $250.

**Recommendation (📊 Quinn, PROPOSED, for Juno's review and a dated VH_COMMON entry before any verdict run):**
- Read IBKR volume with the round-lot tier of its session: lots × 100 before 2025-11-03; from then, lots × the tier, from the prior month's average close.
- State the remaining undercount (odd lots left out: about 1.1 to 2.7 times below $250). It makes the $5M floor stricter for most stocks, which is the safe direction for a liquidity screen, and treatment and control share the same universe.
- Keep a consolidated free source as the alternative if a study needs exact dollar volume. Nasdaq's quote API works, but it is undocumented and covers about 10 years.

## Decision (📊 Quinn, 2026-10-14; PROPOSED until Juno's review)

- **Built:** `velocity/data/volume.py`. `shares()` rescales sessions from 2025-11-03 by the round lot of the prior month's average close. The study panel's dollar volume and the coverage report use it.
- **Check on the same 48 stocks** (PROVEN, with the shipped conversion): Nasdaq's share volume divided by the converted volume has a median of 2.08 and an interquartile range of 1.5 to 2.3. Before the tiers, the range was 0.14 to 2.7. The extremes:
  - MCD at 0.67 is the one stock still overstated;
  - LLY and EQIX at 8.5 to 9.6, and VLO and MPC at 4.8 to 5.6, are understated more than the rest. Their tier by the store's prior-month average differs from the one IBKR applied (INFERRED), and each such error lowers their volume: the safe side for a floor.
- **The floor:** $5M stays, read on this scale, so it sits near $10M of consolidated volume. This is pre-registered in `VH_COMMON.md` (Changes, 2026-10-14) before any verdict run.
- **Left for later:**
  - the simulator's fill cap (`fills.PARTICIPATION`) reads the stored number. It overstates expensive stocks since November 2025, which matters only for orders far larger than the $150 test (S11-P06, parity);
  - a consolidated free source can replace all this if a study needs exact dollar volume.

## Juno's round 2, and the corrected rule (2026-10-14)

- **Why the monthly rule failed** (Juno, PROVEN on the data, INFERRED for the cause):
  - round lots are reset twice a year: March's average close sets the lot for May to October, and September's for November to April. DUOL's ratio steps on 2025-11-03 and 2026-05-01, not on 2025-12-01;
  - IBKR counts a pull's whole history in the lot in force at the pull, so APP, LITE and AZO sat below 1 even before November 2025;
  - LLY stayed on 40-share lots all year.
- **Rebuilt:** `shares()` rescales each pull's rows (by `known_at`) by the lot from the stock's average close in the evaluation month before the pull. `load_panel` now returns `known_at`, and the coverage SQL applies the same rule; a test checks that the SQL and the panel agree.
- **Check (PROVEN, shipped code, same 48 stocks):** Nasdaq's share volume divided by the converted volume runs from 1.04 to 2.69 (median 2.08, interquartile range 1.55 to 2.31). No stock is overstated in this sample and month.
- **A later pull** (after 2026-11-02, September's lots) is rescaled by its own lot. A change of 2.5 times between pulls is expected and handled, so `volume_scale_error` stops only a 30-times change.

## Juno's round 3 (PASS WITH FIXES), fixed (2026-10-14)

- **H1:** the lot was computed per split series and per loaded window. `velocity.data.volume.lot_factors` now gives one factor per (stock, pull) from the stock's whole stored history. `load_panel` attaches it, and the coverage SQL joins the same table, so the two cannot drift. Tested with a stock that has a break in its bars and a stock pulled twice under different lots.
- **H2:** pull dates are taken in UTC, and a new lot starts on the first business day of May or November (a Sunday 1 November keeps the old lot).
- **H3:** the tests now cover tier crossings, two pulls of one stock and a break. Three mutants of the new lines are caught.
- **H4:** the report's caveat says "the round lot in force at each pull".
- The 48-stock check and the year-end eligible counts are unchanged: 1.04 to 2.69, median 2.08.
