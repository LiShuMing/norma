"""Reusable Technology Compatibility Kit (TCK) contract test mixins.

Any built-in or external backend can inherit these mixins inside a ``unittest.TestCase``
subclass to prove behavioral equivalence across Norma's SPI contracts.
"""

from __future__ import annotations

import unittest
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    _TestCaseBase = unittest.TestCase
else:
    _TestCaseBase = object

from norma.core.errors import (
    QueryBudgetExceededError,
    VectorDimensionError,
    VectorModelMismatchError,
)
from norma.core.protocols import FullTextBackend, SyncStateStore, VectorBackend
from norma.core.types import FullTextDocument, SyncWatermark, VectorRecord


class FullTextContractMixin(_TestCaseBase):
    """Contract suite every :class:`FullTextBackend` must pass."""

    def make_fts_backend(self) -> FullTextBackend:
        raise NotImplementedError

    def test_fts_upsert_search_delete_and_idempotency(self) -> None:
        backend = self.make_fts_backend()
        try:
            self.assertTrue(backend.capabilities().supports_fts)
            doc1 = FullTextDocument(
                doc_id="d1",
                title="Storage Architecture",
                body="WAL mode and hybrid vector search in SQLite.",
                collection="notes",
            )
            doc2 = FullTextDocument(
                doc_id="d2",
                title="中文检索测试",
                body="增量物化视图与单机检索引擎验证。",
                collection="cjk",
            )
            self.assertTrue(backend.upsert_document(doc1))
            # Idempotent re-upsert must report 0 index mutations.
            self.assertFalse(backend.upsert_document(doc1))
            self.assertTrue(backend.upsert_document(doc2))
            self.assertEqual(backend.document_count(), 2)

            hits = backend.search("WAL SQLite", limit=5)
            self.assertEqual([h.doc_id for h in hits], ["d1"])

            # Guarded search must not crash on punctuation / FTS operators.
            punct_hits = backend.search('SQLite: "WAL" (AND) * - ^', limit=5)
            self.assertEqual([h.doc_id for h in punct_hits], ["d1"])

            # Collection filter isolates matches.
            self.assertEqual(backend.search("WAL", collection="cjk"), [])
            self.assertEqual([h.doc_id for h in backend.search("WAL", collection="notes")], ["d1"])

            if backend.capabilities().supports_cjk_tokenizer:
                cjk_hits = backend.search("增量物化", limit=5)
                self.assertEqual([h.doc_id for h in cjk_hits], ["d2"])

            self.assertTrue(backend.delete_document("d1"))
            self.assertFalse(backend.delete_document("d1"))
            self.assertEqual(backend.document_count(), 1)
        finally:
            backend.close()

    def test_fts_namespace_isolation(self) -> None:
        backend = self.make_fts_backend()
        try:
            backend.upsert_document(
                FullTextDocument(doc_id="same", body="alpha shared token", namespace="ns-a")
            )
            backend.upsert_document(
                FullTextDocument(doc_id="same", body="beta shared token", namespace="ns-b")
            )
            hits_a = backend.search("alpha", namespace="ns-a")
            hits_b = backend.search("alpha", namespace="ns-b")
            self.assertEqual([h.doc_id for h in hits_a], ["same"])
            self.assertEqual(hits_b, [])
            self.assertEqual(backend.document_count(namespace="ns-a"), 1)
            self.assertEqual(backend.document_count(namespace="ns-b"), 1)
        finally:
            backend.close()


