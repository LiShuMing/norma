"""Core domain-agnostic value objects, validation helpers, and schema converters."""

from __future__ import annotations

import hashlib
import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal

from norma.core.errors import NormaError, VectorValidationError

VectorMetric = Literal["cosine", "dot", "l2"]
GenerationStatus = Literal["building", "active", "retired", "failed"]
UsageOperation = Literal["chat", "embedding", "rerank", "tool"]
UsageStatus = Literal["ok", "error"]

_MAX_VECTOR_DIMENSION = 16384
_RFC3339_RE = re.compile(
    r"\A(\d{4})-(\d{2})-(\d{2})[Tt](\d{2}):(\d{2}):(\d{2})(?:\.\d+)?(?:[Zz]|([+-])(\d{2}):(\d{2}))\Z"
)


class ContractValidationError(NormaError, ValueError):
    """Raised when a contract dictionary fails schema validation."""


def _is_valid_rfc3339(value: str) -> bool:
    """Return True if ``value`` is a strict RFC 3339 date-time string with timezone."""
    match = _RFC3339_RE.fullmatch(value)
    if match is None:
        return False
    year = int(match.group(1))
    month = int(match.group(2))
    day = int(match.group(3))
    hour = int(match.group(4))
    minute = int(match.group(5))
    second = int(match.group(6))
    if not (0 <= hour <= 23 and 0 <= minute <= 59 and 0 <= second <= 59):
        return False
    if match.group(7) is not None:
        off_h = int(match.group(8))
        off_m = int(match.group(9))
        if not (0 <= off_h <= 23 and 0 <= off_m <= 59):
            return False
    try:
        datetime(year, month, day, hour, minute, second)
    except ValueError:
        return False
    return True


def _require_mapping(data: Any) -> Mapping[str, Any]:
    if not isinstance(data, Mapping):
        raise ContractValidationError("expected JSON object")
    for key in data:
        if not isinstance(key, str):
            raise ContractValidationError("contract object keys must be strings")
    return data


def _reject_unknown_keys(data: Mapping[str, Any], allowed: frozenset[str]) -> None:
    for key in data:
        if key not in allowed:
            raise ContractValidationError(f"unknown contract field '{key}'")


def _require_schema_v1(data: Mapping[str, Any]) -> int:
    if "schema_version" not in data:
        raise ContractValidationError("missing required field 'schema_version'")
    val = data["schema_version"]
    if isinstance(val, bool) or not isinstance(val, int) or val != 1:
        raise ContractValidationError("schema_version must be 1")
    return 1


def _require_non_empty_str(data: Mapping[str, Any], key: str) -> str:
    if key not in data:
        raise ContractValidationError(f"missing required field '{key}'")
    val = data[key]
    if not isinstance(val, str) or not val.strip():
        raise ContractValidationError(f"field '{key}' must be a non-empty string")
    return val


def _require_str(data: Mapping[str, Any], key: str) -> str:
    if key not in data:
        raise ContractValidationError(f"missing required field '{key}'")
    val = data[key]
    if not isinstance(val, str):
        raise ContractValidationError(f"field '{key}' must be a string")
    return val


def _optional_non_empty_str(data: Mapping[str, Any], key: str, default: str) -> str:
    if key not in data:
        return default
    val = data[key]
    if not isinstance(val, str) or not val.strip():
        raise ContractValidationError(f"field '{key}' must be a non-empty string")
    return val


def _optional_str(data: Mapping[str, Any], key: str, default: str) -> str:
    if key not in data:
        return default
    val = data[key]
    if not isinstance(val, str):
        raise ContractValidationError(f"field '{key}' must be a string")
    return val


def _optional_nullable_str(data: Mapping[str, Any], key: str) -> str | None:
    if key not in data or data[key] is None:
        return None
    val = data[key]
    if not isinstance(val, str):
        raise ContractValidationError(f"field '{key}' must be string or null")
    return val


