"""Deterministic work-invariant and hybrid RRF retrieval tests."""

from __future__ import annotations

import unittest

from norma.core import FullTextDocument, SyncWatermark, VectorRecord
from norma.retrieval import (
    HybridRetriever,
    SQLiteFullTextBackend,
    SQLiteVectorBackend,
)
from norma.storage import SQLiteBackend, SQLiteSyncStateStore


class TestWorkInvariants(unittest.TestCase):
    def test_zero_fts_mutations_on_identical_or_metadata_only_updates(self) -> None:
        with SQLiteBackend(":memory:") as db:
            fts = SQLiteFullTextBackend(db)
            doc = FullTextDocument(
                doc_id="d1",
                title="增量索引设计",
                body="Metadata updates must never trigger expensive FTS5 rewrites.",
                collection="design",
                metadata={"stars": 1},
            )
            self.assertTrue(fts.upsert_document(doc))
            self.assertEqual(fts.fts_mutation_count, 1)

            # Exact re-upsert: 0 FTS mutations.
            self.assertFalse(fts.upsert_document(doc))
            self.assertEqual(fts.fts_mutation_count, 1)

            # Metadata-only update: refreshes metadata_json, 0 FTS mutations.
            doc_meta_only = FullTextDocument(
                doc_id="d1",
                title="增量索引设计",
                body="Metadata updates must never trigger expensive FTS5 rewrites.",
                collection="design",
                metadata={"stars": 2},
            )
            self.assertFalse(fts.upsert_document(doc_meta_only))
            self.assertEqual(fts.fts_mutation_count, 1)
            hits = fts.search("增量索引")
            self.assertEqual(len(hits), 1)
            self.assertEqual(hits[0].metadata, {"stars": 2})

            # Body change: exactly 1 additional FTS mutation.
            doc_body_changed = FullTextDocument(
                doc_id="d1",
                title="增量索引设计",
                body="Updated body triggers FTS5 rewrite.",
                collection="design",
                metadata={"stars": 2},
            )
            self.assertTrue(fts.upsert_document(doc_body_changed))
            self.assertEqual(fts.fts_mutation_count, 2)

    def test_zero_sync_writes_on_unchanged_watermark(self) -> None:
        with SQLiteBackend(":memory:") as db:
            sync = SQLiteSyncStateStore(db)
            wm = SyncWatermark(stream_id="notes", cursor="c-10", content_hash="h1", rows_synced=10)
            self.assertTrue(sync.set_watermark(wm))
            self.assertEqual(sync.write_count, 1)
            self.assertFalse(sync.set_watermark(wm))
            self.assertEqual(sync.write_count, 1)

    def test_hybrid_rrf_fuses_cjk_fts_and_parent_deduped_vectors(self) -> None:
        with SQLiteBackend(":memory:") as db:
            fts = SQLiteFullTextBackend(db)
            vec = SQLiteVectorBackend(db)
            fts.upsert_document(
                FullTextDocument(doc_id="doc-a", title="向量检索", body="单机 SQLite 混合检索")
            )
            fts.upsert_document(
                FullTextDocument(doc_id="doc-b", title="日志归档", body="单机 SQLite WAL 检查点")
            )

            gen = vec.create_generation(model_id="m1", dimension=2)
            vec.upsert_vectors(
                gen.generation_id,
                [
                    VectorRecord(record_id="doc-a#1", values=(1.0, 0.0), parent_id="doc-a"),
                    VectorRecord(record_id="doc-a#2", values=(0.95, 0.05), parent_id="doc-a"),
                    VectorRecord(record_id="doc-b#1", values=(0.2, 0.98), parent_id="doc-b"),
                    VectorRecord(record_id="doc-c#1", values=(0.9, 0.1), parent_id="doc-c"),
                ],
            )
            vec.activate_generation(gen.generation_id)

            retriever = HybridRetriever(fts=fts, vector=vec)
            hits = retriever.search(
                "混合检索",
                query_vector=(1.0, 0.0),
                model_id="m1",
                limit=5,
            )
            # doc-a appears in both FTS (#1) and Vector (#1), so it must rank strictly first.
            self.assertEqual(hits[0].doc_id, "doc-a")
            self.assertEqual(hits[0].fts_rank, 1)
            self.assertEqual(hits[0].vector_rank, 1)
            # Parent deduplication ensures doc-a appears once even with 2 matching chunks.
            self.assertEqual([h.doc_id for h in hits].count("doc-a"), 1)

    def test_cjk_bigram_phrase_precision_avoids_scattered_false_positives(self) -> None:
        with SQLiteBackend(":memory:") as db:
            fts = SQLiteFullTextBackend(db)
            fts.upsert_document(
                FullTextDocument(doc_id="exact", body="增量物化视图支持高效增量刷新")
            )
            fts.upsert_document(
                FullTextDocument(
                    doc_id="scattered",
                    body="性能增高了，质量很好，物理磁盘优化完毕",
                )
            )
            hits = fts.search("增量物化", limit=5)
            self.assertEqual([h.doc_id for h in hits], ["exact"])

    def test_vector_numpy_and_python_scoring_parity(self) -> None:
        with SQLiteBackend(":memory:") as db:
            vec_py = SQLiteVectorBackend(db, prefer_numpy=False)
            gen = vec_py.create_generation(model_id="m1", dimension=3)
            vec_py.upsert_vectors(
                gen.generation_id,
                [
                    VectorRecord(record_id="a", values=(1.0, 0.0, 0.0)),
                    VectorRecord(record_id="b", values=(0.7, 0.7, 0.0)),
                    VectorRecord(record_id="c", values=(0.0, 1.0, 0.0)),
                ],
            )
            vec_py.activate_generation(gen.generation_id)
            py_hits = vec_py.search((0.9, 0.1, 0.0), model_id="m1", limit=3)

            vec_fast = SQLiteVectorBackend(db, prefer_numpy=True)
            fast_hits = vec_fast.search((0.9, 0.1, 0.0), model_id="m1", limit=3)
            self.assertEqual([h.record_id for h in py_hits], [h.record_id for h in fast_hits])
            for h1, h2 in zip(py_hits, fast_hits, strict=True):
                self.assertAlmostEqual(h1.score, h2.score, places=5)


if __name__ == "__main__":
    unittest.main()
