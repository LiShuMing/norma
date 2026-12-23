/**
 * Regression tests for Domain 3 (SSRF IPv4-mapped/short-hextet/alt-IPv4, PEM O(n), URL parity).
 */

import assert from "node:assert/strict";
import test from "node:test";

import {
  canonicalizeUrl,
  GuardrailViolationError,
  NormaError,
  Redactor,
  validatePublicHttpUrl,
} from "../src/index.ts";

test("Bug 28: blocks non-public IPv4-mapped IPv6 and allows short-hextet IPv6", () => {
  const blockedMapped: ReadonlyArray<readonly [string, boolean]> = [
    ["https://[::ffff:127.0.0.1]/", false],
    ["https://[0:0:0:0:0:ffff:127.0.0.1]/", false],
    ["https://[::ffff:7f00:1]/", false],
    ["http://[::ffff:169.254.169.254]/latest/meta-data/", true],
    ["https://[::ffff:169.254.169.254]/", false],
    ["https://[::ffff:100.100.100.200]/", false],
    ["https://[::ffff:100.64.0.1]/", false],
    ["https://[::ffff:10.0.0.1]/", false],
    ["https://[::ffff:172.16.0.1]/", false],
    ["https://[::ffff:192.168.1.1]/", false],
    ["https://[::ffff:0.0.0.0]/", false],
    ["https://[::ffff:224.0.0.1]/", false],
  ];
  for (const [url, allowHttp] of blockedMapped) {
    assert.throws(
      () => validatePublicHttpUrl(url, allowHttp),
      GuardrailViolationError,
      `expected block for ${url}`,
    );
  }

  // Public IPv4-mapped IPv6 and short-hextet IPv6 outside fc00::/7, fe80::/10, ff00::/8.
  const allowed: readonly string[] = [
    "https://[::ffff:93.184.216.34]/",
    "https://[00fc::1]/",
    "https://[fc::1]/",
    "https://[0fc0::1]/",
    "https://[00fd::1]/",
    "https://[0fe8::1]/",
    "https://[00ff::1]/",
    "https://[2606:2800:220:1:248:1893:25c8:1946]/",
  ];
  for (const url of allowed) {
    assert.equal(validatePublicHttpUrl(url), url, `expected allow for ${url}`);
  }
});

test("Bug 29: blocks alternative IPv4 literals, trailing dots, zones, and non-public ranges", () => {
  const blocked: ReadonlyArray<readonly [string, boolean]> = [
    ["https://0x7f000001/", false],
    ["https://2130706433/", false],
    ["https://0177.0.0.1/", false],
    ["https://127.1/", false],
    ["http://0xa9fea9fe/latest", true],
    ["https://0x7f000001../api", false],
    ["https://localhost../api", false],
    ["https://svc.internal../api", false],
    ["https://127.0.0.1../api", false],
    ["https://[fe80::1%25eth0]/", false],
    ["https://[::1%25lo]/", false],
    ["https://::1/api", false],
    ["https://localhost /api", false],
    ["https:// 127.0.0.1/api", false],
    ["https://example.com/path\ninjected", false],
    ["https://0.0.0.1/", false],
    ["https://192.0.0.1/", false],
    ["https://192.0.2.1/", false],
    ["https://198.18.0.1/", false],
    ["https://198.51.100.1/", false],
    ["https://203.0.113.1/", false],
    ["https://224.0.0.1/", false],
    ["https://240.0.0.1/", false],
    ["https://255.255.255.255/", false],
    ["https://[64:ff9b::127.0.0.1]/", false],
    ["https://[64:ff9b:1::1]/", false],
    ["https://[::127.0.0.1]/", false],
    ["https://[100::1]/", false],
    ["https://[2001:db8::1]/", false],
  ];
  for (const [url, allowHttp] of blocked) {
    assert.throws(
      () => validatePublicHttpUrl(url, allowHttp),
      GuardrailViolationError,
      `expected block for ${url}`,
    );
  }
});

test("Bug 31: PEM redaction scales linearly and preserves certificates", () => {
  const redactor = new Redactor();

  const bundle =
    "-----BEGIN CERTIFICATE-----\nCERT_DATA\n-----END CERTIFICATE-----\n" +
    "-----BEGIN PRIVATE KEY-----\nDUMMY_KEY_BODY\n-----END PRIVATE KEY-----";
  const scrubbed = redactor.redactText(bundle);
  assert.ok(scrubbed.includes("CERT_DATA"));
  assert.ok(!scrubbed.includes("DUMMY_KEY_BODY"));
  assert.ok(scrubbed.includes("[REDACTED:PRIVATE_KEY]"));

  for (const suffix of ["", "\n-----END CERTIFICATE-----"]) {
    const payload = "-----BEGIN PRIVATE KEY-----".repeat(4000) + suffix;
    const t0 = Date.now();
    const out = redactor.redactText(payload);
    const elapsedMs = Date.now() - t0;
    assert.equal(out, payload);
    assert.ok(elapsedMs < 200, `PEM redaction took ${elapsedMs}ms (possible ReDoS)`);
  }
});

test("Bug 41: canonicalizeUrl matches Python/Go/Rust parity on all edge cases", () => {
  const cases: ReadonlyArray<readonly [string, string]> = [
    [
      "https://example.com/projects/group%2Frepo/issues",
      "https://example.com/projects/group%2Frepo/issues",
    ],
    ["https://example.com/items/foo%2F", "https://example.com/items/foo%2F"],
    ["https://example.com../path", "https://example.com/path"],
    [
      "https://example.com/search?a=~tilde&b=a*b",
      "https://example.com/search?a=~tilde&b=a%2Ab",
    ],
    ["https://example.com/a/b/../c", "https://example.com/a/b/../c"],
    [
      "https://[2001:0db8:0000:0000:0000:0000:0000:0001]/path",
      "https://[2001:0db8:0000:0000:0000:0000:0000:0001]/path",
    ],
    ["https://:secret@example.com/path", "https://:secret@example.com/path"],
    ["https://user:@example.com/path", "https://user:@example.com/path"],
  ];

  for (const [input, expected] of cases) {
    assert.equal(canonicalizeUrl(input), expected, `input=${input}`);
  }

  for (const bad of [
    "https://[::1]:notaport/path",
    "https://[::1]garbage/path",
    "https://example.com:99999/path",
    "https://[::1]:99999/path",
    "https://.../path",
  ]) {
    assert.throws(() => canonicalizeUrl(bad), NormaError, `expected NormaError for ${bad}`);
  }
});
