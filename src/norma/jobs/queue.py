"""Durable SQLite job queue with leases, heartbeats, retry cooldowns, and dead-lettering."""

from __future__ import annotations

import json
import time
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Literal

from norma.storage.sqlite import SQLiteBackend

JobStatus = Literal["pending", "leased", "done", "dead"]
_JOBS_TABLE = "__norma_jobs"


@dataclass(frozen=True, slots=True)
class JobRecord:
    """Durable background job record."""

    job_id: str
    queue: str
    payload: dict[str, Any]
    status: JobStatus
    attempts: int
    max_attempts: int
    available_at: float
    lease_until: float | None
    worker_id: str | None
    dedup_key: str | None
    last_error: str | None
    created_at: float
    updated_at: float


class SQLiteJobQueue:
    """Single-node persistent job queue backed by ``__norma_jobs``.

    Supports atomic leasing, expired-lease reclamation, worker-owned heartbeats,
    idempotent enqueue deduplication, exponential retry cooldowns, and dead-lettering.
    """

    def __init__(
        self,
        backend: SQLiteBackend,
        *,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._backend = backend
        self._clock = clock
        self._ensure_tables()

    def _ensure_tables(self) -> None:
        with self._backend.transaction() as conn:
            conn.execute(
                f"""
                CREATE TABLE IF NOT EXISTS {_JOBS_TABLE} (
                    job_id TEXT PRIMARY KEY,
                    queue TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    status TEXT NOT NULL,
                    attempts INTEGER NOT NULL DEFAULT 0,
                    max_attempts INTEGER NOT NULL DEFAULT 3,
                    available_at REAL NOT NULL,
                    lease_until REAL,
                    worker_id TEXT,
                    dedup_key TEXT,
                    last_error TEXT,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                )
                """
            )
            conn.execute(
                f"""
                CREATE INDEX IF NOT EXISTS idx_norma_jobs_poll
                ON {_JOBS_TABLE}(queue, status, available_at)
                """
            )
            conn.execute(
                f"""
                CREATE INDEX IF NOT EXISTS idx_norma_jobs_dedup
                ON {_JOBS_TABLE}(queue, dedup_key)
                """
            )

    @staticmethod
    def _row_to_job(row: Mapping[str, Any]) -> JobRecord:
        return JobRecord(
            job_id=str(row["job_id"]),
            queue=str(row["queue"]),
            payload=json.loads(str(row["payload_json"])),
            status=row["status"],
            attempts=int(row["attempts"]),
            max_attempts=int(row["max_attempts"]),
            available_at=float(row["available_at"]),
            lease_until=float(row["lease_until"]) if row["lease_until"] is not None else None,
            worker_id=str(row["worker_id"]) if row["worker_id"] is not None else None,
            dedup_key=str(row["dedup_key"]) if row["dedup_key"] is not None else None,
            last_error=str(row["last_error"]) if row["last_error"] is not None else None,
            created_at=float(row["created_at"]),
            updated_at=float(row["updated_at"]),
        )

    def get(self, job_id: str) -> JobRecord | None:
        """Fetch a job record by ID."""
        rows = self._backend.query(
            f"SELECT * FROM {_JOBS_TABLE} WHERE job_id = ?",
            (job_id,),
        )
        return self._row_to_job(rows[0]) if rows else None

    def enqueue(
        self,
        queue: str,
        payload: Mapping[str, Any],
        *,
        job_id: str | None = None,
        max_attempts: int = 3,
        delay_seconds: float = 0.0,
        dedup_key: str | None = None,
    ) -> JobRecord:
        """Enqueue a job; if an active job shares ``dedup_key``, return it unchanged."""
        if not queue.strip():
            raise ValueError("queue name must be non-empty")
        if max_attempts < 1:
            raise ValueError("max_attempts must be >= 1")
        if delay_seconds < 0:
            raise ValueError("delay_seconds must be >= 0")

        now = self._clock()
        with self._backend.transaction() as conn:
            if dedup_key is not None:
                existing = conn.execute(
                    f"""
                    SELECT * FROM {_JOBS_TABLE}
                    WHERE queue = ? AND dedup_key = ? AND status IN ('pending', 'leased')
                    LIMIT 1
                    """,
                    (queue, dedup_key),
                ).fetchone()
                if existing is not None:
                    return self._row_to_job(dict(existing))

            jid = job_id or f"job-{uuid.uuid4().hex[:12]}"
            encoded = json.dumps(dict(payload), sort_keys=True, ensure_ascii=False)
            conn.execute(
                f"""
                INSERT INTO {_JOBS_TABLE}(
                    job_id, queue, payload_json, status, attempts, max_attempts,
                    available_at, lease_until, worker_id, dedup_key, last_error,
                    created_at, updated_at
                ) VALUES (?, ?, ?, 'pending', 0, ?, ?, NULL, NULL, ?, NULL, ?, ?)
                """,
                (jid, queue, encoded, max_attempts, now + delay_seconds, dedup_key, now, now),
            )
            row = conn.execute(f"SELECT * FROM {_JOBS_TABLE} WHERE job_id = ?", (jid,)).fetchone()
            assert row is not None
            return self._row_to_job(dict(row))

    def lease(
        self,
        queue: str,
        *,
        worker_id: str,
        lease_seconds: float = 30.0,
    ) -> JobRecord | None:
        """Atomically claim the next due pending job or reclaim an expired lease."""
        if not worker_id.strip():
            raise ValueError("worker_id must be non-empty")
        if lease_seconds <= 0:
            raise ValueError("lease_seconds must be > 0")

        now = self._clock()
        with self._backend.transaction() as conn:
            while True:
                row = conn.execute(
                    f"""
                    SELECT * FROM {_JOBS_TABLE}
                    WHERE queue = ?
                      AND (
                        (status = 'pending' AND available_at <= ?)
                        OR (status = 'leased' AND lease_until IS NOT NULL AND lease_until <= ?)
                      )
                    ORDER BY available_at ASC, created_at ASC, job_id ASC
                    LIMIT 1
                    """,
                    (queue, now, now),
                ).fetchone()
                if row is None:
                    return None

                job_id = str(row["job_id"])
                next_attempts = int(row["attempts"]) + 1
                if next_attempts > int(row["max_attempts"]):
                    conn.execute(
                        f"""
                        UPDATE {_JOBS_TABLE}
                        SET status = 'dead',
                            lease_until = NULL,
                            worker_id = NULL,
                            last_error = COALESCE(last_error, 'lease expired past max_attempts'),
                            updated_at = ?
                        WHERE job_id = ?
                        """,
                        (now, job_id),
                    )
                    continue

                conn.execute(
                    f"""
                    UPDATE {_JOBS_TABLE}
                    SET status = 'leased',
                        attempts = ?,
                        worker_id = ?,
                        lease_until = ?,
                        updated_at = ?
                    WHERE job_id = ?
                    """,
                    (next_attempts, worker_id, now + lease_seconds, now, job_id),
                )
                updated = conn.execute(
                    f"SELECT * FROM {_JOBS_TABLE} WHERE job_id = ?",
                    (job_id,),
                ).fetchone()
                assert updated is not None
                return self._row_to_job(dict(updated))

    def heartbeat(
        self,
        job_id: str,
        *,
        worker_id: str,
        extend_seconds: float = 30.0,
    ) -> bool:
        """Extend the lease for ``job_id`` if still owned by ``worker_id``."""
        if extend_seconds <= 0:
            raise ValueError("extend_seconds must be > 0")
        now = self._clock()
        with self._backend.transaction() as conn:
            cur = conn.execute(
                f"""
                UPDATE {_JOBS_TABLE}
                SET lease_until = ?, updated_at = ?
                WHERE job_id = ? AND status = 'leased' AND worker_id = ?
                """,
                (now + extend_seconds, now, job_id, worker_id),
            )
            return cur.rowcount > 0

    def ack(self, job_id: str, *, worker_id: str) -> bool:
        """Mark a leased job complete if still owned by ``worker_id``."""
        now = self._clock()
        with self._backend.transaction() as conn:
            cur = conn.execute(
                f"""
                UPDATE {_JOBS_TABLE}
                SET status = 'done', lease_until = NULL, updated_at = ?
                WHERE job_id = ? AND status = 'leased' AND worker_id = ?
                """,
                (now, job_id, worker_id),
            )
            return cur.rowcount > 0

    def nack(
        self,
        job_id: str,
        *,
        worker_id: str,
        error: str,
        base_backoff_s: float = 1.0,
        max_backoff_s: float = 60.0,
    ) -> JobRecord:
        """Fail a leased job with exponential retry cooldown or transition to ``dead``."""
        now = self._clock()
        with self._backend.transaction() as conn:
            row = conn.execute(
                f"""
                SELECT * FROM {_JOBS_TABLE}
                WHERE job_id = ? AND status = 'leased' AND worker_id = ?
                """,
                (job_id, worker_id),
            ).fetchone()
            if row is None:
                raise KeyError(f"job '{job_id}' is not currently leased by '{worker_id}'")

            attempts = int(row["attempts"])
            max_attempts = int(row["max_attempts"])
            if attempts >= max_attempts:
                new_status = "dead"
                next_available = float(row["available_at"])
            else:
                new_status = "pending"
                backoff = min(max_backoff_s, base_backoff_s * (2 ** max(0, attempts - 1)))
                next_available = now + max(0.0, backoff)

            conn.execute(
                f"""
                UPDATE {_JOBS_TABLE}
                SET status = ?,
                    available_at = ?,
                    lease_until = NULL,
                    worker_id = NULL,
                    last_error = ?,
                    updated_at = ?
                WHERE job_id = ?
                """,
                (new_status, next_available, error, now, job_id),
            )
            updated = conn.execute(
                f"SELECT * FROM {_JOBS_TABLE} WHERE job_id = ?",
                (job_id,),
            ).fetchone()
            assert updated is not None
            return self._row_to_job(dict(updated))

    def stats(self, *, queue: str | None = None) -> dict[str, int]:
        """Return job counts grouped by status."""
        counts = {"pending": 0, "leased": 0, "done": 0, "dead": 0}
        if queue is None:
            rows = self._backend.query(
                f"SELECT status, COUNT(*) AS n FROM {_JOBS_TABLE} GROUP BY status"
            )
        else:
            rows = self._backend.query(
                f"""
                SELECT status, COUNT(*) AS n FROM {_JOBS_TABLE}
                WHERE queue = ? GROUP BY status
                """,
                (queue,),
            )
        for row in rows:
            status = str(row["status"])
            if status in counts:
                counts[status] = int(row["n"])
        return counts
