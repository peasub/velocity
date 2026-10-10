# 10 · IBKR and infrastructure research for Velocity

| | |
|---|---|
| **For** | Velocity (master prompt "Velocity 2.0"): daily-bar swing trading of SI2601 stocks, long/flat, small Canadian account, IBKR Canada, iMac host, MacBook development |
| **Feeds** | S13-P01 (IBKR API evaluation), S5 (data foundation), S4 (architecture), S7 (backtester), S18 (hardening) |
| **Researched** | 2026-10-10 (web), from the master prompt §§2–4, 9, 14, 26–29, 33, 45, 55–57, 62–65, `PRODUCT.md`, and `01_…` §15 |
| **Status** | Research input only. Nothing was signed up for, no credentials were entered, no installers were downloaded |

**How to read the evidence.** A claim followed by a source link was read on that page on **2026-10-10** (the page's own date is given in §13 when it shows one). Labels follow `AGENTS.md`: **INFERRED** = my reasoning or arithmetic from cited facts; **PROPOSED** = a recommendation; **UNVERIFIED** = not confirmed today, including anything from memory (marked "memory"). Prices and versions change; re-check them before paying for anything.

---

## 0. Plain-English summary

1. **The biggest finding: IBKR Canada does not let Canadian residents send API orders for anything traded on a Canadian exchange.** IBKR's own TWS API and Web API pages say so, citing a CIRO dealer rule; it also blocks third-party tools that use the API ([T-CA], [W-CA]). US-listed stocks can be traded through the API from a Canadian account (IBKR's wording limits the ban to Canadian-exchange products; community reports confirm US orders work and quote the rejection "API/CTCI orders for canadian stocks are not allowed" [QC-CA]). So Velocity can automate **US** stocks only. Canadian SI2601 names need an operator decision (§3.1): trade their US listing if one exists, hand the operator a manual order ticket, or exclude them.
2. **Recommended connection: the TWS API through IB Gateway on the iMac**, behind Velocity's own `Broker` interface. It is IBKR's flagship automation API ([API-HOME]), supports everything a swing system needs, and its sessions can run all week.
3. **Unattended operation is "almost" possible, not fully.** IB Gateway must be logged into through its window (no headless mode) ([T-GW]). With IBKR's built-in **auto-restart** it can run Sunday to Sunday, but a **manual login with 2FA is required once a week** (IBKR invalidates the tokens each Sunday at 01:00 ET) ([G-AUTORESTART], [T-GW]). Budget about two minutes of operator time every Sunday, plus a phone alert when the Gateway is logged out.
4. **IBC, the community tool that automated Gateway logins for 23 years, was retired on 2026-09-01** and its repository is archived ([IBC]). Velocity should not depend on it. IBKR's native auto-restart covers the daily restarts. The weekly 2FA still needs a person anyway.
5. **The Web API is not a better route for an individual account.** IBKR's Campus page says retail and individual clients authenticate through the Client Portal Gateway, a local Java program with a browser login ([W-CAMPUS]). OAuth (no browser) is documented for licensed organisations, advisors and brokers ([W-AUTH], [W-OAUTH2]). Sessions must be pinged about every 60 s and reset nightly ([W-TICKLE], [W-MAINT]).
6. **Protective stops must rest at IBKR, not in Velocity.** Once IBKR acknowledges them, orders are held either by the exchange (native) or on IBKR's own systems; IBKR simulates stop-type orders "on its books" ([IB-ORDERS], [T-STATUS]). INFERRED: they keep working while the iMac or Gateway is down; a deliberate Gateway-kill test in paper is V13-16. Only a few things live on the client side: untransmitted orders ([T-PLACE]), orders typed into a Gateway that has lost its server link ([T-RESUB]), and some TWS-managed algos ([IB-ACCDIST]). Velocity's ATR trailing stop should be a resting **GTC stop that Velocity raises once a day** by modifying the same order. If Velocity misses a day, the old stop still protects the position.
7. **Idempotence is Velocity's job, not IBKR's.** Order IDs are client-managed and must strictly increase ([T-OID]). `orderRef` is a free text tag that stays with the order for its lifetime and appears on executions ([T-EXECOBJ]). IBKR does not enforce its uniqueness: NautilusTrader's adapter documents duplicate physical orders sharing one reference ([NT-IB]). The API returns only **today's** executions ([T-EXECREQ]). So Velocity needs a write-ahead order log, an `orderRef` = Velocity intent ID, a pre-submit search of open, completed and executed orders, and the **Flex Web Service** for multi-day history ([W-FLEX]).
8. **Costs are small next to swing-trade moves** (official IBKR Canada pages, 2026-10-10):
   - US Fixed pricing: USD 0.005/share, minimum USD 1.00, maximum 1% of value ([CA-COMM]);
   - Canadian Fixed pricing: CAD 0.01/share, minimum CAD 1.00, maximum 0.5% ([CA-COMM]);
   - FX: 0.2 bps with a USD 2 minimum, or 0.03% through auto-conversion ([CA-FX]).

   These confirm the numbers in `11_…` §7.2, which were labelled UNVERIFIED there.
9. **Market data can cost USD 0 to about USD 15 a month for US stocks.** IBKR gives free real-time *non-consolidated* US quotes (Cboe One + IEX) and USD 1.00 of free snapshots a month ([CA-MD]). The consolidated option costs USD 10 (waived at USD 30 of monthly commissions) plus USD 4.50 for streaming ([CA-MD]). TSX L1 is CAD 9/month for Canadian residents, but it is only needed if Canadian names are watched ([CA-MD]). Data subscriptions are charged **per username** ([CA-MD], [T-MULTI]).
10. **IBKR history cannot be the research database.** IBKR does not serve data for securities that no longer trade ([T-HIST-UNAVAIL]), so it is survivorship-biased. A paid vendor is needed. **Norgate Data** is the only one found covering *both* US and Canadian stocks with delisted names and historical index constituents (Platinum: USD 630/yr US, CAD 630/yr Canada) ([NORGATE-PKG]). Its updater is **Windows-only**, so it needs a Windows virtual machine on the Mac ([NORGATE-FAQ]). The Mac-native alternative is Sharadar (US, USD 299/yr prices, personal licence) ([SHARADAR-PRICING]) plus EODHD (global, with delisted lists, USD 199/yr) ([EODHD-PRICING]).
11. **Python:**
    - the official `ibapi` comes only from IBKR's download site, never from pip ([T-DL]);
    - it needs Python ≥ 3.11 ([T-REQ]);
    - it is **GPL from version 10.49** ([T-CHANGELOG]);
    - `ib_async` (the maintained fork of `ib_insync`) is BSD and active, but has one maintainer ([IBASYNC-GH]). IBKR says it can't support it ([T-IBASYNC]).

    PROPOSED: official `ibapi` in the order path, behind a thin adapter.
12. **Rest of the stack (PROPOSED):**
    - Parquet + DuckDB for research data; DuckDB allows one writer process ([DUCKDB-CONC]);
    - SQLite in WAL mode (or the tested `resources/` durable store) for order state;
    - `launchd` agents for scheduling; they run missed jobs on wake ([MAN-LAUNCHD]);
    - macOS Keychain for secrets;
    - `exchange_calendars` for XNYS/XTSE sessions ([EC-README]);
    - a small home-built daily event-driven backtester, with NautilusTrader as the strongest "adopt" alternative to test in a time-boxed spike ([NT-IB]).

**What this changes for Velocity:**
- the universe rule (US-listed only for automation);
- a weekly operator login;
- broker-resting stops as a hard design rule;
- a research-data purchase decision before S5;
- a market-data choice before paper trading.

---

## 1. Corrections to `01_V1_LESSONS_RESEARCH.md` §15 (preliminary IBKR notes)

| §15 claim (2026-10-04) | Verdict 2026-10-10 | Evidence |
|---|---|---|
| IBKR is merging its web APIs into one Web API using OAuth 2.0; first-party OAuth is "beta" | **Confirmed as IBKR's stated direction, but not usable by a retail account today.** IBKR's Campus page still lists "OAuth2.0 (beta) … first-party" and also says "For retail and individual clients, Authentication … is managed using the Client Portal Gateway" | [W-CAMPUS], [W-AUTH], [W-OAUTH2] |
| TWS API is a socket API with official libraries and needs TWS or IB Gateway | **Confirmed**, with additions: C#/VB.NET are Windows-only, the minimum is Python 3.11, the API has moved to Protobuf, versions 10.49+ are GPL, and it is distributed only from IBKR's download page | [API-HOME], [T-REQ], [T-LIMITS], [T-CHANGELOG], [T-DL] |
| Client Portal Gateway is session-based; IBeam injects credentials (risk) | **Confirmed.** Tickle about every 60 s; nightly brokerage reset; IBeam's author says storing credentials is "Not so secure" | [W-TICKLE], [W-MAINT], [IBEAM] |
| IB Gateway daily restart and periodic 2FA (memory) | **Confirmed and specified.** Designed for daily restart; auto-restart runs Sunday to Sunday; manual 2FA weekly; no headless mode | [T-GW], [G-AUTORESTART], [T-REAUTH] |
| Paper fills are not slippage evidence (memory) | **Confirmed.** Paper fills are simulated from the top of the book, and stops are always simulated in paper | [PAPER-ABOUT] |
| Historical-data pacing limits (memory) | **Confirmed.** 60 requests per 10 min, identical requests within 15 s, 6 per contract per 2 s (small bars); 50 API messages/s by default | [T-HIST-PACING], [T-PACING] |
| `ib_async` status (memory) | **Confirmed maintained.** 2.1.0 on PyPI (2025-12-08), repo active 2026-08-19; `ib_insync` is archived | [PYPI], [IBASYNC-GH], [IBINSYNC-GH] |
| Canadian permissions, data and CAD/USD unknown | **New blocker found:** no API orders for Canadian-exchange products at IBKR Canada | [T-CA], [W-CA] |
| Shortlist (a) TWS API via Gateway; (b) Web API with OAuth 2.0 | **(a) stands. (b) drops** for an individual account unless IBKR grants first-party OAuth (UNVERIFIED; ask in S13) | §2 below |

---

## 2. IBKR API options for an unattended iMac

### 2.1 What exists (2026-10-10)

| API | What it is | Who it is for | Notes |
|---|---|---|---|
| **TWS API** | TCP socket API to a running TWS or IB Gateway; Python, Java, C++, C#, VB.NET ([API-HOME]) | retail, professionals, advisors, third parties ([API-HOME]) | Needs an IBKR Pro account ([T-INSTALL]). Up to 32 client connections per session ([T-CONN]) |
| **IB Gateway** | TWS without the trading screens; "about 40% fewer resources"; identical from the API's view ([T-GW]) | API users | Stable **10.50.1f** (built 2026-10-05) and Latest **10.51.1b** (built 2026-09-29) per IBKR's download metadata ([GW-VER-S], [GW-VER-L]). It does not self-update; you reinstall to update ([GW-DL]) |
| **Web API** (Client Portal API) | REST + WebSocket; trading, portfolio, market data; Flex Web Service for reports ([W-INTRO], [W-FLEX]) | individuals through the Client Portal Gateway; OAuth for licensed organisations, advisors, brokers ([W-CAMPUS], [W-AUTH]) | IBKR Pro only ([W-INTRO]). 10 requests/s global limit ([W-PACING]) |
| **FIX** | industry protocol "facilitated through IBKR's dedicated FIX Engineering team" ([API-HOME]) | institutions | Onboarding, fees and retail eligibility UNVERIFIED (memory: CTCI has setup costs). The Canadian restriction also names CTCI ([QC-CA]). Not considered further |

### 2.2 The Canadian restriction (applies to every route)

- "Interactive Brokers Canada Inc. (IBC) does not allow users to use your own trading application to electronically submit order for products traded on a Canadian exchange or other marketplace through API, which would include Third Party Integrations" ([T-CA]).
- IBKR cites CIRO, and IIROC Dealer Member Rule 3200 A.1.(b)(i), "which prohibits CIRO registrants, including IBC, from allowing its clients to use their own automated order systems to generated [sic] orders" ([T-CA]). The same page sits in the Web API documentation ([W-CA]).
- Scope: IBKR's wording covers *products traded on a Canadian exchange or marketplace*. A Canadian resident can still send API orders for US-listed stocks ([T-CA]; community confirmation and error text in [QC-CA]).
- **UNVERIFIED, to settle in S13:**
  - whether IBKR's **paper** account enforces the ban (if paper accepts TSX orders, paper results would mislead);
  - whether an API order created untransmitted and then transmitted by hand in TWS counts as an API order;
  - whether the API may cancel or modify manually placed Canadian orders;
  - whether the rule has an exception for decision-support workflows.

