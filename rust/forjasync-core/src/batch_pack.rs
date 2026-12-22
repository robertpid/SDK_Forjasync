// SPDX-License-Identifier: Apache-2.0
// Copyright (c) 2026 ForjaLabs

//! Primitive 4: Deterministic idempotent deduplication, Kahn cycle isolation, and causal batching.

use std::collections::{HashMap, HashSet};

use crate::errors::{CoreError, CoreErrorCode};
use crate::hashing::fnv1a_64;

const MAX_PRIORITY_BUCKET: usize = 7;

/// Reusable scratchpad for topological batch packing.
#[derive(Debug, Clone)]
pub struct BatchWorkspace {
    pub remap: Vec<u32>,
    pub in_degree: Vec<u32>,
    pub topo_order: Vec<u32>,
    pub bucket_queues: [Vec<u32>; 8],
    pub bucket_tails: [usize; 8],
}

impl BatchWorkspace {
    pub fn new(initial_ops: usize) -> Self {
        let cap = initial_ops.max(1);
        Self {
            remap: vec![0; cap],
            in_degree: vec![0; cap],
            topo_order: vec![0; cap],
            bucket_queues: [
                vec![0; cap],
                vec![0; cap],
                vec![0; cap],
                vec![0; cap],
                vec![0; cap],
                vec![0; cap],
                vec![0; cap],
                vec![0; cap],
            ],
            bucket_tails: [0; 8],
        }
    }

    pub fn prepare(&mut self, n_ops: usize) {
        let cap = n_ops.max(1);
        if self.remap.len() < cap {
            self.remap.resize(cap, 0);
            self.in_degree.resize(cap, 0);
            self.topo_order.resize(cap, 0);
            for bq in &mut self.bucket_queues {
                bq.resize(cap, 0);
            }
        }
        self.in_degree[..n_ops].fill(0);
        self.bucket_tails.fill(0);
    }
}

/// Causally ordered batches, deduplicated operation IDs, and isolated cyclic IDs.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct BatchPackResult {
    pub batches: Vec<Vec<u32>>,
    pub deduplicated_op_ids: Vec<u32>,
    pub quarantined_op_ids: Vec<u32>,
}

