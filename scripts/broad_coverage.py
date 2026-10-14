"""Coverage of the broad research universe's price store (S08-P08; ADR-013).

Reads ``broad.duckdb`` read-only and writes a dated Markdown report: which listed stocks have history, how much, the
bars flagged SUSPECT, and how many stocks pass the liquidity floor (ADR-009: close >= $5 and 20-session average dollar
volume >= $5M) at each year's last session. The floor uses only the 20 sessions up to that day, so membership on a past
day uses only data known that day (the price itself, as loaded later; see the caveats).

    .venv/bin/python scripts/broad_coverage.py [--out docs/research/BROAD_COVERAGE_<date>.md]
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from velocity.data.universe import MIN_DOLLAR_VOLUME_20D, MIN_PRICE  # noqa: E402  one definition per knob

DB = Path.home() / "velocity-data" / "broad.duckdb"
UNIVERSE = ROOT / "docs" / "research" / "BROAD_UNIVERSE_2026-10-12.csv"


def coverage(db: Any) -> dict[str, Any]:
    """The numbers of the report, from an open DuckDB connection with ``daily_bar``."""
    per = db.execute("""SELECT security_id, count(*) AS bars, min(session) AS first, max(session) AS last,
                               sum(CASE WHEN quality <> 'OK' THEN 1 ELSE 0 END) AS flagged
                        FROM daily_bar GROUP BY 1""").fetchall()
    floor = db.execute(f"""
        WITH d AS (
            SELECT security_id, session, close,
                   avg(close * volume) OVER w AS adv20, count(*) OVER w AS n
            FROM daily_bar
            WINDOW w AS (PARTITION BY security_id ORDER BY session ROWS BETWEEN 19 PRECEDING AND CURRENT ROW)),
        ends AS (SELECT year(session) AS y, max(session) AS s FROM daily_bar GROUP BY 1)
        SELECT e.y, count(DISTINCT d.security_id) AS listed,
               count(DISTINCT CASE WHEN d.n = 20 AND d.close >= {MIN_PRICE} AND d.adv20 >= {MIN_DOLLAR_VOLUME_20D}
                                   THEN d.security_id END) AS eligible
        FROM ends e JOIN d ON d.session = e.s GROUP BY 1 ORDER BY 1""").fetchall()
    years = sorted(round((last - first).days / 365.25, 1) for _, _, first, last, _ in per)
    return {
        "stocks": len(per), "bars": sum(b for _, b, *_ in per), "flagged": sum(f for *_, f in per),
        "first": min(f for _, _, f, _, _ in per) if per else None, "last": max(x for _, _, _, x, _ in per) if per else None,
        "years": years, "with_bars": {s for s, *_ in per}, "floor": floor,
    }


def _quantile(xs: list[float], q: float) -> float:
    return xs[min(len(xs) - 1, int(q * len(xs)))] if xs else 0.0


def report(c: dict[str, Any], universe: list[dict[str, str]], today: dt.date) -> str:
    listed = [r for r in universe if r.get("status") == "US"]
    missing = sorted(r["security_id"] for r in listed if r["security_id"] not in c["with_bars"])
    kinds: dict[str, list[int]] = {}
    for r in listed:
        k = kinds.setdefault(r.get("type") or "?", [0, 0])
        k[0] += 1
        k[1] += r["security_id"] in c["with_bars"]
    ys = c["years"]
    lines = [
        f"# Broad universe price coverage ({today})", "",
        "S08-P08 (ADR-013): every current US-listed common stock, ADR and REIT from the Nasdaq symbol directory, with "
        "up to 20 years of IBKR daily bars (paper account, read-only). Written by `scripts/broad_coverage.py`.", "",
        "## Coverage", "",
        f"- **{c['stocks']:,} stocks with history** of {len(listed):,} listed; {c['bars']:,} daily bars from {c['first']} "
        f"to {c['last']}.",
        f"- History length in years: median {_quantile(ys, 0.5)}, 10th percentile {_quantile(ys, 0.1)}, 90th "
        f"{_quantile(ys, 0.9)}; {sum(y >= 5 for y in ys):,} stocks have 5 years or more, {sum(y >= 10 for y in ys):,} "
        f"have 10 or more.",
        f"- Bars flagged by the quality gate (SUSPECT): {c['flagged']:,}. Bars outside the price range the store holds "
        "were skipped at load (OUT_OF_RANGE).",
        f"- Listed but without any bar: {len(missing)} ({', '.join(missing[:15])}{', …' if len(missing) > 15 else ''}). "
        "Most lack IBKR data permission or have no history yet.", "",
        "| Type | Listed | With bars |", "|---|---|---|",
        *[f"| {k} | {n:,} | {w:,} |" for k, (n, w) in sorted(kinds.items())], "",
        "## Liquidity floor, point in time", "",
        f"Eligible = close at least ${MIN_PRICE} and 20-session average dollar volume at least "
        f"${int(MIN_DOLLAR_VOLUME_20D):,} (ADR-009; knobs `liquidity_min_price`, `liquidity_min_dollar_volume_20d`), "
        "from the 20 sessions up to each year's last session. `velocity/studies/panel.py` applies the same floor on "
        "every day.", "",
        "**Volume caveat (S08-P10):** IBKR sends volume in round lots of 100; the store holds shares since the "
        "2026-10-14 conversion. IBKR's count still differs from the consolidated tape: on 20 stocks Nasdaq's share "
        "volume was 0.6 to 2.3 times IBKR's, so the floor is a rough line (`docs/research/VOLUME_UNITS_2026-10-14.md`).",
        "",
        "| Year | Stocks with a bar that day | Eligible |", "|---|---|---|",
        *[f"| {y} | {n:,} | {e:,} |" for y, n, e in c["floor"]], "",
        "The last row is the year so far, on the newest session in the store. The load ran from 2026-10-12 to "
        "2026-10-14, so only the stocks loaded last have a bar on that session.", "",
        "## Caveats (state them beside every result)", "",
        "- **Survivorship bias:** the universe is the stocks listed on 2026-10-12. Companies that delisted before then "
        "are missing, so early years hold only the survivors (fewer stocks above, and better ones). S05-P08 measures "
        "the bias with SEC Form 25 delistings.",
        "- **Split basis:** IBKR's history is split-adjusted, so the $5 floor reads adjusted closes, not the price "
        "traded that day (ADR-001's caveat).",
        "- **Vintage:** the bars were loaded on 2026-10-12 to 2026-10-14; earlier versions were never recorded, so a "
        "backtest passes the load time as its vintage (ARCHITECTURE §4.4).",
    ]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", type=Path)
    args = ap.parse_args(argv)
    import duckdb
    db = duckdb.connect(str(DB), read_only=True)
    try:
        c = coverage(db)
    finally:
        db.close()
    with UNIVERSE.open(encoding="utf-8") as f:
        universe = list(csv.DictReader(f))
    text = report(c, universe, dt.date.today())
    if args.out:
        args.out.write_text(text, encoding="utf-8")
        print(f"wrote {args.out}")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
