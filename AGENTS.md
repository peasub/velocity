# AGENTS.md: Velocity (project instructions for AI sessions: Claude Code, Codex)

**Velocity** is the project name; the master prompt calls it "Velocity 2.0". It swing-trades stocks from the SI2601 list through Interactive Brokers Canada. The **Orchestrator** decides buy level, size and sell levels from each stock's analysis and the market's condition. An **independent risk engine** can always veto. Product definition: `PRODUCT.md`.

> The authoritative project memory for AI sessions (master prompt §59). Keep it lean: knowledge goes into `docs/` and research notes, not here.

## Read first, every session
1. `START_HERE.md` → `PRODUCT.md` → `docs/instructions/velocity_v2_master_prompt_v3.txt` (the governing instruction; it wins on conflicts, except where a later operator decision, quoted in `planning/backlog.json` and recorded in an ADR, amends it: e.g. ADR-012).
2. `SESSION_HANDOFF.md`, `PROJECT_STATE.json` and `SPRINT_DASHBOARD.md`. The dashboard is generated from `planning/backlog.json`, the plan's single source of truth. Then run `.venv/bin/python scripts/trello_sync.py --report` to see what the operator added or changed on the Trello board.
3. `docs/research/V1_RESEARCH_2026-10-04/00_README.md`, then only the appendix relevant to the package.
4. `resources/README.md` before writing new code: proven, tested modules may already exist (it lists each with its tests).
5. Before building: `docs/VELOCITY_REQUIREMENTS.md` (requirement IDs), `docs/ARCHITECTURE.md` (modules, flow, state machine), `docs/DATA_CONTRACTS.md` (records, stores, known-at rules) and `docs/DECISIONS.md` (ADRs).
6. `docs/TEAM.md`: how the Dream Team works (the cycle, the daily loop, the queue, the Definition of Done).

## Non-negotiable rules
- **Swing trading, not day trading.** Daily decisions; holds of days to weeks. Universe = the SI2601 list only: only SI2601 stocks are traded, while studies test the logic on a broad, rules-based universe that is never traded (ADR-013).
- **Equities only, long or flat.** No short selling (SC-1). Options, futures and FX trading wait until equities are proven and the operator decides (requirements §9).
- **No crypto path.** No crypto symbols, venues, fees or 24/7 assumptions in Velocity; V1's crypto code never enters `velocity/` (master prompt §1).
- **Only US-listed stocks can be automated.** IBKR Canada does not allow API orders for Canadian-exchange products (CIRO DMR 3200; `docs/research/V1_RESEARCH_2026-10-04/10_…` §2.2). Never route an automated order to a Canadian exchange. Velocity trades **US-listed stocks only** (operator decision D1, 2026-10-11: "lets just do us only for now").
- **SI2601 never places an order.** Its levels are advisory hints that the Orchestrator re-checks against current data.
- **Risk is independent and final.** Nothing bypasses it. Startup reconciliation with IBKR before any order. IBKR is truth for holdings; Velocity's decision ledger is truth for intent.
- **The broker adapter is the only order path.** In a trading mode only `velocity.broker` (`BrokerReader`, `BrokerWriter`; ADR-016, ADR-017) talks to IBKR; research tools only read the paper account (ADR-014). Nothing else places, changes or cancels an order.
- **Modes DEV / BACKTEST / PAPER / LIVE-READ-ONLY / LIVE.**
  - There is no shadow stage. Operator decision D12, 2026-10-11: "NO SHADOW WE WILL TEST WITH A FEW TEST DOLLARS FIST".
  - Paper trading comes first. Operator decision D4, revised 2026-10-12: "i think we get started on paper and than move to real money once everything is running smoothly". It replaces the 2026-10-11 answer "no paper account we go live from begining".
  - Paper fills are simulated, so paper proves plumbing, not profit.
  - The live IBKR connection starts with IBKR's Read-Only API switch on.
  - Before every order, Velocity checks that the connected account matches its mode. Paper and live have separate Gateways, ports and mode files that must all agree; going live is never one switch (ADR-002 rule 4).
  - LIVE is never the default. Ambiguity fails closed.
- **Real money comes in two steps** (ADR-012).
  1. A **small-dollar live test** (sprint S16) runs only after the paper stage (S17, Gate I), the edge test (Gate D), the research-contract check (Gate E), the risk tests (Gate F), the reconciliation tests (Gate G) and a pre-test readiness report reviewed by Juno. It runs under a hard dollar cap the operator sets (D18: "the test buget is only $300"). The cap is enforced in code; ambiguity fails closed. No separate "go" is awaited (operator, S04-P06, 2026-10-12: "dont wait for me to say go you can always go"); those words cover only this capped test.
  2. Anything beyond the test cap needs Gate J **and** the operator's explicit written approval, given after the test results. D17's "approve" is not that approval.
  - Other V1 standing rules still do not apply: "approve always approved" deploys, "trade to learn".
