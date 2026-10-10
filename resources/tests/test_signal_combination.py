"""Tests for velocity_resources.stats.signal_combination.

Ported from V1 tests/test_signal_combination_research.py (commit a454538f, 4 tests),
plus an independent re-implementation of the Kakushadze-Yu steps and edge cases.
"""
from __future__ import annotations

import copy

import pytest

np = pytest.importorskip("numpy")

from velocity_resources.stats.signal_combination import PANEL_SCHEMA, diagnose  # noqa: E402


def panel(n_rows: int = 80, n_signals: int = 4, seed: int = 155, shift=None):
    rng = np.random.default_rng(seed)
    shift = shift if shift is not None else [.2, -.2, .4, .1][:n_signals]
    values = rng.normal(size=(n_rows, n_signals)) + shift
    ids = [f"S{i}" for i in range(n_signals)] if n_signals != 4 else ["A", "B", "C", "D"]
    return dict(schema=PANEL_SCHEMA, signal_ids=ids, rows=[
        dict(start=i * 60, end=(i + 1) * 60, known_at=(i + 1) * 60 + 1, returns_bps=list(row))
        for i, row in enumerate(values)])


# ---------------------------------------------------------------- V1 ports


def test_v1_small_universe_projection_is_saturated_not_selective():
    result = diagnose(panel(), as_of=10000)
    assert result["literal"]["rank"] == 3
    assert result["literal"]["residual_dof"] == 1
    residual = result["literal"]["residual"]
    assert np.allclose(residual, residual[0])
    assert result["promotion_authority"] == "NONE"
    weights = result["regularized"]["weights"].values()
    assert max(abs(x) for x in weights) <= .5 + 1e-12
    assert sum(abs(x) for x in weights) <= 1 + 1e-12


def test_v1_future_outcome_cannot_change_fit():
    p = panel()
    before = diagnose(p, as_of=2401)
    for r in p["rows"][40:]:
        r["returns_bps"] = [99999] * 4
    assert before == diagnose(p, as_of=2401)
    p["rows"][30]["known_at"] = 5000
    assert diagnose(p, as_of=2401)["n"] == 39


def test_v1_absence_is_not_zero_and_overlap_is_not_independent():
    for value in (None, float("nan"), True):
        p = panel()
        p["rows"][4]["returns_bps"][0] = value
        with pytest.raises(ValueError):
            diagnose(p, as_of=10000)
    p = panel()
    p["rows"].append(copy.deepcopy(p["rows"][0]))
    with pytest.raises(ValueError):
        diagnose(p, as_of=10000)
    p = panel()
    p["rows"] = p["rows"][:20]
    assert diagnose(p, as_of=10000)["verdict"] == "HOLD_INSUFFICIENT_ALIGNED_DATA"


def test_v1_identical_or_constant_signals_do_not_crash():
    p = panel()
    for row in p["rows"]:
        row["returns_bps"] = [row["returns_bps"][0]] * 4
    assert diagnose(p, as_of=10000)["promotion_authority"] == "NONE"
    for row in p["rows"]:
        row["returns_bps"][0] = 1
    assert diagnose(p, as_of=10000)["verdict"] == "HOLD_ZERO_VARIANCE_SIGNAL"


# ---------------------------------------------------------------- independent check


def _independent_ky_weights(returns: "np.ndarray", window: int) -> "np.ndarray":
    """Kakushadze & Yu (2017) steps, written independently with a pseudo-inverse."""
    x = returns - returns.mean(axis=0)                 # demean each signal over time
    sigma = np.sqrt((x ** 2).mean(axis=0))
    y = x / sigma                                       # T x N, normalised
    lam = (y - y.mean(axis=1, keepdims=True)).T         # N x T, cross-sectionally demeaned
    lam = lam[:, :-1]                                   # keep T-1 columns
    e = returns[-window:].mean(axis=0) / sigma          # normalised expected returns
    resid = e - lam @ (np.linalg.pinv(lam) @ e)         # regression residual, no intercept
    w = resid / sigma
    return w / np.abs(w).sum()


