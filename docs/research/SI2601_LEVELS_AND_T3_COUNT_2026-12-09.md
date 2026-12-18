# SI2601 levels and T3 count (S06-P13 tasks 2 and 3), 2026-12-09

**By:** Sage (researcher). Read-only, on the Mac. No network, IBKR, orders or iMac. Counted with the repo's own parsers (`velocity.research.botdata`, `FileResearchProvider.scan`, `bd.active_runs`), run inline from a scratch script; no repo code added.

## Summary
- **15 tickers have a valid run with entry and exit levels. 11 of them are among Velocity's 23 names.**
- **Zero names are usable today.** The paper loop has no fresh research: the newest run went stale on 2026-11-22.
- **T3 is theory so far.** No ticker carries runs of two different companies. Three tickers carry two company keys, but each is one company (a run with an ISIN and a run without).
- 108 US names the sheet keeps finding have no run at all.

## Inputs (re-run with these)
- Archive: `~/velocity-data/botdata/archive`, `manifest.jsonl` has 43 lines, SHA-256 `5802a845700e3a6d25f92b6472c579426983f3d9b18cdd972820b9cc93234677`. 41 `*.json` files scanned (the provider's own list), all with a first-seen record, none unreadable.
- Snapshot: `~/velocity-data/si2601/ticker_repository_2026-12-09T062333Z.json`, 157 rows (157 distinct tickers), SHA-256 `52d1412357cfbc75a4dcf93f0941148546873b5316e37111457803730450ea87`.
- Velocity's names: `docs/research/UNIVERSE_CHECK_2026-10-12.csv` has 27 rows: 23 `US` plus GREY, METX, RKV (Canadian only) and OBI (no US listing). "The 23" = the `US` rows. US reference: `BROAD_UNIVERSE_2026-10-12.csv`, rows with `status=US` (5,495 tickers).

## 1. Names with levels
- **Rule (PROVEN, `botdata._levels`/`report_levels`, `botdata.py:338-399`):** entry = a level named `preferred_entry`, `secondary_entry` or `breakout_entry` with a parsed price; exit = a level named `target.<label>` (tactical_plan.targets) with a price above zero. `invalidation_stop` is a stop, `support`/`resistance` are technicals: neither counts as an exit here. "Valid run" = `Report.ok` (no error issue). This is my definition of "both entry and exit"; the code has no such flag.
- **33 of 41 files are valid runs; 8 are not reports** (publication manifests / QMS result files: `WRONG_SCHEMA`). 18 tickers have a valid run; **15 have one with entry and exit** (PROVEN, counted).
- **Of the 23 US names: 11** with levels: ABUS, AIRO, ARRY, ATLX, CODX, DFLI, LHX, PACB, RTX, TLX, UMAC. **12 without** (no valid run, or no entry and exit): ETN, HII, LNG, PODD, PWR, SMR, SNDK, SPWR, SRE, TMDX, VG, VRT. (METX, RKV, GREY, OBI are not US-tradable and not in the 23.)
- **Of the snapshot's US-listed names (144 of 157 are in the US reference): 15** have levels: the 11 above plus BDTX, CRMD, KTOS, TXT.
- **In neither: 0.** All 15 are in the snapshot's US set.
- Stricter (entry and a target both `certain`, one clear USD price; PROVEN, counted): 13 tickers, the 15 minus ATLX and CRMD.
- Note: some "with levels" runs are old (ATLX 2026-09-30, UMAC 2026-09-29); only the newest run per ticker would ever be served.

## 2. Fresh today
- **0 served. PROVEN:** `FileResearchProvider(archive).candidates(2026-12-09T07:00Z)` returns an empty list. The stale rule is 14 days (`botdata.STALE_DAYS`, `is_stale`).
- Newest valid run: ARRY, generated 2026-11-08T22:18Z, stale after **2026-11-22T22:18Z**. Newest of any kind (RUN generated 2026-11-09T20:36Z) went stale 2026-11-23T20:36Z. The newest with levels (ARRY 2026-11-08) went stale 2026-11-22.
- INFERRED: the mirror's "no new run for 31 days" warning is the same fact: the producer has not published since early November, so every name has been stale for 2+ weeks. The paper loop can use 0 of the 11 (and 0 of the 15) until new runs arrive.
- Caveat: asking the provider for earlier dates also returns 0, because `known_at` is the mirror's first-seen time (all 2026-12-09 for the bulk). That is by design, not an error; it means the archive cannot replay 2026-11 as the loop would have seen it.

## 3. T3 (Remy's ask 3)
- **Count: 3 tickers carry more than one `Report.company_key`; 0 carry two different companies.** Same result over valid runs and over all 41 files.
  - AIRO: `US0094221068` (run 2026-10-08) and `TICKER:AIRO:AIRO` (two provisional runs 2026-10-28). Company name: AIRO Group Holdings, Inc.
  - ARRY: `US04271T1007` (2026-10-07) and `TICKER:ARRY:ARRAY TECHNOLOGIES` (2026-10-19, 2026-11-08). Array Technologies, Inc.
  - DFLI: `US26145B4032` (2026-10-05) and `TICKER:DFLI:DRAGONFLY ENERGY` (provisional 2026-10-27). Dragonfly Energy Holdings Corp.
- PROVEN: in each hit the later run has no valid ISIN, and the name is the same company. So these are not two companies on a shared ticker; no real T3 case exists in the archive (TLX/Talanx-vs-Telix is not in the archive).
- INFERRED: the code still treats them as two keys. `bd.active_runs` returned both runs as active for AIRO, ARRY and DFLI, which is where `TICKER_SHARED` (T3's veto cause) would fire while both are fresh. So T3 can still bite on the same company when a later run drops the ISIN, a side effect Remy's note did not name. Whether `supersedes_run_id` links join them: not checked. UNVERIFIED.

## 4. Discovered US names with no run
- **108** US names with discovery hits > 0 have no file of any kind (not even a manifest). Top 10 by hits: HII 13, PODD 11, SYK 9, BWXT 7, LNG 6, ISRG 6, VG 5, XYL 4, SRE 4, LMT 4. (Of these, HII, PODD, LNG, VG, SRE are in the 23.)
- 13 snapshot rows are not in the US reference (excluded here).

## Decisions this informs
- S13-P06 and the paper loop: today the candidate count is 0, not 11. Paper plumbing can start, but entries need fresh runs; the producer's 31-day silence is the blocker (operator/producer question, not code).
- Request new runs for the 12 names without levels, starting with the highest-hit ones (HII, PODD, LNG, VG, SRE): PROPOSED.
- T3: keep the veto; consider whether ISIN-less reruns of the same company (3 of 3 hits) should merge: PROPOSED to Rowan/Kai.

## Changes
- **2026-12-18 (Nova, Juno's S06-P13 round 1 F2, F3; `docs/reviews/S06-P13_REVIEW_2026-12-16.md`):**
  - F2: the newest valid run is **SPWR**, generated 2026-11-09T20:36Z (valid, but with no entry level), not ARRY. ARRY (2026-11-08T22:18Z) is the newest run *with levels*. The "0 fresh today" result is unchanged.
  - F3: "11 of the 23 with levels" counts any valid run with levels, not the run the provider would serve. TLX's levels come from an older USD run (its newest run is priced in A$), and ATLX's and UMAC's are September runs. So 11 is an upper bound on names that a fresh run of the same kind would make servable.
  - Context: since 2026-11-10 SI2601 publishes company research as S2603 typed reports in a new Drive folder (operator, 2026-12-18, on S06-P10). This note's "0 fresh" holds for BOT DATA only; S06-P14 reads the new format, and the levels count is redone there.
