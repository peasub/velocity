"""Kakushadze-Yu signal-combination diagnostic with fixed controls (offline research only).

STATUS: PROVEN in V1 -> PORTED+TESTED (research diagnostic; never a trading input)

PROVENANCE
    V1 path:   research/signal_combination.py
    V1 commit: a454538f
    V1 tests:  tests/test_signal_combination_research.py (4 tests, all passed on
               unchanged code before extraction)
    Reference: Z. Kakushadze & W. Yu (2017), "How to combine a billion alphas",
               Journal of Asset Management 18(1).

WHAT IT DOES
    ``diagnose(panel, as_of=...)`` takes an aligned panel of per-signal outcomes
    (one row per non-overlapping outcome interval, one return per signal) and returns:

    * ``literal``: the paper's procedure - demean, normalise by sigma, cross-sectionally
      demean, keep T-1 factor columns, regress the normalised expected returns on them
      with no intercept, weight the residuals by 1/sigma, normalise to unit gross.
      When the residual has <= 1 degree of freedom (few signals, many periods) the
      residual is constant and the status reads ``SATURATED_NO_SELECTIVE_ALPHA``.
    * ``regularized``: a pre-registered control - 50% diagonal shrinkage of the sample
      covariance, solved against the window mean, gross-normalised and capped at 50%
      absolute weight (the remainder stays in cash).
    * ``controls``: equal weight and inverse-volatility weights.

    Rows known after ``as_of`` (``end > as_of`` or ``known_at > as_of``) are dropped
    BEFORE anything is fitted, so a future outcome cannot change the result.
    A missing, NaN, infinite or boolean outcome rejects the whole panel: absence is
    never treated as a zero return. Overlapping or duplicate intervals are rejected.

CHANGES MADE IN EXTRACTION
    * A missing clock field or a non-mapping row now raises ``ValueError('invalid_row')``
      instead of a bare ``KeyError`` / ``TypeError``; boolean clock values are rejected.
    * Type hints and docstrings. Numerical behaviour unchanged.

KNOWN LIMITATIONS
    * Float linear algebra (numpy); this is a statistical diagnostic, not money math.
    * Fixed 50% shrinkage is a control, not an optimal (Ledoit-Wolf) estimate.
    * The verdict is always a HOLD_*; ``promotion_authority`` is always ``NONE``.
      A combination must still pass a policy replay with controls before any use.

Requires numpy (install the ``stats`` extra).
"""
from __future__ import annotations

import hashlib
import json
from typing import Any, Dict, List, Mapping, Tuple

__all__ = ["diagnose", "PANEL_SCHEMA"]

PANEL_SCHEMA = "aligned.strategy_returns.v1"


def _clock(row: Any) -> Tuple[float, float, float]:
    if not isinstance(row, Mapping):
        raise ValueError("invalid_row")
    try:
        raw = [row[k] for k in ("start", "end", "known_at")]
    except KeyError as exc:
        raise ValueError("invalid_row") from exc
    if any(isinstance(v, bool) for v in raw):
        raise ValueError("invalid_outcome_clock")
    try:
        start, end, known = (float(v) for v in raw)
    except (TypeError, ValueError) as exc:
        raise ValueError("invalid_outcome_clock") from exc
    return start, end, known


