# VH-01 to VH-04: verdict-run readiness review (Juno, 2026-10-14)

verdict: pending

Reviewer: Juno (velocity-reviewer), at `4eada27` on `wip/S08-P02`. Read-only DuckDB on `~/velocity-data`; no IBKR.
No verdict-period (2019+) VH number was computed: my own code loads bars only to 2019-04-30.

## 1. Runner against the preregs (code reading; design data where noted)

- **Matches (PROVEN by reading, and by my independent code on 2007-2018):** signals, the $5 / $5M floor, 252 sessions,
  Friday sampling, next-open entry, 20-session control, UP / SMA50>SMA200 / 12-1 flags, the 3xATR and 2xATR trails,
  the +10/-5 bracket (stop first), the 1x / 0.5x ATR limit (gap fills, touch does not, unfilled = 0), the
  PASS/FAIL/INCONCLUSIVE rules, 2x slippage (20 bps), Holm over the secondaries, VH-02's worst-5% condition, VH-04's
  two bars and FAIL bar, 4-week block interval, periods 2007-2018 / 2019 on (holds must finish).
- **Missing from the runner (PROVEN):** VH-01's share of SI2601 picks that were UP (VH05_RUNS.csv); VH-02's return per
  session held; VH-03's SI2601-zone secondary (descriptive); VH-04's VIX < 25 secondary; PROTOCOL's SPY return
  beside the control; an evidence label on the verdict line.