def _require_datetime(data: Mapping[str, Any], key: str) -> str:
    val = _require_non_empty_str(data, key)
    if not _is_valid_rfc3339(val):
        raise ContractValidationError(f"field '{key}' must be a valid RFC 3339 date-time")
    return val


def _optional_nullable_datetime(data: Mapping[str, Any], key: str) -> str | None:
    val = _optional_nullable_str(data, key)
    if val is not None and not _is_valid_rfc3339(val):
        raise ContractValidationError(f"field '{key}' must be a valid RFC 3339 date-time")
    return val


def _require_int(
    data: Mapping[str, Any],
    key: str,
    *,
    min_value: int,
    max_value: int | None = None,
) -> int:
    if key not in data:
        raise ContractValidationError(f"missing required field '{key}'")
    val = data[key]
    if isinstance(val, bool) or not isinstance(val, int) or val < min_value:
        raise ContractValidationError(f"field '{key}' must be an integer >= {min_value}")
    if max_value is not None and val > max_value:
        raise ContractValidationError(f"field '{key}' must be <= {max_value}")
    return val


def _optional_int(
    data: Mapping[str, Any],
    key: str,
    default: int,
    *,
    min_value: int,
) -> int:
    if key not in data:
        return default
    val = data[key]
    if isinstance(val, bool) or not isinstance(val, int) or val < min_value:
        raise ContractValidationError(f"field '{key}' must be an integer >= {min_value}")
    return val


def _require_number(
    data: Mapping[str, Any],
    key: str,
    *,
    min_value: float,
    max_value: float | None = None,
) -> float:
    if key not in data:
        raise ContractValidationError(f"missing required field '{key}'")
    val = data[key]
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        raise ContractValidationError(f"field '{key}' must be a finite number")
    num = float(val)
    if not math.isfinite(num) or num < min_value or (max_value is not None and num > max_value):
        raise ContractValidationError(f"field '{key}' is out of range")
    return num


def _optional_number(
    data: Mapping[str, Any],
    key: str,
    default: float,
    *,
    min_value: float,
    max_value: float | None = None,
) -> float:
    if key not in data:
        return default
    val = data[key]
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        raise ContractValidationError(f"field '{key}' must be a finite number")
    num = float(val)
    if not math.isfinite(num) or num < min_value or (max_value is not None and num > max_value):
        raise ContractValidationError(f"field '{key}' is out of range")
    return num


def _optional_bool(data: Mapping[str, Any], key: str, default: bool) -> bool:
    if key not in data:
        return default
    val = data[key]
    if not isinstance(val, bool):
        raise ContractValidationError(f"field '{key}' must be boolean")
    return val


def _optional_object(data: Mapping[str, Any], key: str) -> dict[str, Any]:
    if key not in data:
        return {}
    val = data[key]
    if not isinstance(val, Mapping):
        raise ContractValidationError(f"field '{key}' must be an object")
    for k in val:
        if not isinstance(k, str):
            raise ContractValidationError(f"field '{key}' keys must be strings")
    return dict(val)


def _parse_vector_metric(value: str) -> VectorMetric:
    if value == "cosine":
        return "cosine"
    if value == "dot":
        return "dot"
    if value == "l2":
        return "l2"
    raise ContractValidationError(f"unsupported metric '{value}'")


def _parse_generation_status(value: str) -> GenerationStatus:
    if value == "building":
        return "building"
    if value == "active":
        return "active"
    if value == "retired":
        return "retired"
    if value == "failed":
        return "failed"
    raise ContractValidationError(f"unsupported status '{value}'")


def _parse_usage_operation(value: str) -> UsageOperation:
    if value == "chat":
        return "chat"
    if value == "embedding":
        return "embedding"
    if value == "rerank":
        return "rerank"
    if value == "tool":
        return "tool"
    raise ContractValidationError(f"unsupported operation '{value}'")


def _parse_usage_status(value: str) -> UsageStatus:
    if value == "ok":
        return "ok"
    if value == "error":
        return "error"
    raise ContractValidationError(f"unsupported status '{value}'")


