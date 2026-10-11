# Velocity: product definition

| | |
|---|---|
| **Product** | **Velocity** (the master prompt calls it "Velocity 2.0") |
| **Owner** | the operator |
| **Status** | Draft v0.1 (2026-10-10), for operator review. Sprint 3 turns it into `docs/VELOCITY_REQUIREMENTS.md` |
| **Governing instruction** | `docs/instructions/velocity_v2_master_prompt_v3.txt` (wins on any conflict with this file) |
| **Research basis** | `docs/research/V1_RESEARCH_2026-10-04/` (lessons from the old ETH bot, SI2601, strategy, infrastructure) |

---

## 1. In one sentence

**Velocity swing-trades stocks from the SI2601 list through Interactive Brokers Canada. Its Orchestrator decides whether to buy, at what level, how much, and when to sell, from each stock's analysis and the market's condition. An independent risk engine can always say no.**

## 2. Why it exists

- The operator already researches stocks every week with **SI2601**: industries first, then the best stocks in them, with Gem scores and reports. Turning that research into disciplined trades by hand is slow and inconsistent: choosing the moment, the price level, the size and the exit, then watching the position.
- The previous project (V1, an ETH-USDT crypto bot) proved a hard lesson. Automation without a measured edge loses money: 353 trades, −6.6 bps per trade before fees, 4 winning days out of 58. Velocity is built so that **every rule must earn its place with evidence before it touches money**.

## 3. The goal, in the operator's words (2026-10-09)

> "Select the stock from the SI2601 list and trade it on a swing-trade basis: buy low and sell high based on the analysis and market conditions the bot determines. The orchestrator makes this decision. This bot is not here to day trade, but to swing trade, and buy at the right level and sell at the right levels."

## 4. Who it is for

| User | Needs |
|---|---|
| **The operator** (single user; Vancouver; IBKR Canada account; not a coder) | to know at a glance what Velocity is doing, why, and whether it is safe; to approve anything that risks money; short, plain-English reports |
| **AI development agents** (Claude Code, Codex) | one source of truth (`AGENTS.md`, `PROJECT_STATE.json`, this file); bounded packages; tests |

## 5. What Velocity does (product flow)

```
SI2601 weekly list (+ SF2601 / S2601 / S2602 reports)
   │  which stocks may be considered: research only, never an order
   ▼
1. Candidate intake      validate, version, timestamp; flag stale or contradictory research
2. Eligibility & data    tradable at IBKR? liquid? fresh, clean daily data? earnings date known?
3. Market condition      index trend, volatility regime, sector strength → permission / risk level
4. ORCHESTRATOR          per stock: NO TRADE · WATCH (wait for level) · BUY (level, order, size)
                         · HOLD · TRIM · EXIT; every decision logged with its reasons
5. Independent risk      position, sector, portfolio, loss and drawdown limits; kill switch; may veto or shrink
6. Execution (IBKR)      limit orders at the chosen level; idempotent; partial fills handled
7. Manage the position   stop / invalidation, trailing stop, time stop, earnings policy
8. Reconcile & learn     broker truth vs internal ledger every cycle; decision ledger; weekly review
   ▼
Dashboard (V1 design, rebuilt for equities) + daily summary + weekly review
```

## 6. The Orchestrator: product requirements

**What it decides, for each SI2601 candidate:**

| Decision | Meaning |
|---|---|
| NO TRADE | not eligible, wrong market condition, not in a buy zone, or the risk is too high. The reason is logged and the candidate is still priced as "what if we had bought" |
| WATCH | eligible, but waiting for the price to reach the buy zone or for permission |
| BUY | limit price (the "right level"), size, stop/invalidation, exit plan (trail, time limit, targets if any), order expiry |
| HOLD / TRIM / EXIT | position management against the plan made at entry |

**Inputs:**
- the SI2601 candidate and its advisory levels (entry zone, invalidation, targets);
- daily price and volume history;
- market condition (index trend, volatility, sector relative strength);
- the earnings calendar;
- the current portfolio.

