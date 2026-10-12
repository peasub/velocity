# Velocity roadmap

**Version 1, 2026-10-10.** Assumes the build starts **Monday, October 12, 2026**. Every date moves one-for-one if the start, or a decision it depends on, slips.

**Where we are going:** a system that picks only from your SI2601 list and swing-trades US-listed stocks through Interactive Brokers. The Orchestrator decides when to buy, at what level, how much, and when to sell; the risk engine can always say no. Product definition: `PRODUCT.md`. Detailed program plan: `docs/research/V1_RESEARCH_2026-10-04/14_PROGRAM_PLAN.md`, when finished.

---

## The roadmap at a glance

| Stage | Dates | What happens | Ends with |
|---|---|---|---|
| **0. Get ready** | now → Oct 11 | your decisions (below); research pack, product file, code library and agents are done | kickoff |
| **1. Foundation** | Oct 12 → Nov 15 | map the machines, set up the Velocity repo, finish the SI2601 audit, lock requirements, design the architecture | **Gate A** Nov 1 · **Gate B** Nov 15 |
| **2. Research engine** | Nov 16 → Jan 3 | buy and load the stock-history data; SI2601 data pipeline; the backtester (daily bars, limit orders, real IBKR costs) | **Gate C** Jan 3 |
| **3. Does it have an edge?** | Jan 4 → Jan 24 | test the Orchestrator's buy/sell rules on 20–30 years of stock history against simple controls (studies VH-01…VH-05) | **Gate D, the big go/no-go**, Jan 24 |
| **4. Build the Orchestrator and risk** | Jan 18 → Feb 28 | features, lock the winning rules, the Orchestrator itself, the independent risk engine and kill switch | **Gate F** Feb 28 |
| **5. Prove it runs safely** | Mar 1 → Jun 27 | IBKR adapter (read-only first), reconciliation, dashboard, hardening; then **paper trading** (4+ weeks, Gate I), then a **small-dollar live test** under your hard cap (paper first: D4, revised 2026-10-12; no shadow: D12) | **Gate G** Mar 21 · **Gate I** Apr 18 · **Gate H** Jun 27 |
| **6. Readiness and scale-up** | Jun 28 → | readiness report; scaling beyond the test dollars **only if you approve it** | **Gate J**, earliest Jul 5–11, 2027 |
| **Ongoing** | from the first archived SI2601 run | measure whether SI2601's picks beat similar stocks (slow: about 1.7 years for a clear answer) | quarterly report |

```
2026 Oct      Nov        Dec        2027 Jan      Feb        Mar        Apr        May        Jun
     |Foundation|          |          |           |          |          |          |          |
     |==S0-S4===|A        B|          |           |          |          |          |          |
                |Research engine (data, SI2601 pipe, backtester)=|C      |          |          |
                                      |Edge?=|D   |          |          |          |          |
                                            |Orchestrator + risk===|F   |          |          |
                                                              |IBKR+recon+dash|G                   |
                                                                       |TEST DOLLARS (cap D18)=====|H
                                                                                        |Ready|J?
SI2601 value clock (weekly runs) ──────────────────────────────────────────────────────────────→ 2028
```

## Stage by stage

### Stage 1: Foundation (Oct 12 → Nov 15)
- **Week 1 (S0):**
  - inventory the iMac read-only (the old bot keeps running untouched);
  - create the Velocity repo;
  - copy in the research pack and attach the code library (`resources/`, 286 tests);
  - create the Scrum files (`PROJECT_STATE.json`, dashboard, backlog, handoff).
- **Weeks 2–3 (S1, S2):**
  - turn the V1 research into the formal audit docs (mostly done already);
  - audit the SI2601 archive in Google Drive: Report Access, PDFs, weekly tabs, Weekly Order;
  - **Gate A**, Nov 1.
- **Weeks 4–5 (S3, S4):**
  - lock the requirements from `PRODUCT.md`;
  - design the architecture: one engine for backtest and live;
  - IBKR connection through IB Gateway;
  - **Gate B**, Nov 15.
- **You will see:** a project map, a requirements document to approve, an architecture you can read in plain English.

### Stage 2: Research engine (Nov 16 → Jan 3)
- **S5, data:** survivorship-free daily history (the vendor you choose), exchange calendars, splits and dividends, the US-listed universe.
- **S6, SI2601 pipeline:** the candidate contract (draft ready in `09a_…`), plus a weekly archive of every SI2601 output from now on.
- **S7, backtester:** daily bars, limit orders at levels, IBKR's per-share costs and minimums, known-answer tests.
- **Gate C**, Jan 3. The two holiday weeks are built in as light weeks.

### Stage 3: Does it have an edge? (Jan 4 → Jan 24): the most important checkpoint
- **S8:** run the first five pre-registered studies on long history:
  - **VH-01:** trend permission (only buy stocks in an uptrend);
  - **VH-02:** exit shape (trailing stop and time limit vs fixed targets vs holding);
  - **VH-03:** "buy at the right level" vs simply buying at the next open;
  - **VH-04:** a market-condition risk filter;
  - **VH-05:** SI2601 selection value, measured from here on.
