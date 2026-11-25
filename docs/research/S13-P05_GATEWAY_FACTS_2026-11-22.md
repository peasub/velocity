# S13-P05: the IBKR facts the Gateway connection uses (2026-11-22)

**For:** Sage's task on S13-P05 ("check the IBKR facts used: the 1100/1101/1102 codes, the delayed-data type, the weekly logout window, against IBKR's pages, each with its evidence label").
**Written by:** Kai, in the build session. **Not yet Sage's check:** IBKR's pages could not be re-read today. This session's network proxy refused `www.interactivebrokers.com` and `www.ibkrguides.com` (HTTP 403 on CONNECT, 2026-11-22), as it did for ADR-017 on 2026-10-12. So every IBKR fact below is either research 10's record of IBKR's page (read 2026-10-10, `docs/research/V1_RESEARCH_2026-10-04/10_IBKR_AND_INFRASTRUCTURE_RESEARCH.md`) or ib_async's own source. ib_async 2.1.0 was read from the hash-pinned wheel (`requirements/ibkr.txt`, installed with `--require-hashes`).

**Labels:**
- **PROVEN (ib_async)**: read in ib_async 2.1.0's source today. That proves the client's behaviour, not IBKR's.
- **PROVEN (research 10)**: IBKR's page, as research 10 quoted or summarised it on 2026-10-10. Not re-read since.
- **INFERRED**: reasoned from the above.
- **UNVERIFIED**: no source today. Each one names the S17 paper check that settles it.

## 1. The link codes (ARCHITECTURE §5.1 rule 5; `velocity/broker/link.py`)

| Fact | Label | Source | What the code does |
|---|---|---|---|
| IBKR's 1100, 1101 and 1102 tell a client whether the link to IBKR is lost, and whether subscriptions survived its return | PROVEN (research 10) | [T-SYSMSG], [T-BROKEN], research 10 §2.3 row 3 | the three codes move the link state; no other code does |
| 1100 = the Gateway lost its link to IBKR; 1101 = restored, data lost; 1102 = restored, data kept | INFERRED | research 10 summarises the three codes but does not quote each meaning. ARCHITECTURE §5.1 rule 5 records this reading. ib_async's source agrees for two of them: 1102 is "Connectivity between IB and Trader Workstation has been restored" (`IB._onError`, which then re-requests the account summary), and its `IBC` watchdog restarts the Gateway on 1100 (`ibcontroller.py`) | 1100 → `LINK_LOST`, 1101 → `RESTART_NEEDED`, 1102 → `AWAITING_READ` |
| IBKR sends the three codes with reqId −1; ib_async logs them as errors (not warnings) and emits `errorEvent(reqId, errorCode, errorString, contract)` | PROVEN (ib_async) | `wrapper.error`: warnings are a fixed list plus 2100–2199 | the connection listens to `errorEvent` |
| While the link is lost, the Gateway queues an order it receives, resubmits it when the link returns, and deletes it if TWS (or the Gateway) closes meanwhile | PROVEN (research 10) | [T-RESUB], research 10 §2.5 table ("queued locally", "deleted") | no send outside `CONNECTED`; the fake broker models the queue (`FakeWriter` outcome `queued`) |
| Codes 2100–2199 (data-farm notices such as 2104 and 2106) are warnings to ib_async | PROVEN (ib_async) | `wrapper.error` | they never move the link |
| What 2110 ("connectivity between TWS and server is broken", from memory) and 1300 mean, and whether they come during a weekly logout | UNVERIFIED | none today | not used; S17-P07 (V13-15) records which codes paper sends |

## 2. Free delayed data (D5, D6; `IbkrReader.delayed_price`, `DelayedPrice`)

