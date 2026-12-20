"""Contract serialization round-trip tests against JSON Schemas."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from norma.blobs import Envelope, sha256_text
from norma.core.errors import EnvelopeError, GuardrailViolationError
from norma.core.types import RecallRecord, SyncWatermark, UsageRecord, VectorGeneration
from norma.eval import (
    hit_rate_at_k,
    ndcg_at_k,
    percentile,
    precision_at_k,
    recall_at_k,
    reciprocal_rank,
)
from norma.retrieval import fuse_channels
from norma.security import validate_public_http_url
from norma.web import canonicalize_url

CONTRACTS_DIR = Path(__file__).resolve().parents[1] / "contracts"
FIXTURES_DIR = CONTRACTS_DIR / "fixtures"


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

    def test_shared_golden_fixtures_roundtrip_and_reject_invalid(self) -> None:
        fixture_models = {
            "vector-generation-v1.json": VectorGeneration,
            "recall-record-v1.json": RecallRecord,
            "llm-usage-v1.json": UsageRecord,
            "sync-watermark-v1.json": SyncWatermark,
        }
        try:
            import jsonschema
        except ImportError:
            jsonschema = None

        for fixture_name, model_cls in fixture_models.items():
            fixture = json.loads((FIXTURES_DIR / fixture_name).read_text(encoding="utf-8"))
            schema_file = fixture["schema"]
            schema = json.loads((CONTRACTS_DIR / schema_file).read_text(encoding="utf-8"))

            for case in fixture["valid"]:
                with self.subTest(fixture=fixture_name, valid=case["name"]):
                    record = case["record"]
                    self._assert_matches_schema_keys(schema_file, record)
                    parsed = model_cls.from_dict(record)
                    self.assertEqual(parsed.to_dict(), record)

            if jsonschema is not None:
                validator = jsonschema.Draft202012Validator(schema)
                for case in fixture["invalid"]:
                    with self.subTest(fixture=fixture_name, invalid=case["name"]):
                        self.assertFalse(
                            validator.is_valid(case["record"]),
                            f"{fixture_name}/{case['name']} should fail schema validation",
                        )

        env_fixture = json.loads((FIXTURES_DIR / "envelope-v1.json").read_text(encoding="utf-8"))
        for case in env_fixture["valid"]:
            with self.subTest(fixture="envelope-v1.json", valid=case["name"]):
                record = case["record"]
                self._assert_matches_schema_keys(env_fixture["schema"], record)
                parsed_env = Envelope.from_dict(record)
                self.assertEqual(parsed_env.to_dict(), record)
        for case in env_fixture["invalid"]:
            with (
                self.subTest(fixture="envelope-v1.json", invalid=case["name"]),
                self.assertRaises(EnvelopeError),
            ):
                Envelope.from_dict(case["record"])

    def test_shared_primitives_parity_fixtures(self) -> None:
        data = json.loads((FIXTURES_DIR / "primitives-v1.json").read_text(encoding="utf-8"))

        for case in data["canonicalize_url"]:
            with self.subTest(canonicalize_url=case["name"]):
                got = canonicalize_url(
                    case["input"],
                    strip_www=case["strip_www"],
                    preserve_trailing_slash=case["preserve_trailing_slash"],
                )
                self.assertEqual(got, case["expected"])

        for case in data["ssrf_guard"]:
            with self.subTest(ssrf=case["url"], allow_http=case["allow_http"]):
                if case["allowed"]:
                    self.assertTrue(
                        validate_public_http_url(case["url"], allow_http=case["allow_http"])
                    )
                else:
                    with self.assertRaises(GuardrailViolationError):
                        validate_public_http_url(case["url"], allow_http=case["allow_http"])

        for case in data["sha256"]:
            self.assertEqual(sha256_text(case["input"]), case["expected"])

        rrf = data["rrf"]
        hits = fuse_channels(
            rrf["channels"],
            weights=rrf["weights"],
            rrf_k=rrf["rrf_k"],
            limit=rrf["limit"],
        )
        self.assertEqual([h.doc_id for h in hits], rrf["expected_order"])
        self.assertAlmostEqual(hits[0].score, rrf["expected_top_score"], places=12)

        ev = data["eval_metrics"]
        ranked = ev["ranked"]
        relevant = set(ev["relevant"])
        k = ev["k"]
        self.assertAlmostEqual(recall_at_k(ranked, relevant, k), ev["recall_at_k"], places=12)
        self.assertAlmostEqual(precision_at_k(ranked, relevant, k), ev["precision_at_k"], places=12)
        self.assertAlmostEqual(hit_rate_at_k(ranked, relevant, k), ev["hit_rate_at_k"], places=12)
        self.assertAlmostEqual(
            reciprocal_rank(ranked, relevant, k=k),
            ev["mrr_at_k"],
            places=12,
        )
        self.assertAlmostEqual(ndcg_at_k(ranked, relevant, k), ev["ndcg_binary_at_k"], places=12)
        self.assertAlmostEqual(
            ndcg_at_k(ranked, ev["graded"], k), ev["ndcg_graded_at_k"], places=12
        )
        self.assertAlmostEqual(percentile(ev["percentile_values"], 50.0), ev["p50"], places=12)
        self.assertAlmostEqual(percentile(ev["percentile_values"], 95.0), ev["p95"], places=12)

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
