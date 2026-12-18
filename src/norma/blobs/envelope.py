"""Versioned, integrity-verified offline transfer envelopes."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from norma.blobs.store import atomic_write_text, sha256_bytes
from norma.core.errors import EnvelopeError
from norma.core.types import utc_now_iso

ENVELOPE_SCHEMA_VERSION = 1


def canonical_json(value: Any) -> str:
    """Serialize a JSON-compatible object deterministically for hashing and diffs."""
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


@dataclass(frozen=True, slots=True)
class Envelope:
    """Versioned provenance-bearing data envelope with SHA-256 payload integrity."""

    kind: str
    payload: Any
    producer: str = "norma"
    provenance: dict[str, Any] = field(default_factory=dict)
    created_at: str = field(default_factory=utc_now_iso)
    schema_version: int = ENVELOPE_SCHEMA_VERSION
    payload_sha256: str = ""

    def __post_init__(self) -> None:
        if self.schema_version != ENVELOPE_SCHEMA_VERSION:
            raise EnvelopeError(
                f"unsupported envelope schema_version: {self.schema_version} "
                f"(expected {ENVELOPE_SCHEMA_VERSION})"
            )
        if not self.kind.strip():
            raise EnvelopeError("envelope kind must be non-empty")
        computed = sha256_bytes(canonical_json(self.payload).encode("utf-8"))
        if not self.payload_sha256:
            object.__setattr__(self, "payload_sha256", computed)
        elif self.payload_sha256 != computed:
            raise EnvelopeError(
                f"envelope payload_sha256 mismatch: declared={self.payload_sha256}, "
                f"actual={computed}"
            )

    def to_dict(self) -> dict[str, Any]:
        """Serialize to a JSON-compatible dictionary."""
        return {
            "schema_version": self.schema_version,
            "kind": self.kind,
            "producer": self.producer,
            "created_at": self.created_at,
            "provenance": dict(self.provenance),
            "payload_sha256": self.payload_sha256,
            "payload": self.payload,
        }

    def dump(self, path: Path | str, *, fsync: bool = True) -> Path:
        """Atomically persist this envelope as pretty-printed UTF-8 JSON."""
        encoded = json.dumps(self.to_dict(), indent=2, sort_keys=True, ensure_ascii=False) + "\n"
        return atomic_write_text(path, encoded, fsync=fsync)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Envelope:
        """Deserialize and verify schema version and payload SHA-256 (fail-closed)."""
        if not isinstance(data, Mapping):
            raise EnvelopeError("envelope root must be a JSON object")
        for required in ("schema_version", "kind", "payload", "payload_sha256"):
            if required not in data:
                raise EnvelopeError(f"envelope missing required field '{required}'")
        raw_version = data["schema_version"]
        if isinstance(raw_version, bool) or not isinstance(raw_version, int):
            raise EnvelopeError(f"invalid envelope schema_version: {raw_version!r}")
        return cls(
            schema_version=raw_version,
            kind=str(data["kind"]),
            producer=str(data.get("producer", "unknown")),
            created_at=str(data.get("created_at", utc_now_iso())),
            provenance=dict(data.get("provenance", {})),
            payload=data["payload"],
            payload_sha256=str(data["payload_sha256"]),
        )

    @classmethod
    def load(cls, path: Path | str) -> Envelope:
        """Load and verify an envelope from a JSON file."""
        try:
            raw = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise EnvelopeError(f"failed to read envelope '{path}': {exc}") from exc
        return cls.from_dict(raw)
