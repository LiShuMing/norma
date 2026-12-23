//! Regression tests for Domain 3 (SSRF, Redaction, PEM O(n), and URL Canonicalization).

use std::collections::BTreeMap;
use std::time::Instant;

use norma_core::security::{validate_public_http_url, Redactor};
use norma_core::web::{canonicalize_url, CanonicalizeOptions};
use norma_core::NormaError;

#[test]
fn bug29_ssrf_blocks_alt_ipv4_zones_unbracketed_whitespace_and_non_public_ranges() {
    let blocked = [
        ("https://0x7f000001/", false),
        ("https://2130706433/", false),
        ("https://0177.0.0.1/", false),
        ("https://127.1/", false),
        ("http://0x7f.0.0.1/", true),
        ("http://0xa9fea9fe/latest", true),
        ("https://0x/", false),
        ("https://0178.0.0.1/", false),
        ("https://1.2.3.4.5/", false),
        ("https://foo.123/", false),
        ("https://localhost../api", false),
        ("https://svc.internal../api", false),
        ("https://127.0.0.1../api", false),
        ("https://0x7f000001../api", false),
        ("https://[fe80::1%25eth0]/", false),
        ("https://[::1%25lo]/", false),
        ("https://::1/api", false),
        ("https://localhost /api", false),
        ("https:// 127.0.0.1/api", false),
        ("https://example.com:99999/api", false),
        ("https://[::1]garbage/api", false),
        ("https://0.0.0.1/", false),
        ("https://192.0.0.1/", false),
        ("https://192.0.2.1/", false),
        ("https://198.18.0.1/", false),
        ("https://198.51.100.1/", false),
        ("https://203.0.113.1/", false),
        ("https://224.0.0.1/", false),
        ("https://240.0.0.1/", false),
        ("https://255.255.255.255/", false),
        ("https://[64:ff9b::127.0.0.1]/", false),
        ("https://[64:ff9b:1::1]/", false),
        ("https://[::127.0.0.1]/", false),
        ("https://[::ffff:127.0.0.1]/", false),
        ("https://[2001:db8::1]/", false),
    ];

    for (url, allow_http) in blocked {
        let res = validate_public_http_url(url, allow_http);
        assert!(
            matches!(res, Err(NormaError::GuardrailViolation(_))),
            "expected GuardrailViolation for {url}, got {res:?}"
        );
    }

    assert!(validate_public_http_url("https://93.184.216.34/", false).is_ok());
    assert!(validate_public_http_url("https://[::ffff:93.184.216.34]/", false).is_ok());
    assert!(
        validate_public_http_url("https://[2606:2800:220:1:248:1893:25c8:1946]/", false).is_ok()
    );
    assert!(validate_public_http_url("https://[00fc::1]/", false).is_ok());
}

