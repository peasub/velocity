#!/usr/bin/env python3
"""Earnings calendar: fetch it, keep it point in time, and show who reports soon (S11-P05; ADR-019).

    .venv/bin/python scripts/earnings_calendar.py --fetch            save today's Alpha Vantage calendar (one call)
    .venv/bin/python scripts/earnings_calendar.py --out docs/research/EARNINGS_WEEK_<date>.md

Each fetch is saved raw as ``~/velocity-data/earnings/av_calendar_<UTC stamp>.csv`` and never changed. The stamp in
the name is when Velocity learned those dates. The Alpha Vantage key is read from the macOS Keychain
(``velocity-alphavantage-key``) and never printed or written (the free tier allows 25 calls a day; this makes one).

The view lists the SI2601 US names (docs/research/UNIVERSE_CHECK_2026-10-12.csv) and the tickers of the active BOT DATA
runs. For each: the next release (scheduled, else estimated from SEC 8-K 2.02 times) and whether ADR-019's blackout
blocks a new entry decided at the last close.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import subprocess
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from velocity.data import earnings as er  # noqa: E402
from velocity.data.calendar import MarketCalendar  # noqa: E402
from velocity.data.fundamentals import FundamentalsStore  # noqa: E402

DATA = Path.home() / "velocity-data"
FOLDER = DATA / "earnings"
URL = "https://www.alphavantage.co/query?function=EARNINGS_CALENDAR&horizon=3month&apikey={key}"


def fetch(folder: Path) -> Path | None:
    key = subprocess.run(["security", "find-generic-password", "-s", "velocity-alphavantage-key", "-w"],
                         capture_output=True, text=True, check=False).stdout.strip()
    if not key:
        print("FAIL  no velocity-alphavantage-key in the Keychain")
        return None
    import ssl
    # The system's certificate store, as velocity.data.sources.sec uses: this Python has none of its own.
    ctx = ssl.create_default_context(cafile="/etc/ssl/cert.pem") if Path("/etc/ssl/cert.pem").exists() else None
    with urllib.request.urlopen(URL.format(key=key), timeout=60, context=ctx) as resp:  # noqa: S310 (fixed https URL)
        body = resp.read().decode("utf-8", errors="replace")
    got = dt.datetime.now(dt.timezone.utc)  # known from when the answer arrived, never before (S11-P05 review, F9)
    if not body.startswith("symbol,"):
        print("WARN  Alpha Vantage did not return the calendar (rate limit or error); nothing saved")
        return None
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"av_calendar_{got.strftime('%Y%m%dT%H%M%SZ')}.csv"
    path.write_text(body, encoding="utf-8")
    return path


def fetch_due(folder: Path, now: dt.datetime, hours: int = 20) -> bool:
    """True when no calendar was saved in the last ``hours`` (every local cycle asks; S11-P05 review, F4)."""
    stamps = [dt.datetime.strptime(p.stem.removeprefix("av_calendar_"), "%Y%m%dT%H%M%SZ").replace(tzinfo=dt.timezone.utc)
              for p in folder.glob("av_calendar_*.csv")]
    return not stamps or now - max(stamps) > dt.timedelta(hours=hours)


def saved_rows(folder: Path) -> list[er.Scheduled]:
    rows: list[er.Scheduled] = []
    for path in sorted(folder.glob("av_calendar_*.csv")):
        stamp = dt.datetime.strptime(path.stem.removeprefix("av_calendar_"), "%Y%m%dT%H%M%SZ")
        rows += er.parse_calendar(path.read_text(encoding="utf-8"), stamp.replace(tzinfo=dt.timezone.utc))
    return rows


def tickers(archive: Path = DATA / "botdata" / "archive") -> list[str]:
    """The SI2601 US names and the tickers of the archive's active runs. The archive is read the way the research
    provider reads it: each file with the time Velocity first had it, so a report generated after it arrived is refused
    and one with no first-seen record is not read (Juno's S06-P07 round-2 review, O3)."""
    names = {r["symbol"] for r in csv.DictReader((ROOT / "docs" / "research" / "UNIVERSE_CHECK_2026-10-12.csv").open())
             if r["status"] == "US"}
    try:
        from velocity.research import botdata as bd
        from velocity.research.provider import FileResearchProvider
        names |= {r.ticker for r in bd.active_runs(FileResearchProvider(archive).scan())[0].values()}
    except OSError:  # no archive on this machine: the SI2601 names still show
        pass
    return sorted(names)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--fetch", action="store_true")
    ap.add_argument("--fetch-if-due", action="store_true",
                    help="fetch only when the newest saved calendar is older than 20 hours (every local cycle runs it)")
    ap.add_argument("--out", type=Path)
    args = ap.parse_args(argv)
    if args.fetch or (args.fetch_if_due and fetch_due(FOLDER, dt.datetime.now(dt.timezone.utc))):
        saved = fetch(FOLDER)
        print(f"saved {saved}" if saved else "no calendar saved")
    now = dt.datetime.now(dt.timezone.utc)
    rows = saved_rows(FOLDER)
    cal = MarketCalendar("XNYS")
    decided = cal.last_closed_session(now)
    ciks: dict[str, int] = {}
    try:
        from velocity.data.sources import sec
        ciks = {t: c.cik for t, c in sec.companies(sec.SecClient(sec.user_agent())).items()}
    except Exception as exc:  # the estimate is a fallback; the scheduled dates still show
        print(f"WARN  SEC ticker list unavailable ({type(exc).__name__}); estimates skipped")
    store = FundamentalsStore(str(DATA / "fundamentals.duckdb"), read_only=True)
    lines = [f"# Earnings in the next weeks (as of the {decided} close)", "",
             "Point in time (S11-P05): scheduled dates come from Alpha Vantage's free calendar, counted from the moment "
             "Velocity fetched it; without one, the date is estimated from SEC 8-K 2.02 release times. ADR-019 blocks a "
             f"new entry when the release reacts within {er.EARNINGS_BLACKOUT_SESSIONS} sessions.", "",
             "| Stock | Next release | Source | Reacts on | Sessions away | New entry |", "|---|---|---|---|---|---|"]
    try:
        for t in tickers():
            releases = store.release_times(ciks[t], "EARNINGS", now) if t in ciks else []  # true times (F1)
            nxt = er.next_release(t, releases, rows, now, cal)
            answer = er.blackout(nxt, decided, cal)
            if nxt is None:  # ambiguity fails closed (S11-P05 review, F3); S11-P03 may size it down instead
                lines.append(f"| {t} | unknown | none | | | **blocked** (date unknown) |")
                continue
            away = len(cal.sessions(decided + dt.timedelta(days=1), nxt.reaction))
            lines.append(f"| {t} | {nxt.day} | {nxt.source.lower()} | {nxt.reaction} | {away} | "
                         f"{'**blocked**' if answer.blocks_entry else 'allowed'} |")
    finally:
        store.close()
    text = "\n".join(lines) + "\n"
    if args.out:
        args.out.write_text(text, encoding="utf-8")
        print(f"wrote {args.out}")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
