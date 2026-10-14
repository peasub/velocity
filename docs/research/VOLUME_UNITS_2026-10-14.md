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
