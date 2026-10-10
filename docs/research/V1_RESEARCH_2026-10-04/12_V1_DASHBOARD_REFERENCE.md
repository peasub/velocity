# Appendix 12: the V1 dashboard, a careful reference for Velocity's operator dashboard (Sprint 15)

**For:** the Velocity session that builds the operator dashboard (master prompt §69, Sprint 15), and the operator, who rates the V1 dashboard highly and wants it carried over carefully.

**What is in this folder:**

| Item | Path (relative to this file) |
|---|---|
| Screenshots of every section, rendered 2026-10-04 from live V9.54 evidence | `dashboard/screenshots/01…08_*.png` |
| The exact V1 dashboard source (release `a454538f`), unmodified | `dashboard/v1_source/dashboard/dashboard.py` (10,340 lines), `development_progress.py` (202), `DEVELOPMENT.md`, `requirements.txt` |
| Helper modules it imports (identity, opportunity matching) | `dashboard/v1_source/trade_identity.py`, `opportunity_identity.py`, `sidecar/trade_quality/opportunity_entry_match.py` |
| Launch scripts | `dashboard/v1_source/scripts/start_live_desk.sh`, `start_dashboard_with_p5.sh` |
| How the screenshots were made (reproducible) | `dashboard/capture_tools/cdp_shot.py` and §8 below |

The source is a **reference copy**. Velocity must not import V1 runtime code (master prompt §6). Port the *design*; rewrite the data layer for equities.

---

## 1. Why this dashboard worked

1. **One glance answers "what is the bot doing and is it healthy".** A hero status card always shows:
   - position state (FLAT / LONG / SHORT);
   - price, average cost, ledger P&L, net asset, open orders;
   - the running version with a green dot;
   - "bumps in 24 h", i.e. how many releases;
   - heartbeat age as a coloured pill.
2. **Every number explains itself.** Each tile has a `?` tooltip (an `EXP` dictionary with about 37 entries), and every chart has a title plus a one-line plain-English explainer and a legend of chips stating the current value ("RSI 85 · overbought").
3. **Honest about staleness and failure.** Stale heartbeats turn the pill red. A miner that has not run for 124 minutes produces a yellow warning banner. Files whose identity fails a check are skipped *and named*. Retired or warming feeds say so.
4. **Read-only by contract.** "Never writes to state/logs/ledger. Safe alongside the live bot." The one exception, operator control writes, are explicit buttons on the Knobs and X-Factor sections.
5. **Decision transparency.** The **Trade decision flow** cards show each trade as Market state → ORCH decided → Quality advisory → Execution filled → Exit/status, with a "what to watch" line.
   - The **Trades vs opportunities** timeline puts actual holds and the miner's hindsight "waves" on one time axis.
   - The **Trade readiness** bar shows how close the bot is to a trade and which gate is blocking.
6. **Fast enough.** A 2026-07-18 performance fix replaced `st.tabs` (which renders every tab on every rerun) with a segmented control that executes only the visible section. That took the server off 100% CPU under a 20 s auto-refresh.
7. **A consistent dark visual system** (§3) that reads well on a large monitor.

## 2. Page and section map (with screenshots)

The top radio switches between **Trading dashboard** and **Development progress**. The trading dashboard has a fixed hero card and then six sections chosen by a segmented control.

### 2.1 Hero card (on every section)

Shown at the top of `dashboard/screenshots/01_live_desk.png`.

| Area | Contents | Source |
|---|---|---|
| Left: STATUS | FLAT/LONG/SHORT; regime · direction · cooldown; tiles: average cost, price, ledger/session P&L, net asset, macro view, tape (PSYCH) label + confidence + age, "brain says", open uPnL · quantity | state.json, heartbeat CSV, PSYCH rows |
| Right: 60-MINUTE OUTLOOK | the PM-fusion/MiroFish forecast (base, macro shift, tape shift, forecast; long and short), quote free, open orders, ledger net $, math | `P5/pm_fusion_outlook_latest.json`, MiroFish context |
| Badges | RUNNING `V9.54` (green dot); BUMPS 24H count | runtime receipt, version folders |
| Pills | position · regime · dir · px · hb age + time (red when stale) | latest heartbeat |

**Lesson (defect seen in the screenshot):** after MiroFish was retired (V9.49), the right half still renders its panel with 0.0% everywhere and "No clear direction". A retired component must disappear from the UI or say "retired", never show zeros that look like a live reading.

### 2.2 Live Desk

`dashboard/screenshots/01_live_desk.png` (Session range); `dashboard/screenshots/02_live_desk_7d_expanded.png` (7-day range, expanders open).

![Live Desk, session range](dashboard/screenshots/01_live_desk.png)

