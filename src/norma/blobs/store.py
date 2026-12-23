"""Content-addressed immutable blob store and atomic filesystem helpers."""

from __future__ import annotations

import hashlib
import os
import re
import stat
import tempfile
from dataclasses import dataclass
from pathlib import Path

from norma.core.errors import BlobCorruptionError
from norma.core.types import utc_now_iso

_SHA256_RE = re.compile(r"\A[0-9a-f]{64}\Z")


def _lstat_mode(path: Path) -> int | None:
    """Return ``st_mode`` via ``lstat`` without following symlinks, or None if absent."""
    try:
        return os.lstat(path).st_mode
    except (FileNotFoundError, NotADirectoryError):
        return None


def _fsync_dir(path: Path) -> None:
    """Best-effort directory fsync on POSIX systems after link/replace."""
    if os.name != "posix":
        return
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
    try:
        dir_fd = os.open(path, flags)
    except OSError:
        return
    try:
        os.fsync(dir_fd)
    except OSError:
        pass
    finally:
        os.close(dir_fd)


def sha256_bytes(data: bytes) -> str:
    """Return the lowercase hex SHA-256 digest of ``data``."""
    return hashlib.sha256(data).hexdigest()


def sha256_text(text: str, *, encoding: str = "utf-8") -> str:
    """Return the lowercase hex SHA-256 digest of UTF-8 encoded ``text``."""
    return hashlib.sha256(text.encode(encoding)).hexdigest()


def sha256_file(path: Path | str, *, chunk_size: int = 65536) -> str:
    """Stream-hash a file on disk and return its lowercase hex SHA-256 digest."""
    hasher = hashlib.sha256()
    with Path(path).open("rb") as handle:
        while chunk := handle.read(chunk_size):
            hasher.update(chunk)
    return hasher.hexdigest()


