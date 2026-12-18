"""Orthogonal SPI Protocols for storage, retrieval, sync, and LLM providers."""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from contextlib import AbstractContextManager
from typing import Any, Protocol, runtime_checkable

from norma.core.capabilities import StorageCapabilities
from norma.core.types import (
    ChatMessage,
    ChatResponse,
    EmbeddingResponse,
    FullTextDocument,
    FullTextHit,
    SyncWatermark,
    VectorGeneration,
    VectorHit,
    VectorMetric,
    VectorRecord,
)


@runtime_checkable
class RelationalBackend(Protocol):
    """Transactional relational persistence backend."""

    def capabilities(self) -> StorageCapabilities: ...

    def execute(self, sql: str, params: Sequence[Any] | Mapping[str, Any] = ()) -> int: ...

    def query(
        self,
        sql: str,
        params: Sequence[Any] | Mapping[str, Any] = (),
    ) -> list[dict[str, Any]]: ...

    def transaction(self) -> AbstractContextManager[Any]: ...

    def bulk_read(self) -> AbstractContextManager[Any]: ...

    def close(self) -> None: ...


@runtime_checkable
class FullTextBackend(Protocol):
    """Full-text lexical search backend."""

    def capabilities(self) -> StorageCapabilities: ...

    def upsert_document(self, doc: FullTextDocument) -> bool:
        """Upsert a document; return True if index storage was mutated."""
        ...

    def delete_document(self, doc_id: str, *, namespace: str = "default") -> bool:
        """Delete a document; return True if a row was removed."""
        ...

    def search(
        self,
        query: str,
        *,
        namespace: str = "default",
        collection: str | None = None,
        limit: int = 10,
    ) -> list[FullTextHit]: ...

    def document_count(self, *, namespace: str = "default") -> int: ...

    def close(self) -> None: ...


@runtime_checkable
class VectorBackend(Protocol):
    """Generation-aware vector storage and similarity search backend."""

    def capabilities(self) -> StorageCapabilities: ...

    def create_generation(
        self,
        *,
        model_id: str,
        dimension: int,
        namespace: str = "default",
        metric: VectorMetric = "cosine",
        chunker_version: str = "v1",
        generation_id: str | None = None,
    ) -> VectorGeneration: ...

    def active_generation(self, *, namespace: str = "default") -> VectorGeneration | None: ...

    def activate_generation(self, generation_id: str) -> VectorGeneration: ...

    def retire_generation(self, generation_id: str) -> VectorGeneration: ...

    def list_generations(self, *, namespace: str | None = None) -> list[VectorGeneration]: ...

    def upsert_vectors(
        self,
        generation_id: str,
        records: Sequence[VectorRecord],
    ) -> int: ...

    def search(
        self,
        query_vector: Sequence[float],
        *,
        model_id: str,
        namespace: str = "default",
        generation_id: str | None = None,
        limit: int = 10,
        min_score: float = -1.0,
        filter_ids: set[str] | None = None,
        deadline_seconds: float | None = None,
    ) -> list[VectorHit]: ...

    def close(self) -> None: ...


@runtime_checkable
class SyncStateStore(Protocol):
    """Durable watermark store for incremental ingestion and replica sync."""

    def get_watermark(
        self,
        stream_id: str,
        *,
        namespace: str = "default",
        tenant_id: str = "default",
    ) -> SyncWatermark | None: ...

    def set_watermark(self, watermark: SyncWatermark) -> bool:
        """Persist watermark; return True if stored state changed."""
        ...

    def list_watermarks(
        self,
        *,
        namespace: str | None = None,
        tenant_id: str = "default",
    ) -> list[SyncWatermark]: ...

    def delete_watermark(
        self,
        stream_id: str,
        *,
        namespace: str = "default",
        tenant_id: str = "default",
    ) -> bool: ...


@runtime_checkable
class ReplicaPusher(Protocol):
    """Watermark-based incremental pusher from a local archive to a remote backend."""

    def push_stream(
        self,
        stream_id: str,
        rows: Iterator[Mapping[str, Any]],
        *,
        cursor_field: str,
        namespace: str = "default",
    ) -> SyncWatermark: ...


@runtime_checkable
class ChatProvider(Protocol):
    """Low-level chat completion provider."""

    provider_name: str

    def complete(
        self,
        messages: Sequence[ChatMessage],
        *,
        model: str,
        temperature: float | None = 0.0,
        max_tokens: int | None = None,
    ) -> ChatResponse: ...


@runtime_checkable
class EmbeddingProvider(Protocol):
    """Low-level embedding generation provider."""

    provider_name: str

    def embed(self, texts: Sequence[str], *, model: str) -> EmbeddingResponse: ...


@runtime_checkable
class AsyncChatProvider(Protocol):
    """Async low-level chat completion provider."""

    provider_name: str

    async def complete(
        self,
        messages: Sequence[ChatMessage],
        *,
        model: str,
        temperature: float | None = 0.0,
        max_tokens: int | None = None,
    ) -> ChatResponse: ...


@runtime_checkable
class AsyncEmbeddingProvider(Protocol):
    """Async low-level embedding generation provider."""

    provider_name: str

    async def embed(self, texts: Sequence[str], *, model: str) -> EmbeddingResponse: ...
