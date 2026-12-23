"""PostgreSQL Full-Text (tsvector) and pgvector Generation-aware retrieval backends."""

from __future__ import annotations

import json
import math
import threading
import time
import uuid
from collections.abc import Mapping, Sequence
from typing import Any

from norma.core.capabilities import Dialect, StorageCapabilities
from norma.core.errors import (
    NormaError,
    QueryBudgetExceededError,
    VectorDimensionError,
    VectorModelMismatchError,
    VectorValidationError,
)
from norma.core.types import (
    FullTextDocument,
    FullTextHit,
    VectorGeneration,
    VectorHit,
    VectorMetric,
    VectorRecord,
    utc_now_iso,
)
from norma.retrieval.fts import _indexed_content_hash
from norma.retrieval.vector import (
    _resolve_record_namespace,
    _validate_metric,
    _validate_min_score,
    _validate_vector_values,
)
from norma.storage.postgres import (
    PostgresBackend,
    _pg_execute,
    _pg_execute_ddl,
    _pg_query,
    _pg_transaction,
    _validate_schema_name,
    format_pg_timestamp,
)


def _validate_tenant_id(tenant_id: str) -> str:
    if not isinstance(tenant_id, str) or not tenant_id.strip():
        raise NormaError("tenant_id must be a non-empty string")
    return tenant_id


def _conn_fetchone(
    conn: Any,
    sql: str,
    params: Sequence[Any] = (),
) -> dict[str, Any] | None:
    """Fetch a single row inside a PG transaction across psycopg and recording fakes."""
    if hasattr(conn, "cursor") or not hasattr(conn, "query"):
        cur = conn.execute(sql, params)
        row = cur.fetchone() if hasattr(cur, "fetchone") else None
        return dict(row) if row is not None else None
    rows = conn.query(sql, params)
    return dict(rows[0]) if rows else None


def _conn_rowcount(res: Any) -> int:
    return int(res.rowcount) if hasattr(res, "rowcount") else int(res)


def format_pgvector_literal(values: Sequence[float]) -> str:
    """Format a finite float sequence as a ``pgvector`` text literal ``'[v1,v2,...]'``."""
    parts: list[str] = []
    for item in values:
        if isinstance(item, bool) or not isinstance(item, (int, float)):
            raise VectorValidationError("vector elements must be finite real numbers")
        val = float(item)
        if not math.isfinite(val):
            raise VectorValidationError("vector elements must be finite")
        parts.append(f"{val:.8g}")
    return "[" + ",".join(parts) + "]"