def test_literal_weights_match_independent_implementation_when_not_saturated():
    # 40 signals, 30 periods: rank <= 29, residual dof = 11 -> a real selective residual.
    rng = np.random.default_rng(7)
    shift = list(rng.normal(scale=0.3, size=40))
    p = panel(n_rows=30, n_signals=40, seed=11, shift=shift)
    out = diagnose(p, as_of=1e9, expected_window=10)
    assert out["literal"]["status"] == "DIAGNOSTIC_ONLY"
    assert out["literal"]["residual_dof"] == 40 - out["literal"]["rank"] > 1
    returns = np.vstack([r["returns_bps"] for r in p["rows"]])
    expected = _independent_ky_weights(returns, 10)
    got = np.array([out["literal"]["weights"][k] for k in p["signal_ids"]])
    assert np.allclose(got, expected, atol=1e-9)
    assert np.abs(got).sum() == pytest.approx(1.0)


def test_controls_known_answers():
    out = diagnose(panel(), as_of=10000)
    assert out["controls"]["equal"] == {k: 0.25 for k in "ABCD"}
    inv = out["controls"]["inverse_vol"]
    returns = np.vstack([r["returns_bps"] for r in panel()["rows"]])
    sigma = np.sqrt(((returns - returns.mean(axis=0)) ** 2).mean(axis=0))
    expected = (1 / sigma) / (1 / sigma).sum()
    assert np.allclose([inv[k] for k in "ABCD"], expected)
    assert sum(inv.values()) == pytest.approx(1.0)


def test_permuting_signals_permutes_weights():
    p = panel()
    out = diagnose(p, as_of=10000)
    order = [2, 0, 3, 1]
    q = copy.deepcopy(p)
    q["signal_ids"] = [p["signal_ids"][i] for i in order]
    for row in q["rows"]:
        row["returns_bps"] = [row["returns_bps"][i] for i in order]
    out_q = diagnose(q, as_of=10000)
    for key in ("A", "B", "C", "D"):
        assert out_q["regularized"]["weights"][key] == pytest.approx(out["regularized"]["weights"][key])
        assert out_q["literal"]["weights"][key] == pytest.approx(out["literal"]["weights"][key], abs=1e-9)


def test_input_hash_tracks_eligible_rows_only():
    p = panel()
    h = diagnose(p, as_of=10000)["input_sha256"]
    q = copy.deepcopy(p)
    q["rows"][3]["returns_bps"][1] += 1.0
    assert diagnose(q, as_of=10000)["input_sha256"] != h
    assert diagnose(copy.deepcopy(p), as_of=10000)["input_sha256"] == h


# ---------------------------------------------------------------- contract edges


@pytest.mark.parametrize(
    "mutate",
    [
        lambda p: p["rows"][2].pop("known_at"),          # V1: bare KeyError
        lambda p: p["rows"].__setitem__(2, ["not", "a", "row"]),
        lambda p: p["rows"][2].__setitem__("start", True),
        lambda p: p["rows"][2].__setitem__("end", "soon"),
    ],
)
def test_malformed_rows_raise_value_error(mutate):
    p = panel()
    mutate(p)
    with pytest.raises(ValueError):
        diagnose(p, as_of=10000)


@pytest.mark.parametrize(
    "mutate, code",
    [
        (lambda p: p.__setitem__("schema", "other"), "unproven_panel_contract"),
        (lambda p: p.__setitem__("signal_ids", ["A"]), "invalid_signal_ids"),
        (lambda p: p.__setitem__("signal_ids", ["A", "A", "C", "D"]), "invalid_signal_ids"),
        (lambda p: p["rows"][5].__setitem__("end", p["rows"][5]["start"]), "invalid_outcome_clock"),
        (lambda p: p["rows"][5].__setitem__("known_at", 1.0), "invalid_outcome_clock"),
        (lambda p: p["rows"][5]["returns_bps"].append(1.0), "missing_strategy_outcome"),
    ],
)
def test_contract_violations_name_their_reason(mutate, code):
    p = panel()
    mutate(p)
    with pytest.raises(ValueError, match=code):
        diagnose(p, as_of=10000)


def test_invalid_as_of_and_window():
    with pytest.raises(ValueError, match="invalid_as_of"):
        diagnose(panel(), as_of=float("nan"))
    with pytest.raises(ValueError, match="invalid_expectation_window"):
        diagnose(panel(), as_of=10000, expected_window=1)
    with pytest.raises(ValueError, match="invalid_expectation_window"):
        diagnose(panel(), as_of=10000, expected_window=True)  # type: ignore[arg-type]
