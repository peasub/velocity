# Appendix 05: V1 core trading path, an engineering reference

**Prepared:** 2026-10-04 by Claude (Opus 5.5) on the MacBook Air, read-only.
**For:** future Velocity 2.0 build sessions (Claude or Codex) and the operator.
**Read after:** `00_README.md`, `01_V1_LESSONS_RESEARCH.md`, `04_V1_PERFORMANCE_DEEP_DIVE.md`. This file does not repeat their performance tables. It goes one level down: how each part of V1's live decision path worked, from the source code, and what Velocity should do with it.

**Sources and their state:**
- V1 repo `~/Documents/kucoin_bot_project` at commit `a454538f` (2026-10-04 11:11 PDT). This is the exact commit the iMac runs as V9.54: the mirrored `P5/runtime_applied_config.json` shows `release_commit = a454538f…` and `bot_version = kucoin_bot_V9.54`. So every `file:line` below is the live code, not a stale copy.
- Obsidian vault `~/Documents/Obsidian/VELOCITY BOT/` (pages named in each section).
- Live evidence mirror `~/kucoin-runtime-mirror/imac/CURRENT/runtime/` (read with private scratch scripts only; no report writer was run).
- Nothing was modified: no repo, vault, mirror, git or config change; no SSH.

**Evidence labels:** **PROVEN** = measured or read in the cited source · **INFERRED** = reasoning from proven facts, not measured directly · **PROPOSED** = a recommendation for Velocity · **UNVERIFIED** = not checked.

**Velocity dispositions used below:** KEEP (port as is, with tests) · KEEP-REWRITE (keep the idea and contract, rewrite the code for equities/IBKR) · RESEARCH (a hypothesis to test in Velocity, not a design input) · REMOVE (do not carry) · ARCHIVE (keep only as a documented lesson).

---

## 0. Summary for the operator (plain English)

V1 was a single program that woke up every second, looked at the ETH price, asked six small "workers" whether to buy or sell, passed any idea through about 30 filters and a scoring "brain" (ORCH V2), and then placed maker limit orders on KuCoin margin. Once in a trade, about 15 different exit rules competed to close it.

The ten things that matter most for Velocity:

1. **The biggest winners were capped by a resting order, not by the market.** PROVEN: every one of the 20 "TP2" trades in the 353-trade book closed at a blended +89 to +92 bps. The code (`execution.py:3901-3950`) places 20% of the position at about +50 bps and 80% at exactly +100 bps; 0.2 × 50 + 0.8 × 100 = 90. No trade in the whole 353-trade book closed above +92 bps gross. The design said "ride the big move, 40 bps is the floor, not the target", but the implementation put a hard ceiling at +100. A trend thesis was traded with a capped payoff.
2. **The "ride" geometry was lopsided.** INFERRED from code: a with-trend "held ride" (V9.49+) has a 200 bps wide stop (`config.py:532`) and a maximum blended win of about +90 bps. If losers ran to that stop, it would need to win about 69% of the time (200 / 290) before fees to break even, while the book won 36%. Earlier exits (stall cut, thesis, sidecar) shrink the loss side in practice, so the true break-even rate is lower but UNVERIFIED.
3. **The brain ranked a population that had no edge.** PROVEN: ORCH V2 only re-orders candidates the workers already proposed and ~32 filters let through. Its own evaluator found no positive-EV cell in any pool (OR03, V8.17, S173). Re-ranking cannot create edge.
4. **The brain learned only from its own fills, which can lock it shut.** PROVEN (S173): with the act floor at 0 bps, none of 72 cells could ever clear it, and because no trade happened the evidence could never change. The fix idea, pricing every candidate counterfactually, is the single most important research pattern to carry.
5. **Silent wiring defects changed live behaviour for weeks.** PROVEN: a telemetry-only call mutated live state and unbound the ride plan for 40 entries (RNA-S26); the fee was double-counted in the EV from V8.0; a dashboard JSON overrode a "single-knob rollback" (V8.17.1). None of these were bad trading ideas; all were plumbing.
6. **Every serious incident was a disagreement between the bot's state and the exchange's.** PROVEN: ghost double fill (V7.4.4), a late partial fill adopted as a reversed position (V9.49-T006), a settlement record overflow that latched trading off for 6.5 hours (V9.52-T005), and two retry paths that could declare a real position flat (S194 FX-20/21). The exit path had at least five independent owners of position state.
7. **The regime model's direction read was contrarian and its labels were inconsistent.** PROVEN: the DMI direction bias predicted the next 15 minutes the wrong way (IC −0.14, follow −2.8 bps; S171). The hysteresis layer rewrites the regime *name* but not its probabilities, so the live log shows rows like `reg=CHOP p=0.60` (trend probability 0.60 under a CHOP label).
8. **Worker refusals were right; worker entries were not.** PROVEN (S171): every measured refusal rule "earned" (the refused trades would have lost 25–44 bps net), but the trades the workers did take also lost. Filters can avoid losses; they did not find gains.
9. **Configuration outgrew human review.** PROVEN: `config.py` has 1,077 dataclass fields, 295 booleans and 241 distinct `*_enable` switches (402 lines mention `_enable`; the "402 knobs" figure quoted elsewhere counts lines, not knobs). On the live process 243 booleans are ON. Some live switches run a policy the research had rejected (OX09 adaptive is live with `POLICY_DISPOSITION = "REJECTED_RETROSPECTIVE_S150"`).
10. **The parts worth copying are contracts, not signals:** durable fsync'd state with an entry fence, a typed immutable decision receipt carried from decision to execution, a settlement outbox that books P&L only from exchange fills, an explicit startup quarantine with arm proof, a canonical trade ID, and recording every refusal with a reason.

---

## 1. Process model

### 1.1 `main.py`: startup

| Item | Detail |
|---|---|
| Purpose | Start the live bot safely: refuse unmanaged starts, record what config the process actually loaded, reconcile with the exchange, warm caches, launch tasks. |
| Inputs | API keys (env), `config.CFG` (+ `P5/knob_overrides.json`, operator fee/min-edge JSON), managed-release environment (`KUCOIN_RELEASE_COMMIT`, nonce). |
| Outputs | `P5/runtime_applied_config.json` (what this PID really loaded), log rows `KNOB_OVERRIDES_APPLIED`, `RUNTIME_APPLIED_CONFIG`, `RELEASE_STARTUP_EXCHANGE_TRUTH`, `CANDLES_LOADED`. |
| Key functions | `main()` main.py:214; managed-start refusal :218; `initialize_managed_quarantine` :266; override telemetry :287; bot-truth receipt :295-370 (atomic tmp + `os.replace`, mode 0600); `launch_managed_sidecars` :408; `self_test` :416 (engine.py:2135); `record_startup_exchange_truth` :424; 1m/5m/15m/1h candle preload :441-465; four async tasks `ws_loop`, `candle_refresh_loop`, `engine_loop`, `latency_watchdog_loop` :471-474, plus an optional support-agent task :476. |

**Order of startup (PROVEN, main.py:214-485):** release-start check → credential check → managed quarantine (fresh process nonce invalidates any previous arm receipt) → log applied knob overrides → write the bot-truth receipt → launch child sidecars (P5 macro/news, dashboard) → construct client and self-test → read-only exchange truth receipt → candle warm-up → start the four loops.

**What worked (PROVEN):**
- **Startup quarantine plus explicit arm.** A managed process starts with new entries blocked. Exits stay available. Entries open only after a separate arm request passes a fresh read-only exchange check, and even then the arming loop iteration stays blocked; the *next* loop must revalidate the whole receipt chain (engine.py:640-700; log `RELEASE_ENTRY_AUTHORITY_VERIFIED`). This is the code form of the master prompt's §28 "reconcile, then enable".
- **Bot-truth receipt.** Writing what the running PID loaded (fees, knobs, release commit) ended the V8.16/V8.17 confusion where the dashboard displayed its own import-time copy of the config (vault `versions/V8.17.1.md`).

**What failed (PROVEN):**
- Child sidecar launch and its health logging failed silently for days: the supervisor's monitor ran on a thread, `asyncio.create_task` raised "no running event loop", and a bare `except` swallowed it, so every restart/give-up row was dropped (main.py:390-398 comment, "TELEMETRY FIX 2026-06-12").
- The trading process also owned ~20 advisor sidecars and a dashboard. Their process names later collided with an ops sweeper (RNA-S07, cited in `01_…` §10).

**Velocity disposition: KEEP-REWRITE.** Keep: start quarantined, reconcile with the broker, write a "what I actually loaded" receipt, require an explicit arm whose effect is verified on the next cycle. Change: do not launch advisors from the trading process; use the master prompt's supervised service model (§55). Equity translation: the arm check reads IBKR account, positions, open orders and recent executions (§28 steps 3-7) and the PAPER/LIVE account identity.

### 1.2 `engine.engine_loop`: the heartbeat cycle

**Cadence (PROVEN):** the loop ticks about once per second (`asyncio.sleep(1)` at engine.py:2120). Three clocks sit inside it:

| Clock | Knob (config.py) | Live value | Evidence |
|---|---|---|---|
| Telemetry heartbeat row `HB` | `hb_sec` :1254 | 15 s | 351 `HB` rows between 09:46:06 and 11:17:18 PDT on 2026-10-04 (V9.53 log in the mirror) = one per ~15.6 s |
| Decision cycle when FLAT | `decision_sec_flat` :1256 | 60 s | |
| Decision cycle in a position | `decision_sec_active` :1257 | 20 s | |

(The "~5 s heartbeat" in `01_…` §2 refers to an older era or to a different measure; on V9.53 the `HB` row is every ~15 s. UNVERIFIED which.)

**One loop iteration, in order (PROVEN, engine.py:626-2130):**

