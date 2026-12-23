/**
 * Secret redaction utilities and SSRF URL validation guardrails.
 */

import { isIP } from "node:net";

import { GuardrailViolationError } from "./errors.ts";

const REDACTED = "[REDACTED]";
const PEM_BEGIN = "-----BEGIN ";
const PEM_END = "-----END ";
const PEM_KEY_SUFFIX = "PRIVATE KEY";
const PEM_TRAILER = "-----";
const PEM_PRIVATE_KEY_PATTERN =
  /-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z0-9 ]*PRIVATE KEY-----/g;

function isPemLabelCode(code: number): boolean {
  return (code >= 65 && code <= 90) || (code >= 48 && code <= 57) || code === 32;
}

function matchPemMarkerEnd(text: string, start: number, prefix: string): number | null {
  const labelStart = start + prefix.length;
  let j = labelStart;
  while (j < text.length && isPemLabelCode(text.charCodeAt(j))) {
    j += 1;
  }
  const label = text.slice(labelStart, j);
  if (label.endsWith(PEM_KEY_SUFFIX) && text.startsWith(PEM_TRAILER, j)) {
    return j + PEM_TRAILER.length;
  }
  return null;
}

function findNextPemFooterEnd(text: string, start: number): number | null {
  let search = start;
  while (true) {
    const endIdx = text.indexOf(PEM_END, search);
    if (endIdx === -1) {
      return null;
    }
    const footerEnd = matchPemMarkerEnd(text, endIdx, PEM_END);
    if (footerEnd !== null) {
      return footerEnd;
    }
    search = endIdx + PEM_END.length;
  }
}

function redactPemBlocks(text: string, replacement: string): string {
  if (!text.includes(PEM_BEGIN)) {
    return text;
  }
  const chunks: string[] = [];
  let pos = 0;
  while (pos < text.length) {
    const beginIdx = text.indexOf(PEM_BEGIN, pos);
    if (beginIdx === -1) {
      chunks.push(text.slice(pos));
      break;
    }
    const headerEnd = matchPemMarkerEnd(text, beginIdx, PEM_BEGIN);
    if (headerEnd === null) {
      const advance = beginIdx + PEM_BEGIN.length;
      chunks.push(text.slice(pos, advance));
      pos = advance;
      continue;
    }
    const footerEnd = findNextPemFooterEnd(text, headerEnd);
    if (footerEnd === null) {
      // No closing PRIVATE KEY footer exists anywhere in the remaining text.
      chunks.push(text.slice(pos));
      break;
    }
    chunks.push(text.slice(pos, beginIdx), replacement);
    pos = footerEnd;
  }
  return chunks.join("");
}

export const DEFAULT_SENSITIVE_KEYS: ReadonlySet<string> = new Set([
  "api_key",
  "apikey",
  "authorization",
  "access_token",
  "refresh_token",
  "secret",
  "secret_key",
  "password",
  "passwd",
  "private_key",
  "cookie",
  "set-cookie",
  "x-api-key",
]);

export interface RedactionRule {
  readonly name: string;
  readonly pattern: RegExp;
  readonly replacement: string;
}

