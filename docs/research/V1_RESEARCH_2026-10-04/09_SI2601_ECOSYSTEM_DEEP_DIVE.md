# 09 — SI2601 ecosystem deep dive (SI2601 · SF2601 · S2601 · S2602 · Stock Bro · GEM)

> **Update 2026-10-11 (S02-P06):** the local framework copies cited here from `~/Desktop/Files/` and `~/Desktop/VEDIA TUNNEL/` (manuals, `S2601_Framework_Logic.txt`, the Stock Bro `.gs` scripts and the old report template) now live in `~/Desktop/Files/ARCHIVE_old_frameworks/`, with the same file names. Report PDFs did not move. See `docs/research/SI2601_FRAMEWORK_INVENTORY_2026-10-11.md`.

> **Update 2026-10-11:** the operator's Stock Bro now writes a JSON companion for every report into the Drive folder BOT DATA. It has done so since 2026-09-26, under a locked contract (`stockbro.botdata.v1`). Statements below that Stock Bro keeps only the PDF describe the v5.10 copy on the Mac (Aug 28) and are superseded. See `../SI2601_BOT_DATA_REVIEW_2026-10-11.md`.

**Prepared:** 2026-10-09 (started 2026-10-04), by Claude (Opus 5.5) on the MacBook Air, read-only.
**For:** Sprint 2 (`VEL-S02-*`, the SI2601 archive audit) and Sprint 6 (`VEL-S06-P01`, the research contract).
**Companion file:** `09a_DRAFT_RESEARCH_CANDIDATE_CONTRACT.schema.json` (JSON Schema draft 2020-12).
**Read with:** `../../instructions/velocity_v2_master_prompt_v3.txt` §§0, 10–13, 15, 34, 37, 81; `../../../START_HERE.md` (the 2026-10-09 swing-trade goal); `01_V1_LESSONS_RESEARCH.md` §14 (the preliminary notes this file replaces).

Evidence labels: **PROVEN** = read in the cited file and line, page or slide · **INFERRED** = reasoning from evidence, not directly observed · **PROPOSED** = a recommendation for Velocity · **UNVERIFIED** = not checked; most of these need Google Drive.

Source keys used in citations:

| Key | File | Date / version | Size |
|---|---|---|---|
| `SI` | `~/Desktop/Files/SI2601_Full_Codebase_Logic_Rebuild_Manual_UPDATED.txt` | SI2601 v2.1 Adaptive + Desk Edge Core v1.0 (effective 2026-09-01) | 2,420 lines |
| `MM` | `~/Desktop/Files/SF2601_S2601_S2602_Master_Rebuild_Manual_UPDATED.txt` | "Version: 2026-09-01 — Desk Edge Core v1.0 embedded" | 2,190 lines |
| `FM` | `~/Desktop/Files/SF2601_S2601_S2602_Framework_Manual.docx` | "AUGUST 2026"; file dated Aug 27 | cited by section |
| `FL` | `~/Desktop/VEDIA TUNNEL/S2601_Framework_Logic.txt` | "Version: August 2026"; file dated Aug 26 | 641 lines |
| `SB1`…`SB10` | `StockBro.gs` (v1), `_v4`, `_v5`, `_v5_1`, `_v5_3` (VEDIA TUNNEL); `_v5_4_async` … `_v5_10_tpm_safe` (Files) | Aug 26 19:26 → Aug 28 00:07 (file times) | 996 → 4,133 lines |
| `TPL` | `~/Desktop/Files/Stock_Bro_Canonical_Institutional_Report_Template_v1.pptx` | created 2026-09-02, author "Stock Bro / Stock Analysis" | 10 slides + notes |
| `R-ARRY` | `~/Desktop/ARRY_S2601_Institutional_Report_2026-08-29.pdf` | S2601, Aug 29 | 10 pages |
| `R-ABUS` | `VEDIA TUNNEL/ABUS_S2601_Institutional_Report_2026-08-27.pdf` | S2601, Aug 27 | 10 pages |
| `R-SMR` | `VEDIA TUNNEL/SMR_S2601_Institutional_Report_2026-08-27.pdf` | S2601, Aug 27 | 10 pages |
| `R-SFABUS` | `VEDIA TUNNEL/SF2601-ABUS-2026-08-27-0950.pdf` | SF2601, Aug 27 09:46 | 5 pages |
| `R-SFSMR` | `VEDIA TUNNEL/__TEMP_StockBro_SF2601_SMR_PDF.pdf` | SF2601, "26 Aug 2026 close" | 3 pages |
| `MP` | `~/Documents/velocity/docs/instructions/velocity_v2_master_prompt_v3.txt` | v3 | 3,772 lines |

Only files whose names match SI2601/SF2601/S2601/S2602/StockBro/Stock_Bro were opened in the Desktop folders. Google Drive, the Report Access sheet and the Weekly Order tab were **not** accessible in this session (the claude.ai Drive connector needs authorization). Everything that depends on them is listed in §17.

---

## 0. Plain-English summary

1. **There are four frameworks, plus a desk overlay and a tool, and they are not one system.**
   - **SI2601** ranks *industries* every week. For its top 3 industries it names 2–3 stocks through a small check called **mini-SF2601**.
   - **SF2601** ranks *stocks* for a fresh entry.
   - **S2601** is a deep report on one stock, scored out of 100.
   - **S2602** is a stricter second opinion on one stock, also out of 100. Its definition changed between August and September 2026.
   - **Desk Edge Core v1.0** (from 2026-09-01) adds a 0–10 "is this deployable now" score to all four.
   - **Stock Bro** is the Google Sheets + Apps Script tool that runs SF2601 and S2601 reports through the OpenAI API. PROVEN.
2. **Every score is an AI or analyst judgment, not a calculation from data.**
   - The 0–10 sub-scores come from a language model (GPT-5 by default in Stock Bro) using live web search. Code only does the weighting and the caps.
   - So a past score **cannot be recomputed** for a past date. Only outputs archived with a timestamp at the time are valid history. PROVEN for Stock Bro; INFERRED for SI2601.
3. **The word "Gem" has at least six meanings and two scales.**
   - SI2601 industry Gem (0–10), mini-SF2601 stock Gem (0–10), SF2601 Final Gem (0–10, under **three different formulas**), S2601 Gem (/100), S2602 Gem (/100, under **two different definitions**), and the Desk Edge Score (0–10).
   - The contract must carry framework, version and scale with every number, and must never merge them. PROVEN.
4. **The same stock on the same day can get opposite calls.**
   - SMR: SF2601 said 8.9/10 "ACCUMULATE SMALL" on the Aug 26 close; S2601 said 69/100 "WATCH" on Aug 27.
   - ABUS on Aug 27: S2601 87/100 "ACCUMULATE"; SF2601 6.5/10 "BUY PULLBACK".
   - ARRY: on Aug 29, S2601 gave 81 and S2602 gave 78. The SI2601 manual's mini-SF2601 example for ARRY gives 9.2/10 "ENTER SMALL / RESEARCH NOW" at the same $4.59 price, consistent with the 2026-08-30 run (`SI`:984–1001).
   - Disagreement is normal; the contract must keep every assessment side by side. PROVEN.
5. **The machine-readable output is thrown away.**
   - Stock Bro gets strict JSON from the model, computes the score, draws a PDF, then **deletes the JSON and the six research memos**. Only the PDF and a one-line history row survive.
   - The PDFs are lossy: a chart shows a made-up ±5% range when a target has one number, and a 50% probability when the text cannot be parsed. PROVEN (code).
6. **"Mini-S2601 = PROVISIONAL" (master prompt) does not match the local files.**
   - The SI2601 manual calls its stock check **mini-SF2601** (16 exact mentions, 20 counting spelling variants such as "mini SF2601"; recount by the reviewing session, 2026-10-09). No local file says "Mini-S2601", "PROVISIONAL" or "FULL VALIDATION".
   - Sprint 2 must find where these semantics are defined (probably the Drive `AGENTS.md`). PROVEN absence.
7. **The research gives price levels, but as advisory prose.**
   - S2601: preferred, secondary and breakout entries, invalidation, stop, targets 1–3, and 14-day / 6-month / >6-month bull/base/bear ranges.
   - SF2601: key levels, playbook, scenarios with no horizon, and an anti-chase penalty.
   - SI2601 adds Entry/Protection scores, the industry stage and "LATE / NO CHASE".
   - These are useful priors for a swing trader's buy and sell levels. But they are strings, sometimes contradictory within one report, and tied to a reference price that goes stale.
   - The orchestrator must re-derive and validate every level from its own market data (§14). PROVEN inventory; PROPOSED use.
8. **The evidence clock is slow.**
   - The unit of evidence is the **weekly run**; industries and stocks inside one run are correlated.
   - Proving an industry rank IC of 0.10 needs about **87 independent weekly cohorts** (about 1.7 years).
   - Proving stock-pick alpha from weekly returns needs **many years**.
   - Velocity should test SI2601 with paired, pre-registered ablations and treat early results as exploratory (§13). INFERRED (computed).
9. **The archive is young, and its rules changed under it.**
   - Local weekly tabs start on 2026-08-26 (a Wednesday) and 2026-08-30 (a Sunday).
   - Stock Bro went through 11 versions in about 29 hours (Aug 26–28).
   - Desk Edge arrived on Sep 1; the report template ("Gem Purity Core v2.0") arrived on Sep 2.
   - Any history before mid-September mixes rubrics. PROVEN (file content and times).
10. **Recommended design** (PROPOSED, §15):
    - a `ResearchProvider` that captures raw artifacts byte-for-byte (with hashes), then parses and validates them into one canonical record per run and per candidate;
    - validation levels `UNVALIDATED / PROVISIONAL / FULL`, with S2602 as a separate flag;
    - three timestamps (`published_at`, `as_of`, `known_at`);
    - staleness and price-drift expiry;
    - deterministic ticker → IBKR `conId` resolution;
    - versioning by framework + core version + producer;
    - append-only handling of duplicates and corrections.

---

## 1. The ecosystem at a glance

### 1.1 One workbook, one folder