![Live Desk, 7-day range with trade tables open](dashboard/screenshots/02_live_desk_7d_expanded.png)

**Trade readiness:**
- A gradient bar shows a "readiness index" with an amber tick for the blocking gate's funnel.
- Six stage chips: market data live → entry deployable → side source (regime/compass) → worker candidate ranked → clear to act → conviction (PM/ML).
- A context line shows ORCH EV, PM, ML, ADX, regime and vol.
- Source: `P5/trade_readiness_latest.json` (schema `trade.readiness.v1`).

**Readiness history:** % to a trade over time, with the gate-funnel line.

**Market & signal:**
- 8 tiles: spread, vol-norm, RSI, dir, ADX, OBI, TP1 order, TP2 order.
- 3 probability tiles with bars: p_trend (green = good), p_chop (red = bad), p_break.

**History:** range selector Session / 6h / 24h / 2d / 7d / All, then:
- **Trades vs opportunities** timeline: holds as bars, coloured by side and outcome, with miner waves and lag traces.
- Price with TP1/TP2 overlays.
- Regime probabilities.
- RSI with overbought/oversold bands.
- Direction/ADX.
- Order-book imbalance.
- Vol-norm.
- Spread.
- Feed health (websocket age).
- Cancel activity.
- Ledger cumulative P&L (%).

**P&L over time:**
- 5 tiles: ledger exits, ledger net %, last trade net, account Δ (cash truth from net_asset), win rate.
- A reconciliation note when ledger and account disagree, e.g. "Account Δ −16.59 … gap −$8.60 … Ledger rows can miss partial TP fills".

**Expanders:**
- **Recent trades · grouped round trips:** canonical trade #, trade code, opened, closed, worker, regime, direction, entry, close/cover legs with exit kinds, gross %, net est %, net est $, hold, version.
- **Opportunity miner · grouped waves.**
- **Opportunity desk review** (A/B/C/D tradeability grades).
- **Trade decision flow · recent trades** (the node cards).
- **Latest heartbeats** (raw rows).

**Events:**
- Log-code counts, e.g. PS6_REGIME, CANDLES_REFRESH, PSYCH, MTF_BIAS, ORCH_V2_MODE_SHADOW, ORCH_NO_INTENT.
- A filterable event table (ts, level, code, detail) with a filter box ("GHOST, EMERGENCY, ENTRY, EXIT, …").

Footer: source version, log file and refresh time.

### 2.3 Macro Pulse

`dashboard/screenshots/03_macro_pulse.png`

![Macro Pulse](dashboard/screenshots/03_macro_pulse.png)

- Status pills: live cache, signal, macro alignment, "advisory only".
- Combined bias gauge (−1 short … +1 long), confidence, vol/shock risk.
- **Direction read:** long / short / hold-risk cards with "proposed score mod if enabled".
- **Where the macro bias comes from:** per-bucket bars (daily news, crypto, macro).
- **Macro feeds · health:** one tile per feed (alternative_me, blackout_calendar, gdelt, offline_items, rss_news) with status, item count and age.
- **Combined bias · recent history.**
- Feed timestamps, "why macro bias is what it is", and "if the engine actually used this".
- **Design lesson:** the feed-health tiles (left-edge colour = OK/warn/error, right = staleness) are the right pattern for Velocity's data-vendor and SI2601-feed health.

### 2.4 Psychology

`dashboard/screenshots/04_psychology.png`

![Psychology](dashboard/screenshots/04_psychology.png)

- Pills: REGIME / PSYCH / OU / HAWKES live.
- A 3-state verdict banner (Bullish / Neutral / Bearish, with intensity).
- **Latest verdicts:** TAPE label (e.g. "Trending", raw EXPANSION with r3, vol_r, atr_r, rsi), the OU estimator (θ, μ, σ, n, R², half-life), the Hawkes detector (μ, α, β, VMR, n̂). Each has a confidence bar and its latency.
- **Price × psychology:** price line over a coloured regime strip.
- **Session rollup:** dominant label, OU mean-reverting %, Hawkes herding %, longest run.
- Label distribution, confidence over time, OU half-life / slope / R², Hawkes branching ratio and Fano factor, hot-path latency, recent advisor events.

### 2.5 X-Factor (Operator Control Center)

`dashboard/screenshots/05_x_factor.png`

![X-Factor / Operator Control Center](dashboard/screenshots/05_x_factor.png)

- **Trade profit floor:** a gauge plus slider for the minimum move a trade must make, e.g. 0.50% = ~0.30% assumed cost + ~0.20% profit, with "$0.10 profit on a $50 trade". Save and Reset buttons. A KCS fee-wallet note.
- **X-Factor discretionary bias dial:** Fundamental / Technical / Psychology weights, an influence gauge, and an **INACTIVE banner listing exactly why**: live wire not armed; saved config 108.7 days old, past the 24 h freshness gate.
- **Design lesson:** the three-key activation rule (engineering knob + fresh save + armed wire) displayed as a checklist is exactly how Velocity should show any operator override. The V8.17.1 incident (a dashboard field silently overriding a knob) is why the keys exist.

