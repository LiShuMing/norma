"""Independent in-memory test doubles implementing Norma SPI protocols.

These fakes intentionally avoid wrapping production SQLite or Postgres backends so
that contract tests remain non-tautological.
"""

from __future__ import annotations

import hashlib
import math
import re
import time
import uuid
from collections.abc import Callable, Sequence
from dataclasses import replace

from norma.core.capabilities import Dialect, StorageCapabilities
from norma.core.errors import (
    QueryBudgetExceededError,
    VectorDimensionError,
    VectorModelMismatchError,
    VectorValidationError,
)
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
    normalize_unit_vector,
    utc_now_iso,
)

_TOKEN_RE = re.compile(r"[a-z0-9_]+|[\u4e00-\u9fff]", re.IGNORECASE)


def _tokenize(text: str) -> list[str]:
    return [tok.lower() for tok in _TOKEN_RE.findall(text)]


class InMemoryFullTextBackend:
    """Independent in-memory implementation of :class:`FullTextBackend`."""

    def __init__(self) -> None:
        self._docs: dict[tuple[str, str], FullTextDocument] = {}
        self.mutation_count = 0

    def capabilities(self) -> StorageCapabilities:
        return StorageCapabilities(
            backend_name="inmemory-fts",
            dialect=Dialect.MEMORY,
            supports_fts=True,
            supports_cjk_tokenizer=True,
        )

    def upsert_document(self, doc: FullTextDocument) -> bool:
        key = (doc.namespace, doc.doc_id)
        if self._docs.get(key) == doc:
            return False
        self._docs[key] = doc
        self.mutation_count += 1
        return True

    def delete_document(self, doc_id: str, *, namespace: str = "default") -> bool:
        removed = self._docs.pop((namespace, doc_id), None) is not None
        if removed:
            self.mutation_count += 1
        return removed

    def search(
        self,
        query: str,
        *,
        namespace: str = "default",
        collection: str | None = None,
        limit: int = 10,
    ) -> list[FullTextHit]:
        terms = set(_tokenize(query))
        if not terms or limit <= 0:
            return []
        hits: list[FullTextHit] = []
        for (doc_ns, _), doc in self._docs.items():
            if doc_ns != namespace:
                continue
            if collection is not None and doc.collection != collection:
                continue
            title_tokens = _tokenize(doc.title)
            body_tokens = _tokenize(doc.body)
            all_tokens = set(title_tokens) | set(body_tokens)
            if not terms.issubset(all_tokens):
                continue
            score = sum(
                2.0 * title_tokens.count(term) + 1.0 * body_tokens.count(term) for term in terms
            )
            hits.append(
                FullTextHit(
                    doc_id=doc.doc_id,
                    score=score,
                    snippet=doc.body[:160],
                    namespace=doc.namespace,
                    metadata=dict(doc.metadata),
                )
            )
        hits.sort(key=lambda h: (-h.score, h.doc_id))
        return hits[:limit]

    def document_count(self, *, namespace: str = "default") -> int:
        return sum(1 for doc_ns, _ in self._docs if doc_ns == namespace)

    def close(self) -> None:
        return None


