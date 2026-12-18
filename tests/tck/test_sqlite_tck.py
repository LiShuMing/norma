"""Run Norma TCK contract suites against production SQLite backends."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from norma.retrieval.fts import SQLiteFullTextBackend
from norma.retrieval.vector import SQLiteVectorBackend
from norma.storage.sqlite import SQLiteBackend
from norma.storage.sync_state import SQLiteSyncStateStore
from norma.testing.tck import (
    FullTextContractMixin,
    SyncStateContractMixin,
    VectorContractMixin,
)


class _SQLiteFixtureMixin:
    def _open_temp_sqlite(self) -> tuple[tempfile.TemporaryDirectory[str], SQLiteBackend]:
        tmp = tempfile.TemporaryDirectory()
        backend = SQLiteBackend(Path(tmp.name) / "tck.db")
        return tmp, backend


class TestSQLiteFullTextTCK(_SQLiteFixtureMixin, FullTextContractMixin, unittest.TestCase):
    def make_fts_backend(self) -> SQLiteFullTextBackend:
        tmp, sqlite_backend = self._open_temp_sqlite()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(sqlite_backend.close)
        return SQLiteFullTextBackend(sqlite_backend)


class TestSQLiteVectorTCK(_SQLiteFixtureMixin, VectorContractMixin, unittest.TestCase):
    def make_vector_backend(self) -> SQLiteVectorBackend:
        tmp, sqlite_backend = self._open_temp_sqlite()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(sqlite_backend.close)
        return SQLiteVectorBackend(sqlite_backend)


class TestSQLiteSyncStateTCK(_SQLiteFixtureMixin, SyncStateContractMixin, unittest.TestCase):
    def make_sync_store(self) -> SQLiteSyncStateStore:
        tmp, sqlite_backend = self._open_temp_sqlite()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(sqlite_backend.close)
        return SQLiteSyncStateStore(sqlite_backend)


if __name__ == "__main__":
    unittest.main()