#[test]
fn bug30_rust_redactor_utf8_pem_nested_url_and_camelcase_kv() {
    let redactor = Redactor::new();

    // 1. Multi-byte UTF-8 inputs must never panic.
    for sample in [
        "abcdé",
        "你好世界",
        "ab🚀",
        "abcdeé",
        "user: café login",
        "Bearer 🚀token_should_stay_safe",
    ] {
        let out = redactor.redact_text(sample, &[]);
        assert_eq!(out, sample);
    }
    let mut map = BTreeMap::new();
    map.insert("message".to_string(), "user: café login".to_string());
    let cleaned_map = redactor.redact_string_map(&map);
    assert_eq!(cleaned_map["message"], "user: café login");

    // 2a. Combined TLS bundle preserves CERTIFICATE and redacts PRIVATE KEY.
    let bundle = "-----BEGIN CERTIFICATE-----\nCERT_DATA\n-----END CERTIFICATE-----\n\
                  -----BEGIN PRIVATE KEY-----\nDUMMY_KEY_BODY\n-----END PRIVATE KEY-----";
    let redacted_bundle = redactor.redact_text(bundle, &[]);
    assert!(redacted_bundle.contains("CERT_DATA"));
    assert!(!redacted_bundle.contains("DUMMY_KEY_BODY"));
    assert!(redacted_bundle.contains("[REDACTED:PRIVATE_KEY]"));

    // 2b. Unclosed BEGIN PRIVATE KEY + END CERTIFICATE + real PRIVATE KEY must not leak key.
    let cross_block = "warn: header -----BEGIN PRIVATE KEY-----\n\
                       -----BEGIN CERTIFICATE-----\nCERT\n-----END CERTIFICATE-----\n\
                       -----BEGIN PRIVATE KEY-----\nDUMMY_KEY_MATERIAL_B\n-----END PRIVATE KEY-----";
    let redacted_cross = redactor.redact_text(cross_block, &[]);
    assert!(!redacted_cross.contains("DUMMY_KEY_MATERIAL_B"));

    // 3. Nested URL userinfo in query and fragment without outer path slash.
    let query_nested =
        "https://proxy.example.com?next=https://alice:dummy_query_pw@backend.example.com/api";
    let redacted_query = redactor.redact_text(query_nested, &[]);
    assert!(!redacted_query.contains("dummy_query_pw"));
    assert!(redacted_query.contains("https://alice:[REDACTED]@backend.example.com/api"));

    let frag_nested = "https://proxy.example.com#https://bob:dummy_frag_pw@backend.example.com/api";
    let redacted_frag = redactor.redact_text(frag_nested, &[]);
    assert!(!redacted_frag.contains("dummy_frag_pw"));
    assert!(redacted_frag.contains("https://bob:[REDACTED]@backend.example.com/api"));

    // 4. camelCase and hyphenated KV secrets.
    let kv_cases = [
        ("authToken=dummy_camel_1", "dummy_camel_1"),
        ("accessToken: dummy_camel_2", "dummy_camel_2"),
        ("clientSecret=dummy_camel_3", "dummy_camel_3"),
        ("dbPassword=dummy_camel_4", "dummy_camel_4"),
        ("myApiKey=dummy_camel_5", "dummy_camel_5"),
        ("x-authToken: dummy_camel_6", "dummy_camel_6"),
        ("x-api-key: dummy_hyphen_1", "dummy_hyphen_1"),
    ];
    for (input, secret) in kv_cases {
        let out = redactor.redact_text(input, &[]);
        assert!(
            !out.contains(secret) && out.contains("[REDACTED]"),
            "failed to redact {input:?} -> {out:?}"
        );
    }
}

#[test]
fn bug31_pem_redaction_is_linear_time() {
    let redactor = Redactor::new();
    for suffix in ["", "\n-----END CERTIFICATE-----"] {
        let payload = format!("{}{}", "-----BEGIN PRIVATE KEY-----".repeat(8000), suffix);
        let start = Instant::now();
        let out = redactor.redact_text(&payload, &[]);
        let elapsed = start.elapsed();
        assert_eq!(out, payload);
        assert!(
            elapsed.as_millis() < 500,
            "PEM redaction took {elapsed:?} (possible quadratic scan)"
        );
    }
}

#[test]
fn bug41_canonicalize_url_cross_language_parity_and_port_validation() {
    let opts = CanonicalizeOptions::default();
    let cases = [
        (
            "https://example.com/projects/group%2Frepo/issues",
            "https://example.com/projects/group%2Frepo/issues",
        ),
        (
            "https://example.com/items/foo%2F",
            "https://example.com/items/foo%2F",
        ),
        ("https://example.com../path", "https://example.com/path"),
        (
            "https://example.com/search?a=~tilde&b=a*b",
            "https://example.com/search?a=~tilde&b=a%2Ab",
        ),
        (
            "https://example.com/a/b/../c",
            "https://example.com/a/b/../c",
        ),
        (
            "https://[2001:0db8:0000:0000:0000:0000:0000:0001]/path",
            "https://[2001:0db8:0000:0000:0000:0000:0000:0001]/path",
        ),
        (
            "https://:secret@example.com/path",
            "https://:secret@example.com/path",
        ),
        (
            "https://user:@example.com/path",
            "https://user:@example.com/path",
        ),
    ];

    for (input, expected) in cases {
        let got = canonicalize_url(input, &opts).expect("valid URL");
        assert_eq!(got, expected, "input={input}");
    }

    for invalid in [
        "https://[::1]:notaport/path",
        "https://[::1]garbage/path",
        "https://example.com:99999/path",
        "https://[::1]:99999/path",
        "https://.../path",
    ] {
        let res = canonicalize_url(invalid, &opts);
        assert!(
            matches!(res, Err(NormaError::InvalidInput(_))),
            "expected InvalidInput for {invalid}, got {res:?}"
        );
    }
}
