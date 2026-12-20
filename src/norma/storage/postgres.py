"""Optional PostgreSQL (+pgvector) backend adapter with lazy driver loading."""

from __future__ import annotations

import importlib
import json
import re
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

from norma.core.capabilities import Dialect, StorageCapabilities
from norma.core.errors import NormaError, UnsupportedCapabilityError
from norma.core.registry import default_registry
from norma.core.types import SyncWatermark

_SCHEMA_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _validate_schema_name(schema: str) -> str:
    if not _SCHEMA_IDENT_RE.match(schema):
        raise ValueError(f"invalid PostgreSQL schema name: {schema!r}")
    return schema


@dataclass(frozen=True, slots=True)
class PostgresConfig:
    """Connection, pool sizing, and role-separation config for :class:`PostgresBackend`."""

    dsn: str
    schema: str = "public"
    owner_role: str | None = None
    runtime_role: str | None = None
    min_pool_size: int = 2
    max_pool_size: int = 10
    statement_timeout_ms: int = 15000
    enable_pgvector: bool = True
    enable_rls: bool = False

    def __post_init__(self) -> None:
        _validate_schema_name(self.schema)
        if self.min_pool_size < 1 or self.max_pool_size < self.min_pool_size:
            raise ValueError("invalid PostgreSQL pool sizing")


def build_pg_schema_ddl(schema: str = "public", *, enable_pgvector: bool = True) -> list[str]:
    """Generate idempotent PostgreSQL DDL for Norma's core system tables."""
    safe_schema = _validate_schema_name(schema)
    stmts: list[str] = [f"CREATE SCHEMA IF NOT EXISTS {safe_schema}"]
    if enable_pgvector:
        stmts.append("CREATE EXTENSION IF NOT EXISTS vector")
    stmts.extend(
        [
            f"""
            CREATE TABLE IF NOT EXISTS {safe_schema}.__norma_migrations (
                version INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                checksum TEXT NOT NULL,
                applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
            """.strip(),
            f"""
            CREATE TABLE IF NOT EXISTS {safe_schema}.__norma_sync_state (
                tenant_id TEXT NOT NULL DEFAULT 'default',
                namespace TEXT NOT NULL DEFAULT 'default',
                stream_id TEXT NOT NULL,
                source_machine_id TEXT NOT NULL DEFAULT 'local',
                cursor TEXT NOT NULL,
                content_hash TEXT,
                rows_synced BIGINT NOT NULL DEFAULT 0,
                metadata_json JSONB NOT NULL DEFAULT '{{}}'::jsonb,
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                PRIMARY KEY (tenant_id, namespace, stream_id)
            )
            """.strip(),
            f"""
            CREATE TABLE IF NOT EXISTS {safe_schema}.__norma_vector_generations (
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
            """.strip(),
            (
                f"""
                CREATE TABLE IF NOT EXISTS {safe_schema}.__norma_vectors (
                    generation_id TEXT NOT NULL
                        REFERENCES {safe_schema}.__norma_vector_generations(generation_id)
                        ON DELETE CASCADE,
                    record_id TEXT NOT NULL,
                    namespace TEXT NOT NULL DEFAULT 'default',
                    parent_id TEXT,
                    version TEXT NOT NULL DEFAULT '',
                    metadata_json JSONB NOT NULL DEFAULT '{{}}'::jsonb,
                    embedding {"vector" if enable_pgvector else "DOUBLE PRECISION[]"} NOT NULL,
                    PRIMARY KEY (generation_id, record_id)
                )
                """.strip()
            ),
        ]
    )
    return stmts


def _import_psycopg() -> tuple[Any, Any]:
    try:
        psycopg = importlib.import_module("psycopg")
        psycopg_pool = importlib.import_module("psycopg_pool")
    except ImportError as exc:
        raise UnsupportedCapabilityError(
            "postgres",
            "driver",
            detail="install optional extra 'norma[postgres]' (psycopg[binary,pool])",
        ) from exc
    return psycopg, psycopg_pool


