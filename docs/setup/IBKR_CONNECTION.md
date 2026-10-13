# Connect your IBKR account to Velocity (read-only first)

**For:** the operator. **Time:** about 30 minutes, plus IBKR's approval time for new permissions or a new user.

This only connects Velocity so it can **read** your account: balances, positions and prices. It cannot place orders. The **Read-Only API** switch in step 5 blocks every order at IBKR's end. Orders are turned on later (`docs/DECISIONS.md` ADR-012): only after paper trading runs smoothly (Gate I), the backtest, edge, research-contract, risk and reconciliation checks pass (Gates C, D, E, F and G), and Juno's review of a short readiness report has no open must-fix; and only inside the test-dollar cap you set (D18).

## Before you start
- **Which account?** Use the account Velocity will trade. If you open a TFSA for it (decision D2), connect the TFSA.
- **Money:** nothing needs to be deposited to connect. Fund the account only when the test-dollar stage starts.

## Steps

1. **Turn on US stock trading.** In Client Portal (interactivebrokers.ca → Log In), go to **Settings → Account Settings → Trading Permissions**. Make sure **Stocks – United States** is enabled; request it if not. Velocity trades US-listed stocks only (D1).
2. **Create a second username for Velocity (recommended, free).** Go to **Settings → Users & Access Rights** and add a user, for example `velocity-bot`.
   - IBKR allows one live login per username. Without a second username, your own logins on the phone or web would disconnect the bot.
   - Give the new user trading access to the account, then set up **IBKR Mobile 2FA** for it.
3. **Market data: subscribe to nothing.** If IBKR asks the "professional / non-professional" questionnaire, answer it truthfully (you are a non-professional). Velocity uses IBKR's free delayed prices plus free public data (D5, D6).
4. **Install IB Gateway** on the computer that will run Velocity (the iMac). Download **IB Gateway – Stable** for macOS from interactivebrokers.ca (Trading → Platforms → IB Gateway).
   - Log in with the **Velocity username**.
   - Choose **IB API** and **Live Trading**.
   - Approve the login on your phone.
5. **Set the API settings** (Configure → Settings → API → Settings):
   - **Read-Only API: ON.** This is the switch that blocks orders.
   - Socket port: **4001** (the live-account default).
   - **Allow connections from localhost only: ON.**
   - Leave the trusted IPs as `127.0.0.1` only.
   - Click OK, and leave IB Gateway running.
6. **Tell Claude** ("IB Gateway is running, read-only"). The next session runs a read-only connection test: account summary, positions, and one delayed price for a US stock. No orders are possible.

## What to expect afterwards
- **Weekly login:** IBKR ends the Gateway session about once a week, and logging back in needs your phone. Velocity will send you a reminder; the channel is decision D19.
- **Never paste** your IBKR password, username or account number into a chat or a file. Velocity never stores them; the Gateway holds the login.

## Costs (US stocks, IBKR Canada, checked 2026-10-11)
| Item | Fixed plan | Tiered plan |
|---|---|---|
| Commission per share | USD 0.005 | USD 0.0035 (first 300,000 shares a month) plus small exchange and clearing fees |
| Minimum per order | **USD 1.00** | **USD 0.35** |
| Maximum per order | 1% of trade value | 1% of trade value (IBKR's global page says 0.5%) |
| CAD → USD conversion | 0.2 bps (0.002%), minimum about USD 2–2.50 per conversion | same |
| Market data | none needed (free delayed data) | same |

- **Example:** buying USD 120 of a USD 6 stock costs USD 1.00 on Fixed (0.8%) or about USD 0.36 on Tiered (0.3%). With small test orders the minimum dominates, so Tiered is cheaper, but the operator chose **Fixed** (decision D8: "lets do fixed").
- Sources: IBKR Canada stock commissions (https://www.interactivebrokers.ca/en/index.php?f=49637); IBKR Forex Basics (https://ibkb.interactivebrokers.com/es/node/1460).

## Paper account first (operator decision D4, revised 2026-10-12)

The operator decided on 2026-10-12: "i think we get started on paper and than move to real money once everything is running smoothly".

1. **The paper account is free.** It comes with the live account, and new individual accounts get one automatically ([About paper trading accounts](https://www.ibkrguides.com/clientportal/aboutpapertradingaccounts.htm); [Requesting a paper trading account](https://www.interactivebrokers.com/campus/trading-lessons/request-paper-trading-account/)).
2. **Set its balance to $300,000** (decision D4: "lets use $300,000 on theh paper money"). Paper sizes are not limited by the $300 test rules.
   - In Client Portal: User menu → Account Settings → Paper Trading Account Reset → Other → 300000.
   - Close any paper positions first. A reset requested before 4:00 PM ET takes effect the next trading day.
   - The balance can be set up to five times the live account's value ([Paper trading account](https://www.ibkrguides.com/clientportal/papertradingaccount.htm)).
3. **In IB Gateway, choose "Paper Trading" at login.** The paper default API port is 4002; live is 4001. These defaults come from NautilusTrader's IBKR guide (research 10 §2.3); check them on the screen.
4. **Prices:** delayed prices are free and enough for a daily system (D5, D6).
5. **What paper proves, and what it doesn't:**
   - Paper fills are simulated from the top of the book, and stops are always simulated (research 10 §2.5).
   - So paper proves the plumbing: orders, stops, reconciliation, restarts and loss halts. It does not prove profit.
6. **Moving to real money later is never one switch** (ADR-002 rule 4). Several separate things must all agree, or Velocity refuses to start: the live Gateway (logged in as Live, port 4001), Velocity's LIVE mode file, the mode on the command line with its `--live` flag, the account kind IBKR reports, and the live account on the allow-list kept on the iMac. You also turn off the live Gateway's Read-Only API switch yourself (ADR-012 item 2d).
   - Before every order, Velocity checks that the connected account matches its mode.
   - It happens only after Gate I ("running smoothly") and the other gates (`AGENTS.md`).

**First paper connection (2026-10-12, PROVEN by `scripts/ibkr_check.py`):**
- The check ran read-only from the laptop to the iMac's paper Gateway: 1 paper account, 1,000,000 CAD, no positions, a delayed SPY price (market data type 3).
- That Gateway listened on 4001, so the check ran with `--port 4001`, and the account check confirmed it was the paper account.
- Done the same day (S00-P09 note, 2026-10-12): the paper Gateway now uses port 4002, so the live Gateway keeps 4001 and stays localhost only.
- The paper account's base currency is CAD. US stocks need USD, so convert part of the paper cash once, as D7 says for the real account.
