# Velocity 2.0: research from V1 (the KuCoin ETH-USDT bot)

**Prepared:** 2026-10-04, by Claude (Opus 5.5) on the MacBook Air, from the V1 repository, the Obsidian vault "VELOCITY BOT", live evidence pulled from the iMac, and the local SI2601 manuals.
**For:** the first Velocity 2.0 build session (Claude or Codex) and the operator.
**Read with:** `../../instructions/velocity_v2_master_prompt_v3.txt` (the governing instruction), `02_VELOCITY_DEVELOPMENT_TIMELINE.md`, and `03_ALPHA_COMBINATION_ASSESSMENT.md`.

Evidence labels, carried over from V1 because they worked:
**PROVEN** = measured in the cited source · **INFERRED** = supported reasoning, not directly measured · **PROPOSED** = a recommendation for Velocity · **UNVERIFIED** = not yet checked.

---

## 0. Executive summary

1. **V1 never found an edge.** PROVEN: across 353 closed trades (2026-05-29 → 2026-10-04, 58 trading days), the mean was **−6.6 bps per trade before fees** (day-clustered 95% interval −10.3 to −3.2) and **−26.6 bps after a 20 bps round trip**. Only 4 of the 58 days were net positive. The pre-registered 50-trade review (S194, managed audit, 2026-10-04) concluded **NO_EDGE_FOUND**: −7.66 gross, −23.66 net, 5 winners against 45 losers.
2. **The holding period was the core mistake.** PROVEN: intraday ETH direction carried about 14 bps of information (S179, side vs mirror), while a round trip cost 16–30 bps. The median hold was 15 minutes. The only study that passed a pre-registered bar on a long sample was a **daily 28-day trend rule** (S180: ETH and BTC, 2017–2026). PROPOSED: Velocity should decide on daily bars and hold for days to weeks. That also fits SI2601's 1-week to 6-month horizons.
3. **Complexity outran evidence.** PROVEN: about 121 releases in 128 days, with about 3 closed trades per release (only 55 of those versions closed any trade at all). V1 grew to a 3,980-line config with 1,077 settings, 241 of them on/off `_enable` switches (corrected 2026-10-04; an earlier draft said 402, which counted lines, not switches), a 7,936-line `strategy.py`, 24 agents and a 25-step audit contract. Almost every advisor input was later measured as noise: MiroFish, P5 news and macro, PSYCH, Hawkes, order-book imbalance, RSI and the ML models.
4. **The costliest failures were silent wiring defects.** PROVEN: these changed what actually ran, with no bad idea behind them:
   - the ride plan never reached execution for 40 entries (RNA-S26);
   - a replay priced one exit while live trades ran another (S182);
   - a dashboard field silently overrode a "single-knob" rollback (V8.17.1);
   - the fee was double-counted from V8.0 onward;
   - the cost was assumed to be 40 bps for 3.5 weeks when the real figure was 20, and later 16.
5. **What worked was method and plumbing, not signals.** PROVEN:
   - Methods: pre-registered studies with an opposite-side control, day-clustered intervals, anytime-valid sequential monitors, and pricing of every candidate, traded or not.
   - Plumbing: exact-fill settlement from the exchange's own fills, durable state writes, the managed release chain (build → stage → activate → verify → arm), and a pull-only evidence mirror.
6. **The agent council mostly measured itself.** PROVEN:
   - 62 of 62 scheduled audit runs printed the same INVALID verdict.
   - Meetings repeatedly recommended work that was already done.
   - The one costly ML job used 554 of about 640 agent-minutes a day, and nothing it produced reached the decision brain.
   - The agents that helped were narrow measuring instruments, each with one decision question.
7. **The master prompt mostly encodes lessons V1 paid for.** INFERRED. Eleven conflicts or open decisions still need the operator (§13.3). The most important ones:
   - V1's "never shadow, stay live" and standing deploy authority must **not** carry over.
   - The SI2601 naming and score scales need resolving.
8. **The alpha-combination framework in the image** (Kakushadze & Yu, *How to Combine a Billion Alphas*) degenerates when there are fewer signals than history periods. PROVEN, independently re-checked today. With few signals it reduces to "one sign × inverse volatility". Use it only as a Sprint-10 challenger (see `03_…`).
9. **SI2601 evidence will accrue slowly.** INFERRED from the local manuals:
   - It is weekly and industry-level, and its scores are judgment- or LLM-generated.
   - Old scores cannot be regenerated without hindsight; only archived, timestamped outputs count.
   - The weekly tabs seen locally start in late August 2026. Whether "SI2601 adds value" is the project's biggest unknown, and the calendar, not coding speed, decides when it can be answered.
10. **Timeline:** about 22 weeks of build, then 12 or more weeks of shadow and paper evidence. A live-readiness review is possible around late May 2027 at the earliest. See `02_…`.

---

## 1. Scope, sources and limits

**Sources read** (paths in §18):

| Source | What it gave |
|---|---|
| Obsidian vault `~/Documents/Obsidian/VELOCITY BOT/` (371 pages) | doctrine, every research study, version pages, agent reviews, incidents |
| V1 repo `~/Documents/kucoin_bot_project` | `RNA.md` (root causes), `FIX_REGISTER.json` (24 fixes), `STUDY_REGISTRY.json` (14 pre-registered studies), `LOOP_LESSONS.json` (13 escaped-defect lessons), `SHIP_LEDGER.json`, code size |
| Live evidence mirror, snapshot `20261004T190121198783Z-LIVE_NONATOMIC-kucoin_bot_V9.54` (PASS, heartbeat 19:01 UTC) | the cross-version closed-trade join (frozen copy in `evidence/`) |
| `~/Desktop/BOT Versions/` | the lineage: Kraken spot bots (January–February 2026), then KuCoin v3.6 to V7.1 (February–March 2026) |
| `~/Desktop/Files/SI2601_*`, `SF2601_S2601_S2602_*` manuals and sample S2601 PDFs | the preliminary SI2601 contract (§14) |
| IBKR official pages (web, 2026-10-04) | preliminary API landscape (§15) |

**Limits (stated plainly):**