- **Wording mismatches (PROVEN, small):** VH-03 says the control sells "20 sessions after the signal"; the code sells
  20 after the entry (21 after the signal), as VH_COMMON's control does. "ATR(14)" is the simple mean of 14 true
  ranges in the study; the engine's default `atr14` is Wilder's (`velocity/features/volatility.py`:26, :61).
  12-1 momentum needs 253 closes, so the 252-session rule leaves it undefined on 453 design signals (counted "not
  momentum").

## 2. Dated changes and leakage

- **Hashes (PROVEN, recomputed):** the four preregs hash to the backlog notes (`741b3316…`, `a634809d…`, `32b40648…`,
  `1f8eea8c…`) and are unchanged since `9ff5da8` (2026-10-11). VH_COMMON at registration hashes to the noted
  `67f42b83…`; since then its body gained only the flagged split-basis line, and every other change is a dated entry.
- **Order (PROVEN, git):** the volume entries (10-13, 22:44-23:15 PDT) precede S05-P08's run (10-14 03:44) and the
  design run (03:48). The one-share entry (`5e55b00`, 04:06) follows S05-P08, which had computed 2019-2026
  control-arm outcomes: the survivors' all-signal mean (+0.63 pp per hold, S05-P08 review §2) and the 990 dropped
  signals' -9.95% gross. So "before any verdict-period outcome" is not literally true.
- **Does it leak a verdict? (INFERRED: no.)** No 2019+ VH treatment-vs-control number exists: no VERDICT file in the
  repo, worktrees, scratch or `~/velocity-data`, and the only run log is the design run. A control-arm mean says
  nothing about UP-minus-all, A-minus-hold, level-minus-open or the filter. The one-share fix removes a hindsight
  selection (a later reverse split), so it would be made in either direction; in 2007-2018 its 696 signals were 57%
  UP (61% overall) and it moved VH-01 by -0.006 pp and VH-03 by +0.010 pp (PROVEN, my code).
- **Minor (INFERRED):** no embargo: design holds end in early 2019 (40-session arms about 2019-03), harmless as
  nothing is fitted. The 2019-2026 market path was public when VH-04's filter was registered.

## 3. Result files

- **Hashes (PROVEN):** each report prints the SHA-256 of its prereg and of VH_COMMON at run time (`header`, :49-58);
  the design reports carry `3a39ae78…`, VH_COMMON before the one-share entry, as their note says.
- **Caveats:** split basis (PROVEN, `SPLIT_BASIS_CAVEAT`) and price-only are there. The survivorship text is the
  corrected one but its sign is reversed (PROVEN): it says the control's mean "moved by -0.05 pp when delisted stocks
  are added", yet S05-P08's bias is survivors minus with-delisted (`survivorship.py`:81), so adding them raised it
  by 0.05 (interval then about -0.01 to +0.09). The volume statement VH_COMMON promises for "every report" (IBKR
  round lots via `velocity.data.volume`, 48-stock sample 2026-09-14 to 2026-10-12, 1.04-2.69x below the tape) is
  absent (`CAVEAT`, :37-41).
- **Vintage and code (PROVEN absent):** no report states the vintage (2026-10-14 01:00 UTC), the stores or the git
  commit, so a verdict file cannot be tied to its inputs.
- **Re-run refusal (PROVEN by reading, :236-240):** refused only for the same UTC date and the same `--out-dir`. A
  verdict run tomorrow, or into a scratch folder, is not refused. The header date is local, the file name UTC.

## 4. Design-period re-run with the one-share change (scratch only; 2007-2018)

- **Independent recomputation (PROVEN, own SQL/features/costs/paths):** 647,263 signals, 396,952 UP, 2,159 series,
  585 weeks, exactly as reported; the old primaries reproduce (VH-01 -0.252%, VH-02 -0.245%, VH-03 +0.152%).
- **Runner re-run to scratch (PROVEN):** VH-01 -0.26% (-0.44 to -0.09), VH-02 -0.25%, VH-03 +0.16% (-0.06 to +0.38;
  2x +0.27%, +0.05 to +0.48); my code agrees. VH-04 is unchanged: its portfolio sizes on its own and still skips any
  entry above one slot (620 design UP signals above $5,000).
- **The registered interval is too narrow (PROVEN on design data):** weekly differences have lag-1 autocorrelation
  0.48-0.69 (20-session holds overlap four signal weeks). 4-week blocks widen the intervals about 1.6-1.8x: VH-01
  -0.57 to +0.03 (i.i.d. -0.44 to -0.09); VH-03 at 2x -0.06 to +0.59 (i.i.d. +0.04 to +0.49, a lower bound > 0).
- **Calendar (PROVEN):** VH-04's SPY calendar lacks 2007-07-02, 2026-10-12 and 2026-10-13 (counts only); no design
  effect (before the first signal, 2007-10-19; identical with a repaired calendar).

## 5. Tests

`pytest -q tests`: 895 passed (PROVEN); `py_compile` clean; reverting the one-share line fails its test (in-memory
mutant). No test covers `vh01`-`vh04`, `holm`, VH-04's `judge`/`portfolio` or the overwrite refusal.

## Round 2 (2026-10-14)

Reviewer: Juno, at `8b344c5` (wip/S08-P02, clean tree). Read-only DuckDB; no 2019+ VH signal built or run (for 2019+ my
VIX check matched dates only).

**Round-1 findings closed (PROVEN, by reading and a scratch run)**
- Outputs: SPY beside the control, evidence labels, VH-01's SI2601 share, VH-02's return per session, VH-04's VIX line,
  VH-03's zone line disclosed as not run. Clarifications (control timing, simple ATR, 12-1 needing 253 closes) are in
  VH_COMMON. Survivorship sign corrected; volume caveat present; UTC run time, commit and vintage in every header.
- Intervals: `week_bootstrap(block=1)` makes the old RNG calls (other callers unchanged). The dry-run 4-week intervals
  match my independent ones (VH-01 -0.55 to +0.03 vs -0.57 to +0.03; VH-03 at 2x -0.06 to +0.59 vs -0.06 to +0.59).
  8-week blocks are about 10-15% wider (INFERRED: worth a sensitivity line, not required).
- Reproduction: the runner at clean `8b344c5`, design period into scratch, gives bodies identical to
  `design_runs/check_2026-10-14/` (those headers say `d7cef3b` "with uncommitted changes").
- VIX alignment: both indexes are naive midnight dates; 0 mismatches against my own CSV parse on the 585 design signal
  sessions; every SPY session has a VIX date (3,019 in 2007-2018; 1,954 to 2026-10-09); no duplicate dates.
- Prereg hashes unchanged; no `*RESULT_VERDICT*` file in either worktree, scratch, `~/velocity-data` or git history.
  `pytest -q tests`: 899 passed; `py_compile` clean.

**Open, ranked (fix all before the run; none needs a 2019+ look)**
1. P2 guard (`run_vh_studies.py`:61-68, :311-317, PROVEN by reading): a dirty tree is only labelled, untracked files
   are ignored (`--untracked-files=no`), and the "already run" check sees only this checkout's `docs/`, so a verdict
   written in `velocity-vh` is invisible to `~/Documents/velocity` until merged. Fix: refuse `--period verdict` when
   `git status --porcelain` (untracked included) is non-empty or `git log --all --name-only` holds a VERDICT file.
2. P2 VH-04 sizing (:217-222): an entry priced above one slot is skipped in both arms, a hindsight selection by later
   reverse splits that VH_COMMON's one-share entry removed from VH-01 to VH-03 only. Design (PROVEN, scratch): 9
   unfiltered and 3 filtered entries skipped, mean net -6.8% and -28.4%; forcing one share breaks equal weight instead
   (unfiltered CAGR -4.08% to -6.79%; cut 55.7% to 56.0%). VH_COMMON already counts 990 signals above $10,000 in
   2019-2026, so the verdict effect is larger and of unknown sign (INFERRED). Fix: notional (fractional) sizing, or
   at least print the skipped entries per arm; a dated VH_COMMON entry either way.
3. P2 VH-04 VIX secondary (:291-299): "the same" analysis runs only at 10 bps, with no 2x judgement and no 4-week
   interval of the return difference. Holm over one secondary is the identity (`holm([0.5]) == [0.5]`, tested) and
   VH-04 has no p-values, so Holm adds nothing; the line should say so.
4. P3 VH_COMMON:29: the one-share entry's heading was edited in place ("before any verdict-period outcome" to "...
   treatment-versus-control number"); the new entry's "Previous SHA-256" covers it but no text records it. Add a line.
5. P3 VH-02 (:176-182): two decimals of a percent print "A 0.01%, A2 -0.01%, hold 0.01%" on design; print basis points.
6. P3 provenance (:67-68, :256-262): store names are hard-coded whatever `--db`/`--spy-db` say; the VIX file
   (`VIX_History_20261014T152839Z.csv`) is neither named nor hashed; a missing VIX file prints "not run" instead of
   failing closed.
7. P3 VH-04 calendar (round 1, open): SPY lacks 2026-10-12/13, so holds exiting then (2026-09-11 signals) are marked at
   the 10-09 close, never sold. Small; use SPY plus stock sessions (identical on design).
8. P3 wording: the volume caveat's "the $5M floor is roughly $10M" generalises a one-month sample that VH_COMMON limits;
   the control line's SPY return is gross. Tests: none yet for `vh02`-`vh04`, `judge`, `portfolio` or the VIX lookup.

verdict: READY WITH FIXES

## Round 3 (2026-10-14)

Reviewer: Juno, at `618cd20` (wip/S08-P02, clean tree; the fixes are `53f21b8`, a rebase of `060d8ef` with identical
runner, VH_COMMON and test content). No 2019+ VH number was computed or read: for 2019+ I queried session dates only.
Design period (2007-2018) only, into a scratch folder outside any repo.

**Round-2 items**
1. Guard: closed (PROVEN, scratch clone). It refuses an untracked file, an untracked new folder, a modified tracked
   file, an out-dir outside `docs/studies`, and a VERDICT file committed then deleted on the current branch or only on
   another branch. All three checkouts are worktrees of one repository (`git worktree list`), so `git log --all` run
   from `~/Documents/velocity` sees every branch. Today: no VERDICT file in history (0 lines) or on disk (the three
   checkouts, `~/velocity-data`, scratch). Main is clean at `50cb1c5`, which is `618cd20` plus one claim file.
2. VH-04 entries not bought, per arm: in place. The design run gives unfiltered 10, filtered 4 and VIX arm 3, and
   VH_COMMON:47 records this. The line's label is wrong for some of the entries (R3-3).
3. VIX secondary: closed (PROVEN by reading, `run_vh_studies.py`:300-310, :332-339). `filtered()` is the primary's own
   path: 10 and 20 bps, `block_ci`, `judge` and the 2x rule. It prints its own verdict (verdict period only) and the
   Holm sentence.
4. VH_COMMON heading: closed (PROVEN). I recomputed SHA-256 from git:
   - `88840fe`'s file is `fe4f4684…`, the new entry's "Previous SHA-256";
   - `5e55b00`'s file is `a8ed980e…`, the earlier entry's "Previous SHA-256". It still has the old heading
     ("before any verdict-period outcome").
   The `5e55b00`→`88840fe` diff changes only that heading among the existing lines, and `88840fe`→`53f21b8` only
   appends. The current file (`d106f30a…`) matches the hash in the design headers.
5. VH-02 per session: closed. The design run prints "A 0.6 bp, B 0.9 bp, A2 -0.9 bp, hold 1.5 bp".
6. Provenance: closed (PROVEN). The header names `broad.duckdb`, `bars.duckdb` and `VIX_History_20261014T152839Z.csv`
   with SHA-256 `75d688f9e8233d34…`, which matches my own `shasum`. With an empty VIX folder a verdict run stops
   before `build_signals` is called (scratch run; `--db` pointed at a missing file as a backstop).
7. VH-04 calendar: only partly fixed (R3-1). Interior gaps now sell: the design data has one, 2007-07-02, a broad
   session with no SPY bar. The case the item named is not fixed.
8. Wording: closed (CAVEAT :45-47; control line :116). There are 7 new tests (the commit message says 12; the file has
   11 in all), but two of the fixes are not pinned by any test (R3-4).

Reproduction: I ran the clean `618cd20` code on the design period. Its header says "commit `618cd20`" with no
"uncommitted changes", and the bodies of VH01 to VH04 are identical to the builder's dry run (`design_r2_copy`). All
four reports are computed before any file is written (:367-371). `pytest -q tests`: 906 passed (899 + 7).
`py_compile` is clean.

**Findings, ranked**
- **R3-1 P2, blocking.** VH-04 never sells the last positions in the verdict window. `run_vh_studies.py`:322 builds the
  calendar from SPY's sessions only. At the vintage, SPY's last bar is 2026-10-09, while broad has 2026-10-12 for
  5,466 stocks and 10-13 for 1,256 (PROVEN, dates only).
  - `hold()` keeps a 2026-09-11 signal: it needs 21 sessions, and its exit is the 10-12 open.
  - Positions entered on 09-14 (about a quarter of the slots) are therefore never sold. They stay marked at the 10-09
    close and pay no sell costs. A synthetic case reproduces this (PROVEN, scratch `tail_cal.py`).
  - VH_COMMON:49, written for the verdict run, says the opposite for exactly 2026-10-12.
  - The design run cannot show this: its exits run on into 2019, where SPY has bars.
  - The effect on the numbers is small (INFERRED: one overnight move and one sell cost on about 25% of equity, on the
    last day of about 7.8 years). The hashed record would still be false.
  - Fix: build the calendar as SPY's sessions plus `up["exit_session"]` within [lo, hi], or sell what is left at its
    exit open after the loop. Add a test whose calendar ends before the exit, and correct VH_COMMON with a new dated
    entry (not an in-place edit).
- **R3-2 P2, blocking.** VH-02's tail check and per-session line compare different trades in the verdict window
  (`run_vh_studies.py`:190, :195-201).
  - The control needs 21 sessions after the signal (`paths.py`:19-21). The A, B and A2 arms return None unless 41
    exist (`paths.py`:28-29, :49-50). Every series ends on 10-12/13, so the UP signals of about 2026-08-14 to 09-11
    (about 4 of about 405 weeks) have a control but no arm.
  - The primary weekly metric pairs the trades (`weekly()` drops the missing ones). The PASS condition "A's worst 5%
    no worse than the control's" does not: it compares A's percentile over the paired trades with the control's over
    all of them. The pre-registration says "the same entries are used in every arm".
  - On design only 15 of 396,952 trades are unpaired (control p5 -13.716% on all trades, -13.715% on the paired ones),
    so the design run cannot show it.
  - Fix: compute the tail and the per-session lines on the rows where the arm exists (`up[up["A_net"].notna()]`, and
    likewise per arm), and record this as a dated VH_COMMON clarification.
- **R3-3 P3.** The not-bought line (:313-317; VH_COMMON:47) calls every skip "price above one slot". The skip branch
  (:245-248) also catches an order whose fees push it over the cash left.
  - On design, my independent loop finds 10 unfiltered skips: 9 above a slot (mean -6.76%, as in round 2) and 1 fees
    over cash (2009-06-29, +14.8%).
  - It finds 4 filtered skips: 3 above a slot (-28.43%) and 1 fees over cash (2012-08-13, +1.1%).
  - Fix: label both reasons, or count them separately.
- **R3-4 P3, tests.** Two of the fixes are not pinned:
  - test :84 passes when `<=` is changed back to `==` (I ran the mutant), because the final equity is above 100,000
    either way (a mark at 51 against a sale at 52);
  - no test covers the git-history refusal (the mutant `if done:` passes 11 of 11);
  - none covers the no-VIX stop or `provenance`.
  Fix: assert the exact sold value (or test R3-1's case), and add a history test like my scratch `guard_check.py`.
- **R3-5 P3.** The guard ignores git's return code (:79, :82), so a ROOT that is not a repository passes as clean
  (scratch case). For the real run this has no effect (INFERRED: it runs inside a repository). Use `check=True`.
  - A verdict file left uncommitted in a sibling worktree is invisible to main's guard. None exists today.
- **R3-6 P3.** The write loop checks each file just before writing it (:373-378). The guard already rules out an
  existing verdict file, so only an I/O error could leave a partial set. Check all four paths before the first write.
  The VIX file is also chosen twice (:353, :281). It is the same rule, so the same file, but `vix_file` could be passed
  in.

verdict: NO-GO (blocking: R3-1 VH-04's last positions are never sold, and VH_COMMON says otherwise; R3-2 VH-02's tail
check compares different trades). Both are small fixes that need no 2019+ look. A round-4 check of that diff alone is
enough; R3-3 to R3-6 can be fixed in the same diff.

## Round 4 (2026-10-14)

Reviewer: Juno, at `59af88c` (wip/S08-P02, clean tree; `581e189` merged with main, and no runner, test, VH_COMMON or
pre-registration change after `581e189`). Scope: the `632f1dd`→`581e189` diff only. No 2019+ VH number was computed or
read: for 2019+ I queried session dates only. Design period (2007-2018) only, into a scratch folder outside any repo.

**Round-3 items**
1. **R3-1 VH-04's last positions: closed** (PROVEN, design data and a synthetic case).
   - `vh04_calendar` (`run_vh_studies.py`:336-341) is SPY's sessions in [first signal, last exit], plus every exit
     session and every entry session. `vh04` uses it (:345; PROVEN by reading). Every exit is a calendar day, so by the
     last day (the latest exit) every position is sold at its exit open.
   - Dates only, at the vintage: the broad sessions with no SPY bar are 2007-07-02 (before the design's first signal,
     2007-10-19) and 2026-10-12/13 (the verdict tail). There is no interior gap in 2019+, so every signal session has
     its SPY filter value.
   - On design the new calendar equals the old one (2,840 days, none added). My independent portfolio loop on an
     independently built calendar leaves 0 positions open at the end in all three arms. It gives the report's numbers:
     unfiltered -4.08% / -59.84%, filtered 3.40% / -26.52%, VIX < 25 1.47% / -32.98%.
   - VH_COMMON's new entry corrects :49 by appending, not editing in place. Its "Previous SHA-256" `d106f30a…` is
     `632f1dd`'s file (recomputed). That diff removes no line. The current file, `ad877f1b…`, is the hash in the design
     headers.
2. **R3-2 VH-02's tail: closed** (PROVEN, design rows).
   - `tail_ok` and the printed line use `paired = up[up["A_net"].notna()]` (:197-198, :207-208).
   - On raw design rows, A, B and A2 are missing on the same 15 rows, with `_days` and `_net_2x` aligned. Paired: 396,937
     entries; A p5 -11.442%, control p5 -13.715%, as printed.
   - Per session: A 0.56, B 0.89, A2 -0.87, hold 1.46 bp, as printed.
3. **R3-3 skip reasons: closed**, with one narrow label (R4-2). My independent loop, with three reasons, matches the
   builder's counts:
   - unfiltered: 9 above a slot (-6.76%), 1 fees over cash (+14.77%);
   - filtered: 3 above a slot (-28.43%), 1 fees over cash (+1.15%);
   - VIX: 2 above a slot (+0.25%), 1 fees over cash (-2.24%);
   - the third reason, cash below one share's price, has 0 cases in every arm.
4. **R3-4 tests: the two named mutants now fail** (PROVEN, a git-archive copy of HEAD, `test_vh_runner.py`).
   - `<=` back to `==` in `portfolio`: 1 failed.
   - The `if done:`-only guard: 1 failed.
   - Also killed: the SPY-only calendar, a calendar without entry sessions, git without `check=True`, no VIX stop, the
     printed hold tail over all rows, and swapped skip labels.
   - The no-VIX stop and `provenance` now have tests.
5. **R3-5 git return code: closed** (PROVEN). `git()` uses `check=True`, and a folder that is not a repository stops the
   run (test). Today, `git log --all` finds no VERDICT file in history (0 lines), and the three checkouts and
   `~/velocity-data` hold none on disk.
6. **R3-6 writes: closed** (PROVEN by reading, :396-403). All four paths are checked before the first write. The VIX
   file is chosen once (:376) and passed to `vix_closes` and `provenance`.

Reproduction: the earlier attempt at this check ran `59af88c`'s clean code on the design period. Its four bodies equal
the builder's `design_r3` run (`581e189`). Only the run line differs (time and commit). Against round 2's run, only
VH-02's tail and per-session lines and VH-04's not-bought lines differ. `pytest -q tests`: 912 passed (906 + 6).
`py_compile` is clean.

**Findings, ranked**
- **R4-1 P3, tests.** Five mutants still pass all 17 runner tests:
  - `tail_ok` back to all rows, while the printed line stays paired;
  - `vh04` back to its inline SPY calendar (it bypasses `vh04_calendar`);
  - every skip labelled "price";
  - the old write loop (each file checked just before it is written);
  - the hold per-session figure over all rows.
  Each is correct by reading (:198, :345, :257, :397, :211), so this does not block the one run. Follow-up tests:
  - a VH-02 case whose verdict flips when the tail is unpaired;
  - a `vh04` call with SPY ending before an exit;
  - a portfolio case where fees push the order over the cash left;
  - a `main` case where the second report's name already exists.
- **R4-2 P3.** `portfolio` labels every `qty == 0` skip "price" (:257). That includes an entry whose price fits one slot
  but is above the cash left. It happens after a losing sale, when the cash is below one share's price. Design has 0
  such cases. In 2019+ it is possible only for stocks priced in the thousands. It would move an entry between the two
  descriptive counts; the bars and the verdict lines do not read them. Fix when convenient: label it "price above one
  slot or the cash left", or add a third reason (record the label change in VH_COMMON).

Nothing in the diff makes the one verdict run wrong. A run from this tree needs:
- a clean tree;
- `~/velocity-data/vix/` as now (the file with SHA-256 `75d688f9e8233d34…`);
- no VERDICT file in any checkout, including a sibling worktree's uncommitted files, which the guard cannot see.

verdict: GO
