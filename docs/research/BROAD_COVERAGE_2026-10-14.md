# Broad universe price coverage (2026-10-13)

S08-P08 (ADR-013): every current US-listed common stock, ADR and REIT from the Nasdaq symbol directory, with up to 20 years of IBKR daily bars (paper account, read-only). Written by `scripts/broad_coverage.py`.

## Coverage

- **5,476 stocks with history** of 5,495 listed; 15,302,236 daily bars from 2006-10-17 to 2026-10-13.
- History length in years: median 10.8, 10th percentile 1.3, 90th 20.0; 4,114 stocks have 5 years or more, 2,841 have 10 or more.
- Bars flagged by the quality gate (SUSPECT): 321. Bars outside the price range the store holds were skipped at load (OUT_OF_RANGE).
- Listed but without any bar: 19 (NASDAQ:ABAT, NASDAQ:AYTU, NASDAQ:AZIO, NASDAQ:CLBK, NASDAQ:DEFT, NASDAQ:DGXX, NASDAQ:FMST, NASDAQ:INM, NASDAQ:IVF, NASDAQ:MODD, NASDAQ:PCSA, NASDAQ:PMN, NASDAQ:SMTI, NASDAQ:SURG, NASDAQ:TOMZ, …). Most lack IBKR data permission or have no history yet.

| Type | Listed | With bars |
|---|---|---|
| ADR | 364 | 364 |
| COMMON | 4,948 | 4,929 |
| REIT | 183 | 183 |

## Liquidity floor, point in time

Eligible = close at least $5 and 20-session average dollar volume at least $5,000,000 (ADR-009; knobs `liquidity_min_price`, `liquidity_min_dollar_volume_20d`), from the 20 sessions up to each year's last session. `velocity/studies/panel.py` applies the same floor on every day.

**Volume caveat (S08-P10):** the stored IBKR volume is not in shares: on six checks (2026-10-14) it was 1/62 to 1/74 of the daily share volume Nasdaq reports. The eligible counts below read it as stored, so they are far too low until S08-P10 fixes the unit; no study has used them.

| Year | Stocks with a bar that day | Eligible |
|---|---|---|
| 2006 | 1,633 | 32 |
| 2007 | 1,731 | 53 |
| 2008 | 1,801 | 37 |
| 2009 | 1,847 | 41 |
| 2010 | 1,939 | 40 |
| 2011 | 2,039 | 40 |
| 2012 | 2,174 | 43 |
| 2013 | 2,388 | 54 |
| 2014 | 2,563 | 53 |
| 2015 | 2,721 | 51 |
| 2016 | 2,844 | 52 |
| 2017 | 3,026 | 54 |
| 2018 | 3,230 | 84 |
| 2019 | 3,421 | 54 |
| 2020 | 3,698 | 91 |
| 2021 | 4,180 | 106 |
| 2022 | 4,346 | 70 |
| 2023 | 4,511 | 90 |
| 2024 | 4,760 | 100 |
| 2025 | 5,134 | 144 |
| 2026 | 1,256 | 60 |

## Caveats (state them beside every result)

- **Survivorship bias:** the universe is the stocks listed on 2026-10-12. Companies that delisted before then are missing, so early years hold only the survivors (fewer stocks above, and better ones). S05-P08 measures the bias with SEC Form 25 delistings.
- **Split basis:** IBKR's history is split-adjusted, so the $5 floor reads adjusted closes, not the price traded that day (ADR-001's caveat).
- **Vintage:** the bars were loaded on 2026-10-12 to 2026-10-14; earlier versions were never recorded, so a backtest passes the load time as its vintage (ARCHITECTURE §4.4).
