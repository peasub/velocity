# V1 machine-learning lessons learned, for Velocity 2.0

**Prepared:** 2026-10-04, by Claude (Opus 5.5), on the MacBook Air. Everything was read-only. V1 was not touched.
**For:** Velocity S8 (baselines), S9 (feature engine) and S10 (model research and governance), and the operator.
**Governs:** master prompt §15–§20, §35–§38, §50–§51, §68 and §72 (`../../instructions/velocity_v2_master_prompt_v3.txt`).
**Read with:** `01_V1_LESSONS_RESEARCH.md` (whole-project lessons) and `03_ALPHA_COMBINATION_ASSESSMENT.md` (signal combination).

**Evidence labels** (carried over from V1):
- **PROVEN** = measured in the cited source.
- **INFERRED** = supported reasoning, not directly measured.
- **PROPOSED** = a recommendation for Velocity.
- **UNVERIFIED** = not checked, or not checkable from the available evidence.

**Path shorthands:**
- `VAULT` = `~/Documents/Obsidian/VELOCITY BOT/`
- `REPO` = `~/Documents/kucoin_bot_project`
- `MIRROR` = `~/kucoin-runtime-mirror/imac/CURRENT/runtime`. This is the live-evidence view as read on 2026-10-04; the ML portfolio report in it was generated at 20:28 UTC.

**What this is not:** a receipt-bound V1 Audit+. All figures are quoted from the cited artifacts. The one new computation (§3.2, the ML25 clustering check) was recomputed from a copy of the artifact. Its SHA-256 prefix `40551a6fcecb6ad9` matches the hash the ML35 controller binds for `ml25_episodes`. The script is reproduced in Appendix A.

---

## 0. Plain-English summary

1. **V1 ran a large ML programme and none of it made money.** There were about 40 numbered ML lanes (ML00–ML39) between mid-May and October 2026, about 31,000 lines of ML-named source and about 17,000 lines of ML-named tests. *(INFERRED count, by filename match: §2.4.)* No model ever showed real predictive skill when tested the honest way: train on the past, test on the future.
2. **Two models briefly influenced live trading, and both were promoted on a flawed test.**
   - The **reject model** adjusted scores of vetoed trade candidates from mid-May to mid-July 2026.
   - The **accepted-trade model** tilted the brain's win probability for **two days** (June 7–9).
   - Both passed on *shuffled* validation: AUC about 0.93 and 0.77. Under *time-ordered* validation they scored about 0.47 and 0.50, which is coin-flip or worse.
   - Their measured live effect was essentially zero. The reject model had nothing to act on, and the accepted-trade tilt was about ±0.005 of probability.
3. **The single most expensive mistake was letting the future leak into the test.** It happened in three ways:
   - shuffled or stratified cross-validation on time-series rows;
   - pooling correlated rows (602 rows that were really 28 independent market windows);
   - labels built from hindsight (the best price reached in the next hour).
4. **Most failures were not "the model is weak". They were "the model was answering the wrong question, for the wrong population, with data it would not have at decision time."**
   - The reject model could only act on vetoed candidates, but 89% of decisions had no candidate at all.
   - The accepted-trade model needed 45 features the live system never supplied.
   - The exit model predicted final trade sign, not "should I exit now".
5. **ML starved for data because the bot rarely traded.** Models that learn only from closed trades cannot learn when the strategy has no edge and trades little.
   - After about 10 weeks, the accepted-trade data contract had 128 independent trades but only 19 winners; it needs 20.
   - The exit-timing lane produced **zero** usable rows from 54 closed trades, because its data producer was too strict to satisfy.
6. **The plumbing cost more than the models.** One ML job used **554 of about 640 agent-minutes a day (85%)**, while nothing it produced could reach the trading brain. Sub-reports nobody read were still regenerated over 165,000-row corpora.
7. **What worked was governance, not prediction.** These are worth porting:
   - the purged, embargoed walk-forward gate;
   - the rule that a model file can never authorize itself (a separately reviewed hash pin is required);
   - manifest-bound datasets with a sealed, one-look holdout;
   - pricing *every* candidate counterfactually instead of learning only from fills;
   - a signal meter with family-wise correction;
   - the willingness to write RETIRE.
8. **For Velocity:** no ML until simple baselines exist and something beats them after costs. Every model starts from a named decision and a consumer. Independent units are counted honestly: dates and weekly runs, not rows. Features are point-in-time. Promotion goes through a purged walk-forward with an untouched holdout, train/serve parity and a hash pin. Any pipeline without a consumer is deleted. Equities add their own traps: survivorship, restated fundamentals, overlapping multi-day labels, and stocks that move together on the same day (§6).

---

## 1. Executive summary

### 1.1 What was attempted

- **ML00–ML23 (mid-May → early June 2026). PROVEN** (`VAULT/_archive/2026-06-28/SPRINTS_full.md` lines 303–324; `VAULT/ML/ml-archive.md`).
  - Codex-owned "ML superstructure": label gates (a 300-closed-trade gate), artifact contracts, a reject/overfilter model, accepted-trade and exit-timing support models, feature rescue, metric gates and a feed-integrity guard.
  - Many lanes in this numbering were **not ML**: replay parity (ML03), a hard filter (ML12), a crash integrity refresh (ML14), a rule-based regime rescue (ML15) and override safety (ML21).
- **ML24–ML28 (June 9–12). PROVEN** (`MIRROR/PRL/REPORTS/latest_ml24_evidence_map.md` … `latest_ml28_round2.md`).
  - A rebuild after the leakage discovery: a raw-log evidence map, a decision-time episode dataset, the purged walk-forward gate, a champion/challenger round and a second challenger round.
- **ML29–ML34 (June). PROVEN** (vault sprint parking lot). These were proposals: a naive baseline, label provenance, feature quality, a data-steward agent, a work-queue agent (declined as "overhead before edge") and a chronological rebuild.
- **ML35–ML39 (July 15 → October). PROVEN** (`VAULT/ML/ml-improvement-loop.md`; `MIRROR/PRL/REPORTS/latest_ml_improvement_loop.md`).
  - A report-only portfolio controller (ML35);
  - accepted-data v2 (ML36);
  - an exit-landmark "should I exit now" rebuild (ML37);
  - reject diagnose-or-retire (ML38);
  - a frozen timing exam (ML39).
- **Adjacent offline producers that kept running.** PROVEN, `MIRROR/PRL/ML_ARCHIVE/*.md`, generated 2026-10-04: a meta-label corpus, a doubt-gated shadow advisor and an "advanced research lab", each regenerated over 165,360 rows.

### 1.2 What reached live influence, and at what weight

| Model | Live window | Mechanism and weight | Validation that authorized it | Honest re-test | Measured live effect |
|---|---|---|---|---|---|
| **Reject / trade-enablement** (`sbr.ml.reject_orch_v1`) | about 2026-05-12/15 → about 2026-07-15. PROVEN (config comments `REPO/config.py` 2082–2097; `VAULT/ML/ml-reject-model.md`) | Bounded score adjustment on **quality-vetoed candidates only**: boost up to **0.12** (reduces a quality penalty capped at 0.30), penalty **0.08**. Gates: AUC ≥ 0.60, Brier skill ≥ 0.05, artifact age ≤ 168 h | **Random stratified 75/25 row split**: AUC 0.9268, Brier skill 0.5263 (V7.8.2). PROVEN: the pre-`4fcf785b` trainer calls `_stratified_split_indices(y, test_size=0.25)` with `rng.shuffle` | Lineage-grouped, purged, chronological split (2026-07-16): **AUC 0.4662, Brier skill 0.0071**, 9,962 labels (`VAULT/Research/ml-sidecar-orch-v2-wiring-audit-2026-07-15.md`). Today: AUC 0.5412, Brier skill −0.0046 on 5,329 test rows (`MIRROR/PRL/ML_ARCHIVE/latest_brain_ml_model.json`) | **0 adjusted rows** in the audited sessions: loaded 26 times in V8.9.5 and 14 times in V8.9.6; V8.9.7 had 18 rows, all no-intent. PROVEN (`VAULT/ML/ml-usefulness-audit.md`). Earlier versions UNVERIFIED |
| **PS4d accepted-trade → EV-ML expert** (OR05) | **2026-06-07 → 2026-06-09.** PROVEN (`REPO/config.py` 2934–2947, 3715–3717) | Piecewise-linear p_win tilt centred on the model's base rate (base → 0, p = 1 → +w, p = 0 → −w), with w = **0.10**, clamped with the other experts to ±**0.15** p_win | **Stratified CV**: AUC 0.7737, Brier skill +0.1130 at 336 labels | Chronological holdout: **AUC 0.504, Brier skill −0.10**, a degenerate split (config comment, V8.7 F2). June 17: chronological AUC 0.5166 | The config comment says "tilt is ±0.005". INFERRED: about 0.5 bps of EV, which is negligible |
| PS4d exit-timing (`ML_EXIT`) | never | `ps4d_exit_orch_enable=False` throughout. PROVEN | stratified CV only | chronological AUC 0.5194, Brier skill −0.0083 today | none |
| ML27 champion, ML28, ML39, ML36, ML37 | never | report or shadow only | purged walk-forward | see §2 | none |

**Not ML, but fed the same p_win tilt.** PROVEN (`VAULT/Research/s173-agent-value-orch-lock.md`, `s171-noise-study.md`):
- the PSYCH, MiroFish and multi-timeframe (MTF) trend experts;
- only the MTF bias ever stayed live;
- the S173 meter graded it as **NOISE** at 15 minutes (n = 79, IC −0.03).

### 1.3 What was promoted, and what was retired

| Outcome | Lanes |
|---|---|
| **Promoted to live influence** | Reject model (artifact-self-declared `live_orch_eligible`, auto-re-promoted every cycle); PS4d accepted-trade (2 days). **Both were later revoked.** PROVEN |
| **Formally retired or rejected** | ML39 timing-geometry (frozen exam → `RETIRED`, 2026-09-27); RB6 ML-skip selectivity (`REJECT_DEGENERATE`); ML28 timing challengers (all FAIL); entry-side use of PS4d (S39 disproof). PROVEN |
| **Parked or collecting at handover** | ML37 exit-landmark (P1 action: producer yields zero); ML36 accepted-data v2 (128 groups, 109/19; needs 20 per class); ML38 reject (`POSTURE_NO_SKILL_DIAGNOSE_OR_RETIRE`). PROVEN (`MIRROR/PRL/REPORTS/latest_ml_improvement_loop.md`) |
| **Never wired** | ML27 champion `intensity_bucket` (provisional; its signal already lived in the rule-based OX02 gate). PROVEN |

### 1.4 The honest bottom line

- **PROVEN:** No V1 model ever passed a chronological, out-of-sample test at the bar its own rules set and then delivered measurable live value.
  - The two promotions were authorized by leaky validation and had near-zero live footprint.
  - The ML portfolio's final state is "promotion HOLD" on every lane.
