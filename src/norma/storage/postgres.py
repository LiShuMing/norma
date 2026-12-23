"""Optional PostgreSQL (+pgvector) backend adapter with lazy driver loading."""

from __future__ import annotations

import importlib
import json
import re
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from norma.core.capabilities import Dialect, StorageCapabilities
from norma.core.errors import NormaError, SyncConflictError, UnsupportedCapabilityError
from norma.core.registry import default_registry
from norma.core.types import SyncWatermark
from norma.storage.sync_state import compare_cursors

_SCHEMA_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _validate_identifier(name: str, *, kind: str = "identifier") -> str:
    if not _SCHEMA_IDENT_RE.match(name):
        raise ValueError(f"invalid PostgreSQL {kind}: {name!r}")
    return name


def _validate_schema_name(schema: str) -> str:
    return _validate_identifier(schema, kind="schema name")


def format_pg_timestamp(value: Any) -> str:
    """Format a PostgreSQL TIMESTAMPTZ/TEXT timestamp value as canonical RFC 3339 UTC."""
    if isinstance(value, datetime):
        dt = value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
        return dt.isoformat(timespec="milliseconds").replace("+00:00", "Z")
    return str(value)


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
        if self.owner_role is not None:
            _validate_identifier(self.owner_role, kind="owner_role")
        if self.runtime_role is not None:
            _validate_identifier(self.runtime_role, kind="runtime_role")
        if self.min_pool_size < 1 or self.max_pool_size < self.min_pool_size:
            raise ValueError("invalid PostgreSQL pool sizing")
        if self.statement_timeout_ms < 1:
            raise ValueError("statement_timeout_ms must be >= 1")


