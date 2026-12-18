"""Standard offline information retrieval metrics and latency percentiles."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from collections.abc import Set as AbstractSet


def _dedup_prefix(ranked_ids: Sequence[str], k: int) -> list[str]:
    if k < 1:
        raise ValueError("k must be >= 1")
    return list(dict.fromkeys(ranked_ids))[:k]


def recall_at_k(ranked_ids: Sequence[str], relevant_ids: AbstractSet[str], k: int) -> float:
    """Fraction of relevant documents retrieved within top-``k`` unique results."""
    if not relevant_ids:
        return 0.0
    top = _dedup_prefix(ranked_ids, k)
    hits = sum(1 for doc_id in top if doc_id in relevant_ids)
    return hits / len(relevant_ids)


def precision_at_k(ranked_ids: Sequence[str], relevant_ids: AbstractSet[str], k: int) -> float:
    """Fraction of top-``k`` unique slots occupied by relevant documents."""
    top = _dedup_prefix(ranked_ids, k)
    hits = sum(1 for doc_id in top if doc_id in relevant_ids)
    return hits / k


def hit_rate_at_k(ranked_ids: Sequence[str], relevant_ids: AbstractSet[str], k: int) -> float:
    """Return ``1.0`` if at least one relevant document appears in top-``k``, else ``0.0``."""
    top = _dedup_prefix(ranked_ids, k)
    return 1.0 if any(doc_id in relevant_ids for doc_id in top) else 0.0


def reciprocal_rank(
    ranked_ids: Sequence[str],
    relevant_ids: AbstractSet[str],
    *,
    k: int | None = None,
) -> float:
    """Reciprocal rank (``1 / rank``) of the first relevant result (optionally capped at ``k``)."""
    unique = _dedup_prefix(ranked_ids, k) if k is not None else list(dict.fromkeys(ranked_ids))
    for rank, doc_id in enumerate(unique, start=1):
        if doc_id in relevant_ids:
            return 1.0 / rank
    return 0.0


def ndcg_at_k(
    ranked_ids: Sequence[str],
    relevance: Mapping[str, float] | AbstractSet[str],
    k: int,
) -> float:
    """Normalized Discounted Cumulative Gain at ``k`` for binary or graded relevance."""
    rel_map: dict[str, float] = (
        {doc_id: float(grade) for doc_id, grade in relevance.items() if float(grade) > 0.0}
        if isinstance(relevance, Mapping)
        else {doc_id: 1.0 for doc_id in relevance}
    )
    if not rel_map:
        return 0.0

    top = _dedup_prefix(ranked_ids, k)
    dcg = sum(
        (2.0 ** rel_map[doc_id] - 1.0) / math.log2(rank + 1)
        for rank, doc_id in enumerate(top, start=1)
        if doc_id in rel_map
    )
    ideal_grades = sorted(rel_map.values(), reverse=True)[:k]
    idcg = sum(
        (2.0**grade - 1.0) / math.log2(rank + 1) for rank, grade in enumerate(ideal_grades, start=1)
    )
    return dcg / idcg if idcg > 0.0 else 0.0


def percentile(values: Sequence[float], p: float) -> float:
    """Compute linear-interpolated percentile ``p`` (0..100) over ``values``."""
    if not 0.0 <= p <= 100.0:
        raise ValueError("p must be within [0, 100]")
    if not values:
        return 0.0
    ordered = sorted(float(v) for v in values)
    if len(ordered) == 1:
        return ordered[0]
    pos = (p / 100.0) * (len(ordered) - 1)
    lo = math.floor(pos)
    hi = math.ceil(pos)
    if lo == hi:
        return ordered[lo]
    frac = pos - lo
    return ordered[lo] + frac * (ordered[hi] - ordered[lo])
