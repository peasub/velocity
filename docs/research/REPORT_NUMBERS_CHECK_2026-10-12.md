# The reports' company numbers against SEC filings (2026-10-12)

- **By:** 💹 Ellis (financial analyst), S06-P08.
- **Inputs:** the 11 active BOT DATA runs (`~/velocity-data/botdata/archive`), SEC facts in `~/velocity-data/fundamentals.duckdb` (S05-P07), and each company's filing list from SEC EDGAR, fetched 2026-10-12.
- **Reproduce:** `.venv/bin/python scripts/check_report_numbers.py` (code: `velocity/research/report_check.py`, tests: `tests/velocity/test_report_check.py`).
- **Corrected 2026-10-29** after Juno's review (`docs/reviews/S06-P08_REVIEW_2026-10-15.md`): the headline, three gap reasons, the financing counts and two Limits lines claimed more than the table shows. See "Corrections (2026-10-29)" at the end. The text from here to there is left as written on 2026-10-12.

## In plain English
- **Where a report and a filing describe the same date, they agree within 1%,** most of them to the share or the dollar. That covers shares, cash and 12-month revenue for the 9 companies that file with the SEC. The small gaps are rounding, and AIRO's cash (−0.6%: the filing's figure includes restricted cash).
- **Four differences, each explained in the report itself:**
  - ABUS's shares: a tender offer retired 46M shares;
  - ARRY's cash: about $165M was paid for an acquisition on Aug. 31;
  - CODX's shares: a newer count from the September proxy;
  - UMAC's cash: the report adds investments and equity holdings.

  In each case the report used newer facts or a broader definition than the last filing. None is a reading error.
- **METX and RKV are not SEC filers.** TLX files under IFRS, so it has almost no tagged numbers. Their reports can't be checked this way.
- **Financing is frequent in the small names.** CODX made 9 money-raising filings in the year before its report, DFLI 8, ATLX and UMAC 2 each. Every report on a company with an active ATM program mentions it.
- **One formatting defect:** CODX's report prints a dollar amount as "$7.90138300000000004530420483206398785114288330078125M", a binary-float artefact of the report engine. Velocity doesn't read that field, but the engine owner may want to fix it.

## Method
- **Point in time:** each report is compared with what the filings showed when the report was generated: facts accepted by EDGAR before `generated_at_utc` (`FundamentalsStore.fact_history`). A later filing never counts against a report.
- **Fields:**

  | Field | From the filings |
  |---|---|
  | Shares | cover-page count (`dei:EntityCommonStockSharesOutstanding`), else the balance-sheet count |
  | Cash and investments | cash and equivalents (with restricted cash, when that is the only tag at the newest date), plus one short-term investment line at the same date |
  | Revenue, last 12 months | the fiscal year, or year to date + prior fiscal year − prior year to date, or four quarters in a row |
  | Debt | debt lines tagged at the balance-sheet date; INFERRED, never flagged, because companies tag debt in many ways |

  The newest balance across tags wins. Anything that ended more than 400 days before the report is stale and not used.
- **Flags** mark differences worth a look: shares over 5%, cash over 15%, revenue over 10%. They are judgment for a note, not a trading setting.
- **Financing filings:** registration statements (S-1, S-3, S-3ASR, F-1, F-3 and amendments), prospectus supplements (424B2 to 424B7; an ATM sale files 424B5), and 8-K item 3.02 (unregistered equity sale), in the 365 days before the report.
- **Labels:** figures read from tagged filings, with their accession numbers below, are PROVEN. Debt is INFERRED. Explanations quoted from a report are PROVEN as what the report says, not as facts about the company.

