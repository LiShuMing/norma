"""Core domain-agnostic value objects, validation helpers, and schema converters."""

from __future__ import annotations

import hashlib
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal

from norma.core.errors import VectorValidationError

VectorMetric = Literal["cosine", "dot", "l2"]
GenerationStatus = Literal["building", "active", "retired", "failed"]
UsageOperation = Literal["chat", "embedding", "rerank", "tool"]
UsageStatus = Literal["ok", "error"]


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
        """Deserialize from a contract dictionary."""
        return cls(
            schema_version=int(data.get("schema_version", 1)),
            generation_id=str(data["generation_id"]),
            tenant_id=str(data.get("tenant_id", "default")),
            namespace=str(data.get("namespace", "default")),
            model_id=str(data["model_id"]),
            dimension=int(data["dimension"]),
            metric=data.get("metric", "cosine"),
            chunker_version=str(data.get("chunker_version", "v1")),
            status=data.get("status", "building"),
            vector_count=int(data.get("vector_count", 0)),
            created_at=str(data["created_at"]),
            activated_at=data.get("activated_at"),
            source_machine_id=str(data.get("source_machine_id", "local")),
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
        """Deserialize from a contract dictionary."""
        return cls(
            schema_version=int(data.get("schema_version", 1)),
            stream_id=str(data["stream_id"]),
            tenant_id=str(data.get("tenant_id", "default")),
            namespace=str(data.get("namespace", "default")),
            source_machine_id=str(data.get("source_machine_id", "local")),
            cursor=str(data["cursor"]),
            content_hash=data.get("content_hash"),
            rows_synced=int(data.get("rows_synced", 0)),
            metadata=dict(data.get("metadata", {})),
            updated_at=str(data["updated_at"]),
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
        """Deserialize from a contract dictionary."""
        return cls(
            schema_version=int(data.get("schema_version", 1)),
            record_id=str(data["record_id"]),
            tenant_id=str(data.get("tenant_id", "default")),
            namespace=str(data.get("namespace", "default")),
            kind=str(data.get("kind", "fact")),
            content=str(data["content"]),
            evidence_refs=tuple(str(r) for r in data["evidence_refs"]),
            confidence=float(data.get("confidence", 1.0)),
            metadata=dict(data.get("metadata", {})),
            tombstone=bool(data.get("tombstone", False)),
            origin=str(data.get("origin", "local")),
            source_machine_id=str(data.get("source_machine_id", "local")),
            created_at=str(data["created_at"]),
            updated_at=str(data["updated_at"]),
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
        """Deserialize from a contract dictionary."""
        return cls(
            schema_version=int(data.get("schema_version", 1)),
            usage_id=str(data["usage_id"]),
            tenant_id=str(data.get("tenant_id", "default")),
            namespace=str(data.get("namespace", "default")),
            provider=str(data["provider"]),
            model=str(data["model"]),
            operation=data["operation"],
            input_tokens=int(data["input_tokens"]),
            output_tokens=int(data["output_tokens"]),
            cached_input_tokens=int(data.get("cached_input_tokens", 0)),
            cost_usd=float(data.get("cost_usd", 0.0)),
            latency_ms=float(data["latency_ms"]),
            cache_hit=bool(data.get("cache_hit", False)),
            status=data.get("status", "ok"),
            trace_id=data.get("trace_id"),
            created_at=str(data["created_at"]),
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
