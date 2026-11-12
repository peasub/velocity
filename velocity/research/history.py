"""Point-in-time history of SI2601-family runs (S06-P04; RI-4 to RI-6).

A past run counts from the moment it reached Drive, never from the time its analysis says it was made:
- ``known_at`` is the file's creation time in Drive, the earliest proof that the report existed (Velocity's own copy
  comes later, through the mirror). A file that is not the bytes Drive listed counts from the mirror's first-seen
  record instead (``velocity_seen``);
- a Drive time belongs to the bytes Drive listed, not to a file name: ``published`` builds the provider's map from
  the listing, and the provider applies a time only to a file of the listed size (and SHA-256, once a listing gives
  it; Juno's S06-P04 review, must-fix 1);
- a run feeds the first close at or after its ``known_at`` (``first_decision``), never the close before it: the
  engine decides at the close and trades at the next open (must-fix 2);
- **one point-in-time path:** replays and decisions read research only through ``FileResearchProvider``
  (``ResearchView`` in the engine), given ``published``. The table describes the runs; it is not a second way into
  the past (should-fix 4). With ``reports`` from the provider's own scan, each row carries the contract result the
  provider gives, and its clock-error flag is the provider's rule (``botdata.clock_error``);
- a run's scores stay as published: the past is never re-scored;
- gaps are listed: weeks without a run, same-day reruns, slow publication and clock errors, by New York dates. Every
  manifest entry is a row or an exclusion with its reason: nothing is dropped silently (should-fix 5).
"""

from __future__ import annotations

import csv
import datetime as dt
import io
import json
import logging
import re
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any, Iterable, Mapping
from zoneinfo import ZoneInfo

from velocity.data.bars import as_utc
from velocity.research import botdata as bd

if TYPE_CHECKING:
    from velocity.data.calendar import MarketCalendar

log = logging.getLogger(__name__)

SLOW_PUBLISH_MINUTES = 60
NEW_YORK = ZoneInfo("America/New_York")  # trading-day ideas (reruns, weeks) use the exchange's dates, not UTC's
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