class VectorContractMixin(_TestCaseBase):
    """Contract suite every :class:`VectorBackend` must pass."""

    def make_vector_backend(self) -> VectorBackend:
        raise NotImplementedError

    def test_vector_generation_lifecycle_and_fail_closed_checks(self) -> None:
        backend = self.make_vector_backend()
        try:
            self.assertTrue(backend.capabilities().supports_vector_search)
            self.assertIsNone(backend.active_generation())

            gen1 = backend.create_generation(model_id="embed-v1", dimension=3)
            self.assertEqual(gen1.status, "building")
            count = backend.upsert_vectors(
                gen1.generation_id,
                [
                    VectorRecord(record_id="v1", values=(1.0, 0.0, 0.0), parent_id="p1"),
                    VectorRecord(record_id="v2", values=(0.0, 1.0, 0.0), parent_id="p2"),
                    VectorRecord(record_id="v3", values=(0.8, 0.6, 0.0), parent_id="p1"),
                ],
            )
            self.assertEqual(count, 3)

            # Dimension mismatch must fail closed.
            with self.assertRaises(VectorDimensionError):
                backend.upsert_vectors(
                    gen1.generation_id,
                    [VectorRecord(record_id="bad", values=(1.0, 0.0))],
                )

            active1 = backend.activate_generation(gen1.generation_id)
            self.assertEqual(active1.status, "active")
            self.assertEqual(backend.active_generation().generation_id, gen1.generation_id)  # type: ignore[union-attr]

            # Exact cosine ranking + scalar pre-filter.
            hits = backend.search((1.0, 0.0, 0.0), model_id="embed-v1", limit=3, min_score=0.5)
            self.assertEqual([h.record_id for h in hits], ["v1", "v3"])
            filtered = backend.search(
                (1.0, 0.0, 0.0),
                model_id="embed-v1",
                limit=3,
                filter_ids={"v2", "v3"},
            )
            self.assertEqual([h.record_id for h in filtered], ["v3", "v2"])

            # Model fingerprint mismatch must fail closed.
            with self.assertRaises(VectorModelMismatchError):
                backend.search((1.0, 0.0, 0.0), model_id="embed-v2")

            # Query dimension mismatch must fail closed.
            with self.assertRaises(VectorDimensionError):
                backend.search((1.0, 0.0), model_id="embed-v1")

            # Dual-generation atomic pointer swap to new model + rollback.
            gen2 = backend.create_generation(model_id="embed-v2", dimension=2)
            backend.upsert_vectors(
                gen2.generation_id,
                [VectorRecord(record_id="n1", values=(0.0, 1.0))],
            )
            active2 = backend.activate_generation(gen2.generation_id)
            self.assertEqual(active2.status, "active")
            self.assertEqual(backend.active_generation().generation_id, gen2.generation_id)  # type: ignore[union-attr]
            hits2 = backend.search((0.0, 1.0), model_id="embed-v2")
            self.assertEqual([h.record_id for h in hits2], ["n1"])

            # Roll back to gen1 cleanly.
            backend.activate_generation(gen1.generation_id)
            self.assertEqual(backend.active_generation().generation_id, gen1.generation_id)  # type: ignore[union-attr]

            # Expired deadline raises QueryBudgetExceededError.
            with self.assertRaises(QueryBudgetExceededError):
                backend.search(
                    (1.0, 0.0, 0.0),
                    model_id="embed-v1",
                    deadline_seconds=-1.0,
                )
        finally:
            backend.close()


class SyncStateContractMixin(_TestCaseBase):
    """Contract suite every :class:`SyncStateStore` must pass."""

    def make_sync_store(self) -> SyncStateStore:
        raise NotImplementedError

    def teardown_sync_store(self, store: Any) -> None:
        close_fn = getattr(store, "close", None)
        if callable(close_fn):
            close_fn()

    def test_watermark_crud_and_noop_idempotency(self) -> None:
        store = self.make_sync_store()
        try:
            self.assertIsNone(store.get_watermark("events"))
            wm1 = SyncWatermark(
                stream_id="events",
                cursor="100",
                content_hash="abc123",
                rows_synced=10,
                metadata={"batch": 1},
            )
            self.assertTrue(store.set_watermark(wm1))
            # Setting identical logical watermark must report False (0-write no-op).
            self.assertFalse(store.set_watermark(wm1))

            loaded = store.get_watermark("events")
            self.assertIsNotNone(loaded)
            assert loaded is not None
            self.assertEqual(loaded.cursor, "100")
            self.assertEqual(loaded.rows_synced, 10)
            self.assertEqual(loaded.metadata, {"batch": 1})

            wm2 = SyncWatermark(stream_id="events", cursor="200", rows_synced=25)
            self.assertTrue(store.set_watermark(wm2))
            self.assertEqual(store.get_watermark("events").cursor, "200")  # type: ignore[union-attr]

            self.assertEqual(len(store.list_watermarks()), 1)
            self.assertTrue(store.delete_watermark("events"))
            self.assertFalse(store.delete_watermark("events"))
            self.assertIsNone(store.get_watermark("events"))
        finally:
            self.teardown_sync_store(store)
