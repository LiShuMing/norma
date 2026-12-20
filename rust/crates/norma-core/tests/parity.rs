//! Cross-language parity and golden-fixture integration tests for `norma-core`.

use std::collections::{BTreeMap, HashMap, HashSet};
use std::fs;
use std::path::PathBuf;
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::Arc;
use std::time::Duration;

use norma_core::blobs::{sha256_text, ContentAddressedBlobStore, Envelope};
use norma_core::contracts::{RecallRecord, SyncWatermark, UsageRecord, VectorGeneration};
use norma_core::eval::{
    hit_rate_at_k, ndcg_at_k, ndcg_at_k_binary, percentile, precision_at_k, recall_at_k,
    reciprocal_rank,
};
use norma_core::jobs::{atomic_write_text, BreakerState, CallError, CircuitBreaker};
use norma_core::json::JsonValue;
use norma_core::retrieval::{fuse_channels, normalize_unit_vector};
use norma_core::security::{validate_public_http_url, Redactor};
use norma_core::web::{canonicalize_url, CanonicalizeOptions};
use norma_core::NormaError;

fn fixture_path(name: &str) -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .join("..")
        .join("..")
        .join("..")
        .join("contracts")
        .join("fixtures")
        .join(name)
}

fn load_fixture_cases(name: &str) -> (Vec<JsonValue>, Vec<JsonValue>) {
    let raw = fs::read_to_string(fixture_path(name)).expect("fixture file must exist");
    let root = JsonValue::parse(&raw).expect("fixture JSON must parse");
    let obj = root.as_object().expect("fixture root must be object");
    let valid = obj["valid"]
        .as_array()
        .expect("valid array")
        .iter()
        .map(|item| item.as_object().unwrap()["record"].clone())
        .collect();
    let invalid = obj["invalid"]
        .as_array()
        .expect("invalid array")
        .iter()
        .map(|item| item.as_object().unwrap()["record"].clone())
        .collect();
    (valid, invalid)
}

#[test]
fn shared_golden_fixtures_roundtrip_and_reject_invalid() {
    let (valid, invalid) = load_fixture_cases("vector-generation-v1.json");
    for rec in &valid {
        let parsed = VectorGeneration::from_json(rec).expect("valid VectorGeneration");
        let reparsed = VectorGeneration::from_json(
            &JsonValue::parse(&parsed.to_json().to_json_string()).unwrap(),
        )
        .unwrap();
        assert_eq!(parsed, reparsed);
    }
    for rec in &invalid {
        assert!(matches!(
            VectorGeneration::from_json(rec),
            Err(NormaError::ContractValidation(_))
        ));
    }

    let (valid, invalid) = load_fixture_cases("recall-record-v1.json");
    for rec in &valid {
        let parsed = RecallRecord::from_json(rec).expect("valid RecallRecord");
        let reparsed =
            RecallRecord::from_json(&JsonValue::parse(&parsed.to_json().to_json_string()).unwrap())
                .unwrap();
        assert_eq!(parsed, reparsed);
    }
    for rec in &invalid {
        assert!(matches!(
            RecallRecord::from_json(rec),
            Err(NormaError::ContractValidation(_))
        ));
    }

    let (valid, invalid) = load_fixture_cases("llm-usage-v1.json");
    for rec in &valid {
        let parsed = UsageRecord::from_json(rec).expect("valid UsageRecord");
        let reparsed =
            UsageRecord::from_json(&JsonValue::parse(&parsed.to_json().to_json_string()).unwrap())
                .unwrap();
        assert_eq!(parsed, reparsed);
    }
    for rec in &invalid {
        assert!(matches!(
            UsageRecord::from_json(rec),
            Err(NormaError::ContractValidation(_))
        ));
    }

    let (valid, invalid) = load_fixture_cases("sync-watermark-v1.json");
    for rec in &valid {
        let parsed = SyncWatermark::from_json(rec).expect("valid SyncWatermark");
        let reparsed = SyncWatermark::from_json(
            &JsonValue::parse(&parsed.to_json().to_json_string()).unwrap(),
        )
        .unwrap();
        assert_eq!(parsed, reparsed);
    }
    for rec in &invalid {
        assert!(matches!(
            SyncWatermark::from_json(rec),
            Err(NormaError::ContractValidation(_))
        ));
    }
}

