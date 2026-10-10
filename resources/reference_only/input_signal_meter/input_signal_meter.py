"""[S171] Signal or noise? Does each directional brain input predict the move?

WHY. The operator asked what "noise" keeps the brain from acting on the moves
the opportunity miner reports. The honest test of an input is whether its
SIGN predicts the next move, measured forward on the bot's own tape. Audit+'s
signal-credit table grades separation only on candidate moments, which a
single fresh-version capture rarely powers. This meter uses every brain
telemetry-bus row and the heartbeat tape of each version.

METHOD (registered at REGISTERED_UTC, before the first grade was read):
- each bus row is matched to its heartbeat; the forward return is the gross
  price change at 15 m, 60 m and 4 h on the same version's tape;
- samples are spaced one horizon apart, so no two overlap (independence);
- per input and horizon: Spearman information coefficient (IC) overall and
  in both chronological halves, and the mean gross return of following the
  input's sign (with its standard error and halves);
- SIGNAL needs n >= 30, the same IC sign in both halves, |mean| > 2 SE, the
  same mean sign in both halves, AND an IC z-score |IC|*sqrt(n-1) above the
  Bonferroni critical value for the whole family (8 inputs x 3 horizons at
  alpha 0.05, z ~= 3.08); PRO follows the input, CONTRA fades it. Everything
  else is NOISE (or UNDERPOWERED below n = 30). The family correction was
  added after the first read (it can only make the rule stricter) because a
  random synthetic input passed the uncorrected rule; the registration time
  below is the corrected rule's;
- CLEARS_FEE marks a SIGNAL whose |mean gross| exceeds the measured round
  trip (fee_defaults), the minimum for a tradeable edge.
It measures and never promotes: a SIGNAL is a candidate for study, and an
input below the fee cannot pay for a trade however it is weighted.

[S173 ADDITION, registered MTF_REGISTERED_UTC] `mtf_bias` — the multi-timeframe
combined trend bias (direction x intensity, zero when not fresh), the ONLY
expert tilt live on the brain's p_win, was never graded. It is read from the
bot log's MTF_BIAS rows (latest at or before each bus row, within
MTF_MATCH_S). Adding it grows the family to 9 inputs x 3 horizons, which only
raises the critical z (stricter for every input); nothing else changed.
"""
from __future__ import annotations

import bisect
import csv
import math
import statistics
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

REGISTERED_UTC = "2026-09-26T18:05:00+00:00"
FAMILY_ALPHA = 0.05
HORIZONS_S = (900, 3600, 14400)
MIN_N = 30
TAPE_MATCH_S = 120.0
FORWARD_MATCH_S = 300.0
MTF_REGISTERED_UTC = "2026-09-27T01:30:00+00:00"
MTF_MATCH_S = 180.0


def _num(value: object) -> Optional[float]:
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def _gap(a: str, b: str) -> Callable[[Mapping[str, Any]], Optional[float]]:
    def read(row: Mapping[str, Any]) -> Optional[float]:
        left, right = _num(row.get(a)), _num(row.get(b))
        return None if left is None or right is None else left - right
    return read


def _rsi_contrarian(row: Mapping[str, Any]) -> Optional[float]:
    rsi = _num(row.get("rsi"))
    return None if rsi in (None, 0.0) else 50.0 - rsi


DIRECTIONAL_INPUTS: Tuple[Tuple[str, str, Callable], ...] = (
    ("direction_bias", "regime DMI direction (regime.compute_direction_bias)",
     lambda r: _num(r.get("direction_bias"))),
    ("p5_bias", "P5 macro pulse bias", lambda r: _num(r.get("p5_bias"))),
    ("mf_gap_h60", "MiroFish 60m long-minus-short",
     _gap("mf_h60_long", "mf_h60_short")),
    ("hawkes_dir", "Hawkes herding direction", lambda r: _num(r.get("hawkes_dir"))),
    ("obi", "order-book imbalance", lambda r: _num(r.get("obi"))),
    ("rsi_contrarian", "RSI distance below 50", _rsi_contrarian),
    ("psych_vwap_bps", "PSYCH VWAP displacement", lambda r: _num(r.get("psych_vwap_bps"))),
    ("psych_r3_bps", "PSYCH 3-bar return", lambda r: _num(r.get("psych_r3_bps"))),
    # [S173] Filled from the log's MTF_BIAS series in collect_samples, not the bus row.
    ("mtf_bias", "MTF combined trend bias (the live p_win tilt)", lambda r: None),
)


def parse_mtf_bias(detail: str) -> Optional[float]:
    """`dir=+1 int=0.42 agree=1 fresh=1 | ...` -> +0.42; 0.0 when stale."""
    head = str(detail or "").split("|", 1)[0]
    kv = {}
    for part in head.split():
        if "=" in part:
            k, v = part.split("=", 1)
            kv[k] = v
    d, inten, fresh = _num(kv.get("dir")), _num(kv.get("int")), _num(kv.get("fresh"))
    if d is None or inten is None:
        return None
    if fresh is not None and fresh < 1:
        return 0.0
    return float(d) * float(inten)


