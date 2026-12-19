"""Watermark-based incremental replica pusher (local archive -> remote sink)."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterator, Mapping, Sequence
from typing import Any, Protocol, runtime_checkable

from norma.core.errors import SyncConflictError
from norma.core.protocols import SyncStateStore
from norma.core.types import SyncWatermark, utc_now_iso
from norma.storage.postgres import PostgresBackend, _validate_schema_name
from norma.storage.sqlite import SQLiteBackend


@runtime_checkable
class ReplicaSink(Protocol):
    """Destination that accepts idempotent upserts for a replicated stream."""

    def upsert_batch(
        self,
        stream_id: str,
        rows: Sequence[Mapping[str, Any]],
        *,
        namespace: str = "default",
        tenant_id: str = "default",
    ) -> int: ...


class SQLiteReplicaSink:
    """SQLite-backed :class:`ReplicaSink` storing replicated JSON payloads by primary key."""

    def __init__(self, backend: SQLiteBackend, *, key_field: str = "id") -> None:
        self._backend = backend
        self._key_field = key_field
        self.batch_writes = 0
        self._backend.execute(
            """
            CREATE TABLE IF NOT EXISTS __norma_replica_rows (
                tenant_id TEXT NOT NULL,
                namespace TEXT NOT NULL,
                stream_id TEXT NOT NULL,
                row_key TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                synced_at TEXT NOT NULL,
                PRIMARY KEY (tenant_id, namespace, stream_id, row_key)
            )
            """
        )

    def upsert_batch(
        self,
        stream_id: str,
        rows: Sequence[Mapping[str, Any]],
        *,
        namespace: str = "default",
        tenant_id: str = "default",
    ) -> int:
        if not rows:
            return 0
        now = utc_now_iso()
        payloads = [
            (
                tenant_id,
                namespace,
                stream_id,
                str(row[self._key_field]),
                json.dumps(dict(row), sort_keys=True, ensure_ascii=False),
                now,
            )
            for row in rows
        ]
        with self._backend.transaction() as conn:
            conn.executemany(
                """
                INSERT OR REPLACE INTO __norma_replica_rows(
                    tenant_id, namespace, stream_id, row_key, payload_json, synced_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                payloads,
            )
        self.batch_writes += 1
        return len(rows)

    def row_count(
        self,
        stream_id: str,
        *,
        namespace: str = "default",
        tenant_id: str = "default",
    ) -> int:
        rows = self._backend.query(
            """
            SELECT COUNT(*) AS n FROM __norma_replica_rows
            WHERE tenant_id = ? AND namespace = ? AND stream_id = ?
            """,
            (tenant_id, namespace, stream_id),
        )
        return int(rows[0]["n"]) if rows else 0


class PostgresReplicaSink:
    """PostgreSQL-backed :class:`ReplicaSink` storing replicated JSONB rows by primary key."""

    def __init__(
        self,
        backend: PostgresBackend,
        *,
        schema: str | None = None,
        key_field: str = "id",
    ) -> None:
        self._backend = backend
        self._schema = _validate_schema_name(schema or backend.config.schema)
        self._table = f"{self._schema}.__norma_replica_rows"
        self._key_field = key_field
        self.batch_writes = 0
        self._backend.execute(f"CREATE SCHEMA IF NOT EXISTS {self._schema}")
        self._backend.execute(
            f"""
            CREATE TABLE IF NOT EXISTS {self._table} (
                tenant_id TEXT NOT NULL,
                namespace TEXT NOT NULL,
                stream_id TEXT NOT NULL,
                row_key TEXT NOT NULL,
                payload_json JSONB NOT NULL,
                synced_at TEXT NOT NULL,
                PRIMARY KEY (tenant_id, namespace, stream_id, row_key)
            )
            """
        )

    def upsert_batch(
        self,
        stream_id: str,
        rows: Sequence[Mapping[str, Any]],
        *,
        namespace: str = "default",
        tenant_id: str = "default",
    ) -> int:
        if not rows:
            return 0
        now = utc_now_iso()
        with self._backend.transaction() as conn:
            for row in rows:
                conn.execute(
                    f"""
                    INSERT INTO {self._table}(
                        tenant_id, namespace, stream_id, row_key, payload_json, synced_at
                    ) VALUES (%s, %s, %s, %s, %s::jsonb, %s)
                    ON CONFLICT(tenant_id, namespace, stream_id, row_key) DO UPDATE SET
                        payload_json = EXCLUDED.payload_json,
                        synced_at = EXCLUDED.synced_at
                    """,
                    (
                        tenant_id,
                        namespace,
                        stream_id,
                        str(row[self._key_field]),
                        json.dumps(dict(row), sort_keys=True, ensure_ascii=False),
                        now,
                    ),
                )
        self.batch_writes += 1
        return len(rows)

    def row_count(
        self,
        stream_id: str,
        *,
        namespace: str = "default",
        tenant_id: str = "default",
    ) -> int:
        rows = self._backend.query(
            f"""
            SELECT COUNT(*) AS n FROM {self._table}
            WHERE tenant_id = %s AND namespace = %s AND stream_id = %s
            """,
            (tenant_id, namespace, stream_id),
        )
        return int(rows[0]["n"]) if rows else 0


