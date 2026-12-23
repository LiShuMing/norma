"""SQLite-backed durable watermark store with zero-write no-op idempotency."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from typing import Any, Literal

from norma.core.errors import SyncConflictError
from norma.core.types import SyncWatermark
from norma.storage.sqlite import SQLiteBackend

_SYNC_STATE_TABLE = "__norma_sync_state"
_INT_CURSOR_RE = re.compile(r"^-?[0-9]+$")


def compare_cursors(
    a: str,
    b: str,
    *,
    order: Literal["auto", "lexicographic", "int"] = "auto",
    cursor_key: Callable[[str], Any] | None = None,
) -> int:
    """Compare two string cursors and return ``-1``, ``0``, or ``1``.

    In ``"auto"`` mode, base-10 signed integer strings are compared numerically when both
    operands represent integers, falling back to lexicographic ordering otherwise.
    """
    if cursor_key is not None:
        ka = cursor_key(a)
        kb = cursor_key(b)
        return -1 if ka < kb else (1 if ka > kb else 0)
    if order == "int":
        if not _INT_CURSOR_RE.match(a) or not _INT_CURSOR_RE.match(b):
            raise ValueError(f"non-integer cursor in 'int' order mode: {a!r}, {b!r}")
        ia, ib = int(a), int(b)
        return -1 if ia < ib else (1 if ia > ib else 0)
    if order == "lexicographic":
        return -1 if a < b else (1 if a > b else 0)
    if order != "auto":
        raise ValueError(f"unsupported cursor order mode: {order!r}")
    if _INT_CURSOR_RE.match(a) and _INT_CURSOR_RE.match(b):
        ia, ib = int(a), int(b)
        return -1 if ia < ib else (1 if ia > ib else 0)
    return -1 if a < b else (1 if a > b else 0)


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
        """Persist watermark atomically only when logical state actually changed.

        Rejects monotonic cursor regressions with :class:`SyncConflictError`.
        """
        metadata_json = json.dumps(watermark.metadata, sort_keys=True, ensure_ascii=False)
        with self._backend.transaction() as conn:
            row = conn.execute(
                f"""
                SELECT tenant_id, namespace, stream_id, source_machine_id,
                       cursor, content_hash, rows_synced, metadata_json, updated_at
                FROM {_SYNC_STATE_TABLE}
                WHERE tenant_id = ? AND namespace = ? AND stream_id = ?
                """,
                (watermark.tenant_id, watermark.namespace, watermark.stream_id),
            ).fetchone()
            if row is not None:
                existing_cursor = str(row["cursor"])
                existing_meta_json = json.dumps(
                    json.loads(str(row["metadata_json"])),
                    sort_keys=True,
                    ensure_ascii=False,
                )
                if (
                    existing_cursor == watermark.cursor
                    and row["content_hash"] == watermark.content_hash
                    and int(row["rows_synced"]) == watermark.rows_synced
                    and str(row["source_machine_id"]) == watermark.source_machine_id
                    and existing_meta_json == metadata_json
                ):
                    return False
                if compare_cursors(watermark.cursor, existing_cursor) < 0:
                    raise SyncConflictError(
                        f"watermark cursor regressed for stream '{watermark.stream_id}': "
                        f"{watermark.cursor!r} < {existing_cursor!r}"
                    )
            conn.execute(
                f"""
                INSERT OR REPLACE INTO {_SYNC_STATE_TABLE}(
                    tenant_id, namespace, stream_id, source_machine_id,
                    cursor, content_hash, rows_synced, metadata_json, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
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