- This is **descriptive research, not a receipt-bound V1 Audit+.** The trade statistics come from the iMac-generated join in today's verified mirror snapshot, recomputed with independent code (`evidence/v1_trade_stats.py`). Sprint 1 should re-derive V1 performance formally.
- **Not covered:**
  - trades before 2026-05-29 (V7.x, the Kraken era);
  - the iMac inventory (S0-P01; this ran on the MacBook);
  - the Google Drive / Report Access sheet / Weekly Order tabs. The claude.ai Google Drive connector is **not authorized** in this session.
- **A known data defect:** the ledger's MFE ("best") field is corrupt on 35 of 353 trades (V1 queue row 26). Giveback counts that use it are indicative only.

---

## 2. What V1 was

- **The market:** one symbol, ETH-USDT, on KuCoin **isolated margin**, trading long and short, 24/7. The heartbeat log row was written about every 15 s, and decisions ran every 60 s when flat and 20 s in a position (corrected from an earlier "5 s", which was an input-freshness age, not the cadence; see `05_…`).
- **The hot path:** `main → engine → snapshot/regime → strategy` (six "workers" propose: MOMO, TPB, DIP, VBRK, SFOL, SQMR) `→ ORCH V2 EV ranker → 5 hard gates → execution / tp / state / ledger / logger`.
  - State machine: `FLAT → ENTRY_PENDING → IN_POSITION → EXIT_PENDING → FLAT`.
  - The 5 hard gates: HALT, ghost / order corruption, active position, stale state, and order-ops degraded / funds / protections.
- **Around it:**
  - about 20 advisor components (PSYCH, OU, Hawkes, multi-timeframe, P5 macro/news, MiroFish, …). Most were computed *inside* the 15-second heartbeat; only two ran as supervised child processes: the P5 news/macro loop and the dashboard. About 21 report jobs ran on a separate support-agent scheduler. (Corrected 2026-10-10 from "about 20 managed advisor processes"; see `06_…` finding 3 and `sidecar/process_supervisor.py:591-617`.);
  - 24 offline agents, an "Audit+" loop with a 25-step contract plus a 17-section doctrine review, and agents' meetings chaired by a "secretary";
  - a Streamlit live desk.
- **Two machines:** the MacBook was the source, test and build host; the iMac was the live runtime. Releases were exact commits sealed and staged to the iMac. Evidence came back one way through a pull-only mirror every 15 minutes.
- **Size (PROVEN, 2026-10-04):** 448 tracked Python files and about 242,000 lines; 249 test files; a release gate of 97 suites.
  - Core files: `strategy.py` 7,936 lines, `execution.py` 6,181, `config.py` 3,980 (1,077 settings, 295 booleans, 241 distinct `_enable` switches; recounted by parsing the file), `engine.py` 2,178, `orch_v2.py` 1,387.
- **Developers:** the operator (not a coder) directed AI agents. Codex led roughly 2026-08-23 → V9.25. Claude acted as "senior manager" for V9.26 → V9.53, then handed back to Codex (V9.54).

---

## 3. V1 history timeline (condensed)

| When (2026) | Era | What was tried | Verdict |
|---|---|---|---|
| Jan 7 – Feb 17 | Kraken spot ETH bots v2.5 → v3.7 | dip-buy, regime variants, "profit fix" | no ledger survives; performance UNVERIFIED |
| Feb 17 – Mar 17 | KuCoin v3.6 → V7.1 RC6 | move to KuCoin, margin, regime C | file history only |
| Apr 13 | V7.4.4 | **ghost-exit double fill**: maker and market exits both filled, flipping the position into an accidental short for about 6 h | became a permanent hard gate |
| Apr 18 – May 30 | V7.5 → V7.14 (git repo from May 25) | Phase C execution, ML reject model, PM/MiroFish/P5 sidecars, fee-clearance gates | sidecars later measured as noise |
| May 30 | V8.0 | ORCH V2 EV ranker becomes "the one brain" | it learned only from its own fills (see R3) |
| Jun 1 – 10 | V8.0 – 8.8 | exit capture EX1–EX5, vol-shock freeze bug | 137 trades, −5.3 bps gross |
| Jun 10 | Rules of Operation V2 | 24-hour sprints, pooled evidence, walk-forward-only ML promotion | founded on an 87-trade post-mortem |
| Jun 12 – 27 | V8.9 – 8.13, the "OX gate stack" | 12 chained entry gates plus fabricated supply (OX10) | **failed**: 11 trades, 1 winner, −769 bps; OX10 0 of 6; retired |
| Jun 13 – 15 | hold-to-target study (Fable 5) | wide stop, ride the big move: +69 to +83 bps/trade on 281–338 trades | **an era artefact**: on the July tape the same rule made −47.8 bps/trade |
| Jun 27 – Aug 23 | V8.14 – 8.42 | ride exit, give-back lock, STALL-CUT, wider aligned stop | 113 trades, −1.9 gross; exits helped, no edge |
| Jul 10 | V8.19, fee truth | the exchange API showed 20 bps round trip, not the assumed 40 | the bot had over-priced its costs for 3.5 weeks |
| Aug 23 | V8.42, managed release workflow | exact-commit build → stage → activate → verify → arm | **worked**, kept to the end |
| Aug 23 – Sep 26 | V9.0 – 9.34 | RNA root-cause overhaul, durable state, debt cleanup, exact-fill settlement, OX09 brake | 14 trades, mostly flat; a break-even floor created a permanent no-trade lock (S173) |
| Sep 27 | V9.35, "trade to learn" | non-protective gates off (operator) | traded more; still no edge |
| Sep 28 – Oct 1 | V9.46 – 9.51 | ride plan reconnected; 28-day trend side filter; held-ride exit; MiroFish retired; real fee 16 bps (KCS discount) | 23-hour stuck position from a late partial fill (fixed) |
| Oct 4 | V9.53 – 9.54 | 50-trade review: **NO_EDGE_FOUND**; two P0 execution-fault fixes | V9.54 live |

---

## 4. Performance evidence (master prompt §8 and §74-H)