def diagnose(panel: Mapping[str, Any], *, as_of: float, expected_window: int = 20) -> Dict[str, Any]:
    """Compare the literal Kakushadze-Yu projection with a fixed diagonal-shrinkage control.

    ``panel`` = ``{"schema": "aligned.strategy_returns.v1", "signal_ids": [...],
    "rows": [{"start", "end", "known_at", "returns_bps": [...]}, ...]}``.
    """
    import numpy as np

    if not np.isfinite(as_of):
        raise ValueError("invalid_as_of")
    ids = panel.get("signal_ids")
    if (not isinstance(ids, list) or len(ids) < 2 or len(ids) > 64
            or any(not isinstance(x, str) or not x for x in ids) or len(set(ids)) != len(ids)):
        raise ValueError("invalid_signal_ids")
    if panel.get("schema") != PANEL_SCHEMA:
        raise ValueError("unproven_panel_contract")
    rows = panel.get("rows")
    if not isinstance(rows, list) or len(rows) > 10000:
        raise ValueError("invalid_rows")
    eligible: List[Tuple[float, float, float, Any]] = []
    for row in rows:
        start, end, known = _clock(row)
        if not all(np.isfinite(v) for v in (start, end, known)) or not 0 <= start < end <= known:
            raise ValueError("invalid_outcome_clock")
        if end > as_of or known > as_of:
            continue
        values = row.get("returns_bps")
        if (not isinstance(values, list) or len(values) != len(ids)
                or any(v is None or isinstance(v, bool) for v in values)):
            raise ValueError("missing_strategy_outcome")
        numbers = np.asarray(values, dtype=float)
        if not np.isfinite(numbers).all():
            raise ValueError("nonfinite_strategy_outcome")
        eligible.append((start, end, known, numbers))
    eligible.sort(key=lambda r: r[0])
    if any(a[1] > b[0] for a, b in zip(eligible, eligible[1:])):
        raise ValueError("overlapping_or_duplicate_outcomes")
    if len(eligible) < 30:
        return dict(verdict="HOLD_INSUFFICIENT_ALIGNED_DATA", n=len(eligible), promotion_authority="NONE")
    if type(expected_window) is not int or not 2 <= expected_window <= len(eligible):
        raise ValueError("invalid_expectation_window")
    returns = np.vstack([r[3] for r in eligible])  # T by N
    demeaned = returns - returns.mean(axis=0)
    sigma = np.sqrt(np.mean(demeaned ** 2, axis=0))
    if np.any(sigma <= 1e-10):
        return dict(verdict="HOLD_ZERO_VARIANCE_SIGNAL", n=len(eligible), promotion_authority="NONE")
    y = (demeaned / sigma).T
    factors = y[:, :-1] - y[:, :-1].mean(axis=0)  # the paper's T-1 columns
    expected = returns[-expected_window:].mean(axis=0) / sigma
    beta, _, rank, _ = np.linalg.lstsq(factors, expected, rcond=1e-10)
    residual = expected - factors @ beta  # no intercept, as in the source paper
    residual_dof = len(ids) - int(rank)

    def normalize(values: Any) -> Any:
        gross = float(np.abs(values).sum())
        return values / gross if gross > 1e-10 else np.zeros(len(ids))

    literal = normalize(residual / sigma)
    sample = demeaned.T @ demeaned / len(eligible)
    # Fixed 50% diagonal shrinkage: a pre-registered diagnostic, NOT the
    # data-estimated Ledoit-Wolf estimator or a claim of optimal parameters.
    covariance = .5 * sample + .5 * np.diag(np.diag(sample))
    regularized = normalize(np.linalg.solve(covariance, returns[-expected_window:].mean(axis=0)))
    # Bound absolute contribution at 50%, leaving cash instead of renormalizing
    # away the cap. Negative weights are diagnostic inversion, never live permission.
    regularized *= min(1., .5 / max(float(np.abs(regularized).max()), 1e-10))
    canonical = dict(signal_ids=ids, rows=[(a, b, c, v.tolist()) for a, b, c, v in eligible])
    return dict(
        verdict="HOLD_REQUIRES_POLICY_REPLAY", promotion_authority="NONE",
        n=len(eligible), signals=len(ids), expectation_window=expected_window,
        input_sha256=hashlib.sha256(json.dumps(canonical, sort_keys=True).encode()).hexdigest(),
        literal=dict(rank=int(rank), residual_dof=residual_dof,
                     status="SATURATED_NO_SELECTIVE_ALPHA" if residual_dof <= 1 else "DIAGNOSTIC_ONLY",
                     weights=dict(zip(ids, literal.tolist())), residual=residual.tolist()),
        regularized=dict(shrinkage=.5, max_absolute_weight=.5,
                         weights=dict(zip(ids, regularized.tolist()))),
        controls=dict(equal=dict(zip(ids, [1 / len(ids)] * len(ids))),
                      inverse_vol=dict(zip(ids, normalize(1 / sigma).tolist()))),
    )