**PROVEN:** SI2601, Report Access and Stock Bro all live in one Google workbook and archive to one Drive folder.

- The SI2601 workbook is spreadsheet `19SYuYQwOWj8XDm5O4cviyxY_sSZuu5f5MVaDbDeNOV0`, with report archive folder `1pDUcXdubutif-5GhbYt3On3mLGXEa-uE` (`SI`:5–7).
- The same spreadsheet ID and folder ID are the mandated destination for every SF2601/S2601/S2602 PDF and Report Access row (`MM`:1508–1512).
- Stock Bro's `PDF_FOLDER_ID` is the same folder (`SB10`:35–36).
- The SI2601 manual lists `Report Access`, a hidden `RESEARCH CONSOLE` (Stock Bro) and a hidden `APPS SCRIPT SETUP` sheet inside the SI2601 workbook (`SI`:122–135).

### 1.2 Two production paths (one PROVEN, one INFERRED)

| Path | What it produces | Evidence |
|---|---|---|
| **A. Stock Bro Apps Script** (in the workbook) | SF2601 and S2601 single-ticker PDFs on demand: the operator types a framework, ticker, market and notes into `RESEARCH CONSOLE!B4:B7` and sets `B8` = `RUN` | PROVEN, `SB10`:170–182, 218–224. There is **no** SI2601 or S2602 code path: `normalizeFramework_` maps anything that is not SF2601 to S2601 (`SB10`:2801–2806), and "S2602" appears 0 times in `SB10` |
| **B. LLM project sessions** ("Stock Analysis project") | The weekly SI2601 dated tabs and ledger rows; the "Institutional Report" PDFs (ARRY, ABUS, SMR); S2602; Report Access rows | INFERRED. `SI`:33–39 says the workbook exposes "no standalone SI2601 Apps Script source". `MM`:1504 says "every … report generated in this Stock Analysis project must follow this … workflow" (save the PDF, append a Report Access row). The sample PDFs' names (`ABUS_S2601_Institutional_Report_…`) do not match Stock Bro's naming (`S2601-ABUS-yyyy-MM-dd-HHmm.pdf`, `SB10`:3005). They cite data vendors Stock Bro never calls (Longbridge, Alpaca IEX, TradingCursor: `R-ABUS` p.10, `R-SMR` pp.7–8). They use stability labels Stock Bro cannot emit ("Medium-High", "Medium-Low": `R-ABUS` p.2, `R-SMR` p.2, vs `SB10`:2835) |

**Consequence (INFERRED):** the contract cannot assume one producer, one schema or one model. Every record must name its producer (§15.7).

### 1.3 Who produces what (data and model sources)

| Output | Judgment engine | Market / fundamental data | Deterministic code |
|---|---|---|---|
| SI2601 weekly tab | an LLM / research engine that must return structured JSON per industry (`SI`:1004–1040); the model is not named | "credible, current" sources and a 9-tier hierarchy (`SI`:910–931); no vendor named | the reference formulas in `SI`:1132–1240 are "rebuild-equivalent", **not** the byte-identical production code (`SI`:33–39) |
| Stock Bro SF2601/S2601 | OpenAI Responses API, default model `gpt-5`, user-changeable and not recorded in the output (`SB10`:18, 99–112, 3782–3784). Six background "desks" with `web_search` and `reasoning.effort: high`, then a strict-JSON synthesis (`SB10`:858–875, 924–980) | best-effort **Stooq** daily OHLC for the quant snapshot (`SB10`:3794–3949); everything else comes from model web search | `applySF2601Math_` / `applyS2601Math_` (`SB10`:2736–2772, 2808–2848) |
| Institutional Report PDFs | unknown LLM session (INFERRED) | SEC filings, company IR, Reuters, Longbridge, Alpaca IEX, TradingCursor (`R-ARRY` p.10, `R-ABUS` p.10, `R-SMR` pp.7–10) | unknown |

**Implications (INFERRED):**

- **No point-in-time regeneration.** A model re-run today cannot reproduce what web search returned on the original date. Its training data may also contain the outcome (look-ahead).
  - Master prompt §15 requires point-in-time history (`MP`:927–945).
  - So only archived, timestamped outputs are valid history. Any re-scored past date must be labelled `RECONSTRUCTED` and kept out of performance evidence.
- **Version drift is invisible.** The model name, reasoning effort and prompt text are not written into any output. Stock Bro's prompt changed at v5, v5.1 and v5.3 (§8.1).
- **Run-to-run variance is unmeasured.** The same ticker run twice can score differently (sampling, changing search results, unseeded `Math.random` bootstrap: `SB10`:4060–4092).
  - PROPOSED: Sprint 2 or 10 should run a small test-retest study (the same ticker twice in an hour) to measure score noise before any score is used as a feature.

---

## 2. SI2601 — the weekly industry Gem engine

### 2.1 Mission and pipeline (PROVEN, `SI`:42–102)

**Mission:** find industries where structure, fundamentals, a good entry *today*, downside protection, catalysts, the capital cycle, under-ownership and macro fit create a fresh-entry asymmetry.

- **Core principle:** "GREAT INDUSTRY != GREAT ENTRY" (`SI`:67–70).
- **Not:** a momentum model, a TAM model, a popularity ranking, or an ML optimizer refit weekly (`SI`:56–62).
- **Order matters:** retrospective → diagnosis → Skill Lab → evidence-gated recalibration → regime update → discovery → ranking → mini-SF2601 → immutable weekly tab → ledger append → later outcome fill. The manual adds: "Never discover first and then 'learn'" (`SI`:76–102).

### 2.2 Workbook topology (PROVEN, `SI`:108–158)

| Sheet | Role | Mutability |
|---|---|---|
| Dated weekly tabs (e.g. `2026-08-26`, `2026-08-30`) | forecast snapshots | immutable by policy; corrections logged separately |
| `Report Access` | archive index of SF2601/S2601/S2602 PDFs | append-only by workflow |
| `RESEARCH CONSOLE` (hidden) | Stock Bro console | operational |
| `APPS SCRIPT SETUP` (hidden) | API pacing notes | — |
| `SI2601 MODEL STATE` | the Champion: weights, regime, policy, gates, skill queue | mutable (the "workbook always wins": `SI`:1537–1555) |
| `SI2601 PERFORMANCE LEDGER` | out-of-sample dataset | prediction fields append-only; only blank outcome fields are filled |
| `SI2601 SKILL LAB` | challenger log (ADOPT / SHADOW TEST / DEFER / REJECT) | append-only |
| `SI2601 CHANGE LOG` | audit trail of production changes | append-only |

**Immutability is a policy, not a mechanism.** Nothing in the manual hashes, locks or protects ranges. The rebuild code only throws if a tab with that name already exists (`SI`:1389). INFERRED: Sprint 2 must check Drive revision history to prove that tabs were not edited after publication (§17).

### 2.3 Champion factors, modifiers, final Gem and gates (PROVEN, `SI`:180–421, 1066–1196)

| # | Champion factor (each 0–10) | Weight | Allowed band |
|---|---|---|---|
| 1 | Structural / TAM Runway | 15% | 10–20% |
| 2 | Fundamental / Earnings-FCF Inflection | 15% | 10–20% |
| 3 | Entry Valuation / Reset Quality | 15% | 10–20% |
| 4 | Downside Protection | 15% | 10–20% |
| 5 | Catalyst Timing | 10% | 5–15% |
| 6 | Supply-Demand / Capital Cycle | 10% | 5–15% |
| 7 | Underownership / Investable Breadth | 10% | 5–15% |
| 8 | Macro / Regime Fit | 10% | 5–15% |

**Modifiers:**

| Modifier | Range | Notes |
|---|---|---|
| Post-Parabolic Penalty | 0 to −3.0 | Inputs: 6M/1Y/3Y excess return, valuation expansion, crowding, narrative saturation, constituent chase, "good news fails to rally". Bands 0–0.4 / 0.5–0.9 / 1.0–1.5 / 1.6–2.2 / 2.3–3.0 (`SI`:298–327) |
| Crash/Funding Penalty | 0 to −1.5 | `SI`:329–346 |
| Reset+Proof Bonus | 0 to +0.8 | Only when a price/valuation reset coexists with fundamental proof (`SI`:348–370) |

**Formula:** `preGateGem = clamp(raw − postParabolic − crashFunding + resetProof, 0, 10)` (`SI`:376–385).

**Gates** (a failed gate caps the score at **7.9**):

- **Gem gate:** Final ≥ 8.0 needs Entry ≥ 7.5 **and** Protection ≥ 6.0.
- **Implementation gate:** at least 2 credible public stocks.
- **Future payoff:** at least 2× (`SI`:389–421, 1101–1108).

**Action board** (`SI`:427–446, 1191–1196):

- `ENTER / RESEARCH NOW`, `EMERGING GEM`, `WATCH / SELECTIVE`, `LATE / NO CHASE`.
- The reference code gives `ENTER` only for gem ≥ 8.5 with Entry ≥ 7.5 and Protection ≥ 6.0. The band table calls 8.0–8.4 "Gem / emerging actionable" (conflict K12, §11).

**Display diagnostics** (`SI`:224–292):

- Forward-quality scores at 3M, 1Y, 3Y and Long Term ("not simply trailing returns").
- Parabolic Opportunity, Entry, Protection and Proof.
- **Stage**, a free-text label such as "Early / Reset" or "Late / Confirmed".
- Last Week, 1M Ago, 1Y Ago, Delta Week and **Gem Velocity**.
- Gem Velocity is a model output with **no visible formula**. The manual offers only a proxy (`SI`:550–563).

### 2.4 Mini-SF2601 stock layer (PROVEN, `SI`:497–529, 981–1001, 1372–1385)

- The top 3 industries each get 2–3 public stocks. The implementation gate is then re-checked.
- **Fields:** Company · Ticker / Exchange · Current Price · Approx Market Cap · Gem · Parabolic · Entry · Protection · Proof · SF2601 Read · Catalyst · Invalidation / Main Risk · Action · Source.
- **Example stock object:** ARRY, NASDAQ, price 4.59, market cap 706.9M, gem 9.2, parabolic 9.4, entry 9.7, protection 6.6, proof 8.9, action "ENTER SMALL / RESEARCH NOW" (`SI`:984–1001).
  - That action label is not in the industry action list.
  - The manual does not say which formula produces the stock Gem (UNVERIFIED).

