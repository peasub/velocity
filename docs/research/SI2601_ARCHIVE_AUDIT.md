# SI2601 archive audit

**Status:** started 2026-10-11 (S02-P01, S02-P03, S02-P04 and S02-P06 in part). S02-P05 merges the rest.

**Sources** (read-only through the claude.ai Drive connector, 2026-10-11):
- the workbook `SI2601 Weekly Industry Gem Report` (`19SYuYQwOWj8XDm5O4cviyxY_sSZuu5f5MVaDbDeNOV0`), exported as one file and read tab by tab;
- `SF2601_S2601_S2602_Master_Rebuild_Manual.txt` (`1zgdAiCMZqBiQfhFJWobJjKWkMRa83cMp`, revised 2026-10-05);
- the Drive `AGENTS.md`.

Evidence labels as in `AGENTS.md`.

## 1. The workbook (PROVEN)

It has 20 tabs:
- **Weekly runs (7):**
  - `2026-08-26`, a Wednesday: the first build;
  - Sundays `2026-08-30`, `2026-09-06`, `2026-09-13`, `2026-09-20`, `2026-09-27` and `2026-10-04`.

  No tab for today, Sunday 2026-10-11, existed when the workbook was read.
- **Drafts and tests (4):** `2026-09-01 draft`, `2026-09-01 TEST-CANONICAL`, `2026-09-01 pre-fresh` and `2026-09-06-RAW`. These are not weekly runs.
- **Other tabs:**
  - `Report Access`;
  - `RESEARCH CONSOLE` (Stock Bro);
  - `SI2601 TEMPLATE`;
  - `APPS SCRIPT SETUP`, headed "STOCK BRO — V5.10 TPM-SAFE FULL RESEARCH";
  - `SI2601 MODEL STATE`, `SI2601 PERFORMANCE LEDGER`, `SI2601 SKILL LAB` and `SI2601 CHANGE LOG`.
- **There is no "Weekly Order" tab.**
  - No Drive file of that name was found either. The only Drive title containing "Order" is "Order Analysis 3.0", owned by a work account; it was not opened, as it is unrelated.
  - The master prompt's "Weekly Order / weekly reports" (§81) maps to the weekly tabs plus the performance ledger.

## 2. Report Access (S02-P01)

- **Columns:** `TIMESTAMP | REPORT TYPE | TICKER | COMPANY NAME | MARKET CAP | INDUSTRY | FINAL GEM SCORE | REPORT`. The last column holds an "Open Report ↗" link to the PDF. This matches master manual §XI.
- **Rows:** 40 reports, from `2026-08-27 08:48 PT` to `2026-10-07 18:29 PT`.
  - Timestamps are text in Pacific Time; the workflow time zone is America/Vancouver.
- **Report types:** S2601 34, S2602 6. There are **no SF2601 or SI2601 rows**, so Report Access indexes the single-stock reports only.
- **Scores:** all out of 100, from 35 to 87.
  - Whole numbers until 2026-10-02.
  - One decimal from 2026-10-04 on (59.6, 52.4, 39.6, 64.9, 49.9, 49.8, 62.9), matching S2601 v1.3+ ("Final Gem score: one decimal", manual §XX).
- **Tickers:** 19. ABUS, AIRO, ARRY, ATLX, CODX, DFLI, GREY, METX, OBI, PACB, PODD, RKV, SMR, SNDK, SPWR, TLX, TMDX, UMAC, VG.
  - Some are not US listings: OBI (£), RKV and GREY (C$), TLX (A$; a US ADS also exists).
  - Velocity trades US-listed stocks only (D1), so ingest must resolve the exchange and drop the rest.
- **Data quality** (for the S06 ingest):
  - Market cap is written five ways: a raw number (`4.147E9`), `$0.11B`, `C$11.37M`, `£64.5M` and `A$5.34B`.
  - Reruns of one ticker on one day exist (ATLX 09-30; PACB 10-04 twice).
- **Edits after creation:** UNVERIFIED. The connector cannot read Sheets version history.

## 3. Weekly history and the performance ledger (S02-P04)

