"""Regression tests for CircuitBreaker, SQLiteJobQueue, FileLock, BoundedPoller, and MCPGuard."""

from __future__ import annotations

import asyncio
import contextlib
import json
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from typing import Any

from norma.core.errors import CircuitOpenError, GuardrailViolationError, LockAcquisitionError
from norma.jobs import CircuitBreaker, FileLock, SQLiteJobQueue
from norma.runtime import BoundedPoller, MCPGuardrail, MCPGuardrailPolicy
from norma.storage import SQLiteBackend


class _ManualClock:
    def __init__(self, start: float = 0.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class TestCircuitBreakerRegressions(unittest.TestCase):
    """Bug 1 (epoch fencing) & Bug 27 (finite recovery_timeout_s)."""

    def test_stale_failure_after_reset_does_not_corrupt_new_epoch(self) -> None:
        clock = _ManualClock(0.0)
        cb = CircuitBreaker("svc", failure_threshold=1, recovery_timeout_s=30.0, clock=clock)

        async def _run() -> None:
            entered = asyncio.Event()
            proceed = asyncio.Event()

            async def _stale_fail() -> None:
                entered.set()
                await proceed.wait()
                raise RuntimeError("stale boom")

            task = asyncio.create_task(cb.acall(_stale_fail))
            await entered.wait()
            cb.reset()
            proceed.set()
            with self.assertRaises(RuntimeError):
                await task

            self.assertEqual(cb.state, "closed")
            self.assertEqual(cb.consecutive_failures, 0)
            self.assertEqual(cb.call(lambda: "fresh-ok"), "fresh-ok")

        asyncio.run(_run())

    def test_stale_closed_success_does_not_close_open_breaker(self) -> None:
        clock = _ManualClock(0.0)
        cb = CircuitBreaker("svc", failure_threshold=2, recovery_timeout_s=30.0, clock=clock)

        async def _run() -> None:
            entered = asyncio.Event()
            finish = asyncio.Event()

            async def _slow_ok() -> str:
                entered.set()
                await finish.wait()
                return "late-ok"

            slow_task = asyncio.create_task(cb.acall(_slow_ok))
            await entered.wait()

            for _ in range(2):
                with self.assertRaises(RuntimeError):
                    cb.call(self._boom)
            self.assertEqual(cb.state, "open")

            finish.set()
            self.assertEqual(await slow_task, "late-ok")
            # Stale success from earlier closed epoch must NOT close the open breaker.
            self.assertEqual(cb.state, "open")
            with self.assertRaises(CircuitOpenError):
                cb.call(lambda: "blocked")

        asyncio.run(_run())

    def test_stale_closed_failure_does_not_stretch_cooldown_or_trip_half_open(self) -> None:
        clock = _ManualClock(0.0)
        cb = CircuitBreaker("svc", failure_threshold=1, recovery_timeout_s=10.0, clock=clock)

        async def _run() -> None:
            entered1 = asyncio.Event()
            finish1 = asyncio.Event()
            entered2 = asyncio.Event()
            finish2 = asyncio.Event()

            async def _slow_fail(ev_in: asyncio.Event, ev_go: asyncio.Event) -> None:
                ev_in.set()
                await ev_go.wait()
                raise RuntimeError("stale fail")

            t1 = asyncio.create_task(cb.acall(_slow_fail, entered1, finish1))
            t2 = asyncio.create_task(cb.acall(_slow_fail, entered2, finish2))
            await entered1.wait()
            await entered2.wait()

            # Trip breaker at t=0.
            with self.assertRaises(RuntimeError):
                cb.call(self._boom)
            self.assertEqual(cb.state, "open")

            # At t=9, stale failure t1 finishes; must NOT overwrite opened_at to t=9.
            clock.advance(9.0)
            finish1.set()
            with self.assertRaises(RuntimeError):
                await t1

            # At t=10, breaker must transition to half_open on schedule.
            clock.advance(1.0)
            self.assertEqual(cb.state, "half_open")

            # Stale failure t2 finishes while half_open; must NOT trip half_open back to open.
            finish2.set()
            with self.assertRaises(RuntimeError):
                await t2
            self.assertEqual(cb.state, "half_open")
            self.assertEqual(cb.call(lambda: "recovered"), "recovered")
            self.assertEqual(cb.state, "closed")

        asyncio.run(_run())

    def test_stale_half_open_probe_cannot_close_or_reopen_newer_half_open_epoch(self) -> None:
        clock = _ManualClock(0.0)
        cb = CircuitBreaker(
            "svc",
            failure_threshold=1,
            recovery_timeout_s=5.0,
            half_open_max_calls=2,
            clock=clock,
        )

        async def _run() -> None:
            with self.assertRaises(RuntimeError):
                cb.call(self._boom)
            clock.advance(5.0)
            self.assertEqual(cb.state, "half_open")

            p1_in = asyncio.Event()
            p1_go = asyncio.Event()

            async def _stale_probe() -> str:
                p1_in.set()
                await p1_go.wait()
                return "epoch1-ok"

            t1 = asyncio.create_task(cb.acall(_stale_probe))
            await p1_in.wait()

            # Second probe in epoch 1 fails -> re-opens breaker.
            with self.assertRaises(RuntimeError):
                cb.call(self._boom)
            self.assertEqual(cb.state, "open")

            # Advance into epoch 2 half_open.
            clock.advance(5.0)
            self.assertEqual(cb.state, "half_open")

            # Stale epoch 1 probe now succeeds -> must NOT close epoch 2.
            p1_go.set()
            self.assertEqual(await t1, "epoch1-ok")
            self.assertEqual(cb.state, "half_open")

        asyncio.run(_run())

    def test_non_finite_recovery_timeout_rejected(self) -> None:
        for bad in (float("inf"), float("-inf"), float("nan"), -0.1):
            with self.assertRaises(ValueError):
                CircuitBreaker("bad", recovery_timeout_s=bad)

        cb = CircuitBreaker("ok", recovery_timeout_s=1.5)
        self.assertTrue(json.dumps(cb.snapshot(), allow_nan=False))

    @staticmethod
    def _boom() -> None:
        raise RuntimeError("boom")


class TestSQLiteJobQueueRegressions(unittest.TestCase):
    """Bug 4 (expired lease & fencing), Bug 5 (dedup expired dead), Bug 27 (NaN/inf/overflow)."""

    def test_expired_lease_rejects_heartbeat_ack_and_nack(self) -> None:
        clock = _ManualClock(0.0)
        with SQLiteBackend(":memory:") as db:
            q = SQLiteJobQueue(db, clock=clock)
            j1 = q.enqueue("ingest", {"doc": 1}, max_attempts=2)
            leased = q.lease("ingest", worker_id="w1", lease_seconds=2.0)
            assert leased is not None
            self.assertIsNotNone(leased.lease_token)

            # Exact expiry boundary now == lease_until -> expired.
            clock.advance(2.0)
            self.assertFalse(q.heartbeat(j1.job_id, worker_id="w1", extend_seconds=5.0))
            self.assertFalse(q.ack(j1.job_id, worker_id="w1"))
            with self.assertRaises(KeyError):
                q.nack(j1.job_id, worker_id="w1", error="late")

            # Worker w2 can cleanly reclaim expired job.
            reclaimed = q.lease("ingest", worker_id="w2", lease_seconds=5.0)
            assert reclaimed is not None
            self.assertEqual(reclaimed.attempts, 2)
            self.assertNotEqual(reclaimed.lease_token, leased.lease_token)

    def test_expired_max_attempts_1_cannot_resurrect_and_dead_letters(self) -> None:
        clock = _ManualClock(0.0)
        with SQLiteBackend(":memory:") as db:
            q = SQLiteJobQueue(db, clock=clock)
            j1 = q.enqueue("ingest", {"doc": 1}, max_attempts=1)
            leased = q.lease("ingest", worker_id="w1", lease_seconds=2.0)
            assert leased is not None

            clock.advance(10.0)
            self.assertFalse(q.heartbeat(j1.job_id, worker_id="w1", extend_seconds=30.0))
            self.assertIsNone(q.lease("ingest", worker_id="w2", lease_seconds=5.0))
            after = q.get(j1.job_id)
            assert after is not None
            self.assertEqual(after.status, "dead")

    def test_lease_token_fences_reused_worker_id_across_attempts(self) -> None:
        clock = _ManualClock(0.0)
        with SQLiteBackend(":memory:") as db:
            q = SQLiteJobQueue(db, clock=clock)
            j1 = q.enqueue("billing", {"id": 1}, max_attempts=3)

            attempt1 = q.lease("billing", worker_id="worker-node-1", lease_seconds=2.0)
            assert attempt1 is not None
            clock.advance(3.0)

            # Same worker_id reclaims as attempt 2 with longer lease.
            attempt2 = q.lease("billing", worker_id="worker-node-1", lease_seconds=30.0)
            assert attempt2 is not None
            self.assertEqual(attempt2.attempts, 2)
            self.assertNotEqual(attempt1.lease_token, attempt2.lease_token)

            # Stale attempt 1 carrying its lease_token cannot heartbeat, ack, or nack attempt 2.
            self.assertFalse(
                q.heartbeat(
                    j1.job_id,
                    worker_id="worker-node-1",
                    extend_seconds=5.0,
                    lease_token=attempt1.lease_token,
                )
            )
            self.assertFalse(
                q.ack(j1.job_id, worker_id="worker-node-1", lease_token=attempt1.lease_token)
            )
            with self.assertRaises(KeyError):
                q.nack(
                    j1.job_id,
                    worker_id="worker-node-1",
                    error="stale",
                    lease_token=attempt1.lease_token,
                )

            # Active attempt 2 still owns its full lease and can heartbeat without shortening.
            self.assertTrue(
                q.heartbeat(
                    j1.job_id,
                    worker_id="worker-node-1",
                    extend_seconds=1.0,
                    lease_token=attempt2.lease_token,
                )
            )
            refreshed = q.get(j1.job_id)
            assert refreshed is not None
            self.assertEqual(refreshed.lease_until, attempt2.lease_until)
            self.assertTrue(
                q.ack(j1.job_id, worker_id="worker-node-1", lease_token=attempt2.lease_token)
            )

    def test_legacy_table_without_lease_token_column_migrates(self) -> None:
        clock = _ManualClock(0.0)
        with SQLiteBackend(":memory:") as db:
            with db.transaction() as conn:
                conn.execute(
                    """
                    CREATE TABLE __norma_jobs (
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
            q = SQLiteJobQueue(db, clock=clock)
            j = q.enqueue("q", {"k": 1})
            leased = q.lease("q", worker_id="w1", lease_seconds=5.0)
            assert leased is not None
            self.assertEqual(leased.job_id, j.job_id)
            self.assertIsNotNone(leased.lease_token)

    def test_dedup_enqueue_dead_letters_expired_exhausted_job(self) -> None:
        clock = _ManualClock(0.0)
        with SQLiteBackend(":memory:") as db:
            q = SQLiteJobQueue(db, clock=clock)
            j1 = q.enqueue(
                "default",
                {"doc": "k1", "rev": 1},
                job_id="j1",
                max_attempts=2,
                dedup_key="k1",
            )
            self.assertIsNotNone(q.lease("default", worker_id="w1", lease_seconds=2.0))
            q.nack("j1", worker_id="w1", error="transient", base_backoff_s=1.0)
            clock.advance(1.0)
            leased2 = q.lease("default", worker_id="w1", lease_seconds=2.0)
            assert leased2 is not None
            self.assertEqual(leased2.attempts, 2)

            # Lease expires with attempts == max_attempts before any lease() sweep.
            clock.advance(2.0)
            j2 = q.enqueue(
                "default",
                {"doc": "k1", "rev": 2},
                job_id="j2",
                max_attempts=2,
                dedup_key="k1",
            )
            self.assertEqual(j2.job_id, "j2")
            self.assertEqual(j2.status, "pending")
            self.assertEqual(j2.payload, {"doc": "k1", "rev": 2})

            j1_after = q.get(j1.job_id)
            assert j1_after is not None
            self.assertEqual(j1_after.status, "dead")

            claimed = q.lease("default", worker_id="w2", lease_seconds=10.0)
            assert claimed is not None
            self.assertEqual(claimed.job_id, "j2")

    def test_dedup_still_preserves_expired_reclaimable_and_unexpired_jobs(self) -> None:
        clock = _ManualClock(0.0)
        with SQLiteBackend(":memory:") as db:
            q = SQLiteJobQueue(db, clock=clock)
            # Reclaimable expired lease (attempts=1 < max_attempts=2) must still deduplicate.
            j1 = q.enqueue("q", {"rev": 1}, job_id="j1", max_attempts=2, dedup_key="k-reclaim")
            self.assertIsNotNone(q.lease("q", worker_id="w1", lease_seconds=2.0))
            clock.advance(5.0)
            dup = q.enqueue("q", {"rev": 2}, job_id="j2", max_attempts=2, dedup_key="k-reclaim")
            self.assertEqual(dup.job_id, j1.job_id)
            reclaimed = q.lease("q", worker_id="w2", lease_seconds=5.0)
            assert reclaimed is not None
            self.assertEqual(reclaimed.job_id, j1.job_id)

            # Unexpired leased job at attempts == max_attempts must still deduplicate.
            dup_active = q.enqueue(
                "q", {"rev": 3}, job_id="j3", max_attempts=2, dedup_key="k-reclaim"
            )
            self.assertEqual(dup_active.job_id, j1.job_id)

    def test_timing_nan_inf_validation_and_high_attempt_backoff_no_overflow(self) -> None:
        clock = _ManualClock(100.0)
        with SQLiteBackend(":memory:") as db:
            q = SQLiteJobQueue(db, clock=clock)
            for bad in (float("nan"), float("inf"), float("-inf"), -1.0):
                with self.assertRaises(ValueError):
                    q.enqueue("q", {"a": 1}, delay_seconds=bad)

            j = q.enqueue("q", {"a": 1}, max_attempts=2000)
            for bad in (float("nan"), float("inf"), float("-inf"), 0.0, -1.0):
                with self.assertRaises(ValueError):
                    q.lease("q", worker_id="w1", lease_seconds=bad)

            leased = q.lease("q", worker_id="w1", lease_seconds=5.0)
            assert leased is not None
            for bad in (float("nan"), float("inf"), float("-inf"), 0.0, -1.0):
                with self.assertRaises(ValueError):
                    q.heartbeat(j.job_id, worker_id="w1", extend_seconds=bad)
            for bad in (float("nan"), float("inf"), float("-inf"), -1.0):
                with self.assertRaises(ValueError):
                    q.nack(j.job_id, worker_id="w1", error="e", base_backoff_s=bad)
                with self.assertRaises(ValueError):
                    q.nack(j.job_id, worker_id="w1", error="e", max_backoff_s=bad)

            # Jump attempts to 1025 via direct state update to test 2**1024 overflow boundary.
            with db.transaction() as conn:
                conn.execute(
                    "UPDATE __norma_jobs SET attempts = 1025 WHERE job_id = ?", (j.job_id,)
                )
            retried = q.nack(
                j.job_id,
                worker_id="w1",
                error="retry-1025",
                base_backoff_s=1.0,
                max_backoff_s=60.0,
            )
            self.assertEqual(retried.status, "pending")
            self.assertEqual(retried.available_at, 160.0)


class TestFileLockRegressions(unittest.TestCase):
    """Bug 11 (re-entrant acquire/release depth tracking)."""

    def test_reentrant_nested_context_keeps_os_lock_until_outer_exit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            lock_path = Path(tmp) / "shared.lock"
            lock = FileLock(lock_path, timeout=0.0)
            with lock:
                outer_fd = lock.fileno()
                with lock:
                    self.assertTrue(lock.is_locked)
                    self.assertEqual(lock.fileno(), outer_fd)
                # After inner exit, outer lock MUST still be held!
                self.assertTrue(lock.is_locked)
                self.assertEqual(lock.fileno(), outer_fd)
                lock.write_pid(99999)
                with self.assertRaises(LockAcquisitionError):
                    FileLock(lock_path, timeout=0.0).acquire()

                # Separate OS subprocess must also be blocked while outer context is active.
                probe = subprocess.run(
                    [
                        sys.executable,
                        "-c",
                        (
                            "import fcntl, os, sys; "
                            "fd = os.open(sys.argv[1], os.O_RDWR); "
                            "fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)"
                        ),
                        str(lock_path),
                    ],
                    capture_output=True,
                    check=False,
                )
                self.assertNotEqual(probe.returncode, 0)

            self.assertFalse(lock.is_locked)
            # Extra release is idempotent and re-acquire works cleanly.
            lock.release()
            with FileLock(lock_path, timeout=0.0) as peer:
                self.assertTrue(peer.is_locked)

    def test_cross_thread_same_instance_does_not_reenter(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            lock = FileLock(Path(tmp) / "thread.lock", timeout=0.0)
            other_err: list[Exception] = []

            def _try_acquire() -> None:
                try:
                    lock.acquire()
                except Exception as exc:
                    other_err.append(exc)

            with lock:
                t = threading.Thread(target=_try_acquire)
                t.start()
                t.join(timeout=5.0)
                self.assertEqual(len(other_err), 1)
                self.assertIsInstance(other_err[0], LockAcquisitionError)
                self.assertTrue(lock.is_locked)

    def test_non_finite_timeout_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            for bad in (float("nan"), float("inf"), -0.1):
                with self.assertRaises(ValueError):
                    FileLock(Path(tmp) / "bad.lock", timeout=bad)


class TestBoundedPollerRegressions(unittest.TestCase):
    """Bug 17 (contention accounting & error streak) & Bug 20 (interruptible stop)."""

    def test_contention_not_counted_as_success_and_preserves_error_streak(self) -> None:
        in_cb = threading.Event()
        release_cb = threading.Event()
        calls = 0

        def _always_fail() -> None:
            nonlocal calls
            calls += 1
            if calls == 2:
                in_cb.set()
                release_cb.wait(timeout=5.0)
            raise RuntimeError(f"fail-{calls}")

        poller = BoundedPoller(
            _always_fail,
            interval_s=0.0,
            max_consecutive_errors=2,
            sleep_fn=lambda _: None,
        )

        # Hold lock via run_once() in background thread while poller.run() contends.
        def _hold_once() -> None:
            with contextlib.suppress(RuntimeError):
                poller.run_once()

        # Tick 1 fails (calls=1), then holder acquires (calls=2) and blocks during tick 2,
        # then tick 2 skips due to contention, then holder exits, then tick 3 fails (calls=3).
        tick_index = 0
        holder_thread: threading.Thread | None = None

        def _coordinated_sleep(_: float) -> None:
            nonlocal tick_index, holder_thread
            tick_index += 1
            if tick_index == 1:
                holder_thread = threading.Thread(target=_hold_once)
                holder_thread.start()
                assert in_cb.wait(timeout=5.0)
            elif tick_index == 2:
                release_cb.set()
                assert holder_thread is not None
                holder_thread.join(timeout=5.0)

        poller = BoundedPoller(
            _always_fail,
            interval_s=0.0,
            max_consecutive_errors=2,
            sleep_fn=_coordinated_sleep,
        )
        summary = poller.run(max_ticks=5)
        self.assertEqual(summary.succeeded, 0)
        self.assertEqual(summary.failed, 2)
        self.assertEqual(summary.skipped, 1)
        self.assertEqual(summary.ticks, 3)
        self.assertTrue(summary.stopped_by_error_limit)

    def test_stop_interrupts_long_sleep_promptly(self) -> None:
        for sleep_fn in (None, time.sleep):
            ran_first = threading.Event()

            def _cb(ev: threading.Event = ran_first) -> None:
                ev.set()

            poller = BoundedPoller(_cb, interval_s=30.0, sleep_fn=sleep_fn)
            worker = threading.Thread(target=poller.run)
            worker.start()
            self.assertTrue(ran_first.wait(timeout=5.0))
            time.sleep(0.02)

            t0 = time.monotonic()
            poller.stop()
            worker.join(timeout=2.0)
            elapsed = time.monotonic() - t0
            self.assertFalse(worker.is_alive())
            self.assertLess(elapsed, 0.5)

    def test_non_finite_interval_rejected(self) -> None:
        for bad in (float("nan"), float("inf"), float("-inf")):
            with self.assertRaises(ValueError):
                BoundedPoller(lambda: None, interval_s=bad)


class TestMCPGuardrailRegressions(unittest.TestCase):
    """Bug 34 (allowed_roots, fail-closed allowlist, mutating variants, bounds, error wrapping)."""

    def test_allowed_roots_enforced_in_check_tool_call(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "workspace"
            workspace.mkdir()
            inside = workspace / "notes.md"
            inside.write_text("ok", encoding="utf-8")

            guard = MCPGuardrail(
                MCPGuardrailPolicy(
                    allowed_tools=frozenset({"read_file"}),
                    allowed_roots=(workspace,),
                )
            )
            # In-root path passes.
            guard.check_tool_call("read_file", {"path": str(inside)})
            guard.check_tool_call("read_file", {"nested": {"file_path": str(inside)}})
            guard.check_tool_call("read_file", {"q": "ok"}, paths=[inside])

            # Out-of-root and traversal paths are blocked.
            for bad_args in (
                {"path": "/etc/passwd"},
                {"path": str(workspace / ".." / "secret.txt")},
                {"filePath": "/etc/hosts"},
                {"nested": {"paths": [str(inside), "/etc/passwd"]}},
            ):
                with self.assertRaises(GuardrailViolationError):
                    guard.check_tool_call("read_file", bad_args)

            with self.assertRaises(GuardrailViolationError):
                guard.check_tool_call("read_file", {"q": "ok"}, paths=["/etc/passwd"])

    def test_default_policy_fails_closed_and_blocks_mutating_variants(self) -> None:
        default_guard = MCPGuardrail()
        for name in (
            "Write",
            "DELETE",
            " write ",
            "write_file",
            "delete_file",
            "update_record",
            "insert_row",
            "execute_sql",
            "fs.writeFile",
            "unlisted_arbitrary_tool",
            "",
            "   ",
        ):
            with self.assertRaises(GuardrailViolationError):
                default_guard.check_tool_call(name, {"target": "x"})

        # Even with allow_unlisted_tools=True, read_only=True blocks all mutating variants.
        permissive_ro = MCPGuardrail(MCPGuardrailPolicy(read_only=True, allow_unlisted_tools=True))
        permissive_ro.check_tool_call("read_file", {"query": "docs"})
        for name in (
            "Write",
            "DELETE",
            " write ",
            "write_file",
            "delete_file",
            "update_record",
            "insert_row",
            "execute_sql",
            "fs.writeFile",
            "db:deleteRecord",
        ):
            with self.assertRaises(GuardrailViolationError):
                permissive_ro.check_tool_call(name, {"target": "x"})

    def test_policy_bounds_validation_and_clamp_limit(self) -> None:
        with self.assertRaises(ValueError):
            MCPGuardrailPolicy(max_result_rows=0)
        with self.assertRaises(ValueError):
            MCPGuardrailPolicy(max_result_rows=-5)
        with self.assertRaises(ValueError):
            MCPGuardrailPolicy(max_payload_bytes=-1)

        guard = MCPGuardrail(MCPGuardrailPolicy(max_result_rows=10))
        self.assertEqual(guard.clamp_limit(1), 1)
        self.assertEqual(guard.clamp_limit(100), 10)
        with self.assertRaises(GuardrailViolationError):
            guard.clamp_limit(0)

    def test_malformed_arguments_and_nul_path_raise_guardrail_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp)
            guard = MCPGuardrail(
                MCPGuardrailPolicy(
                    allowed_tools=frozenset({"read_file"}),
                    allowed_roots=(workspace,),
                )
            )

            # Non-JSON Path value in arguments -> GuardrailViolationError (not raw TypeError).
            with self.assertRaises(GuardrailViolationError):
                guard.check_tool_call("read_file", {"path": workspace / "notes.md"})

            # Circular dict -> GuardrailViolationError (not raw ValueError).
            circular: dict[str, Any] = {}
            circular["self"] = circular
            with self.assertRaises(GuardrailViolationError):
                guard.check_tool_call("read_file", circular)

            # Lone UTF-16 surrogate -> GuardrailViolationError (not raw UnicodeEncodeError).
            with self.assertRaises(GuardrailViolationError):
                guard.check_tool_call("read_file", {"q": "\ud800"})

            # NaN -> GuardrailViolationError.
            with self.assertRaises(GuardrailViolationError):
                guard.check_tool_call("read_file", {"score": float("nan")})

            # NUL byte path -> GuardrailViolationError (not raw ValueError).
            with self.assertRaises(GuardrailViolationError):
                guard.check_path_contained(f"{workspace}/safe\x00/etc/passwd")


if __name__ == "__main__":
    unittest.main()