### 2.5 Performance ledger, horizons and benchmarks (PROVEN, `SI`:566–684, 1243–1277)

- **Fields** (30): Record ID · Forecast Date · Source Weekly Tab · Entity Type · Industry · Company · Ticker/Exchange · Benchmark · Original Rank · Original Gem · Parabolic · Entry · Protection · Proof · Stage · three modifiers · Original Action · Original Price · Horizon · Evaluation Date · Return % · Benchmark Return % · Excess Return % · Max Drawdown % · MAE % · Catalyst/Invalidation Outcome · Call Outcome · Notes.
- **Record ID:** `YYYYMMDD-IND##-H` or `YYYYMMDD-STK##-H`, with H ∈ {1W, 1M, 3M, 6M}. Example: `20260830-IND01-1W`.
- **Rows per week:** 10 industries + 6–9 stocks, × 4 horizons = **64–76 rows per week**. That is a lot of rows but few independent observations (§13).
- **Benchmarks:**
  - Industry rows are measured against SPY.
  - Stock rows are measured against their industry proxy (IHI, TAN, PHO, XLV*, XBI*, ROBO, HACK, COPX, NLR, PAVE, SOXX). The `*` marks proxies the manual itself calls imperfect.
  - Desk Edge adds "relative-return first" (`SI`:2049–2057).
- **Call outcomes:** HIT / PARTIAL HIT / FLAT-INCONCLUSIVE / FALSE POSITIVE / FALSE NEGATIVE / INVALIDATED.
  - The FP/FN thresholds (excess return ≤ −5% / ≥ +10%) are "rebuild defaults, not claimed hidden canonical values" (`SI`:673–684).

### 2.6 Learning governance (PROVEN, `SI`:688–877)

**Metrics:**

- Spearman rank IC (computed per cohort; horizons are never pooled).
- Top-quartile and top-decile hit rate, FP/FN rates and drawdown.
- Gem Velocity persistence, catalyst realization and stock-pick implementation hit rate.

**Champion / Challenger:**

- Promote only on multi-window rank **and** downside improvement, without more false positives.
- At most ±2 pp per factor per week; the regime overlay at most ±5 pp in total. Rollback if out-of-sample performance degrades.
- **Skill Lab** example states: shrinkage updates (SHADOW), revision breadth (SHADOW), group LASSO (DEFER until at least 100 matured observations).
- **Change Log:** 19 fields, including the IC, hit-rate, drawdown and FP deltas, plus a rollback trigger.

**Schedule (Vancouver time):**

- Learning Lab on Sunday at ~4 PM; Report on Sunday at ~7 PM; a monthly deep audit on the first Sunday; no daily recalibration (`SI`:856–877, 1563–1591).
- Apps Script triggers are "approximate within the hour".
- The local tab dates do not follow this schedule: 2026-08-26 was a **Wednesday** (INFERRED from the calendar; see §11, K13).

### 2.7 Regime engine (PROVEN, `SI`:880–907, 1332–1349)

- Inputs: Fed path, yields, liquidity and flows, breadth, factor leadership, small-cap participation, credit stress, volatility, rotation, commodities and fiscal policy.
- Outputs: label, confidence, supportive evidence, fragility evidence, and a bounded overlay.
- Example label (2026-08-30): "Risk-on / fragile transition", medium confidence.
- The regime is a qualitative LLM synthesis. The reference code is only a 3-way toy (`SI`:1332–1347).

### 2.8 Desk Edge Core v1.0 (from 2026-09-01) (PROVEN, `SI`:1926–2410; `MM`:1603–2189)

**Process vs prediction.** Process and risk controls are active immediately. Predictive signals stay in SHADOW until validated. The Champion weights are unchanged, and there is "no ninth factor" (`SI`:1935–2010).

**Desk Edge Score (DES, 0–10)** for top industries and finalists:

| Component | Weight |
|---|---|
| Expectations gap | 20% |
| Catalyst path | 15% |
| Revision/proof | 10 |
| Positioning | 10 |
| Liquidity/execution | 10 |
| Reaction function | 10 |
| Options distribution | 10 |
| Relative value/regime | 10 |
| Base-rate red team | 5 |

- A missing component is set to N/A, the remaining weights are renormalized, and confidence is lowered.
- DES "never overwrites archived Gem Score" (`SI`:2015–2033).
- **Deployment grades** (`SI`:2288–2294): `A / STRONG` (≥ 8.5), `B / DEPLOYABLE` (≥ 7), `C / PARTIAL-WATCH` (≥ 6), `D / DO NOT DEPLOY`, `RED / VETO` (hard veto).
- **Deployment gate example:** Gem 8.6 with DES 5.8 → "STRUCTURAL GEM / DO NOT CHASE" (`SI`:2035–2047).

**Sizing references** (process, not alpha):

- At most 10% of ADV for a normal entry; at most 5% for event or high-volatility names.
- Kelly fraction 0.10–0.25; confidence haircut `p_adj = 0.5 + λ(p − 0.5)` with λ = 0.25 / 0.5 / 0.75.
- Size on plausible gap loss for binary events (`SI`:2131–2165; `MM`:1968–2007).

**Hard vetoes** → `WATCH / NO DEPLOY` (`SI`:2167–2180; `MM`:2087–2110).

**Ledger extension:** 24 new fields, including DES, crowding state, 1D/3D/5D reaction, ADV20, ATR14, event-gap estimate, options-implied move and deployment grade.

- The rule: "Historical rows must not be backfilled … unless explicitly labeled reconstructed" (`SI`:2358–2384).

---

## 3. SF2601 — the stock finder

### 3.1 Purpose and inputs (PROVEN, `MM`:244–367)

**Purpose:** fresh-entry payoff from today, net of anti-chase and fragility penalties; "not a momentum leaderboard".

**Before scoring:**

- an eligibility and survival gate (distressed names go to a separate bucket);
- an adaptive company classification (11 classes);
- a company snapshot: price, market cap, EV, 6M/1Y/3Y returns, drawdown from peak, liquidity, catalyst window and runway.

**Four thesis layers:** Fundamental; Expectations/Valuation; Tape/Positioning; Timing/Execution.

### 3.2 Scores and three incompatible Final Gem formulas

**Visible scores**, each 0–10 (`MM`:369–398; `SB10` schema `scores`, 1693–1706):

- Final Gem, Parabolic Opportunity (future rerating), Entry Quality, Downside Protection, Proof/Confirmation.
- **Trap/Crowding Risk** (higher = more dangerous).
- Catalyst Quality and Valuation/Expectations.

| Formula | Where | Definition | Gates / overrides |
|---|---|---|---|
| **F1: "canonical composite"** | `MM`:400–424 (2026-09-01) | `AdjEntry = Entry − 0.35·PPP − 0.15·max(Trap−5,0)`; `Gem = 25% Parabolic + 20% AdjEntry + 15% Protection + 15% Proof + 15% Catalyst + 10% Valuation` | ±0.5 judgment override with a stated reason. Downside-anchor cap is unquantified (`MM`:450–463) |
| **F2: Stock Bro code** | `SB4`–`SB10` `applySF2601Math_` (`SB10`:2736–2772), identical v4 → v5.10 (whitespace-normalized hash) | `0.30 Parabolic + 0.30 Entry + 0.15 Proof + 0.10 Catalyst + 0.08 Valuation + 0.07 Protection − 0.06·max(Trap−5,0) − 0.10·PPP + Reset(0–0.3)` | Entry < 6.0 → cap 6.9; Protection < 4.5 → cap 7.4 |
| **F3: LLM-direct** | `SB1` (v1, Aug 26): the schema has `final_score`; no math function | the model writes the score | none |
| (SI2601 variant) | mini-SF2601 inside SI2601 | stock "gem" (0–10); formula not stated | presumably the SI2601 gates (Entry ≥ 7.5, Protection ≥ 6.0 for ≥ 8): UNVERIFIED |

**Worked check (PROVEN arithmetic on `R-SFABUS` p.1).** Inputs: Parabolic 7.7, Entry 5.4, Protection 6.6, Proof 6.8, Trap 5.6, Catalyst 7.2, Valuation 6.2, PPP 1.6.

- F2 gives **6.43 + reset bonus**, matching the published **6.5** if the bonus was 0.02–0.11.
- F1 gives **6.59** (rounds to 6.6).
- So the PDF is consistent with F2. Its file time (09:52) and the URL text left in its narrative point to Stock Bro v5/v5.1: the sanitizer only appears in v5.3 (INFERRED from file times and code).
- The **entry weight differs 30% vs 20%**, and the post-parabolic penalty differs **0.10 vs ~0.07 effective** between F1 and F2. The same inputs can therefore cross the 7.0 or 8.0 boundaries under one formula and not the other.

**Anti-chase bands differ.** The SF bands are 0–0.5 / 0.5–1.0 / 1.0–1.5 / 1.5–2.0 / 2.0–2.5 / 2.5–3.0 (`MM`:440–446); the SI2601 bands are listed in §2.3.

### 3.3 Verdicts, tactics and handoff (PROVEN)

- **Verdicts:** ENTER NOW / BUY PULLBACK / ACCUMULATE / WATCH / AVOID-REJECT (`MM`:498–505; prompt lock `SB10`:1462).
  - Samples also show "ACCUMULATE SMALL" (`R-SFSMR` p.1).
- **Tactical execution:** "1/3 initial position at attractive support · 1/3 on confirmation · 1/3 on catalyst / trend validation" (`MM`:507–514).
- **Rank stability:** re-rank under stressed assumptions (`MM`:516–525). The docx example "94 → 91 → 92" is on a /100 scale (`FM` §2.6).
- **Handoff to S2601:** why it ranked · fresh-entry read · biggest unresolved question · capital-structure issue · key catalyst · **"preliminary entry / invalidation"** (`MM`:527–536).
- **Desk Edge finalist fields:** Market-Implied Hurdle, Revision Direction, Relative Strength, Crowding State, Good-News-Fails flag, Catalyst Surprise, DES, Deployment Grade. "Never allow DES to rescue poor Entry or Protection" (`MM`:2054–2064).