## Results
| Stock | Report (UTC) | Shares: report vs filing | Cash + investments | Revenue, last 12 months | Debt (INFERRED) | Financing filings in the year before |
|---|---|---|---|---|---|---|
| ABUS | 2026-10-07 05:22 | 153,280,000 vs 197,847,835 (-22.5% FLAG) | n/a vs $92.62M | n/a vs $181.72M | $0 vs $0 | none |
| AIRO | 2026-10-08 01:25 | 31,555,917 vs 31,555,917 (+0.0%) | $25.85M vs $26.00M (-0.6%) | $106.64M vs $106.64M (+0.0%) | $6.84M vs $1.35M (+405.5%) | none |
| ARRY | 2026-10-07 03:50 | 154,007,692 vs 154,007,692 (+0.0%) | $142.30M vs $307.30M (-53.7% FLAG) | $1,185.01M vs $1,185.01M (+0.0%) | $670.00M vs $657.75M (+1.9%) | 8-K 2026-07-16 |
| ATLX | 2026-09-30 17:43 | 30,099,805 vs 30,099,805 (+0.0%) | $36.09M vs $36.09M (+0.0%) | n/a vs $109,897 | $10.05M vs n/a | 424B5 2025-12-08, 424B5 2025-12-12 |
| CODX | 2026-10-07 04:25 | 7,010,298 vs 6,252,319 (+12.1% FLAG) | $3.65M vs $3.65M (+0.0%) | $721,387 vs $721,386 (+0.0%) | $0 vs n/a | 9 filings; latest: S-3 2026-05-28, 424B5 2026-07-27, 8-K 2026-07-31, S-3 2026-08-24 |
| DFLI | 2026-10-05 18:55 | 14,978,803 vs 14,978,803 (+0.0%) | $6.28M vs $6.28M (+0.0%) | $51.89M vs $51.89M (+0.0%) | $18.87M vs $18.87M (+0.0%) | 8 filings; latest: 8-K 2025-10-20, 8-K 2025-11-05, 424B5 2026-01-30, 8-K 2026-07-31 |
| METX | 2026-10-07 04:52 | no SEC filer under this ticker | | | | |
| PACB | 2026-10-05 03:14 | 310,810,000 vs 310,830,759 (-0.0%) | $236.87M vs $236.87M (+0.0%) | n/a vs n/a | $641.00M vs n/a | S-3ASR 2026-02-25 |
| RKV | 2026-10-04 23:36 | no SEC filer under this ticker | | | | |
| TLX | 2026-09-30 19:35 | 339,785,939 vs 338,777,049 (+0.3%) | $361.15M vs n/a | n/a vs n/a | n/a | none |
| UMAC | 2026-09-29 01:01 | 49,956,505 vs 49,956,505 (+0.0%) | $316.37M vs $277.10M (+14.2%) | n/a vs $31.85M | $0 vs n/a | 424B5 2026-03-19, 424B5 2026-03-20 |

**Sources, per stock:**

