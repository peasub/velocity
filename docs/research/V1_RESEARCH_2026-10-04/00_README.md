# Velocity: V1 research pack (started 2026-10-04)

> **Update 2026-10-11 (S02-P06):** the local framework copies cited here from `~/Desktop/Files/` and `~/Desktop/VEDIA TUNNEL/` (manuals, `S2601_Framework_Logic.txt`, the Stock Bro `.gs` scripts and the old report template) now live in `~/Desktop/Files/ARCHIVE_old_frameworks/`, with the same file names. Report PDFs did not move. See `docs/research/SI2601_FRAMEWORK_INVENTORY_2026-10-11.md`.

**What this is:** everything worth carrying from the old KuCoin ETH-USDT bot (V1) into Velocity 2.0. Velocity 2.0 is a multi-asset stock-market system executing through Interactive Brokers, fed by the SI2601 research framework. The pack is cross-referenced with the Velocity instructions in the parent folder.

It is research input for the build sessions. It is **not** an approval for anything.

## Contents (read in this order)

| # | File | What it answers | Status |
|---|---|---|---|
| 01 | `01_V1_LESSONS_RESEARCH.md` | what V1 was, how it performed, why it lost, what worked and what did not, keep/rewrite/remove, the cross-reference with the master prompt, preliminary SI2601 and IBKR notes | done |
| 02 | `02_VELOCITY_DEVELOPMENT_TIMELINE.md` | sprints S0–S20 with dates, gates, evidence clocks, decision points, the next three session prompts | done |
| 03 | `03_ALPHA_COMBINATION_ASSESSMENT.md` | the "Unified Framework for Alpha Extraction" image: what it is, where it breaks (verified), where it fits | done |
| 04 | `04_V1_PERFORMANCE_DEEP_DIVE.md` | 353 trades by era, version, exit kind, side, regime, hold time; the capped right tail; drawdown; ETH +34% vs the bot | done |
| 05 | `05_V1_CORE_TRADING_PATH_REFERENCE.md` | engine loop, regime, workers, **ORCH V2**, OX gate stack, hard gates, risk, execution, ledger, config/knobs | done (679 lines) |
| 06 | `06_V1_SIDECARS_AND_TOOLING_REFERENCE.md` | every **sidecar** (PSYCH, OU, Hawkes, MTF, P5 macro/news, MiroFish, PM fusion, X-Factor…) and the reusable tooling, each mapped to its swing-trading equivalent | done (776 lines) |
| 07 | `07_V1_ML_LESSONS_LEARNED.md` | every **ML** lane, why none was promoted, a governance blueprint for Velocity | done (821 lines) |
| 08 | `08_V1_AGENTS_MEETINGS_AUDIT_REVIEW.md` | the 24 **agents**, supervisor schedule, **meetings**, secretary/chair, Audit+, a proposed Velocity operating model | done (804 lines) |
| 09 | `09_SI2601_ECOSYSTEM_DEEP_DIVE.md` + `09a_DRAFT_RESEARCH_CANDIDATE_CONTRACT.schema.json` | SI2601/SF2601/S2601/S2602 frameworks, the Apps Script system, the sample reports, a draft candidate contract, **entry/exit level fields for the orchestrator** | done (854 + 1,286 lines; schema validates) |
| 10 | `10_IBKR_AND_INFRASTRUCTURE_RESEARCH.md` | IBKR APIs, Canada account/commission/data costs, data vendors, calendars, storage, backtest frameworks (web research). **Key finding: IBKR Canada blocks API orders for Canadian-listed stocks, so only US-listed names can be automated.** | done (864 lines) |
| 11 | `11_SWING_TRADING_STRATEGY_RESEARCH.md` | **swing trading SI2601 stocks**: evidence for entry levels, exit levels, market-condition filters, sizing, costs; pre-registration cards; testing the orchestrator's rules on long broad-market history separately from SI2601 (web research) | done (895 lines) |
| 12 | `12_V1_DASHBOARD_REFERENCE.md` + `dashboard/` | the **dashboard**: screenshots of every section, the exact source, design tokens, and a Velocity dashboard page map | done |
| 13 | `13_V1_VERSION_INCIDENT_AND_DIRECTIVE_HISTORY.md` | version ledger, incident catalogue with root causes, operator directive timeline | done |
| 14 | `14_PROGRAM_PLAN.md` | the program-manager plan: goals/OKRs, workstreams, re-baselined timeline, decision log, risk register, RACI, cadence, first packages, consistency review of every document | being written (agent) |
| — | `evidence/` | frozen V1 trade data (353 trades) and the scripts and outputs behind every number | done |

