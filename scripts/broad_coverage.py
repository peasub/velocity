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
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from velocity.data.universe import MIN_DOLLAR_VOLUME_20D, MIN_PRICE  # noqa: E402  one definition per knob
from velocity.data.volume import TIER_START  # noqa: E402

DB = Path.home() / "velocity-data" / "broad.duckdb"
UNIVERSE = ROOT / "docs" / "research" / "BROAD_UNIVERSE_2026-10-12.csv"
LOAD_LOG = Path.home() / "velocity-data" / "logs" / "broad_universe.log"
GAP_DAYS = 31  # the same break as panel.SERIES_GAP_DAYS
ADJUSTED_HIGH = 10_000  # an adjusted close above this many dollars marks later reverse splits


def coverage(db: Any) -> dict[str, Any]:
    """The numbers of the report, from an open DuckDB connection with ``daily_bar``."""
    per = db.execute("""SELECT security_id, count(*) AS bars, min(session) AS first, max(session) AS last,
                               sum(CASE WHEN quality <> 'OK' THEN 1 ELSE 0 END) AS flagged, min(con_id) AS con_id
                        FROM daily_bar GROUP BY 1""").fetchall()
    gaps = db.execute(f"""SELECT count(DISTINCT security_id) FROM (
        SELECT security_id, session - lag(session) OVER (PARTITION BY security_id ORDER BY session) AS gap
        FROM daily_bar) WHERE gap > {GAP_DAYS}""").fetchone()[0]
    daily = db.execute(f"""
        WITH ok AS (SELECT security_id, session, CAST(close AS DOUBLE) AS close, volume,
                           strftime(session, '%Y-%m') AS ym, CAST(known_at AS DATE) AS pulled
                    FROM daily_bar WHERE quality = 'OK'),
        monthly AS (SELECT security_id, ym, avg(close) AS avg_close FROM ok GROUP BY 1, 2),
        pulls AS (  -- the round lot in force at each pull (velocity/data/volume.py; Juno's S08-P10 review, round 2)
            SELECT DISTINCT security_id, pulled,
                   CASE WHEN pulled < DATE '{TIER_START}' THEN NULL
                        WHEN month(pulled) BETWEEN 5 AND 10 THEN strftime(pulled, '%Y') || '-03'
                        WHEN month(pulled) >= 11 THEN strftime(pulled, '%Y') || '-09'
                        ELSE CAST(year(pulled) - 1 AS VARCHAR) || '-09' END AS eval_ym,
                   strftime(pulled, '%Y-%m') AS pull_ym
            FROM ok),
        lots AS (
            SELECT p.security_id, p.pulled,
                   CASE WHEN p.eval_ym IS NULL THEN 1.0 ELSE
                        CASE WHEN coalesce(max_by(m.avg_close, m.ym) FILTER (WHERE m.ym <= p.eval_ym),
                                           max_by(m.avg_close, m.ym) FILTER (WHERE m.ym <= p.pull_ym)) <= 250 THEN 1.0
                             WHEN coalesce(max_by(m.avg_close, m.ym) FILTER (WHERE m.ym <= p.eval_ym),
                                           max_by(m.avg_close, m.ym) FILTER (WHERE m.ym <= p.pull_ym)) <= 1000 THEN 0.4
                             WHEN coalesce(max_by(m.avg_close, m.ym) FILTER (WHERE m.ym <= p.eval_ym),
                                           max_by(m.avg_close, m.ym) FILTER (WHERE m.ym <= p.pull_ym)) <= 10000 THEN 0.1
                             ELSE 0.01 END END AS factor
            FROM pulls p JOIN monthly m USING (security_id) GROUP BY p.security_id, p.pulled, p.eval_ym),
        v AS (SELECT ok.security_id, ok.session, ok.close, ok.volume * l.factor AS shares
              FROM ok JOIN lots l USING (security_id, pulled)),
        d AS (
            SELECT security_id, session, close,
                   avg(close * shares) OVER w AS adv20, count(*) OVER w AS n
            FROM v
            WINDOW w AS (PARTITION BY security_id ORDER BY session ROWS BETWEEN 19 PRECEDING AND CURRENT ROW))
        SELECT session, count(*) AS listed,
               count(CASE WHEN n = 20 AND close >= {MIN_PRICE} AND adv20 >= {MIN_DOLLAR_VOLUME_20D} THEN 1 END) AS ok,
               count(CASE WHEN n = 20 AND close >= {MIN_PRICE} AND adv20 >= {MIN_DOLLAR_VOLUME_20D}
                          AND close > {ADJUSTED_HIGH} THEN 1 END) AS high_ok
        FROM d GROUP BY 1 ORDER BY 1""").fetchall()
    floor, by_year = [], {}
    for session, listed, ok, _ in daily:
        by_year.setdefault(session.year, []).append((session, listed, ok))
    for year, rows in sorted(by_year.items()):  # the year's last session most stocks have (a complete one)
        top = max(n for _, n, _ in rows)
        session, listed, ok = [r for r in rows if r[1] >= 0.9 * top][-1]
        floor.append((year, session, listed, ok))
    high = db.execute(f"""SELECT count(DISTINCT security_id) FROM daily_bar WHERE close > {ADJUSTED_HIGH}""").fetchone()[0]
    newest = max((x for _, _, _, x, _, _ in per), default=None)
    years = sorted(b / 252 for _, b, *_ in per)  # unrounded, so the 5- and 10-year counts are exact
    return {
        "stocks": len(per), "contracts": len({c for *_, c in per if c is not None}),
        "bars": sum(b for _, b, *_ in per), "flagged": sum(f for _, _, _, _, f, _ in per),
        "first": min((f for _, _, f, _, _, _ in per), default=None), "last": newest,
        "years": years, "with_bars": {sid for sid, *_ in per}, "floor": floor, "gaps": gaps,
        "high_days": sum(h for *_, h in daily), "high_stocks": high,
        "stale": sorted(sid for sid, _, _, last, _, _ in per if newest and (newest - last).days > 30),
    }


