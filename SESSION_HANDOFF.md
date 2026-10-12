# Session handoff

**Updated:** 2026-10-12 · **Next:** S21-P02, the paper order path, after the operator OKs the S21-P01 design (`docs/design/SIMPLE_PAPER_VERSION.md`); start it in a fresh session.

## Working on Velocity from its own VS Code window

1. Open the folder: VS Code → File → Open Folder… → `~/Documents/velocity`. In Terminal, `code ~/Documents/velocity` does the same.
2. Open Claude Code in that window. It loads this project's `CLAUDE.md` → `AGENTS.md` automatically. The old bot's rules do not load there, which is correct.
3. **Claude's memory is per folder.** A Velocity window does not remember the conversations held in the old bot's folder. Everything a session needs is in this repo:
   - this file;
   - `PROJECT_STATE.json`;
   - `SPRINT_DASHBOARD.md`;
   - `ROADMAP.md`.
4. First message in a new session (paste it):
   > Continue Velocity. Read SESSION_HANDOFF.md and PROJECT_STATE.json, run the board report, then work the next package.
5. Python is set up in `.venv`. VS Code picks it up from `.vscode/settings.json`, and the Testing panel runs both test suites.

## Where things stand

- **Done:**
  - research pack;
  - `PRODUCT.md` and `ROADMAP.md`;
  - the tested code library in `resources/` (286 tests);
  - GitHub repo with CI;
  - the Trello board (live, private), with Claude's replies posted as comments;
  - BOT DATA verified in Drive: Velocity adopts the operator's `stockbro.botdata.v1` contract.
- **Your decisions so far (2026-10-11):**
  - US-listed only (D1).
  - No shadow stage (D12). Paper trading first (D4, revised 2026-10-12), then test dollars under a cap (D18). The live account is connected read-only first.
  - Free data only and no subscriptions (D5, D6).
  - FX: one manual CAD→USD conversion, and the bot never converts (D7).
  - Weekly IBKR login with a reminder (D3).
  - The iMac policy is handled (D9).
  - The old bot is a separate project (D15).
  - The board is private (D16).
  - Scale-up approved in principle, with the numbers still needed (D17). The operator accepts a loss of $5–10 per trade to start.
  - Regular cash account (D2), Fixed commissions (D8), Telegram for notifications (D19).
  - Test-dollar rules (D18, set by Claude as delegated):
    - $300 total;
    - at most 2 positions of at most $150 each;
    - a planned loss of at most $5 per trade;
    - halt and a Telegram message at $50 total or $15 in one day.
- **In progress:**
  - S00-P09, connect IBKR read-only. The operator follows `docs/setup/IBKR_CONNECTION.md`; then a session runs the read-only test on the machine that runs IB Gateway, which accepts localhost only.
  - S02-P06, framework cleanup. The operator said "go" on D14.
    - Moved: 6 of the 10 Drive items, into `ARCHIVE - old framework versions`, and all 16 laptop copies, into `~/Desktop/Files/ARCHIVE_old_frameworks/`.
    - Not moved: 4 Drive items. Claude Code's permission check blocked those moves, so they wait for the operator: drag them in, or allow `mcp__claude_ai_Google_Drive__update_file`.
    - The D14 questions are answered in `docs/research/SI2601_ARCHIVE_AUDIT.md`.
  - S02-P01 and S02-P03, the SI2601 archive audit, are started in `docs/research/SI2601_ARCHIVE_AUDIT.md`.
  - S02-P04, the point-in-time timeline of the 7 weekly runs, is done; see §3.1 of the same file.
    - Still open: the earliest unedited run, which needs Sheets version history; the Drive connector cannot read it.
    - Main findings: the Sep 6 break was an engine change (v2.1 → v2.3); the top 10 has been unchanged since Sep 13; SI2601's own numbers show no edge yet.
