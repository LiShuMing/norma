"""Tests for PostgreSQL adapter contract and WatermarkReplicaPusher incremental sync."""

from __future__ import annotations

import unittest
from unittest.mock import patch

from norma.core import SyncConflictError, UnsupportedCapabilityError, default_registry
from norma.storage import (
    PostgresBackend,
    PostgresConfig,
    SQLiteBackend,
    SQLiteReplicaSink,
    SQLiteSyncStateStore,
    WatermarkReplicaPusher,
    build_pg_schema_ddl,
)


class TestPostgresAndSync(unittest.TestCase):
    def test_postgres_ddl_and_config_validation(self) -> None:
        ddl_vec = build_pg_schema_ddl("norma_app", enable_pgvector=True)
        self.assertTrue(any("CREATE EXTENSION IF NOT EXISTS vector" in s for s in ddl_vec))
        self.assertTrue(any("norma_app.__norma_vectors" in s for s in ddl_vec))
        self.assertTrue(any("embedding vector NOT NULL" in s for s in ddl_vec))

        ddl_plain = build_pg_schema_ddl("public", enable_pgvector=False)
        self.assertFalse(any("CREATE EXTENSION" in s for s in ddl_plain))
        self.assertTrue(any("DOUBLE PRECISION[]" in s for s in ddl_plain))

        with self.assertRaises(ValueError):
            PostgresConfig(dsn="postgresql://localhost/db", schema="bad;drop")
        with self.assertRaises(ValueError):
            PostgresConfig(dsn="postgresql://localhost/db", min_pool_size=5, max_pool_size=2)

    def test_postgres_fails_closed_when_optional_driver_missing(self) -> None:
        self.assertIn("postgresql", default_registry.list_schemes())
        with (
            patch(
                "norma.storage.postgres.importlib.import_module",
                side_effect=ImportError("no psycopg"),
            ),
            self.assertRaises(UnsupportedCapabilityError),
        ):
            PostgresBackend("postgresql://localhost/test")

    def test_watermark_replica_pusher_incremental_idempotent_and_conflict_safe(self) -> None:
        with SQLiteBackend(":memory:") as src_db, SQLiteBackend(":memory:") as dst_db:
            state = SQLiteSyncStateStore(src_db)
            sink = SQLiteReplicaSink(dst_db, key_field="id")
            pusher = WatermarkReplicaPusher(state, sink, batch_size=2)

            rows_batch_1 = [
                {"id": "1", "seq": "0001", "text": "alpha"},
                {"id": "2", "seq": "0002", "text": "beta"},
                {"id": "3", "seq": "0003", "text": "gamma"},
            ]
            wm1 = pusher.push_stream("docs", iter(rows_batch_1), cursor_field="seq")
            self.assertEqual(wm1.cursor, "0003")
            self.assertEqual(wm1.rows_synced, 3)
            self.assertEqual(sink.row_count("docs"), 3)
            self.assertEqual(sink.batch_writes, 2)  # 2 + 1 rows
            self.assertEqual(state.write_count, 1)

            # Re-pushing identical rows performs 0 sink writes and 0 watermark writes.
            wm2 = pusher.push_stream("docs", iter(rows_batch_1), cursor_field="seq")
            self.assertEqual(wm2.cursor, "0003")
            self.assertEqual(sink.batch_writes, 2)
            self.assertEqual(state.write_count, 1)

            # Incremental batch pushes only new rows past "0003".
            rows_batch_2 = [
                *rows_batch_1,
                {"id": "4", "seq": "0004", "text": "delta"},
            ]
            wm3 = pusher.push_stream("docs", iter(rows_batch_2), cursor_field="seq")
            self.assertEqual(wm3.cursor, "0004")
            self.assertEqual(wm3.rows_synced, 4)
            self.assertEqual(sink.row_count("docs"), 4)
            self.assertEqual(sink.batch_writes, 3)

            # Non-monotonic cursor regression raises SyncConflictError.
            bad_rows = [
                {"id": "5", "seq": "0006", "text": "ok"},
                {"id": "6", "seq": "0005", "text": "regressed"},
            ]
            with self.assertRaises(SyncConflictError):
                pusher.push_stream("docs", iter(bad_rows), cursor_field="seq")


if __name__ == "__main__":
    unittest.main()
