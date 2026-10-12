# AGENTS.md: Velocity (project instructions for AI sessions: Claude Code, Codex)

**Velocity** is the project name; the master prompt calls it "Velocity 2.0". It swing-trades stocks from the SI2601 list through Interactive Brokers Canada. The **Orchestrator** decides buy level, size and sell levels from each stock's analysis and the market's condition. An **independent risk engine** can always veto. Product definition: `PRODUCT.md`.

> This is a seed. Sprint 4 turns it into the Velocity repo's authoritative `AGENTS.md` (master prompt §59). Keep it lean: knowledge goes into `docs/` and research notes, not here.

## Read first, every session
1. `START_HERE.md` → `PRODUCT.md` → `docs/instructions/velocity_v2_master_prompt_v3.txt` (the governing instruction; it wins on conflicts).
2. `SESSION_HANDOFF.md`, `PROJECT_STATE.json` and `SPRINT_DASHBOARD.md`. The dashboard is generated from `planning/backlog.json`, the plan's single source of truth. Then run `.venv/bin/python scripts/trello_sync.py --report` to see what the operator added or changed on the Trello board.
3. `docs/research/V1_RESEARCH_2026-10-04/00_README.md`, then only the appendix relevant to the package.
4. `resources/README.md` before writing new code: proven, tested modules (286 tests, v0.1.2) may already exist.
5. Before building: `docs/VELOCITY_REQUIREMENTS.md` (requirement IDs), `docs/ARCHITECTURE.md` (modules, flow, state machine) and `docs/DECISIONS.md` (ADRs).

## Non-negotiable rules
- **Swing trading, not day trading.** Daily decisions; holds of days to weeks. Universe = the SI2601 list only.
- **Only US-listed stocks can be automated.** IBKR Canada does not allow API orders for Canadian-exchange products (CIRO DMR 3200; `docs/research/V1_RESEARCH_2026-10-04/10_…` §2.2). Never route an automated order to a Canadian exchange. Velocity trades **US-listed stocks only** (operator decision D1, 2026-10-11: "lets just do us only for now").
- **SI2601 never places an order.** Its levels are advisory hints that the Orchestrator re-checks against current data.
- **Risk is independent and final.** Nothing bypasses it. Startup reconciliation with IBKR before any order. IBKR is truth for holdings; Velocity's decision ledger is truth for intent.
- **Modes DEV / BACKTEST / PAPER / LIVE-READ-ONLY / LIVE.**
  - There is no shadow stage. Operator decision D12, 2026-10-11: "NO SHADOW WE WILL TEST WITH A FEW TEST DOLLARS FIST".
  - Paper trading comes first. Operator decision D4, revised 2026-10-12: "i think we get started on paper and than move to real money once everything is running smoothly". It replaces the 2026-10-11 answer "no paper account we go live from begining".
  - Paper fills are simulated, so paper proves plumbing, not profit.
  - The live IBKR connection starts with IBKR's Read-Only API switch on.
  - Before every order, Velocity checks that the connected account matches its mode.
  - LIVE is never the default. Ambiguity fails closed.
- **Real money comes in two steps.**
  1. A **small-dollar live test** (sprint S16) runs only after the paper stage (S17, Gate I), the edge test (Gate D), the risk tests (Gate F) and the reconciliation tests (Gate G). It runs under a hard dollar cap the operator sets (D18). The cap is enforced in code; ambiguity fails closed.
  2. Anything beyond the test cap needs Gate J **and** the operator's explicit written approval.
  - Other V1 standing rules still do not apply: "approve always approved" deploys, "trade to learn".
- **Free data and no subscriptions** (operator decisions D5 and D6). The only fees are IBKR's trading commissions and currency conversion. Free history lacks delisted stocks, so every backtest states its survivorship bias.
- **Evidence before trust:**
  - pre-register studies (hypothesis, controls, independent unit, pass/kill bar);
  - controls are "buy at next open" and "hold to horizon";
  - all results net of costs;
  - clustered statistics;
  - deflated Sharpe / PBO, and a trial budget;
  - purged walk-forward only for any model;
  - never claim profit, validation or readiness beyond the evidence.
- **Evidence labels on conclusions:** PROVEN (with source) · INFERRED · PROPOSED · UNVERIFIED.
- **Engineering:**
  - one engine for backtest and live;
  - small typed modules;
  - Decimal money math;
  - UTC plus exchange calendars;
  - telemetry with no side effects on decision state;
  - a knob budget (every setting has owner, evidence and rollback);
  - tests with every change;
  - no secrets in files or logs (macOS Keychain).