def unique_entries(files: Iterable[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    """The manifest entries, refusing a name listed twice: Drive allows it, and a time could then belong to either."""
    entries, names = list(files), set()
    for entry in entries:
        name = str(entry["name"])
        if name in names:
            raise ValueError(f"{name} is listed twice: its Drive time could belong to either file")
        names.add(name)
    return entries


def listed_size(value: Any) -> Any:
    """Drive's API gives a size as a string of digits (int64 in JSON), and a listing saved as received keeps it."""
    return int(value) if isinstance(value, str) and value.isascii() and value.isdigit() else value


def _bytes_listed_from(entry: Mapping[str, Any], created: dt.datetime) -> dt.datetime:
    """``created``, or the entry's ``modified_time`` when that is later (ValueError when it is not a time with a zone)."""
    if (text := entry.get("modified_time")) is None:
        return created
    modified = bd.parse_time(text)
    if modified is None:
        raise ValueError(f"modified_time {text!r} is not a time with a zone")
    return max(created, modified)  # Drive keeps createdTime when a file is corrected in place


def published(files: Iterable[Mapping[str, Any]], skipped: list[Excluded] | None = None) -> dict[str, DriveTime]:
    """File name -> its ``DriveTime``, for ``FileResearchProvider(published=...)``: the one way to build that map,
    never by hand. A name listed twice is always refused (ValueError). So is an entry whose Drive time is missing or
    has no zone, or that gives neither the file's size nor its SHA-256; with ``skipped`` such an entry is appended
    there with its reason instead (UNUSABLE_LISTING), so a report over a whole listing goes on, and its file counts
    from the mirror's record.

    An entry may also give ``modified_time`` (Drive's ``modifiedTime``, S06-P09; Juno's S06-P02 review, O2). Drive keeps
    ``createdTime`` when a file is corrected in place and a listing shows the newest version's bytes, so those bytes
    existed only from ``modifiedTime``: the time used is the later of the two. A ``modified_time`` without a zone is
    refused like ``created_time``."""
    out: dict[str, DriveTime] = {}
    for entry in unique_entries(files):
        name = str(entry["name"])
        try:
            created = bd.parse_time(entry.get("created_time"))
            if created is None:
                raise ValueError(f"created_time {entry.get('created_time')!r} is not a time with a zone")
            created = _bytes_listed_from(entry, created)
            out[name] = DriveTime(created, listed_size(entry.get("size")), entry.get("sha256"))
        except ValueError as exc:
            if skipped is None:
                raise ValueError(f"{name}: {exc}") from None
            skipped.append(Excluded(name, "UNUSABLE_LISTING", str(exc)))
    return out


@dataclass(frozen=True)
class HistoryRow:
    file_name: str
    ticker: str
    framework: str
    version: str | None
    generated_at: dt.datetime
    known_at: dt.datetime
    known_from: str  # "drive_created", "drive_modified" (the later modified_time set the time), or "velocity_seen": the
    # mirror's record (not the listed bytes, or no Drive time)
    lag_minutes: int  # whole minutes from generated_at to known_at, rounded down; for reading only (flags use the time)
    rerun_of: str | None  # the run generated just before it for the same ticker and framework on the same New York date
    flags: tuple[str, ...]  # CLOCK_ERROR, SLOW_PUBLISH, DRIVE_MISMATCH (see ``history``)
    drive_id: str | None
    size: int | None
    sha256: str | None = None  # this and the next two only when the file was read (``reports``)
    ok: bool | None = None  # the contract result, as the provider reads the file
    errors: tuple[str, ...] = ()  # the error codes that reject it


@dataclass(frozen=True)
class Excluded:
    """A manifest entry that gives no row, and why (Juno's S06-P04 review, should-fix 5)."""

    file_name: str
    reason: str  # NOT_A_RUN, NO_DRIVE_TIME, BAD_DRIVE_TIME, NOT_DATED (history); UNUSABLE_LISTING (published)
    detail: str


def load_manifest(path: Path) -> list[dict[str, Any]]:
    return json.loads(Path(path).read_text(encoding="utf-8"))["files"]


def ny_date(at: dt.datetime) -> dt.date:
    """The New York date of a UTC time."""
    return at.astimezone(NEW_YORK).date()


def history(files: Iterable[Mapping[str, Any]], reports: Mapping[str, bd.Report] | None = None,
            excluded: list[Excluded] | None = None, undated: Iterable[str] = ()) -> list[HistoryRow]:
    """One row per run file, in upload order (by ``known_at``). ``files`` are manifest entries (name, created_time,
    drive_id, size); a name listed twice is refused (ValueError), as in ``published``.

    ``reports`` (by file name) are the files as ``FileResearchProvider.scan`` read them, each with the provider's
    ``known_at``: its Drive time when the bytes are the listed ones, else the mirror's first-seen record. A row then
    takes the content's clock, ticker and framework, its SHA-256 and the contract result (``ok``, ``errors``).
    ``undated`` names listed files the provider found in its folder but gave no time (not the listed bytes and no
    first-seen record) or could not read: they are excluded as NOT_DATED, never given the Drive time.

    Flags: CLOCK_ERROR when the run was generated more than ``botdata.CLOCK_TOLERANCE_MINUTES`` after it was known
    (``botdata.clock_error``, the provider's rule); SLOW_PUBLISH when it reached Drive more than
    ``SLOW_PUBLISH_MINUTES`` after it was generated; DRIVE_MISMATCH when the file read is not the bytes Drive listed,
    so it counts from the mirror's record. An entry that gives no row is logged and, when ``excluded`` is given,
    appended to it with its reason."""
    reports, undated = reports or {}, set(undated)
    rows: list[HistoryRow] = []

    def skip(name: str, reason: str, detail: str) -> None:
        log.log(logging.INFO if reason == "NOT_A_RUN" else logging.WARNING, "run history: %s left out, %s: %s",
                name, reason, detail)
        if excluded is not None:
            excluded.append(Excluded(name, reason, detail))

    for entry in unique_entries(files):
        name = str(entry["name"])
        parsed = bd.parse_name(name)
        report = reports.get(name)
        if report is not None and report.known_at is None:
            raise ValueError(f"{name}: read the files with FileResearchProvider.scan, which gives each its known_at")
        generated = report.generated_at if report and report.generated_at else parsed.stamp if parsed else None
        if generated is None:
            skip(name, "NOT_A_RUN", "neither its name nor its content gives the run's time")
            continue
        if name in undated:
            skip(name, "NOT_DATED", "in the folder, but the provider gave it no time (not the listed bytes and no "
                                    "first-seen record) or could not read it")
            continue
        listed = entry.get("created_time")
        drive = created = bd.parse_time(listed)
        if drive is not None and entry.get("modified_time") is not None:
            try:
                drive = _bytes_listed_from(entry, drive)  # the same time ``published`` gives the provider
            except ValueError:
                drive = None
        known = report.known_at if report is not None else drive
        if known is None:
            skip(name, "NO_DRIVE_TIME" if listed in (None, "") else "BAD_DRIVE_TIME",
                 f"created_time {listed!r} (or its modified_time) is not a time with a zone, and the file was not read")
            continue
        flags = tuple(flag for flag, on in (
            ("CLOCK_ERROR", bd.clock_error(generated, known)),
            ("SLOW_PUBLISH", known - generated > dt.timedelta(minutes=SLOW_PUBLISH_MINUTES)),
            ("DRIVE_MISMATCH", drive is not None and known != drive)) if on)
        rows.append(HistoryRow(
            file_name=name,
            ticker=report.ticker if report and report.ticker else parsed.ticker if parsed else "?",
            framework=report.framework if report and report.framework else parsed.framework if parsed else "?",
            version=parsed.version if parsed else None, generated_at=generated, known_at=known,
            known_from=("velocity_seen" if known != drive else "drive_created" if drive == created else "drive_modified"),
            lag_minutes=int((known - generated).total_seconds() // 60), rerun_of=None, flags=flags,
            drive_id=entry.get("drive_id"), size=listed_size(entry.get("size")),
            sha256=report.sha256 if report else None, ok=report.ok if report else None,
            errors=tuple(sorted({i.code for i in report.issues if i.error})) if report else ()))
    rows.sort(key=lambda r: (r.known_at, r.file_name))
    rerun_of: dict[str, str] = {}
    latest: dict[tuple[str, str, dt.date], str] = {}
    for row in sorted(rows, key=lambda r: (r.generated_at, r.file_name)):  # reruns follow generation order
        key = (row.ticker, row.framework, ny_date(row.generated_at))
        if key in latest:
            rerun_of[row.file_name] = latest[key]
        latest[key] = row.file_name
    return [replace(row, rerun_of=rerun_of.get(row.file_name)) for row in rows]


def _week(day: dt.date) -> str:
    year, week, _ = day.isocalendar()
    return f"{year}-W{week:02d}"


def weeks_without_runs(rows: list[HistoryRow], start: dt.date, end: dt.date) -> list[str]:
    """ISO weeks (YYYY-Www) from the week of ``start`` to the week of ``end`` in which no run reached Drive, by New
    York dates: two Sunday-evening uploads fall in one week."""
    seen = {_week(ny_date(r.known_at)) for r in rows}
    out, day = [], start - dt.timedelta(days=start.weekday())
    while day <= end:
        if _week(day) not in seen:
            out.append(_week(day))
        day += dt.timedelta(days=7)
    return out


def known_by(rows: list[HistoryRow], as_of: dt.datetime) -> list[HistoryRow]:
    """The files published at or before ``as_of``: not the runs a decision may use. They include superseded reruns,
    files the contract rejects and clock errors. Decisions and replays read research only through
    ``FileResearchProvider`` (``ResearchView`` in the engine); a study maps a run to the close it can feed with
    ``first_decision`` (Juno's S06-P04 review, should-fix 4)."""
    as_of = as_utc(as_of, "as_of")
    return [r for r in rows if r.known_at <= as_of]


def first_decision(known_at: dt.datetime, calendar: MarketCalendar,
                   generated_at: dt.datetime | None = None) -> dt.date:
    """The first session whose close a run known at ``known_at`` can feed: the first close at or after ``known_at``,
    never the close before it (Juno's S06-P04 review, must-fix 2). This is the engine's own timing: it decides at
    each close, asking the research view at that instant, and trades at the next session's open
    (``calendar.next_session``). So a run that reached Drive during a session feeds that day's close; one that
    arrived after the close feeds the next session's.

    ``generated_at``, when known, bounds it too: the provider serves a run only once its generated time has also
    passed, and a report may be generated up to ``CLOCK_TOLERANCE_MINUTES`` after it was known without being a clock
    error. A naive time is refused (ADR-008); a time outside the calendar's range raises ValueError."""
    known_at = as_utc(known_at, "known_at")
    if generated_at is not None:
        known_at = max(known_at, as_utc(generated_at, "generated_at"))
    day = known_at.date() - dt.timedelta(days=1)  # a session's close falls on its own date or later in UTC
    while not (calendar.is_session(day) and calendar.close_utc(day) >= known_at):
        day += dt.timedelta(days=1)
    return day


def to_csv(rows: list[HistoryRow]) -> str:
    """The table, times to the precision given (never rounded toward early; nit 9). ``contract`` is ok or rejected
    when the file was read, else empty."""
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(["file_name", "ticker", "framework", "version", "generated_at_utc", "known_at_utc", "known_from",
                     "lag_minutes", "rerun_of", "flags", "drive_id", "size", "sha256", "contract", "errors"])
    for r in rows:
        writer.writerow([r.file_name, r.ticker, r.framework, r.version or "", utc_stamp(r.generated_at),
                         utc_stamp(r.known_at), r.known_from, r.lag_minutes, r.rerun_of or "", " ".join(r.flags),
                         r.drive_id or "", r.size if r.size is not None else "", r.sha256 or "",
                         "" if r.ok is None else "ok" if r.ok else "rejected", " ".join(r.errors)])
    return out.getvalue()


def utc_stamp(at: dt.datetime) -> str:
    """UTC with "Z", to the second, millisecond or microsecond the time has: exact, so never early."""
    at = at.astimezone(dt.timezone.utc)
    spec = "seconds" if not at.microsecond else "milliseconds" if at.microsecond % 1000 == 0 else "microseconds"
    return at.isoformat(timespec=spec).replace("+00:00", "Z")
