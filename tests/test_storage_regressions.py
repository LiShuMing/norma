"""Comprehensive offline regression tests for Domain 4 storage fixes.

Covers Bugs 6, 7, 8, 12, 13, 14, 19, 21, 22, 33 (storage), 38 (storage), and 40 (storage).
"""

from __future__ import annotations

import json
import multiprocessing
import os
import sqlite3
import tempfile
import threading
import time
import types
import unittest
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from unittest.mock import patch

from norma.core import (
    MigrationSpec,
    NormaError,
    SyncConflictError,
    SyncWatermark,
    default_registry,
)
from norma.storage import (
    MigrationRunner,
    PostgresBackend,
    PostgresConfig,
    PostgresReplicaSink,
    PostgresSyncStateStore,
    SQLiteBackend,
    SQLiteConfig,
    SQLiteReplicaSink,
    SQLiteSyncStateStore,
    WatermarkReplicaPusher,
    build_pg_schema_ddl,
    ensure_additive_columns,
    open_sqlite_from_uri,
)
from norma.storage.postgres import format_pg_timestamp


def _mp_apply_migration(db_path_str: str, barrier_file: str, results_file: str, idx: int) -> None:
    """Worker entrypoint for multiprocess MigrationRunner.apply regression test."""
    m1 = MigrationSpec(
        version=1,
        name="create_items",
        sql="CREATE TABLE items(id INTEGER PRIMARY KEY, label TEXT);",
    )
    with SQLiteBackend(SQLiteConfig(path=db_path_str, busy_timeout_ms=5000)) as db:
        runner = MigrationRunner(db)
        # Wait until both workers are ready before racing apply().
        marker = Path(f"{barrier_file}.{idx}")
        marker.write_text("ready", encoding="utf-8")
        other = Path(f"{barrier_file}.{1 - idx}")
        deadline = time.monotonic() + 5.0
        while not other.exists() and time.monotonic() < deadline:
            time.sleep(0.005)
        try:
            applied = runner.apply([m1])
            Path(f"{results_file}.{idx}").write_text(
                json.dumps({"ok": True, "applied": [m.version for m in applied]}),
                encoding="utf-8",
            )
        except Exception as exc:  # pragma: no cover - asserted absent
            Path(f"{results_file}.{idx}").write_text(
                json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"}),
                encoding="utf-8",
            )


class _FakePsycopgCursor:
    def __init__(self, conn: _FakePsycopgConnection) -> None:
        self._conn = conn
        self._rows: list[dict[str, Any]] = []
        self.rowcount: int = 0

    def __enter__(self) -> _FakePsycopgCursor:
        return self

    def __exit__(self, *_: object) -> None:
        return None

    def execute(self, sql: str, params: Any = ()) -> _FakePsycopgCursor:
        rows, rowcount = self._conn._handle_execute(sql, tuple(params) if params else ())
        self._rows = rows
        self.rowcount = rowcount
        return self

    def fetchall(self) -> list[dict[str, Any]]:
        return list(self._rows)

    def fetchone(self) -> dict[str, Any] | None:
        return self._rows[0] if self._rows else None


class _FakePsycopgConnection:
    """Offline fake psycopg 3 connection recording transaction state, GUCs, and SQL."""

    def __init__(self, state: dict[str, Any]) -> None:
        self.state = state
        self.autocommit = False
        self.in_tx = False
        self.rollbacks = 0

    def set_autocommit(self, value: bool) -> None:
        self.autocommit = value

    def rollback(self) -> None:
        self.rollbacks += 1
        self.in_tx = False

    def cursor(self) -> _FakePsycopgCursor:
        return _FakePsycopgCursor(self)

    def execute(self, sql: str, params: Any = ()) -> _FakePsycopgCursor:
        cur = _FakePsycopgCursor(self)
        return cur.execute(sql, params)

    @contextmanager
    def transaction(self) -> Iterator[None]:
        prev_in_tx = self.in_tx
        self.in_tx = True
        snapshot_sync = dict(self.state["sync_rows"])
        snapshot_replica = dict(self.state["replica_rows"])
        self.state["_external_sync_commits"] = {}
        try:
            yield
        except BaseException:
            external = dict(self.state.get("_external_sync_commits", {}))
            self.state["sync_rows"].clear()
            self.state["sync_rows"].update(snapshot_sync)
            self.state["sync_rows"].update(external)
            self.state["replica_rows"].clear()
            self.state["replica_rows"].update(snapshot_replica)
            self.rollbacks += 1
            raise
        finally:
            self.in_tx = prev_in_tx

    def _handle_execute(
        self,
        sql: str,
        params: tuple[Any, ...],
    ) -> tuple[list[dict[str, Any]], int]:
        cleaned = " ".join(sql.split())
        self.state["events"].append(
            {
                "sql": cleaned,
                "params": params,
                "autocommit": self.autocommit,
                "in_tx": self.in_tx,
            }
        )
        if self.state.get("fail_on") and self.state["fail_on"] in cleaned:
            raise RuntimeError(f"injected failure on {self.state['fail_on']}")

        if cleaned.startswith("SELECT set_config('app.tenant_id'"):
            self.state["last_tenant_id"] = params[0]
            return [{"set_config": params[0]}], 1
        if cleaned.startswith("SELECT set_config('statement_timeout'"):
            self.state["last_timeout"] = params[0]
            return [{"set_config": params[0]}], 1
        if cleaned.startswith("SET LOCAL ROLE ") or cleaned.startswith("SET ROLE "):
            self.state["last_role"] = cleaned.split()[-1]
            return [], 0
        if cleaned.startswith("RESET "):
            return [], 0
        if cleaned.startswith("SET TRANSACTION READ ONLY"):
            return [], 0

        if "CREATE INDEX CONCURRENTLY" in cleaned and (self.in_tx or not self.autocommit):
            raise RuntimeError("CREATE INDEX CONCURRENTLY cannot run inside a transaction block")

        # Simulate __norma_sync_state table with TIMESTAMPTZ datetime return values.
        sync_rows: dict[tuple[str, str, str], dict[str, Any]] = self.state["sync_rows"]
        if "FROM " in cleaned and "__norma_sync_state" in cleaned:
            if cleaned.startswith("DELETE FROM "):
                key = (str(params[0]), str(params[1]), str(params[2]))
                removed = 1 if sync_rows.pop(key, None) is not None else 0
                return [], removed
            if "stream_id = %s" in cleaned:
                key = (str(params[0]), str(params[1]), str(params[2]))
                row = sync_rows.get(key)
                return ([dict(row)] if row is not None else []), (1 if row is not None else 0)
            if "namespace = %s" in cleaned:
                tid, ns = str(params[0]), str(params[1])
                matched = [
                    dict(r) for k, r in sorted(sync_rows.items()) if k[0] == tid and k[1] == ns
                ]
                return matched, len(matched)
            tid = str(params[0])
            matched = [dict(r) for k, r in sorted(sync_rows.items()) if k[0] == tid]
            return matched, len(matched)

        if cleaned.startswith("INSERT INTO ") and "__norma_sync_state" in cleaned:
            key = (str(params[0]), str(params[1]), str(params[2]))
            if "ON CONFLICT" in cleaned and "DO NOTHING" in cleaned and key in sync_rows:
                return [], 0
            # Simulate concurrent first-insert race committed by another connection.
            race_row = self.state.pop("inject_first_insert_race", None)
            if race_row is not None:
                sync_rows[key] = dict(race_row)
                self.state.setdefault("_external_sync_commits", {})[key] = dict(race_row)
                return [], 0
            updated_at_val: Any = params[8]
            if self.state.get("return_datetime_timestamps") and isinstance(updated_at_val, str):
                updated_at_val = datetime.fromisoformat(updated_at_val.replace("Z", "+00:00"))
            sync_rows[key] = {
                "tenant_id": params[0],
                "namespace": params[1],
                "stream_id": params[2],
                "source_machine_id": params[3],
                "cursor": params[4],
                "content_hash": params[5],
                "rows_synced": params[6],
                "metadata_json": json.loads(params[7]),
                "updated_at": updated_at_val,
            }
            return [], 1

        if cleaned.startswith("UPDATE ") and "__norma_sync_state" in cleaned:
            key = (str(params[6]), str(params[7]), str(params[8]))
            if key not in sync_rows:
                return [], 0
            updated_at_val = params[5]
            if self.state.get("return_datetime_timestamps") and isinstance(updated_at_val, str):
                updated_at_val = datetime.fromisoformat(updated_at_val.replace("Z", "+00:00"))
            sync_rows[key] = {
                "tenant_id": params[6],
                "namespace": params[7],
                "stream_id": params[8],
                "source_machine_id": params[0],
                "cursor": params[1],
                "content_hash": params[2],
                "rows_synced": params[3],
                "metadata_json": json.loads(params[4]),
                "updated_at": updated_at_val,
            }
            return [], 1

        # Simulate __norma_replica_rows table.
        replica_rows: dict[tuple[str, str, str, str], dict[str, Any]] = self.state["replica_rows"]
        if cleaned.startswith("INSERT INTO ") and "__norma_replica_rows" in cleaned:
            rkey = (str(params[0]), str(params[1]), str(params[2]), str(params[3]))
            replica_rows[rkey] = {
                "tenant_id": params[0],
                "namespace": params[1],
                "stream_id": params[2],
                "row_key": params[3],
                "payload_json": json.loads(params[4]),
                "synced_at": params[5],
            }
            return [], 1

        if "COUNT(*) AS n FROM " in cleaned and "__norma_replica_rows" in cleaned:
            tid, ns, sid = str(params[0]), str(params[1]), str(params[2])
            count = sum(1 for k in replica_rows if k[0] == tid and k[1] == ns and k[2] == sid)
            return [{"n": count}], 1

        return [], 1


