"""Backups of Velocity's state, a rehearsal restore that proves each one, and the operator's ledger restore (S18-P05;
ADR-001 and its change of 2026-12-16; DATA_CONTRACTS §3, §6; ARCHITECTURE §6.1). Finch's build; PROPOSED until
Juno's check.

**What a set holds** (``BackupPlan``; ``default_plan`` builds the iMac's from the committed mode files):

- **each connected mode's ledger, its log and ``.head`` together**, as a snapshot at the head anchor: the anchor is
  read first, then the log, and the copy keeps exactly the lines up to the anchor's ``seq`` (the line at that ``seq``
  must carry the anchor's hash). The engine syncs a line before it moves the anchor, so a copy taken while it runs is
  never torn and always opens. A damaged ledger (no anchor beside a non-empty log, a log behind its anchor, an
  unreadable anchor) is not copied: its part fails, and the newest good copy is never pruned;
- **the DuckDB stores** (``bars.duckdb``, ``broad.duckdb``, ``fundamentals.duckdb``), copied only while no writer has
  them open (ADR-001: "never mid-write"). The copy holds a shared ``fcntl`` lock on the file, the lock DuckDB takes
  itself, so a writer's open fails while it runs, and a store a writer holds is ``BUSY`` and not copied. Inside the
  daily decision window the CLI does not copy the stores at all (``SKIPPED``), so a late start never blocks the engine;
- **the research archive** (``botdata/archive``): ``manifest.jsonl`` first, cut at its last whole line, then every
  file. The mirror records a file only after it is in place and never removes one (``velocity.research.archive``), so
  every record copied names a file that is copied too; no lock is taken (readers never take it);
- **the machine-local settings** (``~/velocity-data/settings.toml``) through ``velocity.reporting.redact``: the full
  account ids are held only there (CONFIG_SCHEMA), so the copy masks them and a restore needs them typed again;
- **the halt files** (``halts/<mode>.json``), for ``docs/runbooks/KILL_COMMAND.md`` step 4; never restored by this tool;
- **the intent allocator's high-water marks** (``<runtime>/allocator/<mode>.json``), backed up apart and **never
  restored**: rolled back with the ledger, the counter could issue an ``orderRef`` twice (DATA_CONTRACTS §3; Juno's
  S11-P07 review round 2, R2-3).

Not in a set: secrets (the Keychain, ADR-002 rule 7); the runtime folder's code, venv, logs, locks and restart records;
the alert outbox; the report request list and the journal, which have no path in code yet (S17 adds them).

**Where:** ``destination``, outside git, outside every folder a set copies from, and outside the folders macOS closes
to background jobs and the cloud folders (``velocity.runtime.layout.protected_folder``): the iMac's own disk
(``~/velocity-backups``, the default) or an external drive. No paid service (D6). A set is written as
``<UTC stamp>.partial``, rehearsed part by part, and only then renamed to ``<UTC stamp>``; ``MANIFEST.json``
(``velocity.backup.v1``) lists every file with its size and SHA-256. A file whose bytes equal the previous set's (read
again and hashed first) becomes a hard link to it where the volume allows, so the kept sets cost little more than one.
The copies in a set are read-only (0400); ``MANIFEST.json`` is the owner's alone (0600). A backup refuses to start when
its volume would keep less than ``MIN_FREE_BYTES`` free, and refuses a destination inside the runtime folder or on a
``/Volumes/<drive>`` that is not mounted.

**How often:** daily, by the ``com.velocity.housekeeping`` job at 18:15 on the iMac's clock, after the decision window
(``scripts/velocity_backup.py daily``). ``prune`` keeps the newest ``KEEP_SETS`` sets and, for every part, the newest
set whose copy of it is good; it deletes nothing else.

**The rehearsal** (``rehearse``) restores a set into a scratch folder and checks it with Velocity's own readers: every
file against its SHA-256, each ledger opened by ``AppendLog.open`` (the whole chain and the anchor) at the recorded
``seq`` and hash, each store opened by DuckDB read-only, the archive read as the provider reads it, the settings as
TOML, the halt and allocator files as JSON. Every backup is rehearsed before it counts. A scratch folder the operator
names (``--scratch``) is refused when it is, lies in or holds a live folder (the data folder, the runtime folder, a
ledger's folder, the halts folder) or the backups, and the copy goes under ``<scratch>/rehearsal-<set>/``: a rehearsal
never puts a ledger, a halt file or a high-water mark back at its live path (Juno's S18-P05 review, P1-1). These
folder guards compare names without case or Unicode normalization, as the iMac's APFS disk does
(``layout.same_or_inside``; R2-P3-4). One part's copy or rehearsal that meets any error, such as a ledger line that is
JSON but not an object, is that part's FAILED or problem, never the end of the run (R2-P3-1).

**A restore is the operator's procedure, never automatic** (``docs/runbooks/BACKUP_AND_RESTORE.md``;
``docs/runbooks/LEDGER_REPAIR.md`` step 3). ``restore_ledger`` puts a rehearsed set's ledger back, log and ``.head``
together, only over a damaged ledger (one that opens cleanly needs the operator's ``--not-damaged``), only with the
operator's words, only while the service is stopped (it takes the runtime lock and the ledger's own lock), after
copying the damaged files aside and writing ``RESTORE.json``. It never reads or writes the allocator's folder, and it
writes down what comes next: the lost range, IBKR checked for it, the allocator's high-water mark moved past every
intent id found, and no new order until start-up reconciliation with IBKR is clean. A folder restored as a whole is
invisible to the hash chain (DATA_CONTRACTS §3), so that reconciliation is the guard. Only ``scripts/velocity_backup.py
restore-ledger``, on a terminal, calls it (a test scans the code).

Nothing here connects to IBKR, sends an order, or lists or signals a process.
"""

from __future__ import annotations

import datetime as dt
import errno
import fcntl
import hashlib
import json
import os
import re
import shutil
import tempfile
import tomllib
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Collection, Iterable, Iterator, Mapping

from velocity.config.loader import CONFIG_DIR, LOCAL_SETTINGS, Mode
from velocity.data.bars import as_utc
from velocity.ledger.halt_file import HALT_FOLDER
from velocity.ledger.log import GENESIS, HEX64, AppendLog, LedgerCorrupt, LedgerRefused, anchor_path
from velocity.reporting.redact import account_numbers, redact
from velocity.research.archive import MANIFEST as ARCHIVE_MANIFEST
from velocity.research.archive import first_seen
from velocity.research.jsonl import iso_z, read_lines
from velocity.runtime.layout import (DATA_ROOT, RUNTIME_ROOT, LayoutError, RuntimeLayout, check_layout,
                                     protected_folder, same_or_inside)
from velocity.runtime.lock import AlreadyRunning, RuntimeLock
from velocity_resources.persistence import full_fsync, read_json_strict, write_bytes, write_json

SCHEMA = "velocity.backup.v1"
RESTORE_SCHEMA = "velocity.ledger_restore.v1"
MANIFEST = "MANIFEST.json"
RESTORE_RECORD = "RESTORE.json"
SET_NAME = re.compile(r"\d{8}T\d{6}Z")  # a finished set: its UTC time; ``<name>.partial`` while it is written
PARTIAL = ".partial"
BEFORE_RESTORE = "before-restore"  # in the destination: the files a restore replaced, kept, never deleted
DEFAULT_DESTINATION = Path.home() / "velocity-backups"
STORE_NAMES = ("bars.duckdb", "broad.duckdb", "fundamentals.duckdb")
LEDGER_MODES = (Mode.PAPER, Mode.LIVE_READ_ONLY, Mode.LIVE)  # DEV and BACKTEST refuse a ledger (DATA_CONTRACTS §3)
# PROPOSED (Finch, S18-P05; Juno checks): two weeks of daily sets; the newest good copy of each part is kept beyond it
KEEP_SETS = 14
# PROPOSED: the free space a backup leaves on its volume. On the iMac's own disk the ledger shares it, and a ledger that
# cannot write stops every send (fail closed, ARCHITECTURE §5.1 rule 1), so a backup never fills the disk
MIN_FREE_BYTES = 5 * 1024**3
CHUNK = 1 << 20
_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
_BUSY = {errno.EAGAIN, errno.EACCES, getattr(errno, "EWOULDBLOCK", errno.EAGAIN)}

OK, ABSENT, BUSY, SKIPPED, FAILED = "OK", "ABSENT", "BUSY", "SKIPPED", "FAILED"
DONE = frozenset({OK, ABSENT})  # a set is complete when every part is one of these
# Each part's files lie in one top folder of the set, the live layout's name for it (a rehearsal's scratch folder is
# therefore never one of the live folders: ``check_scratch``)
PART_FOLDERS = {"ledger": "ledger", "store": "stores", "archive": "archive", "settings": "settings", "halts": "halts",
                "allocator": "allocator"}