- **INFERRED:** The root problem was upstream of ML. S171/S179/S183 showed the intraday ETH strategy had no directional edge that cleared costs (`01_…` R1). ML cannot select its way out of a population with no positive-net subset. RB6 showed this directly: every probability decile of the accepted-trade population lost money, and the best decile still made −31 bps.
- **PROVEN:** The durable V1 assets are:
  - the governance contract (walk-forward gate, hash-pin promotion, manifest-bound datasets, one-look holdout, WIP limits, RETIRE as a first-class outcome);
  - the full-information research dataset (the family scoreboard that prices every candidate);
  - honest-statistics tooling (cluster bootstrap, Holm/Bonferroni, anytime-valid monitors).

---

## 2. Catalogue of ML lanes and models

### 2.1 Era timeline

| Window (2026) | Era | Validation standard in force | Representative verdict |
|---|---|---|---|
| ~May 12 – May 31 | V7.7–V7.14: SBR reject model, PS4d support models, 300-label gate (ML00–ML23) | random/stratified splits; a 25% chronological tail kept as a "diagnostic" | reject live-eligible (AUC 0.93); accepted/exit blocked by label count and negative Brier skill |
| May 30 – Jun 9 | V8.0–V8.7: ORCH V2 EV ranker; ML enters as a bounded p_win expert (OR05) | ML18-c/d **stratified CV became the promotion metric** | accepted-trade promoted Jun 7 on stratified CV, parked Jun 9 by the chronological re-gate |
| Jun 9 – Jun 12 | V8.7–V8.9 rebuild: ML24–ML28 | **ML26 purged walk-forward** (purge 480 min, embargo 60 min); stratified CV banned for promotion | only a 1-feature bucket model passed; all logistic and timing challengers failed |
| Jun 17 – Jul 1 | usefulness audit; RB6 skip-selectivity; S39 entry disproofs | chronological, plus consumer-population replays | reject 0 live actions; skip degenerate; ML probability cannot separate winners at entry |
| Jul 15 – Jul 28 | V8.23–V8.33: wiring audit; ML35 controller; ML36/ML37 contracts; **SHA-pin promotion** | lineage-grouped, purged, label-horizon purge, untouched holdout, train/serve parity | every lane HOLD; reject quarantined |
| Aug – Oct 4 | V9.x: collection under a rarely-trading strategy | unchanged frozen exams | ML39 RETIRED; ML36 short of winners; ML37 zero yield |

### 2.2 Lane index ML00–ML39

"Kind" codes:
- **M** = trained or evaluated a predictive model
- **D** = dataset or labels
- **G** = validation or promotion gate
- **P** = plumbing or contract
- **R** = rule-based replay or filter (not ML)
- **X** = proposal only

Sources: `VAULT/_archive/2026-06-28/SPRINTS_full.md` (303–358), the vault ML pages and `MIRROR/PRL/REPORTS/latest_ml*.md`. All rows are PROVEN as descriptions; outcomes are as cited.

| Lane | Kind | What it did | Outcome |
|---|---|---|---|
| ML00 | G | Standardized the accepted/closed-trade promotion gate at 300 labels | gate synced; no live change |
| ML01 | P/D | Fixed archive versioning: the repo directory had been counted as a bot version, **inflating label counts** | true count fell to 210/300; canary AUC 0.638, not live |
| ML02 | P | Stable accepted-trade artifact contract (`sbr.ml.accepted_trade_support.v1`) | contract landed; `model_unavailable` |
| ML03 | R | Replay parity refresh | not ML |
| ML04 | D/M | Forward shadow watch; **fixed a label-wiring defect** (ledger gross P&L treated as net) | after the fix: Brier skill −0.1671, AUC 0.4716 |
| ML05 | G | Promotion pack | reject stayed live (AUC 0.9457); accepted not promotable |
| ML06 | P/D | Preserved reject-reason attribution in training rows | data integrity |
| ML07 | R | PSYCH-veto overfilter replay | veto kept |
| ML08 | R | PS6-c verdict packs | collect more |
| ML09 | R | TP / PS4e replay expansion | no broad retune |
| ML10 | M | Accepted-trade feature-rescue analyzer | best Brier skill −0.0406; logistic probe AUC 0.6067 but Brier skill −0.6263 (ranking without calibration) |
| ML11 | M | Exit-timing support model contract | refused: 208/300, Brier skill −0.1073, AUC 0.4898 |
| ML12 | R | VBRK low-ATR hard filter | rule, not ML |
| ML13 | R | Missed-move entry alignment pack | partly folded into ML15/16 |
| ML14 | P | Post-crash integrity refresh | no live action |
| ML15 | R | PS6 (change-point regime) entry rescue promotion | rule promotion; forward watch |
| ML16 | R | ML health / opportunity root-cause pack; ML16-b TP/PS6 penalty replay | exit-only sensitivity; no relief patch |
| ML17 | R | SFOL bad-entry replay (n = 8) | not strong enough |
| ML18 | G | a/b: degenerate-split metric gate (minority ≥ 10); c/d: **stratified CV as promotion metric** | c/d later **superseded** (leaky) |
| ML19 | G | ML19-a: exit-timing stratified 3-fold split | 319/300, Brier skill −0.013, AUC 0.5266, refused |
| ML20 | X | P5 macro/news join for missed moves | queued P3 |
| ML21 | P | Override safety: stale unsafe knobs reset | not ML |
| ML22 | P | Accepted-trade count truth (central feed authority) | plumbing |
| ML23 | P | Canonical ML feed integrity guard | report-only guard, still running |
| ML24 | D | Raw-log evidence map: what the rebuild may eat (old trades = context only; shadow scores = junk) | adopted as doctrine |
| ML24-a | G | Accepted-trade chronological contract, fail-closed | parked the June 7 promotion |
| ML25 | D | Decision-time episode dataset: 602 rows / 28 windows, 47 features, 28 label columns | built; the clustering problem is quantified in §3.2 |
| ML26 | G | **Purged walk-forward gate** (480 min / 60 min) | the only promotion path from then on |
| ML27 | M | Champion/challenger: base rate, intensity bucket, 5- and 32-feature L2 logistic | 1-feature bucket "PASS" (provisional); both logistics FAIL |
| ML28 | M | Round-2 non-intensity timing challengers | all 6 FAIL |
| ML29 | X | Naive "last known probability" (LKP) baseline for every model | folded into ML28 |
| ML30 | X | Label provenance audit | mostly done inside ML24 |
| ML31 | X | Feature quality score | parked |
| ML32 | X | ML data-steward agent | picked "post-V8.9" |
| ML33 | X | Agent work-queue / skill pack | **declined: "overhead before edge"** |
| ML34 | X | Accepted/exit chronological rebuild | INFERRED: became ML36/ML37 |
| ML35 | G/P | Audit+-owned report-only **portfolio controller** (4,980 lines) | always emits promotion HOLD |
| ML36 | D/G | Accepted-trade decision-snapshot v2 + frozen exam + holdout registry | 128 groups, 109/19 → `INSUFFICIENT_DATA` |
| ML37 | D/G | Exit-landmark v2: one-step "exit now vs continue" advantage | 0 eligible rows from 54 closed trades |
| ML38 | M | Reject: diagnose or retire | posture, no skill |
| ML39 | M/G | Timing-geometry frozen exam | **RETIRED** 2026-09-27 |

**Count. INFERRED from the table above:**
- **M (trained or evaluated a model): 7 lanes.** ML04, ML10, ML11, ML27, ML28, ML38 and ML39. The reject and accepted-trade models themselves sat under ML05/ML38 and ML00–ML02.
- **R (rule-based, not ML): 9 lanes.** ML03, ML07, ML08, ML09, ML12, ML13, ML15, ML16 and ML17.
- **The rest:** gates, plumbing, datasets or proposals.

The "ML" label became a catch-all work-stream name. That obscured how little modelling was actually happening.

### 2.3 Model and lane cards

#### 2.3.1 SBR reject / trade-enablement model (`sbr.ml.reject_orch_v1`; ML05/ML38)

| Field | Content |
|---|---|
| Question | Was a quality-vetoed candidate actually "missed alpha" (worth trading) or a "good block"? PROVEN (`VAULT/ML/ml-reject-model.md`) |
| Target / label | `candidate_worth_trading_or_missed_alpha` vs `pass_or_block_was_correct`. Labels came from forward 60-minute outcomes and opportunity-miner / operator "missed" annotations. PROVEN (`MIRROR/…/latest_brain_ml_model_card.md`) |
| Features | V7.8.2: 57 features, including 11 one-hot categorical columns (tag, side, blocker family); now 51 numeric. Includes upstream quality and veto fields. PROVEN |
| Data volume | V7.7.8.1 canary 71 labels → V7.8.2 promoted model → 2026-07-16: 9,962 labels / **7,355 lineage groups** → today 21,317 trade-enablement labels (13,222/8,095), train 15,962 / test 5,329. PROVEN |
| Validation | Until 2026-07-15: **random stratified 75/25 row split**. PROVEN (`git show 4fcf785b^:sidecar/trade_quality/brain_ml_scorer.py`, `_train_pure_python_logistic` → `_stratified_split_indices(... test_size=0.25)` with `rng.shuffle`). After: newest-event holdout with connected lineage groups and a label-horizon purge |
| Metrics | Random split: AUC 0.9268 / Brier skill 0.5263 (V7.8.2); 0.9161/0.4682 (May 19); 0.9457/0.5259 (ML05); about 0.893/0.199 (June 17). **Chronological, lineage-purged: AUC 0.4662 / Brier skill 0.0071 (July 16); 0.5701/0.0347 (July 28); 0.5412/−0.0046 (October 4).** PROVEN |
| Consumer | ORCH score adjustment on quality-vetoed candidates only (`brain_ml_apply_only_quality_vetoed=True`) |
| Live usefulness | 0 adjusted rows in the audited V8.9.x sessions. The dominant failure mode was `ORCH_NO_INTENT` (610 of 814 V8.9.6 rows), which the model could not see. A no-intent consumer replay on 396 provenance-safe negatives scored **AUC 0.4488, Brier skill −0.3017**. PROVEN (`VAULT/ML/ml-usefulness-audit.md`) |
| Verdict | Quarantined (2026-07-16). ML38 posture: one falsification pass, then one pre-registered hypothesis or RETIRE. PROVEN |
| Why it failed | INFERRED, high confidence: (a) leakage. Adjacent telemetry rows of the same candidate and lineage were split across train and test, so the model recognized the event rather than predicting it. (b) Consumer/target mismatch. (c) Labels derived from hindsight miner windows (§3.4). (d) Auto-re-promotion. A May 19 fix re-promoted the artifact every cycle so it would not "go dark" at the 168-hour age wall, which made it self-authorizing |