**Rules the Orchestrator must follow** (each learned the hard way in V1 or from the research):

1. **Swing horizon:** decide on daily bars, hold for days to weeks. Intraday activity is only for placing orders and enforcing stops. *(V1 lost at 15-minute holds.)*
2. **SI2601 levels are hints, not orders.** The research levels are AI-written text tied to a price that goes stale, and sometimes contradict each other. The Orchestrator re-derives levels from current market data and records where it agreed or disagreed with the research. *(`09_…` §14)*
3. **Let winners run.** Default exits are an ATR (volatility) trailing stop plus a time limit, judged against "hold to horizon". Small fixed profit targets are not the default. *(V1 capped winners near +90 bps and lost; the literature favours trailing exits, `11_…`.)*
4. **Every "right level" rule must beat "buy at the next open"**, counting the trades it never filled, net of costs, in a pre-registered test before it is trusted. *(Pullback limit orders suffer adverse selection; V1's entry filters rarely beat simple entry.)*
5. **Market-condition filters are risk controls**, judged on drawdown with a "no worse on return" bar, never sold as profit makers.
6. **Explain every decision:** the decision ledger records inputs, rule versions, reasons and outcome, including every NO TRADE.
7. **Never bypass the risk engine.** The Orchestrator proposes; risk approves, shrinks or vetoes.

## 7. Scope

**In scope for the first releases:**
- **US-listed stocks** on the SI2601 list, including US listings of Canadian companies (later, ETFs that express SI2601 industries).
  - **Canadian-listed (TSX/TSXV-only) names cannot be traded automatically.** IBKR Canada does not allow clients to send API orders for products traded on a Canadian exchange (CIRO Dealer Member Rule 3200; IBKR's TWS API and Web API documentation, verified 2026-10-10, `docs/research/V1_RESEARCH_2026-10-04/10_…` §1).
  - For those names Velocity can only analyse and produce a manual order ticket that the operator places, or skip them. **Operator decision D1.**
- **long / flat** only;
- a cash account unless the operator decides otherwise;
- modes DEV, BACKTEST, PAPER and LIVE (LIVE never by default). There is no shadow stage (operator decision D12, 2026-10-11: "NO SHADOW WE WILL TEST WITH A FEW TEST DOLLARS FIST").

**Not in scope (non-goals):**
- day trading or scalping;
- crypto;
- symbols outside the SI2601 list;
- short selling;
- options, futures and FX (later phases, after equities are proven);
- live trading without the operator's explicit approval;
- ML or "AI" for its own sake;
- an LLM anywhere in the decision or risk path;
- copying V1's trading logic.

## 8. How Velocity proves itself (it is never trusted on a hunch)

**Two separate questions:**

| Question | How it is answered | When |
|---|---|---|
| **A. Do the Orchestrator's buy, sell, filter and sizing rules add value on stocks like these?** | backtests on 20–30 years of survivorship-free history, pre-registered, against controls ("buy at next open", "hold to horizon", benchmark), with a strict limit on trials (deflated Sharpe, PBO, a held-out period) | build phase (data needed first) |
| **B. Does the SI2601 list pick better stocks?** | SI2601 picks vs matched non-SI2601 stocks, with the rules held constant, using only research that was archived at the time | slow: about 1.7 years of weekly runs for a modest effect. It is computed offline from the weekly SI2601 archive, starting with the first archived run |

**Then:**
- A short **paper check** (IBKR paper account), then a **small-dollar live test** under a hard cap the operator sets, prove the system behaves as tested and runs safely with real fills and costs (no shadow stage, D12).
- They **cannot** prove profit within months; a small account makes perhaps 50–100 swing trades a year. Live readiness rests on A, on operational proof, and on the operator's approval.

## 9. Success measures (by release)

| Release | Done when |
|---|---|
| **Research Desk** (backtest + data, no orders) | survivorship-aware daily data and calendars in place; backtester passes known-answer tests; baselines measured; the first five pre-registered studies run |
| **Paper check** (IBKR paper account, about 2 weeks) | full order lifecycle; zero duplicate orders; zero unreconciled positions lasting more than one cycle; restart, disconnect and partial-fill tests passed |
| **Test dollars** (small live, hard cap, D18) | the Orchestrator runs daily on SI2601 candidates with real orders inside the cap; 100% of decisions in the ledger with reasons; real fills and costs within pre-registered tolerance of the backtest; zero leftovers; dashboard live |
| **Scale-up** (approval required) | `LIVE_READINESS_REPORT.md` accepted; risk envelope written and approved by the operator (Gate J) |

**Guardrails throughout:**
- no V1-style silent wiring defects (a replay ↔ live parity check runs every release);
- no leftover positions;
- every number recomputed independently;
- plain-English weekly status.

## 10. Requirements summary (detail lives in the master prompt)

- **Broker:** IBKR Canada behind a `Broker` interface. Startup reconciliation before any order; partial fills, rejects and reconnects handled (§§3–4, 26–29). From the IBKR research (`10_…`):
  - Connect through the **TWS API via IB Gateway** on the iMac.
  - The operator logs the Gateway in with phone 2FA **about once a week** (Sunday) and after any iMac restart. Fully unattended login is not supported, and the community tool IBC was retired on 2026-09-01.
  - **Protective stops rest at IBKR** as acknowledged GTC stop / trailing orders, so an iMac or Gateway outage cannot leave a position unprotected. The ATR trail is one resting stop that Velocity raises once a day.
  - A **daily "every position has a live stop" check** is required, because IBKR silently cancels GTC orders on splits, large dividends, quarter-end and long inactivity.
  - **Duplicate-order prevention is Velocity's job:**
    - an order log written before every send;
    - a check of open, completed and filled orders before placing anything;
    - IBKR's Flex reports for multi-day history.
    IBKR does not enforce unique order references, and the API returns only today's executions.
  - **Paper fills are simulated from best bid/ask:** good for operations, not evidence of real slippage.
- **Data:**
  - daily bars with corporate actions and exchange calendars;
  - a survivorship-free research history;
  - known-at timestamps everywhere;
  - SI2601 research ingested through a validated contract (draft `09a_…schema.json`) (§§9, 14–15, 45).
- **Risk:** per position, per portfolio and daily/global limits; kill switch with explicit policies (stop new entries, cancel pending, reduce, flatten) (§25).
- **Observability:** the V1 dashboard design (`12_…`), a decision ledger, a daily summary, health states (§§46–49, 69).
- **Engineering:**
  - one engine for backtest, paper and live;
  - small typed modules;
  - Decimal money;
  - tests on every change;
  - proven V1 code reused only from `resources/` (286 tests).
- **Security:** secrets in the macOS Keychain; no credentials in files or logs.

## 11. Timeline (target; shifts with the kickoff date)

From kickoff, about mid-October 2026 (see `docs/research/V1_RESEARCH_2026-10-04/02_VELOCITY_DEVELOPMENT_TIMELINE.md`):

| Weeks | Phase |
|---|---|
| 1–5 | discovery, V1 and SI2601 audits, requirements, architecture |
| 6–20 | data, backtester, baselines, features, rule research, strategy, risk |
| 20–24 | IBKR adapter, reconciliation, dashboard; **paper check around week 24, then test dollars from about week 26** |
| ~34 | live-readiness review (earliest about late May / June 2027). The pilot needs explicit approval |

## 12. Top risks

| Risk | Mitigation |
|---|---|
| No edge found (V1's outcome) | stop rules at Gate D (baselines); never go live without A passing; NO TRADE is a valid outcome |
| SI2601 history too short or not point-in-time | archive structured outputs from now on (PROVEN 2026-10-11: since 2026-09-26 Stock Bro writes a `stockbro.botdata.v1` JSON per run into the Drive folder BOT DATA; 16 runs, 11 tickers by Oct 8; `docs/research/SI2601_BOT_DATA_REVIEW_2026-10-11.md`); measure B offline from that archive |
| SI2601 favours "reset" stocks while trend rules favour strength, so the rules may reject many picks | measure the overlap early (study VH-01) |
| Overfitting through too many backtest variants | trial budget (≤30 variants on broad history, ≤5 confirmatory on SI2601); deflated Sharpe, PBO, a single-look holdout |
| Part of the SI2601 list is Canadian-listed and cannot be automated at IBKR Canada | D1: trade US listings where they exist; manual tickets or exclusion for TSX-only names; measure how many picks this affects (Sprint 6) |
| Weekly manual 2FA login; nothing automates it since IBC retired | the operator spends about 2 minutes every Sunday; health check alerts if the Gateway is logged out; protective stops rest at IBKR, so an outage cannot leave positions unprotected |
| GTC stops silently cancelled by IBKR on corporate actions or quarter-end | daily stop-presence check; re-place automatically, logged |
| Scope creep and process bloat (V1 grew 1,077 settings and 24 agents) | knob budget; agents only on demand; the weekly review must change decisions |
| Wrong position or order state | reconciliation as a hard gate; broker is truth; no leftovers; the hard lessons from V1's incident list (`13_…` §3) |

## 13. Decisions needed from the operator

1. Authorize **Google Drive** for Claude (the SI2601 archive, Report Access, Weekly Order).
2. ~~Confirm that V1's standing rules do not apply.~~ **Answered 2026-10-11 (D12):** "NO SHADOW WE WILL TEST WITH A FEW TEST DOLLARS FIST". Still open: the test-dollar cap (D18).
3. **IBKR account facts and set-up** (options and costs in `10_…` §12):
   - **D1, Canadian-listed names:** US-listed only, manual tickets for TSX names, or exclude them.
   - **D2, the account:** cash (recommended) or margin; CAD or USD base; taxable or TFSA/RRSP.
   - **D3, the weekly login:** accept a weekly phone-2FA Gateway login of about 2 minutes on Sundays.
   - **D4, a separate username:** a second IBKR username just for Velocity, so your own logins don't knock the bot off.
   - **D5, market data:** about USD 0–14.50/month.
   - **D7–D8, FX and commissions:** FX conversion policy; Fixed or Tiered commissions.
4. **A research data source and budget** (survivorship-free daily data, D6):
   - Norgate US + Canada: about USD 630 + CAD 630 a year, and it needs a Windows virtual machine; or
   - Sharadar + EODHD: about USD 498 a year, Mac-friendly.
5. **SI2601 questions** (`09_…` §18):
   - Can Stock Bro save its JSON next to each PDF?
   - Is SF2601 scored /10 or /100, and which formula is canonical?
   - Which S2602 definition is current?
   - Do one-off reports feed the list?
   - Does the Weekly Order tab hold your real trades?
6. Does V1 keep running on the iMac during the build?

## 14. Glossary

- **SI2601:** weekly industry "Gem" discovery, plus mini stock checks, in a Google Sheets workbook.
- **SF2601:** stock finder and ranking.
- **S2601:** deep single-stock report (GEM /100) with entry zones, stops and targets.
- **S2602:** common-equity false-positive check.
- **Orchestrator:** Velocity's decision layer (strategy + portfolio decision). It decides; risk can veto.
- **Swing trade:** a position held for days to weeks.
- **Test dollars:** a small live test with real orders under a hard cap the operator sets (replaces the shadow stage, D12).
- **Paper:** IBKR's simulated account.
- **Gates A–J:** the master prompt's evidence checkpoints; J is the operator's approval to scale beyond the test dollars.

## 15. Where everything is

`START_HERE.md` (read first) · `AGENTS.md` / `CLAUDE.md` (rules for AI sessions) · `docs/instructions/velocity_v2_master_prompt_v3.txt` · `docs/research/V1_RESEARCH_2026-10-04/` (research) · `resources/` (proven code) · `.claude/agents/` (the agent team).