### 3.4 Scale conflict

- **/10:** `MM` §III.6–7; Stock Bro history text "6.5/10" (`SB10`:1383–1385); samples `R-SFABUS` 6.5/10 and `R-SFSMR` 8.9/10.
- **/100:** the docx "SF2601 visible output — Gem Score /100" (`FM` §14.1) and its rank-stability example.
- PROVEN conflict (K2).

---

## 4. S2601 — the deep single-ticker engine

PROVEN, `MM`:540–950; `FL`; `SB10` schema 1847–2138.

**Layers:**

- data integrity; capital structure; financial quality; asset/liquidation; business/technology (biotech extension);
- institutional/insider; short interest; options; technicals; Fibonacci; wavelet/entropy (optional);
- Monte Carlo/bootstrap; backtest (objective rules only); catalyst map (confirmed/probable/speculative); red team.

**Forecast engine ("SAA-2024-3")** (`MM`:807–823; `FL`:418–449):

- exactly **14 days, 6 months and >6 months**;
- bull/base/bear probabilities summing to 100, target ranges, triggers and invalidations.
- Code renormalizes the probabilities if they do not sum to 100 (`SB10`:2840–2847).

**Gem /100 — 11 factors with default weights** (`MM`:825–859):

| Factor | Weight |
|---|---|
| Business/Tech | 12 |
| Balance Sheet | 10 |
| Valuation Dislocation | 12 |
| Growth Trajectory | 10 |
| Catalysts | 12 |
| Institutional/Insider | 8 |
| Technical | 10 |
| Macro | 6 |
| Asymmetric Upside | 10 |
| Capital Structure/Dilution | 5 |
| Fragility | 5 |

- Weights adapt by company type. **The LLM returns the weights and factor scores** (exactly 11, `SB10`:2077–2090). The code normalizes the weights to 100 and sums `weight × score/10` (`SB10`:2808–2829).
- For Fragility, 10 = *low* fragility (`SB10`:1478).

**Bands** (`MM`:861–868; `SB10`:2850–2858):

| Score | Class |
|---|---|
| 90–100 | Exceptional |
| 80–89 | High-Quality |
| 70–79 | Potential |
| 60–69 | Speculative/Watch |
| 50–59 | Weak |
| < 50 | Reject/Avoid |

**Gem stability:**

- The manual uses qualitative bull/base/conservative stress (`MM`:870–881; `FL`:516–540).
- The code sets High if the spread is ≤ 10, Medium if ≤ 20, otherwise Low (`SB10`:2831–2838).
- The institutional reports print "Medium-High" and "Medium-Low", values the code cannot emit (INFERRED: a different producer).

**Enter-Now overlay:** timing is separate from quality. The classes are Enter Now / Accumulate / Watch / Avoid (`MM`:883–894). Stock Bro's `timing_overlay` object carries the classification plus preferred, secondary and breakout entries and the invalidation (`SB10`:2103–2114).

**Header:** Gem XX/100 · Stability · Verdict · Risk (Low…Very High) · Asymmetry (Poor…Exceptional) (`MM`:913–920; `FL`:588–597).

**Tactical playbook:** preferred/secondary/breakout entry, invalidation, stop, T1/T2/T3, sizing, volatility risk, VaR, hedge, options structure (`MM`:896–911; `SB10`:2116–2133).

---

## 5. S2602 — one name, two different frameworks

| | `FM` (docx, August 2026) | `MM` (2026-09-01) |
|---|---|---|
| Name | "Opportunity + Entry Decision Framework", the flagship | "Common-Equity Calibration / False-Positive Suppression" |
| Score | **Opportunity 60 pts** (8 factors) + **Entry 40 pts** (8 factors) = Final /100, reconciled. A 90 Opportunity / 55 Entry setup should land "low-to-mid 70s" (`FM` §4.1–4.5, §6.3) | **12 factors × 0–10 → /100** with weights Moat 10, Proof 10, Earnings/FCF 10, Valuation after senior claims 10, **Capital Structure 12**, Expectations Gap 10, Catalyst 8, Institutional 6, Fresh-Entry 8, Technical 6, Macro 4, Fragility 6; ±2 pts adaptive (`MM`:1150–1174) |
| Penalties | explicit point penalties: dilution −3 to −15, accounting −5 to −20, etc. (`FM` §4.16) | verdict overrides: going concern, structural subordination, immediate financing, heroic dilution, undisclosed catalyst economics (`MM`:1187–1192) |
| EV hurdle | minimum expected upside by risk class: > 10 / 15 / 25 / 35% (`FM` §4.15) | not stated |
| Verdicts | ENTER NOW / ACCUMULATE / BUY PULLBACK / WATCH / AVOID (`FM` §4.18) | ENTER/BUY · ACCUMULATE — STAGED/SMALL · WATCH · AVOID FOR INSTITUTIONAL CAPITAL · SPECULATIVE WATCH ONLY (`MM`:1223–1230) |
| Pipeline | default SF2601 → S2602; S2601 is "legacy benchmark" (`FM` §12.2, status table) | SF2601 → S2601 → S2602 (`MM`:23–27); S2601 is "the broader engine" (`MM`:93–94) |

**Implications:**

- PROVEN: `R-ARRY` p.10 (Aug 29) already uses the September semantics: "S2601 81 vs S2602 78 … S2602 is the stricter calibration / common-equity decision layer".
- INFERRED: S2602 scores before about Aug 29 and after cannot be compared without a mapping study. The contract must carry `framework_version` / `formula_id`.
- Combination rules (`MM`:1285–1313):
  - large S2601/S2602 divergence (> 8–10 pts) must be investigated (`MM`:96–99);
  - "when in doubt, let S2602 constrain size" (`MM`:1310–1313).

---

## 6. "GEM": the meanings

| Meaning | Entity | Scale | Producer | Comparable with |
|---|---|---|---|---|
| SI2601 FINAL GEM SCORE | industry | 0–10, gated at 7.9 | weekly LLM run + formula | the same SI2601 version only |
| mini-SF2601 "Gem" | stock (top-3 industries) | 0–10 | weekly SI2601 run | unknown formula |
| SF2601 Final Gem | stock | 0–10 (/100 per `FM` §14.1) | F1, F2 or F3 (§3.2) | the same formula only |
| S2601 Gem Score | stock | /100 | LLM weights and scores + code sum | S2601 only |
| S2602 Gem Score | stock | /100 | two definitions (§5) | the same definition only |
| Desk Edge Score (DES) | industry or stock | 0–10 | from 2026-09-01 | DES only |
| Gem Velocity | industry | about ±1.5 | model output; no formula | — |
| "Gem Purity" / "GEM PURITY CAP"; "Business Quality" | stock | unknown | `TPL` slides 1, 2, 6, 10 and notes ("S2601 + Gem Purity Core v2.0") | **undocumented locally**, UNVERIFIED |

---

## 7. The Stock Bro Apps Script system

### 7.1 Version lineage (PROVEN from file headers, function hashes and file times)

The scoring schemas and math are **unchanged from v4 to v5.10**: the whitespace-normalized MD5 of `getSF2601Schema_`, `getS2601Schema_`, `applySF2601Math_`, `applyS2601Math_` and `validateReport_` is identical across all ten files from v4 to v5.10.

| Version | File time | Change |
|---|---|---|
| v1 `StockBro.gs` | Aug 26 19:26 | "SF2601 / S26-01", one synchronous call; LLM writes `final_score`; Stooq quant |
| v4 | Aug 27 08:35 | v4 schemas + deterministic SF2601/S2601 math; PDF-only; `reasoning: high` |
| v5 / v5.1 | 09:30 / 09:44 | S2601 consulting PDF via Google Slides; v5.1 drops to `reasoning: medium` |
| v5.3 | 10:05 | SF2601 Slides renderer; URL sanitizer |
| v5.4 async | 10:47 | background Responses + a 1-minute poll trigger |
| v5.6 / v5.7 | 11:24 / 12:04 | **six research "desks"** + final synthesis; cost-aware |
| v5.8 / v5.9 / v5.10 | 23:25 / 23:42 / Aug 28 00:07 | capacity waits; Document-Properties "evidence store"; TPM-safe 90 s cooldowns |

### 7.2 Runtime (PROVEN, `SB10`)

- **Inputs:** `RESEARCH CONSOLE` `B4` framework, `B5` ticker, `B6` market hint, `B7` notes; `B8 = RUN` via an installable onEdit trigger. Status cells `B9`–`B13`; the history appends from row 24 (header row 23) (`SB10`:21–22, 170–254).
- **Job state:** a JSON job in Document Properties; phases `research → research_cooldown → … → cooldown → synthesis` (+ `capacity_wait`); a 60-minute watchdog; a `pollStockBroJob` time trigger every minute (`SB10`:321–563, 1303–1344).
- **LLM:** `POST https://api.openai.com/v1/responses` with `background:true`, `store:true`, `tools:[web_search]`, `reasoning.effort: high`.
  - Desk output is capped at 6,500 tokens and an evidence packet of about 3,600 characters. Synthesis is capped at 16,000 tokens with a strict `json_schema` (`SB10`:858–980).
  - The API key is held in User Properties, never in the sheet (`SB10`:80–97).
- **Desks:**
  - SF2601: filings/capital; business/proof; industry/expectations/catalysts; ownership/shorts/options; anti-chase/technical/quant; valuation/red team/EV.
  - S2601: an analogous six (`SB10`:690–811).
  - Desks are told "Do not produce the final … score".
- **Rate limiting:** an HTTP 429 or TPM text parks the job for 65–180 s; 90 s between desks and before synthesis; one recovery for an output-token ceiling (`SB10`:1010–1181, 613–688).
- **Post-processing:**
  - the math (§3.2, §4);
  - `sanitizeNarrativeUrls_` strips URLs from prose (sources stay in `sources[]`);
  - `validateReport_` checks only identity/price, plus 11 factors and 3 horizons for S2601 (`SB10`:2140–2152, 2775–2799).