class PostgresBackend:
    """PostgreSQL implementation of :class:`RelationalBackend` using ``psycopg_pool``."""

    def __init__(self, config: PostgresConfig | str) -> None:
        if isinstance(config, str):
            config = PostgresConfig(dsn=config)
        self._config = config
        self._closed = False
        psycopg, psycopg_pool = _import_psycopg()
        self._dict_row = psycopg.rows.dict_row
        self._pool = psycopg_pool.ConnectionPool(
            conninfo=config.dsn,
            min_size=config.min_pool_size,
            max_size=config.max_pool_size,
            kwargs={"row_factory": self._dict_row},
            open=True,
        )

    @property
    def config(self) -> PostgresConfig:
        return self._config

    def capabilities(self) -> StorageCapabilities:
        return StorageCapabilities(
            backend_name="postgres",
            dialect=Dialect.POSTGRES,
            supports_transactions=True,
            supports_bulk_read_lane=True,
            supports_fts=True,
            supports_cjk_tokenizer=False,
            supports_vector_search=self._config.enable_pgvector,
            supports_ann_index=self._config.enable_pgvector,
            supports_rls=self._config.enable_rls,
            supports_replica_push=True,
            supports_concurrent_writers=True,
        )

    def _ensure_open(self) -> None:
        if self._closed:
            raise NormaError("PostgresBackend is already closed")

    def execute(
        self,
        sql: str,
        params: Sequence[Any] | Mapping[str, Any] = (),
    ) -> int:
        self._ensure_open()
        with self._pool.connection() as conn, conn.cursor() as cur:
            cur.execute(sql, params)
            conn.commit()
            return int(cur.rowcount)

    def query(
        self,
        sql: str,
        params: Sequence[Any] | Mapping[str, Any] = (),
    ) -> list[dict[str, Any]]:
        self._ensure_open()
        with self._pool.connection() as conn, conn.cursor() as cur:
            cur.execute(sql, params)
            return [dict(row) for row in cur.fetchall()]

    @contextmanager
    def transaction(self, *, tenant_id: str | None = None) -> Iterator[Any]:
        """Execute a transaction, optionally scoping RLS via ``SET LOCAL app.tenant_id``."""
        self._ensure_open()
        with self._pool.connection() as conn, conn.transaction():
            if self._config.enable_rls and tenant_id is not None:
                conn.execute("SELECT set_config('app.tenant_id', %s, true)", (tenant_id,))
            yield conn

    @contextmanager
    def bulk_read(self) -> Iterator[Any]:
        """Isolated read-only transaction lane with configured statement timeout."""
        self._ensure_open()
        with self._pool.connection() as conn, conn.transaction():
            conn.execute("SET TRANSACTION READ ONLY")
            conn.execute(
                "SELECT set_config('statement_timeout', %s, true)",
                (f"{int(self._config.statement_timeout_ms)}ms",),
            )
            yield conn

    def close(self) -> None:
        if not self._closed:
            self._pool.close()
            self._closed = True

    def __enter__(self) -> PostgresBackend:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()


def open_postgres_from_uri(uri: str, **kwargs: Any) -> PostgresBackend:
    """Factory registered on :data:`default_registry` for ``postgresql://`` / ``postgres://``."""
    return PostgresBackend(PostgresConfig(dsn=uri, **kwargs))


