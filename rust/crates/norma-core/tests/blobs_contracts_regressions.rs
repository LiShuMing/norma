//! Regression tests for Domain 2 (Blobs, Envelope, JSON parser, Contracts).

use std::collections::BTreeMap;
use std::fs;
use std::os::unix::fs::symlink;
use std::path::PathBuf;
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::Arc;
use std::thread;
use std::time::Instant;

use norma_core::blobs::{sha256_bytes, sha256_text, ContentAddressedBlobStore, Envelope};
use norma_core::contracts::{RecallRecord, SyncWatermark, UsageRecord, VectorGeneration};
use norma_core::json::JsonValue;
use norma_core::NormaError;

static TEST_DIR_SEQ: AtomicU64 = AtomicU64::new(0);

fn unique_temp_dir(tag: &str) -> PathBuf {
    let seq = TEST_DIR_SEQ.fetch_add(1, Ordering::Relaxed);
    let dir = std::env::temp_dir().join(format!("norma-reg-{tag}-{}-{seq}", std::process::id()));
    let _ = fs::remove_dir_all(&dir);
    fs::create_dir_all(&dir).expect("create temp dir");
    dir
}

#[test]
fn bug9_and_bug39_blob_store_healing_obstructions_and_list_hashes() {
    let dir = unique_temp_dir("blobs");
    let store = ContentAddressedBlobStore::new(&dir, true).unwrap();
    let payload = b"immutable norma evidence payload";
    let meta1 = store.put(payload, "application/octet-stream").unwrap();
    assert!(meta1.created);

    // Corrupt on-disk blob and verify re-put heals it atomically.
    fs::write(&meta1.path, b"CORRUPTED").unwrap();
    assert_eq!(store.verify_all().unwrap(), vec![meta1.sha256.clone()]);
    let meta2 = store.put(payload, "application/octet-stream").unwrap();
    assert!(meta2.created);
    assert_eq!(store.get(&meta1.sha256, true).unwrap(), payload);
    assert!(store.verify_all().unwrap().is_empty());

    // Directory obstruction fails closed.
    let ob_payload = b"obstructed payload";
    let ob_digest = sha256_bytes(ob_payload);
    let dir_dest = store.path_for(&ob_digest).unwrap();
    fs::create_dir_all(&dir_dest).unwrap();
    assert!(!store.exists(&ob_digest).unwrap());
    assert!(matches!(
        store.put(ob_payload, ""),
        Err(NormaError::BlobCorruption(_))
    ));

    // Dangling symlink obstruction fails closed and does not break list_hashes/verify_all.
    let sym_payload = b"dangling symlink payload";
    let sym_digest = sha256_bytes(sym_payload);
    let sym_dest = store.path_for(&sym_digest).unwrap();
    fs::create_dir_all(sym_dest.parent().unwrap()).unwrap();
    symlink("/nonexistent/target", &sym_dest).unwrap();
    assert!(!store.exists(&sym_digest).unwrap());
    assert!(matches!(
        store.put(sym_payload, ""),
        Err(NormaError::BlobCorruption(_))
    ));

    // Bug 39: misplaced shard, trailing newline, and uppercase hex filenames are ignored.
    let objects = dir.join("objects");
    fs::create_dir_all(objects.join("aa")).unwrap();
    fs::write(
        objects.join("aa").join(format!("bb{}", "0".repeat(62))),
        b"stray",
    )
    .unwrap();
    fs::write(
        objects
            .join(&meta1.sha256[..2])
            .join(format!("{}\n", meta1.sha256)),
        b"newline",
    )
    .unwrap();
    fs::write(
        objects
            .join(&meta1.sha256[..2])
            .join(meta1.sha256.to_ascii_uppercase()),
        b"upper",
    )
    .unwrap();

    assert_eq!(store.list_hashes().unwrap(), vec![meta1.sha256.clone()]);
    assert!(store.verify_all().unwrap().is_empty());

    let _ = fs::remove_dir_all(&dir);
}

#[test]
fn bug10_blob_store_concurrent_and_orphan_staging_no_eexist() {
    let dir = unique_temp_dir("staging");
    let store = Arc::new(ContentAddressedBlobStore::new(&dir, false).unwrap());

    // Pre-create legacy deterministic orphan filenames in shard directories.
    let pid = std::process::id();
    for shard_byte in 0u8..=255 {
        let shard = format!("{shard_byte:02x}");
        let shard_dir = dir.join("objects").join(shard);
        fs::create_dir_all(&shard_dir).unwrap();
        let _ = fs::write(shard_dir.join(format!(".blob-{pid}-0")), b"orphan");
    }

    let mut handles = Vec::new();
    for t in 0..8 {
        let s = Arc::clone(&store);
        handles.push(thread::spawn(move || {
            for i in 0..16 {
                let data = format!("worker-{t}-item-{i}").into_bytes();
                let meta = s.put(&data, "text/plain").expect("put must not collide");
                assert_eq!(s.get(&meta.sha256, true).unwrap(), data);
            }
        }));
    }
    for h in handles {
        h.join().unwrap();
    }
    assert_eq!(store.list_hashes().unwrap().len(), 128);
    assert!(store.verify_all().unwrap().is_empty());

    let _ = fs::remove_dir_all(&dir);
}

