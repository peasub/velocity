"""Velocity's own archive of BOT DATA files (S06-P03; RI-1, ADR-001). Append-only, outside git.

Each new file in the synced BOT DATA folder is copied byte for byte. Its SHA-256 is recorded on arrival (the
files carry no embedded hash by design), and the copy is checked against that hash. Velocity never changes
an archived file:
- a different file under a name already archived is kept beside it as ``<name>__<sha8>.json`` and reported;
- the manifest (``manifest.jsonl``) gets one line per arrival, so the archive's history is its own evidence;
- the newest run's age is reported, so a missing weekly run is noticed.
The archive folder is what ``FileResearchProvider`` reads.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from velocity.research import botdata as bd

MANIFEST = "manifest.jsonl"
NO_RUN_WARNING_DAYS = 7


@dataclass
class MirrorResult:
    copied: list[str] = field(default_factory=list)
    already: int = 0
    renamed: list[str] = field(default_factory=list)  # same name, different content
    invalid: dict[str, list[str]] = field(default_factory=dict)  # file -> error codes
    newest_run: dt.datetime | None = None
    warnings: list[str] = field(default_factory=list)


def _original(name: str) -> str:
    """The source name of an archived file: "<name>__<sha8>.json" -> "<name>.json"."""
    return re.sub(r"__[0-9a-f]{8}(?=\.json$)", "", name)


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _known(archive: Path) -> dict[str, dict]:
    path = archive / MANIFEST
    if not path.exists():
        return {}
    return {e["sha256"]: e for e in (json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line)}


def mirror(source: Path, archive: Path, now: dt.datetime) -> MirrorResult:
    """Copy every BOT DATA JSON in ``source`` not yet archived; never touch what is already there."""
    archive.mkdir(parents=True, exist_ok=True)
    known = _known(archive)
    result = MirrorResult()
    lines = []
    for src in sorted(Path(source).glob("*.json")):
        digest = sha256(src)
        if digest in known:
            result.already += 1
            continue
        target = archive / src.name
        if target.exists():
            target = archive / f"{src.stem}__{digest[:8]}.json"
            result.renamed.append(target.name)
        shutil.copyfile(src, target)
        if sha256(target) != digest:  # a copy that does not match is removed and reported, never kept
            target.unlink()
            result.warnings.append(f"{src.name}: the copy did not match its hash; not archived")
            continue
        report = bd.read(target.read_bytes(), target.name, now)
        errors = sorted({i.code for i in report.issues if i.error})
        if errors and bd.parse_name(src.name) is not None:
            result.invalid[target.name] = errors
        entry = {"sha256": digest, "file": target.name, "source_name": src.name, "size": src.stat().st_size,
                 "source_mtime": dt.datetime.fromtimestamp(src.stat().st_mtime, dt.timezone.utc).isoformat(),
                 "archived_at": now.astimezone(dt.timezone.utc).isoformat(), "run_id": report.run_id or None,
                 "ticker": report.ticker or None, "ok": report.ok,
                 "issues": sorted({i.code for i in report.issues})}
        known[digest] = entry
        lines.append(json.dumps(entry, sort_keys=True))
        result.copied.append(target.name)
    if lines:
        with (archive / MANIFEST).open("a", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")
    runs = [bd.read_file(p).generated_at for p in archive.glob("*.json") if bd.parse_name(_original(p.name))]
    runs = [r for r in runs if r is not None]
    result.newest_run = max(runs) if runs else None
    if result.newest_run and now - result.newest_run > dt.timedelta(days=NO_RUN_WARNING_DAYS):
        result.warnings.append(f"no new BOT DATA run for {(now - result.newest_run).days} days")
    return result