- **ABUS** (CIK 1447028, run `20261007T052257Z_ABUS_S2601`): shares 2026-08-10 from EntityCommonStockSharesOutstanding 0001447028-26-000045; cash 2026-06-30 from CashAndCashEquivalentsAtCarryingValue 0001447028-26-000045 + AvailableForSaleSecuritiesDebtSecuritiesCurrent 0001447028-26-000045; debt 2026-06-30 from LongTermDebt 0001447028-26-000045; revenue_ttm 2026-06-30 from Revenues 0001447028-26-000045 + 0001447028-26-000017 - 0001447028-26-000045. Report's ATM/shelf text: "No current ATM financing requirement is assumed in the run; settlement-derived capital and reduced burn materially reduce near-term external-funding dependence."
- **AIRO** (CIK 1927958, run `20261008T012535Z_AIRO_S2601`): shares 2026-08-10 from EntityCommonStockSharesOutstanding 0001493152-26-037753; cash 2026-06-30 from CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents 0001493152-26-037753; debt 2026-06-30 from LongTermDebtCurrent 0001493152-26-037753 + ShortTermBorrowings 0001493152-26-037753; revenue_ttm 2026-06-30 from Revenues 0001493152-26-037753 + 0001493152-26-014116 - 0001493152-26-037753. Report's ATM/shelf text: "No active incremental ATM confirmed by the evidence cutoff; recheck prospectus/filings before capital deployment."
- **ARRY** (CIK 1820721, run `20261007T035059Z_ARRY_S2601`): shares 2026-07-31 from EntityCommonStockSharesOutstanding 0001628280-26-053517; cash 2026-06-30 from CashAndCashEquivalentsAtCarryingValue 0001628280-26-053517; debt 2026-06-30 from LongTermDebtCurrent 0001628280-26-053517 + LongTermDebtNoncurrent 0001628280-26-053517; revenue_ttm 2026-06-30 from RevenueFromContractWithCustomerExcludingAssessedTax 0001628280-26-053517 + 0001820721-26-000008 - 0001628280-26-053517. Report's ATM/shelf text: "No active ATM was used as a current funding assumption in this run; no active common ATM was independently verified before the source cutoff."
- **ATLX** (CIK 1540684, run `20260930T174340Z_ATLX_S2601_v1.2`): shares 2026-08-10 from EntityCommonStockSharesOutstanding 0001493152-26-038358; cash 2026-06-30 from CashAndCashEquivalentsAtCarryingValue 0001493152-26-038358; debt n/a from no debt line tagged at that date; revenue_ttm 2026-06-30 from Revenues 0001493152-26-038358 + 0001493152-26-038339 - 0001493152-26-038358. Report's ATM/shelf text: "2025 Form S-3/ATM permits additional common issuance; 2.185M shares raised $11.3M net in H1 2026. Remaining capacity after June 30 was not independently reconst"
- **CODX** (CIK 1692415, run `20261007T042508Z_CODX_S2601`): shares 2026-08-11 from EntityCommonStockSharesOutstanding 0001493152-26-037762; cash 2026-06-30 from CashAndCashEquivalentsAtCarryingValue 0001493152-26-037762; debt n/a from no debt line tagged at that date; revenue_ttm 2026-06-30 from RevenueFromContractWithCustomerExcludingAssessedTax 0001493152-26-037762 + 0001493152-26-014158 - 0001493152-26-037762. Report's ATM/shelf text: "July 27 prospectus allows up to approximately $7.90138300000000004530420483206398785114288330078125M of common sales through Maxim at a 3% commission, subject t"
- **DFLI** (CIK 1847986, run `20261005T185500Z_DFLI_S2601`): shares 2026-08-11 from EntityCommonStockSharesOutstanding 0001493152-26-037994; cash 2026-06-30 from CashAndCashEquivalentsAtCarryingValue 0001493152-26-037994; debt 2026-06-30 from LongTermDebt 0001493152-26-037994; revenue_ttm 2026-06-30 from Revenues 0001493152-26-037994 + 0001493152-26-013635 - 0001493152-26-037994. Report's ATM/shelf text: "$50M ATM launched Jan. 30, 2026; $0.829M net sold in H1 plus ~$0.148M after quarter through Aug. 11 disclosure. Program remains a material financing channel."
- **PACB** (CIK 1299130, run `20261005T031416Z_PACB_S2601_v1.4`): shares 2026-07-31 from EntityCommonStockSharesOutstanding 0001299130-26-000122; cash 2026-06-30 from CashAndCashEquivalentsAtCarryingValue 0001299130-26-000122 + ShortTermInvestments 0001299130-26-000122; debt n/a from no debt line tagged at that date; revenue_ttm n/a from no recent twelve months tagged. Report's ATM/shelf text: "Not relied upon in the frozen scoring evidence; no unverified ATM capacity was used as an analytical input."
- **TLX** (CIK 2007191, run `20260930T193508Z_TLX_S2601_v1.2`): shares 2025-12-31 from EntityCommonStockSharesOutstanding 0001140361-26-010554; cash n/a from no recent tagged cash; revenue_ttm n/a from no recent twelve months tagged. Report's ATM/shelf text: "Telix has financing capacity including prior ATM/convertible structures; this run does not treat unused capacity as issued shares. Exact post-transaction future"
- **UMAC** (CIK 1956955, run `20260929T010105Z_UMAC_S2601`): shares 2026-08-06 from EntityCommonStockSharesOutstanding 0001683168-26-006016; cash 2026-06-30 from CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents 0001683168-26-006016 + OtherShortTermInvestments 0001683168-26-006016; debt n/a from no debt line tagged at that date; revenue_ttm 2026-06-30 from Revenues 0001683168-26-006016 + 0001683168-26-001730 - 0001683168-26-006016. Report's ATM/shelf text: "ATM was used in May 2026 to sell 2.0M shares at $30 for $60M gross / ~$58.2M net; remaining capacity was not reconstructed in this run."

