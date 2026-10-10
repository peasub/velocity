# Session handoff

**Updated:** 2026-10-10 · **Next package:** VEL-S00-P01, iMac inventory (read-only), from Mon Oct 12.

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
  - the sprint backlog and the Trello sync.
- **Next:** S00-P01 iMac inventory, read-only. The old bot keeps running untouched.
- **Blocked:** S00-P04 and the S02 archive audit wait for Google Drive access (decision D11).
- **Your decisions due this weekend:** D11 Google Drive, D12 old-bot rules don't carry over, D13 Stock Bro JSON, D16 make the board private. All are on the board under "Your decisions".

## The Trello board

Board: https://trello.com/b/tDdOy0Ng/velocity-bot

- **The repo is the plan; the board is a view of it.** `planning/backlog.json` holds every sprint, package, task, gate and decision.
- **The board updates itself.** Every push to GitHub runs the `trello-sync` action, which updates the board within about two minutes.
- **Your way in:**
  - put ideas as cards in **Inbox (your ideas)**;
  - answer a decision by **commenting on its card**.
  The next AI session reads both and records them in the repo.
- **Please don't drag the plan's cards.** The next sync moves them back. Comment instead, or tell the session.

### One-time setup (your part, about 5 minutes)

The board stays empty until GitHub has a Trello key and token. Don't paste them into a chat. Steps:

1. Go to https://trello.com/power-ups/admin and click **New**. Name it "Velocity sync", pick your workspace, and create it.
2. Open its **API key** tab and click **Generate a new API key**. Copy the key.
3. On the same page, click the **Token** link next to the key and allow access. Copy the token.
4. In Terminal, run these two commands. Each one asks for the value, so paste it at that prompt:
   ```
   gh secret set TRELLO_KEY -R peasub/velocity
   gh secret set TRELLO_TOKEN -R peasub/velocity
   ```
5. Fill the board: `gh workflow run trello-sync.yml -R peasub/velocity`. You can also just tell the next session it's done.
6. Then make the board private (D16): board menu → Visibility → Private.
7. Optional: let local sessions read the private board. Run these two commands; each asks for the value:
   ```
   security add-generic-password -U -a "$USER" -s velocity-trello-key -w
   security add-generic-password -U -a "$USER" -s velocity-trello-token -w
   ```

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
