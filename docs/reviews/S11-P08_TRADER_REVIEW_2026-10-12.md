# Senior trader's review: the fill rules and the decision seam (S11-P08, 2026-10-12)

- **By:** 🎯 Remy (senior trader). Reviews only; Remy never places an order.
- **Reviewed:**
  - `velocity/engine/fills.py` and `velocity/engine/costs.py`;
  - the `Leg` and `Proposal` types in `velocity/orchestrator/types.py`;
  - D18's limits as encoded in `velocity/risk/ceiling.py`: $300 total, at most $150 a position, $5 planned loss a trade, halts at $15 a day and $50 in total.
- **Data used:** the 21 SI2601 US names' daily bars (`~/velocity-data/bars.duckdb`) and their SEC earnings-release times (8-K item 2.02, `fundamentals.duckdb`).
- **Labels:** PROVEN (code, arithmetic, or a measurement whose method is below), INFERRED, PROPOSED, UNVERIFIED.

## Verdict
The fill rules are conservative where it matters:
- a touch is not a fill;
- a gap fills at the real open, never at the stop;
- when one bar reaches both, the stop fills before the target.

Six gaps remain between the backtest and the way small US stocks trade. Two of them matter most for the $300 test:
- an earnings gap can cost more than the daily halt in one move;
- IBKR's $1 minimum commission takes a large share of a $5 planned loss.

## Findings
| # | Severity | Finding | Fix | Owner |
|---|---|---|---|---|
| 1 | P1 | **Earnings gaps exceed D18's planned loss.** On a $150 position, a 10% gap is $15 (the whole daily halt, 3 times the $5 planned loss). The worst earnings gap measured, −33%, is $49.50, nearly the whole $50 total halt. | Until S11-P05's study says otherwise, the default is fail closed: no new entry in the sessions before a scheduled earnings release, and no holding through one. S11-P05 runs before S11-P03's rules trade in paper. | Sage and Quinn (S11-P05); Rowan (S11-P03) |
| 2 | P2 | **The $1 minimum commission at D18 sizes.** $150 at $5 a share is 30 shares: commission $1.00 a side, 0.67% (IBKR Fixed: $0.005 a share, $1 minimum, 1% maximum). Round trip with 10 bps slippage a side: about $2.30, **46% of the $5 planned loss** (PROVEN arithmetic, `costs.py`). | VH studies report results at $150 positions as well as paper sizes. Sizing (S12-P03) refuses a trade whose round-trip cost is above a set share of its planned loss (PROPOSED knob, for example 25%). | Quinn; Kai (S12-P03) |
| 3 | P2 | **Stop and spread slippage on cheap stocks.** A flat 10 bps a side is below half a tick on low-priced names: at $2.00 a $0.01 tick is 50 bps, so half a spread is 25 bps (PROVEN arithmetic). A triggered stop is a market order and pays the spread; after a trading halt (LULD) it can fill far from the stop (INFERRED). | Cost model: slippage at least half a tick a side. A separate stop-slippage setting for sensitivity runs. Paper (S17) measures trigger against fill. | Kai (cost model); Quinn (sensitivity) |
| 4 | P2 | **Trailing stops differ live.** The backtest trails from closes, from the next session. IBKR's native TRAIL order trails every tick, so a live stop would sit higher and fire more often than the backtest (INFERRED from IBKR's order type; PROVEN for the backtest by `fills.py`). | Never use IBKR's native TRAIL. Trail by amending the resting GTC stop after each close, which is the backtest's rule; the amend path exists (S04-P09). | Rowan (S11-P03, S13) |
| 5 | P3 | **Market-on-open size.** `PARTICIPATION` caps an order at 10% of the *day's* volume. A market-on-open order trades in the opening auction, often a small part of a thin stock's day (INFERRED). At paper size ($300,000, `config/paper.toml`) this can overstate fills. | Cap opening orders at a smaller share of average volume (PROPOSED knob), or use limit entries on thin names. | Quinn |
| 6 | P3 | **Halts and corporate actions** (UNVERIFIED). An entry sent while a stock is halted waits for the reopen auction. IBKR may cancel or adjust resting orders on a split or symbol change. | S13: no entry while IBKR reports the stock halted. Sage checks IBKR's corporate-action order handling. S14 reconciliation finds a missing stop after any corporate action. | Rowan (S13); Sage; S14 |

## Evidence for finding 1: overnight gaps, earnings sessions versus the rest
**Method.** A gap is the session's open over the previous close, minus 1, from IBKR's split-adjusted daily bars. An earnings session is the first session whose 09:30 New York open comes after an 8-K item 2.02 acceptance time.

| Sessions | n | Median absolute gap | Gap down ≥ 5% | Gap down ≥ 10% | Worst |
|---|---|---|---|---|---|
| Earnings, all 21 names | 943 | 1.54% | 10.82% | 5.30% | −33.0% |
| Other days, all 21 names | 58,804 | 0.51% | 0.85% | 0.20% | −42.7% |
| Earnings, 9 small and mid caps | 245 | 3.04% | 21.63% | 13.47% | −33.0% |
| Other days, 9 small and mid caps | 15,789 | 0.90% | 1.94% | 0.54% | −42.7% |

The 9 small and mid caps are ABUS, AIRO, ARRY, CODX, DFLI, PACB, SMR, SPWR and UMAC.

**Reading (INFERRED).**
- For the smaller names, about **1 earnings session in 7 opens 10% or more lower**, against about 1 day in 185 otherwise: 25 times as often.
- The other-days tail is real too (the −42.7%), so a gap stop never guarantees the planned loss. Earnings dates are the one tail risk we can see coming.

**Limits.**
- The 21 names are the hand-picked SI2601 set, so hindsight and survivorship bias apply: delisted names are missing.
- Release times come from EDGAR acceptance, and a release made during market hours is counted at the next open.
- This is a description, not a pre-registered test. S11-P05 pre-registers the policy study.

**Reproduce.** For each security, read the newest bar per session from `daily_bar`. Read the `EARNINGS` events (`epoch_us(known_at)`) from `sec_event` for its CIK (`docs/research/SEC_COVERAGE_2026-10-12.md`). Mark each event's reaction session, then compute the gaps.

## Playbook draft for S11-P03 (PROPOSED; every number is a knob that Quinn's studies set: VH-02 exit shape, VH-03 entry level)
1. **Decide after the close; send for the next session.** Entries are DAY limit orders. Market-on-open only for liquid names under finding 5's cap.
2. **Entry level:** inside the report's entry zone, re-checked against the latest close and ATR. Never above the prior close plus a set number of ATRs: no chasing a gap. An order that the open gaps past simply does not fill.
3. **No entry:**
   - in the earnings blackout (finding 1);
   - while the stock is halted;
   - when the round-trip cost is above the share of the planned loss set in finding 2;
   - when the report is stale or provisional (S12-P06).
4. **Protective stop at once after the entry fill.** It is a GTC STP sell at whichever is tighter of the report's invalidation level (when below the entry) and entry minus k ATR. Size from that distance under D18 (S12-P03). The stop is never moved down.
5. **Trail by amendment only,** after a close (finding 4).
6. **Exits:**
   - a GTC sell limit at the target;
   - a time stop after N sessions without progress (MOO);
   - out before earnings unless a study allows holding (finding 1).
7. **A gap through the stop is booked as it happened** (the open). The daily and total halts count money net of fees (S12-P05).
