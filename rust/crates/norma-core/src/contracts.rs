//! Strongly typed cross-language contract models matching `contracts/*-v1.schema.json`.

use std::collections::BTreeMap;

use crate::error::{NormaError, Result};
use crate::json::JsonValue;

/// Upper dimension limit enforced by `vector-generation-v1`.
pub const MAX_VECTOR_DIMENSION: i64 = 16384;

fn parse_ascii_digits(bytes: &[u8]) -> Option<u32> {
    let mut acc: u32 = 0;
    for &b in bytes {
        if !b.is_ascii_digit() {
            return None;
        }
        acc = acc * 10 + u32::from(b - b'0');
    }
    Some(acc)
}

/// Validate strict RFC 3339 `date-time` string (`YYYY-MM-DD[Tt]HH:MM:SS(.frac)?([Zz]|[+-]HH:MM)`).
pub(crate) fn is_valid_rfc3339(value: &str) -> bool {
    let b = value.as_bytes();
    if b.len() < 20 {
        return false;
    }
    if b[4] != b'-'
        || b[7] != b'-'
        || !matches!(b[10], b'T' | b't')
        || b[13] != b':'
        || b[16] != b':'
    {
        return false;
    }
    let (Some(year), Some(month), Some(day), Some(hour), Some(minute), Some(second)) = (
        parse_ascii_digits(&b[0..4]),
        parse_ascii_digits(&b[5..7]),
        parse_ascii_digits(&b[8..10]),
        parse_ascii_digits(&b[11..13]),
        parse_ascii_digits(&b[14..16]),
        parse_ascii_digits(&b[17..19]),
    ) else {
        return false;
    };
    if !(1..=12).contains(&month) || hour > 23 || minute > 59 || second > 59 {
        return false;
    }
    let is_leap = (year % 4 == 0 && year % 100 != 0) || (year % 400 == 0);
    let max_day = match month {
        1 | 3 | 5 | 7 | 8 | 10 | 12 => 31,
        4 | 6 | 9 | 11 => 30,
        2 => {
            if is_leap {
                29
            } else {
                28
            }
        }
        _ => return false,
    };
    if day < 1 || day > max_day {
        return false;
    }
    let mut idx = 19;
    if idx < b.len() && b[idx] == b'.' {
        idx += 1;
        let frac_start = idx;
        while idx < b.len() && b[idx].is_ascii_digit() {
            idx += 1;
        }
        if idx == frac_start {
            return false;
        }
    }
    if idx >= b.len() {
        return false;
    }
    match b[idx] {
        b'Z' | b'z' => idx + 1 == b.len(),
        b'+' | b'-' => {
            if idx + 6 != b.len() || b[idx + 3] != b':' {
                return false;
            }
            let (Some(oh), Some(om)) = (
                parse_ascii_digits(&b[idx + 1..idx + 3]),
                parse_ascii_digits(&b[idx + 4..idx + 6]),
            ) else {
                return false;
            };
            oh <= 23 && om <= 59
        }
        _ => false,
    }
}

fn reject_unknown_fields(obj: &BTreeMap<String, JsonValue>, allowed: &[&str]) -> Result<()> {
    for key in obj.keys() {
        if !allowed.contains(&key.as_str()) {
            return Err(NormaError::ContractValidation(format!(
                "unknown contract field '{key}'"
            )));
        }
    }
    Ok(())
}

fn req_str(obj: &BTreeMap<String, JsonValue>, key: &str) -> Result<String> {
    obj.get(key)
        .and_then(JsonValue::as_str)
        .map(ToString::to_string)
        .ok_or_else(|| NormaError::ContractValidation(format!("missing string field '{key}'")))
}

fn opt_str_default(obj: &BTreeMap<String, JsonValue>, key: &str, default: &str) -> Result<String> {
    match obj.get(key) {
        None => Ok(default.to_string()),
        Some(v) => v
            .as_str()
            .map(ToString::to_string)
            .ok_or_else(|| NormaError::ContractValidation(format!("field '{key}' must be string"))),
    }
}

fn opt_non_empty_str_default(
    obj: &BTreeMap<String, JsonValue>,
    key: &str,
    default: &str,
) -> Result<String> {
    let val = opt_str_default(obj, key, default)?;
    if val.trim().is_empty() {
        return Err(NormaError::ContractValidation(format!(
            "field '{key}' must be non-empty"
        )));
    }
    Ok(val)
}

