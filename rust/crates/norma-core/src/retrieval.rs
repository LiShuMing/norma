//! Cross-language retrieval primitives: L2 unit-vector normalization and weighted RRF.

use std::collections::{BTreeMap, HashMap, HashSet};

use crate::error::{NormaError, Result};

/// Default upper bound on vector dimensions.
pub const DEFAULT_MAX_VECTOR_DIMENSION: usize = 16384;

/// Validate finite numeric values and return an L2-normalized unit vector.
pub fn normalize_unit_vector(values: &[f64], max_dimension: usize) -> Result<Vec<f64>> {
    let limit = if max_dimension == 0 {
        DEFAULT_MAX_VECTOR_DIMENSION
    } else {
        max_dimension
    };
    if values.is_empty() || values.len() > limit {
        return Err(NormaError::VectorValidation(format!(
            "vector must have 1..={limit} dimensions"
        )));
    }
    let mut sq_sum = 0.0_f64;
    for &val in values {
        if !val.is_finite() {
            return Err(NormaError::VectorValidation(
                "vector elements must be finite".to_string(),
            ));
        }
        sq_sum += val * val;
    }
    let norm = sq_sum.sqrt();
    if !norm.is_finite() || norm < 1e-12 {
        return Err(NormaError::VectorValidation(
            "vector norm must be strictly positive".to_string(),
        ));
    }
    Ok(values.iter().map(|&v| v / norm).collect())
}

/// Single document fused across N ranked retrieval channels via weighted RRF.
#[derive(Debug, Clone, PartialEq)]
pub struct FusedChannelHit {
    /// Logical document identifier.
    pub doc_id: String,
    /// Combined weighted RRF score.
    pub score: f64,
    /// 1-based rank of the document in each contributing channel.
    pub channel_ranks: BTreeMap<String, usize>,
    /// Per-channel RRF score contribution.
    pub channel_contributions: BTreeMap<String, f64>,
}

/// Fuse N ranked document ID lists using weighted Reciprocal Rank Fusion.
///
/// Each ID votes at most once per channel (first occurrence wins). Channel weights
/// default to `1.0` and must be finite and non-negative. Ties break deterministically
/// by `doc_id` ascending.
pub fn fuse_channels(
    channels: &BTreeMap<String, Vec<String>>,
    weights: Option<&HashMap<String, f64>>,
    rrf_k: usize,
    limit: Option<usize>,
) -> Result<Vec<FusedChannelHit>> {
    if rrf_k < 1 {
        return Err(NormaError::InvalidInput(
            "rrf_k must be a positive integer".to_string(),
        ));
    }
    if limit == Some(0) {
        return Ok(Vec::new());
    }

    let mut scores: HashMap<String, f64> = HashMap::new();
    let mut ranks_map: HashMap<String, BTreeMap<String, usize>> = HashMap::new();
    let mut contrib_map: HashMap<String, BTreeMap<String, f64>> = HashMap::new();

    for (channel_name, raw_ids) in channels {
        let weight = weights
            .and_then(|w| w.get(channel_name).copied())
            .unwrap_or(1.0);
        if !weight.is_finite() || weight < 0.0 {
            return Err(NormaError::InvalidInput(format!(
                "invalid weight for channel '{channel_name}': {weight}"
            )));
        }
        if weight == 0.0 {
            continue;
        }
        let mut seen: HashSet<&str> = HashSet::with_capacity(raw_ids.len());
        let mut rank: usize = 0;
        for doc_id in raw_ids {
            if !seen.insert(doc_id.as_str()) {
                continue;
            }
            rank += 1;
            let contribution = weight / ((rrf_k + rank) as f64);
            *scores.entry(doc_id.clone()).or_insert(0.0) += contribution;
            ranks_map
                .entry(doc_id.clone())
                .or_default()
                .insert(channel_name.clone(), rank);
            contrib_map
                .entry(doc_id.clone())
                .or_default()
                .insert(channel_name.clone(), contribution);
        }
    }

    let mut fused: Vec<FusedChannelHit> = scores
        .into_iter()
        .map(|(doc_id, score)| FusedChannelHit {
            channel_ranks: ranks_map.remove(&doc_id).unwrap_or_default(),
            channel_contributions: contrib_map.remove(&doc_id).unwrap_or_default(),
            doc_id,
            score,
        })
        .collect();

    fused.sort_by(|a, b| {
        b.score
            .total_cmp(&a.score)
            .then_with(|| a.doc_id.cmp(&b.doc_id))
    });

    if let Some(max_items) = limit {
        fused.truncate(max_items);
    }
    Ok(fused)
}