- **Gate D, go/no-go, Jan 24:**
  - If the rules don't beat their simple controls after costs, we stop and rethink *before* building broker plumbing. The old bot's lesson was never to build on an unproven edge.
  - If they pass, the rules are locked.

### Stage 4: Build the Orchestrator and risk (Jan 18 → Feb 28)
- **S9–S10:** only the features the passing studies need. ML stays parked unless it beats the simple rules honestly.
- **S11, the Orchestrator:** for each SI2601 stock, decide NO TRADE / WATCH / BUY (level, size, stop, exit plan) / HOLD / TRIM / EXIT, with every reason logged.
- **S12, the independent risk engine:** position, sector, portfolio and drawdown limits, and the kill switch.
- **Gate F**, Feb 28.

### Stage 5: Prove it runs safely (Mar 1 → Jun 27)
- **IBKR adapter (S13):**
  - connected read-only first (IBKR's Read-Only API switch blocks every order);
  - protective stops held at IBKR, so an iMac outage can't leave a position unprotected;
  - a daily "every position has a stop" check;
  - duplicate-order protection.
- **Reconciliation (S14):** IBKR's view and Velocity's view must always match. **Gate G**, Mar 21.
- **Dashboard (S15):** the old bot's design, rebuilt for stocks.
- **Paper trading (S17, Mar 22 → Apr 18):** the full system on IBKR's free paper account. It proves orders, stops, reconciliation, restarts and loss halts; paper fills are simulated, so it does not prove profit. Your decision D4, revised 2026-10-12. **Gate I**, Apr 18.
- **Small-dollar live test (S16, Apr 19 → Jun 27):** real orders on SI2601 picks with a few test dollars, under the hard cap you set (D18). It checks real fills and costs against the backtest. It starts only after paper runs smoothly (Gate I); there is no shadow stage (D12). **Gate H**, Jun 27.
- **Hardening (S18):** the weekly login routine, auto-restart, backups.

### Stage 6: Readiness and scale-up (from Jun 28)
- **S19:** a readiness report with all the evidence, including the test-dollar results, written so you can decide.
- **S20:** scaling beyond the test dollars, **only if you explicitly approve it** with a written risk limit. Earliest about July 5–11, 2027.

## What I need from you, and when

| When | Decision or action |
|---|---|
| **Before kickoff** (this weekend) | 1. ~~Authorize Google Drive~~ done 2026-10-11 (D11). 2. ~~Old-bot rules~~ answered 2026-10-11 (D12: no shadow; test with a few dollars first). 3. Canadian-only names: skip them, or get manual order tickets (IBKR Canada blocks automated orders for Canadian-listed stocks). 4. ~~Stock Bro JSON next to each PDF~~ you say it already does (D13); the next session checks it in Drive. 5. Make the Trello board private (D16) |
| **By Nov 8** (week 4) | approve the requirements; account type (cash recommended; CAD or USD base); the other SI2601 questions (scoring scale, S2602 version, one-off reports, Weekly Order) |
| **By Nov 16** (week 6) | nothing to buy: free public data only (D6); I'll show you the survivorship-bias report |
| **Now, when you like** | connect IBKR read-only: steps in `docs/setup/IBKR_CONNECTION.md` (second username, IB Gateway, Read-Only API) |
| **By Mar 1** (week 21) | the test-dollar cap: how much in total and per trade (D18) |
| **From March** | about 2 minutes every Sunday to log the IBKR Gateway in with your phone; a short weekly review |
| **June 2027** | yes or no on a small live pilot |

## How you'll get updates
- A short status after every work session: what changed, what is blocked, what decision is needed.
- One weekly review: progress against this roadmap, risks, decisions.
- Live progress on the dashboard's Development page once it is built.

## What could move the dates

| Risk | Effect | What we do |
|---|---|---|
| Google Drive not authorized | delays Gate A | authorize before kickoff |
| Research data bought late | Stages 2–3 slip one-for-one | decide by Nov 16 |
| Gate D fails (no edge) | build pauses; rethink | this is the point of the gate |
| AI usage limits | about 20–40% slower | at most two agents at once; save work often |
| Holidays, your availability | slips at decision points | decisions are batched and listed early |

## Sprints and tasks

Each sprint is broken into packages and tasks in `planning/backlog.json`, which is shown on the Trello board https://trello.com/b/tDdOy0Ng/velocity-bot and in `SPRINT_DASHBOARD.md`. The decision IDs follow `PRODUCT.md` (D1–D10), plus D11–D17 for the items in the table above.

## The next three work sessions (ready to paste)
1. *"Start Velocity, package VEL-S00-P01/P02/P03. Read `START_HERE.md`, `PRODUCT.md`, `ROADMAP.md` and `docs/instructions/velocity_v2_master_prompt_v3.txt` first. V1 is live on the iMac: inventory it read-only and change nothing. Produce `PROJECT_MAP.md`."*
2. *"Continue Velocity, VEL-S00-P04 to P06: SI2601/Drive discovery (needs D11), runtime and data inventory, into `PROJECT_MAP.md`; then update the backlog."* (The repo, `resources/` and the Scrum files already exist.)
3. *"Continue Velocity, Sprint 1: formalize `docs/V1_FORENSIC_AUDIT.md` and `docs/V1_LESSONS_LEARNED.md` from the research pack."*