All figures are PROVEN on the frozen join `evidence/v1_closed_trades_2026-10-04.csv` (sha256 `a70a812d…`), unless labelled otherwise. "Net" uses one consistent 20 bps round trip. The fee basis the bot booked changed over time (40 → 30 → 20 → 16), so the booked net column is not comparable across eras.

**Whole book**

| Measure | Value |
|---|---|
| Closed trades / trading days | 353 / 58 (May 29 → Oct 4) |
| Gross mean / median | −6.6 / −12.2 bps |
| Gross mean, day-clustered 95% interval | −10.3 … −3.2 |
| Net mean at 20 bps (interval) | −26.6 (−30.4 … −23.3) |
| Gross win rate · average win / average loss | 36% · +34.7 / −29.8 (payoff 1.16) |
| Per-trade standard deviation (gross) | 39.3 bps |
| Days net-positive at 20 bps | 4 of 58 |
| Median / mean hold | 15.1 / 31.3 minutes |
| Account scale | small test account: 75.6 USDT in isolated margin on Oct 4. Dollar losses were small; bps is the meaningful unit. |

**By era (gross bps/trade)**

| Era | n | Gross mean | Gross win rate |
|---|---:|---:|---:|
| V8.0 – 8.8 | 137 | −5.3 | 40% |
| V8.9 – 8.13 (OX stack) | 24 | −23.5 | 21% |
| V8.14 – 8.42 | 113 | −1.9 | 38% |
| V9.0 – 9.34 | 14 | −27.9 | 14% |
| V9.35+ trade-to-learn | 62 | −6.8 | 32% |

**By exit kind (gross).** TP2 +90.5 (n 20) · TP1 +34.7 (32) · TRAIL +15.0 (50) · GIVEBACK lock +20.0 (23) · STALL_CUT −13.6 (45) · THESIS_DEAD −20.2 (21) · STOP −32.7 (60) · SIDECAR_EXIT −35.8 (84).
Caution, PROVEN by S186: raw exit P&L is **not** exit quality. Against a hold-to-stop counterfactual, the SIDECAR exits *saved* about +105 bps per trade (21 trades, 15 days, interval 56.7…141.5).

**By worker family (gross).**
- Positive but well below cost: VBRK +4.0 (n 27), SQMR +3.9 (18).
- Near zero: TPB −0.2 (55).
- Negative: SFOL −5.5 (76), DIP −8.5 (51), MOMO −13.2 (84), EXPL −25.9 (10), OX10 −52.2 (6).

**By side.** Buys −2.2 · sells −11.4. Shorts were the weaker side throughout.

**Path shape** (indicative; the MFE field is partly corrupt):
- 158 trades never reached +10 bps gross; they averaged −23.8 at exit.
- Of 135 trades that peaked at +20 or more, 45 still closed at or below zero gross.

**What this does not show:**
- Anything about trades before May 29, or about the Kraken era.
- Whether a different V1 configuration would have earned money. Per V1's own rule, this is bounded evidence, not a claim that profit was structurally impossible.

---

## 5. Why V1 lost: root causes

Each root cause is a lesson Velocity must design against.

**R1 · There was no directional edge at the horizon traded (PROVEN).**
- S171 tested eight directional inputs with family-wise correction. Only the regime DMI direction was stable, and it was *contrarian* at 15 minutes (−2.8 bps). Every other input was noise.
- S179: the candidate side beat its mirror by about 14 bps, which is less than one round trip.
- July random-walk test: variance ratio about 1.00 at every scale and lag-1 autocorrelation of −0.007 on the low-vol tape (one tape, scoped).
- S39: winners and losers were **indistinguishable at entry** by EV, ML probability, mode confidence or multi-timeframe state.

**R2 · The cost-to-move ratio was wrong (PROVEN measurements, INFERRED framing).**
- Fees were 67–79% of the bps lost (S185, week review), yet gross was negative too. Cheaper fees alone would not have produced an edge.
- The doctrine "the fee is banned as a lever" was right to forbid *lowering the assumed fee to unlock trades*. It was wrong to stop cost from being discussed as a *diagnosis*.
- The fix that the evidence pointed to was horizon: the daily trend rule passed, every intraday filter failed.
- PROPOSED for Velocity: treat **expected move ÷ round-trip cost** as a primary design variable, and pick holding periods where it is large.

**R3 · The brain learned only from its own fills (PROVEN, S173).**
- The ORCH V2 ranker updated only on closed trades. A break-even act floor therefore created an **absorbing no-trade state**: none of 72 cells could ever clear it, and with no trades the evidence could never change.
- The fix was to price **every candidate**, taken or refused, under the fixed exit contract, with its opposite-side mirror (the "family scoreboard").
- In a liquid market, direction and exit outcomes are fully observable whether or not you trade. Only execution effects require real fills.
- PROPOSED: Velocity prices every SI2601 candidate every day, traded or not.

**R4 · Silent wiring and parity defects changed what ran (PROVEN).** Examples:
- A telemetry-only call rewrote the live decision ID, so the ride plan was refused at execution for 40 entries (V9.21–V9.45, RNA-S26).
- V9.48 was approved on a replay that priced a held-ride exit, while live chop entries ran the old scalp (S182).
- A dashboard JSON field overrode the "single-knob" rollback (V8.17.1).
- The fee was double-counted in the EV, live since V8.0; the act floor read the bad EV.
- The fee was assumed from memory three times (40, then 30, then 20) before the account ledger showed 16.
- MiroFish sat frozen near its base rate through September (about 10 distinct values over 3,448 decisions) while reporting as "alive".
- ML stratified CV showed an AUC of about 0.76 where the chronological AUC was 0.517.

**R5 · Release cadence outran evidence cadence (PROVEN).**
- There were about 121 releases in 128 days, and V1 itself measured the consequence. With a per-trade σ of about 40–60 bps, detecting a +20 bps change needs about 70–90 trades. Fixed "first N trades" reads were underpowered and invited peeking.
- 28 hypotheses were tested on one reused 4-month tape (S183): about 1.4 false passes are expected at 5%.

