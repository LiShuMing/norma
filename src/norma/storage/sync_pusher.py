"""Watermark-based incremental replica pusher (local archive -> remote sink)."""

from __future__ import annotations

import hashlib
import json
import threading
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager, nullcontext
from typing import Any, Literal, Protocol, runtime_checkable

from norma.core.errors import SyncConflictError
from norma.core.protocols import SyncStateStore
from norma.core.types import SyncWatermark, utc_now_iso
from norma.storage.postgres import (
    PostgresBackend,
    _pg_execute_ddl,
    _pg_query,
    _pg_transaction,
    _validate_schema_name,
)
from norma.storage.sqlite import SQLiteBackend
from norma.storage.sync_state import compare_cursors

_BOUNDARY_KEYS_META = "_norma_cursor_keys"


def _extract_non_null_key(row: Mapping[str, Any], key_field: str) -> str:
    raw_key = row[key_field]
    if raw_key is None:
        raise ValueError(f"key field '{key_field}' cannot be None")
    return str(raw_key)


def _row_boundary_token(row: Mapping[str, Any], key_field: str | None) -> str:
    if key_field is not None and key_field in row:
        return _extract_non_null_key(row, key_field)
    canonical = json.dumps(dict(row), sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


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

    @contextmanager
    def stream_transaction(self, *, tenant_id: str = "default") -> Iterator[None]:
        """Wrap multi-batch stream upserts in a single atomic SQLite transaction."""
        _ = tenant_id
        start_writes = self.batch_writes
        with self._backend.transaction():
            try:
                yield
            except BaseException:
                self.batch_writes = start_writes
                raise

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
                _extract_non_null_key(row, self._key_field),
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
        ensure_tables: bool = True,
    ) -> None:
        self._backend = backend
        self._schema = _validate_schema_name(schema or backend.config.schema)
        self._table = f"{self._schema}.__norma_replica_rows"
        self._key_field = key_field
        self._tx_local = threading.local()
        self.batch_writes = 0
        if ensure_tables:
            _pg_execute_ddl(self._backend, f"CREATE SCHEMA IF NOT EXISTS {self._schema}")
            _pg_execute_ddl(
                self._backend,
                f"""
                CREATE TABLE IF NOT EXISTS {self._table} (
                    tenant_id TEXT NOT NULL DEFAULT 'default',
                    namespace TEXT NOT NULL DEFAULT 'default',
                    stream_id TEXT NOT NULL,
                    row_key TEXT NOT NULL,
                    payload_json JSONB NOT NULL,
                    synced_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    PRIMARY KEY (tenant_id, namespace, stream_id, row_key)
                )
                """,
            )

    @contextmanager
    def stream_transaction(self, *, tenant_id: str = "default") -> Iterator[None]:
        """Wrap multi-batch stream upserts in a single atomic PostgreSQL transaction."""
        start_writes = self.batch_writes
        with _pg_transaction(self._backend, tenant_id=tenant_id) as conn:
            self._tx_local.conn = conn
            try:
                yield
            except BaseException:
                self.batch_writes = start_writes
                raise
            finally:
                self._tx_local.conn = None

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
        validated_rows = [
            (
                tenant_id,
                namespace,
                stream_id,
                _extract_non_null_key(row, self._key_field),
                json.dumps(dict(row), sort_keys=True, ensure_ascii=False),
                now,
            )
            for row in rows
        ]
        sql = f"""
            INSERT INTO {self._table}(
                tenant_id, namespace, stream_id, row_key, payload_json, synced_at
            ) VALUES (%s, %s, %s, %s, %s::jsonb, %s)
            ON CONFLICT(tenant_id, namespace, stream_id, row_key) DO UPDATE SET
                payload_json = EXCLUDED.payload_json,
                synced_at = EXCLUDED.synced_at
        """
        active_conn = getattr(self._tx_local, "conn", None)
        if active_conn is not None:
            for params in validated_rows:
                active_conn.execute(sql, params)
            self.batch_writes += 1
            return len(rows)

        with _pg_transaction(self._backend, tenant_id=tenant_id) as conn:
            for params in validated_rows:
                conn.execute(sql, params)
            self.batch_writes += 1
        return len(rows)

    def row_count(
        self,
        stream_id: str,
        *,
        namespace: str = "default",
        tenant_id: str = "default",
    ) -> int:
        rows = _pg_query(
            self._backend,
            f"""
            SELECT COUNT(*) AS n FROM {self._table}
            WHERE tenant_id = %s AND namespace = %s AND stream_id = %s
            """,
            (tenant_id, namespace, stream_id),
            tenant_id=tenant_id,
        )
        return int(rows[0]["n"]) if rows else 0


