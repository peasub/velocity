# Simple paper version (S21): design for the operator's OK

**Why:** the operator, 2026-10-12, answering on D4: "yes simople versiom". Velocity's trade function should run end to end on IBKR's paper account months before the full system (S17, March 2027).

**What it proves:** the plumbing works every trading day: picks, orders, protective stops, sizes, loss halts, matching IBKR's records, and a daily report.

**What it does not prove:** profit. Paper fills are simulated (research 10 §2.5), and the rule below is a deliberate baseline, not a strategy.

All of this is PROPOSED until the operator says OK.

## The rule (a baseline the real strategy must later beat)

1. **Picks:** take the newest SI2601 weekly run's stocks, US-listed only (D1). The latest run, 2026-10-04, has 9, all on the NYSE.
2. **Choose:** after each new weekly run, take the **2 highest SF2601 scores** that Velocity does not already hold.
3. **Buy at the next market open.** This is the master prompt's control "buy at next open".
4. **Protective stop:** set at **2 × the 20-day average daily range (ATR)** below the entry price, and resting at IBKR, so it works even when Velocity is off (research 10 §2.5).
5. **Sell at the open 10 trading days later** ("hold to horizon"), unless the stop sold it first.

## Sizes and limits on paper (account: USD 300,000, the operator's choice on D4)

- **Risk per trade:** at most **0.5% of the account** (USD 1,500) between the entry and the stop. Shares = 1,500 ÷ (entry − stop).
- **Caps:** at most **10% of the account** (USD 30,000) in one position, and at most **2 positions** at a time.
- **Loss halts:** no new buys after a loss of **1% in one day** or **5% in total** (the paper version of D18's $15 a day and $50 in total). Velocity reports the halt, and the operator decides when to resume.
- **Commissions:** IBKR's Fixed pricing (D8), counted in every result.

**Found while designing, for the real $300 test (S16, D18), INFERRED from the 2026-10-04 prices:** with at most $150 per position, most SI2601 picks cost more than one share allows (LHX $236.60, ETN $436.11, PWR $676.56); only VG ($13) and SRE ($78) fit. Before S16 Velocity needs one of these:
- fractional shares, if IBKR allows them through the API for this account (UNVERIFIED; the paper version tests it);
- only picks that fit;
- a larger test budget.

That is a later operator decision.

## Daily routine

- **Gateway:** runs on the iMac on trading days, logged in to **Paper**, port 4002.
- **After the US close:** Velocity reads free daily prices, updates its records, and checks that they match IBKR (positions, orders, cash). Any mismatch stops new orders and is reported.
- **Before the next open:** Velocity sends the day's orders: buys and time-exits at the open, plus the resting stops. Every order carries an ID that is never reused, so a restart cannot send a duplicate.
- **Daily report:** one short note with positions, orders, fills, the day's P&L, mismatches and halts. It goes on a "Paper run" card on the board. Detailed records stay on the iMac and are never committed.

## Safety

- **Paper only.** Before every order Velocity checks that the account is a paper account (`DU…`) and that its mode is PAPER; anything else stops it. The live account is never touched.
- **On the paper Gateway only, the operator unticks "Read-Only API"** so that paper orders can go through. This is needed from S21-P02. The live Gateway keeps Read-Only on and stays iMac-only.
- **Code:** a small, tested Python package. Its order, risk and record-keeping code grows into the real engine ("one engine for backtest and live"); it is not a throwaway.

## Steps (sprint S21)

1. **S21-P01:** this design, with the operator's OK.
2. **S21-P02:** the paper order path: place, track and cancel orders; resting stops; never-reused IDs; tests against a fake broker; one test order placed and cancelled on paper; a fractional-share test.
3. **S21-P03:** daily prices and the rule. The same inputs always give the same orders.
4. **S21-P04:** limits, halts, the records and the daily match with IBKR.
5. **S21-P05:** the daily run on the iMac and the "Paper run" card. Then 10 trading days of running.
