"""Contract serialization round-trip tests against JSON Schemas."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from norma.core.types import RecallRecord, SyncWatermark, UsageRecord, VectorGeneration

CONTRACTS_DIR = Path(__file__).resolve().parents[1] / "contracts"


class TestContracts(unittest.TestCase):
    def _assert_matches_schema_keys(self, filename: str, payload: dict[str, object]) -> None:
        schema = json.loads((CONTRACTS_DIR / filename).read_text(encoding="utf-8"))
        allowed = set(schema["properties"].keys())
        required = set(schema["required"])
        self.assertTrue(required.issubset(payload.keys()))
        self.assertTrue(set(payload.keys()).issubset(allowed))
        try:
            import jsonschema
        except ImportError:
            return
        jsonschema.Draft202012Validator(schema).validate(payload)

    def test_vector_generation_contract_roundtrip(self) -> None:
        gen = VectorGeneration(generation_id="g1", model_id="text-embed-3", dimension=1536)
        data = gen.to_dict()
        self._assert_matches_schema_keys("vector-generation-v1.schema.json", data)
        self.assertEqual(VectorGeneration.from_dict(data), gen)

    def test_recall_record_contract_roundtrip(self) -> None:
        rec = RecallRecord(
            record_id="r1",
            content="WAL mode prevents reader starvation",
            evidence_refs=("chunk:1", "doc:2"),
        )
        data = rec.to_dict()
        self._assert_matches_schema_keys("recall-record-v1.schema.json", data)
        self.assertEqual(RecallRecord.from_dict(data), rec)

    def test_llm_usage_contract_roundtrip(self) -> None:
        usage = UsageRecord(
            usage_id="u1",
            provider="openai-compat",
            model="gpt-mini",
            operation="chat",
            input_tokens=120,
            output_tokens=40,
            latency_ms=85.5,
            cost_usd=0.0004,
        )
        data = usage.to_dict()
        self._assert_matches_schema_keys("llm-usage-v1.schema.json", data)
        self.assertEqual(UsageRecord.from_dict(data), usage)

    def test_sync_watermark_contract_roundtrip(self) -> None:
        wm = SyncWatermark(stream_id="items", cursor="42", content_hash="sha256:abc", rows_synced=5)
        data = wm.to_dict()
        self._assert_matches_schema_keys("sync-watermark-v1.schema.json", data)
        self.assertEqual(SyncWatermark.from_dict(data), wm)


if __name__ == "__main__":
    unittest.main()
