"""Point-in-time history of SI2601-family runs (S06-P04; RI-4 to RI-6).

A past run counts from the moment it was published, never from the time its analysis says it was made:
- ``known_at`` is the file's creation time in Drive, the earliest proof that the report existed. Without a
  Drive record it is Velocity's own first-seen time;
- a Drive time belongs to the bytes Drive listed, not to a file name: ``published`` builds the provider's map from
  the listing, and the provider applies a time only to a file of the listed size (and SHA-256, once a listing gives
  it; Juno's S06-P04 review, must-fix 1);
- a run feeds the first close at or after its ``known_at`` (``first_decision``), never the close before it: the
  engine decides at the close and trades at the next open (Juno's S06-P04 review, must-fix 2);
- a run's scores stay as published: the past is never re-scored;
- gaps are listed: weeks without a run, same-day reruns, slow publication and clock errors.
"""

from __future__ import annotations

import csv
import datetime as dt
import io
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Iterable, Mapping

from velocity.data.bars import as_utc
from velocity.research import botdata as bd

if TYPE_CHECKING:
    from velocity.data.calendar import MarketCalendar

SLOW_PUBLISH_MINUTES = 60
_SHA256 = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True)
class DriveTime:
    """When one file reached Drive, and the bytes Drive listed it with (Juno's S06-P04 review, must-fix 1). The time
    applies only to a file of that size (and SHA-256, when the listing gives one): a file changed or replaced under the
    same name gets no Drive time and counts from the mirror's first-seen record, which is later."""

    created: dt.datetime
    size: int | None = None
    sha256: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "created", as_utc(self.created, "created"))  # a naive time is refused (ADR-008)
        if self.size is None and self.sha256 is None:
            raise ValueError("a Drive time needs the listed file's size or SHA-256: it applies only to those bytes")
        if self.size is not None and (isinstance(self.size, bool) or not isinstance(self.size, int) or self.size < 0):
            raise ValueError(f"size must be a whole number of bytes, got {self.size!r}")
        if self.sha256 is not None and not (isinstance(self.sha256, str) and _SHA256.fullmatch(self.sha256)):
            raise ValueError(f"sha256 must be 64 lower-case hex digits, got {self.sha256!r}")

    def mismatch(self, size: int, sha256: str) -> str | None:
        """None when a file of ``size`` bytes with this ``sha256`` is the one Drive listed, else what differs."""
        if self.size is not None and size != self.size:
            return f"{size} bytes, but Drive listed {self.size}"
        if self.sha256 is not None and sha256 != self.sha256:
            return f"SHA-256 {sha256[:8]}…, but Drive listed {self.sha256[:8]}…"
        return None


def _unique(files: Iterable[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    """The manifest entries, refusing a name listed twice: Drive allows it, and a time could then belong to either."""
    entries, names = list(files), set()
    for entry in entries:
        name = str(entry["name"])
        if name in names:
            raise ValueError(f"{name} is listed twice: its Drive time could belong to either file")
        names.add(name)
    return entries


def published(files: Iterable[Mapping[str, Any]]) -> dict[str, DriveTime]:
    """File name -> its ``DriveTime``, for ``FileResearchProvider(published=...)``: the one way to build that map,
    never by hand. Refuses (ValueError) a name listed twice, a Drive time that is missing or has no zone, and an
    entry with neither the file's size nor its SHA-256."""
    out: dict[str, DriveTime] = {}
    for entry in _unique(files):
        name = str(entry["name"])
        created = bd.parse_time(entry.get("created_time"))
        if created is None:
            raise ValueError(f"{name}: created_time {entry.get('created_time')!r} is not a time with a zone")
        out[name] = DriveTime(created, entry.get("size"), entry.get("sha256"))
    return out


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
    as_of = as_utc(as_of, "as_of")
    return [r for r in rows if r.known_at <= as_of]


def first_decision(known_at: dt.datetime, calendar: MarketCalendar) -> dt.date:
    """The first session whose close a run known at ``known_at`` can feed: the first close at or after ``known_at``,
    never the close before it (Juno's S06-P04 review, must-fix 2). This is the engine's own timing: it decides at
    each close, asking the research view at that instant, and trades at the next session's open
    (``calendar.next_session``). So a run that reached Drive during a session feeds that day's close; one that
    arrived after the close feeds the next session's. A naive time is refused (ADR-008)."""
    known_at = as_utc(known_at, "known_at")
    day = known_at.date() - dt.timedelta(days=1)  # a session's close falls on its own date or later in UTC
    while not (calendar.is_session(day) and calendar.close_utc(day) >= known_at):
        day += dt.timedelta(days=1)
    return day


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
