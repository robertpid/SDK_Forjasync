// SPDX-License-Identifier: Apache-2.0
// Copyright (c) 2026 ForjaLabs

//! Primitive 1: Selective dependency cache invalidation via bounded CSR Bitset BFS.

use crate::csr::validate_csr_structure;
use crate::errors::{CoreError, CoreErrorCode};

/// Reusable zero-allocation scratchpad for bounded BFS traversal.
#[derive(Debug, Clone)]
pub struct GraphWorkspace {
    pub queue_nodes: Vec<u32>,
    pub queue_depths: Vec<u32>,
    pub visited_bits: Vec<u32>,
}

impl GraphWorkspace {
    pub fn new(initial_capacity: usize) -> Self {
        let cap = initial_capacity.max(1);
        let words = (cap + 31) >> 5;
        Self {
            queue_nodes: vec![0; cap],
            queue_depths: vec![0; cap],
            visited_bits: vec![0; words],
        }
    }

    pub fn prepare(&mut self, n_nodes: usize) {
        if self.queue_nodes.len() < n_nodes {
            self.queue_nodes.resize(n_nodes, 0);
            self.queue_depths.resize(n_nodes, 0);
        }
        let needed_words = (n_nodes.max(1) + 31) >> 5;
        if self.visited_bits.len() < needed_words {
            self.visited_bits.resize(needed_words, 0);
        }
        self.visited_bits[..needed_words].fill(0);
    }
}

/// Deterministic BFS invalidation output.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct InvalidationResult {
    pub invalidated_ids: Vec<u32>,
    pub depth_reached: u32,
    pub visited_count: usize,
}

/// Compute bounded transitive invalidation closure in O(V_reach + E_reach) time.
pub fn graph_invalidate(
    row_ptr: &[u32],
    col_idx: &[u32],
    dirty_roots: &[u32],
    max_depth: u32,
    workspace: Option<&mut GraphWorkspace>,
) -> Result<InvalidationResult, CoreError> {
    validate_csr_structure(row_ptr, col_idx, None, "")?;

    let n_nodes = row_ptr.len() - 1;
    for &root_id in dirty_roots {
        if (root_id as usize) >= n_nodes {
            return Err(CoreError::new(
                CoreErrorCode::ErrNodeOutOfRange,
                format!("Root node {root_id} exceeds graph node count {n_nodes}."),
                "dirty_roots",
            ));
        }
    }

    if dirty_roots.is_empty() || n_nodes == 0 {
        return Ok(InvalidationResult {
            invalidated_ids: Vec::new(),
            depth_reached: 0,
            visited_count: 0,
        });
    }

    let mut owned_ws;
    let ws = match workspace {
        Some(w) => w,
        None => {
            owned_ws = GraphWorkspace::new(n_nodes);
            &mut owned_ws
        }
    };
    ws.prepare(n_nodes);

    let mut head = 0usize;
    let mut tail = 0usize;
    for &root_id in dirty_roots {
        let r = root_id as usize;
        let word = r >> 5;
        let mask = 1u32 << (r & 31);
        if (ws.visited_bits[word] & mask) == 0 {
            ws.visited_bits[word] |= mask;
            ws.queue_nodes[tail] = root_id;
            ws.queue_depths[tail] = 0;
            tail += 1;
        }
    }

    let mut depth_reached = 0u32;
    while head < tail {
        let curr_node = ws.queue_nodes[head] as usize;
        let curr_depth = ws.queue_depths[head];
        head += 1;

        if curr_depth >= max_depth {
            continue;
        }

        let next_depth = curr_depth + 1;
        let edge_start = row_ptr[curr_node] as usize;
        let edge_end = row_ptr[curr_node + 1] as usize;
        for &neighbor in &col_idx[edge_start..edge_end] {
            let n_usize = neighbor as usize;
            let word = n_usize >> 5;
            let mask = 1u32 << (n_usize & 31);
            if (ws.visited_bits[word] & mask) == 0 {
                ws.visited_bits[word] |= mask;
                ws.queue_nodes[tail] = neighbor;
                ws.queue_depths[tail] = next_depth;
                tail += 1;
                if next_depth > depth_reached {
                    depth_reached = next_depth;
                }
            }
        }
    }

    Ok(InvalidationResult {
        invalidated_ids: ws.queue_nodes[..tail].to_vec(),
        depth_reached,
        visited_count: tail,
    })
}
