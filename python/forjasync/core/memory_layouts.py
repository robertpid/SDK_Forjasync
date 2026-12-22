# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 ForjaLabs
"""Contiguous memory layouts and zero-reallocation Workspace for dual CSR/dense SpMV."""

from __future__ import annotations

from array import array
from dataclasses import dataclass

from forjasync.core.buffers import Float32Buffer, Uint8Buffer, Uint32Buffer
from forjasync.core.csr import CsrMatrix
from forjasync.core.errors import CoreErrorCode, Result


@dataclass(frozen=True, slots=True)
class PartitionBlockLayout:
    """Metadata and memory footprint for a single row-block / subgraph partition."""

    block_id: int
    row_start: int
    row_end: int
    col_min: int
    col_span: int
    nnz: int
    is_dense: bool
    m_sparse_bytes: int
    m_dense_bytes: int
    estimated_cache_misses: int
    partition_cuts: int
    sparse_cost_ns: float
    dense_cost_ns: float


@dataclass(frozen=True, slots=True)
class DualPartitionPlan:
    """Complete deterministic partition & layout decision under memory budget M."""

    n_nodes: int
    block_size: int
    perm: Uint32Buffer
    inv_perm: Uint32Buffer
    blocks: tuple[PartitionBlockLayout, ...]
    dense_mask: Uint8Buffer
    total_memory_bytes: int
    memory_budget_bytes: int
    within_memory_budget: bool
    partition_cuts: int
    estimated_cache_misses: int
    estimated_latency_ns: float
    baseline_latency_ns: float
    plan_time_ns: int


@dataclass(frozen=True, slots=True)
class CompiledDualLayout:
    """Preallocated contiguous buffers separating dense tiles and sparse CSR rows."""

    n_nodes: int
    perm: Uint32Buffer
    inv_perm: Uint32Buffer
    row_is_dense: Uint8Buffer
    row_dense_offset: Uint32Buffer
    row_dense_col_start: Uint32Buffer
    row_dense_width: Uint32Buffer
    dense_tiles_flat: Float32Buffer
    sparse_row_ptr: Uint32Buffer
    sparse_col_idx: Uint32Buffer
    sparse_values: Float32Buffer
    total_memory_bytes: int
    compile_time_ns: int


class DualEngineWorkspace:
    """Reusable scratchpad guaranteeing zero reallocations in the SpMV critical path."""

    __slots__ = ("perm_x", "perm_y", "y_out")

    def __init__(self, initial_nodes: int = 256) -> None:
        cap = max(1, initial_nodes)
        self.perm_x: Float32Buffer = array("f", [0.0]) * cap
        self.perm_y: Float32Buffer = array("f", [0.0]) * cap
        self.y_out: Float32Buffer = array("f", [0.0]) * cap

    def prepare(self, n_nodes: int) -> None:
        """Ensure scratch buffers fit n_nodes and zero-reset output vectors in-place."""
        if len(self.y_out) < n_nodes:
            grow = n_nodes - len(self.y_out)
            self.perm_x.extend(array("f", [0.0]) * grow)
            self.perm_y.extend(array("f", [0.0]) * grow)
            self.y_out.extend(array("f", [0.0]) * grow)
        for idx in range(n_nodes):
            self.perm_y[idx] = 0.0
            self.y_out[idx] = 0.0


def compile_dual_layout(
    matrix: CsrMatrix,
    plan: DualPartitionPlan,
) -> Result[CompiledDualLayout]:
    """Materialize contiguous dense tiles and sparse CSR rows from a DualPartitionPlan."""
    import time

    t0 = time.perf_counter_ns()
    n_nodes = matrix.n_rows
    if n_nodes != plan.n_nodes:
        return Result.failure(
            CoreErrorCode.ERR_DIMENSION_MISMATCH,
            f"Matrix n_rows ({n_nodes}) != plan.n_nodes ({plan.n_nodes}).",
            "plan",
        )

    src_row_ptr = matrix.row_ptr
    src_col_idx = matrix.col_idx
    src_vals = (
        matrix.values
        if matrix.values is not None
        else array("f", [1.0]) * len(src_col_idx)
    )
    perm = plan.perm
    inv_perm = plan.inv_perm

    row_is_dense: Uint8Buffer = array("B", [0]) * n_nodes
    row_dense_offset: Uint32Buffer = array("I", [0]) * n_nodes
    row_dense_col_start: Uint32Buffer = array("I", [0]) * n_nodes
    row_dense_width: Uint32Buffer = array("I", [0]) * n_nodes

    total_dense_floats = 0
    total_sparse_nnz = 0
    for block in plan.blocks:
        if block.is_dense and block.col_span > 0:
            for p_row in range(block.row_start, block.row_end):
                row_is_dense[p_row] = 1
                row_dense_offset[p_row] = total_dense_floats
                row_dense_col_start[p_row] = block.col_min
                row_dense_width[p_row] = block.col_span
                total_dense_floats += block.col_span
        else:
            total_sparse_nnz += block.nnz

    dense_tiles_flat: Float32Buffer = array("f", [0.0]) * total_dense_floats
    sparse_row_ptr: Uint32Buffer = array("I", [0]) * (n_nodes + 1)
    sparse_col_idx: Uint32Buffer = array("I", [0]) * total_sparse_nnz
    sparse_values: Float32Buffer = array("f", [0.0]) * total_sparse_nnz

    sparse_cursor = 0
    for p_row in range(n_nodes):
        orig_row = inv_perm[p_row]
        e_start = src_row_ptr[orig_row]
        e_end = src_row_ptr[orig_row + 1]
        sparse_row_ptr[p_row] = sparse_cursor

        if row_is_dense[p_row] == 1:
            tile_base = row_dense_offset[p_row]
            col_min = row_dense_col_start[p_row]
            for e_idx in range(e_start, e_end):
                p_col = perm[src_col_idx[e_idx]]
                dense_tiles_flat[tile_base + (p_col - col_min)] += src_vals[e_idx]
        else:
            # Sort permuted columns within each sparse row for sequential cache streaming
            row_len = e_end - e_start
            if row_len > 1:
                pairs = sorted(
                    (perm[src_col_idx[e_idx]], src_vals[e_idx])
                    for e_idx in range(e_start, e_end)
                )
                for p_col, val in pairs:
                    sparse_col_idx[sparse_cursor] = p_col
                    sparse_values[sparse_cursor] = val
                    sparse_cursor += 1
            elif row_len == 1:
                sparse_col_idx[sparse_cursor] = perm[src_col_idx[e_start]]
                sparse_values[sparse_cursor] = src_vals[e_start]
                sparse_cursor += 1

    sparse_row_ptr[n_nodes] = sparse_cursor
    used_bytes = (
        len(dense_tiles_flat) * 4
        + len(sparse_row_ptr) * 4
        + len(sparse_col_idx) * 4
        + len(sparse_values) * 4
        + len(row_is_dense)
    )
    elapsed_ns = time.perf_counter_ns() - t0

    return Result.success(
        CompiledDualLayout(
            n_nodes=n_nodes,
            perm=perm,
            inv_perm=inv_perm,
            row_is_dense=row_is_dense,
            row_dense_offset=row_dense_offset,
            row_dense_col_start=row_dense_col_start,
            row_dense_width=row_dense_width,
            dense_tiles_flat=dense_tiles_flat,
            sparse_row_ptr=sparse_row_ptr,
            sparse_col_idx=sparse_col_idx,
            sparse_values=sparse_values,
            total_memory_bytes=used_bytes,
            compile_time_ns=elapsed_ns,
        )
    )
