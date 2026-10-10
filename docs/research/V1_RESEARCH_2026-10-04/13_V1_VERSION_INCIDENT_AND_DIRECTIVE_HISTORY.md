# Appendix 13: V1 history (versions, incidents and operator directives)

**For:** Velocity build sessions (as institutional memory) and the operator.
**Sources:** vault `versions/` (125 version pages), `versions/versions-moc.md`, `versions/version-timeline.md`, `Memory/`, `Archive/`, `Research/week-2026-09-25-to-10-02.md`; repo `RNA.md`, `CLAUDE.md`, git log (637 commits since 2026-05-25); `~/Desktop/BOT Versions/` file dates; the trade join in `evidence/`.
**Labels:** PROVEN = in the cited record · INFERRED = reasoned from it.

---

## 1. Lineage at a glance

| Period (2026) | Line | Notes |
|---|---|---|
| Jan 7 – Feb 17 | experimental bots (`abcl_bot`, `qt_bot`), then **Kraken spot ETH** v2.5 → v3.7 | dip-buy, "profit fix", regime variants; logs as `.rtf`; no surviving trade ledger |
| Feb 17 – Mar 17 | **KuCoin** v3.6.6A → v4.x (regime C live) → v5 → V6.0.x → V7.0/7.1 RC6 | move to KuCoin margin |
| Apr 13 | V7.4.4 | ghost-exit double fill → accidental short (see §3) |
| Apr 18 – May 30 | V7.5 → V7.14 | Phase C execution, SBR single brain, PM/MiroFish/P5, ML reject model, fee-clearance gates; git repo from May 25 |
| May 30 – Aug 23 | **V8.0 → V8.42** | ORCH V2 brain, exit capture, OX gate stack (built and retired), agent loop, exit loss-shape fixes, managed releases |
| Aug 23 – Oct 4 | **V9.0 → V9.54** | Codex-led RNA overhaul and plumbing; Claude-led V9.26–V9.53; trade-to-learn; 50-trade review NO_EDGE_FOUND |

- **PROVEN:** the cross-version rollup lists **121 versions between V7.14.8 (May 29) and V9.54 (Oct 4)**, about 128 days. Only **55 of them closed a trade**.
- **INFERRED:** the release cadence was set by engineering speed, not by evidence. At about 3 trades per version, no version could be judged on its own results.

## 2. Version ledger (major releases; knob = single rollback)

