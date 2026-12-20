/**
 * Cross-language parity and golden-fixture tests for `@norma/core`.
 */

import assert from "node:assert/strict";
import { mkdtempSync, readdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

import {
  atomicWriteFile,
  BlobCorruptionError,
  canonicalizeUrl,
  CircuitBreaker,
  CircuitOpenError,
  ContentAddressedBlobStore,
  ContractValidationError,
  createEnvelope,
  dumpEnvelope,
  EnvelopeError,
  fuseChannels,
  GuardrailViolationError,
  hitRateAtK,
  loadEnvelope,
  ndcgAtK,
  normalizeUnitVector,
  parseEnvelope,
  parseRecallRecord,
  parseSyncWatermark,
  parseUsageRecord,
  parseVectorGeneration,
  percentile,
  precisionAtK,
  recallAtK,
  reciprocalRank,
  Redactor,
  sha256Text,
  validatePublicHttpUrl,
  VectorValidationError,
  VERSION,
} from "../src/index.ts";

interface FixtureCase {
  readonly name: string;
  readonly reason?: string;
  readonly record: unknown;
}

interface FixtureFile {
  readonly schema: string;
  readonly valid: readonly FixtureCase[];
  readonly invalid: readonly FixtureCase[];
}

const THIS_DIR = dirname(fileURLToPath(import.meta.url));
const FIXTURES_DIR = resolve(THIS_DIR, "..", "..", "contracts", "fixtures");

function loadFixture(filename: string): FixtureFile {
  const raw = readFileSync(join(FIXTURES_DIR, filename), "utf8");
  return JSON.parse(raw) as FixtureFile;
}

test("shared golden fixtures round-trip and reject invalid payloads", () => {
  const matrix: ReadonlyArray<readonly [string, (raw: unknown) => unknown]> = [
    ["vector-generation-v1.json", parseVectorGeneration],
    ["recall-record-v1.json", parseRecallRecord],
    ["llm-usage-v1.json", parseUsageRecord],
    ["sync-watermark-v1.json", parseSyncWatermark],
  ];

  for (const [filename, parser] of matrix) {
    const fixture = loadFixture(filename);
    for (const tc of fixture.valid) {
      const parsed = parser(tc.record);
      const reparsed = parser(JSON.parse(JSON.stringify(parsed)) as unknown);
      assert.deepEqual(reparsed, parsed, `${filename}/${tc.name}`);
    }
    for (const tc of fixture.invalid) {
      assert.throws(
        () => parser(tc.record),
        ContractValidationError,
        `${filename}/${tc.name} (${tc.reason ?? "invalid"})`,
      );
    }
  }
});

test("vector normalization and weighted RRF match cross-language parity", () => {
  const unit = normalizeUnitVector([3, 4], 16);
  assert.ok(Math.abs((unit[0] ?? 0) - 0.6) < 1e-12);
  assert.ok(Math.abs((unit[1] ?? 0) - 0.8) < 1e-12);
  assert.throws(() => normalizeUnitVector([], 16), VectorValidationError);
  assert.throws(() => normalizeUnitVector([0, 0], 16), VectorValidationError);
  assert.throws(() => normalizeUnitVector([Number.NaN, 1], 16), VectorValidationError);

  const hits = fuseChannels(
    { fts: ["doc-b", "doc-a", "doc-b"], vec: ["doc-a", "doc-c"] },
    { weights: { fts: 1.0, vec: 2.0 }, rrfK: 60, limit: 2 },
  );
  assert.equal(hits.length, 2);
  assert.equal(hits[0]?.docId, "doc-a");
  assert.ok(Math.abs((hits[0]?.score ?? 0) - (1.0 / 62.0 + 2.0 / 61.0)) < 1e-12);
});

test("redactor and SSRF URL guardrail enforce safety invariants", () => {
  const redactor = new Redactor();
  const sample =
    "Authorization: Bearer supersecret_token_99999 url=https://alice:pw123@example.com/a key=sk-ant-1234567890abcdef1234";
  const redacted = redactor.redactText(sample, ["custom-secret"]);
  assert.ok(!redacted.includes("supersecret_token_99999"));
  assert.ok(!redacted.includes("pw123"));
  assert.ok(!redacted.includes("sk-ant-1234567890abcdef1234"));
  assert.ok(redacted.includes("alice:[REDACTED]@example.com"));

  const original = { api_key: "raw", nested: { password: "secret", ok: "yes" } };
  const cleaned = redactor.redactRecord(original);
  assert.equal(cleaned["api_key"], "[REDACTED]");
  assert.equal(original.api_key, "raw");

  assert.equal(validatePublicHttpUrl("https://example.com/a"), "https://example.com/a");
  assert.throws(() => validatePublicHttpUrl("http://example.com/a"), GuardrailViolationError);
  assert.equal(validatePublicHttpUrl("http://example.com/a", true), "http://example.com/a");
  assert.throws(() => validatePublicHttpUrl("https://localhost/api"), GuardrailViolationError);
  assert.throws(() => validatePublicHttpUrl("https://127.0.0.1/api"), GuardrailViolationError);
  assert.throws(() => validatePublicHttpUrl("https://10.0.0.5/api"), GuardrailViolationError);
  assert.throws(() => validatePublicHttpUrl("https://[::1]/api"), GuardrailViolationError);
  assert.equal(validatePublicHttpUrl("https://93.184.216.34/"), "https://93.184.216.34/");
});

test("canonicalizeUrl normalizes URLs deterministically", () => {
  const got = canonicalizeUrl(
    "HTTPS://Example.COM:443/docs/page/?b=2&utm_source=x&fbclid=y&a=1#frag",
  );
  assert.equal(got, "https://example.com/docs/page?a=1&b=2");

  const got2 = canonicalizeUrl("http://www.Example.org:80/dir/?ref=home&k=v", {
    stripWww: true,
    preserveTrailingSlash: true,
  });
  assert.equal(got2, "http://example.org/dir/?k=v");
});

test("CircuitBreaker transitions and atomicWriteFile persist cleanly", async () => {
  let nowMs = 0;
  const cb = new CircuitBreaker({
    name: "upstream",
    failureThreshold: 2,
    recoveryTimeoutMs: 10_000,
    halfOpenMaxCalls: 1,
    clockMs: () => nowMs,
  });

  assert.throws(() =>
    cb.call(() => {
      throw new Error("boom");
    }),
  );
  assert.equal(cb.state, "closed");
  assert.throws(() =>
    cb.call(() => {
      throw new Error("boom");
    }),
  );
  assert.equal(cb.state, "open");
  assert.throws(() => cb.call(() => "never"), CircuitOpenError);

  nowMs += 10_000;
  assert.equal(cb.state, "half_open");
  const recovered = await cb.callAsync(async () => "ok");
  assert.equal(recovered, "ok");
  assert.equal(cb.state, "closed");

  const dir = mkdtempSync(join(tmpdir(), "norma-ts-test-"));
  try {
    const target = join(dir, "nested", "state.json");
    atomicWriteFile(target, '{"ok":true}', true);
    assert.equal(readFileSync(target, "utf8"), '{"ok":true}');
    assert.equal(readdirSync(dirname(target)).length, 1);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test("blobs CAS store, envelope golden fixtures, and shared primitives parity", () => {
  const envFixture = loadFixture("envelope-v1.json");
  for (const tc of envFixture.valid) {
    const parsed = parseEnvelope(tc.record);
    assert.deepEqual(parseEnvelope(JSON.parse(JSON.stringify(parsed)) as unknown), parsed);
  }
  for (const tc of envFixture.invalid) {
    assert.throws(() => parseEnvelope(tc.record), EnvelopeError, tc.name);
  }

  const dir = mkdtempSync(join(tmpdir(), "norma-ts-cas-"));
  try {
    const store = new ContentAddressedBlobStore(dir, true);
    const payload = new Uint8Array([104, 101, 108, 108, 111]);
    const meta1 = store.put(payload, "text/plain");
    assert.equal(meta1.created, true);
    const meta2 = store.put(payload, "text/plain");
    assert.equal(meta2.created, false);
    assert.deepEqual(Array.from(store.get(meta1.sha256, true)), Array.from(payload));
    assert.deepEqual(store.verifyAll(), []);

    writeFileSync(meta1.path, "tampered");
    assert.throws(() => store.get(meta1.sha256, true), BlobCorruptionError);
    assert.deepEqual(store.verifyAll(), [meta1.sha256]);

    const env = createEnvelope("test.kind", { b: 2, a: 1 }, "ts-test");
    const envPath = join(dir, "env.json");
    dumpEnvelope(envPath, env, true);
    const loaded = loadEnvelope(envPath);
    assert.equal(loaded.payload_sha256, env.payload_sha256);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }

  interface PrimitivesFixture {
    readonly canonicalize_url: readonly {
      readonly name: string;
      readonly input: string;
      readonly strip_www: boolean;
      readonly preserve_trailing_slash: boolean;
      readonly expected: string;
    }[];
    readonly ssrf_guard: readonly {
      readonly url: string;
      readonly allow_http: boolean;
      readonly allowed: boolean;
    }[];
    readonly sha256: readonly { readonly input: string; readonly expected: string }[];
    readonly rrf: {
      readonly channels: Record<string, readonly string[]>;
      readonly weights: Record<string, number>;
      readonly rrf_k: number;
      readonly limit: number;
      readonly expected_order: readonly string[];
      readonly expected_top_score: number;
    };
    readonly eval_metrics: {
      readonly ranked: readonly string[];
      readonly relevant: readonly string[];
      readonly graded: Record<string, number>;
      readonly k: number;
      readonly recall_at_k: number;
      readonly precision_at_k: number;
      readonly hit_rate_at_k: number;
      readonly mrr_at_k: number;
      readonly ndcg_binary_at_k: number;
      readonly ndcg_graded_at_k: number;
      readonly percentile_values: readonly number[];
      readonly p50: number;
      readonly p95: number;
    };
  }

  const primitives = JSON.parse(
    readFileSync(join(FIXTURES_DIR, "primitives-v1.json"), "utf8"),
  ) as PrimitivesFixture;

  for (const tc of primitives.canonicalize_url) {
    assert.equal(
      canonicalizeUrl(tc.input, {
        stripWww: tc.strip_www,
        preserveTrailingSlash: tc.preserve_trailing_slash,
      }),
      tc.expected,
      tc.name,
    );
  }
  for (const tc of primitives.ssrf_guard) {
    if (tc.allowed) {
      assert.equal(validatePublicHttpUrl(tc.url, tc.allow_http), tc.url);
    } else {
      assert.throws(() => validatePublicHttpUrl(tc.url, tc.allow_http), GuardrailViolationError);
    }
  }
  for (const tc of primitives.sha256) {
    assert.equal(sha256Text(tc.input), tc.expected);
  }

  const hits = fuseChannels(primitives.rrf.channels, {
    weights: primitives.rrf.weights,
    rrfK: primitives.rrf.rrf_k,
    limit: primitives.rrf.limit,
  });
  assert.deepEqual(
    hits.map((h) => h.docId),
    primitives.rrf.expected_order,
  );
  assert.ok(Math.abs((hits[0]?.score ?? 0) - primitives.rrf.expected_top_score) < 1e-12);

  const ev = primitives.eval_metrics;
  const relSet = new Set(ev.relevant);
  assert.ok(Math.abs(recallAtK(ev.ranked, relSet, ev.k) - ev.recall_at_k) < 1e-12);
  assert.ok(Math.abs(precisionAtK(ev.ranked, relSet, ev.k) - ev.precision_at_k) < 1e-12);
  assert.ok(Math.abs(hitRateAtK(ev.ranked, relSet, ev.k) - ev.hit_rate_at_k) < 1e-12);
  assert.ok(Math.abs(reciprocalRank(ev.ranked, relSet, ev.k) - ev.mrr_at_k) < 1e-12);
  assert.ok(Math.abs(ndcgAtK(ev.ranked, relSet, ev.k) - ev.ndcg_binary_at_k) < 1e-12);
  assert.ok(Math.abs(ndcgAtK(ev.ranked, ev.graded, ev.k) - ev.ndcg_graded_at_k) < 1e-12);
  assert.ok(Math.abs(percentile(ev.percentile_values, 50) - ev.p50) < 1e-12);
  assert.ok(Math.abs(percentile(ev.percentile_values, 95) - ev.p95) < 1e-12);
});

test("VERSION matches repository root VERSION and package.json", () => {
  const repoRoot = resolve(THIS_DIR, "..", "..");
  const rootVersion = readFileSync(join(repoRoot, "VERSION"), "utf8").trim();
  const pkg = JSON.parse(
    readFileSync(join(repoRoot, "typescript", "package.json"), "utf8"),
  ) as { readonly version: string };
  assert.equal(VERSION, rootVersion);
  assert.equal(pkg.version, rootVersion);
});
