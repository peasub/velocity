# The "Unified Framework for Alpha Extraction and Signal Combination" (the image): assessment for Velocity

**Prepared:** 2026-10-04, by Claude (Opus 5.5).
**For:** the Velocity Sprint 8/10 sessions (baselines and model research) and the operator.
**Input:** the image the operator supplied, which is also saved as `../../instructions/hedge.JPG`.
**Verdict:** a legitimate method, but **not a source of edge**, and **mathematically degenerate in Velocity's likely setting** (few signals, long history). Use it as a Sprint-10 **challenger** against simpler weightings, not as an architecture.

---

## 1. What it is

**INFERRED, high confidence:** the twelve equations reproduce the procedure in Kakushadze & Yu, *How to Combine a Billion Alphas* (2016–17; [arXiv 1603.05937](https://arxiv.org/abs/1603.05937)). V1 reached the same identification in S155 (vault `Research/s155-debt-cleanup-signal-combination.md`).

The setting is **N alphas** (signals or strategies) with **M periods** of each alpha's *realized return*, R(i,s). It combines them into one weighted book:

| Eq. | Step | Meaning |
|---|---|---|
| 1–2 | demean each alpha's returns over time; σᵢ = its volatility | per-alpha risk scale |
| 3 | Y = X/σ | each alpha's return path at unit volatility |
| 4 | keep M−1 columns | after demeaning, the M columns sum to zero, so one is redundant |
| 5–6 | Λ(i,s) = Y minus the cross-alpha mean at each s | the "factors": common co-movement across alphas, period by period |
| 7–8 | E(i) = mean return over the last d periods; E_norm = E/σ | each alpha's recent Sharpe-like score |
| 9 | regress E_norm on Λ across alphas, **no intercept**; keep the residual ε | the part of each alpha's performance *not* explained by shared co-movement |
| 10–11 | w = η·ε/σ, scaled so Σ\|w\| = 1 | weight = idiosyncratic performance per unit risk |
| 12 | combined signal = Σ wᵢ·Sᵢ | apply the weights to each alpha's current signal |

The idea is sound. When there are far more alphas than history (N ≫ M), the sample covariance matrix cannot be inverted. This regression acts as a factor model that removes the shared co-movement, so money goes to alphas that performed well for **their own** reasons.

## 2. Where it breaks (PROVEN by direct computation)

`evidence/alpha_combination_check.py` implements equations 1–11 exactly as written and runs them on random alpha panels:

```
N=    5 M= 250 rank(Lambda)=   4 residual_dof=    1 residual_constant=True weights==sign*invvol=True
N=   20 M= 250 rank(Lambda)=  19 residual_dof=    1 residual_constant=True weights==sign*invvol=True
N=   30 M=  40 rank(Lambda)=  29 residual_dof=    1 residual_constant=True weights==sign*invvol=True
N=  500 M=  60 rank(Lambda)=  59 residual_dof=  441 residual_constant=False weights==sign*invvol=False
N= 5000 M=  60 rank(Lambda)=  59 residual_dof= 4941 residual_constant=False weights==sign*invvol=False
```

**Why.** Each Λ column is demeaned across alphas, so every column lives in the (N−1)-dimensional space orthogonal to "all ones". When M−1 ≥ N−1, the columns span that whole space. The no-intercept regression then removes everything except E_norm's cross-alpha mean. The residual is the **same constant for every alpha**.

**Consequence.** Every weight becomes (sign of the average alpha's recent score) × (1/σᵢ):
- All selection information disappears. It is plain inverse-volatility weighting.
- If the average recent score is negative, the method shorts **every** alpha at once.
- Adding an intercept instead removes the residual entirely.

This agrees with V1's own diagnostic (S155, and RNA M12 closed negative in S175): "the literal projection is saturated (residual degrees of freedom 1), and both methods only invert losing policies."

**In Velocity terms:** a handful of signals (SI2601 rank, momentum, trend filter, pullback, volatility) with a year or more of daily history means N ≪ M. **The literal method reduces to inverse volatility.**

## 3. Other cautions

1. **Combination is not alpha.** Combining zero-edge signals gives zero edge. V1's evidence is that no individual input cleared costs (S171, S183), so there was nothing to combine. Each component must first show positive *net* expectancy against a control.
2. **It needs per-alpha return streams.** You need R(i,s), the realized (or properly paper-traded) return of *each* signal, aligned in time, with known-at timestamps. V1 never had these and refused to fabricate them from a few trades. Velocity's candidate scoreboard (pricing every signal's would-be trades every day) is what makes this possible.
3. **Look-ahead.** σᵢ, E(i) and Λ must use only data available at each rebalance date. Use rolling or expanding windows with purge and embargo, as V1's walk-forward gate did.
4. **Costs and turnover are absent from the formula.** Weights that flip with d-period noise generate turnover. Evaluate net of commissions and spread, and consider smoothing or turnover penalties.
5. **The window d is a free parameter.** Choosing d on the same data inflates results; pre-register it.
6. **Many alphas (N ≫ M) is exactly where multiple-testing risk peaks.** Hundreds of parameter variants of the same idea are not independent alphas. Count the real hypothesis family and correct for it (Holm/Bonferroni, or a holdout).
7. **Notation:** the image's E(i) sums s = M−d+1…M (the newest d periods if s = M is newest), while truncation keeps s = 1…M−1. Dropping any one column is valid. Keep one explicit time convention in code.

## 4. How Velocity should use it (PROPOSED)

| Sprint | Use |
|---|---|
| S8 baselines | weight candidates **equally**; then by **inverse volatility**. These are the controls every combination must beat |
| S10 model research | challengers: (a) shrinkage mean-variance (Ledoit–Wolf), (b) Kakushadze–Yu, **only** in a setting with N ≫ M (for example, many distinct signals over a short rolling window), each with the rank diagnostic printed |
| Promotion | walk-forward, net of costs, both chronological halves, against both controls, cluster-true n; otherwise remain a challenger |

**Ready-made code:** V1's `research/signal_combination.py` (93 lines, offline only):
- requires an aligned panel with known-at times;
- excludes future rows;
- rejects missing values rather than treating them as zero;
- reports the literal projection's rank and residual degrees of freedom, alongside fixed 50% diagonal shrinkage, equal-weight and inverse-volatility controls;
- caps each weight at 50%.

Port it with its tests, not the V1 wiring.

## 5. One-line answer for the operator

The formula is a real hedge-fund method for blending **thousands** of signals. With the few signals Velocity will start with, it collapses to "weight by inverse volatility". Its value comes only after Velocity has many signals that each show an edge on their own, so it belongs in Sprint 10 as a challenger, not in the core.