class InMemoryVectorBackend:
    """Independent in-memory implementation of :class:`VectorBackend`."""

    def __init__(self) -> None:
        self._generations: dict[str, VectorGeneration] = {}
        self._vectors: dict[str, dict[str, VectorRecord]] = {}

    def capabilities(self) -> StorageCapabilities:
        return StorageCapabilities(
            backend_name="inmemory-vector",
            dialect=Dialect.MEMORY,
            supports_vector_search=True,
            supports_ann_index=False,
        )

    def create_generation(
        self,
        *,
        model_id: str,
        dimension: int,
        namespace: str = "default",
        metric: VectorMetric = "cosine",
        chunker_version: str = "v1",
        generation_id: str | None = None,
    ) -> VectorGeneration:
        if not model_id.strip():
            raise VectorValidationError("model_id must be non-empty")
        if dimension < 1 or dimension > 16384:
            raise VectorDimensionError(f"invalid dimension: {dimension}")
        gid = generation_id or f"gen-{uuid.uuid4().hex[:12]}"
        if gid in self._generations:
            raise VectorValidationError(f"generation '{gid}' already exists")
        gen = VectorGeneration(
            generation_id=gid,
            model_id=model_id,
            dimension=dimension,
            metric=metric,
            status="building",
            namespace=namespace,
            chunker_version=chunker_version,
            vector_count=0,
        )
        self._generations[gid] = gen
        self._vectors[gid] = {}
        return gen

    def active_generation(self, *, namespace: str = "default") -> VectorGeneration | None:
        for gen in self._generations.values():
            if gen.namespace == namespace and gen.status == "active":
                return gen
        return None

    def activate_generation(self, generation_id: str) -> VectorGeneration:
        target = self._generations.get(generation_id)
        if target is None:
            raise KeyError(f"unknown generation '{generation_id}'")
        now = utc_now_iso()
        for gid, gen in list(self._generations.items()):
            if (
                gen.namespace == target.namespace
                and gen.status == "active"
                and gid != generation_id
            ):
                self._generations[gid] = replace(gen, status="retired")
        activated = replace(target, status="active", activated_at=now)
        self._generations[generation_id] = activated
        return activated

    def retire_generation(self, generation_id: str) -> VectorGeneration:
        target = self._generations.get(generation_id)
        if target is None:
            raise KeyError(f"unknown generation '{generation_id}'")
        retired = replace(target, status="retired")
        self._generations[generation_id] = retired
        return retired

    def list_generations(self, *, namespace: str | None = None) -> list[VectorGeneration]:
        gens = list(self._generations.values())
        if namespace is not None:
            gens = [g for g in gens if g.namespace == namespace]
        return sorted(gens, key=lambda g: (g.created_at, g.generation_id))

    def upsert_vectors(
        self,
        generation_id: str,
        records: Sequence[VectorRecord],
    ) -> int:
        gen = self._generations.get(generation_id)
        if gen is None:
            raise KeyError(f"unknown generation '{generation_id}'")
        bucket = self._vectors[generation_id]
        for rec in records:
            if len(rec.values) != gen.dimension:
                raise VectorDimensionError(
                    f"expected dimension {gen.dimension}, got {len(rec.values)}"
                )
            values = (
                normalize_unit_vector(rec.values)
                if gen.metric == "cosine"
                else tuple(float(v) for v in rec.values)
            )
            bucket[rec.record_id] = replace(rec, values=values)
        self._generations[generation_id] = replace(gen, vector_count=len(bucket))
        return len(records)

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
    ) -> list[VectorHit]:
        if generation_id is not None:
            gen = self._generations.get(generation_id)
        else:
            gen = self.active_generation(namespace=namespace)
        if gen is None:
            return []
        if gen.model_id != model_id:
            raise VectorModelMismatchError(
                f"generation '{gen.generation_id}' uses model '{gen.model_id}', "
                f"but query requested '{model_id}'"
            )
        if len(query_vector) != gen.dimension:
            raise VectorDimensionError(
                f"expected query dimension {gen.dimension}, got {len(query_vector)}"
            )
        qvec = (
            normalize_unit_vector(query_vector)
            if gen.metric == "cosine"
            else tuple(float(v) for v in query_vector)
        )
        deadline = time.monotonic() + deadline_seconds if deadline_seconds is not None else None
        hits: list[VectorHit] = []
        for rec in self._vectors[gen.generation_id].values():
            if deadline is not None and time.monotonic() > deadline:
                raise QueryBudgetExceededError("vector search exceeded deadline")
            if filter_ids is not None and rec.record_id not in filter_ids:
                continue
            if gen.metric in ("cosine", "dot"):
                score = sum(a * b for a, b in zip(rec.values, qvec, strict=True))
            else:
                dist = math.sqrt(sum((a - b) ** 2 for a, b in zip(rec.values, qvec, strict=True)))
                score = -dist
            if score >= min_score:
                hits.append(
                    VectorHit(
                        record_id=rec.record_id,
                        score=score,
                        namespace=rec.namespace,
                        parent_id=rec.parent_id,
                        version=rec.version,
                        metadata=dict(rec.metadata),
                    )
                )
        hits.sort(key=lambda h: (-h.score, h.record_id))
        return hits[:limit]

    def close(self) -> None:
        return None


