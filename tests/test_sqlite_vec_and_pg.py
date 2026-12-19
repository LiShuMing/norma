"""Offline contract tests for PostgreSQL FTS/pgvector/ReplicaSink and sqlite-vec vec0 path."""

from __future__ import annotations

import unittest
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any
from unittest.mock import patch

from norma.core import (
    FullTextDocument,
    QueryBudgetExceededError,
    SyncWatermark,
    VectorDimensionError,
    VectorModelMismatchError,
    VectorRecord,
)
from norma.retrieval import (
    PgVectorBackend,
    PostgresFullTextBackend,
    SQLiteVectorBackend,
    format_pgvector_literal,
    vec0_table_name,
)
from norma.storage import (
    PostgresConfig,
    PostgresReplicaSink,
    PostgresSyncStateStore,
    SQLiteBackend,
    SQLiteSyncStateStore,
    WatermarkReplicaPusher,
)


class _RecordingPostgresBackend:
    """Minimal recording fake verifying exact SQL/parameter contracts without a live PG server."""

    def __init__(self, *, enable_pgvector: bool = True, schema: str = "norma_test") -> None:
        self.config = PostgresConfig(
            dsn="postgresql://localhost/test",
            schema=schema,
            enable_pgvector=enable_pgvector,
        )
        self.executed: list[tuple[str, tuple[Any, ...]]] = []
        self._query_responder: Any = lambda _sql, _params: []

    def set_query_responder(self, fn: Any) -> None:
        self._query_responder = fn

    def execute(self, sql: str, params: Any = ()) -> int:
        self.executed.append((sql.strip(), tuple(params)))
        return 1

    def query(self, sql: str, params: Any = ()) -> list[dict[str, Any]]:
        self.executed.append((sql.strip(), tuple(params)))
        return list(self._query_responder(sql, tuple(params)))

    @contextmanager
    def transaction(self) -> Iterator[_RecordingPostgresBackend]:
        yield self

    def close(self) -> None:
        return None


