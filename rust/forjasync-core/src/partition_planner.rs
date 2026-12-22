// SPDX-License-Identifier: Apache-2.0
// Copyright (c) 2026 ForjaLabs

//! Memory-coupled dual partition planner (CSR vs aligned dense blocks) with L(G, pi, M).

use std::cmp::Ordering;
use std::time::Instant;

use crate::csr::{CsrMatrix, validate_csr_structure};
use crate::errors::{CoreError, CoreErrorCode};
use crate::memory_layouts::{DualPartitionPlan, PartitionBlockLayout};

const CACHE_LINE_FLOATS: usize = 16;

/// Parameters for L(G, pi, M) = base + cache_miss + sync_cut + variance_penalty.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct MemoryLatencyPolicy {
    pub memory_budget_bytes: usize,
    pub block_size: usize,
    pub base_op_cost_ns: f64,
    pub cache_miss_penalty_ns: f64,
    pub sync_cut_penalty_ns: f64,
    pub variance_penalty_weight: f64,
    pub enable_reordering: bool,
    pub strict_memory_budget: bool,
}

impl Default for MemoryLatencyPolicy {
    fn default() -> Self {
        Self {
            memory_budget_bytes: 4 * 1024 * 1024,
            block_size: 32,
            base_op_cost_ns: 2.0,
            cache_miss_penalty_ns: 18.0,
            sync_cut_penalty_ns: 6.0,
            variance_penalty_weight: 0.35,
            enable_reordering: true,
            strict_memory_budget: false,
        }
    }
}

fn validate_policy(policy: &MemoryLatencyPolicy) -> Result<(), CoreError> {
    if policy.memory_budget_bytes == 0 {
        return Err(CoreError::new(
            CoreErrorCode::ErrInvalidPolicy,
            "memory_budget_bytes must be > 0.",
            "policy.memory_budget_bytes",
        ));
    }
    if policy.block_size == 0 {
        return Err(CoreError::new(
            CoreErrorCode::ErrInvalidPolicy,
            "block_size must be > 0.",
            "policy.block_size",
        ));
    }
    for (name, val) in [
        ("policy.base_op_cost_ns", policy.base_op_cost_ns),
        ("policy.cache_miss_penalty_ns", policy.cache_miss_penalty_ns),
        ("policy.sync_cut_penalty_ns", policy.sync_cut_penalty_ns),
        ("policy.variance_penalty_weight", policy.variance_penalty_weight),
    ] {
        if !val.is_finite() || val < 0.0 {
            return Err(CoreError::new(
                CoreErrorCode::ErrInvalidPolicy,
                format!("Policy parameter {name} must be finite and >= 0."),
                name,
            ));
        }
    }
    Ok(())
}

/// Compute a deterministic bijective node permutation pi on [0, n_nodes).
pub fn compute_locality_permutation(
    matrix: &CsrMatrix,
    enable_reordering: bool,
) -> (Vec<u32>, Vec<u32>) {
    let n_nodes = matrix.n_rows;
    let mut perm: Vec<u32> = (0..n_nodes as u32).collect();
    let mut inv_perm: Vec<u32> = (0..n_nodes as u32).collect();

    if !enable_reordering || n_nodes <= 1 {
        return (perm, inv_perm);
    }

    let degrees: Vec<usize> = (0..n_nodes)
        .map(|u| (matrix.row_ptr[u + 1] - matrix.row_ptr[u]) as usize)
        .collect();
    let mut seeds: Vec<usize> = (0..n_nodes).collect();
    seeds.sort_unstable_by(|&a, &b| degrees[b].cmp(&degrees[a]).then_with(|| a.cmp(&b)));

    let mut visited = vec![0u8; n_nodes];
    let mut queue = vec![0usize; n_nodes];
    let mut order = vec![0usize; n_nodes];
    let mut out_cursor = 0usize;
    let mut neighbors: Vec<usize> = Vec::new();

    for &seed in &seeds {
        if visited[seed] == 1 {
            continue;
        }
        visited[seed] = 1;
        let mut head = 0usize;
        let mut tail = 0usize;
        queue[tail] = seed;
        tail += 1;

        while head < tail {
            let u = queue[head];
            head += 1;
            order[out_cursor] = u;
            out_cursor += 1;

            let e_start = matrix.row_ptr[u] as usize;
            let e_end = matrix.row_ptr[u + 1] as usize;
            neighbors.clear();
            for &v_u32 in &matrix.col_idx[e_start..e_end] {
                neighbors.push(v_u32 as usize);
            }
            if neighbors.len() > 1 {
                neighbors.sort_unstable_by(|&a, &b| {
                    degrees[b].cmp(&degrees[a]).then_with(|| a.cmp(&b))
                });
            }
            for &v in &neighbors {
                if visited[v] == 0 {
                    visited[v] = 1;
                    queue[tail] = v;
                    tail += 1;
                }
            }
        }
    }

    for (new_id, &orig_id) in order.iter().enumerate() {
        perm[orig_id] = new_id as u32;
        inv_perm[new_id] = orig_id as u32;
    }

    (perm, inv_perm)
}

