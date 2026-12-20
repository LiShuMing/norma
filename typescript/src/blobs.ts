/**
 * Content-addressed immutable blob storage, SHA-256 helpers, and
 * integrity-verified offline transfer envelopes (`contracts/envelope-v1.schema.json`).
 */

import { createHash } from "node:crypto";
import {
  closeSync,
  existsSync,
  fsyncSync,
  linkSync,
  mkdirSync,
  openSync,
  readdirSync,
  readFileSync,
  statSync,
  unlinkSync,
  writeSync,
} from "node:fs";
import { dirname, join, resolve } from "node:path";

import { BlobCorruptionError, EnvelopeError, NormaError } from "./errors.ts";
import { atomicWriteFile } from "./jobs.ts";

export const ENVELOPE_SCHEMA_VERSION = 1;

const SHA256_RE = /^[0-9a-f]{64}$/;
let blobTmpSeq = 0;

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

/** Deterministic compact sorted-key JSON serialization matching Python/Go/Rust. */
export function canonicalJson(value: unknown): string {
  if (value === null || typeof value !== "object") {
    return JSON.stringify(value);
  }
  if (Array.isArray(value)) {
    return `[${value.map((item) => canonicalJson(item)).join(",")}]`;
  }
  const obj = value as Record<string, unknown>;
  const keys = Object.keys(obj).sort();
  const entries: string[] = [];
  for (const key of keys) {
    const val = obj[key];
    if (val === undefined) {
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
    return existsSync(target) && statSync(target).isFile();
  }

  put(data: Uint8Array, mediaType = "application/octet-stream"): BlobMeta {
    const digest = sha256Bytes(data);
    const dest = this.pathFor(digest);
    const now = new Date().toISOString();
    if (existsSync(dest) && statSync(dest).isFile()) {
      return {
        sha256: digest,
        sizeBytes: data.length,
        mediaType,
        path: dest,
        created: false,
        createdAt: now,
      };
    }

    const parent = dirname(dest);
    mkdirSync(parent, { recursive: true });
    blobTmpSeq += 1;
    const staging = join(parent, `.blob-${process.pid}-${blobTmpSeq}`);
    const fd = openSync(staging, "wx", 0o644);
    let created = false;
    try {
      writeSync(fd, data);
      if (this.#fsync) {
        fsyncSync(fd);
      }
      closeSync(fd);
      try {
        linkSync(staging, dest);
        created = true;
      } catch (err) {
        const code = (err as { code?: string }).code;
        if (code !== "EEXIST") {
          throw err;
        }
        created = false;
      }
    } finally {
      try {
        unlinkSync(staging);
      } catch {
        // Staging file may already be cleaned up.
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
    if (!existsSync(this.#objectsDir)) {
      return digests;
    }
    for (const shard of readdirSync(this.#objectsDir).sort()) {
      if (shard.length !== 2) {
        continue;
      }
      const shardPath = join(this.#objectsDir, shard);
      if (!statSync(shardPath).isDirectory()) {
        continue;
      }
      for (const entry of readdirSync(shardPath).sort()) {
        if (SHA256_RE.test(entry) && statSync(join(shardPath, entry)).isFile()) {
          digests.push(entry);
        }
      }
    }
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
  if (typeof createdAt !== "string" || createdAt.trim().length === 0) {
    throw new EnvelopeError("envelope created_at must be non-empty");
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
