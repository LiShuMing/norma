"""Transparent SQLite-backed LLM/embedding usage and cost ledger."""

from __future__ import annotations

from typing import Any

from norma.core.types import UsageRecord
from norma.storage.sqlite import SQLiteBackend

_USAGE_TABLE = "__norma_llm_usage"


class SQLiteUsageLedger:
    """Persists :class:`UsageRecord` rows matching ``contracts/llm-usage-v1.schema.json``."""

    def __init__(self, backend: SQLiteBackend) -> None:
        self._backend = backend
        self._ensure_table()

    def _ensure_table(self) -> None:
        self._backend.execute(
            f"""
            CREATE TABLE IF NOT EXISTS {_USAGE_TABLE} (
                usage_id TEXT PRIMARY KEY,
                tenant_id TEXT NOT NULL,
                namespace TEXT NOT NULL,
                provider TEXT NOT NULL,
                model TEXT NOT NULL,
                operation TEXT NOT NULL,
                input_tokens INTEGER NOT NULL,
                output_tokens INTEGER NOT NULL,
                cached_input_tokens INTEGER NOT NULL DEFAULT 0,
                cost_usd REAL NOT NULL DEFAULT 0.0,
                latency_ms REAL NOT NULL,
                cache_hit INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL,
                trace_id TEXT,
                created_at TEXT NOT NULL
            )
            """
        )
        self._backend.execute(
            f"""
            CREATE INDEX IF NOT EXISTS idx_norma_usage_ns_model
            ON {_USAGE_TABLE}(namespace, provider, model)
            """
        )

    def record(self, usage: UsageRecord) -> None:
        """Insert a single usage event."""
        with self._backend.transaction() as conn:
            conn.execute(
                f"""
                INSERT INTO {_USAGE_TABLE}(
                    usage_id, tenant_id, namespace, provider, model, operation,
                    input_tokens, output_tokens, cached_input_tokens, cost_usd,
                    latency_ms, cache_hit, status, trace_id, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    usage.usage_id,
                    usage.tenant_id,
                    usage.namespace,
                    usage.provider,
                    usage.model,
                    usage.operation,
                    usage.input_tokens,
                    usage.output_tokens,
                    usage.cached_input_tokens,
                    usage.cost_usd,
                    usage.latency_ms,
                    1 if usage.cache_hit else 0,
                    usage.status,
                    usage.trace_id,
                    usage.created_at,
                ),
            )

    def list_recent(
        self,
        *,
        namespace: str | None = None,
        limit: int = 50,
    ) -> list[UsageRecord]:
        """Return recent usage entries ordered newest first."""
        if namespace is None:
            rows = self._backend.query(
                f"SELECT * FROM {_USAGE_TABLE} ORDER BY created_at DESC, usage_id DESC LIMIT ?",
                (limit,),
            )
        else:
            rows = self._backend.query(
                f"""
                SELECT * FROM {_USAGE_TABLE}
                WHERE namespace = ?
                ORDER BY created_at DESC, usage_id DESC
                LIMIT ?
                """,
                (namespace, limit),
            )
        return [
            UsageRecord(
                usage_id=str(row["usage_id"]),
                tenant_id=str(row["tenant_id"]),
                namespace=str(row["namespace"]),
                provider=str(row["provider"]),
                model=str(row["model"]),
                operation=row["operation"],  # type: ignore[arg-type]
                input_tokens=int(row["input_tokens"]),
                output_tokens=int(row["output_tokens"]),
                cached_input_tokens=int(row["cached_input_tokens"]),
                cost_usd=float(row["cost_usd"]),
                latency_ms=float(row["latency_ms"]),
                cache_hit=bool(row["cache_hit"]),
                status=row["status"],  # type: ignore[arg-type]
                trace_id=str(row["trace_id"]) if row["trace_id"] is not None else None,
                created_at=str(row["created_at"]),
            )
            for row in rows
        ]

    def summary(self, *, namespace: str | None = None) -> dict[str, Any]:
        """Aggregate call counts, tokens, cache hits, and cost."""
        if namespace is None:
            rows = self._backend.query(
                f"""
                SELECT
                    COUNT(*) AS calls,
                    COALESCE(SUM(input_tokens), 0) AS input_tokens,
                    COALESCE(SUM(output_tokens), 0) AS output_tokens,
                    COALESCE(SUM(cache_hit), 0) AS cache_hits,
                    COALESCE(SUM(cost_usd), 0.0) AS total_cost_usd
                FROM {_USAGE_TABLE}
                """
            )
        else:
            rows = self._backend.query(
                f"""
                SELECT
                    COUNT(*) AS calls,
                    COALESCE(SUM(input_tokens), 0) AS input_tokens,
                    COALESCE(SUM(output_tokens), 0) AS output_tokens,
                    COALESCE(SUM(cache_hit), 0) AS cache_hits,
                    COALESCE(SUM(cost_usd), 0.0) AS total_cost_usd
                FROM {_USAGE_TABLE}
                WHERE namespace = ?
                """,
                (namespace,),
            )
        row = rows[0] if rows else {}
        return {
            "calls": int(row.get("calls", 0)),
            "input_tokens": int(row.get("input_tokens", 0)),
            "output_tokens": int(row.get("output_tokens", 0)),
            "cache_hits": int(row.get("cache_hits", 0)),
            "total_cost_usd": float(row.get("total_cost_usd", 0.0)),
        }