| Version | Date | Change | Rollback knob | Outcome |
|---|---|---|---|---|
| V7.7.7.x | Apr 24–25 | SBR single-brain foundation; Phase D tuning; first brain bus | `quality_advisory_mode_enable` | architecture proven |
| V7.7.9 | May 6–8 | first PM1.0 sidecar→live promotions; SBR-3 shadow canary | `ou_orch_penalty_enable` | PnL UNVERIFIED |
| V7.8.2 | May 11 | ML categorical plumbing; cell-prior guard | `brain_ml_orch_cell_prior_guard_enable` | wiring proven |
| V7.8.5 | May 13 | PM↔orchestrator coupling; thesis persistence | `thesis_persistence_exit_suppress_enable` | later inert (0 holds) |
| V7.11.1 | May 17 | residual WRONG_SIDE exit; ML safety wall | `wrong_side_residual_exit_enable` | — |
| V7.13.5 | May 24–26 | ML11 exit-timing wiring; post-crash integrity | `ps4d_exit_orch_enable` | never live |
| V7.14.0–.10 | May 26–30 | loss audit; PS6 entry rescue; mean-reversion trend guard; fee-clearance gate; hidden-trend allowance | per feature | fee framing later superseded |
| **V8.0** | May 30 | **ORCH V2 EV ranker becomes the main brain** | `ev_brain_rank_enable` | learned only from its own fills (S173 lock) |
| V8.1 | Jun 1 | ORCH secretary: missed-move attribution | — | report-only |
| V8.5.1 | Jun 2–6 | (61 trades, gross −3.2) | — | baseline era |
| V8.6 | Jun 6–7 | exit capture EX1–EX5 | several | ride plumbing broken (§3) |
| V8.6.2 | Jun 8 | vol-shock freeze fix; MTF ride backstop | `mirofish_vol_shock_veto_mtf_trend_exempt_enable` | — |
| V8.7–8.7.4 | Jun 9 | MTF supply unblock; four releases in one day | `s3_mtf_worker_emit_enable` | 23 trades, negative |
| V8.8 | Jun 10 | "profit-shape reset": urgent-taker stops | several | 26 trades, gross −11.5 |
| — | Jun 10 | **Rules of Operation V2** (24 h sprints, pooled evidence, walk-forward-only ML) | — | founded on an 87-trade post-mortem |
| V8.9 | Jun 12 | OX02 direction gate live; 24 h sprint cadence | `ox02_direction_gate_enable` | supply collapsed |
| V8.9.3 | Jun 14 | OX07 hold-to-target ride | `ox07_hold_to_target_enable` | based on the June-crash study |
| V8.9.5 | Jun 15 | OX09 regime-vol deploy gate | `ox09_vol_deploy_gate_enable` | later graded non-protective |
| V8.9.6 | Jun 16 | OX10 window supply (fabricated candidates) | `ox10_window_supply_enable` | 0/6 winners |
| V8.10–8.13 | Jun 21–27 | chair loop; OX stack retired (12 masters off) | per master | OX era −769 bps |
| V8.14 | Jun 27 | agent intelligence loop; z-score trend floor; math auditor | several | — |
| V8.14.1 | Jun 27 | PS4c regime-align (hold right-side trades) | `ps4c_trend_suppress_use_regime_enable` | — |
| V8.14.2 | Jun 28 | S3 trend-regime supply; evolutionary meeting agenda | `s3_trend_regime_side_enable` | — |
| V8.14.4 | Jun 28–29 | OX09 re-enabled; give-back attribution | `ox09_vol_deploy_gate_enable` | — |
| V8.15 | Jul 1 | non-ride profit lock (give-back) | `ox07b_profit_lock_nonride_enable` | GIVEBACK exits +20 avg |
| **V8.16** | Jul 2 | **STALL-CUT** (open ≥15 min and never +10 bps → cut) | `stall_cut_enable` | +139.7 bps pooled replay, both halves |
| V8.17 | Jul 2 | LEDGER-TRUTH: TP-blind ledger fixed (win rate 5→9%) | `ev_brain_ledger_trade_group_enable` | corrected all prior EV |
| V8.17.1 | Jul 2 | X-Factor three-key gate (dashboard override bug) | `oxf_orch_influence_enable` | — |
| V8.18–8.18.2 | Jul 4–8 | confirmed-ride hold; aligned stop 50→80 bps | `ps4c_aligned_suppress_floor_pct` | replay +30/trade (n=18) |
| **V8.19** | Jul 10 | **fee truth: 20 bps, not 40**; model 30 | — | 3.5 weeks over-priced |
| V8.20–8.22 | Jul 11–14 | OX09 burst probe | `ox09_burst_relief_enable` | 9 trades ≈ −192 bps → rolled back in V8.23 |
| V8.24–8.25 | Jul 16–20 | ML overhaul containment; fast-open designs disproven | — | — |
| V8.26 | Jul 21 | negative-EV + TP-unreachable stand-down | `entry_neg_ev_unreachable_standdown_enable` | structural claim retracted |
| V8.27–8.28 | Jul 22 | fee-net protections; exit-truth idempotence | `prot_pnl_fee_net_enable` | — |
| V8.30 | Jul 25 | sidecar health census visible | — | no live consumer ever built |
| V8.33 / 8.37 | Jul 27–Aug 2 | EXPL lane gate exemption, then closed | `explore_lane_gate_exempt_enable` | negative paid cohort |
| V8.38–8.40 | Aug 2–12 | zero entries for weeks | — | drought |
| V8.41 | Aug 12–23 | — | — | 36 trades, −$3.49 |
| **V8.42** | Aug 23 | **managed MacBook→iMac release workflow** | — | worked to the end |
| V9.0–9.6 | Aug 23–Sep 4 | evidence sync, sealed Audit+, release authority | — | plumbing |
| V9.7 | Sep 4 | wrong-account-scope repair (cross vs isolated) | — | — |
| V9.11–9.14 | Sep 7–10 | OX09 adaptive redesign (rejected by research; activated by operator) | — | — |
| V9.15–9.17 | Sep 13–21 | debt cleanup, durable state, exact-fill accounting (RNA M01–M03) | `margin_debt_cleanup_enable` | proven |
| V9.18–9.25 | Sep 21–25 | archive-limit fix, maker-ack recovery, dashboard dev page | — | 1–2 trades |
| V9.26–9.29 | Sep 26 | Audit+ quarantine; family scoreboard; noise study | — | report-only |
| V9.30 | Sep 26 | break-even EV floor (operator) | `ev_brain_act_floor_bps` | **permanent no-trade lock** (S173) |
| V9.33–9.34 | Sep 26–27 | floor rolled back; OX09 daily budget | — | — |
| **V9.35** | Sep 27 | **trade-to-learn** gate set (non-protective gates off) | per gate | traded; no edge |
| V9.36–9.45 | Sep 27–28 | live scorecards, meeting fixes, wiring audit, 60 studies deleted | — | report-only |
| **V9.46** | Sep 28 | **ride plan reconnected** (0/40 → 16/16 armed) | source revert | — |
| V9.48 | Sep 30 | daily 28-day trend side filter; never shadow | `daily_trend_side_filter_enable` | monitored |
| V9.49 | Oct 1 | held-ride exit for with-trend entries; MiroFish retired | `daily_trend_ride_hold_enable`, `mirofish_enable` | T006 stuck 23 h |
| V9.50 | Oct 1 | fee safety net; real fee 16 bps in reports | `fee_safety_net_enable` | protection, not edge |
| V9.51 | Oct 2 | position self-heal from exchange truth | `position_truth_rebuild_enable` | — |
| V9.52–9.53 | Oct 3–4 | ship-monitor samples; settlement cap 64 | — | T005 6.5 h latch |
| **V9.54** | Oct 4 | late-exit ownership, retry-exhaustion fixes, historical money scope; **50-trade review: NO_EDGE_FOUND** | exact V9.53 | live |

