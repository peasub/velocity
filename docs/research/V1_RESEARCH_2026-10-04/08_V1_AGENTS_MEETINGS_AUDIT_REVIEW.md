# 08 · V1 agents, meetings and Audit+: a senior engineering review for Velocity 2.0

**Date:** 2026-10-04 · **Author:** Claude (review agent, read-only) · **Status:** research input, not an approval.
**Scope:** V1's scheduled "agents", the agents' meeting (secretary, chair, roll call), the Audit+ loop and its registers, and how the operator and the AI developers (Claude, Codex) worked together. It ends with a proposed operating model for Velocity 2.0.
**Read with:** `01_V1_LESSONS_RESEARCH.md` §8 (agent summary), §13.3 (conflicts C1–C11) and the Velocity master prompt §§48, 52, 76–78, 82–89.

---

## 0. Plain-English summary

1. **V1's "agents" were not AI.** They were 24 ordinary Python report scripts that the trading bot started on timers (every 10 minutes to every 6 hours). They had human job titles: CEO, chair, secretary, HR/educator. The only AI in the loop was the Claude or Codex session that a person started. *(PROVEN: `sidecar/support_agent_supervisor.py` `build_default_jobs` runs `python -m …` subprocesses.)*
2. **The "CEO" (ORCH V2, the live decision brain) never read the agents' meeting.** The secretary's `for_orch` section went to dashboards and to Claude's reading list, not to the ranker. Of the 24 agents, only one (`brain_review_ml`, which rebuilds the closed-trade corpus) fed the live path. *(PROVEN: vault `Research/s148-second-brain-ceo-wiring.md` item 3; live brain feed heading "report-only, no live ranker consumer"; `latest_agent_value.json` 2026-10-04: one LIVE_INPUT.)*
3. **It ran reliably and cost little machine time, but most of the time went to one job.** Over the last 7 days the jobs used about 268 wall-clock minutes a day; `brain_review_ml` used 181 of them (68%), while no ML model was live. Before a September fix it used 554 of about 640 minutes. *(PROVEN: my recount of `run_logs/support_agent_*.log` START/DONE markers; `config.py` S175 comment.)*
4. **Process health was not usefulness.** The roll call showed every agent green (100% success) while 16 of the 18 enabled agents had no verified evidence and none had a verified effect on a decision. *(PROVEN: `latest_agent_meeting.md` 2026-10-04 "Evidence and Decision Status" table.)*
5. **The meeting kept asking questions that were already answered.** An "arm ps4d" item escalated for 161 meetings; a known dead-end sat at P0 for 89 meetings; an answered "bad entry" question came back through a second producer and reached P0 at 47 meetings; entry questions occupied 44 meetings while the losses were at the exit. *(PROVEN: comments in `sidecar/trade_quality/brain_feed.py` and `audit_discipline.py`; vault `Sidecars/agent-intelligence-loop.md`.)*
6. **The meeting lost its memory at least five times.** Version bumps and schema changes reset the meeting counter to #1 and dropped carried-over items. *(PROVEN: see §3.9.)*
7. **Audit+ grew into a 25-step contract plus a 17-section doctrine, and every scheduled run failed.** All 62 natural runs from 23–30 September printed `AUDIT_PLUS_INVALID`; ten judgment steps can never pass on a timer. A September redesign split runs into "evidence" and "review" runs. *(PROVEN: S183 census, `~/kucoin-audit-deliverables/2026-09-30-s183/census/audit_loop_census.md`.)*
8. **The review machinery became larger than the trading code.** The meeting/audit/register modules total about 25,800 lines; the core live path (main, engine, strategy, execution, ORCH V2, TP, state, config) totals about 22,800. The latest Audit+ report is 598 lines. *(PROVEN: `wc -l`, see §4.12.)*
9. **What earned its keep were small, single-question instruments**: the profit scoreboard, the counterfactual family scoreboard, loss forensics, the act-floor reachability check, the replay↔live parity check, the sequential ship monitor and the independent raw recount. Each one changed a decision. *(PROVEN: §4.11.)*
10. **Human–AI lessons:** binding rules were added after each failure and rarely removed; one doctrine ("the fee is banned as a lever") kept the largest cost off the table for months; numbers stated from memory were wrong several times; gateway docs drifted; the operator objected to an agent writing "we agreed". *(PROVEN: §5.)*
11. **For Velocity (PROPOSED):** no scheduled LLM agents. Use deterministic reports on events (trade closed, weekly SI2601 run, release, incident), one person-reviewed weekly review, three on-demand Claude Code subagents (reviewer, research, PM) with written stop rules, a 12-item audit checklist, and hard budgets on alerts and process size. See §6.

---

## 0.1 Evidence labels, sources and limits

- **PROVEN** = read directly in a named file, log or vault page, or recomputed by me from raw files (method stated). **INFERRED** = my reasoning from proven facts. **PROPOSED** = my recommendation for Velocity. **UNVERIFIED** = stated somewhere but not checked by me.
- **Sources read (all read-only):** V1 repo at `a454538f` (working tree, branch `codex/imac-v8.42-candidate-9a9afcb8`); the vault `~/Documents/Obsidian/VELOCITY BOT/`; the live mirror `~/kucoin-runtime-mirror/imac/CURRENT/runtime/` (reports generated 2026-10-04 up to about 21:03 UTC, V9.54); the S183 census package; the Velocity master prompt and sprint workplan.
- **Recount method for cost (PROVEN):** parse `=== <ts> START <job> ===` / `=== <ts> DONE <job> rc=… timeout=… ===` pairs in `run_logs/support_agent_*.log`; sum DONE−START for runs whose DONE falls in the window ending 2026-10-04 20:05 UTC. These are subprocess wall-clock minutes on the iMac, not CPU time and not LLM tokens. Script: scratchpad `agent_org/cost.py`.
- **Not done:** no SSH, no runs, no edits to V1. I did not re-run any agent. I did not read the large `_archive` vault files. The "meeting quality" grade in §3.11 is my own application of the S175 scorecard to the live 2026-10-04 meeting, not an output of V1.

---

## 1. Org chart, data flow and schedule

### 1.1 What the agents were

- **PROVEN:** a supervisor inside the live bot process (`sidecar/support_agent_supervisor.py`) starts each job as a separate Python subprocess in its own process group, with a per-job timer, a first-run delay and a timeout. Output goes to `run_logs/support_agent_<job>.log` and to report files under `PRL/REPORTS/`.
- **PROVEN:** every job is "report-only": it may not place orders, change config or state, or promote a model (docstrings and `AGENT_VALUE` header in `sidecar/trade_quality/agent_value.py`).
- **PROVEN:** the human roles were layered on top in prose: "ORCH V2 = CEO", "Chair = ops manager", "Secretary = chief-of-staff", and from 2026-07-28 "the secretary is the standing HR/educator" (`brain_feed.py` header; `CLAUDE.md` TEACHING LEG).
- **INFERRED:** the titles overstated authority. A script that re-renders a report every 30 minutes cannot "chair", "teach" or "decide"; the deciding was always done by a person or by a Claude/Codex session reading the output.

### 1.2 The org chart as designed (PROVEN from `brain_feed.py` header and vault `agent-intelligence-loop.md`)

```mermaid
flowchart TB
    OP["Operator (human)<br/>ideas, capital, standing authorities"]
    SM["Senior manager = Claude or Codex session<br/>final technical calls (2026-06-10 mandate)"]
    CEO["ORCH V2 = 'CEO'<br/>live mode + ranking decision"]
    ML["ML 'intellect'<br/>brain_review_ml models"]
    CHAIR["opportunity_chair = 'ops manager'<br/>missed-money fix lanes"]
    SEC["brain_feed = 'secretary / chief-of-staff / HR'<br/>agenda, for_orch, for_ml, SPRINTS_V2"]
    MEET["agent_meeting = roll call<br/>attendance, value ledger"]
    DESK["Desk agents<br/>miner, trade_log, orch_v2_eval, orch_v2_secretary,<br/>math_auditor, readiness, giveback, deep cycle"]
    AP["audit_plus = 'investigator'<br/>window + loss forensics, contract"]
    OP --> SM
    SM --> CEO
    DESK --> CHAIR --> SEC
    DESK --> AP --> SEC
    SEC --> MEET
    SEC -. "for_orch (intended)" .-> CEO
    SEC -. "for_ml (intended)" .-> ML
    ML -. "bounded tilt (intended)" .-> CEO
```

### 1.3 The data flow as it actually worked (PROVEN unless marked)

```mermaid
flowchart LR
    subgraph IMAC["iMac: live bot process"]
      BOT["main.py → engine → strategy → ORCH V2 → 5 hard gates → execution"]
      TAPE[("PRL: heartbeats, telemetry bus,<br/>trade ledger, logs, state")]
      SUP["support_agent_supervisor<br/>2 worker lanes, poll 30 s"]
      BOT --> TAPE
      SUP --> JOBS
      subgraph JOBS["18 enabled report jobs"]
        MINER[daily_opportunity_miner 15m]
        TLOG[trade_log 30m]
        BRML[brain_review_ml 1h]
        GUARD[ml_feed_integrity_guard 30m]
        AUD[audit_plus 3h]
        CHAIR2[opportunity_chair 1h]
        FEED[brain_feed 30m]
        MEET2[agent_meeting 1h]
        OTHER[10 others]
      end
      TAPE --> MINER & TLOG & BRML & OTHER
      MINER --> CHAIR2 & AUD
      BRML --> GUARD --> AUD
      AUD --> FEED
      CHAIR2 --> FEED
      TLOG --> FEED
      OTHER --> FEED
      FEED --> MEET2
      FEED --> SPR["SPRINTS_V2.md marker section"]
      BRML -->|"closed-trade corpus (the ONLY live input)"| BOT
    end
    subgraph MAC["MacBook: human + AI session"]
      RUN["managed_audit_runner.py<br/>pull, verify snapshot, isolated workspace"]
      SESS["Claude / Codex session<br/>reads feed, writes 4 receipts"]
      REG[("FIX_REGISTER, SHIP_LEDGER,<br/>STUDY_REGISTRY, LOOP_LESSONS")]
      REL["release: build → stage → stop → start → verify → arm"]
    end
    TAPE -. "one-way copy" .-> RUN --> SESS --> REG --> REL --> BOT
    FEED -. "read by people, dashboard" .-> SESS
```

- **PROVEN:** `for_orch` / Brain Feed is consumed by dashboard and report code, not by `orch_v2.py` or `strategy.py` (vault `s148-second-brain-ceo-wiring.md`, "Control-plane boundary"). The live feed heading on 2026-10-04 reads "ORCH evidence for coding review — report-only, no live ranker consumer".
- **PROVEN:** no ML model influenced the brain at review time: `ml_effective_eligible False`, reason `chronological_gate_missing; serving_feature_gate_failed: unserved_model_features=45; promotion_contract_failed` (live `latest_brain_feed.md`, ORCH status line). The secretary digest lists PSYCH OFF, MiroFish OFF, PS4d-at PARKED, PM fusion OFF; only the MTF trend bias is a live tilt, and the input meter grades it NOISE (n=734).
- **PROVEN:** the human loop closed only through the MacBook session: the managed runner pulls evidence one way from the iMac, the session writes receipts and registers, and changes reach the bot only through a full release (`scripts/managed_audit_runner.py` header; vault `other/claude-codex-runbook.md` §§3–5).
- **INFERRED:** the real org chart was "18 report scripts → one AI session → a release". The meeting was a reading list for that session.

### 1.4 Supervisor mechanics (PROVEN: `support_agent_supervisor.py`, `config.py` lines 2160–2340)

| setting | value | why / history |
|---|---|---|
| start delay after bot start | 120 s | jobs start after the bot is warm |
| poll interval | 30 s | scheduler tick |
| worker lanes (`support_agent_max_concurrency`) | 2 | V8.40/S143: one 17-minute brain review used to block every other job; rollback = 1 |
| generic timeout | 1,800 s | `brain_review_ml` has its own 3,600 s (runs reached 1,705 s) |
| retries | at most 3 early retries per normal epoch, up to 60 s jitter | constants `MAX_EARLY_RETRIES_PER_NORMAL_EPOCH`, `MAX_FAILURE_RETRY_JITTER_SEC` |
| semantic failure | rc 78 when a job prints a typed hard-failure token while returning 0 | added 2026-08-30 so a "successful" process with an invalid epoch cannot feed downstream jobs |
| `depends_on` | mutual exclusion plus "producer must have succeeded" | only `agent_meeting` sets `requires_dependency_success=False`, so it can report failed producers (S163) |
| process isolation | each job in its own session; stop = SIGTERM then SIGKILL of the group | so nested writers cannot survive a release cutover |
| version pinning | child env `BOT_VERSION` = the parent's loaded version | a source bump cannot relabel an older running bot's children |

