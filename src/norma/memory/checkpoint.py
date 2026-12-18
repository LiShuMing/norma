"""Short-term thread execution checkpoint store."""

from __future__ import annotations

import json

from norma.core.types import CheckpointRecord
from norma.storage.sqlite import SQLiteBackend

_CHECKPOINTS_TABLE = "__norma_checkpoints"


class SQLiteCheckpointStore:
    """Durable per-thread checkpoint history backed by ``__norma_checkpoints``."""

    def __init__(self, backend: SQLiteBackend) -> None:
        self._backend = backend
        self._ensure_table()

    def _ensure_table(self) -> None:
        self._backend.execute(
            f"""
            CREATE TABLE IF NOT EXISTS {_CHECKPOINTS_TABLE} (
                tenant_id TEXT NOT NULL,
                namespace TEXT NOT NULL,
                thread_id TEXT NOT NULL,
                checkpoint_id TEXT NOT NULL,
                step INTEGER NOT NULL,
                parent_id TEXT,
                state_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                PRIMARY KEY (tenant_id, namespace, thread_id, checkpoint_id)
            )
            """
        )
        self._backend.execute(
            f"""
            CREATE INDEX IF NOT EXISTS idx_norma_ckpt_thread_step
            ON {_CHECKPOINTS_TABLE}(tenant_id, namespace, thread_id, step DESC)
            """
        )

    def put(self, checkpoint: CheckpointRecord) -> None:
        """Persist a checkpoint step."""
        with self._backend.transaction() as conn:
            conn.execute(
                f"""
                INSERT INTO {_CHECKPOINTS_TABLE}(
                    tenant_id, namespace, thread_id, checkpoint_id,
                    step, parent_id, state_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(tenant_id, namespace, thread_id, checkpoint_id) DO UPDATE SET
                    step = excluded.step,
                    parent_id = excluded.parent_id,
                    state_json = excluded.state_json,
                    created_at = excluded.created_at
                """,
                (
                    checkpoint.tenant_id,
                    checkpoint.namespace,
                    checkpoint.thread_id,
                    checkpoint.checkpoint_id,
                    checkpoint.step,
                    checkpoint.parent_id,
                    json.dumps(checkpoint.state, sort_keys=True, ensure_ascii=False),
                    checkpoint.created_at,
                ),
            )

    def latest(
        self,
        thread_id: str,
        *,
        namespace: str = "default",
        tenant_id: str = "default",
    ) -> CheckpointRecord | None:
        """Return the highest-step checkpoint for ``thread_id``."""
        rows = self._backend.query(
            f"""
            SELECT * FROM {_CHECKPOINTS_TABLE}
            WHERE tenant_id = ? AND namespace = ? AND thread_id = ?
            ORDER BY step DESC, created_at DESC
            LIMIT 1
            """,
            (tenant_id, namespace, thread_id),
        )
        return self._row_to_checkpoint(rows[0]) if rows else None

    def history(
        self,
        thread_id: str,
        *,
        namespace: str = "default",
        tenant_id: str = "default",
        limit: int = 50,
    ) -> list[CheckpointRecord]:
        """Return checkpoints for ``thread_id`` ordered newest step first."""
        rows = self._backend.query(
            f"""
            SELECT * FROM {_CHECKPOINTS_TABLE}
            WHERE tenant_id = ? AND namespace = ? AND thread_id = ?
            ORDER BY step DESC, created_at DESC
            LIMIT ?
            """,
            (tenant_id, namespace, thread_id, limit),
        )
        return [self._row_to_checkpoint(row) for row in rows]

    def prune_before_step(
        self,
        thread_id: str,
        step: int,
        *,
        namespace: str = "default",
        tenant_id: str = "default",
    ) -> int:
        """Delete checkpoints strictly older than ``step``; return rows removed."""
        with self._backend.transaction() as conn:
            cur = conn.execute(
                f"""
                DELETE FROM {_CHECKPOINTS_TABLE}
                WHERE tenant_id = ? AND namespace = ? AND thread_id = ? AND step < ?
                """,
                (tenant_id, namespace, thread_id, step),
            )
            return int(cur.rowcount)

    @staticmethod
    def _row_to_checkpoint(row: dict[str, object]) -> CheckpointRecord:
        return CheckpointRecord(
            checkpoint_id=str(row["checkpoint_id"]),
            thread_id=str(row["thread_id"]),
            step=int(row["step"]),  # type: ignore[arg-type]
            state=json.loads(str(row["state_json"])),
            parent_id=str(row["parent_id"]) if row["parent_id"] is not None else None,
            namespace=str(row["namespace"]),
            tenant_id=str(row["tenant_id"]),
            created_at=str(row["created_at"]),
        )