def atomic_write_bytes(path: Path | str, data: bytes, *, fsync: bool = True) -> Path:
    """Write ``data`` to a sibling temp file and atomically swap it into ``path``."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".norma-tmp-", dir=target.parent)
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            if fsync:
                os.fsync(handle.fileno())
        os.replace(tmp_path, target)
        if fsync:
            _fsync_dir(target.parent)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise
    return target


def atomic_write_text(
    path: Path | str,
    text: str,
    *,
    encoding: str = "utf-8",
    fsync: bool = True,
) -> Path:
    """Atomically write UTF-8 text to ``path``."""
    return atomic_write_bytes(path, text.encode(encoding), fsync=fsync)


@dataclass(frozen=True, slots=True)
class BlobMeta:
    """Metadata describing an immutable content-addressed object."""

    sha256: str
    size_bytes: int
    media_type: str
    uri: str
    created: bool
    created_at: str


def _validate_sha256(digest: str) -> str:
    cleaned = digest.strip().lower()
    if not _SHA256_RE.fullmatch(cleaned):
        raise ValueError(f"invalid sha256 digest: {digest!r}")
    return cleaned


class ContentAddressedBlobStore:
    """Local filesystem content-addressed store (``objects/<sha[:2]>/<sha>``).

    Writes are idempotent and immutable: existing objects are never overwritten,
    and concurrent writers publish atomically via hardlink without corrupting bytes.
    """

    def __init__(self, root: Path | str, *, fsync: bool = True) -> None:
        self._root = Path(root).expanduser().resolve()
        self._objects_dir = self._root / "objects"
        self._fsync = fsync
        self._objects_dir.mkdir(parents=True, exist_ok=True)

    @property
    def root(self) -> Path:
        return self._root

    def path_for(self, digest: str) -> Path:
        """Return the resolved path for a validated SHA-256 digest."""
        sha = _validate_sha256(digest)
        return self._objects_dir / sha[:2] / sha

    def exists(self, digest: str) -> bool:
        """Return True if a regular object file with ``digest`` is stored."""
        mode = _lstat_mode(self.path_for(digest))
        return mode is not None and stat.S_ISREG(mode)

    def put(
        self,
        data: bytes,
        *,
        media_type: str = "application/octet-stream",
    ) -> BlobMeta:
        """Store ``data`` immutably by SHA-256.

        Verifies existing regular objects on the fast path, atomically heals
        corrupted regular files, and fails closed on non-regular obstructions.
        """
        digest = sha256_bytes(data)
        dest = self.path_for(digest)
        existing_mode = _lstat_mode(dest)
        if existing_mode is not None:
            if not stat.S_ISREG(existing_mode):
                raise BlobCorruptionError(
                    f"blob destination '{digest}' is obstructed by a non-regular entry"
                )
            try:
                if sha256_file(dest) == digest:
                    return BlobMeta(
                        sha256=digest,
                        size_bytes=len(data),
                        media_type=media_type,
                        uri=dest.as_uri(),
                        created=False,
                        created_at=utc_now_iso(),
                    )
            except FileNotFoundError:
                pass

        dest.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(prefix=".blob-", dir=dest.parent)
        staging = Path(tmp_name)
        created = False
        staging_moved = False
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(data)
                handle.flush()
                if self._fsync:
                    os.fsync(handle.fileno())
            try:
                os.link(staging, dest)
                created = True
                if self._fsync:
                    _fsync_dir(dest.parent)
            except FileExistsError:
                dest_mode = _lstat_mode(dest)
                if dest_mode is None or not stat.S_ISREG(dest_mode):
                    raise BlobCorruptionError(
                        f"blob destination '{digest}' is obstructed by a non-regular entry"
                    ) from None
                if sha256_file(dest) == digest:
                    created = False
                else:
                    # Atomically heal corrupted regular file with verified staged bytes.
                    os.replace(staging, dest)
                    staging_moved = True
                    created = True
                    if self._fsync:
                        _fsync_dir(dest.parent)
        finally:
            if not staging_moved:
                staging.unlink(missing_ok=True)

        return BlobMeta(
            sha256=digest,
            size_bytes=len(data),
            media_type=media_type,
            uri=dest.as_uri(),
            created=created,
            created_at=utc_now_iso(),
        )

    def get(self, digest: str, *, verify: bool = True) -> bytes:
        """Read bytes for ``digest``, failing closed on SHA-256 mismatch when ``verify=True``."""
        sha = _validate_sha256(digest)
        target = self.path_for(sha)
        mode = _lstat_mode(target)
        if mode is None or not stat.S_ISREG(mode):
            raise FileNotFoundError(f"blob not found: {sha}")
        data = target.read_bytes()
        if verify:
            actual = sha256_bytes(data)
            if actual != sha:
                raise BlobCorruptionError(
                    f"blob '{sha}' failed integrity check (actual sha256={actual})"
                )
        return data

    def list_hashes(self) -> list[str]:
        """List all stored SHA-256 digests in deterministic sorted order."""
        digests: list[str] = []
        if not self._objects_dir.is_dir():
            return digests
        for shard in sorted(self._objects_dir.iterdir()):
            shard_mode = _lstat_mode(shard)
            if shard_mode is None or not stat.S_ISDIR(shard_mode) or len(shard.name) != 2:
                continue
            for entry in sorted(shard.iterdir()):
                entry_mode = _lstat_mode(entry)
                if (
                    entry_mode is not None
                    and stat.S_ISREG(entry_mode)
                    and _SHA256_RE.fullmatch(entry.name)
                    and entry.name[:2] == shard.name
                ):
                    digests.append(entry.name)
        digests.sort()
        return digests

    def verify_all(self) -> list[str]:
        """Verify every stored blob on disk and return a list of corrupted digests."""
        corrupted: list[str] = []
        for digest in self.list_hashes():
            if sha256_file(self.path_for(digest)) != digest:
                corrupted.append(digest)
        return corrupted
