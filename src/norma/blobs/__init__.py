"""Content-addressed blob storage, atomic writes, and versioned envelopes."""

from norma.blobs.envelope import ENVELOPE_SCHEMA_VERSION, Envelope, canonical_json
from norma.blobs.store import (
    BlobMeta,
    ContentAddressedBlobStore,
    atomic_write_bytes,
    atomic_write_text,
    sha256_bytes,
    sha256_file,
    sha256_text,
)

__all__ = [
    "BlobMeta",
    "ContentAddressedBlobStore",
    "ENVELOPE_SCHEMA_VERSION",
    "Envelope",
    "atomic_write_bytes",
    "atomic_write_text",
    "canonical_json",
    "sha256_bytes",
    "sha256_file",
    "sha256_text",
]
