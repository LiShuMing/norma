/**
 * Regression tests for TypeScript retrieval primitives (Bug 37).
 */

import assert from "node:assert/strict";
import test from "node:test";

import { fuseChannels, NormaError } from "../src/index.ts";

test("fuseChannels handles Object.prototype channel names without throwing or losing metadata", () => {
  const toStringHits = fuseChannels({ toString: ["doc-a"], constructor: ["doc-b"] });
  assert.equal(toStringHits.length, 2);
  assert.equal(toStringHits[0]?.docId, "doc-a");
  assert.equal(toStringHits[0]?.channelRanks["toString"], 1);
  assert.equal(toStringHits[1]?.docId, "doc-b");
  assert.equal(toStringHits[1]?.channelRanks["constructor"], 1);

  const protoChannels = JSON.parse('{"__proto__": ["doc-a"]}') as Record<string, string[]>;
  const defaultWeightHits = fuseChannels(protoChannels);
  assert.equal(defaultWeightHits.length, 1);
  const hitDefault = defaultWeightHits[0];
  assert.ok(hitDefault !== undefined);
  assert.equal(hitDefault.docId, "doc-a");
  assert.ok(Object.hasOwn(hitDefault.channelRanks, "__proto__"));
  assert.equal(hitDefault.channelRanks["__proto__"], 1);
  assert.ok(Object.hasOwn(hitDefault.channelContributions, "__proto__"));
  assert.ok(Math.abs((hitDefault.channelContributions["__proto__"] ?? 0) - 1 / 61) < 1e-12);

  const protoWeights = JSON.parse('{"__proto__": 2.0}') as Record<string, number>;
  const explicitWeightHits = fuseChannels(protoChannels, { weights: protoWeights });
  assert.equal(explicitWeightHits.length, 1);
  const hitExplicit = explicitWeightHits[0];
  assert.ok(hitExplicit !== undefined);
  assert.ok(Object.hasOwn(hitExplicit.channelRanks, "__proto__"));
  assert.equal(hitExplicit.channelRanks["__proto__"], 1);
  assert.ok(Object.hasOwn(hitExplicit.channelContributions, "__proto__"));
  assert.ok(Math.abs((hitExplicit.channelContributions["__proto__"] ?? 0) - 2 / 61) < 1e-12);
});

test("fuseChannels enforces limit=0 and validates rrfK and weights", () => {
  assert.deepEqual(fuseChannels({ fts: ["doc-a", "doc-b"] }, { limit: 0 }), []);
  assert.deepEqual(fuseChannels({ fts: ["doc-a", "doc-b"] }, { limit: -1 }), []);

  assert.throws(() => fuseChannels({ fts: ["doc-a"] }, { rrfK: 0 }), NormaError);
  assert.throws(() => fuseChannels({ fts: ["doc-a"] }, { rrfK: -1 }), NormaError);
  assert.throws(
    () => fuseChannels({ fts: ["doc-a"] }, { weights: { fts: -0.5 } }),
    NormaError,
  );
  assert.throws(
    () => fuseChannels({ fts: ["doc-a"] }, { weights: { fts: Number.NaN } }),
    NormaError,
  );
  assert.throws(
    () => fuseChannels({ fts: ["doc-a"] }, { weights: { fts: Number.POSITIVE_INFINITY } }),
    NormaError,
  );
});
