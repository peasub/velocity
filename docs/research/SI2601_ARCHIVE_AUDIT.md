# SI2601 archive audit

**Status:** complete 2026-10-12 (S02-P01 to S02-P06). Sheets version history stays UNVERIFIED: the Drive connector cannot read it.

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

### 3.1 Point-in-time candidate timeline (S02-P04)

How this was built:
- one row per forecast from the ledger (133 forecasts = 7 runs × (10 industries + 9 stocks));
- spreadsheet date numbers converted to dates;
- industries matched across runs by their proxy ETF, because their names were reworded between runs;
- data cutoffs and engine versions taken from row 2 of each weekly tab.

**Runs.** All facts are PROVEN from the workbook. Stock scores are SF2601 Gem out of 10.

| Run | Engine and data cutoff (as written) | Top-3 industries (proxy) | Stocks (SF2601 Gem /10) |
|---|---|---|---|
| 2026-08-26 | first build; no header row, cutoff not stated | Medical Devices (IHI); Solar (TAN); Water (PHO) | PODD 9.2, TMDX 8.9, BSX 8.7, ARRY 9.1, SHLS 8.9, SEDG 8.7, XYL 8.9, VLTO 8.7, PNR 8.5 |
| 2026-08-30 | SI2601 v2.1 Adaptive; "Friday Aug 28 close anchor" | Medical Devices (IHI); Solar (TAN); Water (PHO) | PODD 9.1, TMDX 8.8, BSX 8.4, ARRY 9.2, SHLS 9.0, SEDG 8.6, XYL 9.0, VLTO 8.8, MWA 8.6 |
| 2026-09-06 | v2.3 "FRESH BLIND RUN … frozen pre-score"; "Data cutoff: Sep 6, 2026" | Defense (ITA); Uranium (URA); Oil & Gas Upstream (XLE) | LHX 8.8, HII 8.5, BWXT 8.4, LEU 8.8, NXE 8.5, CCJ 8.2, COP 8.5, CVX 8.3, CRK 8.1 |
| 2026-09-13 | v2.3; "Data cutoff: Sep 13, 2026" | Defense (ITA); U.S. LNG (FCG); Uranium (URA) | LHX 9.1, HII 8.8, BWXT 8.4, LNG 8.9, VG 8.7, EQT 8.2, LEU 8.6, NXE 8.4, CCJ 8.2 |
| 2026-09-20 | v2.3; "Data cutoff: Sep 20, 2026" | U.S. LNG (FCG); Defense (ITA); Cybersecurity (HACK) | LNG 9.0, VG 8.7, SRE 8.3, LHX 9.1, HII 8.7, BWXT 8.5, ZS 8.7, PANW 8.4, FTNT 8.2 |
| 2026-09-27 | v2.3 + Statistical Validation Gate v1.1; "Data cutoff: Sep 25, 2026 close" | Data-Center Power (GRID); Defense (ITA); Cybersecurity (HACK) | VRT 8.8, ETN 8.6, PWR 8.5, LHX 9.0, HII 8.8, BWXT 8.4, ZS 8.8, PANW 8.4, FTNT 8.0 |
| 2026-10-04 | v2.3 + Validation Gate v1.1; "Data cutoff: Oct 2, 2026 close" | Defense (ITA); U.S. LNG (FCG); Data-Center Power (GRID) | LHX 9.2, HII 9.0, RTX 8.8, LNG 8.9, VG 8.7, SRE 8.4, ETN 8.6, PWR 8.5, VRT 8.3 |

**Changes from week to week.** Industries are matched by proxy ETF.

| Run | Top 10 kept | Top 3 kept | Stocks kept | What changed |
|---|---|---|---|---|
| 08-30 | 8 | 3/3 | 8/9 | +Copper, +Cybersecurity, −Semiconductor Equipment; stocks +MWA, −PNR |
| 09-06 | 6 | 0/3 | 0/9 | Engine change v2.1 → v2.3: +Defense, +Uranium, +Oil & Gas; −Copper, −Advanced Nuclear, −Grid Equipment, −Healthcare IT; all 9 stocks replaced |
| 09-13 | 6 | 2/3 | 6/9 | +Tankers, +Copper, +U.S. LNG, +Data-Center Power; −Medical Devices, −Industrial Automation, −Solar |
| 09-20 | 10 | 2/3 | 5/9 | stocks +FTNT, +PANW, +SRE, +ZS |
| 09-27 | 10 | 2/3 | 6/9 | stocks +ETN, +PWR, +VRT |
| 10-04 | 10 | 2/3 | 5/9 | stocks +LNG, +RTX, +SRE, +VG |

