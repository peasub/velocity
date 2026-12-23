# Velocity: start here

> **PAUSED 2026-12-22 at the operator's request.** Do no Velocity work until the operator asks to resume; then follow `RESUME_HERE.md`.

The project name is **Velocity** (the master prompt calls it "Velocity 2.0"; it is the same project).

**Home:** `~/Documents/velocity` (moved from `~/Desktop/VELOCITY 2.0` on 2026-10-10). **GitHub:** private repo `peasub/velocity`. Every commit is pushed automatically; see `AGENTS.md` → "Git and GitHub".

**Velocity** is a new, equities-first, multi-asset trading system that executes through **Interactive Brokers Canada**. The operator's **SI2601** research framework supplies the candidate stocks. Velocity decides whether, when, how much and when to exit, under an independent risk engine. Real money starts only after paper trading and the evidence and safety gates pass, with a $300 test under a cap enforced in code; anything beyond the cap needs Gate J and the operator's explicit written approval (`docs/DECISIONS.md` ADR-012).

## The project goal (operator, 2026-10-09)

> "Select the stock from the SI2601 list and trade it on a **swing-trade** basis: buy low and sell high based on the analysis and market conditions the bot determines. **The orchestrator makes this decision.** This bot is not here to day trade, but to swing trade, and **buy at the right level and sell at the right levels**."

What this means for the design (each point follows the master prompt and the V1 evidence):

