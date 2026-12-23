/**
 * Deterministic resilience primitives: three-state `CircuitBreaker` and atomic file writes.
 */

import {
  closeSync,
  fsyncSync,
  mkdirSync,
  openSync,
  renameSync,
  unlinkSync,
  writeSync,
} from "node:fs";
import { dirname, join } from "node:path";

import { CircuitOpenError, NormaError } from "./errors.ts";

export type BreakerState = "closed" | "open" | "half_open";

export interface BreakerSnapshot {
  readonly name: string;
  readonly state: BreakerState;
  readonly failureCount: number;
  readonly failureThreshold: number;
  readonly recoveryTimeoutMs: number;
}

export interface CircuitBreakerOptions {
  readonly name?: string;
  readonly failureThreshold?: number;
  readonly recoveryTimeoutMs?: number;
  readonly halfOpenMaxCalls?: number;
  readonly clockMs?: () => number;
}

function defaultClockMs(): number {
  const perf = (
    globalThis as unknown as {
      readonly performance?: { now(): number };
    }
  ).performance;
  if (perf !== undefined && typeof perf.now === "function") {
    return perf.now();
  }
  return Date.now();
}

function encodeUtf8(data: string | Uint8Array): Uint8Array {
  if (typeof data !== "string") {
    return data;
  }
  const encoderCtor = (
    globalThis as unknown as {
      readonly TextEncoder?: new () => { encode(input: string): Uint8Array };
    }
  ).TextEncoder;
  if (encoderCtor !== undefined) {
    return new encoderCtor().encode(data);
  }
  throw new NormaError("TextEncoder is unavailable in this runtime");
}

function randomHex(byteLength: number): string {
  const buf = new Uint8Array(byteLength);
  const webCrypto = (
    globalThis as unknown as {
      readonly crypto?: { getRandomValues(array: Uint8Array): Uint8Array };
    }
  ).crypto;
  if (webCrypto !== undefined && typeof webCrypto.getRandomValues === "function") {
    webCrypto.getRandomValues(buf);
  } else {
    for (let i = 0; i < buf.length; i += 1) {
      buf[i] = Math.floor(Math.random() * 256);
    }
  }
  let out = "";
  for (const byte of buf) {
    out += byte.toString(16).padStart(2, "0");
  }
  return out;
}

