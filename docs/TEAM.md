# The Dream Team (Scrum)

**Setup:** 2026-10-12, at the operator's request:

> "setup a develop agent team project manager, researcher, excuter, senior programers, testers … like a scrum master team and have them aciated to work on this project ujtil its complete and tehy can retire once the project is done"

> "do not stop keep working on tht poroject sprints. one of the agents should be assigned ot make sure we are always working on this project … the project manager should assign the task and work continiues"

> "name the agnet team dream team and i want to see comments from them indivisually give them name … lete keep tracing thei acitviry and make sure they have aloop of task on daily bais … the update thier skills and take care of the sprints and projects"

**Departments** (S00-P12, 2026-10-12). The operator's "Pouria Notes" card:

> "Develop a Agent Resource department. seeting up the operational team CEO, HR (AR), Engineering team, Research Team, Financial Analys, Senior Trader, Schedule meetings, training and skils dowland sessions, Secretart reporting to CEO manageing the engine orchestrate"

In the session the same day: "continue make sure all the agents are acitviated".

**Reporting lines** (the team's reading of the operator's note above, open to the operator's correction): Iris reports to Orion. Orion oversees the work cycle Nova runs; no agent manages the trading Orchestrator.

## Members (`.claude/agents/`; roster in `planning/backlog.json` → `team`, with each member's department)

| Department | Member | Role | Agent | Does |
|---|---|---|---|---|
| Leadership | 👔 Orion | CEO | `velocity-ceo` | weekly review and retro, the week's top 3 priorities, settles conflicts between departments; works inside the operator's decisions |
| Leadership | 📝 Iris | Secretary (reports to Orion) | `velocity-secretary` | minutes, the meeting calendar, action items with owners, the CEO's weekly brief |
| Agent Resources | 🤝 Ari | Agent Resources (HR) | `velocity-agent-resources` | daily activation check (no idle member), onboarding, weekly training session (skills download), workload balance |
| Program office | 🧭 Nova | Scrum master | `velocity-scrum-master` | runs every cycle, keeps work going, enforces Done, escalates, retires the team |
| Program office | 📅 Atlas | Project manager | `velocity-pm` | assigns packages, keeps the queue full, splits the next sprint, gates, risks, dates |
| Program office | 📋 Piper | Board keeper | `velocity-board-keeper` | backlog, operator comments, notes, board sync |
| Engineering | 📐 Rowan | Architect | `velocity-designer` | interfaces, contracts, ADRs |
| Engineering | 🔧 Kai | Senior developer | `velocity-developer` | builds the package with tests |
| Engineering | 🧪 Vera | Tester | `velocity-tester` | acceptance tests, edge cases, defects |
| Engineering | 📦 Finch | Code curator | `velocity-extractor` | V1 code into `resources/`, when needed |
| Research | 🔎 Sage | Researcher | `velocity-researcher` | sourced facts (IBKR, data, tools, literature, SI2601) |
| Research | 📊 Quinn | Quant | `velocity-thinker` | hypotheses, pre-registration, statistics |
| Research | 💹 Ellis | Financial analyst | `velocity-financial-analyst` | fundamentals from SEC filings and the reports, dilution and financing risk, report claims checked against filings |
| Trading desk | 🎯 Remy | Senior trader | `velocity-senior-trader` | a trading-desk view of the playbook and execution rules; the daily trade review from paper on; never places an order |
| Quality | ✅ Juno | Reviewer | `velocity-reviewer` | independent checks; reviews packages in REVIEW; checks skills updates |

At most **2 agents at once** (AGENTS.md: usage limits). More members means more people to rotate work through, not more running at the same time. Two agents running at once share the session's scratchpad, so each names its scratch folders after itself and the package (2026-10-13: two folders named `mut` collided).

**Safety boundaries:** every role file carries the same "Safety boundaries" block, word for word: orders, read-only IBKR connections, risk, secrets and V1. `tests/test_team_roster.py` pins the block's text.
- It also pins, by hash and in the file's order, every other non-blank role-file line, the frontmatter included (`tests/role_file_pins.json`; role files in subfolders of `.claude/agents/` count). S00-P15 pinned the lines that named a guarded subject; since S00-P19 every line is pinned, because a word list let reworded grants and deleted rules through (Juno's S00-P15 review, R2-2). A new, changed, moved or removed line, a new lesson included, fails the test until it is re-pinned: `.venv/bin/python tests/test_team_roster.py --pin`. The block's place is pinned too, by a placeholder line where it stands, so moving the block fails as well (Juno's S00-P19 review, N2). Only spacing is not pinned: blank lines, runs of spaces and indentation. The pin makes every change show but does not judge it, and anyone can re-pin, so Juno reads every role-file diff, except changes to her own file, which another member who did not make the change reads (see "Who re-pins"; Juno's S00-P21 review, S2).
- **Who re-pins:** Juno, after reading every changed line. In the daily loop only Juno re-pins, except changes to her own file (Juno's S00-P20 review, n1). A change to Juno's own role file is read by another member who did not make the change (for example Ari), as a package Juno built is reviewed by a member who did not build it (Juno's S00-P19 review, S4; Ari's S00-P21 check). In a package the builder may re-pin it like any role file (next sentence), and that member records the read in a signed note before DONE; outside a package, as in the daily loop, that member re-pins it (Juno's S00-P22 review, S1). A builder whose package changes a role file may re-pin in that package's commit only if the commit body lists every changed line (`--pin` prints them, and quotes a removed line from the last commit: Juno's S00-P19 review, N3); Juno then reads the role-file diff and the `tests/role_file_pins.json` diff in the review (Juno's S00-P15 review, R2-4), except the lines of her own file, which another member who did not make the change reads; for settings and skills, their diff and the `tests/agent_config_pins.json` diff.
  - `--pin <file>...` re-pins only the named files and prints only their changes; every other file's pins stay as they were, so its new lines still fail. A role file is named by its path under `.claude/agents/`, a settings or skill file by its path from the repo root, as `--pin` prints them (`--pin velocity-reviewer.md`, `--pin .claude/settings.json`). Outside a package, the member who re-pins Juno's own file names it alone, so their own new lines are not swept in with hers; in a package, the builder may name it with the other files the commit body lists (Juno's S00-P23 review, S1). No tool checks who runs it, so the pin files' diff is still read (Juno's S00-P21 review, S4).
- **Settings and skills** (Juno's S00-P19 review, N5): `.claude/settings.json` (the hooks, and where a permission grant would go) and every file under `.claude/skills/` are pinned the same way, every non-blank line in order, in `tests/agent_config_pins.json`; so would be `.claude/commands/` and `.mcp.json`, which do not exist yet. `--pin` with no file named re-pins both pin files, and the rules on who re-pins cover both.
  - Git says which files count: a committed plain file is pinned, and a file git ignores, such as a skill installed on one machine only, is never read.
  - A link or a folder there (a skill linked in, or cloned with its own git repository) would load but escape the pins, and an uncommitted file would be pinned on one machine only. Each fails the test, and no re-pin passes it. Replace a link or a folder with plain files (no `.git` inside), or list it in `.gitignore`; if it is committed, `git rm --cached` it first (with `-f` if git asks), because a nested repository replaced before that stays a gitlink (Juno's S00-P21 review, m1). Committing it does not help (Juno's S00-P20 review, n3). Commit an uncommitted file, or list it in `.gitignore`.
- The frontmatter holds exactly 4 keys, each once and on one line: `name`, `description`, `tools` and `effort`. Any other key (for example `permissionMode`) fails the test, and no re-pin passes it: adding a key means changing the test, which Juno reviews.
- A deny-list of risky phrasings ("may place orders", "may override the risk engine", "may connect to the live account") stays as a tripwire, not the control: reworded grants pass it (Juno's S00-P13 review, F6).

**Effort and model: per job** (`docs/team/MODEL_POLICY.md`; operator, 2026-11-05: "split.. use the best model and effort accoridng to the task pm think is best. double check the work with the ceo to make sure we are using the best resources"; it replaced 2026-10-13's "keep it at extra high"):
- Atlas sets a model and an effort for each member's jobs; Orion checks the choice, now and at each weekly review;
- money-path code, its tests and every review of it, study verdicts, pre-registrations, gates and the $300 ceiling run on Opus at `xhigh`; a reviewer is never on a weaker model or a lower effort than the author; `max` and Fable are not used;
- the cloud routine asks Nova to pass both from that page on every Agent start; every agent file still sets `effort: xhigh`, the fallback when a start passes none;
- work in progress is pushed to `wip/<id>` after each step, so a usage limit loses nothing.

## How the work never stops

- **Every 3 hours** (pacing and models: `docs/team/MODEL_POLICY.md`), the cloud routine starts a cycle led by Nova. If the previous cloud cycle is still working (a fresh claim), the new one stops at once. A claim goes stale 50 minutes after its last sign of life (`CLAIM_HOURS` in `scripts/team_queue.py`), so a cycle that died stops blocking the next cycle.
- **Local sessions** run the same cycle and take local work first (`"where": "local"`: the laptop, the iMac, IBKR paper). The rule, matching the code:
  - `team_queue.py next --where local` offers local work only, never a cloud package;
  - when it finds nothing (exit 1), the local cycle runs `next --where cloud` explicitly and claims that package with `--by local`, instead of stopping. The operator asked on 2026-10-12: "why did you stop. continue working on the project".
- **Every local cycle** also runs `scripts/mirror_botdata.py`, which copies any new BOT DATA run from the synced Drive folder into Velocity's archive with its hash. It warns when no run has arrived for 7 days.
- **Every local cycle** runs `scripts/earnings_calendar.py --fetch-if-due` (S11-P05). When the newest saved calendar is older than 20 hours, it saves Alpha Vantage's free earnings calendar with the time the answer arrived (one of the 25 free calls a day), and it refreshes the earnings view for ADR-019's blackout. The cloud cannot fetch: the key is in this Mac's Keychain. A calendar older than `CALENDAR_MAX_AGE_DAYS` (3) no longer beats the estimate alone (Juno's S11-P05 review, F4).
- **The queue** (`scripts/team_queue.py`):
  - `status` lists who is working on what, what is ready, and whether the daily loop is due;
  - `next` gives the next ready package: reviews first, the oldest first, then builds in plan order (S00-P15), so finishing work comes before starting more. A review of a package Juno built comes after every build, because a member who did not build it must take it (`next` says so); the blocker meeting still counts it in the review queue, and lists it when that queue is over 3;
  - `claim --push` takes it, so two cycles never build the same package (`planning/claims/<id>.json`). `--agent` is required. A review is claimed by the reviewer (`--agent juno`) and by nobody else; a package Juno built is reviewed by a member who did not build it. `claim` refuses any other review claim, and an id that is not a package in the plan (S00-P13, S00-P15).
- **Moving a package to REVIEW** sets its `review_since` to that day's UTC date (`YYYY-MM-DD`); moving it out of REVIEW (DONE, or back to IN PROGRESS after a failed review) removes it. `--check` enforces both.
  - A package that stays in REVIEW from one review round to the next (its fixes made while it waits there, as S12-P01's were) keeps its first `review_since`. Its wait counts from that first move, not from the latest round.
- **Usage limits:** a cycle can stop mid-package when the account's 5-hour usage limit is reached.
  - Work in progress is pushed to `wip/<id>` after each step, so the next cycle continues it instead of starting over.
  - Each such push also keeps the claim alive. A claim expires 50 minutes after its last sign of life (the claim or a `wip/<id>` push), so the next cycle can resume a cycle that died.
  - **Usage is shared** between this Mac's session and the cloud. That is why `next --where local` never offers cloud work: a local cycle takes a cloud package only through the explicit `next --where cloud` step above, when no local work (`"where": "local"`: IBKR, Drive, data jobs) is ready. Heavy local work on 2026-10-12 used up the cloud's budget twice.
- **Atlas keeps it full:** at least 3 packages ready, each with an owner. When fewer are ready, the queue says PLAN NEEDED and Atlas splits the next sprint into packages.

## One cycle

1. Board: the operator's comments and ideas first.
2. Meetings: the daily loop, if due (`team_queue.py daily`); the weekly review, if due (`team_queue.py weekly`). Every cycle checks both, each on its own; when both are due, the daily loop goes first. A cycle that dies after the daily loop therefore does not push the weekly review to the next day.
3. Pick and claim.
4. Plan.
5. Build.
6. Test.
7. Review (if substantial).
8. Close: release the claim, update the plan, log, push.

## Daily loop (the first cycle of each UTC day)

1. **Stand-up:** Nova logs yesterday, today and blockers.
2. **Blocker meeting (Nova; S00-P11):** run `team_queue.py blockers`. It lists everything blocked, waiting on the operator, stale claims, members over the WIP limit, a review queue over 3 packages (oldest first, with each wait; S00-P15), and cards where the board and the backlog differ.
   - Each item gets one owner and one next step.
   - Anything blocked more than a day gets a quick 5 whys, to find the root cause instead of the symptom (lean).
   - WIP limit: one package per member at a time; finish before starting more.
   - Nova records the outcome as one `team.log` line (item `S00-P11`, or none).
3. **Activation check (Ari; S00-P12):** run `team_queue.py idle`. It lists every member with no fresh claim and no `team.log` line today or on the 2 UTC days before, with the work ready for them. A roster entry's `idle_days` sets a member's own window (Orion, whose rhythm is weekly: 7 days).
   - Reviews are offered to Juno only, never to the package's builder. A member whose only own work waits in REVIEW is listed as "waiting on review", not idle, with how many days each package has waited (counted from its `review_since`), so a long review queue shows.
   - Each idle member gets one job that day: a ready package they own to build, else a review or test task on someone else's package, else a training task tied to coming work. Atlas turns real work into a package.
   - Never busywork: "no suitable work" is a valid answer, with what would unblock it.
   - Ari logs each assignment as one `team.log` line.
4. **Skills:**
   - each member who worked adds or sharpens at most 3 lessons in its own agent file (`## Lessons`), from evidence only;
   - Juno checks that nothing in AGENTS.md or a file's boundaries is weakened, reads every changed role-file line, and then re-pins (`.venv/bin/python tests/test_team_roster.py --pin`). Every new lesson fails the roster test until then, and in the daily loop only Juno re-pins, except changes to her own file (see "Safety boundaries" above). `--pin` with no file named re-pins every file at once, so the order matters: Juno re-pins the others' changes before she adds her own lessons; then another member (for example Ari) reads her changed lines and re-pins her file alone (`--pin velocity-reviewer.md`), so nobody passes their own change.
5. **Board check (Atlas):** read the "Cards where the board and the backlog differ" section of `planning/BOARD_REPORT.md`.
   - A card the operator moved is recorded in the backlog if it shows real progress; otherwise the next sync puts it back.
   - A package that is finished, or reopened, gets its backlog status fixed, so the next sync moves its card to the right list.
6. **Assign:** Atlas refreshes the queue and the owners.
7. **Minutes (Iris):** one `team.log` line with the decisions and action items, each with an owner. It stays one line: items are separated by ";", never by line breaks.
8. `team_queue.py daily --done`; commit and push.

## Weekly review (once per ISO week, checked on every cycle; S00-P12)

`team_queue.py weekly` exits 0 while this ISO week's review is not done. Every cycle runs that check on its own, not only after a daily loop. When both meetings are due, the daily loop goes first.
1. **Brief (Iris):** the PM report, blockers, idle members and what waits on the operator.
2. **Sprint review and retro (Orion chairs):**
   - what finished, what slipped and why;
   - one thing to keep and one to change (lean);
   - the week's **top 3 priorities**, each with an owner.
3. **Training session (Ari): skills download.**
   - Each member's skills row below is checked against the coming sprint.
   - At most one new free tool or skill per member per week. Juno vets each one, and another member who did not propose it vets Juno's own (Juno's S00-P21 review, S3; Ari's S00-P22 point): licence, supply chain, nothing in the trading path, no paid data (D6), no third-party MCP server without an ADR.
   - Lessons proven wrong are corrected.
4. **Minutes (Iris):** `docs/team/WEEKLY_<YYYY-Www>.md`, one page; one short session note to the operator signed by orion.
5. `team_queue.py weekly --done` (it refuses while this week's minutes are missing or empty); commit and push.

**Project manager's report:** the top of the Dream Team card and the dashboard's Development progress page show sprints done, planned packages done, each member's finished steps (`team.log` lines), what is blocked and what waits on the operator (`pm_report` in `scripts/planning_rules.py`).

## Names on the board

- Each member signs its notes with `"by": "<id>"`. On Trello the comment opens with the member's emoji, name and role, e.g. "🔧 Kai · Senior developer (2026-10-12): …".
- The **"Dream Team: who is doing what"** card (in "Notes from Claude") shows who is working now, each member's latest activity, and the last 30 activity lines as comments.
- Every finished step adds one `team.log` line: `{"date", "by", "item", "did"}`. `did` is one line of text; separate several points with ";".
- A special finding or innovation also gets one `breakthroughs` entry in the backlog (S00-P14; the operator's Inbox idea, 2026-10-14): `{"date", "by", "meaning", "finding", "label", "source"}`. It shows as `LABEL: meaning (finding Source: …)`: `meaning` is one plain sentence of at most 160 characters, true to the label (the operator, 2026-10-14: "good we need to oconver this to a meaning simple meaning"; S00-P17).
  - The finding is one or two short sentences that claim no more than the evidence; the label is PROVEN, INFERRED, PROPOSED or UNVERIFIED.
  - The source is the repo file that holds the evidence: `path`, `path#heading-anchor` (GitHub's anchor of a Markdown `#` heading), or `path:lines`, the lines that hold the numbers (`:26`, `:27-38`, `:21-23,32`). Prefer the lines that hold the evidence to a section heading.
  - The entries show, newest first, on the "Breakthroughs" card in "Notes from Claude", on `SPRINT_DASHBOARD.md` and on the operator dashboard.
  - Entries are never edited once posted: a correction or withdrawal is a new dated entry that names the one it corrects, because the board keeps the old comment. Two changes are allowed: pointing a source at more exact lines (Juno's S00-P14 review, item 4), and a fix that a package's own review asks for, before that package is DONE (S00-P17 reworded six meanings at Juno's request). A changed entry is posted again as a new comment, and the old comment stays.
- **The operator's comments on the "Notes from Claude" cards** (session notes, Breakthroughs, Dream Team) are recorded word for word as a `{"from": "You"}` note on the package or decision they are about, and answered there: those cards are rewritten on every sync and keep no conversation. A comment about no entry is handled like an Inbox idea.
- **Keys in board text** (S00-P19, S00-P20): `trello_sync.py --report`, and so `planning/BOARD_REPORT.md`, writes "[key hidden]" for anything shaped like a key or token, and for IBKR account ids (`U…`, `DU…`, `F…`, `DF…`, `I…` or `DI…` and 5 or more digits). So does the sync's change log, which `--verify` prints into a local session's start notes and `--apply` into the Actions log.
  - The mask is a heuristic for keys and account ids, not for every secret: usernames, passwords, and keys without digits or cut into short pieces pass it (Juno's S00-P19 review, S2).
  - So nobody copies a key, token, password, account number or username from the board: write "[key hidden]" (`velocity-board-keeper.md`).
  - A long id inside a link, such as a commit SHA or a Google Docs id, is hidden too, and so is a short id that starts like an account id (`f704087…`, `df53945`). Links are not exempt, because a link can carry a key: a `?key=…&token=…` query, a bot token in the path, or the id of a document shared with anyone who has the link (Juno's S00-P19 review, N4). Such an id stays hidden: if it matters, ask the operator in a reply note (`needs_reply`: true) what it points to, such as the commit's message or the document's title, because an id pasted again is hidden again. Never print a card's raw text: no tool reads a card unmasked (`--report --whole` hides keys too), and code written to read one would print any key beside the id into the session (Juno's S00-P20 review, F1).
- **Long board text** (S00-P20; Juno's S00-P19 review, S3): the report a local session prints shows 500 characters of a comment and 300 of an Inbox description, and a longer one ends in "… [cut]", with a "Cut here" line in its section.
  - It is read whole on its card in a local session (`trello_sync.py --report --whole`, keys still hidden) before it is recorded, so a cut answer is never recorded as the operator's whole words.
  - The committed `planning/BOARD_REPORT.md` is written whole (`--report-file`, and `--whole` in `board-report.yml`), because a cloud cycle cannot read a card. A cloud cycle that still meets a cut text leaves it unrecorded and keeps `comments_read_through` before its time, so the next report shows it again.
- All comments are posted through the operator's own Trello token. Real board members would need one Trello account per agent.

## What `trello_sync.py --check` checks

It runs in CI (on CI's schedule), and a lighter form runs inside every board mode (`--report`, `--verify`, `--apply`, `--dashboard`): there it skips the breakthrough-source checks and the dashboard match, which only the full `--check` makes. No hook runs it before a commit: each session runs it itself before committing (S00-P15; Juno's S00-P14 review, item 4; wording fixed after Juno's S00-P15 review, must-fix 1 and round 2, R2-1).
- **It checks:**
  - the plan's shape: ids unique and known, statuses, dates in YYYY-MM-DD form, dependencies, checklists, a `blocked_reason` for BLOCKED, the operator's answer on a DONE decision;
  - notes: each has a sender (exactly "Claude" or "You"), text with something in it (a blank text is refused) and a real day (a trailing line break or "2026-10-32" is refused), a `by` signature, when a note has one, names a team member (an unsigned note still passes), `needs_reply` set on any note that asks the operator something, and no note, session note or `team.log` line dated after today (UTC);
  - the team roster and `team.log`; every package owner part is a roster name, "Operator" or "AI dev", joined with " + ";
  - `review_since` on every package in REVIEW (a real date, not in the future), and on no other package;
  - `finished` on a sprint, when it has one: a real day, not in the future, not before the sprint's `start`, on a DONE sprint only; and on S16 once it is DONE (S08-P11);
  - breakthroughs: every field, a known label and member, a short finding, a date not in the future, and a source file git tracks, whose cited lines exist and whose anchor is one of the file's `#` headings (underlined headings and HTML anchors are not read: cite their lines);
  - `SPRINT_DASHBOARD.md` matches the plan.
- **It does not check** whether a finding is true, whether a cited line or heading still holds the evidence after the file changed (only that it exists), whether a date is a real day ("2026-02-30" passes in session notes, `team.log` lines, `updated`, `kickoff` and `last_daily`; notes, verdict dates and `finished` are held to a real day), whether `review_since` matches git history, or whether an owner really did the work. Reviews check those.

## Definition of Done

1. Every acceptance criterion is met and has a test or a cited document.
2. All suites pass locally before the commit (CI runs on a schedule, S00-P16; a red scheduled run is fixed first).
3. No secrets, no orders, no IBKR connection that is not read-only (paper or live), nothing from V1 run (the "Safety boundaries" block in every role file).
4. The backlog, dashboard, handoff and state are updated, with signed notes, `team.log` lines and one short session note.
5. Anything the operator must decide is on a card with `needs_reply`.

**Gates:** a gate's status is DONE only when it is passed, because the board, the dashboard and `team_queue.py` read DONE as passed (S16, the test-dollar run, waits on Gate D); a NO-GO stays BLOCKED, with its `blocked_reason` and the verdict in a signed note (Juno's S04-P11 review, round 2, R2-1). Each gate's verdict is recorded as `verdict` (`{"result": "GO" or "NO-GO", "date", "by", "source"}`). `--check` refuses a DONE gate without a GO, a GO on a gate that is not DONE, and a NO-GO that is not BLOCKED (S00-P25). The board, the dashboard and the queue share one rule, `gate_passed` in `scripts/planning_rules.py`, so a gate DONE without its GO passes nowhere.

**Who decides:**
- Gates D and J are the operator's (PROTOCOL.md §4; ADR-012 rule 5).
- For their GO, the code checks these, and no more:
  - `by` is "operator";
  - every note on the gate comes from exactly "Claude" or "You" ("you" or "Operator" would hide a retraction);
  - every note marked as the operator's (`"from": "You"`) on the gate has words in it and a real day (YYYY-MM-DD), so none is skipped as unreadable: a retraction recorded with a bad date or no words refuses the GO instead of hiding;
  - the latest of them is dated on the verdict's day, so a later word from the operator forces a re-read and a re-dated verdict;
  - that note answers a question: a Claude note on the gate with `needs_reply: true` stands open before it in the notes (the rule that holds the card in "Your decisions") and is dated on or before it;
  - for Gate J, sprint S16 (the test-dollar run) is DONE, its `finished` day is recorded, and the verdict is dated on or after it. There is no fallback to the planned `end`: a sprint that runs late would let a GO predate its results.
- `finished` is the UTC day a sprint really ended. Set it in the same edit that sets the sprint DONE: `--check` requires it on S16 once DONE, and refuses it on a sprint that is not DONE, in the future, or before the sprint's `start`.
- The code cannot tell what the words say or who wrote them. The session that records the GO also picks the verdict's date, the `finished` day and the "You" note.
- So Juno reviews every commit that records a GO on Gate D or J, and reads the operator's words herself (Juno's S00-P25 review, rounds 2 and 3: R2-1, R2-4, R3-3, R3-4; S08-P11 and its review, F1 to F7).
- The other gates are the team's: Atlas records the verdict after Juno's review.

## Retirement

- **When every sprint is DONE:** Nova writes `planning/TEAM_STATUS.md` (RETIRED) and asks the operator to delete the routine (https://claude.ai/code/routines).
- **When only operator-blocked work remains:** a cycle changes nothing.

## Skills and plugins per member (S00-P10, 2026-10-12)

The operator asked for this on 2026-10-12: "donalod each indivisual team memebr skills and plugins required for thier job".

| Member | Skills and tools |
|---|---|
| 🧭 Nova | built-in `schedule` and `loop`; `team_queue.py` (`blockers` for the daily meeting) |
| 📅 Atlas | `team_queue.py status` and `blockers`; the plan checks |
| 🔎 Sage | `catalyst-calendar` (from Anthropic's financial-services, Apache-2.0, vendored in `.claude/skills/`); web search; Drive (read-only); SEC EDGAR; IBKR free news |
| 📊 Quinn | `velocity-study` (our own skill); built-in `dataviz`; `velocity/studies/`; `resources/stats` |
| 📐 Rowan | built-in `simplify` |
| 🔧 Kai | built-in `simplify` and `code-review`; Playwright (Apache-2.0, preinstalled in the cloud image) for screenshots of the local dashboard, run from the scratchpad only against 127.0.0.1 and `file://` pages, never in the repo, CI or the trading path (Juno checked it on 2026-10-22, S04-P11 review, S5) |
| 🧪 Vera | built-in `code-review`; pytest; the leakage test |
| ✅ Juno | built-in `code-review` and `security-review` |
| 📋 Piper | `trello_sync.py`; `mirror_botdata.py` |
| 📦 Finch | the `resources/` conventions |
| 👔 Orion | `team_queue.py status`, `blockers`, `idle`, `weekly`; the PM report |
| 📝 Iris | `team_queue.py` (calendar: `daily`, `weekly`); `docs/team/` minutes |
| 🤝 Ari | `team_queue.py idle`; the roster; `.claude/agents/` and `.claude/skills/` |
| 💹 Ellis | SEC EDGAR (`velocity/data/sources/sec.py`, `fundamentals.duckdb`); `catalyst-calendar`; web search |
| 🎯 Remy | `catalyst-calendar`; `velocity-study`; the engine code; IBKR order-type docs (web) |

**What was considered and left out:**
- **The financial-services plugins' data connectors:** FactSet, S&P and LSEG are paid (D6).
- **Their long-report skills** (8–12 page institutional reports): Velocity doesn't need those.
- **Third-party MCP servers** (`sec-edgar-mcp`, `fred-mcp-server`): AGPL licences and supply-chain risk. Velocity calls the free APIs directly (S05-P06).
- **The Alpha Vantage official MCP:** reconsidered once its key is saved.
- **Python study packages** (alphalens-reloaded, quantstats): added with a hash pin and an ADR only when a study needs them.

Project skills in `.claude/skills/` come with the repo, so the cloud cycles have them too.

