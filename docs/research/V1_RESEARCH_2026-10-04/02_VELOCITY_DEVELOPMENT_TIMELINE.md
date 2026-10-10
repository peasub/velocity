# Velocity 2.0: development timeline

**Prepared:** 2026-10-04, by Claude (Opus 5.5).
**For:** the operator and the Velocity build sessions.
**Governed by:** `../../instructions/velocity_v2_master_prompt_v3.txt` (sprints S0–S20, gates A–J) and `../../instructions/velocity_sprint_workplan.md`. This document schedules them; it does not change their goals. Two schedule proposals (marked PROPOSED) need a `DECISIONS.md` entry under the master prompt §88.

---

## 1. Planning assumptions

| # | Assumption | If it is wrong |
|---|---|---|
| A1 | Start Monday **2026-10-05** (week 1) | shift every date |
| A2 | About **6 AI sessions per week** (roughly one a day, some days two); one session = 1 major package or 2–4 small ones (§83) | at 3 per week, the build weeks roughly double |
| A3 | Google Drive (Report Access, PDFs, Weekly Order) is reachable by week 2. The claude.ai Google Drive connector currently **needs authorization** | S2 slips one-for-one; Gate A slips |
| A4 | An IBKR Canada account with **paper trading** and API access exists by week 5; market-data subscriptions are decided by week 8 | S13 / S16 / S17 slip |
| A5 | A historical equity data source (ideally with delistings and corporate actions) is chosen and paid for by week 6 | S5 / S7 / S8 slip; backtests carry a survivorship label |
| A6 | V1 can keep running on the iMac during the build, or is stopped by operator decision; Velocity never touches it | if both run, iMac resources and the operating boundary must be planned (C7) |

## 2. What V1 teaches about pace

- **Coding speed was never the constraint.** V1 shipped about 121 releases in 128 days. Evidence was the constraint: about 3 closed trades per release, and about 70–90 trades were needed to detect a +20 bps change.
- **Velocity's evidence clock is slower still.** SI2601 runs **weekly**, its ledger horizons are 1W/1M/3M/6M, and swing trades last days to weeks.
  - Required sample: n ≈ ((1.96 + 0.84) × σ / effect)².
  - Example: σ = 600 bps per trade and a +100 bps edge need about 283 trades. A +150 bps edge needs about 126.
- **Consequence:** shadow and paper cannot *prove* profitability within a few months. They prove **behaviour and operations**, and show that forward results are consistent with the walk-forward backtest. Gates H and I must be written that way, before shadow starts. Live readiness then rests on:
  - backtest and walk-forward evidence;
  - shadow consistency;
  - paper-account operational proof;
  - a tiny, explicitly approved pilot.
- **PROPOSED schedule change 1:** start the **shadow run as soon as Gate F passes** (strategy, portfolio and risk tested, plus a minimal decision ledger). Today the dashboard makes it wait for S13–S15. Shadow sends no orders, so it does not need the broker adapter, and the evidence clock is the bottleneck.
- **PROPOSED schedule change 2:** run **S13-P01 (IBKR API evaluation)** alongside S4. The master prompt §3 says the API must be researched *before* the broker architecture is locked.

## 3. Overview: phases, gates and dates (base case)

| Weeks | Dates | Sprint(s) | Gate at end |
|---|---|---|---|
| 1 | Oct 5 – 11, 2026 | **S0** environment discovery, Velocity repo, Scrum files | |
| 2–3 | Oct 12 – 25 | **S1** V1 forensic audit (accelerated by this research) · **S2** SI2601 archive audit | **A** discovery complete (Oct 25) |
| 4 | Oct 26 – Nov 1 | **S3** requirements | |
| 4–5 | Oct 26 – Nov 8 | **S4** architecture + ADRs · **S13-P01** IBKR API evaluation (PROPOSED, parallel) | **B** architecture coherent (Nov 8) |
| 6–8 | Nov 9 – 29 | **S5** equity data foundation | |
| 8–9 | Nov 23 – Dec 6 | **S6** SI2601 research contract (parallel with S7) | |
| 9–11 | Nov 30 – Dec 20 | **S7** backtest engine | **C** backtest trustworthy (Dec 20) |
| 12–14 | Dec 21 – Jan 10, 2027 | **S8** baselines (light holiday weeks) | **D** baseline established (Jan 10) |
| 14–15 | Jan 4 – 17 | **S9** feature engine · historical SI2601 integration test | **E** research contract validated (Jan 17) |
| 16–18 | Jan 18 – Feb 7 | **S10** model research and governance | |
| 18–19 | Feb 1 – 14 | **S11** strategy engine | |
| 19–20 | Feb 8 – 21 | **S12** portfolio and independent risk | **F** risk tests pass (Feb 21) |
| 21–33 | Feb 22 – May 23 | **S16 shadow run** (PROPOSED early start), with weekly reviews | **H** shadow complete (May 23) |
| 20–22 | Feb 15 – Mar 7 | **S13** IBKR adapter (mocks, then paper) | |
| 22–23 | Mar 1 – 14 | **S14** persistence, reconciliation, recovery | **G** reconciliation tests pass (Mar 14) |
| 23–24 | Mar 8 – 21 | **S15** observability and operator dashboard | |
| 24–33 | Mar 15 – May 23 | **S17 IBKR paper run** (full order lifecycle) | **I** paper validated (May 23) |
| 25–30 | Mar 22 – May 2 | **S18** hardening, security, operations | |
| 34 | May 24 – 30 | **S19** live-readiness review | readiness report |
| 35+ | from May 31, 2027 | **S20** limited live pilot: **BLOCKED** by default | **J** explicit human approval |

