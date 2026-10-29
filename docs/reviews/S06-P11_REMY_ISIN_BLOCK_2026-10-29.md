# Senior trader's check: the ISIN_CONFLICT entry block (S06-P11, 2026-10-29)

- **By:** 🎯 Remy (senior trader), asked by Rowan (ADR-010 amendment point 8, "Trading-desk weighing"). Review only: no code, backlog, orders or IBKR. Read: `DECISIONS.md:303-318`, `velocity/risk/engine.py:208-209, 358-391`, `velocity/research/provider.py:139-172`, `botdata.is_stale`, Juno's S06-P11 review (should-fix 1). Labels: PROVEN (with source), INFERRED, PROPOSED, UNVERIFIED.
- **Verdict: ACCEPT.** The 14-day pause is rare, short and falls in a window a desk avoids anyway. A fresh rerun alone must not clear it. One later refinement (PROPOSED, S11-P03) and one gap that the block does not cover (route to S11-P03).

## How often ISINs change on small US listings
- **A reverse split changes the CUSIP, so the US ISIN (PROVEN for Nasdaq):** Nasdaq's Company Event Notification Form requires a new DTC-eligible CUSIP before the split notice is accepted (Nasdaq form; SEC release 34-99734). NYSE American and NYSE: INFERRED the same.
- **On the SI2601 list itself (PROVEN, the companies' 8-Ks and releases as returned by web search; sec.gov could not be opened from this cloud session, re-check on the Mac):**
  - DFLI: 1-for-9 (2024-11-22), 1-for-10 (2025-12-18), 1-for-8 (**2026-10-12**, new CUSIP 26145B601). Each was done to keep Nasdaq's $1 bid price.
  - CODX: 1-for-30 (2026-01-02, new CUSIP 189763204), also for the $1 rule.
  - A rename is not always a change: SPWR (Complete Solaria to SunPower, 2025-10-17) kept its CUSIP (its 8-K).
  - I checked only these 3 of the 23 US names, so about 4 changes in 2 years (about 2 a year on the list) is a floor (INFERRED).
- **Market-wide:** 495 reverse splits by listed companies in 2023 (one law firm's count, Goodwin, seen through search, page not opened: UNVERIFIED). Redomiciles, holding-company reorganisations and de-SPAC closings change the ISIN too, more rarely (INFERRED; none in the 3 names checked).
- **Who:** stocks under $1 fixing the bid-price rule, far below the $5 liquidity floor (DE-2, PROPOSED knob) until the split.

## Is 14 days of no new entries acceptable? Yes
- **It is shorter than it sounds (PROVEN arithmetic, `is_stale` counts from generation):** the block starts when the new-ISIN run arrives and ends 14 days after the older run's generation. DFLI's real dates: run 2026-10-05 (`RUN_HISTORY_2026-10-12_REBUILT_2026-10-29.csv`), split 2026-10-12, so at most 7 days after the split.
- **What it misses is the worst window to buy (INFERRED):** abnormal returns in the reverse-split month are negative (Kim, Klein and Rosenfeld 2008, Financial Management 37(2), 1,600+ firms; a second study agrees on that month and finds the long-run sign depends on firm size). Serial splitters such as DFLI tend to raise equity around the split; spreads are wide and resting orders are wiped (Nasdaq cancels open orders on a reverse split; IBKR cancels GTC orders on splits on a best-efforts basis, per its GTC page through search: UNVERIFIED wording).
- **Exits never wait (PROVEN):** the research gate runs for a BUY only (`engine.py:208-209`; Juno's probes). A held position's stop after IBKR's GTC auto-cancel is already handled (`ARCHITECTURE.md` §5.2 rule P, `UNPROTECTED`, re-place at the split-adjusted price).
- **On the $300 test with a few positions, one name paused for a week or two costs close to nothing (INFERRED).**

## A cheaper safe alternative: not the rerun alone
- **Rejected: let a fresh rerun with the new ISIN clear it.** To the gate, the producer's new ISIN looks exactly like a typo that passes the check digit (Juno's X3, X4, X8c). It would reopen the hole that point 8 closed.
- **PROPOSED for S11-P03 (Rowan; Juno to check):** clear the veto only when the newest fresh run's ISIN equals the ISIN IBKR returns for the listing's conId at decision time, and the proposal names that run (ADR-010 `:293` already waits for this). IBKR's ISIN is a read-only field Velocity already reads (`universe.listings_from_ib`, `universe.py:154`).
  - A typo in the newer run does not match, so the veto stays.
  - The veto also stays (never looser than today) when there is no IBKR ISIN, for an ADR whose reports carry the home ISIN (the tests use Telix's `AU000000TLX2`), and in BACKTEST, where IBKR gives only today's ISIN. Record that backtest/live difference in `docs/PARITY.md`.
  - It is not needed before S11-P03, because no capital is at risk until then.

## A gap the block does not cover (P2, route to S11-P03: Rowan, Kai)
- **With no rerun there is only one ISIN, so no conflict.** The pre-split run stays FRESH while its levels are off by the split ratio. DFLI's 2026-10-05 run would have been served from 10-12 to 10-19 with levels 8 times too low (dates PROVEN; behaviour INFERRED from `is_stale`, which checks only age). The ADR's "it must not feed a BUY" holds only once a rerun arrives.
- **The dollars are bounded (INFERRED, `engine.py` docstring):** LIMIT-only entries, the stop-below-entry check and the $5 planned loss. The risk is a nonsense trade, not lost capital.
- **Fix (PROPOSED):** a run generated before a split's ex-date gives no entry levels after it. Use the corporate-action store (`velocity/data/corporate.py`; no feed is wired yet), or meanwhile compare the run's snapshot price with IBKR's split-adjusted close at the run's price time. A ratio far from 1 means a split since.
- **Mac re-run:** check which ISIN TLX's real runs carry, the ADR's or Telix's home ISIN. Runs that alternate would raise ISIN_CONFLICT on every pair (UNVERIFIED).
