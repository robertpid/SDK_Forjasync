// SPDX-License-Identifier: Apache-2.0
// Copyright (c) 2026 ForjaLabs

//! WebAssembly exports for browser, PWA, and Edge Workers.

use wasm_bindgen::prelude::*;

use forjasync_core::{cache_rank, graph_invalidate};

#[wasm_bindgen]
pub fn wasm_graph_invalidate(
    row_ptr: &[u32],
    col_idx: &[u32],
    dirty_roots: &[u32],
    max_depth: u32,
) -> Result<Vec<u32>, JsValue> {
    graph_invalidate(row_ptr, col_idx, dirty_roots, max_depth, None)
        .map(|res| res.invalidated_ids)
        .map_err(|e| JsValue::from_str(&e.to_string()))
}

#[wasm_bindgen]
#[allow(clippy::too_many_arguments)]
pub fn wasm_cache_rank(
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
) -> Result<Vec<u32>, JsValue> {
    cache_rank(
        features_flat,
        n_items,
        dim,
        weights,
        cooc_row_ptr,
        cooc_col_idx,
        cooc_values,
        active_ids,
        cooc_boost,
        top_k,
        None,
    )
    .map(|res| res.top_ids)
    .map_err(|e| JsValue::from_str(&e.to_string()))
}