## Related folders

- `../../../resources/`: proven V1 code, **copied** (never moved: V1 is still live), decoupled, fixed and tested so the modules can be attached to Velocity. **Done:** 11 modules, 286 tests passing (v0.1.2), plus `reference_only/` patterns; see its `README.md` and `EXTRACTION_REPORT.md`.
- `../../../PRODUCT.md`: Velocity's product definition. `../../../AGENTS.md` and `../../../CLAUDE.md`: the project's own rules for AI sessions.
- `../../../.claude/agents/`: the Velocity agent team, ready for the new project. Open a Claude Code session in `~/Documents/velocity/`, or copy the folder into the Velocity repo:
  - `velocity-researcher`
  - `velocity-designer` (architect)
  - `velocity-thinker` (quant strategist)
  - `velocity-pm` (program manager)
  - `velocity-reviewer`
  - `velocity-extractor` (code curator)
- `../../instructions/velocity_v2_master_prompt_v3.txt` and the workplan, dashboard and state files: the operator's instructions. They were read, not changed.

## The project goal (operator, 2026-10-09)

Pick stocks only from the **SI2601 list** and **swing trade** them over days to weeks, not day trading. Buy at the right level and sell at the right levels, based on the stock's analysis and the market conditions the bot determines. **The orchestrator makes the decision**; the independent risk engine keeps the final veto. Details are in `../../../START_HERE.md`.

## Headline findings

1. **V1 never found an edge.** 353 trades averaged −6.6 bps before fees and −26.6 after. Only 4 of 58 days were positive. ETH itself rose about 34% over the same window.
2. **The decisive mistakes:**
   - a 15-minute holding period, where costs exceeded the measurable direction information;
   - winners capped near +90 bps by the take-profit design.
   Velocity should decide on daily bars, hold for days to weeks, and fix the payoff shape first.
3. **Keep V1's method:** pre-registration, controls, honest statistics, pricing every candidate, exact-fill accounting, safe releases and the dashboard design. **Drop** its signals, gate stacks, unpromoted ML and the 24-agent council.
4. **Before the build starts,** the operator should confirm that V1's "never shadow" rule and its standing deploy authority do **not** apply to Velocity. Conflicts C1–C11 are in `01_…` §13.3.
5. **The earliest realistic live-readiness review is around late May 2027.** The evidence clock (weekly SI2601 runs, swing-trade sample sizes) is slower than coding.

## Provenance and limits

- **Sources:**
  - the V1 repo `~/Documents/kucoin_bot_project` (commit `a454538f`);
  - the Obsidian vault `~/Documents/Obsidian/VELOCITY BOT/` (371 pages);
  - the live-evidence mirror (snapshots of 2026-10-04);
  - `~/Desktop/BOT Versions/`;
  - the SI2601 manuals in `~/Desktop/Files/`;
  - web sources cited inline.
- **Not done yet:**
  - the iMac inventory (Sprint 0);
  - Google Drive / Report Access / Weekly Order. The Google Drive connector must be authorized in claude.ai connector settings first;
  - a formal receipt-bound V1 audit. The statistics here are descriptive and independently recomputed.
- **V1 itself was not touched.** It is live on the iMac as V9.54.