| Element | Owner | Rule |
|---|---|---|
| **Which stocks** | SI2601 / SF2601 / S2601 / S2602 | Only the research list. A score never places an order (§12) |
| **Whether, at what level, how much, when to exit** | **the Orchestrator** (Velocity's strategy + portfolio decision layer) | It decides the buy zone, stop/invalidation, sell targets and trail, using the stock's own analysis plus market and sector conditions |
| **Veto** | the independent risk engine | It can block or shrink any order. Nothing bypasses it (§25) |
| **Holding period** | swing: **days to weeks**, never intraday scalping | V1 lost at 15-minute holds; the only V1 study that passed was a daily trend rule |
| **Payoff shape** | wide right tail | V1 capped winners at about +90 bps by design; Velocity's sell rules must let winners run to the analysis target or the trail |
| **Proof** | each "right level" rule must beat simply buying at the next open, net of costs, in a pre-registered test | V1 found entry-level filters rarely beat simple entry; the level has to prove it adds value |

## Project layout

| Path | What it is | Who it is for |
|---|---|---|
| `PRODUCT.md` | **the product definition**: what Velocity is, the goal, the Orchestrator's job, scope, how it proves itself, releases, risks, decisions needed | everyone (operator review) |
| `ROADMAP.md` | **the roadmap**: stages, dates and gates from kickoff (Oct 12, 2026) to an earliest pilot (June 2027); what the operator decides and when; the next three session prompts | the operator and every session |
| `AGENTS.md` / `CLAUDE.md` | rules every AI session follows in this project (`CLAUDE.md` imports `AGENTS.md`) | every AI session (loaded automatically) |
| `docs/instructions/velocity_v2_master_prompt_v3.txt` | **the governing instruction**: architecture, rules, sprints S0–S20, gates A–J | every session (read first) |
| `docs/instructions/velocity_sprint_workplan.md`, `docs/instructions/velocity_sprint_dashboard.csv`, `docs/instructions/velocity_project_state.json` | the operator's initial Scrum templates | PM / every session |
| `docs/instructions/hedge.JPG` | the alpha-combination framework image (assessed in `docs/research/V1_RESEARCH_…/03_…`) | thinker |
| `docs/research/V1_RESEARCH_2026-10-04/` | **the research pack**: lessons from the old ETH bot (V1), performance, functions, ML, agents, dashboard, history, SI2601, IBKR, strategy research, timeline and program plan. Start with its `00_README.md` | every session |
| `resources/` | **proven V1 code**, copied (never moved), decoupled, fixed and tested, ready to attach as the `velocity_resources` package. See its `README.md` | designer / extractor / builder |
| `.claude/agents/` | the **agent team**: researcher, designer, thinker, pm, reviewer, extractor, board-keeper | Claude Code sessions opened in this repo |
| `README.md` | the GitHub landing page: what Velocity is and where to start | anyone opening the repo |
| `.github/workflows/tests.yml` | CI: the test suites, every 4 hours and on pull requests (S00-P16: the free Actions minutes; every session also runs them before it commits) | everyone (a red run is fixed first) |
| `.githooks/`, `scripts/git_push_pending.sh`, `.claude/settings.json` | automatic push after every commit, plus a catch-up push at the start of every Claude Code session | runs on its own |
| `SESSION_HANDOFF.md`, `PROJECT_STATE.json` | where things stand, how to resume from this folder's VS Code window, and the Trello setup steps | the operator and every session |
| `planning/backlog.json` → `SPRINT_DASHBOARD.md` and the Trello board | **the plan**: sprints, packages, tasks, gates, decisions. The dashboard and the board (https://trello.com/b/tDdOy0Ng/velocity-bot) are generated from it by `scripts/trello_sync.py`: local sessions sync after each push, and `.github/workflows/board-report.yml` every 2 hours at best | everyone |
| `.vscode/` | VS Code settings: the `.venv` interpreter, the test panel, recommended extensions | the operator |

## How to start the first build session

Open `~/Documents/velocity/` in VS Code and start Claude Code there, so the project rules and agents load. `SESSION_HANDOFF.md` explains this and has the paste-ready first message. For the first build session, paste:

> Start Velocity, package VEL-S00-P01/P02/P03. Read `SESSION_HANDOFF.md`, `START_HERE.md`, `PRODUCT.md`, `ROADMAP.md`, `docs/instructions/velocity_v2_master_prompt_v3.txt`, and `docs/research/V1_RESEARCH_2026-10-04/00_README.md` plus `02_VELOCITY_DEVELOPMENT_TIMELINE.md` first. V1 is live on the iMac: inventory it read-only and change nothing. Produce `PROJECT_MAP.md`, then update the backlog.

The next two prompts are in `docs/research/V1_RESEARCH_2026-10-04/02_VELOCITY_DEVELOPMENT_TIMELINE.md` §10.

## Decisions the operator should make before Sprint 3

1. **Authorize Google Drive** for Claude (Report Access, linked PDFs, Weekly Order history). Sprint 2 depends on it.
2. ~~Confirm that V1's standing rules do not carry over.~~ **Answered 2026-10-11 (D12):** "NO SHADOW WE WILL TEST WITH A FEW TEST DOLLARS FIST". Velocity has no shadow stage: after the edge, risk and reconciliation gates, it tests with a few real dollars under a hard cap (D18). Paper trading now comes first (D4, revised 2026-10-12: "i think we get started on paper and than move to real money once everything is running smoothly"), and the live account is connected read-only first. "Approve always approved" deploys and "trade to learn" still do not carry over. Full list: research `01_…` §13.3.
3. **IBKR set-up.** Options and costs are in `docs/research/V1_RESEARCH_2026-10-04/10_…` §12.
   - **Canadian-listed stocks cannot be automated:** IBKR Canada blocks API orders for Canadian-exchange products. Choose: US listings only, manual tickets for TSX names, or exclude them.
   - Cash or margin account.
   - A weekly 2-minute phone login for the Gateway (Sundays).
   - A second IBKR username for Velocity.
   - The market-data budget.
4. **A historical data source and budget** (survivorship-free equities).
5. **Whether V1 keeps running on the iMac** while Velocity is built.

## Ground rules that never change

- V1 (`~/Documents/kucoin_bot_project`, the iMac runtime, the Obsidian vault) is **read-only evidence**. Nothing in Velocity edits or depends on it at runtime.
- Evidence labels on every claim: PROVEN · INFERRED · PROPOSED · UNVERIFIED.
- No secrets in files. LIVE is never the default. Ambiguity fails closed.