def load_log(path: Path) -> dict[str, Any]:
    """What the load log says: bars skipped as OUT_OF_RANGE, and symbols IBKR refused for lack of data permission."""
    if not path.exists():
        return {"out_of_range": None, "refused": set()}
    text = path.read_text(encoding="utf-8", errors="replace")
    ranges = [int(n) for n in re.findall(r"OUT_OF_RANGE=(\d+)", text)]
    refused = set(re.findall(r"No market data permissions for .*?symbol='([^']+)'", text))
    return {"out_of_range": (len(ranges), sum(ranges)), "refused": refused}


def _quantile(xs: list[float], q: float) -> float:
    return xs[min(len(xs) - 1, int(q * len(xs)))] if xs else 0.0


def report(c: dict[str, Any], universe: list[dict[str, str]], today: dt.date, log: dict[str, Any] | None = None) -> str:
    log = log or {"out_of_range": None, "refused": set()}
    listed = [r for r in universe if r.get("status") == "US"]
    missing = sorted(r["security_id"] for r in listed if r["security_id"] not in c["with_bars"])
    refused = [m for m in missing if m.split(":")[-1] in log["refused"]]
    kinds: dict[str, list[int]] = {}
    for r in listed:
        k = kinds.setdefault(r.get("type") or "?", [0, 0])
        k[0] += 1
        k[1] += r["security_id"] in c["with_bars"]
    ys = c["years"]
    oor = log["out_of_range"]
    lines = [
        f"# Broad universe price coverage ({today}, UTC)", "",
        "S08-P08 (ADR-013): every common stock, ADR and REIT listed on NYSE, NASDAQ, AMEX, ARCA or BATS in the Nasdaq "
        "Trader symbol directory on 2026-10-12 (rebuilt 2026-10-13) and resolved on IBKR paper, with up to 20 years of "
        "IBKR daily bars (read-only). Left out: symbols with a dotted class suffix (for example BRK.B) and IBKR stock "
        "types other than COMMON, ADR and REIT (for example ASML, MT, EPD). Written by `scripts/broad_coverage.py`.", "",
        "## Coverage", "",
        f"- **{c['stocks']:,} stocks with history** of {len(listed):,} listed, {c['contracts']:,} IBKR contracts: a "
        "renamed stock can appear under both tickers (MIMI and AXNX, SKK and RNTZ), and the studies count it once "
        f"(`velocity/studies/vh.py`). {c['bars']:,} daily bars from {c['first']} to {c['last']}.",
        f"- History, counted in bars (252 a year): median {_quantile(ys, 0.5):.1f} years, 10th percentile "
        f"{_quantile(ys, 0.1):.1f}, 90th {_quantile(ys, 0.9):.1f}; {sum(y >= 5 for y in ys):,} stocks have 5 years or more, "
        f"{sum(y >= 10 for y in ys):,} have 10 or more.",
        f"- {c['gaps']} stocks have a break of more than {GAP_DAYS} days in their bars (TEVA has none from 2012 to "
        "2026); the studies start a new series after each break (`panel.split_series`).",
        f"- Bars flagged by the quality gate (SUSPECT): {c['flagged']:,}; the studies read only `OK` bars."
        + (f" Skipped at load as OUT_OF_RANGE: {oor[1]:,} bars of {oor[0]} stocks." if oor else ""),
        f"- Listed but without any bar: {len(missing)}"
        + (f" ({', '.join(missing)})" if missing else "")
        + (f"; IBKR refused {len(refused)} of them for lack of market-data permission (load log)." if missing else "."),
        f"- Stocks whose last bar is more than 30 days before {c['last']}: {len(c['stale'])}"
        + (f" ({', '.join(c['stale'][:20])}{', …' if len(c['stale']) > 20 else ''})." if c["stale"] else "."), "",
        "| Type | Listed | With bars |", "|---|---|---|",
        *[f"| {k} | {n:,} | {w:,} |" for k, (n, w) in sorted(kinds.items())], "",
        "## Liquidity floor, point in time", "",
        f"Eligible = close at least ${MIN_PRICE} and 20-session average dollar volume at least "
        f"${int(MIN_DOLLAR_VOLUME_20D):,} (ADR-009; knobs `liquidity_min_price`, `liquidity_min_dollar_volume_20d`), "
        "from the 20 sessions up to each year's last complete session (the last one at least 90% of that year's "
        "stocks have). `velocity/studies/panel.py` applies the same floor on every day.", "",
        "**Volume caveat (S08-P10):** IBKR counts round lots and leaves out odd lots. Since November 2025 a round lot "
        "is 100, 40, 10 or 1 shares by price, so volume is read with each session's tier (`velocity/data/volume.py`). "
        "On a 48-stock sample the consolidated tape was then a median 2.1 times IBKR's count (interquartile range 1.5 "
        "to 2.3), so the $5M floor below is stricter than $5M of consolidated volume, roughly $10M "
        "(`docs/research/VOLUME_UNITS_2026-10-14.md`).",
        "",
        "| Year | Session | Stocks with a bar | Eligible |", "|---|---|---|---|",
        *[f"| {y} | {s} | {n:,} | {e:,} |" for y, s, n, e in c["floor"]], "",
        "## Caveats (state them beside every result)", "",
        "- **Membership is point in time only within the 20-session window.** Two inputs are known only later: the "
        "stock being listed in October 2026 (survivorship, below), and prices adjusted for later splits.",
        "- **Survivorship bias:** the universe is the stocks listed on 2026-10-12. Companies that delisted before then "
        "are missing, so early years hold only the survivors (fewer stocks above, and better ones). S05-P08 measures "
        "the bias with SEC Form 25 delistings.",
        f"- **Split basis:** IBKR's history is split-adjusted, so the $5 floor reads adjusted closes, not the price "
        f"traded that day (ADR-001's caveat). After later reverse splits, {c['high_days']:,} eligible stock-days sit at "
        f"adjusted closes above ${ADJUSTED_HIGH:,} ({c['high_stocks']} stocks have such closes); FCEL is eligible on "
        "2010-12-31 at an adjusted $9,987. Such days pass the floor though the stock traded far lower.",
        "- **Vintage:** the bars were loaded from 2026-10-12 to 2026-10-14 00:35 UTC; earlier versions were never "
        "recorded, so a backtest passes `panel.BROAD_VINTAGE` (01:00 UTC) as its vintage, and a vintage that hides any "
        "stock is refused.",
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
    text = report(c, universe, dt.datetime.now(dt.timezone.utc).date(), load_log(LOAD_LOG))
    if args.out:
        args.out.write_text(text, encoding="utf-8")
        print(f"wrote {args.out}")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
