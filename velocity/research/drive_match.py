"""Match a Drive listing to Velocity's archive, file by file (S06-P09; Juno's S06-P04 review, must-fix 3; ADR-001).

The mirror recorded, for every file it copied, the file's SHA-256, size, the synced file's modification time
(``source_mtime``) and the time Velocity first had it (``archived_at``). This module ties each Drive entry to those
records, so a past run's Drive time is known to belong to the archived bytes:
- ``MATCHED_SHA256``: the listing gives a SHA-256 and the archived bytes have it (the strong match);
- ``MATCHED_NAME_SIZE``: the listing gives no checksum (the 2026-10-12 listing has none), so the match is the exact
  name and exact size, and the file on disk still has the SHA-256 the mirror recorded. Other bytes of the same size
  would match too: this is the weaker basis, and the next listing's checksum replaces it;
- unmatched, with the reason: ``NOT_ARCHIVED``, ``SIZE_DIFFERS``, ``SHA256_DIFFERS``, ``CHANGED_ON_DISK`` (the file no
  longer has the SHA-256 the mirror recorded) or ``AMBIGUOUS`` (two archived files fit).
``listed = matched + unmatched``: every entry is in exactly one.

``modified_after_create_s`` is the synced file's modification time minus Drive's creation time (INFERRED: Drive for
desktop shows Drive's ``modifiedTime`` as the file's mtime). A positive value means the listed bytes are a later
version of the file than the one created: they existed only from that time, and ``history.published`` takes the later
time when a listing gives ``modified_time``. ``first_decision_created`` and ``first_decision_modified`` show whether
that changes the close a run can feed.

Read-only: the archive is read, never written.
"""

from __future__ import annotations

import csv
import datetime as dt
import hashlib
import io
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Iterable, Mapping

from velocity.research import botdata as bd
from velocity.research import history as hist
from velocity.research.archive import MANIFEST, original_name
from velocity.research.jsonl import read_lines

if TYPE_CHECKING:
    from velocity.data.calendar import MarketCalendar

MODIFIED_AFTER_SECONDS = 1.0  # the listing's times are to the millisecond; a second is a real later version


@dataclass(frozen=True)
class Match:
    file_name: str  # the Drive entry's name
    drive_id: str | None
    listed_size: Any
    listed_sha256: str | None
    status: str  # MATCHED_SHA256, MATCHED_NAME_SIZE, or the unmatched reason
    archive_file: str | None = None
    sha256: str | None = None  # of the archived bytes, as the mirror recorded them (and as read from disk now)
    md5: str | None = None  # of the archived bytes, for matching the next Drive listing (Drive lists md5Checksum)
    created: dt.datetime | None = None  # Drive's createdTime from the listing
    source_mtime: dt.datetime | None = None  # the synced file's modification time when the mirror copied it
    archived_at: dt.datetime | None = None  # the time Velocity first had the bytes (the mirror's wall clock)
    modified_after_create_s: float | None = None
    first_decision_created: dt.date | None = None
    first_decision_modified: dt.date | None = None

    @property
    def matched(self) -> bool:
        return self.status.startswith("MATCHED")


def _records(archive: Path) -> tuple[list[dict[str, Any]], list[str]]:
    """The manifest's lines that carry a SHA-256 and a time with a zone (the mirror's own parse rule), as objects."""
    lines, problems = read_lines(archive / MANIFEST)
    valid = []
    for number, entry in lines:
        digest = entry.get("sha256")
        if (isinstance(digest, str) and len(digest) == 64 and bd.parse_time(entry.get("archived_at")) is not None):
            valid.append(entry)
        else:
            problems.append(f"{MANIFEST} line {number}: no valid sha256 and archived_at; skipped")
    return valid, problems


def match_archive(files: Iterable[Mapping[str, Any]], archive: Path,
                  calendar: MarketCalendar | None = None) -> tuple[list[Match], list[str]]:
    """One ``Match`` per listing entry, in listing order, and the problems met reading the archive's manifest. A name
    listed twice is refused (ValueError), as in ``history.published``. With a ``calendar`` each match carries the
    first close its run can feed, from Drive's creation time and from the later modification time."""
    archive = Path(archive)
    entries = hist.unique_entries(files)
    records, problems = _records(archive)
    by_name: dict[str, list[dict[str, Any]]] = {}
    for record in records:
        by_name.setdefault(str(record.get("source_name") or original_name(str(record.get("file")))), []).append(record)
    out: list[Match] = []
    for entry in entries:
        name = str(entry["name"])
        size, listed_sha = hist.listed_size(entry.get("size")), entry.get("sha256")
        base = dict(file_name=name, drive_id=entry.get("drive_id"), listed_size=size, listed_sha256=listed_sha,
                    created=bd.parse_time(entry.get("created_time")))
        found = by_name.get(name, [])
        fits = [r for r in found if (size is None or r.get("size") == size)
                and (listed_sha is None or r["sha256"] == listed_sha)]
        if not found:
            out.append(Match(status="NOT_ARCHIVED", **base))
            continue
        if not fits:
            wrong_size = size is not None and all(r.get("size") != size for r in found)
            out.append(Match(status="SIZE_DIFFERS" if wrong_size else "SHA256_DIFFERS", **base))
            continue
        if len({r["sha256"] for r in fits}) > 1:
            out.append(Match(status="AMBIGUOUS", **base))
            continue
        record = min(fits, key=lambda r: bd.parse_time(r["archived_at"]))  # the earliest line for these bytes
        path = archive / str(record["file"])
        try:
            raw = path.read_bytes()
        except OSError:
            raw = b""
        if hashlib.sha256(raw).hexdigest() != record["sha256"]:
            out.append(Match(status="CHANGED_ON_DISK", archive_file=record["file"], **base))
            continue
        mtime, created = bd.parse_time(record.get("source_mtime")), base["created"]
        later = max(created, mtime) if created and mtime else created
        out.append(Match(
            status="MATCHED_SHA256" if listed_sha is not None else "MATCHED_NAME_SIZE", archive_file=record["file"],
            sha256=record["sha256"], md5=hashlib.md5(raw).hexdigest(), source_mtime=mtime,  # noqa: S324 (a name for Drive's md5Checksum)
            archived_at=bd.parse_time(record["archived_at"]),
            modified_after_create_s=(mtime - created).total_seconds() if created and mtime else None,
            first_decision_created=hist.first_decision(created, calendar) if calendar and created else None,
            first_decision_modified=hist.first_decision(later, calendar) if calendar and later else None, **base))
    return out, problems


def to_csv(matches: list[Match]) -> str:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(["file_name", "drive_id", "listed_size", "listed_sha256", "status", "archive_file", "sha256", "md5",
                     "drive_created_utc", "source_mtime_utc", "archived_at_utc", "modified_after_create_s",
                     "first_decision_created", "first_decision_modified"])
    for m in matches:
        writer.writerow([m.file_name, m.drive_id or "", m.listed_size if m.listed_size is not None else "",
                         m.listed_sha256 or "", m.status, m.archive_file or "", m.sha256 or "", m.md5 or "",
                         *(hist.utc_stamp(t) if t else "" for t in (m.created, m.source_mtime, m.archived_at)),
                         "" if m.modified_after_create_s is None else f"{m.modified_after_create_s:.3f}",
                         m.first_decision_created or "", m.first_decision_modified or ""])
    return out.getvalue()


def late_versions(matches: Iterable[Match]) -> list[Match]:
    """Matched files whose listed bytes are a later version than the one Drive created (see the module doc)."""
    return [m for m in matches if m.matched and (m.modified_after_create_s or 0) > MODIFIED_AFTER_SECONDS]
