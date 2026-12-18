"""SQLite-backed durable watermark store with zero-write no-op idempotency."""

from __future__ import annotations

import json

from norma.core.types import SyncWatermark
from norma.storage.sqlite import SQLiteBackend

_SYNC_STATE_TABLE = "__norma_sync_state"


class SQLiteSyncStateStore:
    """Durable :class:`SyncStateStore` backed by ``__norma_sync_state``."""

    def __init__(self, backend: SQLiteBackend) -> None:
        self._backend = backend
        self.write_count = 0
        self._ensure_table()

    def _ensure_table(self) -> None:
        self._backend.execute(
            f"""
            CREATE TABLE IF NOT EXISTS {_SYNC_STATE_TABLE} (
                tenant_id TEXT NOT NULL,
                namespace TEXT NOT NULL,
                stream_id TEXT NOT NULL,
                source_machine_id TEXT NOT NULL,
                cursor TEXT NOT NULL,
                content_hash TEXT,
                rows_synced INTEGER NOT NULL DEFAULT 0,
                metadata_json TEXT NOT NULL DEFAULT '{{}}',
                updated_at TEXT NOT NULL,
                PRIMARY KEY (tenant_id, namespace, stream_id)
            )
            """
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
            SELECT tenant_id, namespace, stream_id, source_machine_id,
                   cursor, content_hash, rows_synced, metadata_json, updated_at
            FROM {_SYNC_STATE_TABLE}
            WHERE tenant_id = ? AND namespace = ? AND stream_id = ?
            """,
            (tenant_id, namespace, stream_id),
        )
        if not rows:
            return None
        row = rows[0]
        return SyncWatermark(
            stream_id=str(row["stream_id"]),
            cursor=str(row["cursor"]),
            namespace=str(row["namespace"]),
            tenant_id=str(row["tenant_id"]),
            source_machine_id=str(row["source_machine_id"]),
            content_hash=row["content_hash"],
            rows_synced=int(row["rows_synced"]),
            metadata=json.loads(str(row["metadata_json"])),
            updated_at=str(row["updated_at"]),
        )

    def set_watermark(self, watermark: SyncWatermark) -> bool:
        """Persist watermark only when logical state actually changed."""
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

        with self._backend.transaction() as conn:
            conn.execute(
                f"""
                INSERT INTO {_SYNC_STATE_TABLE}(
                    tenant_id, namespace, stream_id, source_machine_id,
                    cursor, content_hash, rows_synced, metadata_json, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(tenant_id, namespace, stream_id) DO UPDATE SET
                    source_machine_id = excluded.source_machine_id,
                    cursor = excluded.cursor,
                    content_hash = excluded.content_hash,
                    rows_synced = excluded.rows_synced,
                    metadata_json = excluded.metadata_json,
                    updated_at = excluded.updated_at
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
                f"""
                SELECT tenant_id, namespace, stream_id, source_machine_id,
                       cursor, content_hash, rows_synced, metadata_json, updated_at
                FROM {_SYNC_STATE_TABLE}
                WHERE tenant_id = ?
                ORDER BY namespace, stream_id
                """,
                (tenant_id,),
            )
        else:
            rows = self._backend.query(
                f"""
                SELECT tenant_id, namespace, stream_id, source_machine_id,
                       cursor, content_hash, rows_synced, metadata_json, updated_at
                FROM {_SYNC_STATE_TABLE}
                WHERE tenant_id = ? AND namespace = ?
                ORDER BY namespace, stream_id
                """,
                (tenant_id, namespace),
            )
        return [
            SyncWatermark(
                stream_id=str(row["stream_id"]),
                cursor=str(row["cursor"]),
                namespace=str(row["namespace"]),
                tenant_id=str(row["tenant_id"]),
                source_machine_id=str(row["source_machine_id"]),
                content_hash=row["content_hash"],
                rows_synced=int(row["rows_synced"]),
                metadata=json.loads(str(row["metadata_json"])),
                updated_at=str(row["updated_at"]),
            )
            for row in rows
        ]

    def delete_watermark(
        self,
        stream_id: str,
        *,
        namespace: str = "default",
        tenant_id: str = "default",
    ) -> bool:
        with self._backend.transaction() as conn:
            cur = conn.execute(
                f"""
                DELETE FROM {_SYNC_STATE_TABLE}
                WHERE tenant_id = ? AND namespace = ? AND stream_id = ?
                """,
                (tenant_id, namespace, stream_id),
            )
            removed = cur.rowcount > 0
        if removed:
            self.write_count += 1
        return removed
