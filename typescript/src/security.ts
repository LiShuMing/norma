/**
 * Secret redaction utilities and SSRF URL validation guardrails.
 */

import { isIP } from "node:net";

import { GuardrailViolationError } from "./errors.ts";

const REDACTED = "[REDACTED]";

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
    pattern: /-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z0-9 ]*PRIVATE KEY-----/g,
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
      result = result.replace(rule.pattern, rule.replacement);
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

function isNonPublicIPv4(ip: string): boolean {
  const parts = ip.split(".").map((part) => Number(part));
  if (parts.length !== 4 || parts.some((n) => !Number.isInteger(n) || n < 0 || n > 255)) {
    return true;
  }
  const a = parts[0] ?? 0;
  const b = parts[1] ?? 0;
  return (
    a === 0 ||
    a === 10 ||
    a === 127 ||
    (a === 169 && b === 254) ||
    (a === 172 && b >= 16 && b <= 31) ||
    (a === 192 && b === 168) ||
    (a === 100 && b >= 64 && b <= 127) ||
    a >= 224
  );
}

function isNonPublicIPv6(raw: string): boolean {
  const ip = raw.toLowerCase();
  if (ip === "::" || ip === "::1") {
    return true;
  }
  if (ip.startsWith("::ffff:")) {
    const mapped = ip.slice(7);
    if (isIP(mapped) === 4) {
      return isNonPublicIPv4(mapped);
    }
  }
  const firstHextet = ip.split(":")[0] ?? "";
  if (firstHextet.startsWith("fc") || firstHextet.startsWith("fd")) {
    return true;
  }
  if (
    firstHextet.startsWith("fe8") ||
    firstHextet.startsWith("fe9") ||
    firstHextet.startsWith("fea") ||
    firstHextet.startsWith("feb") ||
    firstHextet.startsWith("ff")
  ) {
    return true;
  }
  return false;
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
  return cleaned;
}