fn opt_nullable_str(obj: &BTreeMap<String, JsonValue>, key: &str) -> Result<Option<String>> {
    match obj.get(key) {
        None | Some(JsonValue::Null) => Ok(None),
        Some(v) => v.as_str().map(|s| Some(s.to_string())).ok_or_else(|| {
            NormaError::ContractValidation(format!("field '{key}' must be string or null"))
        }),
    }
}

fn req_i64(obj: &BTreeMap<String, JsonValue>, key: &str) -> Result<i64> {
    obj.get(key)
        .and_then(JsonValue::as_i64)
        .ok_or_else(|| NormaError::ContractValidation(format!("missing integer field '{key}'")))
}

fn opt_i64_default(obj: &BTreeMap<String, JsonValue>, key: &str, default: i64) -> Result<i64> {
    match obj.get(key) {
        None => Ok(default),
        Some(v) => v.as_i64().ok_or_else(|| {
            NormaError::ContractValidation(format!("field '{key}' must be integer"))
        }),
    }
}

fn req_f64(obj: &BTreeMap<String, JsonValue>, key: &str) -> Result<f64> {
    obj.get(key)
        .and_then(JsonValue::as_f64)
        .ok_or_else(|| NormaError::ContractValidation(format!("missing number field '{key}'")))
}

fn opt_f64_default(obj: &BTreeMap<String, JsonValue>, key: &str, default: f64) -> Result<f64> {
    match obj.get(key) {
        None => Ok(default),
        Some(v) => v
            .as_f64()
            .ok_or_else(|| NormaError::ContractValidation(format!("field '{key}' must be number"))),
    }
}

fn opt_bool_default(obj: &BTreeMap<String, JsonValue>, key: &str, default: bool) -> Result<bool> {
    match obj.get(key) {
        None => Ok(default),
        Some(v) => v.as_bool().ok_or_else(|| {
            NormaError::ContractValidation(format!("field '{key}' must be boolean"))
        }),
    }
}

fn opt_object(obj: &BTreeMap<String, JsonValue>, key: &str) -> Result<BTreeMap<String, JsonValue>> {
    match obj.get(key) {
        None => Ok(BTreeMap::new()),
        Some(JsonValue::Object(map)) => Ok(map.clone()),
        Some(_) => Err(NormaError::ContractValidation(format!(
            "field '{key}' must be object"
        ))),
    }
}

/// Versioned vector index generation matching `contracts/vector-generation-v1.schema.json`.
#[derive(Debug, Clone, PartialEq)]
pub struct VectorGeneration {
    /// Contract schema version (`1`).
    pub schema_version: i64,
    /// Unique generation identifier.
    pub generation_id: String,
    /// Multi-tenant isolation identifier.
    pub tenant_id: String,
    /// Logical namespace.
    pub namespace: String,
    /// Embedding model identifier.
    pub model_id: String,
    /// Vector dimension (`1..=16384`).
    pub dimension: i64,
    /// Similarity metric (`cosine`, `dot`, or `l2`).
    pub metric: String,
    /// Chunker version tag.
    pub chunker_version: String,
    /// Generation lifecycle status (`building`, `active`, `retired`, `failed`).
    pub status: String,
    /// Indexed vector count.
    pub vector_count: i64,
    /// RFC 3339 creation timestamp.
    pub created_at: String,
    /// Optional RFC 3339 activation timestamp.
    pub activated_at: Option<String>,
    /// Origin machine identifier.
    pub source_machine_id: String,
}

