# RESUME HERE: Velocity is paused

**Paused:** 2026-12-22 (Vancouver; 2026-12-23 05:13 UTC). The operator's words:

> "okay my freind we need to pause development of this project and its schedule untill further notice. i have another prohect related to tthis which i need the tokens to use pllease save the memory file and pause all agents and shcuelde untull we get back. create any file you need to be able to resume seemelsy upon my request."

**Resume only when the operator asks** (for example "resume velocity"). Until then no session, agent or routine works on Velocity. Delete this file's "paused" status (step 9 below) once work restarts.

**Which chat is which** (operator, 2026-12-22: "this chat is for the velcotiy bot the project that you pasued here. lets keep this chat thread for the velcity bot and refocus it on the files you made for resuming"):
- **Velocity BOT:** this Claude Code thread, opened in `~/Documents/velocity`, with its own memory.
- **PM VELOCITY:** a separate Claude app thread opened in `~/Documents/ChatGPT/PM Platfrom/pm-velocity`, with its own memory. Velocity sessions do not work on PM, except for the carry-back in step 2.

## What was paused

| Thing | State at pause | How to restart |
|---|---|---|
| Cloud routine `trig_01C2P462T36xHb5abH2JHpmn` ("Velocity Dream Team (hourly, go-live push)") | **Disabled** (`enabled: false`). Its cron was `40 * * * *` (hourly, set for the go-live push on 2026-12-04), model `claude-sonnet-5-5`, Google-Drive connector attached. Its last run (2026-12-23 04:40 UTC) failed on the usage limit. | RemoteTrigger `update` with `{"enabled": true}`. Consider `{"cron_expression": "40 */3 * * *"}` (every 3 h, as `docs/team/MODEL_POLICY.md` §3 and the routine's own prompt say) unless the operator wants hourly again. The prompt is unchanged. Manage at https://claude.ai/code/routines/trig_01C2P462T36xHb5abH2JHpmn |
| Local agents | None running. Kai's S13-P12 Opus run had already stopped on the usage limit; nothing of it reached the disk. | Start fresh (see "In-flight work"). |
| Queue claims | Released: S13-P07 (cloud, kai; its wip work is already on main) and S13-P12 (local, vera). No claims open. | `python3 scripts/team_queue.py claim <pkg> --by local --agent <id> --push` |

## What keeps running without tokens

These cost no Claude usage. They were left on; stop them only if the operator asks.

- **iMac paper Gateway**: LaunchAgent `com.velocity.paper-gateway` (IBC, read-only API, port 4002). It restarts on its weekday schedule. Stop it with `launchctl bootout gui/$(id -u)/com.velocity.paper-gateway` on the iMac (over `ssh -i ~/.ssh/velocity_imac spl@SPLs-iMac.local`); start it again with `launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.velocity.paper-gateway.plist`. Runbook: `docs/runbooks/IMAC_PAPER_GATEWAY.md`.
- **GitHub Actions**: `tests.yml` (every 4 h) and `board-report.yml` (every 2 h; it commits `planning/BOARD_REPORT.md`). They use GitHub minutes, not Claude tokens. To stop them: `gh workflow disable tests.yml` / `gh workflow disable board-report.yml`; restart with `gh workflow enable …`.
- **Trello board**: unchanged; it shows the paused state from the backlog's session note.

## Resume checklist (do these in order)

1. `cd ~/Documents/velocity && git pull --rebase` (board-report commits keep arriving while paused).
2. Read `SESSION_HANDOFF.md` ("Where things stand"), `PROJECT_STATE.json`, then this file's "In-flight work".
   - **Carry back the PM VELOCITY lessons.** While Velocity was paused, the same team (with `pm-*` role files) was installed in PM VELOCITY on 2026-12-22 (PM commit 05f7269, repo `peasub/pm-velocity`). Its shared lessons log is `~/Documents/ChatGPT/PM Platfrom/pm-velocity/docs/team/TEAM_KNOWLEDGE_LOG.md`. Run `git -C "$HOME/Documents/ChatGPT/PM Platfrom/pm-velocity" pull --rebase` first, to read its newest entries. `~/Desktop/claude agents` is only a backup copy from the install day.
   - What to read:
     - entries K-0001 to K-0021 and F-0001 to F-0007 came from Velocity, and most are `ALREADY THERE`;
     - the `NEW` ones to act on for Velocity at the install were K-0009 (mask the real account-id shape; S13-P12), K-0015 (a no-new-run alarm; S06-P14 task 3) and K-0016 (one plain question at a time);
     - lessons the team learns in PM are added from K-0022 on, under "Lessons learned in PM VELOCITY".
   - Follow the log's "Carry-back" section:
     1. Ari sorts every `NEW` entry that applies to Velocity into role files, `docs/TEAM.md` or an ADR.
     2. Juno reads every changed line and re-pins (`tests/test_team_roster.py --pin`).
     3. Mark each entry ADOPTED, ALREADY THERE or DECLINED in the PM repo. Change only those `Status` lines, take a row in its `docs/team/OWNERSHIP.md` first (the PM thread may be working there), and commit with a one-line message.
3. `.venv/bin/python scripts/trello_sync.py --report`: record any new operator comment word for word as a `{"from": "You"}` note and move `comments_read_through` (it is `2026-12-19T17:02:00.070Z` at the pause).
4. `.venv/bin/python scripts/trello_sync.py --verify` (token and board match).
5. `python3 scripts/team_queue.py status` (the daily loop and weekly review will be DUE; run them first, per `docs/TEAM.md`).
6. Check the iMac Gateway: `ssh -i ~/.ssh/velocity_imac -o BatchMode=yes -o IdentitiesOnly=yes spl@SPLs-iMac.local 'launchctl list | grep com.velocity'`.
7. Re-enable the cloud routine (table above) only after asking the operator one plain question about the usage budget. Velocity's cloud cycles, this Mac's sessions and the PM VELOCITY thread all share one Claude usage budget, so ask how to split it (for example: Velocity every 3 hours, or local sessions only).
8. Run both suites before the first commit (`.venv/bin/python -m pytest -q tests` and `resources/`).
9. Mark the restart: a session note quoting the operator's resume words, then change this file's first line to "RESUMED <date>" (or delete the file) and commit.

## In-flight work at the pause (pick up here)

1. **S13-P12, account-id mask fix (highest priority; local; Kai on Opus xhigh, then Juno on Opus xhigh).**
   - Finding: the real paper account id is `DU` + one capital letter + digits. No mask pattern matches that shape, so logs, alerts, the ledger guard and the board would show it in clear.
   - Patterns to widen (allow an optional letter after `DU`/`DF`/`U`/`F` and keep the existing shapes): `velocity/reporting/redact.py` `_ACCOUNT` (re-exported as `ACCOUNT_PATTERN`; used by `velocity/ledger/log.py` `ACCOUNT_IN_CLEAR`), `scripts/trello_sync.py` `ACCOUNT_LIKE` in `mask_keys`, `scripts/ibkr_check.py` `mask`, `velocity/broker/types.py` `masked`.
   - Tests use made-up ids only (for example `DUX123456`). Never print, write or commit the real id.
   - Then Nova re-runs the in-memory check (reads the id from the iMac IBC log over SSH, prints True/False only) and expects True everywhere.
2. **S06-P14, S2603 typed reports: tasks 3-4 are unblocked.** The operator answered on 2026-12-19: "yes", meaning paper may use S2603's levels as hints despite NO_TRADE. This covers paper only, not live.
   - Task 3: Rowan (Opus xhigh) writes the ADR-010 change: which statuses may be served (NEXT and PACB are PENDING_*), freshness counted from `market_asof` (14 days), what NO_TRADE means for paper (the operator's "yes"), integrity-hash checks, the mirror's schedule and a no-new-run alarm. Juno reviews.
   - Task 4: Kai (Opus xhigh) wires the provider to the Orchestrator. Juno reviews.
   - Code already built: `velocity/research/s2603.py`, `s2603_archive.py`, `scripts/mirror_s2603.py`, `scripts/s2603_report.py`. Archive: `~/velocity-data/s2603/archive`.
3. **S14-P03**: Rowan round 3 (diff only), then Kai builds K5, K6, K8 (see the package notes).
4. **S13-P07**: the knob budget (3 new settings vs. the 25 budget) waits on Atlas and Juno; Rowan has Q1-Q4.
5. **Waiting on the operator** (cards in "Your decisions" or package notes):
   - S13-P13: create a second IBKR username with US stock permission, then reply "user created".
   - S18-P04: create the Telegram bot with @BotFather, then reply "bot made". The token goes into the iMac Keychain as `velocity-telegram-token` (and `velocity-telegram-chat`), never into chat or a file.
6. **Dated waits**: S06-P10 and S11-P06 until 2027-01-04.
7. **Housekeeping**: about 100 old `wip/*` branches on origin (most already merged); a local session can prune merged ones. `dashboard/Fix the Stock Bro Apps Script SPWR split.md` is the operator's untracked file: never stage it.
8. **Not planned yet (the operator's call):** PM VELOCITY's Execution Governance expects Velocity BOT to execute its decisions. Velocity has no interface for PM, trades US-listed stocks only through IBKR, and never touches the Questrade TFSA (knowledge log F-0003, F-0004). Any link would need a new Velocity ADR and the operator's decision. It is not a package today; raise it after the paper stage.

## Standing rules to remember on resume

- Never place, change or cancel an order. LIVE is never the default. Paper first, then the $300 capped test (ADR-012).
- Never write the IBKR username or an account id anywhere. Mask `DU` + optional letter + digits.
- At most 2 agents at once; model and effort per `docs/team/MODEL_POLICY.md`.
- Short bullet replies to the operator.