1. **Release quarantine check** :640 → if quarantined, block entries and cancel any pending entry (`_cancel_managed_quarantined_entry`).
2. **Pause** :701 (`pause_until`; with `pause_entries_only=True` it blocks only entries).
3. **HALT** :717 → sleep 5 s and `continue`; auto-recover to FLAT after `halt_cooldown_sec` (60 s) if the fatal-error budget (`error_budget_max` = 8) has recovered.
4. **Heartbeat** :736 (every 15 s) → `build_snapshot`, one long `HB` key=value row (price, spread, regime, ADX/DI, position, TP levels, vol, RSI, OBI, balances, liabilities, `net_asset`, WS age, candle ages, error count), then `run_phase_d_heartbeat` :826 (PSYCH, OU, Hawkes advisory sidecars; log-only).
5. **Decision gate** :830 → skip unless 60 s (flat) or 20 s (in position) passed.
6. **Fresh snapshot**, adverse-selection monitor :847 (can pause entries 900 s), opportunity-cost decay :865, `ACTIVITY_WARN` :887 (a ≥ threshold 30-minute move while idle; records the move's side).
7. **Settlement outbox** `service_pending_exit_accounting` :898 (runs even when the book is degraded; sends no orders).
8. **Degraded book** :903 → skip trading.
9. **Ghost exit guard** :910 → if a cancelled exit order is still under watch and the bot is FLAT, skip trading.
10. **Reconcile** :920 `reconcile_orders`, `cancel_if_stale` :921, `maintain_entry_order` :923 when ENTRY_PENDING.
11. **Margin debt cleanup** when FLAT :931 (repay idle borrowed inventory before any new entry).
12. **Managed arm request** :939 (only when FLAT, quarantined and debt-clean).
13. **If FLAT:** cooldown, debt, pause, stale candles :977, order-ops degraded :982, exit in flight :986 → `collect_intents` :990 → quality advisory fold :1042 → `orchestrate` :1328 → decision logging (`ORCH_NO_INTENT` :1751, `ORCH_STANDDOWN` :1769) → protections / RiskEngine :1786-1843 → maturity and recovery-size adjustments :1845-1905 → `place_entry` :1926.
14. **If IN_POSITION:** excursion tracking :1930 → TP placement and float updates :1958-1964 → exit decision via `decide_exit` / `exit_signal` :1975-1977 → `execute_exit_ladder` :2053, or an `EXIT_STANDDOWN` log when a max-hold position is being held on purpose.
15. **If EXIT_PENDING:** a maker exit older than `exit_pending_timeout_sec` (120 s) is cancelled and the state returns to IN_POSITION for a retry :2069-2110, unless the ghost guard owns that order.
16. **`state_save`** :2114 every iteration; failure logs `STATE_PERSISTENCE_BLOCK` and fences entries.
17. **Exception handler** :2120 → `ENGINE_ERR`, error budget, HALT after 2 × budget fatal errors.

**What worked (PROVEN):**
- A single dispatcher with a fixed order: settlement and reconciliation always run before any new decision, and exits stay serviceable while entries are blocked (comments at :636 and :895-898).
- Every refusal had a log reason, rate-limited (`ORCH_NO_INTENT`, `ORCH_STANDDOWN`, `ENTRY_BLOCKED …`, `PROTECTION_BLOCK …`). This is what later let S171 price 6,266 refused beats.

**What failed (PROVEN):**
- `engine_loop` is 1,534 lines (601-2135) mixing decision, telemetry, shadow experiments and order maintenance. Shadow telemetry ran inside the live decision path on live state; that is the direct cause of RNA-S26 (§4.6).
- Many steps are wrapped in `try/except Exception: pass` (e.g. :845-857, :859-868, :870-893). A failing step simply vanishes. The worker layer swallowed exceptions the same way until 2026-08-12 (strategy.py:2140-2156 comment: "a dead worker used to be indistinguishable from a legitimate decline").
- The HB row is a free-text key=value string. One field (`vol`) printed at 2 decimals rendered every value as `0.00` for months, so offline replays of the volatility gates were blind (engine.py:748-758 comment, S135).

**Velocity disposition: KEEP-REWRITE (the step order), REMOVE (the loop).** Velocity decides on daily bars (`01_…` §0 item 2), so the "loop" becomes an event schedule: pre-open reconciliation → data-quality gate → candidate scoring → risk approval → order intent → fills → end-of-day settlement. Keep the invariant order (settle and reconcile before deciding; exits never blocked by entry blocks). Structured JSON logs with typed fields, never parsed strings.

### 1.3 `snapshot.py`: what a market snapshot contains

**Purpose:** one frozen view of market and account per decision. `build_snapshot` snapshot.py:167; dataclass `Snapshot` models.py:391.

**Contents (PROVEN, models.py:391-447):** price, bid, ask, spread; RSI, fast/slow EMA, ATR as a fraction of price (`atrp`), 60-bar VWAP, 3- and 5-bar 1m returns; the combined `Regime`; candle ages and `candles_stale`; `book_degraded`; the TP surface (`tp_req`, `tp1_eff`, `tp2_eff`, `tp_mode`, volatility normalisation fields); position (qty, USD, average cost, uPnL, age, side); account (quote/base free, total and **liabilities**); open-order counts and query-failure flags; top-of-book sizes and order-book imbalance; and `book_source_ts`, the receipt time of the WS quote.

**Notable mechanics (PROVEN):**
- Quote from the WebSocket cache first; REST fallback when WS is older than 8 s (snapshot.py:182); on REST failure it reuses the cached price and marks `book_degraded` (:192).
- `book_source_ts` is frozen before the first `await`, so later WS ticks cannot mislabel an older quote (S154 fix, snapshot.py:176-180).
- Candles are stale when the 1m or 5m refresh is older than its limit or in the future (:404-410).
- `tp_req = fee_buy + fee_sell + spread + adverse_select_pct + min_net_edge_pct` (tp.py:275). With live values 15 + 15 + ~0 + 10 + 10 bps this is about 50 bps: the minimum move a trade "needed".

**What failed:** the snapshot mixes raw market data with derived strategy outputs (the TP surface and the regime). A change to TP logic changes "the market snapshot". INFERRED.

**Velocity disposition: KEEP-REWRITE.** A typed, immutable, point-in-time snapshot with explicit as-of timestamps per field is exactly master prompt §15/§46. Separate raw observations (bar, quote, account) from derived features and from strategy outputs, and store a hash or reference in the decision ledger.

### 1.4 State machine and persistence (`state.py`, `models.BotState`, `durable_json.py`)

**States (PROVEN, models.py:129):** `FLAT → ENTRY_PENDING → IN_POSITION → EXIT_PENDING → FLAT`, plus `IN_POSITION_RECOVER` (position exists but average cost unknown; engine.py:1946-1952) and `HALTED`.

**What is persisted (PROVEN, models.py:128-324; state.py:66-150):** mode, side, direction, qty, average cost, open time, peak price, cooldown; the four order references (`entry_order`, `tp1_order`, `tp2_order`, `exit_order`, each `OrderRef` = id, client id, side, Decimal price and size, created time, purpose); exit in-flight flag and attempts; ghost-exit guard fields; the canonical trade ID namespace and sequence; the entry's TP geometry and **ORCH mode receipt fields** (`entry_orch_mode*`, `entry_daily_trend_hold`); protection state (consecutive losses, daily P&L in bps, last exit details); the **pending exit accounting record**; error timestamps; and a shadow `OrderManager`. Volatile caches (balances, OBI, markouts, excursions) are deliberately not persisted (state.py:122-140).

**Durable write (PROVEN, durable_json.py:8-29):** write to a temporary file, `fsync` the file, `os.replace`, then `fsync` the directory. Acknowledged only after both syncs. Non-finite Decimals or floats raise before writing (state.py:50-63).

**Entry fence (PROVEN, state.py:34-47):** `entry_persistence_blocker` returns a reason, and blocks new entries, when the last load failed, the last save failed, protection accounting failed, or any exit settlement is still pending. A load failure is never overwritten with a fresh FLAT default (state.py:68-70). This is RNA-B03.

**What failed (PROVEN):**
- `BotState` is a mutable bag of ~150 fields, and code adds undeclared runtime attributes with `setattr(st, "_something", …)` everywhere (e.g. `_daily_trend`, `_worker_eval_errors`, `_ox07b_ride_armed`). State and scratch space are the same object. That is how a "telemetry" call could change the live decision (§4.6).
- The state machine is implicit: `mode` is a string and transitions happen in many files (engine, execution, reconcile, ghost guard, settlement). The master prompt §27 warns against exactly this ("Do not infer state from scattered booleans").
- `state.json` once had to be repaired by hand with a script while the bot was stopped (S193, `repair_t005.py`).

**Velocity disposition: KEEP-REWRITE.** Keep fsync'd atomic writes, refusing to overwrite unreadable state, and the entry fence. Rewrite as an explicit per-order and per-position state machine (§27 states) with one transition function, persisted in a database with migrations, and no ad-hoc attributes on the state object.

---

## 2. `regime.py`: market regime classification

| Item | Detail |
|---|---|
| Purpose | Label the market TREND / CHOP / SQUEEZE / MIXED (and BREAKOUT via hysteresis), with probabilities `p_trend`, `p_chop`, `p_breakout` and a direction bias −1/0/+1. |
| Inputs | 1m and 5m highs/lows/closes (≥ 80 bars). |
| Outputs | `Regime` dataclass (models.py:47): name, the three probabilities, ER, BBW, ADX, +DI, −DI, `direction_bias`, z-scores, reason. |
| Key functions | `classify_regime_prob` regime.py:104 · `combine_regimes` :246 · `compute_direction_bias` :303 · `apply_regime_hysteresis` :341 · `classify_regime_C` :43 (legacy) |
| Knobs | `regime_model="prob_z"`, `regime_z_window=100`, sigmoid k 1.6 / θ 0.35, weights ADX 0.34 / BBW 0.28 / ER 0.22 / DMI 0.16 (config.py:1155-1162); hysteresis enter/exit trend 0.65/0.60, chop 0.65/0.60, break 0.70/0.62, squeeze z_bbw −1.00/−0.60 (:1343-1350); direction bias DI gap ≥ 2, ADX ≥ 18, p_trend ≥ 0.35, strong bypass ADX ≥ 28 and gap ≥ 8 (:837-846). |

**The math (PROVEN, regime.py:104-243):**
1. Compute series of efficiency ratio (ER), Bollinger band width (BBW), ADX and |+DI − −DI|; z-score the last value of each over a 100-bar window.
2. `composite_z = 0.34·z_ADX − 0.28·z_BBW + 0.22·z_ER + 0.16·z_DMI` (the ER weight is reduced and the ADX weight raised when ER and ADX correlate above 0.20).
3. `p_trend = sigmoid(composite_z)`; `p_breakout = sigmoid(−z_BBW)`; `p_chop = 1 − p_trend`.
4. A "raw ADX trend floor" (V8.14) can raise `p_trend` up to 0.95 when ADX ≥ 22 and the DI separation is clear (:168-189). This fixed the z-score blindness that labelled a strong steady trend as CHOP because its ADX was not unusual *relative to its own recent history* (vault `Orch Files/z-score-trend-floor.md`).
5. Name: SQUEEZE if z_BBW < −1 and p_trend ≤ 0.60; TREND if p_trend > 0.60; CHOP if p_chop > 0.60; else MIXED.
6. Combine frames: `p_trend = 0.40·p_1m + 0.60·p_5m`; the label comes from 5m; DI from 5m (:252-290).
7. Direction bias: sign of (+DI − −DI) when the gap, ADX and p_trend clear their floors (:303-338).
8. Hysteresis keeps the previous label unless the exit threshold is crossed (:341-400).

**Measured verdict:**
- **PROVEN (S171, vault `Research/s171-noise-study.md`):** on 19,462 telemetry samples, the regime DMI `direction_bias` had IC −0.14 at 15 minutes (z 3.28, passing a family-wise bar) and following its sign made **−2.8 bps**; IC −0.147 at 60 minutes and −0.156 at 4 hours, both noise. It is a lagging trend read: it confirms a move after it forms, then the tape mean-reverts.
- **PROVEN (S171):** the regime probabilities were useful as *refusal* inputs. `TPB:p_trend_low` and `MOMO:p_trend_low` refusals avoided trades that would have lost −30 and −44 bps net.
- **PROVEN (live log):** the first V9.53 heartbeat on 2026-10-04 reads `reg=CHOP p=0.60 chop=0.40 … dir=1 adx=27.56`. Hysteresis rewrites only the *name* (config.py:1174-1176 comment says so), so the label and the probability can disagree. Workers read both (`s.reg.name == "CHOP"` and `s.reg.p_trend`), so the same market state can pass one rule and fail another.
- **PROVEN (pack `04_…` §6):** TREND/sell was the biggest loss pocket (−13.6 gross, n 86): the "trend" label plus a short side meant shorting into ETH's rise.

**Velocity disposition: REMOVE (the classifier); RESEARCH (the idea of a regime overlay).** Do not port a 1m/5m z-scored regime. The only regime input that passed a pre-registered bar was the **daily 28-day trend sign** (S180b; §3.4). Equity translation: test simple daily-bar regime overlays (index above/below a long moving average, breadth, volatility regime) as ablations against "always on", one hypothesis at a time. Keep one design rule: a label and its probability must come from one function and never disagree.

---

## 3. `strategy.py`: workers and candidate collection

`strategy.py` is 7,936 lines. The six workers are short pure functions; most of the file is `orchestrate()` (1,480 lines) and `exit_signal()` (742 lines).

### 3.1 The worker contract

**Intent** (models.py:499): side, `strategy_id` tag, `score` (float), `urgency` (0 passive, 1 moderate, 2 taker-eligible), `size_mult`, reason, plus the ORCH mode receipt.

**Scores were not comparable across workers (PROVEN, from the code below):** DIP = p_chop + discount × 100; TPB = p_trend × 1.2; MOMO = p_trend + atrp × 20; VBRK = p_breakout + p_trend; SFOL = p_breakout + p_trend + 0.18; SQMR = p_chop + discount × 100. The legacy ranker compared these numbers directly; ORCH V2 replaced that with EV but still uses the legacy score as its tie-break (orch_v2.py:1241).

### 3.2 The six workers

| Worker | Code | Trigger (PROVEN from code) | Side | Typical refusal reasons (from `diagnose_no_intent` :1739) | Measured result |
|---|---|---|---|---|---|
| **DIP** (VWAP mean reversion) | `_dip_worker` :1065 | Price below VWAP by `disc` (0.18%, 0.12% in CHOP) with RSI ≤ 46 (52 in CHOP) → buy; mirrored above VWAP → sell. Uses DMI bias, or infers a side when bias = 0. Falling-knife and bear-DMI blocks for buys. | both | `DIP:no_discount`, `DIP:rsi_low`, `DIP:no_rally` | gross −8.5 (n 51); DIP/sell −16.3 (21) (`01_…`, `04_…`). Refusal `DIP:no_discount` earned −25.3 net (n 377), `DIP:no_rally` −46.6 (164) (S171). |
| **TPB** (trend pullback) | `_trend_pullback_worker` :1138 | p_trend ≥ 0.60 (bypassed when ADX ≥ 28 and DI gap ≥ 8, or a PS6/MTF trend direction), ADX ≥ 23, DI gap ≥ 3, not SQUEEZE; price within `max_dist` below the fast EMA with RSI in band and not too far above VWAP → buy; mirrored → sell. | both | `TPB:p_trend_low`, `TPB:rsi_band` | gross −0.2 (n 55), both sides ≈ 0; the closest to break-even family. Refusal `TPB:p_trend_low` earned −30.3 (n 479). Family scoreboard best: TPB/buy −1.0 bps under the ride contract (S173). |
| **MOMO** (momentum) | `_momo_worker` :1299; `_momo_shock_side` :1248 | A 3-bar "shock" path first (score from 3-bar return); otherwise p_trend ≥ 0.61 (with the same ADX bypass), ATR% ≥ 0.12%, RSI ≥ 66 for longs (≤ 34 shorts), capped RSI in low ATR, VWAP-premium limit, stricter in MIXED. Urgency allows taker (`momo_use_taker=True`). | both | `MOMO:p_trend_low`, `MOMO:atrp_low` | gross −13.2 (n 84); MOMO/sell −22.4 (34), the worst large cell. Refusals `MOMO:atrp_low` −38.8 (236), `MOMO:p_trend_low` −43.7 (224). |
| **VBRK** (volatility breakout) | `_vol_breakout_worker` :1453 | p_breakout ≥ 0.55 and p_trend ≥ 0.55 (CHOP requires p_breakout ≥ 0.55), price above fast EMA, RSI/ATR overheat cap. **Buy only** (shorts handled by SFOL). Taker-eligible. | buy | `VBRK:p_break_low`, `VBRK:p_trend_low`, `VBRK:overheat` | gross +4.0 (n 27), positive but far below the fee. Refusal `VBRK:p_break_low` −33.8 (257). |
| **SFOL** (short follow-through) | `_short_followthrough_worker` :1543 | Short continuation: p_breakout ≥ 0.60 or p_trend ≥ 0.36 (stricter in CHOP), price below fast EMA, RSI 24–42, VWAP-extension limit. **Sell only.** | sell | (no dedicated diagnosis token) | gross −5.5 (n 76). S171: "SFOL sells grade WRONG_SIDE". |
| **SQMR** (squeeze mean reversion) | `_squeeze_meanrev_worker` :1657 | SQUEEZE label or tight CHOP (p_chop ≥ 0.65 and BBW ≤ 1.2%); price beyond VWAP by `sqmr_disc` with RSI limits; exhaustion guard (near a 30-bar high and falling). | both | (none) | gross +3.9 (n 18); SQMR/buy +5.4 (17), the least-bad family (S171, S173). |

**Additional tags that reached the ledger (PROVEN, strategy.py:2731 and the ORCH supply blocks):**

| Tag | What made it | Status | Measured |
|---|---|---|---|
| **EXPL** | Bounded "exploration lane" candidate on a confirmed trend signal (`_explore_trend_signal` :2488), V8.32 | supply ON (`explore_trend_supply_enable=True`, config.py:3209) but its gate exemptions were rolled back after 6 paid trades, 0 winners, −330.3 bps (config.py:3236-3240) | gross −25.9 (n 10) |
| **ORCHV2** | ORCH V2 mode supply: a candidate synthesised from the ModeDecision (strategy.py:2876) | off | — |
| **OX10** | Window supply: synthesised compass-aligned candidate inside an OX02 window (strategy.py:3002) | off since V8.12 (`ox10_window_supply_enable=False`, config.py:744) | **0 of 6 won**, gross −52.2 |
| **OX12** | Mode supply for SELL when ORCH, MTF and PS6 agree but no OX02 window (strategy.py:2916) | off (config.py:778) | — |

### 3.3 `collect_intents` and the candidate filters

**`collect_intents` (PROVEN, strategy.py:2076-2165):**
- Returns nothing when the spread exceeds `max_spread_pct` or a cooldown is active.
- Stashes per-tick trend directions in **module-level globals** (`_PS6C_WORKER_DIR_PER_TICK`, `_MTF_WORKER_DIR_PER_TICK`) that the workers read to bypass their p_trend floors, and clears them in `finally` (:2090-2121, :2157-2165). If the 1h-agreement direction is silent, it falls back to the floored TREND regime direction (`s3_trend_regime_side_enable`, V8.14.2).
- Runs all six workers; each emitted intent passes the activity-shock filter; worker exceptions are recorded (since 2026-08-12) and the other workers continue.

**Activity-shock filter (PROVEN, strategy.py:1415-1450):** after an `ACTIVITY_WARN` (a large 30-minute move while idle), mean-reversion tags may not fade the shock's side for up to 1,800 s if the move was ≥ 0.65%. Origin: on May 10 the bot warned "buy" and then took two DIP sells. Measured: its refusals earned −66.0 on n 11 (S171; accruing, underpowered).

**`ORCH_NO_INTENT` (PROVEN):** when no worker emits, the engine logs `ORCH_NO_INTENT reg=… ` with the diagnosis (engine.py:1751) and the decision bus writes an `orch_no_intent` row. In the V9.53 morning bus, 43 of 47 decision rows were `orch_no_intent`; `01_…` §13.1 cites 89% of V1 decisions overall.

**Counter-compass block (PROVEN, strategy.py:3070-3105; knob `rebuild_counter_compass_block_enable=True`, config.py:571):** when the multi-timeframe compass (fresh 15m and 1h agree, intensity above the floor) points against a candidate's side, drop the candidate unless the fast 15m frame already leads the candidate's way. Added at V8.14 after the OX era's "8 of 11 losses were wrong side" (vault `Archive/ox-stack-retirement.md`). Refusal-only, fail-open.

**Daily-trend side filter, V9.48 (PROVEN, strategy.py:3107-3127; `daily_trend_side_filter_enable=True`, config.py:580):**
- `daily_trend_from_closes` (strategy.py:2700) = sign of close(D−1)/close(D−29) − 1 on closed daily candles, refreshed hourly in `candle_refresh_loop` (engine.py:378-389), max age 7,200 s.
- Keeps only candidates on the trend's side; otherwise stands down `daily_trend_counter`. Fails open when the trend is missing or stale.
- Evidence (config comment :573-579, vault `Research/s180-structural-alternatives.md`): pre-registered S180b on 875 priced scoreboard episodes, with-trend −7.9 bps vs against-trend −53.9, stable in both halves and in both a down- and an up-trend.

**Daily-trend ride hold, V9.49 (PROVEN, config.py:583-596; execution.py:3017-3040; strategy.py:1982-1984; execution.py:3918-3930):** an entry accepted on the side of a fresh daily trend latches `entry_daily_trend_hold`. The position then (a) uses the ride TP ladder (TP1 20% at the 40–50 bps floor, TP2 80% at ≥ 100 bps), (b) is governed by the OX07 hold (no peak trail, no trailing EMERGENCY, the 200 bps wide stop). Evidence: S182c/d re-priced 485 with-trend episodes: scalp exit −18.9 net vs held ride +8.3, paired +27.2 (halves +25.1/+29.2), worst single replayed trade −230 bps.

**What worked:**
- PROVEN (S171): every measured worker refusal rule "earned": what the rules refused would have lost money. The refusal layer as a whole averaged −35.0 net (halves −41.0/−29.0) on 719 independent episodes.
- PROVEN (S180b): the daily-trend side filter is the one entry-side input V1 ever validated pre-registered, out of sample, in both halves.

**What failed:**
- PROVEN: no worker family had a positive net mean; only VBRK and SQMR were positive gross, both far below cost (`04_…` §6).
- PROVEN (S171): "No rule meets the cost bar. Loosening any worker rule would buy losing entries." The V9.35 trade-to-learn loosening bought data at about −24 bps per trade (`01_…` §7).
- INFERRED: the workers were all 1-minute technical rules (VWAP distance, RSI, EMA distance, ATR%) feeding a 15-minute horizon where S179 measured only ~14 bps of direction information against a 16–30 bps round trip.

**Velocity disposition: REMOVE** (all six workers, EXPL, OX10, OX12, ORCHV2 supply). **ARCHIVE** the refusal-grading method. **RESEARCH** the daily-trend side filter as an equity regime overlay (with-trend only; long/flat first). Equity translation: candidates come from SI2601/SF2601 (master prompt §10-12), not from intraday technical triggers; a "worker" in Velocity is a tested strategy family (§22) that turns an approved candidate into an entry plan.

---

## 4. ORCH V2: the decision brain

Vault: `Orch Files/orch-v2.md`, `Orch Files/mode-controller.md`, `Orch Files/ev-act-floor.md`, `Research/orch-v2-eval.md`, `Research/orch-v2-mode-study.md`, `Research/s164-orch-wiring-trade-plan.md`, `Research/s173-agent-value-orch-lock.md`, `Research/math-formula-audits.md`. Code: `orch_v2.py` (1,387 lines) and `strategy.orchestrate` (strategy.py:2716-4196).

### 4.1 Where it sits

`collect_intents` → `apply_quality_advisory_to_intents` (score penalties) → **`orchestrate`**, which in order (PROVEN, strategy.py line map):
1. clears prior decision receipts, writes a fresh decision ID and calls `orch_v2.select_mode` → `EntryModePlan` (:2731-2810);
2. optional supply adders: ORCHV2 :2876, OX12 :2916, EXPL :2955, OX10 :3002;
3. structural stand-downs: no intents :3009, side disabled :3022, bear/bull extreme vetoes :3051/:3060, no candidate for the regime's side :3065;
4. counter-compass block :3080; daily-trend filter :3114;
5. OX02 direction gate :3129-3226 (off); OX09 vol/adaptive gate :3228-3421 (adaptive live);
6. fee-clearance (ADX) gates :3449/:3549; chop/trend/mean-reversion guards :3567-3763; neutral-regime rules :3832-3852;
7. **EV ranking and act floor** :3867-4107; `neg_ev_unreachable` :4111; `adjusted_score_low` :4123.

There are **32 distinct `_standdown` reasons** in `orchestrate` (count of unique `_standdown("…")` literals). After it come `safety_wall_check` (strategy.py:6816), protections/RiskEngine (§6), and inside `place_entry` the PSYCH and MiroFish protective vetoes and the quality gate (execution.py:3200-3540). INFERRED: a candidate faced roughly 40 serial yes/no checks before an order.

### 4.2 The EV math (PROVEN, orch_v2.py)

**Objective** (`ev_net_bps` :1043):

  EV_net = p_win × E[win] − (1 − p_win) × E[loss] − fee

**Cell statistics** (`compute_cell_stats` :605-735), per (worker tag, side, entry regime):
- Read closed-trade outcomes from the live ledger, plus (when the live version is thin) the cross-version history corpus `PRL/ML_ARCHIVE/latest_brain_ml_training_corpus.csv`, de-duplicated by trade identity; keep the most recent `lookback_n = 300`.
- If fewer than `global_min_n = 20` global rows: cold-start prior p_win 0.40, E[win] = E[loss] = 33 bps (`source="prior"`).
- Otherwise empirical-Bayes shrinkage: λ = n_cell / (n_cell + k) with k = `ev_brain_prior_k = 20`; p_win = λ·p_cell + (1−λ)·p_global; the same blend for E[win] and E[loss] (:721-728). `source="cell"` when n_cell ≥ 8, else "shrunk".
- Outcomes are built **gross** (`outcomes_fee_bps = 0` when `ev_brain_fee_single_count_enable=True`) so the fee is subtracted once, in `ev_net_bps`.

**Expert tilts** (added to p_win, total clamped to ±`ev_brain_expert_tilt_cap = 0.15`, config.py:2892):

| Expert | Function | Weight (config.py) | Status |
|---|---|---|---|
| PSYCH regime direction | `expert_tilt` :747 | 0.0 (:2907), was 0.08 | zeroed: negative measured skill |
| MiroFish h60 lean | `expert_tilt` :747 | 0.0 (:2908), was 0.06 | zeroed (skill_vs_neutral −0.069, n 13,367); MiroFish retired V9.49 |
| ML win-probability (PS4d-at) | `ml_expert_tilt` :803 | 0.10 (:2935) | no qualified model: `model_unavailable`, 45 features not served live (S173) |
| Multi-timeframe bias | `mtf_expert_tilt` :908 | 0.06 (:2975) | the only live tilt; graded NOISE at 15 m (n 79, IC −0.03; S173) |
| PM fusion | `pm_fusion_tilt` :950 | 0.10 (:2993) | applied only when its skill validator passes; it read INVERTED (S173) |

**Ranking** (`rank` :1211): sort by EV, then legacy score, then urgency.

**Act floor** (`act_floor_decision` :1264; enforcement strategy.py:3867-4107): stand down when the chosen candidate's EV < `ev_brain_act_floor_bps` and the evidence is mature (cell n ≥ 20, or global n ≥ 100 with the global fallback on). Ride-mode and budgeted EXPL candidates had exemptions. Live value **−40 bps** (config.py:3247): S172 set it to 0, S173 proved 0 unreachable, S174 restored −40 on operator direction ("we are here to trade").

### 4.3 The mode controller (`select_mode`, ModeDecision)

**ModeDecision** (orch_v2.py:135): mode, side, confidence, horizon, target, stop, trail arm, trail lock, scale-out plan, size multiplier, evidence, reason.

**`select_mode`** (orch_v2.py:275-485), PROVEN:
- Collect direction votes from the local regime, MTF compass, PS6 change-point detector (these three are "anchors"), plus PSYCH, MiroFish, MacroPulse and Hawkes (non-anchors).
- **TREND_RUN** (horizon 60 min, target 100 bps, trail armed at the 40 bps floor, lock 65% of peak, plan `ride_no_pussout`, size 1.10) when ≥ 2 aligned votes with ≥ 1 anchor, or a strong MTF anchor alone.
- **BREAKOUT_EXPANSION** (45 min, target 80) when the regime is SQUEEZE/BREAKOUT or p_breakout ≥ 0.62.
- **RANGE_SCALP** (15 min, target 30, trail arm 10, lock 70%, `tp80_runner20`, size 0.75) on a range score.
- Otherwise **NO_TRADE** (telemetry/fallback only; it never overrode the legacy gates).
- Confidence = **earliness** (PS6 change-point probability, short run length, non-blown-out ADX), not expert agreement. PROVEN (`Research/orch-v2-mode-study.md` via `mode-controller.md`): agreement-based confidence was `CONFIDENCE_INVERSE`: high agreement arrived late, with larger adverse excursion and worse forward net.

**Consumers** (`ev_brain_mode_consumer_enable=True`, config.py:3055): ride-mode EV is priced from the mode plan (`_mode_plan_ev_bps` :1058), against-mode candidates are penalised, execution persists the mode in `entry_orch_mode*` state, the TP consumer uses the ride ladder (§7.2), and `exit_signal` uses the floor trail, 65% lock and `MODE_DEMOTE` exit (strategy.py:7464-7549).

### 4.4 EntryModePlan: the typed decision receipt (S164)

PROVEN (models.py:451-495; vault `Research/s164-orch-wiring-trade-plan.md`): a frozen dataclass carrying the decision ID, mode, side, Decimal geometry and token. It validates itself on construction (mode in an allowed set, side buy/sell, positive horizon, finite non-negative numbers, confidence ≤ 1). It travels on the `Intent` (survives `dataclasses.replace` copies). Execution (`_resolve_entry_mode_fields` execution.py:3864, `_commit_entry_mode` :3875) accepts only a side-matched receipt **from the current decision**; there is no fallback to a shadow cache. This replaced an earlier defect where, if `select_mode` raised, a stale same-side shadow stash from a previous decision was accepted as the plan.

### 4.5 The fee double count (PROVEN, `Research/math-formula-audits.md`)

From V8.0 until the 2026-06-19 fix, historical outcomes were already **net** of fee and `score_intent` subtracted the fee **again**. Ranking order did not change (a constant shift per data-rich cell), but absolute EV, the act floor and mode-vs-scalp comparisons were wrong. On the history corpus the buggy EV stood down 25 of 25 data-rich cells; the corrected EV 21 of 25. The fix is the `ev_brain_fee_single_count_enable` knob (config.py:2868; orch_v2.py:1122-1124).

### 4.6 The S26 unbinding defect (PROVEN, `RNA.md` line 16)

- The engine runs a telemetry-only call (`quality_shadow_orchestration_token`, strategy.py:6869; called at engine.py:1919-1924) between the live `orchestrate` decision and `place_entry`.
- That shadow call ran `orchestrate` again **on the live BotState**, and `orchestrate` starts by writing a fresh decision ID.
- So `place_entry` correctly refused the real `EntryModePlan` as "not from this decision" (the S164 binding worked as designed) and every ride-tagged entry got the legacy full-size TP with no ride trail.
- **Live counts:** V9.16–V9.20 armed 8 of 8 ride-tagged entries; **V9.22–V9.45 armed 0 of 40**. All 14 trades from V9.35 to V9.45 ran the legacy exit while the close-out yardstick priced the ride contract.
- The S164 tests never ran the engine's real call order. The agents' meeting carried the symptom ("confirm RIDE_MODE_ARMED on the next trend") for 4 meetings without finding it.
- **Fix (V9.46):** the shadow call runs on a shallow copy and restores the function attributes (which also stopped it re-arming supply cooldowns and spending the explore budget); a regression test runs ORCH → shadow → `place_entry`. Live proof: 16 of 16 ride-tagged entries armed on V9.46.

### 4.7 The absorbing no-trade lock (PROVEN, S173)

- The brain learns only from **closed trades**. With the act floor at 0 bps (V9.30), `orch_v2_eval.act_floor_reachability` ran the live functions on the live config and corpus (917 closed trades, last 300 used): **none of 72 cells** cleared 0, even with the full +0.15 tilt or a confidence-1.0 ride plan. Best ceiling −10.7 bps (SQMR/buy/CHOP, n 15). TREND_RUN topped out at −24.8 bps.
- No entries → no new closed trades → no change in evidence → permanent stand-down.
- The counterfactual family scoreboard (every candidate priced under the ride contract with its mirror) agreed that no family cleared the fee, so standing aside was *correct that day*. The defect was that the brain **could not change its mind**.
- S173's remedy (M15, proposed, not built): feed ORCH cell evidence from the scoreboard's priced candidates, because direction and exit outcomes are observable whether or not you trade; only execution effects need real fills.

### 4.8 What ORCH V2 did well conceptually

| Idea | Why it is right | Evidence |
|---|---|---|
| One explicit objective with cost inside it | Replaced unitless hand-tuned multipliers (`adj = base × pri × route + boosts`) with expected net bps; the fee is in the objective, not a gate | orch_v2.py:1-50 docstring; vault `orch-v2.md` |
| Side vs act separation (meta-labelling) | Workers pick direction; the brain decides whether and which | orch_v2.py docstring (López de Prado) |
| Empirical-Bayes shrinkage | Thin cells borrow strength from the global estimate instead of over-trusting n = 3 | orch_v2.py:721-728 |
| Bounded experts with one shared cap | No single advisor can hijack the decision; zeroing a bad expert is one number | orch_v2.py:1158-1160; math-formula-audits |
| Pure module, no broker access | Cannot place, size or bypass gates; fully testable offline | orch_v2.py docstring "SAFETY" |
| Typed decision receipt bound to execution | The only way a plan reaches an order is through an immutable, validated object tied to the current decision | models.py:451-495 |
| A one-line token per decision | `ORCH_V2_SHADOW` / `ev_shadow_token` (:1247) shows p_win, E[win], E[loss], fee, tilts, source, n | made every later audit of the brain possible |

### 4.9 Why ORCH V2 failed

1. **It could only re-order a population without edge.** PROVEN: OR03 `NO_POSITIVE_EV_CELL` (268 trades), V8.17 corrected pool still no positive cell, S173 72/72 cells below 0. S39: winners and losers were indistinguishable at entry; 4 of 8 pooled winners sat *below* the −40 floor (`Research/orch-v2-eval.md`).
2. **Its labels were bandit feedback from a moving exit policy.** PROVEN: the cell outcomes mixed scalp exits, ride exits, OX stops and later the held ride. The "same" cell meant different trades from version to version. Until V8.17 the reader was **TP-blind** (EXIT_DONE rows only; TP-completed winners invisible) and keyed outcomes to the *exit-time* regime (`Orch Files/orch-v2.md`).
3. **Its inputs were mostly noise, and some weights were inverted to skill.** PROVEN: PSYCH (negative skill) carried the largest tilt (0.08); the only positive-skill input (MTF, IC +0.102 at the time) carried the smallest (0.06) (`math-formula-audits.md`). Later MTF itself read noise at 15 m.
4. **Its plan did not reach execution for weeks** (S26, §4.6) and its earlier mode cache could hand execution a stale plan (S164).
5. **Its formula carried a fee double count** for its first ~6 weeks (§4.5).
6. **Its floor was either useless or a lock.** At −40 bps it admitted trades expected to lose up to 39 bps (a loss-containment rule, not a profit rule); at 0 it locked the bot permanently (§4.7). INFERRED: a floor applied to a learner that only sees its own fills has no safe setting.
7. **The cell key was crypto-intraday-specific.** (worker tag × side × 1m/5m regime label) is meaningless for equities.

**Velocity disposition: REMOVE** (the ranker, the cells, the mode controller's crypto geometry). **KEEP-REWRITE** five ideas: cost inside an explicit objective; shrinkage for thin groups; bounded, individually zeroable model inputs; the typed immutable decision receipt; one compact explanation token per decision (master prompt §68 explainability). **RESEARCH:** pricing every SI2601 candidate every day, traded or not, against matched controls: the M15 remedy, and the core of `01_…` R3.

---

## 5. The OX gate stack (OX01–OX12)

Vault: `Orch Files/ox-gate-stack.md`, `Archive/ox-stack-retirement.md`, the per-gate pages. Mental model at the time: **gate → supply → regime → ride → budget.**

| ID | Name | What it did | Status now (live config) | Evidence |
|---|---|---|---|---|
| OX01 | Window geometry study | Replay of 23 MTF windows / 625 entries: the live 20/40 stop/target was the worst shape (−19.6 net/trade); viable shapes started near stop 40–50, target 100–120 | research | `Research/ox01-window-geometry.md` |
| OX02 | Direction gate | Act only inside a fresh window where 15m and 1h agree with intensity ≥ 0.30, aged 10–60 min, no pullback, drift aligned | **OFF** (config.py:429) | 0 tradeable windows on a 7.5%-range day; 1h-lag blindness |
| OX03 | Horizon stop | Flat 50 bps stop for OX02-gated entries instead of the 20 bps prove-it phase | inert (OX02 off) | `Orch Files/ox03-horizon-stop.md` |
| OX04 | Window budget | One position per window | OFF (config.py:799) | |
| OX05 | Ride exit | Gated entries use a ride trail (arm +40, lock 65%) instead of the scalp trail (arm +10, lock 70%) | ON (config.py:509) but only for gated entries | n 9 big moves, +103/trade, 100% win (config comment :498-508); tiny sample |
| OX06 | Ride selector (ML) | Predict which windows become big moves | rejected | AUC 0.571 pooled / 0.511 fold-mean on 81 windows (`Archive/ox06-ride-selector.md`) |
| OX07 | Hold-to-target ride | Wide stop (200 bps), big target (300 bps), exit on target / stop / compass flip; no peak trail | ON (config.py:530); now also governs daily-trend holds | "+68.4/trade" on June corpus; **−47.8/trade on the July tape** (`01_…` §3) |
| OX07b | Sidecar-confirmed ride arm | Arm the OX07 hold when the compass confirms the position side; `OX07_FLIP` exit on a genuine flip | ON (config.py:545) | strategy.py:1970-2056 |
| OX08 | Loosen entry (strong 15m, lagging 1h) | Enter when 15m strong but 1h neutral | rejected | −20 to −56 bps/trade OOS at every setting (`Archive/ox08-rejected-loosen.md`) |
| OX09 | Regime-vol deployment gate | Stand down when 24h realised vol < 45 bps; later an "adaptive" EWMA drift/noise version | legacy master OFF (config.py:619); **adaptive live** (:625-626) | V8.9.5 OOS: cut 94% of chop loss, kept 94% of trend profit; adaptive version failed its S150 retrospective test but went live by operator directive (ox09_adaptive.py:22-27); S171: its refusals earn |
| OX10 | Window supply | Synthesise a candidate when a window is open but workers are silent | OFF (config.py:744) | **0 of 6** won |
| OX11 | Entry re-anchor | Restart OX02's entry clock when a watch window becomes tradeable | inert | config.py:449-459 |
| OX12 | Mode supply (SELL) | Synthesise one SELL when ORCH/MTF/PS6 agree without an OX02 window | OFF (config.py:778) | "same failed family as OX10" |

**Why it was retired (PROVEN, `Archive/ox-stack-retirement.md`):** the OX era V8.9 → V8.11.2 made **11 trades, 1 net-positive, ≈ −769 bps**; on the V8.12 ledger, 8 of 11 losses were **wrong side** and 2 were **give-backs** (+24 → −69, +38 → −51) while 1,491 bps of big windows passed by. The two root failures were the 1h-lag blindness and the z-score regime blindness, "both wait on a laggy regime read while the fast signals aren't wired to trade". All 12 OX masters were turned off on 2026-06-27 and the stack was rebuilt selectively (counter-compass block, OX07 ride re-attach, OX09 re-enabled).

**The kept lessons L1–L5 (PROVEN as recorded; INFERRED status after later evidence):**

| Lesson | Text | What later evidence says |
|---|---|---|
| L1 | Ride the big move with a wide stop | The founding study was an era artefact (June crash tape +; July tape −47.8). The wide stop survives in V9.49's held ride, but with a capped TP2 (§7.2). |
| L2 | Only deploy in a tradeable high-vol regime | OX09 refusals earn (S171), but no deployed regime made money either. |
| L3 | Higher-timeframe confirmation must be fast enough (30m + velocity; never hard-require the 1h) | Sound; superseded by the daily trend, which is slow on purpose and passed. |
| L4 | Never fabricate supply into a gate's blind spot | Strongly supported (OX10 0/6; EXPL 0/6 paid). |
| L5 | Removing a bad layer ≠ profit; profit is right side + the ride | Supported: V8.14–8.42 was the best era and still −1.9 gross. |

**Velocity disposition: ARCHIVE.** Equity translations of L2–L5: (L2) test a volatility/market-regime overlay as an ablation; (L3) do not stack confirmations whose lag exceeds the holding period; (L4) never manufacture candidates outside the approved SI2601 universe; (L5) judge every gate by what it refuses versus the average refused-candidate outcome, not by the P&L of what remains.

---

## 6. Hard gates, `risk_engine.py`, `protections.py`

### 6.1 The five hard gates

PROVEN (vault `other/immutable-floor.md`): 1. HALT state · 2. ghost / order-corruption guard · 3. active position / exit in flight · 4. stale state · 5. order-ops degraded + funds/quantity minimums + protections. "Never scored, recommended away, or bypassed — not by ORCH V2, not by ML, not by any sidecar."

Where they live in code (PROVEN): HALT engine.py:717-734; ghost guard engine.py:908-917 and execution.py:2545-2886; position/exit-in-flight engine.py:984-988 and `risk_engine._entry_state_check` risk_engine.py:39-83; stale candles and book engine.py:900-906, :975-979; order-ops degraded engine.py:980-983 (set by cancel-failure streaks, execution.py:2506-2522); funds and minimums in `place_entry` (execution.py, `ENTRY_SKIP` rows around :3676-3711); entry persistence fence state.py:34.

**What worked:** PROVEN (`01_…` §9 item 4): "Hard gates were never the problem and stayed final." They prevented worse outcomes in every incident in §7.5.

### 6.2 `risk_engine.py` (194 lines)

| Function | Line | Checks |
|---|---|---|
| `_entry_state_check` | :39 | local position proven flat; no exit in flight; no tracked entry order (unless replacing the same ID); valid risk clock; side enabled |
| `RiskEngine.pre_entry_check` | :90 | the above + finite position notional + delegates to `protections.check_entry_allowed`; malformed verdicts fail closed |
| `pre_order_check` | :149 | positive price and quantity, valid side |
| `pre_submission_check` | :167 | authoritative check before every entry REST submission |
| `divergence_token` | :180 | shadow-compare inline vs RiskEngine verdicts (`RE_DIVERGE`) |

`risk_engine_use=True` (config.py:2496) makes it authoritative. Design merit (PROVEN, engine.py:1786-1843): a verdict must be exactly `(bool, str)`; any exception or missing dependency is treated as **blocked** (RNA-B01: "dependency/import/logging failures never authorize entry").

### 6.3 `protections.py` (400 lines)

`check_entry_allowed` (protections.py:24-58) runs, in priority order: accounting failure or pending exit settlement → low conviction (p_trend < 0.20) → emergency same-direction cooldown (30 min) → give-back guard (20 min after a profitable-then-losing exit) → profit-exit cooldown (10 min after a ≥ 20 bps win, same direction) → consecutive-loss halt → daily-loss halt.

| Protection | Legacy setting | With the fee safety net (live) |
|---|---|---|
| Consecutive losses | 6 losses → 20 min pause (loosened from 3/45 at S175) | **3 real losses → 120 min pause** |
| Daily loss | −600 bps (loosened from −200), with a reduced-size recovery after 120 min; hard stop at 2× | **−100 bps real net, rest of the Vancouver day, no recovery** |
| P&L basis | model fee 30 bps RT | measured fee (16 bps) |

(config.py:1411-1466; `fee_safety_net_enable=True` :1460.)

**Fee safety net (S190, PROVEN by its pre-registered study as quoted in config.py:1446-1459):** on 132 realised trades over 32 days, it would have saved 34% of the loss (54% since V9.35), worst day −486 → −172 bps. **It does not pick losers better than chance** (random-removal percentile 35): "a loss cap while the bot has no edge, not an edge."

**Accounting defects found in protections (PROVEN, config.py:1430-1440):** until V8.27 the protection P&L was gross (fee-blind), so on 2026-07-20 the true day crossed −200 net at −236 while the counter read −116 and never halted; TP-completed trades bypassed protection accounting entirely, so two +60 TP2 wins never reset the loss streak. Fixed with `prot_pnl_fee_net_enable` and `prot_mixed_exit_blend_enable`.

**Also (PROVEN, `safety_wall_check` strategy.py:6816-6867):** a post-ORCH "safety only" check for low conviction, falling knife (long while 3-bar return ≤ −0.30% and below EMA) and a 5-bar impulse down. Note that "falling knife" is an alpha opinion labelled as safety. INFERRED.

**Velocity disposition:**
- 5 hard gates → **KEEP-REWRITE** as the independent risk engine's kill-switch states and reconciliation gate (master prompt §25, §28): broker-state mismatch, data failure, stale state, order-ops degraded, market closed.
- RiskEngine typed verdicts, fail-closed on exceptions → **KEEP** (the pattern).
- Loss halts / fee safety net → **KEEP-REWRITE** as portfolio-level daily-loss and drawdown limits, explicitly labelled "damage bounds, not strategy". Equity translation: per-position risk-at-stop, sector/industry caps, max open positions, daily loss in account currency and in % of equity.
- Cooldowns (emergency, give-back, profit-exit, maturity penalty) → **REMOVE** (intraday-churn specific).

---

## 7. Execution: `execution.py`, `tp.py`, `exit_accounting.py`, `order_manager.py`

### 7.1 Entry

**`place_entry`** (execution.py:3057-3833), PROVEN order of operations: persistence fence → managed-release wall → shadow-only mode (`live_entries_enable`) → margin-debt cleanup → quality/veto layer (PSYCH protective veto with sticky cooldown, MiroFish h60 veto (inert since MiroFish retired), quality gate) → commit the ORCH mode receipt (:3582) and log `RIDE_MODE_ARMED` (:3593) → size → price → submit → `ENTRY_PENDING`.

**Sizing (PROVEN, :3602-3684):** `usd_target = min(max_pos_usd 110, usd_per_trade 50 × size_mult)` (config.py:331-332), optional fractional-Kelly multiplier (`ps7_kelly_sizing_enable` default False, so shadow only), inventory skew, then capped by free quote (buys, 99.5%) or total quote collateral (shorts, 95%), and checked against exchange minimum funds and base increment.

**Pricing (PROVEN):** `maker_entry_price_smart` (:2897) picks a post-only maker price from bid/ask/OBI; `post_only=True`. **`entry_maker_only_enable=True`** (config.py:1333): a resting entry never escalates to a taker cross; it fills as maker or expires after `entry_ttl_sec = 45` to FLAT (`ENTRY_MISSED … entry_nofill` ledger row). Rationale in config: maker = taker = 10 bps at the base tier, so the value was avoiding taker adverse selection. PROVEN (`01_…` §9 item 6): "maker no-fills were accidental saves (taker fallback lost −18.6 bps at 30 minutes)". UNVERIFIED: how `momo_use_taker=True` / `vbrk_use_taker=True` (config.py:1028, :1053) interact with maker-only mode.

**Fill handling:** `maintain_entry_order` (:4498) re-pegs and times out; `reconcile_orders` (:4972) detects fills, partials and cancellations; entry terminal guard (`_guard_entry_terminal_account_truth` :1163) waits up to 120 s for account truth before declaring a no-fill; `_recover_entry_fill_after_cancel` (:1367) adopts fills that arrive after a cancel.

### 7.2 The TP ladder

`place_tp_orders` (execution.py:3952-4087) places two resting limit orders after the entry fills; `maybe_update_tp_orders_float` (:4109) re-prices them as the TP surface moves.

**Legacy (scalp) TP surface (PROVEN, tp.py:91-180; config.py:340-358):** TP1 and TP2 from a volatility-scaled base (`tp_mode=vol`), floored at `tp_req` (~50 bps); TP2 = TP1 × 1.75; `tp_split_1 = 0.80` (80% at TP1, 20% runner). The live HB shows `tp1=0.50% tp2=0.88%`.

**Ride TP contract (PROVEN, `_orch_mode_tp_contract` execution.py:3901-3950):** for TREND_RUN / BREAKOUT_EXPANSION, or a daily-trend hold:
- TP1 = max(tp_req, 40 bps floor) → in practice ≈ 50 bps; **20%** of the position (`ev_brain_mode_tp1_split = 0.20`, config.py:3122).
- TP2 = max(TP1 × 1.5, mode target, `ev_brain_mode_runner_min_tp2_bps = 100`) → **100 bps** (80 for BREAKOUT is lifted to 100); **80%** of the position.

**The +90 cap, explained (PROVEN):** all 20 TP2 exits in the frozen 353-trade join closed at gross **+89.0 to +92.0 bps**; the later ones show best excursion ≈ +99.96 to +100.02 (V8.41, V9.6, V9.16, V9.46, V9.48 rows in `evidence/v1_closed_trades_2026-10-04.csv`). 0.2 × 50 + 0.8 × 100 = 90. RNA-S29(d) confirms the reporting side: a ride's "last leg" read +99.99 for a +90 trade. And no trade among the 353 unique trades closed above +92.5 bps gross (scratch scan of the same join), so no runner ever escaped the ladder. So the right tail was cut by a resting limit order at +100 bps, which contradicts the design statement that the mode target "stayed aspirational, not a TP cap" (`Orch Files/mode-controller.md`). INFERRED: the ride plan was a scalp with a further target, not a ride.

### 7.3 Exit decision: `exit_signal` (strategy.py:7194-7936) and every exit kind

`decide_exit` (`sidecar/exit_orchestrator/policy.py`) is the live seam (`exit_orchestrator_enable=True`) and delegates to `exit_signal`. Branch order matters: the first rule that fires wins.

| Order | Exit kind | Rule (PROVEN, strategy.py) | Notes / measured (gross, `04_…` §5) |
|---|---|---|---|
| 1 | **STOP** | Loss from entry beyond the active stop :7277-7357. Stop = OX07 wide 200 bps for ride-governed trades; OX03 50 bps for OX02-gated; else the **prove-it ladder**: 20 bps until the trade has been +15 bps favourable, then 50 bps (config.py:1139-1141) | −32.7 (n 60). Taker exit (`exit_urgent_taker_kinds = STOP, EMERGENCY`, config.py:402-403) |
| 2 | **OX07_TARGET** | Gated ride reaches 300 bps :7361-7372 | effectively unused (OX02 off) |
| 3 | **OX07_FLIP** | Armed ride and the compass or trend regime flips against it (`_ox07b_update_ride` :2023-2056) :7380 | ≈ −33 with WRONG_SIDE (n 12 combined) |
| 4 | **EMERGENCY** | Drawdown from peak beyond a threshold; **skipped for ride-governed trades** :7383-7406 | taker |
| 5 | **WRONG_SIDE** | Residual-position escape when the position is against a confirmed direction :7408-7450 | |
| 6 | **MODE_DEMOTE / TRAIL** | Profit trail: scalp arm +10 bps, lock 70% of peak (config.py:917-918); ride modes arm at the 40 bps floor, lock 65%; non-ride profit lock arm 25 / give back 30% (V8.15); `MODE_DEMOTE` when the live mode demotes after the floor :7453-7611. **Suppressed for ride-governed trades** :7521-7526 | TRAIL +15.0 (n 50); GIVEBACK lock +20.0 (23) |
| 7 | **STALL_CUT** | Age ≥ 15 min and best excursion never reached +10 bps → exit :7618-7652 | −13.6 (n 45). Founding replay: 8 of 8 such trades were losers; +139.7 bps pooled saved, both halves |
| 8 | **SIDECAR_EXIT** | PS4c reversal exit from PSYCH/Hawkes signals (e.g. `hawkes_against herd=1`), with trend-aligned suppression rules :7655-7757 | −35.8 raw (n 84), but **+105 bps/trade saved** vs hold-to-stop (S186, 21 trades, interval 56.7…141.5) |
| 9 | **ML_EXIT** | PS4d exit-timing model :7759-7796 | no qualified model; never a live exit kind in the book |
| 10 | **GIVEBACK** | Worker-tagged trades (MOMO, VBRK, SFOL, DIP) retracing from a dynamic floor :7801-7835 | |
| 11 | **THESIS_DEAD** | Never reached a minimum gain after an age limit; faster in CHOP :7850-7869 | −20.2 (n 21) |
| 12 | **THESIS_BREAK / THESIS_STALE** | Regime p_trend collapse / stale thesis by age :7888-7896 | |
| 13 | **TIME** | `max_hold_minutes = 240` (config.py:1110), or the OX07 horizon :7898-7934 | |

INFERRED from the code: **STALL_CUT has no ride exemption** (its block at :7630-7652 does not check `_ox07_hold_governs`), so a with-trend "held ride" that is not +10 bps green within 15 minutes is still cut. V9.52-T005 (a TPB buy) exited by STALL_CUT at 15 minutes (S193). Whether the S182 pre-ship replay of the held ride included the stall cut is UNVERIFIED; if it did not, that is another replay/live parity gap.

### 7.4 Exit execution: `execute_exit_ladder` (execution.py:5689-6181)

PROVEN: maker-first exit (`EXIT_MAKER_SENT`), except STOP and EMERGENCY go straight to a market order (`EXIT_URGENT_TAKER`, V8.8). TP1/TP2 are cancelled before a full exit. If a maker exit rests longer than 120 s, the engine's EXIT_PENDING handler cancels it and returns to IN_POSITION for a retry (engine.py:2085-2108). Cancelled exit orders stay under the **ghost exit guard** (`ghost_exit_guard_sec = 2400`, polled every `ghost_exit_poll_sec = 15`, config.py:1358-1359): if one fills late, the guard reconciles the residual from account truth. Dust handling exits (`EXIT_DONE_DUST_*`) close positions below the exchange minimum.

### 7.5 Settlement: `exit_accounting.py` (429 lines)

PROVEN (exit_accounting.py:1-5, 24-27, 148-170, 348): a **durable outbox** for acknowledged exits. On every exit it records the exit order and all related order IDs (TP1, TP2, retries) in `pending_exit_accounting` (persisted in `state.json`). Each loop, `service_pending_exit_accounting` reads exchange receipts for every listed order, waits for the account to be flat, computes P&L from **exact fills** (quantity-weighted, with the fee receipt), commits protection accounting once, and writes the ledger row idempotently (`record_trade_quality_once`). While a record is pending, the entry fence blocks new entries (state.py:43-46). It never places or cancels orders. `MAX_ORDERS = 64` (was 16 until S193).

PROVEN (`01_…` §6, S194): 43 of 43 complete-quantity trades matched exchange fills within 0.1 bps.

### 7.6 `order_manager.py` (452 lines)

A shadow `OrderManager` with an explicit `OrderState` enum, persisted via `to_state_dict` (state.py:115-120) and compared to the live path (`OM_DIVERGE`, 5 rows in the V9.53 morning log). `order_manager_shadow_enable=True`. It never became authoritative. PROVEN that it exists and logs divergences; UNVERIFIED how often its divergences were real defects.

### 7.7 The incidents

| Incident | Date | What happened (PROVEN) | Fix | Root pattern (INFERRED) |
|---|---|---|---|---|
| **V7.4.4 ghost double fill** | 2026-04-13 | An exit fired both the maker limit and the market escalation; both filled. The position over-closed into an accidental SHORT stranded ~6 h; `state.json` was corrupt (vault `Memory/ghost-bug.md`) | `GHOST_EXIT_STATE_SET` (detect over-close) + `AVG_RECOVER_FALLBACK` (rebuild side/qty from account truth); residual sizing from fresh balance (V7.7.10.3); became hard gate 2. V8.27→V8.28 idempotence recurrence fixed (`ghost_exit_already_flat_noop_enable`) | two live orders could close one position |
| **V9.49-T006, stuck ~10–23 h** | 2026-10-01 | Sidecar maker exit for 0.0226409 ETH filled 0.015456; at 11:52:32 the ghost poll logged `GHOST_EXIT_LATE_FILL` and `GHOST_EXIT_STATE_SET side=SHORT qty=0.015456`: the V7.4.4 logic assumed the position was already flat and adopted the fill as a reversed short. The real 0.00718492 ETH long was unmanaged; settlement waited for a flat that never came (864 `EXIT_ACCOUNTING_WAIT reason=not_flat` lines by 21:39); no trades (vault `Research/s191-audit-review-stuck-exit.md`) | S190d: a late exit fill on a still-open position rebuilds it from account truth (`ghost_partial_exit_account_truth_enable`); S191 settlement-stall tripwire (report-only) | a fix for one incident (assume flat) caused the next |
| **V9.52-T005, 6.5 h latch** | 2026-10-04 | STALL_CUT at 15 min; the maker sell missed five times, and each retry re-placed TP1/TP2, adding 3 order IDs to the settlement record. At 15 IDs the sixth (filled) maker would make 18 > `MAX_ORDERS` 16 → `SettlementPending` → protection accounting latched → every candidate blocked 03:14–09:47 PDT. The stall meter missed it (it counted only `EXIT_ACCOUNTING_WAIT`). Exchange truth: the 15 recorded orders were all cancelled with zero fill; no money at risk (vault `Research/s193-settlement-latch-audit.md`) | `MAX_ORDERS` 16 → 64; stall meter counts `EXIT_ACCOUNTING_PENDING`; manual `state.json` repair while stopped | a safety cap sized without the retry loop's growth; an exit retry that re-placed take-profits |
| **S194 FX-20** (P0) | found 2026-10-04 | A transient account-read timeout on a late exit could re-enter the reversed-position adoption, and ordinary reconcile or the EXIT_PENDING timeout could erase the owner of that order. Proven offline; live occurrence UNVERIFIED (`FIX_REGISTER.json` FX-20; `RNA.md` line 28) | retain and retry bound account truth; the EXIT_PENDING timeout no longer clears an order the ghost guard owns (engine.py:2081-2084) | multiple owners of one order |
| **S194 FX-21** (P0) | found 2026-10-04 | Both exit-quantity retry branches could book or flatten a material remainder after 50 attempts without placing an exit; an engine timeout could flatten on "dust" (< $11) alone. Proven offline; live UNVERIFIED | keep ownership and fresh-balance retry; only `reconcile_orders` may confirm a no-ref flat | retry exhaustion treated as proof |

**Velocity disposition:**
- Exact-fill settlement outbox and entry fence → **KEEP-REWRITE** for IBKR (`execDetails`, `commissionReport`, account ledger), master prompt §26/§28.
- Maker-first entries with no-fill-is-fine → **RESEARCH** (equity limit vs marketable-limit vs open/close auction; a no-fill is never a loss).
- TP ladder, prove-it stop, trails, stall cut, thesis/sidecar exits → **RESEARCH** as exit hypotheses judged against hold-to-plan (S186 rule); parameters are ETH-intraday-specific and must not be ported.
- Ghost guard, margin debt cleanup, dust exits, KCS fee wallet → **REMOVE** (crypto/isolated-margin specific); keep the lessons in §11.
- Equity translation of the incidents: **one owner per order**, idempotent `orderRef`, broker-authoritative positions, and "unknown" as a first-class state that blocks trading until reconciliation resolves it (master prompt §27-29). Never let a retry counter or a timeout declare a position flat.

---

## 8. Ledger, logger and telemetry

### 8.1 `trade_quality_ledger.py` (306 lines)

- **Path:** `PRL/<version>/trade_quality_ledger.csv` (trade_quality_ledger.py:29-30). One file per bot version.
- **Columns (PROVEN, `TradeQualityRecord`):** `ts, event, regime_name, p_trend, p_chop, p_breakout, direction_bias, worker_tag, raw_score, orch_adjusted_score, blocker_family, edge_bps, side, entry_px, exit_px, best_excursion_bps, worst_excursion_bps, hold_seconds, realized_pnl_bps, exit_reason, maturity_score, notes, fill_prob_estimate, trade_id, exchange_order_id` (25 columns).
- **Events:** entry taken, entry rejected (with `blocker_family`), entry missed (no fill), TP fill, exit done.
- **Blocker taxonomy (PROVEN, :33-56):** `regime_unsuitable, no_directional_bias, score_too_low, edge_too_thin, falling_knife, cooldown_active, quality_reject_score, quality_reject_edge, low_conviction, maturity_exhausted, protection_block, neutral_no_side, ret5_impulse, ret5_rally, orch_standdown, tp_unreachable, tp_unreachable_low_atrp, tp_unreachable_missing_atrp, sqmr_neutral_chop_short, entry_nofill`.
- **Idempotent write:** `record_trade_quality_once` (:156) compares the full row before appending; header migration from a legacy column set (:99-130).
- `notes` holds a pipe-separated free-text bag (e.g. `reason=done_nofill|id=…|px=…|fp_token=…`).

**Failures (PROVEN):** the `best_excursion_bps` (MFE) field is corrupt on 35 of 353 trades (`01_…` §1; the TP2 row for V8.14.1 reads best +36.8 on a +92 trade). A per-version file meant a version bump could drop history: eight report-only versions would have dropped 13 trades and erased the V9.46 review (S194 FX-22). The booked net used whatever fee the config held at the time (40, 30, 20), so booked net is not comparable across eras (`04_…` conventions).

### 8.2 Canonical trade identity (`trade_identity.py`)

PROVEN: `format_trade_id(namespace, sequence)` → `"{namespace}-T{seq:03d}"` (trade_identity.py:23-29); `canonicalize_ledger_rows` (:98) assigns missing or duplicate IDs from a high-water mark; the namespace and sequence persist in `BotState` (`trade_id_namespace`, `trade_sequence`, `active_trade_id`). Vault `other/canonical-trade-identity.md` records that this ended renumbering across reports. **KEEP-REWRITE** for Velocity: version-independent `decision_id`, `order_ref` (sent to IBKR), `trade_id`.

### 8.3 Logger (`logger.py`)

PROVEN: one CSV per version per Vancouver day, `PRL/<version>/<version>_<date>.csv` (logger.py:105-108, 160-168), with four columns `ts, level, code, detail`; the code is the first token of the message (`_split_msg` :174) and the detail is a free-text key=value string. Logging never raises (`log()` :183).

**Event-code frequency, V9.53, 2026-10-04 09:46–11:17 PDT (PROVEN, scratch count over 1,854 rows):** `HB` 351 · `PS6_REGIME` 350 · `CANDLES_REFRESH` 181 · `PSYCH_REGIME` 175 · `PSYCH` 175 · `MTF_BIAS` 87 · `MTF30` 87 · `ORCH_V2_MODE_SHADOW` 71 · `ORCH_NO_INTENT` 69 · `SUPPORT_AGENT_START/DONE` 50 each · `OU_EST` 43 · `HAWKES_EST` 29 · … · `ENTRY_SENT` 2 · `RIDE_MODE_ARMED` 2 · `DAILY_TREND_HOLD_ARMED` 2 · `TP1_SENT`/`TP2_SENT` 2 · `EXIT_MAKER_SENT` 2. INFERRED from these counts: about 60% of rows were advisory sidecar, shadow or support-agent output (PS6, PSYCH, MTF, OU, Hawkes, mode shadow, support agents, sidecar health); order and fill events were about 1%.

**Heartbeat telemetry fields:** see §1.2 step 4; a full sample: `mode=FLAT px=2703.64 bid=… ask=… sprd=0.01 reg=CHOP p=0.60 chop=0.40 pb=0.34 dir=1 adx=27.56 dip=40.86 dim=22.22 pos=0.00 … tp1=0.50% tp2=0.88% … tp_mode=vol vol=0.000629 norm=0.49 rsi=85.82 cd=0s obi=-0.15 q_free=75.77 … net_asset=75.77 total_asset=75.77 open=0 ws_age=9999s c1=0s c5=0s errs=0`.

### 8.4 The decision bus (`sidecar/trade_quality/brain_telemetry_bus.py`)

PROVEN: `PRL/<version>/brain_telemetry_bus_<date>_<version>.csv`, **162 columns** per decision row: identity (`row_uuid, trade_id, opportunity_id, opportunity_code, version`), the decision (`row_type, event_code, tag, side, accepted, orch_score, urgency, belief_*`), the quality gate, the full shadow-vs-live penalty breakdown, candidate lists, the heartbeat context, and every advisor's state and age (PSYCH, OU, Hawkes, P5, MiroFish horizons). Row types on the V9.53 morning: `orch_no_intent` 43, `entry_sent` 2, `orch_quality_shadow` 2.

**What worked:** the bus and the rejected-entry ledger rows are why V1 could later grade refusals (S171), build the family scoreboard (S173) and reconstruct decisions. This is the master prompt's §46/§47 in embryo.
**What failed:** CSV with 162 loosely typed columns, many of them advisor fields later shown to be noise; the decision record and the trade record are separate files joined by IDs after the fact.

**Velocity disposition: KEEP-REWRITE.** One append-only, schema-validated decision ledger (master prompt §46) with: decision_id, as-of snapshot reference, candidate source (SI2601 run ID), strategy version, model version, each gate's verdict and reason, risk verdict, order intent, broker refs, fills, exit and P&L. Structured logs as JSON lines with typed fields; never parse prose.

---

## 9. Configuration

### 9.1 Size and shape (PROVEN, 2026-10-04)

| Measure | Value | How measured |
|---|---|---|
| `config.py` lines | 3,980 | `wc -l` |
| Dataclass fields on `CFG` | **1,077** | `dataclasses.fields(config.CFG)` |
| Boolean fields | 295 | same |
| Distinct `*_enable` knobs | **241** | same, and unique names in source |
| Lines containing `_enable` | 402 | `grep -c` (this is the source of the "402 knobs" figure in `01_…`; it counts lines, not knobs) |
| Live booleans ON / OFF | 243 / 52 | mirrored `runtime_applied_config.json`, V9.54 PID 41021 |
| Override whitelist | 66 knobs | `_KNOB_OVERRIDE_REGISTRY` config.py:3701 |
| Knobs overridden live | 1 (`oxf_orch_influence_enable=True`) | mirrored `P5/knob_overrides.json` |

(`01_…` §2 says "about 880 fields"; the import shows 1,077. UNVERIFIED which definition produced 880.)

Many field comments are multi-paragraph histories with dates, evidence and rollback instructions (e.g. config.py:1446-1459, :619). The config file was V1's de facto design log.

### 9.2 The override layer

PROVEN (config.py:3676-3980):
- `P5/knob_overrides.json`: booleans only, whitelisted, applied **once at import** (restart required), defensive (any parse error → source defaults), changes logged to stderr and then mirrored to the log as `KNOB_OVERRIDES_APPLIED` (main.py:277-291).
- `P5/operator_fee_override.json`: numeric fee master, clamped, propagated to the EV objective, act floor and Kelly fee surfaces (live: 30 bps "real 20 + 10 buffer", dated 2026-07-10).
- `P5/operator_min_edge_override.json`: the profit buffer in `tp_req` (live: 0.001 = 10 bps, "dashboard profit floor").
- `P5/runtime_applied_config.json`: the running process's own receipt (§1.1).

### 9.3 The V8.17.1 silent-override failure (PROVEN, vault `versions/V8.17.1.md`)

From 2026-05-18 a dashboard JSON field (`master_enabled` in the X-Factor file) silently overrode `oxf_orch_influence_enable`. The `false` entry in `knob_overrides.json`, the documented single-knob rollback and the vault's two-key contract "were fiction". The same audit found the dashboard's fee "Reset" wrote 20 bps when the model fee was 40, and the dashboard's "bot is running X" banners read the dashboard's own import. Fix: the bot-truth receipt (§1.1). Note (PROVEN): `oxf_orch_influence_enable` was explicitly locked OFF in the V7.14.4 override-safety pass (`other/knob-override-safety.md`) and is the **one live override set to True today**.

### 9.4 The knob census lesson

- PROVEN (`01_…` §7): three V8.39 gates that never fired were "rolled back"; a knob that never fires carries no evidence either way.
- PROVEN: live switches can run policies their own research rejected (`ox09_adaptive.py:22-27`: `LIVE_POLICY_AUTHORIZED = True`, `POLICY_DISPOSITION = "REJECTED_RETROSPECTIVE_S150"`, basis "OPERATOR_DIRECTIVE_2026_09_09").
- PROVEN: the fee was set from memory three times (40 → 30 → 20) before the exchange ledger showed 16 bps (S190b); today the decision fee is 30 while protections use the measured 16 (config.py:1446-1452). Two fee truths coexist on purpose.
- INFERRED: with 241 on/off switches the number of reachable configurations is astronomically larger than the number of trades (353). No configuration was ever tested as a whole; each was tested as "one knob vs the previous version".

**Velocity disposition: KEEP-REWRITE** (layered, typed, validated config with a "what the process loaded" receipt) and a **knob budget** (master prompt §32). PROPOSED rules: every parameter has an owner, the evidence that set it, a fired-census and a review date; numeric parameters that move money change only through a reviewed release; no UI file may override a strategy parameter; delete switches that never fire; a configuration is versioned and hashed as a unit, and that hash goes into every decision ledger row.

---

## 10. Component disposition summary

| V1 component | Code | Disposition | Equity translation |
|---|---|---|---|
| Startup quarantine + arm + bot-truth receipt | main.py, engine.py:626-700 | KEEP-REWRITE | reconcile IBKR account/positions/orders/executions, then arm; PAPER/LIVE identity proof |
| Loop step order (settle → reconcile → decide) | engine.py | KEEP-REWRITE (as a daily event schedule) | pre-open reconcile → data gate → score → risk → orders → EOD settle |
| Immutable snapshot with source timestamps | snapshot.py, models.py:391 | KEEP-REWRITE | point-in-time bar/quote/account snapshot referenced by the ledger |
| Durable state + entry fence | state.py, durable_json.py | KEEP-REWRITE | database with migrations; explicit §27 state machine |
| Regime classifier (1m/5m z-score, DMI) | regime.py | REMOVE | daily-bar regime overlay as RESEARCH |
| Six workers, EXPL/OX10/OX12/ORCHV2 supply | strategy.py:1065-1740 | REMOVE | strategy families from SI2601 candidates |
| Refusal reasons + refusal grading | strategy.py:1739, S171 | KEEP-REWRITE (method) | log and price every rejected SI2601 candidate |
| Daily-trend side filter | strategy.py:2700, :3107 | RESEARCH | long/flat trend overlay ablation |
| ORCH V2 EV ranker, cells, mode controller | orch_v2.py | REMOVE (keep 5 ideas, §4.9) | cost-in-objective, shrinkage, bounded inputs, typed receipt, explanation token |
| OX01–OX12 | strategy.py, config.py | ARCHIVE | lessons L2–L5 |
| 5 hard gates, RiskEngine fail-closed verdicts | engine.py, risk_engine.py | KEEP-REWRITE | independent risk engine + global kill switch (§25) |
| Loss halts / fee safety net | protections.py | KEEP-REWRITE | portfolio daily-loss and drawdown limits |
| Cooldowns, maturity penalty | protections.py | REMOVE | — |
| Maker-first entry | execution.py | RESEARCH | limit/auction order research |
| TP ladder, stops, trails, stall cut, sidecar exits | execution.py, strategy.py:7194 | RESEARCH | exit hypotheses vs hold-to-horizon |
| Ghost guard, margin debt, dust, KCS | execution.py, margin_debt_cleanup.py | REMOVE | lessons only |
| Exact-fill settlement outbox | exit_accounting.py | KEEP-REWRITE | IBKR executions + commission reports |
| Shadow OrderManager | order_manager.py | REMOVE (replace) | authoritative order state machine from day one |
| Trade ledger + decision bus | trade_quality_ledger.py, brain_telemetry_bus.py | KEEP-REWRITE | §46 decision ledger |
| Canonical trade ID | trade_identity.py | KEEP-REWRITE | decision_id / order_ref / trade_id |
| Logger (CSV, free-text detail) | logger.py | KEEP-REWRITE | JSON lines, typed |
| Config + overrides | config.py | KEEP-REWRITE (+ knob budget) | typed, validated, hashed config |

---

## 11. Design patterns Velocity should copy

Each pattern is tied to V1 evidence. All are PROPOSED for Velocity; the evidence is PROVEN unless marked.

1. **Start quarantined; arm only after reconciliation; prove the arm on the next cycle.** V1's managed start blocked entries until a fresh read-only exchange check passed and then required the next loop to revalidate the receipt chain (engine.py:640-700). Failed preflights correctly blocked unsafe cutovers (`01_…` §6).
2. **Record what the running process actually loaded.** `runtime_applied_config.json` ended the dashboard-vs-bot confusion (V8.17.1). Put the config hash and code commit in every decision ledger row.
3. **Durable writes, and refuse to trade on unproven state.** fsync file + directory, never overwrite an unreadable state with a fresh default, and fence entries on any load/save/accounting failure (state.py:34-70; RNA-B03).
4. **Book P&L only from broker fills, through an outbox.** The exit-accounting outbox reads exact fills for every related order before committing; 43 of 43 trades matched exchange fills within 0.1 bps (S194).
5. **Fail closed on malformed or missing verdicts.** RiskEngine and protections require an exact `(bool, str)`; exceptions block entry (RNA-B01).
6. **Carry the decision to execution in an immutable, validated receipt tied to one decision ID.** `EntryModePlan` stopped stale plans from arming (S164). Velocity: the order intent carries `decision_id`, strategy version and the approved plan; the broker adapter refuses anything else.
7. **Log every refusal with a canonical reason, and price it later.** V1's refusal logs made S171 possible (719 independent refusal episodes graded against mirror and baseline). This is master prompt §47 plus outcomes.
8. **Price every candidate, traded or not, against a mirror/matched control.** The family scoreboard broke the S173 lock and was the close-out yardstick. In equities, every SI2601 candidate's forward return is observable daily.
9. **Judge exits against "hold to plan" on the same trades.** SIDECAR_EXIT looked like −66/trade raw and actually saved +105/trade (S186).
10. **Replay ↔ live parity, checked by the runtime.** S182: a release was approved on a replay that priced a held-ride exit while live chop entries ran the scalp; S26: a plan priced by the replay never bound live. Each release declares its contract; the runtime checks live trades against it (`RIDE_MODE_ARMED` counts caught S26 only after 40 entries).
11. **Bounded, individually zeroable model inputs with one shared cap.** Zeroing PSYCH and MiroFish was one number each (math-formula-audits).
12. **Shrink thin groups toward a pooled estimate.** Empirical-Bayes λ = n / (n + k) (orch_v2.py:721).
13. **Canonical, version-independent IDs.** `namespace-T###` ended renumbering; version-scoped files still lost history (FX-22), so IDs and storage must both outlive versions.
14. **One compact explanation token per decision.** `ev_shadow_token` showed p_win, E[win], E[loss], fee, tilts, source and n on one line (orch_v2.py:1247).
15. **Loss limits labelled honestly as damage bounds.** The fee safety net's study stated it did not pick losers better than chance (random-removal percentile 35). Keep limits; never count them as edge.

## 12. Anti-patterns Velocity must avoid

1. **Capping a trend thesis with a resting take-profit.** The "ride" placed 80% at +100 bps; every TP2 trade closed at +90 (§7.2). Decide the payoff shape first and verify the realised distribution has it.
2. **Asymmetric geometry against the hit rate.** A 200 bps stop with a ~90 bps maximum win needs ~69% wins before fees if losers reach the stop; the book won 36% (INFERRED, §0 item 2).
3. **A learner that only sees its own fills, plus a floor.** Absorbing no-trade lock (S173). Learn from counterfactual candidate outcomes; reserve fills for execution effects.
4. **Re-ranking a population without edge and calling it a brain.** No positive-EV cell ever existed (OR03, V8.17, S173); winners were indistinguishable at entry (S39).
5. **Telemetry or shadow code that can touch live state.** S26: 0 of 40 ride plans bound. Rule: shadow code runs on copies, and a test proves the live decision is byte-identical with shadow on and off.
6. **Global mutable per-tick variables and function attributes as state.** `_PS6C_WORKER_DIR_PER_TICK`, `orchestrate.last_reason`, `setattr(st, "_…")` (strategy.py:2090-2121; engine.py:1330-1345). They make data flow invisible.
7. **`except Exception: pass` in the decision path.** Dead workers looked like declines until 2026-08-12; sidecar restart telemetry was silently dropped (main.py comment); fail-open filters hide their own failure. Errors must be counted and surfaced.
8. **Label and probability from different code paths.** `reg=CHOP p=0.60` in the live log; workers read both.
9. **Unitless, incomparable scores ranked against each other.** Six workers, six score formulas (§3.1).
10. **Serial gate stacks with ~40 yes/no checks.** OX era: 1 of 11 positive, −769 bps; every gate refused correctly and nothing that remained made money (§5, S171).
11. **Fabricating candidates to fill a gate's blind spot.** OX10 0/6; EXPL 0/6 paid, −330.3 bps.
12. **More than one owner of an order or a position.** Exit ladder, EXIT_PENDING timeout, ghost guard, reconcile and settlement could each change position state; every P0 incident came from that (§7.7).
13. **Retry exhaustion or a timeout treated as proof of flat.** FX-21. Unknown must block, not resolve.
14. **A safety cap sized without modelling the loop that fills it.** `MAX_ORDERS` 16 vs 3 IDs per maker retry (S193).
15. **A fix that assumes the previous failure's conditions.** The V7.4.4 "assume flat" adoption caused V9.49-T006's reversed position.
16. **Fees from memory, and two fee truths.** 40 → 30 → 20 → 16; decision fee 30 vs protection fee 16 today. Read costs from broker reports; one cost model, with any buffer stated separately.
17. **Hidden override paths.** A dashboard JSON overrode a "single-knob rollback" (V8.17.1). No UI or side file may change a strategy parameter.
18. **Live switches running research-rejected policies.** OX09 adaptive (`REJECTED_RETROSPECTIVE_S150`, live by directive). If the operator overrides research, record it as an operator decision with a monitor and an expiry, outside the strategy code.
19. **Version-scoped evidence.** Per-version ledgers and logs dropped 13 trades and threatened the 50-trade review (FX-22); meeting memory broke at three version bumps.
20. **Free-text logs as the data interface.** The HB `vol` field printed `0.00` for months (S135); every report regex-parsed prose.
21. **One giant file per concern.** `strategy.py` 7,936 lines, `orchestrate` 1,480 lines, `engine_loop` 1,534 lines, `exit_signal` 742 lines (master prompt §70).
22. **Config as a diary.** 1,077 fields with multi-paragraph histories; 241 switches; nobody could hold the live configuration in mind.

---

## 13. Open questions and unverified items

| # | Question | Why it matters | How to close |
|---|---|---|---|
| Q1 | Did the S182 held-ride pre-ship replay include STALL_CUT and the prove-it stop, which the live code still applies to held rides? | Possible replay/live parity gap in V1's final design | read `research/` S182 scripts and the V9.48/V9.49 receipts |
| Q2 | How do `entry_maker_only_enable=True` and `momo_use_taker`/`vbrk_use_taker=True` interact? | Determines whether any live entry crossed the spread | read `maintain_entry_order` (execution.py:4498) |
| Q3 | What produced the "~880 fields" and "~5 s heartbeat" figures in `01_…`? | Consistency of the research pack | recount and correct in the Sprint 1 forensic audit |
| Q4 | How often were `OM_DIVERGE` rows real defects? | Whether the shadow OrderManager found anything | grep the mirror logs across versions |
| Q5 | Exact live counts of each exit kind per version | §7.3 uses the pooled join | recompute from exact-fill ledgers in Sprint 1 |
| Q6 | ~~Was the TP2 cap ever exceeded?~~ Answered: no trade in the 353-trade join closed above +92.5 bps gross. Remaining: did any position's *price path* go far beyond +100 after TP2 filled (the size of the forgone tail)? | Prices the cost of the cap | rebuild post-exit paths from 1m closes for the 20 TP2 trades |
| Q7 | Why is `oxf_orch_influence_enable=True` overridden live when V7.14.4 locked it OFF, and what does it change while X-Factor is unarmed? | Possible hidden influence path | read the OXF consumer and the X-Factor file freshness |
| Q8 | FX-20/FX-21: has either repaired branch occurred live on V9.54? | Both are UNVERIFIED live | monitor V9.54 logs |

---

## 14. Source index

**Code (repo `~/Documents/kucoin_bot_project`, commit `a454538f`):** `main.py`, `engine.py`, `snapshot.py`, `models.py`, `state.py`, `durable_json.py`, `regime.py`, `strategy.py`, `orch_v2.py`, `ox09_adaptive.py`, `risk_engine.py`, `protections.py`, `execution.py`, `tp.py`, `exit_accounting.py`, `order_manager.py`, `trade_quality_ledger.py`, `trade_identity.py`, `logger.py`, `config.py`, `sidecar/trade_quality/brain_telemetry_bus.py`, `RNA.md` (lines 16-20, 28, 130), `FIX_REGISTER.json` (FX-20/21/22).

**Vault (`~/Documents/Obsidian/VELOCITY BOT/`):** `Orch Files/orch-v2.md`, `mode-controller.md`, `ox-gate-stack.md`, `ox03-horizon-stop.md`, `ox07-ride.md`, `ox09-vol-deploy-gate.md`; `Research/orch-v2-eval.md`, `math-formula-audits.md`, `ox01-window-geometry.md`, `s164-orch-wiring-trade-plan.md`, `s171-noise-study.md`, `s173-agent-value-orch-lock.md`, `s191-audit-review-stuck-exit.md`, `s193-settlement-latch-audit.md`; `Archive/ox-stack-retirement.md`, `ox06-ride-selector.md`, `ox08-rejected-loosen.md`; `Memory/ghost-bug.md`; `other/immutable-floor.md`, `knob-override-safety.md`; `versions/V8.17.1.md`.

**Live mirror (`~/kucoin-runtime-mirror/imac/CURRENT/runtime/`, read only):** `P5/runtime_applied_config.json` (V9.54, PID 41021), `P5/knob_overrides.json`, `P5/operator_fee_override.json`, `P5/operator_min_edge_override.json`, `PRL/kucoin_bot_V9.53/kucoin_bot_V9.53_2026-10-04.csv`, `…/brain_telemetry_bus_2026-10-04_kucoin_bot_V9.53.csv`, `…/trade_quality_ledger.csv`.

**Research pack:** `evidence/v1_closed_trades_2026-10-04.csv` (TP2 rows checked for §7.2), `01_V1_LESSONS_RESEARCH.md`, `04_V1_PERFORMANCE_DEEP_DIVE.md`.