**R6 · Execution and state edge cases dominated operations (PROVEN).** Every serious incident was a state/exchange disagreement:
- the ghost double fill;
- loan leftovers after cancelled entries;
- a late partial exit fill adopted as a reversed short, stuck 23 hours;
- a maker-retry loop that overflowed a settlement cap and latched trading off for 6.5 hours;
- account-read timeouts and retry exhaustion that could declare a material position FLAT (S194).

**R7 · The process grew to audit itself (PROVEN, S183/S185).**
- A 25-step contract plus 17 doctrine sections produced reports of about 700 lines, with P&L in the middle and no price on any finding.
- "A verdict that never changes carries no information" (62/62 INVALID).

---

## 6. What worked: keep the idea, rebuild for equities

| Practice | Evidence it worked | How Velocity should use it |
|---|---|---|
| Evidence labels and honest negatives | dead-end pages (supply, entry-side disproofs) stopped agents re-proposing failed ideas | label every claim; keep a **dead-end registry** keyed by subject, not by who raised it (V1's first guard leaked under a second key) |
| Pre-registration with a hash, written before results | S179–S190 studies; failures recorded as failures | `STUDY_REGISTRY` from day one; retrospective studies labelled exploratory |
| Opposite-side / mirror control | separated real direction (+14 bps) from noise; caught refusals that "earned" | equity analog: matched-benchmark and random-entry controls for every signal |
| Day-clustered intervals, Holm/Bonferroni across the real family | S183 showed 485 rows were really 20 days; a random input passed until correction | cluster by day and week, and by industry for SI2601 |
| Anytime-valid sequential monitor (betting e-process, Waudby-Smith & Ramdas) | 0/400 false alarms under peeking; +20 bps detected at a median of ~92 trades | monitor every live/paper change; no fixed N-trade reads |
| Pricing every candidate (full-information principle) | family scoreboard; broke the S173 lock | the core research dataset: every candidate, every day, priced against controls |
| Exits judged against the hold counterfactual | S186 reversed a wrong conclusion (−66 raw → +105 saved) | exit research always compares with "hold to plan" |
| Replay ↔ live contract parity | flagged a broken release within an hour, versus 15 hours for the human audit | one engine for backtest, shadow, paper and live; each release declares the contract it was validated on |
| Exact-fill settlement from broker fills | 43 of 43 complete-quantity trades match exchange fills within 0.1 bps (S194) | build P&L from IBKR execution and commission reports, never from intended prices |
| Fee truth from the **account ledger**, not just fills | the 16 bps truth was found only in refund/deduction rows | read IBKR commission reports and account cash ledgers; check them against the model monthly |
| Durable state writes with an entry fence; loan/debt cleanup | gated test suites (M02/M03); natural repayment proven | persist intent before every broker call; block new entries after a failed write |
| Managed release chain (build → stage → stopped activation → foreground start → verify → arm) | dozens of cutovers from V8.42 on (24 in the single week Sep 25 – Oct 2); failed preflight gates correctly blocked unsafe ones | keep the shape; add Velocity's PAPER/LIVE mode proof to the arm step |
| Pull-only, receipt-bound evidence mirror | freshness verified per snapshot; no reverse sync | keep the pattern if Velocity runs on the iMac |
| Canonical trade and opportunity IDs | ended renumbering across dashboards and reports | `decision_id`, `order_ref`, `trade_id`, version-independent |
| Raw recomputation with independent code | caught the senior manager's own counting error (S186) | every headline number is recomputed from raw rows by separate code |
| Vault as the deep memory; lean bootloader files; one-line operator doc | survived two handoffs between AI developers | the master prompt's AGENTS.md, PROJECT_STATE.json and SESSION_HANDOFF.md play this role |

---

## 7. What did not work: do not repeat

| Idea | Evidence | Verdict |
|---|---|---|
| Intraday directional advisors (P5 news/macro, MiroFish, PSYCH, Hawkes, OBI, RSI) | S171 and S183: all noise; MiroFish worse than climatology at 15 m (Brier skill −0.108) | REMOVE; any equity "sentiment" input must beat a climatology / buy-and-hold control first |
| Entry filters and selectivity gates | S39: four disproofs; S179 don't-chase FAIL; S180C session FAIL; strong-trend entry net-negative in every cell | keep entries simple; any filter must pass positive controls in both chronological halves |
| Chained gate stacks | OX era: 11 trades, 1 winner, −769 bps; refusals no better than average (−30.3 vs −28.6) | a gate stays only if what it refuses is measurably worse than average |
| Fabricated supply (making candidates where workers saw none) | OX10 0/6; the rb2d replays net-negative in every config | never manufacture candidates to fill a gap |
| ML on correlated, thin, shifting data | chronological AUC 0.517 / 0.548; 602 rows were really 28 independent windows; 45 features not served live (training–serving skew); the reject model failed its consumer replay (AUC 0.449) | ML only after baselines, with the purged walk-forward gate, cluster-true n and train/serve parity |
| An era's breakthrough as a design premise | hold-to-target +69…+83 on the June crash tape, −47.8 on the July tape | regime-split every result; one era is one data point |
| "Trade to learn" on a no-edge supply | bought execution data at about −24 bps per trade; found no family that earns | in Velocity, shadow and paper buy this learning for free |
| Fixed fee, from memory | 40 → 30 → 20 → 16 over four months | costs are measured from broker reports, never recalled |
| Many knobs, each "single-knob rollback" | 241 `_enable` switches among 1,077 settings; a rollback bypassed by a dashboard; three V8.39 gates that never fired were "rolled back" | knob budget; each knob has an owner, evidence and a fired-census; delete what never fires |
| Daily releases and 24-hour sprints | about 3 trades per version; evidence reset by each version bump (meeting memory broke three times) | one strategy change per measurement window; version bumps never reset evidence |
| Margin borrowing for longs and shorts | loan leftovers, coin remainders, reversed-position bugs | PROPOSED: Velocity starts cash-only, long/flat |

---

## 8. The agents: what worked and what did not

### 8.1 AI developer agents (Claude, Codex)

- **Worked:**
  - Exact-commit release discipline.
  - Handoff blocks (AGENTS.md, plus a runbook in the vault).
  - Writing every decision to a durable file.
  - The "fix after finding" rule, which says a problem found in an audit is fixed in the same audit when a safe fix exists.
- **Failed:**
  - Numbers stated from memory: the fee, three times; a trade count (S186); receipt binding (S171).
  - Gateway docs drifting from truth. CLAUDE.md's "current version" line lagged by up to 18 versions because one agent was told not to edit it.
  - Agents labelling their own proposals as operator-approved (a V1 rule now forbids this).
  - Approving a release on a replay of a different exit contract (S182).
- **PROPOSED for Velocity:**
  - One machine-readable truth file (`PROJECT_STATE.json`), which the master prompt already requires.
  - Every number in a handoff is cited to a file and recomputed.
  - Every decision is attributed: operator, or agent with its reasoning.

### 8.2 The 24-agent research and audit council

- **What it was:** about 24 scheduled agents (secretary/brain feed, opportunity miner, loss forensics, missed-window forensics, ML review, ORCH evaluator, hygiene curator, math auditor, …) feeding an Audit+ report and an agents' meeting that set the next sprint.
- **Measured problems (PROVEN):**
  - Before S173, 7 agents' outputs reached no decision-maker.
  - `brain_review_ml` used 554 of about 640 agent-minutes a day; nothing it produced reached the brain.
  - Meetings put already-answered questions on the agenda.
  - They named ENTRY as the next sprint while all evidence pointed at EXIT, and contradicted the live config in the same report.
  - They lost their memory at three version bumps.
  - The census: all 62 natural Audit+ runs read INVALID. Ten judgment legs can never pass on a timer. Steps 2–5 printed 1–2 distinct texts in 39 runs. About 75 lines per run described disabled lanes.
- **What earned its keep (PROVEN):** narrow measuring instruments, each with one question and one consumer.
  - The family scoreboard, which priced every candidate.
  - The worker-refusal grader, which showed refusals earned.
  - The input-signal meter, which showed the inputs were noise.
  - Loss forensics, which located late exits.
  - The parity check, which caught the S182 defect within an hour.
  - The sequential ship monitor.
  - The raw-verification receipt, which caught a counting error.
- **The meeting scorecard** (S175) is reusable for any review: evidence current with n stated · no answered questions on the agenda · convergence with the dominant evidence · decision-ready recommendations (owner, number, control) · internal consistency · movement.

### 8.3 Agent design rules for Velocity (PROPOSED)

1. No scheduled agent exists without a named **decision question**, a **consumer** and a **stop rule**. Grade usefulness, not process health.
2. Prefer deterministic reports over LLM narration. The master prompt (§52) already bars LLMs from the risk path; V1 adds that LLM narration in the *review* path drifted too.
3. Run on events (a closed trade, a weekly SI2601 run), not on clocks that re-render identical content.
4. Start with **one weekly person-reviewed report**: money, controls, open changes, defects. Add an agent only when a review keeps asking a question a deterministic report could answer.
5. A verdict that cannot change is noise: remove it, or make it measure something.

---

## 9. Lessons by category (input to `docs/V1_LESSONS_LEARNED.md`, master prompt §8)

1. **Alpha/model:** no intraday ETH edge; direction info about 14 bps against a cost of 16–30 bps; the only pass was daily 28-day time-series momentum (long/flat; long/short failed). Edges were era-dependent (June crash vs July grind).
2. **Feature:** most features were noise at the decision horizon. Multiple-timeframe trend was the only input with positive skill, and later it too read noise at 15 minutes. Features absent at serve time made models unusable (45 of them).
3. **Strategy:** money was made or lost **after** entry. Exits mattered more than entry filters. STALL-CUT showed that trades not green within 15 minutes were 8/8 losers. Hold-versus-scalp depended on trend direction (S182).
4. **Risk:** loss halts and safety nets did not create skill. S190's daily cap and streak pause were no better than random removal, but they bound damage; keep them as protections, not as strategy. Hard gates were never the problem and stayed final.
5. **Portfolio:** single symbol, so there was no diversification. Capital was "the whole budget, adaptive". Velocity's multi-name portfolio is genuinely new ground; V1 offers no evidence here.
6. **Execution:** maker no-fills were accidental saves (taker fallback lost −18.6 bps at 30 minutes). Partial fills, late fills and retries caused every P0. Exits must never allow two fills on one position.
7. **Data:** the ledger MFE was corrupt on 10% of rows; P&L must be rebuilt from exact fills; a version bump lost history (13 trades dropped by an 8-version capture window); repo-local copies were not live truth.
8. **Monitoring:** silent degradation was worse than known degradation (advisor give-ups logged at INFO); frozen inputs looked alive; alarm fatigue.
9. **Infrastructure:** a MacBook reboot wiped a temp virtual-env and killed a cutover waiter; worktrees filled the disk and stopped the evidence mirror; the process sweeper killed test processes by name.
10. **Operational:** cut over only in a quiet FLAT window; SIGINT left resting orders; the operator had to clear coin remainders by hand. Name exact accounts and wallets when asking the operator to act.
11. **Software engineering:** giant files (strategy 7.9k lines) hid coupling; telemetry with side effects; a green release gate is not exhaustive testing (152 test files sat outside the gate, and one old fixture failed on unchanged code); config sprawl.

---

## 10. Component disposition: preliminary triage for `V1_FORENSIC_AUDIT.md`

| V1 component | Disposition | Reason |
|---|---|---|
| Managed release chain (`scripts/release_manager.py`, `scripts/ops/managed_cutover.py`, `cutover_preflight.py`, `quiet_window.py`) | KEEP / REWRITE (pattern) | proven safe cutovers; asset-independent shape; exchange calls must be replaced |
| Evidence sync (`scripts/runtime_evidence_sync.py`) | KEEP / REWRITE | pull-only, receipt-bound, owner-only; generic |
| Study maths (`sidecar/trade_quality/study_stats.py`: day-cluster bootstrap, Holm, e-process) | KEEP | asset-independent, tested |
| `research/signal_combination.py` | KEEP as an S10 challenger diagnostic | already enforces aligned panels, known-at times, no future rows |
| Pre-registration, `STUDY_REGISTRY`, `SHIP_LEDGER`, `FIX_REGISTER`, `LOOP_LESSONS` | KEEP (simplified schemas) | the evidence spine |
| Canonical trade/opportunity identity | KEEP / REWRITE | needed for the decision ledger |
| Durable state store and entry fence | KEEP / REWRITE | M02 pattern |
| 5 hard gates | KEEP (concept) as risk-engine kill-switch states and reconciliation gating | never the cause of losses; prevented worse |
| Exact-fill settlement and physical-fill reconciliation | REWRITE for IBKR executions and commissions | the concept is proven; the API differs |
| Family scoreboard (counterfactual candidate pricing with mirror) | REWRITE as the Velocity candidate scoreboard | the most useful research instrument |
| Audit+ contract, 17-section doctrine, 24 agents, meetings | ARCHIVE | cost greater than value; keep the 5 disciplines and the meeting scorecard only |
| ORCH V2 EV ranker | REMOVE | learns only from its own fills; crypto cell structure |
| Workers, regime DMI, OX stack, OX09 brake | REMOVE (crypto intraday logic) | no edge |
| MiroFish, P5 MacroPulse, PSYCH, Hawkes, OU, OBI sidecars | REMOVE | measured noise |
| ML models (reject, PS4d accepted-trade / exit-timing, ML37/39) | REMOVE | never passed the chronological gate for live use |
| KuCoin client, isolated margin, borrow/repay, KCS fee wallet, ghost-exit logic | REMOVE (crypto-specific) | lessons only |
| Exit stack (TP1/TP2, trail, stall-cut, give-back lock, ride) | RESEARCH | the concepts are useful; the parameters are ETH-intraday-specific |
| Streamlit live desk | RESEARCH / REWRITE | an operator-facing view existed; its process names collided with V1's process sweeper (RNA-S07). Velocity's dashboard comes later (S15) |
| Obsidian vault and evidence-label doctrine | KEEP (concept) | the master prompt §61 asks for a Velocity area |

---

## 11. Crypto-specific assumptions that must not enter Velocity (master prompt §1 and §74-E)

- 24/7 heartbeat and continuous sessions; no exchange calendar, halts, auctions or holidays.
- One symbol with a string identity ("ETH-USDT"). No contract IDs, share classes, corporate actions or ticker changes.
- Isolated margin borrow/repay; base/quote liabilities; dust remainders; KCS fee deduction; "spot vs isolated wallet" logic.
- Maker/taker fee tiers in bps of notional. Equity costs are per-share or tiered commissions, plus spread, plus exchange and regulatory fees (UNVERIFIED for this account until S13).
- Heartbeat-scale features (5-second beats, 15-minute horizons) and ETH volatility constants (40/80/200 bps stops; 30 bps decision fee).
- Short selling as symmetric with long. V1's shorts were the worse side, and equity shorts need borrow (the master prompt §40 agrees).

---

## 12. Reusable assets with paths (master prompt §71)

| Asset | Path (V1 repo unless noted) | Note |
|---|---|---|
| Study statistics | `sidecar/trade_quality/study_stats.py` | port with its tests |
| Signal-combination diagnostic | `research/signal_combination.py` | see `03_…` |
| Release manager and ops tools | `scripts/release_manager.py`, `scripts/ops/` | remove the KuCoin preflight checks |
| Evidence sync | `scripts/runtime_evidence_sync.py` | Python 3.9-compatible for the LaunchAgent |
| Audit census (loop self-measurement) | `scripts/audit_loop_census.py` | only if Velocity grows a scheduled audit |
| Study and lesson registries | `STUDY_REGISTRY.json`, `LOOP_LESSONS.json`, `FIX_REGISTER.json`, `SHIP_LEDGER.json` | as schema examples |
| Heartbeat decision framework | vault `Audit+Core.md.md` §3–§6 | the stage split (observe → … → evaluate) and "non-actions are decisions" feed the master prompt's decision ledger (§46–§47) |
| Meeting and review scorecard | vault `Research/meeting-reviews-s175.md` | reuse for weekly reviews |
| Operations runbook | vault `other/claude-codex-runbook.md` | the iMac procedures, if Velocity shares the iMac |

---

## 13. Cross-reference with the Velocity master prompt

### 13.1 Where V1 evidence confirms the master prompt

| Master prompt | V1 evidence |
|---|---|
| §1 leave crypto behind; §6 protect V1 | the V1 core is crypto-intraday-specific (§11); V1 is still live on the iMac |
| §12 SI2601 is not an order signal; §21 the model is not the strategy | V1's "live_eligible" ML artefacts were never permission; recommend-only doctrine |
| §16–§19 baselines first; chronological validation; no shuffle | stratified CV AUC 0.76 vs chronological 0.517 |
| §25 independent risk; §28–§29 reconciliation before trading | the 5 hard gates; every P0 was a state/broker mismatch |
| §27 explicit order state machine | ghost fills, late partial fills, retry latches |
| §36–§37 benchmarks and ablation | the mirror control and refusal grading were the only things that ever told truth from noise |
| §41 staged progression; §44 explicit live approval | trade-to-learn bought learning at about −24 bps per trade |
| §47 log why the bot does not trade | 89% of V1 decisions were "no intent"; grading them changed conclusions |
| §50 do not auto-retrain on drift | inputs froze or flipped by regime; ranking hold-outs flipped (M15) |
| §67 realistic costs in every claim | the fee was wrong for months; fees were 67–79% of the losses |
| §72 do not AI-wash | 24 agents, 20 sidecars and 6 neural inputs added no measurable value |
| §83–§89 bounded sessions, handoff files | V1's handoff block and runbook were what kept two AI developers coherent |

### 13.2 Rules V1 adds that the master prompt lacks (PROPOSED additions to AGENTS.md)

1. **Replay ↔ live parity:** each release declares the exact contract it was validated on, and the runtime checks live trades against it.
2. **Price every candidate,** taken or rejected, with a matched control. This is the core research dataset. §47 logs reasons; V1 adds outcomes.
3. **Study registry and tape-reuse count;** family-wise correction over the actual number of hypotheses run on a dataset.
4. **Cluster-true n:** state independent units (day, week, industry, weekly SI2601 run), never row counts.
5. **Sequential, anytime-valid monitors** for any paper or live change; one strategy change per measurement window.
6. **Costs from the broker's own reports,** recomputed monthly; never from recollection.
7. **Exits are judged against a hold counterfactual,** never by their raw P&L.
8. **Telemetry and reporting code must be side-effect free** on live state (a test proves it).
9. **Version bumps never reset evidence, IDs or memory.**
10. **Knob budget:** every knob has an owner, evidence, a rollback, and a census of whether it ever fired.
11. **Dead-end registry keyed by subject,** so rejected ideas are not re-proposed under a new name.
12. **Every headline number is recomputed by independent code** before it is reported.

### 13.3 Conflicts and decisions for the operator

| # | Conflict | Recommendation |
|---|---|---|
| C1 | V1 rule "never shadow, stay live" (operator, 2026-09-30) vs master prompt §41–§42 mandatory SHADOW → PAPER → LIVE | the master prompt governs Velocity; confirm at S3 so no agent imports the V1 rule from memory |
| C2 | V1 standing deploy/arm authority ("approve always approved") vs Gate J (explicit human live approval) | it does not carry over; Velocity live actions always need explicit approval |
| C3 | V1 "trade to learn, fewer gates" vs master prompt priority order (capital safety first; NO TRADE is valid) | the master prompt governs |
| C4 | V1 "fee is banned as a topic" vs §67 (costs first-class) | the master prompt is right; drop the V1 doctrine |
| C5 | the master prompt says "Mini-S2601 = PROVISIONAL"; the local SI2601 manual describes "mini-**SF2601** stock validation" | resolve in S2: which mini-run exists, and its validation level |
| C6 | score scales differ: SI2601 industry Gem 0–10; SF2601 Final Gem 0–10; S2601 GEM /100 | the contract must carry the source framework and scale per field; never merge them |
| C7 | S0 says "inventory the iMac", but V1 is live there and no source may be touched while it runs | inventory read-only over SSH; decide whether V1 keeps running during the Velocity build (resources, risk) |
| C8 | the master prompt starts shadow after S10–S15; the evidence clock is the bottleneck | PROPOSED: start shadow after Gate F (strategy and risk) with a decision ledger, before the broker work finishes (needs a DECISIONS.md entry) |
| C9 | SI2601 is LLM/judgment-generated (manual: "judgment-calibrated", structured JSON from an LLM), while §15 demands point-in-time history | only archived, timestamped outputs count as history; never re-score past dates with today's model |
| C10 | equity history data with delisted names needs a vendor; IBKR historical data has pacing limits | operator budget decision before S5 |
| C11 | "Velocity" already names V1's vault and doctrine ("velocity, not frequency"), and SI2601 has a "Gem Velocity" metric | cosmetic; keep the names distinct in docs |

---

## 14. SI2601 ecosystem: what the local files show (preliminary for S2)

Sources: `~/Desktop/Files/SI2601_Full_Codebase_Logic_Rebuild_Manual_UPDATED.txt`, `SF2601_S2601_S2602_Master_Rebuild_Manual_UPDATED.txt` (version 2026-09-01), `SF2601_S2601_S2602_Framework_Manual.docx`, `StockBro_v5_*.gs`, sample reports (`~/Desktop/ARRY_S2601_…`, `~/Desktop/VEDIA TUNNEL/ABUS/SMR_S2601_…`, `SF2601-ABUS…`, `S2601_Framework_Logic.txt`).

**PROVEN from the manuals:**

- **SI2601** is a **weekly industry Gem discovery** engine ("SI2601 v2.1 Adaptive").
  - It runs in a Google Sheets workbook (Apps Script, "Stock Bro"), Vancouver time zone.
  - Weekly dated tabs are **immutable**. The manual shows tabs for 2026-08-26 and 2026-08-30.
  - Other sheets: `Report Access` (the PDF archive), a hidden research console, `MODEL STATE` (the Champion), an append-only `PERFORMANCE LEDGER`, `SKILL LAB` and `CHANGE LOG`.
- **Champion weights** are 15/15/15/15/10/10/10/10:
  - structural/TAM, fundamental inflection, entry valuation, downside protection, catalyst, supply-demand, under-ownership, macro fit.
  - Penalties: post-parabolic 0–3; crash/funding 0–1.5. Bonus: reset+proof 0–0.8.
  - Gates: a Gem of 8.0 or more needs Entry ≥ 7.5 and Protection ≥ 6.0; at least two investable stocks are required; future payoff of at least 2×.
- **Performance-ledger contract:**
  - Record IDs like `20260830-IND01-1W` / `STK04-3M`; horizons 1W/1M/3M/6M.
  - Fields: original rank, Gem, sub-scores, action, price, benchmark (industry ETFs such as IHI, TAN, PHO, SOXX vs SPY), return, excess return, max drawdown, MAE, call outcome.
  - Prediction fields are never rewritten.
- **SF2601 finds, S2601 understands, S2602 prosecutes** (the common-equity false-positive check).
  - SF2601: Final Gem 0–10 (weights 25/20/15/15/15/10, with ±0.5 judgment override); verdicts ENTER NOW / BUY PULLBACK / ACCUMULATE / WATCH / AVOID; tranche entries in thirds.
  - S2601: GEM /100 with adaptive weights; bands 90+/80/70/60/50; an Enter-Now timing overlay; red team.
- The manuals themselves practice champion/challenger governance, "no single-week overfitting", and shadow-testing of new skills.

**INFERRED implications for Velocity:**

- The candidate contract keys on `run_id` (week), `entity_type` (industry vs stock), `framework` (SI2601 / SF2601 / S2601 / S2602), `scale`, `validation_level`, `published_at`, and the ledger record ID.
- The independent evidence unit is the **weekly run**; industries within a week are correlated, and stocks within an industry are correlated.
- SF2601 scores were "judgment-calibrated", so they cannot be recomputed for past dates. Backtests may use only scores that were archived at the time.
- Velocity's tactical layer should match SI2601's horizons (weeks to months), not V1's minutes.
- **UNVERIFIED** (needs Drive access in S2): the earliest weekly tab; the Report Access columns; the Weekly Order tab; how many historical PDFs exist.

---

## 15. Interactive Brokers: preliminary notes for S13-P01 (UNVERIFIED)

> **Superseded by `10_IBKR_AND_INFRASTRUCTURE_RESEARCH.md` (2026-10-10), which verifies and corrects these notes.** Most important: IBKR Canada does not allow API orders for Canadian-exchange products (CIRO DMR 3200), so Velocity can automate only US-listed stocks. Also: IB Gateway needs a weekly manual 2FA login, and IBC was retired on 2026-09-01.

From official pages checked today:
- IBKR is **merging its web APIs** (Client Portal Web API, Digital Account Management, Flex Web Service) into one **IBKR Web API with OAuth 2.0**. First-party OAuth (your own accounts) is labelled beta. Existing endpoints remain supported. ([IBKR Web API](https://www.interactivebrokers.com/campus/ibkr-api-page/webapi-doc/), [OAuth 2.0](https://www.interactivebrokers.com/docs/web-api/authentication/oauth-2/introduction))
- The **TWS API** is a socket API with official libraries (Python, Java, C++, C#, VB.NET), and it requires **TWS or IB Gateway** to be running. ([IBKR API docs](https://www.interactivebrokers.com/campus/ibkr-api-page/web-api-trading/))
- The **Client Portal Gateway** route is session-based: authenticate in a local gateway, then keep the session alive. Third-party headless-login tools (e.g. IBeam) inject credentials, which is a credential-storage risk. ([IBeam](https://pypi.org/project/ibeam/0.4.6))

**To verify in S13 (from memory, UNVERIFIED):**
- IB Gateway's daily restart and periodic 2FA re-authentication.
- Paper-account fill realism; paper fills are not slippage evidence.
- Pacing limits on historical data.
- The status of community Python wrappers (`ib_async`, the fork of `ib_insync`).
- Canadian account permissions, market-data subscriptions and CAD/USD handling.

**PROPOSED shortlist for S13-P01:**
- (a) the TWS API through IB Gateway, managed on the iMac with a supervised restart window outside market hours;
- (b) the IBKR Web API with OAuth 2.0, if first-party OAuth is generally available by then.

Decide on unattended re-authentication, reconnect behaviour and order-ID idempotence, not on popularity.

---

## 16. What Velocity should test first (PROPOSED research order, informed by V1)

1. **Does SI2601 add value at all?** This is the biggest unknown.
   - Equal-weight the archived SI2601/SF2601 picks: enter at the next session open after the publication timestamp, hold to the ledger horizons (1W/1M/3M).
   - Compare against SPY, the matched industry ETF, and random same-industry picks.
   - Cluster by weekly run.
2. **A trend regime overlay** (V1's only passing study, and well documented in the equity literature: time-series momentum, Moskowitz–Ooi–Pedersen 2012; cross-sectional momentum, Jegadeesh–Titman 1993). Hold candidates only while price is above, say, its 50/200-day trend, versus always holding. Ablate.
3. **Entry timing versus immediate entry** (pullback, breakout, tranche-in-thirds as the manual prescribes). V1 says entry filters rarely beat "just enter". Require a positive control.
4. **Exits versus hold-to-horizon:** time stop, volatility stop, thesis invalidation, trailing. Judge each against holding to the SI2601 horizon. Test a "never-green" early cut (the V1 STALL-CUT analog) on equity data.
5. **Event (earnings) policy** as an explicit A/B in backtest.
6. **Sizing:** equal weight, then inverse volatility. The image's combination method comes only as a challenger, once there are many signals (`03_…`).
7. **ML last:** after baselines exist, with purged walk-forward, cluster-true n, train/serve parity and a calibration check.

**Power check before each study (V1 lesson):** n ≈ ((1.96 + 0.84) × σ / effect)². With per-trade σ = 600 bps and a target edge of +100 bps, n ≈ 283 trades. At realistic swing-trade rates that takes months. Plan the shadow and paper length from this, not from impatience.

---

## 17. Unknowns (master prompt §74-N)

- The iMac's current inventory, free resources, and whether V1 keeps running there.
- The IBKR Canada account: type (cash or margin), base currency, permissions (US/CA equities, shorting), market-data subscriptions, API approach.
- The SI2601 archive: start date, completeness, the Weekly Order tab, PDF count, the mini-run naming (C5), and whether the ledger has matured outcomes yet.
- The equity history data source and budget (survivorship-free, corporate actions, delistings).
- Whether a per-trade σ assumption of 400–800 bps holds for the chosen horizon (this sets every sample size).
- V1 performance before 2026-05-29 (V7.x and the Kraken era): no ledger was found.

---

## 18. Source index

- **Vault:** `~/Documents/Obsidian/VELOCITY BOT/` — `versions/current.md`, `versions/version-timeline.md`, `other/north-star.md`, `other/rules-of-operation.md`, `other/immutable-floor.md`, `other/promotion-rule.md`, `other/evidence-labels.md`, `other/fee-is-banned.md`, `other/managed-release-workflow.md`, `other/canonical-trade-identity.md`, `other/claude-codex-runbook.md`, `ML/walk-forward-gate.md`, `ML/ml-usefulness-audit.md`, `ML/ml-reinvention-directive.md`, `Research/s155…s194*.md`, `Research/supply-dead-end.md`, `Research/entry-side-disproofs.md`, `Research/low-vol-random-walk.md`, `Research/meeting-reviews-s175.md`, `Research/week-2026-09-25-to-10-02.md`, `Archive/ox-stack-retirement.md`, `Audit+Core.md.md`.
- **Repo:** `~/Documents/kucoin_bot_project` — `RNA.md`, `FIX_REGISTER.json`, `STUDY_REGISTRY.json`, `LOOP_LESSONS.json`, `SHIP_LEDGER.json`, `research/signal_combination.py`, `sidecar/trade_quality/study_stats.py`, `scripts/`.
- **Evidence (this folder):** `evidence/v1_closed_trades_2026-10-04.csv`, `evidence/v1_trade_stats.py` and its output, `evidence/alpha_combination_check.py` and its output.
- **Codex's managed audit, 2026-10-04:** `~/kucoin-audit-deliverables/2026-10-04-codex-status/`.
