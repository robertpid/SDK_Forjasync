// SPDX-License-Identifier: Apache-2.0
// Copyright (c) 2026 ForjaLabs

//! Primitive 3: L1 cache scoring via contiguous Float32 dot product and CSR prefetch.

use crate::csr::validate_csr_structure;
use crate::errors::{CoreError, CoreErrorCode};

/// Reusable contiguous scratchpad for L1 vector scoring and Top-K selection.
#[derive(Debug, Clone)]
pub struct RankWorkspace {
    pub scores: Vec<f32>,
    pub active_bits: Vec<u32>,
    pub heap_ids: Vec<u32>,
    pub heap_scores: Vec<f32>,
}

impl RankWorkspace {
    pub fn new(initial_items: usize, initial_k: usize) -> Self {
        let cap = initial_items.max(1);
        let k_cap = initial_k.max(1);
        let words = (cap + 31) >> 5;
        Self {
            scores: vec![0.0; cap],
            active_bits: vec![0; words],
            heap_ids: vec![0; k_cap],
            heap_scores: vec![0.0; k_cap],
        }
    }

    pub fn prepare(&mut self, n_items: usize, top_k: usize) {
        if self.scores.len() < n_items {
            self.scores.resize(n_items, 0.0);
        }
        let words = (n_items.max(1) + 31) >> 5;
        if self.active_bits.len() < words {
            self.active_bits.resize(words, 0);
        }
        self.active_bits[..words].fill(0);
        let k_cap = top_k.max(1);
        if self.heap_ids.len() < k_cap {
            self.heap_ids.resize(k_cap, 0);
            self.heap_scores.resize(k_cap, 0.0);
        }
    }
}

/// Top-K ranked item IDs and IEEE-754 f32 utility scores.
#[derive(Debug, Clone, PartialEq)]
pub struct CacheRankResult {
    pub top_ids: Vec<u32>,
    pub top_scores: Vec<f32>,
}

#[inline]
fn ranks_higher(score_a: f32, id_a: u32, score_b: f32, id_b: u32) -> bool {
    if score_a > score_b {
        return true;
    }
    if score_a < score_b {
        return false;
    }
    id_a < id_b
}

fn topk_sift_down(idx: usize, heap_len: usize, heap_ids: &mut [u32], heap_scores: &mut [f32]) {
    let item_id = heap_ids[idx];
    let item_score = heap_scores[idx];
    let mut cur = idx;
    let half = heap_len >> 1;
    while cur < half {
        let left = (cur << 1) + 1;
        let right = left + 1;
        let mut weakest_idx = left;
        let mut weakest_id = heap_ids[left];
        let mut weakest_score = heap_scores[left];
        if right < heap_len {
            let right_id = heap_ids[right];
            let right_score = heap_scores[right];
            if ranks_higher(weakest_score, weakest_id, right_score, right_id) {
                weakest_idx = right;
                weakest_id = right_id;
                weakest_score = right_score;
            }
        }
        if !ranks_higher(item_score, item_id, weakest_score, weakest_id) {
            break;
        }
        heap_ids[cur] = weakest_id;
        heap_scores[cur] = weakest_score;
        cur = weakest_idx;
    }
    heap_ids[cur] = item_id;
    heap_scores[cur] = item_score;
}

fn topk_sift_up(idx: usize, heap_ids: &mut [u32], heap_scores: &mut [f32]) {
    let item_id = heap_ids[idx];
    let item_score = heap_scores[idx];
    let mut cur = idx;
    while cur > 0 {
        let parent_idx = (cur - 1) >> 1;
        let parent_id = heap_ids[parent_idx];
        let parent_score = heap_scores[parent_idx];
        if !ranks_higher(parent_score, parent_id, item_score, item_id) {
            break;
        }
        heap_ids[cur] = parent_id;
        heap_scores[cur] = parent_score;
        cur = parent_idx;
    }
    heap_ids[cur] = item_id;
    heap_scores[cur] = item_score;
}

