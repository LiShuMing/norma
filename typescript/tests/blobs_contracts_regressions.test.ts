/**
 * Regression tests for Domain 2 (Blobs, Envelope, CanonicalJSON, Contracts).
 */

import assert from "node:assert/strict";
import * as fsModule from "node:fs";
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import test from "node:test";

import {
  BlobCorruptionError,
  canonicalJson,
  ContentAddressedBlobStore,
  ContractValidationError,
  createEnvelope,
  dumpEnvelope,
  EnvelopeError,
  loadEnvelope,
  parseEnvelope,
  parseRecallRecord,
  parseSyncWatermark,
  parseUsageRecord,
  parseVectorGeneration,
  sha256Bytes,
  sha256Text,
} from "../src/index.ts";

const symlinkSync = (
  fsModule as unknown as { symlinkSync: (target: string, path: string) => void }
).symlinkSync;

test("Bug 9 & Bug 39: BlobStore heals corrupted regular file, rejects obstructions, filters listHashes", () => {
  const dir = mkdtempSync(join(tmpdir(), "norma-ts-reg-blobs-"));
  try {
    const store = new ContentAddressedBlobStore(dir, true);
    const payload = new Uint8Array([105, 109, 109, 117, 116, 97, 98, 108, 101]);
    const meta1 = store.put(payload, "application/octet-stream");
    assert.equal(meta1.created, true);

    // Corrupt on-disk blob and verify re-put heals atomically.
    writeFileSync(meta1.path, "CORRUPTED");
    assert.deepEqual(store.verifyAll(), [meta1.sha256]);
    const meta2 = store.put(payload, "application/octet-stream");
    assert.equal(meta2.created, true);
    assert.deepEqual(Array.from(store.get(meta1.sha256, true)), Array.from(payload));
    assert.deepEqual(store.verifyAll(), []);

    // Directory obstruction fails closed.
    const dirPayload = new Uint8Array([1, 2, 3, 4]);
    const dirDigest = sha256Bytes(dirPayload);
    const dirDest = store.pathFor(dirDigest);
    mkdirSync(dirDest, { recursive: true });
    assert.equal(store.exists(dirDigest), false);
    assert.throws(() => store.put(dirPayload), BlobCorruptionError);

    // Dangling symlink obstruction fails closed and does not crash listHashes()/verifyAll().
    const symPayload = new Uint8Array([5, 6, 7, 8]);
    const symDigest = sha256Bytes(symPayload);
    const symDest = store.pathFor(symDigest);
    mkdirSync(dirname(symDest), { recursive: true });
    symlinkSync("/nonexistent/target", symDest);
    assert.equal(store.exists(symDigest), false);
    assert.throws(() => store.put(symPayload), BlobCorruptionError);

    // Bug 39: misplaced shard entry is ignored by listHashes and does not crash verifyAll.
    const objectsDir = join(store.root, "objects");
    mkdirSync(join(objectsDir, "aa"), { recursive: true });
    writeFileSync(join(objectsDir, "aa", `bb${"0".repeat(62)}`), "misplaced");
    assert.deepEqual(store.listHashes(), [meta1.sha256]);
    assert.deepEqual(store.verifyAll(), []);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test("Bug 10: BlobStore staging filenames tolerate pre-existing deterministic orphans", () => {
  const dir = mkdtempSync(join(tmpdir(), "norma-ts-reg-staging-"));
  try {
    const store = new ContentAddressedBlobStore(dir, false);
    const payload = new Uint8Array([99, 111, 110, 99, 117, 114, 114, 101, 110, 116]);
    const digest = sha256Bytes(payload);
    const shardDir = dirname(store.pathFor(digest));
    mkdirSync(shardDir, { recursive: true });
    for (let i = 1; i <= 10; i += 1) {
      writeFileSync(join(shardDir, `.blob-${process.pid}-${i}`), "orphan");
    }
    const meta = store.put(payload);
    assert.equal(meta.created, true);
    assert.deepEqual(Array.from(store.get(digest, true)), Array.from(payload));
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test("Bug 26: canonicalJson handles undefined in arrays, Date.toJSON, and rejects NaN/Infinity", () => {
  assert.equal(canonicalJson([1, undefined, 2]), "[1,null,2]");
  const ts = new Date("2026-01-15T12:00:00.000Z");
  assert.equal(canonicalJson({ ts }), '{"ts":"2026-01-15T12:00:00.000Z"}');

  assert.throws(() => canonicalJson({ score: Number.NaN }), EnvelopeError);
  assert.throws(() => canonicalJson({ score: Number.POSITIVE_INFINITY }), EnvelopeError);

  const dir = mkdtempSync(join(tmpdir(), "norma-ts-reg-env-"));
  try {
    const p1 = join(dir, "arr.json");
    const env1 = createEnvelope("ts.array", [1, undefined, 2], "ts-test");
    dumpEnvelope(p1, env1, false);
    const loaded1 = loadEnvelope(p1);
    assert.equal(loaded1.payload_sha256, env1.payload_sha256);

    const p2 = join(dir, "date.json");
    const env2 = createEnvelope("ts.date", { ts }, "ts-test");
    dumpEnvelope(p2, env2, false);
    const loaded2 = loadEnvelope(p2);
    assert.equal(loaded2.payload_sha256, env2.payload_sha256);

    // Invalid created_at rejected by createEnvelope and parseEnvelope.
    assert.throws(
      () => createEnvelope("ts.bad", { ok: true }, "ts-test", {}, "not-a-date"),
      EnvelopeError,
    );
    assert.throws(
      () =>
        parseEnvelope({
          schema_version: 1,
          kind: "k",
          producer: "p",
          created_at: "not-a-date",
          provenance: {},
          payload_sha256: sha256Text("{}"),
          payload: {},
        }),
      EnvelopeError,
    );
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test("Bug 36: TypeScript contract parsers accept empty chunker_version, reject unsafe ints & bad dates", () => {
  // Schema-valid empty chunker_version must succeed.
  const vg = parseVectorGeneration({
    schema_version: 1,
    generation_id: "g-1",
    namespace: "docs",
    model_id: "embed-v1",
    dimension: 128,
    metric: "cosine",
    chunker_version: "",
    status: "active",
    created_at: "2026-01-15T08:00:00.000Z",
    activated_at: null,
  });
  assert.equal(vg.chunker_version, "");

  // Reject invalid created_at / activated_at.
  assert.throws(
    () =>
      parseVectorGeneration({
        schema_version: 1,
        generation_id: "g-1",
        namespace: "docs",
        model_id: "embed-v1",
        dimension: 128,
        metric: "cosine",
        status: "active",
        created_at: "not-a-date",
      }),
    ContractValidationError,
  );
  assert.throws(
    () =>
      parseVectorGeneration({
        schema_version: 1,
        generation_id: "g-1",
        namespace: "docs",
        model_id: "embed-v1",
        dimension: 128,
        metric: "cosine",
        status: "active",
        created_at: "2026-01-15T08:00:00.000Z",
        activated_at: "",
      }),
    ContractValidationError,
  );

  // Reject unsafe integers (> MAX_SAFE_INTEGER and 1e20).
  assert.throws(
    () =>
      parseSyncWatermark(
        JSON.parse(
          '{"schema_version":1,"stream_id":"s1","cursor":"c1","rows_synced":9007199254740993,"updated_at":"2026-01-15T12:00:00Z"}',
        ) as unknown,
      ),
    ContractValidationError,
  );
  assert.throws(
    () =>
      parseSyncWatermark({
        schema_version: 1,
        stream_id: "s1",
        cursor: "c1",
        rows_synced: 1e20,
        updated_at: "2026-01-15T12:00:00Z",
      }),
    ContractValidationError,
  );

  // Reject invalid date-time on RecallRecord and UsageRecord.
  assert.throws(
    () =>
      parseRecallRecord({
        schema_version: 1,
        record_id: "r1",
        namespace: "notes",
        content: "fact",
        evidence_refs: ["doc:1"],
        created_at: "not-a-date",
        updated_at: "2026-01-15T10:00:00Z",
      }),
    ContractValidationError,
  );
  assert.throws(
    () =>
      parseUsageRecord({
        schema_version: 1,
        usage_id: "u1",
        provider: "p",
        model: "m",
        operation: "chat",
        input_tokens: 1,
        output_tokens: 1,
        latency_ms: 1.0,
        created_at: "2026-01-15",
      }),
    ContractValidationError,
  );
});
