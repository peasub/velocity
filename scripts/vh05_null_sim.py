"""VH-05's decision rule under simulation: how often it PASSes when SI2601 adds nothing, and how often it finds an edge.

S08-P06, Juno's round-1 review F2; the numbers behind VH05_PREREG.md, Changes, 2026-11-04 (second entry). It calls the
shipped rule, ``velocity.studies.vh05._decide`` (monitors, looks at 26 and 52 runs, the 2x series), on simulated
weekly d. It reads no data and no outcome: d is drawn from stated models, never from the runs.

The models of d (one value per weekly run, mean 0 under the null):
- ``iid``: independent normal values;
- ``overlap 4``: each run the mean of 4 consecutive weekly shocks. A 20-session hold spans about 4 weekly runs, so
  neighbouring runs share most of their hold (lag-1 autocorrelation 0.75). This is the design's own structure;
- ``overlap 5``: a hold stretched by holidays or irregular weeks;
- ``overlap 4 t3`` (fat tails) and ``overlap 4 skew-`` / ``skew+`` (shocks with skewness -2 / +2): stress tests.

The sd of d is INFERRED, not measured (9 picks, 5 controls each, 20-session returns): 0.03 to 0.08 is shown.
The 2x series is d minus ``gap``: 0 shows the rule's level with no help from the 2x condition; 0.002 is what
charging the picks 10 bps more a side costs (the 2x series of the Changes entry).

Run: ``.venv/bin/python scripts/vh05_null_sim.py [paths]`` (default 20000; about 5 minutes).
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from velocity.studies import vh05  # noqa: E402
from velocity.studies.stats import ewc_test  # noqa: E402

N_RUNS = vh05.LOOKS[-1]
KEEP = [i % 4 == 0 for i in range(N_RUNS)]  # non_overlapping() for weekly runs whose 20-session holds span 4 weeks
MODELS = {
    "iid": dict(overlap=1, kind="normal"),
    "overlap 4": dict(overlap=4, kind="normal"),
    "overlap 5": dict(overlap=5, kind="normal"),
    "overlap 4 t3": dict(overlap=4, kind="t3"),
    "overlap 4 skew-": dict(overlap=4, kind="skew-"),
    "overlap 4 skew+": dict(overlap=4, kind="skew+"),
}


def shocks(rng: np.random.Generator, shape: tuple[int, int], kind: str) -> np.ndarray:
    """Shocks with mean 0 and variance 1."""
    if kind == "normal":
        return rng.standard_normal(shape)
    if kind == "t3":
        return rng.standard_t(3, shape) / math.sqrt(3.0)
    if kind in ("skew+", "skew-"):
        g = rng.gamma(1.0, 1.0, shape) - 1.0  # skewness 2
        return g if kind == "skew+" else -g
    raise ValueError(kind)


def paths(rng: np.random.Generator, n_paths: int, sd: float, overlap: int, kind: str, mean: float = 0.0,
          n_runs: int = N_RUNS) -> np.ndarray:
    """``n_paths`` series of ``n_runs`` values with per-run sd ``sd``: moving means of ``overlap`` shocks."""
    e = shocks(rng, (n_paths, n_runs + overlap - 1), kind) * math.sqrt(overlap)
    x = np.stack([e[:, i:i + n_runs] for i in range(overlap)]).mean(axis=0)
    return mean + sd * x


def rates(x: np.ndarray, gap: float) -> dict[str, float]:
    out: dict[str, float] = {}
    for d in x:
        dec = vh05._decide(d.tolist(), (d - gap).tolist(), KEEP)
        key = dec.decision
        if dec.decision in (vh05.PASS, vh05.FAIL):
            key += " (monitor)" if "monitor" in dec.reason else f" (look {dec.decided_at})"
        out[key] = out.get(key, 0) + 1
    n = len(x)
    rate = {k: v / n for k, v in out.items()}
    for verdict in (vh05.PASS, vh05.FAIL):
        rate[verdict] = sum(v for k, v in rate.items() if k.startswith(verdict + " ("))
    return rate


def line(label: str, r: dict[str, float]) -> str:
    def routes(verdict: str) -> str:
        return ", ".join(f"{k[len(verdict) + 2:-1]} {v:.4f}" for k, v in sorted(r.items()) if k.startswith(verdict + " (")) or "-"
    return f"{label}: PASS {r['PASS']:.4f} [{routes('PASS')}], FAIL {r['FAIL']:.3f} [{routes('FAIL')}]"


def main(n_paths: int) -> None:
    rng = np.random.default_rng(20261104)
    print(f"VH-05 decision rule, {n_paths} paths each; looks {vh05.LOOK_ALPHA}; simulation sd of a 2.5% rate: "
          f"{math.sqrt(0.025 * 0.975 / n_paths):.4f}")
    print("\nNull (true mean d = 0): the false-PASS rate. Target: at most about 0.025 for iid and overlap 4.")
    for sd in (0.03, 0.05, 0.08):
        for name, model in MODELS.items():
            if sd != 0.03 and name not in ("iid", "overlap 4", "overlap 5"):
                continue
            x = paths(rng, n_paths, sd, **model)
            for gap in (0.0, 0.002):
                print(line(f"  sd {sd:.2f} {name:16s} gap {gap:.3f}", rates(x, gap)), flush=True)
    print("\nPower (overlap 4, gap 0.002): P(PASS) and P(FAIL) when SI2601 adds a true mean d per 20-session hold.")
    for sd in (0.03, 0.05):
        for mean in (0.005, 0.01, 0.02, 0.03):
            x = paths(rng, n_paths, sd, overlap=4, kind="normal", mean=mean)
            print(line(f"  sd {sd:.2f} mean {mean:+.3f}", rates(x, 0.002)), flush=True)
    print("\nH = 60 (review F4): P(two-sided EWC p < 0.05) at 52 runs under the null; nominal 0.05.")
    for overlap in (4, 12):
        x = paths(rng, min(n_paths, 5000), 0.05, overlap=overlap, kind="normal")
        rej = np.mean([ewc_test(d.tolist()).p_two_sided < 0.05 for d in x])
        print(f"  overlap {overlap:2d}: {rej:.4f}")
    print("\nThe registered per-run benefit monitor (every run read, gap 0) against the one built (non-overlapping runs).")
    every = [True] * N_RUNS
    for overlap in (4, 5):
        x = paths(rng, n_paths, 0.08, overlap=overlap, kind="normal")
        for label, keep in (("every run", every), ("non-overlapping", KEEP)):
            got = {"monitor": 0}
            for d in x:
                dec = vh05._decide(d.tolist(), d.tolist(), keep)
                got["monitor"] += dec.decision == vh05.PASS and "monitor" in dec.reason
            print(f"  sd 0.08 overlap {overlap} {label:15s}: false PASS through the monitor {got['monitor'] / n_paths:.4f}")


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 20000)
