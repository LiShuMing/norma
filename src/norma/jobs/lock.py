"""Inode-preserving POSIX advisory file lock."""

from __future__ import annotations

import fcntl
import os
import time
from pathlib import Path

from norma.core.errors import LockAcquisitionError


class FileLock:
    """Advisory POSIX ``flock`` context manager that never unlinks its lockfile inode.

    Keeping the lockfile inode intact avoids the classic unlink-and-recreate race where
    two processes lock different inodes at the same filesystem path.
    """

    def __init__(
        self,
        path: Path | str,
        *,
        timeout: float | None = 0.0,
        poll_interval: float = 0.02,
        shared: bool = False,
    ) -> None:
        if timeout is not None and timeout < 0:
            raise ValueError("timeout must be >= 0 or None")
        self._path = Path(path)
        self._timeout = timeout
        self._poll_interval = max(0.001, poll_interval)
        self._shared = shared
        self._fd: int | None = None

    @property
    def path(self) -> Path:
        return self._path

    @property
    def is_locked(self) -> bool:
        """Return True while this instance currently holds the advisory file lock."""
        return self._fd is not None

    def fileno(self) -> int:
        """Return the open file descriptor while locked, or raise ``ValueError``."""
        if self._fd is None:
            raise ValueError("FileLock is not currently held")
        return self._fd

    def write_pid(self, pid: int | None = None) -> None:
        """Overwrite the held lockfile with the owning process ID without unlinking it."""
        fd = self.fileno()
        owner_pid = os.getpid() if pid is None else int(pid)
        os.lseek(fd, 0, os.SEEK_SET)
        os.ftruncate(fd, 0)
        os.write(fd, f"{owner_pid}\n".encode("ascii"))

    def acquire(self) -> None:
        """Acquire the advisory lock or raise :class:`LockAcquisitionError`."""
        if self._fd is not None:
            return
        self._path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(str(self._path), os.O_CREAT | os.O_RDWR, 0o600)
        mode = fcntl.LOCK_SH if self._shared else fcntl.LOCK_EX

        if self._timeout is None:
            try:
                fcntl.flock(fd, mode)
            except BaseException:
                os.close(fd)
                raise
            self._fd = fd
            return

        deadline = time.monotonic() + self._timeout
        while True:
            try:
                fcntl.flock(fd, mode | fcntl.LOCK_NB)
                self._fd = fd
                return
            except BlockingIOError as exc:
                if time.monotonic() >= deadline:
                    os.close(fd)
                    raise LockAcquisitionError(
                        f"failed to acquire lock '{self._path}' within {self._timeout}s"
                    ) from exc
                time.sleep(min(self._poll_interval, max(0.0, deadline - time.monotonic())))
            except BaseException:
                os.close(fd)
                raise

    def release(self) -> None:
        """Release the lock and close the descriptor without unlinking the lockfile."""
        if self._fd is None:
            return
        fd = self._fd
        self._fd = None
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)

    def __enter__(self) -> FileLock:
        self.acquire()
        return self

    def __exit__(self, *_: object) -> None:
        self.release()
