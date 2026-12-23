/**
 * Cross-language contract interfaces and strict runtime parsers matching
 * `contracts/*-v1.schema.json`.
 */

import { ContractValidationError } from "./errors.ts";

export const MAX_VECTOR_DIMENSION = 16384;

export type VectorMetric = "cosine" | "dot" | "l2";
export type GenerationStatus = "building" | "active" | "retired" | "failed";
export type UsageOperation = "chat" | "embedding" | "rerank" | "tool";
export type UsageStatus = "ok" | "error";

export interface VectorGeneration {
  readonly schema_version: 1;
  readonly generation_id: string;
  readonly tenant_id: string;
  readonly namespace: string;
  readonly model_id: string;
  readonly dimension: number;
  readonly metric: VectorMetric;
  readonly chunker_version: string;
  readonly status: GenerationStatus;
  readonly vector_count: number;
  readonly created_at: string;
  readonly activated_at: string | null;
  readonly source_machine_id: string;
}

export interface RecallRecord {
  readonly schema_version: 1;
  readonly record_id: string;
  readonly tenant_id: string;
  readonly namespace: string;
  readonly kind: string;
  readonly content: string;
  readonly evidence_refs: readonly string[];
  readonly confidence: number;
  readonly metadata: Readonly<Record<string, unknown>>;
  readonly tombstone: boolean;
  readonly origin: string;
  readonly source_machine_id: string;
  readonly created_at: string;
  readonly updated_at: string;
}

export interface UsageRecord {
  readonly schema_version: 1;
  readonly usage_id: string;
  readonly tenant_id: string;
  readonly namespace: string;
  readonly provider: string;
  readonly model: string;
  readonly operation: UsageOperation;
  readonly input_tokens: number;
  readonly output_tokens: number;
  readonly cached_input_tokens: number;
  readonly cost_usd: number;
  readonly latency_ms: number;
  readonly cache_hit: boolean;
  readonly status: UsageStatus;
  readonly trace_id: string | null;
  readonly created_at: string;
}

export interface SyncWatermark {
  readonly schema_version: 1;
  readonly stream_id: string;
  readonly tenant_id: string;
  readonly namespace: string;
  readonly source_machine_id: string;
  readonly cursor: string;
  readonly content_hash: string | null;
  readonly rows_synced: number;
  readonly metadata: Readonly<Record<string, unknown>>;
  readonly updated_at: string;
}

function asObject(raw: unknown): Record<string, unknown> {
  if (typeof raw !== "object" || raw === null || Array.isArray(raw)) {
    throw new ContractValidationError("expected JSON object");
  }
  return raw as Record<string, unknown>;
}

function rejectUnknownKeys(obj: Record<string, unknown>, allowed: ReadonlySet<string>): void {
  for (const key of Object.keys(obj)) {
    if (!allowed.has(key)) {
      throw new ContractValidationError(`unknown contract field '${key}'`);
    }
  }
}

function requireSchemaV1(obj: Record<string, unknown>): 1 {
  if (obj["schema_version"] !== 1) {
    throw new ContractValidationError("schema_version must be 1");
  }
  return 1;
}

function requireNonEmptyString(obj: Record<string, unknown>, key: string): string {
  const val = obj[key];
  if (typeof val !== "string" || val.trim().length === 0) {
    throw new ContractValidationError(`field '${key}' must be a non-empty string`);
  }
  return val;
}

function requireString(obj: Record<string, unknown>, key: string): string {
  const val = obj[key];
  if (typeof val !== "string") {
    throw new ContractValidationError(`field '${key}' must be a string`);
  }
  return val;
}

const RFC3339_RE =
  /^(\d{4})-(\d{2})-(\d{2})[Tt](\d{2}):(\d{2}):(\d{2})(?:\.\d+)?(?:[Zz]|([+-])(\d{2}):(\d{2}))$/;

function isValidRfc3339(value: string): boolean {
  const m = RFC3339_RE.exec(value);
  if (m === null) {
    return false;
  }
  const year = Number(m[1]);
  const month = Number(m[2]);
  const day = Number(m[3]);
  const hour = Number(m[4]);
  const minute = Number(m[5]);
  const second = Number(m[6]);
  if (month < 1 || month > 12 || hour > 23 || minute > 59 || second > 59) {
    return false;
  }
  const isLeap = (year % 4 === 0 && year % 100 !== 0) || year % 400 === 0;
  const maxDays = [31, isLeap ? 29 : 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31];
  const maxDay = maxDays[month - 1];
  if (maxDay === undefined || day < 1 || day > maxDay) {
    return false;
  }
  if (m[7] !== undefined) {
    const offH = Number(m[8]);
    const offM = Number(m[9]);
    if (offH > 23 || offM > 59) {
      return false;
    }
  }
  return true;
}

function optionalString(obj: Record<string, unknown>, key: string, fallback: string): string {
  const val = obj[key];
  if (val === undefined) {
    return fallback;
  }
  if (typeof val !== "string" || val.trim().length === 0) {
    throw new ContractValidationError(`field '${key}' must be a non-empty string`);
  }
  return val;
}