impl VectorGeneration {
    /// Validate invariants against `vector-generation-v1`.
    pub fn validate(&self) -> Result<()> {
        if self.schema_version != 1 {
            return Err(NormaError::ContractValidation(
                "schema_version must be 1".to_string(),
            ));
        }
        if self.generation_id.trim().is_empty()
            || self.tenant_id.trim().is_empty()
            || self.namespace.trim().is_empty()
            || self.model_id.trim().is_empty()
            || self.source_machine_id.trim().is_empty()
        {
            return Err(NormaError::ContractValidation(
                "required string fields must be non-empty".to_string(),
            ));
        }
        if !is_valid_rfc3339(&self.created_at) {
            return Err(NormaError::ContractValidation(
                "created_at must be a valid RFC 3339 date-time".to_string(),
            ));
        }
        if let Some(ts) = &self.activated_at {
            if !is_valid_rfc3339(ts) {
                return Err(NormaError::ContractValidation(
                    "activated_at must be a valid RFC 3339 date-time".to_string(),
                ));
            }
        }
        if !(1..=MAX_VECTOR_DIMENSION).contains(&self.dimension) {
            return Err(NormaError::ContractValidation(format!(
                "dimension must be in 1..={MAX_VECTOR_DIMENSION}"
            )));
        }
        if !matches!(self.metric.as_str(), "cosine" | "dot" | "l2") {
            return Err(NormaError::ContractValidation(format!(
                "unsupported metric '{}'",
                self.metric
            )));
        }
        if !matches!(
            self.status.as_str(),
            "building" | "active" | "retired" | "failed"
        ) {
            return Err(NormaError::ContractValidation(format!(
                "unsupported status '{}'",
                self.status
            )));
        }
        if self.vector_count < 0 {
            return Err(NormaError::ContractValidation(
                "vector_count must be >= 0".to_string(),
            ));
        }
        Ok(())
    }

    /// Parse and strictly validate from a [`JsonValue`].
    pub fn from_json(value: &JsonValue) -> Result<Self> {
        let obj = value
            .as_object()
            .ok_or_else(|| NormaError::ContractValidation("expected JSON object".to_string()))?;
        reject_unknown_fields(
            obj,
            &[
                "schema_version",
                "generation_id",
                "tenant_id",
                "namespace",
                "model_id",
                "dimension",
                "metric",
                "chunker_version",
                "status",
                "vector_count",
                "created_at",
                "activated_at",
                "source_machine_id",
            ],
        )?;
        let record = Self {
            schema_version: req_i64(obj, "schema_version")?,
            generation_id: req_str(obj, "generation_id")?,
            tenant_id: opt_non_empty_str_default(obj, "tenant_id", "default")?,
            namespace: req_str(obj, "namespace")?,
            model_id: req_str(obj, "model_id")?,
            dimension: req_i64(obj, "dimension")?,
            metric: req_str(obj, "metric")?,
            chunker_version: opt_str_default(obj, "chunker_version", "v1")?,
            status: req_str(obj, "status")?,
            vector_count: opt_i64_default(obj, "vector_count", 0)?,
            created_at: req_str(obj, "created_at")?,
            activated_at: opt_nullable_str(obj, "activated_at")?,
            source_machine_id: opt_non_empty_str_default(obj, "source_machine_id", "local")?,
        };
        record.validate()?;
        Ok(record)
    }

    /// Convert into a contract-compliant [`JsonValue`].
    pub fn to_json(&self) -> JsonValue {
        let mut map = BTreeMap::new();
        map.insert("schema_version".into(), JsonValue::Int(self.schema_version));
        map.insert(
            "generation_id".into(),
            JsonValue::String(self.generation_id.clone()),
        );
        map.insert(
            "tenant_id".into(),
            JsonValue::String(self.tenant_id.clone()),
        );
        map.insert(
            "namespace".into(),
            JsonValue::String(self.namespace.clone()),
        );
        map.insert("model_id".into(), JsonValue::String(self.model_id.clone()));
        map.insert("dimension".into(), JsonValue::Int(self.dimension));
        map.insert("metric".into(), JsonValue::String(self.metric.clone()));
        map.insert(
            "chunker_version".into(),
            JsonValue::String(self.chunker_version.clone()),
        );
        map.insert("status".into(), JsonValue::String(self.status.clone()));
        map.insert("vector_count".into(), JsonValue::Int(self.vector_count));
        map.insert(
            "created_at".into(),
            JsonValue::String(self.created_at.clone()),
        );
        map.insert(
            "activated_at".into(),
            match &self.activated_at {
                Some(ts) => JsonValue::String(ts.clone()),
                None => JsonValue::Null,
            },
        );
        map.insert(
            "source_machine_id".into(),
            JsonValue::String(self.source_machine_id.clone()),
        );
        JsonValue::Object(map)
    }
}

