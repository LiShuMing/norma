"""Live PostgreSQL + pgvector TCK suite (enabled when NORMA_TEST_PG_DSN is set)."""

from __future__ import annotations

import os
import unittest
import uuid

from norma.retrieval import PgVectorBackend, PostgresFullTextBackend
from norma.storage import PostgresBackend, PostgresConfig, PostgresSyncStateStore
from norma.testing.tck import (
    FullTextContractMixin,
    SyncStateContractMixin,
    VectorContractMixin,
)

PG_DSN = os.environ.get("NORMA_TEST_PG_DSN", "").strip()


class _PGFixtureMixin:
    def _open_pg_schema(self) -> tuple[PostgresBackend, str]:
        schema = f"norma_tck_{uuid.uuid4().hex[:10]}"
        backend = PostgresBackend(PostgresConfig(dsn=PG_DSN, schema=schema, enable_pgvector=True))

        def _cleanup() -> None:
            try:
                backend.execute(f"DROP SCHEMA IF EXISTS {schema} CASCADE")
            finally:
                backend.close()

        self.addCleanup(_cleanup)  # type: ignore[attr-defined]
        return backend, schema


@unittest.skipUnless(PG_DSN, "NORMA_TEST_PG_DSN not configured")
class TestPostgresFullTextTCK(_PGFixtureMixin, FullTextContractMixin, unittest.TestCase):
    def make_fts_backend(self) -> PostgresFullTextBackend:
        backend, schema = self._open_pg_schema()
        return PostgresFullTextBackend(backend, schema=schema)


@unittest.skipUnless(PG_DSN, "NORMA_TEST_PG_DSN not configured")
class TestPostgresVectorTCK(_PGFixtureMixin, VectorContractMixin, unittest.TestCase):
    def make_vector_backend(self) -> PgVectorBackend:
        backend, schema = self._open_pg_schema()
        return PgVectorBackend(backend, schema=schema)


@unittest.skipUnless(PG_DSN, "NORMA_TEST_PG_DSN not configured")
class TestPostgresSyncStateTCK(_PGFixtureMixin, SyncStateContractMixin, unittest.TestCase):
    def make_sync_store(self) -> PostgresSyncStateStore:
        backend, schema = self._open_pg_schema()
        return PostgresSyncStateStore(backend, schema=schema)


if __name__ == "__main__":
    unittest.main()
