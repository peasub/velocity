# worker_block_grade.py (V1 `sidecar/trade_quality/worker_block_grade.py`, commit a454538f) - REFERENCE ONLY

Verbatim copy (296 lines). Imports V1 `audit_discipline` and `preship_replay`.

**What it is.** Grades the rules that REFUSED trades (S171): every directional "no intent" beat
is priced through the live exit contract, against its opposite-side mirror and the unconditional
same-side baseline. Two lenses: RULE (every beat where the rule appears) and SOLE (the rule was
the only objection - the ablation unit). Pre-registered bar (registered before the first read):
`REFUSALS_COST_MONEY` needs n >= 30 independent episodes, mean net > 0 in both chronological
halves, beating the mirror and the baseline; `REFUSALS_EARN` needs n >= 30 with mean net <= 0
in both halves and no better than the same-side baseline; else INCONCLUSIVE / ACCRUING. Every retrospective verdict is labelled exploratory.

**Pattern worth reusing.** "Non-actions are decisions": grade what a filter refuses, with a
mirror, a baseline, an independence unit (one episode per side per 15 min in V1 - use one per
symbol per day for daily swing) and both halves. V1 finding: refusals earned (they refused
worse-than-average trades), which is how a gate earns its place.

**V1-specific - do not copy.** V1 worker names (MOMO/TPB/DIP/VBRK), reason-string parsing,
15-minute buckets.