## The four flags
1. **ABUS shares, report 153.28M vs 197.85M on the Aug. 10 cover page (−22.5%).**
   - The report says: "Basic shares use an approximate post-tender public-market-data count of 153.28M after 46M shares were accepted for cancellation".
   - 197.85M − 46M = 151.85M, so the report's figure is consistent within 1% (INFERRED).
   - The tender closed after the last filing, so the filing can't show it yet.
2. **ARRY cash, report $142.30M vs $307.30M at June 30 (−53.7%).**
   - The report says: "Reported June cash was $307.3M; the AWM closing used approximately $165M cash on Aug. 31. The resulting ~$142.3M pro forma cash is not a reported quarter-end balance".
   - $307.30M − $165.00M = $142.30M exactly (PROVEN arithmetic).
3. **CODX shares, report 7.01M vs 6.25M on the Aug. 11 cover page (+12.1%).**
   - The report uses "7,010,298 shares referenced by the Sep. 2026 preliminary proxy", a newer count.
   - CODX filed 9 financing documents in the year, including a 424B5 on Jul. 27 and an S-3 on Aug. 24, so a rising share count fits (INFERRED).
4. **UMAC cash, report $316.37M vs $277.10M at June 30 (+14.2%, under the flag after counting short-term investments).**
   - At June 30 UMAC tagged:
     - cash with restricted cash, $229,598,776;
     - other short-term investments, $47,500,000;
     - equity securities at fair value, $39,273,449.
   - Their sum is $316,372,225, the report's figure exactly (PROVEN arithmetic).
   - The report counts equity holdings as investments; this check does not.

## Smaller differences, not flagged
- **AIRO debt:** the report says $6.84M; tagged debt lines say $1.35M. The report's text adds a $5.49M Danske overdraft, which AIRO tags under no debt concept this check reads (INFERRED).
- **ARRY debt:** the report says $670M of convertible notes; the tagged carrying amount is $657.75M. That is face value against carrying value after issue costs (INFERRED).
- **PACB revenue:** PACB tags quarters and years to date but no full year in this store, so no 12-month figure can be built. It shows "n/a" rather than a guess.

## Limits
- Companies that are not SEC filers (METX, RKV), or file under IFRS (TLX), can't be checked against US-GAAP tags.
- A company with two share classes on one cover date would show only one class (the store keeps one value per period). None of the 11 runs is affected.
- Going-concern language and the remaining capacity of an ATM program are not in tagged data. They need the filing text and are not checked here.
- Only reports with numeric fields are compared. A field the report leaves empty shows "n/a vs …".

## For Quinn: hypotheses to pre-register (PROPOSED; nothing here is used in a decision)
1. **Financing overhang:** small caps with an ATM sale (424B5) or an unregistered equity sale (8-K 3.02) in the 90 days before entry have worse 20-day returns than matched controls.
   - Needs the broad universe's filing lists (one EDGAR request per company) and S05-P08's survivorship weights.
2. **Report freshness:** a report whose share count or cash differs from the last filing *without* naming a newer event is lower-quality evidence.
   - Too few runs today (0 of 11 such cases) to test.
   - Worth re-running as BOT DATA grows.

## Corrections (2026-10-29)
- **By:** 💹 Ellis, after Juno's review of 2026-10-15 (must-fix 1 and 2). Dated corrections, not a rewrite: the text above is unchanged.
- **Inputs:** this note's own table and Sources list, and the code. Nothing was re-run. The reports and the SEC store are on the operator's Mac, and SEC EDGAR is blocked from the cloud session that wrote this (the proxy refused `data.sec.gov` and `www.sec.gov`, 2026-10-29).