## 3. Incident catalogue (what broke, why, and the lesson)

| When | Incident | Root cause | Lesson for Velocity |
|---|---|---|---|
| Apr 13 (V7.4.4) | ghost-exit double fill → accidental short, stranded ~6 h, corrupt state | maker exit and market escalation both filled | an order state machine that makes double fills impossible; reconciliation as a hard gate |
| Jun 6–9 (V8.6–8.6.1) | ride contract never armed (12 trades on legacy 30 bps TP) | the mode stash was cleared by a shadow-log emitter before `place_entry` read it | telemetry must be side-effect free; end-to-end tests from decision to order |
| Jun 8–9 (V8.6.1.1) | 0 trades in ~20 h | Fear & Greed (daily, sticky) fed a "transient shock" veto stuck at 0.588 | classify inputs by time scale; sticky inputs never drive transient gates |
| Jun 16 – Jul 10 | fee modelled at 40 bps (real 20) | a remembered "0.20%/side" never checked against the exchange API | costs come from the broker's own reports |
| May 30 – Jun 19 | fee double-counted in the brain's EV | net outcomes had the fee subtracted again | known-answer tests for every formula |
| Jun 25 (V8.11.2) | flat through a clean −6.4% crash | the OX02 gate required 1 h agreement, which cannot see a move inside one hourly candle | never hard-require the slowest frame to confirm a fast event |
| Jun 26 | agents audited an empty shadow folder → false all-clears while the bot lost | the "latest version" resolver picked the wrong folder after a bump | evidence resolvers bind to live heartbeat identity, never folder names or mtimes |
| Jun 12–27 | OX gate stack: 11 trades, 1 winner, −769 bps | stacked lagging gates + fabricated supply | a gate stays only if what it refuses is measurably worse |
| Before Jul 2 | ledger was TP-blind (win rate shown 5%, real 9%) | the reader only saw EXIT_DONE rows | P&L built from grouped lifecycles and exact fills |
| May 18 – Jul 2 | dashboard JSON silently overrode the "single-knob" rollback | an undocumented second control path | single control path; three-key activation for overrides |
| Sep 4 (V9.6) | fills searched in the wrong account (cross vs isolated) | an HTTP-200 empty list taken as absence | an empty answer is evidence only if the query scope is proven correct |
| Aug 25 – Sep 26 | every Audit+ forced INVALID (62/62) | a blanket quarantine flag | alarms that never change carry no information |
| Sep 7 – 26 | vault indexer failed nightly unnoticed | LaunchAgent pinned a versioned binary path | health checks must assert *completion*, not attempt |
| Sep 21 – 28 (V9.21–9.45) | 0 of 40 ride entries armed | a telemetry ORCH call rewrote the live decision ID | (as above) plus wiring checks of "armed vs tagged" |
| Sep 26 (V9.30) | brain locked out permanently | a break-even floor plus learning only from closed trades | learn from priced counterfactual candidates |
| V9.38–9.45 | agents' meeting memory reset to #1 every run (and twice more later) | report contract key changes | round-trip tests on every persisted contract |
| Oct 1 – 2 (V9.49-T006) | stuck 23 h; 0.0072 ETH remainder cleared by hand | a late partial exit fill adopted as a reversed short | partial/late fills keep their original owner; settlement-stall tripwire |
| Oct 4 (V9.52-T005) | trading latched off 6.5 h | maker-retry TP churn overflowed a 16-order settlement cap | bounded retries; monitors count every pending state |
| Oct 4 (S194) | two P0 fault branches found offline | account-read timeouts and retry exhaustion could declare a material position FLAT | flat is proven by fresh broker truth, never by elapsed retries |
| Oct 1 | MacBook reboot killed the cutover waiter and deleted the gate venv | temp-dir virtual env | durable tooling locations; check uptime at session start |
| Sep 28 | disk filled by 26 worktrees (~3.9 GB each); evidence mirror stopped silently | no cleanup | disk headroom monitor with an alert |

