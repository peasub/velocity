"""Velocity's own archive of BOT DATA files (S06-P03; RI-1, ADR-001). Append-only, outside git.

Each new file in the synced BOT DATA folder is copied byte for byte. Its SHA-256 is recorded on arrival (the
files carry no embedded hash by design), and the copy is checked against that hash. Velocity never changes
an archived file:
- a different file under a name already archived is kept beside it as ``<name>__<sha8>.json`` and reported;
- the manifest (``manifest.jsonl``) gets one line per arrival, so the archive's history is its own evidence;
- the newest run's age is reported, so a missing weekly run is noticed. Only active runs of reports that pass when read
  with their first-seen time count, so a file the provider would not serve (one dated in the future, or either file of
  a RUN_ID_CONFLICT pair) never silences that alarm.
The archive folder is what ``FileResearchProvider`` reads.

**First-seen times have one writer: this mirror, on the wall clock only** (S06-P02; P03-10 and Juno's S06-P02 review,
must-fix 1; round 2, must-fix 1). The manifest's ``archived_at`` is the one record of when Velocity first had each
file, by SHA-256; every research ``known_at`` rests on it. So:
- ``mirror`` writes under an exclusive lock (``manifest.jsonl.lock``): two mirror runs never interleave;
- ``mirror`` takes no clock. It stamps with the wall clock (``utc_now``), so no caller can hand it a replay's clock,
  or any clock other than the wall clock (tests stand one in by patching ``archive.utc_now``). A naive time, or a wall
  clock behind the archive's newest valid record (a system clock set back), is refused before anything is copied
  (``ClockBehind``);
- each file is copied through a hidden ``.part`` file and renamed into place only after the copy matched its hash,
  then stamped (aware UTC, never behind the newest valid record);
- the new lines are appended in one fsynced write. The writer and the readers parse the manifest by one rule: a line
  without a valid sha256 and a time with a zone records nothing, so its file is recorded again;
- a file found in the archive with no record (a run that stopped between the copy and the record, or a file put
  there by hand) is recorded at the next run's time: later than the truth, never earlier;
- readers only read (``first_seen``): they never take the lock and never write. The old provider-written
  ``arrivals.json`` is never read or written again; one left in an archive is kept as evidence only, because a time
  in it may come from a clock other than the wall clock.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import os
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from velocity.research import botdata as bd
from velocity.research.jsonl import ClockBehind, append_lines, checked_now, fsync, locked, read_lines, utc_now

__all__ = ["ClockBehind", "LEGACY_ARRIVALS", "MANIFEST", "MirrorResult", "first_seen", "mirror", "original_name",
           "sha256", "utc_now"]

MANIFEST = "manifest.jsonl"
LEGACY_ARRIVALS = "arrivals.json"  # written by the provider before S06-P02's fix; kept as evidence, never used
NO_RUN_WARNING_DAYS = 7
_SHA256 = re.compile(r"[0-9a-f]{64}")


@dataclass
class MirrorResult:
    copied: list[str] = field(default_factory=list)
    already: int = 0
    renamed: list[str] = field(default_factory=list)  # same name, different content
    adopted: list[str] = field(default_factory=list)  # in the archive without a record: recorded now
    invalid: dict[str, list[str]] = field(default_factory=dict)  # file -> error codes
    newest_run: dt.datetime | None = None
    warnings: list[str] = field(default_factory=list)


original_name = bd.original_name  # "<name>__<sha8>.json" -> "<name>.json"; botdata checks a copy under that name


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _records(archive: Path) -> tuple[list[tuple[str, dt.datetime, str]], list[str]]:
    """(sha256, archived_at, file) for every valid manifest line, and a problem for every other line. The one parse
    rule for the manifest, so the writer and the readers agree on what is recorded."""
    records, problems = read_lines(Path(archive) / MANIFEST)
    valid: list[tuple[str, dt.datetime, str]] = []
    for number, entry in records:
        digest, at = entry.get("sha256"), bd.parse_time(entry.get("archived_at"))
        if not isinstance(digest, str) or not _SHA256.fullmatch(digest) or at is None:
            problems.append(f"{MANIFEST} line {number}: no valid sha256 and archived_at (a time with a zone); skipped")
            continue
        valid.append((digest, at, str(entry.get("file") or "")))
    return valid, problems


def first_seen(archive: Path) -> tuple[dict[str, dt.datetime], list[str]]:
    """SHA-256 -> the time Velocity first had that file (the earliest valid ``archived_at``), and a problem for each
    record that cannot be used. Read-only: it never takes the lock and never writes. A file with no valid record is
    not in the map, so it is invisible to the provider until the mirror records it."""
    try:
        records, problems = _records(archive)
    except OSError as exc:
        return {}, [f"{MANIFEST}: cannot be read ({type(exc).__name__}); no file has a first-seen time"]
    seen: dict[str, dt.datetime] = {}
    for digest, at, _ in records:
        if digest not in seen or at < seen[digest]:
            seen[digest] = at
    return seen, problems


def _entry(path: Path, digest: str, at: dt.datetime, source: Path | None, result: MirrorResult) -> dict[str, Any]:
    """One manifest line for a file Velocity has from ``at`` on."""
    report = bd.read(path.read_bytes(), path.name, at)
    errors = sorted({i.code for i in report.issues if i.error})
    if errors and bd.parse_name(original_name(path.name)) is not None:
        result.invalid[path.name] = errors
    stat = (source or path).stat()
    return {"sha256": digest, "file": path.name, "source_name": source.name if source else None, "size": stat.st_size,
            "source_mtime": dt.datetime.fromtimestamp(stat.st_mtime, dt.timezone.utc).isoformat() if source else None,
            "archived_at": at.isoformat(), "run_id": report.run_id or None, "ticker": report.ticker or None,
            "ok": report.ok, "issues": sorted({i.code for i in report.issues}), **({} if source else {"adopted": True})}


def _copy(src: Path, target: Path, digest: str) -> bool:
    """Copy through a hidden ``.part`` file, check it against ``digest`` and rename it into place only then, so a run
    that stops mid-copy never leaves a partial report under a report's name. False (and nothing kept) when the copy
    does not match. Called under the lock, onto a free name."""
    part = target.with_name(f".{target.name}.part")
    shutil.copyfile(src, part)
    fsync(part)
    if sha256(part) != digest:
        part.unlink()
        return False
    os.replace(part, target)
    fsync(target.parent)
    return True


def _readable_sha256(path: Path, result: MirrorResult) -> str | None:
    """The file's SHA-256, or None with a warning when it cannot be read: one bad file never stops the archive."""
    try:
        return sha256(path)
    except OSError as exc:
        result.warnings.append(f"{path.name}: cannot be read ({type(exc).__name__}); tried again on the next run")
        return None


