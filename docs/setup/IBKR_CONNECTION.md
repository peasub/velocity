# Connect your IBKR account to Velocity (read-only first)

**For:** the operator. **Time:** about 30 minutes, plus IBKR's approval time for new permissions or a new user.

This only connects Velocity so it can **read** your account: balances, positions and prices. It cannot place orders. The **Read-Only API** switch in step 5 blocks every order at IBKR's end. Orders are turned on later, only after the edge, risk and order-matching tests pass, and only inside the test-dollar cap you set (D18).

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

- **Example:** buying USD 120 of a USD 6 stock costs USD 1.00 on Fixed (0.8%) or about USD 0.36 on Tiered (0.3%). With small test orders the minimum dominates, so **Tiered is cheaper** (decision D8).
- Sources: IBKR Canada stock commissions (https://www.interactivebrokers.ca/en/index.php?f=49637); IBKR Forex Basics (https://ibkb.interactivebrokers.com/es/node/1460).