/// Provenance-bound memory record matching `contracts/recall-record-v1.schema.json`.
#[derive(Debug, Clone, PartialEq)]
pub struct RecallRecord {
    /// Contract schema version (`1`).
    pub schema_version: i64,
    /// Unique record identifier.
    pub record_id: String,
    /// Multi-tenant identifier.
    pub tenant_id: String,
    /// Logical namespace.
    pub namespace: String,
    /// Record kind (default `"fact"`).
    pub kind: String,
    /// Memory text content.
    pub content: String,
    /// Provenance references supporting `content`.
    pub evidence_refs: Vec<String>,
    /// Confidence score in `[0.0, 1.0]`.
    pub confidence: f64,
    /// Arbitrary metadata object.
    pub metadata: BTreeMap<String, JsonValue>,
    /// Soft-delete tombstone flag.
    pub tombstone: bool,
    /// Record origin label.
    pub origin: String,
    /// Source machine identifier.
    pub source_machine_id: String,
    /// Creation timestamp.
    pub created_at: String,
    /// Update timestamp.
    pub updated_at: String,
}

impl RecallRecord {
    /// Validate invariants against `recall-record-v1`.
    pub fn validate(&self) -> Result<()> {
        if self.schema_version != 1 {
            return Err(NormaError::ContractValidation(
                "schema_version must be 1".to_string(),
            ));
        }
        if self.record_id.trim().is_empty()
            || self.tenant_id.trim().is_empty()
            || self.namespace.trim().is_empty()
            || self.kind.trim().is_empty()
            || self.content.trim().is_empty()
            || self.origin.trim().is_empty()
            || self.source_machine_id.trim().is_empty()
        {
            return Err(NormaError::ContractValidation(
                "required string fields must be non-empty".to_string(),
            ));
        }
        if !is_valid_rfc3339(&self.created_at) || !is_valid_rfc3339(&self.updated_at) {
            return Err(NormaError::ContractValidation(
                "created_at and updated_at must be valid RFC 3339 date-times".to_string(),
            ));
        }
        if self.evidence_refs.iter().any(String::is_empty) {
            return Err(NormaError::ContractValidation(
                "evidence_refs items must be non-empty".to_string(),
            ));
        }
        if !self.confidence.is_finite() || !(0.0..=1.0).contains(&self.confidence) {
            return Err(NormaError::ContractValidation(
                "confidence must be in [0.0, 1.0]".to_string(),
            ));
        }
        Ok(())
    }

    /// Parse and strictly validate from a [`JsonValue`].
    pub fn from_json(value: &JsonValue) -> Result<Self> {
        let obj = value
            .as_object()
            .ok_or_else(|| NormaError::ContractValidation("expected JSON object".to_string()))?;
        reject_unknown_fields(
            obj,
            &[
                "schema_version",
                "record_id",
                "tenant_id",
                "namespace",
                "kind",
                "content",
                "evidence_refs",
                "confidence",
                "metadata",
                "tombstone",
                "origin",
                "source_machine_id",
                "created_at",
                "updated_at",
            ],
        )?;
        let refs_arr = obj
            .get("evidence_refs")
            .and_then(JsonValue::as_array)
            .ok_or_else(|| {
                NormaError::ContractValidation("missing array field 'evidence_refs'".to_string())
            })?;
        let mut evidence_refs = Vec::with_capacity(refs_arr.len());
        for item in refs_arr {
            let s = item.as_str().ok_or_else(|| {
                NormaError::ContractValidation("evidence_refs must contain strings".to_string())
            })?;
            evidence_refs.push(s.to_string());
        }
        let record = Self {
            schema_version: req_i64(obj, "schema_version")?,
            record_id: req_str(obj, "record_id")?,
            tenant_id: opt_non_empty_str_default(obj, "tenant_id", "default")?,
            namespace: req_str(obj, "namespace")?,
            kind: opt_non_empty_str_default(obj, "kind", "fact")?,
            content: req_str(obj, "content")?,
            evidence_refs,
            confidence: opt_f64_default(obj, "confidence", 1.0)?,
            metadata: opt_object(obj, "metadata")?,
            tombstone: opt_bool_default(obj, "tombstone", false)?,
            origin: opt_non_empty_str_default(obj, "origin", "local")?,
            source_machine_id: opt_non_empty_str_default(obj, "source_machine_id", "local")?,
            created_at: req_str(obj, "created_at")?,
            updated_at: req_str(obj, "updated_at")?,
        };
        record.validate()?;
        Ok(record)
    }