- **Done today:**
  - S00-P04: Drive sources are listed in `PROJECT_MAP.md`.
  - S01-P05, a systematic review of GitHub repositories and the old bot's RAP folder (`docs/research/GITHUB_AND_RAP_REVIEW.md`):
    - adopt `exchange_calendars`, DuckDB, a purged-CV library and `alphalens-reloaded`, plus `ib_async` for the read-only test;
    - spike NautilusTrader for 2–3 days before S07;
    - build the deflated Sharpe and PBO checks in-house;
    - OpenBB's repository moved to an unverified owner: do not use it.
  - The operator's idea of Velocity's own research database and CI2601/C2601 is now planned as S06-P05 and S06-P06. The operator reviews the design first.
  - D13 answered: Velocity reads BOT DATA in any format.
  - D17: "ok".
- **Next:**
  - S02-P02, sample the linked PDF reports;
  - S00-P01, host inventory, read-only. It needs a Claude session on the iMac;
  - before S07: a time-boxed NautilusTrader spike against the home-built daily engine (S01-P05, research 10).
- **Waiting on you.** These cards are at the top of "Your decisions" with the "Needs you" label:
  - D4: is a $300 paper balance OK, and should a simple end-to-end version run on paper early;
  - D14: drag the last 4 old Drive items into the archive folder, or allow Drive moves;
  - **S21, the simple end-to-end version on paper** (operator: "yes simople versiom"). The design waits for the operator's OK on S21-P01: `docs/design/SIMPLE_PAPER_VERSION.md`.
  - **S00-P09 is done** (2026-10-12): the read-only check passes on the paper account (port 4002; USD 300,000 and CAD 572,236; no positions).
    - Run it with `.venv/bin/python scripts/ibkr_check.py --host 10.0.0.238`. The paper Gateway trusts this laptop.
    - The live read-only check and Velocity's own username moved to S13.

  Plan change (2026-10-12, D4): a 4-week paper stage (S17, Gate I) comes before the $300 test, so the real-money test moves from Mar 22 to Apr 19, 2027 (Gate H Jun 27, Gate J earliest Jul 5–11). D17 is approved and done (2026-10-12). The scale-up size and loss limit are set at Gate J after the test results. CI2601/C2601 (S06-P05/P06) is deferred: research side only, per the operator.

## Continuing the conversation (read this first in a new window)

The project moved here from a long Claude conversation held in the old bot's folder (2026-10-04 → 10-11). Claude's memory is per folder, so this section carries that conversation's context.

