"""Tests for SQLiteJobQueue leases/backoff/DLQ, POSIX FileLock, and CircuitBreaker."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from norma.core.errors import CircuitOpenError, LockAcquisitionError
from norma.jobs import CircuitBreaker, FileLock, SQLiteJobQueue
from norma.storage import SQLiteBackend


class _ManualClock:
    def __init__(self, start: float = 1000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class TestJobsQueueLockAndBreaker(unittest.TestCase):
    def test_job_queue_dedup_lease_heartbeat_ack_and_backoff_dlq(self) -> None:
        clock = _ManualClock(1000.0)
        with SQLiteBackend(":memory:") as db:
            q = SQLiteJobQueue(db, clock=clock)

            # Enqueue with dedup_key returns the same active job on duplicate enqueue.
            j1 = q.enqueue("ingest", {"doc": 1}, max_attempts=2, dedup_key="doc:1")
            j1_dup = q.enqueue("ingest", {"doc": 1}, max_attempts=2, dedup_key="doc:1")
            self.assertEqual(j1.job_id, j1_dup.job_id)

            leased = q.lease("ingest", worker_id="w1", lease_seconds=10.0)
            assert leased is not None
            self.assertEqual(leased.job_id, j1.job_id)
            self.assertEqual(leased.attempts, 1)

            # Another worker cannot claim an actively leased job or ack it.
            self.assertIsNone(q.lease("ingest", worker_id="w2", lease_seconds=10.0))
            self.assertFalse(q.ack(j1.job_id, worker_id="w2"))
            self.assertFalse(q.heartbeat(j1.job_id, worker_id="w2", extend_seconds=20.0))

            # Owner heartbeat extends lease cleanly.
            clock.advance(5.0)
            self.assertTrue(q.heartbeat(j1.job_id, worker_id="w1", extend_seconds=20.0))
            self.assertIsNone(q.lease("ingest", worker_id="w2", lease_seconds=10.0))

            # First nack schedules retry cooldown (base_backoff_s=5.0).
            failed1 = q.nack(j1.job_id, worker_id="w1", error="timeout", base_backoff_s=5.0)
            self.assertEqual(failed1.status, "pending")
            self.assertEqual(failed1.available_at, clock.now + 5.0)
            # Not due before cooldown elapses.
            self.assertIsNone(q.lease("ingest", worker_id="w2", lease_seconds=10.0))

            clock.advance(5.0)
            leased2 = q.lease("ingest", worker_id="w2", lease_seconds=10.0)
            assert leased2 is not None
            self.assertEqual(leased2.attempts, 2)

            # Second failure hits max_attempts=2 -> transitions to dead-letter.
            dead = q.nack(j1.job_id, worker_id="w2", error="fatal", base_backoff_s=5.0)
            self.assertEqual(dead.status, "dead")
            self.assertEqual(dead.last_error, "fatal")
            self.assertEqual(
                q.stats(queue="ingest"), {"pending": 0, "leased": 0, "done": 0, "dead": 1}
            )

            # Expired lease is reclaimed by another worker and acked to done.
            j2 = q.enqueue("ingest", {"doc": 2}, max_attempts=3)
            claim_a = q.lease("ingest", worker_id="w1", lease_seconds=10.0)
            assert claim_a is not None
            clock.advance(11.0)
            claim_b = q.lease("ingest", worker_id="w2", lease_seconds=10.0)
            assert claim_b is not None
            self.assertEqual(claim_b.job_id, j2.job_id)
            self.assertEqual(claim_b.attempts, 2)
            self.assertTrue(q.ack(j2.job_id, worker_id="w2"))
            self.assertEqual(q.stats(queue="ingest")["done"], 1)

    def test_file_lock_excludes_second_holder_and_preserves_inode(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            lock_path = Path(tmp) / "refresh.lock"
            with FileLock(lock_path, timeout=0.0) as held:
                self.assertTrue(held.is_locked)
                held.write_pid(12345)
                self.assertEqual(lock_path.read_text(encoding="ascii").strip(), "12345")
                inode_during = lock_path.stat().st_ino
                with self.assertRaises(LockAcquisitionError):
                    FileLock(lock_path, timeout=0.0).acquire()
            self.assertFalse(held.is_locked)
            with self.assertRaises(ValueError):
                held.write_pid()
            # Lockfile inode must remain intact after release (never unlinked).
            self.assertTrue(lock_path.is_file())
            self.assertEqual(lock_path.stat().st_ino, inode_during)
            # Re-acquiring succeeds immediately.
            with FileLock(lock_path, timeout=0.0):
                pass

    def test_circuit_breaker_lifecycle(self) -> None:
        clock = _ManualClock(0.0)
        cb = CircuitBreaker(
            "upstream",
            failure_threshold=2,
            recovery_timeout_s=10.0,
            clock=clock,
        )
        self.assertEqual(cb.state, "closed")

        for _ in range(2):
            with self.assertRaises(RuntimeError):
                cb.call(self._boom)
        self.assertEqual(cb.state, "open")
        self.assertEqual(cb.consecutive_failures, 2)
        snap = cb.snapshot()
        self.assertEqual(snap["state"], "open")
        self.assertEqual(snap["failure_count"], 2)
        self.assertEqual(snap["failure_threshold"], 2)
        self.assertEqual(snap["recovery_timeout_s"], 10.0)

        with self.assertRaises(CircuitOpenError):
            cb.call(lambda: "blocked")

        # After recovery timeout, enters half_open; failed probe re-opens immediately.
        clock.advance(10.0)
        self.assertEqual(cb.state, "half_open")
        with self.assertRaises(RuntimeError):
            cb.call(self._boom)
        self.assertEqual(cb.state, "open")
        self.assertEqual(cb.consecutive_failures, 3)

        # After another recovery timeout, successful probe closes the breaker.
        clock.advance(10.0)
        self.assertEqual(cb.call(lambda: "recovered"), "recovered")
        self.assertEqual(cb.state, "closed")

    def test_circuit_breaker_async_acall_and_aguard(self) -> None:
        import asyncio

        clock = _ManualClock(0.0)
        cb = CircuitBreaker(
            name="async-api", failure_threshold=1, recovery_timeout_s=5.0, clock=clock
        )

        async def _fail() -> str:
            raise RuntimeError("boom")

        async def _ok() -> str:
            return "async-ok"

        async def _run() -> None:
            with self.assertRaises(RuntimeError):
                await cb.acall(_fail)
            self.assertEqual(cb.state, "open")
            with self.assertRaises(CircuitOpenError):
                await cb.acall(_ok)
            clock.advance(5.0)
            self.assertEqual(await cb.acall(_ok), "async-ok")
            self.assertEqual(cb.state, "closed")

        asyncio.run(_run())

    @staticmethod
    def _boom() -> None:
        raise RuntimeError("upstream down")


if __name__ == "__main__":
    unittest.main()
