# Review: S11-P07 round 6 wording fixes (docs-only check, not a round 7)

- **Reviewer:** Juno (velocity-reviewer), 2026-11-09. I did not write the change. No IBKR, no orders, no Trello, no secrets, no V1.
- **Under review:** the fixes to R6-1, R6-2 and R6-3 (`docs/reviews/S11-P07_REVIEW_ROUND6_2026-11-09.md`) in `docs/ARCHITECTURE.md:73`, `velocity/ledger/log.py:47-49` (module docstring) and the S13 GATING entry in `planning/backlog.json:8047`. They were committed as `3495036` (wip) while I checked; for these three files the working tree equals that commit. I diffed against `e8eb4d5`.
- **Not run:** the full suite (it runs elsewhere, as asked).
- **Repo changes:** this file only.

## Verdict: PASS WITH FIXES

- R6-1, R6-2 and R6-3's anchors are fixed as I asked, and they are true against ADR-017 rule 5 and ARCHITECTURE §4 and §5.2. No code behaviour changed.
- **Two one-line fixes remain.** Neither needs another check by me:
  - a wrong section number that came from my own R6-1 text;
  - the handoff half of R6-3.

## Each finding

- **R6-1 (P2): closed at all three places.**
  - **Wording:** `ARCHITECTURE.md:73` matches my fix text; the only change is one added comma. `log.py:47-49` and the backlog entry are faithful short forms. Both scope the shares-held rule to an amend, a re-place and a first stop sent on its own, and size the bracket child to its entry's quantity.
  - **True (PROVEN, read):**
    - ADR-017 rule 5, `DECISIONS.md:487`: a bracket with a GTC STP child, "so protection exists from the first fill";
    - `ARCHITECTURE.md:172`: the child is "for exactly the entry's quantity" and works "for the shares filled so far";
    - `:331`: Invariant S during `ENTRY_PENDING`, V13-05 UNVERIFIED and labelled so;
    - `:372`, the §5.2 table: on the first fill, "amend the stop to `held`".
  - The R3-1 reasoning is unchanged.
  - **Fix (P3, my error):** "§2.1 Brackets" points to the wrong section. §2.1 is *Modes* (`:40-58`) and has no bracket text. The Brackets bullet is in §4 (Built, `Executor`, `:172`). Change it to "§4 Brackets" at `:73`. The log.py docstring and the backlog entry carry no section number.
- **R6-2 (P3): closed.** `:73` now reads "After a veto, the ledger checks that the decision has an entry intent (without a veto it does not)", word for word as I asked. It agrees with `:67` and the log.py docstring.
  - **Note, no fix needed:** the sentence's "caps a stop only by its approved leg" also holds without a veto. It is not false, and the examples that follow show it. The wording is mine.
- **R6-3 (P3): the anchors are closed; the handoff is still open.**
  - **Anchors, closed (PROVEN, read):** the line numbers are replaced by named anchors, and both exist:
    - `_check_stop` is at `log.py:745`, and its "not in a final state" refusal at `:790`;
    - the §5.3 `MISSING_AT_BROKER` row is at `ARCHITECTURE.md:401`.
  - **Carried R4-1, also closed:** the entry now says "fix before S13 writes any intent, PAPER included", which is round 5's wording. A grep finds 0 matches left for "fix before any live stop", "log.py:782" or "ARCHITECTURE.md:399".
  - **Handoff, still open:** `SESSION_HANDOFF.md:22` still says Kai "closed … R3-3", and both `:22` and `:24` are marked "latest". **Fix** at this session's handoff update (Piper): say "R3-3's ADR half"; task 1's title is still open; keep one "latest".

## No code behaviour changed (PROVEN, run)

- The `log.py` change is in the module docstring only. Its AST equals `e8eb4d5`'s once docstrings are blanked.
- `py_compile` is clean.
- `backlog.json` parses, and `trello_sync.py --check` gives "backlog OK".

## Still open, carried (not part of this check)

- R3-3, task 1's title (`backlog.json:7036`, "refuses to open"; Atlas).
- R3-4 (theoretical; fails closed).
- Task 10, the iMac `F_FULLFSYNC` run.
- R2-4 (`velocity/research/jsonl.py`).

## Evidence labels

- **PROVEN:** every line, command and grep named above, read or run by me at `3495036`.
- **INFERRED:** "a crash between the entry and its child" as a case for a first stop sent on its own. It is my wording. It is consistent with §5.4's crash rows and the bullet's own "an entry fill may not be recorded yet after a crash", but §5.4 has no row for it. No fix needed.