_VECTOR_GEN_KEYS = frozenset(
    {
        "schema_version",
        "generation_id",
        "tenant_id",
        "namespace",
        "model_id",
        "dimension",
        "metric",
        "chunker_version",
        "status",
        "vector_count",
        "created_at",
        "activated_at",
        "source_machine_id",
    }
)
_SYNC_WATERMARK_KEYS = frozenset(
    {
        "schema_version",
        "stream_id",
        "tenant_id",
        "namespace",
        "source_machine_id",
        "cursor",
        "content_hash",
        "rows_synced",
        "metadata",
        "updated_at",
    }
)
_RECALL_RECORD_KEYS = frozenset(
    {
        "schema_version",
        "record_id",
        "tenant_id",
        "namespace",
        "kind",
        "content",
        "evidence_refs",
        "confidence",
        "metadata",
        "tombstone",
        "origin",
        "source_machine_id",
        "created_at",
        "updated_at",
    }
)
_USAGE_RECORD_KEYS = frozenset(
    {
        "schema_version",
        "usage_id",
        "tenant_id",
        "namespace",
        "provider",
        "model",
        "operation",
        "input_tokens",
        "output_tokens",
        "cached_input_tokens",
        "cost_usd",
        "latency_ms",
        "cache_hit",
        "status",
        "trace_id",
        "created_at",
    }
)


def utc_now_iso() -> str:
    """Return an ISO-8601 UTC timestamp with millisecond precision."""
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def normalize_unit_vector(
    values: Sequence[float],
    *,
    max_dimension: int = 16384,
) -> tuple[float, ...]:
    """Validate finite numeric values and return an L2-normalized unit vector.

    Rejects booleans, NaN/Inf, empty vectors, zero-norm vectors, and oversized dimensions.
    """
    if not values or len(values) > max_dimension:
        raise VectorValidationError(f"vector must have 1..{max_dimension} dimensions")
    floats: list[float] = []
    sq_sum = 0.0
    for item in values:
        if isinstance(item, bool) or not isinstance(item, (int, float)):
            raise VectorValidationError("vector elements must be finite real numbers")
        val = float(item)
        if not math.isfinite(val):
            raise VectorValidationError("vector elements must be finite")
        floats.append(val)
        sq_sum += val * val
    norm = math.sqrt(sq_sum)
    if not math.isfinite(norm) or norm < 1e-12:
        raise VectorValidationError("vector norm must be strictly positive")
    return tuple(v / norm for v in floats)


@dataclass(frozen=True, slots=True)
class MigrationSpec:
    """Immutable SQL schema migration definition."""

    version: int
    name: str
    sql: str
    checksum: str = ""

    def __post_init__(self) -> None:
        if self.version < 1:
            raise ValueError("migration version must be >= 1")
        if not self.name.strip():
            raise ValueError("migration name must be non-empty")
        if not self.sql.strip():
            raise ValueError("migration sql must be non-empty")
        if not self.checksum:
            digest = hashlib.sha256(self.sql.encode("utf-8")).hexdigest()
            object.__setattr__(self, "checksum", digest)


