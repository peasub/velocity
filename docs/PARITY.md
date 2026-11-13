# Backtest, paper and live parity (S07-P05)

**Why:** V1's replay results drifted from live behaviour (research `01_…` §9.6, §9.11). Velocity runs **one Orchestrator through one loop, with one risk step**, in every mode (ADR-006, ADR-016), so the modes can differ only where the outside world differs.

## What is shared

- `velocity/engine/runner.py` `run()`:
  - at each OPEN, the executor works the orders decided at the previous close;
  - at each CLOSE, the Orchestrator decides from its `DecisionContext`;
  - every decision is journaled before it reaches the executor, as the ledger stores it (`velocity.engine.journal`, DATA_CONTRACTS §3): a `decision` line is the `velocity.decision.v1` record, and a `risk_review` line the risk engine's record less what only risk sees (S11-P09; Juno's S11-P01 review, F9).
- **One time per decision** (S11-P09; F11): on `SimClock` and `RealClock` alike, the clock's now is the current event's time, and every view reads at it. A paper decision made hours after the close sees no research uploaded, and no bar corrected, after its event, just as the replay through the same events does (`tests/velocity/test_s11_p09.py`). `RealClock` also refuses an event the wall time has not reached, or whose window has passed, and outside DEV and BACKTEST no view takes a vintage (Juno's S11-P09 review, J1, J2).
- The Orchestrator depends only on:
  - `DecisionContext`: session, time (the event's), `MarketView`, `ResearchView`, `EventsView`, holdings, cash, working orders and held positions;
  - `Proposal`: action, reasons and legs (side, kind, quantity, limit, stop or trail, time in force), with the inputs, research and exit plan it records.
  It never sees which executor or risk engine it runs with.
- Every proposal with legs goes through `risk.review`. Only approvals reach the executor (S11-P01). A backtest passes the risk engine (`velocity.risk.engine.Risk`, S12-P02, with `SimExposure` as its exposure) or the `ApproveAllRisk` stub, and the journal names which.
- **Where a trailing stop starts** (S11-P10 review, R3 and R6): at the newest close at or before the decision session, less the trail. This is ADR-017's daily-amended GTC stop, which Velocity sets from the decision close. An IBKR native TRAIL order would start from its fill price; Velocity does not use one (S11-P08 review, finding 4).
  - A trailing stop needs a close in the month before the decision; without one, the run stops (S11-P10 review round 2, N5). S11-P03's rules should not bracket a stock without a recent bar.
  - A trail that starts at or above its limit entry's price round-trips at the entry, as a STOP there would (refused in `Proposal`); `submit` refuses the trail, since only it knows the starting close (S11-P11; S11-P10 review round 2, N4).
  - **A protective TRAIL is the backtest's model of ADR-017's one SELL STP, amended after each close.** The simulator raises the stop's high-water mark with each close (`fills.trail_after_close`), and the new level works from the next session. Live (S13) sends a SELL STP at the decision close less the trail and amends it after each close, because `OrderIntent` takes only a STP as a protective order. Same level, same timing, as long as live amends every session; a missed amend leaves the live stop lower than the backtest's (Juno's S11-P01 review round 2, N7).
  - **While its entry waits, a protective trail keeps the level it started with.** The simulator trails only working orders, so a bracket child waiting on an unfilled entry is not raised by later closes. Live amends the stop only after the entry fills, never while it waits: a stop raised while the entry waits could sit above the entry's fill and sell at once (Juno's S11-P11 review, J4).
  - On a BUY STOP entry's bar, the entry's stop fills whenever the bar's low reaches it, by the "worse outcome" convention, even if the low came before the breakout. Studies with breakout entries and tight stops report entry-bar stop-outs separately (N6).
- **One seller per position, as the backtest prices it** (S11-P04; ADR-018 rule 3, ARCHITECTURE §5.2; S04-P04 review F3):
  - **OCA:** the protective stop and a full exit (an exit of every share held) are one OCA group per position, `<security>#<n>` in the simulator (live: `<namespace>-<con_id>-<position_seq>`). A fill of either, a partial one too, cancels the other, as `ocaType=1` does. That IBKR cancels on a partial fill is UNVERIFIED until the S17 paper runs; the simulator assumes it, then re-places the stop for the shares left, at the same level, in the same group (§5.2 "re-place the stop at held"). A stop cancelled in the opening auction works again in that session; one cancelled later works from the next session.
  - **A full exit cancels the security's working entry**, so an EXIT leaves the position flat (S11-P10 review, R9). Live sends that cancel before the exit (S13).
  - **TRIM:** an exit of part of the position is market-on-open only (also when risk's sizes make it one: the executor sees approvals, not actions). The stop is amended down by the TRIM's size when it is submitted and back to the shares held after the auction. Live amends before the open and after the auction (§5.2 c), so the stop is smaller for the same window; in a daily backtest no stop can fill in it.
  - **The exit plan** (`velocity/orchestrator/exits.py`, exit.v1): a time limit of 20 sessions, counted in exchange sessions from the first fill (the studies count the stock's bars, `paths.hold`; a missing bar makes the backtest's hold one bar shorter than the study's), and the sale before an expected release, both market-on-open exits decided at the close. Live sends them before the open like every exit (ADR-018's rollback, `outsideRth=false`). A market-on-open exit leg defaults to GTC in `Leg`; the simulator ends it after one auction whatever its time in force, and S13 sends it as OPG (exit.v1 sets DAY itself; Juno's S11-P04 review, P3-7).
  - **Volume:** each order may take `PARTICIPATION` (10%) of the bar's volume, so a partial exit and the stop re-placed after it can together take more of one bar (up to 20%; Juno's S11-P04 review, P3-2). Small positions never reach the cap; a capacity rule per security and bar is open.
- **Which evidence goes through the engine** (Juno's S11-P01 review, F8):
  - The engine path (`run()`, `SimExecutor`, `fills.py`, `costs.py`, the risk step) prices the parity tests and every future Orchestrator.
  - The pre-registered VH studies (Gate D evidence) price their trades in `velocity/studies/paths.py`: numpy, with their own hold, trailing, bracket and limit-entry rules, not through `run()`.
  - No study strategy used the old `Strategy` interface, so none was ported.
  - S11-P06 replays a sample of each VH rule's trades through `run()` and reports the difference before Gate D relies on `paths.py`.
- **Slippage in the engine and in the studies** (S12-P03; Remy's S11-P08 finding 3, Juno's S11-P08 review, must-fix 2):
  - The engine (`costs.py`: `SimExecutor`, the risk step's planned loss, the entry rules' BUY bound) charges each side the larger of the bps and half a tick (`min_slippage_ticks`: $0.005 a share from $1.00 up), and a stop's fill pays `stop_slippage_bps`, never less than `slippage_bps` (today both 10).
  - The studies keep the flat bps their pre-registrations name ("10 bps slippage a side": VH_COMMON, VH05_PREREG), with no floor and no separate stop slippage: the study panel (`velocity.studies.panel.costs_round_trip`, which prices the VH studies' trades, `paths.py`'s exits included, in `velocity/studies/vh.py`), the controls (`velocity.studies.baselines.REGISTERED`, `control`'s default) and the VH portfolio runs (`scripts/run_vh_studies.py`). At 10 bps the engine and the studies agree from $5.00 a share up (`tests/velocity/test_studies_panel.py`); below $5.00 the engine charges more. A study that adopts the floor or a stop slippage records it as a dated change to its pre-registration first (Quinn's sensitivity runs).
  - Paper (S17) measures both against real fills (item 3 below).

## What differs by mode

| | Backtest | Paper (S17) | Live (S16) |
|---|---|---|---|
| Clock | `SimClock`: forward only; now is the event's time | `RealClock`: now is the event's time, never the wall time; it refuses an event the wall time has not reached, one whose window has passed, and one stamped before its own moment (S11-P09) | same as paper |
| Market view | stored bars, stated vintage | fresh bars, strict (versions known at the decision event); no vintage, refused (J1) | same as paper |
| Executor | `SimExecutor`: fills.py, costs.py, portfolio.py | IBKR paper (S13) | IBKR live (S13), under risk and the dollar cap |
| Holdings and cash | the simulated portfolio | **IBKR** (EX-1: IBKR is the truth for holdings) | **IBKR** |
| Earnings dates (ADR-019) | estimated from SEC 8-K releases only: no calendar before 2026-10-12 was saved | the saved calendar, counted from each fetch, else the estimate | same as paper |
| Prices | adjusted history, any decimal: no tick rounding | rounded to the contract's minimum tick at send (S13, PROPOSED; round 2, N7) | same as paper |
| Planned loss per trade (risk, S12-P03) | `planned_loss_per_trade_usd`, and also at most 0.5% of the simulated equity when the limits are paper-shaped: the planned loss at most 0.5% of `total_capital_usd`, with some limit above its D18 ceiling (`velocity.risk.limits.paper_shaped`). So a replay of a paper day (test 2) sizes as paper did, also after a drawdown. Limits inside D18 model the $300 test and keep their absolute limit (Juno's S12-P03 review, P2-2) | `planned_loss_per_trade_usd`, and at most 0.5% of the account's equity at each review; the smaller wins (requirements §7; Juno's S12-P02 review, N4) | `planned_loss_per_trade_usd` only: D18's $5 is absolute |
| Cash a buy may spend (risk, S12-P04; ADR-007 rule 2) | the simulated cash less the proceeds of sales on the decision session (T+1) and less what entries working or approved at that close take, costs included (`SETTLED_CASH`). The portfolio still books proceeds at once; risk never lets a buy spend them before they settle. An entry the simulator cannot pay for at the open (a gap up past what risk sized at the close) is left unfilled and recorded (`SimExecutor.unpaid`), as IBKR would reject it (Juno's S11-P03 review, P1-1) | the same count from the broker's executions; S13 adds IBKR's own settled-cash figure, and the smaller wins | same as paper |
| One SI2601 industry (risk, S12-P04; requirements §7) | at most 30% of the simulated equity when the limits are paper-shaped, as the planned-loss share; the industry is the contract's (`KnownContracts`, `Contract.industry`), and a paper-shaped backtest without industries vetoes its entries (`INDUSTRY_UNKNOWN`) | at most 30% of the account's equity | none: D18 has no industry limit |
| Commission in the planned loss vs the fills | risk plans with the $1 minimum always charged, on an order of any value, one worth under $1 included (round 2, R2-1); the simulator books the 1% maximum's reading, so risk is only ever stricter (`costs.minimum_always`; UNVERIFIED which one IBKR applies under $100 of value; Juno's S12-P03 review, P1-1). `run()` refuses a risk schedule cheaper than the simulator's in any field (P2-1) | risk the same; IBKR books the real commission | same as paper |
| Research known from (S06-P02) | the run's Drive upload time (`published` from `history.published`, S06-P04) when the file's bytes match the Drive listing, else the mirror's first-seen record | the mirror's first-seen record (`manifest.jsonl`, the mirror is its only writer) | same as paper |
| Fresh-report requests (RI-7) | none written (`NoRequests`) | written to the request list, delivered by Telegram (D19) | same as paper |

Research timing (INFERRED; Juno's S06-P04 review, should-fix 8; S11-P09): every view reads at the decision event's time on both clocks, so what a decision sees is set by its event's time and each run's `known_at`, never by when `decide()` happens to run.
- **The replay of a paper day** (test 2 below) runs through the paper loop's own events, with the mirror's first-seen records: it sees what paper saw.
- **A historical backtest** counts a run from its Drive upload and decides at the close instant (`timeline()`), so a run feeds the first close at or after its upload (`history.first_decision`). Paper and live count it from the mirror's record and decide at the paper loop's decision time, after the research intake (`ARCHITECTURE.md` §3, §4.4; the decision time is S17's, PROPOSED). So a backtest is not early as a rule; the two differ both ways:
  - **Later in a backtest:** a run that reaches Drive between the close and the paper decision time is used that day in paper, but the next day in a backtest. DFLI on 2026-10-05 (16:15 New York time) would be one.
  - **Earlier in a backtest:** a run uploaded before the close that reaches the mirror only after the paper decision time is used a day earlier in a backtest. TLX on 2026-09-30, 25 minutes before the close, is the one real run where this can matter.

Backtest results state it.

## Parity tests

1. **Engine against an independent loop:** `tests/velocity/test_engine_runner.py`. The same rule, written as a plain loop, gives the same fills and the same cash to the cent. The S07-P06 spike did the same against NautilusTrader on real bars.
2. **Replay against paper (S17, daily):** the next morning, replay the paper day's inputs through `SimExecutor`:
   - inputs: the paper loop's own events (its decision times), the bars known at each (the store keeps every version with its `known_at`) and the research archive with the mirror's first-seen records; each paper `decision` record names the runs it read by file hash and first-seen time (`research`), so the replay can prove it read the same bytes;
   - compare: the replay's journal with the paper ledger's records read back as journal lines (`journal.from_ledger`), line by line: each `decision` line's action, legs, reasons, inputs and research (`feature_snapshot_ref` hashes the inputs), and each `risk_review` line's verdict and approved quantities. One serializer and one builder make both (S11-P09), so the lines compare field by field. `mode` differs by design (PAPER against BACKTEST), and `portfolio_state_ref` wherever an earlier fill differed, explained with that fill;
   - expected: identical decisions. Fills may differ only in price and partial quantity, and every difference is listed with its cause (a real fill against the simulated one, a reject, a partial fill).
   - risk in the replay reviews under the paper contract's limits, which are paper-shaped, so it caps the planned loss at 0.5% of the replayed equity as paper does (the table above; Juno's S12-P03 review, P2-2). A paper contract inside every D18 ceiling would replay as a model of the $300 test without that cap; the committed `config/paper.toml` ($300,000, 8 positions) is not one.
   - A decision mismatch is a defect. It stops promotion to S16 until explained.
3. **Fill realism (S17, weekly):** compare paper fills with `fills.py` and `costs.py` on the same orders. The gap feeds the slippage knob (ADR-002), which is changed only with this evidence.

## Rules that keep parity

- The Orchestrator never reads the clock, files, the network or the broker directly. Everything comes through `DecisionContext` and its views, which read at the decision event's time on both clocks.
- Decisions are made only at the CLOSE event; orders are only worked at the OPEN.
- A `LookAheadError` in any mode is a defect, never caught and ignored.
