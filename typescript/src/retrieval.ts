/**
 * Cross-language retrieval primitives: L2 unit-vector normalization and weighted RRF.
 */

import { NormaError, VectorValidationError } from "./errors.ts";

export const DEFAULT_MAX_VECTOR_DIMENSION = 16384;

/** Validate finite elements and return an L2-normalized unit vector. */
export function normalizeUnitVector(
  values: readonly number[],
  maxDimension = DEFAULT_MAX_VECTOR_DIMENSION,
): number[] {
  if (values.length === 0 || values.length > maxDimension) {
    throw new VectorValidationError(`vector must have 1..${maxDimension} dimensions`);
  }
  let sqSum = 0;
  for (const val of values) {
    if (typeof val !== "number" || !Number.isFinite(val)) {
      throw new VectorValidationError("vector elements must be finite real numbers");
    }
    sqSum += val * val;
  }
  const norm = Math.sqrt(sqSum);
  if (!Number.isFinite(norm) || norm < 1e-12) {
    throw new VectorValidationError("vector norm must be strictly positive");
  }
  return values.map((v) => v / norm);
}

export interface FusedChannelHit {
  readonly docId: string;
  readonly score: number;
  readonly channelRanks: Readonly<Record<string, number>>;
  readonly channelContributions: Readonly<Record<string, number>>;
}

export interface FuseChannelsOptions {
  readonly weights?: Readonly<Record<string, number>>;
  readonly rrfK?: number;
  readonly limit?: number;
}

/**
 * Fuse N ranked document ID lists via weighted Reciprocal Rank Fusion.
 * Ties break deterministically by `docId` ascending.
 */
export function fuseChannels(
  channels: Readonly<Record<string, readonly string[]>>,
  options: FuseChannelsOptions = {},
): FusedChannelHit[] {
  const rrfK = options.rrfK ?? 60;
  if (!Number.isInteger(rrfK) || rrfK < 1) {
    throw new NormaError("rrfK must be a positive integer");
  }
  const limit = options.limit;
  if (limit !== undefined && limit <= 0) {
    return [];
  }

  const weights = options.weights ?? {};
  const scores = new Map<string, number>();
  const ranksMap = new Map<string, Record<string, number>>();
  const contribMap = new Map<string, Record<string, number>>();

  for (const [channelName, rawIds] of Object.entries(channels)) {
    const rawWeight = Object.hasOwn(weights, channelName) ? weights[channelName] : undefined;
    const weight = rawWeight ?? 1.0;
    if (typeof weight !== "number" || !Number.isFinite(weight) || weight < 0) {
      throw new NormaError(`invalid weight for channel '${channelName}': ${String(weight)}`);
    }
    if (weight === 0) {
      continue;
    }
    const seen = new Set<string>();
    let rank = 0;
    for (const docId of rawIds) {
      if (seen.has(docId)) {
        continue;
      }
      seen.add(docId);
      rank += 1;
      const contribution = weight / (rrfK + rank);
      scores.set(docId, (scores.get(docId) ?? 0) + contribution);
      let ranks = ranksMap.get(docId);
      if (ranks === undefined) {
        ranks = {};
        ranksMap.set(docId, ranks);
      }
      Object.defineProperty(ranks, channelName, {
        value: rank,
        enumerable: true,
        writable: true,
        configurable: true,
      });
      let contribs = contribMap.get(docId);
      if (contribs === undefined) {
        contribs = {};
        contribMap.set(docId, contribs);
      }
      Object.defineProperty(contribs, channelName, {
        value: contribution,
        enumerable: true,
        writable: true,
        configurable: true,
      });
    }
  }

  const fused: FusedChannelHit[] = [];
  for (const [docId, score] of scores.entries()) {
    fused.push({
      docId,
      score,
      channelRanks: ranksMap.get(docId) ?? {},
      channelContributions: contribMap.get(docId) ?? {},
    });
  }
  fused.sort((a, b) => {
    if (b.score !== a.score) {
      return b.score - a.score;
    }
    if (a.docId < b.docId) return -1;
    if (a.docId > b.docId) return 1;
    return 0;
  });
  return limit !== undefined ? fused.slice(0, limit) : fused;
}
