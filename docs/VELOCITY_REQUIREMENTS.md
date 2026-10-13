# Velocity requirements (S03)

**Status:** draft 2026-10-12, waiting for the operator's approval (S03-P01 to S03-P03).

**Sources:**
- `PRODUCT.md`;
- the master prompt (`docs/instructions/velocity_v2_master_prompt_v3.txt`);
- the operator's decisions D1–D19 in `planning/backlog.json`, quoted there;
- the research pack;
- the S01-P05 and S02 findings.

**How to read it:** "must" is a requirement. Each one has an ID, which tests and designs refer to, and a source.

## 1. Scope and constraints

| ID | Requirement | Source |
|---|---|---|
| SC-1 | Velocity trades **equities only**. It goes **long or flat** and never sells short. | PRODUCT §7 |
| SC-2 | The universe is the **SI2601 list**, and only **US-listed** stocks. No automated order ever goes to a Canadian exchange. | D1; IBKR rule (research 10 §1) |
| SC-3 | The broker is **IBKR Canada**, through the TWS API and IB Gateway on the iMac, behind a `Broker` interface. | PRODUCT §10; research 10 |
| SC-4 | The account is a **cash account**. Commissions are on **Fixed** pricing and counted in every result. | D2; D8 |
| SC-5 | **Data:** free sources only, with no subscriptions. Every backtest states its survivorship bias. | D5; D6 |
| SC-6 | **FX:** the operator converts CAD to USD by hand; Velocity never converts currency. | D7 |
| SC-7 | **Swing horizon:** decisions use daily bars, and holds last days to weeks. Intraday activity is only for placing orders and stops. | PRODUCT §6.1 |
| SC-8 | **Modes:** DEV, BACKTEST, PAPER, LIVE-READ-ONLY and LIVE. LIVE is never the default. If anything about the mode is ambiguous, Velocity fails closed. | AGENTS.md |
| SC-9 | **The path to real money:** paper first; then live read-only; then a $300 test under hard caps; scale-up only after Gate J and the operator's written approval. There is no shadow stage. | D4 (revised), D12, D18, D17 |

## 2. Research input (SI2601 and Stock Bro)

| ID | Requirement | Source |
|---|---|---|
| RI-1 | Velocity reads Stock Bro's **BOT DATA** under the `stockbro.botdata.v1` contract, and accepts every format as it comes: both file-name patterns, and levels written as text, parsed with the original wording kept. | D13 |
| RI-2 | **Every score is shown and compared out of 10.** S2601 and S2602 values are divided by 10; the original value and scale are kept. | D14 |
| RI-3 | SI2601 levels are **hints, never orders**. The Orchestrator re-derives levels from current data and records where it agreed or disagreed. | PRODUCT §6.2; AGENTS.md |
| RI-4 | Runs marked mini-S2601, PROVISIONAL, PARTIAL or FAILED are **provisional evidence**. They never trigger a trade on their own. | Audit §6 |
| RI-5 | One-off reports are labelled **operator-selected** and are never treated as a random sample. | D14 (2026-10-12) |
| RI-6 | Every report keeps its **framework, engine version, price basis (close or intraday) and timestamps**. Scores are compared only within one version. | Audit §§3.1, 5 |
| RI-7 | Velocity may **request a fresh report itself** when a trade decision needs one. | Inbox idea, 2026-10-12 |

## 3. The Orchestrator

| ID | Requirement | Source |
|---|---|---|
| OR-1 | For each candidate it decides one of **NO TRADE, WATCH, BUY, HOLD, TRIM or EXIT**. A BUY comes with: the limit price, the size, the stop or invalidation, the exit plan and the order expiry. | PRODUCT §6 |
| OR-2 | **Inputs:** the SI2601 candidate and its levels, daily price and volume history, the market condition (index trend, volatility, sector strength), the earnings calendar, and the current portfolio. | PRODUCT §6 |
| OR-3 | **Default exits** are a volatility (ATR) trailing stop plus a time limit, judged against "hold to horizon". Small fixed targets are not the default. | PRODUCT §6.3 |
| OR-4 | Every "right level" entry rule must **beat "buy at the next open"** in a pre-registered test, counting its unfilled trades and net of costs, before it is used. | PRODUCT §6.4 |
| OR-5 | **Market-condition filters are risk controls.** They are judged on drawdown with a "no worse on return" bar. | PRODUCT §6.5 |
| OR-6 | **Every decision is explained in the decision ledger**, including every NO TRADE: inputs, rule versions, reasons and the later outcome. | PRODUCT §6.6 |
| OR-7 | The Orchestrator **proposes**; the risk engine approves, shrinks or vetoes. Nothing bypasses risk. | PRODUCT §6.7 |
| OR-8 | **No LLM** in the decision or risk path. | PRODUCT §7 |

## 4. Risk (independent and final)