export const DEFAULT_REDACTION_RULES: readonly RedactionRule[] = [
  {
    name: "pem_private_key",
    pattern: PEM_PRIVATE_KEY_PATTERN,
    replacement: "[REDACTED:PRIVATE_KEY]",
  },
  {
    name: "bearer_token",
    pattern: /(Bearer\s+)[A-Za-z0-9._~+/=-]{8,}/gi,
    replacement: `$1${REDACTED}`,
  },
  {
    name: "basic_auth",
    pattern: /(Basic\s+)[A-Za-z0-9+/=]{8,}/gi,
    replacement: `$1${REDACTED}`,
  },
  {
    name: "url_userinfo",
    pattern: /(https?:\/\/)([^/\s:@]+):([^/\s@]+)@/g,
    replacement: `$1$2:${REDACTED}@`,
  },
  {
    name: "openai_or_anthropic_key",
    pattern: /\bsk-(?:ant-|proj-)?[A-Za-z0-9_-]{16,}\b/g,
    replacement: "[REDACTED:API_KEY]",
  },
  {
    name: "github_token",
    pattern: /\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b|\bgithub_pat_[A-Za-z0-9_]{20,}\b/g,
    replacement: "[REDACTED:GH_TOKEN]",
  },
  {
    name: "aws_access_key",
    pattern: /\bAKIA[0-9A-Z]{16}\b/g,
    replacement: "[REDACTED:AWS_KEY]",
  },
  {
    name: "cloud_access_key",
    pattern: /\bLTAI[A-Za-z0-9]{12,}\b/g,
    replacement: "[REDACTED:CLOUD_KEY]",
  },
  {
    name: "kv_secret",
    pattern:
      /\b([A-Z0-9_]*(?:api[_-]?key|access[_-]?key|access[_-]?token|secret[_-]?key|secret|token|password|passwd))\b(\s*[:=]\s*["']?)([^\s"',;}{]+)/gi,
    replacement: `$1$2${REDACTED}`,
  },
];

/** Applies key-based and regex-based secret redaction without mutating inputs. */
export class Redactor {
  readonly #rules: readonly RedactionRule[];
  readonly #sensitiveKeys: ReadonlySet<string>;

  constructor(
    rules: readonly RedactionRule[] = DEFAULT_REDACTION_RULES,
    sensitiveKeys: Iterable<string> = DEFAULT_SENSITIVE_KEYS,
  ) {
    this.#rules = [...rules];
    this.#sensitiveKeys = new Set(Array.from(sensitiveKeys, (k) => k.toLowerCase()));
  }

  redactText(text: string, extraSecrets: readonly string[] = []): string {
    let result = text;
    for (const secret of extraSecrets) {
      if (secret.length > 0) {
        result = result.replaceAll(secret, REDACTED);
      }
    }
    for (const rule of this.#rules) {
      if (
        rule.name === "pem_private_key" &&
        rule.pattern.source === PEM_PRIVATE_KEY_PATTERN.source
      ) {
        result = redactPemBlocks(result, rule.replacement);
      } else {
        result = result.replace(rule.pattern, rule.replacement);
      }
    }
    return result;
  }

  redactValue(value: unknown): unknown {
    if (typeof value === "string") {
      return this.redactText(value);
    }
    if (Array.isArray(value)) {
      return value.map((item) => this.redactValue(item));
    }
    if (typeof value === "object" && value !== null) {
      return this.redactRecord(value as Record<string, unknown>);
    }
    return value;
  }

  redactRecord(data: Readonly<Record<string, unknown>>): Record<string, unknown> {
    const cleaned: Record<string, unknown> = {};
    for (const [key, val] of Object.entries(data)) {
      if (this.#sensitiveKeys.has(key.toLowerCase())) {
        cleaned[key] = REDACTED;
      } else {
        cleaned[key] = this.redactValue(val);
      }
    }
    return cleaned;
  }
}

const BLOCKED_HOSTS: ReadonlySet<string> = new Set([
  "localhost",
  "localhost.localdomain",
  "ip6-localhost",
  "ip6-loopback",
  "metadata.google.internal",
]);

function isNonPublicIPv4Octets(a: number, b: number, c: number, _d: number): boolean {
  return (
    a === 0 ||
    a === 10 ||
    (a === 100 && b >= 64 && b <= 127) ||
    a === 127 ||
    (a === 169 && b === 254) ||
    (a === 172 && b >= 16 && b <= 31) ||
    (a === 192 && b === 0 && c === 0) ||
    (a === 192 && b === 0 && c === 2) ||
    (a === 192 && b === 168) ||
    (a === 198 && (b === 18 || b === 19)) ||
    (a === 198 && b === 51 && c === 100) ||
    (a === 203 && b === 0 && c === 113) ||
    a >= 224
  );
}

function isNonPublicIPv4(ip: string): boolean {
  const parts = ip.split(".").map((part) => Number(part));
  if (parts.length !== 4 || parts.some((n) => !Number.isInteger(n) || n < 0 || n > 255)) {
    return true;
  }
  return isNonPublicIPv4Octets(parts[0] ?? 0, parts[1] ?? 0, parts[2] ?? 0, parts[3] ?? 0);
}

type IPv4PartKind = "non_numeric" | "valid" | "invalid_numeric";

function parseIPv4Part(part: string): readonly [IPv4PartKind, number] {
  if (part.length === 0) {
    return ["non_numeric", 0];
  }
  const low = part.toLowerCase();
  if (low.startsWith("0x")) {
    const digits = low.slice(2);
    if (digits.length === 0) {
      return ["valid", 0];
    }
    if (!/^[0-9a-f]+$/.test(digits)) {
      return ["non_numeric", 0];
    }
    const val = Number.parseInt(digits, 16);
    if (!Number.isSafeInteger(val)) {
      return ["invalid_numeric", 0];
    }
    return ["valid", val];
  }
  if (low.startsWith("0") && low.length > 1) {
    if (!/^[0-9]+$/.test(low)) {
      return ["non_numeric", 0];
    }
    if (!/^[0-7]+$/.test(low)) {
      return ["invalid_numeric", 0];
    }
    const val = Number.parseInt(low, 8);
    if (!Number.isSafeInteger(val)) {
      return ["invalid_numeric", 0];
    }
    return ["valid", val];
  }
  if (!/^[0-9]+$/.test(low)) {
    return ["non_numeric", 0];
  }
  const val = Number.parseInt(low, 10);
  if (!Number.isSafeInteger(val)) {
    return ["invalid_numeric", 0];
  }
  return ["valid", val];
}

function parseAlternativeIPv4(host: string): readonly [number, number, number, number] | null {
  const parts = host.split(".");
  const last = parts[parts.length - 1] ?? "";
  const [lastKind] = parseIPv4Part(last);
  if (lastKind === "non_numeric") {
    return null;
  }
  if (parts.length > 4) {
    throw new GuardrailViolationError(`SSRF guard blocked invalid numeric IPv4 host '${host}'`);
  }
  const nums: number[] = [];
  for (const part of parts) {
    const [kind, val] = parseIPv4Part(part);
    if (kind !== "valid") {
      throw new GuardrailViolationError(`SSRF guard blocked invalid numeric IPv4 host '${host}'`);
    }
    nums.push(val);
  }
  for (let i = 0; i < nums.length - 1; i += 1) {
    if ((nums[i] ?? 0) > 255) {
      throw new GuardrailViolationError(`SSRF guard blocked invalid numeric IPv4 host '${host}'`);
    }
  }
  const maxLast = 256 ** (5 - nums.length);
  const lastVal = nums[nums.length - 1] ?? 0;
  if (lastVal >= maxLast) {
    throw new GuardrailViolationError(`SSRF guard blocked invalid numeric IPv4 host '${host}'`);
  }
  let ipv4 = lastVal;
  for (let i = 0; i < nums.length - 1; i += 1) {
    ipv4 += (nums[i] ?? 0) * 256 ** (3 - i);
  }
  return [
    Math.floor(ipv4 / 16_777_216) & 0xff,
    Math.floor(ipv4 / 65_536) & 0xff,
    Math.floor(ipv4 / 256) & 0xff,
    ipv4 & 0xff,
  ];
}

function parseIPv6Segments(raw: string): Uint16Array | null {
  const ip = raw.toLowerCase();
  if (ip.length === 0 || ip.includes("%")) {
    return null;
  }

  let working = ip;
  let embeddedV4: readonly [number, number] | null = null;
  const lastColon = working.lastIndexOf(":");
  if (lastColon !== -1 && working.slice(lastColon + 1).includes(".")) {
    const v4Part = working.slice(lastColon + 1);
    if (isIP(v4Part) !== 4) {
      return null;
    }
    const octets = v4Part.split(".").map((p) => Number(p));
    if (octets.length !== 4) {
      return null;
    }
    embeddedV4 = [
      ((octets[0] ?? 0) << 8) | (octets[1] ?? 0),
      ((octets[2] ?? 0) << 8) | (octets[3] ?? 0),
    ];
    working = working.slice(0, lastColon);
    if (working.endsWith(":")) {
      working = `${working}:`;
    }
  }

  const targetCount = embeddedV4 === null ? 8 : 6;
  const halves = working.split("::");
  if (halves.length > 2) {
    return null;
  }

  const parseSide = (side: string): number[] | null => {
    if (side.length === 0) {
      return [];
    }
    const labels = side.split(":");
    const out: number[] = [];
    for (const label of labels) {
      if (label.length === 0 || label.length > 4 || !/^[0-9a-f]+$/.test(label)) {
        return null;
      }
      out.push(Number.parseInt(label, 16));
    }
    return out;
  };

  const left = parseSide(halves[0] ?? "");
  if (left === null) {
    return null;
  }

  let segments: number[];
  if (halves.length === 1) {
    if (left.length !== targetCount) {
      return null;
    }
    segments = left;
  } else {
    const right = parseSide(halves[1] ?? "");
    if (right === null) {
      return null;
    }
    const missing = targetCount - (left.length + right.length);
    if (missing < 1) {
      return null;
    }
    segments = [...left, ...new Array<number>(missing).fill(0), ...right];
  }

  if (embeddedV4 !== null) {
    segments.push(embeddedV4[0], embeddedV4[1]);
  }
  if (segments.length !== 8) {
    return null;
  }
  return Uint16Array.from(segments);
}

function isNonPublicIPv6(raw: string): boolean {
  const s = parseIPv6Segments(raw);
  if (s === null) {
    return true;
  }
  const s0 = s[0] ?? 0;
  const s1 = s[1] ?? 0;
  const s2 = s[2] ?? 0;
  const s3 = s[3] ?? 0;
  const s4 = s[4] ?? 0;
  const s5 = s[5] ?? 0;
  const s6 = s[6] ?? 0;
  const s7 = s[7] ?? 0;

  // ::ffff:0:0/96 (IPv4-mapped IPv6, including WHATWG hex-normalized ::ffff:7f00:1)
  if (s0 === 0 && s1 === 0 && s2 === 0 && s3 === 0 && s4 === 0 && s5 === 0xffff) {
    return isNonPublicIPv4Octets((s6 >> 8) & 0xff, s6 & 0xff, (s7 >> 8) & 0xff, s7 & 0xff);
  }
  // ::/96 (unspecified ::, loopback ::1, and IPv4-compatible ::a.b.c.d)
  if (s0 === 0 && s1 === 0 && s2 === 0 && s3 === 0 && s4 === 0 && s5 === 0) {
    return true;
  }
  // 64:ff9b::/96 (NAT64 well-known) and 64:ff9b:1::/48 (NAT64 local-use)
  if (
    s0 === 0x0064 &&
    s1 === 0xff9b &&
    ((s2 === 0 && s3 === 0 && s4 === 0 && s5 === 0) || s2 === 0x0001)
  ) {
    return true;
  }
  // 100::/64 (discard-only) and 2001:db8::/32 (documentation)
  if ((s0 === 0x0100 && s1 === 0 && s2 === 0 && s3 === 0) || (s0 === 0x2001 && s1 === 0x0db8)) {
    return true;
  }
  // fc00::/7 (ULA), fe80::/10 (link-local), ff00::/8 (multicast)
  return (s0 & 0xfe00) === 0xfc00 || (s0 & 0xffc0) === 0xfe80 || (s0 & 0xff00) === 0xff00;
}

/**
 * Validate that `rawUrl` is an external HTTP(S) URL without embedded credentials,
 * internal hostnames, or non-public IP literals.
 */
export function validatePublicHttpUrl(rawUrl: string, allowHttp = false): string {
  const cleaned = rawUrl.trim();
  if (cleaned.length === 0) {
    throw new GuardrailViolationError("URL must be non-empty");
  }
  for (let i = 0; i < cleaned.length; i += 1) {
    const code = cleaned.charCodeAt(i);
    if (code < 0x20 || code === 0x7f) {
      throw new GuardrailViolationError(`URL contains control characters: '${rawUrl}'`);
    }
  }
  let parsed: URL;
  try {
    parsed = new URL(cleaned);
  } catch {
    throw new GuardrailViolationError(`invalid URL: '${rawUrl}'`);
  }
  const scheme = parsed.protocol.replace(/:$/, "").toLowerCase();
  if (scheme !== "https" && (!allowHttp || scheme !== "http")) {
    throw new GuardrailViolationError(`URL scheme '${scheme}' not permitted`);
  }
  if (parsed.username !== "" || parsed.password !== "") {
    throw new GuardrailViolationError("URLs with embedded credentials are not permitted");
  }
  const host = parsed.hostname.replace(/^\[|\]$/g, "").trim().toLowerCase().replace(/\.+$/, "");
  if (host.length === 0) {
    throw new GuardrailViolationError(`URL is missing a hostname: '${rawUrl}'`);
  }
  if (host.includes("%")) {
    throw new GuardrailViolationError(`SSRF guard blocked zoned IPv6 host '${host}'`);
  }
  if (
    BLOCKED_HOSTS.has(host) ||
    host.endsWith(".localhost") ||
    host.endsWith(".local") ||
    host.endsWith(".internal")
  ) {
    throw new GuardrailViolationError(`SSRF guard blocked internal hostname '${host}'`);
  }
  const ipFamily = isIP(host);
  if (ipFamily === 4 && isNonPublicIPv4(host)) {
    throw new GuardrailViolationError(`SSRF guard blocked non-public IP '${host}'`);
  }
  if (ipFamily === 6 && isNonPublicIPv6(host)) {
    throw new GuardrailViolationError(`SSRF guard blocked non-public IP '${host}'`);
  }
  if (ipFamily === 0) {
    const altOctets = parseAlternativeIPv4(host);
    if (altOctets !== null && isNonPublicIPv4Octets(...altOctets)) {
      throw new GuardrailViolationError(`SSRF guard blocked non-public IP '${altOctets.join(".")}'`);
    }
  }
  return cleaned;
}
