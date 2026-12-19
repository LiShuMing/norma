"""Content-addressed immutable blob store and atomic filesystem helpers."""

from __future__ import annotations

import hashlib
import os
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path

from norma.core.errors import BlobCorruptionError
from norma.core.types import utc_now_iso

_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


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
    if not _SHA256_RE.match(cleaned):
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
        """Return True if an object with ``digest`` is stored."""
        return self.path_for(digest).is_file()

    def put(
        self,
        data: bytes,
        *,
        media_type: str = "application/octet-stream",
    ) -> BlobMeta:
        """Store ``data`` immutably by SHA-256. No disk write occurs if already present."""
        digest = sha256_bytes(data)
        dest = self.path_for(digest)
        if dest.is_file():
            return BlobMeta(
                sha256=digest,
                size_bytes=len(data),
                media_type=media_type,
                uri=dest.as_uri(),
                created=False,
                created_at=utc_now_iso(),
            )

        dest.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(prefix=".blob-", dir=dest.parent)
        staging = Path(tmp_name)
        created = False
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(data)
                handle.flush()
                if self._fsync:
                    os.fsync(handle.fileno())
            try:
                os.link(staging, dest)
                created = True
            except FileExistsError:
                created = False
        finally:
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
        if not target.is_file():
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
            if not shard.is_dir() or len(shard.name) != 2:
                continue
            for entry in sorted(shard.iterdir()):
                if entry.is_file() and _SHA256_RE.match(entry.name):
                    digests.append(entry.name)
        return digests

    def verify_all(self) -> list[str]:
        """Verify every stored blob on disk and return a list of corrupted digests."""
        corrupted: list[str] = []
        for digest in self.list_hashes():
            if sha256_file(self.path_for(digest)) != digest:
                corrupted.append(digest)
        return corrupted
