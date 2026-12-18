"""Retrieval layer exports for Norma."""

from norma.retrieval.fts import (
    SQLiteFullTextBackend,
    build_guarded_fts_query,
    normalize_cjk_for_fts,
)
from norma.retrieval.hybrid import HybridConfig, HybridRetriever, reciprocal_rank_fusion
from norma.retrieval.vector import (
    SNAPSHOT_FORMAT,
    SQLiteVectorBackend,
    numpy_available,
    pack_f32,
    sqlite_vec_available,
    unpack_f32,
)

__all__ = [
    "HybridConfig",
    "HybridRetriever",
    "SNAPSHOT_FORMAT",
    "SQLiteFullTextBackend",
    "SQLiteVectorBackend",
    "build_guarded_fts_query",
    "normalize_cjk_for_fts",
    "numpy_available",
    "pack_f32",
    "reciprocal_rank_fusion",
    "sqlite_vec_available",
    "unpack_f32",
]
