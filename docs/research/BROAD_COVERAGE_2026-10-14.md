# Broad universe price coverage (2026-10-14, UTC)

S08-P08 (ADR-013): every common stock, ADR and REIT listed on NYSE, NASDAQ, AMEX, ARCA or BATS in the Nasdaq Trader symbol directory on 2026-10-12 (rebuilt 2026-10-13) and resolved on IBKR paper, with up to 20 years of IBKR daily bars (read-only). Left out: symbols with a dotted class suffix (for example BRK.B) and IBKR stock types other than COMMON, ADR and REIT (for example ASML, MT, EPD). Written by `scripts/broad_coverage.py`.

## Coverage

- **5,476 stocks with history** of 5,495 listed, 5,474 IBKR contracts: a renamed stock can appear under both tickers (MIMI and AXNX, SKK and RNTZ), and the studies count it once (`velocity/studies/vh.py`). 15,302,236 daily bars from 2006-10-17 to 2026-10-13.
- History, counted in bars (252 a year): median 10.5 years, 10th percentile 1.3, 90th 19.9; 4,075 stocks have 5 years or more, 2,808 have 10 or more.
- 155 stocks have a break of more than 31 days in their bars (TEVA has none from 2012 to 2026); the studies start a new series after each break (`panel.split_series`).
- Bars flagged by the quality gate (SUSPECT): 321; the studies read only `OK` bars. Skipped at load as OUT_OF_RANGE: 9,905 bars of 7 stocks.
- Listed but without any bar: 19 (NASDAQ:ABAT, NASDAQ:AYTU, NASDAQ:AZIO, NASDAQ:CLBK, NASDAQ:DEFT, NASDAQ:DGXX, NASDAQ:FMST, NASDAQ:INM, NASDAQ:IVF, NASDAQ:MODD, NASDAQ:PCSA, NASDAQ:PMN, NASDAQ:SMTI, NASDAQ:SURG, NASDAQ:TOMZ, NASDAQ:TPCS, NYSE:ATS, NYSE:BGSI, NYSE:GLAS); IBKR refused 18 of them for lack of market-data permission (load log).
- Stocks whose last bar is more than 30 days before 2026-10-13: 1 (NASDAQ:TAVI).

| Type | Listed | With bars |
|---|---|---|
| ADR | 364 | 364 |
| COMMON | 4,948 | 4,929 |
| REIT | 183 | 183 |

## Liquidity floor, point in time

Eligible = close at least $5 and 20-session average dollar volume at least $5,000,000 (ADR-009; knobs `liquidity_min_price`, `liquidity_min_dollar_volume_20d`), from the 20 sessions up to each year's last complete session (the last one at least 90% of that year's stocks have). `velocity/studies/panel.py` applies the same floor on every day.

**Volume caveat (S08-P10):** IBKR sends volume in round lots of 100; the store holds shares since the 2026-10-14 conversion. IBKR's count is still not the consolidated share volume: on the stocks checked, Nasdaq's share volume was 0.14 to 2.3 times IBKR's, overstated up to 7 times for high-priced stocks (AZO, MELI) and understated up to 2.3 times for others (RTX, KO). The floor below is therefore not "$5M a day" until S08-P10 settles the volume source (`docs/research/VOLUME_UNITS_2026-10-14.md`; Juno's S08-P10 review).

| Year | Session | Stocks with a bar | Eligible |
|---|---|---|---|
| 2006 | 2006-12-29 | 1,633 | 855 |
| 2007 | 2007-12-31 | 1,731 | 953 |
| 2008 | 2008-12-31 | 1,801 | 809 |
| 2009 | 2009-12-31 | 1,847 | 873 |
| 2010 | 2010-12-31 | 1,939 | 967 |
| 2011 | 2011-12-30 | 2,038 | 967 |
| 2012 | 2012-12-31 | 2,174 | 1,028 |
| 2013 | 2013-12-31 | 2,388 | 1,257 |
| 2014 | 2014-12-31 | 2,563 | 1,264 |
| 2015 | 2015-12-31 | 2,721 | 1,283 |
| 2016 | 2016-12-30 | 2,844 | 1,410 |
| 2017 | 2017-12-29 | 3,026 | 1,488 |
| 2018 | 2018-12-31 | 3,230 | 1,560 |
| 2019 | 2019-12-31 | 3,420 | 1,602 |
| 2020 | 2020-12-31 | 3,698 | 1,925 |
| 2021 | 2021-12-31 | 4,180 | 2,039 |
| 2022 | 2022-12-30 | 4,346 | 1,790 |
| 2023 | 2023-12-29 | 4,511 | 1,929 |
| 2024 | 2024-12-31 | 4,760 | 2,060 |
| 2025 | 2025-12-31 | 5,134 | 2,280 |
| 2026 | 2026-10-12 | 5,466 | 2,450 |

## Caveats (state them beside every result)

- **Membership is point in time only within the 20-session window.** Two inputs are known only later: the stock being listed in October 2026 (survivorship, below), and prices adjusted for later splits.
- **Survivorship bias:** the universe is the stocks listed on 2026-10-12. Companies that delisted before then are missing, so early years hold only the survivors (fewer stocks above, and better ones). S05-P08 measures the bias with SEC Form 25 delistings.
- **Split basis:** IBKR's history is split-adjusted, so the $5 floor reads adjusted closes, not the price traded that day (ADR-001's caveat). After later reverse splits, 10,026 eligible stock-days sit at adjusted closes above $10,000 (281 stocks have such closes); FCEL is eligible on 2010-12-31 at an adjusted $9,987. Such days pass the floor though the stock traded far lower.
- **Vintage:** the bars were loaded from 2026-10-12 to 2026-10-14 00:35 UTC; earlier versions were never recorded, so a backtest passes `panel.BROAD_VINTAGE` (01:00 UTC) as its vintage, and a vintage that hides any stock is refused.