| Fact | Label | Source | What the code does |
|---|---|---|---|
| Delayed data is free; `reqMarketDataType` sets 1 live, 2 frozen, 3 delayed, 4 delayed-frozen, and IBKR's `marketDataType` callback reports which came | PROVEN (research 10) and PROVEN (ib_async) | [T-DELAYED]; ib_async's `reqMarketDataType` docstring and `wrapper.marketDataType` | the reader asks for 3 before every snapshot; `ReadOnlyIB` cannot ask for any other type |
| Apart from delayed watchlist data, API market data needs a paid subscription | PROVEN (research 10) | [T-LIVE-LIM] | Velocity never asks for live data (D5, D6) |
| The delay is 15 to 20 minutes | PROVEN (research 10) for IBKR's statement; UNVERIFIED for Velocity's paper account | [T-DELAYED] | rule P's freshness uses that delay (ARCHITECTURE §5.2, N5); S17 paper measures it (V13-09) |
| A regulatory snapshot costs money (USD 0.01 a request) | PROVEN (research 10) and ib_async's docstring ("may incur a fee") | [T-MKTDATA], `IB.reqMktData` | `ReadOnlyIB.reqTickers` always sends `regulatorySnapshot=False` |
| ib_async writes the delayed last trade (tick 68) into the same `Ticker.last` as the live one (tick 4), and its time (tick 88) into `delayedLastTimestamp`, UTC-aware by default | PROVEN (ib_async) | `wrapper.priceSizeTick`, `TIMESTAMP_TICK_MAP`, `IBDefaults.timezone` | the price is labelled delayed whatever came; its trade time is tick 88's only, never a live tick 45's (Juno's S13-P05 review, P2-1, 2026-11-25) |
| ib_async shows `marketDataType` 1 when IBKR sent no report; an unset price is NaN, IBKR's empty price −1 | PROVEN (ib_async) | `Ticker` defaults, `IBDefaults.emptyPrice` | the reported type is evidence only; NaN, −1 and 0 are "no price" |
| ib_async keeps one `Ticker` per conId for the whole session and a snapshot updates only the fields IBKR sends; it stamps `Ticker.time` only on a ticker that received a tick, and clears its tickers only at a disconnect | PROVEN (ib_async; Juno's S13-P05 review, P2-1, 2026-11-25) | `wrapper.startTicker`, `Contract.__hash__`, `wrapper.tcpDataProcessed`, `wrapper.reset` | the reader clears the fields it reads before each snapshot (`SNAPSHOT_FIELDS`), and a ticker not stamped during the request is no price |
| IBKR answers a delayed **snapshot** for every US stock, with both tick 68 and tick 88 | UNVERIFIED | none today | a price with no trade time has no age, so rule P treats it as no fresh reference, and a trade time with no price is no price (fail closed); V13-09 checks it |
| A paper Gateway that shares a live username's data gets no market data while that username is logged into Client Portal | PROVEN (research 10) | [T-MULTI] | none in code; one more reason for Velocity's own username (S13-P13) |

## 3. The weekly login (D3; `velocity/reporting/login.py`)

| Fact | Label | Source | What the code does |
|---|---|---|---|
| The Gateway needs a manual 2FA login once a week; with auto-restart it runs for the rest of the week | PROVEN (research 10) | [T-GW], [G-AUTORESTART], [T-REAUTH] (ADR-017 evidence 7) | — |
| When the weekly logout falls: IBKR's pages say Saturday night, Sunday 01:00 ET, or Monday | UNVERIFIED | research 10 §2.4 rule 3 | the reminder is at the runbook's time (Sunday 17:00 Pacific); a logout before it is caught by the down alert; V13-03 (S17-P07) observes the real time |
| A logged-out or stopped Gateway shows the API as a closed port (connect refused), and the socket of a running session ends at the logout | INFERRED | none | both read `DOWN`; the alert text names both causes |
| How long the nightly auto-restart takes | UNVERIFIED | none | the down alert waits 10 minutes (`DOWN_ALERT_AFTER`); S17-P07 measures it |

## 4. ib_async behaviour the connection relies on (PROVEN (ib_async), 2.1.0)

- `IB.connect(host, port, clientId, timeout, readonly, account, raiseSyncErrors, fetchFields)`. `readonly=True` only skips the startup download of this client's open and completed orders (`connectAsync`). So it is passed in every mode and guards nothing; sends wait for the fresh read of every client's open orders instead.
- `raiseSyncErrors=True` turns a timed-out first sync into `ConnectionError`. A failed connect calls `disconnect()` and re-raises.
- `IB.RequestTimeout` defaults to 0, which waits for ever. The connection sets 30 s. `IB.RaiseRequestErrors` defaults to False (a failed request returns empty); the connection sets True.
- `disconnectedEvent` fires when a ready socket ends (`Client.apiEnd`) and on `IB.disconnect()` while connected. `IB.isConnected()` is `Client.isReady()`.
- `Client.reset()` leaves `host`, `port` and `clientId` unchanged; `connectAsync` sets them anew. This corrects the wording of Juno's S13-P04 review R2-7 ("clears host, port and clientId"). `ibkr.py`'s own text was already right. Either way, the connection reads the link down when the client is not connected, or is on another host, port or client id.

## 5. What S17 must check (each on the paper account)

V13-03 (the logout time, and the codes and socket events at a logout); V13-09 (delayed snapshots: the type reported, tick 88, the real delay); V13-15 (1100, 1101 and 1102 in paper, with an order queued during an 1100); the nightly restart's length; and, once IBKR's pages can be read, Sage re-reads [T-SYSMSG], [T-RESUB] and [T-DELAYED] and replaces the research 10 labels here.