class TestPostgresAdaptersAndSqliteVec(unittest.TestCase):
    def test_format_pgvector_literal_and_vec0_name(self) -> None:
        self.assertEqual(format_pgvector_literal([1.0, 0.5, -0.25]), "[1,0.5,-0.25]")
        t1 = vec0_table_name("gen-abc")
        self.assertTrue(t1.startswith("__norma_vec0_"))
        self.assertEqual(t1, vec0_table_name("gen-abc"))
        self.assertNotEqual(t1, vec0_table_name("gen-def"))

    def test_postgres_fts_backend_sql_and_noop_idempotency(self) -> None:
        pg = _RecordingPostgresBackend()
        stored: dict[tuple[str, str], dict[str, Any]] = {}

        def responder(sql: str, params: tuple[Any, ...]) -> list[dict[str, Any]]:
            if "SELECT content_hash" in sql:
                key = (str(params[0]), str(params[1]))
                return [stored[key]] if key in stored else []
            if "websearch_to_tsquery" in sql:
                return [
                    {
                        "doc_id": "d1",
                        "namespace": "default",
                        "rank_score": 0.9,
                        "body": "WAL checkpoints",
                        "metadata_json": {"tag": "db"},
                    }
                ]
            if "COUNT(*)" in sql:
                return [{"n": len(stored)}]
            return []

        pg.set_query_responder(responder)
        fts = PostgresFullTextBackend(pg)  # type: ignore[arg-type]
        self.assertTrue(fts.capabilities().supports_fts)

        doc = FullTextDocument(doc_id="d1", title="SQLite", body="WAL checkpoints")
        self.assertTrue(fts.upsert_document(doc))
        # Record stored hash to simulate idempotent re-upsert.
        insert_call = [c for c in pg.executed if "INSERT INTO" in c[0]][-1]
        stored[("default", "d1")] = {
            "content_hash": insert_call[1][5],
            "metadata_json": "{}",
        }
        self.assertFalse(fts.upsert_document(doc))
        self.assertEqual(fts.fts_mutation_count, 1)

        hits = fts.search("WAL", collection="notes", limit=5)
        self.assertEqual([h.doc_id for h in hits], ["d1"])
        self.assertEqual(hits[0].metadata, {"tag": "db"})
        self.assertTrue(fts.delete_document("d1"))

    def test_pgvector_backend_generation_guards_and_sql_operators(self) -> None:
        pg = _RecordingPostgresBackend(enable_pgvector=True)
        gen_row = {
            "generation_id": "g1",
            "tenant_id": "default",
            "namespace": "default",
            "model_id": "emb-v1",
            "dimension": 2,
            "metric": "cosine",
            "chunker_version": "v1",
            "status": "active",
            "vector_count": 1,
            "created_at": "2026-12-19T00:00:00Z",
            "activated_at": "2026-12-19T00:00:01Z",
            "source_machine_id": "local",
        }

        def responder(sql: str, _params: tuple[Any, ...]) -> list[dict[str, Any]]:
            if "FROM norma_test.__norma_vector_generations" in sql:
                return [gen_row]
            if "embedding <=>" in sql:
                return [
                    {
                        "record_id": "v1",
                        "namespace": "default",
                        "parent_id": "p1",
                        "version": "sha1",
                        "metadata_json": {"k": 1},
                        "score": 0.99,
                    }
                ]
            return []

        pg.set_query_responder(responder)
        vec = PgVectorBackend(pg)  # type: ignore[arg-type]
        self.assertTrue(vec.capabilities().supports_ann_index)
        self.assertEqual(
            vec.upsert_vectors("g1", [VectorRecord(record_id="v1", values=(3.0, 4.0))]),
            1,
        )

        # Fail-closed checks before querying DB.
        with self.assertRaises(VectorModelMismatchError):
            vec.search((1.0, 0.0), model_id="wrong-model")
        with self.assertRaises(VectorDimensionError):
            vec.search((1.0, 0.0, 0.0), model_id="emb-v1")
        with self.assertRaises(QueryBudgetExceededError):
            vec.search((1.0, 0.0), model_id="emb-v1", deadline_seconds=-1.0)

        hits = vec.search((1.0, 0.0), model_id="emb-v1", filter_ids={"v1"}, limit=3)
        self.assertEqual([h.record_id for h in hits], ["v1"])
        self.assertTrue(any("embedding <=> %s::vector" in sql for sql, _ in pg.executed))
        self.assertTrue(any("record_id = ANY(%s)" in sql for sql, _ in pg.executed))

    def test_postgres_sync_state_and_replica_sink_with_pusher(self) -> None:
        pg = _RecordingPostgresBackend()
        pg_state = PostgresSyncStateStore(pg)  # type: ignore[arg-type]
        wm = SyncWatermark(stream_id="events", cursor="0010", rows_synced=10)
        self.assertTrue(pg_state.set_watermark(wm))
        self.assertEqual(pg_state.write_count, 1)

        with SQLiteBackend(":memory:") as src_db:
            local_state = SQLiteSyncStateStore(src_db)
            pg_sink = PostgresReplicaSink(pg, key_field="id")  # type: ignore[arg-type]
            pusher = WatermarkReplicaPusher(local_state, pg_sink, batch_size=2)
            pushed = pusher.push_stream(
                "docs",
                iter([{"id": "1", "seq": "0001"}, {"id": "2", "seq": "0002"}]),
                cursor_field="seq",
            )
            self.assertEqual(pushed.rows_synced, 2)
            self.assertEqual(pg_sink.batch_writes, 1)
            self.assertTrue(any("norma_test.__norma_replica_rows" in sql for sql, _ in pg.executed))

    def test_sqlite_vector_gracefully_handles_vec0_fallback(self) -> None:
        with (
            SQLiteBackend(":memory:") as db,
            patch("norma.retrieval.vector._try_load_sqlite_vec", return_value=False),
        ):
            vec = SQLiteVectorBackend(db, prefer_sqlite_vec=True, prefer_numpy=False)
            self.assertEqual(vec.acceleration_tier, "python-f32")
            self.assertFalse(vec.capabilities().supports_ann_index)
            gen = vec.create_generation(model_id="m1", dimension=2)
            vec.upsert_vectors(gen.generation_id, [VectorRecord(record_id="a", values=(1, 0))])
            vec.activate_generation(gen.generation_id)
            hits = vec.search((1.0, 0.0), model_id="m1")
            self.assertEqual([h.record_id for h in hits], ["a"])

    def test_sqlite_vector_real_vec0_l1_search(self) -> None:
        from norma.retrieval import sqlite_vec_available

        if not sqlite_vec_available():
            self.skipTest("sqlite-vec extension not installed")
        with SQLiteBackend(":memory:") as db:
            vec = SQLiteVectorBackend(db, prefer_sqlite_vec=True)
            self.assertEqual(vec.acceleration_tier, "sqlite-vec")
            self.assertTrue(vec.capabilities().supports_ann_index)
            gen = vec.create_generation(model_id="vec0-m1", dimension=3, metric="cosine")
            vec.upsert_vectors(
                gen.generation_id,
                [
                    VectorRecord(record_id="a", values=(1.0, 0.0, 0.0)),
                    VectorRecord(record_id="b", values=(0.0, 1.0, 0.0)),
                    VectorRecord(record_id="c", values=(0.8, 0.6, 0.0)),
                ],
            )
            vec.activate_generation(gen.generation_id)
            hits = vec.search((0.95, 0.05, 0.0), model_id="vec0-m1", limit=2)
            self.assertEqual([h.record_id for h in hits], ["a", "c"])
            self.assertGreater(hits[0].score, hits[1].score)

    def test_sqlite_backup_to_sha256_text_and_pg_hnsw_index(self) -> None:
        import tempfile
        from pathlib import Path

        from norma.blobs import sha256_bytes, sha256_text
        from norma.core import NormaError
        from norma.storage import SQLiteConfig

        self.assertEqual(sha256_text("hello"), sha256_bytes(b"hello"))

        with tempfile.TemporaryDirectory() as td:
            src_path = Path(td) / "live.db"
            dst_path = Path(td) / "backups" / "snap.db"
            with SQLiteBackend(src_path) as db:
                db.execute("CREATE TABLE kv(k TEXT PRIMARY KEY, v TEXT)")
                db.execute("INSERT INTO kv VALUES('a', '1')")
                out = db.backup_to(dst_path)
            self.assertEqual(out, dst_path.resolve())
            with SQLiteBackend(SQLiteConfig(path=dst_path, read_only=True)) as ro:
                self.assertEqual(ro.query("SELECT v FROM kv WHERE k = 'a'"), [{"v": "1"}])

        pg = _RecordingPostgresBackend(enable_pgvector=True)
        vec = PgVectorBackend(pg)  # type: ignore[arg-type]
        idx = vec.create_hnsw_index(metric="cosine", m=16, ef_construction=64, concurrently=True)
        self.assertEqual(idx, "idx_norma_vec_hnsw_cosine")
        self.assertTrue(
            any("USING hnsw (embedding vector_cosine_ops)" in sql for sql, _ in pg.executed)
        )

        pg_no_ext = _RecordingPostgresBackend(enable_pgvector=False)
        vec_no_ext = PgVectorBackend(pg_no_ext)  # type: ignore[arg-type]
        with self.assertRaises(NormaError):
            vec_no_ext.create_hnsw_index()


if __name__ == "__main__":
    unittest.main()
