"""Explicit backend capability declarations and fail-closed checks."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from norma.core.errors import UnsupportedCapabilityError


class Dialect(StrEnum):
    """SQL or storage dialect identifier."""

    SQLITE = "sqlite"
    POSTGRES = "postgres"
    MEMORY = "memory"
    CUSTOM = "custom"


@dataclass(frozen=True, slots=True)
class StorageCapabilities:
    """Feature matrix declared by a storage or retrieval backend.

    Callers inspect or enforce these flags via :meth:`require` instead of guessing
    dialect support at runtime.
    """

    backend_name: str
    dialect: Dialect
    supports_transactions: bool = True
    supports_bulk_read_lane: bool = False
    supports_fts: bool = False
    supports_cjk_tokenizer: bool = False
    supports_vector_search: bool = False
    supports_ann_index: bool = False
    supports_rls: bool = False
    supports_replica_push: bool = False
    supports_concurrent_writers: bool = False
    max_vector_dimension: int = 16384

    def has(self, capability: str) -> bool:
        """Return whether a named boolean capability flag is enabled."""
        value = getattr(self, capability, None)
        return isinstance(value, bool) and value

    def require(self, *capabilities: str, detail: str = "") -> None:
        """Fail closed if any required capability flag is false or unknown."""
        for capability in capabilities:
            if not self.has(capability):
                raise UnsupportedCapabilityError(self.backend_name, capability, detail=detail)