### 1. How much was compared (corrects "In plain English", first bullet)
- **The pairs (PROVEN, a recount of the table above):**
  - 9 SEC filers × 3 compared fields (shares, cash, 12-month revenue) = 27 report-and-filing pairs. Debt is not in the count: it is INFERRED and never flagged.
  - **20 pairs were compared:** 16 agree within 1%, and 4 differ.
  - The 4 that differ are the three FLAGs (ABUS shares −22.5%, ARRY cash −53.7%, CODX shares +12.1%) and UMAC's cash (+14.2%, under the 15% flag).
  - **7 pairs could not be compared:**
    - ABUS cash and revenue, ATLX revenue and UMAC revenue: the report side shows n/a. The field was empty or not a JSON number; the 2026-10-12 script did not say which (see 5).
    - PACB revenue: no twelve months could be built from the store.
    - TLX cash and revenue: nothing usable in the store (see 3).
- **By field:** shares for 9 of 9 companies, cash for 7 of 9, revenue for **4 of 9** (AIRO, ARRY, CODX and DFLI). "That covers shares, cash and 12-month revenue for the 9 companies" claimed more than this.
- **"Where a report and a filing describe the same date" is INFERRED.** The code knows no date for a report's figure, only for the filing's. For example, TLX's +0.3% compares a cover-page count dated Dec. 31, 2025 with a report generated on Sept. 30, 2026. Corrected line: the 16 compared pairs agree within 1%. That they describe the same date is INFERRED.

### 2. The four differences (corrects "None is a reading error")
- That the report used newer facts or a broader definition is **INFERRED**. It rests on the reports' own explanations, quoted under "The four flags": ABUS's tender-offer result, ARRY's acquisition payment, CODX's proxy count and UMAC's equity holdings.
- The filings those explanations cite (the tender result, the September proxy, the acquisition closing) were not read.
- The arithmetic in "The four flags" stays PROVEN as arithmetic on the printed figures.
- **One input is unsourced (UNVERIFIED):** UMAC's $39,273,449 of equity securities has no tag or accession here (Juno's note 14).

### 3. Why three companies were not checked (corrects "In plain English", third bullet, and Limits, first line)
- **TLX:** "almost no tagged numbers" was the wrong reason.
  - Velocity's SEC loader keeps only the `us-gaap` and `dei` taxonomies (`velocity/data/sources/sec.py`, `facts`), so nothing Telix tags under IFRS (`ifrs-full`) reaches the store. The store holds 3 TLX facts in 1 concept (`SEC_COVERAGE_2026-10-12.md`). PROVEN from the code and that note.
  - That Telix tags its statements under `ifrs-full` is INFERRED: it is an IFRS filer, and this was not looked up.
- **METX and RKV:**
  - They are Canadian-only listings, never tradable by Velocity. PROVEN: `docs/DECISIONS.md`, ADR-009 evidence ("GREY, METX and RKV are Canadian-only"), from the read-only universe check of 2026-10-12; D1.
  - "Not SEC filers" is **INFERRED**. The only evidence is that the SEC ticker list fetched on 2026-10-12 has no such ticker. A Canadian issuer that files with the SEC is listed under its US ticker, such as an OTC symbol, if it has one. Whether either files under another ticker is UNVERIFIED.

### 4. Financing (corrects "In plain English", fourth bullet)
- **"9 money-raising filings" (CODX; DFLI 8, ATLX and UMAC 2) counted the wrong things in two ways (PROVEN from the 2026-10-12 code):**
  - it counted registrations and their amendments (S-1, S-3 and /A), which register money but raise none;
  - it missed financing forms: the 424B1 and 424B8 prospectuses; the F-3ASR, S-1MEF, S-3MEF, F-1MEF, F-3MEF and F-10 registrations; and foreign issuers' 6-Ks.

  So the counts are a **lower bound of financing filings**, not a count of money raised. TLX's "none" is weak evidence: a foreign issuer reports a sale on a 6-K, which was never counted.
