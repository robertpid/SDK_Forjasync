// SPDX-License-Identifier: Apache-2.0
// Copyright (c) 2026 ForjaLabs

//! Flat indexed binary min-heap operating in-place over preallocated RouteWorkspace.

pub const COST_TIE_EPSILON: f64 = 1e-12;

#[inline]
pub fn is_node_higher_priority(
    node_a: usize,
    node_b: usize,
    dist: &[f64],
    hops: &[u32],
    parent: &[i32],
) -> bool {
    let cost_a = dist[node_a];
    let cost_b = dist[node_b];
    if cost_a + COST_TIE_EPSILON < cost_b {
        return true;
    }
    if cost_b + COST_TIE_EPSILON < cost_a {
        return false;
    }
    let hops_a = hops[node_a];
    let hops_b = hops[node_b];
    if hops_a != hops_b {
        return hops_a < hops_b;
    }
    let par_a = parent[node_a];
    let par_b = parent[node_b];
    if par_a != par_b {
        return par_a < par_b;
    }
    node_a < node_b
}

pub fn heap_sift_up(
    idx: usize,
    heap_nodes: &mut [u32],
    heap_pos: &mut [i32],
    dist: &[f64],
    hops: &[u32],
    parent: &[i32],
) {
    let node = heap_nodes[idx];
    let mut cur = idx;
    while cur > 0 {
        let parent_idx = (cur - 1) >> 1;
        let parent_node = heap_nodes[parent_idx];
        if !is_node_higher_priority(node as usize, parent_node as usize, dist, hops, parent) {
            break;
        }
        heap_nodes[cur] = parent_node;
        heap_pos[parent_node as usize] = cur as i32;
        cur = parent_idx;
    }
    heap_nodes[cur] = node;
    heap_pos[node as usize] = cur as i32;
}

pub fn heap_sift_down(
    idx: usize,
    heap_size: usize,
    heap_nodes: &mut [u32],
    heap_pos: &mut [i32],
    dist: &[f64],
    hops: &[u32],
    parent: &[i32],
) {
    let node = heap_nodes[idx];
    let mut cur = idx;
    let half = heap_size >> 1;
    while cur < half {
        let left = (cur << 1) + 1;
        let right = left + 1;
        let mut best_child = left;
        let mut best_node = heap_nodes[left];
        if right < heap_size {
            let right_node = heap_nodes[right];
            if is_node_higher_priority(
                right_node as usize,
                best_node as usize,
                dist,
                hops,
                parent,
            ) {
                best_child = right;
                best_node = right_node;
            }
        }
        if !is_node_higher_priority(best_node as usize, node as usize, dist, hops, parent) {
            break;
        }
        heap_nodes[cur] = best_node;
        heap_pos[best_node as usize] = cur as i32;
        cur = best_child;
    }
    heap_nodes[cur] = node;
    heap_pos[node as usize] = cur as i32;
}

pub fn heap_push_or_decrease(
    node: u32,
    heap_size: usize,
    heap_nodes: &mut [u32],
    heap_pos: &mut [i32],
    dist: &[f64],
    hops: &[u32],
    parent: &[i32],
) -> usize {
    let existing_idx = heap_pos[node as usize];
    if existing_idx >= 0 {
        heap_sift_up(existing_idx as usize, heap_nodes, heap_pos, dist, hops, parent);
        return heap_size;
    }
    heap_nodes[heap_size] = node;
    heap_pos[node as usize] = heap_size as i32;
    heap_sift_up(heap_size, heap_nodes, heap_pos, dist, hops, parent);
    heap_size + 1
}

pub fn heap_pop_min(
    heap_size: usize,
    heap_nodes: &mut [u32],
    heap_pos: &mut [i32],
    dist: &[f64],
    hops: &[u32],
    parent: &[i32],
) -> (u32, usize) {
    let top_node = heap_nodes[0];
    heap_pos[top_node as usize] = -1;
    let new_size = heap_size - 1;
    if new_size > 0 {
        let last_node = heap_nodes[new_size];
        heap_nodes[0] = last_node;
        heap_pos[last_node as usize] = 0;
        heap_sift_down(0, new_size, heap_nodes, heap_pos, dist, hops, parent);
    }
    (top_node, new_size)
}
