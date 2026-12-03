# Broad store: IBKR's refusals confirmed by the loader passes (2026-12-03)

S08-P06, Juno's R6-3 b and R7-1. Follows `docs/research/BROAD_REBUILD_COVERAGE_2026-11-18.md`; that note is kept as it was. Written by a local session on the operator's Mac. Read-only: this session did not connect to IBKR. The operator started each loader pass with the Desktop shortcut 'Velocity Rebuild Prices'.

## Sources
- `~/velocity-data/broad.duckdb`, opened read-only on 2026-12-03 00:40 UTC. Tables: `daily_bar`, `pull_log`, `security_map`.
- `~/velocity-data/logs/broad_rebuild_2026-11-28.log` and `broad_rebuild_2026-11-29.log`. The second log holds two passes.
- The universe: `docs/research/BROAD_UNIVERSE_2026-10-12.csv` (5,495 US rows), unchanged.
- The counts below were computed with `scripts/run_vh05.py`'s own `load_answers`, `read_answers`, `refusal_cap`, `refused_in_a_row` and `universe_parts`, at commit 2f61469. This reads the answers as the runner would; the runner itself was not run.

## The three passes (PROVEN, from `pull_log`)
Each pass re-asked the same 133 stocks that had no bars after the rebuild (`--skip-loaded`).

| Pass | Started (UTC) | Refused (`unknown_contract`) | Empty | With bars |
|---|---|---|---|---|
| 1 | 2026-11-28 17:07 | 116 | 17 | 0 |
| 2 | 2026-11-29 18:04 | 116 | 17 | 0 |
| 3 | 2026-11-29 22:04 | 116 | 17 | 0 |

- **The same answer for each stock in all three passes.** 399 rows: 348 refusals and 51 empty answers.
- **Every refusal is confirmed.** `read_answers` counts 116 confirmed refusals, 0 refused only once and 17 empty. The closest pair of refusals for any stock is 1 day 4 h 56 min apart, more than `CONFIRM` (1 day).

## Against VH-05's refusal check (PROVEN arithmetic; VH05_PREREG Changes #5 and #6)
- **The cap:** 95 on 2026-12-03 and 111 on 2026-12-12. It first reaches 116 on **2026-12-15**, when it is 117.
- **Before that date the runner writes no report**, because 116 is above the cap (it fails closed).
- **The 10-in-a-row stop does not fire.** The longest run of confirmed refusals is 2:
  - in the file;
  - in every exchange (NASDAQ 94 of 3,412; NYSE 17 of 1,843; AMEX 5 of 239; BATS 0 of 1);
  - in every type (COMMON 103 of 4,948; ADR 9 of 364; REIT 4 of 183).

## R7-1: the 23 stocks that were empty in the rebuild (PROVEN)
- **17 came back empty again.** IBKR's answer was Error 162 'No market data permissions' for those stocks' historical data.
- **6 are now refused** on all three passes: NASDAQ DFSC, KALA, NCT, SGRX, TGL and YMT.
- **R7-1's rule:** a rebuild-empty stock that comes back refused makes the Gateway suspect, and no report is recorded. That condition is met for these 6.
- **None of the rebuild's 110 refused stocks returned bars.** All 116 refused stocks are the rebuild's 110 plus these 6.

## Reading (INFERRED; for Quinn and Juno)
- **The answers look stable, not faulty.** All three passes, from a day apart down to 4 hours apart, agree stock by stock. The same Gateway loaded 5,362 stocks and answered SPY. Refusals are spread out, with at most 2 in a row.
- **The likelier cause for the 6:** their conIds ended between the rebuild (bars to 2026-11-13) and 2026-11-28, through a delisting or a corporate action. A Gateway fault is the less likely cause. Why each conId ended is UNVERIFIED.
- **The rate:** 116 of 5,495 is 2.1% in 47 days. That is above the 1%-a-month cap's pace, as the 11-18 note found.
- **Still Quinn's choice**, in a dated Changes entry that Juno reviews:
  - wait for the cap (2026-12-15 at 116, if no new refusals arrive by then);
  - map the refused symbols to their current conIds, which makes a new universe vintage;
  - change the rule.

  R7-1's Gateway-suspect rule needs the same ruling for the 6.
- **Nothing in this choice needs the Mac.** The facts are all in this note.