| ID | Requirement | Source |
|---|---|---|
| RK-1 | Risk is a **separate component** with the final say: it approves, shrinks or vetoes every order. | AGENTS.md |
| RK-2 | **Limits enforced in code:** per position, per sector, per portfolio, daily loss and drawdown (draft numbers in §7). | PRODUCT §10 |
| RK-3 | **Kill switch** with four explicit policies: stop new entries; cancel pending orders; reduce; flatten. Each trigger names its policy. | PRODUCT §10 |
| RK-4 | **Protective stops rest at IBKR** as acknowledged GTC orders. A daily check confirms that every position has a live stop. | Research 10 §2.5 |
| RK-5 | Before every order, Velocity checks that the **connected account matches its mode**; a paper account starts with `DU`. | AGENTS.md; `scripts/ibkr_check.py` |

## 5. Execution and broker

| ID | Requirement | Source |
|---|---|---|
| EX-1 | **Startup reconciliation** with IBKR before any order. IBKR is the truth for holdings; the decision ledger is the truth for intent. | AGENTS.md |
| EX-2 | **No duplicate orders:** an order log written before every send; open, completed and filled orders checked first; order IDs never reused; IBKR Flex reports used for history. | PRODUCT §10 |
| EX-3 | Partial fills, rejects and reconnects are handled. A **daily reconciliation** stops new orders on any unexplained mismatch. | PRODUCT §10 |
| EX-4 | **Weekly IB Gateway login** by the operator, with a reminder and a Gateway-down alert by **Telegram**. | D3; D19 |
| EX-5 | The live Gateway runs with **Read-Only API on**, iMac-only, until the gates pass. The paper Gateway may take orders. | AGENTS.md; D4 |

## 6. Data, observability and engineering

| ID | Requirement | Source |
|---|---|---|
| DE-1 | **Data:** daily bars with corporate actions; exchange calendars (`exchange_calendars`); UTC timestamps; a known-at time on every record. | AGENTS.md; S01-P05 |
| DE-2 | A **minimum price and liquidity filter** on the US universe, because penny stocks appear in the research. | Audit §5 |
| DE-3 | **Observability:** a decision ledger, a daily summary, health states, and the V1 dashboard design rebuilt for stocks. | PRODUCT §10 |
| DE-4 | **Engineering:** one engine for backtest and live; small typed modules; Decimal money; tests with every change; telemetry with no side effects; a knob budget (every setting has an owner, evidence and a rollback). | AGENTS.md |
| DE-5 | **Security:** secrets only in the macOS Keychain; dependencies pinned by version and hash; the owning organization checked before a dependency is added. | AGENTS.md; S01-P05 |

## 7. Draft risk envelope (S03-P03). PROPOSED, NOT FINAL

| Limit | Paper (USD 300,000) | $300 real test (D18) |
|---|---|---|
| Risk per trade, at the stop, after costs | ≤ 0.5% of equity | planned loss ≤ $5 |
| One position | ≤ 10% of equity | ≤ $150 |
| Open positions | ≤ 8 | ≤ 2 |
| One SI2601 industry | ≤ 30% of equity | n/a (2 positions) |
| Total invested | ≤ 100% (cash account, no margin) | ≤ $300 |
| Daily loss halt (stop new entries) | −2% of equity | −$15, with a Telegram message |
| Total loss halt (stop new entries; the operator reviews) | −10% from the peak | −$50, with a Telegram message |

How the kill switch works in both stages:
- **On a halt:** stop new entries.
- **On a reconciliation mismatch or a lost connection:** cancel pending **entry** orders. Resting protective stops are never cancelled by a halt, a mismatch or a disconnect, and placing or re-placing a stop is always allowed (S04-P04 review F2; ARCHITECTURE §3.2).
- **Flatten:** only on the operator's command.

Final numbers for real money beyond the test come at Gate J (D17).

## 8. Decision rights and evidence policy (S03-P02)

**The operator decides:**
- any move toward real money (paper → live read-only → the $300 test → scale-up);
- every risk number for real money;
- adding markets or instruments;
- anything that spends money (data, subscriptions).

**Claude may decide and record:**
- engineering choices inside these requirements;
- research study designs, which must be pre-registered before any result is seen;
- paper settings inside §7.

**What a failed study means:**
- The rule is not used. It is not retuned and re-run until it passes.
- Retries count against the trial budget and are reported with deflated Sharpe and PBO.

**Evidence policy:**
- every study is pre-registered: hypothesis, controls, independent unit, pass/kill bar;
- the controls are "buy at next open" and "hold to horizon";
- all results are net of costs;
- statistics are clustered;
- any model uses purged walk-forward only;
- conclusions carry labels: PROVEN, INFERRED, PROPOSED or UNVERIFIED.

## 9. Non-goals

- day trading or scalping;
- crypto;
- trading symbols outside the SI2601 list (ADR-013);
- short selling;
- options, futures and FX (until equities are proven);
- live trading without the operator's approval;
- ML for its own sake;
- copying V1's trading logic;
- a deliberately simplified trading bot (the operator, 2026-10-12: "the bot is not simple").
