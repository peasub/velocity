"""Velocity's own archive of SI2601's S2603 typed reports (S06-P14 task 1; RI-1, ADR-001). Append-only, outside git.

SI2601 publishes S2603 company research as one folder per run under ``Research — Company reports (S-series)``. This
mirror copies, from each run folder (one level down, named ``S2603 ...``), the ``*TYPED_REPORT*.json`` files
(READBACK copies too), the ``*QM_AUDIT*.json`` files and the ``*POSTPUBLICATION_RECEIPT*.json`` files, byte for byte.
PDFs, images, model inputs and every other file are not copied. The source is only read.

**It keeps archive.py's guarantees, by the same code** (``velocity.research.archive``; read its module doc, which is
the contract): one writer under an exclusive lock on ``manifest.jsonl.lock``; SHA-256 on arrival; each file copied
through a hidden ``.part`` file and renamed into place only after the copy matched its hash; first-seen times
(``archived_at``) from the wall clock only (``utc_now``; a naive time, or a clock behind the newest valid record, is
refused before anything is copied: ``ClockBehind``); one fsynced append per run; a file in the archive with no record
is recorded at the next run's time, later than the truth, never earlier; readers (``archive.first_seen``,
``s2603.read_archive``) never take the lock and never write. The manifest has the same shape as BOT DATA's, so
``archive.first_seen`` reads it unchanged.

Names: two runs can share a file name (``publication_receipt.json``), so a file is archived as
``<run folder>__<file name>``, the folder part reduced to letters, digits, ``.`` ``-`` and ``_``. The manifest also
keeps the folder (``source_folder``) and the file's name there (``source_name``), so each file traces to its run. A
different file under a name already archived is kept beside it as ``<name>__<sha8>.json``, never overwritten.
Identical bytes in two folders are archived once, under the first folder met (the hash is the key, as for BOT DATA).
A typed report the parser refuses (a non-US exchange, a missing level) is still archived: the archive is evidence,
and ``invalid`` names the reasons.
"""

from __future__ import annotations

import datetime as dt
import re
from pathlib import Path
from typing import Any

from velocity.research import s2603
from velocity.research.archive import (MirrorResult, _copy, _readable_sha256, _records, first_seen, sha256)
from velocity.research.jsonl import ClockBehind, append_lines, checked_now, locked, utc_now

__all__ = ["ClockBehind", "KINDS", "MANIFEST", "MirrorResult", "archived_name", "first_seen", "kind_of", "mirror",
           "run_folders", "sha256", "utc_now"]

MANIFEST = "manifest.jsonl"
RUN_FOLDER_PREFIX = "S2603"
# (text the file name holds, kind), in order: "QM_AUDIT_READBACK" is a QM audit; a typed report is first.
KINDS = (("TYPED_REPORT", "typed_report"), ("QM_AUDIT", "qm_audit"), ("POSTPUBLICATION_RECEIPT", "receipt"))
_UNSAFE = re.compile(r"[^A-Za-z0-9._-]+")


def kind_of(file_name: str) -> str | None:
    """"typed_report", "qm_audit" or "receipt" for a ``.json`` file of a kind this mirror keeps; else None."""
    upper = file_name.upper()
    if file_name.startswith(".") or not upper.endswith(".JSON"):
        return None
    return next((kind for key, kind in KINDS if key in upper), None)


def archived_name(folder: str, file_name: str) -> str:
    """``<run folder>__<file name>``: unique across run folders and traceable to the folder (see the module doc)."""
    safe = re.sub(r"_+", "_", _UNSAFE.sub("_", folder)).strip("_.-") or "run"
    return f"{safe}__{_UNSAFE.sub('_', file_name)}"


def run_folders(source: Path) -> list[Path]:
    """The run folders of the source: its sub-folders named ``S2603 ...``, in name order (not searched deeper)."""
    return sorted(p for p in Path(source).iterdir() if p.is_dir() and p.name.upper().startswith(RUN_FOLDER_PREFIX)
                  and not p.name.startswith("."))


def _entry(path: Path, digest: str, at: dt.datetime, source: Path | None, result: MirrorResult) -> dict[str, Any]:
    """One manifest line for a file Velocity has from ``at`` on."""
    kind = kind_of(path.name)
    run_id = ticker = None
    ok: bool | None = None
    issues: list[str] = []
    if kind == "typed_report":
        report = s2603.read(path.read_bytes(), path.name, at)
        run_id, ticker, ok = report.run_id or None, report.ticker or None, report.ok
        issues = sorted({i.code for i in report.issues})
        errors = sorted({i.code for i in report.issues if i.error})
        if errors:
            result.invalid[path.name] = errors
    stat = (source or path).stat()
    return {"sha256": digest, "file": path.name, "kind": kind, "source_folder": source.parent.name if source else None,
            "source_name": source.name if source else None, "size": stat.st_size,
            "source_mtime": dt.datetime.fromtimestamp(stat.st_mtime, dt.timezone.utc).isoformat() if source else None,
            "archived_at": at.isoformat(), "run_id": run_id, "ticker": ticker, "ok": ok,
            "is_readback": s2603.is_readback_name(path.name), "issues": issues, **({} if source else {"adopted": True})}


def mirror(source: Path | None, archive: Path) -> MirrorResult:
    """Copy every S2603 typed report, QM audit and post-publication receipt of ``source``'s run folders not yet
    archived, and record when Velocity first had it; never touch what is already there. With no ``source`` it only
    records the archive's unrecorded files. The only writer of first-seen times for S2603, on the wall clock only:
    there is no clock to pass (``archive`` module doc)."""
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

        stamp()  # a wall clock set back behind the newest record is refused before anything is copied
        lines: list[dict[str, Any]] = []
        for path in sorted(archive.glob("*.json")):  # a file in the archive with no record: recorded now
            if path.name in listed or not path.is_file() or kind_of(path.name) is None:
                continue  # a listed name is not hashed again; if its bytes changed, a reader lists it unrecorded
            digest = _readable_sha256(path, result)
            if digest is not None and digest not in known:
                known.add(digest)
                lines.append(_entry(path, digest, stamp(), None, result))
                result.adopted.append(path.name)
        for folder in run_folders(source) if source is not None else []:
            for src in sorted(folder.iterdir()):
                if kind_of(src.name) is None or not src.is_file():
                    continue
                digest = _readable_sha256(src, result)
                if digest is None:
                    continue
                if digest in known:
                    result.already += 1
                    continue
                name = archived_name(folder.name, src.name)
                target = archive / name
                if target.exists():
                    target = archive / f"{name[:-len('.json')]}__{digest[:8]}.json"
                    result.renamed.append(target.name)
                if not _copy(src, target, digest):  # a copy that does not match is removed and reported, never kept
                    result.warnings.append(f"{folder.name}/{src.name}: the copy did not match its hash; not archived")
                    continue
                known.add(digest)
                lines.append(_entry(target, digest, stamp(), src, result))  # stamped after the hash check
                result.copied.append(target.name)
        append_lines(archive / MANIFEST, lines)
    return result