### 2.6 Knobs

`dashboard/screenshots/06_knobs.png`

![Knobs](dashboard/screenshots/06_knobs.png)

- Tiles: whitelisted knobs 66, next start OFF 24, next start ON 42, persisted overrides 1.
- Startup provenance: version, PID; branch activity is separate from ON/OFF.
- Grouped expanders with ON counts and status dots: Entry, Exit, Sizing, Operator discretion, Quality filters, ML brain, EV-brain.
- Buttons: Save / Discard pending / Clear all overrides. A view of `P5/knob_overrides.json`.
- Safety text: bool-only, whitelist-gated, no auto-reload mid-decision; numeric knobs need source edits.
- **Defect seen:** the footer says "only the 26 knobs above" while the tile shows 66. UI copy drifted from the code, the same doc-drift disease V1 had elsewhere. Velocity: generate such text from data, never hard-code counts.

### 2.7 Agents Activity

`dashboard/screenshots/07_agents_overview.png`

![Agents Activity](dashboard/screenshots/07_agents_overview.png)

- Tabs: Overview · The Team · Findings & Plan · Detail · Second Brain.
- **Overview:**
  - a health banner ("3 agents stale");
  - "This session — are we winning?" tiles: net result bps, trades, round trips, rides armed, math health;
  - "What the team sees";
  - "What Claude builds next (the agents' agenda)": meeting number, carry-over, P0–P3 rows with sources.
- Other tabs: runs today by agent, artifacts produced, recent runs, data/ML hygiene, latest artifacts, P5 refresh tail.

### 2.8 Development progress ("Velocity / Development Atlas")

`dashboard/screenshots/08_development_progress.png`, from `development_progress.py`.

![Development progress](dashboard/screenshots/08_development_progress.png)

- **Hero:** "One bot. A clearer path forward."
- A planning snapshot with source hash, and a disclaimer: "Development status is not live bot health".
- Tiles: mini-sprints, bounded work complete, partially finished, open/unknown, plus a progress bar.
- **"The bot, in six steps":** Observe → Discover → Decide → Protect → Execute → Learn, with the wait loop and the research loop drawn as dashed arrows.
- One card per step: what it does, its files, its RNA sprints, its status badge.
- **This is a strong template for Velocity's project-status page:** it maps the architecture to the Scrum dashboard and is honest that "complete" means bounded work, not proven profit.

## 3. Visual design system (port as tokens)

From `dashboard.py` lines 43–60 and the CSS block that follows.

| Token | Value | Use |
|---|---|---|
| `--bg` | `#08090b` | page background |
| `--panel` / `--panel2` | `#111316` / `#16191d` | cards, tiles |
| `--line` / `--line2` | `#1f2328` / `#2a2f36` | borders, grid lines |
| `--ink` / `--ink2` / `--ink3` | `#ecedef` / `#a0a5ac` / `#6b7078` | primary, secondary and muted text |
| `--green` (+ soft `#1a5b3c`, bg `#0d1f17`) | `#2f9f66` | up / good / live |
| `--red` (+ soft `#7a2f2f`, bg `#1f0e0e`) | `#d35050` | down / bad / stale |
| `--neutral` | `#8a8f96` | neutral series |
| blue | `#6ea8d8` | third categorical hue (colour-vision-safe against green/red) |
| amber | `#c9a227` | "building / warning" accents |

**Components to recreate:**
- the hero status card;
- pills with a status dot;
- section header + explainer (`section(title, explainer)`);
- chart header + explainer + chip legend (`chart_header`, `stat_chip_row`);
- metric tiles with `?` help;
- probability bars;
- the gauge SVGs (profit floor, influence);
- node-flow cards (decision flow);
- feed-health tiles;
- warning banners;
- expanders for detail tables;
- a filterable event log.

Charts are Altair with a shared theme (`apply_chart_theme`), padded domains and a top legend.

## 4. Architecture of the V1 dashboard (what to keep, what to fix)

