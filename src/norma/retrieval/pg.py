"""PostgreSQL Full-Text (tsvector) and pgvector Generation-aware retrieval backends."""

from __future__ import annotations

import hashlib
import json
import math
import time
import uuid
from collections.abc import Sequence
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
    normalize_unit_vector,
    utc_now_iso,
)
from norma.storage.postgres import PostgresBackend, _validate_schema_name


def _indexed_content_hash(doc: FullTextDocument) -> str:
    payload = f"{doc.title}\0{doc.collection}\0{doc.body}".encode()
    return hashlib.sha256(payload).hexdigest()


def format_pgvector_literal(values: Sequence[float]) -> str:
    """Format a float sequence as a ``pgvector`` text literal ``'[v1,v2,...]'``."""
    return "[" + ",".join(f"{float(v):.8g}" for v in values) + "]"


class PostgresFullTextBackend:
    """PostgreSQL ``tsvector`` implementation of :class:`FullTextBackend`."""

    def __init__(
        self,
        backend: PostgresBackend,
        *,
        schema: str | None = None,
        ts_config: str = "simple",
    ) -> None:
        self._backend = backend
        self._schema = _validate_schema_name(schema or backend.config.schema)
        self._ts_config = _validate_schema_name(ts_config)
        self._table = f"{self._schema}.__norma_fts_docs"
        self.fts_mutation_count = 0
        self._ensure_tables()

    def _ensure_tables(self) -> None:
        self._backend.execute(f"CREATE SCHEMA IF NOT EXISTS {self._schema}")
        self._backend.execute(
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
            """
        )
        self._backend.execute(
            f"""
            CREATE INDEX IF NOT EXISTS idx_norma_pg_fts_tsv
            ON {self._table} USING GIN (tsv)
            """
        )

    def capabilities(self) -> StorageCapabilities:
        return StorageCapabilities(
            backend_name="postgres-fts",
            dialect=Dialect.POSTGRES,
            supports_transactions=True,
            supports_bulk_read_lane=True,
            supports_fts=True,
            supports_cjk_tokenizer=False,
            supports_concurrent_writers=True,
        )

    def upsert_document(self, doc: FullTextDocument) -> bool:
        """Upsert a document; skip ``tsvector`` rewrite when indexed content is unchanged."""
        new_hash = _indexed_content_hash(doc)
        new_meta = json.dumps(doc.metadata, sort_keys=True, ensure_ascii=False)
        existing = self._backend.query(
            f"""
            SELECT content_hash, metadata_json
            FROM {self._table}
            WHERE namespace = %s AND doc_id = %s
            """,
            (doc.namespace, doc.doc_id),
        )
        if existing:
            row = existing[0]
            if str(row["content_hash"]) == new_hash:
                old_meta = (
                    json.dumps(row["metadata_json"], sort_keys=True, ensure_ascii=False)
                    if isinstance(row["metadata_json"], dict)
                    else str(row["metadata_json"])
                )
                if old_meta != new_meta:
                    self._backend.execute(
                        f"""
                        UPDATE {self._table}
                        SET metadata_json = %s::jsonb
                        WHERE namespace = %s AND doc_id = %s
                        """,
                        (new_meta, doc.namespace, doc.doc_id),
                    )
                return False

        self._backend.execute(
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
        self.fts_mutation_count += 1
        return True

    def delete_document(self, doc_id: str, *, namespace: str = "default") -> bool:
        deleted = self._backend.execute(
            f"DELETE FROM {self._table} WHERE namespace = %s AND doc_id = %s",
            (namespace, doc_id),
        )
        if deleted > 0:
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
    ) -> list[FullTextHit]:
        cleaned = query.strip()
        if not cleaned or limit <= 0:
            return []
        params: list[Any] = [cleaned, namespace]
        col_clause = ""
        if collection is not None:
            col_clause = "AND collection = %s"
            params.append(collection)
        params.append(limit)
        rows = self._backend.query(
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
            ORDER BY rank_score DESC, doc_id ASC
            LIMIT %s
            """,
            params,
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

    def document_count(self, *, namespace: str = "default") -> int:
        rows = self._backend.query(
            f"SELECT COUNT(*) AS n FROM {self._table} WHERE namespace = %s",
            (namespace,),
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
    ) -> None:
        self._backend = backend
        self._schema = _validate_schema_name(schema or backend.config.schema)
        self._enable_pgvector = backend.config.enable_pgvector
        self._require_pgvector = require_pgvector
        self._source_machine_id = source_machine_id
        self._gen_table = f"{self._schema}.__norma_vector_generations"
        self._vec_table = f"{self._schema}.__norma_vectors"
        self._ensure_tables()

    def _ensure_tables(self) -> None:
        self._backend.execute(f"CREATE SCHEMA IF NOT EXISTS {self._schema}")
        if self._enable_pgvector:
            try:
                self._backend.execute("CREATE EXTENSION IF NOT EXISTS vector")
            except Exception:
                if self._require_pgvector:
                    raise
                self._enable_pgvector = False
        self._backend.execute(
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
                created_at TEXT NOT NULL,
                activated_at TEXT,
                source_machine_id TEXT NOT NULL DEFAULT 'local'
            )
            """
        )
        vec_col = "vector" if self._enable_pgvector else "DOUBLE PRECISION[]"
        self._backend.execute(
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
            """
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
    def _row_to_generation(row: dict[str, Any]) -> VectorGeneration:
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
            created_at=str(row["created_at"]),
            activated_at=str(row["activated_at"]) if row["activated_at"] is not None else None,
            source_machine_id=str(row["source_machine_id"]),
        )

    def _get_generation(self, generation_id: str) -> VectorGeneration | None:
        rows = self._backend.query(
            f"SELECT * FROM {self._gen_table} WHERE generation_id = %s",
            (generation_id,),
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
    ) -> VectorGeneration:
        if not model_id.strip():
            raise VectorValidationError("model_id must be non-empty")
        if dimension < 1 or dimension > 16384:
            raise VectorDimensionError(f"invalid dimension: {dimension}")
        gid = generation_id or f"gen-{uuid.uuid4().hex[:12]}"
        created_at = utc_now_iso()
        self._backend.execute(
            f"""
            INSERT INTO {self._gen_table}(
                generation_id, tenant_id, namespace, model_id, dimension,
                metric, chunker_version, status, vector_count, created_at,
                activated_at, source_machine_id
            ) VALUES (%s, 'default', %s, %s, %s, %s, %s, 'building', 0, %s, NULL, %s)
            """,
            (
                gid,
                namespace,
                model_id,
                dimension,
                metric,
                chunker_version,
                created_at,
                self._source_machine_id,
            ),
        )
        gen = self._get_generation(gid)
        assert gen is not None
        return gen

    def active_generation(self, *, namespace: str = "default") -> VectorGeneration | None:
        rows = self._backend.query(
            f"SELECT * FROM {self._gen_table} WHERE namespace = %s AND status = 'active' LIMIT 1",
            (namespace,),
        )
        return self._row_to_generation(rows[0]) if rows else None

    def activate_generation(self, generation_id: str) -> VectorGeneration:
        target = self._get_generation(generation_id)
        if target is None:
            raise KeyError(f"unknown generation '{generation_id}'")
        now = utc_now_iso()
        with self._backend.transaction() as conn:
            conn.execute(
                f"""
                UPDATE {self._gen_table}
                SET status = 'retired'
                WHERE namespace = %s AND status = 'active' AND generation_id != %s
                """,
                (target.namespace, generation_id),
            )
            conn.execute(
                f"""
                UPDATE {self._gen_table}
                SET status = 'active', activated_at = %s
                WHERE generation_id = %s
                """,
                (now, generation_id),
            )
        updated = self._get_generation(generation_id)
        assert updated is not None
        return updated

    def retire_generation(self, generation_id: str) -> VectorGeneration:
        target = self._get_generation(generation_id)
        if target is None:
            raise KeyError(f"unknown generation '{generation_id}'")
        self._backend.execute(
            f"UPDATE {self._gen_table} SET status = 'retired' WHERE generation_id = %s",
            (generation_id,),
        )
        updated = self._get_generation(generation_id)
        assert updated is not None
        return updated

    def list_generations(self, *, namespace: str | None = None) -> list[VectorGeneration]:
        if namespace is None:
            rows = self._backend.query(
                f"SELECT * FROM {self._gen_table} ORDER BY created_at, generation_id"
            )
        else:
            rows = self._backend.query(
                f"""
                SELECT * FROM {self._gen_table}
                WHERE namespace = %s
                ORDER BY created_at, generation_id
                """,
                (namespace,),
            )
        return [self._row_to_generation(row) for row in rows]

    def upsert_vectors(
        self,
        generation_id: str,
        records: Sequence[VectorRecord],
    ) -> int:
        gen = self._get_generation(generation_id)
        if gen is None:
            raise KeyError(f"unknown generation '{generation_id}'")
        if not records:
            return 0
        with self._backend.transaction() as conn:
            for rec in records:
                if len(rec.values) != gen.dimension:
                    raise VectorDimensionError(
                        f"expected dimension {gen.dimension}, got {len(rec.values)}"
                    )
                vals = (
                    normalize_unit_vector(rec.values)
                    if gen.metric == "cosine"
                    else tuple(float(v) for v in rec.values)
                )
                emb_param: Any = (
                    format_pgvector_literal(vals) if self._enable_pgvector else list(vals)
                )
                emb_expr = "%s::vector" if self._enable_pgvector else "%s"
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
                        rec.namespace,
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
                WHERE generation_id = %s
                """,
                (generation_id, generation_id),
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
    ) -> list[VectorHit]:
        if limit <= 0:
            return []
        gen = (
            self._get_generation(generation_id)
            if generation_id is not None
            else self.active_generation(namespace=namespace)
        )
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
        if deadline is not None and time.monotonic() > deadline:
            raise QueryBudgetExceededError("pgvector search exceeded deadline before query")
        if filter_ids is not None and not filter_ids:
            return []

        if self._enable_pgvector:
            qlit = format_pgvector_literal(qvec)
            if gen.metric == "cosine":
                score_expr = "1.0 - (embedding <=> %s::vector)"
            elif gen.metric == "dot":
                score_expr = "-(embedding <#> %s::vector)"
            else:
                score_expr = "-(embedding <-> %s::vector)"
            params: list[Any] = [qlit, gen.generation_id]
            filter_clause = ""
            if filter_ids is not None:
                filter_clause = "AND record_id = ANY(%s)"
                params.append(sorted(filter_ids))
            params.extend([min_score, limit])
            rows = self._backend.query(
                f"""
                SELECT record_id, namespace, parent_id, version, metadata_json, score
                FROM (
                    SELECT
                        record_id, namespace, parent_id, version, metadata_json,
                        {score_expr} AS score
                    FROM {self._vec_table}
                    WHERE generation_id = %s {filter_clause}
                ) AS scored
                WHERE score >= %s
                ORDER BY score DESC, record_id ASC
                LIMIT %s
                """,
                params,
            )
            return [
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
            ]

        # Pure-SQL array fallback when pgvector extension is disabled.
        params_fb: list[Any] = [gen.generation_id]
        filter_clause_fb = ""
        if filter_ids is not None:
            filter_clause_fb = "AND record_id = ANY(%s)"
            params_fb.append(sorted(filter_ids))
        rows = self._backend.query(
            f"""
            SELECT record_id, namespace, parent_id, version, metadata_json, embedding
            FROM {self._vec_table}
            WHERE generation_id = %s {filter_clause_fb}
            """,
            params_fb,
        )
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
        """
        if not self._enable_pgvector:
            raise NormaError("cannot create HNSW index: pgvector extension is not enabled")
        if m < 2 or ef_construction < 4:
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
        self._backend.execute(
            f"""
            CREATE INDEX {conc}IF NOT EXISTS {idx}
            ON {self._vec_table}
            USING hnsw (embedding {ops_map[metric]})
            WITH (m = {int(m)}, ef_construction = {int(ef_construction)})
            """
        )
        return idx

    def close(self) -> None:
        return None