class PostgresFullTextBackend:
    """PostgreSQL ``tsvector`` implementation of :class:`FullTextBackend`."""

    def __init__(
        self,
        backend: PostgresBackend,
        *,
        schema: str | None = None,
        ts_config: str = "simple",
        tenant_id: str = "default",
        ensure_tables: bool = True,
    ) -> None:
        self._backend = backend
        self._schema = _validate_schema_name(schema or backend.config.schema)
        self._ts_config = _validate_schema_name(ts_config)
        self._tenant_id = _validate_tenant_id(tenant_id)
        self._table = f"{self._schema}.__norma_fts_docs"
        self._count_lock = threading.Lock()
        self.fts_mutation_count = 0
        if ensure_tables:
            self._ensure_tables()

    def _resolve_tenant(self, tenant_id: str | None) -> str:
        return _validate_tenant_id(self._tenant_id if tenant_id is None else tenant_id)

    def _ensure_tables(self) -> None:
        _pg_execute_ddl(self._backend, f"CREATE SCHEMA IF NOT EXISTS {self._schema}")
        _pg_execute_ddl(
            self._backend,
            f"""
            CREATE TABLE IF NOT EXISTS {self._table} (
                namespace TEXT NOT NULL,
                doc_id TEXT NOT NULL,
                title TEXT NOT NULL,
                collection TEXT NOT NULL,
                body TEXT NOT NULL,
                content_hash TEXT NOT NULL,
                metadata_json JSONB NOT NULL DEFAULT '{{}}'::jsonb,
                tsv TSVECTOR NOT NULL,
                PRIMARY KEY (namespace, doc_id)
            )
            """,
        )
        _pg_execute_ddl(
            self._backend,
            f"""
            CREATE INDEX IF NOT EXISTS idx_norma_pg_fts_tsv
            ON {self._table} USING GIN (tsv)
            """,
        )

    def capabilities(self) -> StorageCapabilities:
        return StorageCapabilities(
            backend_name="postgres-fts",
            dialect=Dialect.POSTGRES,
            supports_transactions=True,
            supports_bulk_read_lane=True,
            supports_fts=True,
            supports_cjk_tokenizer=False,
            supports_rls=self._backend.config.enable_rls,
            supports_concurrent_writers=True,
        )

    def upsert_document(
        self,
        doc: FullTextDocument,
        *,
        tenant_id: str | None = None,
    ) -> bool:
        """Upsert a document; skip ``tsvector`` rewrite when indexed content is unchanged."""
        tid = self._resolve_tenant(tenant_id)
        new_hash = _indexed_content_hash(doc)
        new_meta = json.dumps(doc.metadata, sort_keys=True, ensure_ascii=False)
        with _pg_transaction(self._backend, tenant_id=tid) as conn:
            row = _conn_fetchone(
                conn,
                f"""
                SELECT content_hash, metadata_json
                FROM {self._table}
                WHERE namespace = %s AND doc_id = %s
                FOR UPDATE
                """,
                (doc.namespace, doc.doc_id),
            )
            if row is not None and str(row["content_hash"]) == new_hash:
                old_meta = (
                    json.dumps(row["metadata_json"], sort_keys=True, ensure_ascii=False)
                    if isinstance(row["metadata_json"], dict)
                    else str(row["metadata_json"])
                )
                if old_meta == new_meta:
                    return False
                upd = conn.execute(
                    f"""
                    UPDATE {self._table}
                    SET metadata_json = %s::jsonb
                    WHERE namespace = %s AND doc_id = %s AND content_hash = %s
                    """,
                    (new_meta, doc.namespace, doc.doc_id, new_hash),
                )
                if _conn_rowcount(upd) > 0:
                    return False

            conn.execute(
                f"""
                INSERT INTO {self._table}(
                    namespace, doc_id, title, collection, body, content_hash, metadata_json, tsv
                ) VALUES (
                    %s, %s, %s, %s, %s, %s, %s::jsonb,
                    setweight(to_tsvector('{self._ts_config}', %s), 'A') ||
                    setweight(to_tsvector('{self._ts_config}', %s), 'B')
                )
                ON CONFLICT(namespace, doc_id) DO UPDATE SET
                    title = EXCLUDED.title,
                    collection = EXCLUDED.collection,
                    body = EXCLUDED.body,
                    content_hash = EXCLUDED.content_hash,
                    metadata_json = EXCLUDED.metadata_json,
                    tsv = EXCLUDED.tsv
                """,
                (
                    doc.namespace,
                    doc.doc_id,
                    doc.title,
                    doc.collection,
                    doc.body,
                    new_hash,
                    new_meta,
                    doc.title,
                    doc.body,
                ),
            )
        with self._count_lock:
            self.fts_mutation_count += 1
        return True

    def delete_document(
        self,
        doc_id: str,
        *,
        namespace: str = "default",
        tenant_id: str | None = None,
    ) -> bool:
        tid = self._resolve_tenant(tenant_id)
        deleted = _pg_execute(
            self._backend,
            f"DELETE FROM {self._table} WHERE namespace = %s AND doc_id = %s",
            (namespace, doc_id),
            tenant_id=tid,
        )
        if deleted > 0:
            with self._count_lock:
                self.fts_mutation_count += 1
            return True
        return False

    def search(
        self,
        query: str,
        *,
        namespace: str = "default",
        collection: str | None = None,
        limit: int = 10,
        filter_ids: set[str] | None = None,
        tenant_id: str | None = None,
    ) -> list[FullTextHit]:
        tid = self._resolve_tenant(tenant_id)
        cleaned = query.strip()
        if not cleaned or limit <= 0:
            return []
        if filter_ids is not None and not filter_ids:
            return []
        params: list[Any] = [cleaned, namespace]
        col_clause = ""
        if collection is not None:
            col_clause = "AND collection = %s"
            params.append(collection)
        filter_clause = ""
        if filter_ids is not None:
            filter_clause = "AND doc_id = ANY(%s)"
            params.append(sorted(filter_ids))
        params.append(limit)
        rows = _pg_query(
            self._backend,
            f"""
            WITH q AS (SELECT websearch_to_tsquery('{self._ts_config}', %s) AS tsq)
            SELECT
                doc_id,
                namespace,
                ts_rank_cd(tsv, q.tsq) AS rank_score,
                body,
                metadata_json
            FROM {self._table}, q
            WHERE tsv @@ q.tsq
              AND namespace = %s
              {col_clause}
              {filter_clause}
            ORDER BY rank_score DESC, doc_id ASC
            LIMIT %s
            """,
            params,
            tenant_id=tid,
        )
        return [
            FullTextHit(
                doc_id=str(row["doc_id"]),
                score=float(row["rank_score"]),
                snippet=str(row["body"])[:160],
                namespace=str(row["namespace"]),
                metadata=(
                    dict(row["metadata_json"])
                    if isinstance(row["metadata_json"], dict)
                    else json.loads(str(row["metadata_json"]))
                ),
            )
            for row in rows
        ]

    def document_count(
        self,
        *,
        namespace: str = "default",
        tenant_id: str | None = None,
    ) -> int:
        tid = self._resolve_tenant(tenant_id)
        rows = _pg_query(
            self._backend,
            f"SELECT COUNT(*) AS n FROM {self._table} WHERE namespace = %s",
            (namespace,),
            tenant_id=tid,
        )
        return int(rows[0]["n"]) if rows else 0

    def close(self) -> None:
        return None


