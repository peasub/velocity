"""Log rotation by days, never the ledger (S18-P05; ARCHITECTURE §6.1). Finch's build; PROPOSED until Juno's check.

- **Which logs:** each launchd job's ``<runtime>/logs/<job>.log`` (``paper``, ``rehearsal``, ``research-load``,
  ``housekeeping``) and the paper Gateway's ``~/velocity-ibc/logs/paper-gateway.log`` (``GATEWAY_LOG``, a parameter;
  Juno's S18-P10 review P3-6: it grows with every Gateway window event). Nothing else: a plan names each file, and no
  file is found by a pattern.
- **How:** launchd holds each log open for its job (``StandardOutPath``), so a log is copied and then cut to zero in
  place (copy-truncate), never renamed: launchd keeps writing to the same file. The copy goes to ``<log>.<UTC date>``
  beside it (appended to when rotation runs twice in a day), each line through ``velocity.reporting.redact``: the
  Gateway's log holds the paper account id in its window titles (docs/runbooks/IMAC_PAPER_GATEWAY.md), and the copies
  keep it masked. Rotated copies older than ``keep_days`` days are deleted; a live log never is.
- **Never the ledger:** a plan is refused before anything is read (``check_rotation``) when a log is not an absolute
  path to a ``.log`` file, is a link, has a second name (a hard link: ``ln <ledger> logs/paper.log`` passes every
  name and folder rule; Juno's S18-P05 review, P2-4), is named twice, or is, or lies in, a folder it must never touch:
  each ledger's folder (log, ``.head``, ``.lock``) and the data folder (``default_rotation``), its name compared
  without case, as the iMac's APFS disk compares it (``layout.same_or_inside``; R2-P3-4). The file opened is
  checked again (a regular file with one name) before it is read or cut. Deletion matches only
  ``<log name>.<YYYY-MM-DD>`` beside a listed log. The ledger is append-only and hash-chained (DATA_CONTRACTS §3).
- **One log at a time:** a log that cannot be rotated (a disk error, a second name that appeared since the check) is
  ``FAILED`` with its reason, and the others are still rotated (Juno's review, P3-13).

KNOWN LIMITATIONS: a line written in the instant between the last read and the cut is lost (copy-truncate's gap). A
writer that does not append (no ``O_APPEND``) keeps its offset after the cut, which leaves NUL bytes at the start of
the log: they are left out of the copy and counted (``nul_prefix``), so the operator sees it. That launchd opens
``StandardOutPath`` to append is INFERRED, to be seen in S18-P08's drill. Rotation runs without the Keychain, so only
``redact``'s shape rules apply (no registered secret). The copies are plain text, not compressed.
"""

from __future__ import annotations

import datetime as dt
import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path

from velocity.data.bars import as_utc
from velocity.reporting.redact import redact
from velocity.runtime.layout import RuntimeLayout, same_or_inside
from velocity_resources.persistence import full_fsync

GATEWAY_LOG = Path.home() / "velocity-ibc" / "logs" / "paper-gateway.log"  # S18-P10's job (com.velocity.paper-gateway)
JOB_LOGS = ("paper", "rehearsal", "research-load", "housekeeping")  # <runtime>/logs/<job>.log, one per launchd job
KEEP_DAYS = 14  # PROPOSED (Finch, S18-P05; Juno checks): two weeks of daily copies beside each log
CHUNK = 1 << 20
_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
ROTATED, EMPTY, ABSENT, FAILED = "ROTATED", "EMPTY", "ABSENT", "FAILED"


class RotationError(ValueError):
    """The rotation plan is unsafe; nothing was read, copied, cut or deleted."""


@dataclass(frozen=True)
class RotationPlan:
    """The logs to rotate, how many days of copies to keep, and the paths no log may be or lie in."""

    logs: tuple[Path, ...]
    keep_days: int = KEEP_DAYS
    never_touch: tuple[Path, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "logs", tuple(Path(p).expanduser() for p in self.logs))
        object.__setattr__(self, "never_touch", tuple(Path(p).expanduser() for p in self.never_touch))
        if type(self.keep_days) is not int or self.keep_days < 1:
            raise RotationError(f"keep_days must be a whole number of days from 1, not {self.keep_days!r}")


def default_rotation(layout: RuntimeLayout | None = None, *, gateway_log: Path | str = GATEWAY_LOG,
                     ledgers: tuple[Path, ...] = (), data_dir: Path | str | None = None,
                     keep_days: int = KEEP_DAYS) -> RotationPlan:
    """The iMac's plan: the launchd jobs' logs and the paper Gateway's, never the ledgers' folders or the data folder."""
    layout = layout or RuntimeLayout.default()
    never = tuple(Path(p).expanduser().resolve().parent for p in ledgers)
    if data_dir is not None:
        never += (Path(data_dir).expanduser(),)
    return RotationPlan(tuple(layout.log_path(job) for job in JOB_LOGS) + (Path(gateway_log),), keep_days, never)


def _second_name(log: Path, names: int) -> str:
    return (f"{log} has {names} names (a hard link): it could be the ledger under another name, so rotation never "
            "cuts it")


