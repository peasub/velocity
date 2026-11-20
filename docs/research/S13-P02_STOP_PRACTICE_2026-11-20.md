# S13-P02: stop execution practice, R11 and the parked order-safety points (2026-11-20)

- **By:** Remy, senior trader (`"by": "remy"`). Reviews only: no order was placed, changed or cancelled. No IBKR connection was opened.
- **Package:** S13-P02, task 1, and the R11 part of task 2. Task 2's other items get one routing line each in (d).
- **Status:** every choice here is PROPOSED until Juno reviews it. Rowan writes the results into ARCHITECTURE §5.2 (rule P, Invariant S), ADR-018 and DATA_CONTRACTS. This note edits none of them.
- **Read:**
  - ARCHITECTURE §3.1-3.2 (l.99-146), §4.2 (l.242-262) and §5.1-5.4 (l.312-482);
  - ADR-017 rule 6 and ADR-018 (`DECISIONS.md` l.493, l.509-528);
  - Juno's S04-P09 review, rounds 1-6 (`docs/reviews/S04-P09_REVIEW_2026-10-12.md`);
  - DATA_CONTRACTS §3-5;
  - `velocity/engine/fills.py`, `velocity/engine/costs.py` and `velocity/data/corporate.py`;
  - research 10 §2.5 and research 11 §5-7;
  - my S11-P08 desk review (`docs/reviews/S11-P08_TRADER_REVIEW_2026-10-12.md`);
  - requirements §8.
