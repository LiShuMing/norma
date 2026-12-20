//! Standard offline information retrieval metrics and linear-interpolated percentiles.

use std::collections::{HashMap, HashSet};

use crate::error::{NormaError, Result};

fn dedup_prefix(ranked_ids: &[String], k: usize) -> Result<Vec<&str>> {
    if k < 1 {
        return Err(NormaError::InvalidInput("k must be >= 1".to_string()));
    }
    let mut seen: HashSet<&str> = HashSet::with_capacity(k.min(ranked_ids.len()));
    let mut out: Vec<&str> = Vec::with_capacity(k.min(ranked_ids.len()));
    for id in ranked_ids {
        if seen.insert(id.as_str()) {
            out.push(id.as_str());
            if out.len() == k {
                break;
            }
        }
    }
    Ok(out)
}

/// Fraction of relevant documents retrieved within top-`k` unique results.
pub fn recall_at_k(ranked_ids: &[String], relevant_ids: &HashSet<String>, k: usize) -> Result<f64> {
    if k < 1 {
        return Err(NormaError::InvalidInput("k must be >= 1".to_string()));
    }
    if relevant_ids.is_empty() {
        return Ok(0.0);
    }
    let top = dedup_prefix(ranked_ids, k)?;
    let hits = top.iter().filter(|&&id| relevant_ids.contains(id)).count();
    Ok((hits as f64) / (relevant_ids.len() as f64))
}

/// Fraction of top-`k` slots occupied by relevant documents.
pub fn precision_at_k(
    ranked_ids: &[String],
    relevant_ids: &HashSet<String>,
    k: usize,
) -> Result<f64> {
    let top = dedup_prefix(ranked_ids, k)?;
    let hits = top.iter().filter(|&&id| relevant_ids.contains(id)).count();
    Ok((hits as f64) / (k as f64))
}

/// Return `1.0` if at least one relevant document appears in top-`k`, else `0.0`.
pub fn hit_rate_at_k(
    ranked_ids: &[String],
    relevant_ids: &HashSet<String>,
    k: usize,
) -> Result<f64> {
    let top = dedup_prefix(ranked_ids, k)?;
    if top.iter().any(|&id| relevant_ids.contains(id)) {
        Ok(1.0)
    } else {
        Ok(0.0)
    }
}

/// Reciprocal rank (`1 / rank`) of the first relevant result (optionally capped at `k`).
pub fn reciprocal_rank(
    ranked_ids: &[String],
    relevant_ids: &HashSet<String>,
    k: Option<usize>,
) -> Result<f64> {
    let unique: Vec<&str> = match k {
        Some(limit) => dedup_prefix(ranked_ids, limit)?,
        None => {
            let mut seen = HashSet::with_capacity(ranked_ids.len());
            let mut out = Vec::with_capacity(ranked_ids.len());
            for id in ranked_ids {
                if seen.insert(id.as_str()) {
                    out.push(id.as_str());
                }
            }
            out
        }
    };
    for (idx, id) in unique.iter().enumerate() {
        if relevant_ids.contains(*id) {
            return Ok(1.0 / ((idx + 1) as f64));
        }
    }
    Ok(0.0)
}

/// Normalized Discounted Cumulative Gain at `k` for graded relevance maps.
pub fn ndcg_at_k(ranked_ids: &[String], relevance: &HashMap<String, f64>, k: usize) -> Result<f64> {
    if k < 1 {
        return Err(NormaError::InvalidInput("k must be >= 1".to_string()));
    }
    let mut positive: HashMap<&str, f64> = HashMap::new();
    let mut ideal_grades: Vec<f64> = Vec::new();
    for (id, &grade) in relevance {
        if grade > 0.0 {
            positive.insert(id.as_str(), grade);
            ideal_grades.push(grade);
        }
    }
    if positive.is_empty() {
        return Ok(0.0);
    }
    let top = dedup_prefix(ranked_ids, k)?;
    let mut dcg = 0.0;
    for (idx, id) in top.iter().enumerate() {
        if let Some(&grade) = positive.get(id) {
            dcg += (2.0_f64.powf(grade) - 1.0) / ((idx + 2) as f64).log2();
        }
    }
    ideal_grades.sort_by(|a, b| b.total_cmp(a));
    ideal_grades.truncate(k);
    let mut idcg = 0.0;
    for (idx, grade) in ideal_grades.into_iter().enumerate() {
        idcg += (2.0_f64.powf(grade) - 1.0) / ((idx + 2) as f64).log2();
    }
    if idcg <= 0.0 {
        Ok(0.0)
    } else {
        Ok(dcg / idcg)
    }
}

/// Normalized Discounted Cumulative Gain at `k` for binary relevance sets.
pub fn ndcg_at_k_binary(
    ranked_ids: &[String],
    relevant_ids: &HashSet<String>,
    k: usize,
) -> Result<f64> {
    let graded: HashMap<String, f64> = relevant_ids.iter().map(|id| (id.clone(), 1.0)).collect();
    ndcg_at_k(ranked_ids, &graded, k)
}

/// Linear-interpolated percentile `p` (`0.0..=100.0`) over `values`.
pub fn percentile(values: &[f64], p: f64) -> Result<f64> {
    if !p.is_finite() || !(0.0..=100.0).contains(&p) {
        return Err(NormaError::InvalidInput(
            "p must be within [0, 100]".to_string(),
        ));
    }
    if values.is_empty() {
        return Ok(0.0);
    }
    let mut ordered = values.to_vec();
    ordered.sort_by(f64::total_cmp);
    if ordered.len() == 1 {
        return Ok(ordered[0]);
    }
    let pos = (p / 100.0) * ((ordered.len() - 1) as f64);
    let lo = pos.floor() as usize;
    let hi = pos.ceil() as usize;
    if lo == hi {
        return Ok(ordered[lo]);
    }
    let frac = pos - (lo as f64);
    Ok(ordered[lo] + frac * (ordered[hi] - ordered[lo]))
}
