"""Testing utilities, independent fakes, and TCK contract suites for Norma."""

from norma.testing.fakes import (
    FakeAsyncChatProvider,
    FakeAsyncEmbeddingProvider,
    FakeChatProvider,
    FakeEmbeddingProvider,
    InMemoryFullTextBackend,
    InMemorySyncStateStore,
    InMemoryVectorBackend,
)
from norma.testing.tck import (
    FullTextContractMixin,
    SyncStateContractMixin,
    VectorContractMixin,
)

__all__ = [
    "FakeAsyncChatProvider",
    "FakeAsyncEmbeddingProvider",
    "FakeChatProvider",
    "FakeEmbeddingProvider",
    "FullTextContractMixin",
    "InMemoryFullTextBackend",
    "InMemorySyncStateStore",
    "InMemoryVectorBackend",
    "SyncStateContractMixin",
    "VectorContractMixin",
]