- **Free data and no subscriptions** (operator decisions D5 and D6). The only fees are IBKR's trading commissions and currency conversion. Free history lacks delisted stocks, so every backtest states its survivorship bias.
- **No leakage.** Every input carries the time it became known (`known_at`). Decisions see only closed bars and research known by then, through clock-bound views (`MarketView`, `ResearchView`). The leakage test (`tests/velocity/test_features_leakage.py`) runs in CI on every registered feature. A leak invalidates the result (master prompt §19).
- **Evidence before trust:**
  - pre-register studies (hypothesis, controls, independent unit, pass/kill bar);
  - controls are "buy at next open" and "hold to horizon";
  - all results net of costs;
  - clustered statistics;
  - deflated Sharpe / PBO, and a trial budget;
  - purged walk-forward only for any model; never random-shuffled validation as primary evidence;
  - never claim profit, validation or readiness beyond the evidence.
- **Immutable experiment history.** A pre-registration is hashed when registered (its SHA-256 in the backlog note). Later changes are dated entries under its "Changes", never silent edits. Results, failed runs included, are never deleted or overwritten; a re-run is a new dated report (`docs/studies/PROTOCOL.md`).
- **No silent model promotion.** A model or rule set becomes Champion only through a written Champion/Challenger record, after the purged walk-forward gate and Gate D (S10; master prompt §20), never by a settings change. Until S10 no model is used.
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
- **Decisions are documented.** Every lasting choice is an ADR in `docs/DECISIONS.md` (its template and status rules are there); material changes follow master prompt §88. An ADR is PROPOSED until Juno has reviewed it. The team may accept it only when no operator-reserved subject is involved (requirements §8); otherwise only as far as the operator's own quoted words reach.
- **Where project memory lives** (master prompt §§58, 78): requirements, architecture, data contracts, config schema and decisions are the files of those names in `docs/`; V1 in `docs/V1_LESSONS_LEARNED.md` and `docs/V1_FORENSIC_AUDIT.md`; the research log is `docs/studies/` plus `docs/research/`; runbooks are in `docs/runbooks/`.
  Until §58's other files exist: SI2601 integration is ADR-010 and `DATA_CONTRACTS.md` §2; data architecture ADR-001; backtesting `ARCHITECTURE.md` §1 and `docs/PARITY.md`; risk requirements §§4, 7 and `ARCHITECTURE.md` §3; IBKR execution ADR-016 to ADR-018 and `ARCHITECTURE.md` §5. `MODEL_GOVERNANCE.md` comes with S10, operations and deployment with S18, `LIVE_READINESS_REPORT.md` before S16 (ADR-012).
- **One AI session = one major package, or 2–4 small ones.** End every substantial session with tests, updated state/dashboard/handoff files, and a logical commit (master prompt §§83–89).
- **Attribute decisions honestly.** Never write "the operator approved" without the operator's words.

## Git and GitHub
- **Repo:** `~/Documents/velocity`, a private GitHub repo `peasub/velocity` (origin, HTTPS, macOS Keychain credentials). Default branch `main`.
- **Branches:**
  - Commit small, logical steps to `main`, which must always pass the suites (run locally before every commit; CI runs on a schedule).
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
- **Tags at milestones** (master prompt §57 as amended by D12 and D4; ADR-012): `v0.1-discovery`, `v0.2-forensic-audit`, `v0.3-architecture`, `v0.4-data`, `v0.5-backtest`, `v0.6-models`, `v0.7-si2601`, `v0.8-ibkr-read-only`, `v0.9-paper`, `v0.95-test-dollars`, `v1.0-live-ready`. Push tags with `git push origin <tag>`.
- **CI:** `.github/workflows/tests.yml` runs every 4 hours, on pull requests and by hand, not on every push (S00-P16: a private repo gets 2,000 free Actions minutes a month, each job counts at least one minute, and per-push checks used them all by 2026-10-14): the `resources/` tests on Python 3.12 (plus the dashboard test; Python 3.11 once a day); the planning checks, `tests/` and `tests/velocity` with the hash-pinned `requirements/data.txt`, in one job. So every session runs the suites itself before it commits. Add each new test suite to CI when it is created.
- **Never commit:**
  - secrets (`.env`, keys, IBKR usernames or account numbers);
  - licensed market data (`/data/`);
  - runtime logs, state or ledgers.
  The `.gitignore` enforces most of this; check `git status` before committing.

