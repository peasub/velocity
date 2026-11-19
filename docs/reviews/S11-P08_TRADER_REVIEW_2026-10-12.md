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

## DATED ADDENDA 2026-11-10: Juno's should-fix S1, S2, S5, S6 and S7 (PROPOSED until Juno reviews)

- **By:** 🎯 Remy. Doc-only. The text above stays as written; where an addendum differs, the addendum wins. Sources: `docs/reviews/S11-P08_REVIEW_2026-10-15.md`, `docs/reviews/S11-P05_REVIEW_2026-10-13.md` (lines 48-61), `docs/research/VOLUME_UNITS_2026-10-14.md`, `docs/research/DATA_COVERAGE_2026-10-12.csv`. The price store (`~/velocity-data`) is not in this container, so **no gap count was re-run today**.
- **Not done here (other owners):** S3 (Rowan, Kai), S4 (Kai, Vera), S8 (Atlas), the Orchestrator/risk code, and Quinn's and Sage's parts of S2 (the cost-share setting; settling IBKR's rule).

### S1: addendum to finding 1's evidence
- **Release times are late for 9 names.** The method read stored `known_at`. For ABUS, CODX, DFLI, ETN, PACB, PODD, RTX, SMR and VRT that time is 4-5 hours late (S11-P05 F1; PROVEN there). A pre-market release can be marked one session late. The bias slightly understates the risk.
- **The small-cap row, restated.**
  - n = 245 reproduces, and so does 21.63% down 5% or more (PROVEN, S11-P05).
  - Down 10% or more reproduces as **13.06% (32 sessions), not the 13.47% (33) stated above**; one event apart.
  - With corrected release times it is **13.9-14.3%**, 26.7-27.8 times the other days (PROVEN in S11-P05 for the corrected counts; the correction itself is Quinn's/Rowan's `release_time` fix, PROPOSED).
  - The "25 times" in the Reading is a point estimate (24.9x). Its 95% interval is about 17-37x, not clustered by stock (INFERRED, Juno). The conclusion survives the low end.
- **The 21 names** are the 23 US names in `DATA_COVERAGE_2026-10-12.csv` minus ATLX and TLX, which have no 8-K item 2.02 (Juno's reading; the list is INFERRED by me from the file): LHX, HII, RTX, LNG, VG, ETN, PWR, VRT, ABUS, AIRO, ARRY, CODX, DFLI, PACB, PODD, SMR, SNDK, SPWR, TMDX, UMAC, SRE.
- **Denominators** reconcile exactly (PROVEN, Juno): 943 + 58,804 = 59,747 and 245 + 15,789 = 16,034, every session after a name's first counted once.
- **1,005 releases became 943 sessions (255 became 245).** I did not record why and cannot re-run it without the store. UNVERIFIED. Likely causes (INFERRED, not tested): two releases mapping to one session, and releases before a name's first bar or after its last.
- **Still open (UNVERIFIED):** whether the -42.7% "other day" is a shifted earnings reaction or an unadjusted corporate action; the rows other than the small-cap row were not reproduced. Needs the store.
- **ADR-019's context still quotes 13.5%.** Correcting it is a dated ADR note, for Atlas or Quinn to route; not edited here.

### S2: finding 2's scope (replaces the unscoped "46%")
- **The 46% holds only for positions of $100 to $150 of value** (PROVEN arithmetic: $2.30 round trip, $2.31 after the TAF holiday, against $5; Juno's `costs_check.py` equals `costs.py`). From $100 up, the $1 minimum applies.
- **Under $100 of value, `costs.py` charges 1% of value, not $1** (pinned in `tests/velocity/test_trader_review_s11p08.py`). The share then varies with the stop: 39% at a 3% stop, 30% at 5%, 17% at 8-10% (on a $10 stock; PROVEN arithmetic, Juno).
- **IBKR's own rule when 1% of value is below $1 is UNVERIFIED.** Research 10 §3.3 quotes "$1 minimum, 1% maximum" but not which wins; IBKR's page is blocked from the cloud. If the $1 minimum always applies, the share stays near 41-44%. Sage owns settling it (a paper order under $100 in S17, or IBKR's page read from a local session). Quinn owns the setting; no value for the 25% knob until the rule is settled.
- **D8's note** ("each buy and each sell costs at least $1") is true only if the $1 minimum applies under $100 of value. UNVERIFIED until the same check.
- **Sizing consequence (PROVEN arithmetic):** D18 counts the $5 after costs, so a $150 position needs a stop within about 1.8% of the entry; wider stops give smaller positions.

### S5: finding 5 (volume), citing S08-P10
- **The stored volume is IBKR's round-lot count, not the tape.** For $5-$250 stocks, Nasdaq's share volume is about **2.2 times** the stored IBKR volume (median of medians 2.176, range 0.671-2.691; $0-$5 band: 1.326, range 1.043-1.504). PROVEN on 48 stocks, September-October 2026 (`VOLUME_UNITS_2026-10-14.md:71-75`, S08-P10). The cause is odd lots left out of IBKR's bars (PROVEN for the rule, INFERRED for IBKR's use of it).
- **Effect on `fills.PARTICIPATION`.** `fills.py:28, 91-92` cap an order at 10% of the stored volume. For most SI2601 names that is already well under 10% of the real day (PROVEN for the code; the size of the gap is the S08-P10 sample). The shipped conversion `velocity.data.volume.shares` reads 1.04-2.69 times below the tape and no stock was overstated in that sample (PROVEN, `:109`). The note itself says the fill cap still reads the stored number (`:99`).
- **Rule for the opening-order cap (PROPOSED, Quinn):** read volume through `velocity.data.volume.shares`, and treat the result as a floor on the tape, not the tape. Whether `SimExecutor` today reads the converted or the raw number was not re-checked today (UNVERIFIED). The opening auction's own share of a day's volume is still UNVERIFIED (finding 5 stays INFERRED on that point).

### S6: finding 6, evidence labels
- **Corporate actions that cancel resting orders: PROVEN as quoted.** ADR-017 evidence 6 quotes IBKR: GTC orders are cancelled on splits, stock distributions, dividends over 3% and special dividends. Already designed: ARCHITECTURE §5.2 rule P and §5.4. The "UNVERIFIED" label in finding 6 was too weak for this part.
- **UNVERIFIED:** how IBKR treats a resting order across a symbol change; what happens to an order sent into a halt (the reopen-auction wait is INFERRED from how LULD halts work, not tested at IBKR).
- **UNVERIFIED (new):** whether Velocity can see that a stock is halted on free delayed data. S13's market-data task must test it (Rowan). If it cannot, "no entry while halted" cannot be built as written.
- **Routing:** "no entry in a halted stock" has one owner, Rowan (S13). Finding 6's "S14" is a sprint, not an owner (S8, Atlas).

### S7: finding 4, closed for protective stops
- **Closed in design for protective stops** (PROVEN: `docs/PARITY.md:16,19`; `velocity/broker/types.py:98-99` refuses a protective TRAIL). The trail moves by amending the resting GTC stop after a close (ADR-017 rule 6).
- **"The amend path exists (S04-P09)" was too strong.** Only the Protocol and its fake exist (`velocity/broker/writer.py`, `fake.py`); S04-P09 was still in REVIEW at Juno's check, and `IbkrWriter.amend` comes in S13 (PROVEN, Juno; not re-read today).
- **Still open for exit legs (not closed):** `OrderIntent` accepts purpose EXIT with a TRAIL, and an exit leg can be a stop or trail (Juno S3; Rowan, Kai).
- **Residual live difference (INFERRED):** an amended stop moves once a day, so it sits lower than an IBKR tick-by-tick TRAIL would. That is the backtest's rule; paper (S17) measures it.

## DATED ENTRY 2026-11-19: re-check of my parts, and the routing table (PROPOSED until Juno reviews)

- **By:** 🎯 Remy. Doc-only; nothing above is edited. Cloud cycle, so no price store and no IBKR page: **no figure was re-run today**.
- **Re-check (PROVEN by reading the addenda above):** my five items of Juno's should-fix list are in the 2026-11-10 addenda and read correctly: S1 (finding 1 addendum), S2 (46% only for $100-$150 of value; IBKR's 1%-under-$1 rule UNVERIFIED), S5 (S08-P10 volume, about 2.2 times, cited at `DATA_CONTRACTS.md:20` as well), S6 (halt and corporate-action claims labelled PROVEN, INFERRED, PROPOSED or UNVERIFIED) and S7 (finding 4 closed for protective stops only). No text changed.
- **Status since 2026-11-10 (from the plan, not re-read in code):** S12-P03 was built by Kai with Juno's rounds 1-2 (half-tick floor and stop slippage, cost share beside the planned loss, the $1 minimum priced in risk). The opening-order cap moved to S11-P06 G5 and S13 (Quinn). The 2a task (VH results at $150) is still open in S08-P07.

### Routing table: finding to one owner, with the task already in the plan

| # | Finding | One owner | Where it sits in `planning/backlog.json` | State |
|---|---|---|---|---|
| 1 | Earnings gaps against D18 | Rowan (S11-P03 builds the rule) | S11-P05 (DONE) set the policy, ADR-019; VH-06 decided (S08-P09). Corrected `release_time` (S1): Quinn, in his study data | Routed; the 13.5% in ADR-019 is still uncorrected (dated ADR note, Atlas to route) |
| 2a | VH results at D18 size | Quinn | S08-P07, task "finding 2a" | Open |
| 2b | Cost share of the planned loss | Quinn (threshold); Kai built the report | S12-P03, task "finding 2b" | Built (Kai); threshold open |
| 2c | IBKR rule when 1% of value is below $1 | Sage | No task of its own; named in S12-P03's note, "before S16" | **No task line: Atlas to add one** |
| 3 | Half-tick slippage and stop slippage | Kai (cost model); Quinn (sensitivity runs) | S12-P03, task "finding 3" | Built (Kai); runs open (Quinn) |
| 4 | Trailing stops | Rowan (stops, closed in design); Kai (exit legs, OrderIntent) | S13-P02 and S13-P09 for the amend path; the exit-leg task is Juno's S3 | Stops closed; exit legs open |
| 5 | Opening-order size | Quinn | S12-P03, task "finding 5", moved to S11-P06 G5 and S13 | Open |
| 6a | No entry in a halted stock; can free data show a halt | Rowan | S13-P08 | Open |
| 6b | Corporate actions and resting orders | Rowan (designed: §5.2 rule P, §5.4) | S13-P02, S13-P09 | Designed; IBKR symbol-change and halted-order behaviour stay UNVERIFIED, Sage to check |
| S4 | Gap past the target books the target (Juno should-fix, not one of my findings) | Kai (Vera tests) | Juno's S4; no task line found | **No task line: Atlas to add one** |
| M1 | Entry limit capped at close plus ATR multiple | Quinn (the multiple and gap-up cost); Kai (risk veto, done in S12-P02) | S11-P03, S12-P03, S12-P02 | Risk half done; Quinn's study open |

Single owners on a split row: the first-named owns the task line; the second is a reviewer, not a co-owner.