- **One AI session = one major package, or 2–4 small ones.** End every substantial session with tests, updated state/dashboard/handoff files, and a logical commit (master prompt §§83–89).
- **Attribute decisions honestly.** Never write "the operator approved" without the operator's words.

## Git and GitHub
- **Repo:** `~/Documents/velocity`, a private GitHub repo `peasub/velocity` (origin, HTTPS, macOS Keychain credentials). Default branch `main`.
- **Branches:**
  - Commit small, logical steps to `main`, which must always pass CI.
  - Use a short-lived branch `vel/<package-id>-<slug>` only for risky or multi-session work. Merge it fast-forward and delete it.
  - Never rewrite pushed history; never force-push.
- **Commit messages:**
  - `VEL-S00-P01: <what changed>` (the package ID first, master prompt §86), or `docs:` / `resources:` / `ci:` for housekeeping;
  - a body explaining why;
  - end AI-made commits with the agent's attribution line.
- **Push schedule** (operator rule, 2026-10-10):
  1. **Every commit is pushed immediately** by `.githooks/post-commit` (enable once per clone: `git config core.hooksPath .githooks`).
  2. **A catch-up push at the start of every Claude Code session** (`.claude/settings.json` SessionStart hook → `scripts/git_push_pending.sh`, run in the background) pushes anything the commit hook missed, for example when offline. It never commits, stages or forces, and it logs to `.git/velocity-catchup.log`.
     - Codex and other tools: run `sh scripts/git_push_pending.sh` at session start.
     - A clock-based macOS LaunchAgent was tried and removed (2026-10-10): macOS privacy protection blocks background jobs from reading `~/Documents` unless they are granted disk access.
  3. **End every work session** with a commit, so nothing lives only on disk.
- **Tags at milestones** (master prompt §57): `v0.1-discovery`, `v0.2-forensic-audit`, `v0.3-architecture`, `v0.4-data`, `v0.5-backtest`, `v0.6-models`, `v0.7-si2601`, `v0.8-ibkr-read-only`, `v0.9-test-dollars`, `v1.0-live-ready`. Push tags with `git push origin <tag>`.
- **CI:** `.github/workflows/tests.yml` runs on every push: the `resources/` tests on Python 3.11 and 3.12 (plus the dashboard test); the planning checks and `tests/`; and `tests/velocity` with the hash-pinned `requirements/data.txt`. Add each new test suite to CI when it is created.
- **Never commit:**
  - secrets (`.env`, keys, IBKR usernames or account numbers);
  - licensed market data (`/data/`);
  - runtime logs, state or ledgers.
  The `.gitignore` enforces most of this; check `git status` before committing.

## Planning and the Trello board
- **`planning/backlog.json` is the plan:** sprints, packages, tasks, acceptance criteria, gates and the operator's decisions.
  - `SPRINT_DASHBOARD.md` is generated from it (`python scripts/trello_sync.py --dashboard`). CI fails when the dashboard is stale or the backlog is invalid (`--check`).
- **The Trello board is a one-way view:** https://trello.com/b/tDdOy0Ng/velocity-bot.
  - Every push to `main` runs `.github/workflows/trello-sync.yml`, which makes the board match the backlog.
  - It needs the repo secrets `TRELLO_KEY` and `TRELLO_TOKEN`, and skips without them.
  - Managed cards carry a `velocity-id:` line. The operator's own cards are never touched.
- **The operator's channel back:**
  - ideas go in the Inbox list;
  - decisions are answered by commenting on the decision card.
  Sessions read both with `--report` and record accepted items in the backlog.
  - A decision answer is recorded only in the operator's own words.
- **Questions wait in "Your decisions"** (operator, 2026-10-11: "the trello agent job is to make sure if reposnses need they would be moved back to decision section"). This follows the Kanban practice of explicit board rules, with Done holding only finished work.
  - A Claude note that needs the operator's answer gets `"needs_reply": true`.
  - Its card (decision, gate, package or sprint) then sits at the top of "Your decisions" with the "Needs you" label, until the operator's answer is recorded as a later note.
  - `--check`, which runs in CI, rejects a Claude note that asks something but does not set `needs_reply` to true or false.
