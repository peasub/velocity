---
name: velocity-study
description: Run a Velocity edge study the pre-registered way (S08). Use for any question like "does rule X help", "test this idea", "run VH-0n", or before changing any setting with evidence. Covers pre-registration with a hash, the design/verdict split, the controls, costs, clustering, verdicts and reporting.
---

# Velocity study (owner: 📊 Quinn)

The rules are in `docs/studies/PROTOCOL.md` and `docs/studies/VH_COMMON.md`, and they win over this summary.

1. **Pre-register before any outcome.**
   - Write `docs/studies/<ID>_PREREG.md`: hypothesis, universe, periods, unit, control, primary metric, PASS and KILL bars, trial budget.
   - Commit it, then record `shasum -a 256 docs/studies/<ID>_PREREG.md` in the package's backlog note, signed `"by": "quinn"`.
   - Later edits go under "Changes", dated, and only before any outcome.
2. **Data and tools:**
   - bars from `velocity/studies/panel.py` (vectorised) or `velocity/engine` (exact Decimal);
   - signals from `velocity/studies/vh.py`;
   - paths from `velocity/studies/paths.py`;
   - costs in `velocity/engine/costs.py`.
3. **The control is always "buy at the next open, hold to horizon"**, on the same signals, net of IBKR Fixed costs and slippage.
4. **Design versus verdict:**
   - `--period design` (2007–2018) only checks the code;
   - the verdict comes once, from `--period verdict` (2019 onwards): `scripts/run_vh_studies.py`.
5. **Statistics:** one value per independent week (`velocity/studies/stats.py`), a 95% bootstrap interval, Holm for the secondary analyses, and a 2× slippage check. The verdict rule is `stats.verdict`.
6. **Report:**
   - every run, failures included, with PROVEN/INFERRED labels and the survivorship and price-only caveats;
   - the verdict word (PASS / FAIL / INCONCLUSIVE) on the package's card, in one plain sentence for the operator.
7. **Never:**
   - retune a failed rule and run it again outside the trial budget;
   - quote in-sample numbers as evidence;
   - claim profit or readiness.