### 1.5 The schedule: every job, cadence, dependencies and measured cost

Cadence and offsets are the `config.py` values (first run = 120 s + offset). Runs and minutes are my recount over the 7 days ending 2026-10-04 20:05 UTC (§0.1). "fail" = DONE with rc ≠ 0; there were no timeouts in the window.

| # | job | enabled | cadence | first run | depends on | timeout | runs / 7 d | min / day | longest run | fail |
|---:|---|:-:|---|---:|---|---:|---:|---:|---:|---:|
| 1 | audit_watch | yes | 15 min | 120 s | – | 1,800 s | 673 | 4.2 | 47 s | 0 |
| 2 | daily_opportunity_miner | yes | 15 min | 180 s | – | 1,800 s | 671 | 1.1 | 3 s | 0 |
| 3 | trade_log | yes | 30 min | 450 s | – | 1,800 s | 338 | 0.4 | 3 s | 0 |
| 4 | readiness_efficacy | yes | 1 h | 810 s | – | 1,800 s | 173 | 0.1 | 1 s | 0 |
| 5 | second_brain | **no** (S148; runs on the MacBook) | 1 h | 870 s | – | 1,800 s | 0 | 0 | – | – |
| 6 | audit_plus | yes | 3 h | 820 s | brain_review_ml, miner, ml_feed_integrity_guard | 1,800 s | 67 | 36.4 | 274 s | 3 |
| 7 | agent_meeting | yes | 1 h | 940 s | brain_feed (observer) | 1,800 s | 172 | 5.8 | 77 s | 0 |
| 8 | psych2_positioning | **no** (retired S177) | 10 min | 320 s | – | 1,800 s | 22 | 0.2 | 5 s | 0 |
| 9 | psych2_index | **no** (retired S177) | 10 min | 380 s | – | 1,800 s | 22 | 0.1 | 1 s | 0 |
| 10 | pm_fusion | **no** (retired S177) | 10 min | 440 s | – | 1,800 s | 23 | 0.0 | 1 s | 0 |
| 11 | psych2_validate | **no** (retired S177) | 6 h | 1,020 s | – | 1,800 s | 1 | 0.0 | 2 s | 0 |
| 12 | pm_fusion_validate | **no** (retired S177) | 6 h | 1,080 s | – | 1,800 s | 1 | 0.0 | 2 s | 0 |
| 13 | opportunity_chair | yes | 1 h (was 6 h) | 780 s | miner | 1,800 s | 173 | 0.2 | 2 s | 0 |
| 14 | brain_review_ml | yes | 1 h | 300 s | – | **3,600 s** | 179 | **181.4** | 1,758 s | 7 |
| 15 | deep_improvement_cycle | yes | 3 h | 1,020 s | – | 1,800 s | 64 | 1.4 | 39 s | 0 |
| 16 | hygiene_curator | yes | 6 h | 720 s | – | 1,800 s | 38 | 6.7 | 97 s | 0 |
| 17 | ml_feed_integrity_guard | yes | 30 min | 420 s | brain_review_ml | 1,800 s | 335 | 11.1 | 22 s | 0 |
| 18 | ps_health_monitor | yes | 30 min | 360 s | – | 1,800 s | 337 | 0.2 | 2 s | 0 |
| 19 | sprint_report_card | yes | 1 h | 420 s | – | 1,800 s | 175 | 0.3 | 4 s | 0 |
| 20 | orch_v2_eval | yes | 1 h | 420 s | – | 1,800 s | 175 | 1.7 | 8 s | 0 |
| 21 | orch_v2_secretary | yes | 10 min | 480 s | – | 1,800 s | 998 | 9.0 | 27 s | 0 |
| 22 | math_auditor | yes | 6 h | 420 s | – | 1,800 s | 39 | 0.0 | 1 s | 0 |
| 23 | brain_feed | yes | 30 min | 880 s | audit_plus, opportunity_chair | 1,800 s | 334 | 7.1 | 42 s | 0 |
| 24 | giveback_exit_replay | yes | 3 h | 660 s | – | 1,800 s | 66 | 0.2 | 7 s | 0 |
| | **total** | 18 on | | | | | | **≈ 267.5** | | |

Notes:
- **PROVEN:** the 6 disabled jobs ran until 2026-09-27 (last log entries 22:18–23:47 UTC), which is when S177 retired the PSY2/PM lanes. `second_brain` last ran on the iMac on 2026-09-06.
- **PROVEN:** the 24-hour picture is the same shape: 271.8 min/day, `brain_review_ml` 188.5 (26 runs, longest 1,582 s).
- **PROVEN history:** in the 24 h measured for S175 (2026-09-27), `brain_review_ml` used 554 of about 640 agent-minutes (85%), up to 1,705 s per run against a 1,800 s timeout. V9.36 stage timing then showed `advanced_research_lab` took 1,150 of 1,469 s with no consumer; capping it to once a day brought a run to about 5 minutes (`config.py` comments at `support_agent_brain_review_interval_sec`; vault `meeting-reviews-s175.md` S17). My 7-day recount still shows 181 min/day, so the job remains the dominant cost.
- **PROVEN:** in addition, 12 OX-era agents (5 `profit_plan_*`, `veto_overfilter_replay`, `window_geometry`, `window_supply`, `window_supply_diagnosis`, `mtf_skill`, `advisor_scoreboard`, `orch_v2_mode_study`) were removed from the roster at V8.14.2; their logs stop on 2026-06-27. The meeting counted 29 enabled agents on 2026-06-23 (vault `Sidecars/agent-meeting.md`).
- **INFERRED:** cost in machine minutes was never the real cost. The real cost was attention: every run rewrote reports that a person or AI session then had to read, reconcile and defend.

---

## 2. The 24 agents, one by one

### 2A. Identity: question, inputs, outputs, consumers

Questions and consumers are verbatim from `AGENT_VALUE` (`sidecar/trade_quality/agent_value.py`, test-checked link tokens). Inputs and outputs come from the job docstrings and `agent_meeting` report targets (PROVEN).

| # | agent | decision question | main inputs | main outputs | declared consumers |
|---:|---|---|---|---|---|
| 1 | audit_watch | Is the live bot healthy right now (errors, halts, state)? | bot log, `state.json` | `latest_auto_audit.md` | secretary_digest |
| 2 | daily_opportunity_miner | Which real moves did we miss or catch? | price/heartbeat tape | `daily_opportunity_report.md`, annotations CSV | opportunity_chair, audit_plus |
| 3 | trade_log | What did each closed trade decide at each node, and which disease repeats? | trade ledger, ORCH/MTF/PS6 nodes | `TRADE_LOG.md`, `latest_trade_node_records.json` | brain_feed, opportunity_chair |
| 4 | readiness_efficacy | Which gate is the real bottleneck when money is missed? | `trade_readiness_log.csv`, miner windows, ledger | `latest_trade_readiness_efficacy.md` | secretary_digest |
| 5 | second_brain | Is the Obsidian vault linked, indexed and current? | vault pages, indexer log | `latest_second_brain_health`, `.maintenance/next-task.md` | none (relocated to a MacBook LaunchAgent) |
| 6 | audit_plus | Why did we miss or lose money, and is the doctrine applied? | miner windows, heartbeats, telemetry bus, ledgers, ML artifacts, registers | `latest_audit_plus.{md,json}`, ML improvement loop, run archive | brain_feed, secretary_digest, ml_improvement_loop |
| 7 | agent_meeting | Is every agent alive, and is its output used? | job table, run logs, latest reports, brain feed | `latest_agent_meeting.{md,csv}`, `latest_agent_value.json` | none (operator, dashboard) |
| 8 | psych2_positioning | Crowd positioning (funding, long/short) for the PM outlook | free exchange endpoints | `P5/psych2_positioning_latest.json` | behavioral_index |
| 9 | psych2_index | Behavioural sentiment index for the PM outlook | Fear & Greed, attention, positioning | `P5/psych2_bsi_latest.json` | pm_fusion |
| 10 | pm_fusion | 60-minute PM outlook nudge for the brain's p_win | BSI, MiroFish, macro news | `P5/pm_fusion_outlook_latest.json` | phase_d_tick (tilt knob off) |
| 11 | psych2_validate | Does the PSY2 index predict the forward move? | BSI history, heartbeats | `latest_psych2_skill.json` | secretary_digest |
| 12 | pm_fusion_validate | Does the fused PM nudge predict the 60-minute move? | fusion history, heartbeats | `latest_pm_fusion_skill.json` | phase_d_tick, secretary_digest |
| 13 | opportunity_chair | Which fix lane owns each missed-money cause? | miner annotations, trade-log records, PT reports, brain feed | `latest_opportunity_chair.md`, `..._action_plan.csv` | brain_feed |
| 14 | brain_review_ml | Rebuild the closed-trade corpus the live brain learns from, plus ML artifacts | telemetry, ledgers, ML archive | corpus, model artifacts, brain review report | `orch_v2.py`, `strategy.py` (LIVE) |
| 15 | deep_improvement_cycle | Refresh blocked_trade_feedback, the P5 ledger join, TP effectiveness and research outputs (sole producer) | logs, ledgers, P5 | `blocked_trade_feedback.csv`, P5 ledger join, deep report | ml guard, telemetry bus, audit_plus |
| 16 | hygiene_curator | Is PRL/P5 clutter archived without touching live files? | PRL/P5 tree | archive moves, curator report | none |
| 17 | ml_feed_integrity_guard | Is the ML feed canonical and uncontaminated before anyone reads it? | central ML archive vs local feeds | guard report (OK/WARN/FAIL) | brain_feed, ml_improvement_loop |
| 18 | ps_health_monitor | Are PSYCH/sidecar exits and plumbing behaving? | win rate, SIDECAR_EXIT ratio, cell streaks, plumbing tokens | `latest_ps_health_monitor.md`, alerts | secretary_digest |
| 19 | sprint_report_card | CONTINUE, ROLLBACK or FIX after 24 hours of the current version? | trailing 24 h vs a V8.8 baseline | `latest_sprint_report_card.md` | secretary_digest |
| 20 | orch_v2_eval | What EV does the brain see per cell, and can it clear its own act floor? | closed-trade corpus, live ranker functions | `latest_orch_v2_eval.md` (incl. act-floor reachability) | secretary_digest, orch_v2_secretary |
| 21 | orch_v2_secretary | Is the brain wired as configured, and where does missed money attribute? | config/knobs, ORCH logs, eval | `latest_orch_v2_secretary.md` | brain_feed |
| 22 | math_auditor | Do the indicator formulas match their canonical definitions? | indicator code vs reference values | `latest_math_audit.{json,md}` | brain_feed |
| 23 | brain_feed | What is on the agenda, what was planned, and what should the chair decide? | all of the above | `latest_brain_feed.{json,md}`, secretary digest, SPRINTS_V2 section | agent_meeting, opportunity_chair, audit_plus |
| 24 | giveback_exit_replay | Would a profit-lock trail have kept more of the right-side trades? | closed trades, heartbeat paths | `latest_giveback_exit_replay.md` (terminal verdict) | brain_feed |

### 2B. Value: verdict, measured usefulness, failures, recommendation

"Verdict" = live `latest_agent_value.json` (2026-10-04 11:02 PDT; 52 closed trades in the prior 7 days; no broken consumer links). "Recommendation" is **PROPOSED** for Velocity.

