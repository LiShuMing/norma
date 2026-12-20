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

    def test_circuit_breaker_releases_half_open_probe_on_cancelled_and_base_exception(
        self,
    ) -> None:
        import asyncio

        clock = _ManualClock(0.0)
        cb = CircuitBreaker(
            name="cancel-probe",
            failure_threshold=1,
            recovery_timeout_s=5.0,
            half_open_max_calls=1,
            clock=clock,
        )

        with self.assertRaises(ValueError):
            CircuitBreaker(recovery_timeout_s=float("nan"))

        # BaseException while closed does not count as a failure or open the breaker.
        with self.assertRaises(KeyboardInterrupt), cb.guard():
            raise KeyboardInterrupt("user interrupt")
        self.assertEqual(cb.state, "closed")
        self.assertEqual(cb.consecutive_failures, 0)

        # Trip open, advance into half_open, then abort sync probe with BaseException.
        with self.assertRaises(RuntimeError):
            cb.call(self._boom)
        self.assertEqual(cb.state, "open")
        clock.advance(5.0)
        self.assertEqual(cb.state, "half_open")

        with self.assertRaises(KeyboardInterrupt), cb.guard():
            raise KeyboardInterrupt("cancelled sync probe")
        self.assertEqual(cb.state, "half_open")
        self.assertEqual(cb.consecutive_failures, 1)
        # Slot was released: next probe must succeed and close the breaker.
        self.assertEqual(cb.call(lambda: "sync-ok"), "sync-ok")
        self.assertEqual(cb.state, "closed")

        # Now test asyncio.CancelledError during async half_open probe.
        async def _run_async() -> None:
            with self.assertRaises(RuntimeError):
                await cb.acall(self._aboom)
            self.assertEqual(cb.state, "open")
            clock.advance(5.0)
            self.assertEqual(cb.state, "half_open")

            started = asyncio.Event()

            async def _slow_probe() -> str:
                async with cb.aguard():
                    started.set()
                    await asyncio.sleep(60.0)
                    return "never"

            task = asyncio.create_task(_slow_probe())
            await started.wait()
            # While probe is in flight, a second caller is rejected.
            with self.assertRaises(CircuitOpenError):
                async with cb.aguard():
                    pass

            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task

            # Probe slot must be released and state preserved as half_open.
            self.assertEqual(cb.state, "half_open")
            self.assertEqual(cb.consecutive_failures, 1)

            async def _ok() -> str:
                return "recovered-after-cancel"

            self.assertEqual(await cb.acall(_ok), "recovered-after-cancel")
            self.assertEqual(cb.state, "closed")

        asyncio.run(_run_async())

    def test_circuit_breaker_half_open_concurrency_and_stale_epoch_isolation(self) -> None:
        import asyncio
        import threading

        clock = _ManualClock(0.0)
        cb = CircuitBreaker(
            name="epoch-probe",
            failure_threshold=1,
            recovery_timeout_s=5.0,
            half_open_max_calls=2,
            clock=clock,
        )

        async def _run_epoch_test() -> None:
            with self.assertRaises(RuntimeError):
                await cb.acall(self._aboom)
            clock.advance(5.0)
            self.assertEqual(cb.state, "half_open")

            p1_entered = asyncio.Event()
            p1_release = asyncio.Event()

            async def _stale_probe() -> None:
                async with cb.aguard():
                    p1_entered.set()
                    await p1_release.wait()

            # Epoch 1: Probe 1 holds 1/2 slots; Probe 2 fails and re-opens the breaker.
            t1 = asyncio.create_task(_stale_probe())
            await p1_entered.wait()
            with self.assertRaises(RuntimeError):
                await cb.acall(self._aboom)
            self.assertEqual(cb.state, "open")

            # Advance to Epoch 2 and occupy both half_open slots with fresh probes.
            clock.advance(5.0)
            self.assertEqual(cb.state, "half_open")
            p2_entered = asyncio.Event()
            p3_entered = asyncio.Event()
            finish_fresh = asyncio.Event()

            async def _fresh_probe(ev: asyncio.Event) -> str:
                async with cb.aguard():
                    ev.set()
                    await finish_fresh.wait()
                    return "ok"

            t2 = asyncio.create_task(_fresh_probe(p2_entered))
            t3 = asyncio.create_task(_fresh_probe(p3_entered))
            await p2_entered.wait()
            await p3_entered.wait()

            # Cancel stale Epoch 1 probe: it must NOT decrement Epoch 2's in-flight count.
            t1.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await t1

            with self.assertRaises(CircuitOpenError):
                async with cb.aguard():
                    pass

            # Cancelling one fresh Epoch 2 probe frees exactly 1 slot.
            t2.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await t2

            async def _third_probe() -> str:
                return "slot-freed"

            self.assertEqual(await cb.acall(_third_probe), "slot-freed")
            self.assertEqual(cb.state, "closed")
            finish_fresh.set()
            self.assertEqual(await t3, "ok")

        asyncio.run(_run_epoch_test())

        # Multi-threaded stress check for lock consistency.
        threaded_cb = CircuitBreaker(
            name="threaded", failure_threshold=50, recovery_timeout_s=1.0, clock=clock
        )
        errors: list[Exception] = []

        def _worker() -> None:
            try:
                for _ in range(25):
                    threaded_cb.call(lambda: 1)
            except Exception as exc:  # pragma: no cover
                errors.append(exc)

        threads = [threading.Thread(target=_worker) for _ in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(errors, [])
        self.assertEqual(threaded_cb.state, "closed")

    def test_job_queue_lease_skips_expired_dead_letter_to_claim_next_due_job(self) -> None:
        clock = _ManualClock(1000.0)
        with SQLiteBackend(":memory:") as db:
            q = SQLiteJobQueue(db, clock=clock)
            j1 = q.enqueue("ingest", {"doc": 1}, job_id="job-1", max_attempts=1)
            clock.advance(1.0)
            j2 = q.enqueue("ingest", {"doc": 2}, job_id="job-2", max_attempts=2)

            leased1 = q.lease("ingest", worker_id="w1", lease_seconds=5.0)
            assert leased1 is not None
            self.assertEqual(leased1.job_id, j1.job_id)

            # After j1's lease expires past max_attempts, a single lease() call must
            # dead-letter j1 and immediately claim j2 instead of returning None.
            clock.advance(6.0)
            leased2 = q.lease("ingest", worker_id="w2", lease_seconds=10.0)
            assert leased2 is not None
            self.assertEqual(leased2.job_id, j2.job_id)

            j1_after = q.get(j1.job_id)
            assert j1_after is not None
            self.assertEqual(j1_after.status, "dead")

    @staticmethod
    def _boom() -> None:
        raise RuntimeError("upstream down")

    @staticmethod
    async def _aboom() -> str:
        raise RuntimeError("async upstream down")


if __name__ == "__main__":
    unittest.main()
