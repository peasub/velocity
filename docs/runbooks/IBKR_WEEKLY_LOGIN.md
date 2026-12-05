# Runbook: weekly IB Gateway login (S13-P01, ADR-017)

**For:** the operator. **Time:** about 2 minutes a week, plus a login after any iMac restart.
**Status:** PROPOSED with ADR-017. Exact timings are checked on the real account in S13 (V13-03).

Velocity talks to IBKR through **IB Gateway** on the iMac (TWS API). IBKR ends the Gateway's login about once a week, and for the **live** Gateway only you can log back in, because it needs your phone (2FA). Nothing automates that step, and Velocity never stores your live IBKR password.

**The paper Gateway is different** (ADR-017's change of 2026-12-05): paper has no 2FA, and at the operator's request it logs itself in with IBC and the paper login kept in the iMac's Keychain. See `docs/runbooks/IMAC_PAPER_GATEWAY.md`; the steps below apply to the live Gateway, and to paper only if that auto-login is removed.

## 1. One-time setup (per Gateway: paper first, live later)

1. Install **IB Gateway – Stable** on the iMac. Log in with **Velocity's own username** (D4), so your phone or web logins never knock the bot off.
2. **Configure → Settings → Lock and Exit:**
   - **Never lock IB Gateway**;
   - **Auto restart: ON.** Pick a restart time outside US market hours, for example 23:45 ET (20:45 Pacific).
3. **Configure → Settings → API → Settings:**
   - **Allow connections from localhost only: ON** (trusted IP `127.0.0.1` only);
   - **paper Gateway:** port **4002**; the paper account may take orders (EX-5);
   - **live Gateway:** port **4001**, and **Read-Only API: ON**. It stays on until the gates pass and you approve the test-dollar stage in writing (AGENTS.md). You gave that approval in advance on 2026-10-12, so you turn the switch off once the readiness report says the gates have passed (`docs/DECISIONS.md` ADR-012). Turning it off is your action, never Velocity's.
4. **iMac:** never sleep; no automatic macOS update restarts (patch on a weekend, then log in again). Sleep and update restarts break auto-restart.
5. **2FA:** IBKR Mobile (IB Key) on your phone. The paper Security Code Card does not work for API logins.

## 2. Every week

| When (Pacific) | Who | What |
|---|---|---|
| Sunday 17:00 | Velocity | Telegram reminder: "IBKR weekly login due" (D19; built in S13-P05, `velocity/reporting/login.py`). A Velocity started later that evening still sends it, up to 05:00 Monday |
| Sunday evening | **You** | On the iMac, open IB Gateway, log in with the Velocity username, approve on your phone. About 2 minutes |
| Right after | Velocity | Connects, checks the account matches its mode (built in S13-P05), reconciles (not built yet: S14-P07), then sends "Gateway OK" on Telegram (not built yet: S18-P06) |
| Monday to Saturday | IB Gateway | Restarts itself each night at the set time. No login needed |

IBKR's pages disagree on when the weekly login falls due (Saturday night, Sunday 01:00 ET or Monday). Until S13 observes it, log in on Sunday evening and treat any Telegram "Gateway down" as the real signal.

**Also log in after:** an iMac restart or power cut, a Gateway update, or a "Gateway down" message.

## 3. What Velocity does when the Gateway is down or logged out

- **No new entries and no other sends.** Velocity fails closed: no buy is sent while the Gateway is down, unauthenticated, or reconciliation is not clean.
- **Your stops still protect you.** Every open position has a GTC stop resting **at IBKR**, not on the iMac (RK-4). It keeps working while the Gateway or the iMac is off. A stop cannot protect against an overnight price gap.
- **Telegram alert**, urgent: "IB Gateway is down or logged out since …" after 10 minutes without a working link, once per outage, so the Gateway's nightly restart passes without a message (D19; built in S13-P05). If IBKR's own link drops while the Gateway stays up (code 1100), the alert says so. If the alert itself fails, the dashboard shows it as a health problem (S18).
- **No sends right after the login either:** Velocity first reads IBKR's open orders again (all of them, yours included); only then can it send.
- **When you log back in,** Velocity:
  1. checks the connected account matches its mode (paper `DU…` account on port 4002 in PAPER; the allow-listed live account on port 4001 in LIVE); a Gateway on the wrong port, or logged into the wrong kind of account, stops Velocity instead (built in S13-P05);
  2. reconciles positions, orders and fills with IBKR (IBKR is the truth for holdings);
  3. cancels any entry orders left working (CANCEL_PENDING_ENTRIES), checks every position still has its stop, and re-places a missing stop with an alert;
  4. only then allows new entries again.
- If a whole trading day is missed, the daily stop raise is skipped; the older, lower stop stays in place.

## 4. Never

- Never type the IBKR password, username or account number into a chat, a file or Telegram.
- Never turn off Read-Only API on the live Gateway without your own written approval for the test-dollar stage.
- Never let the API accept connections from other computers.
- Never place your own trades with the Velocity username. Use your normal login; Velocity flags hand trades as a mismatch and stops entries until you confirm.

## 5. Where this comes from

- Research 10 §§2.4–2.5 (IBKR's IB Gateway, auto-restart, re-authentication and order-type pages, read 2026-10-10).
- Decisions D3 (weekly login), D4 (paper first, own username), D19 (Telegram); ADR-016, ADR-017; `docs/ARCHITECTURE.md` §§2.1, 3.2, 5.
- Setup steps: `docs/setup/IBKR_CONNECTION.md`.