class PostgresSyncStateStore:
    """PostgreSQL-backed :class:`SyncStateStore` with 0-write no-op idempotency."""

    def __init__(self, backend: PostgresBackend, *, schema: str | None = None) -> None:
        self._backend = backend
        self._schema = _validate_schema_name(schema or backend.config.schema)
        self._table = f"{self._schema}.__norma_sync_state"
        self.write_count = 0
        self._backend.execute(f"CREATE SCHEMA IF NOT EXISTS {self._schema}")
        self._backend.execute(
            f"""
            CREATE TABLE IF NOT EXISTS {self._table} (
                tenant_id TEXT NOT NULL,
                namespace TEXT NOT NULL,
                stream_id TEXT NOT NULL,
                source_machine_id TEXT NOT NULL,
                cursor TEXT NOT NULL,
                content_hash TEXT,
                rows_synced BIGINT NOT NULL DEFAULT 0,
                metadata_json JSONB NOT NULL DEFAULT '{{}}'::jsonb,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (tenant_id, namespace, stream_id)
            )
            """
        )

    @staticmethod
    def _row_to_watermark(row: Mapping[str, Any]) -> SyncWatermark:
        raw_meta = row["metadata_json"]
        meta = dict(raw_meta) if isinstance(raw_meta, dict) else json.loads(str(raw_meta))
        return SyncWatermark(
            stream_id=str(row["stream_id"]),
            cursor=str(row["cursor"]),
            namespace=str(row["namespace"]),
            tenant_id=str(row["tenant_id"]),
            source_machine_id=str(row["source_machine_id"]),
            content_hash=str(row["content_hash"]) if row["content_hash"] is not None else None,
            rows_synced=int(row["rows_synced"]),
            metadata=meta,
            updated_at=str(row["updated_at"]),
        )

    def get_watermark(
        self,
        stream_id: str,
        *,
        namespace: str = "default",
        tenant_id: str = "default",
    ) -> SyncWatermark | None:
        rows = self._backend.query(
            f"""
            SELECT * FROM {self._table}
            WHERE tenant_id = %s AND namespace = %s AND stream_id = %s
            """,
            (tenant_id, namespace, stream_id),
        )
        return self._row_to_watermark(rows[0]) if rows else None

    def set_watermark(self, watermark: SyncWatermark) -> bool:
        metadata_json = json.dumps(watermark.metadata, sort_keys=True, ensure_ascii=False)
        existing = self.get_watermark(
            watermark.stream_id,
            namespace=watermark.namespace,
            tenant_id=watermark.tenant_id,
        )
        if (
            existing is not None
            and existing.cursor == watermark.cursor
            and existing.content_hash == watermark.content_hash
            and existing.rows_synced == watermark.rows_synced
            and json.dumps(existing.metadata, sort_keys=True, ensure_ascii=False) == metadata_json
        ):
            return False
        self._backend.execute(
            f"""
            INSERT INTO {self._table}(
                tenant_id, namespace, stream_id, source_machine_id,
                cursor, content_hash, rows_synced, metadata_json, updated_at
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s)
            ON CONFLICT(tenant_id, namespace, stream_id) DO UPDATE SET
                source_machine_id = EXCLUDED.source_machine_id,
                cursor = EXCLUDED.cursor,
                content_hash = EXCLUDED.content_hash,
                rows_synced = EXCLUDED.rows_synced,
                metadata_json = EXCLUDED.metadata_json,
                updated_at = EXCLUDED.updated_at
            """,
            (
                watermark.tenant_id,
                watermark.namespace,
                watermark.stream_id,
                watermark.source_machine_id,
                watermark.cursor,
                watermark.content_hash,
                watermark.rows_synced,
                metadata_json,
                watermark.updated_at,
            ),
        )
        self.write_count += 1
        return True

    def list_watermarks(
        self,
        *,
        namespace: str | None = None,
        tenant_id: str = "default",
    ) -> list[SyncWatermark]:
        if namespace is None:
            rows = self._backend.query(
                f"SELECT * FROM {self._table} WHERE tenant_id = %s ORDER BY namespace, stream_id",
                (tenant_id,),
            )
        else:
            rows = self._backend.query(
                f"""
                SELECT * FROM {self._table}
                WHERE tenant_id = %s AND namespace = %s
                ORDER BY namespace, stream_id
                """,
                (tenant_id, namespace),
            )
        return [self._row_to_watermark(row) for row in rows]

    def delete_watermark(
        self,
        stream_id: str,
        *,
        namespace: str = "default",
        tenant_id: str = "default",
    ) -> bool:
        deleted = self._backend.execute(
            f"""
            DELETE FROM {self._table}
            WHERE tenant_id = %s AND namespace = %s AND stream_id = %s
            """,
            (tenant_id, namespace, stream_id),
        )
        if deleted > 0:
            self.write_count += 1
            return True
        return False


default_registry.register("postgres", open_postgres_from_uri, overwrite=True)
default_registry.register("postgresql", open_postgres_from_uri, overwrite=True)
