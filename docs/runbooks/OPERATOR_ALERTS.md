# Operator alerts: what Velocity tells you, from where, and what to do (S18-P06)

**Status:** Kai, 2026-12-16 (S18-P06 task 3, the inventory Rowan was to list; PROPOSED until Juno's check). A test keeps it whole: `tests/velocity/test_monitor_s18p06.py::test_the_inventory_lists_every_alert_the_code_records` fails when the code records an alert whose id is not in this page.

**The channel** is Telegram (D19: "telegram works for me", operator, 2026-10-11). Almost every alert goes through the mode's **outbox** (`~/velocity-data/alerts/paper.jsonl`, `velocity.reporting.alerts`), which keeps each alert **once by its id**: an alert recorded again under the same id is never sent again. The outbox's sender is `velocity.reporting.monitor` (S18-P06): it delivers after each engine event and every minute between events, urgent alerts first, and retries a failed send after 1 minute, doubling to 15 minutes. A replay (DEV, BACKTEST) never sends; the rehearsal's alerts are logged only. Every message passes `velocity.reporting.redact`, so no token or account number is sent.

**How to read the table:** "Once" means one message per event, named by its id. "Repeats" names the only schedules that send again while a problem lasts. Everything else that is not urgent waits for the **daily digest** (18:45 Pacific, after the daily backup).

## 1. Halts and the kill switch (`velocity.risk`; S12-P05, S12-P06, S13-P07, S14-P09)

Risk records these at each engine event. The monitor records the first four kinds between events too, on the wall clock, with the same id and text (`velocity.risk.halts.halt_alert`, `state_alert`, `overdue_alert`), so you hear each once, minutes after it happens rather than at the next event.

| Id | What happened | Urgent | How often | What to do |
|---|---|---|---|---|
| `halt:<halt_id>` | a halt binds the session in progress: a daily or total loss, an unknown result, a reconciliation mismatch, an unexplained quantity, a lost connection, a stale input (S17-P03's account-wide data trip among them), an over-fill, a full limit, or your kill command | for an unexplained quantity, your kill command and any FLATTEN | once per halt | the message says it for each trigger (`velocity.risk.halts.ADVICE`; ARCHITECTURE §3.2) |
| `released:<halt_id>` | a halt was released (by you, or by its resolver) | no | once | nothing |
| `halt-state:<session>` | the halt file cannot be read or kept: no new buys | yes | once per decision session | repair the halt file (`docs/runbooks/KILL_COMMAND.md`); never delete it |
| `overdue:<key>` | a trade's real cost is still unknown 30 minutes after it was booked (`pending_result_alert_minutes`): no new buys meanwhile | yes | once | check the execution in TWS; it ends with the commission report or the next Flex statement |
| `halt-history:<session>`, `halt-history:<kind>:<halt_id>` | the halt file lacks a halt the ledger knows (a file restored from an older copy), or the ledger did not record one | yes | once per session, or per halt | `docs/runbooks/KILL_COMMAND.md` §2: cancel and sell in TWS by hand if needed, then restore the file |
| `kill-unheld:<halt_id>` | your FLATTEN or REDUCE names a stock risk neither holds nor has an order in (likely the wrong VENUE:TICKER) | yes | once per kill | send the kill again on the right id |
| `kept-order:<order>:<security>:<side>:<halt_id>` | a halt would cancel an order that carries no Velocity decision (yours, or one Velocity cannot match): it is kept | yes | once per order and halt | cancel it in TWS if the halt should cover it |
| `exit-vetoed:<decision_id>` | risk vetoed an exit of a held stock at review (its contract or the exposure unreadable) | only for the kill switch's own sale | once | the resting stop still protects it; check the contract and the account |
| `exit-confirm-vetoed:<decision_id>` | an exit was vetoed at send time | no | once | the resting stop still protects it |
| `stop-confirm-vetoed:<decision_id>:<slot>` | a protective stop was vetoed at send time: the position may be **UNPROTECTED** | yes | **repeats** every `risk.unprotected_alert_minutes` (15) while it lasts (the id carries the window) | check the position's stop in TWS |
| `stop-amend-vetoed:<decision_id>:<slot>` | a stop's amend was refused on its price; the working stop stays | no | at most once per 15-minute window | nothing; the old stop keeps working |
| `stop-clamped:<decision_id>:<price>:<slot>` | rule P moved a stop's price inside its margin (the one bounded loosening) | no | at most once per 15-minute window | nothing |

## 2. The engine loop (`velocity.engine.runner`; S11-P04, S13-P14, S14-P02)

| Id | What happened | Urgent | How often | What to do |
|---|---|---|---|---|
| `hold:<decision_id>:<code>` | a held stock is kept without a full plan: earnings data unreadable (`EARNINGS_NO_DATA_HELD`) or no exit plan (`NO_EXIT_PLAN`) | no | once per decision (so once per close while it lasts) | the stock stays under its stop; check the earnings data or the ledger |
| `plan:<decision_id>` | after a restart a held stock's exit plan could not be rebuilt | yes | once | to sell it yourself: stop the engine first, one seller at a time (`docs/runbooks/LEDGER_REPAIR.md`) |
| `resume:<session>` | a close was resumed after a crash with approvals not sent or decisions not reviewed | yes | once per session | read what the message says happens to each |

## 3. IB Gateway (`velocity.reporting.login`; S13-P05)

Built in S13-P05 and recorded only when called; the monitor now calls it on the wall clock (S18-P06), so these reach you.

| Id | What happened | Urgent | How often | What to do |
|---|---|---|---|---|
| `ibkr-weekly-login-<date>` | the weekly IBKR login is due (Sunday 17:00 Pacific; the exact logout time is UNVERIFIED until S17-P07) | no | once a week | log in on the iMac when IB Gateway asks (`docs/runbooks/IBKR_WEEKLY_LOGIN.md`) |
| `ibkr-gateway-down-<since>` | the Gateway has not been readable for 10 minutes (down, logged out or no link) | yes | once per outage | as above; nothing is sent meanwhile and resting stops stay at IBKR |

## 4. The service (`velocity.runtime`; S18-P02)

| Id | What happened | Urgent | How often | What to do |
|---|---|---|---|---|
| `service-stopped:<mode>:<at>` | the crash-loop stop: more than 5 restarts within 60 minutes | yes | once | read the log, fix the cause, then `python -m velocity.runtime.restarts --mode PAPER clear --words "…"` |
| `service-refused:<mode>:<at>` | the service could not use its lock or its crash-loop guard | yes | once per refused start | check `~/velocity-runtime/run` and the log |
| `restart-record:<mode>:<at>` | the restart record cannot be read | yes | once per refused start | check the file, then clear it |
| `restart-record-write:<mode>:<at>` | the restart record could not be written | yes | once per refused start | check the disk |

## 5. Health (`velocity.reporting.monitor`, `velocity.reporting.health`; S18-P06, new)

The monitor checks every minute and writes `~/velocity-runtime/run/paper.health.json`, which the dashboard's hero bar reads (S15-P02). A check whose source is not wired yet reads UNKNOWN ("not read"), never fine.

| Id | What happened | Urgent | How often | What to do |
|---|---|---|---|---|
| `health:disk:<since>` | under 2 GB free on the iMac's disk: when it is full the ledger cannot write, and Velocity then sends nothing | yes | **repeats** every 6 hours while it lasts (`:<n>` on the id) | free space on the iMac |
| `health:clock:<since>` | the iMac's clock is 30 seconds or more off | yes | once | turn on "Set time and date automatically" |
| `health:backup:<since>` | no complete backup set in 36 hours | no | once | `~/velocity-runtime/logs/housekeeping.log`, `docs/runbooks/BACKUP_AND_RESTORE.md` |
| `health:process:<last>` | the service has not rewritten its health file for 5 minutes: it is not running, or one step has held its loop that long (the watchdog, run from outside the service) | yes | once per outage; when the outbox cannot record it (a full disk), sent straight at the first run or two and again every 6 hours | `launchctl print gui/$(id -u)/com.velocity.paper` and the log |
| `health-digest-<date>` | the daily digest: what needs a look, what is fine, what came back, the day's alert count | no | daily at 18:45 Pacific | what it lists |

Checks that send **nothing of their own**, so no alert goes twice:

- **Gateway:** `ibkr-gateway-down-<since>` above tells you.
- **Data age:** stale bars and research already stop buys through risk's per-stock vetoes (no alert: a vetoed buy is not alerted, D19); the account-wide message is the `STALE_INPUT` halt's `halt:<halt_id>`, once S17-P03's data refresh trips it.
- **Delivery:** an alert stuck in the outbox for 15 minutes is the channel itself failing; it shows in the log, the health file and the next digest.

## 6. Outside the outbox

- **The allow-list change** (`velocity.config.startup`, S14-P01): sent straight through the notifier at start, recorded as `config_changed.alert_sent`. Its caller, S14-P07's start sequence, is not built yet.
- **Report requests** (`velocity.research.requests`, S06-P02, RI-7): their own list and their own `deliver()`. **Nothing calls it yet** (gap, below).
- **An alert the outbox cannot record** (a full disk): the monitor sends it straight through the notifier, once per process, on the outbox's retry clock (1 minute, doubling to 15), so a channel that is down is not tried at every tick.

## 7. Gaps found by this inventory (PROPOSED owners; Atlas routes)

1. The report requests' delivery has no caller: the monitor can deliver that list too, once S17-P03 wires the list in PAPER (S18-P06's second session, or S17-P03).
2. The paper day (S17-P03) builds the service's monitor with `velocity.reporting.monitor.for_service(...)` (the mode's outbox, the Keychain's notifier, the health file, its own reader of the halt file, the disk and backup checks), adds what it owns (the Gateway's link state, the bar store's newest session, a clock reference) and wraps its events with `monitored`; until then the monitor runs only in tests.
3. The watchdog job (`python -m velocity.reporting.monitor --mode PAPER watchdog` every 5 minutes) is installed by S18-P08 with the other launchd jobs.
4. A missing Telegram or Flex secret is to trip `STALE_INPUT` (ADR-002's table); no code trips it yet (S14-P07's start sequence).
5. The clock check needs a reference time (IBKR's server time through a read-only call, or the OS's own time check); until one is wired it reads UNKNOWN.
6. The monitor runs on the engine loop's thread, so an engine event that takes longer than 5 minutes leaves the health file stale meanwhile, and the watchdog then reports the loop as not alive (a false `health:process` alert). S18-P09's drills measure how long the paper day's events take; if one runs longer, S17-P03 chooses between a longer threshold and a monitor tick between the event's steps.
