# S13-P02: Quinn's checks on Remy's stop practice: Q1, Q2 and N1 (2026-11-20)

- **By:** Quinn, quant (`"by": "quinn"`). Documents only. No order was placed, changed or cancelled, and no IBKR connection was opened. Research, not investment advice.
- **Answers:** the "for Quinn" items in Remy's note (`docs/research/S13-P02_STOP_PRACTICE_2026-11-20.md`): Q1 (a positive cap on the unknown-cause ratio, or none), Q2 (the collar and schedule numbers: 5%, 5 minutes, 15:40 ET, 20%) and N1 (live adjusts stops for dividends, the backtest never does). Q4 gets one line.
- **Status:** every choice here is PROPOSED until Juno reviews it. Rowan writes the results into ARCHITECTURE §5.2, ADR-018 and `docs/PARITY.md`. This note edits none of them.
- **Read:**
  - Remy's note;
  - ARCHITECTURE §5.2 (l.359-419), including rule P (l.369-398);
  - ADR-017 evidence 6 and ADR-018 (`DECISIONS.md` l.484, l.509-528);
  - DATA_CONTRACTS l.19, l.54-58; `docs/PARITY.md`; requirements §8; AGENTS.md;
  - `velocity/engine/costs.py`, `fills.py`, `runner.py` (amend, l.355-384), `velocity/data/corporate.py`, `velocity/orchestrator/entry.py` and `exits.py`, `velocity/studies/paths.py` and `stats.py`;
  - Remy's S11-P08 desk review (the gap table, l.31-52), S08-P07's D18 sizing table (l.363-373) and research 10 l.341.

## Summary

1. **Q1: no cap (X = 0), as Remy proposes, but for other reasons.** A capped ratio is *not* worse in expected dollars. When the hidden drop is larger than the stop's cushion, a cap saves about $0.3 to $1.5 per event at D18 sizes. It is rejected for three reasons: no study or backtest prices it; its value could only be set on almost no events; and its bad case breaks the planned loss. No new knob.
2. **Q2: 5%, 5 minutes, 15:40 ET and 20% are acceptable PAPER starting values.** None can be set from data in this container (no price store), so they stay UNVERIFIED.
   - The flat 5% will miss more often on volatile names. An optional first collar of max(5%, one ATR) costs about $1.2 at most for any D18 position.
   - Three new facts for Sage: how a sell limit priced below the LULD band is handled (20% is four bands for a Tier 1 stock); IBKR's order-efficiency rule (up to 71 price changes for one sale); whether a resting DAY limit joins the closing auction.
3. **N1: a third option. Never adjust a stop for a cash distribution, live or backtest; only a split adjusts it.**
   - New finding QN1: under today's rule P, the next close's ratchet undoes a dividend adjustment and sells one session later than the backtest.
   - Under this option no count is needed for parity. The count stays UNVERIFIED anyway: there is no dividend data in the repo or the store.
4. **The checks that need data are designed and hashed now**, before any data was seen. Daily bars give only bounds; the bounds are stated.
5. **Operator-reserved:**
   - the collar and schedule values in LIVE (§8 "every risk number for real money");
   - any paid dividend or intraday data (§8 "anything that spends money").
   X = 0 and the dividend rule involve no number and no spending.

## What was available, and what was not

- **No price store.** `~/velocity-data` does not exist in this container, and the repo holds no bars (`git ls-files`: CSV universes and run histories only). So no gap, range or ex-date count was run. Every rate below that is not cited from an earlier report is UNVERIFIED.
- **No corporate-action data anywhere.** DATA_CONTRACTS l.58: "There is no table and no loader yet" (PROVEN, read). Even a local session with the store cannot count dividends, special dividends or spin-offs until Sage finds a free source.
  - A candidate: IBKR's own `ADJUSTED_LAST` bars are adjusted for splits and dividends, while `TRADES` are adjusted for splits only (research 10 l.341). Their ratio would give each cash distribution's factor. Whether the paper account serves `ADJUSTED_LAST` without a subscription, and whether it covers spin-offs, is UNVERIFIED (Sage).
- **Used:**
  - `velocity.engine.costs` (Decimal; the engine's schedule and risk's `minimum_always` reading);
  - D18's ceilings (`velocity/risk/ceiling.py` l.51-53: $5 planned loss, $15 daily halt, $50 total halt);
  - the whole-share D18 sizes in S08-P07 (PROVEN there, pinned in `tests/velocity/test_overfit_checks.py`);
  - the overnight-gap base rates in Remy's S11-P08 review (PROVEN on the 2026-10-12 store, 21 hand-picked SI2601 names; not re-run here).
- **Reproduce the arithmetic:** the script is listed at the end ("Reproduce").

## Q1: a positive cap on the unknown-cause ratio?

**Answer (PROPOSED): no cap. X = 0, no knob.** Agreed with Remy. The reasons differ from his, and one statement in his note needs correcting.

### The decision, written out (INFERRED, order mechanics)

A morning after IBKR cancelled the stop, with no cause found by step 1:
- `m` is the hidden mechanical drop: an unannounced or unloaded distribution, a spin-off, a split nobody saw. It is 0 for a non-price cancel.
- `n` is the market's own move.
- `c` is the stop's cushion below the last close, `1 − stop / last close`.

In log terms, and ignoring the 0.5% margin:

| Rule | Sold when | Wrong sale (an oracle that knew `m` would hold) | Skipped stop-out (an oracle would sell) |
|---|---|---|---|
| Oracle (knows `m`) | `n ≥ c` | none | none |
| X = 0 (Remy) | `m + n ≥ c` | when `c − m ≤ n < c`: a **fair-value sale** | never |
| Cap X > 0 | `m + n ≥ c + X` | only when `m > X` | when `c ≤ n < c + X − m` |
| Uncapped ratio (today's text) | almost never (Juno R9: 0 of 100,000) | none | every `n ≥ c` |

### What each error costs at D18 (PROVEN arithmetic, `costs.py`, 2026-11-20)

| Position (S08-P07 whole shares; Remy's $150 cases) | F: the fair-value sale, 10 bps (20 bps) | F with a re-entry buy | F under risk's $1-minimum reading | M: a skipped stop-out, worst case (open 10% under the close, the cushion re-applied, then hit) |
|---|---|---|---|---|
| 10 @ $15 ($150 cap) | $1.15 ($1.30) | $2.30 | $1.15 | (at $150 the $5 allows a stop of only about 1.8%: not a 3×ATR case) |
| 30 @ $5 ($150 cap) | $1.15 ($1.30) | $2.30 | $1.15 | (same) |
| 7 @ $10, 5% stop | $0.77 ($0.84) | $1.54 | $1.07 | $3.15 (0.63 planned losses) |
| 4 @ $10, 8% stop | $0.44 ($0.48) | $0.88 | $1.04 | $2.88 (0.58) |
| 3 @ $10, 12% stop | $0.33 ($0.36) | $0.66 | $1.03 | $3.24 (0.65) |

- F is the commission plus slippage. The regulatory fees round to $0.00 at these sizes, with or without the FINRA TAF holiday.
- The trade's expectancy lost by selling is not in F. No edge is proven before Gate D, so it is unknown in size and sign.
- M is the worst case: the ratio keeps one cushion below the new price, and that stop is then hit. On a driftless price its expected value is about 0. It is positive only if gaps keep going (research 11: "opening gaps tend not to fill"; INFERRED for these names).
- **Correction to Remy's trade-off** (INFERRED from the table above):
  - A skipped stop-out costs up to about **one cushion** of the position, whatever X is. X sets only how wide the window of news moves is that get skipped, not the size of the loss ("up to about X of the position each time" is not right).
  - At D18's whole-share sizes one cushion is about **0.6 planned losses**, about $3, not $5. Sizing leaves room for the costs inside the $5.
  - **Correction, 2026-11-20** (Juno's S13-P02 review P2-1; entered by Rowan, `"by": "rowan"`, at the lead's request; **Quinn to confirm**; the text above is kept as written): the first bullet is wrong for a capped ratio. With a cap X, a skipped stop-out leaves the price at most about `min(c, X − m)` above the capped stop, so it costs up to about **`min(X, one cushion)`** of the position. Juno's model (100,000 cases, cushions 2% to 15%, hidden and news drops 0% to 30%) gives a worst extra loss of 1.00% at X = 1%, 3.00% at 3%, 4.9% at 5%, 9.9% at 10%, and 15% (the largest cushion) at 20% (PROVEN on her model). So Remy's "up to about X of the position each time" holds wherever X is below the cushion, which is where a cap "at the largest drop known causes explain" would sit; "one cushion whatever X is" is the uncapped ratio's worst case. The verdict X = 0 does not change: its reasons (parity, no evidence, the tail) do not use this bullet, and the cap's expected-dollar case is, if anything, better than the table shows.

### Expected dollars: the cap is not dominated (INFERRED)

- On an unknown-cause morning whose hidden drop is larger than the cushion (`m ≥ c`):
  - X = 0 sells at fair value almost surely;
  - a cap X ≥ m skips a real stop-out only if the news move alone is at least `c`.
- The base rate of that news move: on the 9 small and mid caps, outside earnings, a gap down of 5% or more on 1.94% of sessions and 10% or more on 0.54% (PROVEN in S11-P08 l.39; not re-run). That is assuming the news on such a morning is like any other day's (INFERRED).
- So per such event the cap gains about `0.98 × F − 0.0194 × M`. That is **+$0.26 to +$1.45** across the 3 × ATR rows above (sale only, up to a re-entry), and more if the expected M is near 0.
- When the hidden drop is smaller than the cushion, or 0 (a non-price cancel), a cap avoids nothing. It only adds the skipped-stop-out risk: about `0.02 × M`, a few cents.
- Remy's break-even ("X > 0 only if those fair-value sales cost more than one stop distance on the news coincidences") is right once both sides are weighted by how often they happen. The cap pays when large hidden drops are more than M/F times as frequent as the news coincidences: **2 to 10 times** across the rows. They plausibly are, because the coincidence rate is about 1 in 50.

### Why X = 0 anyway

1. **Parity with what the evidence priced.** Every study and the engine run on split-adjusted, price-only bars (DATA_CONTRACTS l.19; PROTOCOL §3's price-only caveat). The backtest's stop is never lowered (`runner.py` l.374-375, `WOULD_LOOSEN`), and a stop the open gaps through fills at the open (`fills.py` l.8).
   - So on a cash distribution's ex-date the backtest decides to sell exactly when X = 0 does (PROVEN from the code). The price differs: the open against a delayed fill (Q4).
   - The same holds for a spin-off only if IBKR's `TRADES` bars do not adjust for spin-offs (UNVERIFIED, Sage).
   - A cap is a live-only rule. Pricing it in the backtest first would need a corporate-action source that does not exist and a loosening path in the simulator.
2. **Its value cannot be measured.** An IBKR cancel with no identified cause, inside a 20-session hold, with a hidden drop bigger than the cushion, is rare (INFERRED: see "How rare" below). Any X would be set on close to zero events, which breaks the knob budget (every knob has evidence).
3. **The tail.** X = 0's worst case per event is F plus the expectancy forgone. A cap's worst case is the outcome the stop exists to prevent: the planned loss breached by up to another cushion, on top of the gap.
4. **Immaterial at D18.** About $1 per event, times close to zero events in the $300 test, is about $0 either way.

**How rare (INFERRED; UNVERIFIED until the count in the design below):**
- SI2601's mapped names (`SECTOR_MAP_SI2601.csv`) are large caps that pay small regular dividends (LHX, HII, RTX, SRE, ETN, PWR and others) and small caps that mostly pay none (general knowledge, UNVERIFIED).
- One ordinary payment over 3% of the price means a yield above about 12% a year.
- So the ">3%" cancel should be rare on this list. Special dividends and spin-offs are rare by nature.
- Splits are the likely common cause, and step 1 is aimed at them.

**Step 1's share** (what IBKR's bars and position show before the decision) cannot be measured on history. It is about what IBKR shows in real time. S17 paper logs every IBKR cancel with what step 1 found (Remy's UNVERIFIED stays).

### Two side points for Rowan and Juno

- **The optional upward ratio** (Remy's (a) step 2): no quant objection, but its parity effect is wider than one session.
  - It only tightens, and it guards against an unidentified reverse split, which would otherwise leave the stop far below the price.
  - It keeps the cushion's *percentage* below the new price. The backtest's trail keeps a fixed *price* distance below the high-water close.
  - When the cushion was small, the ratio stop can sit above the backtest's level for several sessions (PROVEN arithmetic). Example: high-water close 108, last close 100, trail 9, so the stop is 99. A +20% news morning gives a ratio stop of 118.80. The backtest's level after that close is 120 − 9 = 111, and a stop is never lowered.
  - That case needs an IBKR cancel that step 1 cannot explain, on a morning of good news: rare twice over (INFERRED). Keep it. Remy's own fallback, dropping it if step 1 (ii) is judged enough, is equally acceptable.
- **An option X = 0 opens: re-place the old stop before the bell** (for Rowan with N2; Juno to check it against M2; INFERRED).
  - With no adjustment, the old price is known before the open. It passed rule P against the previous close when it was last set.
  - Re-placed before the open, IBKR triggers it at the first regular-hours trade in real time, which is the backtest's fill. A marketable limit about 15 minutes later on delayed data is not.
  - That would remove Q4's late-fill parity gap and N2's window without a stop on every unknown-cause morning.
  - What waiting buys: time for step 1 to identify a forward split that IBKR's bars or position show only after the open (`corporate.py` `pull_side`: the night before an ex-date is "ambiguous"). Re-placed before the open, such a split would sell (a)'s quantity at fair value: the same deliberate cost X = 0 accepts, but avoidable by waiting.
  - Today rule P refuses the previous close as a reference after an IBKR cancel (l.370), so this is a design change, not a reading.

**What would change the verdict:**
- (a) Gate D passes for the rules as traded, so a fair-value sale forfeits a measured edge;
- (b) the count below shows fair-value sales in more than 1 in 100 holds;
- (c) the replacement is priced in the backtest first.

Even then the replacement is a known-factor adjustment in both the simulator and live (N1's option A), never a blind capped ratio.

## Q2: the stop-fired sale's numbers (5%, 5 minutes, 15:40 ET, 20%)

**Answer (PROPOSED): acceptable as PAPER starting values. None is set by data** (no price store; daily bars can only bound them, as the design below states). Each number:

| Knob | Quant reading | Label |
|---|---|---|
| `risk.stop_fired_collar_pct` 5% | It sets the worst price, not the expected fill: a sell limit below the bid fills at the bid. The first attempt misses only if the price falls more than 5% during the reference's age (about 15 minutes, UNVERIFIED) plus the send. That depends on the stock's own volatility at the open, which differs several-fold between SI2601's large and small caps. So a flat 5% is generous for LHX and tight for a volatile small cap on a news morning. A miss is not a failure: the schedule re-prices | INFERRED |
| `risk.stop_fired_reprice_minutes` 5 | The limit lags the live price by the data delay plus at most one interval: about 15-20 minutes. A shorter interval gains little while the delay dominates. Worst case, 09:45 to 15:40 is 355 minutes, so **at most 71 price changes** for one sale (PROVEN arithmetic), each its own intent (R10) | INFERRED; count PROVEN |
| `risk.stop_fired_last_call` 15:40 ET | 20 minutes of continuous trading at the wide collar, and 10 minutes before the 15:50 closing-auction cutoffs (UNVERIFIED), if a closing order is ever added. The reference then is from about 15:25 | INFERRED |
| `risk.stop_fired_final_collar_pct` 20% | A floor, not a price. It is about two LULD bands for a Tier 2 stock (10%), but **four bands for a Tier 1 stock (5%)**, and SI2601 holds both (band sizes and tier membership UNVERIFIED) | INFERRED |

**The worst extra price each collar allows below the delayed reference, at D18 sizes** (PROVEN arithmetic):

| Position | 5% collar | 20% collar |
|---|---|---|
| $150 (the cap) | $7.50 = 1.5 planned losses, 0.5 daily halts | $30.00 = 6 planned losses, 2 daily halts |
| 7 @ $10, 5% stop | $3.50 (0.7) | $14.00 (2.8; 0.93 halts) |
| 4 @ $10, 8% stop | $2.00 (0.4) | $8.00 (1.6) |
| 3 @ $10, 12% stop | $1.50 (0.3) | $6.00 (1.2) |

- These are bounds for a bad print or an empty book. The alternative to a floor is an unfilled sale and a night's exposure, which has no bound.
- At D18 sizes (a few to 30 shares) walking the book is unlikely (INFERRED). At paper's $300,000 size it could happen, but paper fills are simulated at the top of the book, so paper cannot show it (ADR-017 evidence 5).

**An optional first collar scaled to the stock** (PROPOSED for Rowan and Remy; not required):
- The rule: `first collar = max(5%, ATR(14) / reference)`, never above the final collar. ATR(14) is already an entry.v1 input (`entry.py` l.454-461).
- Under D18 the stop is 3 × ATR, and the size is set by the $5 planned loss. So one ATR of any such position is about (5 − costs) / 3 dollars: **$1.07 to $1.20** in the rows above (PROVEN arithmetic). That holds whatever the stock, whenever sizing binds on the planned loss rather than on $150 (INFERRED).
- It binds only where ATR is above 5% of the price. Those are the names most likely to move more than 5% in 15 minutes, and their D18 positions are a few shares.
- The design below decides it (rule R2). If adopted, its multiplier is a risk number for real money, like the collar.

**Unverified facts to add to Remy's list for Sage** (from a local session):
1. How a marketable sell limit priced **below the LULD lower band** is handled at IBKR SMART and the venues: repriced, held or rejected. If rejected, it is N3's case: re-send at the largest allowed collar.
2. **IBKR's order-efficiency rule** (the ratio of order messages to executions): whether amends count, and its limit, against the worst case of 71 price changes for one fill.
3. Whether a **DAY limit resting at the close joins the closing auction** when marketable. If it does, an unfilled last call still gets the closing print.

**Q4** (Remy's, accepted): the sensitivity runs add a stop slippage for the late, delayed-data fill. The design below fixes its values from the daily-bar bound.

## N1: live adjusts stops for dividends, the backtest never does

**Facts (PROVEN, read or grep 2026-11-20):**
- Bars are IBKR `TRADES`: split-adjusted, not dividend-adjusted (DATA_CONTRACTS l.19).
- No engine, orchestrator or study code reads a dividend. `adjustment_factors` and `adjusted_closes` are called only from tests (grep of `velocity/`, `scripts/`, `tests/`).
- The studies are price-only (PROTOCOL §3; `vh05.py` l.22).
- The live trail is the backtest's trail: the highest close since entry less a fixed trail amount, 3 × ATR(14) at the entry (`entry.py` l.88, l.457; `paths.py` l.30-38; PARITY.md l.20: "same level, same timing").
- IBKR leaves resting stops unadjusted for ordinary dividends (Do-Not-Reduce) and cancels GTC orders on a dividend over 3% or a special dividend (ADR-017 evidence 6, PROVEN there as quoted).
- **Today the dividend branch of rule P (l.374) has no data to act on** (DATA_CONTRACTS l.58). Until a loader exists, every such cancel takes the unknown-cause branch. Under X = 0 that already behaves like the backtest. So the gap is in the design, not yet in anything that would be built.

**New finding QN1 (P2; INFERRED from the code and PARITY.md, since the live ratchet is not built yet):** rule P's dividend adjustment is undone by the next close's ratchet.
- Worked example (PROVEN arithmetic):
  - The high-water close is 104 and the trail 9, so the stop is 95. The last close is 103.
  - A $10 special dividend makes IBKR cancel the stop. The ex-date's first trade is 93, with no news.
  - **Backtest:** the open, 93, is through 95, so it sells at 93 at the open.
  - **Live under today's rule P:** the stop goes to 95 × (1 − 10/103) = 85.78. That passes P (85.78 ≤ 93 × 0.995 − 0.01 = 92.52), so the position is held.
  - At the close (93), the ratchet's target is 104 − 9 = 95, read from price-only closes. That is at or above the reference, a "ratchet the price has already gone through" (l.382), so it is sold as the stop firing at the next open.
- So live sells **one session later than the backtest**, after one more overnight gap, at a price no study measured.
- Avoiding that would need a dividend-aware high-water mark: lower it to the adjusted stop plus the trail, as `SimExecutor.amend` re-bases it upward (`runner.py` l.376). That is a trail no study priced.
- A split should not have this problem: bars re-pulled after it restate the high-water mark on the new scale (INFERRED). How the market view serves a restated series to the ratchet is not checked here; it is Rowan's and Kai's to state in S13.

**The options:**

| Option | What it takes | Parity | Cost |
|---|---|---|---|
| A. Price the adjustment in `SimExecutor` (and in `paths.py`) | a corporate-action loader (none exists); a loosening exception in the simulator; a dividend-aware trail in both; the studies re-priced or the difference recorded | restored, in three places | code in S11 and S08 territory, and a data source |
| **B. Never adjust a stop for a cash distribution, live or backtest** | rule P's l.374 bullet becomes "a cash distribution (in the data or identified): no adjustment; the old price goes through rule P as it is". Text only, before S13 builds it | exact: matches the engine, the studies and IBKR's own ordinary-dividend convention, and removes QN1 | a fair-value sale when a large distribution takes the price through the cushion: F above, already in every backtest's numbers |
| C. Keep the adjustment and record the gap with a count | the count (blocked: no data) | broken on those ex-dates, plus QN1 | an unmeasured live-only difference |

**Recommendation (PROPOSED): B.** One rule for every dividend, with no data dependency for stops. Only a split (or a stock distribution, which is a split) adjusts a stop. The count is then not needed for parity. It stays useful as a cost figure and is designed below (UNVERIFIED until a free source exists).

**A draft line for `docs/PARITY.md`** (Rowan's to place):
> **Dividends and stops** (S13-P02, N1): neither the backtest nor live adjusts a stop for a cash distribution. The bars are split-adjusted only, so on an ex-date the backtest's stop sits at its nominal price and fills at the open when the open is through it. IBKR leaves a resting stop unadjusted for an ordinary dividend (Do-Not-Reduce), and a stop IBKR cancels for a dividend over 3% or a special dividend is re-placed at its old price (rule P). The live sale then comes after the first regular-hours trade on delayed data, not at the open; the stop-slippage sensitivity covers it. Only a split adjusts a stop, in both. If rule P ever lowers a stop for another cause, the trail's high-water mark must be re-based with it, or the next close's ratchet undoes it.

**What would change it:** a move of the studies and the engine to total-return (dividend-adjusted) bars. Then A becomes the consistent rule for every dividend, ordinary ones included, and is priced there first.

## Design for the counts (fixed before any data; descriptive, no edge claim)

Fixed 2026-11-20 by Quinn, before any data was seen: none is in this container. The block between the two markers is hashed:
- SHA-256 `58d08c5710127b102b1907edcfccc6f2a73b58406adf7e6a5b6d7602d280ef4e` (23 lines, markers included)
- recompute with `sed -n '/^<!-- design:start -->$/,/^<!-- design:end -->$/p' docs/research/S13-P02_QUINN_CHECKS_2026-11-20.md | shasum -a 256`, or `sha256sum` on Linux.

Before any run, a local session copies the block unchanged into `docs/studies/S13-P02_STOPCHECK_PREREG.md`, so the hash still matches, and records it in the package's backlog note (PROTOCOL §1). Later changes are dated entries under "Changes" there.

<!-- design:start -->
**D1. Sessions that open through a working stop (Q2, Q4).**
- Signals: VH_COMMON's (broad universe; price at least $5; 20-session average dollar volume at least $5M through `velocity.data.volume.shares`; 252 sessions of history; Friday closes; entry at the next open). SI2601's names in `docs/research/DATA_COVERAGE_2026-10-12.csv` are reported separately on the same rule.
- Path: `velocity.studies.paths.trailing(mult=3, limit=20)`, entry.v1's 3 x ATR(14) trail with exit.v1's 20-session limit. A stop-through session is an exit where the open is at or below the trail level (`o[j] <= level`).
- Periods: design 2007-01-01 to 2018-12-31, for checking the code only; verdict 2019-01-01 to the last finished hold, run once.
- Measures for each stop-through session j: A = (open - low) / open; B = (open - close) / open; C = (high - close) / high; G = next open / close - 1; ATR% = ATR(14) / close at j - 1.
- What they bound (stated before any data): the share of first attempts that miss is at most P(A >= collar); a limit that is never re-priced misses the whole session at most P(B >= collar); the last call misses at most P(C >= final collar); a first-attempt fill falls short of the open by at most min(A, collar).
- Unit and statistics: one value per signal week (that week's share of stop-through sessions meeting the condition; weeks with none are skipped); `velocity.studies.stats.week_bootstrap(block=4)`; two decision rules, so 97.5% intervals (Bonferroni). Reported overall and by ATR% tercile (cut points from the design period), broad and SI2601 apart.
- R1 (20%): kept if the upper bound of P(C >= 20%) is at most 2%. Otherwise nothing changes on daily bars: Sage looks for free 1-minute bars first, and the check is re-run on them as a dated change.
- R2 (first collar): max(5%, ATR%) is recommended to Rowan if, in the top ATR% tercile, the lower bound of P(A >= 5%) is above 25%. Otherwise the flat 5% stays.
- Q4: the sensitivity runs add stop_slippage_bps at the mean and at the 90th percentile of min(A, 5%) (verdict period, broad universe), beside the 2x check.
- 5 minutes and 15:40 ET are not set by daily bars; there is no rule for them.

**D2. IBKR auto-cancel causes inside holds (Q1, N1). Blocked until a free corporate-action source exists.**
- The same signals, paths and periods as D1. A hold runs from the session after entry to the exit session.
- Events: a split or stock distribution; a cash distribution above 3% of the previous close (IBKR's exact test is UNVERIFIED); a special dividend, as the source labels it; a spin-off.
- Counts: the share of holds with at least one event. For non-split events: m = the distribution / previous close, or the source's spin-off value share; L = the trail level; L' = L x (1 - m). A fair-value sale is open <= L and open > L'. A same-morning real stop-out is open <= L'.
- N1 rule: if the upper 97.5% bound of fair-value sales is under 1 in 200 holds, option B and a PARITY line are enough, and nothing else is done.
- Q1 rule: X stays 0 unless Gate D passes for the rules as traded, the lower bound of fair-value sales is above 1 in 100 holds, and the replacement (a known-factor adjustment in both the simulator and live) is priced in the backtest first.
- Step 1's identification share is not measured on history. S17 logs each IBKR cancel with what step 1 found.

**Caveats on every number:** survivorship (current listings only, so crashes are under-counted and the bounds err low); price-only; split basis; the volume caveat (VH_COMMON); the SI2601 list is hand-picked (hindsight).
<!-- design:end -->

### Changes (dated; the hashed block above is unchanged, so its SHA-256 still matches)

- **2026-11-20, D1** (Juno's S13-P02 review P2-5; entered by Rowan, `"by": "rowan"`, at the lead's request; **Quinn confirms or replaces it before any run**; no data has been seen, since none is in this container). When a local session copies the block into `docs/studies/S13-P02_STOPCHECK_PREREG.md` (PROTOCOL §1), this entry goes under that file's "Changes" with the same date, so the copied block keeps its hash.
  1. **Estimand.** The block's unit, "one value per signal week (that week's share of stop-through sessions meeting the condition)", averaged by `week_bootstrap`, counts each week once whatever its number of events. Stop-through sessions cluster in sell-off weeks, the tail R1 is meant to bound (Juno's toy case: 100 weeks with one event and no miss, and one week with 50 events and 20 misses, give a pooled share of 13.3% but a mean of weekly shares of 0.40%, so R1 would keep 20%). Changed to PROTOCOL §1's form: the **event** (one stop-through session) is the unit, clustered by signal week. Each rule reads the **pooled share** (events meeting the condition ÷ all stop-through sessions in its population), and its 97.5% interval comes from a moving-block bootstrap over signal weeks (block 4), resampling each week's pair (events meeting the condition, events) and recomputing the pooled ratio. `week_bootstrap` as built averages one value per week, so the run needs a ratio form of it, added with a known-answer test before the run (Quinn, or Kai on his request). Q4's mean and 90th percentile of `min(A, 5%)` are over events too.
  2. **Populations** (one look per rule): **R1** reads the broad universe, all ATR% terciles together, verdict period; **R2** reads the broad universe's top ATR% tercile (cut points from the design period), verdict period; **Q4** reads the broad universe, all terciles, verdict period (as the block says). SI2601's figures and the other terciles are reported, descriptive only, and no rule reads them (ADR-013: the studies test on the broad universe; the SI2601 list is hand-picked).
  3. **Bounds.** "The share of first attempts that miss is at most P(A ≥ collar)" and "a limit that is never re-priced misses the whole session at most P(B ≥ collar)" hold only when the delayed reference is at or below the open. If the price rose after the open, a miss is possible with A under the collar. Both are relabelled **approximate**. C's bound for the last call holds as written (the reference is at most the high), and so does the fill's shortfall bound, `min(A, collar)`.

## Operator-reserved points (requirements §8): flagged, not assumed

1. **The collar and schedule values in LIVE**: the four stop-fired knobs, and the ATR multiplier if R2 adopts it. They set the worst price of a protective sale with real money, so they count as "every risk number for real money".
   - The team may set them for PAPER ("paper settings inside §7").
   - Agreed with Remy: list them in the pre-test readiness report before S16 (ADR-012), on a card with `needs_reply: true`. Atlas decides when.
2. **Paid data**: if the only dividend or spin-off source, or the only 1-minute bars, cost money, buying them is the operator's call (D5, D6). I do not recommend it: option B needs no dividend data for stops, and D1 runs on the daily bars already stored.
3. **Not §8 subjects:** X = 0 (no number, no spending) and option B (a rule inside the requirements, for Juno's review). Option B changes what a live stop does on a large dividend, so the readiness report should state it; no decision is asked.

## Routing (one owner each)

| Item | Owner |
|---|---|
| Rule P: X = 0 text; l.374 becomes "no adjustment" (option B); keep the optional upward ratio | Rowan (ARCHITECTURE §5.2, ADR-018 rule 4) |
| QN1: the ratchet and high-water rule stated in S13's ratchet design; a fake-broker or engine test of the worked example | Rowan (text); Kai (S13-P09 test) |
| The PARITY.md dividend line (draft above) | Rowan |
| Pre-open re-place at the old price under X = 0 (with N2) | Rowan; Juno checks it against M2 |
| Free dividend and spin-off source (`ADJUSTED_LAST` against `TRADES`, or another); free 1-minute bars; LULD handling of out-of-band sell limits; IBKR's order-efficiency rule; DAY limits in the closing auction | Sage (local session) |
| Run D1 when the store is available; D2 when a source exists; Q4's slippage values into the sensitivity runs | Quinn (local session) |
| The readiness-report card for the LIVE values | Atlas; Piper keeps it in "Your decisions" |

## What this note does not claim

- No profit, no validation and no readiness. The knob values stay PROPOSED and UNVERIFIED until D1 and the S17 paper runs.
- The rates in the "expected dollars" reading are earlier measurements on 21 hand-picked names, not re-run here. They show the sign and size of the trade-off, not a forecast.
- Paper fills are simulated, so paper proves the plumbing of the stop-fired paths, not their prices.

## Reproduce

Run from the repo root with `PYTHONPATH=. .venv/bin/python` (2026-11-20; output as in the tables above):

```python
import datetime as dt
from dataclasses import replace
from decimal import Decimal as D
from velocity.engine.costs import Schedule, cost, minimum_always
from velocity.engine.fills import Side

DAY = dt.date(2026, 11, 20)
POS = [(10, D("15"), None), (30, D("5"), None), (7, D("10"), D("0.05")), (4, D("10"), D("0.08")), (3, D("10"), D("0.12"))]
for q, p, c in POS:
    f = {b: cost(Side.SELL, q, p, DAY, replace(Schedule(), slippage_bps=b, stop_slippage_bps=b), stop=True).total
         for b in (D(10), D(20))}
    f_rent = f[D(10)] + cost(Side.BUY, q, p, DAY).total
    f_risk = cost(Side.SELL, q, p, DAY, minimum_always(Schedule()), stop=True).total
    m = q * p * D("0.90") * c if c else None              # skipped stop-out, worst case, open 10% under the close
    floors = [q * p * k for k in (D("0.05"), D("0.20"))]  # worst extra price at the 5% and 20% collars
    one_atr = q * p * c / 3 if c else None                # an ATR-scaled first collar's worst case under D18
    print(q, p, f, f_rent, f_risk, m, floors, one_atr)
print(D(95) * (1 - D(10) / D(103)), D(93) * D("0.995") - D("0.01"))  # QN1: 85.78 passes P (<= 92.52)
```

## 2026-11-20, second pass: Quinn confirms the items left open after Rowan's third pass

- **By:** Quinn (`"by": "quinn"`). Documents only: no order, no IBKR connection. Research, not investment advice. The text above is unchanged; this section answers the Quinn row of ARCHITECTURE §9's "Still open" table.
- **Read:** Rowan's third pass (`bf2af5b`): ARCHITECTURE §5.2 rule P step 1 (the scale anchor, (i), the fallback), step 3 (the suspected reverse split), "The restatement check at each daily pull", the §5.4 rows (case B′, inconsistent anchors, "Case C with the anchors failed"), §9; ADR-018 rule 4. Juno's P1-1, P2-1, P2-5, R2-2, R2-7 and R3-2 (`docs/reviews/S13-P02_REVIEW_2026-11-20.md`). Code: `velocity/data/corporate.py` (`pull_side`, l.53-70), `velocity/data/sources/ibkr_history.py` (l.101-103), `velocity/studies/stats.py` (`week_bootstrap`); PROTOCOL §1.
- **Still no data here:** no price store and no corporate-action table in this container. Every rate below that is not arithmetic or cited is UNVERIFIED. The counts that would settle them are designed in D3 below, hashed before any data.
- **The cited base rates** were read through search-engine summaries. This container's network allows search but not those hosts, so the pages were not opened, and each figure is UNVERIFIED in detail until a local session reads it.
- **Status:** PROPOSED until Juno's check. Rowan writes the text changes into ARCHITECTURE §5.2 and §5.4, ADR-018 rule 4 and DATA_CONTRACTS. This pass edits only this note and §9's Quinn row.

### Summary

1. **Anchor tolerance, one tick: confirmed.** Its exact form is half a tick of rounding on each price: one predicate for all of step 1 and the restatement check, computed in Decimal. One sharpening: the reverse split's quantity cap must use an exact fraction. Decimal division floors 30 shares on a 1:3 split to 9, not 10 (PROVEN arithmetic).
2. **The restatement check's one tick: confirmed for PAPER.** The open risk is timing, not the tick. If IBKR's evening close is not final when Velocity pulls it, the check fires nearly every evening and the ratchet never raises (INFERRED; frequency UNVERIFIED). D3 T1 measures this before S13 fixes the pull time. If revisions are frequent, the pull moves later and the tick stays.
3. **The 1.5: kept** (INFERRED).
   - To miss a reverse split, the line needs a 1:2 split whose first trade is at least 25% down, or a 1:3 at least 50% down. Larger ratios cannot be missed in practice.
   - A false suspicion needs a first trade 50% up on a morning when IBKR has cancelled the stop. Every other cancel cause lowers the price.
   - √2 was considered and not taken. The base rates are cited, and they are UNVERIFIED for this universe (D3 T2).
4. **R3-2's fallback: confirmed, and sharpened.** The minimum also takes the newer anchor's stored close, read as of `P`'s close, which `pull_side` puts on the stop's scale. This closes the case where both closes of `P` are already restated, and it covers a missing stored bar of `P` (INFERRED from the code's convention).
5. **P2-1's correction: confirmed** (PROVEN, derivation and re-run). My first-pass bullet was wrong for a capped ratio: the worst extra loss is `min(X, cushion)`.
6. **P2-5's D1 change: confirmed**, with two clarifications before any run (Change 2 below): the bootstrap frame, and R2's tercile cut points.

### 1. The anchor tolerance (P1-1): confirmed, with its exact form

- **The predicate** (PROPOSED; for Rowan to write once, with every use pointing to it): `agrees(a, b, r)` holds when `|a − r × b| ≤ (t / 2) × (1 + r)`.
  - `a` is Velocity's stored close, `b` IBKR's re-read close, `r` a candidate ratio. `t` is the price grid of a close: $0.01 at $1 and above, $0.0001 below.
  - It is the interval test "each price is off by at most half a tick" (PROVEN arithmetic).
  - Two anchors "give the same ratio" when one `r` agrees with both: their windows overlap.
  - Computed in Decimal from the stored values, never in float.
- **One predicate everywhere.** With `r` = 1 the predicate is `|a − b| ≤ t`, which is the text's "agree with IBKR to within a tick". The restatement check's "differs by more than one tick" is its negation. So the anchors' tests (`g` = 1; "neither 1 nor `g`") and the daily check cannot disagree at the edge.
- **`t` is a tolerance on the data, not an order tick.** A contract's order tick may be finer (UNVERIFIED for these names), and a finer `t` would only fail closed more often.
- **What the tolerance can tell apart** (PROVEN arithmetic, script below).
  - The `g` = 1 window is ±0.2% at $5, ±0.1% at $10 and ±0.02% at $50. So at the universe's $5 floor, no ratio more than about 0.4% from 1 is read as `g` = 1.
  - Real split ratios lie much further out. A 2% stock dividend's window at $5 is 1.018 to 1.022. Forward splits are 5:4 and up, and reverse splits 1:2 and down.
  - A one-tick revision passes the `r` = 1 test, so it is never read as a split.
- **Its error falls on one side only** (INFERRED). A revision of more than a tick on one anchor makes the two ratios disagree. The bars then "do not hold together", and (i) fails closed: no pre-open re-place, N2's window, an escalation. It never sells and never loosens a stop. It needs an IBKR cancel to matter, so its rate is the cancel rate times D3 T1's revision rate.
- **If IBKR rounds restated prices more coarsely** than half a tick, or truncates them (UNVERIFIED), a real forward split's two ratios can miss the window, which again fails closed. D3 T1 records how IBKR writes restated prices. If it truncates, the window widens to a full tick on IBKR's price only, as a dated change.
- **Sharpening: the reverse split's quantity cap** (`floor(expected × f)`, step 2).
  - `f` must not come from a Decimal or float quotient. A 1:3 split at a $7.30 close restates to $21.90. Then `Decimal("7.30") / Decimal("21.90")` is 0.333…3, and 30 × that floors to **9**, while the true count is 10 (PROVEN, script below). That is one share under-protected: SC-1-safe, but Invariant S (a) then reads a gap that does not exist.
  - The fix: for the cap, `f` is the fraction with the smallest denominator inside both anchors' windows (a real split's ratio: 1/3 here), and the product is taken in exact rationals.
  - Kai's S13-P09 test: this 1:3 case.

### 2. The restatement check's one tick (R2-7): confirmed for PAPER; the risk is the pull time

- **Confirmed** as the predicate above with `r` = 1. A stored bar counts as restated or corrected when `|a − b| > t`.
- **The open question is how often IBKR's evening close changes after Velocity's pull.** The tick is not the issue.
  - Velocity asks for regular-hours bars (`useRTH=True`, `ibkr_history.py` l.101-103; PROVEN, read), so an after-hours print cannot set the close.
  - Users quote IBKR's API notes saying that official settlement prices are often available only hours after a session closes; those notes are about futures. Users also report that IBKR daily stock bars read soon after the close can be partial, or are corrected later. These are forum reports, not a primary IBKR statement (UNVERIFIED for stocks).
  - So suppose S13's evening pull runs soon after 16:00 ET and IBKR later replaces its close with the official one. Then every evening's check finds yesterday's bar changed, and the ratchet never raises in that `con_id` (INFERRED). That is a parity break, with the stop below the backtest's, and a wider tick would only partly hide it.
- **What changes it** (D3 T1):
  - The pull runs no earlier than the first read time at which bars whose close later moves by more than a tick are at most 1% (upper bound).
  - The tick stays.
  - A wider tolerance comes only if no time before 20:00 ET meets 1%. It would come as a dated change for Juno, because a real restatement must still hold the ratchet.
- **Why 1%** (INFERRED): with 5 to 10 open positions, that is about one hold every 10 to 20 sessions. Each hold costs at most one session's ratchet raise and one message to the operator.

### 3. The 1.5 (P1-2, R2-2, R2-7): kept

The test: after an unknown-cause cancel, a first regular-hours trade of at least 1.5 × `prev_close` (or 1.5 × R3-2's fallback) is a suspected reverse split.

- **When it misses a reverse split** (PROVEN arithmetic). A 1:k reverse split puts the first trade near `k × (1 + r)` times the old close, where `r` is the move after the split. The line misses it only when `r` < 1.5/k − 1:

  | Split | Missed when the first trade is down more than |
  |---|---|
  | 1:2 | 25% |
  | 1:3 | 50% |
  | 1:4 | 62.5% |
  | 1:5 | 70% |
  | 1:10 | 85% |
- **Base rates of ratios and of moves after the split** (cited; UNVERIFIED in detail, see above):
  - Most reverse splits are of stocks priced under $1 before the split (Kim, Klein and Rosenfeld, EFMA 2006 working paper). The studies' universe enters at $5 or more (VH_COMMON; ADR-009's price filter), so a reverse split inside a 20-session hold is itself rare (INFERRED).
  - In a Nasdaq-published sample of higher-priced reverse splits, the average factor was 5× (Nasdaq, 2021). Remy's desk input agrees: most US small-cap reverse splits are 1:5 or larger (`docs/research/S13-P02_REMY_CHOICES_2026-11-20.md`; INFERRED, desk knowledge).
  - The ex-date drop grows with the split factor (Kim, Klein and Rosenfeld, 2006). So the small ratios a 1.5 line could miss are the ones with the smaller drops.
  - One recent 1:10 example fell a further 10.8% on its first post-split day (Lucid, 2025, as reported). That is a first trade near 8.9 × the old close, far above the line.
  - The long-run drift is far too slow to matter for a first trade: about 15.6% below non-splitting peers over the first year (Kim, Klein and Rosenfeld, 2008, 1962-2001).
  - So a miss needs four things at once (INFERRED: each rare): a small-ratio reverse split, in a stock bought at $5 or more, inside a hold, with a first trade at least 25% down, and IBKR's bars and position both still lagging at that trade.
- **What a miss costs** (INFERRED from the text).
  - The upward ratio sizes the stop to the pre-split count until IBKR's position shows the split.
  - Park 10 then reads the fall as `UNEXPLAINED`, and the stop comes down to `min(held, expected)` at once (a send that lowers a quantity never waits).
  - The SC-1 hazard exists only if the stop fires between the re-place and that read.
- **When it fires falsely** (case D): there is no split, and the first trade is 50% or more up on an unknown-cause cancel morning.
  - Of IBKR's cancel causes, only a reverse split raises the nominal price. A forward split, a cash distribution and a spin-off all lower it (INFERRED from the mechanics).
  - So a false suspicion needs independent +50% news on that same morning, such as a takeover at a large premium or a trial result. Its rate for liquid stocks over $5 is UNVERIFIED; D3 T2 (a) counts it on the store.
  - Its cost: no Velocity stop until the operator answers. The old stop is then at least a third below the first trade (95 against 150: 37%).
- **√2 considered, not taken.** √2 ≈ 1.414 is the midpoint in log terms, where price moves are symmetric. With it, a 1:2 split would be missed only below −29.3%, and a false suspicion would need +41.4%. It is not taken for two reasons:
  - no rate shows that trade-off is worth making;
  - 1.5 is also the line step 1 (ii) and (iv) use for a 1:2 split ("nearer `1/f` than 1", in plain ratio terms), so all three tests agree at a 1:2. Moving one line alone would open a band where they disagree.
- **What would change it** (D3 T2): if more than 5% of reverse splits of $5-plus stocks open under 1.5 × the old close (lower bound), the line moves down, within a stated limit on false suspicions.

### 4. R3-2's fallback (no `prev_close`): confirmed, sharpened

- **What it gets right** (INFERRED):
  - With no anchored `prev_close`, (ii) and the upward ratio do not run: there is no scale, so a ratio could size the stop wrongly in either direction.
  - The suspicion test errs toward suspecting. That is the right side. A false suspicion costs time without a stop and an operator question (case D). A missed one can leave a stop for ten times the shares (case C).
- **Why the lower of two closes of `P` works** (PROVEN arithmetic): the two scales differ in one known direction.
  - A reverse split restates prices up, so an old-scale close is the lower one.
  - A forward split restates prices down, so the minimum is on the new scale or below it. The first trade is then under 1.5 × the minimum, and no false suspicion arises.
- **The gap.** Both closes of `P` can already be on the new scale:
  - Velocity's stored close, if IBKR restated before the evening pull (case B's premise; `pull_side` calls that pull "ambiguous");
  - IBKR's re-read close, whenever IBKR's bars show the split.

  The minimum is then a new-scale close, the first trade is about `1 + r` times it, and a 1:10 reverse split is not suspected. This needs the anchors to fail on the same night, so it is rare (INFERRED). But it is the hole R3-2 was written to close, and the text's own rule, never to use the stored close of `P` to find a scale, says why.
- **The sharpening** (PROPOSED). The fallback becomes the lowest of three closes:
  - Velocity's newest stored close of `P`;
  - IBKR's re-read close of `P`;
  - the newer anchor's stored close, read as of `P`'s close (normally `P − 1`'s).

  `pull_side` calls a pull at or before `P`'s close "before" every ex-date from `M` on (`corporate.py` l.53-70). So the third close is on the stop's scale by the code's convention, which is UNVERIFIED at IBKR until S17, as for the anchors themselves. The minimum is therefore at or below an old-scale close, whatever IBKR restated.
  - **Cost:** that close is a session older, so after a rise on `P` the line sits lower against `P`'s close (after +10% on `P`, at about 1.36 × it). This adds false suspicions only on very large first trades, on nights when the anchors have already failed (INFERRED: rare).
  - **It covers a case R3-2's text leaves open:** no stored bar of `P` (a missed evening pull). The other values still give a minimum. A held position with no stored close at all is a store fault, since entry needed ATR(14) from stored bars. The test then fails toward suspecting, and Velocity escalates.
- **Tests.**
  - Juno's "C anchors fail" case is unchanged: the minimum of 100, 97 and about 100 is 97, and a first trade of 1,000 against 97 is suspected.
  - Kai's S13-P09 test adds the gap's case: a 1:10 split; both closes of `P` restated to about 1,000; the anchors failed because one anchor bar was corrected; the newer anchor stored at about 100 as of `P`'s close. Result: suspected, nothing re-placed.

### 5. P2-1: Juno's correction confirmed

- My first-pass bullet ("up to about one cushion ... whatever X is") is wrong for a capped ratio. Juno's correction, entered above by Rowan, is right (PROVEN).
- **Derivation.** This uses log terms, as in the Q1 table: `c` is the cushion, `m` the hidden drop, `n` the news move.
  - The capped stop sits `c + min(m + n, X)` under the last close, and the price sits `m + n` under it.
  - A skipped stop-out needs `n ≥ c` and `m + n < c + X`.
  - If `m + n ≥ X`, the price is `c + X − m − n ≤ min(c, X − m)` above the stop. If `m + n < X`, it is `c` above the stop, and `c` is then below `X`.
  - So the worst extra loss is `min(X, c)`, reached at `m` = 0 and `n` = `c`.
- **Re-run** (script below: 100,000 random cases on Juno's ranges, seed 0):

  | X | Sampled worst | Supremum |
  |---|---|---|
  | 1% | 0.90% | 1% |
  | 3% | 2.76% | 3% |
  | 5% | 4.84% | 5% |
  | 10% | 9.92% | 10% |
  | 20% | 15.0% | 15% |

  Juno's figures (1.00, 3.00, 4.9, 9.9, 15) are sample maxima under the same bound.
- **What it changes.** My Q1 table's M column is the uncapped ratio's worst case: one cushion. For a cap below the cushion, M is at most X of the position. So the cap's case in expected dollars is better than the table shows, as Juno says. X = 0 still stands on its three other reasons: parity, no evidence, and the tail.
- **The lesson** (for my skills list, with Juno's review): derive each rule variant's bound on its own; never carry it over from a neighbouring variant.

### 6. P2-5: confirmed, with two clarifications (Change 2 to D1)

**Confirmed (PROPOSED), all three parts.**
- **The estimand.** The event is the unit, clustered by signal week, and each rule reads the pooled share.
  - This is PROTOCOL §1's form: the trade is the unit, clustered by entry week. It is also the share each stop-fired sale actually faces.
  - My block's mean of weekly shares answered "in a typical week", which down-weights the sell-off weeks R1 exists for.
  - Juno's toy case checks out: pooled, 20 / 150 = 13.3%; the mean of weekly shares, 0.4 / 101 = 0.40%.
- **The populations.** One population per rule, all on the broad universe. SI2601's figures are descriptive only (ADR-013).
- **The bounds.** A's and B's bounds are approximate when the delayed reference is above the open. C's bound and the shortfall bound hold as written.

**Change 2 to D1, 2026-11-20** (Quinn). No data has been seen: none is in this container. When the block is copied, this entry joins Change 1 under "Changes" in `docs/studies/S13-P02_STOPCHECK_PREREG.md`, so the block keeps its hash.
1. **The bootstrap frame.**
   - Every signal week of the period enters the moving-block bootstrap, in calendar order. A week with no stop-through session enters as the pair (0, 0), so a block of 4 is four calendar weeks.
   - A resample with no events is redrawn, and the number of redraws is reported.
2. **R2's tercile cut points.** They are the 1/3 and 2/3 quantiles of ATR% over the broad universe's stop-through sessions in the design period. The verdict period's events are sorted by those fixed cut points.
3. **The known-answer test** for the ratio bootstrap includes Juno's toy case (pooled 13.3%). It runs before the run (Quinn, or Kai on his request).

### D3: counts for rule P's thresholds (fixed before any data; descriptive, no edge claim)

Fixed 2026-11-20 by Quinn, before any data was seen: none is in this container.
- **Hash:** SHA-256 `767a653567d611eeb25d4ca1b6d69f11521bc3e1599d9757173c740fe427246a` (the block between the two markers, markers included: 8 lines).
- **Recompute:** `sed -n '/^<!-- design-d3:start -->$/,/^<!-- design-d3:end -->$/p' docs/research/S13-P02_QUINN_CHECKS_2026-11-20.md | sha256sum`.
- **Before any run,** a local session copies this block unchanged into `docs/studies/S13-P02_STOPCHECK_PREREG.md`, beside D1 and D2, and records the hash in the package's backlog note (PROTOCOL §1).

<!-- design-d3:start -->
**D3. Base rates for rule P's thresholds (P1-1's one-tick tolerances; the 1.5).**
- T1 (the tolerances). Names: the US-listed SI2601 names in `docs/research/DATA_COVERAGE_2026-10-12.csv`, plus every `con_id` S17 paper holds. Reads: IBKR's daily `TRADES` bars (useRTH) for the three latest sessions, read-only, at 16:15, 17:00, 18:00 and 20:00 ET and at 08:00 ET the next session, for at least 10 sessions (a local session: Sage or Vera); then every evening check S17 runs. Measure, for each read time: the share of (con_id, session) bars whose close at any later read differs from that read's by more than one tick (|a - b| > t; t = $0.01, or $0.0001 under $1). Bars where two sessions move by one ratio (a restatement) are counted apart. Also recorded: how IBKR writes restated prices (decimals; rounded or truncated). Unit: the bar; 95% interval from a bootstrap over sessions.
- T1 rule: the one tick stays. The evening pull runs no earlier than the first read time whose upper bound is at most 1%. If no read time up to 20:00 ET meets 1%, Quinn proposes a change to the check as a dated change for Juno's review; a real restatement must still hold the ratchet.
- T2 (the 1.5). (a) D1's broad universe, signals and periods (verdict period, run once): the share of stock-sessions whose open is at least 1.5 times the previous close (also 1.3, 1.414 and 2, descriptive). The bars are split-adjusted, so a split shows no gap. Unit: the stock-session, clustered by signal week (block 4); 95% interval. (b) Blocked until a free corporate-action source exists (D2's): among reverse splits of stocks whose close the session before the ex-date is at least $5, the split ratios, and the share whose ex-date open is under 1.5 times that close (old scale). Unit: the split, clustered by ex-date week; 95% interval.
- T2 rule: 1.5 stays unless (b)'s lower bound is above 5%. Then Quinn proposes the highest line at which (b) misses at most 5%, if (a)'s upper bound at that line is at most 1 in 10,000 stock-sessions; otherwise 1.5 stays, and the miss rate goes to Remy and Juno as a known gap.
- Caveats: as D1's (survivorship, price-only, split basis, the volume caveat, the hand-picked SI2601 list). T1 reads the paper account's data, the same feed as LIVE's (UNVERIFIED that they match).
<!-- design-d3:end -->

### Sources (second pass; read through search summaries, see above)

- Kim, Klein and Rosenfeld, EFMA 2006 working paper: https://www.efmaefm.org/0efmameetings/EFMA%20ANNUAL%20MEETINGS/2006-Madrid/papers/568563_full.pdf
- Kim, Klein and Rosenfeld, "Return performance surrounding reverse stock splits: can investors profit?", *Financial Management* 37(2), 2008: https://ideas.repec.org/a/bla/finmgt/v37y2008i2p173-192.html ; NYU Stern summary: https://stern.nyu.edu/experience-stern/news-events/professor-april-klein-s-joint-research-reverse-stock-splits-spotlighted
- Nasdaq, "The impact of reverse splits on low-priced stocks", 2021: https://www.nasdaq.com/articles/the-impact-of-reverse-splits-on-low-priced-stocks-2021-10-28
- Lucid's 1:10 reverse split, 2025 (journalistic): https://www.fool.com/investing/2025/09/17/lucid-stock-buck-trend-reverse-split-invest
- IBKR daily bars read soon after the close (user forums, not primary): https://wealth-lab.com/Discussion/Streaming-vs-Historical-Data-in-IB-9379 ; https://forum.ninjatrader.com/forum/ninjatrader-7/platform-technical-support/15431-daily-close-prices-are-not-correct-when-using-ib-as-datafeed

### Reproduce (second pass)

Run from the repo root with `.venv/bin/python` (2026-11-20; output as quoted above):

```python
import math
import random
from decimal import Decimal as D
from fractions import Fraction as F

def extra(c, m, n, X):                        # P2-1: a capped ratio's extra loss on a skipped stop-out
    op = (1 - m) * (1 - n)                     # last close = 1; hidden drop m, news drop n
    stop = (1 - c) * max(op, 1 - X)            # the old stop moved down by the ratio, capped at X
    return (op - stop) / op if n >= c and op > stop else 0.0

rng = random.Random(0)
for X in (0.01, 0.03, 0.05, 0.10, 0.20):
    worst = max(extra(rng.uniform(.02, .15), rng.uniform(0, .30), rng.uniform(0, .30), X) for _ in range(100_000))
    print(X, round(worst, 4), max(extra(c / 1000, 0.0, c / 1000, X) for c in range(20, 151)))

def window(a, b, t=D("0.01")):                 # the anchor predicate: half a tick on each price
    return (a - t / 2) / (b + t / 2), (a + t / 2) / (b - t / 2)
print([window(p, p) for p in (D(5), D(10), D(50))], window(D("5.00"), D("4.90")))
print(math.floor(30 * (D("7.30") / D("21.90"))), math.floor(30 * F(D("7.30")) / F(D("21.90"))))  # 9, 10
print([(k, 1.5 / k - 1, 2 ** .5 / k - 1) for k in (2, 3, 4, 5, 10)])  # the 1.5 and sqrt(2) miss lines
```
