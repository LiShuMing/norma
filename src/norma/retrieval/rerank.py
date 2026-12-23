"""Reranker SPI protocol and guarded fail-open reranking wrapper."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable

from norma.core.errors import ProviderError


@dataclass(frozen=True, slots=True)
class RerankCandidate:
    """Candidate passed into a :class:`Reranker`."""

    doc_id: str
    text: str
    base_score: float = 0.0
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class RerankResult:
    """Single reranked candidate with both original and post-rerank positions."""

    doc_id: str
    score: float
    base_rank: int
    rerank_rank: int
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class RerankOutcome:
    """Structured outcome returned by :class:`GuardedReranker`."""

    results: tuple[RerankResult, ...]
    degraded: bool = False
    warning: str | None = None


@runtime_checkable
class Reranker(Protocol):
    """Pluggable second-stage reranker (cross-encoder, API, or LLM-based)."""

    def score(
        self,
        query: str,
        candidates: Sequence[RerankCandidate],
    ) -> Sequence[tuple[str, float]]:
        """Return ``(doc_id, score)`` pairs for the supplied candidates."""
        ...


class GuardedReranker:
    """Wraps a :class:`Reranker` with pool bounds, ID integrity checks, and fail-open fallback.

    Invariants enforced:
    - Never expands the candidate pool beyond ``max_pool_size``.
    - Rejects hallucinated/unknown ``doc_id`` values or non-finite scores.
    - When ``preserve_pool=True``, items omitted by the reranker stay at the tail in
      their original base order rather than being silently dropped.
    - When ``fallback_on_error=True``, reranker exceptions fall back cleanly to the
      primary base order with ``degraded=True`` and a descriptive ``warning``.
    """

    def __init__(
        self,
        reranker: Reranker | None,
        *,
        max_pool_size: int = 50,
        preserve_pool: bool = True,
        fallback_on_error: bool = True,
    ) -> None:
        if max_pool_size < 1:
            raise ValueError("max_pool_size must be >= 1")
        self._reranker = reranker
        self._max_pool_size = max_pool_size
        self._preserve_pool = preserve_pool
        self._fallback_on_error = fallback_on_error

    def rerank(
        self,
        query: str,
        candidates: Sequence[RerankCandidate],
        *,
        limit: int | None = None,
    ) -> RerankOutcome:
        if not candidates or (limit is not None and limit <= 0):
            return RerankOutcome(results=(), degraded=False, warning=None)

        # Deduplicate while preserving base order and enforcing max_pool_size.
        # Freeze as a tuple and snapshot metadata so a misbehaving reranker cannot
        # mutate the pool in place and corrupt fallback or preserve_pool invariants.
        deduped: list[RerankCandidate] = []
        seen_ids: set[str] = set()
        for cand in candidates:
            if cand.doc_id in seen_ids:
                continue
            seen_ids.add(cand.doc_id)
            deduped.append(
                RerankCandidate(
                    doc_id=cand.doc_id,
                    text=cand.text,
                    base_score=cand.base_score,
                    metadata=dict(cand.metadata),
                )
            )
            if len(deduped) >= self._max_pool_size:
                break

        pool: tuple[RerankCandidate, ...] = tuple(deduped)
        saved_metadata = {cand.doc_id: dict(cand.metadata) for cand in pool}
        base_ranks = {cand.doc_id: idx for idx, cand in enumerate(pool, start=1)}
        by_id = {cand.doc_id: cand for cand in pool}

        if self._reranker is None:
            return self._fallback(
                pool,
                base_ranks,
                saved_metadata,
                limit=limit,
                warning="reranker_unconfigured",
            )

        try:
            raw_scores = list(self._reranker.score(query, pool))
            scored_map: dict[str, float] = {}
            for doc_id, score in raw_scores:
                if doc_id not in by_id:
                    raise ProviderError(f"reranker returned unknown doc_id '{doc_id}'")
                if doc_id in scored_map:
                    raise ProviderError(f"reranker returned duplicate doc_id '{doc_id}'")
                if isinstance(score, bool) or not isinstance(score, (int, float)):
                    raise ProviderError(f"reranker returned non-numeric score for '{doc_id}'")
                fscore = float(score)
                if not math.isfinite(fscore):
                    raise ProviderError(f"reranker returned non-finite score for '{doc_id}'")
                scored_map[doc_id] = fscore
        except Exception as exc:
            if not self._fallback_on_error:
                if isinstance(exc, ProviderError):
                    raise
                raise ProviderError(f"reranker failed: {exc}") from exc
            return self._fallback(
                pool,
                base_ranks,
                saved_metadata,
                limit=limit,
                warning=f"reranker_degraded:{type(exc).__name__}",
            )

        ranked_ids = sorted(
            scored_map.keys(),
            key=lambda doc_id: (-scored_map[doc_id], base_ranks[doc_id], doc_id),
        )
        if self._preserve_pool:
            for cand in pool:
                if cand.doc_id not in scored_map:
                    ranked_ids.append(cand.doc_id)

        if limit is not None:
            ranked_ids = ranked_ids[:limit]

        results = tuple(
            RerankResult(
                doc_id=doc_id,
                score=scored_map.get(doc_id, by_id[doc_id].base_score),
                base_rank=base_ranks[doc_id],
                rerank_rank=pos,
                metadata=dict(saved_metadata[doc_id]),
            )
            for pos, doc_id in enumerate(ranked_ids, start=1)
        )
        return RerankOutcome(results=results, degraded=False, warning=None)

    @staticmethod
    def _fallback(
        pool: Sequence[RerankCandidate],
        base_ranks: dict[str, int],
        saved_metadata: dict[str, dict[str, Any]],
        *,
        limit: int | None,
        warning: str,
    ) -> RerankOutcome:
        sliced = pool[:limit] if limit is not None else pool
        results = tuple(
            RerankResult(
                doc_id=cand.doc_id,
                score=cand.base_score,
                base_rank=base_ranks[cand.doc_id],
                rerank_rank=pos,
                metadata=dict(saved_metadata[cand.doc_id]),
            )
            for pos, cand in enumerate(sliced, start=1)
        )
        return RerankOutcome(results=results, degraded=True, warning=warning)
