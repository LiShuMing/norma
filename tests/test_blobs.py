"""Tests for ContentAddressedBlobStore, atomic writes, and versioned Envelopes."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from norma.blobs import (
    ContentAddressedBlobStore,
    Envelope,
    atomic_write_text,
    canonical_json,
    sha256_bytes,
    sha256_file,
)
from norma.core.errors import BlobCorruptionError, EnvelopeError


class TestBlobsAndEnvelopes(unittest.TestCase):
    def test_cas_put_get_idempotency_and_corruption_detection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = ContentAddressedBlobStore(Path(tmp) / "blobs", fsync=False)
            payload = b"immutable evidence bytes"
            m1 = store.put(payload, media_type="text/plain")
            self.assertTrue(m1.created)
            self.assertEqual(m1.sha256, sha256_bytes(payload))
            self.assertTrue(store.exists(m1.sha256))

            # Duplicate put is idempotent (created=False).
            m2 = store.put(payload, media_type="text/plain")
            self.assertFalse(m2.created)
            self.assertEqual(m2.sha256, m1.sha256)
            self.assertEqual(store.get(m1.sha256), payload)
            self.assertEqual(store.list_hashes(), [m1.sha256])
            self.assertEqual(store.verify_all(), [])

            # Tampering on-disk bytes fails closed on verified read and verify_all().
            store.path_for(m1.sha256).write_bytes(b"corrupted bytes")
            self.assertEqual(store.verify_all(), [m1.sha256])
            with self.assertRaises(BlobCorruptionError):
                store.get(m1.sha256, verify=True)

            # Invalid digest rejects path traversal attempts.
            with self.assertRaises(ValueError):
                store.path_for("../etc/passwd")

    def test_atomic_write_and_sha256_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "nested" / "note.txt"
            atomic_write_text(p, "hello world", fsync=False)
            self.assertEqual(p.read_text(encoding="utf-8"), "hello world")
            self.assertEqual(sha256_file(p), sha256_bytes(b"hello world"))

    def test_envelope_roundtrip_and_fail_closed_tamper_and_version_checks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env_path = Path(tmp) / "transfer.json"
            env = Envelope(
                kind="export.bundle",
                producer="norma-test",
                provenance={"source": "unit-test"},
                payload={"items": [1, 2, 3], "meta": {"b": 2, "a": 1}},
            )
            env.dump(env_path, fsync=False)
            loaded = Envelope.load(env_path)
            self.assertEqual(loaded, env)
            self.assertEqual(
                canonical_json({"b": 2, "a": 1}),
                canonical_json({"a": 1, "b": 2}),
            )

            # Tampering payload fails closed with EnvelopeError.
            raw = json.loads(env_path.read_text(encoding="utf-8"))
            raw["payload"]["items"].append(999)
            env_path.write_text(json.dumps(raw), encoding="utf-8")
            with self.assertRaises(EnvelopeError):
                Envelope.load(env_path)

            # Unknown schema_version fails closed.
            bad_ver = env.to_dict()
            bad_ver["schema_version"] = 99
            with self.assertRaises(EnvelopeError):
                Envelope.from_dict(bad_ver)


if __name__ == "__main__":
    unittest.main()
