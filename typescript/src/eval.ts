/**
 * Standard offline information retrieval metrics and linear-interpolated percentiles.
 */

import { NormaError } from "./errors.ts";

function dedupPrefix(rankedIds: readonly string[], k: number): string[] {
  if (!Number.isInteger(k) || k < 1) {
    throw new NormaError("k must be >= 1");
  }
  const seen = new Set<string>();
  const out: string[] = [];
  for (const id of rankedIds) {
    if (seen.has(id)) {
      continue;
    }
    seen.add(id);
    out.push(id);
    if (out.length === k) {
      break;
    }
  }
  return out;
}

/** Fraction of relevant documents retrieved within top-`k` unique results. */
export function recallAtK(
  rankedIds: readonly string[],
  relevantIds: ReadonlySet<string>,
  k: number,
): number {
  if (!Number.isInteger(k) || k < 1) {
    throw new NormaError("k must be >= 1");
  }
  if (relevantIds.size === 0) {
    return 0.0;
  }
  const top = dedupPrefix(rankedIds, k);
  let hits = 0;
  for (const id of top) {
    if (relevantIds.has(id)) {
      hits += 1;
    }
  }
  return hits / relevantIds.size;
}

/** Fraction of top-`k` slots occupied by relevant documents. */
export function precisionAtK(
  rankedIds: readonly string[],
  relevantIds: ReadonlySet<string>,
  k: number,
): number {
  const top = dedupPrefix(rankedIds, k);
  let hits = 0;
  for (const id of top) {
    if (relevantIds.has(id)) {
      hits += 1;
    }
  }
  return hits / k;
}

/** Return `1.0` if at least one relevant document appears in top-`k`, else `0.0`. */
export function hitRateAtK(
  rankedIds: readonly string[],
  relevantIds: ReadonlySet<string>,
  k: number,
): number {
  const top = dedupPrefix(rankedIds, k);
  return top.some((id) => relevantIds.has(id)) ? 1.0 : 0.0;
}

/** Reciprocal rank (`1 / rank`) of the first relevant result (optionally capped at `k`). */
export function reciprocalRank(
  rankedIds: readonly string[],
  relevantIds: ReadonlySet<string>,
  k?: number,
): number {
  const unique =
    k !== undefined ? dedupPrefix(rankedIds, k) : Array.from(new Set(rankedIds));
  for (let i = 0; i < unique.length; i += 1) {
    const id = unique[i];
    if (id !== undefined && relevantIds.has(id)) {
      return 1.0 / (i + 1);
    }
  }
  return 0.0;
}

/** Normalized Discounted Cumulative Gain at `k` for binary or graded relevance. */
export function ndcgAtK(
  rankedIds: readonly string[],
  relevance: ReadonlySet<string> | Readonly<Record<string, number>>,
  k: number,
): number {
  if (!Number.isInteger(k) || k < 1) {
    throw new NormaError("k must be >= 1");
  }
  const relMap = new Map<string, number>();
  if (relevance instanceof Set) {
    for (const id of relevance) {
      relMap.set(id, 1.0);
    }
  } else {
    for (const [id, grade] of Object.entries(relevance)) {
      if (grade > 0) {
        relMap.set(id, grade);
      }
    }
  }
  if (relMap.size === 0) {
    return 0.0;
  }

  const top = dedupPrefix(rankedIds, k);
  let dcg = 0.0;
  for (let i = 0; i < top.length; i += 1) {
    const id = top[i];
    const grade = id !== undefined ? relMap.get(id) : undefined;
    if (grade !== undefined) {
      dcg += (2 ** grade - 1.0) / Math.log2(i + 2);
    }
  }

  const idealGrades = Array.from(relMap.values())
    .sort((a, b) => b - a)
    .slice(0, k);
  let idcg = 0.0;
  for (let i = 0; i < idealGrades.length; i += 1) {
    const grade = idealGrades[i] ?? 0;
    idcg += (2 ** grade - 1.0) / Math.log2(i + 2);
  }
  return idcg > 0.0 ? dcg / idcg : 0.0;
}

/** Compute linear-interpolated percentile `p` (`0..100`) over `values`. */
export function percentile(values: readonly number[], p: number): number {
  if (!Number.isFinite(p) || p < 0 || p > 100) {
    throw new NormaError("p must be within [0, 100]");
  }
  if (values.length === 0) {
    return 0.0;
  }
  const ordered = [...values].sort((a, b) => a - b);
  if (ordered.length === 1) {
    return ordered[0] ?? 0.0;
  }
  const pos = (p / 100.0) * (ordered.length - 1);
  const lo = Math.floor(pos);
  const hi = Math.ceil(pos);
  const loVal = ordered[lo] ?? 0.0;
  const hiVal = ordered[hi] ?? loVal;
  if (lo === hi) {
    return loVal;
  }
  return loVal + (pos - lo) * (hiVal - loVal);
}