/// Rank items via contiguous f32 dot product + sparse CSR co-occurrence boost.
#[allow(clippy::too_many_arguments)]
pub fn cache_rank(
    features_flat: &[f32],
    n_items: usize,
    dim: usize,
    weights: &[f32],
    cooc_row_ptr: &[u32],
    cooc_col_idx: &[u32],
    cooc_values: &[f32],
    active_ids: &[u32],
    cooc_boost: f32,
    top_k: usize,
    workspace: Option<&mut RankWorkspace>,
) -> Result<CacheRankResult, CoreError> {
    if n_items > 0 && dim == 0 {
        return Err(CoreError::new(
            CoreErrorCode::ErrDimensionMismatch,
            "Feature dimension dim must be >= 1 when n_items > 0.",
            "dim",
        ));
    }
    if !cooc_boost.is_finite() || cooc_boost < 0.0 {
        return Err(CoreError::new(
            CoreErrorCode::ErrInvalidPolicy,
            "cooc_boost must be finite and >= 0.",
            "cooc_boost",
        ));
    }
    if features_flat.len() != n_items * dim {
        return Err(CoreError::new(
            CoreErrorCode::ErrDimensionMismatch,
            format!(
                "features_flat length ({}) != n_items * dim ({}).",
                features_flat.len(),
                n_items * dim
            ),
            "features_flat",
        ));
    }
    if weights.len() != dim {
        return Err(CoreError::new(
            CoreErrorCode::ErrDimensionMismatch,
            format!("weights length ({}) != dim ({dim}).", weights.len()),
            "weights",
        ));
    }
    for &v in features_flat {
        if !v.is_finite() {
            return Err(CoreError::new(
                CoreErrorCode::ErrInvalidMetricValue,
                "Non-finite value in features_flat rejected.",
                "features_flat",
            ));
        }
    }
    for &v in weights {
        if !v.is_finite() {
            return Err(CoreError::new(
                CoreErrorCode::ErrInvalidMetricValue,
                "Non-finite value in weights rejected.",
                "weights",
            ));
        }
    }
    if cooc_row_ptr.len() != n_items + 1 {
        return Err(CoreError::new(
            CoreErrorCode::ErrInvalidCsrShape,
            format!(
                "cooc_row_ptr length ({}) must equal n_items + 1 ({}).",
                cooc_row_ptr.len(),
                n_items + 1
            ),
            "cooc_row_ptr",
        ));
    }
    validate_csr_structure(cooc_row_ptr, cooc_col_idx, Some(n_items), "cooc")?;
    if cooc_values.len() != cooc_col_idx.len() {
        return Err(CoreError::new(
            CoreErrorCode::ErrDimensionMismatch,
            "cooc_values length must equal cooc_col_idx length.",
            "cooc_values",
        ));
    }
    for &v in cooc_values {
        if !v.is_finite() || v < 0.0 {
            return Err(CoreError::new(
                CoreErrorCode::ErrInvalidMetricValue,
                "cooc_values must contain finite values >= 0.",
                "cooc_values",
            ));
        }
    }
    for &act_id in active_ids {
        if (act_id as usize) >= n_items {
            return Err(CoreError::new(
                CoreErrorCode::ErrNodeOutOfRange,
                format!("Active ID {act_id} exceeds n_items={n_items}."),
                "active_ids",
            ));
        }
    }

    if n_items == 0 || top_k == 0 {
        return Ok(CacheRankResult {
            top_ids: Vec::new(),
            top_scores: Vec::new(),
        });
    }

    let k_eff = top_k.min(n_items);
    let mut owned_ws;
    let ws = match workspace {
        Some(w) => w,
        None => {
            owned_ws = RankWorkspace::new(n_items, k_eff);
            &mut owned_ws
        }
    };
    ws.prepare(n_items, k_eff);

    // Phase 1: SIMD-friendly contiguous dot product X * w
    for item_idx in 0..n_items {
        let row = &features_flat[item_idx * dim..(item_idx + 1) * dim];
        let mut acc = 0.0f32;
        for (x_val, w_val) in row.iter().zip(weights.iter()) {
            acc += x_val * w_val;
        }
        ws.scores[item_idx] = acc;
    }

    // Phase 2: Sparse CSR co-occurrence boost over unique active IDs
    if cooc_boost > 0.0 && !active_ids.is_empty() && !cooc_col_idx.is_empty() {
        for &act_id in active_ids {
            let a_usize = act_id as usize;
            let word = a_usize >> 5;
            let mask = 1u32 << (a_usize & 31);
            if (ws.active_bits[word] & mask) != 0 {
                continue;
            }
            ws.active_bits[word] |= mask;
            let start = cooc_row_ptr[a_usize] as usize;
            let end = cooc_row_ptr[a_usize + 1] as usize;
            for nz_idx in start..end {
                let target_item = cooc_col_idx[nz_idx] as usize;
                ws.scores[target_item] += cooc_boost * cooc_values[nz_idx];
            }
        }
    }

    // Phase 3: Bounded Min-Heap Top-K extraction in O(N log K)
    let mut heap_len = 0usize;
    for item_idx in 0..n_items {
        let sc = ws.scores[item_idx];
        let id_u32 = item_idx as u32;
        if heap_len < k_eff {
            ws.heap_ids[heap_len] = id_u32;
            ws.heap_scores[heap_len] = sc;
            topk_sift_up(heap_len, &mut ws.heap_ids, &mut ws.heap_scores);
            heap_len += 1;
        } else if ranks_higher(sc, id_u32, ws.heap_scores[0], ws.heap_ids[0]) {
            ws.heap_ids[0] = id_u32;
            ws.heap_scores[0] = sc;
            topk_sift_down(0, k_eff, &mut ws.heap_ids, &mut ws.heap_scores);
        }
    }

    let mut out_ids = vec![0u32; k_eff];
    let mut out_scores = vec![0.0f32; k_eff];
    let mut rem = k_eff;
    while rem > 0 {
        rem -= 1;
        out_ids[rem] = ws.heap_ids[0];
        out_scores[rem] = ws.heap_scores[0];
        if rem > 0 {
            ws.heap_ids[0] = ws.heap_ids[rem];
            ws.heap_scores[0] = ws.heap_scores[rem];
            topk_sift_down(0, rem, &mut ws.heap_ids, &mut ws.heap_scores);
        }
    }

    Ok(CacheRankResult {
        top_ids: out_ids,
        top_scores: out_scores,
    })
}