fn evaluate_order_metrics(
    matrix: &CsrMatrix,
    perm: &[u32],
    inv_perm: &[u32],
    policy: &MemoryLatencyPolicy,
) -> (Vec<PartitionBlockLayout>, usize, f64) {
    let n_nodes = matrix.n_rows;
    if n_nodes == 0 {
        return (Vec::new(), 0, 0.0);
    }

    let block_size = policy.block_size;
    let n_blocks = (n_nodes + block_size - 1) / block_size;
    let mut block_nnz = vec![0usize; n_blocks];
    let mut block_cuts = vec![0usize; n_blocks];
    let mut block_misses_sparse = vec![0usize; n_blocks];
    let mut block_col_min = vec![n_nodes; n_blocks];
    let mut block_col_max = vec![0usize; n_blocks];

    let mean_nnz = (matrix.col_idx.len() as f64) / (n_blocks.max(1) as f64);

    for (p_row, &orig_u32) in inv_perm.iter().enumerate() {
        let b_id = p_row / block_size;
        let orig_row = orig_u32 as usize;
        let e_start = matrix.row_ptr[orig_row] as usize;
        let e_end = matrix.row_ptr[orig_row + 1] as usize;
        let deg = e_end - e_start;
        block_nnz[b_id] += deg;
        if deg == 0 {
            continue;
        }

        let mut prev_col: isize = -(CACHE_LINE_FLOATS as isize) - 1;
        for &col_u32 in &matrix.col_idx[e_start..e_end] {
            let p_col = perm[col_u32 as usize] as usize;
            if p_col < block_col_min[b_id] {
                block_col_min[b_id] = p_col;
            }
            if p_col > block_col_max[b_id] {
                block_col_max[b_id] = p_col;
            }
            if (p_col / block_size) != b_id {
                block_cuts[b_id] += 1;
            }
            if (p_col as isize - prev_col).abs() >= CACHE_LINE_FLOATS as isize {
                block_misses_sparse[b_id] += 1;
            }
            prev_col = p_col as isize;
        }
    }

    let mut layouts = Vec::with_capacity(n_blocks);
    let mut total_cuts = 0usize;
    let mut total_sparse_cost = 0.0f64;

    for b_id in 0..n_blocks {
        let r_start = b_id * block_size;
        let r_end = (r_start + block_size).min(n_nodes);
        let n_rows_b = r_end - r_start;
        let nnz_b = block_nnz[b_id];
        let cuts_b = block_cuts[b_id];
        let misses_s = block_misses_sparse[b_id];

        let (c_min, c_span, misses_d) = if nnz_b == 0 {
            (0, 0, 0)
        } else {
            let cm = block_col_min[b_id];
            let cs = block_col_max[b_id] - cm + 1;
            let md = ((n_rows_b * cs + CACHE_LINE_FLOATS - 1) / CACHE_LINE_FLOATS).max(1);
            (cm, cs, md)
        };

        let m_sparse = n_rows_b * 4 + nnz_b * 8;
        let m_dense = n_rows_b * c_span * 4;

        let imbalance = ((nnz_b as f64) - mean_nnz).max(0.0);
        let var_pen = policy.variance_penalty_weight * imbalance;

        let sparse_cost = policy.base_op_cost_ns * (nnz_b as f64)
            + policy.cache_miss_penalty_ns * (misses_s as f64)
            + policy.sync_cut_penalty_ns * (cuts_b as f64)
            + var_pen;
        let dense_ops = n_rows_b * c_span;
        let dense_cost = 0.55 * policy.base_op_cost_ns * (dense_ops as f64)
            + policy.cache_miss_penalty_ns * (misses_d as f64)
            + 0.25 * policy.sync_cut_penalty_ns * (cuts_b as f64);

        total_cuts += cuts_b;
        total_sparse_cost += sparse_cost;

        layouts.push(PartitionBlockLayout {
            block_id: b_id,
            row_start: r_start,
            row_end: r_end,
            col_min: c_min,
            col_span: c_span,
            nnz: nnz_b,
            is_dense: false,
            m_sparse_bytes: m_sparse,
            m_dense_bytes: m_dense,
            estimated_cache_misses: misses_s,
            partition_cuts: cuts_b,
            sparse_cost_ns: sparse_cost,
            dense_cost_ns: dense_cost,
        });
    }

    (layouts, total_cuts, total_sparse_cost)
}