## Planning and the Trello board
- **`planning/backlog.json` is the plan:** sprints, packages, tasks, acceptance criteria, gates and the operator's decisions.
  - `SPRINT_DASHBOARD.md` is generated from it (`python scripts/trello_sync.py --dashboard`). CI fails when the dashboard is stale or the backlog is invalid (`--check`).
- **The Trello board is a one-way view:** https://trello.com/b/tDdOy0Ng/velocity-bot.
  - A local session makes the board match the backlog itself after each push (`trello_sync.py --apply`, then `--verify`); `.github/workflows/board-report.yml` does it every 2 hours at best for cloud pushes (S00-P16). `--apply` refuses to run off `main`, with an uncommitted backlog, or when `main` differs from `origin/main`, so a stale checkout cannot move cards back. `.github/workflows/trello-sync.yml` runs by hand only.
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
    - If the board does not match the plan, the session fixes it before finishing: run `--apply` locally (or start the `trello-sync` Action by hand).
    - The operator asked for this on 2026-10-11: "put the trello to check the connection and make sure update is done at each conversation".
- **Cloud runs** (the scheduled routine) have no Trello credentials.
  - The session start reads `planning/BOARD_REPORT.md`, which `.github/workflows/board-report.yml` refreshes every 2 hours at best (GitHub runs scheduled jobs late or skips them). Local cycles refresh it too, with `trello_sync.py --report --report-file planning/BOARD_REPORT.md`, and commit it.
  - Run `git pull --rebase` before pushing, because that job also commits.
- **End every session** by updating the backlog. The `velocity-board-keeper` agent does this:
  - update statuses, ticks and notes;
  - add a plain-English `session_notes` entry for the operator, shown on the board's "Notes from Claude" card and on the dashboard;
  - update `SESSION_HANDOFF.md` and `PROJECT_STATE.json`;
  - commit.
- A local session writes to Trello only through `trello_sync.py --apply` after its own pushes (S00-P16), or when asked. Never print or commit Trello credentials.

## V1 is evidence, not code to run
- V1 (`~/Documents/kucoin_bot_project`, `~/kucoin-runtime-mirror`, the Obsidian vault "VELOCITY BOT") is **retired** (operator, 2026-12-04: "the old bot is off/retired but the imac is available"). Its files are evidence: read only; never edit, run, deploy or copy secrets from them. V1's files and jobs on the iMac stay read-only too: leave V1's own jobs (label prefix `com.velocitybot`) alone, and never copy or use V1's secrets and keys.
- **Velocity may use the iMac.** Operator, 2026-12-05: "you have permission to access the imac remotley. there is no such a law. you have full access." This reaches Velocity's own use of the machine, not V1's. Sessions reach it from the laptop with Velocity's own SSH key (`~/.ssh/velocity_imac`, user `spl`), never V1's key. Velocity's files there live outside `~/Documents` (`~/velocity-ibc`, later S18-P02's runtime folder), and its jobs carry their own `com.velocity.` label. The paper Gateway logs itself in there (S18-P10, `docs/runbooks/IMAC_PAPER_GATEWAY.md`).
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
- The cloud routine starts a cycle every 3 hours, on Sonnet 5.5; each member runs on the model `docs/team/MODEL_POLICY.md` names for its job (the operator delegated the model choice, 2026-11-03: "maybe ask the project manager Juno to decide which model to use"; Atlas decided, S00-P28). Every session, cloud or local, takes work through `scripts/team_queue.py` (`next`, then `claim --push`), so two cycles never build the same package.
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

**Effort:** set per job by the project manager in `docs/team/MODEL_POLICY.md`, checked by the CEO (operator, 2026-11-05: "split.. use the best model and effort accoridng to the task pm think is best. double check the work with the ceo to make sure we are using the best resources"; it replaced 2026-10-13's "keep it at extra high"). Pass both `effort` and `model` from that page when starting an agent with the Agent tool. Money-path code, its tests and reviews, study verdicts, pre-registrations and gates stay on Opus at `xhigh`; a reviewer is never on a weaker model or a lower effort than the author; `max` and Fable are not used. The role files' `effort: xhigh` is only the fallback.

## Communicating with the operator
Short, plain English. What changed, what is blocked, what decision is needed: one line each. No long tables unless asked.