**Persistence:**
- 30 distinct stocks in 7 runs; 7 of them were picked only once.
- The most persistent picks are HII and LHX (5 of 7 runs each), then BWXT (4), then LNG and VG (3 each).
- Water (PHO) and Biotechnology (XBI) were in the top 10 in every run.
- The top-10 set has not changed since the 09-13 run; only the order and the top 3 moved.

INFERRED: the 09-06 break is an engine change, not market news. Persistence and outcome studies must split runs by engine version (v2.1: 08-26 and 08-30; v2.3: 09-06 onward), as with S2601 versions.

**What the market did next.** Each figure is the average 1-week excess return against the run's benchmark. These are SI2601's own ledger numbers, PROVEN as recorded and not recomputed.

| Run | Top-3 industries | Other industries | The 9 stocks |
|---|---|---|---|
| 2026-08-26 | −2.30 pp (n=3) | −2.53 pp (n=7) | −0.45 pp (n=9) |
| 2026-08-30 | −2.11 pp (n=3) | −0.97 pp (n=7) | +2.54 pp (n=9) |
| 2026-09-06 | −1.46 pp (n=3) | −2.32 pp (n=7) | −1.57 pp (n=9) |
| 2026-09-13 | −3.34 pp (n=3) | +3.73 pp (n=7) | −0.84 pp (n=9) |
| 2026-09-20 | −2.78 pp (n=3) | −5.39 pp (n=7) | −1.23 pp (n=9) |
| 2026-09-27 | +1.33 pp (n=3) | +3.34 pp (n=7) | +0.63 pp (n=9) |
| 2026-10-04 | not measured yet | not measured yet | not measured yet |

INFERRED, with heavy caution:
- The top-3 industries trailed their benchmark in 5 of 6 measured weeks, and the 9 stocks in 4 of 6.
- The samples are tiny, overlapping and correlated, so this proves neither edge nor its absence. It agrees with SI2601's own audit (§3).
- Velocity's Gate D study recomputes outcomes independently from price data, net of costs, with the controls the master prompt sets.

Still open (S02-P04): the earliest unedited weekly run. That needs Sheets version history, which the Drive connector cannot read, so it is UNVERIFIED until the operator or a later tool can export it.

## 4. D14 scoring questions (answered from the current files)

| Question | Answer | Evidence |
|---|---|---|
| SF2601 out of 10 or 100? | **Out of 10.** "/100" appears only when a /100 cap is applied, after an explicit conversion. | Master manual §XVII.E: "SF2601 retains its published 0..10 formula; convert to /100 explicitly when using /100 caps … Never mix score scales." The weekly tabs show SF2601 scores out of 10. PROVEN |
| Which SF2601 formula is canonical? | Master manual §III.7, "Canonical SF2601 composite": Adjusted Entry = Raw Entry − 0.35 × Post-Parabolic Penalty − 0.15 × max(Trap − 5, 0); Final Gem (0–10) = 25% Parabolic + 20% Adjusted Entry + 15% Downside Protection + 15% Proof + 15% Catalyst + 10% Valuation; rounded to 1 decimal; an override of ±0.5 is allowed with a stated reason. | PROVEN. The August Stock Bro code (v4–v5.10) used a different formula (research `09_…` §3, F2). INFERRED: SF2601 scores from the two formulas must not be compared. |
| Which S2602 version is current? | Common-Equity Validation Core v1.1. | Drive `AGENTS.md` §§0G–0H. PROVEN |
| Which S2601 version is current? | v1.4.2, which inherits the v1.4.1, v1.4, v1.3 and v1.2 layers. | Drive `AGENTS.md` §0G. PROVEN |
| Do one-off reports feed the list? | **No.** One-off S2601/S2602 reports go to Report Access and BOT DATA only. The ledger takes records from the weekly tabs alone. ARRY, PODD, TMDX and VG appear in both because they were also weekly picks. | Every ledger record has a weekly source tab. `AGENTS.md` §8: "keeping full S2601 outside the weekly loop". PROVEN |
| Does Weekly Order record real trades? | **No.** There is no Weekly Order tab. The weekly tabs and the ledger record forecasts and outcomes, not orders or fills. | §1 and §3 above. PROVEN for this workbook; trades kept elsewhere were not found. |

### 4.1 The operator's answers (D14, 2026-10-12) and what follows

> "we need to standardize it supposr to be out of 10 but some time its clacualeted based 100 from the report. we need to standarize this. … the lates modfied version is the last versoin, but you check which logic is better. there is no real trade. this ionly research and analysis. the report is created based on my request of what i find intresting or it may not be in the list"

**Score standard (operator decision, 2026-10-12: "out of 10 works for me").**
- Every SI2601, SF2601, S2601 and S2602 score is shown and compared out of 10.
- Velocity converts the /100 frameworks by dividing by 10 (87 becomes 8.7). It keeps the original value and its scale next to the converted one, for audit.
- Codex is asked to print every score as `X.X/10`.
- Scores are compared only within one framework and version.

