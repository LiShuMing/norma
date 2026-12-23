/**
 * Content-addressed immutable blob storage, SHA-256 helpers, and
 * integrity-verified offline transfer envelopes (`contracts/envelope-v1.schema.json`).
 */

import { createHash } from "node:crypto";
import * as fsModule from "node:fs";
import {
  closeSync,
  fsyncSync,
  linkSync,
  mkdirSync,
  openSync,
  readdirSync,
  readFileSync,
  renameSync,
  statSync,
  unlinkSync,
  writeSync,
} from "node:fs";
import { dirname, join, resolve } from "node:path";

import { BlobCorruptionError, EnvelopeError, NormaError } from "./errors.ts";
import { atomicWriteFile } from "./jobs.ts";

export const ENVELOPE_SCHEMA_VERSION = 1;

const SHA256_RE = /^[0-9a-f]{64}$/;
const RFC3339_RE =
  /^(\d{4})-(\d{2})-(\d{2})[Tt](\d{2}):(\d{2}):(\d{2})(?:\.\d+)?(?:[Zz]|([+-])(\d{2}):(\d{2}))$/;
const MAX_STAGING_ATTEMPTS = 64;
let blobTmpSeq = 0;

interface LstatInfo {
  isFile(): boolean;
  isDirectory(): boolean;
  isSymbolicLink?: () => boolean;
}

const lstatFn = (fsModule as unknown as { lstatSync?: (path: string) => LstatInfo }).lstatSync;

function safeLstatSync(path: string): LstatInfo | null {
  try {
    return lstatFn ? lstatFn(path) : statSync(path);
  } catch (err) {
    const code = (err as { code?: string }).code;
    if (code === "ENOENT" || code === "ENOTDIR") {
      return null;
    }
    throw err;
  }
}

function isRegularFileInfo(info: LstatInfo | null): boolean {
  if (info === null) {
    return false;
  }
  if (info.isSymbolicLink && info.isSymbolicLink()) {
    return false;
  }
  return info.isFile();
}

function isRealDirInfo(info: LstatInfo | null): boolean {
  if (info === null) {
    return false;
  }
  if (info.isSymbolicLink && info.isSymbolicLink()) {
    return false;
  }
  return info.isDirectory();
}

function fsyncDirBestEffort(dirPath: string): void {
  let dirFd: number | null = null;
  try {
    dirFd = openSync(dirPath, "r");
    fsyncSync(dirFd);
  } catch {
    // Directory fsync is best-effort and unsupported on some platforms/filesystems.
  } finally {
    if (dirFd !== null) {
      try {
        closeSync(dirFd);
      } catch {
        // Ignore close errors on best-effort directory fsync.
      }
    }
  }
}

function randomEntropyHex(): string {
  const webCrypto = (
    globalThis as unknown as {
      crypto?: { getRandomValues?: (arr: Uint8Array) => Uint8Array };
    }
  ).crypto;
  if (webCrypto?.getRandomValues) {
    const buf = new Uint8Array(8);
    webCrypto.getRandomValues(buf);
    let hex = "";
    for (const byte of buf) {
      hex += byte.toString(16).padStart(2, "0");
    }
    return hex;
  }
  return createHash("sha256")
    .update(`${process.pid}:${blobTmpSeq}:${Date.now()}:${Math.random()}`)
    .digest("hex")
    .slice(0, 16);
}

function writeAllSync(fd: number, bytes: Uint8Array): void {
  let offset = 0;
  while (offset < bytes.byteLength) {
    const chunk = offset === 0 ? bytes : bytes.subarray(offset);
    const written = writeSync(fd, chunk);
    if (written <= 0) {
      throw new NormaError(`short write: wrote ${offset} of ${bytes.byteLength} bytes`);
    }
    offset += written;
  }
}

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

/** Return the lowercase hexadecimal SHA-256 digest of `data`. */
export function sha256Bytes(data: Uint8Array): string {
  return createHash("sha256").update(data).digest("hex");
}

/** Return the lowercase hexadecimal SHA-256 digest of UTF-8 `text`. */
export function sha256Text(text: string): string {
  return createHash("sha256").update(text).digest("hex");
}

