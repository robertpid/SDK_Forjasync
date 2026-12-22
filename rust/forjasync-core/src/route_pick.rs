// SPDX-License-Identifier: Apache-2.0
// Copyright (c) 2026 ForjaLabs

//! Primitive 2: Low-latency dynamic route selection via error-penalized Dijkstra.

use crate::csr::validate_csr_structure;
use crate::errors::{CoreError, CoreErrorCode};
use crate::heap::{COST_TIE_EPSILON, heap_pop_min, heap_push_or_decrease};

const BARRIER_MAX_CLAMP: f64 = 0.9999;

/// Tunable routing objective weights and circuit-breaking thresholds.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct RoutePolicy {
    pub alpha: f64,
    pub beta: f64,
    pub gamma: f64,
    pub max_error_rate: f64,
    pub max_cost_budget: f64,
}

impl Default for RoutePolicy {
    fn default() -> Self {
        Self {
            alpha: 1.0,
            beta: 0.5,
            gamma: 100.0,
            max_error_rate: 0.5,
            max_cost_budget: 10_000.0,
        }
    }
}

/// Reusable contiguous scratchpad for Dijkstra shortest-path routing.
#[derive(Debug, Clone)]
pub struct RouteWorkspace {
    pub dist: Vec<f64>,
    pub rtt_acc: Vec<f64>,
    pub hops: Vec<u32>,
    pub parent: Vec<i32>,
    pub settled_bits: Vec<u32>,
    pub heap_nodes: Vec<u32>,
    pub heap_pos: Vec<i32>,
}

impl RouteWorkspace {
    pub fn new(initial_capacity: usize) -> Self {
        let cap = initial_capacity.max(1);
        let words = (cap + 31) >> 5;
        Self {
            dist: vec![f64::INFINITY; cap],
            rtt_acc: vec![f64::INFINITY; cap],
            hops: vec![u32::MAX; cap],
            parent: vec![-1; cap],
            settled_bits: vec![0; words],
            heap_nodes: vec![0; cap],
            heap_pos: vec![-1; cap],
        }
    }

    pub fn prepare(&mut self, n_nodes: usize) {
        if self.dist.len() < n_nodes {
            self.dist.resize(n_nodes, f64::INFINITY);
            self.rtt_acc.resize(n_nodes, f64::INFINITY);
            self.hops.resize(n_nodes, u32::MAX);
            self.parent.resize(n_nodes, -1);
            self.heap_nodes.resize(n_nodes, 0);
            self.heap_pos.resize(n_nodes, -1);
        }
        let words = (n_nodes.max(1) + 31) >> 5;
        if self.settled_bits.len() < words {
            self.settled_bits.resize(words, 0);
        }
        self.dist[..n_nodes].fill(f64::INFINITY);
        self.rtt_acc[..n_nodes].fill(f64::INFINITY);
        self.hops[..n_nodes].fill(u32::MAX);
        self.parent[..n_nodes].fill(-1);
        self.heap_pos[..n_nodes].fill(-1);
        self.settled_bits[..words].fill(0);
    }
}

/// Deterministic shortest-path decision or explicit offline fallback signal.
#[derive(Debug, Clone, PartialEq)]
pub struct RouteDecision {
    pub reachable: bool,
    pub fallback_offline: bool,
    pub path_nodes: Vec<u32>,
    pub total_cost: f64,
    pub expected_rtt_ms: f64,
    pub hop_count: u32,
}

fn validate_policy(policy: &RoutePolicy) -> Result<(), CoreError> {
    for (name, val) in [
        ("policy.alpha", policy.alpha),
        ("policy.beta", policy.beta),
        ("policy.gamma", policy.gamma),
    ] {
        if !val.is_finite() || val < 0.0 {
            return Err(CoreError::new(
                CoreErrorCode::ErrInvalidPolicy,
                format!("Policy weight {name} must be finite and >= 0."),
                name,
            ));
        }
    }
    if !policy.max_error_rate.is_finite()
        || policy.max_error_rate <= 0.0
        || policy.max_error_rate > 1.0
    {
        return Err(CoreError::new(
            CoreErrorCode::ErrInvalidPolicy,
            "policy.max_error_rate must lie in (0.0, 1.0].",
            "policy.max_error_rate",
        ));
    }
    if !policy.max_cost_budget.is_finite() || policy.max_cost_budget <= 0.0 {
        return Err(CoreError::new(
            CoreErrorCode::ErrInvalidPolicy,
            "policy.max_cost_budget must be finite and > 0.",
            "policy.max_cost_budget",
        ));
    }
    Ok(())
}

