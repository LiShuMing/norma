"""Inode-preserving POSIX advisory file lock."""

from __future__ import annotations

import fcntl
import math
import os
import threading
import time
from pathlib import Path

from norma.core.errors import LockAcquisitionError


class FileLock:
    """Advisory POSIX ``flock`` context manager that never unlinks its lockfile inode.

    Keeping the lockfile inode intact avoids the classic unlink-and-recreate race where
    two processes lock different inodes at the same filesystem path. Same-thread
    re-entrant acquisitions are reference-counted so the underlying OS lock remains held
    until the outermost release.
    """

    def __init__(
        self,
        path: Path | str,
        *,
        timeout: float | None = 0.0,
        poll_interval: float = 0.02,
        shared: bool = False,
    ) -> None:
        if timeout is not None and (not math.isfinite(timeout) or timeout < 0):
            raise ValueError("timeout must be finite and >= 0 or None")
        if not math.isfinite(poll_interval):
            raise ValueError("poll_interval must be finite")
        self._path = Path(path)
        self._timeout = timeout
        self._poll_interval = max(0.001, poll_interval)
        self._shared = shared
        self._cond = threading.Condition()
        self._fd: int | None = None
        self._depth = 0
        self._owner_thread: int | None = None
        self._acquiring = False

    @property
    def path(self) -> Path:
        return self._path

    @property
    def is_locked(self) -> bool:
        """Return True while this instance currently holds the advisory file lock."""
        with self._cond:
            return self._fd is not None

    def fileno(self) -> int:
        """Return the open file descriptor while locked, or raise ``ValueError``."""
        with self._cond:
            if self._fd is None:
                raise ValueError("FileLock is not currently held")
            return self._fd

    def write_pid(self, pid: int | None = None) -> None:
        """Overwrite the held lockfile with the owning process ID without unlinking it."""
        with self._cond:
            if self._fd is None:
                raise ValueError("FileLock is not currently held")
            fd = self._fd
            owner_pid = os.getpid() if pid is None else int(pid)
            os.lseek(fd, 0, os.SEEK_SET)
            os.ftruncate(fd, 0)
            os.write(fd, f"{owner_pid}\n".encode("ascii"))

    def acquire(self) -> None:
        """Acquire the advisory lock or raise :class:`LockAcquisitionError`."""
        tid = threading.get_ident()
        deadline = None if self._timeout is None else time.monotonic() + self._timeout

        with self._cond:
            if self._fd is not None and self._owner_thread == tid:
                self._depth += 1
                return
            while self._fd is not None or self._acquiring:
                if deadline is None:
                    self._cond.wait()
                else:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise LockAcquisitionError(
                            f"failed to acquire lock '{self._path}' within {self._timeout}s"
                        )
                    self._cond.wait(timeout=remaining)
            self._acquiring = True

        fd: int | None = None
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(str(self._path), os.O_CREAT | os.O_RDWR, 0o600)
            mode = fcntl.LOCK_SH if self._shared else fcntl.LOCK_EX

            if deadline is None:
                fcntl.flock(fd, mode)
            else:
                while True:
                    try:
                        fcntl.flock(fd, mode | fcntl.LOCK_NB)
                        break
                    except BlockingIOError as exc:
                        if time.monotonic() >= deadline:
                            raise LockAcquisitionError(
                                f"failed to acquire lock '{self._path}' within {self._timeout}s"
                            ) from exc
                        time.sleep(min(self._poll_interval, max(0.0, deadline - time.monotonic())))
        except BaseException:
            if fd is not None:
                os.close(fd)
            with self._cond:
                self._acquiring = False
                self._cond.notify_all()
            raise

        with self._cond:
            self._fd = fd
            self._depth = 1
            self._owner_thread = tid
            self._acquiring = False
            self._cond.notify_all()

    def release(self) -> None:
        """Release the lock and close the descriptor without unlinking the lockfile."""
        tid = threading.get_ident()
        with self._cond:
            if self._fd is None or self._depth <= 0:
                return
            if self._owner_thread is not None and self._owner_thread != tid:
                raise RuntimeError("FileLock can only be released by the thread that acquired it")
            self._depth -= 1
            if self._depth > 0:
                return
            fd = self._fd
            self._fd = None
            self._owner_thread = None
            try:
                try:
                    fcntl.flock(fd, fcntl.LOCK_UN)
                finally:
                    os.close(fd)
            finally:
                self._cond.notify_all()

    def __enter__(self) -> FileLock:
        self.acquire()
        return self

    def __exit__(self, *_: object) -> None:
        self.release()