**Which SF2601 logic is better.** INFERRED from the design alone; the predictive comparison needs data.

| | F1: master manual §III.7 (latest, canonical) | F2: Stock Bro code v4–v5.10 (August) |
|---|---|---|
| Weights | 25% Parabolic, 20% Adjusted Entry, 15% Protection, 15% Proof, 15% Catalyst, 10% Valuation | 30% Parabolic, 30% Entry, 15% Proof, 10% Catalyst, 8% Valuation, 7% Protection |
| Anti-chase | Penalties inside Entry; effective weight on the final score 0.07 × post-parabolic penalty and 0.03 × excess trap | Penalties on the final score: 0.10 × post-parabolic penalty and 0.06 × excess trap; stronger |
| Hard caps | none in the formula (Gem Purity caps apply elsewhere) | Entry < 6.0 caps the score at 6.9; Protection < 4.5 caps it at 7.4 |
| Discretion | ±0.5 override, with a stated reason | Reset bonus of 0 to 0.3 |

Assessment:
- F1 is better balanced for a stop-based swing system: twice the weight on downside protection, plus catalyst and valuation.
- F2 is stronger against chasing, and its two hard caps are a good guard against false positives.
- PROPOSED: keep F1, as the operator's "latest version" rule says; add F2's two caps; record the ±0.5 override as a separate field, so that the pure formula score stays reproducible.
- Which formula predicts better cannot be tested yet. The ledger lacks Catalyst, Valuation and Trap per stock, so neither formula can be recomputed from it. Velocity keeps every factor from now on (S06), so S08-P06 can compare them once enough weeks exist.

**Selection bias.** One-off S2601/S2602 reports are the operator's own picks ("what i find intresting"). Velocity labels them `operator-selected` and never treats their outcomes as a random sample. Only the weekly SI2601 runs are systematic. PROVEN, from the operator's words.

**No real trades:** confirmed by the operator. "there is no real trade. this ionly research and analysis".

## 5. PDF sample (S02-P02, 2026-10-12)

The August S2601 and SF2601 PDFs are already inventoried in research `09_…` §8. This pass read the newest S2601 and the newest S2602 report.

| Report | Headline | Scales inside the report | Price basis | Horizons | Levels |
|---|---|---|---|---|---|
| AIRO S2601 v1.4.2, 2026-10-07 | Gem 62.9/100, WATCH | Business Quality /100, Desk Edge /10, 3 pillars /100, 11 factors /10 | "OCT 7 CLOSE" | 14 days, 6 months, 24 months | text ("Monitor $5.72-$6.35", "close >$7.13 then >$7.55") |
| SPWR S2602 Canonical, 2026-09-02 | Gem 35/100, AVOID | Business Quality /100, Desk Edge /10, Variant Edge /10 | "LIVE PRICE … ~10:30 PT" (intraday) | 14D, 6M, >6M | playbook table with levels and conditions |

Findings (PROVEN from these files):
- **PDF, JSON and Report Access agree after rounding.** AIRO's PDF headline is 62.9, the BOT DATA JSON has 62.85, and Report Access has 62.9. This settles BOT DATA question 3.
- **Every report mixes /100 and /10 scales.** The operator's "out of 10" rule (§4.1) fixes this inside Velocity.
- **The price basis differs between reports:** a close in one, an intraday "live" price in another. Velocity records the basis and time with every price.
- **Template instructions left in a final PDF.** SPWR S2602 still contains lines such as "Insert one decision-useful vector chart, not decoration". This is a quality flag for Codex.
- **Penny stocks appear.** SPWR was $0.25. Velocity's US list (S05-P02) needs a minimum-price and liquidity filter. PROPOSED.
- **The third horizon is "24 MONTHS" in the AIRO PDF.** BOT DATA's third horizon is described as ">6 months"; the mapping is to be checked on ingest. UNVERIFIED.

## 6. Naming (S02-P03): K1 settled

- **"mini-S2601"** is defined in the Drive `AGENTS.md`: "Condensed Institutional Confirmation". It is the stock-level check on the 9 weekly picks, "not a full S2601 report", and it "cannot change the already-frozen SI2601 industry ranking". PROVEN.
- **"PROVISIONAL"** is `run.analysis_status=PROVISIONAL`: a run whose evidence, sources or caps block certification, with "null certified Gem/verdict" (master manual §XIX). PROVEN.
- **"FULL VALIDATION"** (Velocity's master prompt) is not a Drive term; the Drive's word is "certification". INFERRED mapping for Velocity:
  - a certified full S2601 counts as full validation;
  - mini-S2601, PROVISIONAL, PARTIAL and FAILED runs count as provisional evidence, never as a trade trigger.