/// Compute strictly non-negative edge cost with hyperbolic error-rate barrier.
#[inline]
pub fn compute_penalized_edge_cost(
    rtt_ms: f64,
    jitter_ms: f64,
    error_rate: f64,
    policy: &RoutePolicy,
) -> f64 {
    let clamped = error_rate.min(BARRIER_MAX_CLAMP);
    let penalty = error_rate / (1.0 - clamped);
    policy.alpha * rtt_ms + policy.beta * jitter_ms + policy.gamma * penalty
}

/// Select minimum-cost reliable route in O((V + E) log V) using flat indexed heap.
#[allow(clippy::too_many_arguments)]
pub fn route_pick(
    row_ptr: &[u32],
    col_idx: &[u32],
    edge_rtt_ms: &[f32],
    edge_jitter_ms: &[f32],
    edge_error_rate: &[f32],
    edge_alive_mask: &[u8],
    source_id: u32,
    target_id: u32,
    policy: Option<&RoutePolicy>,
    workspace: Option<&mut RouteWorkspace>,
) -> Result<RouteDecision, CoreError> {
    let active_policy = policy.copied().unwrap_or_default();
    validate_policy(&active_policy)?;
    validate_csr_structure(row_ptr, col_idx, None, "")?;

    let n_nodes = row_ptr.len() - 1;
    let n_edges = col_idx.len();
    let src_u = source_id as usize;
    let dst_u = target_id as usize;
    if src_u >= n_nodes || dst_u >= n_nodes {
        return Err(CoreError::new(
            CoreErrorCode::ErrNodeOutOfRange,
            format!("source_id={source_id} or target_id={target_id} outside [0, {n_nodes})."),
            "source_id",
        ));
    }

    if edge_rtt_ms.len() != n_edges
        || edge_jitter_ms.len() != n_edges
        || edge_error_rate.len() != n_edges
        || edge_alive_mask.len() != n_edges
    {
        return Err(CoreError::new(
            CoreErrorCode::ErrDimensionMismatch,
            format!("All edge telemetry buffers must match n_edges={n_edges}."),
            "edge_metrics",
        ));
    }

    for &v in edge_rtt_ms {
        if !v.is_finite() || v < 0.0 {
            return Err(CoreError::new(
                CoreErrorCode::ErrInvalidMetricValue,
                "edge_rtt_ms must contain finite values >= 0.",
                "edge_rtt_ms",
            ));
        }
    }
    for &v in edge_jitter_ms {
        if !v.is_finite() || v < 0.0 {
            return Err(CoreError::new(
                CoreErrorCode::ErrInvalidMetricValue,
                "edge_jitter_ms must contain finite values >= 0.",
                "edge_jitter_ms",
            ));
        }
    }
    for &v in edge_error_rate {
        if !v.is_finite() || v < 0.0 || v > 1.0 {
            return Err(CoreError::new(
                CoreErrorCode::ErrInvalidMetricValue,
                "edge_error_rate must contain finite values in [0.0, 1.0].",
                "edge_error_rate",
            ));
        }
    }

    if source_id == target_id {
        return Ok(RouteDecision {
            reachable: true,
            fallback_offline: false,
            path_nodes: vec![source_id],
            total_cost: 0.0,
            expected_rtt_ms: 0.0,
            hop_count: 0,
        });
    }

    let mut owned_ws;
    let ws = match workspace {
        Some(w) => w,
        None => {
            owned_ws = RouteWorkspace::new(n_nodes);
            &mut owned_ws
        }
    };
    ws.prepare(n_nodes);

    ws.dist[src_u] = 0.0;
    ws.rtt_acc[src_u] = 0.0;
    ws.hops[src_u] = 0;
    ws.parent[src_u] = source_id as i32;

    let mut heap_size = heap_push_or_decrease(
        source_id,
        0,
        &mut ws.heap_nodes,
        &mut ws.heap_pos,
        &ws.dist,
        &ws.hops,
        &ws.parent,
    );

    let max_err_cutoff = active_policy.max_error_rate;
    while heap_size > 0 {
        let (u, new_size) = heap_pop_min(
            heap_size,
            &mut ws.heap_nodes,
            &mut ws.heap_pos,
            &ws.dist,
            &ws.hops,
            &ws.parent,
        );
        heap_size = new_size;
        let u_usize = u as usize;
        if u == target_id {
            break;
        }

        ws.settled_bits[u_usize >> 5] |= 1u32 << (u_usize & 31);
        let u_dist = ws.dist[u_usize];
        if u_dist > active_policy.max_cost_budget {
            break;
        }

        let u_rtt = ws.rtt_acc[u_usize];
        let u_hops = ws.hops[u_usize];
        let e_start = row_ptr[u_usize] as usize;
        let e_end = row_ptr[u_usize + 1] as usize;

        for e_idx in e_start..e_end {
            if edge_alive_mask[e_idx] == 0 {
                continue;
            }
            let err_rate = edge_error_rate[e_idx] as f64;
            if err_rate >= max_err_cutoff {
                continue;
            }
            let v = col_idx[e_idx];
            let v_usize = v as usize;
            if (ws.settled_bits[v_usize >> 5] & (1u32 << (v_usize & 31))) != 0 {
                continue;
            }

            let step_rtt = edge_rtt_ms[e_idx] as f64;
            let step_cost = compute_penalized_edge_cost(
                step_rtt,
                edge_jitter_ms[e_idx] as f64,
                err_rate,
                &active_policy,
            );
            let cand_dist = u_dist + step_cost;
            let cand_hops = u_hops + 1;
            let curr_dist = ws.dist[v_usize];

            let mut improves = false;
            if cand_dist + COST_TIE_EPSILON < curr_dist {
                improves = true;
            } else if (cand_dist - curr_dist).abs() <= COST_TIE_EPSILON
                && (cand_hops < ws.hops[v_usize]
                    || (cand_hops == ws.hops[v_usize] && (u as i32) < ws.parent[v_usize]))
            {
                improves = true;
            }

            if improves {
                ws.dist[v_usize] = cand_dist;
                ws.rtt_acc[v_usize] = u_rtt + step_rtt;
                ws.hops[v_usize] = cand_hops;
                ws.parent[v_usize] = u as i32;
                heap_size = heap_push_or_decrease(
                    v,
                    heap_size,
                    &mut ws.heap_nodes,
                    &mut ws.heap_pos,
                    &ws.dist,
                    &ws.hops,
                    &ws.parent,
                );
            }
        }
    }

    let final_cost = ws.dist[dst_u];
    if !final_cost.is_finite() || final_cost > active_policy.max_cost_budget {
        return Ok(RouteDecision {
            reachable: false,
            fallback_offline: true,
            path_nodes: Vec::new(),
            total_cost: f64::INFINITY,
            expected_rtt_ms: f64::INFINITY,
            hop_count: 0,
        });
    }

    let total_hops = ws.hops[dst_u] as usize;
    let mut path = vec![0u32; total_hops + 1];
    let mut cursor = dst_u as i32;
    for write_pos in (0..=total_hops).rev() {
        path[write_pos] = cursor as u32;
        cursor = ws.parent[cursor as usize];
    }

    Ok(RouteDecision {
        reachable: true,
        fallback_offline: false,
        path_nodes: path,
        total_cost: final_cost,
        expected_rtt_ms: ws.rtt_acc[dst_u],
        hop_count: total_hops as u32,
    })
}
