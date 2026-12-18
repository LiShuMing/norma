"""Run Norma TCK contract suites against independent in-memory doubles."""

from __future__ import annotations

import unittest

from norma.testing.fakes import (
    InMemoryFullTextBackend,
    InMemorySyncStateStore,
    InMemoryVectorBackend,
)
from norma.testing.tck import (
    FullTextContractMixin,
    SyncStateContractMixin,
    VectorContractMixin,
)


class TestInMemoryFullTextTCK(FullTextContractMixin, unittest.TestCase):
    def make_fts_backend(self) -> InMemoryFullTextBackend:
        return InMemoryFullTextBackend()


class TestInMemoryVectorTCK(VectorContractMixin, unittest.TestCase):
    def make_vector_backend(self) -> InMemoryVectorBackend:
        return InMemoryVectorBackend()


class TestInMemorySyncStateTCK(SyncStateContractMixin, unittest.TestCase):
    def make_sync_store(self) -> InMemorySyncStateStore:
        return InMemorySyncStateStore()


if __name__ == "__main__":
    unittest.main()