#[test]
fn bug35_json_surrogates_linear_time_int64_grammar_and_depth_limit() {
    // 1. Valid UTF-16 surrogate pair decodes to U+1F600; lone surrogates fail closed.
    let parsed = JsonValue::parse(r#""\uD83D\uDE00""#).unwrap();
    assert_eq!(parsed.as_str(), Some("😀"));
    assert!(matches!(
        JsonValue::parse(r#""\uD83D""#),
        Err(NormaError::ContractValidation(_))
    ));
    assert!(matches!(
        JsonValue::parse(r#""\uDE00""#),
        Err(NormaError::ContractValidation(_))
    ));
    assert!(matches!(
        JsonValue::parse(r#""\uD83D\u0041""#),
        Err(NormaError::ContractValidation(_))
    ));

    // 2. O(N) string parsing on 262 KiB string completes rapidly (< 500 ms even in debug).
    let big = format!("\"{}\"", "a".repeat(262_144));
    let t0 = Instant::now();
    let big_val = JsonValue::parse(&big).unwrap();
    let elapsed = t0.elapsed();
    assert_eq!(big_val.as_str().unwrap().len(), 262_144);
    assert!(
        elapsed.as_millis() < 500,
        "262 KiB string parse took too long: {elapsed:?}"
    );

    // 3. Exact 64-bit integer > 2^53 round-trips losslessly.
    let big_int = JsonValue::parse("9007199254740993").unwrap();
    assert_eq!(big_int.as_i64(), Some(9_007_199_254_740_993));
    assert_eq!(big_int.try_to_json_string().unwrap(), "9007199254740993");

    // 4. Oversized integers > i64::MAX / < i64::MIN do NOT saturate in as_i64().
    let pos_overflow = JsonValue::parse("100000000000000000000").unwrap();
    assert_eq!(pos_overflow.as_i64(), None);
    assert_ne!(pos_overflow.to_json_string(), i64::MAX.to_string());
    let neg_overflow = JsonValue::parse("-100000000000000000000").unwrap();
    assert_eq!(neg_overflow.as_i64(), None);
    assert_ne!(neg_overflow.to_json_string(), i64::MIN.to_string());

    // 5. Illegal RFC 8259 numbers rejected; non-finite floats rejected by try_to_json_string & Envelope.
    for bad_num in ["01", "-01", "1.", "1e", "1e+", "-", ".5"] {
        assert!(
            matches!(
                JsonValue::parse(bad_num),
                Err(NormaError::ContractValidation(_))
            ),
            "expected error for {bad_num}"
        );
    }
    let nan_val = JsonValue::Number(f64::NAN, false);
    assert!(matches!(
        nan_val.try_to_json_string(),
        Err(NormaError::ContractValidation(_))
    ));
    assert_eq!(nan_val.to_json_string(), "null");
    assert!(matches!(
        Envelope::new(
            "metric",
            JsonValue::Number(f64::NAN, false),
            "norma",
            BTreeMap::new(),
            "2026-01-15T12:00:00Z",
        ),
        Err(NormaError::Envelope(_))
    ));

    // 6. Deeply nested arrays and objects fail closed without stack overflow.
    let deep_arr = format!("{}{}", "[".repeat(10_000), "]".repeat(10_000));
    assert!(matches!(
        JsonValue::parse(&deep_arr),
        Err(NormaError::ContractValidation(_))
    ));
    let deep_obj = format!(
        "{}{}",
        "{\"a\":".repeat(10_000),
        "0".to_string() + &"}".repeat(10_000)
    );
    assert!(matches!(
        JsonValue::parse(&deep_obj),
        Err(NormaError::ContractValidation(_))
    ));
}

#[test]
fn bug26_and_bug36_envelope_and_contract_parity() {
    // Envelope with surrogate pair and 64-bit int > 2^53 verifies cleanly.
    let payload_json = r#"{"id":9007199254740993,"msg":"\uD83D\uDE00"}"#;
    let parsed_payload = JsonValue::parse(payload_json).unwrap();
    let expected_sha = sha256_text(r#"{"id":9007199254740993,"msg":"😀"}"#);
    let env_raw = format!(
        r#"{{"schema_version":1,"kind":"ids","producer":"py","created_at":"2026-01-15T12:00:00.000Z","provenance":{{}},"payload_sha256":"{expected_sha}","payload":{payload_json}}}"#
    );
    let env = Envelope::from_json(&JsonValue::parse(&env_raw).unwrap()).unwrap();
    assert_eq!(env.payload, parsed_payload);

    // Whole float 1.0 hashes identically to 1.
    let whole_float_sha = sha256_text(r#"{"hit_rate_at_k":1}"#);
    let float_env_raw = format!(
        r#"{{"schema_version":1,"kind":"eval","producer":"py","created_at":"2026-01-15T12:00:00.000Z","provenance":{{}},"payload_sha256":"{whole_float_sha}","payload":{{"hit_rate_at_k":1.0}}}}"#
    );
    Envelope::from_json(&JsonValue::parse(&float_env_raw).unwrap()).unwrap();

    // SyncWatermark preserves exact rows_synced > 2^53 and rejects overflow.
    let wm_json = JsonValue::parse(
        r#"{"schema_version":1,"stream_id":"s1","cursor":"c1","rows_synced":9007199254740993,"updated_at":"2026-01-15T12:00:00Z"}"#,
    )
    .unwrap();
    let wm = SyncWatermark::from_json(&wm_json).unwrap();
    assert_eq!(wm.rows_synced, 9_007_199_254_740_993);
    let reparsed_wm =
        SyncWatermark::from_json(&JsonValue::parse(&wm.to_json().to_json_string()).unwrap())
            .unwrap();
    assert_eq!(reparsed_wm.rows_synced, 9_007_199_254_740_993);

    let overflow_wm = JsonValue::parse(
        r#"{"schema_version":1,"stream_id":"s1","cursor":"c1","rows_synced":99999999999999999999,"updated_at":"2026-01-15T12:00:00Z"}"#,
    )
    .unwrap();
    assert!(matches!(
        SyncWatermark::from_json(&overflow_wm),
        Err(NormaError::ContractValidation(_))
    ));

    // Reject empty optional minLength:1 fields on RecallRecord and UsageRecord.
    let bad_recall = JsonValue::parse(
        r#"{"schema_version":1,"record_id":"r1","tenant_id":"","namespace":"notes","content":"c","evidence_refs":["doc:1"],"created_at":"2026-01-15T10:00:00Z","updated_at":"2026-01-15T10:00:00Z"}"#,
    )
    .unwrap();
    assert!(matches!(
        RecallRecord::from_json(&bad_recall),
        Err(NormaError::ContractValidation(_))
    ));

    let bad_usage = JsonValue::parse(
        r#"{"schema_version":1,"usage_id":"u1","namespace":"","provider":"p","model":"m","operation":"chat","input_tokens":1,"output_tokens":1,"latency_ms":1.0,"created_at":"2026-01-15T11:00:00Z"}"#,
    )
    .unwrap();
    assert!(matches!(
        UsageRecord::from_json(&bad_usage),
        Err(NormaError::ContractValidation(_))
    ));

    // Reject invalid RFC 3339 date-time and empty activated_at; accept empty chunker_version.
    let ok_vg = JsonValue::parse(
        r#"{"schema_version":1,"generation_id":"g1","namespace":"docs","model_id":"m1","dimension":128,"metric":"cosine","chunker_version":"","status":"active","created_at":"2026-01-15T08:00:00Z","activated_at":null}"#,
    )
    .unwrap();
    assert_eq!(
        VectorGeneration::from_json(&ok_vg).unwrap().chunker_version,
        ""
    );

    let bad_vg_date = JsonValue::parse(
        r#"{"schema_version":1,"generation_id":"g1","namespace":"docs","model_id":"m1","dimension":128,"metric":"cosine","status":"active","created_at":"not-a-date"}"#,
    )
    .unwrap();
    assert!(matches!(
        VectorGeneration::from_json(&bad_vg_date),
        Err(NormaError::ContractValidation(_))
    ));

    let bad_vg_act = JsonValue::parse(
        r#"{"schema_version":1,"generation_id":"g1","namespace":"docs","model_id":"m1","dimension":128,"metric":"cosine","status":"active","created_at":"2026-01-15T08:00:00Z","activated_at":""}"#,
    )
    .unwrap();
    assert!(matches!(
        VectorGeneration::from_json(&bad_vg_act),
        Err(NormaError::ContractValidation(_))
    ));
}
