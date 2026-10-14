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