/// Solve z_i in {0, 1} per block under budget M, minimizing L(G, pi, M).
pub fn plan_dual_partition(
    matrix: &CsrMatrix,
    policy: Option<&MemoryLatencyPolicy>,
) -> Result<DualPartitionPlan, CoreError> {
    let t0 = Instant::now();
    let active_policy = policy.copied().unwrap_or_default();
    validate_policy(&active_policy)?;
    validate_csr_structure(&matrix.row_ptr, &matrix.col_idx, Some(matrix.n_cols), "")?;

    let n_nodes = matrix.n_rows;
    if n_nodes == 0 {
        return Ok(DualPartitionPlan {
            n_nodes: 0,
            block_size: active_policy.block_size,
            perm: Vec::new(),
            inv_perm: Vec::new(),
            blocks: Vec::new(),
            dense_mask: Vec::new(),
            total_memory_bytes: 0,
            memory_budget_bytes: active_policy.memory_budget_bytes,
            within_memory_budget: true,
            partition_cuts: 0,
            estimated_cache_misses: 0,
            estimated_latency_ns: 0.0,
            baseline_latency_ns: 0.0,
            plan_time_ns: t0.elapsed().as_nanos() as u64,
        });
    }

    let id_perm: Vec<u32> = (0..n_nodes as u32).collect();
    let (_, _, baseline_cost) =
        evaluate_order_metrics(matrix, &id_perm, &id_perm, &active_policy);

    let (perm, inv_perm) =
        compute_locality_permutation(matrix, active_policy.enable_reordering);
    let (mut blocks, total_cuts, _) =
        evaluate_order_metrics(matrix, &perm, &inv_perm, &active_policy);

    let base_sparse_bytes: usize = blocks.iter().map(|b| b.m_sparse_bytes).sum::<usize>() + 4;
    let mut used_bytes = base_sparse_bytes;
    let within_budget = used_bytes <= active_policy.memory_budget_bytes;

    if !within_budget && active_policy.strict_memory_budget {
        return Err(CoreError::new(
            CoreErrorCode::ErrInvalidPolicy,
            format!(
                "Baseline sparse memory ({base_sparse_bytes} B) exceeds strict memory_budget_bytes ({}).",
                active_policy.memory_budget_bytes
            ),
            "policy.memory_budget_bytes",
        ));
    }

    let mut dense_mask = vec![0u8; blocks.len()];
    if within_budget {
        let mut candidates: Vec<(f64, usize)> = Vec::new();
        for b in &blocks {
            if b.nnz == 0 || b.col_span == 0 {
                continue;
            }
            let delta_l = b.sparse_cost_ns - b.dense_cost_ns;
            if delta_l <= 0.0 {
                continue;
            }
            if b.m_dense_bytes <= b.m_sparse_bytes {
                dense_mask[b.block_id] = 1;
                used_bytes -= b.m_sparse_bytes - b.m_dense_bytes;
            } else {
                let delta_m = b.m_dense_bytes - b.m_sparse_bytes;
                candidates.push((delta_l / (delta_m as f64), b.block_id));
            }
        }

        candidates.sort_by(|a, b| {
            b.0.partial_cmp(&a.0)
                .unwrap_or(Ordering::Equal)
                .then_with(|| a.1.cmp(&b.1))
        });

        for &(_, b_id) in &candidates {
            let b = &blocks[b_id];
            let delta_m = b.m_dense_bytes - b.m_sparse_bytes;
            if used_bytes + delta_m <= active_policy.memory_budget_bytes {
                dense_mask[b_id] = 1;
                used_bytes += delta_m;
            }
        }
    }

    let mut final_misses = 0usize;
    let mut final_latency_ns = 0.0f64;
    for b in &mut blocks {
        let promote = dense_mask[b.block_id] == 1;
        b.is_dense = promote;
        if promote && b.col_span > 0 {
            let rows = b.row_end - b.row_start;
            b.estimated_cache_misses =
                ((rows * b.col_span + CACHE_LINE_FLOATS - 1) / CACHE_LINE_FLOATS).max(1);
            final_latency_ns += b.dense_cost_ns;
        } else {
            final_latency_ns += b.sparse_cost_ns;
        }
        final_misses += b.estimated_cache_misses;
    }

    Ok(DualPartitionPlan {
        n_nodes,
        block_size: active_policy.block_size,
        perm,
        inv_perm,
        blocks,
        dense_mask,
        total_memory_bytes: used_bytes,
        memory_budget_bytes: active_policy.memory_budget_bytes,
        within_memory_budget: within_budget,
        partition_cuts: total_cuts,
        estimated_cache_misses: final_misses,
        estimated_latency_ns: final_latency_ns,
        baseline_latency_ns: baseline_cost,
        plan_time_ns: t0.elapsed().as_nanos() as u64,
    })
}
