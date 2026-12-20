// Minimal ambient declarations so `tsc --noEmit` works 100% offline
// without installing `node_modules/@types/node`.

declare class URLSearchParams {
  constructor(init?: string | Iterable<[string, string]>);
  append(name: string, value: string): void;
  entries(): IterableIterator<[string, string]>;
  toString(): string;
}

declare class URL {
  constructor(input: string, base?: string);
  href: string;
  protocol: string;
  username: string;
  password: string;
  hostname: string;
  port: string;
  pathname: string;
  search: string;
  hash: string;
  readonly searchParams: URLSearchParams;
  toString(): string;
}

declare interface ImportMeta {
  readonly url: string;
}

declare const process: {
  readonly pid: number;
};

declare module "node:assert/strict" {
  type AssertPredicate =
    | RegExp
    | (new (...args: never[]) => unknown)
    | ((err: unknown) => boolean);
  const assert: {
    equal<T>(actual: unknown, expected: T, message?: string): asserts actual is T;
    deepEqual(actual: unknown, expected: unknown, message?: string): void;
    ok(value: unknown, message?: string): asserts value;
    throws(fn: () => unknown, error?: AssertPredicate, message?: string): void;
    rejects(
      fn: (() => Promise<unknown>) | Promise<unknown>,
      error?: AssertPredicate,
      message?: string,
    ): Promise<void>;
  };
  export default assert;
}

declare module "node:test" {
  export default function test(name: string, fn: () => void | Promise<void>): void;
}

declare module "node:crypto" {
  export interface Hash {
    update(data: string | Uint8Array): Hash;
    digest(encoding: "hex"): string;
  }
  export function createHash(algorithm: "sha256"): Hash;
}

declare module "node:fs" {
  export interface Stats {
    isFile(): boolean;
    isDirectory(): boolean;
  }
  export function openSync(path: string, flags: string, mode?: number): number;
  export function writeSync(fd: number, data: string | Uint8Array): number;
  export function fsyncSync(fd: number): void;
  export function closeSync(fd: number): void;
  export function mkdirSync(path: string, options?: { recursive?: boolean }): string | undefined;
  export function mkdtempSync(prefix: string): string;
  export function readFileSync(path: string, encoding: "utf8"): string;
  export function readFileSync(path: string): Uint8Array;
  export function writeFileSync(path: string, data: string | Uint8Array): void;
  export function readdirSync(path: string): string[];
  export function renameSync(oldPath: string, newPath: string): void;
  export function linkSync(existingPath: string, newPath: string): void;
  export function statSync(path: string): Stats;
  export function existsSync(path: string): boolean;
  export function unlinkSync(path: string): void;
  export function rmSync(path: string, options?: { recursive?: boolean; force?: boolean }): void;
}

declare module "node:net" {
  export function isIP(input: string): 0 | 4 | 6;
}

declare module "node:os" {
  export function tmpdir(): string;
}

declare module "node:path" {
  export function dirname(p: string): string;
  export function join(...paths: string[]): string;
  export function resolve(...paths: string[]): string;
}

declare module "node:url" {
  export function fileURLToPath(url: string | URL): string;
}