- **Quant snapshot** (`SB10`:3794–4118):
  - Stooq daily bars, 3 years; symbol suffix `.us` by default, `.ca` for TSX/Canada, `.uk` for LSE (`SB10`:3951–3959);
  - returns, max drawdown, volatility (20/60/1Y), ATR14, entropy, Haar high-frequency energy, bootstrap 14d/6m percentiles (**unseeded**), SMA 20/50/200, RSI14 (**simple average**, not the Wilder smoothing the manual names, `MM`:1360–1361), 52-week high/low and Fibonacci levels **computed from the 52-week range**.
  - It is recomputed at render time, so the PDF's quant numbers may differ from those the model saw (`SB10`:1368).
- **Outputs:**
  - PDF to folder `1pDU…`: Slides → PDF; temp deck trashed; name `{FW}-{TICKER}-yyyy-MM-dd-HHmm.pdf` (`SB10`:3001–3076).
  - History row: `[runTime, framework, ticker, market, DONE|ERROR, PDF link, "6.5/10" or "87/100", verdict, notes]` (`SB10`:1390–1396, 305–308).
  - **The parsed JSON, the six desk memos, the quant memo and the OpenAI response IDs are not persisted.** `cleanupJobArtifacts_` deletes the memos (`SB10`:1284–1301, 529); no code writes JSON to Drive.
  - Stock Bro does **not** write the Report Access row.

### 7.3 Renderer behaviours that corrupt PDF-derived data (PROVEN)

| Behaviour | Where | Effect on any PDF parser |
|---|---|---|
| `sbRange_`: a single number becomes `[0.95x, 1.05x]` | `SB10`:3757 | charts show a ±5% target band the model never gave |
| `sbProbability_`: unparseable text becomes **50** | `SB10`:3755 | charts can show 50% probabilities that do not exist |
| `numericFromText_`: the first two numbers are averaged | `SB10`:2675–2681 | range midpoints are invented |
| SF2601 scenario chart is `slice(0,3)`; key levels `slice(0,5)`; playbook `slice(0,4)` | `SB10`:3270–3274, 3209–3220 | rows are dropped (e.g. a 4-case scenario map) |
| All prices, targets, levels, returns and catalyst windows are **strings** | schemas `SB10`:1671–2138 | every level needs regex parsing; units and currency are implicit |

**PROPOSED:** never treat a PDF as the primary record when structured data could exist. Ask the operator to add an append-only JSON archive step to Stock Bro: write `report JSON + quant + desk memos + model + prompt hash + response IDs` beside each PDF.

- This is additive. It does not change SI2601 logic, which master prompt §10 forbids "silently" (`MP`:687).
- It needs operator approval.

---

## 8. What the sample reports contain (field-by-field)

### 8.1 Inventory

| Report | Framework / producer (INFERRED) | Reference price + stamp | Score | Verdict | Other headline fields |
|---|---|---|---|---|---|
| `R-ARRY` | S2601 / LLM session | $4.59, "FRIDAY CLOSE · AUG 28"; report Aug 29 | 81/100 | ACCUMULATE, STAGED | Stability Medium · Risk High · Asymmetry Attractive · "Timing: Early" · S2602 cross-check 78 |
| `R-ABUS` | S2601 / LLM session | $5.175, "LIVE PRICE · 12:32 ET"; Aug 27 | 87/100 | ACCUMULATE | Stability Medium-High · Risk High · Asymmetry Exceptional near the tender floor |
| `R-SMR` | S2601 / LLM session | $9.65, "LIVE PRICE · 11:48 ET"; Aug 27 | 69/100 | WATCH | Stability Medium-Low · Risk Very High · Asymmetry Attractive at lower entry |
| `R-SFABUS` | SF2601 / Stock Bro v5–v5.1 (sheet export) | $5.18; run 2026-08-27 09:46:44 | 6.5/10 | BUY PULLBACK | Entry 5.4; full score profile; PPP 1.6 |
| `R-SFSMR` | SF2601 / unknown generator (no `.gs` creates `__TEMP_StockBro…`) | $9.27, "26 Aug 2026 close" | 8.9/10 | ACCUMULATE SMALL | Parabolic 9.2 · Entry 9.3 · Protection 7 · Proof 8 · Trap 6.8 (no catalyst/valuation shown) |

### 8.2 S2601 institutional report fields (PROVEN; all three share a 10-page layout)

1. **Cover:** framework, company, ticker, one-line thesis, framing paragraph, reference price + time label, Gem /100, verdict.
2. **Executive:** four KPI cards (ARRY: market cap $707M, cash $307M, orderbook $2.5B, P/E 6.4x); class; stability, risk, asymmetry, timing; thesis; "likes / keeps conviction below"; **Decision** ("start small near $4.45–$4.70; add only after a $5.10 reclaim").
3. **Top of report:** dated company, macro and segment news with transmission channels.
4. **Business/financials:** guidance table; cash-quality and quality warnings.
5. **Capital structure/valuation:** cash, debt, preferred (ARRY $506.4M preferred); dilution map (SMR: ATM capacity $750M ≈ +18.1% shares); adjusted EV/EBITDA; analyst target "as anchor".
6. **Deep dive / catalysts:** a catalyst table with timing + Confirmed/Probable/Speculative; short interest (ARRY 19.3%, ABUS 9.37% and 15.1 days to cover); holders.
7. **Technical/quant:** RSI-14, ATR-14, 20D/60D realized volatility, 60D entropy, Fibonacci (ABUS: $4.99 / $4.71 / $4.48 / $4.24; extensions $5.98 / $6.78), trend-repair levels.
8. **SAA-2024-3 forecast:** a 14d / 6m / >6m bull/base/bear table, e.g. ARRY 14d 30% $5.20–5.90 · 45% $4.30–5.20 · 25% $3.65–4.30; bootstrap caveats.
9. **Playbook + red team:** setup · entry · invalidation · targets rows; sizing (ARRY "1/3 starter"; ATR ≈ 5.3%).
10. **Final verdict:** Gem, stability, verdict, risk, preferred entry, confirmation, base value, bull re-rate, primary catalyst, thesis killer, selected sources (numbered, with dates).

**Not present anywhere:** exchange, currency field, ISIN/CUSIP, report ID, model/version, as-of date separate from publication, horizon on entry levels.

### 8.3 SF2601 Stock Bro PDF fields (`R-SFABUS`, PROVEN)

- **Header strip:** price, market cap, Gem, Entry, verdict, one-line read (with raw URLs, a pre-sanitizer build).
- **Score profile:** 8 scores with interpretations.
- **Fresh-entry test:** 6M/1Y/3Y returns with their sources (aggregators: finance.yahoo.co.jp, chartexchange, financecharts), drawdown from peak, penalty, stage, read.
- **The four thesis layers;** expectations (priced in, marginal buyer/seller, trap condition, real confirmation).
- **Bull/Base/Bear map:** probability · target · upside/downside · triggers · risks, **with no horizon**.
- **Key levels:** Resistance $5.45 · Pivot $5.00 · Support $4.60 / $4.20 · "Line in sand" $3.50.
- **Catalyst map** with windows; risk matrix; **tactical playbook** (setup · action · level · risk control); bottom line; sources.

---

## 9. Concrete data-quality defects seen in the samples (PROVEN)

1. **Stale facts at publication.**
   - SF2601 ABUS (Aug 27, 09:46) treats the $230M tender as future ("Company plans up to ~$230M repurchases"; "accelerate adds if tender terms announced") (`R-SFABUS` pp.2–5).
   - S2601 ABUS on the same day says the Dutch-auction tender **began on Aug 24** (`R-ABUS` p.3).
   - That is a 3-day-old material event missed by web search.
2. **Contradictory invalidations within one report.** `R-SFABUS` gives "Line in sand $3.50" (p.3), "Invalidate on daily close <$4.10" and "Hard stop back below $5.10" (p.5).
3. **Contradictory levels across frameworks, same day.** The SF2601 hard stop (< $5.10) sits **above** the S2601 preferred accumulation zone ($4.95–$5.15) for ABUS.
4. **Opposite verdicts within 24 h.** SMR: SF2601 8.9/10 ACCUMULATE SMALL ($9.27) vs S2601 69/100 WATCH ($9.65).
5. **Scenario-count drift.** `R-SFSMR` uses four cases (Failure 25% / Base 35% / Bull 28% / Extreme 12%); the schema and renderer expect three.
6. **Source-tier slippage.** SF2601 return figures cite aggregators (tier 9) although the hierarchy puts market data at tier 3 (`MM`:110–119).
7. **Price-stamp ambiguity.** "LIVE PRICE · 12:32 ET" vs "FRIDAY CLOSE" vs Stock Bro's run time vs Stooq's last close. Four clocks and no field to separate them.

---

## 10. Data-quality and bias risks for Velocity