    /// Convert into a contract-compliant [`JsonValue`].
    pub fn to_json(&self) -> JsonValue {
        let mut map = BTreeMap::new();
        map.insert("schema_version".into(), JsonValue::Int(self.schema_version));
        map.insert(
            "record_id".into(),
            JsonValue::String(self.record_id.clone()),
        );
        map.insert(
            "tenant_id".into(),
            JsonValue::String(self.tenant_id.clone()),
        );
        map.insert(
            "namespace".into(),
            JsonValue::String(self.namespace.clone()),
        );
        map.insert("kind".into(), JsonValue::String(self.kind.clone()));
        map.insert("content".into(), JsonValue::String(self.content.clone()));
        map.insert(
            "evidence_refs".into(),
            JsonValue::Array(
                self.evidence_refs
                    .iter()
                    .map(|s| JsonValue::String(s.clone()))
                    .collect(),
            ),
        );
        map.insert(
            "confidence".into(),
            JsonValue::Number(self.confidence, false),
        );
        map.insert("metadata".into(), JsonValue::Object(self.metadata.clone()));
        map.insert("tombstone".into(), JsonValue::Bool(self.tombstone));
        map.insert("origin".into(), JsonValue::String(self.origin.clone()));
        map.insert(
            "source_machine_id".into(),
            JsonValue::String(self.source_machine_id.clone()),
        );
        map.insert(
            "created_at".into(),
            JsonValue::String(self.created_at.clone()),
        );
        map.insert(
            "updated_at".into(),
            JsonValue::String(self.updated_at.clone()),
        );
        JsonValue::Object(map)
    }
}

/// LLM / embedding telemetry record matching `contracts/llm-usage-v1.schema.json`.
#[derive(Debug, Clone, PartialEq)]
pub struct UsageRecord {
    /// Contract schema version (`1`).
    pub schema_version: i64,
    /// Unique usage record identifier.
    pub usage_id: String,
    /// Multi-tenant identifier.
    pub tenant_id: String,
    /// Logical namespace.
    pub namespace: String,
    /// Provider name.
    pub provider: String,
    /// Model name.
    pub model: String,
    /// Operation type (`chat`, `embedding`, `rerank`, `tool`).
    pub operation: String,
    /// Prompt / input token count.
    pub input_tokens: i64,
    /// Completion / output token count.
    pub output_tokens: i64,
    /// Cached prompt token count.
    pub cached_input_tokens: i64,
    /// Estimated cost in USD.
    pub cost_usd: f64,
    /// End-to-end call latency in milliseconds.
    pub latency_ms: f64,
    /// Whether the response was served from cache.
    pub cache_hit: bool,
    /// Outcome status (`ok` or `error`).
    pub status: String,
    /// Optional trace identifier.
    pub trace_id: Option<String>,
    /// Creation timestamp.
    pub created_at: String,
}

impl UsageRecord {
    /// Validate invariants against `llm-usage-v1`.
    pub fn validate(&self) -> Result<()> {
        if self.schema_version != 1 {
            return Err(NormaError::ContractValidation(
                "schema_version must be 1".to_string(),
            ));
        }
        if self.usage_id.trim().is_empty()
            || self.tenant_id.trim().is_empty()
            || self.namespace.trim().is_empty()
            || self.provider.trim().is_empty()
            || self.model.trim().is_empty()
        {
            return Err(NormaError::ContractValidation(
                "required string fields must be non-empty".to_string(),
            ));
        }
        if !is_valid_rfc3339(&self.created_at) {
            return Err(NormaError::ContractValidation(
                "created_at must be a valid RFC 3339 date-time".to_string(),
            ));
        }
        if !matches!(
            self.operation.as_str(),
            "chat" | "embedding" | "rerank" | "tool"
        ) {
            return Err(NormaError::ContractValidation(format!(
                "unsupported operation '{}'",
                self.operation
            )));
        }
        if self.input_tokens < 0 || self.output_tokens < 0 || self.cached_input_tokens < 0 {
            return Err(NormaError::ContractValidation(
                "token counts must be >= 0".to_string(),
            ));
        }
        if !self.cost_usd.is_finite() || self.cost_usd < 0.0 {
            return Err(NormaError::ContractValidation(
                "cost_usd must be finite and >= 0".to_string(),
            ));
        }
        if !self.latency_ms.is_finite() || self.latency_ms < 0.0 {
            return Err(NormaError::ContractValidation(
                "latency_ms must be finite and >= 0".to_string(),
            ));
        }
        if !matches!(self.status.as_str(), "ok" | "error") {
            return Err(NormaError::ContractValidation(format!(
                "unsupported status '{}'",
                self.status
            )));
        }
        Ok(())
    }

