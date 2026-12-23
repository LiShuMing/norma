/**
 * Regression tests for TypeScript CircuitBreaker (Bugs 1, 27) and atomicWriteFile (Bugs 10, 25).
 */

import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, readdirSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";

import { atomicWriteFile, CircuitBreaker, CircuitOpenError } from "../src/index.ts";

interface Deferred {
  readonly promise: Promise<void>;
  readonly resolve: () => void;
}

function deferred(): Deferred {
  let resolveFn: () => void = () => {};
  const promise = new Promise<void>((res) => {
    resolveFn = res;
  });
  return { promise, resolve: resolveFn };
}

test("CircuitBreaker stale-epoch completions do not corrupt newer state (Bug 1)", async () => {
  let nowMs = 0;
  const cb = new CircuitBreaker({
    name: "reset-fence",
    failureThreshold: 1,
    recoveryTimeoutMs: 30_000,
    halfOpenMaxCalls: 1,
    clockMs: () => nowMs,
  });

  // Sequence A: stale failure admitted before reset() must not re-open post-reset epoch.
  const entered = deferred();
  const proceed = deferred();
  const staleFail = cb.callAsync(async () => {
    entered.resolve();
    await proceed.promise;
    throw new Error("stale-boom");
  });
  await entered.promise;
  cb.reset();
  proceed.resolve();
  await assert.rejects(staleFail, /stale-boom/);
  assert.equal(cb.state, "closed");
  assert.equal(cb.consecutiveFailures, 0);
  assert.equal(cb.call(() => "fresh-ok"), "fresh-ok");

  // Sequence B: stale closed-epoch success must not close an open breaker.
  const cb2 = new CircuitBreaker({
    name: "open-fence",
    failureThreshold: 2,
    recoveryTimeoutMs: 30_000,
    halfOpenMaxCalls: 1,
    clockMs: () => nowMs,
  });
  const slowIn = deferred();
  const slowGo = deferred();
  const slowOk = cb2.callAsync(async () => {
    slowIn.resolve();
    await slowGo.promise;
    return "late-ok";
  });
  await slowIn.promise;
  for (let i = 0; i < 2; i += 1) {
    assert.throws(() =>
      cb2.call(() => {
        throw new Error("trip");
      }),
    );
  }
  assert.equal(cb2.state, "open");
  slowGo.resolve();
  assert.equal(await slowOk, "late-ok");
  assert.equal(cb2.state, "open");
  assert.throws(() => cb2.call(() => "blocked"), CircuitOpenError);

  // Sequence C: stale half_open epoch-1 probe must not close epoch-2 half_open.
  const cb3 = new CircuitBreaker({
    name: "halfopen-fence",
    failureThreshold: 1,
    recoveryTimeoutMs: 5_000,
    halfOpenMaxCalls: 2,
    clockMs: () => nowMs,
  });
  assert.throws(() =>
    cb3.call(() => {
      throw new Error("trip");
    }),
  );
  nowMs += 5_000;
  assert.equal(cb3.state, "half_open");

  const p1In = deferred();
  const p1Go = deferred();
  const p1 = cb3.callAsync(async () => {
    p1In.resolve();
    await p1Go.promise;
    return "epoch1-ok";
  });
  await p1In.promise;
  assert.throws(() =>
    cb3.call(() => {
      throw new Error("probe-fail");
    }),
  );
  assert.equal(cb3.state, "open");
  nowMs += 5_000;
  assert.equal(cb3.state, "half_open");

  p1Go.resolve();
  assert.equal(await p1, "epoch1-ok");
  assert.equal(cb3.state, "half_open");
});