/// Deduplicate, topologically sort with 8-bucket Kahn O(M + E), quarantine cycles, and pack.
#[allow(clippy::too_many_arguments)]
pub fn batch_pack(
    op_ids: &[u32],
    op_sizes_bytes: &[u32],
    op_priorities: &[u8],
    idempotency_keys: &[&[u8]],
    dep_sources: &[u32],
    dep_targets: &[u32],
    max_batch_bytes: u32,
    max_batch_ops: usize,
    workspace: Option<&mut BatchWorkspace>,
) -> Result<BatchPackResult, CoreError> {
    if max_batch_bytes == 0 || max_batch_ops == 0 {
        return Err(CoreError::new(
            CoreErrorCode::ErrInvalidPolicy,
            "max_batch_bytes and max_batch_ops must be positive integers.",
            "max_batch_bytes",
        ));
    }
    let n_ops = op_ids.len();
    if op_sizes_bytes.len() != n_ops
        || op_priorities.len() != n_ops
        || idempotency_keys.len() != n_ops
    {
        return Err(CoreError::new(
            CoreErrorCode::ErrDimensionMismatch,
            "op_ids, op_sizes_bytes, op_priorities, and idempotency_keys must share length.",
            "idempotency_keys",
        ));
    }
    if dep_sources.len() != dep_targets.len() {
        return Err(CoreError::new(
            CoreErrorCode::ErrDimensionMismatch,
            "dep_sources and dep_targets must have equal length.",
            "dep_targets",
        ));
    }

    for (idx, &sz) in op_sizes_bytes.iter().enumerate() {
        if sz > max_batch_bytes {
            return Err(CoreError::new(
                CoreErrorCode::ErrOversizedOperation,
                format!("Operation at index {idx} ({sz} bytes) exceeds max_batch_bytes={max_batch_bytes}."),
                "op_sizes_bytes",
            ));
        }
    }

    for (&u, &v) in dep_sources.iter().zip(dep_targets.iter()) {
        if (u as usize) >= n_ops || (v as usize) >= n_ops {
            return Err(CoreError::new(
                CoreErrorCode::ErrNodeOutOfRange,
                format!("Dependency index ({u} -> {v}) out of range [0, {n_ops})."),
                "dep_sources",
            ));
        }
    }

    if n_ops == 0 {
        return Ok(BatchPackResult {
            batches: Vec::new(),
            deduplicated_op_ids: Vec::new(),
            quarantined_op_ids: Vec::new(),
        });
    }

    let mut owned_ws;
    let ws = match workspace {
        Some(w) => w,
        None => {
            owned_ws = BatchWorkspace::new(n_ops);
            &mut owned_ws
        }
    };
    ws.prepare(n_ops);

    // Phase 1: 64-bit FNV-1a canonical deduplication with exact byte collision check
    let mut hash_buckets: HashMap<u64, Vec<(usize, u32)>> = HashMap::with_capacity(n_ops);
    let mut canon_orig_idx: Vec<usize> = Vec::with_capacity(n_ops);
    let mut dedup_ids: Vec<u32> = Vec::new();

    for idx in 0..n_ops {
        let key_bytes = idempotency_keys[idx];
        if key_bytes.is_empty() {
            return Err(CoreError::new(
                CoreErrorCode::ErrEmptyIdempotencyKey,
                format!("Empty Idempotency-Key at index {idx}."),
                "idempotency_keys",
            ));
        }
        let digest = fnv1a_64(key_bytes);
        let chain = hash_buckets.entry(digest).or_default();
        let mut matched_canon: Option<u32> = None;
        for &(existing_orig, existing_canon) in chain.iter() {
            if idempotency_keys[existing_orig] == key_bytes {
                matched_canon = Some(existing_canon);
                break;
            }
        }
        if let Some(canon) = matched_canon {
            ws.remap[idx] = canon;
            dedup_ids.push(op_ids[idx]);
        } else {
            let new_canon = canon_orig_idx.len() as u32;
            canon_orig_idx.push(idx);
            chain.push((idx, new_canon));
            ws.remap[idx] = new_canon;
        }
    }

    let n_canon = canon_orig_idx.len();
    let mut seen_edges: HashSet<u64> = HashSet::with_capacity(dep_sources.len());
    let mut canon_src: Vec<u32> = Vec::with_capacity(dep_sources.len());
    let mut canon_dst: Vec<u32> = Vec::with_capacity(dep_sources.len());

    for (&raw_u, &raw_v) in dep_sources.iter().zip(dep_targets.iter()) {
        let u_c = ws.remap[raw_u as usize];
        let v_c = ws.remap[raw_v as usize];
        if u_c == v_c && raw_u != raw_v {
            continue;
        }
        let packed = ((u_c as u64) << 32) | (v_c as u64);
        if !seen_edges.insert(packed) {
            continue;
        }
        canon_src.push(u_c);
        canon_dst.push(v_c);
        ws.in_degree[v_c as usize] += 1;
    }

    let n_canon_edges = canon_src.len();
    let mut adj_ptr = vec![0u32; n_canon + 1];
    for &u_c in &canon_src {
        adj_ptr[(u_c as usize) + 1] += 1;
    }
    for c_idx in 0..n_canon {
        adj_ptr[c_idx + 1] += adj_ptr[c_idx];
    }
    let mut write_pos = adj_ptr[..n_canon].to_vec();
    let mut adj_col = vec![0u32; n_canon_edges];
    for (&u_c, &v_c) in canon_src.iter().zip(canon_dst.iter()) {
        let slot = write_pos[u_c as usize] as usize;
        adj_col[slot] = v_c;
        write_pos[u_c as usize] = (slot + 1) as u32;
    }

    // Phase 2: 8-Bucket Priority Kahn Topological Sort in O(U + E_c)
    let mut bucket_heads = [0usize; 8];
    let mut queued_total = 0usize;

    for (c_idx, &orig_i) in canon_orig_idx.iter().enumerate() {
        if ws.in_degree[c_idx] == 0 {
            let prio = (op_priorities[orig_i] as usize).min(MAX_PRIORITY_BUCKET);
            let tail = ws.bucket_tails[prio];
            ws.bucket_queues[prio][tail] = c_idx as u32;
            ws.bucket_tails[prio] = tail + 1;
            queued_total += 1;
        }
    }

    let mut topo_len = 0usize;
    while queued_total > 0 {
        let mut chosen_bucket = 0usize;
        while chosen_bucket <= MAX_PRIORITY_BUCKET {
            if bucket_heads[chosen_bucket] < ws.bucket_tails[chosen_bucket] {
                break;
            }
            chosen_bucket += 1;
        }
        let head_idx = bucket_heads[chosen_bucket];
        let u_c = ws.bucket_queues[chosen_bucket][head_idx];
        bucket_heads[chosen_bucket] = head_idx + 1;
        queued_total -= 1;

        ws.topo_order[topo_len] = u_c;
        topo_len += 1;

        let start = adj_ptr[u_c as usize] as usize;
        let end = adj_ptr[(u_c as usize) + 1] as usize;
        for &v_c in &adj_col[start..end] {
            let v_usize = v_c as usize;
            ws.in_degree[v_usize] -= 1;
            if ws.in_degree[v_usize] == 0 {
                let orig_v = canon_orig_idx[v_usize];
                let v_prio = (op_priorities[orig_v] as usize).min(MAX_PRIORITY_BUCKET);
                let v_tail = ws.bucket_tails[v_prio];
                ws.bucket_queues[v_prio][v_tail] = v_c;
                ws.bucket_tails[v_prio] = v_tail + 1;
                queued_total += 1;
            }
        }
    }

    let mut quarantined_ids: Vec<u32> = Vec::new();
    if topo_len < n_canon {
        for (c_idx, &orig_i) in canon_orig_idx.iter().enumerate() {
            if ws.in_degree[c_idx] > 0 {
                quarantined_ids.push(op_ids[orig_i]);
            }
        }
    }

    // Phase 3: Causal sequential batch slicing
    let mut batches: Vec<Vec<u32>> = Vec::new();
    let mut current_batch: Vec<u32> = Vec::new();
    let mut current_bytes = 0u64;
    let max_bytes_u64 = max_batch_bytes as u64;

    for &c_u32 in ws.topo_order.iter().take(topo_len) {
        let c_idx = c_u32 as usize;
        let orig_i = canon_orig_idx[c_idx];
        let op_size = op_sizes_bytes[orig_i] as u64;
        let op_id = op_ids[orig_i];

        if !current_batch.is_empty()
            && (current_batch.len() + 1 > max_batch_ops
                || current_bytes + op_size > max_bytes_u64)
        {
            batches.push(current_batch);
            current_batch = Vec::new();
            current_bytes = 0;
        }
        current_batch.push(op_id);
        current_bytes += op_size;
    }
    if !current_batch.is_empty() {
        batches.push(current_batch);
    }

    Ok(BatchPackResult {
        batches,
        deduplicated_op_ids: dedup_ids,
        quarantined_op_ids: quarantined_ids,
    })
}
