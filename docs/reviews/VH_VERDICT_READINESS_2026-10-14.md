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
