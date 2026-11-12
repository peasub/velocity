"""S08-P07: overfitting checks over the VH verdict reports, and the D18 cost arithmetic. Reads no market data.

    .venv/bin/python scripts/run_overfit_checks.py            # prints the report's tables (Markdown)

Inputs are the numbers printed in the verdict reports of 2026-10-14, transcribed into ``TRIALS`` with the file and
line each comes from; ``tests/velocity/test_overfit_checks.py`` checks every transcription against its line. The
weekly series behind those numbers were never saved (the runners write summaries only), so PBO cannot be computed
here: it needs one row per week for every variant (``velocity.studies.overfit.pbo_cscv``).
"""

from __future__ import annotations

import datetime as dt
import math
import statistics
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from velocity.studies import overfit  # noqa: E402
from velocity.studies.panel import costs_round_trip  # noqa: E402

STUDIES = "docs/studies"


@dataclass(frozen=True)
class Trial:
    """One registered comparison on the verdict period (2019-01-01 onwards). ``mean``, ``lo`` and ``hi`` are the
    mean weekly net difference and its 95% interval (moving blocks of 4 weeks), in percent; None where the study's
    primary metric is not a weekly mean (VH-04's drawdown bar)."""
    study: str
    arm: str
    role: str  # "primary" or "secondary"
    verdict: str
    weeks: int | None
    mean: float | None
    lo: float | None
    hi: float | None
    source: str  # file under docs/studies
    line: int
    quote: str  # text that line holds, checked by the tests


TRIALS: tuple[Trial, ...] = (
    Trial("VH-01", "UP (close > SMA200) vs all", "primary", "INCONCLUSIVE", 402, 0.13, -0.14, 0.39,
          "VH01_RESULT_VERDICT_2026-10-14.md", 9, "| 402 | 0.13% | -0.14% to 0.39% | 0.344 |"),
    Trial("VH-01", "SMA50 > SMA200 vs all", "secondary", "not a verdict", 402, 0.23, -0.08, 0.51,
          "VH01_RESULT_VERDICT_2026-10-14.md", 10, "| 402 | 0.23% | -0.08% to 0.51% | 0.144 |"),
    Trial("VH-01", "12-1 momentum > 0 vs all", "secondary", "not a verdict", 402, 0.25, -0.03, 0.51,
          "VH01_RESULT_VERDICT_2026-10-14.md", 11, "| 402 | 0.25% | -0.03% to 0.51% | 0.072 |"),
    Trial("VH-02", "A: 3xATR trail + 40 sessions vs hold 20", "primary", "INCONCLUSIVE", 398, 0.04, -0.39, 0.59,
          "VH02_RESULT_VERDICT_2026-10-14.md", 9, "| 398 | 0.04% | -0.39% to 0.59% | 0.859 |"),
    Trial("VH-02", "B: +10% / -5% bracket vs hold", "secondary", "not a verdict", 398, -0.71, -1.40, 0.00,
          "VH02_RESULT_VERDICT_2026-10-14.md", 10, "| 398 | -0.71% | -1.40% to 0.00% | 0.051 |"),
    Trial("VH-02", "A with 2xATR vs hold", "secondary", "not a verdict", 398, -0.44, -0.95, 0.16,
          "VH02_RESULT_VERDICT_2026-10-14.md", 11, "| 398 | -0.44% | -0.95% to 0.16% | 0.132 |"),
    Trial("VH-03", "limit at close - 1xATR vs next open (ITT)", "primary", "FAIL", 402, -0.44, -0.97, 0.07,
          "VH03_RESULT_VERDICT_2026-10-14.md", 9, "| 402 | -0.44% | -0.97% to 0.07% | 0.101 |"),
    Trial("VH-03", "limit at close - 0.5xATR vs next open", "secondary", "not a verdict", 402, -0.24, -0.57, 0.08,
          "VH03_RESULT_VERDICT_2026-10-14.md", 10, "| 402 | -0.24% | -0.57% to 0.08% | 0.159 |"),
    Trial("VH-04", "pause buys while SPY < SMA200 (portfolio)", "primary", "FAIL", None, None, None, None,
          "VH04_RESULT_VERDICT_2026-10-14.md", 12, "Drawdown cut: -31.9% (relative)."),
    Trial("VH-04", "pause buys while VIX >= 25 (portfolio)", "secondary", "FAIL", None, None, None, None,
          "VH04_RESULT_VERDICT_2026-10-14.md", 17, "drawdown cut -16.5%"),
    Trial("VH-06", "B: no buy into a release within 21 sessions", "primary", "INCONCLUSIVE", 402, -0.154, -0.289,
          -0.002, "VH06_RESULT_VERDICT_2026-10-14.md", 13, "| -15.4 bp (-28.9 bp to -0.2 bp) |"),
    Trial("VH-06", "C: sell at the open before the release", "primary", "INCONCLUSIVE", 402, -0.230, -0.527, 0.074,
          "VH06_RESULT_VERDICT_2026-10-14.md", 14, "| -23.0 bp (-52.7 bp to +7.4 bp) |"),
    Trial("VH-06", "B10: blackout of 10 sessions", "secondary", "not a verdict", 402, -0.047, -0.113, 0.018,
          "VH06_RESULT_VERDICT_2026-10-14.md", 16, "| -4.7 bp (-11.3 bp to +1.8 bp) |"),
)

