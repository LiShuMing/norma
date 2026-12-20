"""Public API surface and cross-language JSON Schema snapshot guard.

Prevents accidental breaking removals from ``norma.__all__`` or ``contracts/``.
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path

import norma

REPO_ROOT = Path(__file__).resolve().parents[1]
CONTRACTS_DIR = REPO_ROOT / "contracts"

EXPECTED_CORE_EXPORTS = frozenset(
    {
        "__version__",
        "AsyncChatProvider",
        "AsyncEmbeddingProvider",
        "BackendNotFoundError",
        "BackendRegistry",
        "BlobCorruptionError",
        "ChatMessage",
        "ChatProvider",
        "ChatResponse",
        "CheckpointRecord",
        "CircuitOpenError",
        "CompositeStore",
        "DecisionResponse",
        "Dialect",
        "EmbeddingProvider",
        "EmbeddingResponse",
        "EnvelopeError",
        "FullTextBackend",
        "FullTextDocument",
        "FullTextHit",
        "GuardrailViolationError",
        "HybridHit",
        "LockAcquisitionError",
        "MigrationError",
        "MigrationSpec",
        "NormaError",
        "ProviderError",
        "QueryBudgetExceededError",
        "RateLimitError",
        "RecallRecord",
        "RelationalBackend",
        "ReplicaPusher",
        "SchemaChecksumMismatchError",
        "StorageCapabilities",
        "SyncConflictError",
        "SyncStateStore",
        "SyncWatermark",
        "UnsupportedCapabilityError",
        "UsageRecord",
        "VectorBackend",
        "VectorDimensionError",
        "VectorGeneration",
        "VectorHit",
        "VectorModelMismatchError",
        "VectorRecord",
        "VectorValidationError",
        "default_registry",
        "normalize_unit_vector",
        "utc_now_iso",
    }
)

EXPECTED_CONTRACTS = {
    "vector-generation-v1.schema.json": {
        "schema_version",
        "generation_id",
        "namespace",
        "model_id",
        "dimension",
        "metric",
        "status",
        "created_at",
    },
    "recall-record-v1.schema.json": {
        "schema_version",
        "record_id",
        "namespace",
        "content",
        "evidence_refs",
        "created_at",
        "updated_at",
    },
    "llm-usage-v1.schema.json": {
        "schema_version",
        "usage_id",
        "provider",
        "model",
        "operation",
        "input_tokens",
        "output_tokens",
        "latency_ms",
        "created_at",
    },
    "sync-watermark-v1.schema.json": {
        "schema_version",
        "stream_id",
        "cursor",
        "updated_at",
    },
    "envelope-v1.schema.json": {
        "schema_version",
        "kind",
        "producer",
        "created_at",
        "provenance",
        "payload_sha256",
        "payload",
    },
}


class TestApiSurface(unittest.TestCase):
    def test_public_core_exports_never_shrink(self) -> None:
        root_version = (REPO_ROOT / "VERSION").read_text(encoding="utf-8").strip()
        self.assertEqual(norma.__version__, root_version)
        exported = set(norma.__all__)
        missing = EXPECTED_CORE_EXPORTS - exported
        self.assertEqual(missing, set(), f"Missing public exports: {sorted(missing)}")
        for name in exported:
            self.assertTrue(hasattr(norma, name), f"__all__ lists missing attribute {name}")

    def test_contract_schemas_exist_and_keep_required_fields(self) -> None:
        for filename, required_fields in EXPECTED_CONTRACTS.items():
            path = CONTRACTS_DIR / filename
            self.assertTrue(path.is_file(), f"Missing contract schema: {filename}")
            schema = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(schema.get("type"), "object")
            self.assertTrue(required_fields.issubset(set(schema.get("required", []))))
            self.assertTrue(required_fields.issubset(set(schema.get("properties", {}).keys())))


if __name__ == "__main__":
    unittest.main()