# Finder's folder settings and AppleDouble files: written into a set when the operator opens it in Finder or copies it
# to an exFAT drive; never part of a set, never restored, and never a reason to refuse one (Juno's S18-P05 review, P2-3)
FINDER_FILE = re.compile(r"\.DS_Store|\._.*")
REHEARSAL_FOLDER = "rehearsal-"  # a kept rehearsal is laid out under <scratch>/rehearsal-<set>/, never at its top

RESTORE_NOTES = {
    "ledger": "operator only, with the service stopped: docs/runbooks/LEDGER_REPAIR.md step 3 "
              "(scripts/velocity_backup.py restore-ledger), then IBKR reconciliation before any order",
    "store": "operator only, with every job stopped: docs/runbooks/BACKUP_AND_RESTORE.md",
    "archive": "operator only, with the mirror stopped: docs/runbooks/BACKUP_AND_RESTORE.md",
    "settings": "operator only, by hand: the account ids are masked here; type them again",
    "halts": "never by this tool: docs/runbooks/KILL_COMMAND.md step 4, one mode's file only",
    "allocator": "never: the intent allocator's high-water mark only moves forward (DATA_CONTRACTS §3; R2-3)",
}


class BackupError(RuntimeError):
    """A backup or a rehearsal cannot be made as asked."""


class RestoreRefused(RuntimeError):
    """A restore was refused. Its message says whether anything was changed (normally nothing was)."""


def _abs(path: Path | str, what: str) -> Path:
    p = Path(path).expanduser()
    if not p.is_absolute():
        raise BackupError(f"the {what} must be an absolute path, not {path}")
    return p


def _real(path: Path | str) -> Path:
    return Path(path).expanduser().resolve()  # links resolved, as AppendLog.open resolves the ledger's path


# What a JSON reader raises for bytes that are not readable JSON. RecursionError is not a ValueError: Python's reader
# raises it for a value nested too deeply, and one such line must never end a backup or a restore in a traceback
# (Juno's S18-P05 review round 2, R2-P3-1)
_UNREADABLE = (UnicodeDecodeError, ValueError, RecursionError)


def _why(exc: BaseException) -> str:
    """An error as the operator reads it. A ledger, backup or disk error says what broke; any other is named by its
    type: a reader met something it was not written for (``AppendLog.open`` raises AttributeError for a ledger line
    that is JSON but not an object, R2-P3-1; its reader is the ledger owner's to fix)."""
    if isinstance(exc, (LedgerCorrupt, LedgerRefused, BackupError, OSError)):
        return str(exc)
    return f"{type(exc).__name__}: {exc}"


@dataclass(frozen=True)
class BackupPlan:
    """What a set copies and where it goes. Every path is absolute; ``keep`` is the number of sets kept. ``runtime`` is
    the runtime folder: never copied as a whole, but a destination stays apart from all of it (Juno's review, P3-4)."""

    destination: Path
    ledgers: tuple[Path, ...] = ()
    stores: tuple[Path, ...] = ()
    archive: Path | None = None
    settings: Path | None = None
    halts: Path | None = None
    allocator: Path | None = None
    keep: int = KEEP_SETS
    runtime: Path | None = None

    def __post_init__(self) -> None:
        put = object.__setattr__
        put(self, "destination", _abs(self.destination, "backup destination"))
        put(self, "ledgers", tuple(_abs(p, "ledger") for p in self.ledgers))
        put(self, "stores", tuple(_abs(p, "store") for p in self.stores))
        for name in ("archive", "settings", "halts", "allocator", "runtime"):
            value = getattr(self, name)
            if value is not None:
                put(self, name, _abs(value, name))
        if type(self.keep) is not int or self.keep < 1:
            raise BackupError(f"keep must be a whole number of sets from 1, not {self.keep!r}")
        for what, paths in (("ledger", self.ledgers), ("store", self.stores)):
            names = [_real(p).name for p in paths]
            if len(set(names)) != len(names):
                raise BackupError(f"two {what}s share a file name; a set keeps them side by side by name")

    def sources(self) -> list[Path]:
        """Every folder a set copies from: the destination may lie in none of them, and none in it."""
        out = [p.parent for p in (*self.ledgers, *self.stores)]
        out += [p for p in (self.archive, self.halts, self.allocator) if p is not None]
        if self.settings is not None:
            out.append(self.settings.parent)
        return out


def _this_machine() -> list[Path]:
    """This machine's own runtime and data folders, kept apart whatever a plan or a caller says (fail closed)."""
    return [RUNTIME_ROOT, DATA_ROOT, HALT_FOLDER, LOCAL_SETTINGS.parent]


def live_folders(plan: BackupPlan, *more: Path) -> list[Path]:
    """The live folders a backup destination and a kept rehearsal's scratch folder must stay apart from (neither in
    one, nor holding one): every folder a set copies from, the runtime folder (all of it, not only ``allocator/``),
    ``more`` (the CLI adds the configured data folder), and this machine's own runtime and data folders."""
    out = plan.sources() + [Path(p) for p in more]
    if plan.runtime is not None:
        out.append(plan.runtime)
    return out + _this_machine()


def config_value(mode: Mode, section: str, key: str, config_dir: Path = CONFIG_DIR) -> Any:
    """One value of a committed mode file (``config/<mode>.toml``), as the kill tool reads ``ledger_path``."""
    with open(Path(config_dir) / mode.file, "rb") as fh:
        return tomllib.load(fh)[section][key]


def ledger_paths(config_dir: Path = CONFIG_DIR) -> tuple[Path, ...]:
    """The connected modes' ledgers (``persistence.ledger_path``), as the engine opens them."""
    return tuple(Path(config_value(m, "persistence", "ledger_path", config_dir)).expanduser() for m in LEDGER_MODES)


def data_folder(config_dir: Path = CONFIG_DIR) -> Path:
    """``environment.data_dir``: one value in all five mode files (Rowan's rule 1)."""
    return Path(config_value(Mode.PAPER, "environment", "data_dir", config_dir)).expanduser()


def default_plan(destination: Path | str = DEFAULT_DESTINATION, *, layout: RuntimeLayout | None = None,
                 config_dir: Path = CONFIG_DIR, settings: Path = LOCAL_SETTINGS, halts: Path = HALT_FOLDER,
                 keep: int = KEEP_SETS) -> BackupPlan:
    """The iMac's plan: the paths the engine, the loaders and the mirror use (ARCHITECTURE §6.1)."""
    layout = layout or RuntimeLayout.default()
    data = data_folder(config_dir)
    return BackupPlan(Path(destination), ledgers=ledger_paths(config_dir), stores=tuple(data / n for n in STORE_NAMES),
                      archive=data / "botdata" / "archive", settings=settings, halts=halts,
                      allocator=layout.allocator, keep=keep, runtime=layout.root)


def _git_tree(path: Path) -> Path | None:
    for folder in (path, *path.parents):
        if (folder / ".git").exists():
            return folder
    return None


def check_destination(plan: BackupPlan, *, home: Path | None = None) -> None:
    """Refuse a destination in git, in a folder macOS closes to background jobs or a cloud folder, on an external
    drive that is not mounted, or one that holds, or lies in, a live folder (``live_folders``: what the set copies
    from and the runtime folder). Raises BackupError naming the problem."""
    dest = _real(plan.destination)
    found = protected_folder(dest, home)
    if found:
        raise BackupError(f"the backup destination {dest} is inside ~/{found}: macOS closes it to background jobs, "
                          "and a cloud folder is a paid service's (D6); use the iMac's own disk or an external drive")
    tree = _git_tree(dest)
    if tree is not None:
        raise BackupError(f"the backup destination {dest} is inside the git work tree {tree}: backups never go "
                          "into git (AGENTS.md)")
    if len(dest.parts) > 2 and dest.parts[1].casefold() == "volumes" and not os.path.ismount(Path(*dest.parts[:3])):
        raise BackupError(f"{Path(*dest.parts[:3])} is not a mounted drive: the backup would be written to the iMac's "
                          "own disk under that name; mount the drive first (Juno's review, P3-3)")
    for source in live_folders(plan):
        src = _real(source)
        if same_or_inside(dest, src) or same_or_inside(src, dest):  # without case, as APFS compares (R2-P3-4)
            raise BackupError(f"the backup destination {dest} and {src} must be apart: a backup inside what it "
                              "copies copies itself, and is restored or lost with it")