    /// Parse and strictly validate from a [`JsonValue`].
    pub fn from_json(value: &JsonValue) -> Result<Self> {
        let obj = value
            .as_object()
            .ok_or_else(|| NormaError::ContractValidation("expected JSON object".to_string()))?;
        reject_unknown_fields(
            obj,
            &[
                "schema_version",
                "usage_id",
                "tenant_id",
                "namespace",
                "provider",
                "model",
                "operation",
                "input_tokens",
                "output_tokens",
                "cached_input_tokens",
                "cost_usd",
                "latency_ms",
                "cache_hit",
                "status",
                "trace_id",
                "created_at",
            ],
        )?;
        let record = Self {
            schema_version: req_i64(obj, "schema_version")?,
            usage_id: req_str(obj, "usage_id")?,
            tenant_id: opt_non_empty_str_default(obj, "tenant_id", "default")?,
            namespace: opt_non_empty_str_default(obj, "namespace", "default")?,
            provider: req_str(obj, "provider")?,
            model: req_str(obj, "model")?,
            operation: req_str(obj, "operation")?,
            input_tokens: req_i64(obj, "input_tokens")?,
            output_tokens: req_i64(obj, "output_tokens")?,
            cached_input_tokens: opt_i64_default(obj, "cached_input_tokens", 0)?,
            cost_usd: opt_f64_default(obj, "cost_usd", 0.0)?,
            latency_ms: req_f64(obj, "latency_ms")?,
            cache_hit: opt_bool_default(obj, "cache_hit", false)?,
            status: opt_non_empty_str_default(obj, "status", "ok")?,
            trace_id: opt_nullable_str(obj, "trace_id")?,
            created_at: req_str(obj, "created_at")?,
        };
        record.validate()?;
        Ok(record)
    }

    /// Convert into a contract-compliant [`JsonValue`].
    pub fn to_json(&self) -> JsonValue {
        let mut map = BTreeMap::new();
        map.insert("schema_version".into(), JsonValue::Int(self.schema_version));
        map.insert("usage_id".into(), JsonValue::String(self.usage_id.clone()));
        map.insert(
            "tenant_id".into(),
            JsonValue::String(self.tenant_id.clone()),
        );
        map.insert(
            "namespace".into(),
            JsonValue::String(self.namespace.clone()),
        );
        map.insert("provider".into(), JsonValue::String(self.provider.clone()));
        map.insert("model".into(), JsonValue::String(self.model.clone()));
        map.insert(
            "operation".into(),
            JsonValue::String(self.operation.clone()),
        );
        map.insert("input_tokens".into(), JsonValue::Int(self.input_tokens));
        map.insert("output_tokens".into(), JsonValue::Int(self.output_tokens));
        map.insert(
            "cached_input_tokens".into(),
            JsonValue::Int(self.cached_input_tokens),
        );
        map.insert("cost_usd".into(), JsonValue::Number(self.cost_usd, false));
        map.insert(
            "latency_ms".into(),
            JsonValue::Number(self.latency_ms, false),
        );
        map.insert("cache_hit".into(), JsonValue::Bool(self.cache_hit));
        map.insert("status".into(), JsonValue::String(self.status.clone()));
        map.insert(
            "trace_id".into(),
            match &self.trace_id {
                Some(id) => JsonValue::String(id.clone()),
                None => JsonValue::Null,
            },
        );
        map.insert(
            "created_at".into(),
            JsonValue::String(self.created_at.clone()),
        );
        JsonValue::Object(map)
    }
}