class WatermarkReplicaPusher:
    """Pushes monotonically ordered rows past the stored watermark in bounded batches.

    Guarantees 0 sink writes and 0 watermark writes when no rows exceed the stored cursor.
    """

    def __init__(
        self,
        state_store: SyncStateStore,
        sink: ReplicaSink,
        *,
        batch_size: int = 200,
        source_machine_id: str = "local",
        tenant_id: str = "default",
    ) -> None:
        self._state = state_store
        self._sink = sink
        self._batch_size = max(1, batch_size)
        self._source_machine_id = source_machine_id
        self._tenant_id = tenant_id

    def push_stream(
        self,
        stream_id: str,
        rows: Iterator[Mapping[str, Any]],
        *,
        cursor_field: str,
        namespace: str = "default",
    ) -> SyncWatermark:
        existing = self._state.get_watermark(
            stream_id,
            namespace=namespace,
            tenant_id=self._tenant_id,
        )
        last_cursor = existing.cursor if existing is not None else ""
        total_synced = existing.rows_synced if existing is not None else 0

        pending_batch: list[Mapping[str, Any]] = []
        hasher = hashlib.sha256()
        batch_max_cursor = last_cursor
        pushed_now = 0

        for row in rows:
            cursor_val = str(row[cursor_field])
            if last_cursor and cursor_val <= last_cursor:
                continue
            if batch_max_cursor and cursor_val < batch_max_cursor:
                raise SyncConflictError(
                    f"stream '{stream_id}' cursor regressed: {cursor_val!r} < {batch_max_cursor!r}"
                )
            batch_max_cursor = cursor_val
            pending_batch.append(row)
            hasher.update(json.dumps(dict(row), sort_keys=True, ensure_ascii=False).encode("utf-8"))
            if len(pending_batch) >= self._batch_size:
                pushed_now += self._sink.upsert_batch(
                    stream_id,
                    pending_batch,
                    namespace=namespace,
                    tenant_id=self._tenant_id,
                )
                pending_batch.clear()

        if pending_batch:
            pushed_now += self._sink.upsert_batch(
                stream_id,
                pending_batch,
                namespace=namespace,
                tenant_id=self._tenant_id,
            )

        if pushed_now == 0:
            if existing is not None:
                return existing
            return SyncWatermark(
                stream_id=stream_id,
                cursor="",
                namespace=namespace,
                tenant_id=self._tenant_id,
                source_machine_id=self._source_machine_id,
                rows_synced=0,
            )

        updated = SyncWatermark(
            stream_id=stream_id,
            cursor=batch_max_cursor,
            namespace=namespace,
            tenant_id=self._tenant_id,
            source_machine_id=self._source_machine_id,
            content_hash=hasher.hexdigest(),
            rows_synced=total_synced + pushed_now,
        )
        self._state.set_watermark(updated)
        return updated
