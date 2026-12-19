# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 ForjaLabs
"""Compressed Sparse Row (CSR) validation and O(V + E) contiguous construction."""

from __future__ import annotations

from array import array
from dataclasses import dataclass
from typing import Sequence

from forjasync.core.buffers import (
    Float32Buffer,
    Uint32Buffer,
    to_float32_buffer,
    to_uint32_buffer,
)
from forjasync.core.errors import CoreError, CoreErrorCode, Result


@dataclass(frozen=True, slots=True)
class CsrMatrix:
    """Immutable contiguous Compressed Sparse Row representation."""

    n_rows: int
    n_cols: int
    row_ptr: Uint32Buffer
    col_idx: Uint32Buffer
    values: Float32Buffer | None = None


def validate_csr_structure(
    row_ptr: Uint32Buffer,
    col_idx: Uint32Buffer,
    n_cols: int | None = None,
    field_prefix: str = "",
) -> CoreError | None:
    """Verify monotonic row_ptr bounds and valid column indices in O(V + E)."""
    prefix = f"{field_prefix}." if field_prefix else ""
    if len(row_ptr) == 0:
        return CoreError(
            code=CoreErrorCode.ERR_INVALID_CSR_SHAPE,
            message="CSR row_ptr must contain at least 1 element (n_rows + 1).",
            field=f"{prefix}row_ptr",
        )
    if row_ptr[0] != 0:
        return CoreError(
            code=CoreErrorCode.ERR_INVALID_CSR_SHAPE,
            message=f"CSR row_ptr[0] must equal 0, got {row_ptr[0]}.",
            field=f"{prefix}row_ptr",
        )

    n_rows = len(row_ptr) - 1
    effective_cols = n_rows if n_cols is None else n_cols
    prev = 0
    for idx in range(1, len(row_ptr)):
        curr = row_ptr[idx]
        if curr < prev:
            return CoreError(
                code=CoreErrorCode.ERR_INVALID_CSR_SHAPE,
                message=f"CSR row_ptr is not monotonic at index {idx} ({curr} < {prev}).",
                field=f"{prefix}row_ptr",
            )
        prev = curr

    if prev != len(col_idx):
        return CoreError(
            code=CoreErrorCode.ERR_INVALID_CSR_SHAPE,
            message=f"CSR row_ptr[-1] ({prev}) does not match len(col_idx) ({len(col_idx)}).",
            field=f"{prefix}col_idx",
        )

    if len(col_idx) > 0 and max(col_idx) >= effective_cols:
        return CoreError(
            code=CoreErrorCode.ERR_NODE_OUT_OF_RANGE,
            message=f"CSR target index exceeds bounds for n_cols={effective_cols}.",
            field=f"{prefix}col_idx",
        )
    return None


def build_csr_graph(
    n_nodes: int,
    sources: Sequence[int] | Uint32Buffer,
    targets: Sequence[int] | Uint32Buffer,
    edge_values: Sequence[float] | Float32Buffer | None = None,
) -> Result[CsrMatrix]:
    """Build a contiguous CSR graph/matrix from flat edge lists via O(V + E) counting sort."""
    if n_nodes < 0:
        return Result.failure(
            CoreErrorCode.ERR_INVALID_CSR_SHAPE,
            "n_nodes must be non-negative.",
            "n_nodes",
        )
    src_buf, err = to_uint32_buffer(sources, "sources")
    if err is not None or src_buf is None:
        return Result.failure(
            err.code if err else CoreErrorCode.ERR_INVALID_METRIC_VALUE,
            err.message if err else "Invalid sources.",
            "sources",
        )
    dst_buf, err = to_uint32_buffer(targets, "targets")
    if err is not None or dst_buf is None:
        return Result.failure(
            err.code if err else CoreErrorCode.ERR_INVALID_METRIC_VALUE,
            err.message if err else "Invalid targets.",
            "targets",
        )
    if len(src_buf) != len(dst_buf):
        return Result.failure(
            CoreErrorCode.ERR_DIMENSION_MISMATCH,
            "sources and targets must have identical length.",
            "targets",
        )

    val_buf: Float32Buffer | None = None
    if edge_values is not None:
        val_buf, err = to_float32_buffer(edge_values, "edge_values")
        if err is not None or val_buf is None:
            return Result.failure(
                err.code if err else CoreErrorCode.ERR_INVALID_METRIC_VALUE,
                err.message if err else "Invalid edge_values.",
                "edge_values",
            )
        if len(val_buf) != len(src_buf):
            return Result.failure(
                CoreErrorCode.ERR_DIMENSION_MISMATCH,
                "edge_values length must match sources length.",
                "edge_values",
            )

    n_edges = len(src_buf)
    row_ptr: Uint32Buffer = array("I", [0]) * (n_nodes + 1)
    for idx in range(n_edges):
        u = src_buf[idx]
        v = dst_buf[idx]
        if u >= n_nodes or v >= n_nodes:
            return Result.failure(
                CoreErrorCode.ERR_NODE_OUT_OF_RANGE,
                f"Edge ({u} -> {v}) exceeds n_nodes={n_nodes}.",
                "sources",
            )
        row_ptr[u + 1] += 1

    for node_id in range(n_nodes):
        row_ptr[node_id + 1] += row_ptr[node_id]

    write_cursor: Uint32Buffer = array("I", row_ptr[:n_nodes])
    col_idx: Uint32Buffer = array("I", [0]) * n_edges
    sorted_vals: Float32Buffer | None = (
        array("f", [0.0]) * n_edges if val_buf is not None else None
    )

    for idx in range(n_edges):
        u = src_buf[idx]
        dest_slot = write_cursor[u]
        col_idx[dest_slot] = dst_buf[idx]
        if sorted_vals is not None and val_buf is not None:
            sorted_vals[dest_slot] = val_buf[idx]
        write_cursor[u] = dest_slot + 1

    return Result.success(
        CsrMatrix(
            n_rows=n_nodes,
            n_cols=n_nodes,
            row_ptr=row_ptr,
            col_idx=col_idx,
            values=sorted_vals,
        )
    )