/// Incremental replication watermark matching `contracts/sync-watermark-v1.schema.json`.
#[derive(Debug, Clone, PartialEq)]
pub struct SyncWatermark {
    /// Contract schema version (`1`).
    pub schema_version: i64,
    /// Logical stream identifier.
    pub stream_id: String,
    /// Multi-tenant identifier.
    pub tenant_id: String,
    /// Logical namespace.
    pub namespace: String,
    /// Origin machine identifier.
    pub source_machine_id: String,
    /// Opaque stream cursor.
    pub cursor: String,
    /// Optional content digest.
    pub content_hash: Option<String>,
    /// Cumulative rows synced.
    pub rows_synced: i64,
    /// Arbitrary metadata object.
    pub metadata: BTreeMap<String, JsonValue>,
    /// Update timestamp.
    pub updated_at: String,
}

impl SyncWatermark {
    /// Validate invariants against `sync-watermark-v1`.
    pub fn validate(&self) -> Result<()> {
        if self.schema_version != 1 {
            return Err(NormaError::ContractValidation(
                "schema_version must be 1".to_string(),
            ));
        }
        if self.stream_id.trim().is_empty()
            || self.tenant_id.trim().is_empty()
            || self.namespace.trim().is_empty()
            || self.source_machine_id.trim().is_empty()
        {
            return Err(NormaError::ContractValidation(
                "required string fields must be non-empty".to_string(),
            ));
        }
        if !is_valid_rfc3339(&self.updated_at) {
            return Err(NormaError::ContractValidation(
                "updated_at must be a valid RFC 3339 date-time".to_string(),
            ));
        }
        if self.rows_synced < 0 {
            return Err(NormaError::ContractValidation(
                "rows_synced must be >= 0".to_string(),
            ));
        }
        Ok(())
    }

    /// Parse and strictly validate from a [`JsonValue`].
    pub fn from_json(value: &JsonValue) -> Result<Self> {
        let obj = value
            .as_object()
            .ok_or_else(|| NormaError::ContractValidation("expected JSON object".to_string()))?;
        reject_unknown_fields(
            obj,
            &[
                "schema_version",
                "stream_id",
                "tenant_id",
                "namespace",
                "source_machine_id",
                "cursor",
                "content_hash",
                "rows_synced",
                "metadata",
                "updated_at",
            ],
        )?;
        let record = Self {
            schema_version: req_i64(obj, "schema_version")?,
            stream_id: req_str(obj, "stream_id")?,
            tenant_id: opt_non_empty_str_default(obj, "tenant_id", "default")?,
            namespace: opt_non_empty_str_default(obj, "namespace", "default")?,
            source_machine_id: opt_non_empty_str_default(obj, "source_machine_id", "local")?,
            cursor: req_str(obj, "cursor")?,
            content_hash: opt_nullable_str(obj, "content_hash")?,
            rows_synced: opt_i64_default(obj, "rows_synced", 0)?,
            metadata: opt_object(obj, "metadata")?,
            updated_at: req_str(obj, "updated_at")?,
        };
        record.validate()?;
        Ok(record)
    }

    /// Convert into a contract-compliant [`JsonValue`].
    pub fn to_json(&self) -> JsonValue {
        let mut map = BTreeMap::new();
        map.insert("schema_version".into(), JsonValue::Int(self.schema_version));
        map.insert(
            "stream_id".into(),
            JsonValue::String(self.stream_id.clone()),
        );
        map.insert(
            "tenant_id".into(),
            JsonValue::String(self.tenant_id.clone()),
        );
        map.insert(
            "namespace".into(),
            JsonValue::String(self.namespace.clone()),
        );
        map.insert(
            "source_machine_id".into(),
            JsonValue::String(self.source_machine_id.clone()),
        );
        map.insert("cursor".into(), JsonValue::String(self.cursor.clone()));
        map.insert(
            "content_hash".into(),
            match &self.content_hash {
                Some(h) => JsonValue::String(h.clone()),
                None => JsonValue::Null,
            },
        );
        map.insert("rows_synced".into(), JsonValue::Int(self.rows_synced));
        map.insert("metadata".into(), JsonValue::Object(self.metadata.clone()));
        map.insert(
            "updated_at".into(),
            JsonValue::String(self.updated_at.clone()),
        );
        JsonValue::Object(map)
    }
}