# A registered test on the verdict data whose metric is a hit rate, not a return: in the family, not in the Sharpe
# table (VH06_RESULT_VERDICT_2026-10-14.md:30).
NON_RETURN_TESTS = ("VH-06: weekly 5%-gap hit-rate difference, B minus A (Holm p 0.001)",)

# Each prereg's budget and what was spent on the verdict period (VH0?_PREREG.md; the verdict reports).
BUDGETS = (
    ("VH-01", 3, 3, "primary + 2 secondaries"),
    ("VH-02", 3, 3, "primary + 2 secondaries"),
    ("VH-03", 3, 2, "the SI2601-zone limit was not run (too few finished holds)"),
    ("VH-04", 2, 2, "SPY filter + VIX filter"),
    ("VH-06", 3, 3, "B, C and B10; the 5%-gap hit rate and the date-unknown share are in the family, not the budget"),
)

# Comparisons computed on the same verdict data after the verdicts, or beside them, with no verdict: not trials,
# but a reader who picked one of them would be selecting (so the sensitivity runs N up to 30).
POST_HOC = (
    "VH-06 descriptive rows with intervals: B* (actual dates, not tradable), B with date-unknown dropped, C' placebo",
    "Juno's VH results review: VH-01 to VH-03 without the 19 crash weeks of 2020 (3 comparisons); VH-04 on 10 seeds "
    "x 2 filters; VH-01 per trade",
    "Juno's VH-06 results review: B per trade, B among dated stocks, B10 by date group, C against C'",
)

N_TRIALS = 13  # the registered return comparisons above (VH-04's two included)
N_SENSITIVITY = (1, 3, 13, 16, 30)

# The control's mean net per trade at USD 10,000 (VH02_RESULT_VERDICT_2026-10-14.md:16, VH-02 and VH-03's sample;
# VH01_RESULT_VERDICT_2026-10-14.md:17, VH-01 and VH-06's sample).
CONTROL_NET_10K = (0.48, 0.62)
VH03_FILL_RATE = 0.478  # VH03_RESULT_VERDICT_2026-10-14.md:12

D18_TRADE = 150.0  # USD a trade at the $300 test (S11-P08 review, finding 2a)
STUDY_TRADE = 10_000.0  # VH_COMMON.md: every VH trade
PRICES = (5, 10, 20, 30, 50, 60, 75, 80, 100, 120, 150, 200)
EXIT_DAY = dt.date(2027, 1, 15)  # after FINRA's TAF holiday, so the usual TAF is charged


def implied(trial: Trial) -> tuple[float, float] | None:
    """The effective weekly Sharpe ratio and t statistic a trial's interval implies."""
    if trial.mean is None:
        return None
    sr = overfit.sharpe_from_interval(trial.mean, trial.lo, trial.hi, trial.weeks)
    return sr, sr * math.sqrt(trial.weeks)


def sharpe_rows() -> list[dict]:
    with_sr = [(t, implied(t)) for t in TRIALS]
    srs = [x[0] for _, x in with_sr if x]
    var_empirical = statistics.variance(srs)
    rows = []
    for t, x in with_sr:
        row = {"trial": t, "sr": None, "t": None, "psr": None, "dsr_null": None, "dsr_emp": None}
        if x:
            sr, tstat = x
            row.update(sr=sr, t=tstat, psr=overfit.probabilistic_sharpe(sr, t.weeks),
                       dsr_null=overfit.deflated_sharpe(sr, t.weeks, N_TRIALS, overfit.null_sharpe_variance(t.weeks)),
                       dsr_emp=overfit.deflated_sharpe(sr, t.weeks, N_TRIALS, var_empirical))
        rows.append(row)
    return rows


