"""One Velocity process at a time: the exclusive lock on the runtime folder (S18-P02; ARCHITECTURE §5.1 rule 4, §6.3).

- ``RuntimeLock.acquire`` takes a non-blocking exclusive ``flock`` on ``<runtime>/run/velocity.lock``. A second copy
  gets ``AlreadyRunning`` and stops; it never waits and never touches the first. The kernel drops the lock when the
  holder exits, however it exits (a crash, SIGKILL, a power cut), so a stale lock file never blocks a restart.
- **Never a sweep of processes by name** (V1's RNA-S07, research 12 §7): nothing here, or anywhere in
  ``velocity.runtime``, lists, signals or kills another process. The lock is the only single-instance guard.
- The descriptor is close-on-exec, so a program the holder starts never inherits it and keeps the lock alive after
  the holder dies. A lock path that is a symbolic link is refused, and the holder checks that the path still names
  the file it locked (a lock file deleted and created again under a holder would let a second copy lock the new one).
- The file holds the holder's process id and start time for the operator to read. That text is information only:
  no code reads it to decide anything, and never to stop a process.

The ledger keeps its own lock per file (DATA_CONTRACTS §3); this one guards the process and the allocator state.
"""

from __future__ import annotations

import datetime as dt
import errno
import fcntl
import os
from pathlib import Path


class AlreadyRunning(RuntimeError):
    """Another Velocity process holds the runtime lock."""


class LockLost(RuntimeError):
    """The lock path no longer names the file this process locked."""


class RuntimeLock:
    """An exclusive ``flock`` held for the process's life; ``release`` (or leaving the ``with`` block) drops it."""

    def __init__(self, path: Path, fd: int) -> None:
        self.path = path
        self._fd: int | None = fd

    @classmethod
    def acquire(cls, path: Path | str, *, now: dt.datetime) -> "RuntimeLock":
        """Take the lock or raise ``AlreadyRunning``; an ``OSError`` when the file cannot be opened (a symbolic link,
        a missing permission). ``now`` is written in the file for the operator."""
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as exc:
                if exc.errno in (errno.EWOULDBLOCK, errno.EAGAIN, errno.EACCES):
                    raise AlreadyRunning(f"another Velocity process holds {path}: this copy stops "
                                         "(one instance only; nothing is stopped by name)") from None
                raise
            lock = cls(path, fd)
            lock.verify()
            os.ftruncate(fd, 0)
            os.write(fd, f"pid {os.getpid()} since {now.astimezone(dt.timezone.utc).isoformat()}\n".encode())
            os.fsync(fd)
            return lock
        except BaseException:
            os.close(fd)
            raise

    @property
    def held(self) -> bool:
        return self._fd is not None

    def verify(self) -> None:
        """Raise ``LockLost`` unless this process holds the lock and the path still names the locked file."""
        if self._fd is None:
            raise LockLost(f"{self.path}: the lock was released")
        try:
            on_disk = os.stat(self.path, follow_symlinks=False)
        except FileNotFoundError:
            raise LockLost(f"{self.path} was removed while this process held it") from None
        held = os.fstat(self._fd)
        if (on_disk.st_dev, on_disk.st_ino) != (held.st_dev, held.st_ino):
            raise LockLost(f"{self.path} was replaced while this process held it: another copy could lock it")

    def release(self) -> None:
        if self._fd is not None:
            fd, self._fd = self._fd, None
            os.close(fd)  # closing the descriptor drops the flock

    def __enter__(self) -> "RuntimeLock":
        return self

    def __exit__(self, *exc: object) -> None:
        self.release()
