# Appendix 06: V1 sidecars (advisors) and operational tooling, a reference for Velocity

**Prepared:** 2026-10-10 by Claude (Opus 5.5) on the MacBook Air, read-only.
**For:** Velocity build sessions (Claude or Codex) and the operator.
**Read with:** `../../../PRODUCT.md`, `01_V1_LESSONS_RESEARCH.md` (lessons), `05_V1_CORE_TRADING_PATH_REFERENCE.md` (the hot path these advisors fed), `08_V1_AGENTS_MEETINGS_AUDIT_REVIEW.md` (the 24 offline agents), `11_SWING_TRADING_STRATEGY_RESEARCH.md` (the VH-01…VH-12 study cards this file points to), and `../../../resources/README.md` + `../../../resources/EXTRACTION_REPORT.md` (code already ported).

Evidence labels: **PROVEN** = read in the cited file, report or vault page · **INFERRED** = reasoning from proven facts, not measured · **PROPOSED** = a recommendation for Velocity · **UNVERIFIED** = not checked.

**Sources and their state:**
- V1 repo `~/Documents/kucoin_bot_project`, working tree at **HEAD `39195e3c`** (2026-10-10). All `file:line` pointers refer to that tree. Files that changed after `a454538f` (the commit the resources were extracted from) were re-checked before citing.
- Live evidence mirror, read-only: the V9.54 capture (2026-10-04) for dated reports, and snapshot **`20261010T080636164353Z-LIVE_NONATOMIC-kucoin_bot_V9.57`** for live knob values and P5 caches. The iMac now runs **V9.57, release `08e078ea`** (PROVEN, `P5/runtime_applied_config.json`). This is descriptive research. It is **not** a receipt-bound Audit+, and no report writer was run against the mirror.
- Vault `~/Documents/Obsidian/VELOCITY BOT/`: `Sidecars/`, `PM/`, `Memory/`, `Orch Files/`, `Research/` (S171, S177, S180, S183, S186, S187), `other/`.
- Nothing was modified. There was no SSH, no exchange contact and no process start or stop.

---

## 0. Plain-English summary (for the operator)

1. **V1 had about 20 "advisors" around the trading brain**: crowd psychology, mean reversion, herding, a multi-timeframe trend compass, a news and macro feed, a forecaster (MiroFish), a fusion of all of these, an operator dial, and others. None of them ever placed an order. They nudged scores, vetoed entries or triggered exits.
2. **Almost every advisor was measured as noise for predicting direction.** Only the multi-timeframe trend compass ever showed a positive direction read, and later it too read as noise or inverted on the exact subset the bot used. The one study that passed its bar was not an advisor at all: a **daily 28-day trend rule** (S180).
3. **Where advisors did help, it was in protection and exits, not in picking direction.**
   - The crowd-psychology veto refused entries that would have lost.
   - A "cut the losing trade early" exit driven by psychology and herding saved about **+105 bps per trade** against holding to the 200 bps stop (S186). The comparison was against a weak alternative, so it is a hint, not proof.
4. **The costliest advisor failures were data-contract and wiring bugs, not bad ideas:**
   - a daily Fear & Greed number was fed into a "sudden shock" veto and blocked **100% of entries for about 20 hours**;
   - MiroFish froze at its base rate for weeks while reporting as "alive";
   - the fusion weights were **inverted against measured skill** (the worst input had the biggest weight);
   - a dashboard switch silently overrode the documented rollback knob.