| Risk | Mechanism | Severity | Control (PROPOSED) |
|---|---|---|---|
| **Look-ahead** | re-running an LLM for a past date leaks later web content and training knowledge; ledger outcome fields are filled later in the same sheet; Desk Edge fields could be backfilled | High | only archived outputs with `known_at` ≤ decision time; capture byte hashes at first sight; `RECONSTRUCTED` records never enter evidence |
| **Survivorship** | only finished runs reach Report Access (errors only reach the console history); industries that drop out of the top 10 lose their history; delisted names are absent from "today's" universe (`MP` §34) | High | ingest the console history including ERROR rows; keep all ranks the weekly tab shows; a point-in-time security master |
| **Selection** | the operator chooses which tickers get S2601/SF2601 (ad hoc, interest-driven); reports exist because a name looked interesting | High | separate `origin` = SI2601-systematic vs operator-ad-hoc; evaluate only systematic cohorts for "SI2601 adds value" |
| **LLM hallucination / staleness** | judgment scores from web search; examples in §9 | High | cross-check price, market cap, share count and events against vendor data at ingest; flag `STALE_FACT` |
| **Rubric drift** | F1/F2/F3; S2602 redefined; Desk Edge (09-01); Gem Purity v2.0 (09-02); prompts changed at v5, v5.1, v5.3; the model is user-changeable | High | `framework_version` + `formula_id` + `core_versions` + producer on every score; compare only within a version; a mapping study before pooling |
| **Non-determinism** | sampling, search variance, unseeded bootstrap | Medium | test-retest study; store raw and normalized values |
| **Benchmark mismatch** | XBI and XLV proxies flagged as imperfect; stocks vs industry ETF | Medium | store the benchmark and a quality flag; recompute excess returns in Velocity from its own data |
| **Overlapping horizons** | weekly runs with 1M/3M/6M horizons overlap; two tabs 4 days apart (08-26, 08-30) | High (for stats) | non-overlapping cohorts or HAC/Newey-West errors; the unit is the run |
| **Clustering** | industries in one run share a regime; stocks share an industry ETF | High | cluster by run, then by industry (§13) |
| **Immutability by policy only** | the Sheets tab is editable; no hash | Medium | Drive revision audit in S2; hash on first ingest; `MUTATED` quarantine |
| **Timestamp ambiguity** | publication vs price stamp vs file time vs ingest | High | `published_at`, `as_of`, `known_at`, `ingested_at` are all required (§15.4) |
| **Liquidity of LLM-chosen names** | small caps (ARRY $707M; ABUS $1.0B), high short interest | Medium | Velocity eligibility gates (ADV, spread) before any use |
| **Multiple testing** | dozens of research fields × horizons × thresholds | High | pre-registered study registry; a hypothesis family per tape (V1 S183 lesson) |
| **Scale mixing in indexes** | the Report Access "Final Gem Score" column holds /10 and /100 values (INFERRED from the column list `MM`:1515–1524 + mixed report types) | Medium | never read a score without its report type → scale map |

---

## 11. Naming inconsistencies and conflicts (register)

| ID | Conflict | Evidence | Resolution (owner) |
|---|---|---|---|
| K1 | Master prompt "Mini-S2601 remains PROVISIONAL; only a full canonical S2601 counts as FULL VALIDATION" vs the manual's **mini-SF2601**. "Mini-S2601", "PROVISIONAL" and "FULL VALIDATION" occur in **no** local framework file | `MP`:3279–3283, 716–717; `SI`:20, 497–529 (19 mentions); `FM`, `MM`, `FL`, `SB10`: 0 | S2 (C5): find the definition (Drive `AGENTS.md`?); until then treat any mini layer as PROVISIONAL |
| K2 | SF2601 scale /10 vs /100 | §3.4 | S2: check Report Access values |
| K3 | SF2601 formulas F1 / F2 / F3 | §3.2 | per-record `formula_id`; never pool |
| K4 | SF2601 gates: none quantified (`MM`) vs code caps (Entry < 6 → 6.9; Protection < 4.5 → 7.4) vs SI2601 gates (≥ 8 needs Entry ≥ 7.5, Protection ≥ 6) | `MM`:450–463; `SB10`:2765–2766; `SI`:389–398 | record which gates applied |
| K5 | Reset bonus cap: SI2601 0.8 vs Stock Bro SF2601 0.3 vs `MM` SF2601 none | `SI`:350; `SB10`:1458, 2748 | per-formula bounds in the schema |
| K6 | Post-parabolic penalty weight (−0.35 in AdjEntry vs −0.10 in the final) and band cut-offs differ | `MM`:406–409, 440–446; `SB10`:2761; `SI`:323–327 | store the raw penalty + formula |
| K7 | S2602 two definitions | §5 | `framework_version` mandatory |
| K8 | S2602 verdict vocabularies differ | §5 | raw text + normalized stance (§14.4) |
| K9 | Pipeline order: SF2601 → S2601 → S2602 vs SF2601 → S2602 (S2601 "legacy") | `MM`:23–27; `FM` §12.2 | operator decision (S2) |
| K10 | Names: "S26-01" (v1 code); "SF2501 anti-chase discipline" (v4+ prompt); "SAA-2024-3" forecast engine | `SB1`:3, 168; `SB10`:1455; `MM`:807 | alias table in the contract |
| K11 | Gem Stability vocabulary: code High/Medium/Low vs reports Medium-High / Medium-Low | `SB10`:2835; `R-ABUS` p.2; `R-SMR` p.2 | free text + normalized enum |
| K12 | SI2601 action thresholds: band table (8.0–8.4 "Gem / emerging actionable") vs code (ENTER ≥ 8.5); extra labels "ENTER SMALL / RESEARCH NOW", "STRUCTURAL GEM / DO NOT CHASE", "WATCH / NO DEPLOY" | `SI`:441–446, 1191–1196, 999, 2045, 2180 | raw label + normalized stance |
| K13 | Cadence: schedule says Sunday; tabs `2026-08-26` (Wednesday) and `2026-08-30` (Sunday); TZ label `America/Los_Angeles` (SI) vs `America/Vancouver` (Stock Bro), same offset | `SI`:112–113, 856–871, 8; `SB10`:19 | S2: list every tab date |
| K14 | Horizons: SI2601 ledger 1W/1M/3M/6M; S2601 14D/6M/>6M; SF2601 scenarios none; `MM` learning loop "14-day scenario accuracy, 6-month progression" | `SI`:612–618; `MM`:807–823, 1565–1573 | `horizon_days` per field; null when absent |
| K15 | Source hierarchies differ (SI2601 9 tiers incl. industry bodies; SF/S 10 tiers) | `SI`:913–922; `MM`:110–119 | store the tier + hierarchy id |
| K16 | RSI: manual says Wilder; code uses a simple average | `MM`:1360–1361; `SB10`:4100–4118 | Velocity recomputes its own indicators |
| K17 | SI2601 rebuild code "not byte-identical"; Gem Velocity has no formula | `SI`:33–39, 550–553 | treat SI2601 numbers as observed outputs, never recompute |
| K18 | `TPL` names undocumented cores and metrics: "Gem Purity Core v2.0", "Business Quality", "Variant Edge", "GEM PURITY CAP", "PEAK-EARNINGS TRAP CHECK" | `TPL` slides 1, 2, 6, notes 1, 6 | S2: find the manuals |
| K19 | The ARRY report (Aug 29) uses September S2602 semantics before the 09-01 manual effective date | `R-ARRY` p.10; `MM`:4 | the version is inferred from content, not from the manual date |
| K20 | "Velocity" is also SI2601's "Gem Velocity" and V1's vault name | `SI`:546–563 | keep names distinct (C11) |

---

## 12. The independent evidence unit

**PROPOSED (INFERRED from structure):**

- **Unit = the weekly SI2601 run (cohort).**
  - All industries in a run are scored by one model call-set, under one regime label, against one market week. Their errors are correlated.
- **Second-level clusters:**
  - industry: the 2–3 mini stocks in an industry share an ETF factor;
  - stock: one ticker appears in several weeks.
- **Overlap:**
  - 1M/3M/6M horizons from consecutive weekly runs overlap 75–96%. Only non-overlapping cohorts, or HAC-corrected errors, count as independent.
  - Two tabs four days apart (08-26 and 08-30) overlap almost completely.
- **Ad-hoc single-ticker reports** (S2601/SF2601/S2602) are a separate population, chosen by the operator. They can calibrate levels and verdicts but must not be pooled with systematic weekly cohorts when asking "does SI2601 add value?".

---

## 13. Statistical power: "does SI2601 add value?"

INFERRED, computed with α = 0.05 two-sided and power 0.80, z-sum 2.80. These are assumptions to be replaced by measured variances in S8.

| Test | Assumption | Independent units needed | Calendar time |
|---|---|---|---|
| Industry rank IC (Gem vs next-period excess return), 10 industries per run | null SD of Spearman ≈ 1/√9 = 0.333 per run; non-overlapping 1W cohorts | IC 0.20 → 22 · **IC 0.10 → 87** · IC 0.05 → 349 | ≈ 0.4 / **1.7** / 6.7 years of weekly runs |
| Same, 12 industries | SD 0.302 | IC 0.10 → 71 | ≈ 1.4 years |
| Stock-pick basket alpha vs industry ETF (weekly returns) | tracking error 25–40%/yr | α 10%/yr: 49–126 years · α 30%/yr: 5.5–14 years | not provable in the build window |
| Top-quartile hit rate vs 50% | independent observations | 60% → 194 · 55% → 783 | at 2–3 independent obs/week: 1.3–6 years |
| **Paired level test** (SI2601/S2601 entry zone vs next-open entry, same candidate) | per-event difference SD 3–5%; 7 events/week; design effect 2.8 (ρ = 0.3) | effect 1% → 198–549 events · effect 0.5% → 791–2,198 | **28–78 weeks** (1%) · 113–314 weeks (0.5%) |
| Two-arm swing-trade comparison (SI2601 universe vs generic, unpaired) | per-trade SD 8–10% | effect 2% → 251–392 per arm · effect 1% → 1,005–1,570 per arm | years |

**Conclusions (INFERRED / PROPOSED):**

- A ≥ 95%-confidence claim that "SI2601 adds value" is **not attainable before the planned live-readiness review** (about May 2027; `02_…`).
  - Only a large effect (IC ≥ 0.15–0.20) could show up in about 40 runs.
- The most testable questions are **paired**: the same candidate and day, research level vs a simple rule.
  - That matches the operator's "buy at the right level" goal, and START_HERE's rule that every level rule must beat a next-open entry net of costs.