- **Who decides:** the operator owns the decisions, made on Trello decision cards and quoted verbatim in `planning/backlog.json`. Claude records them exactly, never strengthens them, and says plainly when it disagrees once. Example: D8, where the operator chose Fixed after Claude recommended Tiered.
- **How to talk:** short, plain English. No long reports or tables unless asked. One line each for what changed, what is blocked, and what decision is needed. The operator is not a coder.
- **Communication channel:** the Trello board.
  - The operator comments on cards and drops ideas in the Inbox.
  - Claude replies through `notes` in the backlog, which post as comments starting "🤖 Claude".
  - Trello does not notify the operator about those comments (they post under the operator's account). Also say the important things in the chat.
- **Every session:** the hooks run the routine. Start by briefing the operator from the start notes; end by updating the plan, leaving a session note and committing. Every commit is pushed automatically.
- **Limits:** at most two agents at once (usage limits). Never touch the old bot (separate project, D15); reuse only `resources/` and the lessons in `docs/research/`.
- **Google Drive works** through the claude.ai connector. SI2601 data is in the Drive folder BOT DATA (`docs/research/SI2601_BOT_DATA_REVIEW_2026-10-11.md`).
- **Suggested first moves:**
  1. If the operator says IB Gateway is running read-only, run the read-only connection test (S00-P09) from a session on the machine that runs the Gateway. It accepts localhost only, and the 2026-10-11 session ran on the laptop (Mac15,13), which has no Gateway.
  2. If the operator said "go" on D14 or in chat, do the S02-P06 move step from the inventory file:
     - create the archive folder and move items with the Drive connector's `update_file` (`parentId`);
     - never delete;
     - then check that each ID still opens.
     - Keep list: the 12 current files. The five S2601 files v1.2 to v1.4.2 are layers of the current version, not old versions (Drive `AGENTS.md` §0G).
  3. Then S00-P01 and the rest of S00-P04.

## The Trello board

Board: https://trello.com/b/tDdOy0Ng/velocity-bot

- **The repo is the plan; the board is a view of it.** `planning/backlog.json` holds every sprint, package, task, gate and decision.
- **The board updates itself.** Every push to GitHub runs the `trello-sync` action, which updates the board within about two minutes.
- **Your way in:**
  - put ideas as cards in **Inbox (your ideas)**;
  - answer a decision by **commenting on its card**.
  The next AI session reads both and records them in the repo.
- **Please don't drag the plan's cards.** The next sync moves them back. Comment instead, or tell the session.
- **Notes for you:** every session leaves a plain-English note, and Claude's replies are also posted as comments on the cards, starting with "🤖 Claude". Find it on the **Notes from Claude** card (the board's first list), at the top of `SPRINT_DASHBOARD.md`, and in replies under "Conversation" on the cards you commented on.
- **When Claude needs your answer, the card comes to you.** Any card with a question for you goes to the top of **Your decisions** with the "Needs you" label, even a card that was in Done. It goes back once your answer is recorded. The dashboard lists these under "Waiting on you".
- **This is enforced, not remembered.** Claude Code hooks in `.claude/settings.json` run in every session opened in this folder:
  - **At the start,** the session checks the Trello connection: the saved token reaches the board, and the board matches the plan. It then reads your new comments and ideas, and opens with a short brief for you that includes that check.
  - **At the end,** it may not stop until the plan, the notes and this file are updated, committed and pushed. Then it waits for the board update and checks that the board matches the plan. If it doesn't, the session fixes it before finishing.

### One-time setup (your part, about 5 minutes)

Done on 2026-10-10. Repeat these steps only if you need a new token. Don't paste the token into a chat.

1. Go to https://trello.com/power-ups/admin and open (or create) your Power-Up.
2. Open its **API key** tab and click **Generate a new API key**. Copy the key.
   - Use the API key tab, **not the OAuth 2.0 page**.
   - Atlassian says API tokens remain the right choice for bots and unattended automations, and OAuth 2.0 tokens expire.
3. Click the **Token** link next to the key, allow access, and copy the token.
4. Run `sh scripts/setup_trello_secrets.sh`, or ask Claude to run it. Either way it asks for the key and then the token in hidden boxes, and then it:
   - checks both with Trello;
   - saves them as GitHub secrets and in your Mac's Keychain;
   - fills the board.
5. Then make the board private (D16): board menu → Visibility → Private.

The token can read and change all of your Trello boards. Keep it only in GitHub and the Keychain. To revoke it: Trello → your profile → Settings → Applications.

## Session routine (for AI sessions)

- **Start:**
  - `git pull`;
  - read `PROJECT_STATE.json` and this file;
  - run `.venv/bin/python scripts/trello_sync.py --verify` (the Trello connection works and the board matches the plan), then `--report`, which lists what waits on the operator, Inbox ideas, comments, and cards the operator moved;
  - bring anything new to the operator before acting on it.
- **End:** use the `velocity-board-keeper` agent, or do it yourself:
  - update statuses and ticks in `planning/backlog.json`;
  - record decision answers in the operator's own words;
  - run `--dashboard`, then `--check`;
  - update `PROJECT_STATE.json` and "Where things stand" above;
  - run the tests;
  - commit. The push syncs the board;
  - confirm with `--verify` that the board matches the plan. The Stop hook also runs this check after each new commit.