function isErrnoCode(err: unknown, code: string): boolean {
  return (
    typeof err === "object" &&
    err !== null &&
    "code" in err &&
    (err as { readonly code?: unknown }).code === code
  );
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

/** Deterministic three-state circuit breaker (`closed` -> `open` -> `half_open` -> `closed`). */
export class CircuitBreaker {
  readonly name: string;
  readonly failureThreshold: number;
  readonly recoveryTimeoutMs: number;
  readonly #halfOpenMaxCalls: number;
  readonly #clockMs: () => number;
  #state: BreakerState = "closed";
  #consecutiveFailures = 0;
  #openedAtMs: number | null = null;
  #halfOpenInFlight = 0;
  #epoch = 0;

  constructor(options: CircuitBreakerOptions = {}) {
    const failureThreshold = options.failureThreshold ?? 3;
    const recoveryTimeoutMs = options.recoveryTimeoutMs ?? 30_000;
    const halfOpenMaxCalls = options.halfOpenMaxCalls ?? 1;
    if (!Number.isInteger(failureThreshold) || failureThreshold < 1) {
      throw new NormaError("failureThreshold must be >= 1");
    }
    if (!Number.isFinite(recoveryTimeoutMs) || recoveryTimeoutMs < 0) {
      throw new NormaError("recoveryTimeoutMs must be >= 0");
    }
    if (!Number.isInteger(halfOpenMaxCalls) || halfOpenMaxCalls < 1) {
      throw new NormaError("halfOpenMaxCalls must be >= 1");
    }
    this.name = options.name && options.name.length > 0 ? options.name : "default";
    this.failureThreshold = failureThreshold;
    this.recoveryTimeoutMs = recoveryTimeoutMs;
    this.#halfOpenMaxCalls = halfOpenMaxCalls;
    this.#clockMs = options.clockMs ?? defaultClockMs;
  }

  #maybeTransitionToHalfOpen(): void {
    if (
      this.#state === "open" &&
      this.#openedAtMs !== null &&
      this.#clockMs() - this.#openedAtMs >= this.recoveryTimeoutMs
    ) {
      this.#state = "half_open";
      this.#halfOpenInFlight = 0;
      this.#epoch += 1;
    }
  }

  get state(): BreakerState {
    this.#maybeTransitionToHalfOpen();
    return this.#state;
  }

  get consecutiveFailures(): number {
    return this.#consecutiveFailures;
  }

  snapshot(): BreakerSnapshot {
    this.#maybeTransitionToHalfOpen();
    return {
      name: this.name,
      state: this.#state,
      failureCount: this.#consecutiveFailures,
      failureThreshold: this.failureThreshold,
      recoveryTimeoutMs: this.recoveryTimeoutMs,
    };
  }

  #beforeCall(): number {
    this.#maybeTransitionToHalfOpen();
    if (this.#state === "open") {
      throw new CircuitOpenError(`circuit breaker '${this.name}' is open`);
    }
    if (this.#state === "half_open") {
      if (this.#halfOpenInFlight >= this.#halfOpenMaxCalls) {
        throw new CircuitOpenError(
          `circuit breaker '${this.name}' half-open probe capacity exhausted`,
        );
      }
      this.#halfOpenInFlight += 1;
    }
    return this.#epoch;
  }

  #recordSuccess(admittedEpoch: number): void {
    if (admittedEpoch !== this.#epoch) {
      return;
    }
    const wasHalfOpen = this.#state === "half_open";
    this.#state = "closed";
    this.#consecutiveFailures = 0;
    this.#openedAtMs = null;
    this.#halfOpenInFlight = 0;
    if (wasHalfOpen) {
      this.#epoch += 1;
    }
  }

  #recordFailure(admittedEpoch: number): void {
    if (admittedEpoch !== this.#epoch) {
      return;
    }
    this.#consecutiveFailures += 1;
    if (this.#state === "half_open" || this.#consecutiveFailures >= this.failureThreshold) {
      this.#state = "open";
      this.#openedAtMs = this.#clockMs();
      this.#halfOpenInFlight = 0;
      this.#epoch += 1;
    }
  }

  call<T>(fn: () => T): T {
    const admittedEpoch = this.#beforeCall();
    try {
      const value = fn();
      this.#recordSuccess(admittedEpoch);
      return value;
    } catch (err) {
      this.#recordFailure(admittedEpoch);
      throw err;
    }
  }

  async callAsync<T>(fn: () => Promise<T>): Promise<T> {
    const admittedEpoch = this.#beforeCall();
    try {
      const value = await fn();
      this.#recordSuccess(admittedEpoch);
      return value;
    } catch (err) {
      this.#recordFailure(admittedEpoch);
      throw err;
    }
  }

  reset(): void {
    this.#state = "closed";
    this.#consecutiveFailures = 0;
    this.#openedAtMs = null;
    this.#halfOpenInFlight = 0;
    this.#epoch += 1;
  }
}

let tempCounter = 0;
const MAX_TEMP_ATTEMPTS = 64;

/** Write UTF-8 text or bytes to a sibling temp file, fsync, and atomically rename into `path`. */
export function atomicWriteFile(path: string, data: string | Uint8Array, fsync = true): void {
  const parent = dirname(path);
  mkdirSync(parent, { recursive: true });

  let tmpPath = "";
  let fd: number | null = null;
  for (let attempt = 0; attempt < MAX_TEMP_ATTEMPTS; attempt += 1) {
    tempCounter += 1;
    const candidate = join(parent, `.norma-tmp-${process.pid}-${tempCounter}-${randomHex(8)}`);
    try {
      fd = openSync(candidate, "wx", 0o644);
      tmpPath = candidate;
      break;
    } catch (err) {
      if (isErrnoCode(err, "EEXIST") && attempt + 1 < MAX_TEMP_ATTEMPTS) {
        continue;
      }
      throw err;
    }
  }
  if (fd === null) {
    throw new NormaError(`failed to allocate unique temp file in '${parent}'`);
  }

  const bytes = encodeUtf8(data);
  try {
    writeAllSync(fd, bytes);
    if (fsync) {
      fsyncSync(fd);
    }
    const toClose = fd;
    fd = null;
    closeSync(toClose);
    renameSync(tmpPath, path);
  } catch (err) {
    if (fd !== null) {
      const toClose = fd;
      fd = null;
      try {
        closeSync(toClose);
      } catch {
        // Best-effort cleanup on error path.
      }
    }
    try {
      unlinkSync(tmpPath);
    } catch {
      // Ignore missing temp file during error cleanup.
    }
    throw err;
  }
}
