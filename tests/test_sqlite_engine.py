"""Tests for SQLiteBackend concurrency lanes, atomic rebuild, migrations, and snapshots."""

from __future__ import annotations

import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path

from norma.core import (
    MigrationSpec,
    SchemaChecksumMismatchError,
    VectorRecord,
    default_registry,
)
from norma.retrieval import SNAPSHOT_FORMAT, SQLiteVectorBackend
from norma.storage import MigrationRunner, SQLiteBackend, ensure_additive_columns


class TestSQLiteEngine(unittest.TestCase):
    def test_wal_bulk_read_lane_and_concurrent_reads_writes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "engine.db"
            with SQLiteBackend(db_path) as db:
                mode = db.query("PRAGMA journal_mode")[0]["journal_mode"]
                self.assertEqual(str(mode).lower(), "wal")
                db.execute("CREATE TABLE kv(k TEXT PRIMARY KEY, v INTEGER)")

                # BulkReadLane enforces query_only=ON.
                with db.bulk_read() as bulk_conn, self.assertRaises(sqlite3.OperationalError):
                    bulk_conn.execute("INSERT INTO kv VALUES ('bad', 1)")

                errors: list[Exception] = []

                def writer() -> None:
                    try:
                        for i in range(40):
                            with db.transaction() as conn:
                                conn.execute(
                                    "INSERT OR REPLACE INTO kv(k, v) VALUES (?, ?)",
                                    (f"k{i}", i),
                                )
                    except Exception as exc:  # pragma: no cover
                        errors.append(exc)

                def reader() -> None:
                    try:
                        for _ in range(40):
                            db.query("SELECT COUNT(*) AS n FROM kv")
                    except Exception as exc:  # pragma: no cover
                        errors.append(exc)

                threads = [
                    threading.Thread(target=writer),
                    threading.Thread(target=reader),
                    threading.Thread(target=reader),
                ]
                for t in threads:
                    t.start()
                for t in threads:
                    t.join()

                self.assertEqual(errors, [])
                self.assertEqual(db.query("SELECT COUNT(*) AS n FROM kv")[0]["n"], 40)

    def test_nested_transaction_savepoint_rollback(self) -> None:
        with SQLiteBackend(":memory:") as db:
            db.execute("CREATE TABLE items(id INTEGER PRIMARY KEY)")
            with db.transaction() as conn:
                conn.execute("INSERT INTO items VALUES (1)")
                with self.assertRaises(RuntimeError), db.transaction() as inner:
                    inner.execute("INSERT INTO items VALUES (2)")
                    raise RuntimeError("abort inner")
            rows = db.query("SELECT id FROM items ORDER BY id")
            self.assertEqual(rows, [{"id": 1}])

    def test_atomic_rebuild_preserves_live_db_on_failure_and_swaps_on_success(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "rebuild.db"
            with SQLiteBackend(db_path) as db:
                db.execute("CREATE TABLE docs(id TEXT PRIMARY KEY)")
                db.execute("INSERT INTO docs VALUES ('v1')")

                # Failing rebuild must leave live database untouched.
                def failing_builder(conn: sqlite3.Connection) -> None:
                    conn.execute("CREATE TABLE docs(id TEXT PRIMARY KEY)")
                    raise RuntimeError("boom during staging")

                with self.assertRaises(RuntimeError):
                    db.atomic_rebuild(failing_builder)
                self.assertEqual(db.query("SELECT id FROM docs"), [{"id": "v1"}])

                # Successful rebuild atomically swaps content.
                def good_builder(conn: sqlite3.Connection) -> None:
                    conn.execute("CREATE TABLE docs(id TEXT PRIMARY KEY)")
                    conn.execute("INSERT INTO docs VALUES ('v2')")

                db.atomic_rebuild(good_builder, keep_backup=True)
                self.assertEqual(db.query("SELECT id FROM docs"), [{"id": "v2"}])
                self.assertTrue(db_path.with_suffix(".db.bak").is_file())

    def test_migration_runner_and_additive_columns(self) -> None:
        with SQLiteBackend(":memory:") as db:
            runner = MigrationRunner(db)
            m1 = MigrationSpec(
                version=1,
                name="create_items",
                sql="CREATE TABLE items(id TEXT PRIMARY KEY, title TEXT);",
            )
            m2 = MigrationSpec(
                version=2,
                name="add_index",
                sql="CREATE INDEX idx_items_title ON items(title);",
            )
            applied1 = runner.apply([m2, m1])
            self.assertEqual([m.version for m in applied1], [1, 2])
            self.assertEqual(runner.apply([m1, m2]), [])

            # Mutating an already-applied migration fails closed with checksum mismatch.
            tampered = MigrationSpec(
                version=1,
                name="create_items",
                sql="CREATE TABLE items(id TEXT PRIMARY KEY, title TEXT, extra TEXT);",
            )
            with self.assertRaises(SchemaChecksumMismatchError):
                runner.apply([tampered, m2])

            added = ensure_additive_columns(
                db,
                "items",
                {"title": "TEXT", "collection": "TEXT", "provenance_json": "TEXT"},
            )
            self.assertEqual(added, ["collection", "provenance_json"])
            self.assertEqual(
                ensure_additive_columns(db, "items", {"collection": "TEXT"}),
                [],
            )

    def test_registry_opens_sqlite_uri_and_exports_immutable_vector_snapshot(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "store.db"
            snap_path = Path(tmp) / "gen1.snapshot.db"
            db = default_registry.open(f"sqlite://{db_path}")
            try:
                vec = SQLiteVectorBackend(db)
                gen = vec.create_generation(model_id="embed-v1", dimension=2, generation_id="g1")
                vec.upsert_vectors(
                    gen.generation_id,
                    [VectorRecord(record_id="c1", values=(3.0, 4.0), parent_id="doc1")],
                )
                meta = vec.export_snapshot("g1", snap_path)
                self.assertEqual(meta["format"], SNAPSHOT_FORMAT)
                self.assertEqual(meta["count"], 1)

                # Publishing to an existing snapshot path must fail closed.
                with self.assertRaises(FileExistsError):
                    vec.export_snapshot("g1", snap_path)

                # Snapshot is readable independently in read-only mode.
                ro = sqlite3.connect(f"{snap_path.as_uri()}?mode=ro", uri=True)
                try:
                    count = ro.execute("SELECT COUNT(*) FROM vectors").fetchone()[0]
                    self.assertEqual(count, 1)
                finally:
                    ro.close()
            finally:
                db.close()

    def test_concurrent_reader_uses_pool_while_writer_holds_transaction(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "concurrent.db"
            with SQLiteBackend(db_path) as db:
                db.execute("CREATE TABLE kv(k TEXT PRIMARY KEY, v INTEGER)")
                db.execute("INSERT INTO kv VALUES ('committed', 1)")

                in_tx = threading.Event()
                release_tx = threading.Event()
                writer_errors: list[Exception] = []

                def writer() -> None:
                    try:
                        with db.transaction() as conn:
                            conn.execute("INSERT INTO kv VALUES ('uncommitted', 2)")
                            # Writer thread sees its own uncommitted row via writer connection.
                            own_rows = db.query("SELECT k FROM kv ORDER BY k")
                            if len(own_rows) != 2:
                                raise AssertionError(f"expected 2 rows in tx, got {own_rows}")
                            in_tx.set()
                            if not release_tx.wait(timeout=3.0):
                                raise TimeoutError("reader blocked on writer transaction")
                    except Exception as exc:  # pragma: no cover
                        writer_errors.append(exc)
                        in_tx.set()

                t = threading.Thread(target=writer)
                t.start()
                self.assertTrue(in_tx.wait(timeout=3.0))
                try:
                    # Concurrent reader thread must read committed snapshot via reader pool
                    # without blocking on the active writer transaction lock.
                    rows = db.query("SELECT k, v FROM kv ORDER BY k")
                    self.assertEqual(rows, [{"k": "committed", "v": 1}])
                finally:
                    release_tx.set()
                    t.join(timeout=3.0)

                self.assertEqual(writer_errors, [])
                self.assertEqual(len(db.query("SELECT k FROM kv")), 2)

    def test_export_snapshot_cleans_staging_file_on_write_error(self) -> None:
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "store.db"
            snap_path = Path(tmp) / "broken.snapshot.db"
            with SQLiteBackend(db_path) as db:
                vec = SQLiteVectorBackend(db)
                vec.create_generation(model_id="embed-v1", dimension=2, generation_id="g1")
                with (
                    patch(
                        "norma.retrieval.vector.sqlite3.connect", side_effect=OSError("disk full")
                    ),
                    self.assertRaises(OSError),
                ):
                    vec.export_snapshot("g1", snap_path)
                leftovers = list(Path(tmp).glob(".norma-vsnap-*"))
                self.assertEqual(leftovers, [])


if __name__ == "__main__":
    unittest.main()