**Range:** at 3 sessions a week, the build phases (weeks 1–24) stretch to about weeks 1–40, and readiness moves to about **September 2027**. Data or IBKR access delays move everything after them one-for-one.

## 4. Week-by-week chart (base case)

```
Week             1  2  3  4  5  6  7  8  9 10 11 12 13 14 15 16 17 18 19 20 21 22 23 24 25 26 27 28 29 30 31 32 33 34 35
S0  discovery    ■  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·
S1  V1 audit     ·  ■  ■  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·
S2  SI2601       ·  ■  ■  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·
S3  reqs         ·  ·  ·  ■  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·
S4  arch         ·  ·  ·  ■  ■  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·
S13-P01 API      ·  ·  ·  ·  ■  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·
S5  data         ·  ·  ·  ·  ·  ■  ■  ■  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·
S6  contract     ·  ·  ·  ·  ·  ·  ·  ■  ■  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·
S7  backtest     ·  ·  ·  ·  ·  ·  ·  ·  ■  ■  ■  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·
S8  baselines    ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ■  ■  ■  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·
S9  features     ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ■  ■  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·
S10 models       ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ■  ■  ■  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·
S11 strategy     ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ■  ■  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·
S12 risk         ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ■  ■  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·
S16 SHADOW       ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ■  ■  ■  ■  ■  ■  ■  ■  ■  ■  ■  ■  ■  ·  ·
S13 IBKR         ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ■  ■  ■  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·
S14 reconcile    ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ■  ■  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·
S15 dashboard    ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ■  ■  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·
S17 PAPER        ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ■  ■  ■  ■  ■  ■  ■  ■  ■  ■  ·  ·
S18 harden       ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ■  ■  ■  ■  ■  ■  ·  ·  ·  ·  ·
S19 readiness    ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ■  ·
S20 pilot        ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ▲
Gate                   A     B                 C        D  E              F        G                           H/I     J
```
■ = active · ▲ = earliest pilot, only with explicit approval · letters = gate due at the end of that week

## 5. Sprint detail

Package IDs follow the master prompt §86. IDs not already on the dashboard are **proposals**. Session counts are estimates.

**S0: environment discovery and project protection** · week 1 · 4–6 sessions · deliverable `PROJECT_MAP.md`
- P01 iMac inventory: read-only over SSH. **V1 is live there; touch nothing.**
- P02 V1 repos (largely mapped here, §1–§2 of `01_…`).
- P03 Obsidian vault (mapped).
- P04 SI2601/Drive access (local manuals found; Drive needs authorization).
- P05 runtime services. P06 data/logs/models.
- P07 create the Velocity repo, separate from V1.
- P08 Scrum files.
- *V1 lesson:* write the inventory to a file the next session reads; never rely on chat memory.

**S1: V1 forensic audit** · weeks 2–3 · 4–6 sessions · `V1_FORENSIC_AUDIT.md`, `V1_LESSONS_LEARNED.md`
- P01–P08: architecture, execution, strategy, models/features, risk, state, deployment/monitoring, git history.
- Start from `01_V1_LESSONS_RESEARCH.md` §5, §9 and §10. Re-derive performance with the managed audit runner, which V1's binding fresh-evidence gate requires before any formal performance review.

**S2: SI2601 archive audit** · weeks 2–3 · 5–8 sessions · `SI2601_ARCHIVE_AUDIT.md` · needs Drive
- P01 Report Access · P02 linked PDFs (sample across years, industries and outcomes) · P03 Drive AGENTS/manuals · P04 Weekly Order history · P05 validation semantics (resolve conflict C5, "mini-S2601" vs "mini-SF2601") · P06 point-in-time candidate timeline · P07 first contract schema.
- *Key output:* the **date of the earliest immutable weekly run**. It decides how much SI2601 history exists for S8.

