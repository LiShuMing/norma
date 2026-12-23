"""Comprehensive regression tests for Domain 5 retrieval bugs (15, 16, 23, 33, 37, 38, 40)."""

from __future__ import annotations

import math
import sqlite3
import tempfile
import threading
import time
import unittest
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from unittest.mock import patch

from norma.core import (
    FullTextDocument,
    NormaError,
    ProviderError,
    QueryBudgetExceededError,
    VectorGeneration,
    VectorHit,
    VectorRecord,
    VectorValidationError,
)
from norma.core.types import FullTextHit
from norma.retrieval import (
    GuardedReranker,
    HybridConfig,
    HybridRetriever,
    PgVectorBackend,
    PostgresFullTextBackend,
    RerankCandidate,
    SQLiteFullTextBackend,
    SQLiteVectorBackend,
    build_guarded_fts_query,
    format_pgvector_literal,
    fuse_channels,
    normalize_cjk_for_fts,
    reciprocal_rank_fusion,
    sqlite_vec_available,
    vec0_table_name,
)
from norma.retrieval.fts import _indexed_content_hash
from norma.storage import PostgresConfig, SQLiteBackend, SQLiteConfig
from norma.testing.fakes import InMemoryFullTextBackend


class _CursorStub:
    def __init__(self, rows: list[dict[str, Any]], rowcount: int = 1) -> None:
        self._rows = list(rows)
        self.rowcount = rowcount

    def fetchone(self) -> dict[str, Any] | None:
        return self._rows.pop(0) if self._rows else None

    def fetchall(self) -> list[dict[str, Any]]:
        out = list(self._rows)
        self._rows.clear()
        return out


class _RlsRecordingPostgresBackend:
    """Offline fake simulating PostgresBackend with RLS, DDL, and autocommit tracking."""

    def __init__(
        self,
        *,
        enable_pgvector: bool = True,
        enable_rls: bool = False,
        schema: str = "norma_reg",
    ) -> None:
        self.config = PostgresConfig(
            dsn="postgresql://localhost/test",
            schema=schema,
            enable_pgvector=enable_pgvector,
            enable_rls=enable_rls,
        )
        self.ddl_calls: list[tuple[str, tuple[Any, ...]]] = []
        self.autocommit_calls: list[tuple[str, tuple[Any, ...]]] = []
        self.query_calls: list[tuple[str, tuple[Any, ...], str | None]] = []
        self.execute_calls: list[tuple[str, tuple[Any, ...], str | None]] = []
        self.tx_calls: list[str | None] = []
        self.tx_statements: list[tuple[str, tuple[Any, ...]]] = []
        self._query_handler: Any = lambda _sql, _params: []
        self._tx_exec_handler: Any = lambda _sql, _params: _CursorStub([], rowcount=1)

    def set_query_handler(self, fn: Any) -> None:
        self._query_handler = fn

    def set_tx_exec_handler(self, fn: Any) -> None:
        self._tx_exec_handler = fn

    def _require_tenant(self, tenant_id: str | None) -> None:
        if self.config.enable_rls and (tenant_id is None or not tenant_id.strip()):
            raise NormaError("tenant_id required when enable_rls=True")

    def execute_ddl(self, sql: str, params: Sequence[Any] = ()) -> int:
        self.ddl_calls.append((sql.strip(), tuple(params)))
        return 1

    def execute_autocommit(self, sql: str, params: Sequence[Any] = ()) -> int:
        self.autocommit_calls.append((sql.strip(), tuple(params)))
        return 1

    def execute(
        self,
        sql: str,
        params: Sequence[Any] = (),
        *,
        tenant_id: str | None = None,
    ) -> int:
        self._require_tenant(tenant_id)
        self.execute_calls.append((sql.strip(), tuple(params), tenant_id))
        return 1

    def query(
        self,
        sql: str,
        params: Sequence[Any] = (),
        *,
        tenant_id: str | None = None,
    ) -> list[dict[str, Any]]:
        self._require_tenant(tenant_id)
        self.query_calls.append((sql.strip(), tuple(params), tenant_id))
        return list(self._query_handler(sql, tuple(params)))

    @contextmanager
    def transaction(self, *, tenant_id: str | None = None) -> Iterator[_TxConnStub]:
        self._require_tenant(tenant_id)
        self.tx_calls.append(tenant_id)
        yield _TxConnStub(self)


class _TxConnStub:
    def __init__(self, owner: _RlsRecordingPostgresBackend) -> None:
        self._owner = owner

    def cursor(self) -> Any:
        return self

    def execute(self, sql: str, params: Sequence[Any] = ()) -> _CursorStub:
        self._owner.tx_statements.append((sql.strip(), tuple(params)))
        res: _CursorStub = self._owner._tx_exec_handler(sql, tuple(params))
        return res