@dataclass(frozen=True, slots=True)
class VectorGeneration:
    """Versioned vector index generation matching ``contracts/vector-generation-v1.schema.json``."""

    generation_id: str
    model_id: str
    dimension: int
    metric: VectorMetric = "cosine"
    status: GenerationStatus = "building"
    namespace: str = "default"
    tenant_id: str = "default"
    chunker_version: str = "v1"
    vector_count: int = 0
    created_at: str = field(default_factory=utc_now_iso)
    activated_at: str | None = None
    source_machine_id: str = "local"
    schema_version: int = 1

    def to_dict(self) -> dict[str, Any]:
        """Serialize to contract-compliant dictionary."""
        return {
            "schema_version": self.schema_version,
            "generation_id": self.generation_id,
            "tenant_id": self.tenant_id,
            "namespace": self.namespace,
            "model_id": self.model_id,
            "dimension": self.dimension,
            "metric": self.metric,
            "chunker_version": self.chunker_version,
            "status": self.status,
            "vector_count": self.vector_count,
            "created_at": self.created_at,
            "activated_at": self.activated_at,
            "source_machine_id": self.source_machine_id,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> VectorGeneration:
        """Deserialize and strictly validate from a contract dictionary."""
        obj = _require_mapping(data)
        _reject_unknown_keys(obj, _VECTOR_GEN_KEYS)
        metric = _parse_vector_metric(_require_non_empty_str(obj, "metric"))
        status = _parse_generation_status(_require_non_empty_str(obj, "status"))
        return cls(
            schema_version=_require_schema_v1(obj),
            generation_id=_require_non_empty_str(obj, "generation_id"),
            tenant_id=_optional_non_empty_str(obj, "tenant_id", "default"),
            namespace=_require_non_empty_str(obj, "namespace"),
            model_id=_require_non_empty_str(obj, "model_id"),
            dimension=_require_int(obj, "dimension", min_value=1, max_value=_MAX_VECTOR_DIMENSION),
            metric=metric,
            chunker_version=_optional_str(obj, "chunker_version", "v1"),
            status=status,
            vector_count=_optional_int(obj, "vector_count", 0, min_value=0),
            created_at=_require_datetime(obj, "created_at"),
            activated_at=_optional_nullable_datetime(obj, "activated_at"),
            source_machine_id=_optional_non_empty_str(obj, "source_machine_id", "local"),
        )


@dataclass(frozen=True, slots=True)
class VectorRecord:
    """Single embedding vector bound to a logical item and optional parent/version."""

    record_id: str
    values: tuple[float, ...]
    namespace: str = "default"
    parent_id: str | None = None
    version: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class VectorHit:
    """Ranked vector search hit."""

    record_id: str
    score: float
    namespace: str = "default"
    parent_id: str | None = None
    version: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class FullTextDocument:
    """Document indexed by a full-text backend."""

    doc_id: str
    body: str
    title: str = ""
    collection: str = ""
    namespace: str = "default"
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class FullTextHit:
    """Ranked full-text search hit."""

    doc_id: str
    score: float
    snippet: str = ""
    namespace: str = "default"
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class HybridHit:
    """Reciprocal-rank-fused hybrid search hit."""

    doc_id: str
    score: float
    fts_rank: int | None = None
    vector_rank: int | None = None
    fts_score: float | None = None
    vector_score: float | None = None
    snippet: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class SyncWatermark:
    """Incremental sync watermark matching ``contracts/sync-watermark-v1.schema.json``."""

    stream_id: str
    cursor: str
    namespace: str = "default"
    tenant_id: str = "default"
    source_machine_id: str = "local"
    content_hash: str | None = None
    rows_synced: int = 0
    metadata: dict[str, Any] = field(default_factory=dict)
    updated_at: str = field(default_factory=utc_now_iso)
    schema_version: int = 1

    def to_dict(self) -> dict[str, Any]:
        """Serialize to contract-compliant dictionary."""
        return {
            "schema_version": self.schema_version,
            "stream_id": self.stream_id,
            "tenant_id": self.tenant_id,
            "namespace": self.namespace,
            "source_machine_id": self.source_machine_id,
            "cursor": self.cursor,
            "content_hash": self.content_hash,
            "rows_synced": self.rows_synced,
            "metadata": dict(self.metadata),
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> SyncWatermark:
        """Deserialize and strictly validate from a contract dictionary."""
        obj = _require_mapping(data)
        _reject_unknown_keys(obj, _SYNC_WATERMARK_KEYS)
        return cls(
            schema_version=_require_schema_v1(obj),
            stream_id=_require_non_empty_str(obj, "stream_id"),
            tenant_id=_optional_non_empty_str(obj, "tenant_id", "default"),
            namespace=_optional_non_empty_str(obj, "namespace", "default"),
            source_machine_id=_optional_non_empty_str(obj, "source_machine_id", "local"),
            cursor=_require_str(obj, "cursor"),
            content_hash=_optional_nullable_str(obj, "content_hash"),
            rows_synced=_optional_int(obj, "rows_synced", 0, min_value=0),
            metadata=_optional_object(obj, "metadata"),
            updated_at=_require_datetime(obj, "updated_at"),
        )


@dataclass(frozen=True, slots=True)
class RecallRecord:
    """Provenance-bound memory record matching ``contracts/recall-record-v1.schema.json``."""

    record_id: str
    content: str
    evidence_refs: tuple[str, ...]
    namespace: str = "default"
    tenant_id: str = "default"
    kind: str = "fact"
    confidence: float = 1.0
    metadata: dict[str, Any] = field(default_factory=dict)
    tombstone: bool = False
    origin: str = "local"
    source_machine_id: str = "local"
    created_at: str = field(default_factory=utc_now_iso)
    updated_at: str = field(default_factory=utc_now_iso)
    schema_version: int = 1

    def to_dict(self) -> dict[str, Any]:
        """Serialize to contract-compliant dictionary."""
        return {
            "schema_version": self.schema_version,
            "record_id": self.record_id,
            "tenant_id": self.tenant_id,
            "namespace": self.namespace,
            "kind": self.kind,
            "content": self.content,
            "evidence_refs": list(self.evidence_refs),
            "confidence": self.confidence,
            "metadata": dict(self.metadata),
            "tombstone": self.tombstone,
            "origin": self.origin,
            "source_machine_id": self.source_machine_id,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> RecallRecord:
        """Deserialize and strictly validate from a contract dictionary."""
        obj = _require_mapping(data)
        _reject_unknown_keys(obj, _RECALL_RECORD_KEYS)
        if "evidence_refs" not in obj:
            raise ContractValidationError("missing required field 'evidence_refs'")
        raw_refs = obj["evidence_refs"]
        if not isinstance(raw_refs, (list, tuple)):
            raise ContractValidationError("field 'evidence_refs' must be an array")
        refs: list[str] = []
        for item in raw_refs:
            if not isinstance(item, str) or len(item) == 0:
                raise ContractValidationError("evidence_refs items must be non-empty strings")
            refs.append(item)
        return cls(
            schema_version=_require_schema_v1(obj),
            record_id=_require_non_empty_str(obj, "record_id"),
            tenant_id=_optional_non_empty_str(obj, "tenant_id", "default"),
            namespace=_require_non_empty_str(obj, "namespace"),
            kind=_optional_non_empty_str(obj, "kind", "fact"),
            content=_require_non_empty_str(obj, "content"),
            evidence_refs=tuple(refs),
            confidence=_optional_number(obj, "confidence", 1.0, min_value=0.0, max_value=1.0),
            metadata=_optional_object(obj, "metadata"),
            tombstone=_optional_bool(obj, "tombstone", False),
            origin=_optional_non_empty_str(obj, "origin", "local"),
            source_machine_id=_optional_non_empty_str(obj, "source_machine_id", "local"),
            created_at=_require_datetime(obj, "created_at"),
            updated_at=_require_datetime(obj, "updated_at"),
        )


@dataclass(frozen=True, slots=True)
class CheckpointRecord:
    """Short-term thread execution state checkpoint."""

    checkpoint_id: str
    thread_id: str
    step: int
    state: dict[str, Any]
    parent_id: str | None = None
    namespace: str = "default"
    tenant_id: str = "default"
    created_at: str = field(default_factory=utc_now_iso)


@dataclass(frozen=True, slots=True)
class UsageRecord:
    """LLM/embedding call telemetry matching ``contracts/llm-usage-v1.schema.json``."""

    usage_id: str
    provider: str
    model: str
    operation: UsageOperation
    input_tokens: int
    output_tokens: int
    latency_ms: float
    cached_input_tokens: int = 0
    cost_usd: float = 0.0
    cache_hit: bool = False
    status: UsageStatus = "ok"
    trace_id: str | None = None
    namespace: str = "default"
    tenant_id: str = "default"
    created_at: str = field(default_factory=utc_now_iso)
    schema_version: int = 1

    def to_dict(self) -> dict[str, Any]:
        """Serialize to contract-compliant dictionary."""
        return {
            "schema_version": self.schema_version,
            "usage_id": self.usage_id,
            "tenant_id": self.tenant_id,
            "namespace": self.namespace,
            "provider": self.provider,
            "model": self.model,
            "operation": self.operation,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "cached_input_tokens": self.cached_input_tokens,
            "cost_usd": self.cost_usd,
            "latency_ms": self.latency_ms,
            "cache_hit": self.cache_hit,
            "status": self.status,
            "trace_id": self.trace_id,
            "created_at": self.created_at,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> UsageRecord:
        """Deserialize and strictly validate from a contract dictionary."""
        obj = _require_mapping(data)
        _reject_unknown_keys(obj, _USAGE_RECORD_KEYS)
        operation = _parse_usage_operation(_require_non_empty_str(obj, "operation"))
        status = _parse_usage_status(_optional_non_empty_str(obj, "status", "ok"))
        return cls(
            schema_version=_require_schema_v1(obj),
            usage_id=_require_non_empty_str(obj, "usage_id"),
            tenant_id=_optional_non_empty_str(obj, "tenant_id", "default"),
            namespace=_optional_non_empty_str(obj, "namespace", "default"),
            provider=_require_non_empty_str(obj, "provider"),
            model=_require_non_empty_str(obj, "model"),
            operation=operation,
            input_tokens=_require_int(obj, "input_tokens", min_value=0),
            output_tokens=_require_int(obj, "output_tokens", min_value=0),
            cached_input_tokens=_optional_int(obj, "cached_input_tokens", 0, min_value=0),
            cost_usd=_optional_number(obj, "cost_usd", 0.0, min_value=0.0),
            latency_ms=_require_number(obj, "latency_ms", min_value=0.0),
            cache_hit=_optional_bool(obj, "cache_hit", False),
            status=status,
            trace_id=_optional_nullable_str(obj, "trace_id"),
            created_at=_require_datetime(obj, "created_at"),
        )


@dataclass(frozen=True, slots=True)
class ChatMessage:
    """Single message in an LLM chat exchange (text, multimodal, or tool-call history)."""

    role: Literal["system", "user", "assistant", "tool"]
    content: str | Sequence[Mapping[str, Any]] | None = None
    name: str | None = None
    tool_call_id: str | None = None
    tool_calls: Sequence[Mapping[str, Any]] | None = None
    reasoning_content: str | None = None


@dataclass(frozen=True, slots=True)
class ChatResponse:
    """Normalized LLM chat completion result."""

    content: str
    model: str
    provider: str
    input_tokens: int = 0
    output_tokens: int = 0
    cached_input_tokens: int = 0
    cache_hit: bool = False
    raw: dict[str, Any] = field(default_factory=dict)
    finish_reason: str = ""
    reasoning_content: str = ""
    reasoning_tokens: int = 0
    tool_calls: tuple[dict[str, Any], ...] = ()
    latency_ms: float = 0.0


@dataclass(frozen=True, slots=True)
class DecisionResponse:
    """Normalized structured System-1 decision response (choice / noul / score)."""

    model: str
    provider: str
    answers: dict[str, Any]
    input_tokens: int = 0
    latency_ms: float = 0.0
    server_latency_ms: float | None = None
    request_id: str = ""
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class EmbeddingResponse:
    """Normalized embedding batch response."""

    vectors: tuple[tuple[float, ...], ...]
    model: str
    provider: str
    input_tokens: int = 0
    cache_hit: bool = False
