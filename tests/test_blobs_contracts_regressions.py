"""Regression tests for Domain 2: Blobs, Envelope, and Contract validation."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from typing import Any

from norma.blobs import (
    ContentAddressedBlobStore,
    Envelope,
    canonical_json,
    sha256_bytes,
    sha256_text,
)
from norma.core.errors import BlobCorruptionError, EnvelopeError, NormaError
from norma.core.types import (
    ContractValidationError,
    RecallRecord,
    SyncWatermark,
    UsageRecord,
    VectorGeneration,
)

FIXTURES_DIR = Path(__file__).resolve().parents[1] / "contracts" / "fixtures"


class TestBlobStoreRegressions(unittest.TestCase):
    """Covers Bug 9 (integrity & obstructions) and Bug 39 (list_hashes & verify_all)."""

    def test_put_heals_corrupted_regular_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = ContentAddressedBlobStore(Path(tmp) / "cas", fsync=True)
            payload = b"immutable norma evidence payload"
            meta1 = store.put(payload)
            self.assertTrue(meta1.created)

            # Corrupt on-disk blob bytes.
            dest = store.path_for(meta1.sha256)
            dest.write_bytes(b"CORRUPTED")
            self.assertEqual(store.verify_all(), [meta1.sha256])
            with self.assertRaises(BlobCorruptionError):
                store.get(meta1.sha256, verify=True)

            # Re-putting known-good payload heals the corrupted slot atomically.
            meta2 = store.put(payload)
            self.assertTrue(meta2.created)
            self.assertEqual(store.get(meta1.sha256, verify=True), payload)
            self.assertEqual(store.get(meta1.sha256, verify=False), payload)
            self.assertEqual(store.verify_all(), [])

            # Subsequent duplicate put is a clean idempotent no-op.
            meta3 = store.put(payload)
            self.assertFalse(meta3.created)

    def test_put_rejects_directory_and_dangling_symlink_obstructions(self) -> None:
        payload = b"obstructed blob payload"
        digest = sha256_bytes(payload)

        with tempfile.TemporaryDirectory() as tmp:
            store_dir = ContentAddressedBlobStore(Path(tmp) / "cas_dir", fsync=False)
            dest = store_dir.path_for(digest)
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.mkdir()
            self.assertFalse(store_dir.exists(digest))
            with self.assertRaises(BlobCorruptionError):
                store_dir.put(payload)
            self.assertFalse(store_dir.exists(digest))

            store_sym = ContentAddressedBlobStore(Path(tmp) / "cas_sym", fsync=False)
            sym_dest = store_sym.path_for(digest)
            sym_dest.parent.mkdir(parents=True, exist_ok=True)
            os.symlink("/nonexistent/target", sym_dest)
            self.assertFalse(store_sym.exists(digest))
            with self.assertRaises(BlobCorruptionError):
                store_sym.put(payload)
            self.assertEqual(store_sym.list_hashes(), [])
            self.assertEqual(store_sym.verify_all(), [])

    def test_list_hashes_and_verify_all_ignore_misplaced_newline_and_uppercase(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = ContentAddressedBlobStore(Path(tmp) / "cas", fsync=False)
            meta = store.put(b"healthy blob")
            healthy = meta.sha256
            objects_dir = store.root / "objects"

            # Misplaced shard entry (prefix bb inside shard aa).
            (objects_dir / "aa").mkdir(parents=True, exist_ok=True)
            (objects_dir / "aa" / ("bb" + "0" * 62)).write_bytes(b"misplaced")
            # Duplicate of healthy blob inside wrong shard.
            (objects_dir / "aa" / healthy).write_bytes(b"healthy blob")
            # Trailing newline filename in same shard.
            (objects_dir / healthy[:2] / f"{healthy}\n").write_bytes(b"stray newline")
            # Uppercase hex filename in same shard.
            (objects_dir / healthy[:2] / healthy.upper()).write_bytes(b"stray upper")

            self.assertEqual(store.list_hashes(), [healthy])
            self.assertEqual(store.verify_all(), [])


class TestEnvelopeRegressions(unittest.TestCase):
    """Covers Bug 24 (fail-closed from_dict/load) and Bug 26 (canonical_json parity)."""

    def test_from_dict_rejects_empty_sha256_integrity_bypass(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "env.json"
            env = Envelope(
                kind="export.bundle",
                producer="norma-producer",
                provenance={"source": "unit-test"},
                created_at="2026-01-15T12:00:00.000Z",
                payload={"items": [1, 2, 3], "amount": 100},
            )
            env.dump(path, fsync=False)
            raw = json.loads(path.read_text(encoding="utf-8"))
            raw["payload"]["amount"] = 999999
            raw["payload_sha256"] = ""
            path.write_text(json.dumps(raw), encoding="utf-8")

            with self.assertRaises(EnvelopeError):
                Envelope.load(path)
            with self.assertRaises(EnvelopeError):
                Envelope.from_dict(raw)

    def test_from_dict_rejects_unknown_keys_missing_fields_and_wrong_types(self) -> None:
        base = Envelope(
            kind="export.bundle",
            producer="norma-producer",
            provenance={"source": "unit-test"},
            created_at="2026-01-15T12:00:00.000Z",
            payload={"k": "v"},
        ).to_dict()

        # Unknown extra key.
        extra = dict(base, unexpected_extra="injected")
        with self.assertRaises(EnvelopeError):
            Envelope.from_dict(extra)

        # Missing required fields (producer, created_at, provenance, payload).
        for missing_key in ("producer", "created_at", "provenance", "payload"):
            partial = dict(base)
            del partial[missing_key]
            with self.subTest(missing=missing_key), self.assertRaises(EnvelopeError):
                Envelope.from_dict(partial)

        # Wrong JSON types and malformed provenance / payload / timestamps.
        bad_variants: list[dict[str, Any]] = [
            dict(base, kind=None),
            dict(base, producer=42),
            dict(base, created_at=12345),
            dict(base, created_at="not-a-date"),
            dict(base, provenance=[["k", "v"]]),
            dict(base, provenance=123),
            dict(base, provenance="abc"),
            dict(base, provenance=None),
            dict(base, payload=object()),
        ]
        for idx, variant in enumerate(bad_variants):
            with self.subTest(variant=idx), self.assertRaises(EnvelopeError):
                Envelope.from_dict(variant)

    def test_load_invalid_utf8_and_nan_raises_envelope_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bad_utf8 = Path(tmp) / "bad_utf8.json"
            bad_utf8.write_bytes(b"\xff\xfe\x80\x81")
            with self.assertRaises(EnvelopeError):
                Envelope.load(bad_utf8)

            nan_file = Path(tmp) / "nan.json"
            nan_file.write_text(
                '{"schema_version":1,"kind":"k","producer":"p","created_at":"2026-01-15T12:00:00Z",'
                '"provenance":{},"payload_sha256":"' + ("0" * 64) + '","payload":{"score":NaN}}',
                encoding="utf-8",
            )
            with self.assertRaises(EnvelopeError):
                Envelope.load(nan_file)

    def test_canonical_json_whole_floats_int64_nan_and_mutation_guard(self) -> None:
        # Whole-valued floats normalize identically to Go/Rust/TS.
        self.assertEqual(canonical_json({"hit_rate_at_k": 1.0}), '{"hit_rate_at_k":1}')
        self.assertEqual(canonical_json({"z": -0.0, "a": 0.0}), '{"a":0,"z":0}')
        self.assertEqual(canonical_json({"id": 9007199254740993}), '{"id":9007199254740993}')
        self.assertEqual(
            sha256_text(canonical_json({"hit_rate_at_k": 1.0})),
            sha256_text('{"hit_rate_at_k":1}'),
        )

        # NaN and Infinity fail closed.
        for bad in (float("nan"), float("inf"), float("-inf")):
            with self.assertRaises(ValueError):
                canonical_json({"score": bad})
            with self.assertRaises(EnvelopeError):
                Envelope(kind="metrics", payload={"score": bad})

        # Post-construction payload mutation fails closed on dump().
        payload: dict[str, Any] = {"items": [1, 2]}
        env = Envelope(kind="export", payload=payload)
        payload["items"].append(3)
        with tempfile.TemporaryDirectory() as tmp, self.assertRaises(EnvelopeError):
            env.dump(Path(tmp) / "mutated.json", fsync=False)


class TestContractValidationRegressions(unittest.TestCase):
    """Covers Bug 36 (strict schema validation in Python from_dict)."""

    def test_all_invalid_golden_fixtures_rejected_by_from_dict(self) -> None:
        fixture_models: dict[str, Any] = {
            "vector-generation-v1.json": VectorGeneration,
            "recall-record-v1.json": RecallRecord,
            "llm-usage-v1.json": UsageRecord,
            "sync-watermark-v1.json": SyncWatermark,
        }
        for filename, model_cls in fixture_models.items():
            fixture = json.loads((FIXTURES_DIR / filename).read_text(encoding="utf-8"))
            for case in fixture["invalid"]:
                with (
                    self.subTest(fixture=filename, case=case["name"]),
                    self.assertRaises((ContractValidationError, NormaError, ValueError)),
                ):
                    model_cls.from_dict(case["record"])

    def test_recall_usage_watermark_and_generation_strict_checks(self) -> None:
        # RecallRecord rejects string tombstone, string evidence_refs, unknown keys, bad datetime.
        valid_recall: dict[str, Any] = {
            "schema_version": 1,
            "record_id": "rec-1",
            "namespace": "notes",
            "content": "fact",
            "evidence_refs": ["doc:1"],
            "created_at": "2026-01-15T10:00:00.000Z",
            "updated_at": "2026-01-15T10:00:00.000Z",
        }
        rec = RecallRecord.from_dict(valid_recall)
        self.assertEqual(rec.confidence, 1.0)
        self.assertFalse(rec.tombstone)

        for bad_patch in (
            {"tombstone": "false"},
            {"evidence_refs": "doc:1"},
            {"evidence_refs": [""]},
            {"confidence": 1.5},
            {"confidence": True},
            {"extra_key": True},
            {"tenant_id": ""},
            {"created_at": "not-a-date"},
            {"updated_at": "2026-01-15"},
        ):
            payload = dict(valid_recall, **bad_patch)
            with self.subTest(recall_bad=bad_patch), self.assertRaises(ContractValidationError):
                RecallRecord.from_dict(payload)

        # UsageRecord rejects negative metrics, bad enums, string cache_hit, empty status.
        valid_usage: dict[str, Any] = {
            "schema_version": 1,
            "usage_id": "u-1",
            "provider": "openai",
            "model": "gpt-mini",
            "operation": "chat",
            "input_tokens": 10,
            "output_tokens": 5,
            "latency_ms": 12.5,
            "created_at": "2026-01-15T11:00:00Z",
        }
        self.assertEqual(UsageRecord.from_dict(valid_usage).status, "ok")
        for bad_usage_patch in (
            {"input_tokens": -1},
            {"output_tokens": True},
            {"cost_usd": -0.1},
            {"latency_ms": float("nan")},
            {"operation": "image"},
            {"status": ""},
            {"status": "corrupted"},
            {"cache_hit": "false"},
            {"namespace": ""},
        ):
            payload = dict(valid_usage, **bad_usage_patch)
            with (
                self.subTest(usage_bad=bad_usage_patch),
                self.assertRaises(ContractValidationError),
            ):
                UsageRecord.from_dict(payload)

        # VectorGeneration allows empty chunker_version, rejects invalid activated_at.
        valid_vg: dict[str, Any] = {
            "schema_version": 1,
            "generation_id": "g-1",
            "namespace": "docs",
            "model_id": "embed-v1",
            "dimension": 128,
            "metric": "cosine",
            "chunker_version": "",
            "status": "active",
            "created_at": "2026-01-15T08:00:00Z",
            "activated_at": None,
        }
        self.assertEqual(VectorGeneration.from_dict(valid_vg).chunker_version, "")
        with self.assertRaises(ContractValidationError):
            VectorGeneration.from_dict(dict(valid_vg, activated_at=""))
        with self.assertRaises(ContractValidationError):
            VectorGeneration.from_dict(dict(valid_vg, activated_at="not-a-date"))

        # SyncWatermark allows empty cursor, rejects unknown key & missing cursor.
        valid_wm: dict[str, Any] = {
            "schema_version": 1,
            "stream_id": "s-1",
            "cursor": "",
            "updated_at": "2026-01-15T12:00:00Z",
        }
        self.assertEqual(SyncWatermark.from_dict(valid_wm).cursor, "")
        missing_cursor = dict(valid_wm)
        del missing_cursor["cursor"]
        with self.assertRaises(ContractValidationError):
            SyncWatermark.from_dict(missing_cursor)
        with self.assertRaises(ContractValidationError):
            SyncWatermark.from_dict(dict(valid_wm, unexpected=True))


if __name__ == "__main__":
    unittest.main()
