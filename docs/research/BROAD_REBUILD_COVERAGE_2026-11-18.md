# Broad price rebuild: coverage and the VH-05 refusal check (2026-11-18)

S08-P06 tasks 4 and 10 (Juno's R5-4 and R6-3 a). Written by a local session on the operator's Mac. Read-only: nothing here connected to IBKR.

## Sources
- `~/velocity-data/broad.duckdb`, opened read-only on 2026-11-18. Tables: `daily_bar`, `security_map`.
- `~/velocity-data/logs/broad_coverage_rebuild_2026-11-16.csv`: a dated copy of the rebuild's last pass report, which ended 2026-11-16 05:16 UTC. That pass covered 1,222 stocks; the loader overwrites the undated report on each run.
- `~/velocity-data/logs/broad_rebuild_2026-11-13.log` and `broad_rebuild_2026-11-15.log`.
- The universe: `docs/research/BROAD_UNIVERSE_2026-10-12.csv` (5,495 US rows), the studies' vintage, unchanged.
- The cap and the run check were computed with `scripts/run_vh05.py`'s own `refusal_cap`, `refused_in_a_row` and `universe_parts`, at commit 682fff4.

## Coverage (PROVEN, from the files above)
| | 2026-10-14 load | 2026-11-16 rebuild |
|---|---|---|
| Stocks with bars | 5,476 of 5,495 | 5,362 of 5,495 (97.6%) |
| Bars | 15.3 M | 15,194,377 |
| Sessions | to 2026-10-13 | 2006-11-20 to 2026-11-13 |

The 133 stocks without bars split into two groups:
- **110 refused.** IBKR did not recognise the conId (`qualifyContracts` came back empty, after IBKR's "Error 200: No security definition has been found"). They are reported as `unknown_contract`, with no history request.
- **23 empty.** The contract was recognised, but two history requests returned no bars. 17 of them are among the 19 that had no bars in October too; the other 2 of those 19, INM and IVF, are now refused.

So IBKR answers a dead conId with error 200 at qualification. That is PROVEN for this Gateway and this run (for example AXNX, conId 879861364). Why each conId died is UNVERIFIED.

## Against VH-05's refusal check (PROVEN arithmetic; the rule is VH05_PREREG Changes #5 and #6)
- **The cap:** 1% of 5,495 for each 30 days since 2026-10-12. It is 64 on 2026-11-16 and 67 on 2026-11-18, and it reaches 110 only on **2026-12-12**.
- **The 10-in-a-row stop:** the longest run of refused stocks is 2, in the file and in every exchange and every type group. The stop needs 10, so it does not fire.
- **Result:** once confirmed, the 110 refusals are above the cap until 2026-12-12, so the runner writes no report (it fails closed). This is the case Juno's task foresaw.

The store has **no `pull_log` table**. The rebuild's last pass started on the loader from before 511316f (2026-11-16 05:04 UTC), which was 12 minutes before the pass ended. So none of these refusals is in the store yet:
- the next pass (the Desktop shortcut, `--skip-loaded`) records each refusal for the first time;
- a pass at least one day later confirms it (`CONFIRM`).

The 11-13 log cannot confirm them either: before the dead-conId fix, a refusal and an empty answer both printed as "0 bars". 42 of the 110 printed "0 bars" in that log.

## Who was refused
Grouped by exchange and type:
- **NASDAQ common (81):** ADGM, ADIL, AIIO, ALPS, ARAI, ARAY, ATII, ATYR, AXG, AXNX, BJDX, BTOC, BUUU, BWMN, CAPS, CCXI, CDT, CISS, COCH, COSM, DKI, DYNC, EFTY, EHGO, ENLV, EZGO, FMFC, FRGT, GCTK, GOVX, GP, HCAI, HCTI, HKPD, HUBC, INLF, INM, IPW, IVF, JSPR, KNDI, LHSW, MASK, MBRX, MIMI, MLEC, NATH, NAVI, NCI, NEXR, NIVF, NUWE, NWE, NXTS, NXXT, OBAI, OFAL, OMEX, ONCO, PARA, PASW, PMCB, PPCB, RETO, REVB, ROKU, RUBI, SBFM, SKIN, SLXN, SMX, SUPN, SXTC, TWG, UFG, VCIG, WCT, WFF, WFRD, WPRT, XXII
- **NASDAQ ADR (5):** BDRX, NWGL, POM, SCAG, STKH
- **NASDAQ REIT (2):** NHP, WHLR
- **NYSE common (12):** ACA, ACVA, ATKR, BZH, CBZ, CCO, ENHA, ITGR, KVUE, PERF, RAMP, WEAV
- **NYSE ADR (3):** AMTD, CDLR, LU
- **NYSE REIT (2):** ELME, LXP
- **AMEX common (5):** AZTR, CHOW, JOB, TOPS, ZONE

The 23 empty: ABAT, AYTU, AZIO, CLBK, DEFT, DFSC, DGXX, FMST, KALA, MODD, NCT, PCSA, PMN, SGRX, SMTI, SURG, TGL, TOMZ, TPCS, YMT (NASDAQ), and ATS, BGSI, GLAS (NYSE).

## Reading (INFERRED; for Quinn)
- **The rate is high for delistings alone.** 110 of 5,495 is 2.0% in 35 days, against a cap built on about 1% a month. The list includes large companies that may still trade (ROKU, CBZ, ITGR, ACA, ATKR, WFRD among them). So some refusals may be:
  - a conId replaced after a corporate action (reverse split, CUSIP change or merger);
  - a passing Gateway fault rather than a delisting.
  Neither is checked here (UNVERIFIED).
- **The second pass sorts this out.** A refused stock that now returns bars, or an empty answer, supersedes its refusal (R5-3).
- **R7-1:** the 23 empty stocks should come back with bars or empty again, not refused; if they come back refused, the Gateway is suspect and no report is recorded.
- **What is left for Quinn:** if the second and third passes still confirm more refusals than the cap, the choice belongs to Quinn, in a dated Changes entry that Juno reviews:
  - wait for the cap (2026-12-12 at 110);
  - map the refused symbols to their current conIds, which changes the universe's vintage;
  - change the rule.

  Nothing here changes it.
