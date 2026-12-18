"""Offline retrieval evaluation metrics and A/B regression runner."""

from norma.eval.metrics import (
    hit_rate_at_k,
    ndcg_at_k,
    percentile,
    precision_at_k,
    recall_at_k,
    reciprocal_rank,
)
from norma.eval.runner import (
    CaseResult,
    EvalCase,
    EvalComparison,
    EvalReport,
    EvalRunner,
    compare_reports,
)

__all__ = [
    "CaseResult",
    "EvalCase",
    "EvalComparison",
    "EvalReport",
    "EvalRunner",
    "compare_reports",
    "hit_rate_at_k",
    "ndcg_at_k",
    "percentile",
    "precision_at_k",
    "recall_at_k",
    "reciprocal_rank",
]