**S3: requirements** · week 4 · 2 sessions · `VELOCITY_REQUIREMENTS.md`
Lock these with the operator:
- equities only, long/flat;
- cash or margin (PROPOSED: cash first);
- US and/or CA markets, and CAD/USD policy;
- daily decision cadence (PROPOSED, from V1 R2);
- confirm conflicts C1–C4 from the research (no V1 shadow/deploy/fee doctrines).

**S4: architecture** · weeks 4–5 · 6–8 sessions · `ARCHITECTURE.md`, `DECISIONS.md`, `AGENTS.md`
- One engine for backtest, shadow, paper and live, with pluggable clock, data and broker (V1 parity lesson).
- An immutable `DecisionRecord`; side-effect-free telemetry; a config schema with a knob budget; and the 12 proposed rules in `01_…` §13.2 written into AGENTS.md.

**S13-P01: IBKR API evaluation** · week 5 (PROPOSED parallel) · 1–2 sessions
- Compare the TWS API through IB Gateway with the IBKR Web API (OAuth 2.0).
- Criteria: unattended re-authentication, reconnects, order-ID idempotence, paper support.

**S5: data foundation** · weeks 6–8 · 8–10 sessions
- Schemas, security identity (IBKR contract IDs), exchange calendars, UTC storage, corporate actions, the raw → normalized layers, freshness gates.
- *V1 lesson:* freshness checks reject future or non-finite timestamps (V1 B14).

**S6: SI2601 contract** · weeks 8–9 · 5–7 sessions
- `ResearchProvider`, the file adapter first, validation levels, per-framework scales, duplicate and stale runs.
- Only archived, timestamped outputs are history (C9).