class WatermarkReplicaPusher:
    """Pushes monotonically ordered rows past the stored watermark in bounded batches.

    Guarantees 0 sink writes and 0 watermark writes when no rows exceed the stored cursor,
    and guarantees conflict-safe atomic stream commits (no partial sink batches committed
    on :class:`SyncConflictError` or mid-stream failure).

    Cursor comparison defaults to ``cursor_order="auto"``, comparing base-10 integer
    cursors numerically and other string cursors lexicographically.
    """

    def __init__(
        self,
        state_store: SyncStateStore,
        sink: ReplicaSink,
        *,
        batch_size: int = 200,
        source_machine_id: str = "local",
        tenant_id: str = "default",
        cursor_order: Literal["auto", "lexicographic", "int"] = "auto",
        cursor_key: Callable[[str], Any] | None = None,
        key_field: str | None = None,
    ) -> None:
        self._state = state_store
        self._sink = sink
        self._batch_size = max(1, batch_size)
        self._source_machine_id = source_machine_id
        self._tenant_id = tenant_id
        self._cursor_order = cursor_order
        self._cursor_key = cursor_key
        self._key_field = key_field if key_field is not None else getattr(sink, "_key_field", None)
        self._lock = threading.Lock()

    def _cmp_cursors(self, a: str, b: str) -> int:
        return compare_cursors(a, b, order=self._cursor_order, cursor_key=self._cursor_key)

    def _filter_rows(
        self,
        validated_rows: Sequence[tuple[str, Mapping[str, Any]]],
        existing: SyncWatermark | None,
    ) -> tuple[list[Mapping[str, Any]], str, set[str], str]:
        """Filter already-synced rows against ``existing`` watermark & boundary keys."""
        last_cursor: str | None = existing.cursor if existing is not None else None
        existing_boundary_keys: set[str] | None = None
        if existing is not None and _BOUNDARY_KEYS_META in existing.metadata:
            raw_keys = existing.metadata[_BOUNDARY_KEYS_META]
            if isinstance(raw_keys, list):
                existing_boundary_keys = {str(k) for k in raw_keys}

        to_push: list[Mapping[str, Any]] = []
        hasher = hashlib.sha256()
        batch_max_cursor: str | None = last_cursor
        max_cursor_keys: set[str] = (
            set(existing_boundary_keys) if existing_boundary_keys is not None else set()
        )

        for cursor_val, row in validated_rows:
            row_token = _row_boundary_token(row, self._key_field)
            if last_cursor is not None:
                cmp = self._cmp_cursors(cursor_val, last_cursor)
                if cmp < 0:
                    continue
                if cmp == 0 and (
                    existing_boundary_keys is None or row_token in existing_boundary_keys
                ):
                    continue
            if batch_max_cursor is None or self._cmp_cursors(cursor_val, batch_max_cursor) > 0:
                batch_max_cursor = cursor_val
                max_cursor_keys = {row_token}
            else:
                max_cursor_keys.add(row_token)
            to_push.append(row)
            hasher.update(json.dumps(dict(row), sort_keys=True, ensure_ascii=False).encode("utf-8"))

        return (
            to_push,
            "" if batch_max_cursor is None else batch_max_cursor,
            max_cursor_keys,
            hasher.hexdigest(),
        )

    def push_stream(
        self,
        stream_id: str,
        rows: Iterator[Mapping[str, Any]],
        *,
        cursor_field: str,
        namespace: str = "default",
    ) -> SyncWatermark:
        # Step 1: Consume and validate the entire input stream before any sink mutation
        # so mid-stream iterator errors or cursor regressions never commit partial batches.
        validated_rows: list[tuple[str, Mapping[str, Any]]] = []
        prev_seen_cursor: str | None = None
        for row in rows:
            raw_cursor = row[cursor_field]
            if raw_cursor is None:
                raise ValueError(f"cursor field '{cursor_field}' cannot be None")
            cursor_val = str(raw_cursor)
            if self._cursor_order == "int":
                # Validate integer format even on single-row streams.
                self._cmp_cursors(cursor_val, cursor_val)
            if self._key_field is not None:
                _extract_non_null_key(row, self._key_field)
            if prev_seen_cursor is not None and self._cmp_cursors(cursor_val, prev_seen_cursor) < 0:
                raise SyncConflictError(
                    f"stream '{stream_id}' cursor regressed: {cursor_val!r} < {prev_seen_cursor!r}"
                )
            prev_seen_cursor = cursor_val
            validated_rows.append((cursor_val, row))

        with self._lock:
            initial_existing = self._state.get_watermark(
                stream_id,
                namespace=namespace,
                tenant_id=self._tenant_id,
            )
            if not validated_rows:
                return self._noop_watermark(stream_id, namespace, initial_existing)

            initial_to_push, _, _, _ = self._filter_rows(validated_rows, initial_existing)
            if not initial_to_push:
                return self._noop_watermark(stream_id, namespace, initial_existing)

            stream_tx = getattr(self._sink, "stream_transaction", None)
            tx_cm = stream_tx(tenant_id=self._tenant_id) if callable(stream_tx) else nullcontext()
            with tx_cm:
                # Re-read the watermark under the sink transaction so concurrent pushers
                # sharing the same sink/state observe the latest committed watermark.
                existing = self._state.get_watermark(
                    stream_id,
                    namespace=namespace,
                    tenant_id=self._tenant_id,
                )
                to_push, batch_max_cursor, max_cursor_keys, digest = self._filter_rows(
                    validated_rows, existing
                )
                if not to_push:
                    return self._noop_watermark(stream_id, namespace, existing)

                pushed_now = 0
                for offset in range(0, len(to_push), self._batch_size):
                    chunk = to_push[offset : offset + self._batch_size]
                    pushed_now += self._sink.upsert_batch(
                        stream_id,
                        chunk,
                        namespace=namespace,
                        tenant_id=self._tenant_id,
                    )

                total_synced = existing.rows_synced if existing is not None else 0
                new_metadata: dict[str, Any] = (
                    dict(existing.metadata) if existing is not None else {}
                )
                new_metadata[_BOUNDARY_KEYS_META] = sorted(max_cursor_keys)
                updated = SyncWatermark(
                    stream_id=stream_id,
                    cursor=batch_max_cursor,
                    namespace=namespace,
                    tenant_id=self._tenant_id,
                    source_machine_id=self._source_machine_id,
                    content_hash=digest,
                    rows_synced=total_synced + pushed_now,
                    metadata=new_metadata,
                )
                self._state.set_watermark(updated)
                return updated

    def _noop_watermark(
        self,
        stream_id: str,
        namespace: str,
        existing: SyncWatermark | None,
    ) -> SyncWatermark:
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
