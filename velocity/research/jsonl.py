"""Append-only JSON Lines for research records (S06-P02; Juno's S06-P02 review, must-fix 1 and should-fix 6).

Two files use it: the mirror's ``manifest.jsonl`` (the one record of first-seen times) and the report request list.
- **One writer at a time:** a writer holds an exclusive ``flock`` on a sibling ``<name>.lock`` while it reads,
  decides and appends (``locked``), so two writers never interleave. Readers never take the lock and never write.
- **Append:** new lines go out with ``O_APPEND`` in one write and are fsynced before ``append_lines`` returns. When
  the file's last line was torn (a crash mid-write), a newline goes first, so the torn bytes stay a line of their own
  and the new record is kept whole.
- **Read:** a line that is not a JSON object (torn, broken, a list) is skipped and named in the problems, never
  raised: one bad line must not stop the research feed or the request list.
"""

from __future__ import annotations

import contextlib
import fcntl
import json
import os
import time
from pathlib import Path
from typing import Any, Iterator, Mapping, Sequence

LOCK_WAIT_SECONDS = 30.0


class LockBusy(RuntimeError):
    """Another writer held the lock for longer than the wait."""


@contextlib.contextmanager
def locked(path: Path, wait_s: float | None = None) -> Iterator[None]:
    """Hold an exclusive ``flock`` on ``<path>.lock`` for the block; ``LockBusy`` after ``wait_s`` seconds
    (``LOCK_WAIT_SECONDS`` by default)."""
    lock_path = path.with_name(path.name + ".lock")
    fd = os.open(lock_path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        deadline = time.monotonic() + (LOCK_WAIT_SECONDS if wait_s is None else wait_s)
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise LockBusy(f"{path.name}: another writer holds {lock_path.name}") from None
                time.sleep(0.05)
        yield
    finally:
        os.close(fd)  # closing the descriptor releases the lock


def read_lines(path: Path) -> tuple[list[tuple[int, dict[str, Any]]], list[str]]:
    """(line number, object) for every readable line, and a problem for every unreadable one. A missing file is
    empty. Lines are split on ``\\n`` only. A file that cannot be opened raises ``OSError`` (the caller decides)."""
    if not path.exists():
        return [], []
    records: list[tuple[int, dict[str, Any]]] = []
    problems: list[str] = []
    for number, line in enumerate(path.read_bytes().split(b"\n"), 1):
        if not line.strip():
            continue
        try:
            value = json.loads(line.decode("utf-8"))
        except (UnicodeDecodeError, ValueError, RecursionError) as exc:
            problems.append(f"{path.name} line {number}: not valid JSON ({exc!s:.80}); skipped")
            continue
        if not isinstance(value, dict):
            problems.append(f"{path.name} line {number}: not a JSON object; skipped")
            continue
        records.append((number, value))
    return records, problems


def _ends_torn(path: Path) -> bool:
    with path.open("rb") as handle:
        handle.seek(0, os.SEEK_END)
        if handle.tell() == 0:
            return False
        handle.seek(-1, os.SEEK_END)
        return handle.read(1) != b"\n"


def _fsync_dir(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def append_lines(path: Path, records: Sequence[Mapping[str, Any]]) -> None:
    """Append the records as JSON lines and fsync. Call it only inside ``locked(path)``."""
    if not records:
        return
    data = "".join(json.dumps(dict(r), sort_keys=True) + "\n" for r in records).encode("utf-8")
    created = not path.exists()
    if not created and _ends_torn(path):
        data = b"\n" + data
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    try:
        view = memoryview(data)
        while view:  # one write in practice; a short write is finished, never left torn
            view = view[os.write(fd, view):]
        os.fsync(fd)
    finally:
        os.close(fd)
    if created:
        _fsync_dir(path.parent)
