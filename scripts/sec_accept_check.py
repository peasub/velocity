"""Compare stored 8-K item 2.02 acceptance times with EDGAR's filing pages (S11-P05, Juno's review F1).

EDGAR's submissions JSON is 4-5 hours late for some filers (Apple's 8-K 0000320193-26-000018: the filing page says
16:30:28 New York time, the JSON 00:30:28 UTC the next day). For every company with stored earnings releases, this
reads the filing page of its newest and its oldest release and writes one CSV row per filing:

    cik, accession, filed, stored_utc, page_utc, offset_minutes

It only reads (``fundamentals.duckdb`` read-only, SEC over HTTPS at SecClient's pace) and resumes where a previous run
stopped. The rows decide how S11-P05 corrects release times; ``known_at`` stays as stored, because late is safe.

    .venv/bin/python scripts/sec_accept_check.py [--limit N]
    .venv/bin/python scripts/sec_accept_check.py --apply   # record each filer's class in fundamentals.duckdb

``--apply`` marks a filer shifted when every checked filing is 240 or 300 minutes late (the New York offset), and
not shifted when every one is on time. Anything else is printed and left unmarked (it keeps its stored times).
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from velocity.data.sources import sec  # noqa: E402

DATA = Path.home() / "velocity-data"
OUT = DATA / "sec" / "accept_check.csv"
FIELDS = ["cik", "accession", "filed", "stored_utc", "page_utc", "offset_minutes"]


def targets(db_path: Path) -> list[tuple[int, str, dt.date, dt.datetime]]:
    """(cik, accession, filed, stored known_at) for each company's newest and oldest earnings release."""
    import duckdb
    db = duckdb.connect(str(db_path), read_only=True)
    db.execute("SET TimeZone = 'UTC'")
    rows = db.execute("""
        SELECT cik, accession, filed, epoch_us(known_at) FROM (
            SELECT *, row_number() OVER (PARTITION BY cik ORDER BY known_at DESC) AS newest,
                      row_number() OVER (PARTITION BY cik ORDER BY known_at) AS oldest
            FROM sec_event WHERE kind = 'EARNINGS')
        WHERE newest = 1 OR oldest = 1 ORDER BY cik, filed""").fetchall()
    db.close()
    return [(int(c), a, f, dt.datetime.fromtimestamp(us / 1e6, dt.timezone.utc)) for c, a, f, us in rows]


def classify(rows: list[dict[str, str]]) -> tuple[dict[int, tuple[bool, str]], list[int]]:
    """Per filer: (shifted, evidence) when its checked filings agree; the rest are returned unclassified."""
    by: dict[int, list[dict[str, str]]] = {}
    for r in rows:
        by.setdefault(int(r["cik"]), []).append(r)
    out, odd = {}, []
    for cik, rs in by.items():
        offsets = {int(r["offset_minutes"]) for r in rs if r["offset_minutes"] != ""}
        evidence = ";".join(f"{r['accession']}:{r['offset_minutes']}" for r in rs)
        if offsets == {0}:
            out[cik] = (False, evidence)
        elif offsets and offsets <= {240, 300}:
            out[cik] = (True, evidence)
        else:
            odd.append(cik)
    return out, odd


def apply(now: dt.datetime) -> int:
    from velocity.data.fundamentals import FundamentalsStore
    with OUT.open(encoding="utf-8") as f:
        classes, odd = classify(list(csv.DictReader(f)))
    store = FundamentalsStore(str(DATA / "fundamentals.duckdb"))
    try:
        n = store.set_time_shifts((cik, shifted, now, ev) for cik, (shifted, ev) in classes.items())
    finally:
        store.close()
    shifted = sum(s for s, _ in classes.values())
    print(f"recorded {n} filers: {shifted} shifted, {n - shifted} on time; unclassified {len(odd)}: {odd[:20]}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--limit", type=int, default=0, help="stop after this many new pages (0: all)")
    ap.add_argument("--apply", action="store_true", help="record each filer's class in fundamentals.duckdb")
    args = ap.parse_args(argv)
    if args.apply:
        return apply(dt.datetime.now(dt.timezone.utc))
    done = set()
    if OUT.exists():
        with OUT.open(encoding="utf-8") as f:
            done = {row["accession"] for row in csv.DictReader(f)}
    todo = [t for t in targets(DATA / "fundamentals.duckdb") if t[1] not in done]
    if args.limit:
        todo = todo[:args.limit]
    OUT.parent.mkdir(parents=True, exist_ok=True)
    new_file = not OUT.exists()
    client = sec.SecClient(sec.user_agent())
    with OUT.open("a", newline="", encoding="utf-8") as f:
        out = csv.writer(f)
        if new_file:
            out.writerow(FIELDS)
        for n, (cik, accession, filed, stored) in enumerate(todo, 1):
            try:
                page = sec.index_accepted(client, cik, accession)
            except Exception as exc:  # one bad page never stops the run; it is retried next time
                print(f"{dt.datetime.now(dt.timezone.utc):%H:%M:%S} skip {cik} {accession}: {type(exc).__name__}")
                continue
            offset = "" if page is None else round((stored - page).total_seconds() / 60)
            out.writerow([cik, accession, filed, stored.isoformat(), page.isoformat() if page else "", offset])
            if n % 200 == 0:
                f.flush()
                print(f"{dt.datetime.now(dt.timezone.utc):%H:%M:%S} {n} of {len(todo)} pages")
    print(f"done: {len(todo)} pages; {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