## 4. Operator directive timeline (verbatim intent where recorded)

| Date | Directive | What happened next (INFERRED where marked) |
|---|---|---|
| May 17 | read-only hold on agents | lifted May 19 with the ≥95% confidence bar |
| Jun 1 | "live-first on the small test account" | mechanisms went live instead of long shadow runs |
| Jun 7 | "stop talking about the 40 bps; we need to catch bigger trades" | ride / hold-to-target work; later "fee is banned" doctrine (Jun 27) |
| Jun 10 | Claude as senior manager; may amend rules and commit | Rules of Operation V2 |
| Jun 25 | "the OX stack is a failed project … keep the lessons, remove the stack" | V8.12–8.13 retirement; lessons L1–L5 |
| Jul 10 | fee truth correction (20 bps measured) | model 30 bps |
| Jul 14 – Aug 2 | Audit+ action loop; fix-after-finding; pre-ship replay; teaching leg; 19-step contract; Audit+Core 17 sections | process grew large; S183/S185 later trimmed it to "money first" |
| Aug 26 / Sep 1 | standing authority: arm, then full deploy chain after a passing gate | about one release a day |
| Sep 5 | Codex: "do not edit CLAUDE.md" | the gateway's version pointer lagged up to 18 versions |
| Sep 26 | break-even EV floor approved, then rolled back for "trade every day" | the floor had locked the brain (S173) |
| Sep 27 | "trade and learn … more aggressive … remove unnecessary safety gates"; "approve always approved"; close-out plan with the 50-trade review as the single decision | V9.35 gate set; the review found no edge |
| Sep 30 | "never go shadow again … stay live and fix it"; MiroFish retired | V9.48–9.49 |
| Oct 1 | "the fees are not calculated correctly … create a safety net"; short replies | real fee 16 bps found; safety net (not an edge) |
| Oct 2 | "make sure [coin leftovers] don't happen again" | V9.51 self-heal |
| Oct 4 | push every commit; **start Velocity 2.0** | this research pack |

**INFERRED lesson (stated with respect, for planning):** the directives swung between *selectivity* ("stand aside, ride only the big move") and *activity* ("trade every day, fewer gates, never shadow"). Each swing was a reasonable reaction to the last pain: no trades, then losses. Without a measured edge, though, neither setting could win, and the swings reset the evidence clock.

**PROPOSED for Velocity:** agree the decision rights and the evidence policy up front, in `VELOCITY_REQUIREMENTS.md` (Sprint 3):
- what may change mid-window;
- what needs the operator;
- what the shadow → paper → live gates are.

When results disappoint, the change goes through the same pre-registered path, not a new mandate.

## 5. Release-process facts worth keeping

- The **managed release chain** (V8.42 onward): none of the incidents in §3 was caused by the release chain itself (trading-path and tooling incidents only). Failed preflights correctly blocked unsafe cutovers (non-FLAT, pending settlement, exit cooldown). This covers the records reviewed here, not a formal audit of every cutover.
- **Cut over only in a quiet FLAT window** (10+ minutes FLAT with no entry/exit/accounting events). SIGINT did not cancel resting orders, and a version switch during pending settlement could block entries permanently.
- **The release gate grew from 33 to 97 suites** (V9.6 → V9.54). It still was not exhaustive: 152 test files sat outside it, and one legacy fixture failed on unchanged code.
- **Every release carried a receipt** (`RELEASE_RECEIPT.json`) with a safety case (FMEA/STPA) and a replay contract (`priced_contract`), plus a ship-ledger row with a sequential monitor.