test("CircuitBreaker default clock is monotonic and immune to Date.now jumps (Bug 27)", async () => {
  const realDateNow = Date.now;
  let offsetMs = 0;
  Date.now = () => realDateNow() + offsetMs;
  try {
    // Forward Date.now jump must NOT prematurely open half_open.
    const cbForward = new CircuitBreaker({
      name: "ts-forward-jump",
      failureThreshold: 1,
      recoveryTimeoutMs: 10_000,
      halfOpenMaxCalls: 1,
    });
    assert.throws(() =>
      cbForward.call(() => {
        throw new Error("trip");
      }),
    );
    assert.equal(cbForward.state, "open");
    offsetMs = 60_000;
    assert.equal(cbForward.state, "open");
    assert.throws(() => cbForward.call(() => "blocked"), CircuitOpenError);

    // Backward Date.now jump must NOT stall monotonic recovery.
    offsetMs = 0;
    const cbBack = new CircuitBreaker({
      name: "ts-back-jump",
      failureThreshold: 1,
      recoveryTimeoutMs: 25,
      halfOpenMaxCalls: 1,
    });
    assert.throws(() =>
      cbBack.call(() => {
        throw new Error("trip");
      }),
    );
    offsetMs = -60_000;
    await new Promise<void>((resolve) => {
      const setTimer = (
        globalThis as unknown as {
          readonly setTimeout: (fn: () => void, ms: number) => unknown;
        }
      ).setTimeout;
      setTimer(resolve, 45);
    });
    assert.equal(cbBack.state, "half_open");
    assert.equal(cbBack.call(() => "recovered"), "recovered");
    assert.equal(cbBack.state, "closed");
  } finally {
    Date.now = realDateNow;
  }
});

