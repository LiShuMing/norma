"""Offline evaluation runner and A/B regression comparison harness."""

from __future__ import annotations

import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from norma.eval.metrics import (
    hit_rate_at_k,
    ndcg_at_k,
    percentile,
    precision_at_k,
    recall_at_k,
    reciprocal_rank,
)


@dataclass(frozen=True, slots=True)
class EvalCase:
    """Single golden retrieval test case."""

    case_id: str
    query: str
    relevant_ids: frozenset[str]
    relevance_grades: dict[str, float] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class CaseResult:
    """Per-case evaluation output."""

    case_id: str
    retrieved_ids: tuple[str, ...]
    latency_ms: float
    metrics: dict[str, float]


@dataclass(frozen=True, slots=True)
class EvalReport:
    """Aggregated evaluation report across a dataset."""

    run_name: str
    case_count: int
    aggregate: dict[str, float]
    latency_ms: dict[str, float]
    cases: tuple[CaseResult, ...]

    def to_dict(self) -> dict[str, Any]:
        """Serialize report to a JSON-compatible dictionary."""
        return {
            "run_name": self.run_name,
            "case_count": self.case_count,
            "aggregate": dict(self.aggregate),
            "latency_ms": dict(self.latency_ms),
            "cases": [
                {
                    "case_id": c.case_id,
                    "retrieved_ids": list(c.retrieved_ids),
                    "latency_ms": round(c.latency_ms, 3),
                    "metrics": dict(c.metrics),
                }
                for c in self.cases
            ],
        }

    def to_markdown(self) -> str:
        """Render a concise Markdown summary table."""
        lines = [
            f"## Eval Report: `{self.run_name}` ({self.case_count} cases)",
            "",
            "| Metric | Value |",
            "| --- | ---: |",
        ]
        for key in sorted(self.aggregate):
            lines.append(f"| `{key}` | {self.aggregate[key]:.4f} |")
        for key in ("p50", "p95", "p99"):
            if key in self.latency_ms:
                lines.append(f"| `latency_{key}_ms` | {self.latency_ms[key]:.2f} |")
        return "\n".join(lines)


@dataclass(frozen=True, slots=True)
class EvalComparison:
    """A/B comparison between a baseline and candidate :class:`EvalReport`."""

    baseline_name: str
    candidate_name: str
    metric_deltas: dict[str, float]
    regressions: tuple[str, ...]
    passed: bool

    def to_markdown(self) -> str:
        """Render an A/B metric delta table."""
        status = "PASS" if self.passed else "FAIL"
        lines = [
            f"## A/B Eval: `{self.baseline_name}` -> `{self.candidate_name}` ({status})",
            "",
            "| Metric | Delta |",
            "| --- | ---: |",
        ]
        for key in sorted(self.metric_deltas):
            delta = self.metric_deltas[key]
            lines.append(f"| `{key}` | {delta:+.4f} |")
        if self.regressions:
            lines.append("")
            lines.append("Regressions: " + ", ".join(f"`{m}`" for m in self.regressions))
        return "\n".join(lines)


class EvalRunner:
    """Executes a retrieval callable over :class:`EvalCase` items and aggregates IR metrics."""

    def __init__(self, *, ks: Sequence[int] = (1, 5, 10)) -> None:
        if not ks or any(k < 1 for k in ks):
            raise ValueError("ks must be a non-empty sequence of positive integers")
        self._ks = tuple(sorted(set(ks)))

    def evaluate(
        self,
        run_name: str,
        cases: Sequence[EvalCase],
        retriever: Callable[[EvalCase], Sequence[str]],
    ) -> EvalReport:
        """Run ``retriever`` on each case and compute mean metrics and latency percentiles."""
        results: list[CaseResult] = []
        latencies: list[float] = []
        metric_totals: dict[str, float] = {}

        for case in cases:
            start = time.perf_counter()
            retrieved = tuple(retriever(case))
            elapsed_ms = (time.perf_counter() - start) * 1000.0
            latencies.append(elapsed_ms)

            rel_for_ndcg: Mapping[str, float] | frozenset[str] = (
                case.relevance_grades if case.relevance_grades else case.relevant_ids
            )
            case_metrics: dict[str, float] = {
                "mrr": reciprocal_rank(retrieved, case.relevant_ids),
            }
            for k in self._ks:
                case_metrics[f"recall@{k}"] = recall_at_k(retrieved, case.relevant_ids, k)
                case_metrics[f"precision@{k}"] = precision_at_k(retrieved, case.relevant_ids, k)
                case_metrics[f"hit@{k}"] = hit_rate_at_k(retrieved, case.relevant_ids, k)
                case_metrics[f"ndcg@{k}"] = ndcg_at_k(retrieved, rel_for_ndcg, k)

            for name, value in case_metrics.items():
                metric_totals[name] = metric_totals.get(name, 0.0) + value

            results.append(
                CaseResult(
                    case_id=case.case_id,
                    retrieved_ids=retrieved,
                    latency_ms=elapsed_ms,
                    metrics=case_metrics,
                )
            )

        count = len(results)
        aggregate = (
            {name: total / count for name, total in sorted(metric_totals.items())} if count else {}
        )
        latency_summary = {
            "p50": percentile(latencies, 50.0),
            "p95": percentile(latencies, 95.0),
            "p99": percentile(latencies, 99.0),
        }
        return EvalReport(
            run_name=run_name,
            case_count=count,
            aggregate=aggregate,
            latency_ms=latency_summary,
            cases=tuple(results),
        )


def compare_reports(
    baseline: EvalReport,
    candidate: EvalReport,
    *,
    max_regression: float = 0.01,
    gate_metrics: Sequence[str] | None = None,
) -> EvalComparison:
    """Compare two reports and fail if any gated metric regresses beyond ``max_regression``."""
    shared_keys = sorted(set(baseline.aggregate) & set(candidate.aggregate))
    deltas = {key: candidate.aggregate[key] - baseline.aggregate[key] for key in shared_keys}
    checked = set(gate_metrics) if gate_metrics is not None else set(shared_keys)
    regressions = tuple(
        key for key in shared_keys if key in checked and deltas[key] < -abs(max_regression)
    )
    return EvalComparison(
        baseline_name=baseline.run_name,
        candidate_name=candidate.run_name,
        metric_deltas=deltas,
        regressions=regressions,
        passed=len(regressions) == 0,
    )