def mirror(source: Path | None, archive: Path) -> MirrorResult:
    """Copy every BOT DATA JSON in ``source`` not yet archived, and record when Velocity first had it; never touch
    what is already there. With no ``source`` it only records the archive's unrecorded files. The only writer of
    first-seen times, and it stamps with the wall clock only: there is no clock to pass (see the module doc)."""
    archive = Path(archive)
    archive.mkdir(parents=True, exist_ok=True)
    result = MirrorResult()
    with locked(archive / MANIFEST):
        records, problems = _records(archive)
        result.warnings.extend(problems)
        known = {digest for digest, _, _ in records}
        listed = {name for _, _, name in records}
        floor = max((at for _, at, _ in records), default=None)

        def stamp() -> dt.datetime:
            return checked_now(utc_now, floor, "the archive's newest record")  # the wall clock, and no other

        start = stamp()  # a wall clock set back behind the newest record is refused before anything is copied
        lines: list[dict[str, Any]] = []
        for path in sorted(archive.glob("*.json")):  # a file in the archive with no record: recorded now
            if path.name == LEGACY_ARRIVALS or path.name in listed or not path.is_file():
                continue  # a listed name is not hashed again; if its bytes changed, the provider lists it unrecorded
            digest = _readable_sha256(path, result)
            if digest is not None and digest not in known:
                known.add(digest)
                lines.append(_entry(path, digest, stamp(), None, result))
                result.adopted.append(path.name)
        for src in sorted(Path(source).glob("*.json")) if source is not None else []:
            digest = _readable_sha256(src, result)
            if digest is None:
                continue
            if digest in known:
                result.already += 1
                continue
            target = archive / src.name
            if target.exists():
                target = archive / f"{src.stem}__{digest[:8]}.json"
                result.renamed.append(target.name)
            if not _copy(src, target, digest):  # a copy that does not match is removed and reported, never kept
                result.warnings.append(f"{src.name}: the copy did not match its hash; not archived")
                continue
            known.add(digest)
            lines.append(_entry(target, digest, stamp(), src, result))  # stamped after the hash check
            result.copied.append(target.name)
        append_lines(archive / MANIFEST, lines)
    result.newest_run = _newest_run(archive)
    if result.newest_run and start - result.newest_run > dt.timedelta(days=NO_RUN_WARNING_DAYS):
        result.warnings.append(f"no new BOT DATA run for {(start - result.newest_run).days} days")
    return result


def _newest_run(archive: Path) -> dt.datetime | None:
    """The newest ``generated_at`` among the active runs (``botdata.active_runs``) of the archived reports that pass
    the contract when read with the time Velocity first had them, so a file the provider would not serve never silences
    the "no new run" alarm: a report dated 2030 is BAD_TIME, one with no first-seen record is not counted (Juno's
    S06-P07 review, should-fix 3), and neither file of a RUN_ID_CONFLICT pair counts (round 2, finding 4). A counted
    report was therefore generated no later than its first-seen time plus the clock slack, and no first-seen record is
    ahead of the mirror's clock (``ClockBehind``)."""
    seen, _ = first_seen(archive)
    passing: list[bd.Report] = []
    for path in archive.glob("*.json"):
        if not path.is_file() or bd.parse_name(original_name(path.name)) is None:
            continue
        try:
            raw = path.read_bytes()
        except OSError:  # one bad file never stops the archive; it cannot be served either
            continue
        known_at = seen.get(hashlib.sha256(raw).hexdigest())
        report = bd.read(raw, path.name, known_at) if known_at is not None else None
        if report is not None and report.ok:
            passing.append(report)
    active, _ = bd.active_runs(passing)
    return max((r.generated_at for r in active.values() if r.generated_at is not None), default=None)