#### 2.3.2 PS4d accepted-trade support (`sbr.ml.accepted_trade_support.v1`), plus the OR05 EV-ML expert

| Field | Content |
|---|---|
| Question | P(an accepted trade is profitable), per (tag, side, regime) cell, used as an EV p_win expert. PROVEN (`VAULT/ML/ps4d-accepted-trade.md`, `ev-ml-expert.md`) |
| Target | Closed trade net > 0. **Before ML04 the label used gross as net** (gross-positive, net-negative trades labelled positive). **Before the V8.17 LEDGER-TRUTH fix (2026-07-02) labels were TP-blind** (take-profit winners missing or mislabelled). PROVEN (`VAULT/ML/ml-feed-integrity-guard.md`) |
| Features | Cell prior, then an L2 logistic. The selected logistic used **45 numeric inputs absent from the live seam**; the live caller supplied 6 numeric fields plus categorical identity. Training also mixed in **519 terminal `ledger_closed_outcome` rows** (post-outcome fields). PROVEN (wiring audit 2026-07-15) |
| Data volume | 210 → 257 → 290 → 336 (June 7) → 865 rows (July) → 997 raw / 994 unique, labels 825/169 (October 4). Independent unit = trade, but 288 frozen legacy rows lack recoverable trade IDs. PROVEN |
| Validation | 25% chronological tail (degenerate: 1 win vs 65 losses → AUC = 43/65 = 0.6615 in *two different* artifacts); then ML18-c stratified 3-fold; now 5-fold stratified, with the chronological gate "missing". PROVEN (`VAULT/ML/ml18-metric-gate.md`, `MIRROR/…/latest_accepted_trade_support_model.json`) |
| Metrics, stratified | AUC 0.7171 / Brier skill +0.0730 (May 31); **0.7737 / +0.1130 (June 7, promoted)**; 0.7066 / +0.0904 (October 4). PROVEN |
| Metrics, chronological | AUC 0.4716 (after ML04); 0.4700; 0.4514; 0.4912; **0.504 / −0.10 (June 9)**; 0.5166 (June 17); 0.494 / −0.061 (ML04 watch). PROVEN |
| Other defects | (a) Selected-model metrics were taken from a *sibling* cell-prior model. (b) The tilt was centred on p = 0.5 while the base rate was about 12%, so **every cell got a negative tilt**; fixed by OR05-b baseline centring. (c) The per-cell support floor was **inert**: the consumer received the *global* training count (e.g. 356) for every cell. PROVEN (wiring audit; `REPO/config.py` 2937–2962) |
| Entry usefulness | S39: winners and losers are indistinguishable at entry by ML probability (and by EV, mode confidence and MTF). The best pooled trade (+92 bps) carried all 5 doubt flags, including ps4d ≤ 0.30. PROVEN (`VAULT/Research/entry-side-disproofs.md`). S183: untestable as a trend input; `model_unavailable` on almost every row (7/7). PROVEN |
| Verdict | `model_unavailable`, `live_eligible=False`. Blockers: `chronological_gate_missing`, `unserved_model_features=45`, `missing_training_data_contract`. PROVEN (October 4 artifact) |
| Why | (INFERRED) leakage; training–serving skew; label corruption; and a population (the scalp-exit era) with too few winners to learn from |

#### 2.3.3 PS4d exit-timing / ML11 / ML19 (`sbr.ml.exit_timing_support.v1`)