5. **For Velocity (daily-bar stock swing trading), nearly every V1 advisor should be dropped.** The table in §3 gives the equity replacement for each, if there is one. The ones that matter are:
   - daily and weekly **trend permission** (the compass's successor);
   - a **market-condition** filter (index trend, volatility);
   - an **earnings and macro-event calendar policy** (the news feed's only useful successor);
   - nothing at all for MiroFish, the fusion and herding.
6. **The tooling is worth more than the advisors.** The release chain (build → stage → stop → activate → start → verify → arm), the pull-only evidence mirror, the fixed offline release gate, the study statistics, the pre-ship replay, the refusal grader and the candidate scoreboard all carry over as patterns. Several are already ported in `../../../resources/` (282 tests).
7. **Three things to watch in the ported code** (§6.2):
   - the sequential monitor's two-sided false-alarm bound is 2α, not α (INFERRED);
   - V1's release gate covered only 104 of its 255 test files;
   - the V1 research optimizer (`research/param_sweep.py`) must **not** be ported.

---

## 1. How the advisors were wired (the part every V1 diagram got slightly wrong)

**PROVEN (code):** V1's advisors ran in **three different places**:

| Where | What ran there | Cadence | How results reached decisions |
|---|---|---|---|
| **In-process, inside the 15 s engine heartbeat** (`hb_sec=15`, `config.py:1254`; `engine.py:877-878` → `sidecar/phase_d_tick.run_phase_d_heartbeat`) | PSYCH classifier + crowd regime, OU estimator, Hawkes detector, PS6 change-point regime, MTF compass (+ 30 m shadow, impulse and chase shadows), trade-readiness funnel; plus cache reads of the P5 files | every N heartbeats per advisor (`phase_d_tick.py:39-46`) | cached on `BotState` (`st._psych_last`, `_psych_regime`, `_ou_last`, `_hawkes_last`, `_ps6_regime`, `_mtf_bias_last`, `_macro_pulse_last`, `_tqm_verdict`, `_operator_x_factor`, `_mirofish_last`, `_pm_fusion_last`); live consumers read them through their own knobs |
| **One out-of-process child**: the P5 loop `python -m sidecar.macro_news.run_context --feeds free --version-dir latest --loop-sec 60` (`sidecar/process_supervisor.py:588-601`) | news and macro feeds, scorer, MacroPulse, TQM, MiroFish predictor, source-coverage census | 60 s | JSON files under `P5/` that the heartbeat re-reads every 8 heartbeats |
| **Scheduled support-agent jobs** (`sidecar/support_agent_supervisor.py`, an asyncio scheduler inside the bot; 21 jobs per S177) | validators (PSY2, PM fusion), readiness efficacy, Audit+, miners, ML review… | 10 min to 6 h | report files only, plus the psych2/PM fusion caches (now retired) |

**PROVEN correction to `01_…` §2 and `05_…` §1.1 ("~20 managed advisor processes"):** `build_children` (`process_supervisor.py:581-624`) defines exactly **two** managed child processes: `p5_context` and `dashboard`. The respawn, give-up and `MANAGED_SIDECAR_HEALTH` census apply to those two. The other advisors were functions inside the heartbeat. INFERRED consequence: a crashing in-process advisor could not be "given up" on. It failed inside its own `try/except` and logged `*_ERR` at INFO (`phase_d_tick.py:192, 230, 280`). The only staleness protection was each consumer's own max-age check.

**Freshness budgets (PROVEN, `sidecar/exit_orchestrator/context.py:30-41`, mirroring the live consumers):**

| Cache | Max age |
|---|---|
| PSYCH / PSYCH regime | 90 s |
| OU | 180 s |
| Hawkes | 210 s |
| MacroPulse | 600 s |
| MiroFish | 900 s |
| P5 | 900 s |
| TQM verdict | 1,800 s |
| OXF weights | 86,400 s |
| MTF bias | 300 s (`config.py` `psych_veto_mtf_exempt_max_age_s`) |

The shared timestamp rule is `sidecar/cache_freshness.py`: an unknown, non-finite or future timestamp confers no authority. **Already ported** as `velocity_resources.data.freshness` (22 tests).

---

## 2. Live state of every advisor on V9.57 (2026-10-10)

PROVEN from `P5/runtime_applied_config.json` (296 boolean knobs, the startup receipt) unless marked.

| Advisor | Live role on V9.57 | Knob(s) and value |
|---|---|---|
| PSYCH protective veto (+ sticky lockout) | **ON**: blocks entries in place_entry | `psych_protective_veto_enable=True`, `_sticky_enable=True` |
| PSYCH direction tilt in the EV brain | off | `ev_brain_psych_tilt_w=0.0` (`config.py:2907`) |
| OU orchestrator penalty | **ON** (−0.10 to every candidate when OU says mean-reverting) | `ou_orch_penalty_enable=True`; path live because `quality_advisory_mode_enable=True` (`engine.py:1094`) |
| Hawkes orchestrator penalty | **ON** (−0.30 against the herd direction) | `hawkes_orch_penalty_enable=True` |
| PS4c SIDECAR_EXIT (PSYCH/Hawkes underwater cut) | **ON** | `ps4c_sidecar_exit_enable=True`, both signal sub-knobs True |
| PS6 change-point regime | shadow log only; entry exemption off | `ps6_regime_shadow_enable=True`, `ps6_entry_regime_enable=False` |
| MTF compass | **ON** as a p_win tilt (weight 0.06) and as a ride and side input | `ev_brain_mtf_expert_enable=True`, `ev_brain_mtf_tilt_w=0.06` (`config.py:2975`) |
| MacroPulse | cached; read by ORCH mode votes and the PM assist (`orch_v2.py:370`, `strategy.py:5815`) | `macro_pulse_cache_enable=True` |
| TQM regime penalty | off | `tqm_verdict_orch_penalty_enable=False` |
| MiroFish | **retired** (V9.49, S188) | `mirofish_enable=False` |
| PM fusion tilt | retired (V9.39, S177) | `pm_fusion_cache_enable=False`, `ev_brain_pm_fusion_tilt_enable=False` |
| PM uncertainty assist | knob ON. INFERRED inert: it needs a MiroFish lean (`config.py:2365`) and MiroFish is off | `pm_uncertainty_assist_enable=True` |
| OXF operator dial | engineering key ON (via `P5/knob_overrides.json`). Dashboard `live_enabled=false`; weights saved 2026-06-17. INFERRED zero influence | `oxf_orch_influence_enable=True` |
| Kelly sizing | shadow rows only | `ps7_kelly_consumer_enable=True`, `ps7_kelly_sizing_enable=False` |
| Exit orchestrator seam | ON, byte-equivalent delegate | `exit_orchestrator_enable=True` (`engine.py:611`) |
| Trade readiness | ON, report only | `trade_readiness_enable=True` |

---

## 3. The census: every sidecar, its verdict, and its equity swing-trading analog

The last two columns answer the operator's question: **what, if anything, the Velocity Orchestrator should use instead on daily bars, and the bar it must pass first.** The VH-cards are defined in `11_…` §10. "Log only" means: compute it, show it on the dashboard and store it in the decision ledger, but give it no decision weight.

| # | V1 sidecar | V1 measured verdict (source) | Velocity disposition | Equity swing analog the Orchestrator uses instead | Evidence bar before any decision weight |
|---|---|---|---|---|---|
| A2 | **PSYCH** 8-label crowd classifier (1 m bars) | direction: noise (S171); veto: refusals avoided losers but halves flipped (S40) | **REMOVE** the classifier and its thresholds | **Market condition**: index trend (SPY above or below its 200-day), realized-vol percentile, breadth (% of stocks above their 200-day; log only). **Per stock**: an extension read (distance from the 20/50-day average in ATR units, daily RSI) used only as a "do not chase" or pullback-zone input | VH-04 for market filters: lower drawdown/CVaR with non-inferior return, regime-episode clustering. VH-03 for per-stock extension: beats "buy at next open" net of cost, unfilled orders included |
| A3 | **PSY2** behavioral index (funding, long/short ratio, Fear & Greed) | INVERTED (n=166, 60 m) / INSUFFICIENT (S177) | REMOVE | Equity sentiment composite (AAII bull–bear, put/call, VIX term structure, fund flows): **log only** | Extreme-episode n is tiny. INFERRED: it will probably never reach 95% on its own; keep it as dashboard context unless a pre-registered VH-04 variant passes |
| A4 | **OU** mean-reversion estimator (AR(1) on 60 × 1 m) | lone direction worst of the advisors (OXR2 ≈ −0.04); penalty promoted on 28/33 rows, never forward-graded (UNVERIFIED) | REMOVE the live penalty | **Diagnostic only**: half-life of a stock's daily residual against its industry ETF (≥ 250 daily bars, with a confidence interval) to describe pullback behaviour | Only as an input to a VH-03 pullback rule that beats next-open entry, both halves, week-clustered |
| A5 | **Hawkes** herding detector (1 m volume bins) | direction: noise (S171); best use was the exit trigger `hawkes_against` (+5.26 bps eligible Δ, PS4c) | REMOVE | **Probably nothing.** At most, an event-shock flag (daily volume ≥ 3× its 50-day average, or a gap ≥ 2 ATR) passed to the **risk engine** as event risk | VH-09-style: lower gap-loss/CVaR with non-inferior mean; otherwise drop it |
| A6 | **PS6** BOCPD change-point regime | detection 5/15 vs z-score 4/15 moves; as an entry loosener 0% precision, 100% adverse false positives (ML08-b) | REMOVE (shadow log) | A change-point detector on index returns/volatility, **only as a challenger** to the simple trend + vol-percentile filter | Must beat the simple VH-04 filter on drawdown with non-inferior return; otherwise drop it |
| A7 | **MTF compass** (15 m + 1 h ADX/DI) | the only positive advisor in OXR2; later noise at 15 m (n=79), INVERTED on its own gate subset at 60/120 m; successor S180 daily 28-day trend **PASS** | REPLACE (concept kept) | **Daily/weekly trend alignment**: price above its 50/200-day average, weekly close above its 10/40-week average, 12-1 month momentum. This is the **VH-01 trend-state permission** | VH-01: pre-registered, 20–30 years of survivorship-free history, deflated Sharpe/PBO, both halves, beats always-hold on drawdown with non-inferior return |
| A8 | **P5 news/macro + MacroPulse** | aligned −20.6 vs opposed +10.6 bps (n=42), Brier −0.039; noise at all horizons (S171); S183 all fail, one "watch" (+29.1 bps, CI −19.3…92.6) | REMOVE the feeds and scorer; KEEP the calendar idea and the feed-health census | (a) a **point-in-time earnings calendar** (BMO/AMC) → earnings policy; (b) a **macro-event calendar** (FOMC, CPI, NFP) → event-risk policy (for example, no new entries on event day); (c) news sentiment → **do not build** (decayed in the literature, `11_…` §3; noise in V1) | VH-09: CVaR improvement with non-inferior mean, clustered by week and quarter; calendars must be point-in-time with known-at stamps |
| A9 | **TQM** trade-quality modifier | verdict spread shrank from +20.9 bps (n=76, May) to +5.2 (n=106, Oct); never live | REMOVE | **Regime-conditional performance report**: strategy net per market-condition bucket, diagnostic only | Any automatic penalty must pass VH-04 with an interval, not a spread threshold |
| A10 | **MiroFish** probabilistic forecaster | Brier skill vs climatology −0.108 (15 m, significantly worse), no direction information, frozen at base rate (S187) | **REMOVE (nothing)** | **Nothing.** Keep only the *control*: any probability forecast must beat a causal base rate (climatology) | Brier skill > 0 against a causal climatology with a week-clustered interval, before it is even displayed as a forecast |
| A11 | **PM fusion** (PSYCH + MiroFish + macro pool) + PM assist | INVERTED: n=133, hit 48%, −9.3 bps, both halves negative (Sept 27) | **REMOVE (nothing)** | **Nothing.** If signals are ever combined, use the S10 challenger (`resources/velocity_resources/stats/signal_combination.py`) with weights derived from measured skill, gated by `resources/velocity_resources/ml/walk_forward_gate.py` | Net of cost, combined signal beats its best single input out of sample |
| A12 | **OXF** operator X-factor dial | no measured live effect found (shadow influence ≈ +0.010 with applied=0; current JSON `live_enabled=false`; UNVERIFIED whether it was ever armed after V8.17.1); its rollback knob was bypassed for 6 weeks (S43) | REMOVE as built; KEEP the three-key gate pattern | The operator's research **is** SI2601. The Orchestrator records agreement or disagreement with SI2601 levels (PRODUCT rule 2); any manual override uses a three-key gate, a dead-man expiry and a bot-truth display, with **zero default influence** | VH-05/VH-06 must show SI2601 adds value before any SI2601-derived tilt |
| A13 | **Kelly** sizing (PS7) | pooled K_raw −0.89 (n=291); shadow only | DEFER | Equal weight, then inverse volatility (VH-10); fractional Kelly only after an edge is proven | Edge proven (VH-01/02), then VH-10; intervals on W and R; multiplier capped |
| A14 | **Exit orchestrator** (PS4a/b) + **PS4c SIDECAR_EXIT** | seam: byte-equivalent; SIDECAR_EXIT saved +105 bps/trade against hold-to-stop (S186; weak control) | KEEP the seam pattern; RESEARCH the cut | The **position manager**: capital-protection exits deterministic and above any scored exit; an ExitContext with per-input freshness; a "never-green" time cut (VH-12) or thesis-invalidation exit | VH-02/VH-12: beat hold-to-horizon **and** a matched random-time cut, not just hold-to-stop |
| A15 | **Timing advisor** (ML) | full features inverted; geometry-only top decile still −19.3; retired (ML39) | REMOVE | Nothing. Keep the pattern: training and serving import **one** feature function | `resources/velocity_resources/ml/walk_forward_gate.py` PASS plus a forward shadow bar |
| A16 | **Trade readiness** funnel | uncalibrated; validated circularly at first; blind while flat (S177) | REWRITE as a display | Per-candidate **"distance to buy"** funnel: eligible → market permission → in buy zone → risk approved → order. Labelled as an uncalibrated display | Dashboard only. Validated against shadow decisions without sampling post-entry rows |
| A17 | `cache_freshness` | the rule held | **PORTED** (`resources/velocity_resources/data/freshness.py`) | the same, applied to bars, SI2601 runs, earnings calendars and broker snapshots | already tested (22) |
| A18 | `knob_evidence` (startup knob receipt) | worked; ended "saved ON but the running bot loaded OFF" confusion | PORT (S) | a **startup config receipt**: what the running process actually loaded, hash-bound to the release and PID | tests on receipt binding |
| A19 | `fee_defaults` | fee truth drifted 40 → 30 → 20 → 16 bps | REWRITE | an IBKR **cost model from commission reports**: decision cost and realized cost kept separate, reconciled monthly | a monthly check against broker statements |
| A20 | `release_authority_evidence` | reports stopped calling a quarantined bot "quiet" | KEEP the pattern | a decision-ledger taxonomy: **NOT_PERMITTED** (kill switch, risk halt, quarantine, market closed) ≠ **NO_TRADE** (a decision) | — |
| A21 | `process_supervisor` | 50/50 V1 tests; the give-up was invisible until V8.30 | **PORTED** (`resources/velocity_resources/ops/process_supervisor.py`) | supervise IB Gateway, data feeds and the dashboard; give-up at ERROR | already tested (20) |
| A22 | `support_agent_supervisor` | most jobs measured themselves (`08_…`) | REMOVE | event-driven jobs (weekly SI2601 run, closed trade), one weekly report | `08_…` §8 rules |

---

## 4. Part A, sidecar by sidecar

Each entry gives: purpose · method · inputs · outputs and cadence · consumers and knobs · measured verdict · failure stories · Velocity note. The disposition and analog are in §3 and are not repeated.

### A1. `sidecar/phase_d_tick.py`: the heartbeat coordinator (1,013 lines)

- **Purpose (PROVEN, `phase_d_tick.py:1-15`):** one entry point, `run_phase_d_heartbeat(LOG, st, s, MKT)` (`:107`), called every heartbeat inside an outer `try/except`. Each advisor sits in its own `try/except` and runs on its own modulo cadence (`_should_run`, `:39`).
- **It never writes `state.json`, places orders or calls execution.** It writes ephemeral `BotState` caches, and two files: `P5/trade_readiness_latest.json` (atomic tmp + replace, `:927-930`) and a version-local `PRL/<ver>/trade_readiness_log.csv` (append-on-change, `:932-1003`).
- **Also hosts:** the hardened PM self-gate `pm_fusion_skill_ok` (`:65-98`, pure function; SKILL at 60 m **and** n ≥ 60 independent events **and** the corroborated subset).
- **Cost (PROVEN, vault `Sidecars/phase-d.md`):** p95 about 0.5 ms (PSYCH) and 0.1 ms (OU/Hawkes). Log volume was the real cost. On V9.53, about 60% of log rows were advisory or shadow output, against about 1% order and fill events (PROVEN, `05_…` §8.3; `PS6_REGIME` 350 rows in 1.5 h, more than the heartbeat rows).
- **Failure stories:**
  1. **Defect → MIROFISH_CACHE_STALE (PROVEN, `:446-456`):** a cache read could fail silently, so a failure timestamp was added for a one-shot stale alarm (PM-S11 defect #4).
  2. **Producer-timestamp ambiguity (PROVEN, `:49-63`):** some producers emitted only an ISO string, so `_parse_iso_to_epoch` was added. Freshness must use the **producer's** time, not the reader's.
- **Velocity (PROPOSED):** keep the shape (an advisory layer that cannot raise into the decision loop; caches carry producer timestamps; consumers gate on freshness). Do **not** keep the volume. Log an advisory row only when it changes, and never more often than the decision cadence (daily).

### A2. PSYCH: `sidecar/market_psychology/` classifier + features + crowd regime

- **Purpose:** label the last few one-minute bars with one of 8 crowd behaviours, then collapse that to a 3-state risk tier.
  - Labels: EXPANSION, PANIC, EXHAUSTION, SQUEEZE, CHASE, TRAP, ACCEPTANCE, REJECTION.
  - Tiers: RISK_ON / RISK_NEUTRAL / RISK_OFF, with a direction and an intensity (`regime.py:1-38`, `derive_regime` `:232`).
- **Method (PROVEN, `classifier.py`):**
  - Pure-Python Decimal features from 1 m OHLCV (`features.py:160-189`): 3-bar return, ATR ratio, Bollinger-width ratio, range expansion, wick asymmetry, follow-through, volume ratio and trend, distance from session VWAP and EMA20, Wilder RSI.
  - Each label is a rule with 3 sub-conditions; a label is a candidate at ≥ 2 hits.
  - Confidence = 0.30 + 0.65 × hits/3 (`_score`, `:90`).
  - The highest hit-ratio wins. **Ties go to warning labels** (`_tiebreak_priority`, `:257`).
  - Thresholds live in one auditable block (`TH`, `:56-79`).
- **Inputs:** `MKT.highs_1m/lows_1m/closes_1m/vols_1m`, price.
- **Outputs and cadence:** `PSYCH` and `PSYCH_REGIME` log rows and the `st._psych_last` / `_psych_regime` caches every 2 heartbeats (≈30 s; `config.py:2519-2520`). Freshness budget 90 s.
- **Consumers and knobs:**
  - protective veto in `execution.place_entry` (`execution.py:3244`; `psych_protective_veto_enable`, `config.py:2543`): blocks longs on CHASE/EXHAUSTION/PANIC/TRAP and shorts on ACCEPTANCE at conf ≥ 0.70 (CHASE ≥ 0.85, `:2557`);
  - sticky same-side lockout of 120 s (`:2587-2590`);
  - ORCH mode votes (`orch_v2.py:342`);
  - PS4c exit (A14);
  - thesis persistence.
- **Measured verdict:**
  - **Direction (PROVEN, S171):** PSYCH VWAP and 3-bar inputs were noise at 15 m, 60 m and 4 h (Bonferroni family). OXR2: `pr_dir_match` −0.0079 and `psych_conf` −0.0026 (vault `Research/math-formula-audits.md`).
  - **Veto (PROVEN, `config.py:2602-2608`):** a 62-rejection replay disproved a blanket trend exemption. A large-tape study of 78 de-duplicated mid-band veto events gave median forward −4.5 / −10.6 / −8.2 bps at 30/60/120 m, **with sign-flipping halves**.
  - INFERRED honest reading: "loosening the veto is not supported", not "the veto earns". The magnitudes are below the 16–30 bps cost, and the halves disagree.
  - **CHASE over-blocking (PROVEN, `config.py:2549-2556`):** CHASE + stand-down was 8/15 missed-alpha, so the CHASE confidence floor was raised to 0.85.
- **Failure stories (all PROVEN, `classifier.py`):**
  1. **Thresholds borrowed from another asset class never fired.** The original thresholds came from equity indices and volatile alts (panic 50 bps, chase 150 bps from VWAP). PANIC and CHASE fired **0 of 291** times on ETH, and were recalibrated to the ETH p85–p90 band (`:44-55`).
  2. **Dead code:** the TRAP rule compared a binary {−1, 0, +1} feature to `< 0.3`, so it could never fire (`:163-170`).
  3. **EXPANSION inflated on reversal candles** until a direction-agreement guard was added (`:200-207`).
  4. **A warning muted by name order:** EXPANSION and CHASE both scored 3/3 and CHASE lost alphabetically, so the tie-break was added (`:247-256`).
  5. **Flicker (PROVEN, `config.py:2559-2586`):** the veto blocked a short. Single-bar regime flicker cleared it. The same short entered **one second before** the regime flipped back against it and lost −28.85 bps. The sticky lockout was the fix.
  6. **Weight inverted against skill:** PSYCH carried the **largest** EV tilt (0.08) despite negative skill, until it was zeroed on 2026-06-19 (`math-formula-audits.md`; now `config.py:2907`).
- **Velocity note (INFERRED):** lesson 1 runs both ways. ETH-calibrated thresholds must never be applied to stocks. Any daily "extension" rule is calibrated on equity history inside the trial budget (`11_…` §9).

### A3. PSY2 behavioral sentiment: `market_psychology/positioning.py`, `attention.py`, `behavioral_index.py`, `behavioral_skill_validator.py`

- **Purpose:** read what the crowd has **bet** and **says**, rather than price shapes (`positioning.py:1-20`, `attention.py:1-14`).
- **Method:**
  - BSI = equal-weight mean of rolling z-scores of signed proxies: funding rate, retail long/short − 1, (Fear & Greed − 50)/50.
  - Magnitude, corroboration count and uncertainty.
  - Regimes EUPHORIA / GREED / NEUTRAL / FEAR / CAPITULATION. A contrarian direction is emitted **only at corroborated extremes** (Baker–Wurgler standardization; `behavioral_index.py:1-36`).
- **Inputs:** free keyless futures endpoints, alternative.me, optional pytrends.
- **Outputs and cadence:** `P5/psych2_*_latest.json` from support-agent jobs every 10 min; validator every 6 h.
- **Consumers:** PM fusion only (A11). No live consumer was ever wired.
- **Measured verdict (PROVEN, `PRL/REPORTS/latest_psych2_skill.md`, 2026-09-27; 1,112 BSI rows):**
  - continuous contrarian: **INVERTED** at 60 m (n=166, hit 53%, mean −3.9 bps) and 240 m (n=45, −12.0);
  - extremity contrarian: **n=0** at every horizon (the actionable shape never occurred).
  - Jobs retired in V9.39 (S177, RNA-S22).
- **Failure stories:**
  - **PROVEN (`Research/wiring-audit-s177.md` §3):** the meeting graded these jobs KEEP (100% success), while their own validators said INVERTED. **Health is not usefulness.**
  - **PROVEN (`PM/pm-fusion.md`):** the attention pillar was single-sourced, because pytrends was dead.
- **Velocity note (INFERRED):** the academic sentiment index is monthly and cross-sectional. An "act only at extremes" rule produces almost no independent events in a 20-year daily sample. Expect "log only" forever unless VH-04 can be powered.

### A4. OU estimator: `sidecar/ou_estimator/estimator.py` (224 lines)

- **Purpose:** detect short-term mean reversion (chop) so that candidates are penalized in it.
- **Method (PROVEN, `estimator.py:1-33, 91-215`):**
  - OLS AR(1) on the last 60 one-minute log closes: X(t) = a + b·X(t−1) + ε.
  - If 0 < b < 1: θ = −ln b / dt, μ = a/(1−b), half-life = ln 2/θ.
  - Mean-reverting only if R² ≥ 0.02, the half-life is ≤ 25% of the window (`:204`) and b ≤ 0.92, which rejects near-unit-root trends (`:206`).
- **Outputs and cadence:** `OU_EST` row and `st._ou_last` every 8 heartbeats (≈2 min); freshness 180 s.
- **Consumer and knob:** `strategy.apply_quality_advisory_to_intents` (`strategy.py:6376`) subtracts **0.10 from every candidate**, side-agnostic, when OU is fresh, mr=1, R² ≥ 0.30 and the half-life is ≤ 1,200 s (`config.py:2614-2629`). **Live on V9.57.**
- **Measured verdict:**
  - promotion evidence was "OU mr=1 + stand-down 28/33 GOOD_BLOCK" from a 154-row brain-bus sample (PROVEN, `config.py:2614-2618`);
  - as a lone entry-direction feature it was the **worst** advisor, about −0.04 (PROVEN, `Research/oxr2-advisor-scoreboard.md`);
  - it varied normally (238 distinct values, S171).
  - **No forward grade of the live penalty was found** (UNVERIFIED; it was not in S171's worker-refusal grading).
- **Failure story (INFERRED):** promotion on one era's 33 labelled rows, graded against "stand-down" labels rather than priced outcomes, with no forward re-measurement in four months.
- **Velocity note (INFERRED):**
  - AR(1) on 60 points has a known small-sample downward bias in b (Kendall bias) and weak unit-root power.
  - Any daily half-life needs ≥ 250 bars and an interval, and is a diagnostic only.

### A5. Hawkes herding detector: `sidecar/hawkes_detector/detector.py` (383 lines)

- **Purpose:** detect self-exciting bursts ("herding") and their direction.
- **Method (PROVEN, `detector.py:1-40, 167-320`):**
  - method of moments on 30 one-minute **volume** bins as an event-count proxy: VMR = Var/Mean, branching n ≈ 1 − 1/√VMR (`:246`), decay β ≈ −ln ρ₁ / bin from the lag-1 autocorrelation;
  - herding = n ≥ 0.5 **and** ρ₁ ≥ 0.30 (`:291-293`);
  - direction from volume signed by each bar's price change (`phase_d_tick.py:244-256`).
- **Outputs and cadence:** `HAWKES_EST` row and `st._hawkes_last` every 12 heartbeats (≈3 min); freshness 210 s.
- **Consumers and knobs:**
  - orchestrator penalty of 0.30 against the herd direction (`strategy.py:6404-6414`; `config.py:2526-2534`), **live**;
  - PS4c `hawkes_against` exit (A14).
- **Measured verdict:**
  - direction: noise at all horizons (PROVEN, S171); OXR2 ≈ 0;
  - exit trigger: +5.26 bps eligible Δ in the PS4c-1 cross-session replay, 243 episodes / 81 sessions (PROVEN, `Orch Files/ps4c-sidecar-exit.md`);
  - the live penalty was promoted on **two anecdotes** (May 10, 13:18 and 15:29; PROVEN, `config.py:2526-2530`), and no forward grade was found (UNVERIFIED).
- **Failure story (INFERRED):** volume is a sum of trade sizes, not an event count. The Fano-factor identity VMR ≈ 1/(1−n)² holds for counts, so with marked volume the "branching ratio" mixes size dispersion with excitation.
- **Velocity note:** see §3, row A5 (probably nothing).

### A6. PS6 change-point regime: `sidecar/regime_detect/bocpd.py` (247 lines)

- **Purpose:** a faster trend/chop read than V1's laggy z-score regime (`bocpd.py:1-15`).
- **Method (PROVEN):**
  - Adams–MacKay 2007 online run-length posterior, Normal-Gamma conjugate (Student-t predictive), constant hazard = 1/expected run (`:71-98`);
  - `RegimeDetector` (`:161`) fuses BOCPD on returns with ADX ≥ 28 and DI gap ≥ 10 (`config.py:1748-1751`);
  - an adaptive gate at the 75th percentile over 500 samples.
- **Outputs and cadence:** `PS6_REGIME` every heartbeat; `st._ps6_regime`.
- **Consumers:** the entry exemption (`ps6_entry_regime_enable`) and floor relief are **OFF**; the log is shadow only.
- **Measured verdict (PROVEN, `Orch Files/ps6-regime-detector.md`):**
  - returns-only BOCPD tied the z-score;
  - the multivariate version caught 5/15 moves vs 4/15, with comparable lag (23.6 vs 21.2 bars);
  - **as an entry loosener: precision 0%, adverse false positives 100%** (Codex ML08-b), so it was switched OFF in V7.14.7 (`config.py:1765-1774`).
- **Failure story:** a detector that "catches more moves" was used to **loosen** entries, at a time when entries were already too loose (15% win, CHOP 0% win, n=18; PROVEN, `config.py:1767-1771`).

### A7. MTF compass: `sidecar/multi_timeframe/collector.py` (+ `mtf_forward_skill.py`, `impulse_ride_signal.py`, `chase_exhaustion_signal.py`)

- **Purpose:** a higher-timeframe directional bias (1 h anchor, 15 m contradiction filter) as context for one-minute entries (`collector.py:1-30`).
- **Method (PROVEN, `_frame_read` `:107-159`, `compute_mtf_bias` `:161`):**
  - per frame, Wilder ADX/DI over 14; direction when ADX ≥ 20 and |DI gap| ≥ 5;
  - intensity = 0.6·clip((ADX−20)/(40−20)) + 0.4·clip(|gap|/10);
  - combined: 1 h leads, 15 m must not contradict (opposite frames give 0); agreement × 1.15; a 15-m-only read at 0.5×.
- **Inputs:** 15 m and 1 h candles fetched on a slow cadence (`MTF_CANDLES_REFRESH_FAIL` keeps the prior cache).
- **Outputs and cadence:** `MTF_BIAS` / `MTF30` rows every 4 heartbeats; `st._mtf_bias_last`; freshness 300 s.
- **Consumers and knobs:**
  - ORCH V2 p_win tilt `mtf_expert_tilt` (`orch_v2.py:908-941`, weight 0.06, regime-adaptive ×1.5 TREND … ×0.4 CHOP, capped by the shared expert cap 0.15);
  - mode votes (`orch_v2.py:312, 1361`);
  - side injection;
  - the PSYCH and MiroFish veto exemptions for aligned rides.
- **Measured verdict:**
  1. **OXR2 (PROVEN, `Research/oxr2-advisor-scoreboard.md`):** the only advisor with positive out-of-sample entry skill (`mtf_1h_adx` ≈ +0.037, `mtf_intensity` ≈ +0.025). The June math audit quotes `mtf_intensity` **+0.102**. UNVERIFIED which metric each figure used.
  2. **`latest_mtf_forward_skill.md` (PROVEN, 2026-06-27; 19,571 MTF rows, V8.5.1–V8.14):**
     - the gate subset "fresh+agree" was **INVERTED** at 60 m (hit 48%, −2.2 bps) and 120 m (44%, −4.6 bps);
     - the "1 h-led, no agreement" subset read SKILL (+9.1 / +27.2 bps).
     - INFERRED: these are one-minute rows with 60–120 m horizons, so the overlapping rows overstate n heavily.
  3. **Archived RNA (PROVEN, `_archive/rna-register-2026-09-27.md:104`):** noise at 15 m (n=79), underpowered at 60 m.
  4. **Successor (PROVEN, `Research/s180-structural-alternatives.md`):**
     - the daily 28-day trend rule (long/flat) passed on ETH 2017–2026 and on BTC;
     - as a side filter, with-trend −7.9 vs counter-trend −53.9 bps, both halves (875 episodes, two trend regimes only), shipped as V9.48 (refusal only).
- **Failure story (INFERRED from 2):** the compass was "right on average" and wrong on exactly the subset the bot acted on. **Grade an input on the subset the decision uses, not on all rows.**

### A8. P5 news/macro + MacroPulse: `sidecar/macro_news/` (19 files)

- **Purpose:** external context ("is the macro/news backdrop risk-on or risk-off?"). It was always advisory (vault `PM/macro-pulse.md`).
- **Feeds (PROVEN, headers of each `*_feed.py`):**
  - keyless: alternative.me Fear & Greed (daily); GDELT DOC 2.0 headlines; crypto RSS (drops items without a pubDate, with a novelty penalty for syndicated repeats); a **hand-maintained** blackout calendar (`blackout_calendar.json`: 133 FOMC/CPI/NFP/ECB/BoE/… events; it ends **2026-12-30**; last updated 2026-04-25);
  - keyed: FRED (DGS2, DGS10, DFF), Trading Economics calendar, Alpha Vantage NEWS_SENTIMENT, CoinGlass derivatives and ETF flows.
  - The managed child runs `--feeds free` (`process_supervisor.py:588-601`).
- **Method (PROVEN, `scorer.py:1-15`, `scoring_config.py:26-131`):**
  - items are scored for severity, relevance, direction and novelty;
  - bucket biases macro 0.30 / crypto 0.40 / news 0.30, sigmoid k=2;
  - Kish effective sample size with shrinkage (floor 1.5), entropy across buckets.
  - **MacroPulse** state = RISK_ON / NEUTRAL / RISK_OFF only with ≥ 2 healthy feeds, |bias| ≥ 0.04, confidence ≥ 0.40 and n_eff ≥ 2.0; vol_risk ≥ 0.50 forces RISK_OFF.
  - `source_coverage.py` keeps a 24 h feed-health census.
- **Outputs and cadence:** `P5/macro_pulse_latest.json`, `source_coverage_latest.json`, `P5/archive/<ver>/macro_news_*` every 60 s; the heartbeat caches them every 8 heartbeats; freshness 600 s (MacroPulse) and 900 s (P5).
- **Consumers:** ORCH mode votes (`orch_v2.py:370`), the PM assist (`strategy.py:5815`), the TQM penalty (`:5636`, OFF), OXF axes. S188 correction (PROVEN, `Research/s187-mirofish-review.md`): the blackout and vol-risk overrides gate only the PM assist, **not entries**.
- **Measured verdict (PROVEN):**
  - Gate-2 rollup, n=42: P5-aligned trades −20.6 bps vs opposed +10.6, Brier skill −0.039 (`PM/macro-pulse.md`);
  - S171: P5 bias noise at all horizons;
  - S183: combined bias +8.3 (CI −45.3…64.3) fail; "confirmed news direction" +29.1 bps (CI −19.3…92.6), positive in both halves but the interval spans 0 → **watch**, re-test at ≥ 40 days.
- **Live health (PROVEN, mirror 2026-10-10 08:06Z, 24 h window, 1,441 snapshots):**
  - MacroPulse `MACRO_NEUTRAL` ("low_bias");
  - coverage **DEGRADED**: 2 healthy feeds (Fear & Greed, RSS);
  - **GDELT RATE_LIMITED in 1,114 of 1,441 snapshots, 1.2% success**;
  - the blackout calendar EMPTY in all 1,441 (no event inside its −6 h/+24 h window, so INFERRED correct, not a fault).
- **Failure stories:**
  1. **The vol-shock freeze (PROVEN, `Memory/vol-shock-freeze.md`):** Fear & Greed at Extreme Fear (a **daily** value) entered the **transient** shock accumulator as severity 0.84 × confidence 0.70 = **0.588**, above the 0.50 veto threshold. MiroFish's vol-shock veto then blocked **100% of entries → 0 trades in about 20 h** (V8.6.1.1), and also forced a false `MACRO_RISK_OFF`. The fix was a `vol_shock_eligible` field (`models.py:64`, `alternative_me_feed.py:77`).
  2. **GDELT returned 94% errors** because it rejects quoted tokens of ≤ 3 characters ("ETH") with HTTP 200 and a non-JSON body (PROVEN, `PM/macro-pulse.md`).
  3. **Lookahead risk:** RSS items without a pubDate used to default to now() (PROVEN, `rss_news_feed.py:5-9`).
  4. **Sign errors:** Fear & Greed had to be inverted to a contrarian convention (PROVEN, `PM/macro-pulse.md`).
  5. INFERRED: the hand-maintained calendar will silently go empty on 2027-01-01. **Calendars must come from a vendor and carry a coverage-expiry alarm.**
- **Velocity note (PROPOSED):** port the **source-coverage census** idea (per-feed success rate, age, staleness flag) for every data vendor. Do not port the feeds.

### A9. TQM, trade-quality modifier: `sidecar/macro_news/trade_quality_modifier.py` (797 lines)

- **Purpose:** turn P5 context into a **conditional quality** read ("trades opened in macro RISK_ON close worse") rather than a direction (vault `PM/tqm.md`).
- **Method (PROVEN):**
  - joins a cross-version P5 × ledger CSV (`p5_ledger_join`) and computes aligned-vs-opposed spreads, Phase D and P5 sub-buckets (`compute_modifier` `:491`);
  - state ladder: INSUFFICIENT n < 15 / AMBIGUOUS |spread| < 5 / PROTECTIVE_ONLY ≥ +5 / ACTIONABLE ≥ +10 and n ≥ 50 / CONTRARIAN ≤ −5;
  - v3 verdict AVOID_RISK_ON / AVOID_RISK_OFF.
- **Outputs and cadence:** `P5/trade_quality_modifier_latest.json`, refreshed about every 12 h; freshness 1,800 s.
- **Consumer:** a −0.08 penalty when MacroPulse matches the verdict, n ≥ 30 and |spread| ≥ 10 (`strategy.py:5634`; `config.py:2672-2697`). **Never enabled.**
- **Measured verdict (PROVEN):**
  - May: AVOID_RISK_ON, n=76, spread +20.9 bps (`config.py:2689`);
  - 2026-10-10: same verdict, **n=106, spread +5.2 bps**, state AMBIGUOUS, gate3 not met (mirror `P5/trade_quality_modifier_latest.json`).
  - INFERRED: the effect shrank by three quarters as n grew. Even with the knob on, it would no longer fire (below the 10 bps minimum spread).
- **Failure story:** a stale `_ALL.csv` froze TQM silently until a self-heal was added (PROVEN, `PM/tqm.md`, V7.7.9 PM-S2A).

### A10. MiroFish probabilistic forecaster: `sidecar/mirofish/` (predictor 1,279 lines, offline replay 943, cell trainer 586)

- **Purpose:** P(LONG / SHORT / NO_EDGE) at 15/60/180 m plus a vol-shock probability (vault `PM/mirofish.md`).
- **Method (PROVEN, `predictor.py:14-16, 560-680`):**
  - start from empirical **base rates** per horizon with a ±8 bps dead-band (`calibration/base_rates.json`; for example, h60 long 0.472 / short 0.381 / no-edge 0.147, evidence n 2,914, updated 2026-09-24);
  - shift by the P5 and Phase D layers: v2 = sigmoid → √|2s−1| × confidence × min(n_eff/3, 1); v3 = bounded linear; v3.5 = cell-conditional shifts;
  - entropy and n_eff hard gates;
  - `p_vol_shock` = max(p_macro_event_vol, p_news_shock, p_crowding_reversal).
- **Outputs and cadence:** `P5/archive/<ver>/mirofish_context.json` + history every P5 loop (60 s); cached every 8 heartbeats; freshness 900 s.
- **Consumers (before retirement):** vol-shock protective veto, directional veto (off since June), EV tilt (0.06 → 0), mode vote (needed a gap ≥ 0.08), PM assist, thesis and TIME persistence, doubt score.
- **Measured verdict (PROVEN, `Research/s187-mirofish-review.md`, pre-registered `be53985d`; 20,899 forecasts thinned to one per 15 min):**
  - Brier skill vs a causal 7-day climatology: **−0.108** at 15 m (interval −0.136…−0.020, significantly worse), −0.011 at 60 m, −0.033 at 180 m;
  - sign hit 50.3 / 51.9 / 51.0%;
  - live footprint: 0 vetoes, 0 of 10,668 mode decisions changed, 0 exit holds, 7 assist boosts.
  - **Retired in V9.49** (S188): `mirofish_enable=False`, `config.py:3455-3463`.
- **Failure stories (PROVEN):**
  1. The vol-shock freeze (A8 story 1).
  2. **Frozen at the base rate but reporting "alive":**
     - 420 of 420 V9.27 decision rows were HOLD with identical posteriors (S171);
     - September had about 10 distinct values over 3,448 decisions (S187);
     - the month it moved most (June, about 313 distinct tilts) was its **worst**.
  3. **Base rates frozen for 14 days** because the refresh hook did not exist (`config.py:3555-3562`).
  4. **Version-scoped output path:** restarting only the bot left the cache dark until the P5 process restarted (`Sidecars/managed-sidecars.md`).
  5. The mode-vote threshold was unreachable (gap ≤ 0.027 vs 0.08; `PM/pm-fusion.md`).
  6. The directional hard veto ran on a ~55%-hit signal (`config.py:3467-3482`).
- **Velocity lesson (PROPOSED):** a forecaster with no skill gives "base rate plus noise". The live system must show the **distinct-value count** of every input (V1 added `NEURAL_CONNECTED_WITH_INERT_INPUTS` after S171).

### A11. PM fusion + PM uncertainty assist: `sidecar/pm_fusion/outlook.py`, `skill_validator.py`; `strategy._pm_uncertainty_assist`

- **Purpose:** fuse psychology (BSI), MiroFish and macro into one 60-minute probabilistic nudge for ORCH V2 (vault `PM/pm-fusion.md`).
- **Method (PROVEN):**
  - confidence-weighted, agreement-sharpened opinion pool (`compute_outlook`, `outlook.py:293`);
  - base weights psych 0.40 / MiroFish 0.25 / macro 0.35;
  - at most 0.15 probability mass moved off the base rate; a pillar older than 1,800 s counts as absent (`config.py:3609-3617`).
- **Gate:** master knob **and** validator `skill_ok` (SKILL at 60 m, n ≥ 60, corroborated subset; `phase_d_tick.py:65-98`).
- **Validator bar (PROVEN, `latest_pm_fusion_skill.md` header):** SKILL needs n ≥ 20 independent events, mean ≥ +2 bps and hit ≥ 53%. **The bar has no cost term.**
- **Measured verdict (PROVEN):**
  - SKILL n=42 → NO_FORWARD_SKILL at n=53, and the armed tilt self-disabled (`PM/pm-self-gate.md`);
  - 2026-07-08, corroborated subset SKILL at n=72;
  - **2026-09-27 (1,111 rows): fusion nudge INVERTED** at 60 m (n=133, hit 48%, −9.3 bps; 240 m n=37, −29.2 bps); corroborated subset INVERTED (n=20).
  - Retired in V9.39.
- **PM assist (PROVEN, `config.py:2360-2374`):** a +0.20 boost to two SFOL/sell cells when the brain is near-uncertain and PM consensus agrees. S187 measured 7 boosts and 10 refusals. INFERRED inert since MiroFish was retired.
- **Failure stories (PROVEN, `Research/math-formula-audits.md`):**
  - **weights inverted against skill**: MiroFish (skill −0.069) had a 0.06 tilt, PSYCH (negative) 0.08, and the only positive input (MTF) tied for the smallest weight;
  - a thin SKILL that faded with more data (the self-gate saved it);
  - a promotion bar (+2 bps) set far below the cost of a trade (16–30 bps).

### A12. OXF, operator X-factor: `sidecar/operator_x_factor/calculator.py` (674 lines), `persistence.py`

- **Purpose:** let the operator weight Fundamental / Technical / Psychology axes into a bounded score adjustment (vault `Sidecars/operator-x-factor.md`).
- **Method (PROVEN, `calculator.py:1-28`):**
  - softmax(raw weights / τ) gives w_F, w_T, w_P;
  - each axis has a signed signal s and confidence c from the existing caches (per-axis freshness 90–1,800 s, `:41-58`); an axis below confidence 0.30 contributes 0;
  - I = clip(0.20 · Σ wᵢ·sᵢ·cᵢ, ±0.20), added to the orchestrator score (`compute_influence` `:571`).
- **Inputs:** `P5/operator_x_factor_latest.json` written by the dashboard tab; cached every 4 heartbeats; 24 h dead-man.
- **Consumer:** `strategy._oxf_live_wire_active` (`strategy.py:5898`): a **three-key AND** of the engineering knob, dashboard `master_enabled` and dashboard `live_enabled`.
- **Live (PROVEN, mirror):** knob ON through `P5/knob_overrides.json`; JSON `live_enabled=false`; weights saved 2026-06-17. INFERRED zero influence.
- **Failure stories (PROVEN):**
  1. **S43:** from 2026-05-18 to 2026-07-02 the dashboard's `master_enabled` **replaced** the engineering knob. The documented single-knob rollback "was fiction", the ACTIVE banner could lie, and the slider offered a 0.30 cap above the 0.20 hard cap.
  2. **2026-06-10 sign audit:** three side and sign defects, fixed behind the still-off live wire.
- **Velocity pattern (PROPOSED):** any human-adjustable live parameter needs:
  - code default OFF;
  - a three-key gate;
  - a bot-truth readout of what the **running** process loaded (`P5/runtime_applied_config.json` existed for exactly this);
  - a dead-man expiry;
  - a test named after the failure (`knob_off_blocks_fully_armed_dashboard`).

### A13. Kelly sizing (PS7): `sidecar/sizing/kelly.py` (583 lines)

- **Method (PROVEN, `kelly.py:1-45`):**
  - K_raw = W − (1−W)/R, quarter Kelly, multiplier = 1 + K_frac clipped to [0.25, 2.0];
  - per-cell n ≥ 15, global n ≥ 30, most recent 200 trades, ledger refreshed every 900 s;
  - `kelly_for_intent` is cell-first with a global fallback (`:529`); consumer `execution.py:3617`.
- **Verdict (PROVEN, `Orch Files/ps7-kelly-sizing.md`):**
  - global n=291, W ≈ 0.20, R ≈ 0.73, **K_raw −0.89** (multiplier about 0.78);
  - the only positive cell, SFOL/sell/TREND (n=21), had K_raw +0.06.
  - Sizing never enabled.
- **Velocity note (INFERRED):** Kelly with n=15 cells is noise-sizing. W and R need intervals; the per-cell n should be cluster-true.

### A14. Exit orchestrator (PS4a/PS4b) and the PS4c SIDECAR_EXIT

- **Seam (PROVEN, `sidecar/exit_orchestrator/policy.py:1-40`):** "one MDP, one policy": FLAT has the entry action set, IN_POSITION has hold/trim/close.
  - `decide_exit` (`:42`) delegates byte-for-byte to `strategy.exit_signal` (`strategy.py:7194`).
  - EMERGENCY / STOP / WRONG_SIDE and the hard gates stay **deterministic and above** any scored exit.
- **ExitContext (`context.py:30-114`):** a pure snapshot of position truth plus the 9 advisor caches, each wrapped in a `SidecarView` with a freshness verdict. Never consumed live beyond logging.
- **PS4c SIDECAR_EXIT (PROVEN, `config.py:1702-1736`; `_ps4c_eval_core` `strategy.py:7125`):**
  - cut an **underwater** position when the PSYCH regime flips to RISK_OFF against it, or a Hawkes herd burst points against it;
  - flipped live 2026-05-23 after 16 shadow would-fire events (one trade that would have been cut 2 minutes after entry lost −35.8 bps).
- **Verdict (PROVEN, S186 via `01_…` §4):** raw −35.8 bps (n=84). It fires only while underwater, so its raw P&L is negative by construction; an earlier V7.14 sample was 37 of 39 losers, average cut −12 bps (`config.py:1540`). Against holding to the 200 bps stop, it **saved +105.1 bps/trade**:
  - 21 trades, 15 days, halves +117.9 / +93.5, day-clustered 95% interval 56.7…141.5, saved in 81%.
- **Caveat (INFERRED):** holding an underwater intraday trade to a 200 bps stop is the weakest possible alternative. The fair control is a time-matched cut (STALL-CUT or a random cut while underwater). The +105 is an upper bound on the value of the **signals**; most of it may be the value of cutting at all.
- **Velocity (PROPOSED):** this is the single most transferable advisor result, as a hypothesis. On daily bars it becomes VH-12 ("never-green" time cut) and thesis-invalidation exits, graded against hold-to-horizon **and** a matched random cut.

### A15. Timing advisor: `sidecar/timing_advisor.py` (153 lines)

- **Method (PROVEN, `:1-30`):** one feature contract `features_from` (`:81`), imported by both the retrain lab and live scoring, so training and serving cannot diverge.
- **First purged walk-forward exam:** the full feature set inverted (top decile −45.5 vs base −32.7); PM-only flat; geometry-only top decile −19.3 (still negative).
- **Fate:** promotion required n ≥ 30, net > 0 and both halves > 0 on both the walk-forward slice and the forward shadow. Never met; the lane was retired by ML39 (PROVEN, `Research/wiring-audit-s177.md` §4).
- **Keep:** the shared train/serve feature function (also `07_…`).

### A16. Trade readiness: `sidecar/trade_readiness.py` (585 lines) + the `readiness_efficacy` agent

- **Method (PROVEN, `:1-36`, `compute_readiness` `:243`):**
  - an AND-funnel of the live entry gates (data live → OX09 deployable → a side source exists → candidate ranked → clear to act → conviction);
  - "closeness" = the sum of the weights of passed gates + the partial fill of the first blocking gate;
  - explicitly an **uncalibrated composite, not a probability**.
- **Outputs and cadence:** `P5/trade_readiness_latest.json` every 2 heartbeats; an append-on-change CSV (Δ ≥ 0.05 or ≥ 300 s); an hourly join with the opportunity miner's windows and the ledger.
- **Current (PROVEN, `latest_trade_readiness_efficacy.md`, V9.54, 2026-10-04 14:31):** 48 log rows, 0 windows, verdict COLLECTING. The flat-state blocker was `direction` 45 times and `candidate` once.
- **Failure stories (PROVEN, vault `Sidecars/trade-readiness-efficacy.md`, file header):**
  1. It shipped scoring the OX02 funnel, which was retired **the next day**, so the bar was capped at about 8–20% while the bot traded (V8.18.1-T007 entered at a displayed 14%).
  2. **Its validator was circular**: it sampled in-position rows, which read 100% by construction.
  3. It was blind to ORCH ranking while flat (visible in 5 of 226 rows), because the engine cleared the cache before readiness ran.
  4. "Conviction" was stuck at 0.5 for months.
  5. It read 100% with no blocker 30 s after an ORCH refusal (S177d).
- **Velocity:** see §3, row A16.

### A17–A20. Small shared utilities

| Module | What it does (PROVEN) | Velocity |
|---|---|---|
| `sidecar/cache_freshness.py` (28 lines) | `cache_freshness(cache, now, max_age_s) → (age, fresh)`. Unknown, non-finite or future timestamps → (None, False); bool inputs rejected | **ported** as `resources/velocity_resources/data/freshness.py` |
| `sidecar/knob_evidence.py` (81 lines) | `boolean_knob_snapshot` (`:22`) exports only declared bool fields (no secrets). `read_knob_receipt` (`:28`) validates three receipts (`runtime.applied.v1`, startup identity, live verification): sha256 cross-binding, the same PID/commit/nonce/root, a 128 KiB cap, and **no fallback to config or disk** → `KNOB_RECEIPT_UNAVAILABLE` | port (S): the "what is actually running" receipt; it ended the S43-class confusion |
| `sidecar/fee_defaults.py` (51 lines) | two numbers: `effective_fee_bps_rt` (decision/tape cost, 30) and `realized_fee_bps_rt` (exact-fill net, 16; `config.py:2775, 2788`). **The docstring still says "current measured audit scale is 30"**, and `loss_forensics.py:77` pins 30, so references drift | rewrite: one cost module fed by IBKR commission reports; decision vs realized cost kept separate and reconciled |
| `sidecar/release_authority_evidence.py` (346 lines) | normalizes `RELEASE_START_QUARANTINE / ARM_BLOCKED / ARM_ACCEPTED / ENTRY_AUTHORITY_VERIFIED / REVOKED` from the bot log (`:23-35`, `scan_release_authority_logs` `:255`) so reports never call a quarantined bot "quiet" | pattern: NOT_PERMITTED vs NO_TRADE in every report |

### A21. Process supervisor: `sidecar/process_supervisor.py` (717 lines). **Ported.**

- **PROVEN (`:1-33, 118-300`):**
  - children spawned in their own process groups;
  - monitor every 30 s;
  - respawn with exponential backoff `min(300, 5·2^k)`;
  - give-up after 10 restarts in 600 s;
  - `MANAGED_SIDECAR_HEALTH n alive dead gave_up offline` census every 10 checks (at WARN when degraded);
  - PID-reuse-safe termination by command-line marker;
  - the bot must start even if every child fails.
- **Failure stories (PROVEN):**
  1. `MANAGED_SIDECAR_GIVEUP` (a **permanent** advisor loss) was logged at INFO among about 5,000 heartbeat rows a day, while a 1-second WebSocket blip logged at WARN (V8.30, `:274-284`).
  2. The monitor thread's `asyncio.create_task` raised "no running event loop" and a bare `except` swallowed it, so restart and give-up rows were **dropped for days** (`05_…` §1.1).
  3. Duplicate sweeps by process name killed unrelated processes (RNA-S07).
  4. An old Streamlit held port 8501, so the dashboard was "stuck at 19:00" (`Sidecars/managed-sidecars.md`).
- **Velocity:** `velocity_resources.ops.process_supervisor` (20 tests; fixes a shutdown race and `max_restarts=0`; the sweep is opt-in). Use it for IB Gateway, data feeds and the dashboard.

### A22. Support-agent supervisor: `sidecar/support_agent_supervisor.py` (1,002 lines). Brief.

- An asyncio scheduler inside the bot (PROVEN): bounded cadences, start offsets, a 1,800 s job timeout, jitter-limited early retries, and typed semantic failure (rc 78) so downstream jobs do not consume an invalid evidence epoch (`:24-40`).
- 24 `support_agent_*_enable` knobs are True in config (PROVEN count; S177 counted 21 scheduled jobs).
- Usefulness is reviewed in `08_…`. **Do not port** (PROPOSED). Velocity runs event-driven jobs only.

---

## 5. Cross-cutting failure patterns (use as a design checklist)

| # | Pattern | V1 example (PROVEN, see above) | Velocity guard (PROPOSED) |
|---|---|---|---|
| F1 | **Time-scale mismatch**: a sticky input fed a transient control | daily Fear & Greed in the vol-shock veto → 0 trades for about 20 h | every input declares its native cadence and semantics; a contract test rejects use beyond them |
| F2 | **Frozen but alive** | MiroFish posterior constant over 420/420 rows; PSY2 extremity n=0 | show distinct-value counts and last-change age per input on the dashboard; INERT is a health state |
| F3 | **Weights inverted against skill** | PSYCH 0.08, MiroFish 0.06, MTF 0.06 | no weight without a measured skill report; weights derived from skill, never typed in |
| F4 | **Thin skill fades** | PM SKILL n=42 → none at n=53; TQM +20.9 → +5.2 bps | anytime-valid monitors and intervals, never "n ≥ 20 and +2 bps" |
| F5 | **Bars below cost** | PM validator SKILL at +2 bps against a 16–30 bps round trip | every bar is net of measured cost |
| F6 | **Circular validation** | readiness validated on in-position rows | validators sample only decision-time rows; known-answer tests |
| F7 | **Override bypasses the rollback** | dashboard `master_enabled` replaced the knob (S43) | three-key gate + bot-truth receipt + a test named after the failure |
| F8 | **Severity not proportional to consequence** | permanent give-up at INFO; swallowed respawn telemetry | severity by consequence; no bare `except` in telemetry; a census line every N minutes |
| F9 | **Thresholds from another asset class** | PSYCH equity/alt thresholds fired 0/291 on ETH | calibrate on the target asset's history inside the trial budget |
| F10 | **Promotion on anecdotes** | Hawkes penalty on 2 cases; OU on 33 rows; still live | no live influence without a pre-registered forward grade |
| F11 | **Rows ≠ independent units** | MTF forward skill on 15,841 overlapping rows | state cluster-true n (week, regime episode, weekly SI2601 run) |
| F12 | **Hand-maintained or free data decays** | the blackout calendar ends 2026-12-30; GDELT 1.2% success | vendor calendars with coverage-expiry alarms; a source-coverage census |
| F13 | **Health ≠ usefulness** | the meeting graded inverted PM jobs KEEP (100% success) | grade each job on whether it changed a decision |

---

## 6. Part B: operational tooling worth reusing

Status key: **PORTED** = in `../../../resources/velocity_resources/` with tests · **REF** = verbatim in `../../../resources/reference_only/` (pattern, not importable) · **NOT EXTRACTED** = still only in the V1 repo.

### 6.1 Release chain

**B1. `scripts/release_manager.py` (2,915 lines). REF (`reference_only/release_manager/`).**

- **What (PROVEN, `:1-26`):** operations-only tooling that never imports the engine, contacts the exchange, stops a process, starts the bot or edits state. Commands (`_parser` `:2787-2838`):

| Command | Function | Guarantees (PROVEN) |
|---|---|---|
| `build` | `build_release` `:657` | clean exact HEAD (`_require_clean_head` `:462`); runs the fixed offline gate; source-only `git archive` bundle + hashed manifest + hashed standalone controller; forbidden paths rejected (`_forbidden_archive_path` `:510`) |
| `stage` | `stage_release` `:1173` | re-runs the gate in the **target host's** venv; extracts into a sealed, inactive release (`_seal_release` `:933`); binds explicit host-local runtime assets; the venv is fingerprinted (`:262`) |
| `activate` | `activate_release` `:2188` | fails closed unless known processes are stopped and recent state plus a heartbeat prove local FLAT (`flat_state_issues` `:1628`: mode, qty, side, exit in flight, pending settlement, order manager, cancel-fail streak…); atomically switches only `current`; never starts code |
| (operator) | `start_live_desk.sh` from an **iMac-local Terminal** | a managed start is entry-quarantined; reconciliation and exits stay live |
| `verify-live` | `verify_live_release` `:2245` | new PID, release commit/root, fresh local-FLAT heartbeat; "not permission to trade" |
| `arm-live` | `request_live_arm` `:2534` | a serialized request bound to an immutable verification snapshot; the bot re-proves strict FLAT plus fresh read-only exchange balances, liabilities, orders and symbols; must arm within 180 s |
| `verify-armed` | `verify_live_armed` `:2572` | the bot accepted that exact request for the same commit/PID/process nonce |

- **Safety:** lifecycle and arm-flow `fcntl` locks (`:179-247`); private 0600 atomic receipts (`:307`, `:1524`); process identity by PID + command line (`:1475`).
- **Evidence it worked (PROVEN, `01_…` §6):** dozens of cutovers from V8.42 (24 in one week). Failed preflights blocked unsafe ones.
- **Port to Velocity (PROPOSED, effort L):**
  - **Asset-independent:** the command split, manifests, sealing, staged-inactive releases, the stopped-activation rule, verify → arm → verify-armed, the arm expiry, locks.
  - **Must change:**
    - the credential names (`REQUIRED_CREDENTIAL_NAMES` `:61`) → macOS Keychain lookups;
    - `MANAGED_TRADING_ENV_VALUES` (`:62-67`, ETH-USDT margin);
    - the FLAT definition → **broker reconciliation** (IBKR positions, open orders, cash);
    - add **PAPER/LIVE mode proof** to the arm step (account type checked against the requested mode, UNVERIFIED how IBKR exposes it);
    - cut over outside regular trading hours;
    - an IB Gateway session check.

**B2. `scripts/ops/` (S191, MacBook ↔ iMac helpers; `scripts/ops/README.md`).**

| Tool (lines) | Runs on | What it does (PROVEN) | Status | Port note |
|---|---|---|---|---|
| `managed_cutover.py` (232) | MacBook | the whole chain to a staged release: running identity → optional quiet wait → strict preflight + identity-bound SIGINT → wait for exit → stopped preflight → `activate --expected-current OLD` → start in an **iMac-local Terminal via osascript** (the 24/7 process never owned by SSH) → first heartbeat → verify-live + arm-live inside 180 s → `RELEASE_ENTRY_AUTHORITY_VERIFIED` → verify-armed. Exit codes 0 done · 2 blocked before stop (nothing changed) · 3 stopped but post-stop preflight failed · 4 activation failed · 5 timeout (`:1-27`) | REF | keep the exit-code contract and "a block before the stop changes nothing" |
| `cutover_preflight.py` (112) | iMac (stdin) | strict read-only checks: arm identity, state FLAT, no pending settlement, no pause, cooldown, loss-pause or daily-loss protection, fresh FLAT heartbeat, strictly FLAT exchange, quote funds above dust and no liability. **SIGINT only after every check passes, to the exact verified PID + nonce** | REF | replace the KuCoin checks with IBKR reconciliation; keep "assert, then signal" |
| `quiet_window.py` (51) | iMac | pure `quiet_verdict(lines, now, window=600, min_beats=5)`: ≥ 5 FLAT heartbeats and no ENTRY_/EXIT_/ACCOUNTING lines | REF | for Velocity, "quiet" = market closed + no open orders |
| `exchange_truth.py` (56) | iMac | read-only flat truth and **every balance the key sees** (spot vs isolated margin) before telling the operator where coins are | NOT EXTRACTED | `broker_truth`: IBKR positions, open orders, cash per currency, account summary |
| `raw_recount.py` (128) | MacBook | **independent** recount from `trade_quality_ledger.csv` with its own parsing (no producer import); settlement-stall scan | REF | recompute P&L from IBKR executions/Flex statements with separate code |
| `fee_truth_check.py` (140) / `kcs_ledger_check.py` (66) | iMac | GET-only: what the exchange charged on every fill, plus the fee-wallet ledger (found the real 16 bps: USDT refunded, KCS at 20% off) | NOT EXTRACTED | IBKR `commissionReport` per execution + monthly statement reconciliation against the cost model |
| `process_metrics.py` (23) | MacBook | CORE-skip rate over archived Audit+ runs | NOT EXTRACTED | skip unless a scheduled audit exists |

**B3. `scripts/release_gate.py` (366 lines at `a454538f`, 378 at HEAD). NOT EXTRACTED (small).**

- **What (PROVEN):** the command set is **fixed in source**, so a caller cannot substitute `true`.
  - `_safe_env` (`:318-343` at `a454538f`) removes KuCoin credentials and the `BOT_*` / `KUCOIN_*` runtime variables and sets `KUCOIN_OFFLINE_RELEASE_TEST=1`;
  - it runs in a scratch `KUCOIN_RUNTIME_ROOT`, py_compiles the compile targets, runs every standalone test, then prints the sentinel `RELEASE_GATE_PASS offline=1` that `release_manager` requires (`RELEASE_GATE_SENTINEL`).
- **Size (PROVEN, counted):**

| Commit | Standalone suites | Compile targets |
|---|---|---|
| `a454538f` (V9.54) | 97 | 179 |
| `08e078ea` (live V9.57) | 102 | — |
| HEAD | 103 | 185 |

- **Gap (PROVEN, counted at HEAD):** only **104 of 255** `tests/test_*.py` files are referenced by the gate; 151 are outside it (`01_…` §9 counted 152).
- **Velocity (PROPOSED, effort S):** the gate = the **whole** pytest suite + a named critical list + compile-all, with credentials scrubbed and a scratch runtime root. The gate must fail if a test file exists that it does not run.

### 6.2 Evidence and audit tooling

**B4. `scripts/runtime_evidence_sync.py` (2,227 lines). REF.**

- **What (PROVEN, `:1-12`; vault `other/runtime-evidence-sync.md`):**
  - a pull-only rsync of a **fixed allowlist** into an owner-only MacBook mirror, run by a LaunchAgent every 900 s;
  - identity receipts (version/commit/PID/nonce/root/hashes) are read **before and after** the copy and must match;
  - every file is SHA-256 manifested, and `CURRENT` moves only after verification (`pull_once` `:1486`, `verify_snapshot` `:1746`, `_publish_current` `:1394`);
  - snapshots are labelled `LIVE_NONATOMIC`;
  - retention keeps 4 recent captures + the final capture of the 3 newest versions under a 3 GiB budget; each capture is capped at 1 GiB / 100,000 files;
  - forbidden rsync options are rejected (`:690`); excludes `.rsync-partial/`, `.pending/` (`:120-129`).
- **Failure stories (PROVEN):**
  - S193: pulling a `.pending/` staging directory raced its rename (rsync rc 23) and blocked a managed audit;
  - 2026-08-30: a count-only retention policy grew the mirror to 15 GiB (107 snapshots) until a byte budget was added;
  - S192: the rsync I/O timeout was raised after a "poll: timeout".
- **Port (PROPOSED, M, only if Velocity keeps the two-machine split):**
  - asset-independent apart from the allowlist and identity-file names;
  - keep "no reverse operand, no remote delete, verify before publish".

**B5. `scripts/managed_audit_runner.py` (1,386 lines). NOT EXTRACTED.**

- **What (PROVEN, `:1-13`):**
  - asks the controller for a fresh capture, verifies it, copies the bytes into a private writable workspace, and runs the audit from an exact clean commit via `git archive` (`_clean_head` `:597`; unsafe or duplicate archive members rejected `:630-646`);
  - direct audit entry points call `require_managed_audit_proof` (`:1134`) and fail closed on the MacBook without it; `MANAGED_AUDIT_BLOCKED` otherwise (`:1381`).
- **Port (M, conditional):** the principle "reports never run against the live mirror or the repo's own runtime folders" is cheap and worth keeping even on one machine.

**B6. `scripts/reproduce_managed_audit.py` (225 lines at `a454538f`, 392 at HEAD). NOT EXTRACTED.**

- **What (PROVEN, `:1-14`):**
  - rebuilds a fresh workspace from the **same** verified snapshot, commit and arguments, and re-runs the audit;
  - compares the substantive report hash (`content_sha256` `:55`) and recomputes the headline independently (`independent_headline` `:76`);
  - then flips **one byte** of one captured input and proves the run fails closed (`:313`).
- **Port (S–M, later):** apply to Velocity's weekly review and any backtest report: same inputs give the same hash; a mutated input gives a refusal.

**B7. `scripts/audit_loop_census.py` (176 lines). REF.**

- **What (PROVEN, `:1-25`):** reads archived audit runs and flags each step:
  - STRUCTURAL_RED (never passes over ≥ 10 runs);
  - FROZEN (passes in ≥ 90% of ≥ 20 runs with ≤ 2 distinct evidence texts);
  - FLAKY (20–80%);
  - RECOVERED;
  - WASTED_RUNS.
  - It checks that every `LOOP_LESSONS.json` lesson has an enforced automated check. Thresholds are fixed before any run is read.
- **Evidence:** it produced "62/62 runs INVALID" and the FROZEN legs (`01_…` §8.2).
- **Port:** only if Velocity grows a scheduled review. The **FROZEN rule** ("a verdict that never changes carries no information") is worth one line in any review spec.

### 6.3 Study statistics and research harnesses

**B8. `sidecar/trade_quality/study_stats.py` (128 lines). PORTED (`resources/velocity_resources/stats/study_stats.py`, 33 tests).**

- **What (PROVEN):**
  - `cluster_bootstrap_ci` (`:29`): resample whole days;
  - `holm` (`:57`);
  - `betting_eprocess` (`:69`): Waudby-Smith & Ramdas predictable plug-in bets, outcomes clipped to [lo, hi], wealth tracked with its running maximum;
  - `sequential_ship_monitor` (`:106`): BENEFIT / HARM / COLLECTING at e ≥ 1/α.
- **V1 evidence:** 0/400 false alarms under peeking; a +20 bps effect detected at a median of about 92 trades (`01_…` §6). S183: 485 "independent" rows were really 20 days.
- **Three cautions for Velocity:**
  1. **2α (INFERRED, maths):** the monitor runs two one-sided e-processes, each against 1/α (`:116-123`; the same in the port). When the true mean equals the baseline, both nulls hold, so Ville's bound for "any verdict" is **2α = 10%**, not 5%. The realized rate may be lower, because Ville is conservative and V1 measured 0/400.
     - Fix: α/2 per side, or one e-process that averages the two wealth processes (an average of e-processes is an e-process).
     - **Verify with the resources' null simulation run on the combined verdict.**
  2. **Clipping (INFERRED):** the test is about the **clipped** mean. V1's default bounds (−300, +150 bps) are far too narrow for swing trades with σ of about 400–800 bps (`01_…` §16). Pre-register the bounds per study.
  3. **Few clusters (INFERRED):** a percentile bootstrap over about 20 clusters under-covers. With weekly clusters, report the cluster count and prefer a small-G-robust variant.

**B9. `sidecar/trade_quality/preship_replay.py` (669 lines). REF.**

- **What (PROVEN, `:1-33`, `preship` `:519`):** before a live change, four questions on the real tape:
  - would it fire;
  - would it survive the gate wall (a **lower** bound on blocking);
  - would it make money under the live contract;
  - does it beat the **compulsory opposite-side control**.
- **Verdict ladder (`:515-538`):** NEVER_FIRES → DEAD_ON_ARRIVAL → UNDERPOWERED → NO_SEPARATION → SHIP_AS_BOUNDED_PROBE. There is **deliberately no "SHIP_AS_EDGE"**. Episodes are de-duplicated at 900 s (`:65`).
- **Founding case (PROVEN):** V8.32's lane was stood down in 12 of 12 replayed hours.
- **Port (PROPOSED, M):** a daily-bar harness. `predicate(bar, context) → BUY | None`, written once and used by both the backtest and the live rule (the S182 parity lesson).
  - The control for long-only stocks = a **matched random entry** in the same stock/industry and window, **buy at next open**, and the benchmark (the mirror side does not exist in a long-only book).
  - The gate wall = the risk engine + market permission.

**B10. `sidecar/trade_quality/worker_block_grade.py` (296 lines). REF.**

- **What (PROVEN, `:1-33`):** prices every **refusal** (a beat where a rule declined a side) through the live contract, with its mirror and an unconditional same-side baseline. Two lenses:
  - RULE: every beat where the rule appears;
  - **SOLE**: the rule was the only objection, which is the ablation unit.
  - Bar registered 2026-09-26 17:45 UTC (`:45`): n ≥ 30 episodes, net > 0, both halves, beats mirror and baseline.
- **Result (PROVEN, S171):** 6,266 refusal beats → 719 episodes; the whole layer −35.0 bps (halves −41.0 / −29.0) → **REFUSALS_EARN**. No rule met the cost bar.
- **Port (PROPOSED, M):** grade every **NO TRADE reason** in Velocity's decision ledger:
  - "not in buy zone", "market permission off", "earnings window" and "risk veto" each priced as "what if we had bought at next open";
  - clustered by week;
  - this directly serves PRODUCT §6 ("the candidate is still priced").

**B11. `sidecar/trade_quality/input_signal_meter.py` (327 lines). REF.**

- **What (PROVEN, `:1-33`):**
  - per input and horizon (15 m, 60 m, 4 h; `:48`), samples spaced one horizon apart (no overlap);
  - Spearman IC overall and in both halves; the mean gross of following the sign;
  - SIGNAL needs n ≥ 30, the same sign in both halves, |mean| > 2 SE **and** IC z = |IC|·√(n−1) above the **family-wise Bonferroni** critical value (`family_z_critical` `:204`);
  - CLEARS_FEE marks signals above the round trip.
  - The family correction was added after a **random synthetic input passed** the uncorrected rule.
- **Port (PROPOSED, S–M):** for daily features over many stocks, use a **cross-sectional IC per date** (Fama–MacBeth style), with the time series of ICs clustered by week, the halves rule and a family correction over the actual feature count.

**B12. `sidecar/trade_quality/family_scoreboard.py` (473 lines). NOT EXTRACTED (resources follow-up #2).**

- **What (PROVEN, `:1-23, 35-40`):**
  - an append-only ledger (`PRL/REPORTS/family_scoreboard_ledger.json`) that prices **every candidate the orchestrator named, taken or refused**, through the live exit contract with its mirror, keyed by episode identity, so the denominator survives log pruning and version bumps;
  - rows before `REGISTERED_UTC 2026-09-26T09:00Z` are descriptive only;
  - forward rows are graded FORWARD_EDGE_CANDIDATE / REFUTED at n ≥ 30, both halves, beats mirror;
  - a pre-registered challenger exit is graded on the same episodes and must also beat the same-side baseline (timing skill, not drift).
- **Why (PROVEN, S173):** it broke the absorbing no-trade lock and is V1's most useful research instrument (`01_…` §5 R3).
- **Port (PROPOSED, M, high priority):** the Velocity **candidate scoreboard**: every SI2601 candidate, every day, priced at next open under the fixed exit contract, against matched controls. It is the core research dataset.

**B13. `sidecar/trade_quality/loss_forensics.py` (892 lines at HEAD). REF.**

- **What (PROVEN, `:1-58`):**
  - a beat-by-beat autopsy of losing trades: event-study alignment at entry, MAE/MFE excursion, a same-family winner control;
  - a **pre-registered cause tree** (`_classify` `:311`): NEVER_GREEN_CONTAINED / NEVER_GREEN_DEEP / PEAK_THEN_LOSS / THIN_CAPTURE / CAPTURED;
  - a **corrupt-field guard**: the peak is rebuilt from the beats, not from the known-bad ledger MFE.
- **Founding case:** the V8.35 losers peaked at +50/+24 bps and round-tripped to −45/−82 because the EXPL tag had no retrace exit (`:81-88`, pinned by a test).
- **Port (PROPOSED, S–M):** on daily bars, per trade: MFE/MAE in ATR and R units, days to peak, giveback, and the same cause tree. **It locates; it never promotes.**

**B14. `research/` (Phase B, May 2026).**

| File | What (PROVEN) | Verdict |
|---|---|---|
| `signal_combination.py` (93) | Kakushadze–Yu diagnostic with a diagonal-shrinkage control; future-known rows excluded before the fit; returns HOLD | **PORTED** (`resources/velocity_resources/stats/signal_combination.py`, 19 tests); see `03_…` |
| `replay.py` (203) | parses heartbeat CSVs; `simulate_with_params` (`:108`) **replays the bot's own realized trades and drops some by filter** (it can never add a trade); `entry_score_threshold` is documented as a **no-op** (`:112-115`); flat 20 bps fee | **do not port** |
| `param_sweep.py` (49) | Optuna over 5 knobs, objective = mean pnl − 0.5 × abs(maxDD) on that replay; no hold-out, no trial budget | **do not port** (in-sample selection on realized trades; the opposite of `11_…` §9) |
| `trade_scorer.py` (50) | group-by over `EXIT_DONE` rows by regime/worker | trivial; rewrite if needed |
| `opportunity_cost.py` (66) | "missed move" = the 30-minute look-ahead range after each ACTIVITY_WARN, **with no control** | **do not port**; the hindsight-ceiling trap that `preship_replay`'s mirror control exists to prevent |

---

## 7. Reuse shortlist (ranked, port first)

Effort: **S** ≤ 1 session · **M** 2–4 sessions · **L** > 4 sessions (INFERRED estimates).

| Rank | Asset | Status | Effort | Why first |
|---:|---|---|---|---|
| 1 | Study statistics (cluster bootstrap, Holm, e-process monitor) | **PORTED** `resources/velocity_resources/stats/study_stats.py` | S (fix 2α, pre-register bounds) | every study and every paper/live change depends on it |
| 2 | Durable state + entry fence | **PORTED** `resources/velocity_resources/persistence/` | S | persist intent before any broker call (V1 RNA-B03) |
| 3 | Canonical identity (decision/order/trade IDs that never renumber) | **PORTED** `resources/velocity_resources/identity/` | S | decision ledger, idempotent IBKR order refs |
| 4 | Closed bars + freshness | **PORTED** `resources/velocity_resources/data/closed_bars.py`, `data/freshness` | S | look-ahead protection on daily bars; stale inputs grant nothing |
| 5 | Process supervisor | **PORTED** `resources/velocity_resources/ops/process_supervisor.py` | S | IB Gateway, data feed and dashboard supervision with a give-up at ERROR |
| 6 | Candidate scoreboard (price every candidate, with controls) | NOT EXTRACTED (`family_scoreboard.py`) | M | the core research dataset (V1 R3; PRODUCT §6) |
| 7 | Pre-ship replay ladder (fires? survives risk? pays net? beats control?) | REF | M | blocks DEAD_ON_ARRIVAL rules and parity breaks (S182) |
| 8 | NO-TRADE reason grader (refusal grading, SOLE ablation) | REF (`worker_block_grade`) | M | tells which filters cost money; most decisions will be NO TRADE |
| 9 | Input signal meter (IC, halves, family correction) | REF | S–M | the cheap first test for any feature before it enters a rule |
| 10 | Startup config receipt (what the running process loaded) | NOT EXTRACTED (`knob_evidence.py` + `main.py:295-370` receipt) | S | ends "the dashboard says ON but the process loaded OFF" (S43) |
| 11 | Release gate pattern (fixed suite list, scrubbed env, scratch root, sentinel) | NOT EXTRACTED | S | V1's gate missed 151 test files; do better from day 1 |
| 12 | Release chain (build → stage → stopped activate → local start → verify → arm → verify-armed; preflight; quiet window) | REF (`release_manager`, `ops/*`) | L | the only V1 deployment method with a clean record; add PAPER/LIVE proof |
| 13 | Cost truth + independent recount (commission/statement reconciliation; P&L recomputed by separate code) | REF (`raw_recount`); NOT EXTRACTED (`fee_truth_check`, `kcs_ledger_check`) | S–M | V1's fee was wrong for months; the S186 counting error was caught this way |
| 14 | Loss/exit autopsy (MFE/MAE, pre-registered cause tree) | REF (`loss_forensics`) | S–M | exits matter more than entries (`01_…` §9) |
| 15 | Evidence mirror + managed audit runner + reproduction check | REF (`runtime_evidence_sync`); NOT EXTRACTED (runner, reproduction) | M | only if Velocity keeps the MacBook (build) / iMac (run) split |

**Patterns to copy without code (S each):**
- the ExitContext + "one policy, capital exits above scored exits" seam (A14);
- the source-coverage feed census (A8);
- the three-key override gate (A12);
- the NOT_PERMITTED vs NO_TRADE taxonomy (A20);
- the FROZEN-verdict rule (B7);
- `LOOP_LESSONS.json` (every escaped defect becomes a lesson with an enforced check).

## 8. Do-not-port list

| Item | Reason (PROVEN unless marked) |
|---|---|
| PSYCH 8-label classifier, its thresholds and the crowd regime | intraday ETH-calibrated; direction noise; the veto evidence is below cost with flipping halves |
| PSY2 behavioral index (funding, L/S ratio, Fear & Greed) and its validators | INVERTED / no extreme events; crypto data sources |
| OU and Hawkes estimators and their orchestrator penalties | promoted on 33 rows and 2 anecdotes; never forward-graded; Hawkes mis-specified on volume (INFERRED) |
| PS6 BOCPD as an entry loosener | 0% precision, 100% adverse false positives |
| MiroFish (predictor, calibration, cell trainer, offline replay) | worse than climatology; frozen; retired |
| PM fusion, PM uncertainty assist, TQM penalty | inverted or decayed; never earned live use |
| OXF calculator as built | no measured live effect found; its rollback was bypassed; the operator's research enters as SI2601 instead |
| Kelly sizing now | negative K on V1's book; revisit only after an edge exists (VH-10) |
| Timing advisor model | inverted / negative; retired |
| Trade-readiness weights and stages | encode V1's OX09 / worker funnel |
| P5 crypto feeds (CoinGlass, alternative.me, crypto RSS, GDELT "ETH") and the hand-made blackout JSON | crypto-specific; free feeds degraded (GDELT 1.2% success); the calendar expires 2026-12-30 |
| `research/replay.py`, `param_sweep.py`, `opportunity_cost.py` | subset-selection optimizer on realized trades; a no-op knob; no control |
| Support-agent supervisor, the 24-agent roster, `audit_plus.py` (8,014 lines), `audit_discipline.py` (6,193 lines) | cost greater than value (`08_…`); keep only the disciplines |
| `kcs_ledger_check.py`, isolated-margin truth, KuCoin preflight internals | exchange-specific |
| Automatic duplicate-process sweep by name | killed unrelated processes (RNA-S07); the ported version is opt-in with long, unique markers |

---

## 9. Open questions

1. **Sequential monitor α:** does the operator and the build team accept a 2α two-sided bound, or should the ported `sequential_ship_monitor` switch to α/2 per side or an averaged e-process? A combined-verdict null simulation would settle it (INFERRED issue; not yet measured).
2. **V1 live penalties:** on V9.57 the OU (−0.10) and Hawkes (−0.30) orchestrator penalties are still live, with no forward grade found (UNVERIFIED). This is a V1 maintenance question for Codex, not a Velocity one.
3. **PS4c's true value:** how much of the +105 bps "saved" survives against a time-matched underwater cut? This decides whether VH-12 is worth a high rank in Velocity.
4. **P5 on V1:** with MiroFish retired and coverage DEGRADED, does any live decision still depend on P5 beyond ORCH mode votes? If not, the 60 s child process is pure overhead (INFERRED).
5. **Equity data:** which vendor provides a point-in-time earnings calendar (BMO/AMC) and macro calendar for the backtest years? This is needed for VH-09 and for any event-risk policy (operator budget decision, `PRODUCT.md` §13.4).
6. **Machine layout:** will Velocity keep the MacBook-build / iMac-run split? Shortlist items 12 and 15 depend on it (`PRODUCT.md` §13.6).
7. **Operator overrides:** does the operator want any live manual dial (an OXF analog) at all? If so, the three-key gate and dead-man pattern apply from day 1.
8. **IBKR mode proof:** how does the IBKR API expose paper vs live account identity, so `arm-live` can prove the mode? (UNVERIFIED; S13.)

---

## 10. Source index

- **V1 code (HEAD `39195e3c`):**
  - `sidecar/phase_d_tick.py`;
  - `sidecar/market_psychology/{classifier,features,regime,positioning,attention,behavioral_index}.py`;
  - `sidecar/ou_estimator/estimator.py`;
  - `sidecar/hawkes_detector/detector.py`;
  - `sidecar/regime_detect/bocpd.py`;
  - `sidecar/multi_timeframe/collector.py`;
  - `sidecar/macro_news/{scorer,scoring_config,models,*_feed,source_coverage,trade_quality_modifier,macro_pulse}.py` and `blackout_calendar.json`;
  - `sidecar/mirofish/predictor.py`, `calibration/base_rates.json`;
  - `sidecar/pm_fusion/outlook.py`;
  - `sidecar/operator_x_factor/calculator.py`;
  - `sidecar/sizing/kelly.py`;
  - `sidecar/exit_orchestrator/{policy,context}.py`;
  - `sidecar/{timing_advisor,trade_readiness,cache_freshness,knob_evidence,fee_defaults,release_authority_evidence,process_supervisor,support_agent_supervisor}.py`;
  - `sidecar/trade_quality/{study_stats,preship_replay,worker_block_grade,input_signal_meter,family_scoreboard,loss_forensics}.py`;
  - `scripts/{release_manager,release_gate,runtime_evidence_sync,managed_audit_runner,reproduce_managed_audit,audit_loop_census}.py`, `scripts/ops/*`;
  - `research/*.py`;
  - `config.py` (lines cited inline); `strategy.py`, `execution.py`, `engine.py`, `orch_v2.py` (consumer lines cited inline).
- **Mirror (read-only):**
  - `CURRENT/runtime/P5/{runtime_applied_config,knob_overrides,operator_x_factor_latest,macro_pulse_latest,trade_quality_modifier_latest,source_coverage_latest}.json` (snapshot `20261010T080636164353Z-LIVE_NONATOMIC-kucoin_bot_V9.57`);
  - `PRL/REPORTS/latest_{mtf_forward_skill,pm_fusion_skill,psych2_skill,trade_readiness_efficacy}.md`.
- **Vault:**
  - `Sidecars/{phase-d,multi-timeframe-bias,operator-x-factor,managed-sidecars,trade-readiness-efficacy}.md`;
  - `PM/{pm-moc,macro-pulse,tqm,mirofish,pm-fusion,pm-self-gate}.md`;
  - `Memory/vol-shock-freeze.md`;
  - `Orch Files/{ps4c-sidecar-exit,ps6-regime-detector,ps7-kelly-sizing}.md`;
  - `Research/{s171-noise-study,s183-trend-input-signals,s187-mirofish-review,s180-structural-alternatives,oxr2-advisor-scoreboard,math-formula-audits,wiring-audit-s177}.md`;
  - `other/{runtime-evidence-sync,managed-release-workflow}.md`;
  - `_archive/rna-register-2026-09-27.md`.
- **Velocity folder:**
  - `PRODUCT.md`, `resources/README.md`, `resources/EXTRACTION_REPORT.md`, `resources/velocity_resources/stats/study_stats.py`;
  - `docs/research/V1_RESEARCH_2026-10-04/{01,05,08,11}_…md`.