#[test]
fn vector_normalization_and_weighted_rrf_parity() {
    let unit = normalize_unit_vector(&[3.0, 4.0], 16).unwrap();
    assert!((unit[0] - 0.6).abs() < 1e-12);
    assert!((unit[1] - 0.8).abs() < 1e-12);
    assert!(normalize_unit_vector(&[], 16).is_err());
    assert!(normalize_unit_vector(&[0.0, 0.0], 16).is_err());
    assert!(normalize_unit_vector(&[f64::NAN, 1.0], 16).is_err());

    let mut channels = BTreeMap::new();
    channels.insert(
        "fts".into(),
        vec!["doc-b".into(), "doc-a".into(), "doc-b".into()],
    );
    channels.insert("vec".into(), vec!["doc-a".into(), "doc-c".into()]);
    let mut weights = HashMap::new();
    weights.insert("fts".into(), 1.0);
    weights.insert("vec".into(), 2.0);

    let hits = fuse_channels(&channels, Some(&weights), 60, Some(2)).unwrap();
    assert_eq!(hits.len(), 2);
    assert_eq!(hits[0].doc_id, "doc-a");
    let expected = 1.0 / 62.0 + 2.0 / 61.0;
    assert!((hits[0].score - expected).abs() < 1e-12);
}

#[test]
fn redaction_and_ssrf_guardrails() {
    let redactor = Redactor::new();
    let sample = "Authorization: Bearer supersecret_token_99999 url=https://alice:pw123@example.com/a key=sk-ant-1234567890abcdef1234";
    let redacted = redactor.redact_text(sample, &["explicit-secret"]);
    assert!(!redacted.contains("supersecret_token_99999"));
    assert!(!redacted.contains("pw123"));
    assert!(!redacted.contains("sk-ant-1234567890abcdef1234"));
    assert!(redacted.contains("alice:[REDACTED]@example.com"));

    assert!(validate_public_http_url("https://example.com/path", false).is_ok());
    assert!(validate_public_http_url("http://example.com/path", false).is_err());
    assert!(validate_public_http_url("http://example.com/path", true).is_ok());
    assert!(validate_public_http_url("https://user:pass@example.com/", false).is_err());
    assert!(validate_public_http_url("https://localhost/api", false).is_err());
    assert!(validate_public_http_url("https://127.0.0.1/api", false).is_err());
    assert!(validate_public_http_url("https://10.0.0.1/api", false).is_err());
    assert!(validate_public_http_url("https://[::1]/api", false).is_err());
    assert!(validate_public_http_url("https://93.184.216.34/", false).is_ok());
}

#[test]
fn url_canonicalization_parity() {
    let mut opts = CanonicalizeOptions::default();
    let got = canonicalize_url(
        "HTTPS://Example.COM:443/docs/page/?b=2&utm_source=x&fbclid=y&a=1#frag",
        &opts,
    )
    .unwrap();
    assert_eq!(got, "https://example.com/docs/page?a=1&b=2");

    opts.strip_www = true;
    opts.preserve_trailing_slash = true;
    let got2 = canonicalize_url("http://www.Example.org:80/dir/?ref=home&k=v", &opts).unwrap();
    assert_eq!(got2, "http://example.org/dir/?k=v");
}