def check_scratch(scratch: Path | str, apart_from: Iterable[Path | str]) -> None:
    """Refuse a kept rehearsal's scratch folder that is, lies in or holds one of ``apart_from`` (the live folders and
    the backup destination), or lies in git. A rehearsal lays each part out under its live name (``ledger/<mode>``,
    ``halts/``, ``allocator/``): in the data or the runtime folder it would put an older ledger, halt file or high-water
    mark back at its live path, outside the operator's restore (Juno's S18-P05 review, P1-1; DATA_CONTRACTS §3)."""
    root = _real(scratch)
    for folder in apart_from:
        live = _real(folder)
        if same_or_inside(root, live) or same_or_inside(live, root):  # without case: ~/Velocity-Runtime too (R2-P3-4)
            raise BackupError(f"the scratch folder {root} and {live} must be apart: a rehearsal never writes into a "
                              "live folder or the backups (a restore is the operator's restore-ledger, never this); "
                              "nothing was written")
    tree = _git_tree(root)
    if tree is not None:
        raise BackupError(f"the scratch folder {root} is inside the git work tree {tree}: a ledger copy never goes "
                          "into git (AGENTS.md); nothing was written")


# --- files ---------------------------------------------------------------------------------------------------------

def _fsync_dir(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    try:
        full_fsync(fd)
    finally:
        os.close(fd)


def _write_all(fd: int, data: bytes) -> None:
    view = memoryview(data)
    while view:
        view = view[os.write(fd, view):]


def _new_file(path: Path) -> int:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    return os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _NOFOLLOW, 0o600)


def _close_new(fd: int, read_only: bool) -> None:
    try:
        full_fsync(fd)
        if read_only:
            os.fchmod(fd, 0o400)  # a set's copy is never written again (a store opened in place would be)
    finally:
        os.close(fd)


def _entry(rel: str, size: int, digest: str) -> dict[str, Any]:
    return {"path": rel, "size": size, "sha256": digest}


def _write_new(root: Path, rel: str, data: bytes, *, read_only: bool = True) -> dict[str, Any]:
    fd = _new_file(root / rel)
    try:
        _write_all(fd, data)
    finally:
        _close_new(fd, read_only)
    return _entry(rel, len(data), hashlib.sha256(data).hexdigest())


def _copy_from(src_fd: int, root: Path, rel: str, *, read_only: bool = True) -> dict[str, Any]:
    """Copy an open file from its start through ``src_fd`` alone, hashing as it goes."""
    digest, offset = hashlib.sha256(), 0
    out = _new_file(root / rel)
    try:
        while chunk := os.pread(src_fd, CHUNK, offset):
            offset += len(chunk)
            digest.update(chunk)
            _write_all(out, chunk)
    finally:
        _close_new(out, read_only)
    return _entry(rel, offset, digest.hexdigest())


def _copy_path(src: Path, root: Path, rel: str, *, read_only: bool = True) -> dict[str, Any]:
    fd = os.open(src, os.O_RDONLY | _NOFOLLOW)
    try:
        return _copy_from(fd, root, rel, read_only=read_only)
    finally:
        os.close(fd)