| Aspect | V1 | Velocity recommendation |
|---|---|---|
| Framework | Streamlit 1.57 + streamlit-autorefresh + Altair + pandas | Streamlit is fine for a single operator (PROPOSED). Keep the read-only contract |
| Size | one 10,340-line file | split into `pages/` or modules per section, plus a shared `theme.py` / `components.py` |
| Data access | reads PRL CSV logs, state.json, ledgers, P5 JSON caches directly; mtime picks the "latest version" | read from Velocity's storage layer and decision ledger through a small read-only API. Never infer "current" from file modification time; my first render chose V9.40 because a copy reset the timestamps |
| Refresh | 20 s auto-refresh; only the visible section executes | keep; add caching by data generation ID |
| Writes | Knobs and X-Factor save override files (bool-only, whitelisted) | operator controls write *requests* that the engine validates and logs. Never let a UI field silently override a knob (V8.17.1) |
| Process | launched by the bot's supervisor; V1's sweeper killed unmanaged processes containing "streamlit" | run the dashboard under its own launchd job, isolated from trading |
| Identity | canonical trade IDs and opportunity IDs; cross-version evidence | keep; Velocity's IDs are `decision_id` / `order_ref` / `trade_id` |
| Truth | the account Δ (cash) is shown beside the ledger estimate, with the gap explained | keep. In Velocity: broker account value vs internal ledger, with a reconciliation status |

## 5. Velocity dashboard: proposed page map (master prompt §69, built on V1's patterns)

| Velocity page | V1 pattern reused | New for equities |
|---|---|---|
| **Hero bar** (every page) | the hero status card + pills | MODE badge (SHADOW / PAPER / LIVE, unmistakable colour) · BROKER connected · ACCOUNT verified · MARKET open/closed (exchange calendar) · DATA fresh/stale · SI2601 run timestamp · RISK normal/restricted/kill-switch |
| **Portfolio** | P&L tiles + account-vs-ledger reconciliation | positions table (symbol, contract ID, qty, avg, last, uPnL, currency), gross/net exposure, sector/industry concentration, cash by currency, drawdown curve |
| **Candidates** | trade readiness + decision-flow cards | the SI2601 candidate list with per-candidate funnel (eligible → data OK → regime → signal → risk → order intent), rejection reasons (§47) and the counterfactual "priced if traded" scoreboard |
| **Orders & fills** | events log + exit kinds | order state machine view (submitted / acknowledged / partial / filled / cancelled / rejected), executions with commission, slippage vs decision price |
| **Timeline** | trades-vs-opportunities chart | entries/exits vs SI2601 publication times and earnings dates, per symbol |
| **Research & models** | Macro Pulse feed health + skill verdicts | SI2601 feed health, model registry (champion/challenger), calibration, drift alarms, study registry status |
| **Risk** | X-Factor three-key checklist + Knobs grouping | limits vs usage, kill-switch state and its trigger log, operator override requests with approval state |
| **Operations** | Agents Activity health + feed tiles | process health, broker reconnects, data-vendor health, disk, clock sync, last backup |
| **Development progress** | the Development Atlas page | the Scrum dashboard: sprints, gates A–J, package status from `PROJECT_STATE.json` |

## 6. Rules carried over (PROPOSED for Velocity's AGENTS.md)

1. The dashboard is **read-only** on trading state. Operator actions are requests the engine validates and logs.
2. Every number has an explainer. Every chart has a title, an explainer and a current-value chip.
3. Stale, warming, retired and failed states are **shown**, never silently rendered as zeros.
4. Cash/broker truth is shown beside internal estimates, with the gap.
5. MODE (SHADOW / PAPER / LIVE) is impossible to miss.
6. Text that states a count or a rule is generated from data or config, never hard-coded.
7. Only the visible section executes. Heavy loads are cached by data-generation ID.
8. The dashboard runs isolated from the trading process and can crash without touching it.

## 7. Known V1 dashboard defects (do not copy)

- Version selection by file modification time.
- A hard-coded knob count in safety copy (26 vs 66).
- A retired component (MiroFish) still rendered as zeros in the hero.
- 10k lines in one file (slow to change; reviews miss coupling).
- Launched inside the bot's supervision tree, so the sweeper killed test copies by name (RNA-S07).
- The X-Factor config can silently age past its freshness gate. That is handled correctly (shown as INACTIVE), but it confused the operator.

## 8. How the screenshots were produced (reproducible, safe)

1. Exported the exact tracked source (`git archive HEAD`, excluding PRL and tests) into a private scratch folder.
2. Copied the live-evidence snapshot's `PRL`, `P5` and `run_logs` with timestamps preserved (`rsync -a`).
3. Patched **only the scratch copy**: disabled the background P5 refresh, turned off auto-refresh, and allowed `?section=`, `?range=` and `?expand=1` URL parameters.
4. Ran Streamlit on `127.0.0.1:8599`, and captured full-page PNGs with headless Chrome over the DevTools protocol (`dashboard/capture_tools/cdp_shot.py`).

The live bot, the iMac, the evidence mirror and the repo were not touched. Screenshots reflect live V9.54 data as of about 13:25 PDT, 2026-10-04.
