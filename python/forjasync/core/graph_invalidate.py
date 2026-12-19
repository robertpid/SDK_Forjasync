# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 ForjaLabs
"""Primitive 1: Selective dependency cache invalidation via bounded CSR Bitset BFS."""

from __future__ import annotations

from array import array
from dataclasses import dataclass
from typing import Sequence

from forjasync.core.buffers import (
    GraphWorkspace,
    Uint32Buffer,
    to_uint32_buffer,
)
from forjasync.core.csr import validate_csr_structure
from forjasync.core.errors import CoreErrorCode, Result


@dataclass(frozen=True, slots=True)
class InvalidationResult:
    """Deterministic BFS invalidation output over contiguous uint32 storage."""

    invalidated_ids: Uint32Buffer
    depth_reached: int
    visited_count: int


def graph_invalidate(
    row_ptr: Sequence[int] | Uint32Buffer,
    col_idx: Sequence[int] | Uint32Buffer,
    dirty_roots: Sequence[int] | Uint32Buffer,
    max_depth: int,
    workspace: GraphWorkspace | None = None,
) -> Result[InvalidationResult]:
    """Compute bounded transitive invalidation closure in O(V_reach + E_reach) time.

    Args:
        row_ptr: CSR row pointer buffer of length V + 1.
        col_idx: CSR column target buffer of length E.
        dirty_roots: Initial modified node IDs in [0, V).
        max_depth: Maximum propagation hops (0 restricts output to unique roots).
        workspace: Optional reusable GraphWorkspace for zero-allocation execution.

    Returns:
        Result wrapping InvalidationResult or a deterministic CoreError.
    """
    if isinstance(max_depth, bool) or not isinstance(max_depth, int) or max_depth < 0:
        return Result.failure(
            CoreErrorCode.ERR_INVALID_POLICY,
            "max_depth must be a non-negative integer.",
            "max_depth",
        )

    ptr_buf, err = to_uint32_buffer(row_ptr, "row_ptr")
    if err is not None or ptr_buf is None:
        return Result.failure(
            err.code if err else CoreErrorCode.ERR_INVALID_CSR_SHAPE,
            err.message if err else "Invalid row_ptr.",
            "row_ptr",
        )

    col_buf, err = to_uint32_buffer(col_idx, "col_idx")
    if err is not None or col_buf is None:
        return Result.failure(
            err.code if err else CoreErrorCode.ERR_INVALID_CSR_SHAPE,
            err.message if err else "Invalid col_idx.",
            "col_idx",
        )

    csr_err = validate_csr_structure(ptr_buf, col_buf)
    if csr_err is not None:
        return Result.failure(csr_err.code, csr_err.message, csr_err.field)

    roots_buf, err = to_uint32_buffer(dirty_roots, "dirty_roots")
    if err is not None or roots_buf is None:
        return Result.failure(
            err.code if err else CoreErrorCode.ERR_NODE_OUT_OF_RANGE,
            err.message if err else "Invalid dirty_roots.",
            "dirty_roots",
        )

    n_nodes = len(ptr_buf) - 1
    for root_id in roots_buf:
        if root_id >= n_nodes:
            return Result.failure(
                CoreErrorCode.ERR_NODE_OUT_OF_RANGE,
                f"Root node {root_id} exceeds graph node count {n_nodes}.",
                "dirty_roots",
            )

    if len(roots_buf) == 0 or n_nodes == 0:
        return Result.success(
            InvalidationResult(
                invalidated_ids=array("I"),
                depth_reached=0,
                visited_count=0,
            )
        )

    ws = workspace if workspace is not None else GraphWorkspace(n_nodes)
    ws.prepare(n_nodes)

    q_nodes = ws.queue_nodes
    q_depths = ws.queue_depths
    visited = ws.visited_bits

    head = 0
    tail = 0
    for root_id in roots_buf:
        word = root_id >> 5
        mask = 1 << (root_id & 31)
        if (visited[word] & mask) == 0:
            visited[word] |= mask
            q_nodes[tail] = root_id
            q_depths[tail] = 0
            tail += 1

    depth_reached = 0
    while head < tail:
        curr_node = q_nodes[head]
        curr_depth = q_depths[head]
        head += 1

        if curr_depth >= max_depth:
            continue

        next_depth = curr_depth + 1
        edge_start = ptr_buf[curr_node]
        edge_end = ptr_buf[curr_node + 1]
        for edge_idx in range(edge_start, edge_end):
            neighbor = col_buf[edge_idx]
            word = neighbor >> 5
            mask = 1 << (neighbor & 31)
            if (visited[word] & mask) == 0:
                visited[word] |= mask
                q_nodes[tail] = neighbor
                q_depths[tail] = next_depth
                tail += 1
                if next_depth > depth_reached:
                    depth_reached = next_depth

    return Result.success(
        InvalidationResult(
            invalidated_ids=array("I", q_nodes[:tail]),
            depth_reached=depth_reached,
            visited_count=tail,
        )
    )