def _mtf_series(version_dir: Path, evidence_view: Any = None) -> Tuple[List[float], List[float]]:
    from sidecar.trade_quality import audit_discipline as ad
    from sidecar.trade_quality import preship_replay as pr

    points: List[Tuple[float, float]] = []
    for raw in ad._read_log_rows(version_dir, evidence_view):
        if raw.get("code") != "MTF_BIAS":
            continue
        ts = pr._epoch(raw.get("ts", ""))
        value = parse_mtf_bias(raw.get("detail", ""))
        if ts is not None and value is not None:
            points.append((ts, value))
    points.sort()
    return [p[0] for p in points], [p[1] for p in points]


def _fee_bps() -> float:
    try:
        from sidecar.fee_defaults import default_effective_fee_bps_rt
        return float(default_effective_fee_bps_rt())
    except Exception:
        return 30.0


def collect_samples(version_dirs: List[Path], *,
                    evidence_view: Any = None) -> List[dict]:
    """Every bus row matched to its heartbeat, with forward gross returns."""
    from sidecar.trade_quality import audit_discipline as ad

    samples: List[dict] = []
    for vd in version_dirs:
        tape = ad._preship_tape(vd, evidence_view)
        tape.sort(key=lambda r: r["ts"])
        if len(tape) < 10:
            continue
        stamps = [r["ts"] for r in tape]
        prices = [r["px"] for r in tape]
        mtf_ts, mtf_val = _mtf_series(vd, evidence_view)
        for path in ad._input_paths(vd, "brain_telemetry_bus_*.csv",
                                    evidence_view):
            try:
                rows = ad._input_csv(path, evidence_view)
            except (OSError, ValueError):
                continue
            for row in rows:
                if not ad._row_at_or_before_as_of(row, evidence_view,
                                                  fields=("iso", "ts")):
                    continue
                ts = _num(row.get("ts"))
                if ts is None:
                    continue
                i = bisect.bisect_left(stamps, ts)
                if i >= len(stamps) or abs(stamps[i] - ts) > TAPE_MATCH_S:
                    continue
                forward: Dict[int, float] = {}
                for horizon in HORIZONS_S:
                    j = bisect.bisect_left(stamps, ts + horizon)
                    if (j < len(stamps)
                            and stamps[j] - (ts + horizon) <= FORWARD_MATCH_S):
                        forward[horizon] = (prices[j] / prices[i] - 1.0) * 1e4
                if not forward:
                    continue
                values = {name: read(row) for name, _l, read in DIRECTIONAL_INPUTS}
                k = bisect.bisect_right(mtf_ts, ts) - 1
                values["mtf_bias"] = (mtf_val[k] if k >= 0 and ts - mtf_ts[k] <= MTF_MATCH_S
                                      else None)
                samples.append({"ts": ts, "inputs": values, "forward": forward})
    samples.sort(key=lambda s: s["ts"])
    return samples


def _ranks(values: List[float]) -> List[float]:
    order = sorted(range(len(values)), key=lambda i: values[i])
    ranks = [0.0] * len(values)
    k = 0
    while k < len(order):
        m = k
        while m + 1 < len(order) and values[order[m + 1]] == values[order[k]]:
            m += 1
        mean_rank = (k + m) / 2.0
        for idx in range(k, m + 1):
            ranks[order[idx]] = mean_rank
        k = m + 1
    return ranks


def spearman(xs: List[float], ys: List[float]) -> Optional[float]:
    if len(xs) < 3:
        return None
    rx, ry = _ranks(xs), _ranks(ys)
    mx, my = statistics.fmean(rx), statistics.fmean(ry)
    num = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    den = math.sqrt(sum((a - mx) ** 2 for a in rx) * sum((b - my) ** 2 for b in ry))
    return num / den if den else None


def family_z_critical(alpha: float = FAMILY_ALPHA) -> float:
    """Two-sided Bonferroni critical z for every input x horizon test."""
    tests = max(1, len(DIRECTIONAL_INPUTS) * len(HORIZONS_S))
    return statistics.NormalDist().inv_cdf(1.0 - alpha / (2.0 * tests))


