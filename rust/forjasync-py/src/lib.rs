// SPDX-License-Identifier: Apache-2.0
// Copyright (c) 2026 ForjaLabs

//! PyO3 native extension module exposing zero-copy ForjaSync Rust kernels to Python.

use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;

use forjasync_core::{
    RoutePolicy, batch_pack as core_batch_pack, cache_rank as core_cache_rank,
    graph_invalidate as core_graph_invalidate, route_pick as core_route_pick,
};

#[pyfunction]
fn native_graph_invalidate(
    row_ptr: Vec<u32>,
    col_idx: Vec<u32>,
    dirty_roots: Vec<u32>,
    max_depth: u32,
) -> PyResult<(Vec<u32>, u32, usize)> {
    let res = core_graph_invalidate(&row_ptr, &col_idx, &dirty_roots, max_depth, None)
        .map_err(|e| PyValueError::new_err(e.to_string()))?;
    Ok((res.invalidated_ids, res.depth_reached, res.visited_count))
}

#[pyfunction]
#[allow(clippy::too_many_arguments)]
fn native_route_pick(
    row_ptr: Vec<u32>,
    col_idx: Vec<u32>,
    edge_rtt_ms: Vec<f32>,
    edge_jitter_ms: Vec<f32>,
    edge_error_rate: Vec<f32>,
    edge_alive_mask: Vec<u8>,
    source_id: u32,
    target_id: u32,
    alpha: f64,
    beta: f64,
    gamma: f64,
    max_error_rate: f64,
    max_cost_budget: f64,
) -> PyResult<(bool, bool, Vec<u32>, f64, f64, u32)> {
    let policy = RoutePolicy {
        alpha,
        beta,
        gamma,
        max_error_rate,
        max_cost_budget,
    };
    let res = core_route_pick(
        &row_ptr,
        &col_idx,
        &edge_rtt_ms,
        &edge_jitter_ms,
        &edge_error_rate,
        &edge_alive_mask,
        source_id,
        target_id,
        Some(&policy),
        None,
    )
    .map_err(|e| PyValueError::new_err(e.to_string()))?;
    Ok((
        res.reachable,
        res.fallback_offline,
        res.path_nodes,
        res.total_cost,
        res.expected_rtt_ms,
        res.hop_count,
    ))
}

#[pyfunction]
#[allow(clippy::too_many_arguments)]
fn native_cache_rank(
    features_flat: Vec<f32>,
    n_items: usize,
    dim: usize,
    weights: Vec<f32>,
    cooc_row_ptr: Vec<u32>,
    cooc_col_idx: Vec<u32>,
    cooc_values: Vec<f32>,
    active_ids: Vec<u32>,
    cooc_boost: f32,
    top_k: usize,
) -> PyResult<(Vec<u32>, Vec<f32>)> {
    let res = core_cache_rank(
        &features_flat,
        n_items,
        dim,
        &weights,
        &cooc_row_ptr,
        &cooc_col_idx,
        &cooc_values,
        &active_ids,
        cooc_boost,
        top_k,
        None,
    )
    .map_err(|e| PyValueError::new_err(e.to_string()))?;
    Ok((res.top_ids, res.top_scores))
}

#[pyfunction]
#[allow(clippy::too_many_arguments)]
fn native_batch_pack(
    op_ids: Vec<u32>,
    op_sizes_bytes: Vec<u32>,
    op_priorities: Vec<u8>,
    idempotency_keys: Vec<String>,
    dep_sources: Vec<u32>,
    dep_targets: Vec<u32>,
    max_batch_bytes: u32,
    max_batch_ops: usize,
) -> PyResult<(Vec<Vec<u32>>, Vec<u32>, Vec<u32>)> {
    let key_refs: Vec<&[u8]> = idempotency_keys.iter().map(|s| s.as_bytes()).collect();
    let res = core_batch_pack(
        &op_ids,
        &op_sizes_bytes,
        &op_priorities,
        &key_refs,
        &dep_sources,
        &dep_targets,
        max_batch_bytes,
        max_batch_ops,
        None,
    )
    .map_err(|e| PyValueError::new_err(e.to_string()))?;
    Ok((res.batches, res.deduplicated_op_ids, res.quarantined_op_ids))
}

#[pymodule]
fn _forjasync_native(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(native_graph_invalidate, m)?)?;
    m.add_function(wrap_pyfunction!(native_route_pick, m)?)?;
    m.add_function(wrap_pyfunction!(native_cache_rank, m)?)?;
    m.add_function(wrap_pyfunction!(native_batch_pack, m)?)?;
    Ok(())
}