def _read_whole(src: Path) -> bytes:
    """A file's bytes, read through one descriptor that never follows a link (as ``_copy_path`` opens it)."""
    with open(os.open(src, os.O_RDONLY | _NOFOLLOW), "rb") as fh:
        return fh.read()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        while chunk := fh.read(CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


def _files_under(root: Path) -> Iterator[str]:
    """Every regular file and link under ``root``, as a POSIX path relative to it (links are not followed)."""
    for folder, dirs, names in os.walk(root):
        dirs.sort()
        for name in sorted(names):
            yield (Path(folder) / name).relative_to(root).as_posix()


def _fsync_tree(root: Path) -> None:
    for folder, _, _ in os.walk(root):
        _fsync_dir(Path(folder))


def _size(path: Path) -> int:
    try:
        return path.stat().st_size if path.is_file() else 0
    except OSError:
        return 0


# --- the parts -----------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Part:
    """One thing a set copies, with what happened to it. ``files`` holds each copy's ``path`` (relative to the set),
    ``size`` and ``sha256``; a ledger part also its anchor's ``seq`` and ``hash``."""

    part: str  # ledger, store, archive, settings, halts, allocator
    name: str
    source: str
    status: str
    files: tuple[Mapping[str, Any], ...] = ()
    detail: str = ""
    seq: int | None = None
    hash: str | None = None

    @property
    def key(self) -> str:
        return f"{self.part}:{self.name}"

    def record(self) -> dict[str, Any]:
        out: dict[str, Any] = {"part": self.part, "name": self.name, "source": self.source, "status": self.status,
                               "files": [dict(f) for f in self.files], "detail": self.detail,
                               "restore": RESTORE_NOTES[self.part]}
        if self.part == "ledger":
            out.update(seq=self.seq, hash=self.hash)
        return out

    @classmethod
    def from_record(cls, rec: Mapping[str, Any]) -> "Part":
        return cls(str(rec["part"]), str(rec["name"]), str(rec.get("source", "")), str(rec["status"]),
                   tuple(rec.get("files") or ()), str(rec.get("detail", "")), rec.get("seq"), rec.get("hash"))


@dataclass(frozen=True)
class LedgerSnapshot:
    """A ledger as of its head anchor: the log's lines up to the anchor's ``seq`` and the anchor's own bytes."""

    log: bytes
    head: bytes
    seq: int
    hash: str


def _anchor(data: bytes, name: str) -> tuple[int, str]:
    """The anchor's (seq, hash), by the rule ``AppendLog.open`` reads it with."""
    try:
        head = json.loads(data.decode("utf-8"))
        seq, digest = head["seq"], head["hash"]
        if type(seq) is not int or seq < 0 or type(digest) is not str or not HEX64.fullmatch(digest) or (
                (seq == 0) != (digest == GENESIS)):
            raise ValueError("not an anchor")
    except (*_UNREADABLE, KeyError, TypeError):
        raise BackupError(f"{name}.head is unreadable: the ledger is damaged and is not backed up; repair it first "
                          "(docs/runbooks/LEDGER_REPAIR.md step 3)") from None
    return seq, digest


def ledger_snapshot(path: Path | str) -> LedgerSnapshot | None:
    """The ledger at ``path`` as of its head anchor, read while the engine may append (anchor first, then the log; the
    engine syncs each line before it moves the anchor). None when there is no ledger yet. BackupError for a damaged
    one, which is never copied over a good backup: no anchor beside a non-empty log, a log behind its anchor, or a
    different line at the anchor's ``seq``."""
    path = _real(path)
    try:
        head: bytes | None = anchor_path(path).read_bytes()
    except FileNotFoundError:
        head = None
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        raw = b""
    if head is None:
        if raw:
            raise BackupError(f"{path.name}: no head anchor beside a non-empty log: the ledger is damaged and is not "
                              "backed up; repair it first (docs/runbooks/LEDGER_REPAIR.md step 3)")
        return None
    seq, digest = _anchor(head, path.name)
    whole = raw.split(b"\n")[:-1]  # whole lines only: bytes after the last newline are a write in progress
    if len(whole) < seq:
        raise BackupError(f"{path.name} is behind its anchor ({len(whole)} < {seq}): the ledger is damaged and is not "
                          "backed up; repair it first (docs/runbooks/LEDGER_REPAIR.md step 3)")
    kept = whole[:seq]
    if seq:
        try:
            last = json.loads(kept[-1].decode("utf-8"))
        except _UNREADABLE:
            last = None
        if not isinstance(last, dict) or last.get("seq") != seq or last.get("hash") != digest:
            raise BackupError(f"{path.name}: line {seq} is not the line its anchor names: the ledger is damaged and is "
                              "not backed up; repair it first (docs/runbooks/LEDGER_REPAIR.md step 3)")
    return LedgerSnapshot(b"".join(line + b"\n" for line in kept), head, seq, digest)


def _backup_ledger(path: Path, work: Path) -> Part:
    real = _real(path)
    snap = ledger_snapshot(real)
    if snap is None:
        return Part("ledger", real.name, str(path), ABSENT, detail="no ledger yet")
    files = (_write_new(work, f"ledger/{real.name}", snap.log), _write_new(work, f"ledger/{real.name}.head", snap.head))
    return Part("ledger", real.name, str(path), OK, files, seq=snap.seq, hash=snap.hash)


def _backup_store(path: Path, work: Path) -> Part:
    src = _real(path)
    if not src.is_file():
        return Part("store", src.name, str(path), ABSENT)
    fd = os.open(src, os.O_RDONLY | _NOFOLLOW)
    try:
        try:
            fcntl.lockf(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)  # DuckDB's own lock: no writer can open the store meanwhile
        except OSError as exc:
            if exc.errno in _BUSY:
                return Part("store", src.name, str(path), BUSY,
                            detail="a writer has it open; it is copied at the next backup, never mid-write")
            raise
        # Only ``fd`` reads the store until the copy ends: POSIX drops a process's fcntl locks on a file as soon as any
        # descriptor it holds on that file is closed, so a second open and close here would let a writer in mid-copy.
        files = [_copy_from(fd, work, f"stores/{src.name}")]
        wal = src.with_name(src.name + ".wal")  # left by a writer that did not close cleanly: DuckDB replays it
        if wal.is_file() and not wal.is_symlink():
            files.append(_copy_path(wal, work, f"stores/{wal.name}"))
    finally:
        os.close(fd)
    return Part("store", src.name, str(path), OK, tuple(files))


def _backup_archive(folder: Path, work: Path) -> Part:
    src = _real(folder)
    if not src.is_dir():
        return Part("archive", src.name, str(folder), ABSENT)
    files: list[dict[str, Any]] = []
    manifest = src / ARCHIVE_MANIFEST
    if manifest.is_file() and not manifest.is_symlink():  # first: every line names a file already in place
        raw = manifest.read_bytes()
        files.append(_write_new(work, f"archive/{ARCHIVE_MANIFEST}", raw[:raw.rfind(b"\n") + 1]))
    for rel in _files_under(src):
        path = src / rel
        name = path.name
        if rel == ARCHIVE_MANIFEST or any(p.startswith(".") for p in Path(rel).parts) or name.endswith(".lock"):
            continue  # a copy in flight (.part), the mirror's lock
        if path.is_symlink() or not path.is_file():
            continue
        files.append(_copy_path(path, work, f"archive/{rel}"))
    return Part("archive", src.name, str(folder), OK, tuple(files))


def _backup_settings(path: Path, work: Path) -> Part:
    src = _real(path)
    if not src.is_file():
        return Part("settings", src.name, str(path), ABSENT)
    text = src.read_text(encoding="utf-8")
    safe = redact(text)  # the account ids are held only in the original (CONFIG_SCHEMA): never in a copy
    files = (_write_new(work, f"settings/{src.name}", safe.encode("utf-8")),)
    detail = ("account ids and token-shaped values are masked in this copy: type them again after a restore"
              if safe != text else "")
    return Part("settings", src.name, str(path), OK, files, detail=detail)


def _backup_json_folder(part: str, folder: Path, work: Path) -> Part:
    src = _real(folder)
    if not src.is_dir():
        return Part(part, src.name, str(folder), ABSENT)
    files: list[dict[str, Any]] = []
    for path in sorted(src.glob("*.json")):
        if path.is_symlink() or not path.is_file():
            continue
        data = path.read_bytes()  # each is replaced atomically by its writer, so one read is one version
        if account_numbers(data.decode("utf-8", "replace")):
            raise BackupError(f"{path.name} holds an account number in clear: not copied (no secrets in a backup)")
        files.append(_write_new(work, f"{part}/{path.name}", data))
    return Part(part, src.name, str(folder), OK, tuple(files))


def _failed(part: str, path: Path, exc: BaseException) -> Part:
    return Part(part, _real(path).name, str(path), FAILED, detail=redact(f"{type(exc).__name__}: {exc}"))


def _estimate(plan: BackupPlan) -> tuple[int, int]:
    """(total, largest) bytes a set copies, from the sources' sizes now."""
    sizes: list[int] = []
    for ledger in plan.ledgers:
        sizes += [_size(ledger), _size(anchor_path(_real(ledger)))]
    for store in plan.stores:
        sizes += [_size(store), _size(Path(str(store) + ".wal"))]
    for folder in (plan.archive, plan.halts, plan.allocator):
        if folder is not None and folder.is_dir():
            sizes += [_size(folder / rel) for rel in _files_under(folder)]
    if plan.settings is not None:
        sizes.append(_size(plan.settings))
    return sum(sizes), max(sizes, default=0)


# --- sets ----------------------------------------------------------------------------------------------------------

def stamp(at: dt.datetime) -> str:
    return as_utc(at, "at").strftime("%Y%m%dT%H%M%SZ")


def sets(destination: Path | str) -> list[Path]:
    """The finished sets in ``destination``, oldest first (``.partial`` ones and anything else are left out)."""
    dest = Path(destination)
    if not dest.is_dir():
        return []
    return sorted(p for p in dest.iterdir() if SET_NAME.fullmatch(p.name) and p.is_dir() and not p.is_symlink())


def read_manifest(set_dir: Path | str) -> dict[str, Any]:
    """A set's ``MANIFEST.json``, read strictly; ValueError when it is not a ``velocity.backup.v1`` manifest (one nested
    too deeply to read included: every caller then skips, keeps or refuses that set, never crashes; R2-P3-1)."""
    try:
        data = read_json_strict(Path(set_dir) / MANIFEST)
    except RecursionError:
        raise ValueError(f"{MANIFEST} is nested too deeply to read") from None
    parts = data.get("parts")
    if data.get("schema") != SCHEMA or not isinstance(parts, list) or not all(
            isinstance(p, dict) and isinstance(p.get("files"), list)
            and all(isinstance(f, dict) and isinstance(f.get("path"), str) for f in p["files"]) for p in parts):
        raise ValueError(f"not a {SCHEMA} manifest")
    return data


def _previous(dest: Path) -> tuple[Path, dict[str, Mapping[str, Any]]] | None:
    """The newest finished set whose manifest reads, and its files by path (for hard links to unchanged files)."""
    for set_dir in reversed(sets(dest)):
        try:
            manifest = read_manifest(set_dir)
        except (OSError, ValueError):
            continue
        return set_dir, {f["path"]: f for p in manifest["parts"] for f in p["files"]}
    return None


def _link_unchanged(work: Path, parts: list[Part], previous: tuple[Path, dict[str, Mapping[str, Any]]] | None) -> int:
    """Replace each copy whose bytes equal the previous set's file with a hard link to that file. The previous file is
    read and hashed first, so a copy is never swapped for one that changed on disk since. A volume without hard links
    (exFAT) keeps the copies."""
    if previous is None:
        return 0
    prev_dir, before = previous
    linked = 0
    for part in parts:
        for f in part.files:
            old_entry = before.get(f["path"])
            if old_entry is None or old_entry.get("sha256") != f["sha256"] or old_entry.get("size") != f["size"]:
                continue
            old, new = prev_dir / f["path"], work / f["path"]
            tmp = new.with_name(new.name + ".link")
            try:
                if old.is_symlink() or sha256_file(old) != f["sha256"]:
                    continue
                os.link(old, tmp)
                os.replace(tmp, new)
                linked += 1
            except OSError:
                tmp.unlink(missing_ok=True)
    return linked


def prune(destination: Path | str, keep: int = KEEP_SETS) -> list[Path]:
    """Delete finished sets older than the newest ``keep``. Never deleted: a set holding the newest good (``OK``) copy
    of any part, a set whose manifest cannot be read (kept as evidence), a ``.partial`` set, the copies a restore
    kept aside, or anything else in ``destination``."""
    found = sets(destination)
    manifests: dict[Path, dict[str, Any]] = {}
    for set_dir in found:
        try:
            manifests[set_dir] = read_manifest(set_dir)
        except (OSError, ValueError):
            pass
    newest_ok: dict[str, Path] = {}
    for set_dir in found:
        for p in manifests.get(set_dir, {}).get("parts", []):
            if p.get("status") == OK:
                newest_ok[f"{p.get('part')}:{p.get('name')}"] = set_dir
    keep_these = set(found[-keep:]) | set(newest_ok.values())
    removed = []
    for set_dir in found:
        if set_dir in keep_these or set_dir not in manifests:
            continue
        shutil.rmtree(set_dir)
        removed.append(set_dir)
    return removed


@dataclass(frozen=True)
class BackupResult:
    set_dir: Path
    complete: bool
    parts: tuple[Part, ...]
    linked: int = 0
    pruned: tuple[Path, ...] = ()

    @property
    def failed(self) -> list[Part]:
        return [p for p in self.parts if p.status == FAILED]


def take_backup(plan: BackupPlan, now: dt.datetime, *, copy_stores: bool = True,
                min_free: int = MIN_FREE_BYTES) -> BackupResult:
    """Write one set, rehearse it part by part, then name it as finished and prune. A part that cannot be copied, or
    whose copy fails its rehearsal, is ``FAILED`` (its files removed from the set) and the rest still counts: a busy
    store never costs the day's ledger copy. ``copy_stores=False`` marks the stores ``SKIPPED`` (the decision window).
    BackupError, with nothing written, for a refused destination or too little free space."""
    now = as_utc(now, "now")
    check_destination(plan)
    dest = _real(plan.destination)
    dest.mkdir(parents=True, exist_ok=True, mode=0o700)
    total, largest = _estimate(plan)
    free = shutil.disk_usage(dest).free
    if free - (total + largest) < min_free:  # the set, and the rehearsal's largest scratch copy
        raise BackupError(f"not enough free disk at {dest}: {free} bytes free, a set needs about {total + largest} and "
                          f"{min_free} must stay free (the ledger may share this disk); nothing was written")
    name = stamp(now)
    final, work = dest / name, dest / (name + PARTIAL)
    if final.exists() or work.exists():
        raise BackupError(f"a set named {name} already exists in {dest}; nothing was written")
    work.mkdir(mode=0o700)
    parts: list[Part] = []
    for ledger in plan.ledgers:
        parts.append(_guarded("ledger", ledger, _backup_ledger, ledger, work))
    for store in plan.stores:
        if copy_stores:
            parts.append(_guarded("store", store, _backup_store, store, work))
        else:
            parts.append(Part("store", _real(store).name, str(store), SKIPPED,
                              detail="inside the daily decision window: copied at the next backup"))
    if plan.archive is not None:
        parts.append(_guarded("archive", plan.archive, _backup_archive, plan.archive, work))
    if plan.settings is not None:
        parts.append(_guarded("settings", plan.settings, _backup_settings, plan.settings, work))
    if plan.halts is not None:
        parts.append(_guarded("halts", plan.halts, _backup_json_folder, "halts", plan.halts, work))
    if plan.allocator is not None:
        parts.append(_guarded("allocator", plan.allocator, _backup_json_folder, "allocator", plan.allocator, work))
    parts = _rehearse_new(work, parts, dest)
    linked = _link_unchanged(work, parts, _previous(dest))
    complete = all(p.status in DONE for p in parts)
    manifest = {"schema": SCHEMA, "set": name, "created_at": iso_z(now), "complete": complete, "linked": linked,
                "parts": [p.record() for p in parts]}
    write_json(work / MANIFEST, manifest)
    _fsync_tree(work)
    os.rename(work, final)
    _fsync_dir(dest)
    pruned = prune(dest, plan.keep)
    return BackupResult(final, complete, tuple(parts), linked, tuple(pruned))


def _guarded(part: str, path: Path, make: Callable[..., Part], *args: Any) -> Part:
    """One part's copy; any failure makes that part FAILED and leaves the others to go on: whatever one part's source
    holds never ends the day's backup of the rest (R2-P3-1)."""
    try:
        return make(*args)
    except Exception as exc:  # every error, by design: the set records it as that part's FAILED
        return _failed(part, path, exc)


def _rehearse_new(work: Path, parts: list[Part], dest: Path) -> list[Part]:
    """The rehearsal of a set being written: each copied part is restored into scratch and checked; a part that fails
    is FAILED, and its files leave the set (a set holds only copies that passed)."""
    scratch = Path(tempfile.mkdtemp(prefix=".rehearsal-", dir=dest))
    try:
        out = []
        for part in parts:
            if part.status != OK:
                out.append(part)
                continue
            problems, _ = _rehearse_part(work, part, scratch, keep=False)
            if problems:
                for f in part.files:
                    (work / f["path"]).unlink(missing_ok=True)
                out.append(Part(part.part, part.name, part.source, FAILED, (),
                                redact("its copy failed the rehearsal: " + "; ".join(problems)), part.seq, part.hash))
            else:
                out.append(part)
        return out
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


# --- the rehearsal -------------------------------------------------------------------------------------------------

@dataclass
class Rehearsal:
    """What a rehearsal restore found. ``ok`` when every part checked restored and read back as backed up."""

    set_dir: Path
    problems: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    checked: list[str] = field(default_factory=list)
    scratch: Path | None = None  # kept only when the caller named it

    @property
    def ok(self) -> bool:
        return not self.problems


def _in_part_folder(part: Part, rel: Any) -> bool:
    """Whether a manifest's ``path`` is a plain relative path inside its part's folder: never absolute, never ``..``,
    so a tampered manifest cannot make a rehearsal write outside its scratch folder (Juno's review, P3-11)."""
    if not isinstance(rel, str) or "\\" in rel or "\0" in rel:
        return False
    p = PurePosixPath(rel)
    return (not p.is_absolute() and str(p) == rel and ".." not in p.parts and len(p.parts) >= 2
            and p.parts[0] == PART_FOLDERS[part.part])


def _plain_name(name: str) -> bool:
    return bool(name) and name not in (".", "..") and not any(c in name for c in "/\\\0")


def _restore_files(set_dir: Path, part: Part, scratch: Path) -> list[str]:
    problems = []
    for f in part.files:
        if not _in_part_folder(part, f.get("path")):
            problems.append(f"{f.get('path')!r}: not a path inside the set's {PART_FOLDERS[part.part]}/ folder: "
                            "refused (a tampered manifest)")
            continue
        src = set_dir / f["path"]
        if src.is_symlink() or not src.is_file():
            problems.append(f"{f['path']}: missing from the set")
            continue
        got = _copy_path(src, scratch, f["path"], read_only=False)
        if got["sha256"] != f["sha256"] or got["size"] != f["size"]:
            problems.append(f"{f['path']}: its bytes are not the ones backed up (SHA-256 or size differs)")
    return problems


def _check_ledger(part: Part, scratch: Path) -> tuple[list[str], list[str]]:
    path = scratch / "ledger" / part.name
    try:
        with AppendLog.open(path) as log:  # the whole chain and the anchor, as every start checks them
            head, mode = log.head, log.mode
    except Exception as exc:  # whatever the reader raises, the copy does not open (R2-P3-1)
        return [f"ledger {part.name}: the restored copy does not open: {redact(_why(exc))}"], []
    try:
        anchor = json.loads(anchor_path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        anchor = {}
    if head != part.hash or anchor.get("seq") != part.seq or anchor.get("hash") != part.hash:
        return [f"ledger {part.name}: the restored copy is not at the backed-up seq {part.seq} and hash"], []
    return [], [f"ledger {part.name}: opens at seq {part.seq} ({mode or 'no mode yet'}); hash chain and anchor hold"]


def _check_store(part: Part, scratch: Path) -> tuple[list[str], list[str]]:
    import duckdb  # only a store's rehearsal needs it

    path = scratch / "stores" / part.name
    try:
        con = duckdb.connect(str(path), read_only=True)
        try:
            row = con.execute("SELECT count(*) FROM information_schema.tables").fetchone()
        finally:
            con.close()
    except duckdb.Error as exc:
        return [f"store {part.name}: DuckDB cannot open the restored copy: {redact(exc)}"], []
    return [], [f"store {part.name}: opens read-only ({row[0] if row else 0} tables)"]


def _check_archive(part: Part, scratch: Path) -> tuple[list[str], list[str]]:
    folder = scratch / "archive"
    records, unusable = read_lines(folder / ARCHIVE_MANIFEST)
    notes, odd = [], []
    for number, entry in records:
        digest, name = entry.get("sha256"), entry.get("file")
        if not isinstance(digest, str) or not HEX64.fullmatch(digest) or not isinstance(name, str) or not name:
            continue  # the archive's own unusable line, copied as it is; its readers skip it too
        file = folder / name
        if not file.is_file():
            odd.append(f"{name} (line {number}) is recorded but was not in the archive")
        elif sha256_file(file) != digest:
            odd.append(f"{name} (line {number}) differs from its record, as in the archive")
    seen, problems = first_seen(folder)
    notes.append(f"archive: {len(seen)} first-seen times read as the provider reads them; "
                 f"{len(unusable) + len(problems)} unusable manifest lines, copied as they were")
    notes += [f"archive: {line}" for line in odd]
    return [], notes


def _check_settings(part: Part, scratch: Path) -> tuple[list[str], list[str]]:
    path = scratch / "settings" / part.name
    try:
        text = path.read_text(encoding="utf-8")
        tomllib.loads(text)
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        return [f"settings {part.name}: not readable TOML: {redact(exc)}"], []
    if account_numbers(text):
        return [f"settings {part.name}: holds an account number in clear"], []
    return [], [f"settings {part.name}: reads as TOML" + (f"; {part.detail}" if part.detail else "")]


def _check_json(part: Part, scratch: Path) -> tuple[list[str], list[str]]:
    problems = []
    for f in part.files:
        try:
            read_json_strict(scratch / f["path"])
        except (OSError, ValueError) as exc:
            problems.append(f"{f['path']}: not readable JSON: {redact(exc)}")
    never = " (never restored: the high-water mark only moves forward)" if part.part == "allocator" else ""
    return problems, [f"{part.part}: {len(part.files)} file(s) read as JSON{never}"]


_CHECKS = {"ledger": _check_ledger, "store": _check_store, "archive": _check_archive, "settings": _check_settings,
           "halts": _check_json, "allocator": _check_json}


def _rehearse_part(set_dir: Path, part: Part, scratch: Path, *, keep: bool) -> tuple[list[str], list[str]]:
    """Restore one part into ``scratch`` and check it; (problems, notes). Any error, a file that cannot be read or
    written or a copy a reader chokes on, is a problem, never an exception, so one bad part never hides the others
    (Juno's S18-P05 review round 2, R2-P3-1)."""
    notes: list[str] = []
    if part.part not in PART_FOLDERS or not _plain_name(part.name):
        return [f"{part.key}: not a part a set holds, or not a plain file name: refused (a tampered manifest)"], notes
    try:
        problems = _restore_files(set_dir, part, scratch)
        if not problems:
            problems, notes = _CHECKS[part.part](part, scratch)
    except Exception as exc:  # every error, by design: it is this part's problem, the others go on
        problems = [f"{part.key}: {redact(f'{type(exc).__name__}: {exc}')}"]
    finally:
        if not keep:  # one part's scratch at a time, so a rehearsal needs room for its largest part only
            shutil.rmtree(scratch / PART_FOLDERS.get(part.part, "_"), ignore_errors=True)
    return problems, notes


def _is_finder_file(rel: str) -> bool:
    return bool(FINDER_FILE.fullmatch(PurePosixPath(rel).name))


def rehearse(set_dir: Path | str, *, scratch: Path | str | None = None, only: Collection[str] | None = None,
             apart_from: Iterable[Path | str] = ()) -> Rehearsal:
    """Restore a finished set into a scratch folder and check every part with Velocity's own readers (module doc). It
    only reads the set. ``scratch``, when given, must be new or empty and apart from every live folder and the backups
    (``check_scratch``: ``apart_from``, the set's own destination and this machine's runtime and data folders); the
    copy is laid out under ``<scratch>/rehearsal-<set>/`` and kept for the operator to look at. Otherwise a hidden
    scratch folder beside the set is used and removed. ``only``: part keys (``ledger:paper``): then only those parts'
    folders are listed against the manifest, so a file in another part never blocks them. Finder's ``.DS_Store`` and
    ``._*`` files are notes, never problems: they are never restored."""
    set_dir = Path(set_dir)
    report = Rehearsal(set_dir)
    try:
        manifest = read_manifest(set_dir)
        parts = [Part.from_record(p) for p in manifest["parts"]]
        chosen = [p for p in parts if only is None or p.key in only]
        listed_anywhere = {f["path"] for p in parts for f in p.files}
        listed = {f["path"] for p in chosen for f in p.files}
        folders = {PART_FOLDERS.get(p.part) for p in chosen}
    except (OSError, ValueError, KeyError, TypeError) as exc:
        report.problems.append(f"{MANIFEST}: cannot be read ({redact(exc)}): not a finished set")
        return report
    present = set(_files_under(set_dir)) - {MANIFEST}
    if only is not None:  # the parts asked for, only: a store deleted to free space never blocks the ledger's restore
        present = {rel for rel in present if PurePosixPath(rel).parts[0] in folders}
    finder = {rel for rel in present if _is_finder_file(rel)}
    report.notes += [f"{rel}: a Finder file, not part of the set; ignored, never restored" for rel in sorted(finder)]
    report.problems += [f"{rel}: in the set but not in its manifest"
                        for rel in sorted(present - listed_anywhere - finder)]
    report.problems += [f"{rel}: in the manifest but not in the set" for rel in sorted(listed - present)]
    keep = scratch is not None
    if scratch is not None:
        check_scratch(scratch, [*apart_from, _real(set_dir).parent, *_this_machine()])
        top = Path(scratch)
        if top.exists() and (not top.is_dir() or any(top.iterdir())):
            raise BackupError(f"the scratch folder {top} must be new or empty")
        top.mkdir(parents=True, exist_ok=True, mode=0o700)
        root = top / f"{REHEARSAL_FOLDER}{set_dir.name}"  # never the live layout at the folder's top (P1-1)
        root.mkdir(mode=0o700)
        report.scratch = root
    else:
        root = Path(tempfile.mkdtemp(prefix=".rehearsal-", dir=set_dir.parent))
    try:
        for part in chosen:
            if part.status != OK:
                report.notes.append(f"{part.key}: {part.status} in this set" + (f" ({part.detail})" if part.detail else ""))
                continue
            problems, notes = _rehearse_part(set_dir, part, root, keep=keep)
            report.problems += problems
            report.notes += notes
            report.checked.append(part.key)
        if only is not None and not set(only) <= set(report.checked):
            report.problems.append(f"not in this set as a good copy: {', '.join(sorted(set(only) - set(report.checked)))}")
    finally:
        if not keep:
            shutil.rmtree(root, ignore_errors=True)
    return report


# --- status --------------------------------------------------------------------------------------------------------

def status(destination: Path | str, now: dt.datetime) -> dict[str, Any]:
    """The sets in ``destination``: each one's parts, the newest complete set and its age, any unfinished set, and any
    hidden scratch folder a rehearsal or a restore's check left by a crash, or is using now (it may hold a copy of the
    ledger; Juno's R4 diff check, R4D-P3-3). Read-only: an agent may run it (and S18-P06's health check reads the newest
    set's age)."""
    now = as_utc(now, "now")
    dest = Path(destination).expanduser()
    found = dest.is_dir()
    out: dict[str, Any] = {"destination": str(dest), "sets": [], "newest_complete": None, "age_hours": None,
                           "unfinished": sorted(p.name for p in dest.glob(f"*{PARTIAL}")) if found else [],
                           "scratch_left_by_a_crash": sorted(p.name for glob in (".rehearsal-*", ".restore-check-*")
                                                             for p in dest.glob(glob)) if found else []}
    for set_dir in sets(dest):
        try:
            manifest = read_manifest(set_dir)
        except (OSError, ValueError) as exc:
            out["sets"].append({"set": set_dir.name, "readable": False, "error": redact(exc)})
            continue
        out["sets"].append({"set": set_dir.name, "readable": True, "complete": manifest.get("complete") is True,
                            "parts": {f"{p['part']}:{p['name']}": p["status"] for p in manifest["parts"]},
                            "ledgers": {p["name"]: p.get("seq") for p in manifest["parts"]
                                        if p["part"] == "ledger" and p["status"] == OK}})
        if manifest.get("complete") is True:
            out["newest_complete"] = set_dir.name
            made = dt.datetime.strptime(set_dir.name, "%Y%m%dT%H%M%SZ").replace(tzinfo=dt.timezone.utc)
            out["age_hours"] = round((now - made).total_seconds() / 3600, 1)
    return out


# --- the operator's ledger restore ---------------------------------------------------------------------------------

@dataclass(frozen=True)
class RestoreResult:
    ledger: Path
    set_name: str
    seq: int
    hash: str
    kept_aside: Path
    damaged_head: Mapping[str, Any] | None
    lost_intents: tuple[str, ...]
    record: Path
    not_damaged: bool = False  # the ledger was not shown damaged (it opened cleanly, or its check failed), and the
    # operator said --not-damaged


# What the ledger's reader raises, opening the check's work copy, for a ledger it cannot read: LedgerCorrupt and,
# until that reader raises LedgerCorrupt for them (velocity/ledger/log.py, _verify; the ledger owner's), the plain
# errors of a line that is JSON but not an object or is nested too deeply (R2-P3-1). Only these show damage: any other
# error (memory, a defect) leaves it unknown, and an unknown ledger is never replaced without the operator's
# --not-damaged (P2-2). A disk error is not among them: the reader then touches only the work copy, on the backup
# drive (its lock file, a caught-up anchor), whose errors are not the ledger's (R3-P3-1). Nor is LedgerRefused, though
# it is a ValueError: opened with no ``mode`` or ``adopt``, the reader raises it only for its own lock in the work
# folder (a failed flock, a lock file it cannot stat), so ``_current_ledger`` catches it first, as unknown (R4-P3-1).
# The live files' own read errors are checked before, in ``_current_ledger``
_DOES_NOT_OPEN = (LedgerCorrupt, ValueError, AttributeError, TypeError, KeyError, IndexError, RecursionError)
# Errors of this process or this machine, never of a file: no file descriptor or memory left (R3-P3-1)
_NOT_THE_FILES = frozenset({errno.EMFILE, errno.ENFILE, errno.ENOMEM})


def _hashes(raw: bytes) -> dict[int, str]:
    """``seq`` -> ``hash`` of every readable line of a log; an unreadable line is skipped."""
    out: dict[int, str] = {}
    for line in raw.split(b"\n"):
        try:
            rec = json.loads(line.decode("utf-8"))
        except _UNREADABLE:
            continue
        if isinstance(rec, dict) and type(rec.get("seq")) is int and isinstance(rec.get("hash"), str):
            out.setdefault(rec["seq"], rec["hash"])
    return out


def _unchecked(exc: BaseException) -> tuple[None, str]:
    """The check failed for a reason that shows no damage (``_current_ledger``): unknown, so never taken as damage."""
    return None, redact(f"it could not be checked ({type(exc).__name__}: {exc}), so whether it is damaged is unknown")


def _current_ledger(target: Path, part: Part, restored: Mapping[int, str], work: Path) -> tuple[bool | None, str]:
    """Whether the live ledger is damaged, as a start would find it: (damaged, what was found; free text); damaged is
    None when the check itself failed for a reason that shows no damage. Its files are copied into ``work`` and opened
    there with ``AppendLog.open``, the reader every start uses; the live files are only read (an open in place could
    write a new anchor). No ``.head`` is damage: a ledger is anchored before its first line, so a missing one was
    lost, alone or with the whole ledger (Juno's S18-P05 review, P2-2). A line that is JSON but not an object, or
    nested too deeply, is damage too: it stops every start just the same, and this is the step that repairs it
    (``_DOES_NOT_OPEN``; R2-P3-1). The live files are read first, alone: a read error there is damage, since a start
    cannot read them either, unless it is this process's own (no file descriptor or memory left). The work copy is
    written, and opened, in steps of their own: ``work`` lies on the backup drive, so a disk error there (a full
    drive, no file descriptor left, a lock that fails) is not the ledger's and shows nothing (R3-P3-1, R4-P3-1). Two
    such errors still show as damage, as the reader turns them into LedgerCorrupt (velocity/ledger/log.py; the ledger
    owner's): an unreadable ``.head`` of the work copy, and a short write of its caught-up anchor. Any other error is
    caught as well, never a traceback, but shows nothing."""
    anchor = anchor_path(target)
    if not anchor.exists() and not anchor.is_symlink():
        return True, "its .head is missing (lost, alone or with the whole ledger)"
    try:
        live = {src.name: _read_whole(src) for src in (target, anchor) if src.exists() or src.is_symlink()}
    except OSError as exc:
        if exc.errno in _NOT_THE_FILES:
            return _unchecked(exc)
        return True, redact(f"it does not open: {_why(exc)}")
    except Exception as exc:  # memory, a defect: no sign of damage, so never taken as damage (fail closed)
        return _unchecked(exc)
    try:
        for name, data in live.items():
            _write_new(work, name, data, read_only=False)
    except Exception as exc:  # the backup drive's error (ENOSPC, EMFILE), not the ledger's: unknown (R3-P3-1)
        return _unchecked(exc)
    try:
        with AppendLog.open(work / target.name) as log:
            records = list(log.records())
    except LedgerRefused as exc:  # its lock in work, on the backup drive (ENOLCK, EIO): not the ledger's (R4-P3-1)
        return _unchecked(exc)
    except _DOES_NOT_OPEN as exc:
        return True, redact(f"it does not open: {_why(exc)}")
    except Exception as exc:  # a disk error in work (R3-P3-1), memory, a defect: no sign of damage (fail closed)
        return _unchecked(exc)
    n = len(records)
    if n >= part.seq and (part.seq == 0 or records[part.seq - 1].get("hash") == part.hash):
        how = f"at or beyond the set's seq {part.seq} with the same history, so a restore would only lose records"
    elif n < part.seq and (n == 0 or restored.get(n) == records[-1].get("hash")):
        how = f"behind the set's seq {part.seq} with the same history (a whole folder put back?)"
    else:
        how = "with another history than the set's"
    return False, f"it opens cleanly at seq {n}, {how}"


def _damaged_view(target: Path, restored: Mapping[int, str], restored_seq: int) -> dict[str, Any]:
    """What the damaged files still say (LEDGER_REPAIR step 3.5.1): the damaged anchor's seq and hash; the first seq at
    or below the restored one whose line has another hash than the restored copy's (another history: a fork; Juno's
    review, P3-12); and every readable line after the restored ``seq``, with the ``intent_id`` of each
    ``order_intent`` among them."""
    head: dict[str, Any] | None = None
    note = "absent"
    try:
        head_bytes = anchor_path(target).read_bytes()
        seq, digest = _anchor(head_bytes, target.name)
        head, note = {"seq": seq, "hash": digest}, "read"
    except FileNotFoundError:
        pass
    except (OSError, BackupError):
        note = "unreadable"
    later, intents, other = 0, [], None
    try:
        raw = target.read_bytes()
    except OSError:
        raw = b""
    for line in raw.split(b"\n"):
        try:
            rec = json.loads(line.decode("utf-8"))
        except _UNREADABLE:  # a line nested too deeply is skipped like any unreadable one (R2-P3-1)
            continue
        if not isinstance(rec, dict) or type(rec.get("seq")) is not int or rec["seq"] < 1:
            continue
        if rec["seq"] <= restored_seq:
            if rec.get("hash") != restored.get(rec["seq"]) and (other is None or rec["seq"] < other):
                other = rec["seq"]
            continue
        later += 1
        if rec.get("kind") == "order_intent" and isinstance(rec.get("intent_id"), str):
            intents.append(rec["intent_id"])
    return {"head": head, "head_was": note, "first_seq_unlike_restored": other,
            "readable_lines_after_restored_seq": later, "order_intents_after_restored_seq": intents}


NEXT_STEPS = (
    "No new order until Velocity's start-up reconciliation with IBKR is CLEAN (IBKR is truth for holdings).",
    "List the lost range: the restored seq against what the damaged files reached (the damaged .head, the damaged "
    "log's readable lines, any newer copy); write down every order_intent and intent_id in it.",
    "Check IBKR for each by orderRef (TWS or the Client Portal for today, Flex statements for earlier days), and look "
    "for any Velocity orderRef IBKR shows that the restored ledger does not hold.",
    "Move the intent allocator's high-water mark past every intent id found, so no orderRef is issued twice. This "
    "restore did not read or write the allocator's folder: its mark is never rolled back.",
    "The halt file was not restored with the ledger: check it with scripts/velocity_kill.py --mode <MODE> status "
    "(docs/runbooks/KILL_COMMAND.md).",
)


def _set_modes(set_dir: Path, name: str, log_bytes: bytes, head_bytes: bytes) -> set[str]:
    """The modes the set's ledger records name (``restore_ledger``'s one file per mode, R2-5). Its log and ``.head``
    are copied into a hidden folder beside the sets and opened there with no ``mode``, as ``_current_ledger`` opens its
    copy, and the records' modes are read here: so "not a PAPER ledger" is said only for a real mismatch, never for
    the reader's other refusals (Juno's R4 diff check, R4D-P3-2). That folder lies on the backup drive: any error in
    it (a full drive, no file descriptor left, a lock that fails there) refuses with nothing changed, never "NOT
    COMPLETE", and a cleanup that fails never hides the verdict (R4D-P3-1)."""
    try:
        with tempfile.TemporaryDirectory(prefix=".restore-check-", dir=set_dir.parent,
                                         ignore_cleanup_errors=True) as tmp:
            (Path(tmp) / name).write_bytes(log_bytes)
            (Path(tmp) / f"{name}.head").write_bytes(head_bytes)
            with AppendLog.open(Path(tmp) / name) as log:
                return {rec["mode"] for rec in log.records() if isinstance(rec.get("mode"), str)}
    except Exception as exc:  # before the runtime lock: nothing outside this folder was touched
        raise RestoreRefused(f"the set's ledger could not be checked in the backup folder "
                             f"({redact(f'{type(exc).__name__}: {exc}')}); nothing was changed") from None


def restore_ledger(set_dir: Path | str, ledger: Path | str, *, mode: Mode | str, words: str, layout: RuntimeLayout,
                   data_dir: Path | str, now: dt.datetime, not_damaged: bool = False) -> RestoreResult:
    """The operator's restore of one mode's ledger, log and ``.head`` together, from a finished set (LEDGER_REPAIR.md
    step 3). Never called by Velocity itself: only by ``scripts/velocity_backup.py restore-ledger`` on a terminal.

    In order, stopping at the first refusal (``RestoreRefused``; nothing changed unless the message says so): the
    operator's words; a connected mode; the layout (``check_layout``: the ledger apart from the runtime folder and the
    allocator); a finished set whose ledger part is good and rehearses (chain and anchor), and holds this mode's
    records; the runtime lock (the service is stopped) and the ledger's own lock (no writer); and a live ledger that is
    damaged: one that opens cleanly, or whose check fails for a reason that shows no damage (``_current_ledger``), is
    refused unless ``not_damaged`` (the operator's ``--not-damaged``, recorded).
    Then the damaged log and ``.head`` are copied aside (``before-restore/<stamp>-<name>`` in the destination; never
    deleted), ``RESTORE.json`` is written beside them (state ``started``), the set's log and then its ``.head`` replace
    them (a crash between the two leaves a log behind its anchor, which refuses to open), and the restored ledger is
    opened to check it; the record's state becomes ``done`` or ``incomplete``. It holds the operator's words, the
    restored seq, the lost range the damaged files still show and the steps that come next (``NEXT_STEPS``).

    The intent allocator's folder is never read or written: its high-water mark is not rolled back."""
    now = as_utc(now, "now")
    words = " ".join(str(words).split())
    if not words:
        raise RestoreRefused("a restore records the operator's own words: give --words; nothing was changed")
    try:
        mode = Mode(mode)
    except ValueError:
        raise RestoreRefused(f"unknown mode {mode!r}; nothing was changed") from None
    if not mode.connects:
        raise RestoreRefused(f"{mode.value} keeps no ledger on disk; nothing was changed")
    target = _real(ledger)
    try:
        check_layout(layout, ledger_path=target, data_dir=Path(data_dir))
    except LayoutError as exc:
        raise RestoreRefused(f"{exc}; nothing was changed") from None
    allocator = _real(layout.allocator)
    if same_or_inside(target, allocator) or same_or_inside(allocator, target.parent):
        raise RestoreRefused("the ledger and the allocator's high-water mark must be apart; nothing was changed")
    set_dir = _real(set_dir)
    if not SET_NAME.fullmatch(set_dir.name):
        raise RestoreRefused(f"{set_dir.name} is not a finished set (a .partial set is never restored); nothing was "
                             "changed")
    try:
        manifest = read_manifest(set_dir)
    except (OSError, ValueError) as exc:
        raise RestoreRefused(f"the set's manifest cannot be read ({redact(exc)}); nothing was changed") from None
    part = next((Part.from_record(p) for p in manifest["parts"]
                 if p.get("part") == "ledger" and p.get("name") == target.name), None)
    if part is None or part.status != OK or part.seq is None or part.hash is None:
        raise RestoreRefused(f"the set {set_dir.name} holds no good copy of the ledger {target.name}; nothing was "
                             "changed")
    report = rehearse(set_dir, only={part.key})
    if not report.ok:
        raise RestoreRefused(f"the set's ledger failed its rehearsal: {'; '.join(report.problems)}; nothing was changed")
    log_bytes = (set_dir / "ledger" / target.name).read_bytes()
    head_bytes = (set_dir / "ledger" / f"{target.name}.head").read_bytes()
    by_path = {f["path"]: f["sha256"] for f in part.files}
    if (hashlib.sha256(log_bytes).hexdigest() != by_path.get(f"ledger/{target.name}")
            or hashlib.sha256(head_bytes).hexdigest() != by_path.get(f"ledger/{target.name}.head")):
        raise RestoreRefused("the set's ledger changed after its rehearsal; nothing was changed")
    other = _set_modes(set_dir, target.name, log_bytes, head_bytes) - {mode.value}
    if other:  # one file per mode (R2-5)
        raise RestoreRefused(f"the set's ledger is not a {mode.value} ledger (it holds {', '.join(sorted(other))} "
                             "records: one file per mode); a ledger is never copied to make it fit; nothing was "
                             "changed")
    try:
        runtime_lock = RuntimeLock.acquire(layout.lock_path, now=now)
    except AlreadyRunning:
        raise RestoreRefused("a Velocity process holds the runtime lock: stop the service first; nothing was changed") \
            from None
    with runtime_lock:
        return _replace(set_dir, part, target, log_bytes, head_bytes, mode, words, now, not_damaged)


def _replace(set_dir: Path, part: Part, target: Path, log_bytes: bytes, head_bytes: bytes, mode: Mode, words: str,
             now: dt.datetime, not_damaged: bool) -> RestoreResult:
    """The restore itself, under the runtime lock (see ``restore_ledger``)."""
    assert part.seq is not None and part.hash is not None
    restored = _hashes(log_bytes)
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    lock_fd = os.open(target.with_name(target.name + ".lock"), os.O_WRONLY | os.O_CREAT | os.O_APPEND | _NOFOLLOW,
                      0o600)
    try:
        try:
            fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)  # AppendLog's own lock: no writer may hold the ledger
        except OSError:
            raise RestoreRefused(f"{target.name} is open for writing: stop its writer first "
                                 "(docs/runbooks/LEDGER_REPAIR.md step 5); nothing was changed") from None
        # A cleanup that fails (no file descriptor left: the check's own error) never hides the check's verdict; the
        # folder it leaves holds at most a copy of the ledger, and the runbook says to delete it (R4-P3-2)
        with tempfile.TemporaryDirectory(prefix=".restore-check-", dir=set_dir.parent,
                                         ignore_cleanup_errors=True) as tmp:
            damaged, found = _current_ledger(target, part, restored, Path(tmp))
        if not damaged and not not_damaged:  # sound (False) or unknown (None): never replaced without the word
            shown = "is not damaged" if damaged is False else "is not shown to be damaged"
            raise RestoreRefused(f"the {mode.value} ledger {target.name} {shown}: {found}. A restore is only "
                                 "for a damaged ledger (docs/runbooks/LEDGER_REPAIR.md step 3); to replace a sound "
                                 "one anyway, say so with --not-damaged (it is recorded); nothing was changed")
        aside = set_dir.parent / BEFORE_RESTORE / f"{stamp(now)}-{target.name}"
        if aside.exists():
            raise RestoreRefused(f"{aside} already exists; nothing was changed")
        aside.mkdir(parents=True, mode=0o700)
        for src in (target, anchor_path(target)):
            if src.is_file() and not src.is_symlink():
                _copy_path(src, aside, src.name)
        _fsync_dir(aside)
        view = _damaged_view(target, restored, part.seq)
        record: dict[str, Any] = {
            "schema": RESTORE_SCHEMA, "at": iso_z(now), "state": "started", "words": redact(words),
            "set": set_dir.name, "ledger": str(target), "mode": mode.value,
            "restored": {"seq": part.seq, "hash": part.hash},
            "before": {"damaged": damaged, "found": found, "operator_said": "--not-damaged" if not_damaged else None},
            "damaged": view, "kept_aside": str(aside),
            "allocator": "not read or written: move its high-water mark past every intent id found "
                         "(docs/runbooks/LEDGER_REPAIR.md step 3.5.3)",
            "next": list(NEXT_STEPS)}
        record_path = aside / RESTORE_RECORD
        write_json(record_path, record)  # before the ledger is touched: a crash leaves the record "started" (P3-1)
        write_bytes(target, log_bytes)  # the log first: a crash before the anchor leaves it behind its anchor
        write_bytes(anchor_path(target), head_bytes)
    finally:
        os.close(lock_fd)
    problem = ""
    try:
        with AppendLog.open(target, mode=mode.value) as log:
            if log.head != part.hash:
                problem = "the ledger opens at another hash"
    except Exception as exc:  # whatever the reader raises: the record says "incomplete", never stays "started"
        problem = redact(f"the ledger does not open ({_why(exc)})")
    record.update(state="incomplete" if problem else "done", problem=problem or None)
    write_json(record_path, record)
    if problem:
        raise RestoreRefused(f"RESTORED, BUT {problem}: the files that were there and {RESTORE_RECORD} are in "
                             f"{aside}; no orders; ask Claude and Juno")
    return RestoreResult(target, set_dir.name, part.seq, part.hash, aside, view["head"],
                         tuple(view["order_intents_after_restored_seq"]), record_path, not damaged)