/** Hash a file on disk and return its lowercase hexadecimal SHA-256 digest. */
export function sha256File(path: string): string {
  return sha256Bytes(readFileSync(path));
}

function validateSha256(digest: string): string {
  const cleaned = digest.trim().toLowerCase();
  if (!SHA256_RE.test(cleaned)) {
    throw new NormaError(`invalid sha256 digest: '${digest}'`);
  }
  return cleaned;
}

function unwrapToJson(value: unknown): unknown {
  if (
    value !== null &&
    typeof value === "object" &&
    "toJSON" in value &&
    typeof (value as { toJSON?: unknown }).toJSON === "function"
  ) {
    return (value as { toJSON(): unknown }).toJSON();
  }
  return value;
}

/** Deterministic compact sorted-key JSON serialization matching Python/Go/Rust. */
export function canonicalJson(value: unknown): string {
  const resolved = unwrapToJson(value);
  if (typeof resolved === "number") {
    if (!Number.isFinite(resolved)) {
      throw new EnvelopeError("canonicalJson does not allow NaN or Infinity");
    }
    return JSON.stringify(resolved);
  }
  if (
    resolved === undefined ||
    typeof resolved === "function" ||
    typeof resolved === "symbol" ||
    typeof resolved === "bigint"
  ) {
    throw new EnvelopeError("canonicalJson value is not JSON-serializable");
  }
  if (resolved === null || typeof resolved !== "object") {
    return JSON.stringify(resolved);
  }
  if (Array.isArray(resolved)) {
    const items = resolved.map((item) => {
      const itemVal = unwrapToJson(item);
      if (
        itemVal === undefined ||
        typeof itemVal === "function" ||
        typeof itemVal === "symbol"
      ) {
        return "null";
      }
      return canonicalJson(itemVal);
    });
    return `[${items.join(",")}]`;
  }
  const obj = resolved as Record<string, unknown>;
  const keys = Object.keys(obj).sort();
  const entries: string[] = [];
  for (const key of keys) {
    const val = unwrapToJson(obj[key]);
    if (val === undefined || typeof val === "function" || typeof val === "symbol") {
      continue;
    }
    entries.push(`${JSON.stringify(key)}:${canonicalJson(val)}`);
  }
  return `{${entries.join(",")}}`;
}

export interface BlobMeta {
  readonly sha256: string;
  readonly sizeBytes: number;
  readonly mediaType: string;
  readonly path: string;
  readonly created: boolean;
  readonly createdAt: string;
}

/** Local filesystem content-addressed blob store (`objects/<sha[:2]>/<sha>`). */
export class ContentAddressedBlobStore {
  readonly root: string;
  readonly #objectsDir: string;
  readonly #fsync: boolean;