### 2.3 Comparison for Velocity (TWS API via Gateway vs Web API via Client Portal Gateway)

| # | Criterion (master prompt §3) | TWS API + IB Gateway | Web API + CP Gateway (individual) |
|---|---|---|---|
| 1–2 | Unattended; session and auth | GUI login with 2FA; **weekly** manual re-auth with auto-restart ([T-GW], [G-AUTORESTART]) | Browser SSO with 2FA through the local Java gateway ([W-CAMPUS]); `/tickle` ~every 60 s ([W-TICKLE]); `/iserver` resets nightly ([W-MAINT]). Re-login frequency UNVERIFIED (community tools re-login automatically [IBEAM]) |
| 3 | Reconnect | `connectionClosed`; codes 1100/1101/1102 tell you whether subscriptions survived ([T-BROKEN], [T-SYSMSG]) | HTTP 401/session checks; websocket `tic` ping ([W-WSPING]) |
| 4 | Stability | IBKR's flagship automation API ([API-HOME]); minimum versions are forced up over time (10.30 from 2025-03-20) ([T-CHANGELOG]) | Older endpoints get deprecated (e.g. `/hmds/history`, fundamentals fields) ([W-CHANGELOG]) |
| 5 | Streaming market data | yes; 100 lines by default ([T-PACING]) | websocket `smd` subscriptions end after 10 minutes and must be renewed ([W-CHANGELOG]) |
| 6 | Historical data | bars 1 s–1 month; daily `ADJUSTED_LAST` and `TRADES` ([T-ADJLAST], [T-TRADES]) | `/iserver/marketdata/history` at 10 req/s or 50/min ([W-PACING]) |
| 7–10 | Account, positions, open orders, executions | account summary, `reqPositions`, `reqAllOpenOrders`, `reqCompletedOrders` (today), `reqExecutions` (today) ([T-ALLOPEN], [T-COMPLETED], [T-EXECREQ]) | `/portfolio`, `/iserver/account/orders` (1 req/5 s), `/iserver/account/trades` (1 req/5 s) ([W-PACING]) |
| 11–15 | Place, modify, cancel, partials, advanced orders | full TWS order set ("if it is not in TWS, it is not in the API") ([T-LIMITS]); bracket via `parentId`; OCA; GTD; trailing ([T-ORDERREF]) | bracket via `cOID`/`parentId` ([W-BRACKET]); server "reply" prompts must be answered ([W-CHANGELOG]) |
| 16 | Pacing | 50 requests/s with 100 lines; error 100; 3 violations drop the socket ([T-PACING], [T-PACEBEH]) | 10 req/s; HTTP 429; a 10–15 min "penalty box" ([W-PACING]) |
| 17 | Versioning | Stable 1050.02 (2026-09-09) / Latest 1051.01 (2026-09-29) ([T-DLPAGE]) | continuous server-side changes ([W-CHANGELOG]) |
| 18–19 | Paper / live | separate default ports: TWS 7497/7496, Gateway 4002/4001 for paper/live (per [NT-IB]; IBKR's own table not read today); same login can choose paper or live ([PAPER-ABOUT]) | paper supported through the same live login ([W-INDIV]) |
| 20 | Python | official `ibapi` (Python ≥ 3.11) ([T-REQ]); `ib_async` ([T-IBASYNC]) | plain HTTP; no official SDK found (UNVERIFIED) |
| 21–23 | Ops complexity, restart recovery, supervision | Java GUI app + Velocity process; `launchd` can start Velocity, but Gateway login is manual | Java gateway + session keep-alive + a browser login |
| 24 | Supported vs third-party | IBKR-supported API and Gateway; IBC (third-party) retired ([IBC]) | IBKR-supported; IBeam is third-party ([IBEAM]) |

### 2.4 Unattended operation for a once-a-day decision cadence (product context d)

**What Velocity actually needs to be connected for (INFERRED from `PRODUCT.md` §5–6):**
- a pre-open reconciliation and order placement;
- one or two intraday health checks (fills, partial fills, protection present);
- a post-close reconciliation.

It does **not** need a 24/7 Python process. The **Gateway**, however, should stay up all week, because every cold start needs a 2FA login ([T-GW]).

| Approach | Operator burden | Risk | Verdict |
|---|---|---|---|
| **A. Gateway runs all week with "Never lock" + "Auto restart"** ([T-REAUTH]); operator logs in once after the weekly token reset (Sunday 01:00 ET) ([G-AUTORESTART]); Velocity runs on a schedule | ~2 min/week, plus re-login after any iMac reboot or power loss | Auto-restart fails if the Mac sleeps, loses power or reboots for updates; IBKR may revoke tokens "for security reasons" ([G-AUTORESTART]) | **PROPOSED** |
| B. Start Gateway each morning; operator approves 2FA daily | daily | a missed push means a missed trading day | reject |
| C. IBC (retired) types credentials and retries 2FA ([IBC]) | weekly push still needed (the 2FA approval is a person) | archived, GPL-3, final release pending; latest 3.24.2 supports Gateway ≥ 10.48 ([IBC-REL]); a stored password is a credential risk | optional fallback only; not a dependency |
| D. Web API + CP Gateway + IBeam-style auto-login | low if automated | credentials stored in plain form ([IBEAM]); nightly resets ([W-MAINT]) | reject for now |

**Rules that follow (PROPOSED):**
1. **Protection never depends on the Gateway being up:** every open position has a resting GTC stop at IBKR (§2.5).
2. **No new entries when the Gateway is unauthenticated, reconciliation is incomplete, or market data is delayed.** Fail closed (master prompt §§28–29, 65).
3. **Weekly login runbook:** Sunday evening Pacific time, after IBKR's Sunday 01:00 ET token reset ([G-AUTORESTART]). IBKR pages differ on the exact timing: "after the nightly server reset on Saturday night" ([T-GW]) and "the weekly authentication cycle starts on every Monday" ([T-REAUTH]). Verify on the real account.
4. **Use a dedicated IBKR username for Velocity.** One username cannot be logged into two trading applications at once ([T-MULTI]). Without it, the operator opening IBKR Mobile or Client Portal could knock the Gateway off ("competing session" is one cause of code 1100 [T-SYSMSG]). Data subscriptions are per username, so this may double data fees ([CA-MD]).
5. **Supported 2FA for API logins:** IB Key, Handy Key, SMS, DSC+. The paper Security Code Card is **not** supported ([T-2FA]).
6. **Keep the API on localhost** with "Read-Only API" enabled in DEV and SHADOW ([T-INSTALL]). Allow-list the live account number (the handshake returns the session's accounts [T-ESTAB]; master prompt §4).

### 2.5 Order types for swing trading: who holds the order? (product context a)

| Order / feature | Held where | Velocity use | Source |
|---|---|---|---|
| Limit, DAY (the default `tif`) | server side once acknowledged ("Submitted" = "working at the destination") | entry at the chosen level for one session | [T-OBJ], [T-STATUS] |
| Limit, **GTC** | IBKR system or exchange | multi-day entry or exit levels. **Auto-cancelled** on splits, stock distributions, dividends > 3% or special dividends, 90 days without a login, and at the end of the calendar quarter after the current one; flagged Do-Not-Reduce, so not adjusted for ordinary dividends | [IB-ORDERS] |
| Limit, **GTD** (`goodTillDate` or `duration`) | same | entry with a planned expiry (the plan's "order expiry") | [T-ORDERREF], [IB-ORDERS] |
| **Stop** (STP) | native where the exchange supports it, otherwise **simulated by IBKR "on its books"** and sent when triggered | protective exit. Default trigger for stocks = Last; the method is configurable (double-last, bid/ask, mid…) | [IB-ORDERS], [T-TRIGGER] |
| **Stop-limit** | same | avoids bad fills, but may **not fill** on a gap | [IB-ORDERS] |
| **Trailing stop** (amount or %) | same | fixed amount or percent only; `trailingPercent` and the trailing amount are mutually exclusive | [T-ORDERREF], [IB-ORDERS] |
| **Bracket** (`parentId`; the usual API pattern sends the parent and first child with `transmit=False` and the last child with `transmit=True`, from memory; verify in S13) | IBKR (INFERRED; V13-16) | entry + stop (+ optional target) as one unit; IBKR's bracket example has the children protect the position once the parent buy executes | [T-ORDERREF], [IB-ORDERS] |
| **OCA group** (`ocaGroup`, `ocaType` 1 = cancel the rest "with block" = overfill protection) | IBKR | links the stop and the time-exit so only one can sell | [T-ORDERREF] |
| Adaptive / MidPrice (IBALGO) | IBKR | cheaper fills on wide spreads. **GTC is not supported for IBAlgos.** MidPrice may route as Pegged-to-Mid or as a native or simulated Relative order | [IB-ORDERS] |
| `outsideRth` | flag | default false = triggers and fills only in regular hours; true allows triggering or filling outside them | [T-ORDERREF] |
| Overnight session (`includeOvernight`, `OVERNIGHT` exchange) | IBKR | not needed for swing; keep off | [T-OVERNIGHT] |
| Accumulate/Distribute algo | **TWS client side**: "active only while you are logged into TWS" | never for protection | [IB-ACCDIST] |
| `transmit=False` orders | **only inside that TWS session**; "cleared on restart" | never rely on them | [T-PLACE] |
| Orders sent while Gateway has lost its IBKR link | **queued locally**; resubmitted on reconnect; "deleted" if TWS is closed meanwhile | treat as not placed until IBKR acknowledges | [T-RESUB] |
| `deactivate=True` orders | persist at IBKR, not working | possible "parked" exits | [T-ORDERREF] |

**Design rules (PROPOSED):**
1. **Every position must always have a resting GTC STP at IBKR.**
   - Velocity's ATR trailing stop is a **daily ratchet**: compute the new level after the close, then raise the stop's `auxPrice` with `placeOrder` using the **same order ID and client ID**, never by cancel-and-replace. A modify must come from the same client ID and username ([T-MODIFY]).
   - A failed modify leaves the old stop in place. Alert; never cancel first.
2. **Entry = bracket.** A limit parent (DAY or GTD) plus a GTC STP child, so protection exists the moment shares fill.
   - The time-exit and the stop share an **OCA group, type 1**, so a time-exit fill cancels the stop and the stop cannot sell twice.
   - Partial-fill behaviour of bracket children is UNVERIFIED; test it in paper.
3. **Stops trigger in regular hours only** (`outsideRth=False`). Size positions for **gap risk**: a stop does not protect against an overnight gap (`11_…` §7.4).
4. **A corporate-action sweep runs every day.** GTC orders can be silently cancelled by splits or large dividends ([IB-ORDERS]). Reconciliation must re-check "position has protection" each cycle and re-place it (with an alert) when it is missing.
5. **Paper differs from live:** in paper, "stops and other complex order types are always simulated", fills come from the top of the book, and VWAP, Auction, RFQ and Pegged-to-Market are not supported ([PAPER-ABOUT]).

### 2.6 Idempotence, order identity and restart reconciliation

**Facts:**
- **Order IDs.** `orderId` is client-managed and "must be strictly increasing". `nextValidId` arrives on connect, and `reqIds` asks again ([T-OID]). The sequence "is persistent between TWS sessions" and can be reset only with no active API orders ([T-OIDRESET]). An ID ≤ a previous one errors; reusing an *open* order's ID **modifies** that order ([T-PLACE], [T-MODIFY]).
- **Binding to the client ID.** API orders are "bound to the client application (i.e. client Id)" that placed them. Only that client can modify them; a master client ID can view all ([T-ACTIVE], [T-MASTER]).
- **permId and orderRef.** `permId` is the host order ID ([T-ORDERREF]). `orderRef` is user-customisable and "associated with an order for its lifetime"; the `Execution` object carries `OrderRef`, `PermId` and a per-fill `ExecId` (corrections change only the suffix) ([T-EXECOBJ]). Caveat: the Order reference marks `orderRef` "Intended for institutional customers only" ([T-ORDERREF]), so check that it round-trips on a retail account (S13).
- **No uniqueness.** IBKR does not enforce a unique `orderRef`. NautilusTrader's adapter reports "distinct broker permanent IDs sharing one client order reference" as separate physical orders ([NT-IB]). INFERRED: idempotence must be enforced by Velocity.
- **Look-back limits.** `reqExecutions` returns only the current day's executions ([T-EXECREQ]). `reqCompletedOrders` returns today's orders that can no longer be modified ([T-COMPLETED]). Commissions arrive per execution ([T-COMM]).
- **Flex Web Service.** It produces pre-configured Flex Query reports over HTTP with a token created in Client Portal ([W-FLEX]). It is a session-free **second source** for multi-day trades, cash and positions (field coverage UNVERIFIED).

**Proposed order lifecycle (maps to master prompt §27; PROPOSED):**

```
ORDER_INTENT (persisted: intent_id, orderRef="vel-<intent_id>-<leg>", planned orderId, plan hash)
  → SUBMISSION_PENDING (fsync BEFORE placeOrder; write-ahead)
  → placeOrder(orderId, contract(conId), order(orderRef, tif, parentId/ocaGroup))
  → ACKNOWLEDGED only on openOrder/orderStatus with permId (PreSubmitted|Submitted)   [T-STATUS]
  → PARTIALLY_FILLED / FILLED from execDetails (dedupe on ExecId; corrections by suffix) [T-EXECOBJ]
On restart: positions + reqAllOpenOrders + reqCompletedOrders + reqExecutions (+ Flex for >1 day)
  → match by orderRef/permId → classify (known, unknown-at-broker, orphan, duplicate)
  → resubmit an intent ONLY if no broker order with its orderRef exists and none filled
  → then (and only then) enable strategy execution                              [master §28]
```

**Reuse:** `resources/velocity_resources/identity` (idempotent allocator with a persisted high-water mark) fits `intent_id`. `persistence` (fsync'd store with an entry fence) fits the write-ahead step (`resources/README.md`; PROPOSED).

### 2.7 Recommendation (PROPOSED)

**TWS API through IB Gateway (Stable channel)** on the iMac:
- separate **paper** and **live** Gateway instances, on separate ports and usernames;
- auto-restart enabled, with a weekly manual login;
- Velocity talks to it only through `Broker → InteractiveBrokersBroker`;
- the Flex Web Service as an independent daily reconciliation source.

Re-evaluate the Web API only if IBKR confirms first-party OAuth for an individual account.

**Risks:**
- the weekly login is missed, so no new entries Monday (protection still rests at IBKR);
- forced Gateway or API upgrades (min-version raises [T-CHANGELOG]), so version-pin and test in paper first;
- the Canadian restriction;
- IBC's retirement removes the usual automation crutch;
- paper ≠ live for stops and fills.

**Verify in S13:** V13-01 … V13-15 (§11).

---

## 3. IBKR Canada specifics (product context c)

### 3.1 The universe consequence (decision needed)

| Option | What it means | Cost and risk |
|---|---|---|
| **U1. Automate US-listed only** (including Canadian companies' US listings, when SI2601 picks a cross-listed name) | the API path stays within IBKR's rule ([T-CA]) | USD exposure; the US line has different liquidity and prices from the TSX line. Which SI2601 names are cross-listed is UNVERIFIED (resolve per name in S6) |
| **U2. Manual-ticket mode for TSX/TSXV names** | Velocity decides and writes the ticket (limit, size, GTC stop); the operator enters it in TWS or IBKR Mobile; Velocity reconciles read-only | daily operator work; human error; protection depends on manual stop entry |
| **U3. Exclude Canadian-only names** | simplest; smaller universe | loses part of SI2601's list |

PROPOSED: **U1 + U3 for the pilot**, with U2 as a later, explicitly approved mode. This is an operator decision (§10).

### 3.2 Account types (IBKR Canada)

| Feature | Individual (cash or margin) | RRSP/SRRSP · RRIF · TFSA · FHSA |
|---|---|---|
| Listed stocks/ETFs | allowed | allowed ([CA-ACCT]) |
| Options | allowed | **limited** ([CA-ACCT]): long calls/puts, covered calls, protective puts, long index options ([CA-REG]) |
| Futures · currencies (FX trading) | allowed | **not allowed** ([CA-ACCT]); FX conversions limited to USD/CAD ([CA-REG]) |
| Margin | allowed (margin type) | **not allowed**; "all purchases must be paid in full in respective currencies"; cash balances in CAD and USD only ([CA-REG]) |
| Withdrawals | — | CAD only; no in-kind transfers from IBC cash or margin accounts into registered plans ([CA-REG]) |
| Account minimum | none advertised ("no … account minimums") ([CA-COMM]) | same |

**Cash account notes:**
- In a cash account, sale proceeds are usable only after settlement. A "free-riding" exception lets you buy another security with unsettled proceeds if you hold it until the first trade settles; a violation locks the exception for 90 days (IBKR knowledge base, via search summary [IBKB-814]).
- US and Canadian settlement is T+1 (memory; UNVERIFIED here).
- INFERRED: with T+1 and a once-a-day cadence, a rule of "spend only settled cash" costs at most one day.

**Pattern-day-trader rule:** secondary sources report that the SEC approved FINRA's removal of the PDT rule (effective 2026-06-04, with phase-in) ([PDT-ETRADE]). UNVERIFIED, and it only matters for margin accounts.

**Tax flags** (TFSA business-income risk, superficial loss, US withholding): see `11_…` §7.6. Ask an accountant; not researched here.

### 3.3 Commissions (official IBKR Canada page, 2026-10-10)

| Market | Plan | Per share | Min / order | Max / order | Third-party fees |
|---|---|---|---|---|---|
| US stocks | **Fixed** | USD 0.005 | USD 1.00 | 1% of value | regulatory only ([CA-COMM]) |
| US stocks | **Tiered** (≤ 300k sh/month) | USD 0.0035 | USD 0.35 | 1% of value | + exchange, clearing (NSCC/DTC USD 0.0002/sh), pass-through, regulatory ([CA-COMM]) |
| Canada (CAD-denominated) | **Fixed** | CAD 0.01 | CAD 1.00 | 0.5% | none ([CA-COMM]) |
| Canada (CAD-denominated) | **Tiered** (≤ 300k) | CAD 0.008 | CAD 1.00 | 0.5% | + exchange, clearing (CAD 0.00017/sh, cap CAD 2), regulatory ([CA-COMM]) |
| Canada (USD-denominated TSX) | Fixed | USD 0.008 | USD 0.80 | 0.4% | none ([CA-COMM]) |

**Rules that matter for swing orders:**
- "Directed API orders cannot use the Tiered fee structure. SmartRouted API orders can use either" ([CA-COMM]).
- **"Orders that persist overnight will be considered a new order for the purposes of determining order minimums"** ([CA-COMM]). A GTC/GTD entry that partly fills on two days can pay two minimums.
- Modified orders are cancel-and-replace for minimums after partial fills ([CA-COMM]).

**US regulatory pass-throughs on sells:**
- SEC fee USD 0.0000206 × sale value;
- FINRA CAT USD 0.000003 × quantity;
- FINRA TAF USD 0.00 during a fee holiday from 2026-10-01 to 2026-12-31 ([CA-COMM]).

**GST/PST:** "where applicable" on commissions and market data ([CA-COMM]). The BC rate on these services is UNVERIFIED.

**Worked small-order examples (INFERRED arithmetic from the table above):**

| Order | Fixed commission | bps / side | Tiered (estimate) |
|---|---|---:|---|
| US buy 100 sh @ USD 20 (USD 2,000) | 0.50 → **min USD 1.00** | 5.0 | ≈ USD 0.37–0.67 (min 0.35 + clearing 0.02 + venue fee, which is UNVERIFIED and can be a rebate) ≈ 1.9–3.4 bps |
| US buy 250 sh @ USD 20 (USD 5,000) | USD 1.25 | 2.5 | ≈ USD 0.9–1.7 ≈ 1.8–3.4 bps |
| US buy 1,000 sh @ USD 5 (USD 5,000) | USD 5.00 | 10.0 | ≈ USD 3.5 + fees ≈ 7–9 bps |
| US sell USD 5,000: SEC fee | USD 0.10 | 0.2 | same |
| CA 100 sh @ CAD 20 (CAD 2,000), manual (U2) | CAD 1.00 | 5.0 | similar |
| CA 1,000 sh @ CAD 2 (CAD 2,000), manual (U2) | CAD 10.00 (= 0.5% cap) | **50.0** | similar |

Conclusion (INFERRED): at USD 2,000–5,000 per order, US commission is about 2–5 bps per side, small next to swing moves of several percent. **Tiered is cheaper for small orders** but varies with venue fees. Keep Fixed for the pilot (predictable cost model) unless S17's paper reports show otherwise.

### 3.4 CAD/USD and FX conversion

**Costs:**
- IdealPro spot FX: **0.20 bps × value, minimum USD 2.00** per order (Tier I) ([CA-FX]).
- Auto-conversion: "IB will typically add or subtract … 0.03% to the exchange rate"; no separate commission ([CA-FX]).
- INFERRED break-even: USD 2 = 3 bps at **≈ USD 6,667**. Below that, auto-conversion is cheaper; above it, a manual block conversion is cheaper (2 bps at USD 10,000; 0.2 bps at USD 100,000).

**Unconfirmed points:**
- Third-party forum reports (IBKR LLC/Ireland clients, April 2024) say cash accounts now auto-convert at purchase and cannot opt out ([FX-AUTO-FORUM]). **UNVERIFIED for IBKR Canada.** This collides with master prompt §64: "do not automatically initiate FX activity until the policy is configured".
- IdealPro's minimum lot size and odd-lot handling are UNVERIFIED (memory: about USD 25k).

**PROPOSED FX policy:**
- keep a standing USD balance;
- convert in blocks of at least USD 7–10k by an explicit, logged operator or Velocity action;
- the risk engine **refuses a USD buy that would need an implicit conversion**;
- report P&L in the trade currency and in CAD.

### 3.5 Market-data subscriptions (product context b; official page, 2026-10-10)

| Package (non-professional) | Monthly fee | What it gives | Notes |
|---|---|---|---|
| US Real-Time **Non-Consolidated** Streaming Quotes (Cboe One + IEX) | **free** | real-time quotes from some venues; **not the NBBO** | [CA-MD] |
| Snapshot quotes | USD 0.01 per US-equity request; **USD 1.00 monthly waiver** (≈ 100 free) | NBBO + last from Tapes A/B/C; capped at the streaming price | [CA-MD]; API `regulatorySnapshot` "costs $0.01" [T-MKTDATA] |
| US Securities Snapshot and Futures Value Bundle | **USD 10.00**, waived at ≥ USD 30 of commissions/month | snapshot NBBO bundle + CME-group futures top of book (futures need futures permissions) | [CA-MD] |
| US Equity and Options Add-On Streaming Bundle | **USD 4.50** | streaming NYSE (A), Network B, NASDAQ (C), OPRA; requires the bundle above | [CA-MD] |
| Single networks (L1): NYSE (A) · Network B · NASDAQ (C) | USD 1.50 each | alternative to the bundle | [CA-MD] |
| **Toronto Stock Exchange (L1)** | **CAD 9.00** | TSX top of book; "Services only available for Canadian Residents" | [CA-MD] |
| TSX Venture (L1) | CAD 9.00 | same restriction | [CA-MD] |
| Canadian Exchange Group (TSX/TSXV) L1 | USD 20.00 | "For Non-Canadian Residents Only" | [CA-MD] |
| Canadian Securities Exchange (L1) · NEO (L1) | USD 2.50 · USD 1.00 | | [CA-MD] |
| OPRA (US options L1) | USD 1.50, waived at USD 20 commissions | later phases | [CA-MD] |

**Rules:**
- Fees are per user ("multiple charges for multiple users"). IBKR keeps 5–10% of data fees ([CA-MD]).
- Market-data subscriptions are set up per live username ([T-MULTI]).
- Non-professional = not registered or employed in a financial-industry capacity, as defined on the page ([CA-MD]).
- **Paper data:** paper uses the live account's subscriptions if you choose to share real-time data in Client Portal settings ([PAPER-SETUP], [PAPER-ABOUT]). A paper Gateway sharing data from a live username that is also logged into Client Portal **gets no market data** ([T-MULTI]).
- **API data types:** delayed data (15–20 min) is free. `reqMarketDataType` and the `marketDataType` callback tell you whether a request is live (1), frozen (2), delayed (3) or delayed-frozen (4) ([T-DELAYED]). Apart from delayed watchlist data, "a paid data subscription is required to receive market data through the API" ([T-LIVE-LIM]). Whether the free Cboe One/IEX feed reaches the API is UNVERIFIED (V13-09).

**Cheapest adequate setup for a once-a-day decision (PROPOSED, INFERRED):**
1. Decisions use the research vendor's **official end-of-day bars** after the close (§4), not IBKR quotes.
2. At order placement, Velocity takes **one live NBBO check per order** (a regulatory snapshot at USD 0.01, or the USD 10 + 4.50 bundles). It refuses to price an order from delayed or frozen data (master prompt §65).
3. US budget: **USD 0–5/month** on snapshots (about 10–30 checks per trading day costs USD 2–6, minus the USD 1 waiver). Use **USD 14.50/month** (or USD 4.50 when the USD 10 is waived) once paper or live needs streaming fills monitoring.
4. Canada: **CAD 0** under U1/U3; CAD 9–18 only for U2.

**Risks:**
- the Canadian ban shrinks the automatable universe;
- implicit FX in a cash account;
- overnight partial fills paying two minimums;
- per-user data fees.

**Verify:** V13-01, V13-02, V13-09, V13-10, V13-11 (§11).

---

## 4. Market data and history (daily bars)

### 4.1 What IBKR history can and cannot do

**Can:**
- daily bars up to "68 Y" duration ([T-MAXDUR]);
- `ADJUSTED_LAST` (adjusted for splits **and** dividends) for stocks and ETFs ([T-ADJLAST]); `TRADES` (adjusted for splits, **not** dividends) ([T-TRADES]).

**Cannot or caveats:**
- "Data for securities which are no longer trading", so IBKR history is **survivorship-biased** ([T-HIST-UNAVAIL]).
- Data before a listing moves exchange is often missing (IBKR's example: SOXX before 2010-10-15) ([T-HIST-UNAVAIL]).
- IBKR data is "adjusted, compressed and filtered", and volume excludes off-NBBO trade types, so a re-request at a later time can differ ([T-HIST-FILTER]).
- Pacing: identical requests within 15 s; ≥ 6 requests for one contract in 2 s; > 60 requests in 10 min. IBKR says it "is not a specialised market data provider" ([T-HIST-PACING]).
- Historical data is for "market data subscribers" ([T-HIST-INTRO]). Which subscription unlocks daily bars over the API is UNVERIFIED (V13-09).

**Use (PROPOSED):**
- IBKR daily bars only as a **cross-check** of the vendor's latest bars, and for intraday fill monitoring;
- store every IBKR pull raw with its request time, because history can shift ([T-HIST-FILTER]; master prompt §14 "never overwrite raw").

### 4.2 Daily decision data flow (PROPOSED)

```
after close (13:00 PT US close; calendars decide):
  vendor EOD bars (raw + adjusted, with actions) → RAW (immutable, as-of stamped)
  → quality gates (§45: freshness, duplicates, gaps, zero/neg, discontinuity vs IBKR bar, identity)
  → features → Orchestrator decision → order intents for next session
pre-open / open:
  reconcile with IBKR → live NBBO check (market data type must be 1=live) → submit brackets
```

### 4.3 Survivorship-free research data vendors (as of 2026-10-10)

| Vendor | Markets | Delisted | Corporate actions / index history | Point-in-time fundamentals | Price (personal use) | macOS fit | Source |
|---|---|---|---|---|---|---|---|
| **Norgate Data** | US, **Canada**, Australia | US back to 1990 (Platinum) or 1950 (Diamond); **CA back to 1990** (Platinum) | historical index constituents (Platinum+) | "Current Fundamentals" only (Gold+) | US Platinum **USD 630/yr** (Diamond USD 787.50); **CA Platinum CAD 630/yr**; 6-month terms available | **Windows-only updater (NDU)**; on a Mac only through a VM (UTM, VMware Fusion, Parallels…). NDU plans a .NET 10 move "late 2026 or early 2027", Windows 10+ | [NORGATE-PKG], [NORGATE-CONTENT], [NORGATE-FAQ] |
| **Sharadar** (direct; also via Nasdaq Data Link) | US | "Active and delisted coverage … back to the 90s … nearly completely free of survivorship bias" | `actions`, `sp500` tables | fundamentals "point-in-time ready" (vendor claim) | Prices Full History **USD 299/yr** (USD 39/mo); Bundle Full History **USD 499/yr**; Personal Use Licence | API and bulk download; OS-independent | [SHARADAR-HOME], [SHARADAR-PRICING] |
| **EODHD** | 70 exchanges (Aug 2026), incl. TSX (TSX coverage depth UNVERIFIED) | delisted ticker lists per exchange (`delisted=1`) | splits and dividends APIs | fundamentals plan (PIT UNVERIFIED) | EOD Historical **USD 19.99/mo or USD 199/yr**; EOD + Intraday USD 29.99/mo; Fundamentals USD 59.99/mo | API | [EODHD-PRICING], [EODHD-EXCH] |
| **Massive** (formerly Polygon.io; polygon.io redirects) | US | reference data includes inactive tickers (completeness UNVERIFIED) | reference / corporate actions endpoints (UNVERIFIED) | Financials with "Advanced" | Basic **USD 0** (2 yrs EOD), Starter USD 29/mo (5 yrs), Developer USD 79/mo (10 yrs), Advanced USD 199/mo (20+ yrs); "Individual use" | API, flat files | [MASSIVE] |
| **Tiingo** | US (plus some) | UNVERIFIED | UNVERIFIED | add-on (UNVERIFIED) | price not readable from the official page (JS); third parties cite a free Starter and a "Power" tier; UNVERIFIED | API | [TIINGO] |
| **Databento** | US equities (and futures) | UNVERIFIED | — | — | "Databento US Equities" plan **USD 4,000/month** from 2026-06-22; overkill for daily bars | API | [DATABENTO-PRICE] |
| **Alpaca** | US | UNVERIFIED | — | — | free (IEX) or USD 99/mo; "7+ years" | API | [ALPACA-DATA] |
| **CRSP** (via WRDS) | US | yes (academic gold standard; memory) | yes | via Compustat merge (memory) | institutional/academic licences only (memory) | — | UNVERIFIED (memory) |

**Recommendation (PROPOSED):**
- **First choice: Norgate US Platinum + CA Platinum** (≈ USD 630 + CAD 630 a year). It is the only verified single source covering *both* markets with delisted names and historical constituents, which SI2601-style universe tests need. Cost: a Windows VM on the Mac (a Windows licence and VM software; UNVERIFIED cost), or a cheap Windows box that exports Parquet.
- **Mac-native alternative:** Sharadar Prices Full History (USD 299/yr) for the US + EODHD EOD (USD 199/yr) for Canada. Canadian delisted *price histories* and adjustments quality are UNVERIFIED.
- Run an **S5 bake-off** (V5-01) on a fixed list of known delistings, renames, splits and special dividends before paying for a year; use 6-month terms first.
- **No vendor is needed for SHADOW** if SI2601 history is the binding constraint (`PRODUCT.md` §8 B). The research question A (rules vs controls over 20–30 years) is what needs survivorship-free data.

**Risks:**
- vendor adjustments disagree with IBKR's;
- a vendor's "delisted" coverage has gaps for small Canadian names;
- the Norgate VM adds an operational part;
- licence terms on derived data.

**Verify:** V5-01, V5-02, V5-05, V5-07, V13-09 (§11).

---

## 5. Exchange calendars, corporate actions and security identity

**Calendars:**
- `exchange_calendars` 4.13.2 (2026-03-10, Apache-2.0, Python ≥ 3.10, repo active 2026-10-07) includes **XNYS** and **XTSE** (ISO-10383 codes) and "all … calendars are maintained by user contributions" ([PYPI], [EC-README]).
- `pandas_market_calendars` 5.5.0 (2026-10-05, MIT) mirrors every `exchange_calendars` calendar and adds more ([PYPI], [PMC-README]).
- IBKR's Web API trading-schedule endpoint "returns the trading schedule for the 6 total days surrounding the current trading day" per conid ([W-SCHED]). TWS API contract details carry trading hours (memory; UNVERIFIED field names).
- PROPOSED: `exchange_calendars` as the primary calendar (one library, fewer layers); a **daily cross-check** against IBKR's schedule for the next few sessions; a mismatch blocks new entries (master prompt §§9, 45). Store UTC internally with the exchange timezone attached (master §9).

**Corporate actions:**
- Vendor actions tables (Sharadar `actions`; EODHD splits/dividends; Norgate adjusted series) are the research source ([SHARADAR-PRICING], [EODHD-PRICING], [NORGATE-PKG]).
- At the broker, GTC orders are auto-cancelled by splits, stock distributions, and dividends over 3% or special dividends; Do-Not-Reduce flags mean ordinary dividends do not move resting stops ([IB-ORDERS]). INFERRED consequence: on an ex-dividend morning, a resting stop sits a dividend's width closer to the price.
- PROPOSED: a daily **actions calendar** for every held and candidate name. Before an ex-date, Velocity adjusts or re-places protective orders and logs the adjustment. After any GTC cancellation, the reconciliation invariant "position ⇒ resting stop" re-places it with an alert.

**Security identity (master §63):**
- An IBKR **`conId`** identifies an exact contract. A minimal contract is `conId` + exchange, or symbol + secType + exchange + **primaryExchange** + currency ([T-CONTRACT]).
- One symbol can map to several conids: the Web API's `AAPL` lookup returns a NASDAQ conid and other listings ([W-CONID]).
- PROPOSED identity record: `{velocity_security_id, conId, primaryExchange, currency, vendor_id, ticker valid_from/valid_to, isin?}`. Resolve each SI2601 name to **exactly one** US-listed conid (the S6 resolver in `09_…` §15.6).
- conId stability through ticker changes or reverse splits is UNVERIFIED (V5-04).

**Risks:**
- community-maintained calendars can lag a newly announced holiday;
- silent GTC cancellations after corporate actions;
- a wrong-security match on similar tickers.

**Verify:** V5-03, V5-04, V13-08.

---

## 6. Storage, compute and operations on macOS

### 6.1 Storage

| Option | Strength | Limit | Velocity role (PROPOSED) |
|---|---|---|---|
| **Parquet** (pyarrow 26.0.0, 2026-10-09, Apache-2.0) | columnar, immutable files fit RAW/NORMALIZED layers | — | research history, features, model outputs ([PYPI]) |
| **DuckDB** 1.5.6 (2026-09-28) | fast SQL over Parquet; in-process | **one read-write process**; many processes only read-only ([DUCKDB-CONC]) | analytics and backtests; one writer job at a time |
| **SQLite (WAL)** | transactional; "readers do not block writers" | same host only; no network filesystems ([SQLITE-WAL]) | order and decision ledger, state machine |
| `resources/` DurableJsonStore | proven in V1, with an entry fence | small state only | heartbeat/state snapshots (`resources/README.md`) |
| Postgres / TimescaleDB | multi-user server, time-series | a server to run and back up; TimescaleDB is mixed Apache-2.0 / Timescale Licence ([TSDB-LIC]) | **not needed** for a single operator (INFERRED) |

### 6.2 iMac operations

**Process supervision: `launchd` LaunchAgents in the logged-in user session.**
- `StartCalendarInterval` jobs for the daily steps run "the next time the computer wakes up" if the Mac was asleep, and missed intervals coalesce into one ([MAN-LAUNCHD]).
- `KeepAlive` and `ThrottleInterval` (default 10 s) restart crashed daemons ([MAN-LAUNCHD]).
- IB Gateway is a GUI app that requires a manual login ([T-GW]), so it lives in the user's GUI session, not as a system daemon (INFERRED).
- `resources/…/ops.process_supervisor` (V1-proven) can manage child processes under one launchd agent.

**Power and updates:**
- `pmset sleep 0`; `autorestart 1` restarts the Mac after a power loss ([MAN-PMSET]). After a power-loss reboot the **Gateway still needs a manual login** ([T-GW]), and resting stops at IBKR cover the gap (§2.5).
- Disable automatic macOS update restarts; patch in a weekend window. IBKR names OS-update restarts and sleep as causes of auto-restart failure ([G-AUTORESTART]).
- Auto-login vs FileVault interplay: UNVERIFIED (memory: FileVault blocks auto-login).

**Secrets: macOS Keychain.**
- Use the `security add-/find-generic-password` CLI ([MAN-SECURITY]) or Python `keyring` 25.7.0 (macOS Keychain backend) ([KEYRING]).
- No IBKR password is stored at all under approach A (manual weekly login).
- The Flex Web Service token goes in the Keychain.

**Time:**
- macOS `timed` keeps the clock synced by NTP ([MAN-TIMED]).
- Velocity checks its offset against the broker each session using the TWS API's `reqCurrentTimeInMillis` (added in 10.34.01) ([T-CHANGELOG]). A skew above a threshold blocks orders (master §45).

**Logging:**
- structured JSON lines, kept separate from the decision ledger;
- rotation with `newsyslog` (size or time based) ([MAN-NEWSYSLOG]);
- never log credentials or tokens (master §57).

**Backups:**
- Time Machine (`tmutil`, with exclusions for caches) ([MAN-TMUTIL]);
- an encrypted off-site copy with `restic` (latest 0.19.1, 2026-07-05) ([RESTIC]);
- a **restore test** each quarter (PROPOSED).

**MacBook ↔ iMac:** git for source only; data, state, secrets and model artifacts stay separate (master §56). The MacBook never connects to the live Gateway: localhost-only API and "Trusted IPs" ([T-ESTAB]).

**Risks:**
- a reboot or power loss logs the Gateway out until the operator returns;
- two writers on one DuckDB file;
- a backup that has never been restored.

**Verify:** V5-06, V13-03, V13-16 (§11); the full iMac inventory is S0-P01.

---

## 7. Python libraries for IBKR

| Library | Status (2026-10-10) | Licence | Fit |
|---|---|---|---|
| **Official `ibapi`** (TWS API) | Stable 1050.02 (2026-09-09), Latest 1051.01 (2026-09-29) ([T-DLPAGE]); Protobuf-based ([T-LIMITS]); Python ≥ 3.11 ([T-REQ]); **only** from IBKR's download page, "not … pip" ([T-DL]). The download page says the Mac/Linux Latest "additionally includes the Python API" ([T-DLPAGE]); check the Stable zip's contents (V13-12) | **GPL** from 10.49 ([T-CHANGELOG]) | **Order path (PROPOSED).** Officially supported, version-matched to Gateway; callback/thread style is verbose but fine at a daily cadence. GPL obligations bite on distribution; a private system is INFERRED low risk (not legal advice) |
| `ibapi` on PyPI | 9.81.1.post1 (2020-12-06) ([PYPI]) | "IB API Non-Commercial License" | **Do not use**: stale and not IBKR's channel ([T-DL]) |
| **`ib_async`** | 2.1.0 (2025-12-08), Python ≥ 3.10, asyncio; repo active 2026-08-19; maintained by one person; no `ibapi` dependency, so it carries its own protocol code (INFERRED) ([PYPI], [IBASYNC-GH]). IBKR: "neither an endorsement or admonishment … always advise … our direct TWS API" ([T-IBASYNC]) | BSD-2 | research notebooks and spikes; optional in production only behind the adapter. Bus-factor 1; protocol drift risk after IBKR's Protobuf move is UNVERIFIED |
| `ib_insync` | archived; last release 0.9.86 (2023-07-02) ([IBINSYNC-GH], [PYPI]) | BSD-2 | **Do not use** |
| NautilusTrader IB adapter | released 1.231.0 (2026-08-02) uses `nautilus-ibapi==10.45.1` + protobuf ([PYPI]); the develop branch documents a Rust `ibapi` transport (requires server protocol ≥ 213), with reconcile-on-connect and order-identity handling ([NT-IB]) | LGPL-3.0 | only if NautilusTrader is adopted as the engine (§8) |
| LEAN (QuantConnect) | CLI 1.0.229 (2026-08-28) ([PYPI]); local live trading needs "an organization on a paid tier"; Sunday IB Key re-auth notification ([LEAN-IB]) | Apache-2.0 | not proposed (paid tier, C#-centred, dataset purchases) |

**Recommendation (PROPOSED):** official `ibapi`, pinned to the Gateway's version, wrapped by a thin `InteractiveBrokersBroker` adapter that owns threading, reconnects and the §2.6 state machine. `ib_async` may be used for read-only research tools.

**Risks:**
- GPL licensing if Velocity is ever distributed;
- `ib_async`'s single maintainer;
- protocol changes after IBKR's Protobuf move.

**Verify:** V13-12.

---

## 8. Backtesting and event-driven frameworks: build vs adopt

| Framework | Maintenance (2026-10-10) | Licence | IBKR live | Fit for Velocity |
|---|---|---|---|---|
| **NautilusTrader** | very active (repo push 2026-10-10; 1.231.0 on 2026-08-02; Python 3.12–3.14) ([NT-GH], [PYPI]) | LGPL-3.0 | yes, mature adapter with reconciliation ([NT-IB]) | strongest "adopt": same engine for backtest and live. Heavy (Rust core), fast-moving API, a learning cost |
| **LEAN** | very active ([LEAN-GH]) | Apache-2.0 | yes (paid QC tier for CLI live) ([LEAN-IB]) | heavy; vendor coupling |
| **zipline-reloaded** | 3.1.1 (2025-07-19) ([PYPI]) | Apache-2.0 | no | daily-bar equity research; Norgate ships a Zipline package ([NORGATE-PKG] menu) |
| **vectorbt** | 1.1.2 (2026-10-09) ([PYPI]) | Apache-2.0 **+ Commons Clause** ([VBT-LIC]) | no | fast vectorised screening studies; not an event-driven fill model |
| **backtrader** | last release 2023-04-19; repo last push 2024-08-19 ([PYPI], [BT-GH]) | GPL-3.0 | old IB store | **avoid** (unmaintained) |
| backtesting.py | active ([BTPY-GH]) | AGPL-3.0 | no | single-instrument; not portfolio-level |

**Recommendation (PROPOSED; master prompt §§7, 33, 71):**
- **Build** a small daily-bar, event-driven simulator inside Velocity's own engine. Velocity's needs are narrow: ≤ 10 positions, long/flat, next-session limit entries, broker-resting stops with a daily ratchet, time exits, Decimal money, T+1 cash and CAD/USD.
- Give it **known-answer tests** (§33) and the same order state machine as live (one engine for backtest, shadow, paper and live; `AGENTS.md`).
- Reuse `resources/` modules (indicators, closed-bar snapshots, study stats, persistence) under §71's "document why".
- Use **vectorbt/pandas only for exploratory screens**, never as evidence of fills.
- Run a **time-boxed NautilusTrader spike** in S7 (2 sessions):
  - if it reproduces the known-answer suite and the IBKR paper lifecycle with less code, adopt it;
  - if not, keep the home engine;
  - record the decision in `DECISIONS.md`.
- Risk: a home engine can hide fill optimism. The S17 replay ↔ live parity check (`PRODUCT.md` §9) is the guard.
- Verify (S7, not S5/S13): the spike result, plus known-answer tests for gap fills through a stop, next-open limit fills, partial fills and T+1 cash.

---

## 9. Multi-asset extension notes (later phases)

| Asset | What changes at IBKR | Data | Velocity impact |
|---|---|---|---|
| **Options** | permissions; registered accounts limited to long and covered strategies ([CA-REG]); US options USD 0.65/contract (premium ≥ USD 0.10), min USD 1.00 per order ([CA-OPT]); contracts need `lastTradeDateOrContractMonth`, strike, right, multiplier ([T-OBJ]); expired options have no history at IBKR ([T-HIST-UNAVAIL]); Canadian (Montreal Exchange) options fall under the Canadian API ban ([T-CA]) | OPRA L1 USD 1.50 (waived at USD 20 commissions) ([CA-MD]) | chain snapshots, Greeks, assignment and exercise events; an expiry-aware calendar |
| **Futures** | margin account only; not allowed in registered plans ([CA-ACCT]); US futures data needs futures permissions ([CA-MD]); expired futures history only 2 years after expiry ([T-HIST-UNAVAIL]) | CME-group top of book included in the USD 10 bundle ([CA-MD]) | rolls, multipliers, margin monitoring; leverage changes the risk engine |
| **FX** | not allowed in registered plans except USD/CAD conversions ([CA-ACCT], [CA-REG]); 0.2 bps, min USD 2 ([CA-FX]); IdealPro lot rules UNVERIFIED | IBKR currencies data "Fee Waived" ([CA-MD]) | already needed for the CAD/USD policy (§3.4) |
| **Bonds** | allowed in all account types ([CA-ACCT]); bond history older than 6 months unavailable at IBKR ([T-HIST-UNAVAIL]) | bond quotes in the USD 10 bundle ([CA-MD]) | identity by CUSIP/ISIN; accrued interest |

**Design implication (PROPOSED):** keep `Contract` qualification (conId + secType-specific fields) behind the `Broker` interface from day one, so adding a secType adds an adapter, not a rewrite (master §3).

**Risks:**
- leverage (futures, short options) needs a margin account and a different risk engine;
- the Canadian API ban also covers Montreal Exchange options;
- IBKR keeps no history for expired options.

**Verify:** at the time of the phase; nothing blocks the equities build.

---

## 10. Operator decisions and costs

**Decisions needed (each blocks the sprint shown):**

1. **D1 · Canadian names (S3/S6, blocks the universe):** U1 US-listed automation only · U2 manual tickets for TSX names · U3 exclude (§3.1). This follows from the IBKR Canada API rule ([T-CA]).
2. **D2 · Account set-up (S3):** cash (PROPOSED) or margin; CAD or USD base; taxable or registered (TFSA/RRSP have no margin or FX trading [CA-ACCT]; the tax-business risk is in `11_…` §7.6, so ask an accountant).
3. **D3 · Weekly login duty (S13/S18):** accept a ~2-minute IB Gateway login with IBKR Mobile 2FA every Sunday evening, plus a prompt re-login after any iMac restart ([G-AUTORESTART], [T-GW]). Velocity blocks new entries until the login is done.
4. **D4 · Second IBKR username for Velocity (S13):** avoids competing-session disconnects ([T-MULTI]); data may be billed per user ([CA-MD]).
5. **D5 · Market-data budget (before S17 paper):** Option A ≈ USD 0–5/mo (free non-consolidated + snapshots) · Option B USD 14.50/mo (USD 4.50 if the USD 10 is waived at USD 30 commissions) · Canada L1 CAD 9–18/mo only under U2 ([CA-MD]). Answer the non-professional questionnaire accurately.
6. **D6 · Research data vendor (before S5, about week 6 per `02_…` A5):**
   - Norgate US Platinum **USD 630/yr** + CA Platinum **CAD 630/yr**, plus a Windows VM (UNVERIFIED cost) ([NORGATE-PKG]);
   - or Sharadar Prices **USD 299/yr** + EODHD **USD 199/yr** (Mac-native) ([SHARADAR-PRICING], [EODHD-PRICING]);
   - start with 6-month terms if possible.
7. **D7 · FX policy:** keep a USD balance and convert in blocks of ≥ USD 7–10k (≈ 2–3 bps), or accept 3 bps auto-conversion ([CA-FX]).
8. **D8 · Commission plan:** Fixed (predictable; PROPOSED for the pilot) or Tiered (cheaper on small orders; venue fees vary) ([CA-COMM]).
9. **D9 · iMac policy:** never sleep, restart after power loss, manual OS-update window; optional UPS (cost UNVERIFIED).
10. **D10 · Paper account size:** reset paper equity to the planned live capital, which IBKR allows up to 5× the production value ([PAPER-ABOUT]), so sizing and minimum-commission effects are realistic.

**Cost summary (INFERRED from cited prices; 2026-10-10; before GST/PST):**

| Item | Low | Recommended | High |
|---|---|---|---|
| IBKR US market data | USD 0/mo | USD 4.50–14.50/mo | USD 14.50/mo × 2 users |
| IBKR Canadian data | CAD 0 | CAD 0 (U1/U3) | CAD 18/mo (U2) |
| Research data | USD 0 (biased history only) | Sharadar + EODHD ≈ USD 498/yr (≈ USD 42/mo) | Norgate US Diamond + CA Platinum ≈ USD 787.50 + CAD 630/yr, plus a Windows VM |
| Commissions (US, Fixed) | ~USD 1 per order minimum | ≈ 2–5 bps per side at USD 2–5k orders | 10 bps per side on low-priced stocks |
| FX | 0.2 bps (≥ USD 100k blocks) | ≈ 2–3 bps per conversion | 4+ bps on small blocks (USD 2 minimum) |
| Software | USD 0 (all open source) | USD 0 | VM software (if Norgate) |
| Operator time | ~2 min/week (login) | + alerts | + daily tickets under U2 |

---

## 11. Verify-in-sprint checklist

**Sprint 13 (IBKR):**
- **V13-01** Ticket to IBKR Canada: confirm today's scope of the Canadian-products API ban. Does it apply to paper, to untransmitted-then-manual orders, to API cancel/modify of manual orders, and to the Web API? Is there any exception ([T-CA])?
- **V13-02** In paper, send an API order for a TSX stock and record the exact error code and text (the community-quoted text is in [QC-CA]).
- **V13-03** Observe on the real account when the Gateway demands 2FA (Saturday-night reset vs Sunday 01:00 ET vs Monday; [T-GW], [G-AUTORESTART], [T-REAUTH]). Confirm auto-restart keeps the session Monday to Saturday.
- **V13-04** Check that `orderRef` round-trips in `openOrder`, `completedOrders`, `execDetails` and Flex reports on a retail account (the reference says "institutional customers only" [T-ORDERREF]). Check that duplicates are accepted (so Velocity must dedupe).
- **V13-05** Bracket child quantities on partial parent fills; OCA type 1 behaviour with partial fills ([T-ORDERREF]).
- **V13-06** A resting GTC STP placed by client ID *n* stays modifiable after a Gateway auto-restart and after the weekly re-login (same username) ([T-MODIFY], [T-OIDRESET]).
- **V13-07** Native vs IBKR-simulated status for STP and TRAIL on NYSE, NASDAQ and ARCA (exchange pages per [IB-ORDERS]); choose the trigger method ([T-TRIGGER]).
- **V13-08** GTC auto-expiry date shown on an order; whether API-only activity counts as a "login" for the 90-day rule ([IB-ORDERS]).
- **V13-09** Which subscriptions are needed for API daily bars and NBBO; whether the free Cboe One/IEX feed reaches the API; the `marketDataType` callbacks ([T-LIVE-LIM], [T-DELAYED], [CA-MD]).
- **V13-10** A second username: 2FA set-up on IBKR Mobile, data-fee billing per user ([T-MULTI], [CA-MD]).
- **V13-11** Cash-account FX at IBKR Canada: does a USD buy with only CAD auto-convert, and can it be disabled ([CA-FX], [FX-AUTO-FORUM])?
- **V13-12** Contents of the TWS API Stable vs Latest Mac zip (Python client present?); the protobuf requirement; a version-pin and upgrade runbook ([T-DLPAGE], [T-CHANGELOG]).
- **V13-13** Paper set-up: equity reset to live size, data sharing, top-of-book fills ([PAPER-ABOUT], [PAPER-SETUP]).
- **V13-14** Flex Web Service: a token, queries for trades, cash, positions and corporate actions; delivery lag ([W-FLEX]).
- **V13-15** Error handling in paper: pacing (100), connectivity (1100/1101/1102), price-cap rejects (201/202) ([T-PACEBEH], [T-SYSMSG], [T-PLACECONS]).
- **V13-16** Gateway-kill test in paper: with a bracket (LMT + GTC STP) and an OCA time-exit resting, quit the Gateway and power off the Mac for a session. Confirm the stop still triggers and the OCA still cancels at IBKR, then confirm restart reconciliation finds everything (§2.5, §2.6).

**Sprint 5 (data):**
- **V5-01** Vendor bake-off on about 50 known delisted, renamed, split and special-dividend US and Canadian names: Norgate vs Sharadar + EODHD; compare with IBKR `ADJUSTED_LAST`/`TRADES` ([T-ADJLAST], [T-TRADES]).
- **V5-02** Norgate on the iMac: VM option (Apple Silicon vs Intel), export to Parquet, licence terms on personal use and derived data ([NORGATE-FAQ]).
- **V5-03** Cross-check `exchange_calendars` XNYS/XTSE holidays and early closes for 2026–2027 against IBKR schedules ([EC-README]).
- **V5-04** conId stability across a sample of ticker changes and reverse splits.
- **V5-05** IBKR vs vendor daily close and volume differences (IBKR filters volume [T-HIST-FILTER]).
- **V5-06** DuckDB single-writer job layout; Parquet partitioning; a backup restore test ([DUCKDB-CONC], [MAN-TMUTIL]).
- **V5-07** Whether any point-in-time fundamental is needed at all; if yes, Sharadar's PIT tables ([SHARADAR-HOME]).

---

## 12. Proposed reference stack v0 (PROPOSED; each line needs a `DECISIONS.md` entry in S4)

| Layer | Choice | Why | Main alternative | Key risk / check |
|---|---|---|---|---|
| Broker API | **TWS API via IB Gateway (Stable)**, separate paper and live instances | official, full order set, week-long sessions | Web API + CP Gateway | weekly 2FA; forced upgrades (V13-03, V13-12) |
| Session handling | IBKR native **auto-restart** + **weekly manual login** | no stored password | IBC 3.24.2 (retired) | missed login ⇒ no new entries |
| Universe for automation | **US-listed only** (D1) | IBKR Canada API ban ([T-CA]) | manual tickets for TSX names | V13-01 |
| Python client | **official `ibapi`** (version-pinned to the Gateway) behind `Broker` | supported; master §3 | `ib_async` | GPL; verbose |
| Order model | bracket (LMT DAY/GTD + GTC STP), OCA for time exits, daily stop ratchet by modify | protection rests at IBKR | native TRAIL | partial fills (V13-05) |
| Idempotence | `orderRef = vel-<intent>-<leg>`, write-ahead log, pre-submit broker search | IBKR does not dedupe | — | V13-04 |
| Reconciliation | TWS API (positions, open/completed orders, today's executions) + **Flex Web Service** (multi-day) | two independent sources | API only | V13-14 |
| Decision data | vendor EOD bars after close; IBKR NBBO check at order time | daily cadence; survivorship-free | IBKR history | V5-01, V13-09 |
| Research data | **Norgate US + CA Platinum** (or Sharadar + EODHD) | US + CA with delisted names | free/biased sources | Windows-only NDU (V5-02) |
| Calendars | `exchange_calendars` (XNYS, XTSE) + IBKR schedule cross-check | maintained; covers both | `pandas_market_calendars` | V5-03 |
| Identity | conId + primaryExchange + currency; vendor id; ticker validity intervals | master §63 | ticker strings | V5-04 |
| Storage | Parquet + DuckDB (research) · SQLite WAL / DurableJsonStore (state) | simple, single host | Postgres/Timescale | single writer ([DUCKDB-CONC]) |
| Supervision | launchd LaunchAgents (+ `resources` process supervisor) | native; runs missed jobs on wake | cron | GUI session needed for the Gateway |
| Secrets | macOS Keychain (`keyring` / `security`) | no files | env vars | — |
| Time | `timed` + broker-time skew check | §45 freshness | — | — |
| Backtester | home-built daily event engine with known-answer tests; NautilusTrader spike | narrow needs, auditable | NautilusTrader / LEAN | fill optimism ⇒ parity check |
| Exploration | pandas / vectorbt (Commons Clause noted) | speed | — | never used as fill evidence |
| Python | **3.12** (INFERRED: satisfies `ibapi` ≥ 3.11, NautilusTrader ≥ 3.12, pyarrow ≥ 3.11) ([T-REQ], [PYPI]) | | 3.13 | pin per release |

---

## 13. Sources (accessed 2026-10-10 unless stated; page dates in brackets where shown)

**IBKR, TWS API documentation** (base `https://www.interactivebrokers.com/docs/tws-api/`)
- [API-HOME] IBKR API home / index: https://www.interactivebrokers.com/docs/llms.txt
- [T-LIMITS] TWS API Limitations (paper note; Canadian section; Protobuf): https://www.interactivebrokers.com/docs/tws-api/doc/notes-limitations/tws-api-limitations
- [T-CA] Canadian Residents Restricted From Programmatically Trading Canadian Products (TWS API): https://www.interactivebrokers.com/docs/tws-api/doc/notes-limitations/limitations/canadian-residents-restricted-from-programmatically-trading-canadian-products
- [T-REQ] Requirements: https://www.interactivebrokers.com/docs/tws-api/doc/notes-limitations/requirements
- [T-2FA] Supported 2FA: https://www.interactivebrokers.com/docs/tws-api/doc/notes-limitations/supported-two-factor-authentication-2-fa
- [T-INSTALL] Installation: https://www.interactivebrokers.com/docs/tws-api/doc/quick-start/installation
- [T-DL] TWS API Download: https://www.interactivebrokers.com/docs/tws-api/doc/download-the-tws-api/introduction
- [T-DLPAGE] API Software download page (Stable 1050.02 [2026-09-09], Latest 1051.01 [2026-09-29]): https://download2.interactivebrokers.com/installers/tws-api/index.html
- [T-CHANGELOG] TWS API changelog (GPL from 10.49; min version 10.30 from 2025-03-20; 10.33/10.34 changes; pacing): https://www.interactivebrokers.com/docs/tws-api/changelog
- [T-REAUTH] Daily & Weekly Reauthentication: https://www.interactivebrokers.com/docs/tws-api/doc/tws-settings/daily-weekly-reauthentication
- [T-GW] The IB Gateway: https://www.interactivebrokers.com/docs/tws-api/doc/architecture/the-trader-workstation/the-ib-gateway
- [T-CONN] Connectivity (32 clients): https://www.interactivebrokers.com/docs/tws-api/doc/connectivity/introduction
- [T-ESTAB] Establishing an API connection: https://www.interactivebrokers.com/docs/tws-api/doc/connectivity/establishing-an-api-connection
- [T-BROKEN] Broken API socket connection: https://www.interactivebrokers.com/docs/tws-api/doc/connectivity/broken-api-socket-connection
- [T-MULTI] Logging into multiple applications: https://www.interactivebrokers.com/docs/tws-api/doc/connectivity/logging-into-multiple-applications
- [T-SYSMSG] System message codes: https://www.interactivebrokers.com/docs/tws-api/doc/error-handling/system-message-codes
- [T-PACING] Pacing limitations: https://www.interactivebrokers.com/docs/tws-api/doc/pacing-limitations/introduction
- [T-PACEBEH] Pacing behavior: https://www.interactivebrokers.com/docs/tws-api/doc/pacing-limitations/pacing-behavior
- [T-OID] OrderId: https://www.interactivebrokers.com/docs/tws-api/doc/quick-start/order-id
- [T-OIDRESET] Reset order ID sequence: https://www.interactivebrokers.com/docs/tws-api/doc/next-valid-id/reset-order-id-sequence
- [T-PLACE] Place order: https://www.interactivebrokers.com/docs/tws-api/doc/orders/place-order/introduction
- [T-MODIFY] Modifying orders: https://www.interactivebrokers.com/docs/tws-api/doc/orders/modifying-orders
- [T-ACTIVE] Requesting currently active orders: https://www.interactivebrokers.com/docs/tws-api/doc/order-management/requesting-currently-active-orders/introduction
- [T-ALLOPEN] reqAllOpenOrders: https://www.interactivebrokers.com/docs/tws-api/doc/order-management/requesting-currently-active-orders/all-submitted-orders
- [T-MASTER] ClientId 0 and the master client ID: https://www.interactivebrokers.com/docs/tws-api/doc/order-management/client-id-0-and-the-master-client-id
- [T-COMPLETED] Retrieving completed orders: https://www.interactivebrokers.com/docs/tws-api/doc/order-management/retrieving-completed-orders/introduction
- [T-STATUS] Order status messages: https://www.interactivebrokers.com/docs/tws-api/doc/order-management/order-status/understanding-order-status-message
- [T-EXECREQ] Request execution details: https://www.interactivebrokers.com/docs/tws-api/doc/order-management/execution-details/request-execution-details
- [T-EXECOBJ] The Execution object: https://www.interactivebrokers.com/docs/tws-api/doc/order-management/execution-details/the-execution-object
- [T-COMM] Commission and fees report: https://www.interactivebrokers.com/docs/tws-api/doc/order-management/commission-and-fees-report
- [T-ORDERREF] Order class reference: https://www.interactivebrokers.com/docs/tws-api/ref/order
- [T-OBJ] The Order and Contract objects: https://www.interactivebrokers.com/docs/tws-api/doc/orders/the-order-and-contract-objects
- [T-CONTRACT] The Contract object: https://www.interactivebrokers.com/docs/tws-api/doc/contracts-financial-instruments/the-contract-object
- [T-TRIGGER] Trigger methods: https://www.interactivebrokers.com/docs/tws-api/doc/orders/trigger-methods
- [T-PLACECONS] Order placement considerations: https://www.interactivebrokers.com/docs/tws-api/doc/orders/place-order/order-placement-considerations
- [T-RESUB] Intelligent order resubmission: https://www.interactivebrokers.com/docs/tws-api/doc/tws-settings/intelligent-order-resubmission
- [T-OVERNIGHT] Trading the overnight session: https://www.interactivebrokers.com/docs/tws-api/doc/orders/place-order/trading-the-overnight-session
- [T-HIST-INTRO] Historical data intro: https://www.interactivebrokers.com/docs/tws-api/doc/market-data-historical/introduction
- [T-HIST-UNAVAIL] Unavailable historical data: https://www.interactivebrokers.com/docs/tws-api/doc/market-data-historical/historical-data-limitations/unavailable-historical-data
- [T-HIST-PACING] Historical pacing violations: https://www.interactivebrokers.com/docs/tws-api/doc/market-data-historical/historical-data-limitations/pacing-violations-for-small-bars-30-secs-or-less
- [T-HIST-FILTER] Historical data filtering: https://www.interactivebrokers.com/docs/tws-api/doc/market-data-historical/historical-data-limitations/historical-data-filtering
- [T-ADJLAST] ADJUSTED_LAST: https://www.interactivebrokers.com/docs/tws-api/doc/market-data-historical/historical-bar-what-to-show/adjusted-last
- [T-TRADES] TRADES: https://www.interactivebrokers.com/docs/tws-api/doc/market-data-historical/historical-bar-what-to-show/trades
- [T-MAXDUR] Max duration per bar size: https://www.interactivebrokers.com/docs/tws-api/doc/market-data-historical/historical-bars/max-duration-per-bar-size
- [T-DELAYED] Delayed market data: https://www.interactivebrokers.com/docs/tws-api/doc/market-data-delayed/introduction
- [T-LIVE-LIM] Live data limitations: https://www.interactivebrokers.com/docs/tws-api/doc/market-data-live/live-data-limitations
- [T-MKTDATA] Request watchlist data (snapshot / regulatory snapshot): https://www.interactivebrokers.com/docs/tws-api/doc/market-data-live/top-of-book-l-1/request-watchlist-data
- [T-IBASYNC] ib_insync and ib_async: https://www.interactivebrokers.com/docs/tws-api/doc/third-party-api-platforms/non-standard-tws-api-languages-and-packages/ib-insync-and-ib-async

**IBKR, Web API and Flex**
- [W-CA] Canadian residents restriction (Web API): https://www.interactivebrokers.com/docs/web-api/v1/requirements-limitations/canadian-residents-restricted-from-programmatically-trading-canadian-products
- [W-CAMPUS] Campus Web API page ("retail and individual clients … Client Portal Gateway"; "OAuth2.0 (beta)"): https://www.interactivebrokers.com/campus/ibkr-api-page/web-api-trading/
- [W-AUTH] Authentication introduction: https://www.interactivebrokers.com/docs/web-api/authentication/introduction
- [W-OAUTH2] OAuth 2.0 introduction: https://www.interactivebrokers.com/docs/web-api/authentication/oauth-2/introduction
- [W-OAUTH1] OAuth 1.0a introduction: https://www.interactivebrokers.com/docs/web-api/authentication/oauth-1a/introduction
- [W-INTRO] Web API v1 introduction (IBKR Pro only): https://www.interactivebrokers.com/docs/web-api/v1/introduction
- [W-INDIV] Trading access for individuals: https://www.interactivebrokers.com/docs/web-api/trading/getting-started/trading-access-for-individuals
- [W-PACING] Pacing limitations: https://www.interactivebrokers.com/docs/web-api/trading/usage-and-availability/pacing-limitations
- [W-MAINT] Scheduled server maintenance (01:00 local `/iserver` reset): https://www.interactivebrokers.com/docs/web-api/trading/usage-and-availability/scheduled-server-maintenance ; v1 page (00:00 US/Eastern): https://www.interactivebrokers.com/docs/web-api/v1/regular-server-maintenance
- [W-TICKLE] Ping the server (`/tickle`): https://www.interactivebrokers.com/docs/web-api/v1/endpoints/session/ping-the-server
- [W-WSPING] WebSocket `tic`: https://www.interactivebrokers.com/docs/web-api/v1/ws/session/maintain-session-ping
- [W-BRACKET] Submitting bracket orders: https://www.interactivebrokers.com/docs/web-api/trading/orders/submitting-bracket-orders
- [W-CHANGELOG] Web API changelog (undated entries): https://www.interactivebrokers.com/docs/web-api/changelog
- [W-CONID] Contract IDs: https://www.interactivebrokers.com/docs/web-api/trading/instrument-discovery/contract-i-ds
- [W-SCHED] Trading Schedule (NEW): https://www.interactivebrokers.com/docs/web-api/v1/endpoints/contract/trading-schedule-new
- [W-FLEX] Flex Web Service: https://www.interactivebrokers.com/docs/web-api/flex-web-service/introduction

**IBKR, platform, orders, Canada pricing and accounts**
- [GW-DL] IB Gateway download page: https://www.interactivebrokers.com/en/trading/ibgateway-stable.php
- [GW-VER-S] Gateway Stable metadata (10.50.1f, built 2026-10-05): https://download2.interactivebrokers.com/installers/ibgateway/stable-standalone/version.json
- [GW-VER-L] Gateway Latest metadata (10.51.1b, built 2026-09-29): https://download2.interactivebrokers.com/installers/ibgateway/latest-standalone/version.json
- [G-AUTORESTART] Auto Restart Considerations [updated 2025-10-08]: https://www.ibkrguides.com/tws/usersguidebook/configuretws/auto_restart_info.htm
- [G-LOCK] Lock and Exit [2025-10-08]: https://www.ibkrguides.com/traderworkstation/lock-and-exit.htm
- [IB-ORDERS] Order Types and Algos (consolidated page: simulated orders, GTC rules, trailing, bracket, OCA, Adaptive): https://www.interactivebrokers.com/en/trading/orders/stop.php
- [IB-ACCDIST] TWS Users' Guide, Accumulate/Distribute summary: https://www.interactivebrokers.ie/cn/software/tws_new/usersguidebook/algos/the_accumulate_distribute_summary.htm
- [PAPER-ABOUT] About Paper Trading Accounts [2026-02-11]: https://www.ibkrguides.com/clientportal/aboutpapertradingaccounts.htm
- [PAPER-SETUP] Paper Trading Account [2025-10-03]: https://www.ibkrguides.com/clientportal/papertradingaccount.htm
- [CA-COMM] IBKR Canada stock commissions: https://www.interactivebrokers.ca/en/pricing/commissions-stocks.php
- [CA-FX] IBKR Canada spot-currency commissions: https://www.interactivebrokers.ca/en/pricing/commissions-spot-currencies.php
- [CA-MD] IBKR Canada market-data pricing: https://www.interactivebrokers.ca/en/pricing/market-data-pricing.php
- [CA-OPT] IBKR Canada options commissions: https://www.interactivebrokers.ca/en/pricing/commissions-options.php
- [CA-ACCT] IBKR Canada account types: https://www.interactivebrokers.ca/en/accounts/individual.php
- [CA-REG] RRSP/RRIF/TFSA/FHSA information: https://www.interactivebrokers.ca/en/accounts/rsp_tfsa_information.php?p=tfsa
- [IBKB-814] "Availability of proceeds in a 'Cash' type account" (IBKR knowledge base; read via search summary, so treat wording as UNVERIFIED): https://ibkb.interactivebrokers.com/es/node/814

**Third-party and community**
- [QC-CA] QuantConnect forum, "Canadians not allowed to use Interactive Brokers API anymore" (community; undated in the fetch): https://www.quantconnect.com/forum/discussion/7303/canadians-not-allowed-to-use-interactive-brokers-api-anymore/
- [FX-AUTO-FORUM] Mustachian Post forum on cash-account auto-conversion, April 2024 (community): https://forum.mustachianpost.com/t/interactive-brokers-changes-in-currency-conversion-for-cash-accounts-in-april-2024/12498
- [PDT-ETRADE] E*TRADE, pattern-day-trading rule change (secondary; not verified at FINRA): https://us.etrade.com/knowledge/library/margin/pattern-day-trading-rule-change
- [IBC] IBC README (retired 2026-09-01; archived): https://github.com/IbcAlpha/IBC
- [IBC-REL] IBC 3.24.2 release [2026-08-21]: https://github.com/IbcAlpha/IBC/releases/tag/3.24.2
- [IBEAM] IBeam README: https://github.com/Voyz/ibeam
- [NT-IB] NautilusTrader Interactive Brokers integration (develop branch): https://github.com/nautechsystems/nautilus_trader/blob/develop/docs/integrations/interactive_brokers.md
- [NT-GH] https://github.com/nautechsystems/nautilus_trader · [LEAN-GH] https://github.com/QuantConnect/Lean · [BT-GH] https://github.com/mementum/backtrader · [BTPY-GH] https://github.com/kernc/backtesting.py · [IBASYNC-GH] https://github.com/ib-api-reloaded/ib_async · [IBINSYNC-GH] https://github.com/erdewit/ib_insync
- [VBT-LIC] vectorbt licence (Apache 2.0 + Commons Clause): https://github.com/polakowo/vectorbt/blob/master/LICENSE.md
- [LEAN-IB] LEAN CLI, Interactive Brokers: https://www.quantconnect.com/docs/v2/lean-cli/live-trading/brokerages/interactive-brokers
- [EC-README] exchange_calendars: https://github.com/gerrymanoim/exchange_calendars · [PMC-README] pandas_market_calendars: https://github.com/rsheftel/pandas_market_calendars
- [PYPI] PyPI JSON pages, one per package, at `https://pypi.org/pypi/<name>/json`, for ib_async, ib_insync, ibapi, nautilus_trader, lean, exchange_calendars, pandas_market_calendars, zipline-reloaded, backtrader, vectorbt, duckdb, pyarrow, keyring
- [NORGATE-PKG] https://norgatedata.com/stockmarketpackages.php · [NORGATE-CONTENT] https://norgatedata.com/data-content-tables.php · [NORGATE-FAQ] https://norgatedata.com/ndu-faq.php
- [SHARADAR-HOME] https://sharadar.com/ · [SHARADAR-PRICING] https://www.sharadar.com/pricing
- [MASSIVE] https://massive.com/pricing (polygon.io/pricing redirects here)
- [EODHD-PRICING] https://eodhd.com/pricing · [EODHD-EXCH] https://eodhd.com/financial-apis/list-supported-exchanges
- [TIINGO] https://www.tiingo.com/about/pricing (prices not readable)
- [DATABENTO-PRICE] "Updates to subscription pricing" [2026-05-29; effective 2026-06-22]: https://databento.com/blog/updates-to-subscription-pricing
- [ALPACA-DATA] https://alpaca.markets/data
- [DUCKDB-CONC] https://duckdb.org/docs/current/connect/concurrency · [SQLITE-WAL] https://www.sqlite.org/wal.html
- [TSDB-LIC] https://github.com/timescale/timescaledb/blob/main/LICENSE · [RESTIC] https://github.com/restic/restic/releases (0.19.1, 2026-07-05)
- [KEYRING] https://pypi.org/project/keyring/
- [MAN-LAUNCHD] `man launchd.plist` · [MAN-PMSET] `man pmset` · [MAN-TIMED] `man timed` · [MAN-SECURITY] `man security` · [MAN-NEWSYSLOG] `man newsyslog.conf` · [MAN-TMUTIL] `man tmutil` (all read locally on macOS 27.0.1; the links use the macOS `x-man-page://` scheme and open in Terminal)

[API-HOME]: https://www.interactivebrokers.com/docs/llms.txt
[T-LIMITS]: https://www.interactivebrokers.com/docs/tws-api/doc/notes-limitations/tws-api-limitations
[T-CA]: https://www.interactivebrokers.com/docs/tws-api/doc/notes-limitations/limitations/canadian-residents-restricted-from-programmatically-trading-canadian-products
[T-REQ]: https://www.interactivebrokers.com/docs/tws-api/doc/notes-limitations/requirements
[T-2FA]: https://www.interactivebrokers.com/docs/tws-api/doc/notes-limitations/supported-two-factor-authentication-2-fa
[T-INSTALL]: https://www.interactivebrokers.com/docs/tws-api/doc/quick-start/installation
[T-DL]: https://www.interactivebrokers.com/docs/tws-api/doc/download-the-tws-api/introduction
[T-DLPAGE]: https://download2.interactivebrokers.com/installers/tws-api/index.html
[T-CHANGELOG]: https://www.interactivebrokers.com/docs/tws-api/changelog
[T-REAUTH]: https://www.interactivebrokers.com/docs/tws-api/doc/tws-settings/daily-weekly-reauthentication
[T-GW]: https://www.interactivebrokers.com/docs/tws-api/doc/architecture/the-trader-workstation/the-ib-gateway
[T-CONN]: https://www.interactivebrokers.com/docs/tws-api/doc/connectivity/introduction
[T-ESTAB]: https://www.interactivebrokers.com/docs/tws-api/doc/connectivity/establishing-an-api-connection
[T-BROKEN]: https://www.interactivebrokers.com/docs/tws-api/doc/connectivity/broken-api-socket-connection
[T-MULTI]: https://www.interactivebrokers.com/docs/tws-api/doc/connectivity/logging-into-multiple-applications
[T-SYSMSG]: https://www.interactivebrokers.com/docs/tws-api/doc/error-handling/system-message-codes
[T-PACING]: https://www.interactivebrokers.com/docs/tws-api/doc/pacing-limitations/introduction
[T-PACEBEH]: https://www.interactivebrokers.com/docs/tws-api/doc/pacing-limitations/pacing-behavior
[T-OID]: https://www.interactivebrokers.com/docs/tws-api/doc/quick-start/order-id
[T-OIDRESET]: https://www.interactivebrokers.com/docs/tws-api/doc/next-valid-id/reset-order-id-sequence
[T-PLACE]: https://www.interactivebrokers.com/docs/tws-api/doc/orders/place-order/introduction
[T-MODIFY]: https://www.interactivebrokers.com/docs/tws-api/doc/orders/modifying-orders
[T-ACTIVE]: https://www.interactivebrokers.com/docs/tws-api/doc/order-management/requesting-currently-active-orders/introduction
[T-ALLOPEN]: https://www.interactivebrokers.com/docs/tws-api/doc/order-management/requesting-currently-active-orders/all-submitted-orders
[T-MASTER]: https://www.interactivebrokers.com/docs/tws-api/doc/order-management/client-id-0-and-the-master-client-id
[T-COMPLETED]: https://www.interactivebrokers.com/docs/tws-api/doc/order-management/retrieving-completed-orders/introduction
[T-STATUS]: https://www.interactivebrokers.com/docs/tws-api/doc/order-management/order-status/understanding-order-status-message
[T-EXECREQ]: https://www.interactivebrokers.com/docs/tws-api/doc/order-management/execution-details/request-execution-details
[T-EXECOBJ]: https://www.interactivebrokers.com/docs/tws-api/doc/order-management/execution-details/the-execution-object
[T-COMM]: https://www.interactivebrokers.com/docs/tws-api/doc/order-management/commission-and-fees-report
[T-ORDERREF]: https://www.interactivebrokers.com/docs/tws-api/ref/order
[T-OBJ]: https://www.interactivebrokers.com/docs/tws-api/doc/orders/the-order-and-contract-objects
[T-CONTRACT]: https://www.interactivebrokers.com/docs/tws-api/doc/contracts-financial-instruments/the-contract-object
[T-TRIGGER]: https://www.interactivebrokers.com/docs/tws-api/doc/orders/trigger-methods
[T-PLACECONS]: https://www.interactivebrokers.com/docs/tws-api/doc/orders/place-order/order-placement-considerations
[T-RESUB]: https://www.interactivebrokers.com/docs/tws-api/doc/tws-settings/intelligent-order-resubmission
[T-OVERNIGHT]: https://www.interactivebrokers.com/docs/tws-api/doc/orders/place-order/trading-the-overnight-session
[T-HIST-INTRO]: https://www.interactivebrokers.com/docs/tws-api/doc/market-data-historical/introduction
[T-HIST-UNAVAIL]: https://www.interactivebrokers.com/docs/tws-api/doc/market-data-historical/historical-data-limitations/unavailable-historical-data
[T-HIST-PACING]: https://www.interactivebrokers.com/docs/tws-api/doc/market-data-historical/historical-data-limitations/pacing-violations-for-small-bars-30-secs-or-less
[T-HIST-FILTER]: https://www.interactivebrokers.com/docs/tws-api/doc/market-data-historical/historical-data-limitations/historical-data-filtering
[T-ADJLAST]: https://www.interactivebrokers.com/docs/tws-api/doc/market-data-historical/historical-bar-what-to-show/adjusted-last
[T-TRADES]: https://www.interactivebrokers.com/docs/tws-api/doc/market-data-historical/historical-bar-what-to-show/trades
[T-MAXDUR]: https://www.interactivebrokers.com/docs/tws-api/doc/market-data-historical/historical-bars/max-duration-per-bar-size
[T-DELAYED]: https://www.interactivebrokers.com/docs/tws-api/doc/market-data-delayed/introduction
[T-LIVE-LIM]: https://www.interactivebrokers.com/docs/tws-api/doc/market-data-live/live-data-limitations
[T-MKTDATA]: https://www.interactivebrokers.com/docs/tws-api/doc/market-data-live/top-of-book-l-1/request-watchlist-data
[T-IBASYNC]: https://www.interactivebrokers.com/docs/tws-api/doc/third-party-api-platforms/non-standard-tws-api-languages-and-packages/ib-insync-and-ib-async
[W-CA]: https://www.interactivebrokers.com/docs/web-api/v1/requirements-limitations/canadian-residents-restricted-from-programmatically-trading-canadian-products
[W-CAMPUS]: https://www.interactivebrokers.com/campus/ibkr-api-page/web-api-trading/
[W-AUTH]: https://www.interactivebrokers.com/docs/web-api/authentication/introduction
[W-OAUTH2]: https://www.interactivebrokers.com/docs/web-api/authentication/oauth-2/introduction
[W-OAUTH1]: https://www.interactivebrokers.com/docs/web-api/authentication/oauth-1a/introduction
[W-INTRO]: https://www.interactivebrokers.com/docs/web-api/v1/introduction
[W-INDIV]: https://www.interactivebrokers.com/docs/web-api/trading/getting-started/trading-access-for-individuals
[W-PACING]: https://www.interactivebrokers.com/docs/web-api/trading/usage-and-availability/pacing-limitations
[W-MAINT]: https://www.interactivebrokers.com/docs/web-api/trading/usage-and-availability/scheduled-server-maintenance
[W-TICKLE]: https://www.interactivebrokers.com/docs/web-api/v1/endpoints/session/ping-the-server
[W-WSPING]: https://www.interactivebrokers.com/docs/web-api/v1/ws/session/maintain-session-ping
[W-BRACKET]: https://www.interactivebrokers.com/docs/web-api/trading/orders/submitting-bracket-orders
[W-CHANGELOG]: https://www.interactivebrokers.com/docs/web-api/changelog
[W-CONID]: https://www.interactivebrokers.com/docs/web-api/trading/instrument-discovery/contract-i-ds
[W-FLEX]: https://www.interactivebrokers.com/docs/web-api/flex-web-service/introduction
[GW-DL]: https://www.interactivebrokers.com/en/trading/ibgateway-stable.php
[GW-VER-S]: https://download2.interactivebrokers.com/installers/ibgateway/stable-standalone/version.json
[GW-VER-L]: https://download2.interactivebrokers.com/installers/ibgateway/latest-standalone/version.json
[G-AUTORESTART]: https://www.ibkrguides.com/tws/usersguidebook/configuretws/auto_restart_info.htm
[G-LOCK]: https://www.ibkrguides.com/traderworkstation/lock-and-exit.htm
[IB-ORDERS]: https://www.interactivebrokers.com/en/trading/orders/stop.php
[IB-ACCDIST]: https://www.interactivebrokers.ie/cn/software/tws_new/usersguidebook/algos/the_accumulate_distribute_summary.htm
[PAPER-ABOUT]: https://www.ibkrguides.com/clientportal/aboutpapertradingaccounts.htm
[PAPER-SETUP]: https://www.ibkrguides.com/clientportal/papertradingaccount.htm
[CA-COMM]: https://www.interactivebrokers.ca/en/pricing/commissions-stocks.php
[CA-FX]: https://www.interactivebrokers.ca/en/pricing/commissions-spot-currencies.php
[CA-MD]: https://www.interactivebrokers.ca/en/pricing/market-data-pricing.php
[CA-OPT]: https://www.interactivebrokers.ca/en/pricing/commissions-options.php
[CA-ACCT]: https://www.interactivebrokers.ca/en/accounts/individual.php
[CA-REG]: https://www.interactivebrokers.ca/en/accounts/rsp_tfsa_information.php?p=tfsa
[IBKB-814]: https://ibkb.interactivebrokers.com/es/node/814
[QC-CA]: https://www.quantconnect.com/forum/discussion/7303/canadians-not-allowed-to-use-interactive-brokers-api-anymore/
[FX-AUTO-FORUM]: https://forum.mustachianpost.com/t/interactive-brokers-changes-in-currency-conversion-for-cash-accounts-in-april-2024/12498
[PDT-ETRADE]: https://us.etrade.com/knowledge/library/margin/pattern-day-trading-rule-change
[IBC]: https://github.com/IbcAlpha/IBC
[IBC-REL]: https://github.com/IbcAlpha/IBC/releases/tag/3.24.2
[IBEAM]: https://github.com/Voyz/ibeam
[NT-IB]: https://github.com/nautechsystems/nautilus_trader/blob/develop/docs/integrations/interactive_brokers.md
[NT-GH]: https://github.com/nautechsystems/nautilus_trader
[LEAN-GH]: https://github.com/QuantConnect/Lean
[BT-GH]: https://github.com/mementum/backtrader
[BTPY-GH]: https://github.com/kernc/backtesting.py
[IBASYNC-GH]: https://github.com/ib-api-reloaded/ib_async
[IBINSYNC-GH]: https://github.com/erdewit/ib_insync
[VBT-LIC]: https://github.com/polakowo/vectorbt/blob/master/LICENSE.md
[LEAN-IB]: https://www.quantconnect.com/docs/v2/lean-cli/live-trading/brokerages/interactive-brokers
[EC-README]: https://github.com/gerrymanoim/exchange_calendars
[PMC-README]: https://github.com/rsheftel/pandas_market_calendars
[PYPI]: https://pypi.org/
[W-SCHED]: https://www.interactivebrokers.com/docs/web-api/v1/endpoints/contract/trading-schedule-new
[NORGATE-PKG]: https://norgatedata.com/stockmarketpackages.php
[NORGATE-CONTENT]: https://norgatedata.com/data-content-tables.php
[NORGATE-FAQ]: https://norgatedata.com/ndu-faq.php
[SHARADAR-HOME]: https://sharadar.com/
[SHARADAR-PRICING]: https://www.sharadar.com/pricing
[MASSIVE]: https://massive.com/pricing
[EODHD-PRICING]: https://eodhd.com/pricing
[EODHD-EXCH]: https://eodhd.com/financial-apis/list-supported-exchanges
[TIINGO]: https://www.tiingo.com/about/pricing
[DATABENTO-PRICE]: https://databento.com/blog/updates-to-subscription-pricing
[ALPACA-DATA]: https://alpaca.markets/data
[DUCKDB-CONC]: https://duckdb.org/docs/current/connect/concurrency
[SQLITE-WAL]: https://www.sqlite.org/wal.html
[TSDB-LIC]: https://github.com/timescale/timescaledb/blob/main/LICENSE
[RESTIC]: https://github.com/restic/restic/releases
[KEYRING]: https://pypi.org/project/keyring/
[MAN-LAUNCHD]: x-man-page://5/launchd.plist
[MAN-PMSET]: x-man-page://1/pmset
[MAN-TIMED]: x-man-page://8/timed
[MAN-SECURITY]: x-man-page://1/security
[MAN-NEWSYSLOG]: x-man-page://5/newsyslog.conf
[MAN-TMUTIL]: x-man-page://8/tmutil