- **Not checked today:**
  - the price store (`~/velocity-data`) is not in this container, so no gap or dividend count was re-run;
  - `www.cboe.com` and `www.nasdaqtrader.com` cannot be reached from this session, so the LULD and opening-auction facts below come from web search summaries only. They stay UNVERIFIED until Sage reads the primary pages from a local session (or the session's network settings allow those hosts).

## Summary

1. **(a) Cause unknown:** find the cause in IBKR's own state first. If none is found, adjust the stop **down by nothing** (the old price as it is), then apply rule P. This replaces the uncapped market ratio. An upward ratio, which only tightens, stays allowed.
2. **(b) Sold as the stop firing:** before the open, a MOO. In the session, a marketable DAY limit priced below the delayed reference. If it does not fill, the price is lowered on a schedule, a wide last call goes out before the close, and a MOO goes out the next morning. Once a stop counts as fired, it stays fired.
3. **(c) R11:** **subtract**, not "send nothing". I also adopt Juno's Park 12 (a) formula.
4. **(d):** R10, the R3/R4/R6(c) wording nits and Park 1-12 each have a line. Four Park items are closed by the choices above; the rest go to Rowan, Kai, Sage or Vera.
5. **Six new findings** (N1-N6) are routed below, one owner each, and Quinn gets four checks (Q1-Q4). Two operator-reserved points are flagged, not assumed.

## (a) The unknown-cause ratio (rule P, l.375; Juno round 2, N3)

**The question.** IBKR cancelled the GTC stop, and the data shows no corporate action. Today's text re-places the stop at `old_stop × (reference / last_close_before_ex)`. That treats the whole overnight move as mechanical, so the stop keeps its distance below the new price. Juno showed that this ratio almost never reaches the "fired" branch (round 4, R9: 0 of 100,000 cases).

**My choice (PROPOSED).** Identify the cause, or treat the move as the market's.

1. **Look for the cause in IBKR's own state first.** These checks are free and available the same morning. Each is UNVERIFIED until the S17 paper runs show it in place by the first regular-hours trade.
   - (i) **Split factor from IBKR's bars.** Re-read the previous session's bar from IBKR after the cancel. IBKR `TRADES` bars arrive split-adjusted (`corporate.py` l.6, l.23). So Velocity's stored previous close divided by IBKR's re-read close gives the split factor `f`. If `f` differs from 1 by more than rounding, rule P's split branch applies: `old_stop / f`.
   - (ii) **Split factor from the position.** `held / expected` equals a split ratio. A reverse split's cash in lieu is allowed: `held = floor(expected / k)`. The move must also point the same way: `reference / last_close` is nearer to `1/f` than to 1. If both hold, the split branch applies with that `f`. The share count still stays `UNEXPLAINED_QTY` until the data or the operator explains it (M1 is unchanged). Only the stop's price uses `f`.
   - (iii) **A known non-action cancel.** IBKR also cancels GTC orders at the end of the calendar quarter after the current one, and after 90 days without a login (research 10 l.140). Velocity can compute the first date from the stop's placement date. Whether an amend resets that date is UNVERIFIED (Sage). The second cannot happen while the weekly login runs (EX-4; INFERRED). Either cause means "cause known: no adjustment".
2. **If no cause is found, nothing is adjusted downward.** The stop's old price goes through rule P as it is:
   - the price is through it: sold as the stop firing, per (b);
   - it sits inside the margin: clamped;
   - otherwise: re-placed at the old price.

   An **upward** move with no cause may still raise the stop by the ratio. That is only a tightening, so an unidentified reverse split cannot leave a stop 80% below the price. It is optional; Rowan may drop it if step 1 (ii) is judged enough.
3. **The operator is flagged in every case.** The text already says so (l.380).

**Trade-off.**
- **What this gives up:** a sale at fair value when a mechanical drop is larger than the stop distance and step 1 does not identify it. Examples: a cash distribution over 3% or a special dividend not in the data, a spin-off, or a split that IBKR's bars and position do not show yet.
  - That sale loses no capital: the cash dividend, or the spun-off shares, stay in the account.
  - It costs the sale's slippage and the rest of the trade's expectancy. At D18 size the slippage is $0.15 on $150 (PROVEN arithmetic, `costs.cost(..., stop=True)` at 10 bps, for 10 shares at $15 or 30 at $5). The $1.00 commission is paid at any exit. No edge is proven before Gate D, so the expectancy lost is unknown, and small in either direction (INFERRED).
- **What this buys:** an unexplained drop is never rationalised as mechanical, so a real stop-out on the same morning is never skipped.
  - Example: last close 100, old stop 92, and the stock opens 10% lower on news. The ratio re-places the stop at 82.80, and the trade can lose 7.20 a share more than selling at 90. That is one more stop distance, about one more planned loss ($5 at D18) on top of the gap (PROVEN arithmetic, my script).
  - Desk practice is the same: when you cannot say why your stock is down and your stop is above the market, you are out.
- **Parity:** this matches the backtest and IBKR's own convention. The simulator never adjusts a stop for a dividend: no engine or orchestrator code reads dividends (PROVEN, grep 2026-11-20), and its bars are split-adjusted only. IBKR leaves resting stops unadjusted for ordinary dividends (Do-Not-Reduce; research 10 l.404, PROVEN there as quoted).
- **Why not the capped ratio** (Juno's option: cap the ratio at the largest drop known causes explain)? With step 1, the known causes are the identified ones, so the cap on everything else is 0. A positive cap X would skip a real stop-out whenever a news drop falls between the stop distance `d` and about `d + X`. It would cost up to about X of the position each time, to save a cheap sale at fair value. I choose X = 0. Quinn may show otherwise (Q1).

**Evidence:**
- the choice: PROPOSED;
- the cost comparison: INFERRED, with PROVEN arithmetic at D18 sizes;
- step 1's sources: UNVERIFIED until S17 shows IBKR's bars and position show a split by the first regular-hours trade;
- "no capital lost on a mechanical sale": INFERRED (holder of record on the ex-date).

**What it changes downstream:**
- **Park 4's test changes.** "A split not in the data, an `Unknown` re-place, then the read-lift: re-placed at the ratio price, nothing sold" becomes two tests:
  - IBKR's bars or position show the split: re-placed at `old_stop / f`, nothing sold;
  - nothing shows it: sold as the stop firing at fair value, with the operator flagged (the deliberate cost).
- Juno's R7 scenario (model case 6a) keeps its outcome: re-placed for `min(200, 100)` at 47.50, through step 1 (ii).

**For Quinn:**
- **Q1, descriptive** (pre-registration is Quinn's call). On the broad universe and on SI2601 names: how often does an IBKR auto-cancel cause (split, stock distribution, cash distribution over 3%, special dividend, spin-off) fall inside a hold? What share would step 1 identify? For the rest, how often is the ex-date drop larger than the stop distance? Propose X > 0 only if those fair-value sales cost more than one stop distance on the news coincidences they would protect against. My proposal is X = 0, with no new knob.
- **Q3, parity:** see finding N1 below.

## (b) "Sold as the stop firing" (rule P, l.377; Juno round 2, N1; round 3, R6 b)

**When each path applies.** Rule P accepts the previous close as the reference before the open only if nothing changed overnight (l.370). So:
- After an IBKR cancel, the decision always comes after the first regular-hours trade.
- On free delayed data (S13-P05, D5/D6), that trade reaches Velocity about 15 minutes late (INFERRED; the delay is UNVERIFIED, Sage).
- The MOO path is therefore for an `UNPROTECTED` position whose stop was missing during a session that closed through it, and for a guard that lifts before the open.

**Before the open: a MOO** (PROPOSED).
- SELL, Invariant S (a)'s quantity, `tif` OPG, route SMART, in the position's OCA group, through ADR-018's rollback until S17.
- No price limit: a protective sale must not miss the auction.
- The opening auction is the backtest's fill (`fills.py` l.4, l.8: a stop the open gaps through fills at the open; PROVEN for the backtest, INFERRED live). It is also the deepest liquidity of a small cap's morning (INFERRED).
- It must be sent before the opening-auction cutoff. Nasdaq stops taking MOO orders at 09:28 ET (UNVERIFIED: search summaries of Nasdaq's guide and an SEC filing). IBKR's own cutoff for OPG orders may be earlier (UNVERIFIED, Sage).
- A cutoff that is missed, or a MOO that is refused, falls to the in-session path. It is never sent as a market order in the session.

**In the session: a marketable limit** (PROPOSED).
- SELL, Invariant S (a)'s quantity, DAY, `outsideRth=false`, route SMART, same OCA group and guards.
- **Price:** `limit = min(delayed last trade, delayed bid if Velocity has one) × (1 − risk.stop_fired_collar_pct)`, rounded by S13-P08's tick rule (a sell limit rounds up, under a cent).
- Proposed collar: **5%**.
- A sell limit below the bid fills at the bid, so a wide collar costs nothing in a steady market. It only sets the worst price, a floor against a bad print or an imbalance (INFERRED: price priority at the exchange). It has to be wide because the reference is about 15 minutes old.
- Never sell outside regular hours: the books are thin and the spreads wide.

**If it does not fill in a falling market** (PROPOSED):
1. **Lower the price on a schedule.** Every `risk.stop_fired_reprice_minutes` (proposed **5**), if any shares are left and the newest delayed reference is at or below the limit, move the limit to `newest reference × (1 − collar)`.
   - The limit only moves down; it is never raised.
   - The quantity never goes up. It goes down to (a) when (a) shrinks, for example when a sell order Velocity cannot match appears (R11).
   - **How:** change the price of the same order (same order id, client id and `orderRef`), with a compare-and-set as `AMEND_STALE` does for stops. Today `amend` takes protective stops only (§4.2, ADR-017 rule 6), so this is an ADR-017 change for Rowan, built by Kai in S13-P09.
   - Until it is built: cancel the sale, wait for the confirmation, then send a new limit for (a) from a fresh `held`, under the one-seller guard (the rollback pattern). That is slower but never two sellers.
2. **Last call.** At `risk.stop_fired_last_call` (proposed **15:40 ET**, before the 15:50 closing-auction cutoffs, which are UNVERIFIED) the collar widens to `risk.stop_fired_final_collar_pct` (proposed **20%**).
   - About two LULD bands for a Tier 2 stock over $3: a 10% band all day since LULD Amendment 18 (UNVERIFIED: search summary of Cboe's note). The market cannot trade further from its 5-minute average without a pause.
   - That makes it a market order with a floor, and it keeps the order types as they are (MOO, LMT, STP, TRAIL).
   - A MOC order was considered and not chosen for now: it is a new order type in both the engine and the broker (the test pins them equal). Revisit if S17 shows last calls that do not fill.
3. **Not filled by the close** (halted into the close, or no bid within 20%):
   - the DAY order expires and the position is `UNPROTECTED`, with the "fired" decision kept;
   - escalation as rule P's "no fresh reference" (l.394-397): urgent, repeated, the dashboard red;
   - the next morning a MOO goes before the cutoff (the previous close is through the stop; nothing changed overnight), sized to (a) from a fresh `held`;
   - the operator may FLATTEN, under the guard.
4. **Halts.** In an LULD pause or a news halt the limit rests and joins the reopening auction if its price is marketable (INFERRED from how the auctions work; UNVERIFIED at IBKR, my S11-P08 finding 6).
   - A delayed feed may not show the halt (UNVERIFIED, S13-P08). The reference does not move during the halt, so no price change goes out until trading resumes.
5. **Partial fills.** What is left keeps working under the same schedule, and (a) is recomputed from `held` after each fill.

**State and the guard (closes Park 7).**
- Once the sale is acknowledged, the position is `EXIT_PENDING`: the sale is the position's one seller. No stop goes beside it, before or after S17.
- **Once a stop counts as fired, it stays fired.** When a long guard wait ends, the sale goes even if the price has recovered above the adjusted stop.
  - Reasons: the backtest sold at that open (`fills.py`), so the trade is over in the plan. A stop that was hit is not undone because we could not act (OR-3's default exit, followed as written).
  - Only the quantity is checked again: (a), from a `held` that agrees with today's executions.

**Parity line for `docs/PARITY.md`** (Rowan or Quinn):
- A sale as the stop firing after an IBKR cancel fills at least about 15 minutes after the open (delayed data), at a marketable limit. The backtest books the open.
- On a falling day the live fill is lower on average: gaps tend to continue (research 11 l.33; INFERRED for these names).
- `stop_slippage_bps` must cover it. S17 measures the trigger against the fill, and my daily review compares each such fill with the backtest's open.
- The intent's send-check results should record the reference's age (DATA_CONTRACTS §4, Rowan).

**Related proposal (Rowan; Juno to check it against M2): put the stop back before the bell when the factor is known.**
- When the data, or step 1 (i), gives the split or dividend factor, use IBKR's adjusted previous close as the pre-open reference and re-place the adjusted stop before the open.
- IBKR's own stop then triggers at the first regular-hours trade in real time, as in the backtest. Today every IBKR-cancel morning leaves the position without a stop from 09:30 until the delayed first trade arrives.
- M2's scenario (a stop at the unadjusted price, far above the market) cannot happen here, because the price is adjusted by a known factor and checked against the adjusted close (INFERRED).
- The fired branch and the marketable limit are then needed only for a cause that is truly unknown.

**Delayed data and rule P** (INFERRED; for Rowan's text).
- A clamp only 0.5% below a 15-minute-old price can sit above the live market. IBKR then triggers it at once on its own real-time data. That is the stop firing, which is acceptable.
- A delayed price that says "through" after the live price has recovered sells, as the backtest did at the open.
- Neither case loosens a stop. Rule P should say that its reference is delayed, and how old it may be.

**For Quinn:**
- **Q2, descriptive, daily bars only.** On sessions that open below a working stop, in names like SI2601's: the distribution of (open − low) / open and of (open − close) / open. That bounds how often a 5% collar would miss for a whole session, and how often 20% would miss into the close.
- **Q4:** the sensitivity runs include a stop-fired fill later than the open (a stop slippage above `slippage_bps`) until S17 measures it.

**Unverified market facts, for Sage** (from a local session, IBKR's and the exchanges' pages; S17 paper checks):
- the delay of IBKR's free delayed data;
- whether a free real-time quote, such as IBKR's non-consolidated feed, reaches the API without a subscription. If it costs money, that is the operator's decision (see the flags below);
- IBKR's OPG cutoff, and the Nasdaq and NYSE MOO and MOC cutoffs;
- the LULD bands after Amendment 18;
- **IBKR's API precautionary settings.** A price-percentage constraint may reject a sell limit priced far through the market. If it does, the 5% and 20% collars must sit inside it, and a `Rejected` sale must be re-sent at the largest allowed collar, never left alone. Gateway settings are changed only by the operator, on the operator's machine (runbook).

**Proposed knobs** (registered by S13-P09 in `config/knobs.toml` with owner, evidence and rollback, ADR-002; values PROPOSED and UNVERIFIED until Q2 and S17):
- `risk.stop_fired_collar_pct` 5%;
- `risk.stop_fired_reprice_minutes` 5;
- `risk.stop_fired_last_call` 15:40 ET;
- `risk.stop_fired_final_collar_pct` 20%.

Rowan names their owner. The rollback for each is its previous value. Choice (a) adds no knob.

## (c) R11: "subtract" (confirmed), with Juno's Park 12 (a) formula

**Choice (PROPOSED): subtract.**
- A sell order Velocity cannot match is counted. Its open quantity comes off Invariant S (a) and every Velocity sell.
- Velocity never cancels or changes that order.
- A larger Velocity stop is amended down, and cancelled at 0.

**Reasons:**
- **SC-1 first.** Long or flat is a project rule, not a preference. "Send nothing" keeps a Velocity stop that was already working beside the foreign order. If both fire, or the operator's limit fills and the stop fires later, Velocity sells shares the account no longer holds.
  - IBKR's cash-account check might refuse that, but that is UNVERIFIED (round 1), and SC-1 must not rest on it.
  - Subtracting never oversells at each read (INFERRED; Juno's round-6 model, worst case 100 sold against 100 held). The residual between two reads is stated (l.392).
- **Protection is equal or better in every other case.**
  - The operator's manual stop: under both options Velocity adds nothing beside it.
  - Velocity's own lost order: under both options the lost order protects and nothing is added.
  - An order for part of the position: subtracting keeps a Velocity stop on the rest. "Send nothing" leaves the rest with no stop if Velocity's stop is missing.
- **The one cost:** shares a non-stop foreign sell covers (a limit above the market) have no stop below them, because Velocity's stop is shrunk for them. "Send nothing" would keep that stop, but only by risking the double sale above. In a dedicated account such an order comes from the operator, so the operator's order wins, and Velocity says plainly what it leaves uncovered.

**Formula (adopting Juno's Park 12 a):**
- `(a) = max(0, min(protected − TRIM, held − TRIM − unmatched))`, where `unmatched` is the open (unfilled) quantity of the sell orders Velocity cannot match.
- With no `UNEXPLAINED_QTY` open, `protected = held`, so this equals today's text.
- With `held > expected` it keeps Velocity's stop when the foreign order covers only shares Velocity does not count. Juno's case 7: held 200, expected 100, a manual stop for 100. Today's text gives (a) = 0. This gives 100: 200 shares offered for sale against 200 held.
- It stays inside M1 (Velocity's stop is never above `protected − TRIM`) and inside SC-1 (all sell orders together are never above `held − TRIM`).
- `held` is a `held` that agrees with today's executions (Park 10 below).

**Escalation text** (Rowan's wording; INFERRED better practice). Say which kind of foreign order it is:
- a stop: "your stop covers N; Velocity's stop covers M";
- not a stop: "N shares are covered by your LMT at $P and have **no stop below them**; Velocity's stop covers M. To restore it, cancel your order; Velocity resizes its stop at the next read."

**Refinement (PROPOSED, conditional).** Two foreign sell orders in one OCA group cover the same shares at most once. Counting each separately over-subtracts: less protection, never an oversell. If S17 shows that the open-orders read carries other clients' `ocaGroup` (UNVERIFIED), count a group once, at its largest open quantity. Until then, count each order separately, which errs on the safe side for SC-1.

**For the operator's runbook** (Sage, with S14-P09's command-tool runbook): "A manual sell order on a Velocity position makes Velocity shrink or remove its own stop for those shares, and stop entries in the account until your record." This only informs the operator; no decision is asked.

## (d) R10, the wording nits and Park 1-12: one line each

| Item | Verdict | To whom | Reason |
|---|---|---|---|
| R10 (`STOP_FIRED` and the ledger's one intent per approval and leg) | Routed | Rowan (design in this package: DATA_CONTRACTS §3-4); Kai builds (S13-P07 ledger gate, S13-P09) | My trader inputs: each attempt (the first sale, each cancel-and-replace price change, the next-day MOO) is its own intent with its own id, purpose `EXIT`. It is bound to the position's stop leg for the position's life, not to the entry session. Suggested shape: the intent names the stop it stands in for, and a later attempt names the earlier one in `replaces` once that is terminal, as stop re-places do |
| R3 wording ("still a tightening from the old stop", l.382, row l.465) | Routed | Rowan (text) | Agreed: "if that is above the old stop; otherwise the old stop stays". The writer refuses `WOULD_LOOSEN` anyway |
| R4 wording (ADR-018 rule 4, "at most the margin plus a tick") | Routed | Rowan (text) | True only when the reference and the adjusted stop are on the tick grid. Split and dividend factors can be off the grid (a split of 95.01 gives 47.505). Say "up to one more tick otherwise" |
| R6 (c) ("only tighten" with no exception: l.131, l.371, row l.407) | Routed | Rowan (text) | Point each one to §3.1 l.109's single bounded exception, rule P's clamp |
| Park 1 (a rejected cancel has no row) | Routed | Rowan (§5.1 row); Kai (S13-P08 fake and test) | Agreed: `CANCEL_PENDING` plus "cannot cancel, filling or filled" stays `CANCEL_PENDING` until the fill or status arrives. On a desk, a refused cancel means the order is trading, so wait for the print. Check it against S13-P08's R2-4 item ("a cancel never returns Rejected for an error code") |
| Park 2 (the rollback also removes a stop) | Routed | Rowan (l.126, l.417, ADR-018 rollback) | Three paths remove a stop without an exit fill: FLATTEN; ADR-018's rollback before an exit, a passed ratchet or a wrong-size sale (until S17); and R11's cancel at (a) = 0 (Park 12 c). List all three in each place, with one rule for when the cancel counts as done |
| Park 3 (a found blocking order; the read after S17) | Routed | Rowan (text) | Trader answer: a found stop is the position's stop (amend it to (a)); a found TRIM or exit counts as working. The read-lift ignores the position's own acknowledged stop in its OCA group: that stop is the protection, and a sale beside it goes through the rollback until S17 |
| Park 4 (price base after a lost re-place) | **Closed by (a)** | Rowan (text); Kai (S13-P09 tests) | The base is the last acknowledged stop's price, with IBKR's cancel as the cause, adjusted by (a) step 1 as of now. Never the lost intent's raw price. The test splits in two, as (a) says |
| Park 5 (a lost order surfaces after the read) | Routed | Rowan (text); Sage adds the V13 check, Vera runs it in S17 | Trader answer: keep the stop whose quantity equals (a) and whose price is the newest rule-P price; cancel the other. Never cancel the only working stop. V13: `reqAllOpenOrders` sees orders from TWS, IBKR Mobile and Client Portal |
| Park 6 (a) ("what is still held", l.386, ADR-018 rule 4) | Routed | Rowan (text) | Agreed: "(a)'s quantity from what is still held", so the unexplained shares are never sold (M1) |
| Park 6 (b) (planned exits wait for `ABANDONED`) | Routed, with my answer | Rowan (l.350, l.385) | Orchestrator EXIT, time exit, TRIM and REDUCE wait only for the one-seller guard, as FLATTEN does. Only BUY waits for `ABANDONED`. A sale only lowers risk, (a)'s sizing and the guard already stop a double sale (Juno's R7 argument, INFERRED), and a time exit held back for days through Flex breaks parity |
| Park 7 (the state after the stop-fired sale) | **Closed by (b)** | Rowan (§5.2 row) | `EXIT_PENDING`; no stop beside the sale; once a stop counts as fired it stays fired, and only (a) is checked again when a wait ends |
| Park 8 (round 4 leftovers) | **Closed** | none | Covered by the R10, R3, R4 and R6 (c) lines above. R8 and R9 were closed in round 5 |
| Park 9 (a fresh all-clients read before every sell; its read time) | Routed | Rowan and Juno (one read record, task 4, with S13-P07's); Kai builds (S13-P07) | Agreed. Every Velocity sell includes each stop amend, each price change of a stop-fired sale and FLATTEN's exit. The read is seconds old at the send, never the last reconciliation's list. §4.2 should say `open_orders()` returns all clients' orders, as S13-P04 built it |
| Park 10 (what "agrees with today's executions" means) | Routed, with my definition | Rowan (ARCHITECTURE §5.2, DATA_CONTRACTS §5); Kai builds (S13-P07 sizing, S14-P03) | A `held` read at t2 agrees when its change since the last read that agreed (t1) equals the buys minus the sells between them. The sells include Velocity's executions and the rise in each foreign sell order's `filled` between the two open-orders reads (Juno's case 5c). It never means `held` = `expected`. If it does not agree, the send waits (fail closed). The baseline is the last CLEAN reconciliation or the last read that agreed |
| Park 11 ("it is cancelled", l.392) | **Closed with reason** | Rowan (text) | A Velocity stop found by its keys that is the position's only stop is adopted and amended to (a), never cancelled. Cancelling the only stop opens a window with no protection (ADR-018 rule 3: never cancel first). Only an extra Velocity sell is cancelled (Invariant S d) |
| Park 12 (a) (Remy's formula) | **Closed by (c)** | Rowan (Invariant S a, ADR-018 rule 3); Kai builds (S13-P07, S14-P03) | Adopted, see (c) |
| Park 12 (b), (c), (d) (wording) | Routed | Rowan (text) | (b) "subtracting never oversells **at each read**"; (c) R11's cancel at 0 joins Park 2; (d) ADR-018's S17 evidence list adds R13's ordering (IBKR updates the position before it drops a filled order) and Park 5's `reqAllOpenOrders` check |
| ADR-018 rule 3 and l.393's open item ("Remy confirms…") | Routed | Rowan (text) | Replace it with (c)'s answer and its trade-off |

## New findings from this review (each one owner)

| # | Severity | Finding | Fix | Owner |
|---|---|---|---|---|
| N1 | P2 | **Dividend parity gap.** Live rule P adjusts a stop for a cash distribution in the data (`old_stop × (1 − D / close)`, l.374). The simulator adjusts none (PROVEN, grep). On an ex-date over 3%, live holds where the backtest stops out | Either price it in `SimExecutor` (the same factor on ex-dates over 3%, from `corporate_action` as known then), or record it in PARITY.md with a count of holds that cross such an ex-date. If the count is near 0, record it and move on | Quinn |
| N2 | P2 | **No stop after every IBKR-cancel open.** Rule P waits for the first regular-hours trade, which arrives about 15 minutes late on delayed data, so the position has no stop from 09:30 until then, even when the factor is known | (b)'s related proposal: re-place before the open when the factor is known, with IBKR's adjusted previous close as the reference. Juno checks it against M2 | Rowan |
| N3 | P2 | **IBKR's precautionary price check** may reject a marketable limit priced far through the market (UNVERIFIED). A rejected sale leaves the position without a stop | Sage confirms the setting and its limit; (b)'s collars sit inside it; a `Rejected` stop-fired sale is re-sent at the largest allowed collar; a fake-broker row | Sage; Rowan (row); Kai (S13-P09 test) |
| N4 | P3 | **Quarter-end GTC expiry** is a known non-action cancel that the ratio would mistake for a corporate action | Treat it as "cause known: no adjustment", per (a) step 1 (iii); Sage checks whether an amend resets the order's date | Rowan; Sage |
| N5 | P3 | **Delayed reference in rule P.** "Fresh" does not say how old a delayed trade may be | State the delay and its upper bound in rule P, and record the reference's age in the intent | Rowan |
| N6 | P3 | **The pre-open run against the MOO cutoff.** A run that ends after the cutoff turns every pre-open sale into an in-session one | Run the pre-open sends with a margin before IBKR's OPG cutoff (Sage confirms it), and add a fake-broker row "MOO refused after the cutoff" that falls to the in-session path | Rowan; Kai (S13-P08) |

## Operator-reserved points (requirements §8): flagged, not assumed

1. **Real-money risk numbers.** In LIVE, the values of rule P's knobs (`risk.stop_reference_margin_pct`, `risk.stop_fallback_pct`, `risk.unprotected_alert_minutes`) and the four stop-fired knobs above may count as "every risk number for real money" (§8). For PAPER the team may set them ("paper settings inside §7").
   - My recommendation: list them in the pre-test readiness report before S16 (ADR-012), on a card with `needs_reply: true`.
   - **Atlas** decides whether and when the card goes up; Piper keeps it in "Your decisions" until the operator answers. Nothing here assumes the answer.
2. **A paid real-time quote.** If Sage finds that a real-time quote for the stop-fired sale needs a subscription, buying it is the operator's decision (D5, D6; §8 "anything that spends money"). I do not recommend it: the collars and the price-change schedule work on delayed data.
3. **Gateway precautionary settings** (N3) are not a §8 subject. But they live on the operator's machine, so any change is an operator step in the runbook. No agent changes them.

## What this note does not claim

- No profit, no validation and no readiness. Every value above is a PROPOSED starting point, set by Q1, Q2 and the S17 paper runs.
- Paper fills are simulated, so paper proves the plumbing of these paths (the price changes, the last call, the next-day MOO), not their prices.
- The falling-market cases are fake-broker tests (S13-P09, S13-P11) first. Real fills come only in the small-dollar test.
