"""Hybrid FTS + Vector retrieval using deterministic Reciprocal Rank Fusion (RRF)."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from norma.core.protocols import FullTextBackend, VectorBackend
from norma.core.types import FullTextHit, HybridHit, VectorHit


@dataclass(frozen=True, slots=True)
class FusedChannelHit:
    """Single item fused across N independent ranked channels via weighted RRF."""

    doc_id: str
    score: float
    channel_ranks: dict[str, int] = field(default_factory=dict)
    channel_contributions: dict[str, float] = field(default_factory=dict)


def fuse_channels(
    channels: Mapping[str, Sequence[str]],
    *,
    weights: Mapping[str, float] | None = None,
    rrf_k: int = 60,
    limit: int | None = None,
) -> list[FusedChannelHit]:
    """Fuse N ranked ID lists using weighted Reciprocal Rank Fusion.

    Each ID votes at most once per channel (first occurrence wins). Channel weights
    default to ``1.0`` and must be finite and non-negative. Ties break deterministically
    by ``doc_id`` ascending.
    """
    if isinstance(rrf_k, bool) or not isinstance(rrf_k, int) or rrf_k < 1:
        raise ValueError("rrf_k must be a positive integer")
    if limit is not None and limit <= 0:
        return []

    resolved_weights = dict(weights or {})
    scores: dict[str, float] = {}
    ranks_map: dict[str, dict[str, int]] = {}
    contrib_map: dict[str, dict[str, float]] = {}

    for channel_name, raw_ids in channels.items():
        weight = float(resolved_weights.get(channel_name, 1.0))
        if not math.isfinite(weight) or weight < 0.0:
            raise ValueError(f"invalid weight for channel '{channel_name}': {weight!r}")
        if weight == 0.0:
            continue
        for rank, doc_id in enumerate(dict.fromkeys(raw_ids), start=1):
            contribution = weight / (rrf_k + rank)
            scores[doc_id] = scores.get(doc_id, 0.0) + contribution
            ranks_map.setdefault(doc_id, {})[channel_name] = rank
            contrib_map.setdefault(doc_id, {})[channel_name] = contribution

    fused = [
        FusedChannelHit(
            doc_id=doc_id,
            score=total_score,
            channel_ranks=ranks_map[doc_id],
            channel_contributions=contrib_map[doc_id],
        )
        for doc_id, total_score in scores.items()
    ]
    fused.sort(key=lambda hit: (-hit.score, hit.doc_id))
    return fused[:limit] if limit is not None else fused


@dataclass(frozen=True, slots=True)
class HybridConfig:
    """Tuning parameters for RRF score fusion."""

    rrf_k: int = 60
    fts_weight: float = 1.0
    vector_weight: float = 1.0
    candidate_multiplier: int = 3


def reciprocal_rank_fusion(
    fts_hits: Sequence[FullTextHit],
    vector_hits: Sequence[VectorHit],
    *,
    rrf_k: int = 60,
    fts_weight: float = 1.0,
    vector_weight: float = 1.0,
    limit: int = 10,
) -> list[HybridHit]:
    """Fuse lexical and semantic rankings via Reciprocal Rank Fusion.

    When vector hits carry ``parent_id``, the parent document ID is used as the fusion
    key so chunk-level semantic hits deduplicate cleanly against document-level FTS hits.
    """
    if limit <= 0:
        return []
    scores: dict[str, float] = {}
    fts_ranks: dict[str, tuple[int, FullTextHit]] = {}
    vec_ranks: dict[str, tuple[int, VectorHit]] = {}

    for rank, hit in enumerate(fts_hits, start=1):
        if hit.doc_id not in fts_ranks:
            fts_ranks[hit.doc_id] = (rank, hit)
            scores[hit.doc_id] = scores.get(hit.doc_id, 0.0) + fts_weight / (rrf_k + rank)

    for rank, vhit in enumerate(vector_hits, start=1):
        key = vhit.parent_id or vhit.record_id
        if key not in vec_ranks:
            vec_ranks[key] = (rank, vhit)
            scores[key] = scores.get(key, 0.0) + vector_weight / (rrf_k + rank)

    fused: list[HybridHit] = []
    for doc_id, total_score in scores.items():
        fts_entry = fts_ranks.get(doc_id)
        vec_entry = vec_ranks.get(doc_id)
        merged_meta: dict[str, object] = {}
        if vec_entry is not None:
            merged_meta.update(vec_entry[1].metadata)
        if fts_entry is not None:
            merged_meta.update(fts_entry[1].metadata)
        fused.append(
            HybridHit(
                doc_id=doc_id,
                score=total_score,
                fts_rank=fts_entry[0] if fts_entry else None,
                vector_rank=vec_entry[0] if vec_entry else None,
                fts_score=fts_entry[1].score if fts_entry else None,
                vector_score=vec_entry[1].score if vec_entry else None,
                snippet=fts_entry[1].snippet if fts_entry else "",
                metadata=merged_meta,
            )
        )
    fused.sort(key=lambda h: (-h.score, h.doc_id))
    return fused[:limit]


class HybridRetriever:
    """Coordinates full-text search and vector similarity search with RRF fusion."""

    def __init__(
        self,
        *,
        fts: FullTextBackend | None = None,
        vector: VectorBackend | None = None,
        config: HybridConfig | None = None,
    ) -> None:
        if fts is None and vector is None:
            raise ValueError("HybridRetriever requires at least one of fts or vector backend")
        self._fts = fts
        self._vector = vector
        self._config = config or HybridConfig()

    def search(
        self,
        query_text: str,
        *,
        query_vector: Sequence[float] | None = None,
        model_id: str | None = None,
        namespace: str = "default",
        collection: str | None = None,
        filter_ids: set[str] | None = None,
        limit: int = 10,
        min_vector_score: float = -1.0,
        deadline_seconds: float | None = None,
    ) -> list[HybridHit]:
        """Run lexical and/or vector search and fuse candidate lists with RRF."""
        if limit <= 0:
            return []
        pool_limit = max(limit, limit * self._config.candidate_multiplier)

        fts_hits: list[FullTextHit] = []
        if self._fts is not None and query_text.strip():
            raw_fts = self._fts.search(
                query_text,
                namespace=namespace,
                collection=collection,
                limit=pool_limit,
            )
            if filter_ids is not None:
                fts_hits = [h for h in raw_fts if h.doc_id in filter_ids]
            else:
                fts_hits = raw_fts

        vec_hits: list[VectorHit] = []
        if self._vector is not None and query_vector is not None:
            if not model_id:
                raise ValueError("model_id is required when searching with query_vector")
            vec_hits = self._vector.search(
                query_vector,
                model_id=model_id,
                namespace=namespace,
                limit=pool_limit,
                min_score=min_vector_score,
                filter_ids=filter_ids,
                deadline_seconds=deadline_seconds,
            )

        return reciprocal_rank_fusion(
            fts_hits,
            vec_hits,
            rrf_k=self._config.rrf_k,
            fts_weight=self._config.fts_weight,
            vector_weight=self._config.vector_weight,
            limit=limit,
        )
