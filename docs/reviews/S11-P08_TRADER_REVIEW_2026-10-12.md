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

## DATED REVISION 2026-11-10: playbook after the VH verdicts and Juno's review (PROPOSED)

- **By:** 🎯 Remy. Status: **PROPOSED** until Juno reviews. This answers must-fix 1 and must-fix 3 of `docs/reviews/S11-P08_REVIEW_2026-10-15.md`. The 2026-10-12 text above stays as written; where this revision differs, this revision wins.
- **Sources checked today:** `velocity/engine/fills.py:100-117`; `docs/VELOCITY_REQUIREMENTS.md` OR-1, OR-3, OR-4 (lines 44-47); `docs/studies/VH02_RESULT_VERDICT_2026-10-14.md`, `VH03_RESULT_VERDICT_2026-10-14.md`, `VH06_VERDICT_READING_2026-10-15.md`; `docs/DECISIONS.md` ADR-017 rule 5 (line 487) and ADR-019 (line 551); `docs/ARCHITECTURE.md` Invariant S (b) (line 333). No new measurement was made.

### Playbook items 1 and 2: entry (replaces the 2026-10-12 items 1 and 2)
- **Entry = the next open, capped.** VH-03 FAILED (`VH03_..._VERDICT:16`), and OR-4 forbids a "right level" rule that has not beaten the next open. So the report's entry zone is not an entry rule. (PROVEN: verdict file.)
- **Every entry is a limit order, in PAPER and in LIVE** (OR-1: a BUY comes with a limit price). No market-on-open entry. Paper runs the contract live will use. (PROPOSED: Juno must-fix 1.)
- **Limit <= decision close + a set ATR multiple.** The multiple is a knob; Quinn sets it with the cost of the skipped gap-ups measured as in VH-06 (OR-4). (PROPOSED.)
- **Size from the limit, never from the close.** Position value, the D18 $150 cap and the $5 planned loss are all computed at the limit, the worst price the order can fill at. (PROPOSED.)
- **"Simply does not fill" is wrong for a DAY limit.** If the open gaps past the limit, the order can still fill later in the session at the limit when price trades through it: `fills.py:103-106` (PROVEN for the backtest); same at IBKR (INFERRED). Plan for that fill. If S13 sent an opening-only limit, the backtest would no longer match it (parity). (PROPOSED: decide which one before S11-P03.)
- **The old item 1's cap on market-on-open volume** (finding 5) no longer applies to entries. It still applies to TRIM and exit MOO orders.

### Playbook item 4: the stop (replaces the 2026-10-12 item 4)
- **No SI2601 invalidation stop.** No study backs it, and SI2601's levels are advisory (AGENTS.md). Its invalidation level is an agree/disagree flag only. (PROVEN: rules; INFERRED: no study found.)
- **Stop = the 3xATR trail that VH-02 tested (arm A).** It is a risk control, not an edge: VH-02's primary verdict is INCONCLUSIVE, +0.04% a week against hold (-0.39% to +0.59%). (PROVEN: `VH02_..._VERDICT:10,18`.)
- **Sent with the entry, as the bracket's GTC STP child** (ADR-017 rule 5, `DECISIONS.md:487`), so there is no unprotected gap between fill and stop. It works only for shares filled; partial-fill behaviour is V13-05 (UNVERIFIED until S17).
- Trail by amend only, after a close, never lowered (unchanged from item 5).

### Playbook item 6: exits (replaces the 2026-10-12 item 6)
- **No fixed target by default** (OR-3). VH-02 arm B (+10% / -5% bracket) did worse than holding: -0.71% a week, interval -1.40% to 0.00%, p = 0.051. (PROVEN: `VH02_..._VERDICT:10`.)
- **Time stop: unstudied.** "N sessions without progress" has no study. VH-02's arm A used a flat 40 sessions, which is a different rule. Any time-stop rule needs a pre-registration first. (PROVEN: absence in the VH-02 design; UNVERIFIED that no other study covers it.)
- **Any target or time exit goes in the stop's OCA group**, quantity <= held (Invariant S (b), `ARCHITECTURE.md:333`). Exit legs are MOO or LMT only (Juno should-fix 3).
- **Earnings: window of 21 sessions, and sell before the release.** The 21-session blackout cut trades hit by a 10%+ earnings gap by 93.2%; selling before the release cut them by 85.8% (`DECISIONS.md:551`). VH-06's verdict is INCONCLUSIVE, so this is **PROPOSED**, PROVEN on the broad research universe and INFERRED for SI2601's names. ADR-019's interim window of 10 removes only about half of the hits (`VH06_VERDICT_READING:30`).

### Two rules added (no new item numbers)
- **No entry when one share costs more than the position cap.** Fail closed, in sizing and in risk. (PROPOSED; Juno cites S16's open task, see below.)
- **At most 2 positions** (D18; Juno must-fix 3). Not re-checked against `ceiling.py` today.

### Routing of this revision (one owner each)
- Quinn: the ATR multiple, the gap-up skip cost, and the opening-only or DAY-limit choice (S11-P03, S12-P03).
- Kai: risk vetoes a LIVE entry that has no price bound (S12-P02).
- Rowan: the bracket child with the entry, and exit legs MOO or LMT only (S11-P04, S13).

### Not verified today
- Juno's pointer to the S16 task for the one-share rule (`backlog.json:5948`) and her pointer to Invariant S (b) at `ARCHITECTURE.md:312` do not match the current files. Invariant S (b) is at line 333. I found no S16 task for the one-share rule, so it is a new rule, not a cited one.
- "At most 2 positions" was not re-read in `velocity/risk/ceiling.py` today.
- Gap counts and the "25 times" figure are not re-run; they stay as in Juno's review and S11-P05.
