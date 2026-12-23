"""Versioned, integrity-verified offline transfer envelopes."""

from __future__ import annotations

import json
import math
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from norma.blobs.store import atomic_write_text, sha256_bytes
from norma.core.errors import EnvelopeError
from norma.core.types import _is_valid_rfc3339, utc_now_iso

ENVELOPE_SCHEMA_VERSION = 1

_SHA256_RE = re.compile(r"\A[0-9a-f]{64}\Z")
_ALLOWED_ENVELOPE_KEYS = frozenset(
    {
        "schema_version",
        "kind",
        "producer",
        "created_at",
        "provenance",
        "payload_sha256",
        "payload",
    }
)
_MAX_SAFE_INT_FLOAT = 9007199254740992.0  # 2**53


def _normalize_canonical(value: Any) -> Any:
    """Normalize JSON values for cross-language canonical hashing (RFC 8785 compatible)."""
    if value is None or isinstance(value, (bool, str)):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("canonical_json does not allow NaN or Infinity")
        if value == 0.0:
            return 0
        if value.is_integer() and -_MAX_SAFE_INT_FLOAT <= value <= _MAX_SAFE_INT_FLOAT:
            return int(value)
        return value
    if isinstance(value, Mapping):
        out: dict[str, Any] = {}
        for k, v in value.items():
            if not isinstance(k, str):
                raise TypeError("JSON object keys must be strings")
            out[k] = _normalize_canonical(v)
        return out
    if isinstance(value, (list, tuple)):
        return [_normalize_canonical(item) for item in value]
    return value


def _reject_json_constant(token: str) -> Any:
    raise ValueError(f"non-RFC-8259 JSON constant: {token}")


def canonical_json(value: Any) -> str:
    """Serialize a JSON-compatible object deterministically for hashing and diffs."""
    normalized = _normalize_canonical(value)
    return json.dumps(
        normalized,
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
        allow_nan=False,
    )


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
        if (
            isinstance(self.schema_version, bool)
            or not isinstance(self.schema_version, int)
            or self.schema_version != ENVELOPE_SCHEMA_VERSION
        ):
            raise EnvelopeError(
                f"unsupported envelope schema_version: {self.schema_version!r} "
                f"(expected {ENVELOPE_SCHEMA_VERSION})"
            )
        if not isinstance(self.kind, str) or not self.kind.strip():
            raise EnvelopeError("envelope kind must be non-empty")
        if not isinstance(self.producer, str) or not self.producer.strip():
            raise EnvelopeError("envelope producer must be non-empty")
        if not isinstance(self.created_at, str) or not _is_valid_rfc3339(self.created_at):
            raise EnvelopeError("envelope created_at must be a valid RFC 3339 date-time")
        if not isinstance(self.provenance, Mapping):
            raise EnvelopeError("envelope provenance must be an object")
        for key in self.provenance:
            if not isinstance(key, str):
                raise EnvelopeError("envelope provenance keys must be strings")
        try:
            canonical_json(self.provenance)
        except (TypeError, ValueError) as exc:
            raise EnvelopeError(f"envelope provenance is not valid JSON: {exc}") from exc
        if not isinstance(self.payload_sha256, str):
            raise EnvelopeError("envelope payload_sha256 must be a string")
        try:
            computed = sha256_bytes(canonical_json(self.payload).encode("utf-8"))
        except (TypeError, ValueError) as exc:
            raise EnvelopeError(f"envelope payload is not valid JSON: {exc}") from exc
        if not self.payload_sha256:
            object.__setattr__(self, "payload_sha256", computed)
        elif not _SHA256_RE.fullmatch(self.payload_sha256):
            raise EnvelopeError("envelope payload_sha256 must be a lowercase 64-hex SHA-256 digest")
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
        try:
            actual = sha256_bytes(canonical_json(self.payload).encode("utf-8"))
        except (TypeError, ValueError) as exc:
            raise EnvelopeError(f"envelope payload is not valid JSON: {exc}") from exc
        if self.payload_sha256 != actual:
            raise EnvelopeError(
                f"envelope payload_sha256 mismatch: declared={self.payload_sha256}, actual={actual}"
            )
        try:
            encoded = (
                json.dumps(
                    self.to_dict(),
                    indent=2,
                    sort_keys=True,
                    ensure_ascii=False,
                    allow_nan=False,
                )
                + "\n"
            )
        except (TypeError, ValueError) as exc:
            raise EnvelopeError(f"failed to serialize envelope: {exc}") from exc
        return atomic_write_text(path, encoded, fsync=fsync)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Envelope:
        """Deserialize and verify schema version and payload SHA-256 (fail-closed)."""
        if not isinstance(data, Mapping):
            raise EnvelopeError("envelope root must be a JSON object")
        for key in data:
            if not isinstance(key, str):
                raise EnvelopeError("envelope keys must be strings")
            if key not in _ALLOWED_ENVELOPE_KEYS:
                raise EnvelopeError(f"unknown envelope field '{key}'")
        for required in (
            "schema_version",
            "kind",
            "producer",
            "created_at",
            "provenance",
            "payload_sha256",
            "payload",
        ):
            if required not in data:
                raise EnvelopeError(f"envelope missing required field '{required}'")
        raw_version = data["schema_version"]
        if isinstance(raw_version, bool) or not isinstance(raw_version, int):
            raise EnvelopeError(f"invalid envelope schema_version: {raw_version!r}")
        raw_kind = data["kind"]
        if not isinstance(raw_kind, str) or not raw_kind.strip():
            raise EnvelopeError("envelope kind must be non-empty")
        raw_producer = data["producer"]
        if not isinstance(raw_producer, str) or not raw_producer.strip():
            raise EnvelopeError("envelope producer must be non-empty")
        raw_created_at = data["created_at"]
        if not isinstance(raw_created_at, str) or not _is_valid_rfc3339(raw_created_at):
            raise EnvelopeError("envelope created_at must be a valid RFC 3339 date-time")
        raw_provenance = data["provenance"]
        if not isinstance(raw_provenance, Mapping):
            raise EnvelopeError("envelope provenance must be an object")
        for key in raw_provenance:
            if not isinstance(key, str):
                raise EnvelopeError("envelope provenance keys must be strings")
        raw_sha = data["payload_sha256"]
        if not isinstance(raw_sha, str) or not _SHA256_RE.fullmatch(raw_sha):
            raise EnvelopeError("envelope payload_sha256 must be a lowercase 64-hex SHA-256 digest")
        return cls(
            schema_version=raw_version,
            kind=raw_kind,
            producer=raw_producer,
            created_at=raw_created_at,
            provenance=dict(raw_provenance),
            payload=data["payload"],
            payload_sha256=raw_sha,
        )

    @classmethod
    def load(cls, path: Path | str) -> Envelope:
        """Load and verify an envelope from a JSON file."""
        try:
            text = Path(path).read_text(encoding="utf-8")
            raw = json.loads(text, parse_constant=_reject_json_constant)
        except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
            raise EnvelopeError(f"failed to read envelope '{path}': {exc}") from exc
        return cls.from_dict(raw)
