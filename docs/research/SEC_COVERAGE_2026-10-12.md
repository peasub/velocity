# SEC EDGAR coverage for the SI2601 US names (2026-10-12)

Loaded by `scripts/load_sec.py` into `~/velocity-data/fundamentals.duckdb`, outside git. Free, with no key. The contact is in local settings (S05-P06).

**Point in time:** each fact is known from its filing's EDGAR acceptance time (`velocity/data/sources/sec.py`). A restatement shows only from its own filing.

| Stock | SEC company | Facts | Concepts | Earliest period | Earnings releases (8-K 2.02), latest | Delisting notices |
|---|---|---|---|---|---|---|
| NYSE:LHX | 202058 L3HARRIS TECHNOLOGIES, INC. /DE/ | 28,208 (28,208 new) | 765 | 2007-06-29 | 103 (2026-07-29) | 1 |
| NYSE:HII | 1501585 HUNTINGTON INGALLS INDUSTRIES, INC. (NAME DIFFERS: check) | 20,322 (20,322 new) | 395 | 2008-12-31 | 63 (2026-07-30) | 0 |
| NYSE:RTX | 101829 RTX Corp | 33,909 (33,909 new) | 737 | 2006-12-31 | 87 (2026-07-23) | 8 |
| NYSE:LNG | 3570 Cheniere Energy, Inc. | 23,307 (23,307 new) | 522 | 2008-12-31 | 89 (2026-08-06) | 2 |
| NYSE:VG | 2007855 Venture Global, Inc. | 2,201 (2,201 new) | 275 | 2019-08-31 | 14 (2026-10-07) | 0 |
| NYSE:SRE | 1032208 SEMPRA | 33,530 (33,530 new) | 821 | 2006-12-31 | 91 (2026-08-06) | 4 |
| NYSE:ETN | 1551182 Eaton Corp plc | 19,511 (19,511 new) | 477 | 2009-12-31 | 58 (2026-07-31) | 0 |
| NYSE:PWR | 1050915 QUANTA SERVICES, INC. | 31,673 (31,673 new) | 650 | 2006-12-31 | 95 (2026-07-30) | 1 |
| NYSE:VRT | 1674101 Vertiv Holdings Co | 11,620 (11,620 new) | 441 | 2016-04-25 | 28 (2026-07-29) | 2 |
| NASDAQ:ABUS | 1447028 Arbutus Biopharma Corp | 13,937 (13,937 new) | 383 | 2006-06-20 | 57 (2026-08-12) | 0 |
| NASDAQ:AIRO | 1927958 AIRO Group Holdings, Inc. | 1,767 (1,767 new) | 317 | 2020-10-31 | 5 (2026-08-13) | 0 |
| NASDAQ:ARRY | 1820721 Array Technologies, Inc. | 10,291 (10,291 new) | 417 | 2017-12-31 | 25 (2026-08-05) | 0 |
| NASDAQ:ATLX | 1540684 Atlas Lithium Corp | 14,185 (14,185 new) | 477 | 2011-12-15 | 0 (none) | 0 |
| NASDAQ:CODX | 1692415 Co-Diagnostics, Inc. | 9,419 (9,419 new) | 389 | 2015-12-31 | 27 (2026-08-13) | 0 |
| NASDAQ:DFLI | 1847986 Dragonfly Energy Holdings Corp. | 5,682 (5,682 new) | 351 | 2020-06-22 | 21 (2026-08-06) | 1 |
| NASDAQ:PACB | 1299130 PACIFIC BIOSCIENCES OF CALIFORNIA, INC. (NAME DIFFERS: check) | 16,738 (16,738 new) | 498 | 2008-12-31 | 84 (2026-08-05) | 0 |
| NASDAQ:PODD | 1145197 INSULET CORP | 23,314 (23,314 new) | 584 | 2007-05-31 | 84 (2026-08-05) | 0 |
| NYSE:SMR | 1822966 NUSCALE POWER Corp | 4,689 (4,689 new) | 307 | 2011-09-30 | 17 (2026-08-05) | 2 |
| NASDAQ:SNDK | 2023554 Sandisk Corp | 3,107 (3,107 new) | 275 | 2022-07-01 | 6 (2026-08-05) | 0 |
| NASDAQ:SPWR | 1838987 SunPower Inc. | 11,479 (11,479 new) | 753 | 2019-12-31 | 12 (2026-07-28) | 1 |
| NASDAQ:TLX | 2007191 Telix Pharmaceuticals Ltd | 3 (3 new) | 1 | 2024-12-31 | 0 (none) | 0 |
| NASDAQ:TMDX | 1756262 TransMedics Group, Inc. | 8,558 (8,558 new) | 329 | 2017-12-22 | 32 (2026-08-04) | 0 |
| AMEX:UMAC | 1956955 Unusual Machines, Inc. | 2,695 (2,695 new) | 249 | 2021-12-31 | 7 (2026-08-06) | 0 |

**Totals in the store:** 330,145 facts and 1,027 events.

**Notes:**
- Foreign issuers that file under IFRS (20-F, 6-K) have few or no us-gaap facts, and their earnings news is not an 8-K item 2.02.
- **Delisting notices on live stocks** (RTX 8, SRE 4, LNG 2 …): Form 25 covers *any* listed class: notes, bonds, preferred shares (PROVEN for RTX by its listed notes; INFERRED for the rest). These stocks' common shares still trade. A delisting of common stock is only established by the security class named in the filing. S05-P08 reads that class before it counts a stock as delisted.
- **"NAME DIFFERS" (HII, PACB):** IBKR truncates long names ("HUNTINGTON INGALLS INDUSTRIE", "PACIFIC BIOSCIENCES OF CALIF"). Checked by hand: same companies, same tickers (PROVEN by the SEC ticker list and the IBKR contract).
- **ATLX:** no 8-K item 2.02, so its results dates must come from 10-Q and 10-K filing times.
- **TLX:** an IFRS filer with 3 facts, as expected.