function optionalAnyString(obj: Record<string, unknown>, key: string, fallback: string): string {
  const val = obj[key];
  if (val === undefined) {
    return fallback;
  }
  if (typeof val !== "string") {
    throw new ContractValidationError(`field '${key}' must be a string`);
  }
  return val;
}

function optionalNullableString(obj: Record<string, unknown>, key: string): string | null {
  const val = obj[key];
  if (val === undefined || val === null) {
    return null;
  }
  if (typeof val !== "string") {
    throw new ContractValidationError(`field '${key}' must be string or null`);
  }
  return val;
}

function requireDateTime(obj: Record<string, unknown>, key: string): string {
  const val = requireNonEmptyString(obj, key);
  if (!isValidRfc3339(val)) {
    throw new ContractValidationError(`field '${key}' must be a valid RFC 3339 date-time`);
  }
  return val;
}

function optionalNullableDateTime(obj: Record<string, unknown>, key: string): string | null {
  const val = optionalNullableString(obj, key);
  if (val !== null && !isValidRfc3339(val)) {
    throw new ContractValidationError(`field '${key}' must be a valid RFC 3339 date-time`);
  }
  return val;
}

function requireInt(obj: Record<string, unknown>, key: string, min: number, max?: number): number {
  const val = obj[key];
  if (typeof val !== "number" || !Number.isSafeInteger(val) || val < min) {
    throw new ContractValidationError(`field '${key}' must be a safe integer >= ${min}`);
  }
  if (max !== undefined && val > max) {
    throw new ContractValidationError(`field '${key}' must be <= ${max}`);
  }
  return val;
}

function optionalInt(obj: Record<string, unknown>, key: string, fallback: number, min: number): number {
  const val = obj[key];
  if (val === undefined) {
    return fallback;
  }
  if (typeof val !== "number" || !Number.isSafeInteger(val) || val < min) {
    throw new ContractValidationError(`field '${key}' must be a safe integer >= ${min}`);
  }
  return val;
}

function requireNonNegativeNumber(obj: Record<string, unknown>, key: string): number {
  const val = obj[key];
  if (typeof val !== "number" || !Number.isFinite(val) || val < 0) {
    throw new ContractValidationError(`field '${key}' must be a finite number >= 0`);
  }
  return val;
}

function optionalNumberInRange(
  obj: Record<string, unknown>,
  key: string,
  fallback: number,
  min: number,
  max?: number,
): number {
  const val = obj[key];
  if (val === undefined) {
    return fallback;
  }
  if (typeof val !== "number" || !Number.isFinite(val) || val < min || (max !== undefined && val > max)) {
    throw new ContractValidationError(`field '${key}' is out of range`);
  }
  return val;
}

function optionalBool(obj: Record<string, unknown>, key: string, fallback: boolean): boolean {
  const val = obj[key];
  if (val === undefined) {
    return fallback;
  }
  if (typeof val !== "boolean") {
    throw new ContractValidationError(`field '${key}' must be boolean`);
  }
  return val;
}

function optionalRecord(obj: Record<string, unknown>, key: string): Record<string, unknown> {
  const val = obj[key];
  if (val === undefined) {
    return {};
  }
  return { ...asObject(val) };
}

const VECTOR_GEN_KEYS = new Set([
  "schema_version",
  "generation_id",
  "tenant_id",
  "namespace",
  "model_id",
  "dimension",
  "metric",
  "chunker_version",
  "status",
  "vector_count",
  "created_at",
  "activated_at",
  "source_machine_id",
]);

/** Parse and strictly validate a `VectorGeneration` record. */
export function parseVectorGeneration(raw: unknown): VectorGeneration {
  const obj = asObject(raw);
  rejectUnknownKeys(obj, VECTOR_GEN_KEYS);
  const metric = requireNonEmptyString(obj, "metric");
  if (metric !== "cosine" && metric !== "dot" && metric !== "l2") {
    throw new ContractValidationError(`unsupported metric '${metric}'`);
  }
  const status = requireNonEmptyString(obj, "status");
  if (status !== "building" && status !== "active" && status !== "retired" && status !== "failed") {
    throw new ContractValidationError(`unsupported status '${status}'`);
  }
  return {
    schema_version: requireSchemaV1(obj),
    generation_id: requireNonEmptyString(obj, "generation_id"),
    tenant_id: optionalString(obj, "tenant_id", "default"),
    namespace: requireNonEmptyString(obj, "namespace"),
    model_id: requireNonEmptyString(obj, "model_id"),
    dimension: requireInt(obj, "dimension", 1, MAX_VECTOR_DIMENSION),
    metric,
    chunker_version: optionalAnyString(obj, "chunker_version", "v1"),
    status,
    vector_count: optionalInt(obj, "vector_count", 0, 0),
    created_at: requireDateTime(obj, "created_at"),
    activated_at: optionalNullableDateTime(obj, "activated_at"),
    source_machine_id: optionalString(obj, "source_machine_id", "local"),
  };
}