#[test]
fn circuit_breaker_and_atomic_write() {
    let ticks = Arc::new(AtomicU64::new(0));
    let clock_ticks = Arc::clone(&ticks);
    let cb = CircuitBreaker::with_clock("upstream", 2, Duration::from_secs(10), 1, move || {
        Duration::from_secs(clock_ticks.load(Ordering::SeqCst))
    })
    .unwrap();

    assert!(matches!(
        cb.call(|| Err::<(), &str>("fail")),
        Err(CallError::Operation("fail"))
    ));
    assert_eq!(cb.state(), BreakerState::Closed);
    assert!(matches!(
        cb.call(|| Err::<(), &str>("fail")),
        Err(CallError::Operation("fail"))
    ));
    assert_eq!(cb.state(), BreakerState::Open);
    assert!(matches!(
        cb.call(|| Ok::<(), &str>(())),
        Err(CallError::CircuitOpen(_))
    ));

    ticks.store(10, Ordering::SeqCst);
    assert_eq!(cb.state(), BreakerState::HalfOpen);
    assert!(cb.call(|| Ok::<i32, &str>(42)).is_ok());
    assert_eq!(cb.state(), BreakerState::Closed);
    assert_eq!(cb.consecutive_failures(), 0);

    let tmp_dir = std::env::temp_dir().join(format!("norma-rust-test-{}", std::process::id()));
    let target = tmp_dir.join("nested").join("state.json");
    atomic_write_text(&target, r#"{"ok":true}"#, true).unwrap();
    assert_eq!(fs::read_to_string(&target).unwrap(), r#"{"ok":true}"#);
    let _ = fs::remove_dir_all(&tmp_dir);
}

#[test]
fn blobs_envelope_and_shared_primitives_parity() {
    // 1. Envelope golden fixtures
    let (valid, invalid) = load_fixture_cases("envelope-v1.json");
    for rec in &valid {
        let env = Envelope::from_json(rec).expect("valid envelope");
        let reparsed =
            Envelope::from_json(&JsonValue::parse(&env.to_json().to_json_string()).unwrap())
                .unwrap();
        assert_eq!(env, reparsed);
    }
    for rec in &invalid {
        assert!(matches!(
            Envelope::from_json(rec),
            Err(NormaError::Envelope(_))
        ));
    }

    // 2. CAS store idempotency + corruption detection
    let cas_dir = std::env::temp_dir().join(format!("norma-rust-cas-{}", std::process::id()));
    let _ = fs::remove_dir_all(&cas_dir);
    let store = ContentAddressedBlobStore::new(&cas_dir, true).unwrap();
    let meta1 = store.put(b"immutable norma blob", "text/plain").unwrap();
    assert!(meta1.created);
    let meta2 = store.put(b"immutable norma blob", "text/plain").unwrap();
    assert!(!meta2.created);
    assert_eq!(
        store.get(&meta1.sha256, true).unwrap(),
        b"immutable norma blob"
    );
    assert!(store.verify_all().unwrap().is_empty());

    fs::write(&meta1.path, b"corrupted").unwrap();
    assert!(matches!(
        store.get(&meta1.sha256, true),
        Err(NormaError::BlobCorruption(_))
    ));
    assert_eq!(store.verify_all().unwrap(), vec![meta1.sha256.clone()]);
    let _ = fs::remove_dir_all(&cas_dir);

    // 3. Shared cross-language behavioral parity fixture (`primitives-v1.json`)
    let raw = fs::read_to_string(fixture_path("primitives-v1.json")).unwrap();
    let root = JsonValue::parse(&raw).unwrap();
    let obj = root.as_object().unwrap();

    for case in obj["canonicalize_url"].as_array().unwrap() {
        let c = case.as_object().unwrap();
        let opts = CanonicalizeOptions {
            strip_www: c["strip_www"].as_bool().unwrap(),
            preserve_trailing_slash: c["preserve_trailing_slash"].as_bool().unwrap(),
            ..Default::default()
        };
        let got = canonicalize_url(c["input"].as_str().unwrap(), &opts).unwrap();
        assert_eq!(got, c["expected"].as_str().unwrap());
    }

    for case in obj["ssrf_guard"].as_array().unwrap() {
        let c = case.as_object().unwrap();
        let res = validate_public_http_url(
            c["url"].as_str().unwrap(),
            c["allow_http"].as_bool().unwrap(),
        );
        assert_eq!(res.is_ok(), c["allowed"].as_bool().unwrap());
    }

    for case in obj["sha256"].as_array().unwrap() {
        let c = case.as_object().unwrap();
        assert_eq!(
            sha256_text(c["input"].as_str().unwrap()),
            c["expected"].as_str().unwrap()
        );
    }

    let rrf = obj["rrf"].as_object().unwrap();
    let mut channels = BTreeMap::new();
    for (k, v) in rrf["channels"].as_object().unwrap() {
        channels.insert(
            k.clone(),
            v.as_array()
                .unwrap()
                .iter()
                .map(|x| x.as_str().unwrap().to_string())
                .collect(),
        );
    }
    let mut weights = HashMap::new();
    for (k, v) in rrf["weights"].as_object().unwrap() {
        weights.insert(k.clone(), v.as_f64().unwrap());
    }
    let hits = fuse_channels(
        &channels,
        Some(&weights),
        rrf["rrf_k"].as_i64().unwrap() as usize,
        Some(rrf["limit"].as_i64().unwrap() as usize),
    )
    .unwrap();
    let got_order: Vec<&str> = hits.iter().map(|h| h.doc_id.as_str()).collect();
    let want_order: Vec<&str> = rrf["expected_order"]
        .as_array()
        .unwrap()
        .iter()
        .map(|x| x.as_str().unwrap())
        .collect();
    assert_eq!(got_order, want_order);
    assert!((hits[0].score - rrf["expected_top_score"].as_f64().unwrap()).abs() < 1e-12);

    let ev = obj["eval_metrics"].as_object().unwrap();
    let ranked: Vec<String> = ev["ranked"]
        .as_array()
        .unwrap()
        .iter()
        .map(|x| x.as_str().unwrap().to_string())
        .collect();
    let relevant: HashSet<String> = ev["relevant"]
        .as_array()
        .unwrap()
        .iter()
        .map(|x| x.as_str().unwrap().to_string())
        .collect();
    let graded: HashMap<String, f64> = ev["graded"]
        .as_object()
        .unwrap()
        .iter()
        .map(|(k, v)| (k.clone(), v.as_f64().unwrap()))
        .collect();
    let k = ev["k"].as_i64().unwrap() as usize;
    let vals: Vec<f64> = ev["percentile_values"]
        .as_array()
        .unwrap()
        .iter()
        .map(|x| x.as_f64().unwrap())
        .collect();

    assert!(
        (recall_at_k(&ranked, &relevant, k).unwrap() - ev["recall_at_k"].as_f64().unwrap()).abs()
            < 1e-12
    );
    assert!(
        (precision_at_k(&ranked, &relevant, k).unwrap() - ev["precision_at_k"].as_f64().unwrap())
            .abs()
            < 1e-12
    );
    assert!(
        (hit_rate_at_k(&ranked, &relevant, k).unwrap() - ev["hit_rate_at_k"].as_f64().unwrap())
            .abs()
            < 1e-12
    );
    assert!(
        (reciprocal_rank(&ranked, &relevant, Some(k)).unwrap() - ev["mrr_at_k"].as_f64().unwrap())
            .abs()
            < 1e-12
    );
    assert!(
        (ndcg_at_k_binary(&ranked, &relevant, k).unwrap()
            - ev["ndcg_binary_at_k"].as_f64().unwrap())
        .abs()
            < 1e-12
    );
    assert!(
        (ndcg_at_k(&ranked, &graded, k).unwrap() - ev["ndcg_graded_at_k"].as_f64().unwrap()).abs()
            < 1e-12
    );
    assert!((percentile(&vals, 50.0).unwrap() - ev["p50"].as_f64().unwrap()).abs() < 1e-12);
    assert!((percentile(&vals, 95.0).unwrap() - ev["p95"].as_f64().unwrap()).abs() < 1e-12);
}

#[test]
fn version_matches_repo_root() {
    let root_version = fs::read_to_string(
        PathBuf::from(env!("CARGO_MANIFEST_DIR"))
            .join("..")
            .join("..")
            .join("..")
            .join("VERSION"),
    )
    .expect("root VERSION must exist");
    assert_eq!(norma_core::VERSION, root_version.trim());
}