| Field | Content |
|---|---|
| Question | P(adverse give-back from this moment forward); high = close now. PROVEN (`VAULT/ML/ps4d-exit-timing.md`) |
| Target actually trained | **Final trade outcome per cell**: a cell prior on final sign, not a moment-by-moment hazard. PROVEN (wiring audit: "a final loss classifier, not a valid exit-timing model") |
| Data | 208 labels (6 of 10 required SIDECAR_EXIT rows) → 319 → 837 outcomes → 966 rows (163/803) today. PROVEN |
| Metrics | Chronological: AUC 0.4898, then 0.5475 (June 17), 0.5761 (July 16, 628/209 split), **0.5194 / Brier skill −0.0083 (October 4)**. Stratified 3-fold on the same October data: **AUC 0.609 / Brier skill +0.022**. PROVEN (`MIRROR/…/latest_exit_timing_support_model.json`) |
| Verdict | Never live (`ps4d_exit_orch_enable=False`). Parked as `PARKED_WRONG_TARGET`; replaced by ML37. PROVEN |
| Why | Wrong target for the decision. Shuffled metrics were again rosier than chronological ones (the gap persists in today's data). Labels were starved: zero SIDECAR_EXIT labels existed when the lane was started (the PS4c producer was off) |

#### 2.3.4 ML24–ML28: the June rebuild (dataset, gate, challengers)

| Field | Content |
|---|---|
| ML24 doctrine | Features come from raw per-version logs at decision time; labels come from the forward price path (a crossing ladder); old pipeline trades are **context only** (selection-biased, broken exit shape); shadow-score CSVs of no-skill models are **junk-for-rebuild**. Raw sources: 43,095 HB, 10,769 MTF_BIAS, 21,544 PSYCH, 5,381 OU, 3,585 Hawkes, 43,081 PS6 rows (June 2–10). PROVEN (`MIRROR/PRL/REPORTS/latest_ml24_evidence_map.md`) |
| ML25 dataset | 602 decision points across **28 approved MTF windows** (June 2–11). 47 features, freshness-gated (stale = blank, never forward-filled). 28 label columns, so any stop/target/hold geometry can be relabelled. Primary label (stop 50 / target 120 / hold 240 min): stop 370, target 220, time 12. Opportunity-miner windows joined **as labels only**: 123 windows, 62 overlapped by an MTF window, 29 side-matched. PROVEN (`latest_ml25_episode_dataset.md`) |
| ML26 gate | Expanding chronological folds; purge 480 min; embargo 60 min; model-agnostic `fit_fn → predict_fn`. Verdicts PASS / FAIL / INSUFFICIENT_DATA / DEGENERATE. Bars: pooled out-of-sample Brier skill > 0 vs train base rate, AUC ≥ 0.55, positive skill in ≥ half the folds, later **fold-mean AUC ≥ 0.55**. Anti-regression test: shuffled CV scored near-perfect AUC in a time-leaky synthetic world, while the gate rejected it. PROVEN (`VAULT/ML/walk-forward-gate.md`, `Research/ml26-walk-forward.md`) |
| ML26 demo | 1-feature frequency model, 542 rows, 4 folds, 433 out-of-sample rows: Brier skill +0.0594, **pooled AUC 0.712 vs fold-mean 0.579**. Fold base rates drifted 0.68 → 0.63 → 0.59 → 0.49; fold 4 alone had skill +0.251 (others +0.004 to +0.007). PROVEN (`latest_ml26_walkforward_gate.md`) |
| ML27 | 472 out-of-sample rows. **Base-rate constant: pooled AUC 0.754, fold-mean 0.500 (FAIL)**, which exposed the pooling artifact. Intensity bucket: Brier skill +0.0926, AUC 0.743/0.609, per-fold skill +0.01/+0.01/**−0.10**/**+0.58** ("PASS", provisional, crash-week-dominated). Logistic 5-feature: −0.2812; **logistic 32-feature: −0.2345**. PROVEN (`latest_ml27_champion_challenger.md`). The vault page quotes an earlier run (+0.059 / 0.579); the report is newer |
| ML28 | Six non-intensity challengers (window age, distance from onset, volatility, hour, logistic timing) all FAIL. The served population (rows satisfying the live OX02 gate) was **n = 44**, too small to examine. PROVEN (`latest_ml28_round2.md`) |
| Verdict | Nothing shipped. The only "signal" was the MTF intensity already used by a rule gate. PROVEN |
| Lessons | (a) Pooled out-of-sample AUC across folds with drifting base rates rewards a constant. (b) More features overfit about 300-row train folds. (c) One regime fold can carry the whole result. (d) Always size the *served* population, not the research population |

#### 2.3.5 ML35: Audit+ ML portfolio controller (`ml_improvement_loop.py`)

- **PROVEN** (`VAULT/ML/ml-improvement-loop.md`):
  - A report-only controller (4,980 lines) inside the 3-hourly Audit+ job.
  - Stage chain: `MODELABILITY → DATA CONTRACT → BASELINES → GROUP-PURGED OOS → FORWARD SHADOW → PIN REVIEW → BOUNDED CANARY → RETAIN/ROLLBACK/RETIRE`.
  - **WIP limit: one model lane plus one data lane.**
  - Every lane must freeze, before its holdout: served decision and target; independent group, horizon, purge and censoring; known-at schema and train/serve parity; baselines, metrics, trial budget and kill bars; consumer, expiry, version, SHA pin and rollback knob.
  - It always emits promotion `HOLD` and cannot train, pin, or change knobs or state.
- **PROVEN cost:** it needed Sprint #80 (same-cycle guard capture, atomic pointers, whole-epoch SHA) and Sprint #90 (bundle validation) to stop tearing on mixed-generation artifacts. One incident was a 29-second race between the model and the guard.
- **INFERRED:** The *design* is excellent and portable in spirit. The *implementation* was a hash-epoch machine whose main output, for its entire life, was "HOLD, keep collecting". It is a governance layer built before any candidate deserved governing.

#### 2.3.6 ML36: accepted-trade decision snapshot v2

| Field | Content |
|---|---|
| Question | Same as PS4d accepted-trade, rebuilt correctly. PROVEN |
| Contract | One immutable entry-time feature row per filled canonical trade (V8.21+); outcomes in a separately hashed table; censors, manifest and an **append-only holdout registry**; shared categorical normalization with the serving consumer; unfilled attempts excluded from the denominator; open trades are pending inventory, not labels. PROVEN |
| Exam (frozen) | Train prevalence vs empirical-Bayes cell prior vs L2 logistic; 4 canonical-group purged expanding folds; exact label-interval purge; 1-hour embargo; 13-hour decision gap; an **untouched 20-trade holdout**. Bars: ≥ 60 groups, ≥ 20 per class, ≥ 20 pooled out-of-sample groups, ≥ 10 minority groups, pooled AUC ≥ 0.60, fold-mean AUC ≥ 0.55, positive Brier skill, a positive-skill fold majority, zero group/temporal overlap. **One-look governance:** opening binds membership, data, exam and builder SHAs; changed code needs a disjoint future cohort. PROVEN |
| Data over time | 22 groups (18/4, July 25) → 24 (19/5, July 28) → **128 groups, labels 109/19 (October 4)**. PROVEN (`MIRROR/…/latest_ml_improvement_loop.md`) |
| Verdict | `INSUFFICIENT_DATA`: 19 < 20 winners. No fit; holdout sealed. PROVEN |
| Why stalled | Evidence starvation by construction. A strategy with a 15% net win rate produces about 1 winner per 6–7 trades. INFERRED: 128 trades in about 10 weeks still had too few winners. **Correct governance, impossible economics.** |

#### 2.3.7 ML37: exit landmark v2 ("trigger exit now" vs "continue")

| Field | Content |
|---|---|
| Question | At each 60-second landmark while in position: would exiting now beat the observed continuation under the live exit policy? PROVEN |
| Target | `Y_t = U(simulated TRIGGER_ML_EXIT_NOW at t) − U(observed continuation from t)`, in bps per remaining notional; a 2 bps band gives TRIGGER / INDIFFERENT / CONTINUE; fees cancel across arms. PROVEN (`ml-improvement-loop.md` "Mathematical contract") |
| Data contract | Extremely strict: exact fill lineage, maker-wait/fallback quote path, contiguous L0001→terminal cadence, active geometry ownership, and builder plus evaluator SHAs. Any gap censors the whole trade. PROVEN |
| Bars | ≥ 50 independent trades, a 20-trade untouched holdout, ≥ 10 groups per class; baselines are never-trigger, first-landmark, fixed give-back and a shrunken hazard. PROVEN |
| Yield | 1,827 theoretical landmarks, 0 eligible (July 16). 5 V9.6 trades, 0 usable (an isolated-margin fill query hit the cross-margin account). **October 4: producer revision v2.3 (16 producer versions); 54 post-deployment closed trades accounted, 0 structured rows, 0 eligible landmarks; 2,411 candidate rows across 64 trades; 2,323 theoretical landmarks censored.** PROVEN (`MIRROR/PRL/REPORTS/latest_ml37_landmark_data.md`, `latest_ml_improvement_loop.md`) |
| Code | `exit_landmark_research.py` 6,638 lines, `exit_landmark_evidence_v2.py` 2,714, `ml37_fill_evidence.py` 283, plus a producer. PROVEN (`wc -l`) |
| Verdict | P1 "repair forward producer zero yield". Never examined. PROVEN |
| Why stalled | INFERRED: the right target and the right method, but the data contract was a *new instrumentation project* bolted onto a live execution path in flux (16 producer revisions), so its yield stayed zero. Counterfactual exit pricing from bars (family-scoreboard style) would have produced an approximate dataset immediately |

#### 2.3.8 ML39: timing-geometry frozen exam (`timing-geometry-v1`)

| Field | Content |
|---|---|
| Question | Does a timing score separate profitable entry moments under the ride contract? PROVEN |
| Label | `outcome_net_bps > 0` under the frozen ride contract, net of 30 bps. Independent unit = first matured, conflict-free row per opportunity lineage; 12-hour embargo at the half split. PROVEN (`MIRROR/PRL/ML_ARCHIVE/latest_ml39_timing_frozen_exam_result_v1.json`) |
| Trigger history | July 28: 550 scores / 381 graded rows / **52 independent windows** (low bucket 82 rows = 7 windows; high bucket 2 rows = 0 windows). Bar: ≥ 150 windows or ≥ 30 low-bucket windows. September 26: bar met (270 / 47), but blocked by lineage WARN (1,959 of 2,825 unresolved). PROVEN |
| Exam (September 27) | 213 independent windows (halves 106/106). **AUC 0.599 (halves 0.51 / 0.677), Brier skill −0.006, high bucket n = 0**, prevalence 0.249, mean net −41.5 bps. Inverted score: bucket n = 160, net −42.3. Retain bars included a day-clustered 90% AUC lower bound > 0.5 in **both** halves. PROVEN |
| Verdict | **RETIRED**, preserved as a do-not-repeat control. PROVEN |
| Lesson | A seemingly decent pooled AUC (0.60) hid a half at 0.51, no calibration skill and an empty action bucket. Only a pre-registered multi-bar exam caught it. 381 rows were really 52 windows. PROVEN |

#### 2.3.9 RB6 ML-skip selectivity (`ml_skip_selectivity_replay.py`, now deleted)

- **PROVEN** (`MIRROR/PRL/REPORTS/latest_ml_skip_selectivity_replay.md`):
  - 606 accepted and closed rows, base net −27,603 bps.
  - **Every ml_prob decile lost** (−31.1 to −54.9 bps on average); the top decile made −31.1.
  - The best training threshold kept **2%** of trades on the test set.
- **Verdict:** `REJECT_DEGENERATE`: "stop trading, not selectivity".
- **Lesson. PROVEN principle, INFERRED general:** a filter model needs a positive-net subset to select. Measure the best achievable decile *before* building the model.

#### 2.3.10 Meta-label corpus (`meta_label_builder.py`)

- **PROVEN** (`MIRROR/PRL/ML_ARCHIVE/latest_meta_label_report.md`; `REPO/sidecar/trade_quality/meta_label_builder.py` 129–196):
  - 165,360 rows. Triple-barrier upper 15 bps / lower 20 bps.
  - `candidate_worth_taking` 44,308 positive / 11,538 negative.
  - The dominant positive source is `missed_alpha_or_operator_missed` (41,912 rows). Those labels are driven by `best_net_bps_60m`, **the best price reached within 60 minutes**.
  - Triple-barrier `unknown` 131,866; `ambiguous_both` 2,795: both barriers were touched and **the path order is unknown**.
- **INFERRED:**
  - The upper barrier (15 bps) is below the round-trip cost (16–30 bps).
  - "Best price within 60 minutes" is a hindsight peak, not an achievable exit.
  - So a 79% "worth taking" rate sits in a bot whose real trades lost 64% of the time (`01_…` §4).
  - These labels encode hindsight, not tradability.
- **PROVEN:** ML24 classified it as REVIEW-LATER; **it is still regenerated each brain-review cycle with no consumer.**

#### 2.3.11 Doubt-gated shadow advisor (`doubt_shadow_advisor.py`)

- **PROVEN** (`MIRROR/PRL/ML_ARCHIVE/latest_doubt_shadow_advisor.md`):
  - 165,360 rows. It reports "medium/high shadow advice lift **+34,689 bps** total" over 107,817 rows (+0.32 bps average).
  - The top "help" rows are **consecutive one-minute rows of the same event**: 22:34:10 and 22:35:10 both SFOL/sell/CHOP, about +269 bps each; three DIP/sell/CHOP rows at 06:04–06:06.
- **INFERRED:** The total sums correlated row-level counterfactual deltas, so it is not an independent-unit estimate. ML24 called the CSV **JUNK-FOR-REBUILD**, yet it is still produced.

#### 2.3.12 Input and advisor meters (not ML models, but ML's feature-selection front end)

- **OX-R2 advisor scoreboard. PROVEN** (`VAULT/Research/oxr2-advisor-scoreboard.md`):
  - Each ML25 feature was graded alone through the walk-forward gate (5-quantile buckets).
  - Only the MTF compass had positive out-of-sample entry skill: `mtf_1h_adx` about +0.037, `mtf_intensity` about +0.025. OU was the worst, about −0.04.
- **`input_signal_meter.py` (S171). PROVEN** (`VAULT/Research/s171-noise-study.md`):
  - 19,462 telemetry samples, spaced one horizon apart so none overlap; Spearman IC overall and by half.
  - A **Bonferroni z ≈ 3.08 for 24 tests** was added *after a random synthetic input passed the uncorrected rule*.
  - Only the regime DMI direction cleared, and it was **contrarian** at 15 minutes (IC −0.14, z 3.28, −2.8 bps). Everything else was noise.
- **S183 trend inputs. PROVEN** (`VAULT/Research/s183-trend-input-signals.md`): 7 pre-registered signals tested on 485 episodes (20 days). None passed. ML probability was untestable.

### 2.4 Footprint

- **PROVEN** (`git ls-files` filename match, 2026-10-04): 21 ML-named source modules with 30,866 lines; 20 ML-named test files with 16,786 lines. The match is broad (e.g. it includes `input_signal_meter.py`), so treat both as approximate.
- **PROVEN** (`du`): the mirror's `PRL/ML_ARCHIVE` is 558 MB.
- **PROVEN** (`VAULT/ML/ml-archive.md`): on May 19, 807 archive collision copies were pruned (160 → 132 MB).
- **PROVEN:** Deleted in the S177 cleanup (git history): `sidecar/ml_rebuild/{walk_forward_gate,episode_dataset,champion_challenger,ml28_round2}.py`, `ml_skip_selectivity_replay.py`, `ml_usefulness_audit.py`, and their tests. **The ML26 gate code no longer exists in the tree. Recover it from git history if porting.**

---

## 3. Failure taxonomy

Each failure lists its mechanism, the V1 evidence, what it cost, and the control that finally caught it.

### 3.1 F1: Leakage through shuffled or stratified cross-validation

**Mechanism.** Rows close in time share the market state, the candidate lineage and often the label. A random split puts near-duplicates in both train and test, so the model scores by recognition.

**Evidence:**

| Model | Shuffled / stratified | Chronological / purged | Source |
|---|---|---|---|
| Reject | AUC 0.9268, Brier skill 0.5263 | AUC 0.4662, Brier skill 0.0071 | `ml-reject-model.md`; wiring audit. PROVEN |
| Accepted-trade | AUC 0.7737, Brier skill +0.1130 (June 7) | AUC 0.504, Brier skill −0.10 (June 9) | `REPO/config.py` 2939–2947, 3717. PROVEN |
| Accepted-trade (June 17) | about 0.76 | 0.5166 | `ml-usefulness-audit.md`, `ml-reinvention-directive.md`. PROVEN |
| Exit-timing (October 4) | AUC 0.609, Brier skill +0.022 | AUC 0.5194, Brier skill −0.0083 | `MIRROR/…/latest_exit_timing_support_model.json`. PROVEN |
| Synthetic | near-perfect AUC | rejected | ML26 anti-regression test. PROVEN |

- **Cost. PROVEN:** two live promotions on false skill; months of "eligible" status driving agenda items and meetings.
- **The trap had a respectable origin. PROVEN** (`VAULT/Archive/ml18-stratified-validation.md`):
  - ML18-c adopted stratified CV to *fix* a real problem: the chronological tail had one minority row.
  - The fix for thin data became the leak.
  - The right answer was "not enough data yet", not "change the splitter".
- **Caught by:** ML24-a / V8.7 F2 (the chronological re-gate), then ML26, then lineage-grouped purges (V8.23).

### 3.2 F2: Correlated rows counted as independent evidence

**Mechanism.** Many decision rows per market episode give a row count far above the independent count. Intervals shrink falsely, and any row-level metric (AUC, sums of bps) is dominated by the few episodes with many rows.

**Evidence:**
- **PROVEN** (`ml25_episode_dataset.md`, `ml-improvement-loop.md`): ML25 had 602 rows and **28 windows**. ML39 had 381 graded rows and **52 windows**; then 213 independent windows at exam time. S183 had 485 rows and **20 days**.
- **PROVEN, new recomputation** (Appendix A, on the ML25 artifact copy with SHA prefix `40551a6fcecb6ad9`, target vs stop, 590 rows):

| Measure | Value |
|---|---|
| Rows / windows | 590 / 28 |
| Rows per window: min / median / max | 1 / 15 / **109** |
| Windows where every row has the same outcome | **16 of 28** |
| Target rate | 0.373 |
| Row-level bootstrap 95% CI | 0.332 … 0.414 (width 0.082) |
| Window-cluster bootstrap 95% CI | **0.201 … 0.487 (width 0.286)** |
| Design effect (variance ratio) | **about 13** → effective n about **46** |
| Intra-window correlation (ANOVA ICC) | 0.27 |

- **INFERRED:** 602 rows carried roughly the information of 46 independent observations. Any per-fold metric on about 100 test rows was effectively measuring 2–5 windows. That is why ML27's single fold (+0.58 skill) could carry a "PASS".
- **PROVEN:** The same pattern appeared in the doubt advisor's +34,689 bps sum (§2.3.11).
- **Caught by:** ML35 per-model independent groups; ML36/ML39 group bars; `study_stats` day-cluster bootstrap (S183).

### 3.3 F3: Positives-only and hindsight labels

**Evidence:**
- **PROVEN** (`ml-usefulness-audit.md`): no-intent rows: **29,962 rows, 5,615 positive labels, 0 negative labels**. A model cannot be trained or evaluated on a one-class target. A provenance pass then found 441 safe negatives; on 396 joined negatives the reject model scored AUC 0.4488.
- **PROVEN:** Miner windows are retrospective: "big move happened". ML25 correctly used them as labels only. But S171: "at every beat where an entry was possible, entering lost on average." **The miner labels a window as missed when no realizable entry inside it was profitable.**
- **PROVEN code, INFERRED effect:** the meta-label `missed_alpha` uses the 60-minute best excursion (§2.3.10).
- **Lesson. INFERRED:** label from an executable policy (enter at the next tradable price, exit by a fixed rule, net of cost), never from the path's extreme.

### 3.4 F4: Training–serving skew

**Evidence:**
- **PROVEN** (wiring audit; S173): 45 numeric features in the accepted-trade logistic were not available at the live seam; the live caller passed 6. So the deployed model would have scored on mostly imputed or default inputs. Sculley et al. (2015) and Breck et al. (2017) both name this failure class.
- **PROVEN:** core decision features were about 2.3% covered in the central corpus (`atrp_bps`, `edge_bps`, `orch_score`, `quality_score`, `tp1_bps`); `advisor_disagreement_score` was about 20% (`ml-usefulness-audit.md`).
- **PROVEN:** fixed later by shared categorical normalization (ML36), exact serving-feature scope in the promotion contract, and a consumer that rejects a model whose feature set is not exactly served.

### 3.5 F5: Consumer/target mismatch, or a model with nothing to act on

**Evidence:**
- **PROVEN:** The reject model acted only on quality-vetoed candidates, while about 75% of V8.9.6 rows (610 of 814) were `ORCH_NO_INTENT`. Across later versions, **89% of decisions had no worker intent at all** (S171). Result: loaded every cycle, 0 actions.
- **PROVEN:** The exit-timing model predicted final trade sign, but the consumer needed "exit now?". ML28's target population (OX02-gated entries) was 44 rows.
- **INFERRED:** "Decision-first": start from the decision the consumer takes, its frequency and its population, and only then define the target.

### 3.6 F6: Label corruption from ledger and accounting defects

**Evidence. All PROVEN** (`ps4d-accepted-trade.md`, `ml-feed-integrity-guard.md`, `ml-archive.md`, `01_…` §1):
- ML04: gross P&L used as net. Gross-positive, net-negative trades became positive labels.
- V8.17: all labels before 2026-07-02 were **TP-blind**. Take-profit winners were missing or mislabelled, because the reader saw only the last `EXIT_DONE` leg. The pooled win rate was understated (5% → 9% after correction).
- ML01: the repo directory was counted as an archived bot version, inflating label counts.
- MFE corrupt on 35 of 353 trades.
- 288 frozen legacy closed rows lack recoverable trade IDs.
- Fee basis changed four times (40 → 30 → 20 → 16 bps), so "net" labels are not comparable across eras.

**Lesson. PROVEN by consequence:** ML labels inherit every accounting bug. Labels must be built from the reconciled, exact-fill ledger, with grouped lifecycle (partial TPs plus final exit) and an explicit, versioned cost model.

### 3.7 F7: Evidence starvation (models that need trades from a bot that cannot trade)

**Evidence:**
- **PROVEN** (S173): the ORCH ranker learned only from closed trades, and none of its 72 cells could clear the break-even act floor. That created an *absorbing* no-trade state. The ML lanes needed 50–60 new filled trades and could not progress.
- **PROVEN:** after the operator's "trade to learn" period, ML36 reached 128 groups but only 19 winners. ML37 got 0 rows from 54 trades.
- **INFERRED:** In a liquid market, direction and exit outcomes are observable for *every candidate, taken or not* (S173's full-information argument; off-policy evaluation per Dudík et al. 2011). Building ML datasets only from filled trades discarded most of the available evidence and made the ML programme hostage to the strategy's trade rate.

### 3.8 F8: Plumbing and compute cost without a consumer ("pipeline jungle")

**Evidence:**
- **PROVEN** (`REPO/config.py` 2265–2280; `VAULT/versions/V9.35.md`):
  - `brain_review_ml` used **554 of about 640 agent-minutes a day (85%)**: up to 1,705 s per run against a 1,800 s timeout, 22 runs a day, while every model it produced was parked.
  - Inside it, `advanced_research_lab` took **1,150 of 1,469 s (78%)** while nothing consumed it.
- **PROVEN** (S173): it rewrote a ~720 KB dependency audit every hour.
- **PROVEN** (`ml-improvement-loop.md`): ML35/ML36/ML37 governance needed multiple sprints of hash-epoch hardening: same-cycle guard capture, atomic pointers, rejecting JSON key-order as semantic order, and stamped-write races.
- **PROVEN:** The meta-label, doubt-advisor and research-lab outputs are still regenerated over 165,360 rows with no consumer (§2.3.10–11).
- **Lesson. INFERRED, consistent with Sculley et al. 2015:** a pipeline's cost is paid every cycle; its value is zero until a consumer reads it. V1 learned to *measure* this (S173 agent-value ledger) only after months of cost.

### 3.9 F9: Artifact self-authorization

**Evidence:**
- **PROVEN** (`promotion-rule.md`, `walk-forward-gate.md`, `REPO/config.py` 2079–2082):
  - Artifacts carried their own `live_eligible` / `live_orch_eligible` flags, written by the trainer.
  - A May 19 fix made the reject model **auto-re-promote every brain-review cycle** so it would not age out.
  - V8.15.1 showed `live_eligible=True` for a model whose entry use S39 had disproved.
- **Fix. PROVEN:** consumers now require a separately reviewed canonical artifact SHA-256 in config (`brain_ml_approved_artifact_sha256`, `ps4d_at_approved_artifact_sha256`, `ps4d_exit_approved_artifact_sha256`). A blank pin fails closed, and routine trainers never write the pin.

### 3.10 F10: Metric artifacts and mis-attribution

All PROVEN:
- **Degenerate splits:** the chronological tail had 1 minority row. AUC = 43/65 = 0.6615 appeared in two unrelated artifacts. Fix: minority ≥ 10 rows (`ml18-metric-gate.md`).
- **Pooled AUC across drifting folds:** a constant base-rate predictor scored pooled AUC 0.754 (fold-mean 0.500). Fix: a fold-mean AUC bar (`walk-forward-gate.md`).
- **Sibling metrics:** the selected logistic carried the cell-prior's chronological metrics (wiring audit).
- **Ranking without calibration:** ML10 logistic AUC 0.6067 with Brier skill −0.6263.
- **Global support counted as per-cell support:** this made the per-cell floor inert (config F3).
- **Centring error:** a tilt centred on 0.5 with a 12% base rate penalized every cell (OR05-b).

### 3.11 F11: Era dependence, regime concentration and tape reuse

All PROVEN:
- **ML27:** fold 4 (crash week) skill +0.58; folds 1–3 +0.01/+0.01/−0.10.
- **ML39:** halves AUC 0.51 vs 0.677.
- **Hold-to-target:** +69…+83 bps on the June tape, −47.8 on the July tape (`01_…`).
- **S183:** 28 hypotheses on one 4-month tape; about 1.4 false passes expected at 5%.
- **S170:** the "tail-exit" family effect was mostly a +15% ETH rally.

**Lesson. INFERRED:** report every result per regime and per chronological half. Count every test run on a tape (White 2000; Bailey et al. 2017).

### 3.12 F12: Governance that outran the science

- **PROVEN:** By the end, V1 had a beautiful promotion pipeline (eight stages, SHA pins, one-look holdouts, WIP limits) and **no candidate that ever reached stage 4 with real data**.
- **PROVEN:** The ML loop's agenda rows had to be typed (`ACTION`/`INFO`/`POSTURE`) because retrospective metadata "aged forever as ml:advice and monopolized next_sprint" (wiring audit).
- **INFERRED:** Governance is necessary, but it should scale with the candidate's maturity. Version 1 of the governance should be one page: a frozen exam and a registry row. Hash-epoch machinery belongs only at the point of live promotion.

### 3.13 Summary table

| # | Failure | Cost in V1 | Master prompt rule it confirms | Velocity control (§5) |
|---|---|---|---|---|
| F1 | Shuffled/stratified CV leakage | two false promotions | §19, §38 | V3, V4 |
| F2 | Correlated rows as independent | false precision; single-fold "passes" | §19, §35 | V2 |
| F3 | Positives-only / hindsight labels | untrainable targets; inflated "missed alpha" | §17 | T2, T3 |
| F4 | Training–serving skew | 45 of the model's features unserved | §18, §51 | F2, P3 |
| F5 | Consumer/target mismatch | 0 live actions from a loaded model | §17, §36 | T1 |
| F6 | Label corruption from accounting | months of mislabelled corpora | §17, §51 | T4 |
| F7 | Evidence starvation | ML36/37 never examinable | §16, §36 | D1, D2 |
| F8 | Pipeline without consumer | 85% of agent compute | §72 | C1, C2 |
| F9 | Artifact self-authorization | auto-re-promotion | §20 | P4 |
| F10 | Metric artifacts | false "PASS" signals | §35 | V5 |
| F11 | Era/regime dependence, tape reuse | era artefacts promoted as findings | §38, §39, §50 | V6, M2 |
| F12 | Governance before science | sprints spent on HOLD machinery | §72 | C3 |

---

## 4. What worked

| Practice | Evidence that it worked | Why it matters for Velocity |
|---|---|---|
| **Purged, embargoed walk-forward gate (ML26)**: expanding folds, purge ≥ label horizon (480 min), 60-minute embargo, Brier skill vs train base rate, AUC ≥ 0.55, positive skill in ≥ half the folds, **fold-mean AUC ≥ 0.55** | Rejected the leaky models; the anti-regression test caught synthetic time leakage; the fold-mean rule caught the constant-predictor pooling artifact. PROVEN (`walk-forward-gate.md`, `latest_ml27_champion_challenger.md`) | the core of master prompt §19/§38; port the *rules*, and recover the code from git if useful |
| **Promotion-pin separation**: the consumer requires a reviewed SHA-256 in config; blank fails closed; trainers can never write it | Ended artifact self-authorization (F9). PROVEN (`promotion-rule.md`) | registry `deployment_status` must be set by a release action, never by training (§20) |
| **Manifest-bound datasets and separate feature/outcome tables (ML36)** | Zero duplicate or future fields; shared categorical normalization train ↔ serve; open trades as pending inventory. PROVEN | point-in-time feature store (§15, §18, §51) |
| **Append-only holdout registry and one-look exams** | Overlapping or reused holdouts fail closed; changed code needs a disjoint future cohort. PROVEN | "do not repeatedly tune against the final holdout" (§38) |
| **ML24 evidence map**: old pipeline trades are context only; shadow scores of no-skill models are junk; labels come from the price path | Stopped circular training on the old pipeline's own choices. PROVEN | a dataset-provenance table before any model (§17, §51) |
| **Group-first splitting and independent-unit bars** (ML35/36/39) | ML39's frozen exam with day-clustered, both-halves bars correctly RETIRED a pooled-AUC-0.60 model. PROVEN | cluster by date, weekly run and industry (§6) |
| **Counterfactual full-information pricing of every candidate** (S173 family scoreboard; S171 worker-refusal grader) | Broke the S173 no-trade lock analytically; showed refusals "earn" (719 independent episodes); priced the ride challenger on every episode and its mirror. PROVEN | the primary research dataset: every SI2601 candidate priced every day, traded or not (`01_…` R3) |
| **`input_signal_meter` with non-overlapping samples and Bonferroni** | Caught a random synthetic input passing an uncorrected rule; graded 6 of 7 advisor inputs as noise and the 7th (regime DMI) as contrarian and below cost. PROVEN | feature screening with family-wise correction before any model (§18) |
| **Baselines inside the exam**: prevalence, empirical-Bayes cell prior, L2 logistic, LKP | ML27: the 1-feature bucket beat both logistics, and complexity overfit. PROVEN | §16 "begin with strong baselines"; §36 |
| **Honest RETIRE / REJECT decisions** | ML39 RETIRED with a preserved exam; RB6 REJECT_DEGENERATE; ML28 FAIL; ML33 declined ("overhead before edge"). PROVEN | a `RETIRED` registry state plus a dead-end registry (`01_…` §13.2) |
| **WIP limit: one model lane plus one data lane** | Kept ML35 from running parallel half-built lanes. PROVEN | a session-sized research budget |
| **Bounded advisory doctrine**: ML may only tilt within a cap; hard gates final; one decision brain | Kept the blast radius of both false promotions tiny (±0.005 p_win). PROVEN | §12/§21 "model is not the strategy"; independent risk engine |
| **Anytime-valid sequential monitor** (betting e-process) | 0/400 false alarms under continuous peeking; +20 bps detected at a median of about 92 trades. PROVEN (S183) | shadow/paper/live monitoring of a promoted model (§50) |

---

## 5. Velocity ML governance blueprint (PROPOSED)

Each rule names the V1 evidence that motivates it and the master prompt section it implements. Everything in this section is **PROPOSED**. Bars are defaults to be ratified in a Velocity `DECISIONS.md` entry before S10.

### 5.1 Gate zero: no ML before baselines and a power check

| ID | Rule | V1 evidence | Master prompt |
|---|---|---|---|
| D1 | **No model work until S8 baselines exist and are priced net of costs**: no-trade; SPY buy-and-hold; equal-weight SI2601 picks; a simple momentum or 200-day trend filter; inverse-volatility weighting. The model is a *challenger to the best baseline*, never to zero | RB6: every decile negative; S183/S171: no input cleared cost; ML could not select from a no-edge population | §16, §36 |
| D2 | **Minimum data before any fit**: ≥ 60 independent units in total, ≥ 20 per class (or ≥ 30 per bucket for ranking), ≥ 10 minority units in the out-of-sample folds, plus a sealed holdout of ≥ 20 units. Units are dates or weekly runs, not rows. Below that, the answer is `INSUFFICIENT_DATA`, **not "change the splitter"** | ML36 bars; ML18-c's stratified "fix" for thin data became the leak | §16, §19 |
| D3 | **A pre-study power check** is written into each study contract: n ≈ ((z_α + z_β)·σ/δ)² in *independent units*, with σ taken from the actual horizon. If it cannot be reached within the planned window, the study is not started | S183: fixed "first N trade" reads underpowered; `01_…` §16 | §35, §38 |
| D4 | **Best-subset ceiling first:** before building a filter or ranker, measure the best achievable decile or bucket of the target population under an oracle split. If even the oracle's top decile is net negative after cost, stop | RB6 top decile −31 bps | §36, §37 |

### 5.2 Targets and labels

| ID | Rule | V1 evidence | Master prompt |
|---|---|---|---|
| T1 | **Decision-first targets.** Every model card begins with: the decision it informs, who consumes it, how often that decision occurs, and the exact population at serve time. No consumer means no model | reject model: 0 actions (89% no-intent); exit model trained on final sign; ML28 served n = 44 | §17, §21 |
| T2 | **Labels from an executable policy.** Enter at the next tradable price after the known-at timestamp (the next session open for daily data); exit by a pre-declared rule; net of the versioned cost model. Never use the path's best or worst point as the label | meta-label `best_net_bps_60m`; miner hindsight windows | §17, §67 |
| T3 | **Both classes by construction.** A target whose negatives cannot be observed (positives-only) is rejected at design time | 29,962 no-intent rows, 0 negatives | §17 |
| T4 | **Labels from reconciled broker truth only**: grouped lifecycle (partials plus final), the commission report and a versioned cost model. Every label row carries a `cost_model_id` | gross-as-net (ML04); TP-blind ledger (V8.17); four fee bases | §17, §28, §67 |
| T5 | **Label horizon declared and equal to the holding period.** Multi-horizon ladders are allowed (ML25's 28 label columns were a good idea), but one primary horizon is pre-registered | ML25 crossing ladder | §17 |

### 5.3 Features and the point-in-time store

| ID | Rule | V1 evidence | Master prompt |
|---|---|---|---|
| F1 | **Every feature value carries `known_at`** (the timestamp the system could first have used it), separate from `as_of`/period. Joins use `known_at ≤ decision_ts`. Stale values are blank, never forward-filled indefinitely | ML24/25 freshness gating; S170 freshness knobs | §15, §18, §19 |
| F2 | **Serve-time availability test**: a feature is admitted only if the live/shadow feature service produces it today. CI fails if a model's feature list is not a subset of the served list | 45 unserved features | §18, §51 |
| F3 | **No features derived from the system's own past decisions** (scores, vetoes, accept/reject flags) unless the model's explicit purpose is to correct that decision, and then only with off-policy correction | ML24 rule 2; reject-model shadow scores "leak: derived from quality vetoes" | §19 |
| F4 | **Screen features individually first**: rank IC by date, non-overlapping samples, both halves, family-wise correction (Holm or Bonferroni) over the real number tried. Record every screened feature in the study registry | input_signal_meter; OX-R2; a random input passing uncorrected | §18, §37 |

### 5.4 Validation

| ID | Rule | V1 evidence | Master prompt |
|---|---|---|---|
| V1 | **Shuffled, stratified or random k-fold is banned** as a reported metric for any time-series model; the code path must not exist in the training library | §3.1 table | §19 |
| V2 | **Independent-unit accounting**: every metric reports rows *and* clusters (dates, weekly runs, industries); intervals are cluster bootstrap or cluster-robust; design effect stated | 602 rows = 28 windows, effective n about 46 (Appendix A) | §19, §35 |
| V3 | **Purged, embargoed walk-forward**: purge ≥ the label horizon (for multi-day labels, purge whole overlapping label intervals); embargo ≥ the feature autocorrelation lag; groups (an issuer, or one weekly run) never straddle a boundary | ML26; ML36 group purge | §19, §38 |
| V4 | **Untouched final holdout**, registered append-only with membership hashes; opened once; any code, data or contract change requires a disjoint future cohort | ML36 holdout registry | §38 |
| V5 | **Metric hygiene**: fold-mean AUC (or fold-mean rank IC) alongside pooled; minority ≥ 10 per test fold or `DEGENERATE`; metrics stored per model, never inherited from a sibling; calibration and discrimination always reported together | constant 0.754 pooled AUC; 43/65 artifact; sibling metrics; AUC 0.61 with Brier skill −0.63 | §35 |
| V6 | **Both chronological halves and every regime segment** must show the effect's sign; no single fold or regime may contribute more than half the skill | ML27 fold 4 +0.58; ML39 halves 0.51 / 0.677 | §38, §39 |
| V7 | **Multiple-testing ledger**: a `STUDY_REGISTRY` counts hypotheses per data tape; at ≥ 10 hypotheses on one tape, a pass is exploratory until confirmed forward. Report a deflated Sharpe or PBO for strategy-level selections | S183: 28 hypotheses on one tape | §36, §38 |

### 5.5 Promotion, registry, rollback

**Lifecycle** (master prompt §20, with V1's stage gates):

`RESEARCH → BACKTEST (frozen walk-forward) → CHALLENGER (beats best baseline OOS, net) → SHADOW (forward, sequential monitor) → PAPER → CHAMPION (bounded influence) → RETIRED`

| ID | Rule | V1 evidence | Master prompt |
|---|---|---|---|
| P1 | **Ablation before promotion**: strategy with vs without the model, same walk-forward, same costs; the model must improve *net strategy* metrics, not just AUC | §37; S39: ML probability did not separate winners | §37 |
| P2 | **Calibration required** for any probability consumed as a probability (reliability diagram, Brier skill vs prevalence, calibration slope); recalibrate on the training window only | ML10; OR05-b centring error | §35, §68 |
| P3 | **Train/serve parity test** in CI: the same rows scored in the offline pipeline and through the serving path must match to tolerance; categorical vocabularies are shared | ML36 shared normalization; 45 unserved features | §51 |
| P4 | **Promotion is a release action.** The trainer writes candidates; only a reviewed release writes `approved_artifact_sha256` plus the version, consumer, cap and rollback knob. Blank fails closed. Artifacts never self-declare eligibility | auto-re-promotion; `live_eligible` self-flags | §20, §44 |
| P5 | **Bounded influence.** A champion enters as a capped tilt (or a rank input) inside the strategy, never as an order source; the cap is stated in bps of expected return or a rank-percentile shift; the risk engine stays independent | ±0.15 cap kept damage ≤ ±0.005 p_win | §12, §21, §25 |
| P6 | **Single rollback knob plus a sequential monitor**: an anytime-valid e-process on the champion-minus-baseline paired difference, with harm and benefit thresholds; fixed "first N" reads are banned | S183 e-process | §41, §50 |
| P7 | **Replay ↔ live parity**: the release declares which model, artifact and feature set it was validated with; runtime checks that live scoring uses exactly that | S182 parity defect | §51 |

**Model registry fields.** Master prompt §20 lists: id, version, timestamp, commit, dataset, feature-set, target, ranges, hyperparameters, seed, metrics, calibration, backtest, costs, status, notes. **V1 adds** (each motivated by a failure above):

| Field | Why (V1 evidence) |
|---|---|
| `decision_served`, `consumer`, `serve_population_size_per_week` | F5 |
| `independent_unit`, `n_rows`, `n_clusters`, `design_effect` | F2 |
| `label_policy_id`, `cost_model_id`, `label_source_ledger_sha` | F3, F6 |
| `feature_known_at_contract_sha`, `served_feature_list_sha` | F4 |
| `split_spec` (purge, embargo, groups), `holdout_registry_entry` | F1, V4 |
| `baselines_beaten` with per-baseline deltas | D1 |
| `fold_metrics[]`, `halves[]`, `regime_metrics[]` | F10, F11 |
| `hypotheses_on_tape` | V7 |
| `approved_artifact_sha256` (release-written only), `rollback_knob`, `influence_cap`, `expiry` | F9 |
| `monitor_spec` (e-process baseline, thresholds) | P6 |
| `retire_reason` and `do_not_repeat` flag | ML39 |

### 5.6 Drift, retraining, explainability

| ID | Rule | V1 evidence | Master prompt |
|---|---|---|---|
| M1 | **Drift triggers review, never automatic redeploy.** Monitor feature distributions (PSI or KS by feature), prediction distribution, calibration slope, trade frequency and the champion-minus-baseline e-process | the reject model went "dark" at 168 h, then was auto-re-promoted; MiroFish frozen while "alive" (10 distinct values / 3,448 decisions) | §50 |
| M2 | **Inert-input detection**: a feature with one distinct value over ≥ N rows is flagged INERT | S171 `NEURAL_CONNECTED_WITH_INERT_INPUTS` | §50 |
| M3 | **Retraining** reproduces exactly what was known at each retrain date (rolling or expanding), and a retrained model is a *new challenger* with its own exam | ML36 one-look rule | §38, §51 |
| M4 | **Explainability**: permutation importance computed on walk-forward folds (never in-sample), plus per-regime analysis; a feature whose importance flips sign across halves is flagged | ML27 complexity overfit; S171 contrarian DMI | §68 |

### 5.7 Compute and complexity budget

| ID | Rule | V1 evidence | Master prompt |
|---|---|---|---|
| C1 | **No pipeline without a consumer.** Every scheduled ML job names its decision question, its consumer and a stop rule. A job whose output is unread for 14 days is disabled automatically and reported | `brain_review_ml` 85% of agent-minutes; research lab 78% of run time, unconsumed; meta-label and doubt outputs still regenerated | §72 |
| C2 | **Event-driven, not clock-driven**: retrain or re-score only when new labelled data or a new weekly run arrives | ML corpus changes only when trades close, yet it ran hourly | §72 |
| C3 | **Governance proportional to maturity**: before a challenger exists, governance is a study contract plus a registry row. Hash-epoch and pin machinery is built when the first challenger passes BACKTEST | ML35's 4,980 lines emitted HOLD for its entire life | §72 |
| C4 | **WIP limit**: one model lane plus one data lane at a time | ML35 | §72 |
| C5 | **Kill switch on lanes**: every lane has a written RETIRE condition and date; at the date with the bar unmet, retire and record | ML39 retire; ML38 "diagnose or retire, never endless tuning" | §20 |

### 5.8 The research dataset Velocity should build first (PROPOSED)

1. **A candidate-day panel.** One row per (SI2601/SF2601 candidate, decision date), with `known_at` features and executable-policy forward labels at 1W/1M/3M, net of a versioned cost model, *whether or not traded*. This is V1's family scoreboard, translated to equities.
2. **Control columns on every row**: SPY return, matched industry ETF return, and a random same-industry pick over the same window. These are the equity analog of V1's mirror control.
3. **Cluster keys**: `run_id` (week), `decision_date`, `gics_industry` (or the SI2601 industry), `issuer_id`.
4. Only once this panel exists, and S8 baselines are priced on it, does a model get trained. That makes the model's target the decision the strategy actually takes: rank, enter or skip.

---

## 6. Equity-specific ML cautions (INFERRED / PROPOSED)

V1 traded one crypto symbol intraday. None of what follows was tested in V1. It is standard practice from the empirical finance and financial-ML literature, applied to Velocity's likely setting (daily bars, multi-day to multi-month holds, a cross-section of SI2601 candidates). **All INFERRED, with recommendations PROPOSED.**

### 6.1 Survivorship and universe bias

- A universe built from today's listed tickers excludes delisted names, which skew negative. Backtests on survivors overstate returns, and ML trained on them learns "everything recovers". Shumway (1997) documents the delisting-return bias in CRSP.
- **PROPOSED:**
  - a point-in-time universe including delisted securities with delisting returns;
  - if the vendor cannot supply that, label every backtest `SURVIVORSHIP_BIASED` (master prompt §15 requires the label);
  - for SI2601, use only the candidates *as published* in archived weekly runs.

### 6.2 Point-in-time fundamentals and research scores

- Fundamentals are revised and restated. The period-end date is not the availability date; filings arrive weeks later.
- **PROPOSED:**
  - `known_at` = filing or acceptance timestamp, plus a conservative lag;
  - never use "as currently reported" values for past dates;
  - the same applies to SI2601/SF2601 scores. They are judgment- or LLM-generated (`01_…` §14), so only the archived, timestamped score counts. **Re-scoring the past with today's model is leakage by construction** (master prompt §15, C9 in `01_…`).

### 6.3 Corporate actions and price adjustment

- Back-adjusted price series embed future split and dividend information into past prices. That is harmless for returns if done consistently, but leaky for price-level features (e.g. "price above $5") and for share-count features.
- **PROPOSED:** compute returns from total-return-adjusted series, and compute level features from *unadjusted* point-in-time prices. Test with a split-day unit test.

### 6.4 Overlapping labels at multi-day horizons

- A 1-month forward label computed daily overlaps about 20 trading days with its neighbours. Rows are not independent, and k-fold without purging leaks.
- **PROPOSED:**
  - purge every training row whose label interval overlaps the test interval;
  - embargo after each test block;
  - weight samples by label uniqueness;
  - consider combinatorial purged CV (CPCV) for path-distribution estimates;
  - effective n for a 1-month label over 2 years is about 24 non-overlapping months per independent cluster, not about 500 trading days.
- References: López de Prado (2018), ch. 4 (sample weights / uniqueness) and ch. 7 (purged k-fold and embargo); ch. 12 (CPCV). This is V1's ML26 rule (purge ≥ horizon) scaled to days.

### 6.5 Cross-sectional dependence

- Stocks on the same date share market, sector and factor shocks. A 50-stock × 100-date panel does **not** have 5,000 independent observations; for a market-level effect it is closer to 100 (dates).
- **PROPOSED:**
  - cluster standard errors by date, and by date and industry two-way (Petersen 2009; Cameron, Gelbach & Miller 2011);
  - or use Fama–MacBeth (1973) per-date cross-sectional estimates with Newey–West (1987) errors on the time series of coefficients;
  - report rank IC *per date*, then summarize its time series.
- **V1 analog. PROVEN:** row vs window (§3.2). The equity version is stock-row vs date or weekly run.

### 6.6 Market-neutralizing the label

- A model predicting raw forward return mostly learns the market's direction, which is one bet repeated N times.
- **PROPOSED:** primary targets are excess return vs SPY or the matched industry ETF, or the cross-sectional rank. That matches the SI2601 ledger's own excess-return fields (`01_…` §14) and the master prompt §17 RANKING target.

### 6.7 Multiple testing, backtest overfitting and decay

- Searching many features, horizons and models inflates the best Sharpe.
- **PROPOSED:**
  - report a deflated Sharpe ratio (Bailey & López de Prado 2014);
  - report the probability of backtest overfitting via CSCV (Bailey, Borwein, López de Prado & Zhu 2017);
  - use White's (2000) Reality Check or Hansen's (2005) SPA when comparing many challengers to a benchmark;
  - require t ≳ 3 for new factor-like claims (Harvey, Liu & Zhu 2016);
  - expect published anomalies to decay out of sample (McLean & Pontiff 2016).
- **V1 analog. PROVEN:** 28 hypotheses on one tape; a random input passing an uncorrected test.

### 6.8 Costs, capacity and turnover

- Many equity anomalies vanish after realistic costs (Novy-Marx & Velikov 2016).
- **PROPOSED:**
  - every model comparison is net of IBKR commissions plus estimated spread and slippage (master prompt §35 gross / net / net-of-slippage);
  - turnover is reported per model;
  - small-cap and illiquid candidates get explicit liquidity filters before modelling, not after.

### 6.9 Event timing

- Earnings and announcements often land after the close. A daily bar's "close" feature may precede the news, while the label includes it.
- **PROPOSED:** align `known_at` to the actual event timestamp and session (pre-market, regular, after-hours); decide entries at the next session open after `known_at`; handle earnings with an explicit A/B policy (`01_…` §16).

### 6.10 Regime and era

- One market era is one data point. V1's June crash tape vs July grind is the cautionary example.
- **PROPOSED:** report every result by regime (bull/bear, high/low VIX, rate regime) and by chronological halves. Promotion requires the sign in both halves (V6).

### 6.11 LLM-generated inputs

- If SI2601 scores or any future feature come from an LLM, its training data may contain the future relative to the backtest date (look-ahead through the model's knowledge).
- **PROPOSED:** treat any LLM-derived historical feature as contaminated unless it was archived at the time; never generate "historical" LLM scores retroactively.

---

## 7. Top lessons, ranked

1. **Never validate time-series models with shuffled or stratified folds.** V1's two promotions came from AUC 0.93 and 0.77 that were really 0.47 and 0.50. PROVEN.
2. **Count independent units, not rows.** 602 rows were 28 windows, with an effective n of about 46 and a design effect of about 13. Every interval and every "PASS" must be cluster-true. PROVEN (Appendix A).
3. **Start from the decision and its consumer.** A loaded, "eligible" model took 0 actions: 75–89% of decisions had no candidate at all, and it could act only on the vetoed subset of the rest. PROVEN.
4. **Labels must come from an executable, net-of-cost policy, from reconciled broker truth.** Hindsight peaks, positives-only targets, gross-as-net and TP-blind ledgers each poisoned a corpus. PROVEN.
5. **No model before baselines and a best-subset ceiling.** If the oracle top decile loses after cost, ML cannot help. PROVEN (RB6).
6. **Training–serving parity is a CI test, not a review item.** 45 of the model's features were never served. PROVEN.
7. **A model file can never authorize itself.** Promotion is a release action with a hash pin; blank fails closed. PROVEN.
8. **Do not build ML datasets only from your own fills.** Price every candidate counterfactually; otherwise ML is hostage to the trade rate (ML36 short by one winner after 128 trades; ML37 0 of 54). PROVEN.
9. **No pipeline without a consumer, and scale governance with maturity.** 85% of agent compute served parked models; a 5,000-line controller emitted HOLD for its whole life. PROVEN.
10. **Simple beats complex on thin, shifting data.** A 1-feature bucket beat 5- and 32-feature logistics, and even it was one-fold-dominated. Require both halves, every regime and family-wise correction. And write RETIRE when the bar fails. PROVEN.

---

## 8. Open questions and unknowns

| # | Question | Status |
|---|---|---|
| Q1 | Did the reject model adjust *any* live candidate between mid-May and V8.9.5? The usefulness audit covered V8.9.5–V8.9.7 only | UNVERIFIED |
| Q2 | Did the PS4d-at legacy score fold (`ps4d_at_orch_enable`) ever run live before V8.0? The vault says ML reached ORCH "indirectly" via upstream quality scores under early V8.0, but the knob defaults off | UNVERIFIED |
| Q3 | How much of the reject model's 0.93 → 0.47 collapse is leakage, and how much is population change (the July corpus is larger and later)? A same-population random-vs-grouped comparison was never run | INFERRED mostly leakage; UNVERIFIED split |
| Q4 | Is the ML26 gate code worth porting verbatim? It was deleted in S177; recover it from git history (`sidecar/ml_rebuild/walk_forward_gate.py`) and review it against V3–V5 | PROPOSED |
| Q5 | Velocity's per-unit σ and effective n for SI2601 candidates (weekly runs × industries) decide whether *any* ML is feasible before 2027. Needs the SI2601 archive start date (`01_…` §17) | UNVERIFIED |
| Q6 | Which historical equity data source with delistings and point-in-time fundamentals will be funded (`01_…` C10)? Without it, every model is `SURVIVORSHIP_BIASED` | operator decision |
| Q7 | Should V1's ML38 reject lane be formally RETIRED in V1 now, to stop its compute (and the meta-label / doubt / research-lab producers)? This is a V1 operations question, outside Velocity scope | PROPOSED (for V1's owner) |
| Q8 | Are LLM-generated SI2601 scores usable as model *features* at all, given §6.11? Probably only as archived, timestamped inputs, with an ablation against "SI2601 rank only" | INFERRED |

---

## 9. Source index

**Vault** (`VAULT/`):
- `ML/ml-moc.md`, `ML/walk-forward-gate.md`, `ML/ml18-metric-gate.md`, `ML/ml-archive.md`
- `ML/ml-reject-model.md`, `ML/ml-usefulness-audit.md`, `ML/ml-reinvention-directive.md`, `ML/ev-ml-expert.md`
- `ML/ps4d-accepted-trade.md`, `ML/ps4d-exit-timing.md`, `ML/ml-feed-integrity-guard.md`, `ML/ml-improvement-loop.md`
- `Archive/ml18-stratified-validation.md`, `Archive/ml-skip-selectivity.md`
- `Research/ml26-walk-forward.md`, `Research/ml16-ml17-health-replays.md`, `Research/ml-sidecar-orch-v2-wiring-audit-2026-07-15.md`
- `Research/s170-wiring-neural-challenger.md`, `Research/s171-noise-study.md`, `Research/s173-agent-value-orch-lock.md`
- `Research/s183-audit-loop-redesign.md`, `Research/s183-trend-input-signals.md`
- `Research/oxr2-advisor-scoreboard.md`, `Research/entry-side-disproofs.md`
- `other/promotion-rule.md`, `other/recommender-doctrine.md`
- `versions/V9.35.md`
- `_archive/2026-06-28/SPRINTS_full.md` (ML00–ML24 list, lines 303–358)

**Repo** (`REPO/`):
- `config.py` (lines 1980–2010, 2075–2100, 2260–2285, 2892, 2925–2970, 3715–3717, 3894)
- `orch_v2.py` (`ml_expert_tilt`, line 803)
- `sidecar/trade_quality/brain_ml_scorer.py`, current and at `4fcf785b^` (split method)
- `sidecar/trade_quality/meta_label_builder.py` (lines 129–196) and `doubt_shadow_advisor.py`
- git history of deleted `sidecar/ml_rebuild/*`

**Mirror** (`MIRROR/PRL/`):
- `REPORTS/latest_ml24_evidence_map.md`, `latest_ml25_episode_dataset.md`, `latest_ml26_walkforward_gate.md`, `latest_ml27_champion_challenger.md`, `latest_ml28_round2.md`
- `REPORTS/latest_ml_skip_selectivity_replay.md`, `latest_ml_improvement_loop.md` (2026-10-04T20:28Z), `latest_ml37_landmark_data.md`, `latest_ml37_landmark_exam.md`
- `ML_ARCHIVE/latest_brain_ml_model.json`, `latest_brain_ml_model_card.md`, `latest_accepted_trade_support_model.json`, `latest_exit_timing_support_model.json`
- `ML_ARCHIVE/latest_ml39_timing_frozen_exam_result_v1.json`, `latest_meta_label_report.md`, `latest_doubt_shadow_advisor.md`, `latest_ml25_episodes.csv` (copied for Appendix A)

**Literature** (cited for INFERRED applicability):
- Bailey, D. H. & López de Prado, M. (2014). The Deflated Sharpe Ratio. *Journal of Portfolio Management* 40(5).
- Bailey, D. H., Borwein, J., López de Prado, M. & Zhu, Q. J. (2017). The Probability of Backtest Overfitting. *Journal of Computational Finance* 20(4).
- Breck, E. et al. (2017). The ML Test Score. *IEEE Big Data*.
- Cameron, A. C., Gelbach, J. & Miller, D. (2011). Robust Inference with Multiway Clustering. *JBES* 29(2).
- Dudík, M., Langford, J. & Li, L. (2011). Doubly Robust Policy Evaluation and Learning. *ICML*.
- Fama, E. & MacBeth, J. (1973). Risk, Return, and Equilibrium. *JPE* 81(3).
- Hansen, P. R. (2005). A Test for Superior Predictive Ability. *JBES* 23(4).
- Harvey, C. R., Liu, Y. & Zhu, H. (2016). …and the Cross-Section of Expected Returns. *RFS* 29(1).
- Kaufman, S., Rosset, S., Perlich, C. & Stitelman, O. (2012). Leakage in Data Mining. *ACM TKDD* 6(4).
- López de Prado, M. (2018). *Advances in Financial Machine Learning*. Wiley (ch. 3 labeling, ch. 4 sample weights, ch. 7 purged CV, ch. 12 CPCV).
- McLean, R. D. & Pontiff, J. (2016). Does Academic Research Destroy Stock Return Predictability? *JF* 71(1).
- Mitchell, M. et al. (2019). Model Cards for Model Reporting. *FAT\**.
- Newey, W. & West, K. (1987). A Simple, Positive Semi-Definite… Covariance Matrix. *Econometrica* 55(3).
- Niculescu-Mizil, A. & Caruana, R. (2005). Predicting Good Probabilities with Supervised Learning. *ICML*.
- Novy-Marx, R. & Velikov, M. (2016). A Taxonomy of Anomalies and Their Trading Costs. *RFS* 29(1).
- Petersen, M. (2009). Estimating Standard Errors in Finance Panel Data Sets. *RFS* 22(1).
- Sculley, D. et al. (2015). Hidden Technical Debt in Machine Learning Systems. *NeurIPS*.
- Shumway, T. (1997). The Delisting Bias in CRSP Data. *JF* 52(1).
- Waudby-Smith, I. & Ramdas, A. Estimating Means of Bounded Random Variables by Betting (arXiv 2020; *JRSS-B* 2024).
- White, H. (2000). A Reality Check for Data Snooping. *Econometrica* 68(5).

---

## Appendix A: ML25 clustering check (reproducible)

**Input:** a copy of `MIRROR/PRL/ML_ARCHIVE/latest_ml25_episodes.csv` (603 lines including the header; SHA-256 prefix `40551a6fcecb6ad9`, equal to the `ml25_episodes` SHA bound in the October 4 ML35 epoch). Target: `y_outcome_primary` target vs stop, with time rows excluded, as in ML26. Python standard library only; seed 7; 4,000 bootstrap draws.

```python
import csv, random, statistics as st, collections
rows=[r for r in csv.DictReader(open('latest_ml25_episodes.csv'))]
rows=[r for r in rows if r['y_outcome_primary'] in ('target','stop')]
y=[1 if r['y_outcome_primary']=='target' else 0 for r in rows]
w=[r['window_idx'] for r in rows]
n=len(y); wins=sorted(set(w)); by=collections.defaultdict(list)
for yi,wi in zip(y,w): by[wi].append(yi)
p=sum(y)/n; rng=random.Random(7); row_bs=[]; cl_bs=[]
for _ in range(4000):
    s=[y[rng.randrange(n)] for _ in range(n)]; row_bs.append(sum(s)/n)
    ws=[wins[rng.randrange(len(wins))] for _ in range(len(wins))]
    cl_bs.append(sum(sum(by[x]) for x in ws)/sum(len(by[x]) for x in ws))
deff=st.pvariance(cl_bs)/st.pvariance(row_bs)   # design effect; n/deff = effective n
# one-way ANOVA ICC
k=len(by); m0=(n-sum(len(v)**2 for v in by.values())/n)/(k-1)
msb=sum(len(v)*(sum(v)/len(v)-p)**2 for v in by.values())/(k-1)
msw=sum(sum((yi-sum(v)/len(v))**2 for yi in v) for v in by.values())/(n-k)
icc=(msb-msw)/(msb+(m0-1)*msw)
```

**Output** (2026-10-04):

```
rows 590 windows 28 target_rate 0.373
rows/window min/median/max 1 15.0 109
windows with a single outcome for every row 16 of 28
row-level bootstrap 95% CI (0.332, 0.414) width 0.082
window-cluster bootstrap 95% CI (0.201, 0.487) width 0.286
design effect (var ratio) 13.0 effective n ~ 46
ICC (one-way ANOVA) 0.269
```

**Reading. INFERRED:** the honest uncertainty on even a base rate is about 3.5 times wider than the row-level number. Any model metric on per-fold test sets of about 100 rows was resting on a handful of windows.