const RECALL_KEYS = new Set([
  "schema_version",
  "record_id",
  "tenant_id",
  "namespace",
  "kind",
  "content",
  "evidence_refs",
  "confidence",
  "metadata",
  "tombstone",
  "origin",
  "source_machine_id",
  "created_at",
  "updated_at",
]);

/** Parse and strictly validate a `RecallRecord`. */
export function parseRecallRecord(raw: unknown): RecallRecord {
  const obj = asObject(raw);
  rejectUnknownKeys(obj, RECALL_KEYS);
  const refsRaw = obj["evidence_refs"];
  if (!Array.isArray(refsRaw)) {
    throw new ContractValidationError("field 'evidence_refs' must be an array");
  }
  const refs: string[] = [];
  for (const item of refsRaw) {
    if (typeof item !== "string" || item.length === 0) {
      throw new ContractValidationError("evidence_refs items must be non-empty strings");
    }
    refs.push(item);
  }
  return {
    schema_version: requireSchemaV1(obj),
    record_id: requireNonEmptyString(obj, "record_id"),
    tenant_id: optionalString(obj, "tenant_id", "default"),
    namespace: requireNonEmptyString(obj, "namespace"),
    kind: optionalString(obj, "kind", "fact"),
    content: requireNonEmptyString(obj, "content"),
    evidence_refs: refs,
    confidence: optionalNumberInRange(obj, "confidence", 1.0, 0.0, 1.0),
    metadata: optionalRecord(obj, "metadata"),
    tombstone: optionalBool(obj, "tombstone", false),
    origin: optionalString(obj, "origin", "local"),
    source_machine_id: optionalString(obj, "source_machine_id", "local"),
    created_at: requireDateTime(obj, "created_at"),
    updated_at: requireDateTime(obj, "updated_at"),
  };
}

const USAGE_KEYS = new Set([
  "schema_version",
  "usage_id",
  "tenant_id",
  "namespace",
  "provider",
  "model",
  "operation",
  "input_tokens",
  "output_tokens",
  "cached_input_tokens",
  "cost_usd",
  "latency_ms",
  "cache_hit",
  "status",
  "trace_id",
  "created_at",
]);

/** Parse and strictly validate an LLM `UsageRecord`. */
export function parseUsageRecord(raw: unknown): UsageRecord {
  const obj = asObject(raw);
  rejectUnknownKeys(obj, USAGE_KEYS);
  const operation = requireNonEmptyString(obj, "operation");
  if (operation !== "chat" && operation !== "embedding" && operation !== "rerank" && operation !== "tool") {
    throw new ContractValidationError(`unsupported operation '${operation}'`);
  }
  const status = optionalString(obj, "status", "ok");
  if (status !== "ok" && status !== "error") {
    throw new ContractValidationError(`unsupported status '${status}'`);
  }
  return {
    schema_version: requireSchemaV1(obj),
    usage_id: requireNonEmptyString(obj, "usage_id"),
    tenant_id: optionalString(obj, "tenant_id", "default"),
    namespace: optionalString(obj, "namespace", "default"),
    provider: requireNonEmptyString(obj, "provider"),
    model: requireNonEmptyString(obj, "model"),
    operation,
    input_tokens: requireInt(obj, "input_tokens", 0),
    output_tokens: requireInt(obj, "output_tokens", 0),
    cached_input_tokens: optionalInt(obj, "cached_input_tokens", 0, 0),
    cost_usd: optionalNumberInRange(obj, "cost_usd", 0.0, 0.0),
    latency_ms: requireNonNegativeNumber(obj, "latency_ms"),
    cache_hit: optionalBool(obj, "cache_hit", false),
    status,
    trace_id: optionalNullableString(obj, "trace_id"),
    created_at: requireDateTime(obj, "created_at"),
  };
}

const WATERMARK_KEYS = new Set([
  "schema_version",
  "stream_id",
  "tenant_id",
  "namespace",
  "source_machine_id",
  "cursor",
  "content_hash",
  "rows_synced",
  "metadata",
  "updated_at",
]);

/** Parse and strictly validate a `SyncWatermark`. */
export function parseSyncWatermark(raw: unknown): SyncWatermark {
  const obj = asObject(raw);
  rejectUnknownKeys(obj, WATERMARK_KEYS);
  return {
    schema_version: requireSchemaV1(obj),
    stream_id: requireNonEmptyString(obj, "stream_id"),
    tenant_id: optionalString(obj, "tenant_id", "default"),
    namespace: optionalString(obj, "namespace", "default"),
    source_machine_id: optionalString(obj, "source_machine_id", "local"),
    cursor: requireString(obj, "cursor"),
    content_hash: optionalNullableString(obj, "content_hash"),
    rows_synced: optionalInt(obj, "rows_synced", 0, 0),
    metadata: optionalRecord(obj, "metadata"),
    updated_at: requireDateTime(obj, "updated_at"),
  };
}
