// SPDX-License-Identifier: Apache-2.0
// Copyright (c) 2026 ForjaLabs

//! Contiguous memory layouts and zero-reallocation Workspace for dual CSR/dense SpMV.

use std::time::Instant;

use crate::csr::CsrMatrix;
use crate::errors::{CoreError, CoreErrorCode};

/// Metadata and memory footprint for a single row-block / subgraph partition.
#[derive(Debug, Clone, PartialEq)]
pub struct PartitionBlockLayout {
    pub block_id: usize,
    pub row_start: usize,
    pub row_end: usize,
    pub col_min: usize,
    pub col_span: usize,
    pub nnz: usize,
    pub is_dense: bool,
    pub m_sparse_bytes: usize,
    pub m_dense_bytes: usize,
    pub estimated_cache_misses: usize,
    pub partition_cuts: usize,
    pub sparse_cost_ns: f64,
    pub dense_cost_ns: f64,
}

/// Complete deterministic partition & layout decision under memory budget M.
#[derive(Debug, Clone, PartialEq)]
pub struct DualPartitionPlan {
    pub n_nodes: usize,
    pub block_size: usize,
    pub perm: Vec<u32>,
    pub inv_perm: Vec<u32>,
    pub blocks: Vec<PartitionBlockLayout>,
    pub dense_mask: Vec<u8>,
    pub total_memory_bytes: usize,
    pub memory_budget_bytes: usize,
    pub within_memory_budget: bool,
    pub partition_cuts: usize,
    pub estimated_cache_misses: usize,
    pub estimated_latency_ns: f64,
    pub baseline_latency_ns: f64,
    pub plan_time_ns: u64,
}

/// Preallocated contiguous buffers separating dense tiles and sparse CSR rows.
#[derive(Debug, Clone)]
pub struct CompiledDualLayout {
    pub n_nodes: usize,
    pub perm: Vec<u32>,
    pub inv_perm: Vec<u32>,
    pub row_is_dense: Vec<u8>,
    pub row_dense_offset: Vec<u32>,
    pub row_dense_col_start: Vec<u32>,
    pub row_dense_width: Vec<u32>,
    pub dense_tiles_flat: Vec<f32>,
    pub sparse_row_ptr: Vec<u32>,
    pub sparse_col_idx: Vec<u32>,
    pub sparse_values: Vec<f32>,
    pub total_memory_bytes: usize,
    pub compile_time_ns: u64,
}

/// Reusable scratchpad guaranteeing zero reallocations in the SpMV critical path.
#[derive(Debug, Clone)]
pub struct DualEngineWorkspace {
    pub perm_x: Vec<f32>,
    pub perm_y: Vec<f32>,
    pub y_out: Vec<f32>,
}

impl DualEngineWorkspace {
    pub fn new(initial_nodes: usize) -> Self {
        let cap = initial_nodes.max(1);
        Self {
            perm_x: vec![0.0; cap],
            perm_y: vec![0.0; cap],
            y_out: vec![0.0; cap],
        }
    }

    pub fn prepare(&mut self, n_nodes: usize) {
        if self.y_out.len() < n_nodes {
            self.perm_x.resize(n_nodes, 0.0);
            self.perm_y.resize(n_nodes, 0.0);
            self.y_out.resize(n_nodes, 0.0);
        }
        self.perm_y[..n_nodes].fill(0.0);
        self.y_out[..n_nodes].fill(0.0);
    }
}

/// Materialize contiguous dense tiles and sparse CSR rows from a DualPartitionPlan.
pub fn compile_dual_layout(
    matrix: &CsrMatrix,
    plan: &DualPartitionPlan,
) -> Result<CompiledDualLayout, CoreError> {
    let t0 = Instant::now();
    let n_nodes = matrix.n_rows;
    if n_nodes != plan.n_nodes {
        return Err(CoreError::new(
            CoreErrorCode::ErrDimensionMismatch,
            format!("Matrix n_rows ({n_nodes}) != plan.n_nodes ({}).", plan.n_nodes),
            "plan",
        ));
    }

    let mut row_is_dense = vec![0u8; n_nodes];
    let mut row_dense_offset = vec![0u32; n_nodes];
    let mut row_dense_col_start = vec![0u32; n_nodes];
    let mut row_dense_width = vec![0u32; n_nodes];

    let mut total_dense_floats = 0usize;
    let mut total_sparse_nnz = 0usize;
    for block in &plan.blocks {
        if block.is_dense && block.col_span > 0 {
            for p_row in block.row_start..block.row_end {
                row_is_dense[p_row] = 1;
                row_dense_offset[p_row] = total_dense_floats as u32;
                row_dense_col_start[p_row] = block.col_min as u32;
                row_dense_width[p_row] = block.col_span as u32;
                total_dense_floats += block.col_span;
            }
        } else {
            total_sparse_nnz += block.nnz;
        }
    }

    let mut dense_tiles_flat = vec![0.0f32; total_dense_floats];
    let mut sparse_row_ptr = vec![0u32; n_nodes + 1];
    let mut sparse_col_idx = vec![0u32; total_sparse_nnz];
    let mut sparse_values = vec![0.0f32; total_sparse_nnz];

    let mut sparse_cursor = 0usize;
    let mut row_pairs: Vec<(u32, f32)> = Vec::new();

    for p_row in 0..n_nodes {
        let orig_row = plan.inv_perm[p_row] as usize;
        let e_start = matrix.row_ptr[orig_row] as usize;
        let e_end = matrix.row_ptr[orig_row + 1] as usize;
        sparse_row_ptr[p_row] = sparse_cursor as u32;

        if row_is_dense[p_row] == 1 {
            let tile_base = row_dense_offset[p_row] as usize;
            let col_min = row_dense_col_start[p_row] as usize;
            for e_idx in e_start..e_end {
                let p_col = plan.perm[matrix.col_idx[e_idx] as usize] as usize;
                let val = matrix.values.as_ref().map_or(1.0, |v| v[e_idx]);
                dense_tiles_flat[tile_base + (p_col - col_min)] += val;
            }
        } else {
            row_pairs.clear();
            for e_idx in e_start..e_end {
                let p_col = plan.perm[matrix.col_idx[e_idx] as usize];
                let val = matrix.values.as_ref().map_or(1.0, |v| v[e_idx]);
                row_pairs.push((p_col, val));
            }
            if row_pairs.len() > 1 {
                row_pairs.sort_unstable_by_key(|&(c, _)| c);
            }
            for &(p_col, val) in &row_pairs {
                sparse_col_idx[sparse_cursor] = p_col;
                sparse_values[sparse_cursor] = val;
                sparse_cursor += 1;
            }
        }
    }

    sparse_row_ptr[n_nodes] = sparse_cursor as u32;
    let used_bytes = dense_tiles_flat.len() * 4
        + sparse_row_ptr.len() * 4
        + sparse_col_idx.len() * 4
        + sparse_values.len() * 4
        + row_is_dense.len();

    Ok(CompiledDualLayout {
        n_nodes,
        perm: plan.perm.clone(),
        inv_perm: plan.inv_perm.clone(),
        row_is_dense,
        row_dense_offset,
        row_dense_col_start,
        row_dense_width,
        dense_tiles_flat,
        sparse_row_ptr,
        sparse_col_idx,
        sparse_values,
        total_memory_bytes: used_bytes,
        compile_time_ns: t0.elapsed().as_nanos() as u64,
    })
}
