# Weekly review and retro: 2026-W42 (Monday 2026-10-12)

- **Chair:** 👔 Orion (CEO). **Minutes:** 📝 Iris (Secretary). **Training:** 🤝 Ari (Agent Resources).
- **Why now:** the first weekly review, held in the cycle that set up the departments (S00-P12). The operator asked on the "Pouria Notes" card for "Schedule meetings, training and skils dowland sessions", and in the session: "continue make sure all the agents are acitviated".
- **Attendees** (members who worked this week): Nova, Atlas, Sage, Quinn, Rowan, Kai, Vera, Juno, Piper. Joined today: Orion, Iris, Ari, Ellis, Remy. Finch had no work yet.

## Done this week (from the plan)
- The Dream Team runs every hour in the cloud and here on the Mac. The queue, claims and `wip/<id>` heartbeats kept two cycles from building the same package.
- Data:
  - the broad universe is complete (5,493 US stocks);
  - its 20-year history is loading;
  - SEC fundamentals are loaded;
  - 400 delisted stocks are downloading for the survivorship measure.
- The engine is built (clock, fills, costs, portfolio, one loop with a risk step), with an exact parity check.
- The BOT DATA contract is adopted, and every finding of Juno's S06-P01 review is fixed (S06-P07 waits for Juno's check). The 16 real reports pass.
- Settings, the decision ledger and the Orchestrator seam are built (S12-P01, S11-P02, S11-P07, S11-P01).
- The operator answered:
  - ADR-017 "yes approved.";
  - D18 "it needs to be dynamic";
  - S04-P06 "no bot have full permision to work. dont wait for me to say go you can always go";
  - the dashboard "yes its all good for now. its sufficient enough".

## Slipped, and why
- **The cloud team stopped three times on the shared 5-hour usage limit** (11:48, 17:43, and 21:40 to 23:00 UTC). The root cause: heavy local work and the cloud draw on one budget, so a busy local session starves the cloud.
- **The broad data load waited about 4 hours** for the IB Gateway, which lost its IBKR connection twice.

## Top 3 priorities for the week (Orion)
1. **Clear the reviews:** Juno reviews S06-P07, S11-P01, S11-P07, S04-P09 (round 2), S06-P02, S06-P04 and S12-P01. Reviews come before new builds.
2. **Gate D evidence:** finish the 20-year history load and coverage (Kai, S08-P08), then the VH-01 to VH-04 verdict runs (Quinn, S08-P02 to P05) and the survivorship measure (S05-P08).
3. **The decision path:** Remy's trader review (S11-P08), then the Orchestrator's rules (S11-P03 onward, Rowan) and the risk core (S12-P02, Kai).

## Retro (lean)
- **Keep:** claims plus `wip/<id>` pushes. No double work and no lost drafts after the second usage-limit hit.
- **Change:** local sessions take only local work and stay light while the cloud runs reviews. Keeping everyone active means rotating jobs through the daily activation check, never running more than 2 agents at once.

## Training session (Ari): skills download
- **New members:** each read their role file, AGENTS.md and the code their first job touches:
  - Ellis: `velocity/data/fundamentals.py` and the reports' fundamentals sections;
  - Remy: `velocity/engine/fills.py`, `costs.py` and the Orchestrator types;
  - Finch: the `resources/` conventions and the V1 research notes on risk halts.
- **No new tools this week.** The current skills table in `docs/TEAM.md` covers the coming sprint.

## Action items
| # | Owner | Item | Due |
|---|---|---|---|
| 1 | Juno | Reviews in the order above | cloud cycles |
| 2 | Kai | S08-P08: finish the history load and coverage | local, running |
| 3 | Quinn | VH-01 to VH-04 verdict runs after the load | after item 2 |
| 4 | Remy | S11-P08 trader's review | cloud |
| 5 | Ellis | S06-P08 report numbers against SEC filings | local |
| 6 | Finch | S12-P08 scout V1 halt and reconciliation code | local |
| 7 | Rowan | ADR-012 path to real money, with the operator's S04-P06 answer | S04-P06 |
| 8 | Ari | Daily activation check (`team_queue.py idle`) | every daily loop |
| 9 | Iris | Minutes of the next daily loop (2026-10-13) | next daily loop |