- Use anytime-valid sequential monitoring (V1's e-process method) so evidence can be read weekly without inflating false positives. Label all results **exploratory** until the pre-registered sample is reached.
- Ablations required by `MP` §37 and §81: SI2601 inclusion, rank, SF2601, Gem, Gem change, provisional vs full, S2602, and weekly persistence. Each is a separate hypothesis on one tape, so correct for multiplicity.

---

## 14. What the orchestrator can take from SI2601 for entry and exit levels

**Goal (operator, 2026-10-09, `../../../START_HERE.md`):** pick only SI2601-list stocks; swing trade over days to weeks; buy at the right level and sell at the right levels. **The orchestrator decides**, and the independent risk engine has the veto.

**Binding constraint:** research never places orders (`MP`:760–790). Every level below is an **advisory input** that the orchestrator must re-validate against its own market data.

### 14.1 Inventory of level and timing fields

Machine-readability key:

- **N** = a native number in the producer's JSON (but Stock Bro discards that JSON, so the archive is the PDF);
- **S** = a string in JSON (needs a parser);
- **C** = a sheet cell (format UNVERIFIED);
- **P** = prose in a PDF or manual only.

| # | Field | Framework / source | Type | Point-in-time reliability | Orchestrator use (PROPOSED) |
|---|---|---|---|---|---|
| L1 | Entry score (0–10), Protection (0–10) | SI2601 industry + mini stock (`SI`:257–264, 507–510); SF2601 `scores.entry/protection` (`SB10`:1696) | C / N | LLM judgment as of the run; moderate | priors on "is today a good entry"; gate-like feature only after ablation |
| L2 | Post-Parabolic Penalty (0–3), Stage, Trap/Crowding | SI2601 (`SI`:298–327, 280–292); SF2601 `anti_chase.post_parabolic_penalty`, `stage`, `scores.trap` (`SB10`:1711–1720) | C / N / S | judgment; stage is free text | **anti-chase constraint**: high penalty or "Late" means no market buy, pullback limit orders only; verify with Velocity's own extension metrics (distance to 50/200DMA in ATR) |
| L3 | Anti-chase returns (6M/1Y/3Y), drawdown from peak | SF2601 `anti_chase.return_*`, `drawdown_from_peak` (strings); Stock Bro quant `return_6m/1y/3y`, `max_drawdown_1y` (numbers, Stooq) | S / N | the LLM strings are stale-prone (aggregator-sourced); the quant numbers are deterministic but not archived | recompute from Velocity data; use the research values only for discrepancy flags |
| L4 | Verdict / action | SI2601 action (`SI`:427–446); SF2601 verdict; S2601 verdict + `timing_overlay.classification` (`SB10`:2103–2114); S2602 verdict | S | judgment; vocabularies differ (K8, K12) | normalized **research stance** = a permission ceiling (§14.4), never a trigger |
| L5 | Preferred / secondary / breakout entry | S2601 `timing_overlay.*_entry`, `playbook.*_entry` (`SB10`:2105–2120); reports, e.g. ARRY "$4.45–$4.70", ">$5.10 close", ">$5.90" (`R-ARRY` p.9) | S | tied to the reference price; stale after drift; LLM-chosen | candidate **buy zones / breakout triggers**; must match Velocity-computed support, ATR and liquidity |
| L6 | Invalidation, stop | S2601 `timing_overlay.invalidation`, `playbook.stop`, `forecast_layers[].invalidation`; SF2601 `playbook[].risk_control`, `key_levels` "line in sand"; mini-SF2601 "Invalidation / Main Risk" (prose) | S / P | **internally inconsistent** (§9 items 2–3) | candidate **stop / thesis-break levels**; when they conflict, use the tighter one for risk and log `LEVELS_INCONSISTENT`; Velocity's ATR or structure stop remains authoritative |
| L7 | Targets T1/T2/T3 | S2601 `playbook.target_1..3`; ARRY "$5.10 / $6.30 / $7.15"; ABUS "T1 $5.98, T2 $6.78" | S | LLM; often Fibonacci extensions | **trim/review points**, not hard exits; START_HERE wants winners to run to target or trail |
| L8 | "Do not chase" level | S2601 reports (ABUS "> $5.50 before tender resolves"); `TPL` notes 9 ("Use 'do not chase' zone") | P | report-specific | hard ceiling for new entries until re-validated |
| L9 | Support / resistance / pivot / Fibonacci | SF2601 `key_levels[]` (`SB10`:1769–1781); S2601 `technical.support/resistance/breakout/failure`, `fibonacci[]` (`SB10`:1944–1971); quant `fib_*` from the 52-week range | S / N | quant Fibonacci is deterministic (52w H/L), LLM levels are not | Velocity recomputes; research levels are features ("confluence with research level") |
| L10 | Scenario / forecast targets + probabilities | S2601 `forecast_layers` 14D/6M/>6M (probabilities **numeric**, targets strings); SF2601 `scenarios[]` (probability and target strings, **no horizon**) | N + S | probabilities are uncalibrated judgments; the code silently renormalizes | expected-return prior for the 14-day layer only after calibration (Brier/reliability on archived outcomes); SF2601 scenarios are not time-bound, so they are context only |
| L11 | Tranche plan (1/3 · 1/3 · 1/3) | SF2601 `MM`:507–514; ARRY "1/3 starter"; `R-SFABUS` p.5 | P | generic rule | the orchestrator's own staging policy can adopt it as a baseline challenger |
| L12 | Catalyst windows | SF2601 `catalysts[].window`; S2601 `catalysts_*[].timing`, `market_awareness`; SI2601 Catalyst Timing factor, Desk Edge catalyst path | S / C | dates are fuzzy ("Q3 2026", "H2 2026–H1 2027") | **event-risk calendar** input (avoid entering before binary events; size on gap loss); confirm dates with an earnings/event vendor |
| L13 | Horizon scores 3M/1Y/3Y/LT; ledger horizons 1W/1M/3M/6M | SI2601 (`SI`:245–249, 612–618) | C | judgment | sets the **expected holding window**: a swing trade lives inside 1W–1M (maybe 3M) |
| L14 | Gem Velocity, Delta Week, persistence | SI2601 (`SI`:532–563) | C | model output, no formula | trend-of-conviction feature; never a trigger |
| L15 | DES, deployment grade, crowding state, ADV20, ATR14, event-gap estimate, options implied move | Desk Edge (`SI`:2015–2047, 2358–2382) | C (UNVERIFIED) | from 2026-09-01 only | DES D or RED → no new entry; ADV/ATR/gap are checked against Velocity's own data |
| L16 | Sizing language (staged, small, ≤ 10% / 5% ADV, Kelly 0.10–0.25, gap-loss sizing) | `MM`:1968–2007; reports | P | generic | risk engine policy, not a research input |
| L17 | S2602 "Best Entry", "First Confirmation", EV hurdle by risk class | `MM`:1232–1244; `FM` §4.15 | P | definition drift | a stricter-framework constraint when present (`MM`:1310–1313) |
| L18 | Reference price + timestamp | every report cover; mini "Current Price"; Stock Bro `current_price` (string) and `as_of` (string) | S / P | **essential**; four clocks (§9.7) | anchors all level-validity checks (§14.3) |

### 14.2 Reliability verdict (INFERRED from §9 and §7.3)

- **Usable as priors:** S2601 entry zones, invalidations and targets with an explicit reference price; SI2601 Entry/Protection/Stage/penalty; Desk Edge grades.
- **Not usable directly:**
  - SF2601 scenario targets (no horizon);
  - any PDF-chart-derived number (synthetic ±5% bands, default 50%);
  - levels from a report whose reference price is more than ~1 ATR or more than ~5 trading days old (§14.3).
- **Never usable:** a research verdict as an order trigger (`MP` §12), or a level re-extracted from a regenerated (non-archived) report.

### 14.3 Validation the orchestrator must run (PROPOSED)

1. **Parse check:** low ≤ high; the currency matches the listing; numbers sit within ±60% of the reference price (otherwise flag a parse error).
2. **Freshness:** guidance expires at the first of these:
   - 10 trading days after `as_of`;
   - the price moving more than 2 × ATR14 (or more than 10%) from the reference price;
   - an earnings date, a corporate action or a material news event after `as_of`;
   - a newer assessment of the same framework.
   - These numbers are PROPOSED defaults, to be tuned only by pre-registered tests.
3. **Geometry:**
   - an entry zone below the current price means a limit/pullback order; above it means a breakout stop-entry only;
   - the stop must lie below the entry zone;
   - reward-to-stop at the first target must be at least the orchestrator's own minimum.
4. **Cross-framework consistency:** if frameworks disagree, use the most restrictive stance and the tighter stop, and log `FRAMEWORK_CONFLICT`. This follows "stricter framework constrains size", `MM`:1595.
5. **Market confirmation:** recompute 20/50/200DMA, ATR, support/resistance and liquidity from Velocity's own bars. A research level with no structural confluence is downgraded.
6. **Proof requirement:** each research-level rule enters live use only after it beats "buy at next open" net of costs in a pre-registered paired test (§13).

### 14.4 Normalized research stance (PROPOSED; carried as `research_stance`)

| Raw labels | Stance | Effect on the orchestrator |
|---|---|---|
| AVOID / REJECT, AVOID FOR INSTITUTIONAL CAPITAL, WATCH / NO DEPLOY, Desk grade D or RED | `NO_NEW_ENTRY` | blocks new entries; exits are unaffected |
| LATE / NO CHASE, STRUCTURAL GEM / DO NOT CHASE | `NO_CHASE` | pullback limit entries only, below the do-not-chase level |
| WATCH, WATCH / SELECTIVE, SPECULATIVE WATCH ONLY, EMERGING GEM | `WATCH` | no entry unless a later assessment upgrades it; may pre-compute levels |
| BUY PULLBACK | `BUY_PULLBACK` | limit entries inside the validated zone only |
| ACCUMULATE, ACCUMULATE — STAGED/SMALL, ENTER SMALL / RESEARCH NOW | `ACCUMULATE_STAGED` | staged entries allowed (tranche cap) if all gates pass |
| ENTER NOW, ENTER / BUY, ENTER / RESEARCH NOW (industry) | `ENTER_ALLOWED` | entry allowed if all gates pass; never forced |

---

## 15. Recommended ingestion design (PROPOSED)

### 15.1 Interface

- `ResearchProvider` (per `MP` §11) with `list_runs(since)`, `fetch_run(run_ref) -> RawArtifactSet`, `fetch_candidate_reports(window)`.
- Implementations:
  - `FileResearchProvider`: a local export folder, for tests and manual drops;
  - `GoogleDriveResearchProvider`: read-only Sheets + Drive scopes; reads the dated tabs, ledger, Report Access, console history and PDFs, and the JSON archive once it exists;
  - `ManualJSONProvider`: the operator pastes structured output.
- Velocity core sees only canonical `ResearchRun` / `ResearchCandidate` records (`09a` schema).

### 15.2 Pipeline

1. **Capture:** copy the raw bytes; record the Drive file ID, revision ID, `createdTime`, `modifiedTime`, `sha256` and retrieval time; store write-once.
2. **Parse:** prefer native JSON, then sheet cells, then PDF text (`parse_method` recorded).
3. **Normalize:** tickers, exchange, currency, scales, verdict → stance, levels → numeric bands.
4. **Validate:** schema, timestamps, version, duplicates, staleness, identity (`MP`:745–757).
5. **Emit** the canonical record and validation errors.
6. **Never mutate** prior records. Corrections become new records with `supersedes`.

### 15.3 Validation levels

- `UNVALIDATED`: an SI2601 industry-only mention, or an ad-hoc SF2601 screen.
- `PROVISIONAL`: a mini-SF2601 (or "Mini-S2601") stock check, or an SF2601 full report without S2601.
- `FULL`: a full canonical S2601 exists for that ticker, with `known_at` ≤ decision time and not expired.
- **Orthogonal flags:** `s2602_status` (NOT_RUN / CONVERGENT / DIVERGENT > 8–10 pts / VETO) and `desk_edge_grade`.
- These preserve `MP` §81 while recording that the local manuals say "mini-SF2601" (K1).

### 15.4 Timestamps (all ISO-8601 with offset)

| Timestamp | Meaning |
|---|---|
| `published_at` | when the producer says the output was finalized (tab date + run time; Report Access timestamp; Stock Bro `runTime`) |
| `as_of` | the market-data anchor (e.g. Friday close; "LIVE PRICE 12:32 ET") |
| `known_at` | the earliest time Velocity could have known it: the max of `published_at`, the Drive `createdTime` and the Report Access row time; for live operation, the ingest time. **Backtests use `known_at` + one bar.** A Sunday 7 PM run is tradable at Monday's open at the earliest |
| `ingested_at` | when Velocity captured it |

### 15.5 Staleness and freshness (PROPOSED defaults)

- An SI2601 run is **current** for 8 calendar days after `published_at`. After that it is stale and no new entries are taken from it (`MP` §11: "never trade from stale … research without an explicit approved fallback").
- Stock research (S2601/SF2601/S2602):
  - **thesis** fresh for 30 days, or until the next earnings or corporate action;
  - **levels** fresh per §14.3 item 2.
- Missing `as_of` → the guidance validity is `UNKNOWN`, and levels may be used only as features, never as order parameters.

### 15.6 Ticker → IBKR contract resolution

1. Parse `Ticker / Exchange` and the market hint (mini-SF2601 field; Stock Bro `B6`; "NYSE: SMR" style text).
2. Map the exchange to a MIC and currency (NASDAQ → XNAS/USD; TSX → XTSE/CAD). Stock Bro's convention is US unless "TSX/Canada" (`SB10`:3951–3959).
3. Query IBKR `reqContractDetails(Contract(symbol, "STK", "SMART", primaryExchange, currency))`. Accept only **exactly one** match whose long name is similar to `company_name`, then store `conId`.
4. Handle class shares (IBKR uses a space, e.g. `BRK B`), ticker reuse and post-reorganization issuers using S2602's legal-issuer check (`MM`:982–992).
5. Ambiguous or not-found results go to quarantine. There is no fallback guess.
6. Keep a dated `security_master` (`ticker` ↔ `conId` with an effective range) so historical runs resolve to the issuer at that time.
7. Identifier gap: no ISIN, CUSIP or FIGI appears in any local output. S2 should check whether any Drive artifact carries one.

### 15.7 Versioning

Every score carries:

- `framework`, `framework_version` (e.g. "SI2601 v2.1 Adaptive");
- `core_versions` (e.g. "Desk Edge Core v1.0", "Gem Purity Core v2.0");
- `formula_id` (§3.2, §5);
- producer `{system, version (e.g. "StockBro v5.10 TPM-SAFE"), llm_model, reasoning_effort, prompt_hash}`.

Rules:

- Comparisons, features and statistics are computed **within** a `formula_id` unless a mapping study exists.
- The contract has its own `contract_schema_version` (semver).

### 15.8 Duplicates, re-runs and stale runs

- `run_id` is deterministic: `{framework}:{published_date}:{producer}:{sha256[0:8]}`.
- Ingestion is idempotent by content hash.
- A same-day re-run (a different hash) gets a new run. The latest by `known_at` is `ACTIVE` and older ones are `SUPERSEDED`. Nothing is deleted.
- A Stock Bro console `ERROR` row becomes a run with `run_status = FAILED` (it counts in the denominator; it is never a candidate).
- A re-read with a changed hash for an "immutable" tab becomes `MUTATED`: quarantine and alert.
- A run older than its freshness window is ingested as history but flagged `STALE` for decisions.

---

## 16. Draft contract (`09a_…schema.json`)

- **Top level:** `ResearchPayload` = `{contract_schema_version, run, industries[], candidates[]}`. `$defs` are reusable for run-only or candidate-only payloads.
- **Annotations on every field:**
  - `x-status`: `OBSERVED` (seen in the local manuals, code or reports), `OBSERVED_RENAMED` (seen under another name), `DERIVED` (computed by Velocity) or `PROPOSED`;
  - `x-source`: where it was seen;
  - `x-drive-verify: true`: needs checking in Drive.
- **Trade guidance** sits under `candidates[].trade_guidance` with `advisory_only: true` (const). Levels are typed bands with provenance and validity.

---

## 17. Sprint 2: exact Google Drive verification list

**Report Access (spreadsheet `19SYuYQwOWj8XDm5O4cviyxY_sSZuu5f5MVaDbDeNOV0`, tab `Report Access`)**

1. Actual column headers and order vs `MM`:1517–1524 (Timestamp, Report Type, Ticker, Company Name, Market Cap, Industry, Final Gem Score, Report Link).
2. The Timestamp format and time zone, and whether it is the publication or upload time.
3. The distinct Report Type values (SF2601 / S2601 / S2602 / SI2601 / mini / comparison?).
4. Whether Final Gem Score mixes /10 and /100, and per type which scale.
5. Row count, first and last date, and the tickers covered.
6. Whether the market cap is a point-in-time snapshot (`MM`:1526–1528), and its basis (basic, economic or diluted).
7. Whether any rows were edited after creation (Sheets version history).

**Linked PDFs and folder `1pDUcXdubutif-5GhbYt3On3mLGXEa-uE`**

8. A count of PDFs by framework and month; every naming pattern (`{FW}-{T}-yyyy-MM-dd-HHmm`, `{T}_{FW}_Institutional_Report_{date}`, `__TEMP_…`).
9. Whether any JSON, desk memo or quant snapshot was ever saved beside PDFs.
10. The `createdTime`, `modifiedTime` and revisions of a representative sample, old and new, strong and weak outcomes, different industries (`MP`:3249–3253).
11. Whether S2602 PDFs exist, their dates, and which S2602 definition each uses (Opportunity/Entry vs common-equity, §5).
12. Whether "Mini-S2601" reports exist as distinct artifacts; what "full canonical S2601" means operationally.

**SI2601 workbook tabs**

13. The list of all dated weekly tabs, with **the earliest immutable run date** and cadence gaps (K13).
14. The cell layout of a weekly tab vs `SI`:1404–1450 (rows 4–14 top-10, columns A–R); whether cells are numeric or text.
15. The mini-SF2601 tables: fields, price, exchange, action vocabulary; which formula produced the stock Gem.
16. `SI2601 PERFORMANCE LEDGER`: header vs `SI`:569–600; row count; record-ID uniqueness; whether outcome fields are filled and by what process; whether the Desk Edge extension columns exist.
17. `SI2601 MODEL STATE`: the current weights and version; whether any change since v2.1 is logged.
18. `SI2601 SKILL LAB` and `CHANGE LOG`: entries and dates (rubric-drift timeline).
19. Revision history of every dated tab: was anything edited after its publication date?
20. `RESEARCH CONSOLE` history (rows 24+): the header row 23 labels; ERROR rows; model notes.
21. `APPS SCRIPT SETUP` (hidden): contents. Is the deployed Code.gs v5.10 or later? Which model is set in User Properties?

**Weekly Order and governance**

22. Locate the **Weekly Order** tab (it is not mentioned in any local file). Document its columns, its relation to SI2601 picks, and whether it records orders actually placed by the operator.
23. Drive `AGENTS.md`, framework updates and validation logs: the definitions of PROVISIONAL / FULL VALIDATION and Mini-S2601 (K1).
24. The manuals for "Gem Purity Core v2.0", "Business Quality" and "Variant Edge" (K18), and any SF2601 /100 rubric (K2).
25. Who or what runs the Sunday SI2601 jobs (a ChatGPT scheduled task? Apps Script?), with which model; is there a run log?
26. Any historical candidate lists, or industry or framework-comparison reports.
27. Whether any artifact carries ISIN, CUSIP or exchange codes.

---

## 18. Open questions for the operator

1. Which S2602 definition is current, and should older S2602 reports be re-labelled (§5)?
2. Is SF2601 /10 or /100 going forward (K2), and which formula is canonical (F1 or F2)?
3. May Stock Bro gain an append-only JSON archive (§7.3)? It is additive and changes no scoring.
4. Should ad-hoc single-ticker research enter the candidate universe, or only the systematic weekly SI2601 output (§10, selection bias)?
5. Is the Weekly Order tab a record of the operator's real trades (useful as a human-baseline arm)?

---

## 19. Master-prompt traceability

| Master prompt | Where answered here |
|---|---|
| §10 study the ecosystem; preserve provisional vs full | §§1–8, §15.3 |
| §11 canonical contract; ResearchProvider; validate schema, timestamp, version, duplicates, staleness, identity | §15, `09a` |
| §12 SI2601 is not an order signal | §14 (advisory only; stance is a ceiling) |
| §15 point-in-time; §34 survivorship | §1.3, §10, §15.4 |
| §37 ablation; §81 Drive / Report Access / PDF / Weekly Order audit | §13, §17 |