def check_rotation(plan: RotationPlan) -> None:
    """Refuse an unsafe plan (module doc); returns None when every log is safe to copy, cut and prune beside."""
    seen: set[Path] = set()
    never = [p.resolve() for p in plan.never_touch]
    for log in plan.logs:
        if not log.is_absolute():
            raise RotationError(f"a log must be an absolute path, not {log}")
        if not log.name.endswith(".log") or log.name == ".log" or log.name.startswith("."):
            raise RotationError(f"{log} is not a .log file: rotation never touches anything else")
        if log.is_symlink():
            raise RotationError(f"{log} is a link: rotation never follows one (it could name the ledger)")
        try:
            names = os.lstat(log).st_nlink
        except FileNotFoundError:
            names = 1  # no log yet: nothing to cut (ABSENT)
        if names != 1:
            raise RotationError(_second_name(log, names))
        real = log.resolve()
        if real in seen:
            raise RotationError(f"{log} is named twice")
        seen.add(real)
        for folder in never:  # compared without case, as the iMac's APFS disk compares names (R2-P3-4)
            if same_or_inside(real, folder) or same_or_inside(real.parent, folder):
                raise RotationError(f"{log} lies in {folder}, which rotation never touches (the ledger and the data "
                                    "folder: append-only, hash-chained, DATA_CONTRACTS §3)")


@dataclass(frozen=True)
class Rotated:
    """What happened to one log: ``ROTATED`` (``copied`` bytes went to ``copy``), ``EMPTY``, ``ABSENT`` or ``FAILED``
    (``detail`` says why, through ``redact``)."""

    log: Path
    status: str
    copied: int = 0
    copy: Path | None = None
    pruned: tuple[Path, ...] = ()
    nul_prefix: int = 0
    detail: str = ""


def rotated_name(log: Path, day: dt.date) -> Path:
    return log.with_name(f"{log.name}.{day.isoformat()}")


def _redacted(data: bytes) -> bytes:
    text = data.decode("utf-8", "replace")
    return "\n".join(redact(line) for line in text.split("\n")).encode("utf-8")


class _Copy:
    """The day's copy of one log, appended to line by line through ``redact``; a line split across reads is kept whole."""

    def __init__(self, path: Path) -> None:
        self.fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND | _NOFOLLOW, 0o600)
        self.carry = b""
        self.nul = 0
        self.started = False

    def feed(self, data: bytes) -> None:
        if not self.started:  # a writer without O_APPEND writes at its old offset after a cut: NULs before its text
            stripped = data.lstrip(b"\0")
            self.nul += len(data) - len(stripped)
            data = stripped
            self.started = bool(data)
        data = self.carry + data
        cut = data.rfind(b"\n") + 1
        self.carry = data[cut:]
        if cut:
            _write_all(self.fd, _redacted(data[:cut]))

    def close(self) -> None:
        try:
            if self.carry:
                _write_all(self.fd, _redacted(self.carry))
            full_fsync(self.fd)
        finally:
            os.close(self.fd)

    def abort(self) -> None:
        os.close(self.fd)


def _write_all(fd: int, data: bytes) -> None:
    view = memoryview(data)
    while view:
        view = view[os.write(fd, view):]


def _rotate_one(log: Path, day: dt.date) -> Rotated:
    try:
        fd = os.open(log, os.O_RDWR | _NOFOLLOW)
    except FileNotFoundError:
        return Rotated(log, ABSENT)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise RotationError(f"{log} is not a regular file")
        if st.st_nlink != 1:  # the file opened, not only the name checked: a hard link made since is refused too
            raise RotationError(_second_name(log, st.st_nlink))
        copy: _Copy | None = None
        offset = 0
        try:
            for _ in range(4):  # what the writer adds while this copies is copied too, a few times over
                size = os.fstat(fd).st_size
                if size <= offset:
                    break
                while offset < size:
                    chunk = os.pread(fd, min(CHUNK, size - offset), offset)
                    if not chunk:
                        break
                    if copy is None:
                        copy = _Copy(rotated_name(log, day))
                    copy.feed(chunk)
                    offset += len(chunk)
        except BaseException:
            if copy is not None:
                copy.abort()  # the log is not cut: the next rotation copies it again
            raise
        if copy is None:
            return Rotated(log, EMPTY)
        copy.close()  # durable before the log is cut; a failure here raises and leaves the log whole
        os.ftruncate(fd, 0)
        return Rotated(log, ROTATED, offset, rotated_name(log, day), nul_prefix=copy.nul)
    finally:
        os.close(fd)


def _prune(log: Path, day: dt.date, keep_days: int) -> tuple[Path, ...]:
    """Delete ``<log>.<date>`` copies beside ``log`` dated ``keep_days`` days or more before ``day``."""
    pattern = re.compile(re.escape(log.name) + r"\.(\d{4}-\d{2}-\d{2})")
    removed = []
    if not log.parent.is_dir():
        return ()
    for entry in sorted(log.parent.iterdir()):
        found = pattern.fullmatch(entry.name)
        if not found or entry.is_symlink() or not entry.is_file():
            continue
        try:
            dated = dt.date.fromisoformat(found.group(1))
        except ValueError:
            continue
        if (day - dated).days >= keep_days:
            entry.unlink()
            removed.append(entry)
    return tuple(removed)


def rotate(plan: RotationPlan, now: dt.datetime) -> list[Rotated]:
    """Rotate every log of a checked plan (``check_rotation`` first: an unsafe plan touches nothing), then delete the
    copies older than ``keep_days``. The copies are named by ``now``'s UTC date. A log that fails is ``FAILED``, and
    the others go on."""
    check_rotation(plan)
    day = as_utc(now, "now").date()
    out = []
    for log in plan.logs:
        try:
            result = _rotate_one(log, day)
        except (OSError, RotationError) as exc:
            out.append(Rotated(log, FAILED, detail=redact(f"{type(exc).__name__}: {exc}")))
            continue
        try:
            pruned, detail = _prune(log, day, plan.keep_days), ""
        except OSError as exc:
            pruned, detail = (), redact(f"old copies not pruned: {type(exc).__name__}: {exc}")
        out.append(Rotated(result.log, result.status if not detail else FAILED, result.copied, result.copy, pruned,
                           result.nul_prefix, detail))
    return out