| # | agent | verdict | measured usefulness (evidence) | notable failures (evidence) | Velocity |
|---:|---|---|---|---|---|
| 1 | audit_watch | HEALTH | Health snapshot every 15 min; 0 failures in 7 d (PROVEN, recount). No documented decision it changed (UNVERIFIED). | Overlap with deep cycle was misjudged as duplication (S177, below). | **Rebuild as** the daily operator summary (§48) plus real-time alerts, not an agent. |
| 2 | daily_opportunity_miner | DECISION_INPUT | Defined the "answer key" of missed and caught moves that the chair, Audit+ and every audit used (PROVEN, vault `daily-opportunity-miner.md`). | Crashed **51 times** on an identity alias collision while the roll call showed 100% healthy, because only rc was read (PROVEN, vault `agent-intelligence-loop.md` Sprint #91). Hindsight "raw-wick" values were repeatedly mistaken for executable money until the priced-with-control rule (CLAUDE.md step 7). | **Keep the concept**: a candidate-outcome report priced with the opposite-side control, run when outcomes mature. |
| 3 | trade_log | DECISION_INPUT | Per-trade node record and "disease" tags (GIVEBACK, BAD-ENTRY, WRONG-SIDE) fed the agenda (PROVEN). | Its BAD-ENTRY row re-asked an answered question and reached **P0 at 47 meetings** because only the chair's copy was settled (PROVEN, `brain_feed._accepted_veto_standing_verdict` docstring). Still open ×33 at P3 on 2026-10-04. | **Keep** as the decision ledger (§46) written by the engine itself; drop the separate agent. |
| 4 | readiness_efficacy | DECISION_INPUT | Reports the flat-state blocker (`direction` 32 on 2026-10-04) (PROVEN, digest). | Reads "COLLECTING … awaiting opp-miner windows" on the live feed; its readiness % is "an uncalibrated composite index, not a probability" (PROVEN, vault `trade-readiness-efficacy.md`). | **Fold into** the "why no trade" log (§47). |
| 5 | second_brain | DORMANT | – | **False activity:** used the log file's modification time as "last LLM run", so daily `SKIP: vault worktree is dirty` entries showed as `state=ok` and the roll call said ACTIVE/KEEP; it scanned an obsolete iMac vault copy (PROVEN, vault `s148`). Then counted as a dead agent in every review until S186. | **Kill.** Docs live in the repo; a link checker in CI is enough. |
| 6 | audit_plus | DECISION_INPUT | Carried the loss autopsy, profit scoreboard, parity check, ship monitors and one-page summary (PROVEN, §4). | ERROR/PROBATION in 7 of 8 daily meetings (V8.26–V8.30) from its own epoch race, with zero resulting work (PROVEN, `agent-intelligence-loop.md`); V9.18 never published (`generation_inventory_limit`), which left Brain Feed and the meeting stale (PROVEN, `s163`); step 8 failed on the first run after 49% of cutovers (S183). 3 non-zero exits in the last 7 d (PROVEN, recount). | **Kill the monolith; keep its parts** as small reports (§6.4). |
| 7 | agent_meeting | HEALTH | Made the value ledger visible (S173) (PROVEN). | Graded process, not value: "21 of 24 agents showed evidence, qualification and action UNVERIFIED" (S173); still 16 of 18 enabled UNVERIFIED on 2026-10-04 (PROVEN). False WATCH rows from missing report targets (2026-06-20/22, PROVEN `agent-meeting.md`). | **Replace** with a monthly process census (§6.6), not an hourly roll call. |
| 8 | psych2_positioning | DORMANT | None live: the tilt knob stayed False for its whole life (PROVEN, `config.py` S177 note). | Ran every 10 min for about 3 months to feed a switched-off consumer. | **Kill.** |
| 9 | psych2_index | DORMANT | As above. | Validator verdicts INVERTED / INSUFFICIENT (PROVEN). | **Kill.** |
| 10 | pm_fusion | DORMANT | As above. | 60 m fusion nudge n=133 INVERTED, both halves negative (PROVEN, `config.py` S177). | **Kill.** |
| 11 | psych2_validate | DORMANT | Did its job: kept a non-skilled signal out of the live path (PROVEN). | Retired validators still produced two P3 recommendations after retirement (PROVEN, `meeting-reviews-s175.md` close watch). | **Concept kept**: forward-skill validation is a research study, run on demand. |
| 12 | pm_fusion_validate | DORMANT | As above. | Last verdicts: INSUFFICIENT_DATA 4, INVERTED 4, NO_FORWARD_SKILL 1 (PROVEN, meeting statement). | **Concept kept**, as above. |
| 13 | opportunity_chair | DECISION_INPUT | Produced owned fix lanes (e.g. 2026-06-20: 12 windows, five tasks OC-PT04-SEL … OC-BASELINE) (PROVEN, `opportunity-chair.md`). | A 6 h cadence left two live moves out of the meeting until after the tape moved (2026-08-28, PROVEN `supervisor` comment); its plan predated new receipts and re-raised an answered question (D8, PROVEN). On 2026-10-04 its header still says "Six-Hour" though it runs hourly, its ceiling prints "=bps" with no number, and its output hash was unchanged for 9 runs (PROVEN, live report; `latest_agent_skills_history.json` same_count 9). | **Kill.** Routing is a person's job in the weekly review. |
| 14 | brain_review_ml | LIVE_INPUT | Rebuilds the corpus the live brain learns from (the only live link) (PROVEN). | 68% of all agent minutes while 0 models were live (PROVEN, recount + feed); 7 failures in 7 d; a ~720 KB dependency audit rewritten hourly with no consumer (S173: "hidden technical debt"). | **Replace** with an explicit, event-triggered training pipeline and model registry (master prompt §§20, 51). Never an hourly job. |
| 15 | deep_improvement_cycle | DECISION_INPUT | Sole producer of `blocked_trade_feedback.csv` and the P5 ledger join (PROVEN, `agent_value.py` S177 comment). | Misgraded as a duplicate of audit_watch; retiring it would have starved three consumers (PROVEN). WATCH/report_stale because its target pointed at old work-order files (PROVEN, `s147`). | **Split** into pipeline steps owned by the code that needs them. |
| 16 | hygiene_curator | HEALTH | Archived old reports without deleting (PROVEN, `hygiene-curator.md`). | A config bug kept a 14-day minimum age after the decision to use 7 (PROVEN, same page). | **Kill**; use standard log rotation and a retention policy. |
| 17 | ml_feed_integrity_guard | GATE | Fail-closed check of the ML feed before readers (PROVEN). | Re-binding the ML epoch from this 30-min check held the producer lock 13–17 min and starved the two-lane pool (2026-08-28, PROVEN comment); DEGRADED / WARN on 2026-10-04 (PROVEN). | **Rebuild as** data-quality gates inside the pipeline (§45). |
| 18 | ps_health_monitor | HEALTH | "No alerts" on 2026-10-04 (PROVEN). | Its P1 plumbing alert never reached the meeting because of a headline parse bug (PROVEN, S175 close watch). | **Fold into** the daily summary. |
| 19 | sprint_report_card | DECISION_INPUT | Mechanical CONTINUE/ROLLBACK/FIX input (PROVEN). | On 2026-10-04 it says "CONTINUE (beating the V8.8 baseline)" while the profit scoreboard says LOSING, −22.7 bps/trade over 64 trades (PROVEN, live feed): a stale baseline that contradicts the money line. | **Kill**; the release monitor (§6.3) replaces it. |
| 20 | orch_v2_eval | DECISION_INPUT | **High value:** `act_floor_reachability` ran the live ranker's own functions and proved the brain was locked (72 cells, none could clear the floor) → an absorbing no-trade state (RNA-B17, PROVEN `s173`). | Uses the 30 bps decision fee while reports moved to the real 16 bps; this is consistent with the operator's "decisions assume 30" rule but easy to misread (PROVEN live header "Fee assumed 30 bps RT"). | **Keep the concept**: a strategy reachability test ("can this policy ever act?") in the test suite and in the weekly review. |
| 21 | orch_v2_secretary | DECISION_INPUT | Wiring/knob coherence checks; raised the ORCH LOCKED warning (PROVEN). | Its "biggest leak is SUPPLY" warning became the **P0 next sprint ×89** at meeting #123 while the diagnosis one line above called supply a dead-end (PROVEN, `agent-intelligence-loop.md`). Most frequent job: 998 runs in 7 d. | **Replace** with startup config validation and unit tests. |
| 22 | math_auditor | GATE | Reference-value checks of indicator maths; 0 flags on 2026-10-04 (PROVEN). First run 14 PASS / 0 FLAG (PROVEN, `math-auditor.md`). I found no documented FLAG that led to a shipped fix (UNVERIFIED either way). | Scheduled every 6 h for code that changes only at release. | **Convert to** unit tests with reference values, run in CI. |
| 23 | brain_feed | DECISION_INPUT | Carried the agenda, the digest and the decision package; S185 made it open with money (PROVEN). | Memory resets (§3.9), answered questions (§3.10), status lines escalated as actions (§3.11). | **Kill**; replaced by the weekly review document (§6.4). |
| 24 | giveback_exit_replay | DECISION_INPUT | Typed terminal verdicts (PASS / UNDERPOWERED / NO_PROVEN_EDGE_PARK) let the loop formally park GIVEBACK (Sprint #77, PROVEN). | Before the typed verdict the secretary kept recreating the parked question as an aged P0 (PROVEN); a version-bump artifact discarded its valid verdict (D7, PROVEN). | **Concept kept** as a one-off pre-registered study, not a standing job. |

### 2C. Roster-level findings

- **PROVEN:** before S173 seven agents' outputs reached no decision-maker (readiness, both skill validators, the 24 h report card, the two health monitors, the ORCH evaluator's markdown, the deep cycle) (vault `s173`).
- **PROVEN:** 2026-10-04 counts: 11 DECISION_INPUT, 2 GATE, 4 HEALTH, 1 LIVE_INPUT, 6 DORMANT, 0 ORPHAN, 0 STARVED.
- **INFERRED:** "DECISION_INPUT" only proves that another script's source contains the file name. It does not prove that a decision changed. V1 never measured decision impact per agent; S183 says so in its limits ("decision impact per step needs the queue and ship ledgers joined to step evidence").
- **PROVEN:** a frozen-output detector existed (`latest_agent_skills_history.json` tracks a hash and `same_count` per agent: `second_brain` 41, `opportunity_chair` 9) but nothing acted on it.
- **INFERRED:** of the 24, about seven produced evidence that changed a decision at least once (miner, trade_log, orch_v2_eval, giveback replay, audit_plus's loss forensics and scoreboard parts, brain_review_ml as corpus builder, and the validators by keeping signals out). The rest were health checks, duplicates of tests, or feeds for switched-off consumers.

---

## 3. The meeting mechanism

### 3.1 Three "meetings" and one person

| meeting | producer | cadence | what it actually was (PROVEN) |
|---|---|---|---|
| Secretary agenda ("MEETING #n") | `brain_feed` | 30 min | Rebuilds the prioritised agenda, ages it against the previous feed, picks `next_sprint`, writes the SPRINTS_V2 block and the decision package. |
| Supervisor roll call | `agent_meeting` | 1 h | Attendance, rc, freshness, KEEP/WATCH/PROBATION/RETIRE_REVIEW, value ledger. Never disables anything. |
| Business chair | `opportunity_chair` | 1 h (was 6 h) | Missed windows → root classes → owned fix lanes → `action_plan.csv`. |
| Chair review (human role) | Claude, from 2026-09-27 (S175) | per meeting, during the close watch | Graded meetings against a six-criterion scorecard and fixed the producers. |

### 3.2 How the agenda was built (PROVEN, `brain_feed.build_feed`)

Candidates are collected in a fixed order of assumed impact, then aged:
1. math-auditor FLAGs (P0: "a wrong formula poisons everything");
2. the opportunity-miner run-down (dominant missed class; P1, or P3 if a known dead-end or unknown);
3. Audit+ per-window forensics (P1 only when the pre-registered fast-vol bar is touched);
4. the trade-log diseases and the loss forensics headline;
5. chair pickups (statuses such as `NEXT_CODE_SPRINT_REPLAY`, `ACTIVE_NEXT`);
6. ML improvement-loop typed actions (only `ACTION / READY_TO_IMPLEMENT`, at most two WIP lanes);
7. from S185, the money line (`money:LOSING` is P0) and the top three fix-register items (`fix:FX-nn`);
8. up to three ORCH-secretary warnings.

### 3.3 Carry-over and escalation (PROVEN)

- Each item has a stable `key`. The previous feed is read **before** it is overwritten; an item seen before keeps its `first_seen` and gets `meetings_open + 1`.
- An item **escalates** when it has been open **≥ 18 hours and ≥ 2 meetings** (`_ESCALATE_AFTER_HOURS = 18.0`, `_ESCALATE_MIN_MEETINGS = 2`). The 18 h rule is age-based on purpose, "so the 30-min cadence can't fake-escalate an item in 90 minutes — a problem must survive a full overnight session".
- Escalation bumps priority one level and rewrites the action to: "⏫ OPEN {h}h / {n} meetings — stop collecting; turn this into a tested code sprint (or formally close it)."
- Exempt from escalation (forced to P3): known dead-ends, resolved postures (e.g. a rolled-back probe), settled non-actions (answered questions, S112), all ORCH-secretary rows (desk warnings only), and informational rows (`ml:info:`, `auditplus:windows:`, `rundown:missed-unknown`).
- Each row is typed `ACTION`, `POSTURE` or `INFO`. Only an `ACTION` may become `next_sprint`. Non-ML ACTION rows get `owner: Codex`, a `done_when` list and `plan_stage: EVIDENCE_REVIEW` (added after S148 found P0 rows with blank owner and empty done-when after 76 and 113 meetings).
- `next_sprint` = the top escalated ACTION, else the top pickup, else the top agenda row; a strict validator requires it to match exactly one ACTION row.

### 3.4 Dead-end guards (PROVEN, `_KNOWN_DEAD_ENDS`, `_dead_end_subject`)

- Two entries: **`supply`** (missed moves reverse after confirmation: the rb2d ride study −41 bps/trade out of sample on every configuration; a 17-version, 80k-heartbeat trend-follow replay net-negative in every cell) and **`ps4d-entry`** (winners and losers inseparable at entry; every doubt-confluence gate kills pooled winners).
- Matching is **subject-scoped**, not key-scoped, because the same posture arrived under two keys (the miner's `rundown:missed-supply` and the ORCH secretary's "biggest leak is SUPPLY"). Key-scoped matching let the second copy become the P0 next sprint at meeting #123.
- The guard releases automatically if the entry is removed after a fresh passing study ("+EV in both chronological halves").
- **INFERRED:** this was one of V1's good ideas. A dead-end register with a written reopen condition stops a loop from relitigating settled questions. Its weakness: entries were added by hand in source code, so each new settled question needed a code change and a release.

### 3.5 The decision package (Audit+Core §15) (PROVEN)

From S176 the feed publishes `decision_package`: findings, rejected explanations, root causes, missed opportunities, avoided losses, proposed changes and a rollback plan, each traceable to evidence (`audit_discipline.AUDIT_CORE_DOCTRINE` §15; `brain_feed.main` calls `secretary_digest.decision_package`). The first V9.39 meeting graded it COMPLETE (vault `meeting-reviews-s175.md`). Adding it broke meeting memory for V9.38–V9.42 (§3.9).

### 3.6 How the SPRINTS_V2 agenda was written (PROVEN)

- The secretary replaces one marker-bounded block at the top of runtime `SPRINTS_V2.md` (`<!-- AGENTS-MEETING:START … -->` … `<!-- AGENTS-MEETING:END -->`) every run. Everything outside the markers is hand-written and untouched. On the live iMac file the block is lines 9–32 of 537.
- The binding audit protocol required every audit to start by reading `latest_brain_feed.json` and this block (CLAUDE.md "AUDIT PROTOCOL").
- From 2026-09-27 the human board moved to `SPRINTS_V3.md` (103 lines) plus `RNA.md` (192 lines) in the repo; runtime `SPRINTS_V2.md` stayed the automated surface (operator rule recorded in `AGENTS.md`). **INFERRED:** two boards with different authors and update paths is a drift risk Velocity should avoid.

### 3.7 The chair scorecard (S175) and every defect found

**The scorecard** (vault `Research/meeting-reviews-s175.md`, operator request 2026-09-27: "take charge of the next few meetings and evaluate their performance"):

| # | criterion | passes when |
|---|---|---|
| 1 | Evidence is current | The live era's trades and decisions are covered, with n stated. |
| 2 | No answered questions on the sprint agenda | No P1/P2 row asks for work a standing meter already did. |
| 3 | Convergence | The next sprint agrees with the dominant evidence, or says why not. |
| 4 | Decision-ready recommendations | Each has priority, owner, decider, a number with its n, and a control. |
| 5 | Consistency | No two statements contradict each other or the live config. |
| 6 | Movement | No P1 open across 3+ meetings without a shipped step. |

**Defects found and fixed (all PROVEN from the same page unless noted):**

| id | meeting | defect | root cause | fix |
|---|---|---|---|---|
| D1 | #9 | Answered veto question still P1 (twice) | Settlement required `EQUIVALENCE_ESTABLISHED`, which the grader never emitted after an earlier hardening ("dead settlement code") | Day-cluster bootstrap TOST receipt, 90% interval inside a 30 bps margin, ≥ 8 day clusters: [−14.4, +9.6] over 12 days → settled (V9.37) |
| D2 | #9 | "The lock cannot lift" printed two lines above `ORCH_CAN_ACT` (72/72 cells clear) | Stale recommendation text | Digest states the floor refuses nothing and reports the family spread. The chair's own draft (route family exclusion to the operator) was **refuted by a chronological hold-out**: kept families did worse than excluded ones on the other half (−41.2 vs −16.5; −29.4 vs −22.5) |
| D3 | #9 | Next sprint was ENTRY while 4 of 7 losers peaked then lost (exit) | Follows from D1 and D4 | Resolved by D1/D4 |
| D4 | #9 | `OC-ENTRY-GATE-REVIEW` a permanent P1 after OX09 blocking was turned off | No settle rule for a changed config | Settles to a watch while OX09 blocking is off and the worker grade (636 paired episodes) says keep the rules |
| D5 | #9 | "Already planned" showed an old RNA | The release bundle carried the old RNA | V9.36 bundle carries the current RNA |
| D6 | #10 | "6 of 8 rides left the plan" produced no recommendation | Only `STOP_BREACHED` became a recommendation | Names the rules that cut rides (STALL_CUT ×4, THESIS_DEAD ×2) |
| D7 | #10 | GIVEBACK fell back to a generic P1 | Replay validated against the active version; a fresh release with no trades can never be a source version | Validate against the records era; positive-control test |
| S17 | #10 | (cost) `advanced_research_lab` 1,150 of 1,469 s, no consumer | – | Capped to once a day |
| D8 | #19 | Run-down row settled but the chair's copy stayed P1 and became next sprint | Chair re-plans on its own clock, before the new receipt | Meeting settles the chair's copy from the same standing verdict |
| CW-1 | V9.40–V9.42 | **Every meeting since V9.38 was #1 with 0 carry-over** ("Critical defect (mine)") | The decision package broke the feed's root-key contract, so the previous feed was always rejected | Round-trip test (V9.43) |
| CW-2 | same | A report-only "unknown attribution" row led the meeting | Typed as ACTION | Now INFO |
| CW-3 | same | Retired PSY2/PM validators still emitted two P3 recommendations | No retirement check | Silent when retired |
| CW-4 | same | PS-health P1 plumbing alert never reached the meeting | Headline parse | Shown |
| CW-5 | same | Deep cycle graded a duplicate | Only reports compared, not consumers | Regraded as sole producer |
| M6 | #6 (V9.45) | Correct leak named (exit capture), but the meeting could not see why: a telemetry ORCH call had unbound every ride plan since V9.21 (**0 of 40 armed**) | No agent owned "armed vs tagged" wiring | Fixed in V9.46 (RNA-S26) |

**INFERRED:** every defect was in the plumbing between producers, not in the arithmetic of any single meter. The scorecard worked because a person checked each line against raw data; the loop could not grade itself.

### 3.8 The chair review as a pattern (PROVEN + INFERRED)

- PROVEN: grading moved from "did the meeting run" to "did it change a decision correctly", and the agenda shrank from 11 items to 3 in one release (meeting #19).
- PROVEN: the fix pattern was "fix at the producer once (doctrine, not scolding)" (`meeting-chair-reviews` memory; CLAUDE.md "a CLASS-WIDE gap is a DOCTRINE defect").
- INFERRED: this six-criterion scorecard is the most reusable artifact of the whole meeting system. It applies to any review document, human or machine.

### 3.9 Meeting-memory breakages (PROVEN)

| when | what broke | evidence | fix |
|---|---|---|---|
| V8.23 → V8.24 | Meeting reset to #1, 7 carry-over items dropped | `brain_feed._prev_feed` docstring | `allow_prior_version=True` |
| V8.27 → V8.30 | Last real trade invisible; agenda ages lost | `agent-intelligence-loop.md` Sprint #91 | Records validated against their own era, bounded 168 h |
| 2026-07-26 | Meeting **#464 had 0 items** and nothing said so | same page | `loop_agenda_blackout` check; #465 had 3 items |
| 2026-09-26 | Five version bumps in one day each reset the meeting to #1 | `brain_feed.py` S173 comment | ML epoch bound to the feed's own era |
| V9.38 → V9.42 | Every meeting #1, 0 carry-over | `meeting-reviews-s175.md` close watch | Round-trip test, V9.43 |
| V9.49 (S190) | `money:` and `fix:` prefixes unregistered → every feed rejected → restart at #1 on every run ("S177b defect class") | `brain_feed.py` comment in `_AGENDA_PREFIX_SOURCES` | Prefixes registered |

- **PROVEN:** the visible counter is therefore not monotonic: meeting #464 on 2026-07-26, #9 on 2026-09-27, #100 on 2026-10-04.
- **INFERRED:** the root cause is one design choice: the meeting's memory was the previous output file, validated by an ever-stricter schema. Every schema change or version bump risked rejecting the only copy of history. A durable store keyed by stable IDs, independent of release versions, would have avoided all six.

### 3.10 Answered questions that kept coming back (PROVEN)

| question | how long it stayed | evidence |
|---|---|---|
| "Arm ps4d-at (shadow-first)" | escalated **161 meetings** | `brain_feed.py` S39 comment |
| Supply as the "biggest leak" (a proven dead-end) | **P0 next sprint ×89** at meeting #123 | `agent-intelligence-loop.md` 2026-07-01 |
| Accepted-veto / BAD-ENTRY | **P0 at 47 meetings** through the second producer | `_accepted_veto_standing_verdict` docstring |
| An entry question while losses were at the exit | **44 meetings**, "moved nothing" | `audit_discipline.exit_attribution` docstring |
| V9.6 BAD-ENTRY loss actions | P0 after **76 meetings / 37 h**, then **113 meetings / 55 h**, with blank owner and done-when | `s147`, `s148` |

**INFERRED pattern:** each answer was taught to one producer, while another producer of the same question kept asking. Velocity needs one question registry with one key per question, read by every producer.

### 3.11 Today's meeting, graded with the S175 scorecard (my application, 2026-10-04)

Inputs: live `latest_brain_feed.md` (meeting #100, 21:03 UTC), `latest_agent_meeting.md` (#97, 19:33 UTC), `latest_opportunity_chair.md`, repo `FIX_REGISTER.json` at `a454538f`.

| # | grade | evidence |
|---|---|---|
| 1 Evidence current | ✅ | 64 trades since V9.35, net −22.7 bps/trade, day-clustered interval −27.0..−17.4 on 7 days; fee 16 bps verified from fills (PROVEN). |
| 2 No answered questions | ❌ | The top two fix rows, **FX-20 and FX-21, are listed as READY and FX-20 is "fix of this cycle", but V9.54 is the release that shipped them.** The register is versioned with the release (`git show HEAD:FIX_REGISTER.json` → READY; the uncommitted working tree → SHIPPED), so the live meeting ranks work that is already done (PROVEN). |
| 3 Convergence | ❌ | Next sprint = `money:LOSING`, a status line, not a fix. Loss forensics says NEVER_GREEN_DEEP 6 of 6 (a direction problem, FX-12 STUDYING), while the ranked fixes are settlement plumbing (PROVEN, feed). |
| 4 Decision-ready | partial | Owners and next steps present; FX-19/20/21 "unquantified" (PROVEN). |
| 5 Consistency | ❌ | `sprint_report_card` "CONTINUE (beating the V8.8 baseline)" next to "MONEY: LOSING"; chair titled "Six-Hour" while hourly; chair ceiling prints "=bps" (PROVEN). |
| 6 Movement | ❌ | `money:LOSING` is typed ACTION, so it escalated: "⏫ OPEN 51h / 100 meetings — stop collecting; turn this into a tested code sprint". No single sprint can close "the bot is losing", so this row will escalate forever (PROVEN code path: `brain_feed.py` S185 block builds `money:` as an ACTION candidate). |

**INFERRED:** the S185 money-first change was right in intent (put P&L first) but reused the escalation machinery for a standing condition. This is the same alarm-fatigue class as the 62/62 INVALID verdict. Velocity rule: **status lines are displayed, never escalated; only owned actions with a closure test can age.**

---

## 4. The Audit+ system

### 4.1 How it grew (PROVEN: CLAUDE.md, vault `other/audit-protocol.md`, `audit-science-gates.md`, S183–S186)

| date | directive / change | what it added |
|---|---|---|
| 2026-06-27 | Audit protocol: every audit starts from the agents' meeting | Read brain feed + SPRINTS_V2 block first |
| 2026-07-10 | **AUDIT+** (operator) | Per-window forensics; fast-vol curve with a pre-registered bar (n ≥ 30, net > 0, both halves) |
| 2026-07-14 | Action loop | "Review-only is a failed audit+"; ship ≥ 1 improvement every audit+ |
| 2026-07-16 | Fix-after-finding | A found problem is fixed in the same audit if a safe tested fix exists; no P1 open 3+ meetings |
| 2026-07-26 | Pre-ship replay | No live-path change without a replay verdict + opposite-side control; `DEAD_ON_ARRIVAL` blocks |
| 2026-07-28 | Teaching leg | Secretary as HR/educator; five disciplines; agent development review |
| 2026-07-29 | Loss forensics | Beat-by-beat autopsy of taken losers |
| 2026-07-30 | **19-step contract hard-wired in code** | ✅/❌ per step; CORE steps 4/5/6; owners table |
| 2026-08-01 | Six additive science gates (3A, 3B, 6A, 12A, 13A, 19A) | Evidence lock, study contract, causal challenge, inference integrity, FMEA/STPA, reproduction |
| 2026-08-02 | **Audit+Core 17 sections hard-wired** | `AUDIT_CORE_DOCTRINE`, all 17 rendered every run |
| 2026-08-26 | Fresh-evidence gate | Managed MacBook runner; never audit repo-local or stale evidence |
| 2026-09-30 | S183 redesign, S184 recheck, S185 money-first, S186 circulation test | Evidence vs review runs; parity; e-process monitors; registers; census; one page |

**INFERRED:** in about 12 weeks the binding Audit+ rules grew from one paragraph to a 25-step contract, a 17-section doctrine, four receipts, four registers and a census. The vault protocol page is 482 lines with about a dozen sections headed "binding". Additions came after each failure; I found no step that was ever deleted, only "collapsed" or re-scoped (S183).

### 4.2 The 19 + 6 step contract and how it actually scored

Steps from CLAUDE.md; owners from `audit_discipline.AUDIT_PLUS_OWNERS` (25 entries); pass rates from the S183 census over 39 non-empty natural runs (V9.27–V9.48). FROZEN = 1–2 distinct evidence texts across all runs.

| step | name (owner) | census pass rate | census flag |
|---|---|---:|---|
| 1 | Agents' meeting (brain_feed) | 1.00 | HEALTHY |
| 2 | The agenda (brain_feed + chair) | 1.00 | FROZEN |
| 3 | Result check: did the last ship work? (ship_result_check) | 1.00 | FROZEN |
| 3A | Evidence lock (audit_plus + hygiene) | 1.00 | HEALTHY |
| 3B | Study contract (math_auditor) | 0.00 | AWAITING_REVIEW |
| 4 ⭐ | Missed windows beat by beat (miner → missed_window_forensics) | 1.00 | FROZEN |
| 5 ⭐ | Taken losers beat by beat (loss_forensics) | 0.95 | FROZEN |
| 6 ⭐ | Synthesis: why did we lose money (senior manager, no agent) | 0.00 | AWAITING_REVIEW |
| 6A | Causal challenge (senior manager) | 0.00 | AWAITING_REVIEW |
| 7 | Missed opportunities priced (missed_window_value) | 0.92 | HEALTHY |
| 8 | Audit+ forensics (audit_plus) | 0.49 | FLAKY |
| 9 | Verify against raw data (senior manager) | 0.00 | AWAITING_REVIEW |
| 10 | Work the action queue (denominator_watch) | 0.00 | AWAITING_REVIEW |
| 11 | Brain + wiring (brain_wiring_check) | 0.87 | HEALTHY |
| 12 | Multiple-testing honesty | 0.00 | AWAITING_REVIEW |
| 12A | Inference integrity | 0.00 | AWAITING_REVIEW |
| 13 / 13A / 14 / 15 / 18 / 19 | Blast radius, FMEA/STPA, ship ≥ 1, pre-ship replay, record, verify green | 0.69 each | RECOVERED |
| 16 | Teach: agent development review (secretary) | 0.00 | AWAITING_REVIEW |
| 17 | Skills learning + update (secretary) | 0.00 | AWAITING_REVIEW |
| 19A | Reproduction + process control | 0.00 | AWAITING_REVIEW |

- **PROVEN:** 23 of the 62 runs checked nothing ("evidence not frozen", V9.20–V9.25); about 75 lines per run described disabled or retired lanes (S183).
- **INFERRED:** the four most-read rows (2–5) carried no new information across 39 runs, and ten rows could not pass without a person. A ✅/❌ table where most cells cannot change is a status poster, not a control.
- **INFERRED:** the "teach" legs (16, 17) never passed because there was nothing to teach: the "agents" were deterministic scripts. Changing their behaviour means changing their code, which the loop already did through fixes. The curriculum layer measured a category error.

### 4.3 The Audit+Core doctrine: 17 sections

Source: `Audit+Core.md.md` (728 lines; "heartbeat-level trading intelligence" framework), hard-wired as `AUDIT_CORE_DOCTRINE` (17 tuples). Status from the S184 recheck on V9.48/V9.49 (PROVEN, vault `s184`).

| § | requirement (short) | S184 status |
|---:|---|---|
| 1 | Every heartbeat is evidence | ✅ (label counted 12 of 28 losers until fixed) |
| 2 | One decision record per beat | ✅ 732 joined rows |
| 3 | Decision stages separated | ✅ |
| 4 | Per-beat questions | ✅ 42 windows |
| 5 | Actions taken **and** rejected | ✅ |
| 6 | Counterfactual with the opposite-side control | ✅ 81 episodes |
| 7 | Indicator credit + **ablation** + regret | ❌ never built |
| 8 | Patterns with n, interval, effect, value, stability | ❌ family p-values missing |
| 9 | Permanent learning database | ✅ only via the raw-verification receipt |
| 10 | Multi-agent review council | ✅ ("10 working agents") |
| 11 | Controlled improvement (… shadow → canary → monitor → rollback) | ✅ only after redefining shadow as `NOT_USED` under the never-shadow rule |
| 12 | Protection against false improvements | ❌ all studies retrospective on one tape |
| 13 | Drift detection | ✅ (partial four-facet producer) |
| 14 | Value of every decision | ✅ |
| 15 | Meeting's decision package | ✅ once the receipt channel existed |
| 16 | Blocking often ≠ blocking wrongly | ❌ after a **false green** was found: it counted 48 beat mentions instead of 6 decisions |
| 17 | Record what the bot believed when it declined | ✅ 1,965/1,965 rows |

- **PROVEN:** coverage stayed 11/17 at the recheck (one new green, one false green removed), 13/17 expected after V9.49. §7, §8, §9, §11, §12, §15 were never met in 62 runs (S183).
- **INFERRED:** the doctrine is a good research checklist (§§5, 6, 8, 12, 16, 17 are excellent rules) but a poor runtime control: it was rendered every 3 hours whether or not anything changed, and it restated contract steps (S183 itself proposed rendering it as a column of the contract).

### 4.4 Receipts and binding (PROVEN, vault runbook §4)

A **review run** is a managed MacBook run with four person-written receipts, each bound to the iMac's latest published run (`source_audit_run_id`, `source_evidence_manifest_sha256`), valid for 36 hours:

| receipt | schema | contents | why it exists |
|---|---|---|---|
| Synthesis | `audit_plus.synthesis_receipt.v2` | claim, cause, mechanism, evidence, rival, falsifier, recurrence control; causal challenge naming **both** autopsies | Two autopsy verdicts had been accepted as "synthesis" (false green, 2026-08-01) |
| Queue dispositions | `audit_plus.queue_dispositions.v1` | one row per action-queue item: BAR_NOT_MET + next trigger, ACTED + action, CLOSED, N_A, BLOCKED | Counting rows had been accepted as "working the queue" |
| Raw verification | `audit_plus.raw_verification_receipt.v1` | ≥ 3 claims recomputed with **independent code** + a reconciled denominator | Step 9 was "an unconditional sentence with no input receipt"; S186 rule: never call the producer you are checking |
| Reproduction | `audit.science.reproduction.v1` | clean re-run at the original commit, report hash, process metrics | 19A reproduction/process control |

- **PROVEN:** the raw-verification receipt caught the senior manager's own counting error: S182 counted 32 trades at −7.6 gross / −27.6 net; the correct figure was 34 at −5.2 / −25.2 (two full take-profit closes missed) (vault `s186`).
- **PROVEN:** binding was fragile: the iMac published a new natural run between pass 1 and the receipts, forcing a rebind (S184); the same-snapshot binding fix (FX-09) is still PROPOSED.
- **INFERRED:** receipts were V1's best answer to "a label is not evidence". Their cost was operational: hash binding to a moving target across two machines.

### 4.5 Evidence runs vs review runs, and the census (PROVEN)

- **S183 census:** 62 natural runs (2026-09-23..30, V9.20–V9.48): **62/62 `AUDIT_PLUS_INVALID`**; flags HEALTHY 4, FROZEN 4, AWAITING_REVIEW 10, FLAKY 1, RECOVERED 6; four of the seven lessons then on file "NOT ENFORCED" (their checks shipped in V9.49; the file now holds 13).
- **The fix (V9.49):** a run without a fresh receipt is an *evidence run* (`EVIDENCE_RUN_READY` / `EVIDENCE_RUN_INCOMPLETE`, judgment legs `AWAITING_REVIEW`); a *review run* keeps the full contract.
- **My recount of the 64 runs in the live archive** (2026-09-27 → 2026-10-04): 32 `AUDIT_PLUS_INVALID` (V9.36–V9.48), 24 `EVIDENCE_RUN_READY`, 8 `EVIDENCE_RUN_INCOMPLETE` (V9.49–V9.54); **0 review runs** in the iMac archive (review runs happen in the MacBook workspace).
- **INFERRED:** the redesign turned a meaningless red into a meaningful amber. It did not change how often a person actually reviewed.

### 4.6 The money-first one page (S185) (PROVEN)

Operator, 2026-09-30: "a loop that audits the project and the profit side … the agents are there to be activated, study, have meetings and decide what to fix". Diagnosis recorded: "the loop measured itself in detail (25 steps, 17 doctrine sections, ~700-line reports) while P&L sat mid-report and no finding carried a price."

The one page now opens every report: (1) money with a day-clustered interval, dollars, fee share and ETH buy-and-hold; (2) tripwires and running monitors; (3) ranked fixes; (4) the fix of this cycle; (5) operator asks. On 2026-10-04 it read: LOSING, 64 trades, −22.7 bps/trade, fees 1,024 of 1,451 lost bps (71%), −6.59 USD, ETH −0.27% over the window; best exit kind TP_COMPLETE +43.0/trade (n=5), worst SIDECAR_EXIT −40.8/trade (n=15).

**INFERRED:** this is the single most useful format change V1 made to its review. It belongs at the top of Velocity's weekly review (§6.4).

### 4.7 Fix register (PROVEN, `FIX_REGISTER.json`)

- 24 items, states PROPOSED → STUDYING → READY → SHIPPED → MEASURING → DONE/REJECTED; owners claude 13, codex 8, operator 3. Working-tree counts: SHIPPED 7, PROPOSED 5, DONE 4, STUDYING 4, MEASURING 3, REJECTED 1.
- Ranking: P0 tripwires first, then expected bps/day = impact × trades/day × p(success), then unquantified; from S186, actionable first (READY > PROPOSED > STUDYING).
- Founding cases worth keeping: FX-05 "one trading change per measurement window (~90 trades)"; FX-06 showed SIDECAR_EXIT, the "costliest" exit at −66 bps raw, **saved +105 bps/trade** against its hold counterfactual (21 trades, 15 days, halves +117.9/+93.5) → rule: judge an exit against its hold counterfactual, never by raw P&L.
- **Defect (PROVEN, §3.11):** the register ships inside the release, so a state change after a release is invisible to the live meeting until the next release.

### 4.8 Ship ledger and sequential monitors (PROVEN, `SHIP_LEDGER.json`)

- 33 rows: 22 WORKED, 10 OPEN, 1 SUPERSEDED. A row closes only with a measurement against its own pre-stated bar (CAPA).
- **Every WORKED row was judged on a mechanism bar, not on money** (e.g. "a skipped leg renders as SKIPPED", "MiroFish retired", "meeting fixes"; even the trading rows: V9.35's bar was "filled trades resume", measured as 8 trades at about −34 bps each, "no edge yet"; V9.46's bar was "16 of 16 ride-tagged entries armed", with the 6 ride trades at −14.3 net). **Every change judged on money (S180 daily-trend filter, S182 held ride exit, S190 fee safety net) is still OPEN**, with its monitor COLLECTING (n=23, 15, 9 on 2026-10-04).
- Monitors: an anytime-valid betting e-process (`study_stats.betting_eprocess`, Waudby-Smith & Ramdas 2023) reads benefit and harm against a baseline after every trade; verdict at e ≥ 20 (α = 0.05). S183 simulation: 0/400 false alarms under the null with a peek after every trade; +20 bps detected at a median of about 92 trades; −30 bps harm at about 45. Outcomes clipped to [−300, +150] bps.
- **INFERRED:** at about 8.6 trades/day and one change per ~90 trades, V1 could test roughly one trading idea every 10–11 days. That arithmetic, not the agents, set the real learning speed. Velocity's daily-bar, multi-day holds will be far slower (see `02_…` timeline), which makes "one change per window" and pre-registration even more important.

### 4.9 Study registry (PROVEN, `STUDY_REGISTRY.json`)

- 14 studies, passed and failed alike: FAIL 5, PASS 2, plus IMPROVES, NO_CHANGE, PASS_RANGE_ONLY, PASS_RANGE_P3, PASS_SAVES, REMOVE, NO_SEPARATION (one each).
- Tapes: `family_scoreboard` 8 studies (889 episodes, but the with-trend cohort covers only 20 distinct days), `live_trades` 2, `live_trades_all` 2, `eth_btc_daily` 1, `mirofish_history` 1.
- Rule: ≥ 10 hypotheses on one tape → `TAPE_REUSE_HIGH`; a new pass there is exploratory and must be confirmed forward. The S183 census found 28 hypotheses on the scoreboard tape in 3 days (about 1.4 false passes expected at 5%).
- **INFERRED:** this is directly reusable for Velocity's research log (master prompt §60): every study, its dataset, its hypothesis count and its verdict, failures kept.

### 4.10 Loop lessons (PROVEN, `LOOP_LESSONS.json`)

13 lessons, each "escaped defect → automated check path that must exist in the latest run": contract hard-wired (S118), knob live-fire census (S141: V8.39 rolled back three gates that had never fired), CAPA result check (S119), replay↔live parity (S182), evidence vs review tier (S183), sequential monitor (S183), study registry (S183), raw-verification channel (S184), money first (S185), fresh is not informative (S186: MiroFish took 4 values over 3,448 decisions and still read CONNECTED), exit P&L is not exit quality (S186), fee truth from fills and ledger (S190), stuck settlement (S191: a position stuck 10 hours with no report).

**INFERRED:** the mechanism (lesson → check that must stay enforced) is excellent. Two caveats: the check only proves a field exists in a report, not that the behaviour is right; and lessons accumulate without a retirement path.

### 4.11 What each part added, what it cost, what changed decisions

| part | added | cost | changed a decision? |
|---|---|---|---|
| Profit scoreboard + one page (S185) | P&L first, with interval and benchmark | small | **Yes**: framed the 50-trade review; fee share 71–79% made the fee visible again |
| Family (counterfactual) scoreboard | Prices every candidate against its mirror | moderate | **Yes**: "no family clears the fee"; drove M15 and the close-out rule (PROVEN `s173`, feed) |
| Act-floor reachability (orch_v2_eval) | Runs the live ranker's own maths | small | **Yes**: found the absorbing no-trade lock (RNA-B17) |
| Loss forensics (step 5) | Beat-by-beat autopsy, MAE/MFE, controls | moderate | **Yes**: located late exits and the EXPL ride with no retrace exit (S115); today NEVER_GREEN_DEEP 6/6 |
| Replay↔live parity | Live trades must run the priced exit contract | small | **Yes**: flagged V9.48-T001 an hour after deploy, where the loop had taken 15 hours and a human audit (S183) |
| Sequential ship monitor | Anytime-valid read of each change | small | Not yet: all money monitors still COLLECTING |
| Raw-verification receipt | Independent recount of 3+ claims | person time | **Yes**: corrected the S182 trade count and the monitor baseline |
| Worker-refusal grader / input-signal meter | Graded refusals and inputs | small | **Yes**: "refusals earn; inputs are noise" (S171) → do not loosen gates, do not add inputs |
| FX-06 exit-vs-hold study | Counterfactual judging of exits | small | **Yes**: kept SIDECAR_EXIT |
| Equivalence receipt (TOST, D1) | Settles "no difference" honestly | small | **Yes**: closed the 47-meeting veto question |
| 25-step contract + 17-section doctrine | Visible coverage of a large checklist | very large (code, ~600-line reports, person time) | **Rarely**: 62/62 INVALID; ten legs unpassable on a timer |
| Teaching / skills legs | "Agent development" | moderate | **No**: 0 passes in 39 runs |
| Hourly roll call + value ledger | Attendance and consumer links | small machine, large reading | **Once**: exposed seven orphan outputs (S173) |
| Chair + secretary agenda | Prioritised agenda with ageing | large (4,705-line secretary) | **Mixed**: helped route; also kept answered questions alive for 44–161 meetings |

### 4.12 Size of the machinery (PROVEN, `wc -l` on the repo at `a454538f`)

| what | lines |
|---|---:|
| `audit_plus.py` | 8,014 |
| `audit_discipline.py` | 6,193 |
| `brain_feed.py` | 4,705 |
| `audit_science.py` | 1,327 |
| `scripts/managed_audit_runner.py` | 1,386 |
| `agent_meeting.py` + `opportunity_chair.py` + `secretary_digest.py` | 2,963 |
| `profit_scoreboard`, `fix_register`, `study_stats`, `agent_value`, `audit_loop_census` | 1,220 |
| **review / meeting / register machinery (13 files)** | **25,808** |
| **core live path** (`main`, `engine`, `strategy`, `execution`, `orch_v2`, `tp`, `state`, `config`) | **22,816** |
| all of `sidecar/trade_quality/` | 77,028 |
| `CLAUDE.md` (a "lean gateway" that says never to grow) | 476 |
| `latest_audit_plus.md` (2026-10-04) | 598 |
| `BRIDGE.md` (one plain sentence per update) | 2,849 |

**INFERRED:** when the code that reviews the bot is larger than the bot, the review has become the product. Velocity needs an explicit budget (§6.7).

---

## 5. Human and AI collaboration lessons

### 5.1 Operator directives and how they played out

| date | directive (source) | outcome (label) |
|---|---|---|
| 2026-05-19 | Read-only hold lifted; agents may change source/knobs/ML at ≥ 95% confidence (vault `operator-delegation.md`) | PROVEN: work resumed under the immutable floor; no safety rule weakened |
| 2026-06-10 | Claude is senior manager: owns sprint design, ship/kill, may amend the rules and commit (CLAUDE.md) | PROVEN: decisions were fast and owned. INFERRED: the same authority let one AI add binding rules after each failure with nobody pruning them |
| 2026-06-27 | "The fee is banned as a lever … no KCS/maker/VIP tier framing" (vault `fee-is-banned.md`) | PROVEN: the modelled fee was 40 bps for ~3.5 weeks when the exchange said 20 (corrected 2026-07-10); later the ledger showed 16 bps with KCS (S190). By S185 fees were 79% of lost bps (71% on 2026-10-04). The fee cut via KCS (FX-01) became DONE only in late September. INFERRED: a banned topic kept the largest cost driver off the agenda for about three months |
| 2026-07-10 → 08-02 | Audit+, action loop, fix-after-finding, pre-ship replay, teaching, loss forensics, hard-wired contract, Audit+Core (CLAUDE.md) | PROVEN: good single rules (pre-ship replay, controls, fix-after-finding); combined result was the 62/62 INVALID loop (S183) |
| 2026-07-14 | "Review-only is a failed audit+; ship ≥ 1 improvement" | INFERRED: combined with the deploy authority below, it produced continuous releases: 86 of 130 commits since 2026-09-26 mention a V9.x version (git log). S185 recorded the effect: "daily releases also meant no change was measured cleanly" → FX-05 one trading change per ~90 trades |
| 2026-08-26 / 09-01 | Standing authority to verify/arm, then to deploy any evidence-backed, gate-passing fix without asking (vault `operator-delegation.md`) | PROVEN: safe releases (strict FLAT/order/liability preflight, never bypassed). INFERRED: fast cadence; measurement windows rarely clean |
| 2026-09-05 | Codex told "do not edit CLAUDE.md" (memory `codex-primary-developer`) | PROVEN: CLAUDE.md's version pointer froze at V9.7 while V9.25 went live (18 versions); it still lags today (says V9.53; the meeting runs V9.54) |
| 2026-09-27 | Chair the meetings (S175); close-out plan; trade-to-learn gate set | PROVEN: D1–D8 found and fixed; agenda 11 → 3 items |
| 2026-09-29 | "I didn't agree this. Don't say … on behalf" (memory `no-agreement-attribution`) | PROVEN: rule now forbids "we agreed"; decisions must say "my call" vs quote the operator |
| 2026-09-30 | "Never go shadow again … we will stay live and fix it" (memory `never-shadow-stay-live`) | PROVEN: said while overruling Claude's recommendation (S181) to stop live entries because of fee drain on an edgeless supply. Since V9.35: 64 trades, −22.7 bps/trade, −6.59 USD; doctrine §11 had to redefine "shadow" as `NOT_USED`. INFERRED: this conflicts with Velocity's shadow and paper gates (master prompt §§41–43; `01_…` §13.3) |
| 2026-09-30 | Re-think the loop; money first (S183–S186) | PROVEN: evidence vs review tier, parity, monitors, registers, one page |
| 2026-10-01 | "Shorter answer … just be simple and say what's going on" (memory `operator-wants-short-answers`) | PROVEN: replies now lead with one or two sentences |
| 2026-10-04 | Push every commit to GitHub (memory `always-push-to-github`) | PROVEN: recorded in AGENTS.md |

### 5.2 Claude ↔ Codex handoffs (PROVEN unless marked)

- **Lanes drifted.** The June split (Codex = ML models, Claude = ORCH consumers) stopped matching reality: Codex drove V8.42 → V9.25 (26 managed releases by 2026-09-25), Claude led S169–S193 (V9.27–V9.53), and Codex did S194/V9.54 (memory `codex-primary-developer`; `BRIDGE.md` 2026-10-04).
- **Handoff format that worked:** one bounded "Claude → Codex handoff" block at the top of `AGENTS.md`, **replaced, never appended**; a vault runbook (`other/claude-codex-runbook.md`, 270 lines: authority, session start, paths, review run, release chain, records, standing rules, work in flight, pitfalls); version-free helper scripts in `scripts/ops/` with their own test suite.
- **Handoff gap:** the operator's standing rules lived in Claude's private memory folder; they had to be copied into the runbook "or Codex loses it" (memory update 2026-10-02). INFERRED: any rule that only one AI can read is not a project rule.
- **Pitfalls worth carrying** (runbook §9): never put `main.py` on the same remote command line as `verify-armed` (the sole-process check counts your own shell); a release-gate archive lacks untracked override files, so tests must not depend on them; post-cutover legs read the staged receipt as foreign.
- INFERRED: the two AIs never ran at the same time on the same tree, which avoided conflicts; continuity relied on documents, not memory.

### 5.3 Gateway-doc drift (PROVEN)

- Two gateways (`CLAUDE.md` 476 lines, `AGENTS.md` 338 lines) plus `BRIDGE.md` (2,849), `RNA.md` (192), `SPRINTS_V3.md` (103), runtime `SPRINTS_V2.md` (537), the vault (371 pages per `00_README.md`) and four JSON registers.
- The version pointer appears in at least three places (CLAUDE.md, AGENTS.md handoff, vault `versions/current.md`); CLAUDE.md itself says "this line can lag: vault `versions/current.md` is runtime authority".
- CLAUDE.md declares "never grow this file … with history again", yet it carries the full Audit+ contract, the owners table and S183–S186 addenda inline.
- INFERRED: Velocity's master prompt already prescribes the fix: one machine-readable `PROJECT_STATE.json` (§82); every other document links to it instead of copying values.

### 5.4 Attribution rules (PROVEN)

- Evidence labels on every claim (PROVEN/INFERRED/PROPOSED/UNVERIFIED) were used consistently and made reviews auditable.
- Decisions must be attributed: "I decided" vs a quote of what the operator approved (2026-09-29). The fix register records `source: senior manager` vs agent-proposed candidates.
- Agents' meeting output says "PROPOSED" for every staffing change and never acts on it.

### 5.5 Communication style (PROVEN)

- `BRIDGE.md`: one plain-English sentence per update, newest first, no tables (operator rule 2026-09-05). It still grew to 2,849 lines because nothing is ever removed.
- Short answers (2026-10-01): lead with the answer, a few bullets, one line on what the operator must do; detail goes to the vault.
- INFERRED: the operator is a non-coder who reads documents raw. The review system produced ~600-line reports for an audience that asked for two sentences. The one page (S185) was the bridge.

### 5.6 Numbers from memory (PROVEN)

- The fee: argued as 40, 30, 20 and finally 16 bps over months (`LOOP_LESSONS` L-S190: "argued from config and memory for months").
- A trade count: 32 vs 34 trades (S186).
- Receipt binding: receipts bound to the wrong published run had to be redone (S184; memory `audit-plus-forced-red`).
- INFERRED: the only reliable defence was independent recomputation from raw files. Velocity rule: any number in a handoff or review cites its file and is recomputed by code that is not the producer.

### 5.7 Doctrines that outlived their evidence (INFERRED from PROVEN cases)

- "Fee is banned as a lever" was written to stop a bad framing (blaming the fee instead of direction), but it also blocked a cheap, real saving.
- "Never shadow" fixed a frustration (no learning while flat) but removed the safest test stage.
- The supply dead-end, by contrast, had a written reopen condition (a fresh study passing in both halves). **Velocity rule (PROPOSED):** every standing doctrine carries its evidence, its date and the condition that would reopen it, and is reviewed at least quarterly.

---

## 6. Proposed Velocity operating model (all PROPOSED)

### 6.1 Design rules (carry from `01_…` §8.3, sharpened by this review)

1. **No scheduled LLM agents.** Scheduled work is deterministic code with tests. LLM sessions (Claude Code main session and subagents) are started by a person or by a defined event and end with files, not chat. This matches master prompt §52.
2. **Every report or agent is registered** with: decision question, named consumer (a file, a gate, or the operator), owner, trigger, cost budget, **stop rule and sunset date**. A test checks that each consumer link exists (V1's `AGENT_VALUE`, plus the sunset date V1 lacked).
3. **Events, not clocks.** Run on a closed trade, a daily market close, a weekly SI2601 run, a release, or an incident. A clock job must justify why its input changes on that clock.
4. **Status is displayed, actions age.** Only an ACTION with an owner, a done-when test and a closure path can be carried over or escalated. Money, health and "collecting" lines never escalate.
5. **One question, one key.** Questions live in one registry with their answer, evidence, date and reopen trigger; all producers read it.
6. **Memory is a store, not the last report.** Stable IDs, independent of version; registers live outside release artifacts.
7. **Grade decisions, not process.** A review is useful if it changes a decision correctly (S175 scorecard).
8. **Budgets on attention.** Caps on alerts, report length, scheduled jobs and review-code size (§6.7).

### 6.2 Roles

| role | form | trigger | does | never does | stop rule |
|---|---|---|---|---|---|
| **Operator** | human | weekly review; gates J/H/I; incidents | Sets capital and risk envelope, approves paper/live transitions and any credential or account change, decides scope | Edits code; answers questions that inspection can answer (§76) | – |
| **Lead AI engineer** | main Claude Code or Codex session (one lead at a time) | a package (§83) | Implements one package; tests; updates `PROJECT_STATE.json`, `SESSION_HANDOFF.md`, dashboard; proposes decisions, attributed | Places orders; changes risk limits; claims a number it did not recompute | Package DoD (§84) met, or BLOCKED recorded |
| **Reviewer agent** | Claude Code subagent (`.claude/agents/reviewer.md`), read-only | end of every package / PR; before any paper or live release | Checks DoD, diff, tests, risk-path determinism, parity between tested and deployed contracts; recomputes every number in the handoff with independent code; writes `REVIEW.md` PASS/CHANGES | Edits files; approves its own lead's claims without recomputation | One review per package; findings either fixed or logged to BACKLOG |
| **Research agent** | Claude Code subagent (`.claude/agents/research.md`) | a RESEARCH backlog item reaches READY | Writes the pre-registration first (hypothesis, estimand, control, independent unit, horizon, bar, planned looks), runs it with the shared stats module, records PASS/FAIL in `STUDY_REGISTRY.json` with the dataset and hypothesis count | Changes strategy, config or models; re-tests on a dataset past its hypothesis budget without saying so | One study per invocation; result recorded either way |
| **PM agent** | Claude Code subagent (`.claude/agents/pm.md`) | session start and end; weekly review prep | Checks dashboard, backlog, state and handoff agree with git and each other; flags stale items (no movement in 2 weeks); drafts the weekly review from the deterministic reports | Sets priorities; edits code; writes numbers that are not in a report | Consistency report produced; drift either fixed by the lead or logged |
| **Deterministic reports** | Python, tested, no LLM | events (§6.3) | Daily summary, decision ledger, why-no-trade log, data-quality gates, reconciliation, post-trade review, release monitor, candidate-outcome report, process census | Narrate, recommend, escalate | Each has a sunset date in the registry |

### 6.3 Event-driven cadence

| event | deterministic output | who reads it |
|---|---|---|
| Market close (daily) | Daily operator summary (§48): health, reconnects, data quality, candidates, signals, orders, fills, positions, exposure, P&L, drawdown, blocked trades, kill-switch, reconciliation | Operator (glance), PM agent (weekly) |
| Every decision (engine) | Decision ledger row (§46) incl. refusals and the model's own score (V1 doctrine §§5, 17) | Post-trade review, research |
| Trade closed | Post-trade review: entry→exit path, MAE/MFE, exit vs hold counterfactual, against a same-family control; release-monitor update (e-process) | Weekly review |
| Weekly SI2601 run | Ingestion and contract-validation report; candidate list with point-in-time hashes | Research agent, weekly review |
| Candidate outcomes mature (horizon reached) | Candidate-outcome report: taken vs refused vs mirror, priced net of measured costs | Weekly review, research |
| Release | Release ledger row: claim, pre-stated bar, monitor baseline, single-knob rollback, priced contract for parity | Reviewer agent, weekly review |
| Incident (reconcile mismatch, stuck order, data stale) | Incident note with timeline and the control that failed | Operator same day; weekly review |
| Month end | Process census: each report's consumer, last change of output, alerts sent vs acted, review-code size | Operator + lead (retire or keep) |

### 6.4 The weekly review ritual (45–60 minutes, operator + lead AI)

Prepared by the PM agent from deterministic reports; the document is one page plus links, written in plain English, newest version replaces the old one.

1. **Money (5 min).** Net of measured costs, with n, a clustered interval and the benchmark (V1's one page). Paper or live, same format.
2. **Controls and incidents (10 min).** Reconciliation, data quality, kill-switch events, anything stuck. Each incident has the failed control and the fix owner.
3. **Open changes (10 min).** Each change in measurement: its bar, its monitor state, days to a verdict. One trading change per measurement window.
4. **Research (10 min).** Studies run this week, PASS/FAIL, hypotheses used per dataset.
5. **Defects (5 min).** Found vs escaped; each escaped defect becomes a lesson with an automated check.
6. **Decisions (10 min).** At most three operator decisions, each with options, evidence and the lead's attributed recommendation.
7. **Retro (5 min).** Master prompt §87 questions, plus two V1 additions: **"what rule, report or step should we delete?"** and **"which number did we state without recomputing?"**

### 6.5 Minimal audit checklist (12 items; replaces the 25-step contract)

Each item produces a small typed result; a person signs the review.

1. **Evidence lock:** dataset/run ID, time, source hashes; denominator reconciled (included + excluded + censored = source).
2. **Money:** net of measured costs, n, clustered interval, benchmark, by strategy/exit kind.
3. **Costs from the broker:** commissions and slippage from fills and statements, never config or memory.
4. **Losers reviewed:** every losing trade's path and exit against its hold counterfactual and a same-family control.
5. **Refusals reviewed:** a sample of refused candidates priced like taken ones (non-actions are decisions).
6. **Parity:** each live trade ran the contract that was tested and approved.
7. **Open changes:** monitor status against the pre-stated bar; no new trading change while one is measuring.
8. **Research hygiene:** pre-registration before outcomes; hypothesis count per dataset; failures recorded.
9. **Raw recount:** three headline numbers recomputed by independent code.
10. **Safety:** reconciliation clean, kill switch tested, no stale data acted on, risk limits unchanged or approved.
11. **Defects and lessons:** escaped defects have a check; lessons that no longer apply are retired.
12. **Decision and owner:** the review ends with the decisions taken, by whom, the rollback for any change, and what would reverse each decision.

### 6.6 Scorecards

**A. Review quality** (V1 S175 scorecard, unchanged; graded by the reviewer agent on each weekly review):
evidence current with n · no answered questions on the agenda · convergence with the dominant evidence · decision-ready (owner, number with n, control) · internal consistency · movement.

**B. Process health** (monthly census):

| metric | target (PROPOSED) | V1 reference |
|---|---|---|
| Scheduled report jobs before paper trading | ≤ 6 | 18 enabled, 24 on roster, peak 29 |
| Review/report code as share of product code | ≤ 25% | ~113% of the core live path (§4.12) |
| Weekly review length | 1 page + links | 598-line Audit+ report |
| Operator alerts per week, each with an action | ≤ 3 | escalations ran for 44–161 meetings |
| Reports whose output has not changed in 4 runs | 0 (collapse or retire) | steps 2–5 FROZEN in 39 runs |
| Reports without a consumer or past their sunset date | 0 | 7 orphans before S173 |
| Numbers in handoffs not recomputed | 0 | fee ×3, trade count, binding |
| Rules added vs removed this month | removed ≥ 1 for every 2 added | additions only (§4.1) |

### 6.7 Guardrails against alarm fatigue and self-referential growth

1. **Verdicts must be able to change.** A check that has passed or failed identically for 4 consecutive runs is collapsed to one line; at 8 it is retired or turned into a unit test (V1: 62/62 INVALID; FROZEN steps).
2. **No unpassable checks on a timer.** Anything that needs a person is a weekly-review item, not a scheduled red (V1: ten AWAITING_REVIEW legs).
3. **Typed agenda.** ACTION vs STATUS vs POSTURE; only ACTION ages; ACTION needs owner, done-when and a closure path (V1: `money:LOSING` escalated ×100).
4. **Answered-question registry** with reopen triggers, read by every producer (V1: 44/47/89/161-meeting loops).
5. **Admission and sunset.** A new report needs a decision question, consumer, cost and sunset; renewal requires evidence that it changed a decision.
6. **Size budgets** as in §6.6, checked by the monthly census; breaching one blocks new review code until something is removed.
7. **Rule hygiene.** `AGENTS.md` holds rules only, under a size cap; each rule records date, evidence and reopen condition; adding a rule triggers a "which rule goes" question.
8. **No anthropomorphic titles** for scripts ("CEO", "chair", "HR"). Name them by function so nobody assumes authority they lack (V1 S148).
9. **One trading change per measurement window**, with a pre-registered bar and an anytime-valid monitor (V1 FX-05, S183).
10. **Memory outside releases.** Registers and the question registry live in their own store; release artifacts reference them by ID (V1: FIX_REGISTER lag; six meeting resets).

### 6.8 RACI

R = does the work · A = accountable / final say · C = consulted · I = informed.

| activity | Operator | Lead AI engineer | Reviewer agent | Research agent | PM agent |
|---|:-:|:-:|:-:|:-:|:-:|
| Capital, risk envelope, live approval (Gate J) | **A/R** | C | C | I | I |
| Paper ↔ live ↔ restricted mode transitions | **A** | R | C | I | I |
| Product scope, markets, broker account changes | **A** | C | I | C | I |
| Sprint plan and package split (§87) | C | **A/R** | I | C | R (draft) |
| Implement a package (code, tests, docs) | I | **A/R** | C | I | I |
| Package review and DoD check (§84) | I | A | **R** | I | C |
| Recompute numbers in handoffs and reviews | I | A | **R** | C | I |
| Pre-register and run a study | C | A | C | **R** | I |
| Approve a strategy or model change for paper | C | **A** | R (review) | R (evidence) | I |
| Approve a strategy or model change for live | **A** | R | C | C | I |
| Release to paper (scripted, gated) | I | **A/R** | C | I | I |
| Release to live (scripted, gated) | **A** | R | C | I | I |
| Incident response (reconcile, stuck order, data) | I → A if capital at risk | **R** | C | I | I |
| Weekly review document | C | A | C | C | **R** |
| Backlog, dashboard, state and handoff consistency | I | A | I | I | **R** |
| Add or retire a report / agent | C | **A** | C | C | R (census) |
| Add or retire a rule in `AGENTS.md` | C | **A/R** | C | I | I |

### 6.9 Mapping V1 artifacts to Velocity's required files (§§78, 82–89)

| V1 artifact | problem seen | Velocity file |
|---|---|---|
| CLAUDE.md + AGENTS.md (two gateways, 814 lines) | drift, growth, version pointer copies | `AGENTS.md` (rules only, size cap) |
| vault `versions/current.md` + pointer lines | lagged up to 18 versions | `PROJECT_STATE.json` (single source) |
| AGENTS.md handoff block + vault runbook | private memory not shared | `SESSION_HANDOFF.md` (replaced each session) |
| SPRINTS_V2 (runtime) + SPRINTS_V3 + RNA | two boards, two authors | `SPRINT_PLAN.md` + `SPRINT_DASHBOARD.md` |
| FIX_REGISTER.json + ACTION QUEUE | shipped inside releases → stale | `BACKLOG.md` (P0–P3, RESEARCH), outside releases |
| SHIP_LEDGER.json (+ monitors) | good | `docs/RELEASE_LEDGER.json` |
| STUDY_REGISTRY.json | good | `docs/RESEARCH_LOG.md` + `STUDY_REGISTRY.json` |
| LOOP_LESSONS.json | no retirement path | `docs/V1_LESSONS_LEARNED.md` + checks in tests |
| vault research pages + `log.md` | 371 pages, hard to keep current | `docs/DECISIONS.md` (ADRs) + optional vault mirror |
| BRIDGE.md (2,849 lines) | never trimmed | the weekly review page (one page, replaced) |
| `_KNOWN_DEAD_ENDS` in source | needed a release to add | `docs/ANSWERED_QUESTIONS.json` with reopen triggers |
| AGENT_VALUE ledger | no sunset, no impact measure | `docs/REPORT_REGISTRY.json` with sunset and consumer tests |

### 6.10 Carry as code, carry as concept, leave behind

- **Carry as code (after review and tests):** `study_stats.py` (day-cluster bootstrap, Holm, betting e-process), the TOST equivalence receipt logic, the profit-scoreboard maths (quantity-weighted exact-fill net), the receipt/manifest hashing idea from `managed_audit_runner.py`, the supervisor's process-group isolation and semantic-failure rc pattern.
- **Carry as concept:** one-page money-first review; priced candidates with opposite-side control; loss forensics with hold counterfactual; replay↔live parity; act-floor reachability; CAPA re-measurement of every change; preserved failures and hypothesis counts; lessons with checks; the S175 scorecard; the dead-end register with reopen conditions.
- **Leave behind:** the 24-job roster, chair/secretary/meeting scripts, the 25-step contract and 17-section doctrine as runtime renderings, the teaching/skills legs, hourly ML rebuilds, timer-driven Audit+, the four-receipt hash binding to a moving remote run (replace with a frozen local snapshot per review).

### 6.11 V1 rules that must not silently carry over (ask the operator)

These overlap `01_…` §13.3 (C1–C11) and are restated here because they shaped the agent loop:
- "Ship ≥ 1 improvement every audit" conflicts with one change per measurement window and with Velocity's slow evidence clock.
- "Never shadow" conflicts with master prompt §§41–43 and Gates H/I.
- The standing deploy authority (deploy any gate-passing fix without asking) conflicts with Gate J and §88 change control for live.
- "Senior manager owns final technical calls" (2026-06-10) needs restating for Velocity, including who may add binding rules.

---

## 7. Top findings and open questions

### Top 10 findings

1. **V1's agents were 24 deterministic Python report jobs with human titles;** the only AI was a person-started Claude/Codex session (PROVEN, supervisor argv).
2. **The "CEO" read none of the meeting;** only `brain_review_ml`'s corpus reached the live brain, and no ML model was live (PROVEN, s148, live feed).
3. **Cost was dominated by one job:** 181 of ~268 agent-minutes/day (68%) in the last 7 days; 554 of ~640 before S175 (PROVEN, log recount, config).
4. **Health ≠ usefulness:** 100% run success while 16 of 18 enabled agents had unverified evidence and none had a verified decision effect (PROVEN, live roll call).
5. **Answered questions recycled for 44–161 meetings** because answers were taught to one producer while another kept asking (PROVEN, source comments).
6. **Meeting memory reset at least six times** (version bumps, schema changes); the counter is non-monotonic (#464 → #9 → #100) (PROVEN).
7. **Audit+ became unpassable on a timer:** 62/62 INVALID; 10 judgment legs at 0%; four core rows frozen; fixed only by relabelling to evidence/review runs (PROVEN, census).
8. **Review machinery (25.8k lines) outgrew the live trading path (22.8k);** the latest report is 598 lines for an operator who asked for two sentences (PROVEN, wc; memory).
9. **Today's meeting fails 4 of 6 S175 criteria:** it escalates a status line (`money:LOSING` ×100) and ranks two fixes as READY that V9.54 already shipped, because the fix register is versioned with the release (PROVEN, live feed + git).
10. **What worked was small and single-question:** profit one page, priced counterfactual scoreboard, act-floor reachability, loss forensics with hold counterfactual, parity check, sequential monitor, independent raw recount, preserved-failure study registry (PROVEN, §4.11). Every ship judged on money is still OPEN; the WORKED rows passed mechanism bars only, so V1's improvement loop has no proven P&L win yet (PROVEN, ship ledger).

### Open questions

1. **Scheduled LLM work:** may Velocity run any Claude subagent unattended on a schedule, or only inside person-started sessions? (I recommend the latter before paper trading.)
2. **Weekly review:** will the operator commit to a fixed weekly 45–60 minute review, and accept an alert budget of about three actionable alerts a week?
3. **One lead at a time:** which AI (Claude or Codex) leads Velocity, and how are handoffs scheduled so both never edit the same tree?
4. **Authority carry-over:** do the 2026-06-10 senior-manager mandate, the 2026-09-01 standing deploy authority and the 2026-09-30 never-shadow rule apply to Velocity? (See §6.11 and `01_…` §13.3.)
5. **Vault:** does Velocity keep an Obsidian vault (§61) or only in-repo docs, given V1's 371-page vault and drift?
6. **Process budgets:** are the PROPOSED caps in §6.6 acceptable (≤ 6 scheduled reports before paper; review code ≤ 25% of product code)?
7. **V1 hand-back (out of scope here, V1 is read-only):** should someone tell the V1 maintainer that the live meeting ranks FX-20/FX-21 as READY after V9.54 shipped them, and that `money:LOSING` escalates without end?
8. **Decision-impact measurement:** V1 never measured which report changed which decision. Should Velocity log, in each weekly review, which report each decision cited, so the monthly census can retire reports that are never cited?

---

## 8. Source index (all read-only)

- **Repo `~/Documents/kucoin_bot_project` at `a454538f`:** `sidecar/support_agent_supervisor.py` (`build_default_jobs`, lines 87–506; mechanics 1–86, 509–620); `config.py` (support-agent knobs, lines 2103–2340, 3297–3332, 3623–3638); `sidecar/trade_quality/agent_value.py`; `brain_feed.py` (agenda 3860–4450; `_KNOWN_DEAD_ENDS` 3541; `_prev_feed` 3216; escalation 113–114, 4330–4410; S185 money rows 3957–3985); `audit_discipline.py` (`AUDIT_CORE_DOCTRINE` 4520, `AUDIT_PLUS_OWNERS` 4602, `audit_plus_contract` 5536, `exit_attribution` 3600); `agent_meeting.py`; `scripts/managed_audit_runner.py` header; `FIX_REGISTER.json`, `SHIP_LEDGER.json`, `STUDY_REGISTRY.json`, `LOOP_LESSONS.json`; `CLAUDE.md`, `AGENTS.md`, `BRIDGE.md`, `RNA.md`, `SPRINTS_V3.md` (line counts); `git log --since=2026-09-26`.
- **Live mirror `~/kucoin-runtime-mirror/imac/CURRENT/runtime/`:** `PRL/REPORTS/latest_agent_meeting.md` (2026-10-04 19:33 UTC), `latest_agent_value.json`, `latest_brain_feed.md` (21:03 UTC), `latest_audit_plus.md` (18:33 UTC), `latest_opportunity_chair.md`, `latest_agent_skills_history.json`, `audit_runs/` (64 runs), `SPRINTS_V2.md`, `run_logs/support_agent_*.log`.
- **S183 census:** `~/kucoin-audit-deliverables/2026-09-30-s183/census/audit_loop_census.md`.
- **Vault `~/Documents/Obsidian/VELOCITY BOT/`:** `Sidecars/agent-intelligence-loop.md`, `agent-meeting.md`, `secretary-brain-feed.md`, `opportunity-chair.md`, `math-auditor.md`, `hygiene-curator.md`, `trade-readiness-efficacy.md`, `daily-opportunity-miner.md`; `Research/meeting-reviews-s175.md`, `s147…`, `s148…`, `s163…`, `s173…`, `s183-audit-loop-redesign.md`, `s184…`, `s185…`, `s186…`; `other/audit-protocol.md` (headings), `other/audit-science-gates.md`, `other/claude-codex-runbook.md` (§§4, 9), `other/fee-is-banned.md`; `Memory/operator-delegation.md`, `Memory/senior-review.md`; `Audit+Core.md.md` (§1).
- **Claude memory (operator rules):** `codex-primary-developer`, `no-agreement-attribution`, `operator-wants-short-answers`, `operator-doc-conventions`, `never-shadow-stay-live`, `meeting-chair-reviews`.
- **Velocity:** `docs/instructions/velocity_v2_master_prompt_v3.txt` §§48, 52, 76–78, 82–90; `docs/instructions/velocity_sprint_workplan.md`; this pack's `00_README.md` and `01_V1_LESSONS_RESEARCH.md` §8.
- **Scratch:** cost recount script `…/scratchpad/agent_org/cost.py` (not part of the pack).