def empirical_variance() -> float:
    return statistics.variance([x[0] for x in (implied(t) for t in TRIALS) if x])


def moment_bounds(sr: float, n_obs: int, n_trials: int) -> tuple[float, float]:
    """The smallest and largest DSR over skewness -3 to 3 and raw kurtosis 3 to 30 (the weekly series' moments were
    not saved)."""
    var = overfit.null_sharpe_variance(n_obs)
    vals = [overfit.deflated_sharpe(sr, n_obs, n_trials, var, skew=s, kurtosis=k)
            for s in (-3.0, -1.5, 0.0, 1.5, 3.0) for k in (3.0, 6.0, 10.0, 20.0, 30.0)]
    return min(vals), max(vals)


def study_cost(price: float, notional: float) -> float:
    """The round-trip cost in percent of a trade with no price move, through the study cost code the verdicts used
    (``panel.costs_round_trip``: IBKR Fixed, at least one share, 10 bps slippage a side), sold after the TAF
    holiday."""
    entry = np.array([float(price)])
    _, net = costs_round_trip(entry, entry, pd.Series([pd.Timestamp(EXIT_DAY)]), notional=notional)
    return -float(net[0]) * 100


def explicit_cost(price: float, notional: float, *, cap: bool = True) -> float:
    """The same cost written out, so the one rule in doubt can be switched: ``cap=False`` charges at least USD 1 a
    side even when 1% of the value is less (IBKR's rule there is UNVERIFIED; S11-P08 review, should-fix 2). With
    ``cap=True`` it equals ``study_cost`` (pinned by a test)."""
    qty = max(math.floor(notional / price), 1)
    buy_px, sell_px = price * 1.001, price * 0.999

    def commission(px: float) -> float:
        fee = max(1.0, 0.005 * qty)
        return round((min(fee, 0.01 * qty * px) if cap else fee) + 1e-9, 2)

    taf = min(0.000166 * qty, 8.30)
    buy_fees = commission(buy_px) + round(0.000003 * qty + 1e-9, 2)
    sell_fees = commission(sell_px) + round(0.0000206 * qty * sell_px + 0.000003 * qty + taf + 1e-9, 2)
    return -((sell_px * qty - sell_fees) / (buy_px * qty + buy_fees) - 1) * 100


def round_trip_cost(price: float, notional: float, *, one_dollar_floor: bool = False) -> tuple[int, float, float]:
    """Shares, position value and round-trip cost in percent (see ``study_cost`` and ``explicit_cost``)."""
    qty = int(max(math.floor(notional / price), 1))
    cost = explicit_cost(price, notional, cap=False) if one_dollar_floor else study_cost(price, notional)
    return qty, qty * price, cost


def cost_rows() -> list[dict]:
    rows = []
    for p in PRICES:
        q, value, small = round_trip_cost(p, D18_TRADE)
        _, _, small_floor = round_trip_cost(p, D18_TRADE, one_dollar_floor=True)
        _, _, big = round_trip_cost(p, STUDY_TRADE)
        rows.append({"price": p, "shares": q, "value": value, "cost150": small, "cost150_floor": small_floor,
                     "cost10k": big, "addon": small - big, "addon_floor": small_floor - big,
                     "refused": value > D18_TRADE})
    return rows


def pct(x: float | None, digits: int = 2) -> str:
    return "n/a" if x is None else f"{x:.{digits}f}%"


def amount(trial: Trial, x: float) -> str:
    """A trial's number in its report's unit: basis points for VH-06, percent for the others."""
    return f"{x * 100:+.1f} bp" if trial.study == "VH-06" else pct(x)


def three(x: float) -> str:
    """Three decimals, with no minus sign on a value that rounds to 0."""
    return f"{0.0 if abs(x) < 5e-4 else x:.3f}"


