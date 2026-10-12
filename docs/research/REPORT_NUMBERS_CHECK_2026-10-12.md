# The reports' company numbers against SEC filings (2026-10-12)

- **By:** 💹 Ellis (financial analyst), S06-P08.
- **Inputs:** the 11 active BOT DATA runs (`~/velocity-data/botdata/archive`), SEC facts in `~/velocity-data/fundamentals.duckdb` (S05-P07), and each company's filing list from SEC EDGAR, fetched 2026-10-12.
- **Reproduce:** `.venv/bin/python scripts/check_report_numbers.py` (code: `velocity/research/report_check.py`, tests: `tests/velocity/test_report_check.py`).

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