test("atomicWriteFile handles worker_threads concurrency without EEXIST and avoids double-close (Bugs 10 & 25)", async () => {
  const dir = mkdtempSync(join(tmpdir(), "norma-ts-jobs-reg-"));
  const workerThreadsSpec: string = "node:worker_threads";
  const wt = (await import(workerThreadsSpec)) as {
    readonly Worker: new (
      filename: string,
      options: { readonly eval: boolean; readonly workerData: unknown },
    ) => {
      on(event: "message", cb: (msg: unknown) => void): void;
      on(event: "error", cb: (err: unknown) => void): void;
      on(event: "exit", cb: (code: number) => void): void;
    };
  };

  try {
    // 1. Concurrent atomicWriteFile across 6 worker_threads sharing process.pid.
    const jobsUrl = new URL("../src/jobs.ts", import.meta.url).href;
    const writerCode = `
      const { workerData, parentPort } = await import("node:worker_threads");
      const { atomicWriteFile } = await import(workerData.jobsUrl);
      for (let i = 0; i < workerData.count; i += 1) {
        const target = workerData.dir + "/w-" + workerData.id + "-" + i + ".txt";
        atomicWriteFile(target, "worker-" + workerData.id + "-" + i, false);
      }
      parentPort.postMessage({ ok: true });
    `;
    const runWorker = (code: string, workerData: unknown): Promise<unknown> =>
      new Promise((resolve, reject) => {
        const w = new wt.Worker(code, { eval: true, workerData });
        let result: unknown = null;
        w.on("message", (msg) => {
          result = msg;
        });
        w.on("error", reject);
        w.on("exit", (code) => {
          if (code !== 0) {
            reject(new Error(`worker exited with code ${code}`));
          } else {
            resolve(result);
          }
        });
      });

    await Promise.all(
      Array.from({ length: 6 }, (_, id) =>
        runWorker(writerCode, { jobsUrl, dir, id, count: 10 }),
      ),
    );
    for (let id = 0; id < 6; id += 1) {
      for (let i = 0; i < 10; i += 1) {
        const got = readFileSync(join(dir, `w-${id}-${i}.txt`), "utf8");
        assert.equal(got, `worker-${id}-${i}`);
      }
    }

    // 2. Double-close regression: renameSync failing with EISDIR while another thread opens/reads/closes FDs.
    const existingDir = join(dir, "existing-dir-target");
    mkdirSync(existingDir);
    const victimFile = join(dir, "victim.txt");
    atomicWriteFile(victimFile, "victim-content", false);

    const victimCode = `
      const { workerData, parentPort } = await import("node:worker_threads");
      const { openSync, fstatSync, readSync, closeSync } = await import("node:fs");
      let ebadf = 0;
      const buf = new Uint8Array(16);
      for (let i = 0; i < 3000; i += 1) {
        let fd = -1;
        try {
          fd = openSync(workerData.victimFile, "r");
          fstatSync(fd);
          readSync(fd, buf, 0, buf.length, 0);
          closeSync(fd);
          fd = -1;
        } catch (err) {
          if (err && err.code === "EBADF") {
            ebadf += 1;
          }
          if (fd >= 0) {
            try { closeSync(fd); } catch {}
          }
        }
      }
      parentPort.postMessage({ ebadf });
    `;
    const victimPromise = runWorker(victimCode, { victimFile }) as Promise<{
      readonly ebadf: number;
    }>;

    for (let i = 0; i < 200; i += 1) {
      assert.throws(() => atomicWriteFile(existingDir, "hello", false));
    }
    const victimResult = await victimPromise;
    assert.equal(victimResult.ebadf, 0, "must not double-close another thread's live FD");

    // Ensure no temp files were leaked in dir.
    const leftoverTmp = readdirSync(dir).filter((name) => name.startsWith(".norma-tmp-"));
    assert.deepEqual(leftoverTmp, []);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test("atomicWriteFile handles multi-byte UTF-8 and empty payloads cleanly", () => {
  const dir = mkdtempSync(join(tmpdir(), "norma-ts-utf8-"));
  try {
    const emptyTarget = join(dir, "empty.txt");
    atomicWriteFile(emptyTarget, "", true);
    assert.equal(readFileSync(emptyTarget, "utf8"), "");

    const utf8Target = join(dir, "utf8.txt");
    const sample = "hello 世界 🌍 ".repeat(512);
    atomicWriteFile(utf8Target, sample, true);
    assert.equal(readFileSync(utf8Target, "utf8"), sample);

    const binTarget = join(dir, "bin.dat");
    const bytes = new Uint8Array(8192);
    for (let i = 0; i < bytes.length; i += 1) {
      bytes[i] = i & 0xff;
    }
    atomicWriteFile(binTarget, bytes, true);
    assert.deepEqual(Array.from(readFileSync(binTarget)), Array.from(bytes));
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test("atomicWriteFile fails closed on short write under RLIMIT_FSIZE without publishing truncated file (Bug 25)", async () => {
  const dir = mkdtempSync(join(tmpdir(), "norma-ts-fsize-"));
  const childProcSpec: string = "node:child_process";
  const cp = (await import(childProcSpec)) as {
    readonly spawnSync: (
      command: string,
      args: readonly string[],
      options: { readonly encoding: "utf8"; readonly env?: Record<string, string> },
    ) => { readonly status: number | null; readonly stdout: string; readonly stderr: string };
  };
  try {
    const target = join(dir, "truncated.txt");
    const jobsUrl = new URL("../src/jobs.ts", import.meta.url).href;
    const script = `
      const { atomicWriteFile } = await import(${JSON.stringify(jobsUrl)});
      try {
        atomicWriteFile(${JSON.stringify(target)}, "A".repeat(4096), false);
        console.log("UNEXPECTED_SUCCESS");
        process.exit(2);
      } catch (err) {
        console.log("FAILED_CLOSED:" + (err && err.code ? err.code : String(err)));
        process.exit(0);
      }
    `;
    const res = cp.spawnSync(
      "bash",
      [
        "-c",
        'trap "" XFSZ; ulimit -f 2; node --input-type=module -e "$1"',
        "norma-fsize-test",
        script,
      ],
      { encoding: "utf8" },
    );
    assert.equal(res.status, 0, `expected fail-closed exit 0, got ${res.status}: ${res.stderr}`);
    assert.ok(
      res.stdout.includes("FAILED_CLOSED:EFBIG"),
      `expected EFBIG fail-closed, got stdout=${res.stdout} stderr=${res.stderr}`,
    );
    assert.deepEqual(readdirSync(dir), [], "truncated target and temp file must not remain");
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});