def _make_fake_pg_backend(
    config: PostgresConfig,
    *,
    return_datetime_timestamps: bool = True,
) -> tuple[PostgresBackend, dict[str, Any]]:
    """Construct a real PostgresBackend backed by an offline fake psycopg_pool."""
    state: dict[str, Any] = {
        "events": [],
        "sync_rows": {},
        "replica_rows": {},
        "return_datetime_timestamps": return_datetime_timestamps,
    }
    fake_conn = _FakePsycopgConnection(state)

    class _FakePool:
        def __init__(self, **kwargs: Any) -> None:
            self.kwargs = kwargs
            self.closed = False

        @contextmanager
        def connection(self) -> Iterator[_FakePsycopgConnection]:
            yield fake_conn

        def close(self) -> None:
            self.closed = True

    fake_psycopg = types.SimpleNamespace(rows=types.SimpleNamespace(dict_row=object()))
    fake_psycopg_pool = types.SimpleNamespace(ConnectionPool=_FakePool)
    with patch(
        "norma.storage.postgres._import_psycopg",
        return_value=(fake_psycopg, fake_psycopg_pool),
    ):
        backend = PostgresBackend(config)
    return backend, state


class TestSQLiteTransactionsAndRebuild(unittest.TestCase):
    """Regressions for Bugs 12, 13, 19, 38 (SQLite), and 40 (SQLite URI & synchronous)."""

    def test_bug12_commit_failure_rolls_back_and_does_not_wedge_writer(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "fk.db"
            with SQLiteBackend(db_path) as db:
                db.execute("CREATE TABLE parents(id INTEGER PRIMARY KEY)")
                db.execute(
                    """
                    CREATE TABLE children(
                        id INTEGER PRIMARY KEY,
                        parent_id INTEGER NOT NULL
                            REFERENCES parents(id) DEFERRABLE INITIALLY DEFERRED
                    )
                    """
                )
                with self.assertRaises(sqlite3.IntegrityError), db.transaction() as conn:
                    conn.execute("INSERT INTO children VALUES (1, 999)")

                # Writer must not be wedged: subsequent transactions, writes, and reads work.
                with db.transaction() as conn:
                    conn.execute("INSERT INTO parents VALUES (10)")
                    conn.execute("INSERT INTO children VALUES (2, 10)")
                self.assertEqual(
                    db.query("SELECT id, parent_id FROM children"), [{"id": 2, "parent_id": 10}]
                )

                # Standalone execute auto-commits and is immediately visible to pooled readers.
                db.execute("INSERT INTO parents VALUES (20)")
                self.assertEqual(
                    db.query("SELECT id FROM parents ORDER BY id"),
                    [{"id": 10}, {"id": 20}],
                )

    def test_bug12_in_memory_commit_failure_leaks_no_dirty_rows_and_migration_recovers(
        self,
    ) -> None:
        with SQLiteBackend(":memory:") as db:
            db.execute("CREATE TABLE parents(id INTEGER PRIMARY KEY)")
            db.execute(
                """
                CREATE TABLE children(
                    id INTEGER PRIMARY KEY,
                    parent_id INTEGER NOT NULL
                        REFERENCES parents(id) DEFERRABLE INITIALLY DEFERRED
                )
                """
            )
            with self.assertRaises(sqlite3.IntegrityError), db.transaction() as conn:
                conn.execute("INSERT INTO children VALUES (1, 999)")
            self.assertEqual(db.query("SELECT * FROM children"), [])

            runner = MigrationRunner(db)
            bad_mig = MigrationSpec(
                version=1,
                name="bad_deferred_fk",
                sql="PRAGMA defer_foreign_keys = ON; INSERT INTO children VALUES (1, 999);",
            )
            with self.assertRaises(sqlite3.IntegrityError):
                runner.apply([bad_mig])

            good_mig = MigrationSpec(
                version=2,
                name="create_notes",
                sql="CREATE TABLE notes(id INTEGER PRIMARY KEY);",
            )
            applied = runner.apply([good_mig])
            self.assertEqual([m.version for m in applied], [2])

    def test_bug12_executescript_inside_transaction_fails_closed_preserving_atomicity(self) -> None:
        with SQLiteBackend(":memory:") as db:
            db.execute("CREATE TABLE items(id INTEGER PRIMARY KEY)")
            with self.assertRaises(NormaError), db.transaction() as conn:
                conn.execute("INSERT INTO items VALUES (1)")
                db.executescript("CREATE TABLE side(id INTEGER PRIMARY KEY);")
            # Outer transaction rolled back cleanly; neither row nor side table committed.
            self.assertEqual(db.query("SELECT id FROM items"), [])
            self.assertEqual(
                db.query("SELECT name FROM sqlite_master WHERE type='table' AND name='side'"),
                [],
            )
            # Subsequent transaction works normally.
            with db.transaction() as conn:
                conn.execute("INSERT INTO items VALUES (2)")
            self.assertEqual(db.query("SELECT id FROM items"), [{"id": 2}])

    def test_bug13_atomic_rebuild_keep_backup_posix_staging_unlink_preserves_live_db(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "app.db"
            with SQLiteBackend(db_path) as db:
                db.execute("CREATE TABLE docs(id TEXT PRIMARY KEY, body TEXT)")
                db.execute("INSERT INTO docs VALUES ('v1', 'original-data')")
                store = SQLiteSyncStateStore(db)
                store.set_watermark(SyncWatermark(stream_id="events", cursor="cursor-100"))

                def unlink_staging_during_populate(conn: sqlite3.Connection) -> None:
                    conn.execute("CREATE TABLE docs(id TEXT PRIMARY KEY, body TEXT)")
                    for candidate in Path(tmp).glob(".norma-rebuild-*.db"):
                        candidate.unlink()

                with self.assertRaises(FileNotFoundError):
                    db.atomic_rebuild(unlink_staging_during_populate, keep_backup=True)

                # Live backend remains open and serves original data.
                self.assertEqual(
                    db.query("SELECT id, body FROM docs"),
                    [{"id": "v1", "body": "original-data"}],
                )
                wm = store.get_watermark("events")
                self.assertIsNotNone(wm)
                assert wm is not None
                self.assertEqual(wm.cursor, "cursor-100")

            # Restarting against db_path still preserves all original data.
            with SQLiteBackend(db_path) as reopened:
                self.assertEqual(
                    reopened.query("SELECT id, body FROM docs"),
                    [{"id": "v1", "body": "original-data"}],
                )

    def test_bug13_atomic_rebuild_keep_backup_os_replace_eio_preserves_live_db_and_cleans_staging(
        self,
    ) -> None:
        real_replace = os.replace
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "app.db"
            with SQLiteBackend(db_path) as db:
                db.execute("CREATE TABLE docs(id TEXT PRIMARY KEY, body TEXT)")
                db.execute("INSERT INTO docs VALUES ('v1', 'original-data')")

                def fail_staging_to_target(src: Any, dst: Any) -> None:
                    if Path(dst) == db_path.resolve():
                        raise OSError(5, "Input/output error")
                    real_replace(src, dst)

                def populate_ok(conn: sqlite3.Connection) -> None:
                    conn.execute("CREATE TABLE docs(id TEXT PRIMARY KEY, body TEXT)")
                    conn.execute("INSERT INTO docs VALUES ('v2', 'new-data')")

                with (
                    patch("norma.storage.sqlite.os.replace", side_effect=fail_staging_to_target),
                    self.assertRaises(OSError),
                ):
                    db.atomic_rebuild(populate_ok, keep_backup=True)

                self.assertEqual(
                    db.query("SELECT id, body FROM docs"),
                    [{"id": "v1", "body": "original-data"}],
                )
                self.assertEqual(list(Path(tmp).glob(".norma-rebuild-*.db")), [])
                self.assertEqual(list(Path(tmp).glob(".norma-bak-*.db")), [])

    def test_bug13_atomic_rebuild_fails_closed_if_target_vanishes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "vanish.db"
            with SQLiteBackend(db_path) as db:
                db.execute("CREATE TABLE docs(id TEXT PRIMARY KEY)")
                db.execute("INSERT INTO docs VALUES ('v1')")

                def vanish_both(src: Any, dst: Any) -> None:
                    _ = src
                    Path(dst).unlink(missing_ok=True)
                    raise OSError(5, "target vanished")

                def populate_ok(conn: sqlite3.Connection) -> None:
                    conn.execute("CREATE TABLE docs(id TEXT PRIMARY KEY)")

                with (
                    patch("norma.storage.sqlite.os.replace", side_effect=vanish_both),
                    self.assertRaises(OSError),
                ):
                    db.atomic_rebuild(populate_ok, keep_backup=False)

                # Must fail closed rather than silently fabricating an empty database file.
                self.assertFalse(db_path.exists())
                with self.assertRaises(NormaError):
                    db.query("SELECT 1")

    def test_bug19_concurrent_queries_do_not_deadlock_or_poison_pool_across_atomic_rebuild(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "concurrent_rebuild.db"
            with SQLiteBackend(
                SQLiteConfig(path=db_path, reader_pool_size=4, busy_timeout_ms=1000)
            ) as db:
                db.execute("CREATE TABLE docs(id INTEGER PRIMARY KEY, body TEXT)")
                with db.transaction() as conn:
                    conn.executemany(
                        "INSERT INTO docs VALUES (?, ?)",
                        [(i, f"row-{i}") for i in range(200)],
                    )

                stop = threading.Event()
                errors: list[Exception] = []
                read_count = 0
                count_lock = threading.Lock()

                def reader_loop() -> None:
                    nonlocal read_count
                    while not stop.is_set():
                        try:
                            rows = db.query("SELECT COUNT(*) AS n FROM docs")
                            if rows[0]["n"] != 200:
                                raise AssertionError(f"unexpected count: {rows}")
                            with count_lock:
                                read_count += 1
                        except Exception as exc:
                            errors.append(exc)
                            return

                readers = [threading.Thread(target=reader_loop) for _ in range(6)]
                for t in readers:
                    t.start()

                try:
                    for gen in range(6):

                        def rebuild(conn: sqlite3.Connection, g: int = gen) -> None:
                            conn.execute("CREATE TABLE docs(id INTEGER PRIMARY KEY, body TEXT)")
                            conn.executemany(
                                "INSERT INTO docs VALUES (?, ?)",
                                [(i, f"gen-{g}-row-{i}") for i in range(200)],
                            )

                        db.atomic_rebuild(rebuild)
                finally:
                    stop.set()
                    for t in readers:
                        t.join(timeout=5.0)
                        self.assertFalse(t.is_alive(), "reader thread deadlocked after rebuild")

                self.assertEqual(errors, [])
                self.assertGreater(read_count, 0)
                # Pool must contain exactly reader_pool_size live handles.
                self.assertEqual(db._reader_pool.qsize(), 4)
                for _ in range(8):
                    self.assertEqual(db.query("SELECT COUNT(*) AS n FROM docs")[0]["n"], 200)

    def test_bug38_sqlite_connection_hooks_survive_rebuild_and_read_connection_is_lock_free(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "hooks.db"

            def register_double_fn(conn: sqlite3.Connection) -> None:
                conn.create_function("norma_double", 1, lambda x: int(x) * 2)

            with SQLiteBackend(SQLiteConfig(path=db_path, reader_pool_size=2)) as db:
                db.execute("CREATE TABLE nums(n INTEGER PRIMARY KEY)")
                db.execute("INSERT INTO nums VALUES (21)")
                db.register_connection_hook(register_double_fn)

                # Hook active on pooled readers and bulk_read immediately.
                self.assertEqual(db.query("SELECT norma_double(n) AS v FROM nums"), [{"v": 42}])
                with db.bulk_read() as bulk_conn:
                    self.assertEqual(
                        bulk_conn.execute("SELECT norma_double(n) FROM nums").fetchone()[0],
                        42,
                    )

                # Hook remains active on writer, staging, and pooled readers after atomic_rebuild.
                def rebuild_with_hook(conn: sqlite3.Connection) -> None:
                    conn.execute("CREATE TABLE nums(n INTEGER PRIMARY KEY)")
                    val = conn.execute("SELECT norma_double(50)").fetchone()[0]
                    conn.execute("INSERT INTO nums VALUES (?)", (val,))

                db.atomic_rebuild(rebuild_with_hook)
                self.assertEqual(db.query("SELECT norma_double(n) AS v FROM nums"), [{"v": 200}])

                # read_connection() runs on pooled reader without blocking on active writer tx.
                in_tx = threading.Event()
                release_tx = threading.Event()

                def hold_writer() -> None:
                    with db.transaction() as conn:
                        conn.execute("INSERT INTO nums VALUES (999)")
                        in_tx.set()
                        release_tx.wait(timeout=3.0)

                t = threading.Thread(target=hold_writer)
                t.start()
                self.assertTrue(in_tx.wait(timeout=3.0))
                try:
                    t0 = time.monotonic()
                    with db.read_connection() as rconn:
                        row = rconn.execute("SELECT norma_double(n) AS v FROM nums").fetchone()
                    elapsed = time.monotonic() - t0
                    self.assertEqual(row["v"], 200)
                    self.assertLess(elapsed, 0.5)
                finally:
                    release_tx.set()
                    t.join(timeout=3.0)

            # Hook registration also works on read_only=True backends without any write transaction.
            with SQLiteBackend(SQLiteConfig(path=db_path, read_only=True)) as ro_db:
                self.assertTrue(ro_db.read_only)
                ro_db.register_connection_hook(register_double_fn)
                with ro_db.read_connection() as rconn:
                    val = rconn.execute("SELECT norma_double(11)").fetchone()[0]
                self.assertEqual(val, 22)

    def test_bug40_sqlite_uri_rejects_ambiguous_authority_and_accepts_explicit_forms(self) -> None:
        for bad_uri in ("sqlite://mydb.db", "sqlite://dir/mydb.db", "sqlite://", "sqlite:///", ""):
            with self.subTest(uri=bad_uri), self.assertRaises(ValueError):
                open_sqlite_from_uri(bad_uri)

        for mem_uri in (":memory:", "sqlite:///:memory:", "sqlite://:memory:"):
            with self.subTest(uri=mem_uri), open_sqlite_from_uri(mem_uri) as db:
                self.assertIsNone(db.path)

        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "persisted.db"
            with default_registry.open(f"sqlite://{db_path}") as db:
                self.assertEqual(db.path, db_path.resolve())
                db.execute("CREATE TABLE t(id INTEGER PRIMARY KEY)")
                db.execute("INSERT INTO t VALUES (7)")
            with default_registry.open(f"sqlite://{db_path}") as reopened:
                self.assertEqual(reopened.query("SELECT id FROM t"), [{"id": 7}])

    def test_bug40_non_wal_synchronous_pragma_is_applied_and_validated(self) -> None:
        expected_codes = {"OFF": 0, "NORMAL": 1, "FULL": 2, "EXTRA": 3}
        with tempfile.TemporaryDirectory() as tmp:
            for mode, code in expected_codes.items():
                db_path = Path(tmp) / f"sync_{mode.lower()}.db"
                with (
                    self.subTest(mode=mode),
                    SQLiteBackend(
                        SQLiteConfig(path=db_path, wal_mode=False, synchronous=mode)
                    ) as db,
                ):
                    with db.transaction() as conn:
                        actual = conn.execute("PRAGMA synchronous").fetchone()[0]
                    self.assertEqual(int(actual), code)

        with self.assertRaises(ValueError):
            SQLiteConfig(path=":memory:", synchronous="INVALID_MODE")


class TestMigrationsRegressions(unittest.TestCase):
    """Regressions for Bug 14 and Bug 40 (migration splitting & case-insensitive columns)."""

    def _run_concurrent_migration_case(self, db_path: Path, ddl: str) -> None:
        with SQLiteBackend(db_path) as db:
            spec = MigrationSpec(version=1, name="init", sql=ddl)
            barrier = threading.Barrier(4)
            applied_counts: list[int] = []
            errors: list[Exception] = []
            lock = threading.Lock()

            def worker() -> None:
                try:
                    runner = MigrationRunner(db)
                    barrier.wait(timeout=5.0)
                    res = runner.apply([spec])
                    with lock:
                        applied_counts.append(len(res))
                except Exception as exc:  # pragma: no cover
                    with lock:
                        errors.append(exc)

            threads = [threading.Thread(target=worker) for _ in range(4)]
            for t in threads:
                t.start()
            for t in threads:
                t.join(timeout=5.0)

            self.assertEqual(errors, [])
            self.assertEqual(sorted(applied_counts), [0, 0, 0, 1])

            # Concurrent ensure_additive_columns must also be idempotent.
            col_barrier = threading.Barrier(4)
            col_counts: list[int] = []

            def col_worker() -> None:
                try:
                    col_barrier.wait(timeout=5.0)
                    added = ensure_additive_columns(db, "items", {"collection": "TEXT"})
                    with lock:
                        col_counts.append(len(added))
                except Exception as exc:  # pragma: no cover
                    with lock:
                        errors.append(exc)

            col_threads = [threading.Thread(target=col_worker) for _ in range(4)]
            for t in col_threads:
                t.start()
            for t in col_threads:
                t.join(timeout=5.0)

            self.assertEqual(errors, [])
            self.assertEqual(sorted(col_counts), [0, 0, 0, 1])

    def test_bug14_concurrent_multithread_migration_apply_and_additive_columns(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            for idx, ddl in enumerate(
                (
                    "CREATE TABLE items(id INTEGER PRIMARY KEY, title TEXT);",
                    "CREATE TABLE IF NOT EXISTS items(id INTEGER PRIMARY KEY, title TEXT);",
                )
            ):
                self._run_concurrent_migration_case(Path(tmp) / f"mig_{idx}.db", ddl)

    def test_bug14_concurrent_multiprocess_migration_apply(self) -> None:
        ctx = multiprocessing.get_context("spawn")
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "mp_mig.db"
            barrier_prefix = str(Path(tmp) / "ready")
            results_prefix = str(Path(tmp) / "result")
            procs = [
                ctx.Process(
                    target=_mp_apply_migration,
                    args=(str(db_path), barrier_prefix, results_prefix, idx),
                )
                for idx in range(2)
            ]
            for p in procs:
                p.start()
            for p in procs:
                p.join(timeout=15.0)
                self.assertEqual(p.exitcode, 0)

            outcomes = [
                json.loads(Path(f"{results_prefix}.{idx}").read_text(encoding="utf-8"))
                for idx in range(2)
            ]
            for out in outcomes:
                self.assertTrue(out["ok"], f"multiprocess migration failed: {out}")
            self.assertEqual(sorted(out["applied"] for out in outcomes), [[], [1]])

    def test_bug40_migration_splitter_inline_quoted_comments_and_triggers(self) -> None:
        with SQLiteBackend(":memory:") as db:
            runner = MigrationRunner(db)
            m1 = MigrationSpec(
                version=1,
                name="inline_multi",
                sql=(
                    "CREATE TABLE a(id INTEGER PRIMARY KEY, val TEXT);"
                    " CREATE TABLE b(id INTEGER PRIMARY KEY, msg TEXT);"
                    " INSERT INTO a VALUES (1, 'hello; world -- not comment');"
                    " /* block; comment */ INSERT INTO b VALUES (1, 'ok');"
                    " CREATE TRIGGER tr_a AFTER INSERT ON a BEGIN"
                    " INSERT INTO b VALUES (NEW.id + 10, 'from;trigger'); END;"
                    " INSERT INTO a VALUES (2, 'second'); -- trailing; comment"
                ),
            )
            applied = runner.apply([m1])
            self.assertEqual([m.version for m in applied], [1])
            self.assertEqual(
                db.query("SELECT id, val FROM a ORDER BY id"),
                [
                    {"id": 1, "val": "hello; world -- not comment"},
                    {"id": 2, "val": "second"},
                ],
            )
            self.assertEqual(
                db.query("SELECT id, msg FROM b ORDER BY id"),
                [
                    {"id": 1, "msg": "ok"},
                    {"id": 12, "msg": "from;trigger"},
                ],
            )

    def test_bug40_ensure_additive_columns_is_case_insensitive(self) -> None:
        with SQLiteBackend(":memory:") as db:
            db.execute("CREATE TABLE items(ID TEXT PRIMARY KEY, Title TEXT)")
            added = ensure_additive_columns(
                db,
                "items",
                {"title": "TEXT", "extra": "TEXT", "EXTRA": "TEXT"},
            )
            self.assertEqual(added, ["extra"])
            cols = [row["name"] for row in db.query("PRAGMA table_info(items)")]
            self.assertEqual(cols, ["ID", "Title", "extra"])


class TestSyncStateAndPusherRegressions(unittest.TestCase):
    """Regressions for Bugs 6, 7, 8, 21, 22, and 40 (failover source_machine_id)."""

    def test_bug6_no_partial_sink_commits_on_conflict_or_mid_stream_crash(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            state_path = Path(tmp) / "state.db"
            sink_path = Path(tmp) / "sink.db"
            with SQLiteBackend(state_path) as state_db, SQLiteBackend(sink_path) as sink_db:
                state = SQLiteSyncStateStore(state_db)
                sink = SQLiteReplicaSink(sink_db, key_field="id")
                pusher = WatermarkReplicaPusher(state, sink, batch_size=2)

                # Case 1: regression after batch_size rows leaves 0 rows committed.
                bad_stream = [
                    {"id": "r1", "cursor": "2"},
                    {"id": "r2", "cursor": "2"},
                    {"id": "r3", "cursor": "1"},
                ]
                with self.assertRaises(SyncConflictError):
                    pusher.push_stream("s1", iter(bad_stream), cursor_field="cursor")
                self.assertEqual(sink.row_count("s1"), 0)
                self.assertEqual(sink.batch_writes, 0)
                self.assertIsNone(state.get_watermark("s1"))

                # Case 2: mid-stream iterator crash leaves 0 rows committed.
                def crashing_iter() -> Iterator[dict[str, Any]]:
                    yield {"id": "r1", "cursor": "1"}
                    yield {"id": "r2", "cursor": "2"}
                    raise RuntimeError("simulated mid-stream read crash")

                with self.assertRaises(RuntimeError):
                    pusher.push_stream("s2", crashing_iter(), cursor_field="cursor")
                self.assertEqual(sink.row_count("s2"), 0)
                self.assertEqual(sink.batch_writes, 0)
                self.assertIsNone(state.get_watermark("s2"))

                # Case 3: previously synced rows are never overwritten by a rejected stream.
                clean = [
                    {"id": "1", "cursor": "0001", "text": "clean-1"},
                    {"id": "2", "cursor": "0002", "text": "clean-2"},
                ]
                wm = pusher.push_stream("docs", iter(clean), cursor_field="cursor")
                self.assertEqual(wm.cursor, "0002")

                corrupt_conflict = [
                    {"id": "1", "cursor": "0004", "text": "CORRUPTED"},
                    {"id": "2", "cursor": "0005", "text": "CORRUPTED"},
                    {"id": "3", "cursor": "0003", "text": "regressed"},
                ]
                with self.assertRaises(SyncConflictError):
                    pusher.push_stream("docs", iter(corrupt_conflict), cursor_field="cursor")

                stored = sink_db.query(
                    "SELECT row_key, payload_json FROM __norma_replica_rows ORDER BY row_key"
                )
                self.assertEqual(
                    [json.loads(r["payload_json"])["text"] for r in stored],
                    ["clean-1", "clean-2"],
                )

    def test_bug7_empty_cursor_idempotent_and_none_cursor_or_key_fail_closed(self) -> None:
        with SQLiteBackend(":memory:") as state_db, SQLiteBackend(":memory:") as sink_db:
            state = SQLiteSyncStateStore(state_db)
            sink = SQLiteReplicaSink(sink_db, key_field="id")
            pusher = WatermarkReplicaPusher(state, sink, batch_size=2)

            empty_row = [{"id": "r1", "cursor": "", "payload": "alpha"}]
            for _ in range(5):
                wm = pusher.push_stream("s1", iter(empty_row), cursor_field="cursor")
                self.assertEqual(wm.cursor, "")
                self.assertEqual(wm.rows_synced, 1)
            self.assertEqual(sink.batch_writes, 1)
            self.assertEqual(state.write_count, 1)
            self.assertEqual(sink.row_count("s1"), 1)

            # Advancing past empty cursor counts only the new row.
            wm2 = pusher.push_stream(
                "s1",
                iter([*empty_row, {"id": "r2", "cursor": "0001", "payload": "beta"}]),
                cursor_field="cursor",
            )
            self.assertEqual(wm2.cursor, "0001")
            self.assertEqual(wm2.rows_synced, 2)
            self.assertEqual(sink.row_count("s1"), 2)

            # None cursor fails closed.
            with self.assertRaises(ValueError):
                pusher.push_stream(
                    "s_none_cursor",
                    iter([{"id": "r1", "cursor": None, "payload": "bad"}]),
                    cursor_field="cursor",
                )
            self.assertIsNone(state.get_watermark("s_none_cursor"))
            self.assertEqual(sink.row_count("s_none_cursor"), 0)

            # None key fails closed in pusher and direct sink calls.
            with self.assertRaises(ValueError):
                pusher.push_stream(
                    "s_none_key",
                    iter([{"id": None, "cursor": "0001", "payload": "bad"}]),
                    cursor_field="cursor",
                )
            with self.assertRaises(ValueError):
                sink.upsert_batch("s_none_key", [{"id": None, "payload": "bad"}])

    def test_bug8_concurrent_set_watermark_idempotency_and_regression_guard(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "sync_state.db"
            with SQLiteBackend(db_path) as db:
                store = SQLiteSyncStateStore(db)
                wm = SyncWatermark(stream_id="s1", cursor="2", rows_synced=1, content_hash="h1")

                barrier = threading.Barrier(4)
                results: list[bool] = []
                lock = threading.Lock()

                def writer() -> None:
                    barrier.wait(timeout=5.0)
                    changed = store.set_watermark(wm)
                    with lock:
                        results.append(changed)

                threads = [threading.Thread(target=writer) for _ in range(4)]
                for t in threads:
                    t.start()
                for t in threads:
                    t.join(timeout=5.0)

                self.assertEqual(results.count(True), 1)
                self.assertEqual(results.count(False), 3)
                self.assertEqual(store.write_count, 1)

                # Advance to "0009", then ensure regressed "0002" fails with SyncConflictError.
                self.assertTrue(
                    store.set_watermark(SyncWatermark(stream_id="s1", cursor="0009", rows_synced=2))
                )
                with self.assertRaises(SyncConflictError):
                    store.set_watermark(SyncWatermark(stream_id="s1", cursor="0002", rows_synced=1))
                current = store.get_watermark("s1")
                self.assertIsNotNone(current)
                assert current is not None
                self.assertEqual(current.cursor, "0009")

    def test_bug8_concurrent_push_stream_prevents_duplicate_writes_and_regression(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            state_path = Path(tmp) / "state.db"
            sink_path = Path(tmp) / "sink.db"
            with SQLiteBackend(state_path) as state_db, SQLiteBackend(sink_path) as sink_db:
                state = SQLiteSyncStateStore(state_db)
                sink = SQLiteReplicaSink(sink_db, key_field="id")

                # Concurrent identical push_stream across two separate pusher instances.
                p1 = WatermarkReplicaPusher(state, sink, batch_size=2)
                p2 = WatermarkReplicaPusher(state, sink, batch_size=2)
                barrier = threading.Barrier(2)
                row = {"id": "r1", "seq": "2"}

                def run_same(pusher: WatermarkReplicaPusher) -> None:
                    barrier.wait(timeout=5.0)
                    pusher.push_stream("same", iter([row]), cursor_field="seq")

                t1 = threading.Thread(target=run_same, args=(p1,))
                t2 = threading.Thread(target=run_same, args=(p2,))
                t1.start()
                t2.start()
                t1.join(timeout=5.0)
                t2.join(timeout=5.0)

                self.assertEqual(state.write_count, 1)
                self.assertEqual(sink.batch_writes, 1)

                # Slow older snapshot must not regress watermark committed by fast newer snapshot.
                r1 = {"id": "1", "seq": "0002", "v": "a"}
                r2 = {"id": "2", "seq": "0009", "v": "b"}
                p2_done = threading.Event()
                p1_started = threading.Event()

                def slow_older_iter() -> Iterator[dict[str, Any]]:
                    p1_started.set()
                    p2_done.wait(timeout=5.0)
                    yield r1

                t_slow = threading.Thread(
                    target=lambda: p1.push_stream("docs", slow_older_iter(), cursor_field="seq")
                )
                t_slow.start()
                self.assertTrue(p1_started.wait(timeout=5.0))
                p2.push_stream("docs", iter([r1, r2]), cursor_field="seq")
                p2_done.set()
                t_slow.join(timeout=5.0)

                durable = state.get_watermark("docs")
                self.assertIsNotNone(durable)
                assert durable is not None
                self.assertEqual(durable.cursor, "0009")
                self.assertEqual(durable.rows_synced, 2)

                # Subsequent push on unchanged stream performs 0 writes.
                writes_before = (sink.batch_writes, state.write_count)
                p1.push_stream("docs", iter([r1, r2]), cursor_field="seq")
                self.assertEqual((sink.batch_writes, state.write_count), writes_before)

    def test_bug21_equal_cursor_across_runs_and_regression_le_last_cursor(self) -> None:
        with SQLiteBackend(":memory:") as state_db, SQLiteBackend(":memory:") as sink_db:
            state = SQLiteSyncStateStore(state_db)
            sink = SQLiteReplicaSink(sink_db, key_field="id")
            pusher = WatermarkReplicaPusher(state, sink, batch_size=2)

            r1 = {"id": "1", "updated_at": "2026-01-01T00:00:00.000Z", "text": "alpha"}
            r2 = {"id": "2", "updated_at": "2026-01-01T00:00:00.000Z", "text": "beta"}
            r3 = {"id": "3", "updated_at": "2026-01-01T00:00:00.001Z", "text": "gamma"}

            wm1 = pusher.push_stream("docs", iter([r1]), cursor_field="updated_at")
            self.assertEqual(wm1.rows_synced, 1)

            wm2 = pusher.push_stream("docs", iter([r1, r2]), cursor_field="updated_at")
            self.assertEqual(wm2.rows_synced, 2)
            self.assertEqual(sink.row_count("docs"), 2)

            # Re-pushing [r1, r2] is a 0-write no-op.
            writes_before = (sink.batch_writes, state.write_count)
            pusher.push_stream("docs", iter([r1, r2]), cursor_field="updated_at")
            self.assertEqual((sink.batch_writes, state.write_count), writes_before)

            wm3 = pusher.push_stream("docs", iter([r1, r2, r3]), cursor_field="updated_at")
            self.assertEqual(wm3.cursor, "2026-01-01T00:00:00.001Z")
            self.assertEqual(wm3.rows_synced, 3)
            self.assertEqual(sink.row_count("docs"), 3)

            # Regressions <= last_cursor must raise SyncConflictError.
            pusher.push_stream(
                "seq_stream",
                iter([{"id": str(i), "seq": f"000{i}"} for i in range(1, 5)]),
                cursor_field="seq",
            )
            for bad_rows in (
                [{"id": "5", "seq": "0006"}, {"id": "6", "seq": "0003"}],
                [{"id": "5", "seq": "0006"}, {"id": "6", "seq": "0004"}],
                [
                    {"id": "a", "seq": "0003"},
                    {"id": "b", "seq": "0001"},
                    {"id": "c", "seq": "0005"},
                ],
            ):
                with self.subTest(bad_rows=bad_rows), self.assertRaises(SyncConflictError):
                    pusher.push_stream("seq_stream", iter(bad_rows), cursor_field="seq")
            wm_seq = state.get_watermark("seq_stream")
            self.assertIsNotNone(wm_seq)
            assert wm_seq is not None
            self.assertEqual(wm_seq.cursor, "0004")
            self.assertEqual(sink.row_count("seq_stream"), 4)

    def test_bug22_unpadded_numeric_cursors_single_and_cross_push(self) -> None:
        with SQLiteBackend(":memory:") as state_db, SQLiteBackend(":memory:") as sink_db:
            state = SQLiteSyncStateStore(state_db)
            sink = SQLiteReplicaSink(sink_db, key_field="id")
            pusher = WatermarkReplicaPusher(state, sink, batch_size=2)

            # Single push across 9 -> 10 digit boundary (int cursors).
            rows_12 = [{"id": i, "seq": i, "v": f"v{i}"} for i in range(1, 13)]
            wm = pusher.push_stream("int_single", iter(rows_12), cursor_field="seq")
            self.assertEqual(wm.cursor, "12")
            self.assertEqual(wm.rows_synced, 12)
            self.assertEqual(sink.row_count("int_single"), 12)

            # Cross-push 1..9 -> 10..89 -> 90..99 (unpadded numeric strings).
            rows_all = [{"id": str(i), "seq": str(i)} for i in range(1, 100)]
            wm_a = pusher.push_stream("str_cross", iter(rows_all[:9]), cursor_field="seq")
            self.assertEqual(wm_a.cursor, "9")
            self.assertEqual(sink.row_count("str_cross"), 9)

            wm_b = pusher.push_stream("str_cross", iter(rows_all[:89]), cursor_field="seq")
            self.assertEqual(wm_b.cursor, "89")
            self.assertEqual(wm_b.rows_synced, 89)
            self.assertEqual(sink.row_count("str_cross"), 89)

            wm_c = pusher.push_stream("str_cross", iter(rows_all), cursor_field="seq")
            self.assertEqual(wm_c.cursor, "99")
            self.assertEqual(wm_c.rows_synced, 99)
            self.assertEqual(sink.row_count("str_cross"), 99)

            # Re-pushing 1..99 is 0-write no-op.
            writes_before = (sink.batch_writes, state.write_count)
            pusher.push_stream("str_cross", iter(rows_all), cursor_field="seq")
            self.assertEqual((sink.batch_writes, state.write_count), writes_before)

            # Explicit int mode rejects non-numeric cursor.
            int_pusher = WatermarkReplicaPusher(state, sink, cursor_order="int")
            with self.assertRaises(ValueError):
                int_pusher.push_stream(
                    "bad_int",
                    iter([{"id": "1", "seq": "not-an-int"}]),
                    cursor_field="seq",
                )

    def test_bug40_sqlite_sync_state_failover_source_machine_id_updates(self) -> None:
        with SQLiteBackend(":memory:") as db:
            store = SQLiteSyncStateStore(db)
            wm_a = SyncWatermark(
                stream_id="events",
                cursor="0010",
                content_hash="sha256:abc",
                rows_synced=10,
                source_machine_id="machine-a",
            )
            self.assertTrue(store.set_watermark(wm_a))
            self.assertEqual(store.write_count, 1)

            wm_b = SyncWatermark(
                stream_id="events",
                cursor="0010",
                content_hash="sha256:abc",
                rows_synced=10,
                source_machine_id="machine-b",
            )
            self.assertTrue(store.set_watermark(wm_b))
            self.assertEqual(store.write_count, 2)
            loaded = store.get_watermark("events")
            self.assertIsNotNone(loaded)
            assert loaded is not None
            self.assertEqual(loaded.source_machine_id, "machine-b")


class TestPostgresRegressions(unittest.TestCase):
    """Offline regressions for Bugs 8, 33 (storage), 38 (PG autocommit), and 40 (PG failover)."""

    def test_bug33_config_validation_and_rls_role_ddl(self) -> None:
        with self.assertRaises(ValueError):
            PostgresConfig(dsn="postgresql://localhost/db", owner_role="bad;role")
        with self.assertRaises(ValueError):
            PostgresConfig(dsn="postgresql://localhost/db", runtime_role="bad role")
        with self.assertRaises(ValueError):
            PostgresConfig(dsn="postgresql://localhost/db", statement_timeout_ms=0)

        ddl = build_pg_schema_ddl(
            "norma_sec",
            enable_pgvector=False,
            enable_rls=True,
            owner_role="norma_owner",
            runtime_role="norma_runtime",
        )
        joined = "\n".join(ddl)
        for tbl in (
            "__norma_sync_state",
            "__norma_replica_rows",
            "__norma_vector_generations",
            "__norma_vectors",
        ):
            self.assertIn(f"ALTER TABLE norma_sec.{tbl} ENABLE ROW LEVEL SECURITY", joined)
            self.assertIn(f"ALTER TABLE norma_sec.{tbl} FORCE ROW LEVEL SECURITY", joined)
            self.assertIn(f"CREATE POLICY norma_tenant_isolation ON norma_sec.{tbl}", joined)
        self.assertIn("ALTER SCHEMA norma_sec OWNER TO norma_owner", joined)
        self.assertIn("GRANT USAGE ON SCHEMA norma_sec TO norma_runtime", joined)
        self.assertIn(
            "GRANT SELECT, INSERT, UPDATE, DELETE ON norma_sec.__norma_sync_state TO norma_runtime",
            joined,
        )
        self.assertNotIn("updated_at TEXT", joined)

    def test_bug33_rls_fail_closed_role_and_timeout_on_all_paths(self) -> None:
        cfg = PostgresConfig(
            dsn="postgresql://localhost/db",
            schema="norma_rls",
            owner_role="norma_owner",
            runtime_role="norma_runtime",
            statement_timeout_ms=75,
            enable_rls=True,
        )
        pg, state = _make_fake_pg_backend(cfg)

        # Missing or blank tenant_id must fail closed on every runtime path.
        for bad_tid in (None, "", "   "):
            with self.assertRaises(NormaError):
                pg.query("SELECT 1", tenant_id=bad_tid)
            with self.assertRaises(NormaError):
                pg.execute("SELECT 1", tenant_id=bad_tid)
            with self.assertRaises(NormaError), pg.transaction(tenant_id=bad_tid):
                pass
            with self.assertRaises(NormaError), pg.bulk_read(tenant_id=bad_tid):
                pass

        # Scoped query / execute / transaction / bulk_read set tenant GUC, runtime_role, timeout.
        pg.query("SELECT 1", tenant_id="tenant_a")
        self.assertEqual(state["last_tenant_id"], "tenant_a")
        self.assertEqual(state["last_role"], "norma_runtime")
        self.assertEqual(state["last_timeout"], "75ms")

        pg.execute("SELECT 1", tenant_id="tenant_b")
        self.assertEqual(state["last_tenant_id"], "tenant_b")
        self.assertEqual(state["last_role"], "norma_runtime")
        self.assertEqual(state["last_timeout"], "75ms")

        with pg.bulk_read(tenant_id="tenant_c") as conn:
            conn.execute("SELECT 1")
        self.assertEqual(state["last_tenant_id"], "tenant_c")
        self.assertEqual(state["last_role"], "norma_runtime")
        self.assertEqual(state["last_timeout"], "75ms")

        # execute_ddl runs under owner_role without requiring tenant_id.
        pg.execute_ddl("CREATE SCHEMA IF NOT EXISTS norma_rls")
        self.assertEqual(state["last_role"], "norma_owner")
        self.assertEqual(state["last_timeout"], "75ms")

    def test_bug33_bug8_bug40_postgres_sync_store_and_replica_sink(self) -> None:
        cfg = PostgresConfig(
            dsn="postgresql://localhost/db",
            schema="norma_rls",
            runtime_role="norma_runtime",
            statement_timeout_ms=100,
            enable_rls=True,
        )
        pg, state = _make_fake_pg_backend(cfg, return_datetime_timestamps=True)
        store = PostgresSyncStateStore(pg, schema="norma_rls")
        sink = PostgresReplicaSink(pg, schema="norma_rls", key_field="id")

        ts = "2026-01-15T12:00:00.123Z"
        wm1 = SyncWatermark(
            stream_id="s1",
            cursor="0010",
            tenant_id="tenant_a",
            source_machine_id="machine-a",
            content_hash="h1",
            rows_synced=10,
            updated_at=ts,
        )
        self.assertTrue(store.set_watermark(wm1))
        self.assertEqual(store.write_count, 1)
        self.assertEqual(state["last_tenant_id"], "tenant_a")

        # Exact round-trip RFC 3339 equality even when psycopg returns datetime for TIMESTAMPTZ.
        loaded = store.get_watermark("s1", tenant_id="tenant_a")
        self.assertIsNotNone(loaded)
        assert loaded is not None
        self.assertEqual(loaded.updated_at, ts)
        self.assertEqual(loaded, wm1)

        # Identical logical watermark is a 0-write no-op.
        self.assertFalse(store.set_watermark(wm1))
        self.assertEqual(store.write_count, 1)

        # Bug 40: failover source_machine_id change updates cleanly.
        wm_failover = SyncWatermark(
            stream_id="s1",
            cursor="0010",
            tenant_id="tenant_a",
            source_machine_id="machine-b",
            content_hash="h1",
            rows_synced=10,
            updated_at=ts,
        )
        self.assertTrue(store.set_watermark(wm_failover))
        self.assertEqual(store.write_count, 2)
        loaded2 = store.get_watermark("s1", tenant_id="tenant_a")
        assert loaded2 is not None
        self.assertEqual(loaded2.source_machine_id, "machine-b")

        # Bug 8: regression fails closed with SyncConflictError.
        with self.assertRaises(SyncConflictError):
            store.set_watermark(
                SyncWatermark(stream_id="s1", cursor="0005", tenant_id="tenant_a", rows_synced=5)
            )
        self.assertEqual(store.write_count, 2)

        # Bug 8: concurrent first-insert race resolves cleanly without overwriting newer cursor.
        state["inject_first_insert_race"] = {
            "tenant_id": "tenant_a",
            "namespace": "default",
            "stream_id": "race_stream",
            "source_machine_id": "machine-a",
            "cursor": "10",
            "content_hash": "h10",
            "rows_synced": 10,
            "metadata_json": {},
            "updated_at": datetime(2026, 1, 15, 12, 0, 0, 123000, tzinfo=UTC),
        }
        with self.assertRaises(SyncConflictError):
            store.set_watermark(
                SyncWatermark(
                    stream_id="race_stream",
                    cursor="2",
                    tenant_id="tenant_a",
                    rows_synced=2,
                )
            )

        # PostgresReplicaSink propagates tenant_id, rejects None key, and rolls back stream_tx.
        self.assertEqual(
            sink.upsert_batch("docs", [{"id": "1", "seq": "1"}], tenant_id="tenant_a"),
            1,
        )
        self.assertEqual(sink.row_count("docs", tenant_id="tenant_a"), 1)
        self.assertEqual(state["last_tenant_id"], "tenant_a")
        with self.assertRaises(ValueError):
            sink.upsert_batch("docs", [{"id": None, "seq": "2"}], tenant_id="tenant_a")

        writes_before = sink.batch_writes
        with self.assertRaises(RuntimeError), sink.stream_transaction(tenant_id="tenant_a"):
            sink.upsert_batch("docs", [{"id": "2", "seq": "2"}], tenant_id="tenant_a")
            raise RuntimeError("abort stream")
        self.assertEqual(sink.batch_writes, writes_before)
        self.assertEqual(sink.row_count("docs", tenant_id="tenant_a"), 1)

        # list_watermarks & delete_watermark also propagate tenant_id.
        self.assertEqual(len(store.list_watermarks(tenant_id="tenant_a")), 2)
        self.assertTrue(store.delete_watermark("s1", tenant_id="tenant_a"))

    def test_bug33_format_pg_timestamp_handles_utc_offset_naive_and_str(self) -> None:
        utc_dt = datetime(2026, 1, 15, 12, 0, 0, 123000, tzinfo=UTC)
        plus2 = datetime(2026, 1, 15, 14, 0, 0, 123000, tzinfo=timezone(timedelta(hours=2)))
        naive = datetime(2026, 1, 15, 12, 0, 0, 123000)
        self.assertEqual(format_pg_timestamp(utc_dt), "2026-01-15T12:00:00.123Z")
        self.assertEqual(format_pg_timestamp(plus2), "2026-01-15T12:00:00.123Z")
        self.assertEqual(format_pg_timestamp(naive), "2026-01-15T12:00:00.123Z")
        self.assertEqual(
            format_pg_timestamp("2026-01-15T12:00:00.123Z"),
            "2026-01-15T12:00:00.123Z",
        )

    def test_bug38_postgres_execute_autocommit_runs_outside_tx_and_restores_state(self) -> None:
        cfg = PostgresConfig(
            dsn="postgresql://localhost/db",
            schema="norma_vec",
            owner_role="norma_owner",
            statement_timeout_ms=500,
        )
        pg, state = _make_fake_pg_backend(cfg)

        sql = (
            "CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_norma_vec_hnsw_cosine "
            "ON norma_vec.__norma_vectors USING hnsw (embedding vector_cosine_ops)"
        )
        pg.execute_autocommit(sql)
        matching = [e for e in state["events"] if "CREATE INDEX CONCURRENTLY" in e["sql"]]
        self.assertEqual(len(matching), 1)
        self.assertTrue(matching[0]["autocommit"])
        self.assertFalse(matching[0]["in_tx"])
        self.assertTrue(any("RESET statement_timeout" in e["sql"] for e in state["events"]))

        # Even if DDL raises, autocommit is restored to False for pooled reuse.
        state["fail_on"] = "CREATE INDEX CONCURRENTLY"
        with self.assertRaises(RuntimeError):
            pg.execute_autocommit(sql)
        with pg._pool.connection() as conn:
            self.assertFalse(conn.autocommit)


if __name__ == "__main__":
    unittest.main()