def grade_input(samples: List[dict], name: str, horizon: int,
                fee: float) -> dict:
    points: List[Tuple[float, float]] = []
    last = -1e18
    for sample in samples:
        x = sample["inputs"].get(name)
        y = sample["forward"].get(horizon)
        if x is None or y is None or x == 0.0:
            continue
        if sample["ts"] - last < horizon:
            continue
        last = sample["ts"]
        points.append((x, y))
    n = len(points)
    out: dict = {"n": n}
    if n < MIN_N:
        out["verdict"] = "UNDERPOWERED"
        return out
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    half = n // 2
    follow = [(1.0 if x > 0 else -1.0) * y for x, y in points]
    mean = statistics.fmean(follow)
    se = statistics.pstdev(follow) / math.sqrt(n)
    ic = spearman(xs, ys)
    ic1, ic2 = spearman(xs[:half], ys[:half]), spearman(xs[half:], ys[half:])
    m1, m2 = statistics.fmean(follow[:half]), statistics.fmean(follow[half:])
    out.update({
        "ic": None if ic is None else round(ic, 3),
        "ic_halves": [None if v is None else round(v, 3) for v in (ic1, ic2)],
        "follow_gross_bps": round(mean, 2), "se_bps": round(se, 2),
        "follow_halves": [round(m1, 2), round(m2, 2)],
        "hit": round(sum(1 for v in follow if v > 0) / n, 3),
    })
    z_ic = abs(ic or 0.0) * math.sqrt(max(n - 1, 1))
    out["ic_z"] = round(z_ic, 2)
    stable = (ic1 is not None and ic2 is not None and ic1 * ic2 > 0
              and abs(mean) > 2.0 * se and m1 * m2 > 0
              and z_ic >= family_z_critical())
    if stable:
        out["verdict"] = "SIGNAL_PRO" if mean > 0 else "SIGNAL_CONTRA"
        out["clears_fee"] = abs(mean) > fee
    else:
        out["verdict"] = "NOISE"
        out["clears_fee"] = False
    return out


def input_signal_meter(version_dirs: List[Path], *,
                       evidence_view: Any = None) -> dict:
    out: dict = {"registered_utc": REGISTERED_UTC, "min_n": MIN_N,
                 "inputs": {}, "verdict": "", "why": ""}
    try:
        fee = _fee_bps()
        out["fee_bps"] = fee
        out["z_critical"] = round(family_z_critical(), 3)
        samples = collect_samples(version_dirs, evidence_view=evidence_view)
        out["samples"] = len(samples)
        signals: List[str] = []
        clears: List[str] = []
        for name, label, _read in DIRECTIONAL_INPUTS:
            per = {str(h): grade_input(samples, name, h, fee) for h in HORIZONS_S}
            out["inputs"][name] = {"label": label, "horizons": per}
            for horizon, g in per.items():
                if str(g.get("verdict", "")).startswith("SIGNAL"):
                    signals.append(f"{name}@{int(horizon) // 60}m "
                                   f"{g['verdict'].split('_')[1]} "
                                   f"{g['follow_gross_bps']:+.1f}bps")
                    if g.get("clears_fee"):
                        clears.append(signals[-1])
        powered = any(g.get("n", 0) >= MIN_N for v in out["inputs"].values()
                      for g in v["horizons"].values())
        if not powered:
            out["verdict"] = "UNDERPOWERED"
            out["why"] = f"{len(samples)} bus sample(s); no input reaches n={MIN_N}"
        elif clears:
            out["verdict"] = "INPUT_CLEARS_FEE"
            out["why"] = ("a stable directional input exceeds the round trip: "
                          + "; ".join(clears) + " — a study candidate, never a live weight")
        elif signals:
            out["verdict"] = "SIGNALS_BELOW_FEE"
            out["why"] = ("stable but too small to pay a "
                          f"{fee:.0f} bps round trip: " + "; ".join(signals))
        else:
            out["verdict"] = "ALL_NOISE"
            out["why"] = ("no directional input's sign predicts the forward move "
                          "stably at 15 m, 60 m or 4 h")
    except Exception as exc:  # noqa: BLE001 — report-only
        out["verdict"] = "ERROR"
        out["why"] = f"{type(exc).__name__}: {exc}"
    return out


def render(report: Mapping[str, Any]) -> str:
    lines = ["### 📡 SIGNAL OR NOISE — does each directional brain input predict the move?",
             f"**{report.get('verdict')}** — {report.get('why')}", "",
             f"_{report.get('samples', 0)} telemetry-bus samples; one sample per "
             "horizon so none overlap; IC = Spearman rank correlation with the "
             "forward gross move; 'follow' = mean gross bps of trading the input's "
             f"sign, before the {report.get('fee_bps', 30):.0f} bps round trip. "
             f"Registered {report.get('registered_utc')}: SIGNAL needs n≥"
             f"{report.get('min_n')}, same IC sign in both halves, |follow| > 2 SE, "
             "same follow sign in both halves, and an IC z-score above the "
             f"family-wise critical value ({report.get('z_critical', 0):.2f} for "
             "every input × horizon). Measures; never promotes._", "",
             "| input | 15m IC · follow | 60m IC · follow | 4h IC · follow |",
             "|---|---|---|---|"]
    for name, info in (report.get("inputs") or {}).items():
        cells = []
        for horizon in HORIZONS_S:
            g = (info.get("horizons") or {}).get(str(horizon)) or {}
            if not g.get("ic") and g.get("verdict") == "UNDERPOWERED":
                cells.append(f"n={g.get('n', 0)} underpowered")
                continue
            cells.append(f"{g.get('ic')} · {g.get('follow_gross_bps')} "
                         f"(n={g.get('n')}) **{g.get('verdict')}**")
        lines.append(f"| `{name}` — {info.get('label')} | " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"