class TestBug15FtsConcurrency(unittest.TestCase):
    def test_bug15_sqlite_fts_concurrent_content_and_metadata_never_clobbers(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "fts_race.db"
            with SQLiteBackend(db_path) as db:
                fts = SQLiteFullTextBackend(db)
                for trial in range(40):
                    doc_id = f"doc-{trial}"
                    c1 = f"alpha_c1_token_{trial} body text"
                    c2 = f"beta_c2_token_{trial} updated text"
                    fts.upsert_document(
                        FullTextDocument(doc_id=doc_id, body=c1, metadata={"tag": "m1"})
                    )
                    barrier = threading.Barrier(2)
                    errors: list[BaseException] = []

                    def writer_content(
                        did: str = doc_id,
                        body: str = c2,
                        b: threading.Barrier = barrier,
                        errs: list[BaseException] = errors,
                    ) -> None:
                        try:
                            b.wait()
                            fts.upsert_document(
                                FullTextDocument(doc_id=did, body=body, metadata={"tag": "m3"})
                            )
                        except BaseException as exc:
                            errs.append(exc)

                    def writer_meta(
                        did: str = doc_id,
                        body: str = c1,
                        b: threading.Barrier = barrier,
                        errs: list[BaseException] = errors,
                    ) -> None:
                        try:
                            b.wait()
                            fts.upsert_document(
                                FullTextDocument(doc_id=did, body=body, metadata={"tag": "m2"})
                            )
                        except BaseException as exc:
                            errs.append(exc)

                    t1 = threading.Thread(target=writer_content)
                    t2 = threading.Thread(target=writer_meta)
                    t1.start()
                    t2.start()
                    t1.join()
                    t2.join()
                    self.assertEqual(errors, [])

                    # Verify linearizable final state: either (c2, m3) or (c1, m2), never (c2, m2).
                    hits_c2 = fts.search(f"beta_c2_token_{trial}")
                    hits_c1 = fts.search(f"alpha_c1_token_{trial}")
                    if hits_c2:
                        self.assertEqual(hits_c2[0].metadata, {"tag": "m3"})
                        self.assertEqual(hits_c1, [])
                    else:
                        self.assertEqual(len(hits_c1), 1)
                        self.assertEqual(hits_c1[0].metadata, {"tag": "m2"})

            # Reopen and confirm persisted state is clean.
            with SQLiteBackend(db_path) as reopened:
                fts_reopened = SQLiteFullTextBackend(reopened)
                retriever = HybridRetriever(fts=fts_reopened)
                for trial in range(40):
                    hits = retriever.search(f"beta_c2_token_{trial}")
                    if hits:
                        self.assertEqual(hits[0].metadata, {"tag": "m3"})

    def test_bug15_sqlite_fts_two_handles_never_clobbers(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "fts_two_handles.db"
            with SQLiteBackend(db_path) as db1, SQLiteBackend(db_path) as db2:
                fts1 = SQLiteFullTextBackend(db1)
                fts2 = SQLiteFullTextBackend(db2)
                for trial in range(25):
                    doc_id = f"hdoc-{trial}"
                    c1 = f"orig_c1_{trial} body"
                    c2 = f"next_c2_{trial} body"
                    fts1.upsert_document(
                        FullTextDocument(doc_id=doc_id, body=c1, metadata={"v": 1})
                    )
                    barrier = threading.Barrier(2)
                    errors: list[BaseException] = []

                    def run1(
                        did: str = doc_id,
                        body: str = c2,
                        b: threading.Barrier = barrier,
                        errs: list[BaseException] = errors,
                    ) -> None:
                        try:
                            b.wait()
                            fts1.upsert_document(
                                FullTextDocument(doc_id=did, body=body, metadata={"v": 3})
                            )
                        except BaseException as exc:
                            errs.append(exc)

                    def run2(
                        did: str = doc_id,
                        body: str = c1,
                        b: threading.Barrier = barrier,
                        errs: list[BaseException] = errors,
                    ) -> None:
                        try:
                            b.wait()
                            fts2.upsert_document(
                                FullTextDocument(doc_id=did, body=body, metadata={"v": 2})
                            )
                        except BaseException as exc:
                            errs.append(exc)

                    t1 = threading.Thread(target=run1)
                    t2 = threading.Thread(target=run2)
                    t1.start()
                    t2.start()
                    t1.join()
                    t2.join()
                    self.assertEqual(errors, [])

                    hits_c2 = fts1.search(f"next_c2_{trial}")
                    if hits_c2:
                        self.assertEqual(hits_c2[0].metadata, {"v": 3})
                    else:
                        hits_c1 = fts1.search(f"orig_c1_{trial}")
                        self.assertEqual(len(hits_c1), 1)
                        self.assertEqual(hits_c1[0].metadata, {"v": 2})

    def test_bug15_postgres_fts_uses_for_update_and_guarded_update_in_tx(self) -> None:
        pg = _RlsRecordingPostgresBackend()
        doc = FullTextDocument(doc_id="d1", title="T", body="B", metadata={"v": 2})
        h = _indexed_content_hash(doc)

        def tx_handler(sql: str, _params: tuple[Any, ...]) -> _CursorStub:
            if "SELECT content_hash" in sql:
                return _CursorStub([{"content_hash": h, "metadata_json": {"v": 1}}])
            if sql.strip().startswith("UPDATE"):
                # Simulate 0 rows updated because content_hash changed concurrently.
                return _CursorStub([], rowcount=0)
            return _CursorStub([], rowcount=1)

        pg.set_tx_exec_handler(tx_handler)
        fts = PostgresFullTextBackend(pg)  # type: ignore[arg-type]
        mutated = fts.upsert_document(doc)
        self.assertTrue(mutated)
        self.assertEqual(fts.fts_mutation_count, 1)
        self.assertEqual(len(pg.tx_calls), 1)
        self.assertTrue(any("FOR UPDATE" in sql for sql, _ in pg.tx_statements))
        self.assertTrue(
            any("UPDATE" in sql and "AND content_hash = %s" in sql for sql, _ in pg.tx_statements)
        )
        self.assertTrue(any("INSERT INTO" in sql for sql, _ in pg.tx_statements))


class TestBug16And23VectorGenerationAtomicity(unittest.TestCase):
    def test_bug16_sqlite_concurrent_activate_and_delete_preserves_active(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "vec_race.db"
            with SQLiteBackend(db_path) as db:
                vec = SQLiteVectorBackend(db, prefer_sqlite_vec=False)
                for trial in range(40):
                    ns = f"ns-{trial}"
                    g0 = vec.create_generation(model_id="m1", dimension=2, namespace=ns)
                    vec.upsert_vectors(
                        g0.generation_id,
                        [VectorRecord(record_id="r0", values=(1.0, 0.0), namespace=ns)],
                    )
                    vec.activate_generation(g0.generation_id)

                    g1 = vec.create_generation(model_id="m1", dimension=2, namespace=ns)
                    vec.upsert_vectors(
                        g1.generation_id,
                        [VectorRecord(record_id="r1", values=(0.0, 1.0), namespace=ns)],
                    )

                    barrier = threading.Barrier(2)
                    act_res: list[object] = []
                    del_res: list[object] = []

                    def do_activate(
                        gid: str = g1.generation_id,
                        b: threading.Barrier = barrier,
                        out: list[object] = act_res,
                    ) -> None:
                        b.wait()
                        try:
                            out.append(vec.activate_generation(gid))
                        except BaseException as exc:
                            out.append(exc)

                    def do_delete(
                        gid: str = g1.generation_id,
                        b: threading.Barrier = barrier,
                        out: list[object] = del_res,
                    ) -> None:
                        b.wait()
                        try:
                            out.append(vec.delete_generation(gid))
                        except BaseException as exc:
                            out.append(exc)

                    t1 = threading.Thread(target=do_activate)
                    t2 = threading.Thread(target=do_delete)
                    t1.start()
                    t2.start()
                    t1.join()
                    t2.join()

                    active = vec.active_generation(namespace=ns)
                    self.assertIsNotNone(active, f"trial {trial} left zero active generations")
                    assert active is not None
                    if isinstance(act_res[0], VectorGeneration):
                        self.assertEqual(active.generation_id, g1.generation_id)
                        self.assertIsInstance(del_res[0], VectorValidationError)
                        hits = vec.search((0.0, 1.0), model_id="m1", namespace=ns)
                        self.assertEqual([h.record_id for h in hits], ["r1"])
                    else:
                        self.assertIsInstance(act_res[0], KeyError)
                        self.assertEqual(del_res[0], True)
                        self.assertEqual(active.generation_id, g0.generation_id)
                        hits = vec.search((1.0, 0.0), model_id="m1", namespace=ns)
                        self.assertEqual([h.record_id for h in hits], ["r0"])

    def test_bug23_sqlite_partial_unique_index_prevents_dual_active(self) -> None:
        with SQLiteBackend(":memory:") as db:
            vec = SQLiteVectorBackend(db, prefer_sqlite_vec=False)
            g1 = vec.create_generation(model_id="m1", dimension=2, namespace="ns")
            vec.activate_generation(g1.generation_id)
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute(
                    """
                    INSERT INTO __norma_vector_generations(
                        generation_id, tenant_id, namespace, model_id, dimension,
                        metric, chunker_version, status, vector_count, created_at,
                        activated_at, source_machine_id
                    ) VALUES (
                        'g-dup', 'default', 'ns', 'm1', 2, 'cosine', 'v1', 'active',
                        0, '2026-01-01T00:00:00.000Z', '2026-01-01T00:00:00.000Z', 'local'
                    )
                    """
                )

    def test_bug16_and_23_pgvector_advisory_lock_unique_index_and_in_tx_checks(self) -> None:
        pg = _RlsRecordingPostgresBackend(enable_pgvector=True)
        vec = PgVectorBackend(pg)  # type: ignore[arg-type]

        # Partial unique index for single active generation per (tenant_id, namespace).
        self.assertTrue(
            any(
                "CREATE UNIQUE INDEX IF NOT EXISTS idx_norma_vgen_one_active" in sql
                and "WHERE status = 'active'" in sql
                for sql, _ in pg.ddl_calls
            )
        )

        # Missing generation raises KeyError inside transaction without retiring anything.
        pg.set_tx_exec_handler(lambda _sql, _params: _CursorStub([], rowcount=0))
        with self.assertRaises(KeyError):
            vec.activate_generation("missing-gen")
        self.assertFalse(any("SET status = 'retired'" in sql for sql, _ in pg.tx_statements))

        # Valid activation acquires namespace advisory lock before FOR UPDATE / retire / activate.
        pg.tx_statements.clear()
        gen_row = {
            "generation_id": "g1",
            "tenant_id": "tenant-a",
            "namespace": "docs",
            "model_id": "m1",
            "dimension": 2,
            "metric": "cosine",
            "chunker_version": "v1",
            "status": "building",
            "vector_count": 1,
            "created_at": datetime(2026, 1, 15, 12, 0, 0, 123000, tzinfo=UTC),
            "activated_at": None,
            "source_machine_id": "local",
        }
        active_row = dict(
            gen_row,
            status="active",
            activated_at=datetime(2026, 1, 15, 12, 0, 1, 456000, tzinfo=UTC),
        )
        select_calls = {"n": 0}

        def tx_handler(sql: str, _params: tuple[Any, ...]) -> _CursorStub:
            if "pg_advisory_xact_lock" in sql:
                return _CursorStub([{"pg_advisory_xact_lock": None}], rowcount=1)
            if sql.strip().startswith("SELECT"):
                select_calls["n"] += 1
                if select_calls["n"] == 1:
                    return _CursorStub([{"tenant_id": "tenant-a", "namespace": "docs"}])
                if select_calls["n"] == 2:
                    return _CursorStub([gen_row])
                return _CursorStub([active_row])
            return _CursorStub([], rowcount=1)

        pg.set_tx_exec_handler(tx_handler)
        activated = vec.activate_generation("g1", tenant_id="tenant-a")
        self.assertEqual(activated.status, "active")
        self.assertEqual(activated.created_at, "2026-01-15T12:00:00.123Z")
        self.assertEqual(activated.activated_at, "2026-01-15T12:00:01.456Z")

        sqls = [sql for sql, _ in pg.tx_statements]
        lock_idx = next(i for i, s in enumerate(sqls) if "pg_advisory_xact_lock" in s)
        for_update_idx = next(i for i, s in enumerate(sqls) if "FOR UPDATE" in s)
        retire_idx = next(i for i, s in enumerate(sqls) if "SET status = 'retired'" in s)
        activate_idx = next(i for i, s in enumerate(sqls) if "SET status = 'active'" in s)
        self.assertLess(lock_idx, for_update_idx)
        self.assertLess(for_update_idx, retire_idx)
        self.assertLess(retire_idx, activate_idx)
        self.assertIn("tenant_id = %s", sqls[retire_idx])

        # active_generation uses deterministic ORDER BY.
        pg.query_calls.clear()
        vec.active_generation(namespace="docs", tenant_id="tenant-a")
        self.assertTrue(
            any(
                "ORDER BY activated_at DESC NULLS LAST, generation_id DESC" in sql
                for sql, _, _ in pg.query_calls
            )
        )


class TestBug33PostgresRetrievalRlsAndTimestamps(unittest.TestCase):
    def test_bug33_pgvector_timestamptz_ddl_and_rfc3339_roundtrip(self) -> None:
        pg = _RlsRecordingPostgresBackend(enable_pgvector=True)
        vec = PgVectorBackend(pg)  # type: ignore[arg-type]
        gen_ddl = next(sql for sql, _ in pg.ddl_calls if "__norma_vector_generations (" in sql)
        self.assertIn("created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()", gen_ddl)
        self.assertIn("activated_at TIMESTAMPTZ", gen_ddl)

        offset_tz = timezone(timedelta(hours=8))
        gen = vec._row_to_generation(
            {
                "generation_id": "g1",
                "tenant_id": "t1",
                "namespace": "ns",
                "model_id": "m1",
                "dimension": 3,
                "metric": "cosine",
                "chunker_version": "v1",
                "status": "active",
                "vector_count": 2,
                "created_at": datetime(2026, 1, 15, 20, 0, 0, 123000, tzinfo=offset_tz),
                "activated_at": datetime(2026, 1, 15, 12, 5, 0, 456000, tzinfo=UTC),
                "source_machine_id": "node-1",
            }
        )
        self.assertEqual(gen.created_at, "2026-01-15T12:00:00.123Z")
        self.assertEqual(gen.activated_at, "2026-01-15T12:05:00.456Z")
        # Contract round-trip validates strict RFC 3339 date-time format.
        self.assertEqual(VectorGeneration.from_dict(gen.to_dict()), gen)

    def test_bug33_rls_tenant_id_propagated_across_pg_fts_and_pgvector(self) -> None:
        pg = _RlsRecordingPostgresBackend(enable_pgvector=True, enable_rls=True)
        fts = PostgresFullTextBackend(pg, tenant_id="tenant-alpha")  # type: ignore[arg-type]
        self.assertTrue(fts.capabilities().supports_rls)
        self.assertTrue(fts.upsert_document(FullTextDocument(doc_id="d1", body="hello")))
        self.assertEqual(pg.tx_calls[-1], "tenant-alpha")

        fts.search("hello", tenant_id="tenant-beta")
        self.assertEqual(pg.query_calls[-1][2], "tenant-beta")
        fts.document_count(tenant_id="tenant-gamma")
        self.assertEqual(pg.query_calls[-1][2], "tenant-gamma")
        fts.delete_document("d1", tenant_id="tenant-delta")
        self.assertEqual(pg.execute_calls[-1][2], "tenant-delta")

        with self.assertRaises(NormaError):
            fts.search("hello", tenant_id="   ")

        gen_row = {
            "generation_id": "g1",
            "tenant_id": "tenant-alpha",
            "namespace": "default",
            "model_id": "m1",
            "dimension": 2,
            "metric": "cosine",
            "chunker_version": "v1",
            "status": "active",
            "vector_count": 1,
            "created_at": "2026-01-15T12:00:00.000Z",
            "activated_at": "2026-01-15T12:00:01.000Z",
            "source_machine_id": "local",
        }
        pg.set_query_handler(
            lambda sql, _p: [gen_row] if "__norma_vector_generations" in sql else []
        )
        pg.set_tx_exec_handler(
            lambda sql, _p: (
                _CursorStub([gen_row]) if sql.strip().startswith("SELECT") else _CursorStub([])
            )
        )

        vec = PgVectorBackend(pg, tenant_id="tenant-alpha")  # type: ignore[arg-type]
        self.assertTrue(vec.capabilities().supports_rls)
        vec.create_generation(model_id="m1", dimension=2, generation_id="g1")
        self.assertEqual(pg.tx_calls[-1], "tenant-alpha")
        vec.upsert_vectors("g1", [VectorRecord(record_id="r1", values=(1.0, 0.0))])
        self.assertEqual(pg.tx_calls[-1], "tenant-alpha")
        vec.search((1.0, 0.0), model_id="m1", tenant_id="tenant-alpha")
        self.assertEqual(pg.query_calls[-1][2], "tenant-alpha")
        vec.list_generations(tenant_id="tenant-beta")
        self.assertEqual(pg.query_calls[-1][2], "tenant-beta")


class TestBug37RetrievalEdgeCases(unittest.TestCase):
    def test_bug37_rrf_validation_and_dense_parent_chunk_ranks(self) -> None:
        for bad_k in (-1, 0, True, False):
            with self.assertRaises(ValueError):
                HybridConfig(rrf_k=bad_k)
            with self.assertRaises(ValueError):
                reciprocal_rank_fusion([FullTextHit(doc_id="d1", score=1.0)], [], rrf_k=bad_k)
            with self.assertRaises(ValueError):
                fuse_channels({"a": ["d1"]}, rrf_k=bad_k)

        for bad_w in (-0.1, math.nan, math.inf, True):
            with self.assertRaises(ValueError):
                HybridConfig(fts_weight=bad_w)
            with self.assertRaises(ValueError):
                HybridConfig(vector_weight=bad_w)
            with self.assertRaises(ValueError):
                reciprocal_rank_fusion([], [], fts_weight=bad_w)
            with self.assertRaises(ValueError):
                fuse_channels({"a": ["d1"]}, weights={"a": bad_w})

        with self.assertRaises(ValueError):
            HybridConfig(candidate_multiplier=0)

        # Multi-chunk doc-a must NOT inflate doc-b's vector_rank.
        fts_hits = [
            FullTextHit(doc_id="fts-1", score=4.0),
            FullTextHit(doc_id="fts-2", score=3.0),
            FullTextHit(doc_id="fts-3", score=2.0),
            FullTextHit(doc_id="doc-c", score=1.0),
        ]
        vec_hits = [
            VectorHit(record_id=f"doc-a#chunk{i}", parent_id="doc-a", score=0.99 - i * 0.01)
            for i in range(10)
        ] + [VectorHit(record_id="doc-b#chunk0", parent_id="doc-b", score=0.80)]

        fused = reciprocal_rank_fusion(fts_hits, vec_hits, rrf_k=60, limit=10)
        by_id = {h.doc_id: h for h in fused}
        self.assertEqual(by_id["doc-a"].vector_rank, 1)
        self.assertEqual(by_id["doc-b"].vector_rank, 2)
        self.assertGreater(by_id["doc-b"].score, by_id["doc-c"].score)

    def test_bug37_hybrid_filter_ids_matches_chunks_and_avoids_fts_starvation(self) -> None:
        with SQLiteBackend(":memory:") as db:
            fts = SQLiteFullTextBackend(db)
            vec = SQLiteVectorBackend(db, prefer_sqlite_vec=False)
            fts.upsert_document(FullTextDocument(doc_id="doc-a", body="hybrid sqlite search"))
            for i in range(15):
                fts.upsert_document(
                    FullTextDocument(
                        doc_id=f"noise-{i:02d}",
                        title="sqlite sqlite sqlite",
                        body="sqlite sqlite sqlite high frequency",
                    )
                )
            fts.upsert_document(FullTextDocument(doc_id="allowed-doc", body="mentions sqlite once"))

            gen = vec.create_generation(model_id="m1", dimension=2)
            vec.upsert_vectors(
                gen.generation_id,
                [
                    VectorRecord(record_id="doc-a#chunk0", parent_id="doc-a", values=(1.0, 0.0)),
                    VectorRecord(record_id="other#chunk0", parent_id="other", values=(0.0, 1.0)),
                ],
            )
            vec.activate_generation(gen.generation_id)

            retriever = HybridRetriever(
                fts=fts,
                vector=vec,
                config=HybridConfig(candidate_multiplier=2),
            )
            # Chunk vector matched by document-level filter_ids in hybrid & vector-only modes.
            hybrid_hits = retriever.search(
                "hybrid",
                query_vector=(1.0, 0.0),
                model_id="m1",
                filter_ids={"doc-a"},
            )
            self.assertEqual(len(hybrid_hits), 1)
            self.assertEqual(hybrid_hits[0].doc_id, "doc-a")
            self.assertEqual(hybrid_hits[0].fts_rank, 1)
            self.assertEqual(hybrid_hits[0].vector_rank, 1)

            vec_only = retriever.search(
                "",
                query_vector=(1.0, 0.0),
                model_id="m1",
                filter_ids={"doc-a"},
            )
            self.assertEqual([h.doc_id for h in vec_only], ["doc-a"])

            # FTS filter pushdown avoids starvation behind 15 higher-BM25 noise docs.
            allowed_hits = retriever.search("sqlite", filter_ids={"allowed-doc"}, limit=2)
            self.assertEqual([h.doc_id for h in allowed_hits], ["allowed-doc"])

            # Empty filter_ids short-circuits cleanly.
            self.assertEqual(retriever.search("sqlite", filter_ids=set(), limit=2), [])

        # Also verify non-pushdown custom backend (InMemoryFullTextBackend) avoids starvation.
        mem_fts = InMemoryFullTextBackend()
        for i in range(15):
            mem_fts.upsert_document(
                FullTextDocument(
                    doc_id=f"noise-{i:02d}",
                    title="sqlite sqlite",
                    body="sqlite sqlite",
                )
            )
        mem_fts.upsert_document(FullTextDocument(doc_id="allowed-doc", body="sqlite"))
        mem_retriever = HybridRetriever(fts=mem_fts, config=HybridConfig(candidate_multiplier=2))
        self.assertEqual(
            [h.doc_id for h in mem_retriever.search("sqlite", filter_ids={"allowed-doc"}, limit=2)],
            ["allowed-doc"],
        )

    def test_bug37_guarded_reranker_blocks_in_place_mutation(self) -> None:
        class _MutatingReranker:
            def __init__(self, mode: str) -> None:
                self._mode = mode

            def score(
                self,
                _query: str,
                candidates: Sequence[RerankCandidate],
            ) -> Sequence[tuple[str, float]]:
                if self._mode == "clear_raise":
                    candidates.clear()  # type: ignore[attr-defined]
                    raise RuntimeError("boom")
                if self._mode == "reverse_raise":
                    candidates.reverse()  # type: ignore[attr-defined]
                    raise RuntimeError("boom")
                if self._mode == "append_raise":
                    candidates.append(RerankCandidate(doc_id="injected", text="x"))  # type: ignore[attr-defined]
                    raise RuntimeError("boom")
                if self._mode == "mutate_meta_partial":
                    candidates[0].metadata["tampered"] = True
                    return [(candidates[0].doc_id, 0.99)]
                return []

        base = [
            RerankCandidate(doc_id="d1", text="one", base_score=0.9, metadata={"k": 1}),
            RerankCandidate(doc_id="d2", text="two", base_score=0.8, metadata={"k": 2}),
        ]
        for mode in ("clear_raise", "reverse_raise", "append_raise"):
            guarded = GuardedReranker(
                _MutatingReranker(mode),
                fallback_on_error=True,
                preserve_pool=True,
            )
            outcome = guarded.rerank("q", base)
            self.assertTrue(outcome.degraded)
            self.assertEqual([r.doc_id for r in outcome.results], ["d1", "d2"])
            self.assertEqual([r.base_rank for r in outcome.results], [1, 2])

        # Metadata mutation on candidate object cannot corrupt returned metadata or input.
        guarded_meta = GuardedReranker(
            _MutatingReranker("mutate_meta_partial"),
            fallback_on_error=False,
            preserve_pool=True,
        )
        outcome_meta = guarded_meta.rerank("q", base)
        self.assertFalse(outcome_meta.degraded)
        self.assertEqual([r.doc_id for r in outcome_meta.results], ["d1", "d2"])
        self.assertEqual(outcome_meta.results[0].metadata, {"k": 1})
        self.assertEqual(base[0].metadata, {"k": 1})

        # Strict mode wraps mutation failure as ProviderError.
        strict = GuardedReranker(_MutatingReranker("clear_raise"), fallback_on_error=False)
        with self.assertRaises(ProviderError):
            strict.rerank("q", base)

    def test_bug37_vector_nan_inf_bool_and_cross_namespace_isolation(self) -> None:
        with SQLiteBackend(":memory:") as db:
            vec = SQLiteVectorBackend(db, prefer_sqlite_vec=False)
            with self.assertRaises(VectorValidationError):
                vec.create_generation(model_id="m1", dimension=2, metric="manhattan")  # type: ignore[arg-type]

            for metric in ("cosine", "dot", "l2"):
                gen = vec.create_generation(
                    model_id=f"m-{metric}",
                    dimension=2,
                    namespace=f"ns-{metric}",
                    metric=metric,
                )
                for bad_vec in (
                    (math.nan, 1.0),
                    (math.inf, 0.0),
                    (-math.inf, 0.0),
                    (True, 1.0),
                ):
                    with self.assertRaises(VectorValidationError):
                        vec.upsert_vectors(
                            gen.generation_id,
                            [
                                VectorRecord(
                                    record_id="bad",
                                    values=bad_vec,
                                    namespace=f"ns-{metric}",
                                )
                            ],
                        )
                vec.upsert_vectors(
                    gen.generation_id,
                    [VectorRecord(record_id="ok", values=(1.0, 0.0), namespace=f"ns-{metric}")],
                )
                vec.activate_generation(gen.generation_id)
                for bad_q in ((math.nan, 1.0), (math.inf, 0.0), (False, 1.0)):
                    with self.assertRaises(VectorValidationError):
                        vec.search(
                            bad_q,
                            model_id=f"m-{metric}",
                            namespace=f"ns-{metric}",
                        )
                with self.assertRaises(VectorValidationError):
                    vec.search(
                        (1.0, 0.0),
                        model_id=f"m-{metric}",
                        namespace=f"ns-{metric}",
                        min_score=math.nan,
                    )

            # Cross-namespace generation_id search returns [] (no leakage).
            secret = vec.create_generation(model_id="m1", dimension=2, namespace="tenant-secret")
            vec.upsert_vectors(
                secret.generation_id,
                [
                    VectorRecord(
                        record_id="secret-doc", values=(1.0, 0.0), namespace="tenant-secret"
                    )
                ],
            )
            vec.activate_generation(secret.generation_id)
            leaked = vec.search(
                (1.0, 0.0),
                model_id="m1",
                namespace="tenant-public",
                generation_id=secret.generation_id,
            )
            self.assertEqual(leaked, [])

            # Explicit mismatched record namespace on upsert fails closed.
            with self.assertRaises(VectorValidationError):
                vec.upsert_vectors(
                    secret.generation_id,
                    [VectorRecord(record_id="x", values=(1.0, 0.0), namespace="tenant-other")],
                )

        # PgVectorBackend NaN/Inf + format_pgvector_literal + cross-namespace + parent_id filter.
        with self.assertRaises(VectorValidationError):
            format_pgvector_literal([math.nan, 1.0])
        with self.assertRaises(VectorValidationError):
            format_pgvector_literal([math.inf, 1.0])
        with self.assertRaises(VectorValidationError):
            format_pgvector_literal([True, 1.0])

        pg = _RlsRecordingPostgresBackend(enable_pgvector=True)
        secret_row = {
            "generation_id": "gen-pg-secret",
            "tenant_id": "default",
            "namespace": "tenant-secret",
            "model_id": "m1",
            "dimension": 2,
            "metric": "dot",
            "chunker_version": "v1",
            "status": "active",
            "vector_count": 1,
            "created_at": "2026-01-15T12:00:00.000Z",
            "activated_at": "2026-01-15T12:00:01.000Z",
            "source_machine_id": "local",
        }
        pg.set_query_handler(
            lambda sql, _p: [secret_row] if "__norma_vector_generations" in sql else []
        )
        pg_vec = PgVectorBackend(pg)  # type: ignore[arg-type]
        with self.assertRaises(VectorValidationError):
            pg_vec.create_generation(model_id="m1", dimension=2, metric="invalid")  # type: ignore[arg-type]
        with self.assertRaises(VectorValidationError):
            pg_vec.upsert_vectors(
                "gen-pg-secret",
                [VectorRecord(record_id="p", values=(math.inf, 0.0), namespace="tenant-secret")],
            )
        with self.assertRaises(VectorValidationError):
            pg_vec.search(
                (math.nan, 1.0),
                model_id="m1",
                namespace="tenant-secret",
                generation_id="gen-pg-secret",
            )
        # Cross-namespace query returns [] without touching __norma_vectors.
        pg.query_calls.clear()
        self.assertEqual(
            pg_vec.search(
                (1.0, 0.0),
                model_id="m1",
                namespace="tenant-public",
                generation_id="gen-pg-secret",
            ),
            [],
        )
        self.assertFalse(any("__norma_vectors" in sql for sql, _, _ in pg.query_calls))

        # filter_ids matches both record_id and parent_id in PgVector SQL.
        pg.query_calls.clear()
        pg_vec.search(
            (1.0, 0.0),
            model_id="m1",
            namespace="tenant-secret",
            generation_id="gen-pg-secret",
            filter_ids={"doc-a"},
        )
        self.assertTrue(
            any(
                "(record_id = ANY(%s) OR parent_id = ANY(%s))" in sql
                for sql, _, _ in pg.query_calls
            )
        )


class TestBug38SqliteVecAndPgVectorHnsw(unittest.TestCase):
    @unittest.skipUnless(sqlite_vec_available(), "sqlite-vec extension not installed")
    def test_bug38_sqlite_vec_survives_atomic_rebuild_and_backfills(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "rebuild.db"
            with SQLiteBackend(db_path) as db:
                vec = SQLiteVectorBackend(db, prefer_sqlite_vec=True)
                self.assertEqual(vec.acceleration_tier, "sqlite-vec")
                g1 = vec.create_generation(model_id="m1", dimension=2, metric="cosine")
                vec.upsert_vectors(
                    g1.generation_id, [VectorRecord(record_id="v1", values=(1.0, 0.0))]
                )
                vec.activate_generation(g1.generation_id)

                # Snapshot generations + vectors rows and rebuild DB without manually copying vec0.
                gens = db.query("SELECT * FROM __norma_vector_generations")
                vecs = db.query("SELECT * FROM __norma_vectors")

                def populate(conn: sqlite3.Connection) -> None:
                    conn.execute(
                        """
                        CREATE TABLE __norma_vector_generations (
                            generation_id TEXT PRIMARY KEY,
                            tenant_id TEXT NOT NULL DEFAULT 'default',
                            namespace TEXT NOT NULL DEFAULT 'default',
                            model_id TEXT NOT NULL,
                            dimension INTEGER NOT NULL,
                            metric TEXT NOT NULL,
                            chunker_version TEXT NOT NULL DEFAULT 'v1',
                            status TEXT NOT NULL,
                            vector_count INTEGER NOT NULL DEFAULT 0,
                            created_at TEXT NOT NULL,
                            activated_at TEXT,
                            source_machine_id TEXT NOT NULL DEFAULT 'local'
                        )
                        """
                    )
                    conn.execute(
                        """
                        CREATE TABLE __norma_vectors (
                            generation_id TEXT NOT NULL,
                            record_id TEXT NOT NULL,
                            namespace TEXT NOT NULL DEFAULT 'default',
                            parent_id TEXT,
                            version TEXT NOT NULL DEFAULT '',
                            metadata_json TEXT NOT NULL DEFAULT '{}',
                            values_blob BLOB NOT NULL,
                            PRIMARY KEY (generation_id, record_id),
                            FOREIGN KEY (generation_id)
                                REFERENCES __norma_vector_generations(generation_id)
                                ON DELETE CASCADE
                        )
                        """
                    )
                    for r in gens:
                        conn.execute(
                            """
                            INSERT INTO __norma_vector_generations VALUES (
                                :generation_id, :tenant_id, :namespace, :model_id, :dimension,
                                :metric, :chunker_version, :status, :vector_count, :created_at,
                                :activated_at, :source_machine_id
                            )
                            """,
                            r,
                        )
                    for r in vecs:
                        conn.execute(
                            """
                            INSERT INTO __norma_vectors VALUES (
                                :generation_id, :record_id, :namespace, :parent_id,
                                :version, :metadata_json, :values_blob
                            )
                            """,
                            r,
                        )

                db.atomic_rebuild(populate)
                # Subsequent upsert must NOT raise "no such module: vec0" and must backfill v1.
                self.assertEqual(
                    vec.upsert_vectors(
                        g1.generation_id,
                        [VectorRecord(record_id="v2", values=(0.0, 1.0))],
                    ),
                    1,
                )
                hits = vec.search((1.0, 0.0), model_id="m1", limit=2)
                self.assertEqual([h.record_id for h in hits], ["v1", "v2"])

    @unittest.skipUnless(sqlite_vec_available(), "sqlite-vec extension not installed")
    def test_bug38_sqlite_vec_lock_free_reads_readonly_and_l2_vec0(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "wal_vec0.db"
            with SQLiteBackend(db_path) as db:
                vec = SQLiteVectorBackend(db, prefer_sqlite_vec=True)
                g_cos = vec.create_generation(model_id="m-cos", dimension=2, metric="cosine")
                vec.upsert_vectors(
                    g_cos.generation_id,
                    [
                        VectorRecord(record_id="a", values=(1.0, 0.0)),
                        VectorRecord(record_id="b", values=(0.0, 1.0)),
                    ],
                )
                vec.activate_generation(g_cos.generation_id)

                # Verify _search_vec0 actually executes (no fallback to L0).
                with patch.object(
                    vec,
                    "_query_rows_with_deadline",
                    side_effect=AssertionError("unexpected L0 fallback"),
                ):
                    hits = vec.search((1.0, 0.0), model_id="m-cos", limit=2)
                    self.assertEqual([h.record_id for h in hits], ["a", "b"])
                    self.assertAlmostEqual(hits[0].score, 1.0, places=5)

                # Concurrent writer holding transaction must NOT block vec0 search on WAL reader.
                tx_entered = threading.Event()
                release_tx = threading.Event()

                def hold_writer() -> None:
                    with db.transaction():
                        tx_entered.set()
                        release_tx.wait(timeout=2.0)

                writer = threading.Thread(target=hold_writer)
                writer.start()
                self.assertTrue(tx_entered.wait(timeout=2.0))
                try:
                    t0 = time.monotonic()
                    hits_during_tx = vec.search((1.0, 0.0), model_id="m-cos", limit=2)
                    elapsed = time.monotonic() - t0
                finally:
                    release_tx.set()
                    writer.join()
                self.assertEqual([h.record_id for h in hits_during_tx], ["a", "b"])
                self.assertLess(elapsed, 0.15)

                # L2 generation uses vec0 and matches exact Euclidean -distance.
                g_l2 = vec.create_generation(
                    model_id="m-l2", dimension=2, namespace="ns-l2", metric="l2"
                )
                vec.upsert_vectors(
                    g_l2.generation_id,
                    [
                        VectorRecord(record_id="near", values=(3.0, 4.0), namespace="ns-l2"),
                        VectorRecord(record_id="far", values=(6.0, 8.0), namespace="ns-l2"),
                    ],
                )
                vec.activate_generation(g_l2.generation_id)
                l2_hits = vec.search(
                    (0.0, 0.0), model_id="m-l2", namespace="ns-l2", min_score=-100.0
                )
                self.assertEqual([h.record_id for h in l2_hits], ["near", "far"])
                self.assertAlmostEqual(l2_hits[0].score, -5.0, places=4)
                self.assertAlmostEqual(l2_hits[1].score, -10.0, places=4)

            # Read-only backend opens SQLiteVectorBackend cleanly and searches via vec0.
            with SQLiteBackend(SQLiteConfig(path=db_path, read_only=True)) as ro_db:
                ro_vec = SQLiteVectorBackend(ro_db, prefer_sqlite_vec=True)
                self.assertEqual(ro_vec.acceleration_tier, "sqlite-vec")
                ro_hits = ro_vec.search((1.0, 0.0), model_id="m-cos", limit=1)
                self.assertEqual([h.record_id for h in ro_hits], ["a"])

    @unittest.skipUnless(sqlite_vec_available(), "sqlite-vec extension not installed")
    def test_bug38_sqlite_vec_deadline_and_dot_skips_vec0_table(self) -> None:
        with SQLiteBackend(":memory:") as db:
            vec = SQLiteVectorBackend(db, prefer_sqlite_vec=True)
            # Empty generation still honors expired deadline.
            g_empty = vec.create_generation(model_id="m-empty", dimension=2, namespace="empty")
            vec.activate_generation(g_empty.generation_id)
            with self.assertRaises(QueryBudgetExceededError):
                vec.search(
                    (1.0, 0.0), model_id="m-empty", namespace="empty", deadline_seconds=-0.01
                )

            # metric="dot" must NOT build an unused L2 vec0 virtual table.
            g_dot = vec.create_generation(
                model_id="m-dot", dimension=2, namespace="dot-ns", metric="dot"
            )
            vec.upsert_vectors(
                g_dot.generation_id,
                [
                    VectorRecord(record_id="big", values=(10.0, 0.0), namespace="dot-ns"),
                    VectorRecord(record_id="unit", values=(1.0, 0.0), namespace="dot-ns"),
                ],
            )
            vec.activate_generation(g_dot.generation_id)
            vtable = vec0_table_name(g_dot.generation_id)
            tables = db.query("SELECT name FROM sqlite_master WHERE name LIKE ?", (f"{vtable}%",))
            self.assertEqual(tables, [])
            dot_hits = vec.search((1.0, 0.0), model_id="m-dot", namespace="dot-ns")
            self.assertEqual([h.record_id for h in dot_hits], ["big", "unit"])
            self.assertAlmostEqual(dot_hits[0].score, 10.0, places=4)

    def test_bug38_pgvector_hnsw_query_order_by_and_concurrently_autocommit(self) -> None:
        pg = _RlsRecordingPostgresBackend(enable_pgvector=True)
        vec = PgVectorBackend(pg)  # type: ignore[arg-type]

        for metric, expected_op in (
            ("cosine", "embedding <=> %s::vector"),
            ("dot", "embedding <#> %s::vector"),
            ("l2", "embedding <-> %s::vector"),
        ):
            gen_row = {
                "generation_id": f"g-{metric}",
                "tenant_id": "default",
                "namespace": "default",
                "model_id": "m1",
                "dimension": 2,
                "metric": metric,
                "chunker_version": "v1",
                "status": "active",
                "vector_count": 1,
                "created_at": "2026-01-15T12:00:00.000Z",
                "activated_at": "2026-01-15T12:00:01.000Z",
                "source_machine_id": "local",
            }
            pg.set_query_handler(
                lambda sql, _p, row=gen_row: (
                    [row]
                    if "__norma_vector_generations" in sql
                    else [
                        {
                            "record_id": "v1",
                            "namespace": "default",
                            "parent_id": None,
                            "version": "",
                            "metadata_json": {},
                            "score": 0.9,
                        },
                        {
                            "record_id": "v-low",
                            "namespace": "default",
                            "parent_id": None,
                            "version": "",
                            "metadata_json": {},
                            "score": 0.1,
                        },
                    ]
                )
            )
            pg.query_calls.clear()
            hits = vec.search((1.0, 0.0), model_id="m1", min_score=0.5, limit=5)
            self.assertEqual([h.record_id for h in hits], ["v1"])
            vec_sql = next(sql for sql, _, _ in pg.query_calls if "__norma_vectors" in sql)
            self.assertIn(f"ORDER BY {expected_op} ASC", vec_sql)
            self.assertNotIn("AS scored", vec_sql)

        # CONCURRENTLY executes outside a transaction block via execute_autocommit.
        pg.autocommit_calls.clear()
        pg.ddl_calls.clear()
        idx_conc = vec.create_hnsw_index(metric="cosine", concurrently=True)
        self.assertEqual(idx_conc, "idx_norma_vec_hnsw_cosine")
        self.assertEqual(len(pg.autocommit_calls), 1)
        self.assertIn("CREATE INDEX CONCURRENTLY IF NOT EXISTS", pg.autocommit_calls[0][0])
        self.assertEqual(len(pg.ddl_calls), 0)

        # Non-concurrent HNSW index executes via execute_ddl.
        idx_sync = vec.create_hnsw_index(metric="l2", concurrently=False)
        self.assertEqual(idx_sync, "idx_norma_vec_hnsw_l2")
        self.assertEqual(len(pg.ddl_calls), 1)
        self.assertIn("USING hnsw (embedding vector_l2_ops)", pg.ddl_calls[0][0])


class TestBug40FtsHashingAndMultilingualScripts(unittest.TestCase):
    def test_bug40_nul_byte_boundary_does_not_collide_content_hash(self) -> None:
        doc_v1 = FullTextDocument(
            doc_id="d1",
            title="alpha\x00col_b",
            collection="col_c",
            body="secret_d",
        )
        doc_v2 = FullTextDocument(
            doc_id="d1",
            title="alpha",
            collection="col_b",
            body="col_c\x00secret_d",
        )
        self.assertNotEqual(_indexed_content_hash(doc_v1), _indexed_content_hash(doc_v2))

        with SQLiteBackend(":memory:") as db:
            fts = SQLiteFullTextBackend(db)
            self.assertTrue(fts.upsert_document(doc_v1))
            self.assertEqual(fts.fts_mutation_count, 1)
            self.assertTrue(fts.upsert_document(doc_v2))
            self.assertEqual(fts.fts_mutation_count, 2)
            self.assertEqual([h.doc_id for h in fts.search("secret_d", collection="col_b")], ["d1"])
            self.assertEqual(fts.search("secret_d", collection="col_c"), [])

    def test_bug40_non_ascii_scripts_and_accented_latin_preserved(self) -> None:
        self.assertEqual(normalize_cjk_for_fts("Москва привет мир"), "москва привет мир")
        self.assertEqual(build_guarded_fts_query("Москва"), '"москва"')
        self.assertEqual(normalize_cjk_for_fts("café résumé naïve über"), "café résumé naïve über")
        # NFD decomposed accent composes to NFC rather than splitting the word.
        self.assertEqual(normalize_cjk_for_fts("Cafe\u0301"), "café")

        with SQLiteBackend(":memory:") as db:
            fts = SQLiteFullTextBackend(db)
            fts.upsert_document(
                FullTextDocument(doc_id="ru1", title="Москва", body="Привет мир база данных")
            )
            fts.upsert_document(
                FullTextDocument(doc_id="gr1", title="Αθήνα", body="Ελλάδα αναζήτηση")
            )
            fts.upsert_document(FullTextDocument(doc_id="ar1", title="مرحبا", body="البحث النصي"))
            fts.upsert_document(FullTextDocument(doc_id="he1", title="שלום", body="חיפוש טקסט"))
            fts.upsert_document(
                FullTextDocument(doc_id="fr1", title="Café", body="résumé naïve über")
            )
            fts.upsert_document(FullTextDocument(doc_id="en_caf", title="Caf", body="short word"))
            fts.upsert_document(
                FullTextDocument(doc_id="cjk1", title="视图", body="增量物化视图刷新")
            )

            self.assertEqual([h.doc_id for h in fts.search("Москва")], ["ru1"])
            self.assertEqual([h.doc_id for h in fts.search("Αθήνα")], ["gr1"])
            self.assertEqual([h.doc_id for h in fts.search("مرحبا")], ["ar1"])
            self.assertEqual([h.doc_id for h in fts.search("שלום")], ["he1"])
            # "café" must match "fr1" without falsely matching "en_caf" ("caf").
            self.assertEqual([h.doc_id for h in fts.search("café")], ["fr1"])
            self.assertEqual([h.doc_id for h in fts.search("Cafe\u0301")], ["fr1"])
            self.assertEqual([h.doc_id for h in fts.search("résumé über")], ["fr1"])
            # CJK bigram search remains intact.
            self.assertEqual([h.doc_id for h in fts.search("增量物化")], ["cjk1"])


if __name__ == "__main__":
    unittest.main()
