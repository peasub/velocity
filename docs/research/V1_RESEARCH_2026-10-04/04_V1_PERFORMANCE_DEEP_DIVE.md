# Appendix 04: V1 performance deep dive

**For:** the Sprint 1 session that writes `docs/V1_FORENSIC_AUDIT.md`, which re-derives V1 performance (master prompt §8), and the operator.
**Data:** `evidence/v1_closed_trades_2026-10-04.csv`, a frozen copy of the iMac-generated cross-version ledger join (sha256 `a70a8…1267`).
- 358 rows, 353 unique priced closed trades; 2026-05-29 → 2026-10-04; 58 UTC trading days; 55 versions with trades.
- Scripts: `evidence/v1_trade_stats.py` and `evidence/v1_trade_deep_dive.py`; their outputs sit next to them.

**Conventions:**
- **Gross bps** is the fee-independent price result (quantity-weighted entry vs exit).
- **Net@20** subtracts one consistent 20 bps round trip, the exchange's base fee measured on 2026-07-10. The real fee was 16 bps from about late September (KCS discount). The ledger's own booked net used 40, then 30, then 20, so it is not comparable across eras and is not used here.

**Every subgroup cut below is exploratory.** Dozens of cuts on one tape guarantee some "significant-looking" differences by chance (V1's own S183 lesson: 28 hypotheses on one tape gives about 1.4 false passes at 5%). Only the whole-book figures and the pre-registered studies cited elsewhere carry inferential weight.

---

## 1. The whole book

| Measure | Value | Note |
|---|---|---|
| Trades / days / versions | 353 / 58 / 55 | about 121 versions existed in the window; 66 closed no trade |
| Gross mean (95% day-clustered interval) | **−6.6 (−10.3 … −3.2)** | negative before any fee |
| Net@20 mean (interval) | **−26.6 (−30.4 … −23.3)** | |
| Net@16 mean | −22.6 | the cheapest fee V1 ever achieved |
| Gross median | −12.2 | the typical trade lost more than the mean suggests |
| Gross win rate · average win / loss | 36% · +34.7 / −29.8 | payoff ratio 1.16; break-even win rate at this payoff ≈ 46% before fees |
| Per-trade standard deviation (gross) | 39.3 bps | sets every sample-size calculation |
| Days net-positive (net@20) | 4 of 58 | |
| Cumulative net@20 | −9,394 bps | |
| Maximum drawdown (net@20, trade order) | −9,394 bps | **the equity curve never rose above its start** |
| Longest losing streak | 20 trades | |
| Trades per day | mean 6.1, median 4, max 25 | |
| Chronological halves (gross) | −7.8 / −5.5 | stable: no improving trend |
| ETH over the same window (entry prices) | **+33.7%** (2,021 → 2,703) | June −18%, July +18%, August +17%, September +7% |

**The headline fact:** buy-and-hold ETH gained about a third over these four months, while the bot lost on 54 of 58 days. The bot was not a hedge. It lost in the June fall and in the July–September rise.

## 2. The right tail was capped by design (the most important structural finding)

| Gross percentile | p1 | p5 | p10 | p25 | p50 | p75 | p90 | p95 | p99 |
|---|---|---|---|---|---|---|---|---|---|
| bps | −89.6 | −67.9 | −53.3 | −29.4 | −12.2 | +15.7 | +42.0 | **+90.0** | **+92.0** |

- The best outcomes cluster at about **+90**. That is the TP2 take-profit (n = 20, mean +90.5): winners were *sold at a fixed target*. Losers ran to −90 and beyond (44 trades at −50 or worse; only 26 at +50 or better).
- The **top 10 trades together made +911 bps**, against a book of −2,334. Even the best trades could not carry the book, because the upside was clipped.
- **INFERRED:** V1's stated mission was "get on the right side of the big move and ride it; 0.30% is the floor, not the goal". The exit design never implemented that mission on most trades. With a capped right tail and a 36% hit rate, the arithmetic is negative before fees. S189 named the cause the same way: "near-zero gross: never-green entries, capped winners".
- **PROPOSED for Velocity:** decide the payoff *shape* first (target, stop, horizon), and check in the backtest that the realized distribution has the shape the thesis requires. A momentum or trend thesis needs an uncapped or wide right tail.

## 3. By era

| Era | Dates | n | Gross mean | Win% | Character |
|---|---|---:|---:|---:|---|
| A · V7.14 | May 29–30 | 3 | −4.6 | 67 | too few |
| B · V8.0–8.8 | Jun 1–12 | 137 | −5.3 | 40 | ORCH V2 live; scalp exits; most active period |
| C · V8.9–8.13 (OX gate stack) | Jun 18–27 | 24 | **−23.5** | 21 | worst era; gates + fabricated supply |
| D · V8.14–8.42 | Jun 27–Aug 23 | 113 | −1.9 | 38 | exit fixes (give-back lock, stall-cut, ride); best era, still negative |
| E · V9.0–9.34 | Sep 3–24 | 14 | −27.9 | 14 | mostly flat; plumbing and audit work |
| F · V9.35+ trade-to-learn | Sep 27–Oct 4 | 62 | −6.8 | 32 | gates off; daily-trend filter from V9.48 |

## 4. By version (versions with 5 or more trades)

| Version | Dates | n | Gross mean | What it changed |
|---|---|---:|---:|---|
| V8.5.1 | Jun 2–6 | 61 | −3.2 | baseline of the ORCH V2 era |
| V8.6 | Jun 7 | 23 | −3.5 | exit capture EX1–EX5 |
| V8.7.2 | Jun 9 | 13 | −8.1 | MTF supply unblock (four releases that day) |
| V8.8 | Jun 10–12 | 26 | −11.5 | "profit-shape reset": urgent-taker stops |
| V8.12 | Jun 26 | 16 | −14.9 | last full OX-stack day |
| V8.14 | Jun 27 | 6 | +3.5 | counter-compass block + ride re-attach |
| V8.16 | Jul 2–3 | 13 | +8.6 | STALL-CUT (never-green cut at 15 minutes) |
| V8.18.1 | Jul 7–8 | 7 | +7.5 | aligned-floor fix |
| V8.22 | Jul 13–14 | 10 | +14.5 | OX09 burst probe era (V8.20–8.22 frozen grade ≈ −192 bps net → rolled back) |
| V8.25 | Jul 20 | 7 | +2.1 | evidence release |
| V8.35 | Jul 28–31 | 6 | −12.9 | EXPL lane |
| V8.41 | Aug 19–23 | 35 | −1.9 | the account fell $3.49 across 36 weak-edge trades |
| V9.6 | Sep 3–4 | 5 | −17.0 | wrong-account fill scope found |
| V9.35 | Sep 27 | 8 | −4.2 | trade-to-learn gate set |
| V9.46 | Sep 28 | 8 | +1.6 | ride plan reconnected (16/16 armed) |
| V9.47 | Sep 29–30 | 19 | −9.8 | 18 trades in one day; fee drain |
| V9.48 | Sep 30–Oct 1 | 8 | −15.3 | daily-trend side filter |
| V9.49 | Oct 1 | 6 | −9.4 | held-ride exit for with-trend entries |

**Reading:** no version with real sample size was positive by a margin its own noise could not explain. With σ ≈ 39 bps, a 10-trade version has a standard error of about 12 bps. The +8 to +15 versions in July sit within about one standard error of zero. **INFERRED lesson:** per-version P&L was noise. Judging changes version by version (as the 24-hour sprint rule did) could not work at about 6 trades a day.

## 5. Exit kind by era (gross)

| Exit kind | B | C | D | E | F | All |
|---|---|---|---|---|---|---|
| TP2 (ride target) | — | — | +90.6 (16) | +90.0 (2) | +90.0 (2) | +90.5 (20) |
| TP1 | +34.0 (24) | — | +36.0 (5) | — | +38.4 (3) | +34.7 (32) |
| TRAIL | +12.8 (36) | +32.5 (5) | +42.6 (2) | — | +4.8 (5) | +15.0 (50) |
| GIVEBACK lock | — | — | +25.4 (18) | −34.6 (2) | +23.6 (3) | +20.0 (23) |
| STALL_CUT | — | — | −17.6 (23) | −26.1 (4) | −5.7 (18) | −13.6 (45) |
| THESIS_DEAD | +2.8 (2) | −0.9 (1) | −23.8 (9) | −77.0 (1) | −17.3 (8) | −20.2 (21) |
| STOP | −32.7 (43) | −42.0 (9) | −23.1 (5) | — | −21.0 (3) | −32.7 (60) |
| SIDECAR_EXIT | −20.6 (30) | −41.0 (7) | −51.6 (27) | −75.8 (4) | −24.8 (15) | −35.8 (84) |
| WRONG_SIDE / OX07_FLIP | — | −29.9 (2) | −30 / −40.8 | −16.2 (1) | −36.1 (3) | ≈ −33 (12) |

**Why raw exit P&L misleads (PROVEN, S186):** protective exits fire on trades that are already losing, so their raw average looks terrible. Against the counterfactual "hold to the 200 bps stop", SIDECAR_EXIT *saved* +105 bps per trade (21 trades, day-clustered 95% interval 56.7…141.5).
- **PROPOSED for Velocity:** every exit rule is evaluated against holding to plan on the same trades, never against other exits' raw P&L.

## 6. By side, regime and worker (exploratory)

| Cut | Finding |
|---|---|
| Side | buys −2.2 (183) · sells −11.4 (170). Shorts were the losing side in an up-trending market |
| Regime × side | **TREND/sell −13.6 (86)**, the single biggest loss pocket: shorting into ETH's rise. TREND/buy +0.8 (83). Every other regime/side cell was between −3 and −12 |
| Worker × side | best: SQMR/buy +5.4 (17), VBRK/buy +4.0 (27), TPB both sides ≈ 0 (55). Worst: MOMO/sell −22.4 (34), DIP/sell −16.3 (21), EXPL −26 (10), OX10 −52 (6) |
| P5 news alignment | aligned +2.7 (43) vs opposed −8.4 (37), consistent with the S183 "watch" item (P5 confirmed news direction +29 bps on a separate cohort; interval spans 0). Not significant |
| P5 overall / MiroFish alignment | no separation (P5 aligned −8.0, opposed −4.5; MiroFish mostly at base rate) |
| Holding time | <5 min −8.7 (113) · 5–15 min −10.6 (62) · 15–30 min −7.8 (102) · **30–60 min +2.9 (32)** · 1–4 h −1.1 (40) · >4 h +14.1 (4) |
| Hour of entry (UTC) | 08–11h −0.6 (55) best; 00–03h −11.0 and 12–15h −10.1 worst. The pre-registered US-session filter study (S180C) **failed**, so do not read anything into this |
| Weekday | Wednesday/Thursday worst (−13.3 / −10.5); no hypothesis was registered for this |

**What survives scrutiny** (this agrees with pre-registered studies):
1. Trades against the higher-timeframe trend lost far more than with-trend trades. S180b on 875 scoreboard episodes: with-trend −7.9 vs counter-trend −53.9, both halves.
2. Short-horizon holding was the losing regime.

Both point Velocity toward with-trend, longer-horizon positions.

## 7. The loss path

- **Adverse excursion** (worst point during the trade; the MFE/MAE fields are partly corrupt, so read this as indicative): median −20.5, p25 −36.5, p10 −56.4, p5 −72.3. 53 losers went below −50 at some point.
- **158 trades never reached +10 gross**, and they averaged −23.8 at exit. S194's live cohort: 29 of 45 net losers never reached +10; 15 were contained near flat and 14 lost deeper.
- **Of 135 trades that peaked at +20 or more, 45 still closed at or below zero gross** (give-backs). This was the target of V8.15's give-back lock, which later averaged +20 on 23 exits.
- The STALL-CUT discovery (S40) still stands: on the pooled June/July data, every trade still open at 15 minutes without having reached +10 bps lost (8/8). Cutting them recovered +139.7 bps pooled, positive in both halves. Its equity analog, a "never-green" early cut, is a hypothesis for Velocity's exit research, not a rule.

## 8. What the money numbers mean in dollars

The account was a small test account: 75.6 USDT in isolated margin on 2026-10-04. Dollar losses were therefore small; S194 found −$5.49 over the 50-trade review and −$3.49 across 36 V8.41 trades. **The evidence value is in bps and in the method, not in the dollar figure.** A Velocity pilot should likewise be sized so the learning is real and the dollars are bounded.

## 9. What is not covered, and how Sprint 1 should close the gaps

| Gap | How to close it |
|---|---|
| Trades before 2026-05-29 (V7.x since February; the Kraken era in January–February 2026) | search `~/Desktop/BOT Versions/` logs (`.rtf`) and older PRL folders on the iMac; label as reconstructed |
| Booked fee basis differs by era | recompute net from exact fills and the exchange account ledger (V1's `scripts/ops/fee_truth_check.py`, `kcs_ledger_check.py` patterns) |
| Corrupt MFE on 35 rows | rebuild excursions from heartbeat prices (V1's loss-forensics method) |
| No formal audit receipt | re-derive through the managed audit runner (the V1 fresh-evidence gate) |
| Per-trade sizes vary | add dollar P&L and notional per trade from the ledger to separate "bps right, size wrong" cases |
