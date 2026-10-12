"""Point-in-time history of SI2601-family runs (S06-P04; RI-4 to RI-6).

A past run counts from the moment it was published, never from the time its analysis says it was made:
- ``known_at`` is the file's creation time in Drive, the earliest proof that the report existed. Without a
  Drive record it is Velocity's own first-seen time;
- a run's scores stay as published: the past is never re-scored;
- gaps are listed: weeks without a run, same-day reruns, slow publication and clock errors.
"""

from __future__ import annotations

import csv
import datetime as dt
import io
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Mapping

from velocity.research import botdata as bd

SLOW_PUBLISH_MINUTES = 60


@dataclass(frozen=True)
class HistoryRow:
    file_name: str
    ticker: str
    framework: str
    version: str | None
    generated_at: dt.datetime
    known_at: dt.datetime
    known_from: str  # "drive_created" or "velocity_seen"
    lag_minutes: int
    rerun_of: str | None  # the earlier file for the same ticker and framework on the same UTC day
    flags: tuple[str, ...]  # CLOCK_ERROR (known before generated), SLOW_PUBLISH
    drive_id: str | None
    size: int | None


def load_manifest(path: Path) -> list[dict[str, Any]]:
    return json.loads(Path(path).read_text(encoding="utf-8"))["files"]


def history(files: Iterable[Mapping[str, Any]], reports: Mapping[str, bd.Report] | None = None) -> list[HistoryRow]:
    """One row per run file, oldest first. ``files`` are manifest entries (name, created_time, drive_id, size);
    ``reports`` (by file name) give the content's own clock when the file itself has been read."""
    reports = reports or {}
    rows: list[HistoryRow] = []
    for entry in files:
        name = str(entry["name"])
        parsed = bd.parse_name(name)
        report = reports.get(name)
        generated = (report.generated_at if report and report.generated_at else parsed.stamp if parsed else None)
        if generated is None:
            continue  # neither the name nor the content gives a time: not a run file
        created = bd.parse_time(entry.get("created_time"))
        if created is not None:
            known, source = created, "drive_created"
        elif report is not None and report.known_at is not None:
            known, source = report.known_at, "velocity_seen"
        else:
            continue
        lag = int((known - generated).total_seconds() // 60)
        flags = tuple(flag for flag, on in (("CLOCK_ERROR", known < generated),
                                            ("SLOW_PUBLISH", lag > SLOW_PUBLISH_MINUTES)) if on)
        ticker = report.ticker if report and report.ticker else parsed.ticker if parsed else "?"
        framework = report.framework if report and report.framework else parsed.framework if parsed else "?"
        rows.append(HistoryRow(name, ticker, framework, parsed.version if parsed else None, generated, known, source,
                               lag, None, flags, entry.get("drive_id"), entry.get("size")))
    rows.sort(key=lambda r: (r.known_at, r.file_name))
    marked: list[HistoryRow] = []
    for i, row in enumerate(rows):
        earlier = next((r for r in reversed(rows[:i]) if (r.ticker, r.framework) == (row.ticker, row.framework)
                        and r.generated_at.date() == row.generated_at.date()), None)
        marked.append(row if earlier is None else HistoryRow(**{**row.__dict__, "rerun_of": earlier.file_name}))
    return marked


def weeks_without_runs(rows: list[HistoryRow], start: dt.date, end: dt.date) -> list[str]:
    """ISO weeks (YYYY-Www) between start and end in which no run was published."""
    seen = {f"{r.known_at.isocalendar().year}-W{r.known_at.isocalendar().week:02d}" for r in rows}
    out, day = [], start - dt.timedelta(days=start.weekday())
    while day <= end:
        week = f"{day.isocalendar().year}-W{day.isocalendar().week:02d}"
        if week not in seen:
            out.append(week)
        day += dt.timedelta(days=7)
    return out


def known_by(rows: list[HistoryRow], as_of: dt.datetime) -> list[HistoryRow]:
    """The runs a decision at ``as_of`` may use: published at or before that moment."""
    from velocity.data.bars import as_utc
    as_of = as_utc(as_of, "as_of")
    return [r for r in rows if r.known_at <= as_of]


def to_csv(rows: list[HistoryRow]) -> str:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(["file_name", "ticker", "framework", "version", "generated_at_utc", "known_at_utc", "known_from",
                     "lag_minutes", "rerun_of", "flags", "drive_id", "size"])
    for r in rows:
        writer.writerow([r.file_name, r.ticker, r.framework, r.version or "", bd_stamp(r.generated_at),
                         bd_stamp(r.known_at), r.known_from, r.lag_minutes, r.rerun_of or "", " ".join(r.flags),
                         r.drive_id or "", r.size if r.size is not None else ""])
    return out.getvalue()


def bd_stamp(at: dt.datetime) -> str:
    return at.astimezone(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