**The weekly tab** (2026-10-04 read in full) has these parts:
1. A frozen top-10 industry table. Scores are out of 10: industry Gem 8.7, then 8.3 …
2. A history comparison against the prior run.
3. Three "GEM #n" blocks, with 3 stocks each and a **SF2601 Gem Score out of 10** (for example LHX 9.2, HII 9.0, RTX 8.8).
4. A "Stock Bro Action Board".
5. An engine and learning audit.
6. Sources.

All 9 stocks of 2026-10-04 are NYSE-listed.

**The ledger** is "Normalized out-of-sample data" from the weekly runs (PROVEN):
- **Records:** 475; 250 industry proxies (ETFs such as ITA, XBI, URA) and 225 stocks (30 distinct tickers).
- **Source:** every record names its weekly tab, so the 7 weekly runs feed it.
- **Horizons:** 1W 123, 1M 104, 3M 104, 6M 104, and **"undefined" 40** (all on 2026-10-04 industry rows, for example `20261004-IND01-1W`).
- **Measured so far:** 133 records have a return.
  - The ledger's own grading: FAILED 54, VALIDATED 42, PARTIALLY VALIDATED 37; the rest are not yet graded.
  - These are SI2601's own grades. Velocity recomputes them independently and does not reuse them.
- **Data quality:** in 152 rows, `Forecast Date` and `Source Weekly Tab` are stored as spreadsheet date numbers (`46264` = 2026-08-30, `46278` = 2026-09-13) instead of text.
- **No order, fill, quantity or broker fields.** The ledger records forecasts and their measured market returns, not trades.

**SI2601's own audit**, quoted from the 2026-10-04 tab (PROVEN):
- "Sep27 rank IC ≈ -0.19; Top-3 hit 2/3; cumulative Top-3 hit 3/18 (16.7%)."
- "First matured 1M Top-3 cohort 0/3; rank IC ≈ -0.03."
- "Use rankings for research prioritization, not deterministic timing."

INFERRED: by its own numbers, SI2601 has no demonstrated timing edge yet. The samples are tiny and the horizons overlap. This supports Velocity's rule that SI2601 levels are advisory and re-checked (master prompt; `PRODUCT.md`), and it is a baseline for the Gate D study.

Still open (S02-P04):
- the earliest unedited weekly run, which needs version history;
- candidate persistence and additions and removals across the 7 runs (the data is all in the ledger; the analysis is not yet done).

## 4. D14 scoring questions (answered from the current files)

| Question | Answer | Evidence |
|---|---|---|
| SF2601 out of 10 or 100? | **Out of 10.** "/100" appears only when a /100 cap is applied, after an explicit conversion. | Master manual §XVII.E: "SF2601 retains its published 0..10 formula; convert to /100 explicitly when using /100 caps … Never mix score scales." The weekly tabs show SF2601 scores out of 10. PROVEN |
| Which SF2601 formula is canonical? | Master manual §III.7, "Canonical SF2601 composite": Adjusted Entry = Raw Entry − 0.35 × Post-Parabolic Penalty − 0.15 × max(Trap − 5, 0); Final Gem (0–10) = 25% Parabolic + 20% Adjusted Entry + 15% Downside Protection + 15% Proof + 15% Catalyst + 10% Valuation; rounded to 1 decimal; an override of ±0.5 is allowed with a stated reason. | PROVEN. The August Stock Bro code (v4–v5.10) used a different formula (research `09_…` §3, F2). INFERRED: SF2601 scores from the two formulas must not be compared. |
| Which S2602 version is current? | Common-Equity Validation Core v1.1. | Drive `AGENTS.md` §§0G–0H. PROVEN |
| Which S2601 version is current? | v1.4.2, which inherits the v1.4.1, v1.4, v1.3 and v1.2 layers. | Drive `AGENTS.md` §0G. PROVEN |
| Do one-off reports feed the list? | **No.** One-off S2601/S2602 reports go to Report Access and BOT DATA only. The ledger takes records from the weekly tabs alone. ARRY, PODD, TMDX and VG appear in both because they were also weekly picks. | Every ledger record has a weekly source tab. `AGENTS.md` §8: "keeping full S2601 outside the weekly loop". PROVEN |
| Does Weekly Order record real trades? | **No.** There is no Weekly Order tab. The weekly tabs and the ledger record forecasts and outcomes, not orders or fills. | §1 and §3 above. PROVEN for this workbook; trades kept elsewhere were not found. |
