# Session handoff

**Updated:** 2026-10-28 · **Next:** the Scrum team continues (S06 and up); the operator OKs S05-P01 (survivorship caveat). Local sessions do the laptop/iMac/IBKR work.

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
  - **2026-10-28 (cloud, ~15:00 UTC):** **S12-P01 DONE** (config loader): Kai fixed R2-M1 (ledger field names), S-R2-2/3/5 and Juno's round-3 R3-M1 (doc drift); Juno round 3 PASS (`docs/reviews/S12-P01_REVIEW_ROUND3_2026-10-28.md`). Round-2 leftovers routed: S12-P02 (S2, S-R2-1, data_dir), S14 (S5), S16 (S1, S3, S10), S17 (S8), S18 (S-R2-4), S15 (S-R2-6). Next on the risk path: S12-P02. Merged branches `wip/S12-P01*` left on origin for a local delete.
  - **2026-10-28 (cloud, 13:00 UTC):** **S06-P02 DONE**: Juno round 3 PASS (`docs/reviews/S06-P02_REVIEW_ROUND3_2026-10-28.md`; round 2 now on main too) on Kai's must-fix-1 fix (the mirror takes no clock, wall clock only). Follow-ups (M08 test, late-delivery label) added to S06-P10. Branches `wip/S06-P02`, `-fix`, `-review`, `-r3` are merged; the cloud could not delete them (the remote hangs up on deletes): local, delete them on origin.
  - **2026-10-28 (cloud, 12:26 UTC):** **S00-P25 DONE**: Juno's unmerged rounds 1-2 carried from `wip/S00-P25r`; Kai fixed R2-2 to R2-5; Juno round 3 PASS (`docs/reviews/S00-P25_REVIEW_ROUND3_2026-10-28.md`). Follow-up **S08-P11** (Kai; R2-1 the verdict-date gap, R3-1 to R3-4) before any GO on Gate D. S06-P02 round 2 by Juno: PASS WITH FIXES (`docs/reviews/S06-P02_REVIEW_ROUND2_2026-10-28.md`); must-fix 1 (archive job wall clock only) with Kai on `wip/S06-P02-fix`; must-fix 2 is plan records. Local: remove the stale `../velocity-p25r` worktree and `wip/S00-P25r`.
  - **2026-10-28 (cloud, 10:43 UTC):** Kai finished S06-P02's 4 open tasks (now REVIEW for Juno): the mirror job is the only writer of first-seen times (manifest `archived_at`, `flock`, wall clock; `arrivals.json` retired) and the provider only reads; Juno's should-fix items 3-10; fresh-report requests go to the operator by Telegram (`velocity/reporting/notify.py`, Keychain reader `velocity/config/keychain.py`; nothing is sent until the bot and its two Keychain items exist, S13/S18; the trigger is S11-P03); each report carries `started_by` (INFERRED from the request list). Two new PROPOSED knobs (16 of 25). Not done: review nits 11 and 13, O1-O3.
  - **2026-10-28 (local):** no cycle ran 10-22 to 10-28: the cloud hit the shared **weekly** usage limit (PROVEN, run log: `rate_limit: rejected (seven_day)`); it reset 05:00 UTC. This session: Trello caught up (209 calls, `--verify` clean); the operator's 2026-10-16 comments recorded (S06-P02: Telegram delivery and who-started-it; 'Pouria Notes' → S00-P26 team check-in; phone number kept out of the repo); daily loop and weekly review W44 (`docs/team/WEEKLY_2026-W44.md`); S00-P18 DONE pending review: the stored routine now matches `docs/team/ROUTINE_PROMPT.md` (effort xhigh, usage line, Python 3.12); S00-P17: Juno's review PASS WITH FIXES (`docs/reviews/S00-P17_REVIEW_2026-10-28.md`); fixes in (label first, truer meanings, guard-order test); Juno's round 2: PASS WITH FIXES; R2-1 (TEAM.md's breakthrough lines) fixed, checked by Juno (PASS WITH FIXES; the one-line limit applied): **S00-P17 DONE**. The operator said "good" on the puzzle picture (S04-P11). **S00-P18 DONE** (Juno PASS WITH FIXES; the routine's USAGE line points at the latest WEEKLY top 3; stored prompt = copy body, SHA-256 f0e7bd8f…). The operator asked to "finisih the overdue job" (sprint S00, end 2026-10-18): S00-P26 DONE (`docs/team/CHECKIN_2026-10-28.md`); S00-P25 (gate verdicts): Juno's review PASS WITH FIXES (`docs/reviews/S00-P25_REVIEW_2026-10-28.md` on branch `wip/S00-P25r`, worktree `../velocity-p25r`); F7 (main red: two sync tests read S00-P01's live note) fixed; F1-F5 fixed in 4251f9e (`gate_passed` in `scripts/planning_rules.py` is the one gate rule for the board, queue and dashboard; Gate D/J GO needs the operator's note dated on the verdict day, Gate J also S16 DONE); Juno's round 2 is running; then S00-P25 DONE and S00 closes. The operator (2026-10-28): "its a go for juno"; "the vs code is not isntalled on the imac you have to do it from here" → remote login stays forbidden, so S00-P01/P05 are DEFERRED and their iMac inventory is an S18 item ('remote ok' offered); "we dont have money to buy a better plan" → stay on the current plan. This Mac's disk is 98% full (4.6 GB free; V1's evidence mirror sync fails for space). The operator asked where the puzzle picture is (S04-P11): the dashboard runs locally at http://localhost:8501 ('Development progress'); start it with `.venv/bin/streamlit run dashboard/app.py`; their 'easy to read?' answer is awaited. The operator's rule (2026-10-27): "always update trello": every session starts with `--apply` and `--verify`.
  - **The Dream Team** (`docs/TEAM.md`): 10 named agents led by Nova (scrum master). The cloud routine `trig_01C2P462T36xHb5abH2JHpmn` (Opus 5.5) starts a cycle every hour; each cycle takes work through `scripts/team_queue.py` (claims in `planning/claims/`). The first cycle of each day runs the daily loop (stand-up, skills, Atlas assigns). Agents sign notes (`"by"`), so Trello shows their names; the "Dream Team" card shows who is doing what. It retires when every sprint is DONE.
    - It reads `planning/BOARD_REPORT.md`, which the GitHub Action `board-report.yml` refreshes every 2 hours at best, and local cycles refresh with `trello_sync.py --report --report-file planning/BOARD_REPORT.md` (S00-P16).
    - Each run commits and pushes.
  - S03 (requirements) is DONE: the operator said "ok" on S03-P01 (2026-10-12).
  - S04 (architecture) is drafted and in REVIEW: `docs/ARCHITECTURE.md`, `docs/DECISIONS.md`, and the data schemas in `docs/DATA_CONTRACTS.md` (S04-P02).
    - S04-P01 reviewed by Juno (cloud, 2026-10-12): pass with fixes (`docs/reviews/S04-P01_REVIEW_2026-10-12.md`). The should-fix items (modes, a check before every order, risk-only approvals) are new package S04-P08, owner Rowan, before S13.
    - S04-P02 reviewed by Juno: pass with fixes (`docs/reviews/S04-P02_REVIEW_2026-10-12.md`). IBKR bars are already split-adjusted, so `corporate.py` would adjust twice (latent). Fixes: new package S05-P09, owner Kai.
    - S04-P03 reviewed by Juno: pass with fixes (`docs/reviews/S04-P03_REVIEW_2026-10-12.md`). Interface gaps go to S04-P08; a reproduced time-zone look-ahead (naive times read as local) goes to S05-P09.
    - S04-P04 reviewed by Juno: pass with fixes (`docs/reviews/S04-P04_REVIEW_2026-10-12.md`). Double fills are not yet impossible by design (crash just after a send, two sellers on one position, halts that cancel the stop). Fixes: new package S04-P09, owner Rowan, before S13; it asks the operator whether Velocity gets its own IBKR account. Operator: a dedicated account. Rowan built S04-P09 (cloud, 2026-10-12): findings 1-12 closed in `docs/ARCHITECTURE.md` §5/§8, `docs/DATA_CONTRACTS.md` §4-5 and ADR-018 (PROPOSED); F13 carried into S13; a test-only fake broker in `velocity/broker/` (33 tests, no network). Juno reviewed (`docs/reviews/S04-P09_REVIEW_2026-10-12.md`): pass with fixes, 3 must-fix (stale stop amend can oversize the stop, unexplained share counts adopted then sold, re-placed stop lacks a price check after splits). Rowan fixed all 3 plus should-fix 4-8 (new `AMEND_STALE` refusal, `UNEXPLAINED_QTY` class never sold, stop price rule P; 39 fake-broker tests); back in REVIEW for Juno. TRIM as market-on-open narrows OR-1 (PROPOSED, for Atlas/Quinn).
    - S04-P05 reviewed by Juno: pass with fixes (`docs/reviews/S04-P05_REVIEW_2026-10-12.md`). ADR-002 is right, but no config schema exists yet (a typo could silently drop a limit; read-only could become live with one flag). Fixes: new package S04-P10, owner Rowan; question to the operator on D18 (lock the test numbers as theirs?).
    - S04-P06 reviewed by Juno: FAIL, reopened for Rowan (`docs/reviews/S04-P06_REVIEW_2026-10-12.md`): AGENTS.md lacks 6 §59 rules, no ADR covers test dollars before Gate J, 4 decisions lack ADRs. Juno also found CI on main red since 05:03 UTC; Nova fixed `tests.yml` (velocity job now installs `resources/`; planning job skips `tests/velocity`).
  - Operator Inbox idea "dashboard like the old bot": a first shell is in `dashboard/app.py` (S04-P07), V1 look via `resources/ui`, read-only, with a build-progress page. Juno reviewed it (pass with fixes, `docs/reviews/S04-P07_REVIEW_2026-10-12.md`); Kai fixed all points (usage statistics off and local-only in `.streamlit/config.toml`, sprint rules shared with the board in `scripts/planning_rules.py`, mode shows UNKNOWN). Waits on the operator to look at it. Run: `cd ~/Documents/velocity && .venv/bin/streamlit run dashboard/app.py`. The full trading dashboard stays S15.
  - S05-P09 (data contract fixes) passed Juno's review (`docs/reviews/S05-P09_REVIEW_2026-10-12.md`). Follow-ups N1-N8 closed in S05-P10 (Kai; Juno passed it, `docs/reviews/S05-P10_REVIEW_2026-10-12.md`). The `VH_COMMON.md` hash changed twice by disclosure-only text; the chain is noted on S08-P02 to P05. S05-P11 (leftovers F2-F4, `Candidate.security_id`) is DONE: Juno passed it with fixes (`docs/reviews/S05-P11_REVIEW_2026-10-12.md`) and Kai fixed findings 1-4 (the VH script's missing `sha()`, the wrong-company ticker fallback, the shared id for ISIN-less runs). Findings 5-7 are S05-P12. S11-P02 (decision ledger) is DONE: Juno passed it with fixes (`docs/reviews/S11-P02_REVIEW_2026-10-12.md`); Kai added a one-writer lock, safe line splitting, fail-stop after a bad write and 21 tests. F4 (catch a cut-off or restored ledger), F8-F10 and outcome records are S11-P07, before any paper order. S06-P01 (BOT DATA contract) is DONE: Juno passed it with fixes (`docs/reviews/S06-P01_REVIEW_2026-10-12.md`); Kai made bad files set aside instead of crashing the feed and prices fail closed (no C$/A$ read as USD). Rest is S06-P07. Cloud note: run `tests/test_dashboard.py` on its own (in the full run, pytest's bytecode write trips its no-write check).
  - Cloud venv note: `requirements/data.txt` pins numpy 2.5.4, which needs Python 3.12; build `.venv` with `python3.12` in the cloud.
  - The paper IBKR connection works: `scripts/ibkr_check.py --host 10.0.0.238`.
- **Done today (2026-10-12):**
  - **Data (S05):**
    - calendar, quality gates and the point-in-time store;
    - 23 SI2601 names resolved and loaded with 20 years of history;
    - SPY, QQQ, IWM and 11 sector ETFs loaded with 20 years of history;
    - the free data and tools survey (S05-P06).
  - **Research input (S06):**
    - the BOT DATA reader (`velocity/research/botdata.py`, ADR-010);
    - the point-in-time research provider;
    - the run history from Drive upload times.
    - S06-P01, P02 and P04 are in REVIEW for Juno.
  - **Engine (S07, DONE):**
    - the NautilusTrader spike: identical results, but we build our own engine (ADR-006);
    - the clock and point-in-time view, the fill rules, IBKR Fixed costs, accounting, and the shared daily loop (`velocity/engine/`, `docs/PARITY.md`).
  - **Edge test (S08):**
    - baselines measured (`docs/studies/S08-P01_BASELINES_2026-10-12.md`);
    - the study protocol;
    - VH-05 pre-registered.
    - Finding: the 23 hand-picked names are hindsight-biased, so the broad universe S08-P08 is being built locally (about 5,900 stocks, IBKR paper).
- **S00-P14 (breakthroughs, your Inbox idea) is DONE** (cloud, 2026-10-14): a 'Breakthroughs' card in Notes from Claude and a dashboard section, 4 findings seeded; Juno passed it on round 2 (`docs/reviews/S00-P14_REVIEW_2026-10-14.md`). Follow-ups in S00-P15.
- **S00-P15 (team queue follow-ups) is DONE** (cloud, 2026-10-15; Kai, Juno round 2 PASS WITH FIXES, `docs/reviews/S00-P15_REVIEW_2026-10-15.md`): packages in REVIEW record `review_since`; `next` serves the oldest review first; a review queue over 3 is a blocker; only Juno claims a review and `--agent` is required; claim refuses DONE/BLOCKED/DEFERRED; role-file lines and frontmatter are pinned by hash (195 lines; Juno re-pins: `.venv/bin/python tests/test_team_roster.py --pin`). Next: S00-P18 (local: copy `docs/team/ROUTINE_PROMPT.md` steps 3, 5, 6 into the stored routine) and S00-P19 (Kai: R2-3 keys in Inbox card text first, then R2-2, R2-4, R2-5).
- **S00-P19 (Juno's S00-P15 round-2 follow-ups) is DONE** (cloud, 2026-10-21; Kai, Juno PASS, `docs/reviews/S00-P19_REVIEW_2026-10-21.md`): the board report hides key-shaped text in every line; every role-file line is pinned in order, and Juno re-pins; `claim` takes only READY statuses. Follow-ups S1-S4 and N1-N5 are S00-P20 (Kai), S2 first: IBKR account numbers would still reach `BOARD_REPORT.md`. Cloud: build `.venv` with `python3.12`, or `duckdb` is missing.
- **S04-P11 (puzzle picture, your Inbox idea) is DONE** (cloud, 2026-10-22; Kai, Juno round 2 PASS WITH FIXES and closing check PASS, `docs/reviews/S04-P11_REVIEW_ROUND2_2026-10-22.md`): each sprint is a piece on the Development progress tab that fills in as its packages finish; each stage lists its gates (all 'not passed'). Waits on the operator's 'easy to read'. Follow-up S00-P25 (Atlas): `--check` refuses a DONE gate without a recorded GO.
- **S00-P20 (Juno's S00-P19 follow-ups) is DONE** (cloud, 2026-10-21; Kai, Juno PASS, no must-fix, `docs/reviews/S00-P20_REVIEW_2026-10-21.md`): the board report and the sync log hide IBKR account numbers as well as keys; a cut comment ends in '… [cut]' and the committed report is whole; settings.json and the skill files are pinned (`tests/agent_config_pins.json`). Follow-ups: S00-P21 (Kai: F1 hidden ids stay hidden, nits n1-n4), S00-P18 now includes routine step 4 (F2), S13 checks the mask against the real paper id (F3, local).
- **S00-P21 (Juno's S00-P20 follow-ups) is DONE** (cloud, 2026-10-21; Kai, Juno PASS, Ari read Juno's own line, `docs/reviews/S00-P21_REVIEW_2026-10-21.md`): a hidden id stays hidden and the operator is asked what it points to; the re-pin rule names Juno's own-file exception everywhere. Follow-ups S00-P22 (Kai): Nova's step 4, Ari's boundary, who checks Juno's new tools, optional `--pin <file>`, nits m1-m2.
- **S00-P22 (Juno's S00-P21 follow-ups) is DONE** (cloud, 2026-10-21; Kai, Juno PASS, Ari read Juno's own lines, `docs/reviews/S00-P22_REVIEW_2026-10-21.md`): nobody checks their own change, Juno included (another member who did not make the change reads her file and checks her new tools); `--pin <file>` re-pins only the named files. Follow-ups S1-S2 and n1-n4 are S00-P23 (Kai), S2 first (no test runs the `--pin` command line).
- **S00-P23 (Juno's S00-P22 follow-ups) is DONE** (cloud, 2026-10-21; Kai, Ari picked the rule, Juno PASS, Vera read Juno's own lines, `docs/reviews/S00-P23_REVIEW_2026-10-21.md`): in a package the builder may re-pin Juno's file with every line listed, and another member who did not make the change reads it before DONE; outside a package that member re-pins. The `--pin` command is now `main(argv)` and tested. Follow-ups are S00-P24 (Kai), S2 first.
- **S00-P24 (Juno's S00-P23 follow-ups) is DONE** (cloud, 2026-10-22; Kai, Juno PASS, `docs/reviews/S00-P24_REVIEW_2026-10-22.md`): TEAM.md:44 gives one answer (outside a package Juno's file is re-pinned alone); the pin test's hints name Juno's own-file exception; no roster test can write the real pin files; every role file keeps the no-weakening rule. Nits parked in the review: no follow-up package. Next: W43 priorities (Kai S11-P07, Quinn S08-P07, Rowan S06-P07).
- **S04-P09 (order-safety fixes from Juno's S04-P04 review) is DONE** (cloud, 2026-10-22; Rowan, Juno round 6 PASS, `docs/reviews/S04-P09_REVIEW_2026-10-12.md`): a sell order Velocity cannot match is counted and never sold beside (R11); the settle period also runs from the last `Unknown` send (R12); `held` is checked against executions (R13, UNVERIFIED until S17); the TRIM rule says one thing (R14). Leftovers (R10, round-4 nits, Park 1-12, Remy's choice for R11) are one S13 epic item.
- **2026-10-21 (cloud, Nova):** no cycle ran 10-16 to 10-20 (cause unverified). GitHub Actions refuses every job (billing), so there is no CI and the board report is frozen at 10-14: a local session must refresh it, record new comments and run `--apply`. Daily loop and W43 weekly review done (`docs/team/WEEKLY_2026-W43.md`; top 3: reopen the operator's channel, reviews before builds, Gate D on evidence). Juno's S12-P01 round 2: PASS WITH FIXES (`docs/reviews/S12-P01_REVIEW_2026-10-21.md`); M1-M6 closed; R2-M1 (receipt field names the ledger accepts) back to Kai. Juno's S12-P08 review: PASS WITH FIXES (`docs/reviews/S12-P08_REVIEW_2026-10-21.md`); M1 missed settlement module, M2 daily-halt blocking window; back to Finch. Juno's S04-P09 round 4: PASS WITH FIXES, not DONE (R7: the no-double-sale wait can leave a stock without a stop for days); back to Rowan; R8-R10 to S13. The cloud `.venv` lacks duckdb (data install did not take on Python 3.11).
- **Next:**
  - S08-P08: the universe file is done (5,493 US stocks, `docs/research/BROAD_UNIVERSE_2026-10-12.csv`); its 20-year history is loading into `~/velocity-data/broad.duckdb` (detached, about 10 stocks a minute, log `~/velocity-data/logs/broad_universe.log`). Then coverage, the VH-01 to VH-04 verdict runs, and the S05-P08 bias measurement;
  - cloud cycles: reviews first (Juno: S06-P07, S11-P01, S11-P07, S04-P09 round 2), then S11-P03 onward.
- **Waiting on you:**
  - **Security:** delete the Trello comment on S05-P06 that holds the two API keys (still there at 23:10 UTC; the keys are safe in the Keychain).
  - Answered since:
    - ADR-017 "yes approved.";
    - D18 "it needs to be dynamic";
    - the keys are saved (S05-P06);
    - S04-P06 "no bot have full permision to work. dont wait for me to say go you can always go": no separate go before the first $300-test trade; the gates and the cap still apply; Gate J plus written approval beyond the cap is unchanged;
    - S04-P07 "yes its all good for now. its sufficient enough": DONE.
  - D14 is closed (the old files stay). Paper trades are not limited by the $300 test rules.
- **Also done (2026-10-12, later):**
  - **2026-10-13, S11-P01 DONE; S11-P10 built (Kai, Rowan, Vera; local).** Juno's round 2 (same review file) closed F1-F4 and F6; the seam's guarantees hold. The simulator gaps were fixed in S11-P10:
    - bracket children (a stop works only after its entry fills);
    - one seller (stops first; sells cut to shares held; leftover sells cancelled at FLAT);
    - no stacked exits;
    - DAY orders end on no-bar sessions;
    - all-or-nothing submit;
    - no executor view.

    `SimExecutor(portfolio, schedule, store=…, mode=…)` no longer takes a view. 13 tests in `tests/velocity/test_sim_orders.py`; parity exact. S11-P11 (allowlist scan, `EventsView`, hygiene) follows. S11-P03 and S11-P04 depend on S11-P10. In REVIEW.
  - **S11-P10, Juno's review: FAIL (small); fixed** (`docs/reviews/S11-P10_REVIEW_2026-10-13.md`):
    - R1: re-entry after a filled bracket;
    - R2: the stop sells its approved quantity, and protective = entry;
    - R3: a stop started inside its entry's bar is matched from the entry fill, which removes phantom gains;
    - R4: MOO first, then sell stops;
    - R5: one stop copy;
    - R6: a trail starts from the newest close;
    - R7: stops capped at shares held;
    - R8: protective GTC only.

    Round 2 (lean retry at 14:25 UTC; the 10:05 attempt died at the usage limit): PASS WITH FIXES. N1 is fixed: a re-armed stop keeps its role. N3's tests are added. N2 goes to S11-P04, N4 to S11-P11, and N5-N6 are written into PARITY.md. 29 simulator tests; tests/velocity 613. Juno's round 3 (recheck): PASS. **S11-P10 DONE.**
  - **2026-10-13, S11-P11 (Rowan, Vera; local, worktree `../velocity-p11`):** Juno's S11-P01 round 2 N4-N7 and S11-P10 round 2 N4. Decision code is held to an import allowlist (`tests/velocity/test_orchestrator_seam.py`; only `FILE_READERS` may read files) and reads earnings only through `EventsView` (`ctx.events`, `run(…, earnings=…)`). The approval digest takes exact types only; `verify` refuses a `STUB` approval outside DEV and BACKTEST; `submit` refuses a trail that starts at or above its limit entry. Two deferred decisions recorded (risk tightening prices: S12-P02; tick rounding: S13). tests 739, resources 286. In REVIEW; a fresh Juno reviews it.
  - **2026-10-13, S04-P09 round 2 (Juno, local; the cloud built it):** PASS WITH FIXES (`docs/reviews/S04-P09_REVIEW_2026-10-12.md`). M1-M3 hold. New N1 (P2): rule P's 8% fallback loosens a stop that would have fired; N2-N3 (P3) and N4 (recorded on the S13 epic). Back to IN PROGRESS for Rowan. The usage limit stopped both Juno reviews (S11-P05, S11-P11) around 15:00 UTC; they restarted at 19:30 UTC in worktrees `../velocity-p05` and `../velocity-p11` (branches `wip/S11-P05`, `wip/S11-P11`). When each finishes: commit its review to main, route the findings, remove the worktree and its wip branch.
  - **2026-10-13 evening, S11-P11 and S11-P05 after Juno's reviews (local):**
    - S11-P11: Juno round 1 PASS WITH FIXES (`docs/reviews/S11-P11_REVIEW_2026-10-13.md`); Rowan closed J1-J5, J7-J9 (scans in `tests/velocity/seam_scan.py`; `EventsView` keyed by `NYSE:LHX` via `universe.ticker_of`; `NoEarnings` when no view). A fresh Juno is rechecking it in `../velocity-p11` (branch `wip/S11-P11`).
    - S11-P05: Juno round 1 FAIL, small (`docs/reviews/S11-P05_REVIEW_2026-10-13.md`). Fixed: VH-06 Changes before any outcome (earnings-hit metric, B* and C′ controls, estimator pinned by six function hashes and a test); OVERDUE (cap 20 sessions), stale calendar (3 days), three-way `Blackout` (UNKNOWN fails closed), the daily calendar fetch (`--fetch-if-due` in every local cycle; Python needed the system certificate store), read-only store for the weekly view. Open: F1, 8-K times 4-5 hours late for about a third of filers (an S05 follow-up, local). Cause PROVEN: EDGAR's submissions JSON is late for some filers (Apple's page 16:30:28 ET, JSON 00:30:28Z next day). `scripts/sec_accept_check.py` (resumable, read-only) is comparing each company's newest and oldest stored release with its filing page into `~/velocity-data/sec/accept_check.csv` (log `~/velocity-data/logs/sec_accept_check.log`); its offsets decide the per-filer correction. Done 2026-10-14: 1,488 of 3,866 filers shifted (every check agreed), recorded in `sec_time_shift` (`--apply`); `FundamentalsStore.release_times` gives true times (79,455 corrected); VH-06 pins the correction. S11-P05 is back in REVIEW for a fresh Juno.
  - **2026-10-14 (local):** the operator answered "keep it at extra high" (S00-P12): every agent file sets `effort: xhigh`. "should be connected now" (S08-P08): the Gateway answered at 22:06 UTC and the price load resumed (near the end). Daily loop done. S11-P05: Juno rounds 2 and 3 PASS WITH FIXES (F1 exact; G1-G4 closed); H1 fixed (pairing window from 45 days before a release to 7 after; Juno measured 10.2% missed, 24.1% blocked), H2-H3 done, VH-06 re-pinned (f704087f…). Juno's round 4 passed (wording fixed): **S11-P05 DONE**. S08-P10 measured: Nasdaq share volume is 63-229x the stored IBKR volume (`docs/research/VOLUME_UNITS_2026-10-14.md`); Quinn and Kai choose a source next. **S11-P11 DONE** after Juno's round 3 (PASS WITH FIXES: L1, a docstring, fixed; L2-L3 recorded in S11-P03).
  - **2026-10-14, S08-P08 done, S08-P10 opened (Kai, local):** the price load finished at 00:35 UTC: 5,476 of 5,495 listed stocks, 15.3 M bars from 2006 (`docs/research/BROAD_COVERAGE_2026-10-14.md`, `scripts/broad_coverage.py`). In REVIEW. Found: stored IBKR volume is not in shares (1/62 to 1/74 of Nasdaq's share volume on six checks; useRTH on), so the $5M dollar-volume floor passes only ~100 stocks a year. New S08-P10 (Sage, Kai) fixes the unit; S08-P02 to P06 and P09 wait on it. Nasdaq's free quote API (api.nasdaq.com, browser user agent) gives daily share volume; Stooq blocks scripts.
  - **2026-10-14 (cloud), S00-P12 DONE:** resumed from `wip/S00-P12`. Kai made the code match `docs/TEAM.md`: reviews go only to Juno; a builder waiting on review is not idle; idle = no claim and no `team.log` line today or the 2 UTC days before (Orion 7 days); `weekly --done` needs the minutes; `team.log` text is flattened on the card and dashboard. Copy of the routine prompt in `docs/team/ROUTINE_PROMPT.md`. Juno round 2: PASS; N1, N2, N4, N5 are S00-P13 (Kai). The cloud `.venv` must be built with `python3.12`.
  - **2026-10-14, S08-P10 (Sage, Kai; local):** IBKR's docs: historical volume in round lots while the Gateway's "Send market data in lots for US stocks" is on. `ibkr_history.VOLUME_LOT` (100; knob `ibkr_volume_lot`) converts new loads; `scripts/migrate_volume_lots.py --apply` converted the stored rows on 2026-10-14 05:24 UTC (15,302,236 broad, 128,477 SI2601; `store_migration`); the coverage report was re-run (eligible 855 to 2,280 a year). Juno's reviews: S08-P08 PASS WITH FIXES (all fixed: `panel.BROAD_VINTAGE` and the hidden-stock guard, one id per contract, `split_series`, OK bars only, report details; round 2 passed, **S08-P08 DONE**); S08-P10 PASS WITH FIXES: IBKR's converted volume is still not share volume (Nasdaq 0.14 to 2.3 times it, high-priced stocks overstated up to 7x). F2-F7 fixed; F1 decided by Quinn: the SEC's price-tiered round lots since 2025-11 (100/40/10/1) explain it; `velocity/data/volume.py` reads volume with each session's tier; the $5M floor is kept on that scale (about $10M consolidated; pre-registered in VH_COMMON). Juno's round 2 FAILED the monthly tier rule: lots reset twice a year and IBKR counts a pull's whole history in the lot at the pull. `velocity/data/volume.py` now does that (48 stocks: 1.04-2.69, median 2.08); VH_COMMON corrected. Round 3 PASS WITH FIXES; H1-H4 fixed (`lot_factors`: one lot per stock and pull, shared by panel and report). Round 4 passed (I1-I3 fixed): **S08-P10 DONE**. S05-P08 ran: survivorship bias -0.046 pp per 20-session trade (95% -0.071 to -0.021; `docs/studies/S05-P08_SURVIVORSHIP_RESULT_2026-10-14.md`), Juno's review PASS WITH FIXES: the effect is small (about ±0.1 pp) and its sign not established (dated correction in the result; caveat reworded); **S05-P08 DONE**. The VH design run (2007-2018) ran cleanly (`docs/studies/design_runs/`); the zero-share drop is fixed (one share minimum; VH_COMMON dated entry). Juno's readiness check (cut off before its verdict line) found gaps; all fixed (blocks of 4 weeks, missing outputs, caveats, provenance, one-run guard; VH_COMMON dated entry). A design dry run checks the new lines, then Juno's go, then `scripts/run_vh_studies.py --period verdict --out-dir docs/studies` once. The VH design-period run (2007-2018, no verdict) is running in the background (log `~/velocity-data/logs/vh_design_run.log`, reports to `docs/studies/design_runs/`); `run_vh_studies.py` now dates its result files and refuses to overwrite. Then the one verdict run.
  - **2026-10-14 (cloud), S00-P13 built (Kai):** took over a stale claim. `claim` refuses a builder's own REVIEW package (reviews are claimed with `--agent juno`; the stored routine's step 6 still needs a local update from `docs/team/ROUTINE_PROMPT.md`); the roster deny-list catches reworded grants; `weekly --done` refuses empty minutes; review waits show in days. tests 879, resources 291. In REVIEW for Juno. Not built: a review queue over 3 as a blocker (Juno's N5 second half).
  - **2026-10-14 (cloud), S00-P13 DONE:** Juno PASS WITH FIXES (`docs/reviews/S00-P13_REVIEW_2026-10-14.md`); the must-fix items were done in the review commit, merged from `wip/S00-P13`. Follow-ups F2-F8 and O1 (including the stored-routine step 6 update, local only) are S00-P15 (Kai).
  - **2026-10-15 (cloud), S00-P15 built (Kai):** Juno's S00-P13 follow-ups F1, F3-F8 and O1 and the S00-P14 follow-ups (items 4, 5; nits 6, 8, 9). `review_since` backfilled for the 11 REVIEW packages from git history (note on S00-P15). When merging: any package moved to REVIEW elsewhere needs `review_since`, and one leaving REVIEW drops it (`--check` enforces both). tests 966 (1 skipped; run with `PYTHONDONTWRITEBYTECODE=1` for the dashboard's headless test in a fresh venv), resources 291. In REVIEW for Juno; F2 open (local).
  - **2026-10-15 (cloud), S06-P02 reviewed (Juno):** PASS WITH FIXES (`docs/reviews/S06-P02_REVIEW_2026-10-15.md`); back to IN PROGRESS for Kai. Must-fix: the mirror job (S06-P03) becomes the only writer of `arrivals.json` (two readers lose first-seen times); the fresh-report trigger is now an S11-P03 task; the operator is asked how a request reaches Stock Bro.
  - **2026-10-15 (cloud), S06-P04 reviewed (Juno):** PASS WITH FIXES (`docs/reviews/S06-P04_REVIEW_2026-10-15.md`); back to IN PROGRESS for Kai. All history numbers recompute; must-fix: Drive times matched by file name only, and S08-P01 section 4 buys before 4 of 16 runs reached Drive (`history.first_decision`). Rebuilding past runs from the archive moved to new local package S06-P09 (with the S08-P01 re-run, O1); S11-P03 got a replay guard. Cloud venv: the pinned numpy needs `python3.12 -m venv`.
  - **2026-10-15 (cloud), S06-P07 reviewed (Juno):** PASS WITH FIXES (`docs/reviews/S06-P07_REVIEW_2026-10-15.md`); back to IN PROGRESS for Rowan. Must-fix: an ISIN-less rerun that writes the company name differently counts as another company, so a replaced BUY run can be served as FRESH (honour `supersedes_run_id`; unlinked case AMBIGUOUS, ADR-010). Also seen: `resources/tests/test_process_supervisor.py:327` failed once, then passed (flaky, not yet a package).
  - **2026-10-15 (cloud), S06-P08 reviewed (Juno):** PASS WITH FIXES (`docs/reviews/S06-P08_REVIEW_2026-10-15.md`); back to IN PROGRESS for Ellis. Must-fix: the note's headline overstates coverage (20 of 27 figure pairs compared, 16 agree within 1%, 4 differ; revenue for 4 of 9 SEC filers), and task 2 was ticked though convertibles, warrants and going concern were not checked (unticked). Juno's 15 extra tests are in `tests/velocity/test_report_check_review.py` (Kai or Vera to check them).
  - **2026-10-15 (cloud), S11-P07 reviewed (Juno):** PASS WITH FIXES (`docs/reviews/S11-P07_REVIEW_2026-10-15.md`); back to IN PROGRESS for Kai. A cut-off, emptied or deleted ledger is caught, but a folder restored with its `.head` still opens and re-allows a used intent id (the earlier claim overstated this). Must-fix: approval legs compared raw, runbook re-anchor routes, anchor docs, account guard weaker than `redact`. Should-fix 5 (P1): bind each intent to its exact approval before S13. Juno's 16 tests: `tests/velocity/test_ledger_review_s11p07.py` (Kai or Vera to check). Outcome records (task 5) need a home (Atlas).
  - **2026-10-15 (cloud), S11-P08 reviewed (Juno):** PASS WITH FIXES (`docs/reviews/S11-P08_REVIEW_2026-10-15.md`); back to IN PROGRESS for Remy. Costs and fill claims check out ($2.30 round trip = 46% of a $5 loss at $150). Must-fix: M1 entries need a price-bounded limit under D18 (a market-on-open jump broke the caps: planned $4.86, actual $16.56); M2 findings 2a, 2b, 3, 5, 6 not yet routed (task 2 unticked); M3 playbook must follow the VH verdicts and OR-1/3/4. Juno's 10 tests: `tests/velocity/test_trader_review_s11p08.py`. `tests/test_dashboard.py` failed once then passed (possible flake, Vera).
  - **2026-10-15 (cloud), S00-P15 DONE (Nova, Kai, Juno):** merged main (S00-P17) in; `breakthrough_text` lives once, in `scripts/planning_rules.py`. Kai fixed should-fix 3 and nits 6, 8, 9, 11; Juno's round 2 PASS WITH FIXES; Nova fixed R2-1 (TEAM.md). tests 1005 (1 skipped), resources 291. F2 is S00-P18 (local); R2-2 to R2-5 are S00-P19.
  - **2026-10-14, S05-P08 (Quinn, local):** the 400 delisted stocks' Tiingo prices are saved; `velocity/studies/survivorship.py` and `scripts/run_survivorship.py` are built and tested; the prereg's Changes put delisted volume on IBKR's scale (÷2.08; sensitivity ÷1). Run `scripts/run_survivorship.py --out docs/studies/S05-P08_SURVIVORSHIP_RESULT_<date>.md` once Juno passes S08-P10 (round 3 running in `../velocity-p10`).
  - **2026-10-14, GitHub Actions stopped (the free minutes, not a payment; S00-P12, S00-P16):** since 13:41 UTC every job is refused ("recent account payments have failed or your spending limit needs to be increased"). Until the operator fixes it: run `pytest` locally, and after each push run `.venv/bin/python scripts/trello_sync.py --apply` then `--verify`. `planning/BOARD_REPORT.md` is not refreshed hourly. Asked on S00-P12 (needs_reply).
  - **2026-10-14, VH verdict readiness, round 2 (Juno; Quinn fixed; local):** Juno said READY WITH FIXES (8 items: the one-run guard ignored a dirty tree and other worktrees' history; VH-04 skipped entries above one slot silently; the VIX secondary was thinner than the primary; VH-02 in bp; provenance; calendar exits; wording; tests). All fixed in `060d8ef` with a dated VH_COMMON entry; 906 tests pass; the design dry run is clean. Juno's round 3: NO-GO (R3-1 VH-04 never sold positions exiting after SPY's last bar; R3-2 VH-02's tail check on unpaired trades; R3-3 to R3-6 minor); all fixed in `581e189` with a dated VH_COMMON entry (912 tests pass). Round 4 (that diff only) runs in worktree `../velocity-vh`, branch `wip/S08-P02`; on GO, from a clean main: `.venv/bin/python scripts/run_vh_studies.py --db ~/velocity-data/broad.duckdb --spy-db ~/velocity-data/bars.duckdb --period verdict --out-dir docs/studies`, once.
  - **2026-10-14, VH-01 to VH-04 verdict run DONE (once; Quinn; local):** Juno's round 4 said GO (`docs/reviews/VH_VERDICT_READINESS_2026-10-14.md`). Run at `0ac2c03` from a clean tree, 20:33 UTC; reports committed unedited in `6511937` (`docs/studies/VH0?_RESULT_VERDICT_2026-10-14.md`): VH-01 INCONCLUSIVE (UP vs all +0.13%, -0.14% to +0.39%); VH-02 INCONCLUSIVE (+0.04%); VH-03 FAIL (-0.44%: buy at the next open); VH-04 FAIL (filtered drawdown -52.8% vs -40.0%; VIX secondary FAIL). Juno's results review: PASS WITH FIXES (`docs/reviews/VH_VERDICT_RESULTS_REVIEW_2026-10-14.md`): verdicts stand and reproduce; the first notes overstated them (per week, not per trade; INCONCLUSIVE = no proven edge; the 2020 crash weeks drive the means; VH-04's figures are one seed, FAIL on 10 of 10). Reading and S11-P03 proposals: `docs/studies/VH_VERDICT_READING_2026-10-14.md`. **S08-P02 to P05 DONE.** Never re-run. S00-P16 (REVIEW): GitHub's free minutes, not a payment, stopped Actions; checks now run on a schedule (~750 min/month) and local sessions sync Trello after each push.
  - **2026-10-14, S08-P09 VH-06 (Kai, Quinn; local, worktree `../velocity-p09`, branch `wip/S08-P09`):** `velocity/studies/vh06.py` and `scripts/run_vh06.py` (pins checked at run time; own one-verdict guard); dated clarifications in `VH06_PREREG.md` before any verdict-period number; `tests/velocity/test_vh06.py`. `sec_accept_check.py` re-run: all 3,866 filers already checked, file hash unchanged. Design run (2007-2018) done (`docs/studies/design_runs/VH06_RESULT_DESIGN_2026-10-14.md` on the branch; 647,263 signals, 16.5% date unknown). Juno's review: PASS WITH FIXES (`docs/reviews/S08-P09_REVIEW_2026-10-14.md` on the branch); fixes in `ec66022` (CIK map from both SEC tables, guard, pins incl. `blackout`, tests, report); prereg SHA-256 `7c2716fe…`. Design re-run at `ec66022` (`design_runs/VH06_RESULT_DESIGN_2026-10-14_run2.md`; unknown 15.9%). Juno's round 2: PASS; R2-1/R2-2 applied; merged into main (`8ed15db`); the one verdict run DONE at `b18aba3` (21:12 UTC; `docs/studies/VH06_RESULT_VERDICT_2026-10-14.md`, never re-run): B INCONCLUSIVE (earnings-hits -93.2%, -15.4 bp), C INCONCLUSIVE (-85.8%, -23.0 bp); by the prereg ADR-019 stays a risk rule, not an edge claim. Juno's results review: PASS WITH FIXES (`docs/reviews/VH06_VERDICT_RESULTS_REVIEW_2026-10-14.md`): verdict stands; the cost is not settled (-15.4 bp within week, about -34 bp pooled, about -3 bp among dated stocks); window 10 removes only about half. Reading: `docs/studies/VH06_VERDICT_READING_2026-10-15.md`; ADR-019 records the verdict and PROPOSED changes (window 21, unknown blocked, sell before for held names) for S11-P03. **S08-P09 DONE.** Under way (local, 2026-10-15): Juno reviews S00-P16 (`../velocity-p16r`) **S00-P16 DONE** (Juno PASS WITH FIXES; `--apply` refuses a stale checkout; `--report-file` refreshes the cloud's board report). S04-P09: Juno's round 3 found R1 (a stop-fired sale beside an UNKNOWN sell could short the account) and R2-R6; Rowan's fixes in `620ca1c`; round 4 recheck in `../velocity-p09t`. One unexplained test failure before that commit did not reproduce (6 reruns pass); **S04-P06 DONE** (Juno round 2 PASS WITH FIXES; Rowan's text fixes: ADR-004, ADR-017 ACCEPTED in part, Status lines, ADR-014's unquoted permission removed, GATE-I's last criterion per ADR-012 item 3); S11-P03 (Orchestrator rules) is unblocked for the cloud team. (`scripts/run_vh06.py --period verdict --out-dir docs/studies`, from a clean main after merging the branch).
  - **Usage:** at max effort the 5-hour budget ran out within about an hour four times (around 21:40, 00:00, 05:00 and 10:10 UTC), pausing every agent for hours. Ari asked the operator on S00-P12 whether to switch to normal effort (yes/no).
  - **Gateway down since 06:45 UTC on 2026-10-13:** the price load stopped at 4,258 of 5,493. Kai asked the operator on S08-P08 to log the iMac Gateway in. The SEC event load finished (212,319 earnings releases, 3,866 companies).
  - **2026-10-13, S11-P01 round 2 (Rowan, Vera; local):** Juno's review (`docs/reviews/S11-P01_REVIEW_2026-10-12.md`) passed with fixes. F1-F7 are closed:
    - approvals only through `issue()`, checked by `verify()`;
    - the executor's mode and one use per leg; all-or-nothing submit;
    - the verdict bound to its proposal;
    - strict `Leg` and `Proposal`;
    - working orders in `DecisionContext` and DAY entries;
    - private view internals; `run()` clock checks.

    39 tests in `tests/velocity/test_seam_hardening.py` and widened AST scans. F8 (replay the VH rules through `run()`) is now a task in S11-P06; F9-F11 are S11-P09. `SimExecutor` now needs `store=` and `mode=`, and `ApproveAllRisk(mode)` has no default. Back in REVIEW.
  - **2026-10-13, S08-P09 started (Kai, local):** `scripts/load_sec.py --events-only --skip-loaded` is loading SEC 8-K 2.02 and Form 25 times for the broad universe. It runs detached (log `~/velocity-data/logs/sec_events.log`) and holds `fundamentals.duckdb` while it runs, so scripts that read that store wait until it ends. VH-06 runs after the price download (S08-P08, 3,641 of 5,493 at 04:55 UTC). `docs/reviews/S11-P01_REVIEW_2026-10-12.md` is being written by Juno (local agent); don't commit it until Juno finishes.
  - **2026-10-13, S11-P05 (Sage, Quinn; local):** earnings dates, point in time (`velocity/data/earnings.py`; Alpha Vantage calendar saved raw in `~/velocity-data/earnings/`; estimate from SEC 8-K 2.02). ADR-019's interim rule: no new entry within `EARNINGS_BLACKOUT_SESSIONS` (10) of a release (RTX and SPWR blocked today; `docs/research/EARNINGS_WEEK_2026-10-13.md`). VH-06 pre-registered (`docs/studies/VH06_PREREG.md`, SHA-256 c34256c7…) and runs in the new S08-P09. Juno's S11-P01 review is running locally (the first attempt died at the usage limit). The daily loop of 2026-10-13 is done; local cycles now take cloud work when idle (operator: "why did you stop. continue working on the project"). In REVIEW.
  - **S11-P08 (Remy, run locally to activate the last idle member):** trader's review (`docs/reviews/S11-P08_TRADER_REVIEW_2026-10-12.md`). Six findings with owners:
    - earnings gaps against D18: small names opened 10%+ lower on 13.5% of earnings sessions vs 0.5% of other days, so the safe default until S11-P05's study is no entry before earnings and no holding through it;
    - IBKR's $1 minimum commission is about 46% of a $5 planned loss (to S12-P03);
    - slippage of at least half a tick;
    - trail by amendment, never IBKR's native TRAIL;
    - a smaller cap on opening orders;
    - halts and corporate actions.

    Plus a PROPOSED playbook for S11-P03. Every member has now logged work. In REVIEW.
  - **S12-P08 (Finch, local):** read-only scout of V1's safety code (`docs/research/V1_SAFETY_CODE_SCOUT_2026-10-12.md`). Nothing extracted: everything is coupled to V1's `BotState`, `CFG` and KuCoin, and Velocity's ADR-016 and ARCHITECTURE §5 already cover it. Six lessons; three new ones added to S12-P05 (net-of-fees halts; unknown P&L blocks entries; exchange-session day, no in-day recovery). S06-P08's review moved to the cloud. In REVIEW.
  - **S06-P08 (Ellis, local):** the 11 active BOT DATA runs checked against SEC filings, point in time (`velocity/research/report_check.py`, `scripts/check_report_numbers.py`, note `docs/research/REPORT_NUMBERS_CHECK_2026-10-12.md`). Same-date figures agree within 1%. Four flags (ABUS shares, ARRY cash, CODX shares, UMAC cash) are each explained in the report's own text (tender, AWM acquisition, newer proxy, investments). METX and RKV are not SEC filers; TLX is IFRS. Two hypotheses proposed to Quinn (financing overhang; report freshness). S00-P12's review moved to the cloud, so it is independent of the builder. In REVIEW.
  - **S00-P12 (local; Atlas, Ari):** the operator's "Pouria Notes" card ("Develop a Agent Resource department …") is built. The team is 15 members in 7 departments (`docs/TEAM.md`). New members:
    - 👔 Orion (CEO): weekly review, retro, top 3 priorities;
    - 📝 Iris (Secretary): minutes, calendar, action items;
    - 🤝 Ari (Agent Resources): the daily activation check `team_queue.py idle`, onboarding, weekly training;
    - 💹 Ellis (financial analyst);
    - 🎯 Remy (senior trader; reviews only, never orders).

    `team_queue.py weekly` runs the weekly review. The first minutes are `docs/team/WEEKLY_2026-W42.md`. First jobs: S06-P08 (Ellis, local), S11-P08 (Remy, cloud), S12-P08 (Finch, local). The cloud routine prompt has the idle check and the weekly review. New `tests/test_team_roster.py`. In REVIEW.
  - **Cloud stall:** the 21:40 and 22:40 UTC cloud cycles stopped at once on the shared 5-hour usage limit. It reset at 23:00, and a cycle was started by hand at 23:07 (it took S04-P06, Rowan).
  - **S08-P08 load fix (Kai, local):** the history load stopped at 23:11 UTC after 282 stocks. NASDAQ:ASTI's split-adjusted early prices reach $62 trillion, beyond the store's DECIMAL(18,6). Such bars are now flagged `OUT_OF_RANGE` and left out (`velocity/data/quality.py` `storable`; `PRICE_MAX` in `bars.py`), and `BarStore.add` refuses them with a clear error. ASTI loaded 2,830 bars with 2,195 left out. The watcher resumed at 23:21 UTC, and the load keeps going (about 300 of 5,493 done at 23:25). The coverage report must state how many bars `OUT_OF_RANGE` left out per stock.
  - S06-P07 (Rowan, local): Juno's S06-P01 findings 5 and 7-11 closed in `velocity/research/botdata.py`: file name, `run_id` and engine checked against the content; a report generated after Velocity first had it is a clock error (`BAD_TIME`); ISIN-less company keys carry the company name (`TICKER:TLX:TELIX PHARMACEUTICALS`); scores must be JSON numbers (`SCORE_TEXT`); `BAD_LEVEL`, `PLACEHOLDER`, `TIE`; BOM and duplicate keys; `active_runs` works on copies; ISIN country prefixes; conflicts in `provider.rejected`. New knob `CLOCK_TOLERANCE_MINUTES` (5). 54 tests (`tests/velocity/test_botdata_s06_p07.py`); 16 of 16 real runs still pass, 11 active. In REVIEW.
  - S08-P08: the broad universe is complete (5,493 stocks: 4,946 common, 364 ADR, 183 REIT; 383 skipped); `load_history.py` prints progress as it goes. ABAT has no IBKR data permission (0 bars, skipped).
  - **Max effort** (operator: "use max effort for now tell the agents to use max effort. push today"): every agent file sets `effort: max`, the board keeper runs on Opus 5.5, and the cloud prompt passes max to every agent. The routine API ignores a session-level effort setting.
  - S11-P01: the Orchestrator interface and the risk step in the loop (approvals only; `ApproveAllRisk` stub until S12-P02; `ResearchView`). Parity still exact. In REVIEW.
  - Streamlit 1.65 adds machine-local symlinks (`.agents/`, `.claude/skills/developing-with-streamlit`) when the dashboard first runs. They are now in `.gitignore`: not committed, not a reviewed team skill.
  - S11-P07: the ledger now has a head anchor (a cut-off, emptied or restored file refuses to open), intent/approval/fill cross-checks, account and time guards, and one file for every kind (`docs/runbooks/LEDGER_REPAIR.md`). In REVIEW.
  - **S05-P12 DONE (cloud):** Juno passed it with fixes (`docs/reviews/S05-P12_REVIEW_2026-10-12.md`): the truncated-name rule matched different companies (352+ extra pairs over the broad universe). Kai made it strict (only the last word of a cut-off IBKR name, 28+ chars, may be a prefix), splits outside the 1990+ calendar fail with a clear error, unmatched names are always logged, `known_at`/`is_stale` refuse naive times.
  - **S04-P07 (cloud):** Juno's follow-up review passed with fixes; Kai fixed the Desktop launcher (`scripts/velocity_dashboard.command`: no hidden Streamlit email prompt, 127.0.0.1 only, no `git pull`, plain messages if the repo or `.venv` is missing; Desktop item should be the one-line stub in its header). Waits on the operator to try it. Also fixed red CI from S00-P11 (board crashed on ticked acceptance entries; `80f5e03`).
  - **S00-P11 DONE (cloud):** a one-minute PM report (sprints and packages done, each member's activity, blocked and waiting items) on the Dream Team card, the dashboard and `SPRINT_DASHBOARD.md`; `team_queue.py blockers` is the daily blocker-meeting agenda (blocked, waiting, stale claims, WIP over one per member, board differences); Atlas's board check joins the daily loop. Juno: pass with fixes, all fixed (`docs/reviews/S00-P11_REVIEW_2026-10-12.md`). First meeting: Kai holds 4 packages in REVIEW, so reviews come before new builds.
  - **Shared usage:** the cloud hit the 5-hour limit twice (11:48 and 17:43 UTC), partly because of heavy local work. Local cycles now take only `where: local` packages (enforced by `team_queue.py`). A claim stays fresh while its `wip/<id>` branch keeps moving and expires after 50 silent minutes.
  - S05-P12: Juno's S05-P11 findings 5-7 closed (calendar from 1990, naive-time guards, truncated IBKR names match). In REVIEW.
  - **S05-P08:**
    - pre-registered (`docs/studies/SURVIVORSHIP_PREREG.md`);
    - 400 delisted stocks downloading from Tiingo (`scripts/fetch_delisted_tiingo.py`, detached, about 8 hours, files in `~/velocity-data/survivorship/tiingo/`);
    - the delisted list comes from Alpha Vantage.
  - **S08-P08:**
    - 5,068 stocks resolved, then the Gateway dropped again (about 18:05 UTC);
    - `scripts/broad_load_when_ready.sh` now retries until the whole load completes. Waiting on the operator's Gateway login.
  - Operator answers (17:02-17:19 UTC):
    - ADR-017 approved;
    - the IBKR account is dedicated to the bot;
    - D18 "dynamic": the $300 total is fixed, and the team tunes the per-trade numbers inside it;
    - the Alpha Vantage and Tiingo keys are in the Keychain (S05-P08 unblocked);
    - the dashboard is a Desktop double-click (`Velocity Dashboard`);
    - new S00-P11 (PM report, blocker meeting, board checks).
  - **Security:** the operator pasted keys in a Trello comment. They never reached git, and the board report now hides key-like text. The operator was asked to delete the comment.
  - **The IB Gateway answers again (17:19 UTC):** the broad universe is being built, and the 20-year history load follows automatically into `~/velocity-data/broad.duckdb`. Don't stash or check out `docs/research/BROAD_UNIVERSE_2026-10-12.csv` while it runs; commit it when the build ends.
  - S11 planned (6 packages). S11-P02 built: the hash-chained, fsynced decision ledger (`velocity/ledger/`). In REVIEW.
  - S12-P01 (cloud): Juno passed it with 6 must-fixes (`docs/reviews/S12-P01_REVIEW_2026-10-12.md`); Kai closed all six plus S6/S7/S9/S11 (risk settings only for `velocity.risk`, keyed-HMAC receipt with `velocity-receipt-key`, finite money, fixed knobs per mode; 134 config tests). Back in REVIEW for Juno; S1-S5, S8, S10 still open.
  - S13-P01 (cloud, Rowan): ADR-017 broker path, PROPOSED, and the weekly login runbook. IBKR pages were blocked by the cloud network, so evidence is from research 10. Found: ADR-016 lacks a stop `amend` (task added to S04-P09); V13-02 (TSX paper order) dropped; setup doc fixed (D8 Fixed, D4 $300,000 paper). Juno reviews ADR-017 next.
  - S12 planned (7 packages). S12-P01 built: `velocity/config` and the five mode files (`config/*.toml`), with the D18 ceiling in `velocity/risk/ceiling.py`. In REVIEW. Paper blocks new entries until the Telegram and Flex secrets exist.
  - S04-P08 (cloud, Rowan): ARCHITECTURE.md settles the order path: one explicit mode, send-time checks before every order, only risk can issue an approval (bound to its mode), halt table (stops never cancelled), typed interfaces, new ADR-016. Juno: pass with fixes, all must-fixes applied. DONE. Follow-ups added to S11, S12, S13 and S06-P02 (arrivals.json single writer).
  - S05-P11: Juno's S05-P10 leftovers closed (exchange-clock split check, research fallbacks, naive-time guards, `Candidate.security_id`, an append-only conId map backfilled for 37 names, registration hashes in study headers). In REVIEW.
  - Usage-limit lesson: the 11:40 cloud cycle hit the account's 5-hour limit mid-package and lost its draft. Claims now expire after 90 minutes, and work in progress goes to `wip/<id>` after each step.
  - S04-P10 DONE (cloud): Juno passed it with fixes; Rowan fixed the docs (allow-list only machine-local, risk-only loading, no read_only flag), Kai fixed `redact` (hashes survive, more shapes) and the knob test. Earlier: ADR-002 rewritten after Juno's review: settings fail closed, operator-only risk numbers, a D18 ceiling in code, five mode files that must agree (`docs/CONFIG_SCHEMA.md`, `config/knobs.toml`, `velocity/reporting/redact.py`). In REVIEW for Juno. The S12 epic gains the config loader and the settled-cash rule.
  - S00-P10: each Dream Team member has its skills and tools (`docs/TEAM.md`), with the project skills `catalyst-calendar` (Anthropic, vendored) and `velocity-study`. The cloud routine allows the Skill tool.
  - S05-P09: Juno's data findings fixed (no double split adjustment, atomic batches, bars carry the IBKR con_id, research matched by company, naive times refused). In REVIEW for Juno.
  - The cloud team reviewed S04-P01 to P06. S04-P06 failed and was reopened; the fix packages are S04-P08, P09 and P10 and S05-P09.
  - S06-P03: BOT DATA is archived from the synced Drive (MacBook Air) with hashes; all 16 runs pass the contract.
  - S05-P07: SEC EDGAR fundamentals and events for the 23 names (ADR-011);
  - S09-P01, P02, P03, P05 and P06: features with a generic leakage test;
  - the cloud team reviewed S04-P01 to P06 and fixed CI.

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
- **The board updates itself.** A local session syncs it after each push; GitHub's scheduled job syncs the cloud team's pushes every 2 hours (S00-P16: the free Actions minutes).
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