- **"Every report on a company with an active ATM program mentions it" is INFERRED.** "Active" was read from 424B5 filings, and a 424B5 can be a one-off shelf takedown rather than an ATM. The four companies with a 424B5 in the year (ATLX, CODX, DFLI, UMAC) all have ATM text in the report (Sources above).
- **Since 2026-10-29 the check counts filings by kind:**
  - sale: 424B1 to 424B8, Form D, 8-K item 3.02;
  - registration;
  - debt: 8-K item 2.03;
  - 6-K to read.

  The full form list, and what it leaves out, is in `velocity/research/report_check.py`. Not re-run (UNVERIFIED until a local run).

### 5. Limits, corrected
- **Two share classes (corrects the second Limits line):**
  - "The store keeps one value per period" was not what the code does. The store keeps every row. `fact_history` returns one row per period, and when one filing gives a date two values, the one returned depended on load order (Juno's should-fix 7, PROVEN by her probe).
  - Since 2026-10-29 such a figure shows "several values on one date" and is not compared (`FundamentalsStore.fact_values`).
  - "None of the 11 runs is affected" is **UNVERIFIED**. The query to run on the Mac is below.
- **"n/a" (corrects the fourth Limits line):** "n/a" showed for an empty field and also for a number written as text, because the contract's numbers are JSON numbers. Since 2026-10-29 the table says which: missing, null, or text.
- **A report without a company name** was compared with whichever company holds its ticker today. Since 2026-10-29 it is not compared (fail closed). Whether any run in this note lacked a name is UNVERIFIED: the table does not show the report's name. The re-run settles it.
- **A revenue tag switch** could compare an older fiscal year and flag it (Juno's should-fix 3). Since 2026-10-29 the two revenue tags are merged when they agree on a period they share (INFERRED). Twelve months that end before the newest period the filings reach show "older period" and are never compared. No effect on this note: every revenue figure in the Sources ends on 2026-06-30 (PROVEN from the Sources list).
- **Going concern, convertibles and warrants (task 2; Juno's must-fix 2; corrects the third Limits line):**
  - On 2026-10-12 none of these was checked. Only the report's ATM/shelf text was printed beside the financing filings, and convertible notes appeared only as INFERRED debt lines.
  - Since 2026-10-29 the check reads the newest original 10-K, 10-Q, 20-F or 40-F public before each report. It finds going-concern, convertible, warrant and ATM language in it, and sets each beside the report's `capital_structure` field, or any mention in the report's text. "Filing only" means the filing has the language and the report does not mention it.
  - A match is text for a person to read, never a conclusion: a filing can say that substantial doubt was alleviated.
  - **Not run on the real inputs: UNVERIFIED.**
- **Not checked at all:** the remaining capacity of an ATM program, the terms of convertibles and warrants (conversion and exercise prices, amounts), and cash runway.
- **Debt can count one set of notes twice** (`LongTermDebt` plus `ConvertibleNotesPayable` for the same notes). It is also read only at the cash date. It is INFERRED and never flagged, so no flag above depends on it (Juno's note 8).

### 6. For Quinn (corrects hypothesis 1; PROPOSED)
- The financing-overhang event must be fixed from the form list before any data is seen. Proposed: a "sale" filing (424B1 to 424B8, Form D, or 8-K item 3.02) in the 90 days before entry.
- Registrations are a separate event (capacity, not cash). 6-Ks stay out unless read.
- Quinn pre-registers it (`.claude/skills/velocity-study`). Nothing here is used in a decision.

### 7. What a local session must re-run (on the Mac, with the SEC contact in local settings)
1. **The check, as a new dated note** (the script refuses to overwrite this one). Run it on the runs listed here:

   `.venv/bin/python scripts/check_report_numbers.py --runs 20261007T052257Z_ABUS_S2601 20261008T012535Z_AIRO_S2601 20261007T035059Z_ARRY_S2601 20260930T174340Z_ATLX_S2601_v1.2 20261007T042508Z_CODX_S2601 20261005T185500Z_DFLI_S2601 20261005T031416Z_PACB_S2601_v1.4 20260930T193508Z_TLX_S2601_v1.2 20260929T010105Z_UMAC_S2601 --out docs/research/REPORT_NUMBERS_CHECK_<date>.md`

   - Add METX's and RKV's run IDs from the archive: this note does not list them.
   - Then a run without `--runs`, for the runs active that day.
   - The new note gives task 2's answer, the dilution-language table, and the n/a reasons.
2. **Two share classes:** `SELECT cik, period_end, accession, count(DISTINCT value) AS n FROM sec_fact WHERE concept = 'EntityCommonStockSharesOutstanding' AND cik IN (1447028, 1927958, 1820721, 1540684, 1692415, 1847986, 1299130, 2007191, 1956955) GROUP BY ALL HAVING n > 1`. No row at the accessions in the Sources above backs "none of the runs is affected".
3. **PACB revenue (Juno's note 13):** `SELECT concept, period_start, period_end, value, accession FROM sec_fact WHERE cik = 1299130 AND concept LIKE 'Revenue%' AND period_end >= DATE '2025-01-01' ORDER BY ALL`. This shows whether a third tag holds the year, such as `RevenueFromContractWithCustomerIncludingAssessedTax`.
4. **UMAC's equity securities (Juno's note 14):** `SELECT concept, value, accession FROM sec_fact WHERE cik = 1956955 AND period_start IS NULL AND period_end = DATE '2026-06-30' AND value = 39273449`. This gives the tag and accession for the PROVEN arithmetic.

### 8. Round-2 additions (2026-10-29)
- **By:** 💹 Ellis, after Juno's round-2 review (`docs/reviews/S06-P08_REVIEW_ROUND2_2026-10-29.md`). Dated additions: the text above, from 2026-10-12 and in sections 1 to 7, is unchanged. Nothing was re-run (SEC EDGAR is blocked from the cloud). The code changes below are PROVEN by tests (`tests/velocity/test_report_check_round2.py`); their results on the real inputs are UNVERIFIED until the local run.
- **A report's "no" is no longer a mention (R2-1; adds to section 5's definition of "filing only"):**
  - Until now, a report that denied a term counted as mentioning it, so the row read "both". The four ATM texts quoted in Sources above (ABUS, AIRO, ARRY and PACB) all deny an ATM in some form, and each read "both" against a filing with ATM language.
  - The report side now has a third state. When the report's words deny the term, the row reads "filing only (report says none)", or "neither (report says none)" when the filing has no match. The words deny it when they start with a denial ("No current ATM…", "None", "Not relied upon…", "n/a"), or when no, not, none, nil, never or without stands within four words of the term in the same clause ("No going-concern doubt is disclosed").
  - The four quoted texts now read "report says none". The five other quoted ATM texts (ATLX, CODX, DFLI, TLX and UMAC) still read "both".
  - The rule leans towards "says none" on purpose. A wrong "says none" puts a row in front of a reader; a wrong "both" would hide the case task 2 exists to find.
- **A match is text to read, not a finding (R2-1):**
  - A row is a finding only after a person has read the filing's and the report's words (the script quotes both under Sources) and classified it by hand: covered, denied, boilerplate or a real miss, with an evidence label. The script now prints this rule above the table, so the local run's note carries it.
  - A filing match can be boilerplate or a denial as well: "concluded that substantial doubt does not exist" (ASC 205-40), "convertible debt instruments" (ASU 2020-06), "did not have any warrants outstanding".
  - "Neither" means "not found in the filing's main document": exhibits are not read (finding 2). A 40-F keeps its content in exhibits, so a 40-F row now reads "exhibits not read: not checked". Some 10-Ks put their statements in Exhibit 13 (INFERRED from EDGAR practice), so "neither" can still hide a mention there.
  - A periodic report accepted after the report's evidence cutoff, but before the report was generated, is marked "(after the report's evidence cutoff)": the report's author could not have read it (finding 6).
- **Patterns (finding 4):** convertible language now allows up to three words before the instrument ("convertible senior secured notes"), and also finds loans and "exchangeable" notes. "Represent and warrant" no longer counts as a warrant.
- **Financing kinds (finding 5; corrects the "sale" list in section 4):**
  - 424B3 and 424B7 are now "resale or supplement", not "sale". Either is often a resale by holders, or the supplement a resale registration refiles after each 10-Q; neither raises money for the company.
  - "Sale" is now 424B1, 424B2, 424B4, 424B5, 424B8, Form D and 8-K item 3.02.
  - S-11 (REITs) and N-2 (business development companies, closed-end funds) count as registrations.
  - An 8-K with item 1.01 alone is not counted. A material agreement can be an equity distribution (ATM) agreement, but just as well a lease or a merger, so the form cannot say. The ATM shows in the sale filings that use it and in the filing's ATM language.
- **For Quinn (corrects section 6; PROPOSED):** the financing-overhang event is a "sale" filing as defined just above, without 424B3 and 424B7. A 424B2 can be a debt takedown (INFERRED), so the pre-registration should say whether it counts. Quinn pre-registers it; nothing here is used in a decision.
- **Report-side gaps (Juno's round-2 finding 7; adds to section 1's gap reasons):** PACB's and TLX's revenue are n/a on the report side as well ("n/a vs n/a" in the table). So 6 of the 7 pairs that could not be compared have a report-side gap: ABUS cash and revenue, and ATLX, PACB, TLX and UMAC revenue. And 5 of the 9 reports give no usable revenue number (ABUS, ATLX, PACB, TLX and UMAC). PROVEN from the table above; the counts in section 1 do not change.

### 9. Round-3 additions (2026-10-29)
- **By:** 💹 Ellis, after Juno's round-3 review (`docs/reviews/S06-P08_REVIEW_ROUND3_2026-10-29.md`, S1, S2, S4 to S6). Dated additions: everything above is unchanged. Nothing was re-run (SEC EDGAR is blocked from the cloud). The code changes are PROVEN by tests (`tests/velocity/test_report_check_round3.py`); their results on the real inputs are UNVERIFIED until the local run.
- **The Sources quote the words a status rests on (S1):**
  - Each report field is quoted whole, with its length. Until now the quote stopped at 200 characters, and the ATM/shelf line at 160.
  - From the report's text, the mention shown is the first denied one, else the first, and the Sources say how many mentions there are and how many read as denials.
  - Juno's probe shows why: a 284-character ATM field affirms a $40M program, then denies any capacity beyond it at character 228. It read "report says none", but the 200 characters shown held no denial.
- **A field that never names its term is marked, not downgraded (S2):**
  - "both" and "report only" now add "(field does not name it)" when the report's field for the term never names it ("Options 4.1M and RSUs 1.2M outstanding." for warrants).
  - On its quoted words, CODX's ATM text ("…common sales through Maxim…") now reads "both (field does not name it)". ATLX's, DFLI's, TLX's and UMAC's still read "both". PROVEN on the quoted words, by test.
- **The filing's own denials are counted (S5):** a cell adds "(k of n read as denials)" when some of the filing's matches have a denial word nearby ("has no warrants outstanding"). It hints that both sides may agree there are none, and it changes no status.
- **Corrections to section 8 and to my backlog note of 2026-10-29 (S6):**
  - Section 8's "the five other quoted ATM texts still read 'both'" is PROVEN on the quoted words only. ATLX's, CODX's and TLX's quotes stop at 160 characters, so on the full fields it is UNVERIFIED. ATLX's and TLX's rows could only move to "report says none". CODX's could also lose its new mark, if its unquoted words name an ATM.
  - My backlog note said a report that says "no ATM" or "None" never reads as covering the risk. That holds for those wordings and the others tested, not in general: the rule misses denials and over-reads affirmations (Juno's S3: "doesn't have an ATM" reads "both"; "with no minimum" reads "report says none"). So the status is a triage hint, and every language row is classified by hand.
  - The module docstring said the check reads a 40-F. It picks a 40-F as the newest periodic report but never reads it, because a 40-F's content is in its exhibits. The unused going-concern pattern for a report field is gone: going concern has no field.
- **Not done:** Juno's S3, the denial rule's other gaps ("n't", "zero", "neither … nor", list items). She advised against chasing them; the hand classification is the control.
