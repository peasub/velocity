# SI2601's new "Ticker Repository" tab: what it holds and how Velocity can use it (2026-12-04)

Asked by the operator on 2026-12-03 (local): "there is a new tab on s2601 called ticker repository that can help you see all the tickers intirudcued in the sheet study and research that tab."

Written by a local session (Nova). Read-only: the workbook was read through the Google Sheets connector and nothing was changed.

## Source
- **Workbook and tab:** "SI2601 Weekly Industry Gem Report", tab "Ticker Repository".
- **When read:** 2026-12-04 about 04:10 UTC.
- **What the tab says about itself:** last updated 2026-11-30 11:38 AM PT, "WEEKLY SYNC VERIFIED". Its banner reads: "RECOVERY • Nov 29 report synchronized | 154 symbols | 1,077 observations | +26 source records | Nov 27 quote coverage 143/154 | Other feeds and full Learning Lab calibration pending".
- **Layout:** 42 columns, one row per symbol. The main columns:
  - ticker, company and sector;
  - portfolio status;
  - discovery hits, weekly hits, Finder days and report days;
  - an 8-week radar;
  - the first and last dated record;
  - the GEM score and its date for each framework (S2601, S2602, S2603, SF2601, SF2602), plus the latest framework and status;
  - the source tabs, the latest news and the observed aliases.

## What is in it (PROVEN, from the tab)
- **154 symbols.**
  - **118 have at least one discovery hit** (the weekly report or the Finder).
  - **36 have none.** These are the operator's Questrade holdings, closed trades and older research.
  - Among the 36 are 7 of the 23 US names Velocity loaded on 2026-10-12 (ABUS, SMR, PACB, TLX, SNDK, ATLX, CODX).
- **The tab's own header:** 132 researched, 32 repeat weekly, 11 recurring (4 hits or more). The 8 weeks it tracks run from 2026-10-11 to 2026-11-29.
- **Most-found names** (discovery hits): LHX 14, HII 13, PODD 10, SYK 8, RTX 8, BWXT 7, LNG 6, ISRG 6, VG 5.
- **Rows Velocity cannot trade** (Velocity trades US-listed stocks only, AGENTS.md):
  - OTC: LYSDY, REEMF;
  - Canadian: RKV.VN, WELL.TO, PSD.TO;
  - a warrant: DFLIW;
  - ETFs and ETNs: UNG, URA, UVIX.

  DFLI01/02 and SPWR01/02 are aliases of DFLI and SPWR, not separate stocks.
- **The latest score status** of the top names reads "SF2601 · LIMITED / not full S2601".

## Checked against this Mac's data (PROVEN, 2026-12-04)
- **Daily bars.** All 115 discovered names that are US-listed and not OTC already have bars in `~/velocity-data/broad.duckdb` (store opened read-only).
  - 106 names have bars to 2026-11-13; 9 have bars to 2026-11-12.
  - Two have short histories: AVEX (147 bars) and REA (134).
- **Against the broad universe file.** 116 of the 118 discovered names are in `docs/research/BROAD_UNIVERSE_2026-10-12.csv`. The 2 missing are the OTC names.
- **Against Velocity's list.** Velocity's SI2601 list today is the 23 names in `docs/research/DATA_COVERAGE_2026-10-12.csv` and `SECTOR_MAP_SI2601.csv`. The repository is about 5 times larger.

## What it means for Velocity (INFERRED)
- **A watch list for paper and live.** The tab answers one question cheaply: which US stocks SI2601 has introduced. Velocity can only trade SI2601 stocks, so this is the candidate list, and its price history is already on this Mac.
- **Not a source of trade levels.** SI2601 never places an order. Entry and exit levels still come from a research run that the Orchestrator re-checks (ADR-010).
  - "LIMITED / not full S2601" suggests many recent records are Finder-level scores, not full S2601 runs with levels (UNVERIFIED).
  - How many of the 118 names have a research file with levels is the next check.
- **Not for backtests or VH-05.** The tab is rebuilt at each sync: it carries a recovery banner, calibration is pending, and price and "discovery age" are as of the sync. So it is not point-in-time.
  - A row's `known_at` is the time Velocity read it.
  - VH-05's picks stay with its pre-registered source.
- **Portfolio status is the operator's Questrade account, not IBKR.** Velocity never reads it as holdings; IBKR is truth for holdings (AGENTS.md).

## Proposed next steps (PROPOSED)
1. **A read-only reader for the tab** (Kai; Atlas places the package). It lists the US-listed SI2601 tickers with their first-seen date. It:
   - refuses OTC, Canadian, ETF, ETN and warrant rows;
   - folds aliases into one stock;
   - stamps `known_at` at read time;
   - feeds the conId map (S13-P06) and the paper watch list.
2. **Sector map and SEC fundamentals for the about 95 new names** (Sage and Ellis).
3. **Count the names with a research file that carries levels.** This tells how many names the paper loop can actually trade.
