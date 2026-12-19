# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 ForjaLabs
"""Flat indexed binary min-heap operating in-place over preallocated RouteWorkspace."""

from __future__ import annotations

from forjasync.core.buffers import Float64Buffer, Int32Buffer, Uint32Buffer

COST_TIE_EPSILON: float = 1e-12


def is_node_higher_priority(
    node_a: int,
    node_b: int,
    dist: Float64Buffer,
    hops: Uint32Buffer,
    parent: Int32Buffer,
) -> bool:
    """Deterministic total order: lower cost, then fewer hops, then lower parent/node ID."""
    cost_a = dist[node_a]
    cost_b = dist[node_b]
    if cost_a + COST_TIE_EPSILON < cost_b:
        return True
    if cost_b + COST_TIE_EPSILON < cost_a:
        return False

    hops_a = hops[node_a]
    hops_b = hops[node_b]
    if hops_a != hops_b:
        return hops_a < hops_b

    par_a = parent[node_a]
    par_b = parent[node_b]
    if par_a != par_b:
        return par_a < par_b
    return node_a < node_b


def heap_sift_up(
    idx: int,
    heap_nodes: Uint32Buffer,
    heap_pos: Int32Buffer,
    dist: Float64Buffer,
    hops: Uint32Buffer,
    parent: Int32Buffer,
) -> None:
    """Restore min-heap invariant upward from idx in O(log V) without allocations."""
    node = heap_nodes[idx]
    cur = idx
    while cur > 0:
        parent_idx = (cur - 1) >> 1
        parent_node = heap_nodes[parent_idx]
        if not is_node_higher_priority(node, parent_node, dist, hops, parent):
            break
        heap_nodes[cur] = parent_node
        heap_pos[parent_node] = cur
        cur = parent_idx
    heap_nodes[cur] = node
    heap_pos[node] = cur


def heap_sift_down(
    idx: int,
    heap_size: int,
    heap_nodes: Uint32Buffer,
    heap_pos: Int32Buffer,
    dist: Float64Buffer,
    hops: Uint32Buffer,
    parent: Int32Buffer,
) -> None:
    """Restore min-heap invariant downward from idx in O(log V) without allocations."""
    node = heap_nodes[idx]
    cur = idx
    half = heap_size >> 1
    while cur < half:
        left = (cur << 1) + 1
        right = left + 1
        best_child = left
        best_node = heap_nodes[left]
        if right < heap_size:
            right_node = heap_nodes[right]
            if is_node_higher_priority(right_node, best_node, dist, hops, parent):
                best_child = right
                best_node = right_node
        if not is_node_higher_priority(best_node, node, dist, hops, parent):
            break
        heap_nodes[cur] = best_node
        heap_pos[best_node] = cur
        cur = best_child
    heap_nodes[cur] = node
    heap_pos[node] = cur


def heap_push_or_decrease(
    node: int,
    heap_size: int,
    heap_nodes: Uint32Buffer,
    heap_pos: Int32Buffer,
    dist: Float64Buffer,
    hops: Uint32Buffer,
    parent: Int32Buffer,
) -> int:
    """Insert node or decrease its key in-place, returning updated heap_size."""
    existing_idx = heap_pos[node]
    if existing_idx >= 0:
        heap_sift_up(existing_idx, heap_nodes, heap_pos, dist, hops, parent)
        return heap_size

    heap_nodes[heap_size] = node
    heap_pos[node] = heap_size
    heap_sift_up(heap_size, heap_nodes, heap_pos, dist, hops, parent)
    return heap_size + 1


def heap_pop_min(
    heap_size: int,
    heap_nodes: Uint32Buffer,
    heap_pos: Int32Buffer,
    dist: Float64Buffer,
    hops: Uint32Buffer,
    parent: Int32Buffer,
) -> tuple[int, int]:
    """Pop and return (min_node, new_heap_size) in O(log V)."""
    top_node = heap_nodes[0]
    heap_pos[top_node] = -1
    new_size = heap_size - 1
    if new_size > 0:
        last_node = heap_nodes[new_size]
        heap_nodes[0] = last_node
        heap_pos[last_node] = 0
        heap_sift_down(0, new_size, heap_nodes, heap_pos, dist, hops, parent)
    return top_node, new_size
