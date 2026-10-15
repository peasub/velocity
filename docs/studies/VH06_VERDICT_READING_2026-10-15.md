# VH-06: how to read the verdict (2026-10-15)

**By:** 📊 Quinn, after Juno's review of the result (`docs/reviews/VH06_VERDICT_RESULTS_REVIEW_2026-10-14.md`, PASS WITH FIXES).

**What this file is:** a plain reading of the verdict report, which is never edited
(`docs/studies/VH06_RESULT_VERDICT_2026-10-14.md`; one run at `b18aba3`). It replaces the first plain notes of
2026-10-14, which gave the cost as "about 0.15% per trade" (Juno's F1).

## The verdict (PROVEN: the report, reproduced by Juno's own code)

| Arm | Verdict | Earnings-hit cut | Return difference vs A (registered: per signal week) |
|---|---|---|---|
| B: no new buy when an expected release reacts within the hold (window 21) | INCONCLUSIVE | 93.2% | -15.4 bp (-28.9 to -0.2), -15.3 bp at 2× |
| C: sell at the open before the expected release | INCONCLUSIVE | 85.8% | -23.0 bp (-52.7 to +7.4), -21.5 bp at 2× |

Both arms pass the hit bar (a cut of 50% or more) easily. The cost sits between the pass bar (10 bp) and the fail bar
(30 bp), so both are INCONCLUSIVE. By the prereg, the blackout stays a risk rule, not an edge claim.

## How to read it

- **The cost is not settled.** The registered figure is a within-week comparison (-15.4 bp). Averaged over all
  trades, B costs -33.7 bp, past the fail line. Among stocks that have a date, the within-week cost is about -3 bp.
  So the cost runs from about +5 bp to -34 bp, depending on the weighting and on whether date-unknown stocks are
  kept (Juno, F1 and F2; post hoc, descriptive).
- **Most of B's cost comes from the date-unknown stocks it keeps** (Juno, F2; post hoc).
  - They are 14.4% of all signals and 21.9% of the signals B keeps.
  - They earned 0.06% per trade, against 0.71% for stocks with a date, and gapped down 10% more often (4.35% against
    3.40%).
  - Live trading blocks them anyway (ADR-019, fail closed).
- **ADR-019's interim window of 10 removes about half of the earnings-hits** (Juno, F3; post hoc for the splits).
  - The reported figure is 51.3%. That is 49.5% among stocks with a date, and 41.2% with unknown dates blocked, as
    live trading does.
  - The 21-session window removes 92% to 93%.
  - So "B10 passed 50%" is not established.
- **C's cost is mostly time out of the market, mainly in 2020** (Juno, F4).
  - C′, which holds fewer sessions without avoiding earnings, accounts for -16.8 bp of C's -23.0 bp.
  - C's worst weeks fall in October 2020 and its best in February 2020.
- **The report's two columns do not subtract** (Juno, F5). "Mean net per trade" is pooled, while "Difference vs A"
  is a within-week difference: 0.28% - 0.62% is not -15.4 bp.
- **Opportunity:** a 21-session blackout with unknown dates blocked keeps about half of the candidate entries (51%;
  descriptive).

## For ADR-019 and S11-P03: PROPOSED, not findings

1. The blackout stays a risk rule, not an edge claim (the prereg's own words).
2. **Window = the longest planned hold + 1** (21 for a 20-session hold), not 10. At 10 it removes only about half of
   the earnings-hits. This changes the knob `EARNINGS_BLACKOUT_SESSIONS`, with evidence, owner and rollback, in
   S11-P03.
3. Unknown dates stay blocked (fail closed). Buying them at a smaller size needs its own evidence first.
4. For held names, "sell at the open before the expected release" stays a risk rule (C cut earnings-hits by 86%),
   with its cost stated as not settled.
5. State the cost as "not settled" (from about +5 bp to -34 bp per trade; -15.4 bp as registered), never as "free"
   or "0.15%".
6. Expect about half of the candidate buys to be blocked; S11-P03's ranking and the $300 test should plan for it.
