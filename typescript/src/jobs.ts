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
    this.#clockMs = options.clockMs ?? (() => Date.now());
  }

  #maybeTransitionToHalfOpen(): void {
    if (
      this.#state === "open" &&
      this.#openedAtMs !== null &&
      this.#clockMs() - this.#openedAtMs >= this.recoveryTimeoutMs
    ) {
      this.#state = "half_open";
      this.#halfOpenInFlight = 0;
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

  #beforeCall(): void {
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
  }

  #recordSuccess(): void {
    this.#state = "closed";
    this.#consecutiveFailures = 0;
    this.#openedAtMs = null;
    this.#halfOpenInFlight = 0;
  }

  #recordFailure(): void {
    this.#consecutiveFailures += 1;
    if (this.#state === "half_open" || this.#consecutiveFailures >= this.failureThreshold) {
      this.#state = "open";
      this.#openedAtMs = this.#clockMs();
      this.#halfOpenInFlight = 0;
    }
  }

  call<T>(fn: () => T): T {
    this.#beforeCall();
    try {
      const value = fn();
      this.#recordSuccess();
      return value;
    } catch (err) {
      this.#recordFailure();
      throw err;
    }
  }

  async callAsync<T>(fn: () => Promise<T>): Promise<T> {
    this.#beforeCall();
    try {
      const value = await fn();
      this.#recordSuccess();
      return value;
    } catch (err) {
      this.#recordFailure();
      throw err;
    }
  }

  reset(): void {
    this.#recordSuccess();
  }
}

let tempCounter = 0;

/** Write UTF-8 text or bytes to a sibling temp file, fsync, and atomically rename into `path`. */
export function atomicWriteFile(path: string, data: string | Uint8Array, fsync = true): void {
  const parent = dirname(path);
  mkdirSync(parent, { recursive: true });
  tempCounter += 1;
  const tmpPath = join(parent, `.norma-tmp-${process.pid}-${tempCounter}`);
  const fd = openSync(tmpPath, "wx", 0o644);
  try {
    writeSync(fd, data);
    if (fsync) {
      fsyncSync(fd);
    }
    closeSync(fd);
    renameSync(tmpPath, path);
  } catch (err) {
    try {
      closeSync(fd);
    } catch {
      // Ignore already-closed descriptor during error cleanup.
    }
    try {
      unlinkSync(tmpPath);
    } catch {
      // Ignore missing temp file during error cleanup.
    }
    throw err;
  }
}