class InMemorySyncStateStore:
    """Independent in-memory implementation of :class:`SyncStateStore`."""

    def __init__(self) -> None:
        self._watermarks: dict[tuple[str, str, str], SyncWatermark] = {}
        self.write_count = 0

    def get_watermark(
        self,
        stream_id: str,
        *,
        namespace: str = "default",
        tenant_id: str = "default",
    ) -> SyncWatermark | None:
        return self._watermarks.get((tenant_id, namespace, stream_id))

    def set_watermark(self, watermark: SyncWatermark) -> bool:
        key = (watermark.tenant_id, watermark.namespace, watermark.stream_id)
        existing = self._watermarks.get(key)
        if (
            existing is not None
            and existing.cursor == watermark.cursor
            and existing.content_hash == watermark.content_hash
            and existing.rows_synced == watermark.rows_synced
            and existing.metadata == watermark.metadata
        ):
            return False
        self._watermarks[key] = watermark
        self.write_count += 1
        return True

    def list_watermarks(
        self,
        *,
        namespace: str | None = None,
        tenant_id: str = "default",
    ) -> list[SyncWatermark]:
        results = [
            wm
            for (wm_tenant, wm_ns, _), wm in self._watermarks.items()
            if wm_tenant == tenant_id and (namespace is None or wm_ns == namespace)
        ]
        return sorted(results, key=lambda wm: (wm.namespace, wm.stream_id))

    def delete_watermark(
        self,
        stream_id: str,
        *,
        namespace: str = "default",
        tenant_id: str = "default",
    ) -> bool:
        removed = self._watermarks.pop((tenant_id, namespace, stream_id), None) is not None
        if removed:
            self.write_count += 1
        return removed


class FakeChatProvider:
    """Deterministic chat provider test double with programmable hook/failures."""

    provider_name = "fake-chat"

    def __init__(
        self,
        responder: Callable[[Sequence[ChatMessage], str], str] | None = None,
        *,
        fail_times: int = 0,
        failure_factory: Callable[[], Exception] | None = None,
    ) -> None:
        self._responder = responder
        self._remaining_failures = fail_times
        self._failure_factory = failure_factory
        self.call_count = 0

    def complete(
        self,
        messages: Sequence[ChatMessage],
        *,
        model: str,
        temperature: float | None = 0.0,
        max_tokens: int | None = None,
    ) -> ChatResponse:
        del temperature, max_tokens
        self.call_count += 1
        if self._remaining_failures > 0:
            self._remaining_failures -= 1
            if self._failure_factory is not None:
                raise self._failure_factory()
            raise RuntimeError("transient fake provider error")
        if self._responder is not None:
            content = self._responder(messages, model)
        else:
            last = messages[-1].content if messages else ""
            content = f"echo:{last}"
        input_tokens = sum(max(1, len(str(m.content)) // 4) for m in messages)
        output_tokens = max(1, len(content) // 4)
        return ChatResponse(
            content=content,
            model=model,
            provider=self.provider_name,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
        )


class FakeEmbeddingProvider:
    """Deterministic hash-based unit embedding provider for offline testing."""

    provider_name = "fake-embed"

    def __init__(self, *, dimension: int = 8) -> None:
        self.dimension = dimension
        self.call_count = 0

    def embed(self, texts: Sequence[str], *, model: str) -> EmbeddingResponse:
        self.call_count += 1
        vectors: list[tuple[float, ...]] = []
        for text in texts:
            digest = hashlib.sha256(f"{model}:{text}".encode()).digest()
            raw = [((digest[i % len(digest)] / 255.0) * 2.0) - 1.0 for i in range(self.dimension)]
            vectors.append(normalize_unit_vector(raw))
        tokens = sum(max(1, len(t) // 4) for t in texts)
        return EmbeddingResponse(
            vectors=tuple(vectors),
            model=model,
            provider=self.provider_name,
            input_tokens=tokens,
        )


class FakeAsyncChatProvider:
    """Async wrapper over :class:`FakeChatProvider` for offline asyncio tests."""

    def __init__(self, inner: FakeChatProvider | None = None) -> None:
        self._inner = inner or FakeChatProvider()
        self.provider_name = self._inner.provider_name

    @property
    def call_count(self) -> int:
        return self._inner.call_count

    async def complete(
        self,
        messages: Sequence[ChatMessage],
        *,
        model: str,
        temperature: float | None = 0.0,
        max_tokens: int | None = None,
    ) -> ChatResponse:
        return self._inner.complete(
            messages,
            model=model,
            temperature=temperature,
            max_tokens=max_tokens,
        )


class FakeAsyncEmbeddingProvider:
    """Async wrapper over :class:`FakeEmbeddingProvider` for offline asyncio tests."""

    def __init__(self, *, dimension: int = 8) -> None:
        self._inner = FakeEmbeddingProvider(dimension=dimension)
        self.provider_name = self._inner.provider_name

    @property
    def call_count(self) -> int:
        return self._inner.call_count

    async def embed(self, texts: Sequence[str], *, model: str) -> EmbeddingResponse:
        return self._inner.embed(texts, model=model)