- **Hooks enforce the routine** (`.claude/settings.json`):
  - **At session start**, `scripts/hooks/session_start.py` puts into the session's context:
    - where things stand;
    - the latest session notes;
    - a live Trello check (`trello_sync.py --verify`): the token reaches the board, and the board matches the plan;
    - the board report: what waits on the operator, new comments after `comments_read_through`, Inbox ideas, and cards whose board state differs from the backlog.
  - **Your first reply** is a short brief to the operator from those notes, including the Trello check. Record each comment as a note on its entry in the operator's own words, and move `comments_read_through` forward.
  - **At every stop**, `scripts/hooks/stop_check.py` asks once:
    - to finish the routine if this session changed files after the plan was last updated, or left them uncommitted;
    - to push unpushed commits.
  - **After each new commit is pushed**, the same hook waits for the sync and runs `--verify`.
    - If the board does not match the plan, the session fixes it before finishing: re-run the `trello-sync` Action, or run `--apply` locally.
    - The operator asked for this on 2026-10-11: "put the trello to check the connection and make sure update is done at each conversation".
- **Cloud runs** (the scheduled routine) have no Trello credentials.
  - The session start reads `planning/BOARD_REPORT.md`, which `.github/workflows/board-report.yml` refreshes every hour.
  - Run `git pull --rebase` before pushing, because that job also commits.
- **End every session** by updating the backlog. The `velocity-board-keeper` agent does this:
  - update statuses, ticks and notes;
  - add a plain-English `session_notes` entry for the operator, shown on the board's "Notes from Claude" card and on the dashboard;
  - update `SESSION_HANDOFF.md` and `PROJECT_STATE.json`;
  - commit.
- Never write to Trello from a local session unless asked, or unless you are repairing a failed sync that the end-of-session check found. Never print or commit Trello credentials.

## V1 is evidence, not code to run
- V1 (`~/Documents/kucoin_bot_project`, the iMac runtime, `~/kucoin-runtime-mirror`, the Obsidian vault "VELOCITY BOT") is a **live trading system owned by another workstream**. Read only. Never edit, run, ssh, deploy, or copy secrets from it.
- Reuse V1 code only through `resources/` (copied, decoupled, tested, provenance recorded).

## The Dream Team (`.claude/agents/`, `docs/TEAM.md`)
Fifteen named agents in departments (S00-P12; the operator's "Pouria Notes" card, 2026-10-12). 🧭 Nova (`velocity-scrum-master`) runs every cycle:
- **Leadership:** 👔 Orion, CEO (`velocity-ceo`), and 📝 Iris, Secretary (`velocity-secretary`);
- **Agent Resources:** 🤝 Ari (`velocity-agent-resources`);
- **Program office:** 🧭 Nova, 📅 Atlas (`velocity-pm`) and 📋 Piper (`velocity-board-keeper`);
- **Engineering:** 📐 Rowan (`velocity-designer`), 🔧 Kai (`velocity-developer`), 🧪 Vera (`velocity-tester`) and 📦 Finch (`velocity-extractor`);
- **Research:** 🔎 Sage (`velocity-researcher`), 📊 Quinn (`velocity-thinker`) and 💹 Ellis (`velocity-financial-analyst`);
- **Trading desk:** 🎯 Remy (`velocity-senior-trader`; reviews only, never orders);
- **Quality:** ✅ Juno (`velocity-reviewer`).

How they work:
- The cloud routine starts a cycle every hour. Every session, cloud or local, takes work through `scripts/team_queue.py` (`next`, then `claim --push`), so two cycles never build the same package.
- The first cycle of each day runs the daily loop:
  - stand-up;
  - a blocker meeting led by Nova (`team_queue.py blockers`);
  - Ari's activation check (`team_queue.py idle`: every idle member gets a job);
  - skills update;
  - Atlas's board check, and Atlas assigns;
  - Iris's minutes.
- The first cycle of each week runs the weekly review (`team_queue.py weekly`): Orion's review, retro and top 3 priorities; Ari's training session; Iris's minutes in `docs/team/`.
- Every note an agent writes is signed `"by": "<id>"` (it shows on Trello under that name), and every finished step adds a `team.log` line.
- The team retires when every sprint is DONE.

Run at most **two agents in parallel**: larger waves exhausted the account's usage limits on 2026-10-04.

**Effort:** every Dream Team agent runs with `effort: max` (operator, 2026-10-12: "use max effort for now tell the agents to use max effort"). Pass `effort: "max"` when starting one with the Agent tool.

## Communicating with the operator
Short, plain English. What changed, what is blocked, what decision is needed: one line each. No long tables unless asked.
