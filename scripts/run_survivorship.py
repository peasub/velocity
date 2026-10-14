"""Run the S05-P08 survivorship measure (docs/studies/SURVIVORSHIP_PREREG.md). Read-only on stores and files.

    .venv/bin/python scripts/run_survivorship.py --out docs/studies/S05-P08_SURVIVORSHIP_RESULT_<date>.md

Survivors: the broad universe (broad.duckdb, at panel.BROAD_VINTAGE). Delisted: the pre-registered 400-stock sample
from Tiingo (~/velocity-data/survivorship/tiingo/), each weighted 2,204 / 400 = 5.51. Their consolidated volume is
divided by VOLUME_DIVISOR to stand on IBKR's scale (the prereg's Changes, 2026-10-14); the sensitivity divides by 1.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import pandas as pd  # noqa: E402

from velocity.studies.panel import BROAD_VINTAGE, load_panel  # noqa: E402
from velocity.studies.stats import week_bootstrap  # noqa: E402
from velocity.studies.survivorship import delisted_frame, signals, weekly_bias  # noqa: E402
from velocity.studies.vh import _ids  # noqa: E402

DB = Path.home() / "velocity-data" / "broad.duckdb"
TIINGO = Path.home() / "velocity-data" / "survivorship" / "tiingo"
PREREG = ROOT / "docs" / "studies" / "SURVIVORSHIP_PREREG.md"
START, END, LOAD_FROM = "2019-01-01", "2026-09-30", dt.date(2017, 11, 1)
POPULATION, SAMPLE = 2_204, 400
WEIGHT = POPULATION / SAMPLE
VOLUME_DIVISOR = 2.08  # S08-P10: the consolidated tape ran a median 2.08 times IBKR's converted count


def survivor_signals(batch: int = 300) -> pd.DataFrame:
    ids = _ids(DB, BROAD_VINTAGE)
    parts = []
    for k in range(0, len(ids), batch):
        raw = load_panel(DB, LOAD_FROM, dt.date(2026, 12, 31), BROAD_VINTAGE, ids[k:k + batch])
        if not raw.empty:
            parts.append(signals(raw, START, END))
        print(f"survivors {min(k + batch, len(ids))} of {len(ids)}", flush=True)
    return pd.concat(parts, ignore_index=True)


def delisted_signals(divisor: float) -> pd.DataFrame:
    """The delisted sample's signals. A sampled file with no prices drops out, and the weight follows the files that
    load: 2,204 / 396 when four are empty (Juno's S05-P08 review, F5)."""
    global WEIGHT
    frames = [delisted_frame(p, divisor) for p in sorted(TIINGO.glob("*.json"))]
    frames = [f for f in frames if not f.empty]
    WEIGHT = POPULATION / max(len(frames), 1)
    return signals(pd.concat(frames, ignore_index=True), START, END) if frames else pd.DataFrame()


def summary(sig: pd.DataFrame, column: str) -> tuple[object, pd.DataFrame]:
    week = weekly_bias(sig, WEIGHT, column)
    return week_bootstrap(list(week["bias"])), week


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args(argv)
    prereg = hashlib.sha256(PREREG.read_bytes()).hexdigest()
    surv = survivor_signals()
    rows = []
    for label, divisor in (("primary, volume / 2.08", VOLUME_DIVISOR), ("volume not divided", 1.0)):
        dl = delisted_signals(divisor)
        sig = pd.concat([surv, dl], ignore_index=True)
        for column, exit_rule in (("net_last", "last close"), ("net_haircut", "last close x 0.70 below $1")):
            test, week = summary(sig, column)
            rows.append((label, exit_rule, test, week, dl["security_id"].nunique() if len(dl) else 0, len(dl)))
    lines = [f"# S05-P08 survivorship bias ({dt.datetime.now(dt.timezone.utc):%Y-%m-%d}, UTC)", "",
             f"Run by `scripts/run_survivorship.py`. Pre-registration: `docs/studies/SURVIVORSHIP_PREREG.md`, SHA-256 "
             f"`{prereg}`. Signals {START} to {END}; survivors: {surv['security_id'].nunique():,} stocks, "
             f"{len(surv):,} signals; each delisted stock weighs {WEIGHT:.2f}.", "",
             "Bias = survivors' mean net return per 20-session trade minus the mean with the delisted sample, per signal "
             "week; week-clustered 95% interval (bootstrap).", "",
             "| Volume scale | Delisting exit | Bias, pp per trade | 95% interval | Weeks | Weeks with a delisted "
             "signal | Delisted stocks signalled | Delisted signals |",
             "|---|---|---|---|---|---|---|---|"]
    for label, exit_rule, t, week, stocks, n in rows:
        lines.append(f"| {label} | {exit_rule} | {t.mean * 100:.3f} | {t.lo * 100:.3f} to {t.hi * 100:.3f} | {t.weeks} | "
                     f"{week['any_delisted'].mean():.0%} | {stocks} | {n:,} |")
    lines += ["", "**Caveats:** the delisted side uses Tiingo's dividend-adjusted prices and the survivors IBKR's "
              "price-only bars, so the bias shown is smaller than the true one (the prereg's conservative direction); "
              "the 0.70 haircut is from the literature, not tested here; split basis as in every VH report."]
    args.out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
