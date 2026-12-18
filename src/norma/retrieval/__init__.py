"""Retrieval layer exports for Norma."""

from norma.retrieval.fts import (
    SQLiteFullTextBackend,
    build_guarded_fts_query,
    normalize_cjk_for_fts,
)
from norma.retrieval.hybrid import (
    FusedChannelHit,
    HybridConfig,
    HybridRetriever,
    fuse_channels,
    reciprocal_rank_fusion,
)
from norma.retrieval.rerank import (
    GuardedReranker,
    RerankCandidate,
    Reranker,
    RerankOutcome,
    RerankResult,
)
from norma.retrieval.vector import (
    SNAPSHOT_FORMAT,
    SQLiteVectorBackend,
    numpy_available,
    pack_f32,
    sqlite_vec_available,
    unpack_f32,
)

__all__ = [
    "FusedChannelHit",
    "GuardedReranker",
    "HybridConfig",
    "HybridRetriever",
    "RerankCandidate",
    "RerankOutcome",
    "RerankResult",
    "Reranker",
    "SNAPSHOT_FORMAT",
    "SQLiteFullTextBackend",
    "SQLiteVectorBackend",
    "build_guarded_fts_query",
    "fuse_channels",
    "normalize_cjk_for_fts",
    "numpy_available",
    "pack_f32",
    "reciprocal_rank_fusion",
    "sqlite_vec_available",
    "unpack_f32",
]