def build_pg_schema_ddl(
    schema: str = "public",
    *,
    enable_pgvector: bool = True,
    enable_rls: bool = False,
    owner_role: str | None = None,
    runtime_role: str | None = None,
) -> list[str]:
    """Generate idempotent PostgreSQL DDL for Norma's core system tables."""
    safe_schema = _validate_schema_name(schema)
    safe_owner = _validate_identifier(owner_role, kind="owner_role") if owner_role else None
    safe_runtime = _validate_identifier(runtime_role, kind="runtime_role") if runtime_role else None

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
            CREATE TABLE IF NOT EXISTS {safe_schema}.__norma_replica_rows (
                tenant_id TEXT NOT NULL DEFAULT 'default',
                namespace TEXT NOT NULL DEFAULT 'default',
                stream_id TEXT NOT NULL,
                row_key TEXT NOT NULL,
                payload_json JSONB NOT NULL,
                synced_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                PRIMARY KEY (tenant_id, namespace, stream_id, row_key)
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

    all_tables = (
        "__norma_migrations",
        "__norma_sync_state",
        "__norma_replica_rows",
        "__norma_vector_generations",
        "__norma_vectors",
    )

    if enable_rls:
        direct_tenant_tables = (
            "__norma_sync_state",
            "__norma_replica_rows",
            "__norma_vector_generations",
        )
        for tbl in direct_tenant_tables:
            fq = f"{safe_schema}.{tbl}"
            stmts.append(f"ALTER TABLE {fq} ENABLE ROW LEVEL SECURITY")
            stmts.append(f"ALTER TABLE {fq} FORCE ROW LEVEL SECURITY")
            stmts.append(
                f"""
                DO $$
                BEGIN
                    IF NOT EXISTS (
                        SELECT 1 FROM pg_policies
                        WHERE schemaname = '{safe_schema}'
                          AND tablename = '{tbl}'
                          AND policyname = 'norma_tenant_isolation'
                    ) THEN
                        CREATE POLICY norma_tenant_isolation ON {fq}
                            USING (tenant_id = current_setting('app.tenant_id', true))
                            WITH CHECK (tenant_id = current_setting('app.tenant_id', true));
                    END IF;
                END
                $$
                """.strip()
            )
        vec_fq = f"{safe_schema}.__norma_vectors"
        gen_fq = f"{safe_schema}.__norma_vector_generations"
        stmts.append(f"ALTER TABLE {vec_fq} ENABLE ROW LEVEL SECURITY")
        stmts.append(f"ALTER TABLE {vec_fq} FORCE ROW LEVEL SECURITY")
        stmts.append(
            f"""
            DO $$
            BEGIN
                IF NOT EXISTS (
                    SELECT 1 FROM pg_policies
                    WHERE schemaname = '{safe_schema}'
                      AND tablename = '__norma_vectors'
                      AND policyname = 'norma_tenant_isolation'
                ) THEN
                    CREATE POLICY norma_tenant_isolation ON {vec_fq}
                        USING (
                            EXISTS (
                                SELECT 1 FROM {gen_fq} AS g
                                WHERE g.generation_id = {vec_fq}.generation_id
                                  AND g.tenant_id = current_setting('app.tenant_id', true)
                            )
                        )
                        WITH CHECK (
                            EXISTS (
                                SELECT 1 FROM {gen_fq} AS g
                                WHERE g.generation_id = {vec_fq}.generation_id
                                  AND g.tenant_id = current_setting('app.tenant_id', true)
                            )
                        );
                END IF;
            END
            $$
            """.strip()
        )

    if safe_owner is not None:
        stmts.append(f"ALTER SCHEMA {safe_schema} OWNER TO {safe_owner}")
        for tbl in all_tables:
            stmts.append(f"ALTER TABLE {safe_schema}.{tbl} OWNER TO {safe_owner}")

    if safe_runtime is not None:
        stmts.append(f"GRANT USAGE ON SCHEMA {safe_schema} TO {safe_runtime}")
        for tbl in all_tables:
            stmts.append(
                f"GRANT SELECT, INSERT, UPDATE, DELETE ON {safe_schema}.{tbl} TO {safe_runtime}"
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

    def _apply_local_controls(
        self,
        conn: Any,
        *,
        tenant_id: str | None = None,
        for_ddl: bool = False,
    ) -> None:
        """Apply transaction-local role, statement_timeout, and RLS tenant GUC."""
        if not for_ddl and self._config.enable_rls:
            if tenant_id is None or not tenant_id.strip():
                raise NormaError(
                    "tenant_id must be a non-empty string when PostgresConfig.enable_rls=True"
                )
            conn.execute("SELECT set_config('app.tenant_id', %s, true)", (tenant_id,))
        elif not for_ddl and tenant_id is not None:
            if not tenant_id.strip():
                raise NormaError("tenant_id must be non-empty when provided")
            conn.execute("SELECT set_config('app.tenant_id', %s, true)", (tenant_id,))

        if for_ddl:
            if self._config.owner_role is not None:
                conn.execute(f"SET LOCAL ROLE {self._config.owner_role}")
        elif self._config.runtime_role is not None:
            conn.execute(f"SET LOCAL ROLE {self._config.runtime_role}")

        conn.execute(
            "SELECT set_config('statement_timeout', %s, true)",
            (f"{int(self._config.statement_timeout_ms)}ms",),
        )

    def execute(
        self,
        sql: str,
        params: Sequence[Any] | Mapping[str, Any] = (),
        *,
        tenant_id: str | None = None,
    ) -> int:
        self._ensure_open()
        with self._pool.connection() as conn, conn.transaction():
            self._apply_local_controls(conn, tenant_id=tenant_id)
            with conn.cursor() as cur:
                cur.execute(sql, params)
                return int(cur.rowcount)

    def execute_ddl(
        self,
        sql: str,
        params: Sequence[Any] | Mapping[str, Any] = (),
    ) -> int:
        """Execute schema/table DDL inside a transaction under ``owner_role`` (if configured)."""
        self._ensure_open()
        with self._pool.connection() as conn, conn.transaction():
            self._apply_local_controls(conn, for_ddl=True)
            with conn.cursor() as cur:
                cur.execute(sql, params)
                return int(cur.rowcount)

    def execute_autocommit(
        self,
        sql: str,
        params: Sequence[Any] | Mapping[str, Any] = (),
    ) -> int:
        """Execute a single statement outside any transaction block (autocommit=True).

        Required by PostgreSQL for non-transactional DDL such as
        ``CREATE INDEX CONCURRENTLY``.
        """
        self._ensure_open()
        with self._pool.connection() as conn:
            prev_autocommit = bool(getattr(conn, "autocommit", False))
            if not prev_autocommit:
                with suppress(Exception):
                    conn.rollback()
                if hasattr(conn, "set_autocommit"):
                    conn.set_autocommit(True)
                else:
                    conn.autocommit = True
            try:
                with conn.cursor() as cur:
                    if self._config.owner_role is not None:
                        cur.execute(f"SET ROLE {self._config.owner_role}")
                    cur.execute(
                        "SELECT set_config('statement_timeout', %s, false)",
                        (f"{int(self._config.statement_timeout_ms)}ms",),
                    )
                    cur.execute(sql, params)
                    return int(cur.rowcount)
            finally:
                with suppress(Exception), conn.cursor() as cur:
                    cur.execute("RESET statement_timeout")
                    if self._config.owner_role is not None:
                        cur.execute("RESET ROLE")
                if not prev_autocommit:
                    if hasattr(conn, "set_autocommit"):
                        conn.set_autocommit(False)
                    else:
                        conn.autocommit = False

    def query(
        self,
        sql: str,
        params: Sequence[Any] | Mapping[str, Any] = (),
        *,
        tenant_id: str | None = None,
    ) -> list[dict[str, Any]]:
        self._ensure_open()
        with self._pool.connection() as conn, conn.transaction():
            self._apply_local_controls(conn, tenant_id=tenant_id)
            with conn.cursor() as cur:
                cur.execute(sql, params)
                return [dict(row) for row in cur.fetchall()]

    @contextmanager
    def transaction(self, *, tenant_id: str | None = None) -> Iterator[Any]:
        """Execute a transaction with configured role, timeout, and RLS tenant GUC."""
        self._ensure_open()
        with self._pool.connection() as conn, conn.transaction():
            self._apply_local_controls(conn, tenant_id=tenant_id)
            yield conn

    @contextmanager
    def bulk_read(self, *, tenant_id: str | None = None) -> Iterator[Any]:
        """Isolated read-only transaction lane with configured role, timeout, and RLS GUC."""
        self._ensure_open()
        with self._pool.connection() as conn, conn.transaction():
            conn.execute("SET TRANSACTION READ ONLY")
            self._apply_local_controls(conn, tenant_id=tenant_id)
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


def _pg_execute_ddl(
    backend: Any,
    sql: str,
    params: Sequence[Any] | Mapping[str, Any] = (),
) -> int:
    """Execute DDL via ``execute_ddl`` when available, else fall back to ``execute``."""
    if hasattr(backend, "execute_ddl"):
        return int(backend.execute_ddl(sql, params))
    return int(backend.execute(sql, params))


def _pg_execute(
    backend: Any,
    sql: str,
    params: Sequence[Any] | Mapping[str, Any] = (),
    *,
    tenant_id: str,
) -> int:
    if isinstance(backend, PostgresBackend) or backend.config.enable_rls:
        return int(backend.execute(sql, params, tenant_id=tenant_id))
    return int(backend.execute(sql, params))


def _pg_query(
    backend: Any,
    sql: str,
    params: Sequence[Any] | Mapping[str, Any] = (),
    *,
    tenant_id: str,
) -> list[dict[str, Any]]:
    if isinstance(backend, PostgresBackend) or backend.config.enable_rls:
        result: list[dict[str, Any]] = backend.query(sql, params, tenant_id=tenant_id)
        return result
    fallback: list[dict[str, Any]] = backend.query(sql, params)
    return fallback


@contextmanager
def _pg_transaction(backend: Any, *, tenant_id: str) -> Iterator[Any]:
    if isinstance(backend, PostgresBackend) or backend.config.enable_rls:
        with backend.transaction(tenant_id=tenant_id) as conn:
            yield conn
        return
    with backend.transaction() as conn:
        yield conn


class PostgresSyncStateStore:
    """PostgreSQL-backed :class:`SyncStateStore` with 0-write no-op idempotency."""

    def __init__(
        self,
        backend: PostgresBackend,
        *,
        schema: str | None = None,
        ensure_tables: bool = True,
    ) -> None:
        self._backend = backend
        self._schema = _validate_schema_name(schema or backend.config.schema)
        self._table = f"{self._schema}.__norma_sync_state"
        self.write_count = 0
        if ensure_tables:
            _pg_execute_ddl(self._backend, f"CREATE SCHEMA IF NOT EXISTS {self._schema}")
            _pg_execute_ddl(
                self._backend,
                f"""
                CREATE TABLE IF NOT EXISTS {self._table} (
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
                """,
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
            updated_at=format_pg_timestamp(row["updated_at"]),
        )

    def get_watermark(
        self,
        stream_id: str,
        *,
        namespace: str = "default",
        tenant_id: str = "default",
    ) -> SyncWatermark | None:
        rows = _pg_query(
            self._backend,
            f"""
            SELECT * FROM {self._table}
            WHERE tenant_id = %s AND namespace = %s AND stream_id = %s
            """,
            (tenant_id, namespace, stream_id),
            tenant_id=tenant_id,
        )
        return self._row_to_watermark(rows[0]) if rows else None

    def set_watermark(self, watermark: SyncWatermark) -> bool:
        """Persist watermark atomically with zero-write idempotency and regression checks."""
        metadata_json = json.dumps(watermark.metadata, sort_keys=True, ensure_ascii=False)
        select_sql = f"""
            SELECT * FROM {self._table}
            WHERE tenant_id = %s AND namespace = %s AND stream_id = %s
            FOR UPDATE
        """
        key_params = (watermark.tenant_id, watermark.namespace, watermark.stream_id)
        with _pg_transaction(self._backend, tenant_id=watermark.tenant_id) as conn:
            cur = conn.execute(select_sql, key_params)
            row = cur.fetchone() if hasattr(cur, "fetchone") else None
            if row is None:
                ins_cur = conn.execute(
                    f"""
                    INSERT INTO {self._table}(
                        tenant_id, namespace, stream_id, source_machine_id,
                        cursor, content_hash, rows_synced, metadata_json, updated_at
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s)
                    ON CONFLICT(tenant_id, namespace, stream_id) DO NOTHING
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
                inserted = (
                    int(ins_cur.rowcount) > 0 if hasattr(ins_cur, "rowcount") else int(ins_cur) > 0
                )
                if inserted:
                    self.write_count += 1
                    return True
                # A concurrent writer inserted the row first; lock and re-evaluate it.
                cur2 = conn.execute(select_sql, key_params)
                row = cur2.fetchone() if hasattr(cur2, "fetchone") else None
                if row is None:
                    return False

            existing = self._row_to_watermark(row)
            existing_meta_json = json.dumps(existing.metadata, sort_keys=True, ensure_ascii=False)
            if (
                existing.cursor == watermark.cursor
                and existing.content_hash == watermark.content_hash
                and existing.rows_synced == watermark.rows_synced
                and existing.source_machine_id == watermark.source_machine_id
                and existing_meta_json == metadata_json
            ):
                return False
            if compare_cursors(watermark.cursor, existing.cursor) < 0:
                raise SyncConflictError(
                    f"watermark cursor regressed for stream '{watermark.stream_id}': "
                    f"{watermark.cursor!r} < {existing.cursor!r}"
                )
            upd_cur = conn.execute(
                f"""
                UPDATE {self._table}
                SET source_machine_id = %s,
                    cursor = %s,
                    content_hash = %s,
                    rows_synced = %s,
                    metadata_json = %s::jsonb,
                    updated_at = %s
                WHERE tenant_id = %s AND namespace = %s AND stream_id = %s
                """,
                (
                    watermark.source_machine_id,
                    watermark.cursor,
                    watermark.content_hash,
                    watermark.rows_synced,
                    metadata_json,
                    watermark.updated_at,
                    watermark.tenant_id,
                    watermark.namespace,
                    watermark.stream_id,
                ),
            )
            changed = (
                int(upd_cur.rowcount) > 0 if hasattr(upd_cur, "rowcount") else int(upd_cur) > 0
            )
            if changed:
                self.write_count += 1
            return changed

    def list_watermarks(
        self,
        *,
        namespace: str | None = None,
        tenant_id: str = "default",
    ) -> list[SyncWatermark]:
        if namespace is None:
            rows = _pg_query(
                self._backend,
                f"SELECT * FROM {self._table} WHERE tenant_id = %s ORDER BY namespace, stream_id",
                (tenant_id,),
                tenant_id=tenant_id,
            )
        else:
            rows = _pg_query(
                self._backend,
                f"""
                SELECT * FROM {self._table}
                WHERE tenant_id = %s AND namespace = %s
                ORDER BY namespace, stream_id
                """,
                (tenant_id, namespace),
                tenant_id=tenant_id,
            )
        return [self._row_to_watermark(row) for row in rows]

    def delete_watermark(
        self,
        stream_id: str,
        *,
        namespace: str = "default",
        tenant_id: str = "default",
    ) -> bool:
        deleted = _pg_execute(
            self._backend,
            f"""
            DELETE FROM {self._table}
            WHERE tenant_id = %s AND namespace = %s AND stream_id = %s
            """,
            (tenant_id, namespace, stream_id),
            tenant_id=tenant_id,
        )
        if deleted > 0:
            self.write_count += 1
            return True
        return False


default_registry.register("postgres", open_postgres_from_uri, overwrite=True)
default_registry.register("postgresql", open_postgres_from_uri, overwrite=True)
