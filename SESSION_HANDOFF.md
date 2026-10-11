# Session handoff

**Updated:** 2026-10-11 · **Next package:** VEL-S00-P01, iMac inventory (read-only), from Mon Oct 12.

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
  - private GitHub repo with CI and push-after-every-commit;
  - the sprint backlog and the Trello board. The board has been live since 2026-10-10; every push updates it.
- **Your answers recorded on 2026-10-11:**
  - D11: Google Drive authorized.
  - D12: no shadow stage; test with a few real dollars first. The plan changed: a 2-week paper check (proposed), then a small-dollar live test from about April 5, 2027, after the edge, risk and reconciliation gates.
  - D13: verified in Drive. The BOT DATA folder holds 16 Stock Bro JSON reports for 11 stocks since Sep 26, under your locked contract `stockbro.botdata.v1`. Velocity adopts that contract (S06-P01); three small questions are on card D13. Details: `docs/research/SI2601_BOT_DATA_REVIEW_2026-10-11.md`.
  - D16: yes, the sync still works on a private board.
- **Next:** S00-P01 iMac inventory, read-only (the old bot keeps running untouched). S00-P04 continues with the Report Access sheet and the Weekly Order tab (Drive works now).
- **Waiting on you:**
  - make the board private (D16);
  - D15 by Oct 18: does the old bot keep running on the iMac during the build?
  - D18 by Mar 1: the test-dollar cap.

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
- **This is enforced, not remembered.** Claude Code hooks in `.claude/settings.json` run in every session opened in this folder:
  - at the start, the session reads your new comments and ideas and opens with a short brief for you;
  - at the end, it may not stop until the plan, the notes and this file are updated and committed. The commit is what updates the board.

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
  - run `.venv/bin/python scripts/trello_sync.py --report`, which lists Inbox ideas, comments, and cards the operator moved;
  - bring anything new to the operator before acting on it.
- **End:** use the `velocity-board-keeper` agent, or do it yourself:
  - update statuses and ticks in `planning/backlog.json`;
  - record decision answers in the operator's own words;
  - run `--dashboard`, then `--check`;
  - update `PROJECT_STATE.json` and "Where things stand" above;
  - run the tests;
  - commit. The push syncs the board.