def render() -> str:
    out: list[str] = []
    rows = sharpe_rows()
    var_emp = empirical_variance()
    out.append(f"### Deflated Sharpe ratio, N = {N_TRIALS} trials\n")
    out.append("| Study | Arm | Role | Weeks | Mean weekly difference | 95% interval | Implied t | PSR vs 0 | "
               f"DSR, N={N_TRIALS}, null V | DSR, N={N_TRIALS}, empirical V |")
    out.append("|---|---|---|---|---|---|---|---|---|---|")
    for r in rows:
        t = r["trial"]
        if r["sr"] is None:
            out.append(f"| {t.study} | {t.arm} | {t.role} | n/a | n/a (drawdown bar) | n/a | n/a | n/a | n/a | n/a |")
            continue
        out.append(f"| {t.study} | {t.arm} | {t.role} | {t.weeks} | {amount(t, t.mean)} | {amount(t, t.lo)} to "
                   f"{amount(t, t.hi)} | {r['t']:.2f} | {three(r['psr'])} | {three(r['dsr_null'])} | "
                   f"{three(r['dsr_emp'])} |")
    best = max((r for r in rows if r["sr"] is not None), key=lambda r: r["sr"])
    t = best["trial"]
    out.append("")
    out.append(f"Null V = 1/(weeks - 1) per trial (no skill, normal values); empirical V = the variance of the "
               f"{sum(1 for r in rows if r['sr'] is not None)} trials' implied weekly Sharpe ratios = {var_emp:.6f} "
               f"(SR0 = {overfit.sharpe_threshold(N_TRIALS, var_emp):.4f} a week, against "
               f"{overfit.sharpe_threshold(N_TRIALS, overfit.null_sharpe_variance(t.weeks)):.4f} under the null).")
    out.append("")
    out.append(f"Largest: {t.study} {t.arm} ({t.role}), implied t {best['t']:.2f}.")
    out.append("")
    out.append("| Trials N | E[max z], approximation | E[max z], exact | DSR of the largest, null V |")
    out.append("|---|---|---|---|")
    for n in N_SENSITIVITY:
        out.append(f"| {n} | {three(overfit.expected_max_z(n))} | {three(overfit.expected_max_z_exact(n))} | "
                   f"{three(overfit.deflated_sharpe(best['sr'], t.weeks, n, overfit.null_sharpe_variance(t.weeks)))} |")
    lo, hi = moment_bounds(best["sr"], t.weeks, N_TRIALS)
    out.append("")
    out.append(f"Moments: with skewness from -3 to 3 and raw kurtosis from 3 to 30, the largest trial's DSR at "
               f"N = {N_TRIALS} stays between {lo:.3f} and {hi:.3f}.")
    out.append("")
    out.append(f"Registered return comparisons: {N_TRIALS}; other registered tests: {len(NON_RETURN_TESTS)} "
               f"({NON_RETURN_TESTS[0]}).")
    out.append("")
    out.append("### Trial budget (verdict period)\n")
    out.append("| Study | Budget | Spent | Note |")
    out.append("|---|---|---|---|")
    for study, budget, spent, note in BUDGETS:
        out.append(f"| {study} | {budget} | {spent} | {note} |")
    total_b, total_s = sum(b[1] for b in BUDGETS), sum(b[2] for b in BUDGETS)
    out.append(f"| All | {total_b} | {total_s} | {N_TRIALS + len(NON_RETURN_TESTS)} registered tests in all |")
    out.append("")
    out.append("### Round-trip cost at $150 a trade against $10,000 (no price move, 10 bps slippage a side)\n")
    out.append("| Price | Shares at $150 | Position | Cost at $150 | Cost at $150 if the $1 minimum always applies | "
               "Cost at $10,000 | Extra at $150 (points) |")
    out.append("|---|---|---|---|---|---|---|")
    costs = cost_rows()
    for c in costs:
        note = " (D18 refuses: one share is above $150)" if c["refused"] else ""
        out.append(f"| ${c['price']} | {c['shares']} | ${c['value']:.0f}{note} | {pct(c['cost150'])} | "
                   f"{pct(c['cost150_floor'])} | {pct(c['cost10k'])} | {c['addon']:.2f} to {c['addon_floor']:.2f} |")
    usable = [c for c in costs if not c["refused"]]
    a_lo = min(c["addon"] for c in usable)
    a_hi = max(c["addon_floor"] for c in usable)
    out.append("")
    out.append(f"Extra cost at $150, over prices $5 to $150: {a_lo:.2f} to {a_hi:.2f} points a round trip.")
    for net in CONTROL_NET_10K:
        out.append(f"- A control earning {net:.2f}% net at $10,000 would earn about {net - a_hi:.2f}% to "
                   f"{net - a_lo:.2f}% at $150 (INFERRED: the price mix of the signals is not known here).")
    out.append(f"- VH-03's limit arm leaves {100 * (1 - VH03_FILL_RATE):.1f}% of signals in cash; at $150 it skips "
               f"their extra cost, a mechanical shift of about +{(1 - VH03_FILL_RATE) * a_lo:.2f} to "
               f"+{(1 - VH03_FILL_RATE) * a_hi:.2f} points in its favour that comes from trading less, not from the "
               "level.")
    return "\n".join(out) + "\n"


def main() -> None:
    sys.stdout.write(render())


if __name__ == "__main__":
    main()