**S7: backtester** · weeks 9–11 · 8–10 sessions · **Gate C**
- Event timeline, fills, commission model (from IBKR's schedule; verified against paper reports later), spread and slippage, sessions, gaps.
- Deterministic tests with known answers.

**S8: baselines** · weeks 12–14 · 4–6 sessions · **Gate D**
- No-trade, SPY, matched industry ETFs, equal-weight SI2601 picks, simple momentum, trend filter.
- Every baseline is pre-registered and logged in the `STUDY_REGISTRY` with its power check.
- *This is the first answer to "does SI2601 add value?"*

**S9: feature engine** · weeks 14–15 · 6–8 sessions
- Versioned, leak-tested features; SI2601 fields as features only through the contract.

**S10: model research** · weeks 16–18 · 8–12 sessions
- Purged walk-forward splits, cluster-true n, calibration, ablation, and a registry with champion and challenger.
- The image's alpha-combination method enters here as a challenger only (`03_…`).

**S11: strategy** · weeks 18–19 · 6–8 sessions
- Explicit trade/no-trade intents, entries, exits judged against the hold counterfactual, regime gate, event policy.

**S12: portfolio and risk** · weeks 19–20 · 6–8 sessions · **Gate F**
- Sizing, concentration, loss and drawdown limits, stale data and research, duplicate orders, the kill switch.
- All mandatory risk tests (§53).

**S16: shadow** · weeks 21–33 · 2–4 build sessions, then **one review session a week**
- Price every candidate daily, traded or not, with controls.
- Anytime-valid monitors against the pre-registered backtest expectation.
- **Gate H** is written before the run starts:
  - behaviour within tolerance of the backtest;
  - zero unexplained decisions;
  - data-freshness and uptime targets met.

**S13: IBKR adapter** · weeks 20–22 · 8–12 sessions
- Contract qualification, market-data state (live / delayed / none), account state, orders, partial fills, cancels and rejects, reconnect.
- Paper first; no live code path enabled.

**S14: reconciliation** · weeks 22–23 · 6–8 sessions · **Gate G**
- Startup reconciliation, orphan and unknown-order detection, restart tests.
- *V1 lesson:* every P0 in V1 lived here: late fills, reversed positions, retry caps.

**S15: observability** · weeks 23–24 · 3–5 sessions
- Health states, a daily operator summary, and a weekly person-reviewed report (not an agent council).

**S17: paper** · weeks 24–33 · 3–5 build sessions plus weekly reviews · **Gate I**
- The full order lifecycle, disconnects, iMac restart, session transitions.
- Commission truth compared with the model.
- Paper fills are operational evidence, not profitability evidence.

**S18: hardening** · weeks 25–30 · 5–7 sessions
- Secrets, supervision, reboot behaviour, backups, log rotation, disk monitoring.
- *V1 lessons:* temp virtual-envs vanish on reboot; worktrees can fill the disk.

**S19: live readiness** · week 34 · 2 sessions · `LIVE_READINESS_REPORT.md`. Completing it authorizes nothing.

**S20: limited live pilot** · week 35 at the earliest · **BLOCKED** until the operator approves it explicitly, with a written risk envelope.

## 6. Evidence clocks (calendar-bound, cannot be rushed)

| Clock | Starts | Usable by | Note |
|---|---|---|---|
| SI2601 weekly runs | first archived run (S2 finds the date; local tabs show late August 2026) | ~40 runs by May 2027 if weekly since late August | the independent unit is the weekly run; industries are correlated |
| SI2601 3M outcomes | 3 months after each run | ~27 matured 3M cohorts by late May 2027 | 6M outcomes lag further |
| Shadow trades | week 21 | ~13 weeks (~63 sessions) by Gate H | count only independent decisions; monitor with an e-process |
| Paper operations | week 24 | ~10 weeks | needs at least one month-end, one holiday and one forced restart |
| Market holidays in window (US) | — | — | Thanksgiving Nov 26 · Christmas Dec 25 · New Year Jan 1 · MLK Jan 18 · Presidents Feb 15 · Good Friday Mar 26 · Memorial Day May 31. Canadian holidays differ; use the exchange calendar library |

## 7. Milestones (git tags, master prompt §57)

| Tag | Target | Condition |
|---|---|---|
| `v0.1-discovery` | Oct 11, 2026 | `PROJECT_MAP.md` |
| `v0.2-forensic-audit` | Oct 25 | Gate A |
| `v0.3-architecture` | Nov 8 | Gate B |
| `v0.4-data` | Nov 29 | S5 done |
| `v0.5-backtest` | Dec 20 | Gate C |
| `v0.7-si2601` | Jan 17, 2027 | Gate E |
| `v0.6-models` | Feb 7 | S10 done (the tag numbers keep the master prompt's names, even though this one lands after v0.7) |
| `v0.8-shadow` | Feb 22 start · May 23 complete | Gate H |
| `v0.9-paper` | May 23 | Gate I |
| `v1.0-live-ready` | May 30 | readiness report; still no live order |

## 8. Operator decision points

| When | Decision |
|---|---|
| Week 1 | Authorize Google Drive for Claude; V1 keeps running or stops; Velocity's runtime host (the iMac, alongside V1?) |
| Week 4 (S3) | Requirements: markets, long/flat, cash vs margin, CAD/USD; confirm V1 doctrines do **not** carry over (C1–C4) |
| Week 5 (S4) | Broker API approach; data vendor and budget |
| Week 14 (Gate D) | Baselines in: continue, re-scope, or stop if SI2601 shows no value over its benchmarks |
| Week 20 (Gate F) | Risk limits and the shadow-run plan, with its pre-registered Gate H criteria |
| Week 33 | Go/no-go for the readiness review |
| Week 35+ | Pilot approval and risk envelope (Gate J) |

## 9. Risks to the schedule

- **No Drive access:** S2 cannot finish, and Gate A blocks. Authorize the connector early.
- **SI2601 history shorter than hoped:** S8 cannot answer the value question with confidence. Keep building, but label the conclusions exploratory and extend shadow.
- **Equity data without delistings:** backtests carry survivorship bias. Label it, and do not present the results as definitive (§34).
- **IBKR re-authentication cannot run unattended:** S18 must design an operator step; paper stays supervised.
- **Scope creep, V1's main failure mode:** each added component must pass an ablation (§72). Keep a knob and agent budget. Review the backlog at every sprint end.

## 10. The next three sessions (ready to paste)

1. *"Start Velocity 2.0, package VEL-S00-P01/P02/P03. Read `~/Documents/velocity/docs/instructions/velocity_v2_master_prompt_v3.txt` and everything in `~/Documents/velocity/docs/research/V1_RESEARCH_2026-10-04/` first. V1 is live on the iMac: inventory it read-only and change nothing. Produce `PROJECT_MAP.md`."*
2. *"Continue Velocity, VEL-S00-P04 to P08: SI2601/Drive discovery (local manuals are in `~/Desktop/Files/`), runtime and data inventory, create the separate Velocity repo, and initialize the Scrum files (PROJECT_STATE.json, SPRINT_DASHBOARD.md, SESSION_HANDOFF.md, BACKLOG.md, SPRINT_PLAN.md) using the dates in `02_VELOCITY_DEVELOPMENT_TIMELINE.md`."*
3. *"Continue Velocity, Sprint 1: formalize `docs/V1_FORENSIC_AUDIT.md` and `docs/V1_LESSONS_LEARNED.md` from `01_V1_LESSONS_RESEARCH.md`, re-deriving V1 performance through the managed audit runner."*