class PgVectorBackend:
    """PostgreSQL + ``pgvector`` implementation of :class:`VectorBackend`."""

    def __init__(
        self,
        backend: PostgresBackend,
        *,
        schema: str | None = None,
        source_machine_id: str = "local",
        require_pgvector: bool = False,
        tenant_id: str = "default",
        ensure_tables: bool = True,
    ) -> None:
        self._backend = backend
        self._schema = _validate_schema_name(schema or backend.config.schema)
        self._enable_pgvector = backend.config.enable_pgvector
        self._require_pgvector = require_pgvector
        self._source_machine_id = source_machine_id
        self._tenant_id = _validate_tenant_id(tenant_id)
        self._gen_table = f"{self._schema}.__norma_vector_generations"
        self._vec_table = f"{self._schema}.__norma_vectors"
        if ensure_tables:
            self._ensure_tables()

    def _resolve_tenant(self, tenant_id: str | None) -> str:
        return _validate_tenant_id(self._tenant_id if tenant_id is None else tenant_id)

    def _ensure_tables(self) -> None:
        _pg_execute_ddl(self._backend, f"CREATE SCHEMA IF NOT EXISTS {self._schema}")
        if self._enable_pgvector:
            try:
                _pg_execute_ddl(self._backend, "CREATE EXTENSION IF NOT EXISTS vector")
            except Exception:
                if self._require_pgvector:
                    raise
                self._enable_pgvector = False
        _pg_execute_ddl(
            self._backend,
            f"""
            CREATE TABLE IF NOT EXISTS {self._gen_table} (
                generation_id TEXT PRIMARY KEY,
                tenant_id TEXT NOT NULL DEFAULT 'default',
                namespace TEXT NOT NULL DEFAULT 'default',
                model_id TEXT NOT NULL,
                dimension INTEGER NOT NULL,
                metric TEXT NOT NULL,
                chunker_version TEXT NOT NULL DEFAULT 'v1',
                status TEXT NOT NULL,
                vector_count BIGINT NOT NULL DEFAULT 0,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                activated_at TIMESTAMPTZ,
                source_machine_id TEXT NOT NULL DEFAULT 'local'
            )
            """,
        )
        _pg_execute_ddl(
            self._backend,
            f"""
            CREATE UNIQUE INDEX IF NOT EXISTS idx_norma_vgen_one_active
            ON {self._gen_table} (tenant_id, namespace)
            WHERE status = 'active'
            """,
        )
        vec_col = "vector" if self._enable_pgvector else "DOUBLE PRECISION[]"
        _pg_execute_ddl(
            self._backend,
            f"""
            CREATE TABLE IF NOT EXISTS {self._vec_table} (
                generation_id TEXT NOT NULL
                    REFERENCES {self._gen_table}(generation_id)
                    ON DELETE CASCADE,
                record_id TEXT NOT NULL,
                namespace TEXT NOT NULL DEFAULT 'default',
                parent_id TEXT,
                version TEXT NOT NULL DEFAULT '',
                metadata_json JSONB NOT NULL DEFAULT '{{}}'::jsonb,
                embedding {vec_col} NOT NULL,
                PRIMARY KEY (generation_id, record_id)
            )
            """,
        )
        _pg_execute_ddl(
            self._backend,
            f"""
            CREATE INDEX IF NOT EXISTS idx_norma_vec_gen_parent
            ON {self._vec_table} (generation_id, parent_id)
            """,
        )

    def capabilities(self) -> StorageCapabilities:
        return StorageCapabilities(
            backend_name="pgvector",
            dialect=Dialect.POSTGRES,
            supports_transactions=True,
            supports_bulk_read_lane=True,
            supports_vector_search=True,
            supports_ann_index=self._enable_pgvector,
            supports_rls=self._backend.config.enable_rls,
            supports_concurrent_writers=True,
        )

    @staticmethod
    def _row_to_generation(row: Mapping[str, Any]) -> VectorGeneration:
        return VectorGeneration(
            generation_id=str(row["generation_id"]),
            tenant_id=str(row["tenant_id"]),
            namespace=str(row["namespace"]),
            model_id=str(row["model_id"]),
            dimension=int(row["dimension"]),
            metric=row["metric"],
            chunker_version=str(row["chunker_version"]),
            status=row["status"],
            vector_count=int(row["vector_count"]),
            created_at=format_pg_timestamp(row["created_at"]),
            activated_at=(
                format_pg_timestamp(row["activated_at"])
                if row["activated_at"] is not None
                else None
            ),
            source_machine_id=str(row["source_machine_id"]),
        )

    def _get_generation(
        self,
        generation_id: str,
        *,
        tenant_id: str,
    ) -> VectorGeneration | None:
        rows = _pg_query(
            self._backend,
            f"SELECT * FROM {self._gen_table} WHERE generation_id = %s AND tenant_id = %s",
            (generation_id, tenant_id),
            tenant_id=tenant_id,
        )
        return self._row_to_generation(rows[0]) if rows else None

    def create_generation(
        self,
        *,
        model_id: str,
        dimension: int,
        namespace: str = "default",
        metric: VectorMetric = "cosine",
        chunker_version: str = "v1",
        generation_id: str | None = None,
        tenant_id: str | None = None,
    ) -> VectorGeneration:
        if not model_id.strip():
            raise VectorValidationError("model_id must be non-empty")
        if (
            isinstance(dimension, bool)
            or not isinstance(dimension, int)
            or dimension < 1
            or dimension > 16384
        ):
            raise VectorDimensionError(f"invalid dimension: {dimension}")
        validated_metric = _validate_metric(metric)
        tid = self._resolve_tenant(tenant_id)
        gid = generation_id or f"gen-{uuid.uuid4().hex[:12]}"
        created_at = utc_now_iso()
        with _pg_transaction(self._backend, tenant_id=tid) as conn:
            conn.execute(
                f"""
                INSERT INTO {self._gen_table}(
                    generation_id, tenant_id, namespace, model_id, dimension,
                    metric, chunker_version, status, vector_count, created_at,
                    activated_at, source_machine_id
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, 'building', 0, %s, NULL, %s)
                """,
                (
                    gid,
                    tid,
                    namespace,
                    model_id,
                    dimension,
                    validated_metric,
                    chunker_version,
                    created_at,
                    self._source_machine_id,
                ),
            )
            row = _conn_fetchone(
                conn,
                f"SELECT * FROM {self._gen_table} WHERE generation_id = %s AND tenant_id = %s",
                (gid, tid),
            )
            if row is not None:
                return self._row_to_generation(row)
        return VectorGeneration(
            generation_id=gid,
            tenant_id=tid,
            namespace=namespace,
            model_id=model_id,
            dimension=dimension,
            metric=validated_metric,
            chunker_version=chunker_version,
            status="building",
            vector_count=0,
            created_at=created_at,
            activated_at=None,
            source_machine_id=self._source_machine_id,
        )

    def active_generation(
        self,
        *,
        namespace: str = "default",
        tenant_id: str | None = None,
    ) -> VectorGeneration | None:
        tid = self._resolve_tenant(tenant_id)
        rows = _pg_query(
            self._backend,
            f"""
            SELECT * FROM {self._gen_table}
            WHERE tenant_id = %s AND namespace = %s AND status = 'active'
            ORDER BY activated_at DESC NULLS LAST, generation_id DESC
            LIMIT 1
            """,
            (tid, namespace),
            tenant_id=tid,
        )
        return self._row_to_generation(rows[0]) if rows else None

    def activate_generation(
        self,
        generation_id: str,
        *,
        tenant_id: str | None = None,
    ) -> VectorGeneration:
        tid = self._resolve_tenant(tenant_id)
        now = utc_now_iso()
        with _pg_transaction(self._backend, tenant_id=tid) as conn:
            # Resolve namespace first without holding row locks so all concurrent callers
            # acquire the namespace advisory lock in a single global order before locking rows.
            probe = _conn_fetchone(
                conn,
                f"""
                SELECT tenant_id, namespace
                FROM {self._gen_table}
                WHERE generation_id = %s AND tenant_id = %s
                """,
                (generation_id, tid),
            )
            if probe is None:
                raise KeyError(f"unknown generation '{generation_id}'")
            lock_tenant = str(probe["tenant_id"])
            lock_ns = str(probe["namespace"])
            lock_key = f"{self._schema}:__norma_vector_generations:{lock_tenant}:{lock_ns}"
            conn.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                (lock_key,),
            )
            target_row = _conn_fetchone(
                conn,
                f"""
                SELECT * FROM {self._gen_table}
                WHERE generation_id = %s AND tenant_id = %s
                FOR UPDATE
                """,
                (generation_id, tid),
            )
            if target_row is None:
                raise KeyError(f"unknown generation '{generation_id}'")
            target_tenant = str(target_row["tenant_id"])
            target_ns = str(target_row["namespace"])
            conn.execute(
                f"""
                UPDATE {self._gen_table}
                SET status = 'retired'
                WHERE tenant_id = %s AND namespace = %s AND status = 'active'
                  AND generation_id != %s
                """,
                (target_tenant, target_ns, generation_id),
            )
            act_res = conn.execute(
                f"""
                UPDATE {self._gen_table}
                SET status = 'active', activated_at = %s
                WHERE generation_id = %s AND tenant_id = %s
                """,
                (now, generation_id, tid),
            )
            if _conn_rowcount(act_res) != 1:
                raise KeyError(f"unknown generation '{generation_id}'")
            updated_row = _conn_fetchone(
                conn,
                f"SELECT * FROM {self._gen_table} WHERE generation_id = %s AND tenant_id = %s",
                (generation_id, tid),
            )
            if updated_row is None:
                raise KeyError(f"unknown generation '{generation_id}'")
            return self._row_to_generation(updated_row)

    def retire_generation(
        self,
        generation_id: str,
        *,
        tenant_id: str | None = None,
    ) -> VectorGeneration:
        tid = self._resolve_tenant(tenant_id)
        with _pg_transaction(self._backend, tenant_id=tid) as conn:
            target_row = _conn_fetchone(
                conn,
                f"""
                SELECT * FROM {self._gen_table}
                WHERE generation_id = %s AND tenant_id = %s
                FOR UPDATE
                """,
                (generation_id, tid),
            )
            if target_row is None:
                raise KeyError(f"unknown generation '{generation_id}'")
            ret_res = conn.execute(
                f"""
                UPDATE {self._gen_table}
                SET status = 'retired'
                WHERE generation_id = %s AND tenant_id = %s
                """,
                (generation_id, tid),
            )
            if _conn_rowcount(ret_res) != 1:
                raise KeyError(f"unknown generation '{generation_id}'")
            updated_row = _conn_fetchone(
                conn,
                f"SELECT * FROM {self._gen_table} WHERE generation_id = %s AND tenant_id = %s",
                (generation_id, tid),
            )
            if updated_row is None:
                raise KeyError(f"unknown generation '{generation_id}'")
            return self._row_to_generation(updated_row)

    def list_generations(
        self,
        *,
        namespace: str | None = None,
        tenant_id: str | None = None,
    ) -> list[VectorGeneration]:
        tid = self._resolve_tenant(tenant_id)
        if namespace is None:
            rows = _pg_query(
                self._backend,
                f"""
                SELECT * FROM {self._gen_table}
                WHERE tenant_id = %s
                ORDER BY created_at, generation_id
                """,
                (tid,),
                tenant_id=tid,
            )
        else:
            rows = _pg_query(
                self._backend,
                f"""
                SELECT * FROM {self._gen_table}
                WHERE tenant_id = %s AND namespace = %s
                ORDER BY created_at, generation_id
                """,
                (tid, namespace),
                tenant_id=tid,
            )
        return [self._row_to_generation(row) for row in rows]

    def upsert_vectors(
        self,
        generation_id: str,
        records: Sequence[VectorRecord],
        *,
        tenant_id: str | None = None,
    ) -> int:
        tid = self._resolve_tenant(tenant_id)
        gen = self._get_generation(generation_id, tenant_id=tid)
        if gen is None:
            raise KeyError(f"unknown generation '{generation_id}'")
        if not records:
            return 0
        prepared: list[tuple[VectorRecord, str, Any]] = []
        for rec in records:
            vals = _validate_vector_values(
                rec.values,
                gen.dimension,
                metric=gen.metric,
                context="vector",
            )
            rec_ns = _resolve_record_namespace(rec.namespace, gen.namespace)
            emb_param: Any = format_pgvector_literal(vals) if self._enable_pgvector else list(vals)
            prepared.append((rec, rec_ns, emb_param))

        emb_expr = "%s::vector" if self._enable_pgvector else "%s"
        with _pg_transaction(self._backend, tenant_id=tid) as conn:
            check_row = _conn_fetchone(
                conn,
                f"""
                SELECT generation_id FROM {self._gen_table}
                WHERE generation_id = %s AND tenant_id = %s
                FOR SHARE
                """,
                (generation_id, tid),
            )
            if check_row is None:
                raise KeyError(f"unknown generation '{generation_id}'")
            for rec, rec_ns, emb_param in prepared:
                conn.execute(
                    f"""
                    INSERT INTO {self._vec_table}(
                        generation_id, record_id, namespace, parent_id,
                        version, metadata_json, embedding
                    ) VALUES (%s, %s, %s, %s, %s, %s::jsonb, {emb_expr})
                    ON CONFLICT(generation_id, record_id) DO UPDATE SET
                        namespace = EXCLUDED.namespace,
                        parent_id = EXCLUDED.parent_id,
                        version = EXCLUDED.version,
                        metadata_json = EXCLUDED.metadata_json,
                        embedding = EXCLUDED.embedding
                    """,
                    (
                        generation_id,
                        rec.record_id,
                        rec_ns,
                        rec.parent_id,
                        rec.version,
                        json.dumps(rec.metadata, sort_keys=True, ensure_ascii=False),
                        emb_param,
                    ),
                )
            conn.execute(
                f"""
                UPDATE {self._gen_table}
                SET vector_count = (
                    SELECT COUNT(*) FROM {self._vec_table} WHERE generation_id = %s
                )
                WHERE generation_id = %s AND tenant_id = %s
                """,
                (generation_id, generation_id, tid),
            )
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
        tenant_id: str | None = None,
    ) -> list[VectorHit]:
        min_score = _validate_min_score(min_score)
        if limit <= 0:
            return []
        tid = self._resolve_tenant(tenant_id)
        gen = (
            self._get_generation(generation_id, tenant_id=tid)
            if generation_id is not None
            else self.active_generation(namespace=namespace, tenant_id=tid)
        )
        if gen is None or gen.namespace != namespace:
            return []
        if gen.model_id != model_id:
            raise VectorModelMismatchError(
                f"generation '{gen.generation_id}' uses model '{gen.model_id}', "
                f"but query requested '{model_id}'"
            )
        qvec = _validate_vector_values(
            query_vector,
            gen.dimension,
            metric=gen.metric,
            context="query",
        )
        deadline = time.monotonic() + deadline_seconds if deadline_seconds is not None else None
        if deadline is not None and time.monotonic() > deadline:
            raise QueryBudgetExceededError("pgvector search exceeded deadline before query")
        if filter_ids is not None and not filter_ids:
            return []

        if self._enable_pgvector:
            qlit = format_pgvector_literal(qvec)
            if gen.metric == "cosine":
                dist_expr = "embedding <=> %s::vector"
                score_expr = "1.0 - (embedding <=> %s::vector)"
            elif gen.metric == "dot":
                dist_expr = "embedding <#> %s::vector"
                score_expr = "-(embedding <#> %s::vector)"
            else:
                dist_expr = "embedding <-> %s::vector"
                score_expr = "-(embedding <-> %s::vector)"
            params: list[Any] = [qlit, gen.generation_id, namespace]
            filter_clause = ""
            if filter_ids is not None:
                sorted_ids = sorted(filter_ids)
                filter_clause = "AND (record_id = ANY(%s) OR parent_id = ANY(%s))"
                params.extend([sorted_ids, sorted_ids])
            params.extend([qlit, limit])
            # Order directly on the raw pgvector distance operator ascending so PostgreSQL's
            # planner can use an HNSW KNN index scan; score thresholding and tie-breaking
            # remain exact because score is strictly decreasing in distance.
            rows = _pg_query(
                self._backend,
                f"""
                SELECT
                    record_id,
                    namespace,
                    parent_id,
                    version,
                    metadata_json,
                    {score_expr} AS score
                FROM {self._vec_table}
                WHERE generation_id = %s
                  AND namespace = %s
                  {filter_clause}
                ORDER BY {dist_expr} ASC
                LIMIT %s
                """,
                params,
                tenant_id=tid,
            )
            if deadline is not None and time.monotonic() > deadline:
                raise QueryBudgetExceededError("pgvector search exceeded deadline after query")
            pg_hits = [
                VectorHit(
                    record_id=str(row["record_id"]),
                    score=float(row["score"]),
                    namespace=str(row["namespace"]),
                    parent_id=str(row["parent_id"]) if row["parent_id"] is not None else None,
                    version=str(row["version"]),
                    metadata=(
                        dict(row["metadata_json"])
                        if isinstance(row["metadata_json"], dict)
                        else json.loads(str(row["metadata_json"]))
                    ),
                )
                for row in rows
                if float(row["score"]) >= min_score
            ]
            pg_hits.sort(key=lambda h: (-h.score, h.record_id))
            return pg_hits[:limit]

        # Pure-SQL array fallback when pgvector extension is disabled.
        params_fb: list[Any] = [gen.generation_id, namespace]
        filter_clause_fb = ""
        if filter_ids is not None:
            sorted_ids_fb = sorted(filter_ids)
            filter_clause_fb = "AND (record_id = ANY(%s) OR parent_id = ANY(%s))"
            params_fb.extend([sorted_ids_fb, sorted_ids_fb])
        rows = _pg_query(
            self._backend,
            f"""
            SELECT record_id, namespace, parent_id, version, metadata_json, embedding
            FROM {self._vec_table}
            WHERE generation_id = %s
              AND namespace = %s
              {filter_clause_fb}
            """,
            params_fb,
            tenant_id=tid,
        )
        if deadline is not None and time.monotonic() > deadline:
            raise QueryBudgetExceededError("vector search exceeded deadline after query")
        hits: list[VectorHit] = []
        for row in rows:
            if deadline is not None and time.monotonic() > deadline:
                raise QueryBudgetExceededError("vector search exceeded deadline during scan")
            stored = tuple(float(x) for x in row["embedding"])
            if gen.metric in ("cosine", "dot"):
                score = sum(a * b for a, b in zip(stored, qvec, strict=True))
            else:
                score = -math.sqrt(sum((a - b) ** 2 for a, b in zip(stored, qvec, strict=True)))
            if score >= min_score:
                hits.append(
                    VectorHit(
                        record_id=str(row["record_id"]),
                        score=score,
                        namespace=str(row["namespace"]),
                        parent_id=str(row["parent_id"]) if row["parent_id"] is not None else None,
                        version=str(row["version"]),
                        metadata=(
                            dict(row["metadata_json"])
                            if isinstance(row["metadata_json"], dict)
                            else json.loads(str(row["metadata_json"]))
                        ),
                    )
                )
        hits.sort(key=lambda h: (-h.score, h.record_id))
        return hits[:limit]

    def create_hnsw_index(
        self,
        index_name: str | None = None,
        *,
        metric: VectorMetric = "cosine",
        m: int = 16,
        ef_construction: int = 64,
        concurrently: bool = False,
    ) -> str:
        """Create an HNSW ANN index on the pgvector ``embedding`` column.

        Fails closed when ``pgvector`` is disabled or unavailable on the server.
        When ``concurrently=True``, executes outside a transaction block via
        ``execute_autocommit`` when supported by the backend.
        """
        if not self._enable_pgvector:
            raise NormaError("cannot create HNSW index: pgvector extension is not enabled")
        if isinstance(m, bool) or isinstance(ef_construction, bool) or m < 2 or ef_construction < 4:
            raise ValueError("HNSW requires m >= 2 and ef_construction >= 4")
        ops_map: dict[VectorMetric, str] = {
            "cosine": "vector_cosine_ops",
            "dot": "vector_ip_ops",
            "l2": "vector_l2_ops",
        }
        if metric not in ops_map:
            raise ValueError(f"unsupported HNSW metric: {metric!r}")
        idx = _validate_schema_name(index_name or f"idx_norma_vec_hnsw_{metric}")
        conc = "CONCURRENTLY " if concurrently else ""
        ddl = f"""
            CREATE INDEX {conc}IF NOT EXISTS {idx}
            ON {self._vec_table}
            USING hnsw (embedding {ops_map[metric]})
            WITH (m = {int(m)}, ef_construction = {int(ef_construction)})
            """
        if concurrently and hasattr(self._backend, "execute_autocommit"):
            self._backend.execute_autocommit(ddl)
        else:
            _pg_execute_ddl(self._backend, ddl)
        return idx

    def close(self) -> None:
        return None