  constructor(root: string, fsync = true) {
    this.root = resolve(root);
    this.#objectsDir = join(this.root, "objects");
    this.#fsync = fsync;
    mkdirSync(this.#objectsDir, { recursive: true });
  }

  pathFor(digest: string): string {
    const sha = validateSha256(digest);
    return join(this.#objectsDir, sha.slice(0, 2), sha);
  }

  exists(digest: string): boolean {
    const target = this.pathFor(digest);
    return isRegularFileInfo(safeLstatSync(target));
  }

  put(data: Uint8Array, mediaType = "application/octet-stream"): BlobMeta {
    const digest = sha256Bytes(data);
    const dest = this.pathFor(digest);
    const now = new Date().toISOString();
    const existing = safeLstatSync(dest);
    if (existing !== null) {
      if (!isRegularFileInfo(existing)) {
        throw new BlobCorruptionError(
          `blob destination '${digest}' is obstructed by a non-regular entry`,
        );
      }
      try {
        if (sha256File(dest) === digest) {
          return {
            sha256: digest,
            sizeBytes: data.length,
            mediaType,
            path: dest,
            created: false,
            createdAt: now,
          };
        }
      } catch (err) {
        if ((err as { code?: string }).code !== "ENOENT") {
          throw err;
        }
      }
    }

    const parent = dirname(dest);
    mkdirSync(parent, { recursive: true });
    let staging = "";
    let fd: number | null = null;
    for (let attempt = 0; attempt < MAX_STAGING_ATTEMPTS; attempt += 1) {
      blobTmpSeq += 1;
      const candidate = join(parent, `.blob-${process.pid}-${blobTmpSeq}-${randomEntropyHex()}`);
      try {
        fd = openSync(candidate, "wx", 0o644);
        staging = candidate;
        break;
      } catch (err) {
        if ((err as { code?: string }).code === "EEXIST") {
          continue;
        }
        throw err;
      }
    }
    if (fd === null) {
      throw new NormaError(
        `failed to create unique blob staging file after ${MAX_STAGING_ATTEMPTS} attempts`,
      );
    }

    let created = false;
    let stagingMoved = false;
    try {
      writeAllSync(fd, data);
      if (this.#fsync) {
        fsyncSync(fd);
      }
      const toClose = fd;
      fd = null;
      closeSync(toClose);
      try {
        linkSync(staging, dest);
        created = true;
        if (this.#fsync) {
          fsyncDirBestEffort(parent);
        }
      } catch (err) {
        const code = (err as { code?: string }).code;
        if (code !== "EEXIST") {
          throw err;
        }
        const destInfo = safeLstatSync(dest);
        if (!isRegularFileInfo(destInfo)) {
          throw new BlobCorruptionError(
            `blob destination '${digest}' is obstructed by a non-regular entry`,
          );
        }
        if (sha256File(dest) === digest) {
          created = false;
        } else {
          renameSync(staging, dest);
          stagingMoved = true;
          created = true;
          if (this.#fsync) {
            fsyncDirBestEffort(parent);
          }
        }
      }
    } finally {
      if (fd !== null) {
        try {
          closeSync(fd);
        } catch {
          // Best-effort cleanup on error path.
        }
        fd = null;
      }
      if (!stagingMoved) {
        try {
          unlinkSync(staging);
        } catch {
          // Staging file may already be cleaned up.
        }
      }
    }

    return {
      sha256: digest,
      sizeBytes: data.length,
      mediaType,
      path: dest,
      created,
      createdAt: now,
    };
  }

  get(digest: string, verify = true): Uint8Array {
    const sha = validateSha256(digest);
    const target = this.pathFor(sha);
    const info = safeLstatSync(target);
    if (info !== null && !isRegularFileInfo(info)) {
      throw new BlobCorruptionError(`blob '${sha}' is not a regular file`);
    }
    const data = readFileSync(target);
    if (verify) {
      const actual = sha256Bytes(data);
      if (actual !== sha) {
        throw new BlobCorruptionError(
          `blob '${sha}' failed integrity check (actual sha256=${actual})`,
        );
      }
    }
    return data;
  }

  listHashes(): string[] {
    const digests: string[] = [];
    if (!isRealDirInfo(safeLstatSync(this.#objectsDir))) {
      return digests;
    }
    for (const shard of readdirSync(this.#objectsDir).sort()) {
      if (shard.length !== 2) {
        continue;
      }
      const shardPath = join(this.#objectsDir, shard);
      if (!isRealDirInfo(safeLstatSync(shardPath))) {
        continue;
      }
      for (const entry of readdirSync(shardPath).sort()) {
        if (
          SHA256_RE.test(entry) &&
          entry.startsWith(shard) &&
          isRegularFileInfo(safeLstatSync(join(shardPath, entry)))
        ) {
          digests.push(entry);
        }
      }
    }
    digests.sort();
    return digests;
  }

  verifyAll(): string[] {
    const corrupted: string[] = [];
    for (const digest of this.listHashes()) {
      if (sha256File(this.pathFor(digest)) !== digest) {
        corrupted.push(digest);
      }
    }
    return corrupted;
  }
}

export interface Envelope {
  readonly schema_version: 1;
  readonly kind: string;
  readonly producer: string;
  readonly created_at: string;
  readonly provenance: Readonly<Record<string, unknown>>;
  readonly payload_sha256: string;
  readonly payload: unknown;
}

const ENVELOPE_KEYS = new Set([
  "schema_version",
  "kind",
  "producer",
  "created_at",
  "provenance",
  "payload_sha256",
  "payload",
]);

/** Construct a verified `Envelope` with computed canonical SHA-256 digest. */
export function createEnvelope(
  kind: string,
  payload: unknown,
  producer = "norma",
  provenance: Readonly<Record<string, unknown>> = {},
  createdAt = new Date().toISOString(),
): Envelope {
  if (kind.trim().length === 0) {
    throw new EnvelopeError("envelope kind must be non-empty");
  }
  if (!isValidRfc3339(createdAt)) {
    throw new EnvelopeError("envelope created_at must be a valid RFC 3339 date-time");
  }
  const digest = sha256Text(canonicalJson(payload));
  return {
    schema_version: 1,
    kind,
    producer: producer.trim().length > 0 ? producer : "norma",
    created_at: createdAt,
    provenance: { ...provenance },
    payload_sha256: digest,
    payload,
  };
}

/** Parse and fail-closed verify an `Envelope` against `envelope-v1.schema.json`. */
export function parseEnvelope(raw: unknown): Envelope {
  if (typeof raw !== "object" || raw === null || Array.isArray(raw)) {
    throw new EnvelopeError("envelope root must be a JSON object");
  }
  const obj = raw as Record<string, unknown>;
  for (const key of Object.keys(obj)) {
    if (!ENVELOPE_KEYS.has(key)) {
      throw new EnvelopeError(`unknown envelope field '${key}'`);
    }
  }
  if (obj["schema_version"] !== ENVELOPE_SCHEMA_VERSION) {
    throw new EnvelopeError(`unsupported envelope schema_version: ${String(obj["schema_version"])}`);
  }
  const kind = obj["kind"];
  if (typeof kind !== "string" || kind.trim().length === 0) {
    throw new EnvelopeError("envelope kind must be non-empty");
  }
  const producer = obj["producer"];
  if (typeof producer !== "string" || producer.trim().length === 0) {
    throw new EnvelopeError("envelope producer must be non-empty");
  }
  const createdAt = obj["created_at"];
  if (typeof createdAt !== "string" || !isValidRfc3339(createdAt)) {
    throw new EnvelopeError("envelope created_at must be a valid RFC 3339 date-time");
  }
  const provenanceRaw = obj["provenance"];
  if (typeof provenanceRaw !== "object" || provenanceRaw === null || Array.isArray(provenanceRaw)) {
    throw new EnvelopeError("envelope provenance must be an object");
  }
  const declared = obj["payload_sha256"];
  if (typeof declared !== "string" || !SHA256_RE.test(declared)) {
    throw new EnvelopeError("envelope payload_sha256 must be a lowercase 64-hex SHA-256 digest");
  }
  if (!("payload" in obj)) {
    throw new EnvelopeError("envelope missing required field 'payload'");
  }
  const payload = obj["payload"];
  const actual = sha256Text(canonicalJson(payload));
  if (declared !== actual) {
    throw new EnvelopeError(
      `envelope payload_sha256 mismatch: declared=${declared}, actual=${actual}`,
    );
  }
  return {
    schema_version: 1,
    kind,
    producer,
    created_at: createdAt,
    provenance: { ...(provenanceRaw as Record<string, unknown>) },
    payload_sha256: declared,
    payload,
  };
}

/** Atomically persist a verified `Envelope` to disk. */
export function dumpEnvelope(path: string, envelope: Envelope, fsync = true): void {
  const verified = parseEnvelope(envelope);
  atomicWriteFile(path, `${JSON.stringify(verified, null, 2)}\n`, fsync);
}

/** Load and fail-closed verify an `Envelope` from disk. */
export function loadEnvelope(path: string): Envelope {
  let raw: unknown;
  try {
    raw = JSON.parse(readFileSync(path, "utf8")) as unknown;
  } catch (err) {
    throw new EnvelopeError(`failed to read envelope '${path}': ${String(err)}`);
  }
  return parseEnvelope(raw);
}
