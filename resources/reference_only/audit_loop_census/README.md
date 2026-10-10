# audit_loop_census.py (V1 `scripts/audit_loop_census.py`, commit a454538f) - REFERENCE ONLY

Verbatim copy (176 lines, stdlib only). Expects V1's archived Audit+ run JSON.

**What it is.** The audit loop measuring itself (S183): over archived runs it flags each step as
`STRUCTURAL_RED` (an automated step that never passes - a plumbing defect), `FROZEN` (passes but
re-renders the same evidence), `FLAKY`, `RECOVERED`, `AWAITING_REVIEW`, and checks that every
lesson in `LOOP_LESSONS.json` is enforced by an automated check visible in the latest run.
Thresholds are fixed in the file before any run is read.

**Pattern worth reusing.** Only if Velocity grows a scheduled audit: measure the review process
itself (process quality, never P&L), and turn every escaped defect into a lesson with an
enforced check.

**V1-specific - do not copy.** The 19-step Audit+ contract and 17-section doctrine (archived by
the V1 research pack as cost > value).
