# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 ForjaLabs
"""Primitive 3: L1 cache scoring via contiguous Float32 dot product and CSR prefetch."""

from __future__ import annotations

from array import array
from dataclasses import dataclass
import math
from typing import Sequence

from forjasync.core.buffers import (
    Float32Buffer,
    RankWorkspace,
    Uint32Buffer,
    to_float32_buffer,
    to_uint32_buffer,
)
from forjasync.core.csr import validate_csr_structure
from forjasync.core.errors import CoreErrorCode, Result


@dataclass(frozen=True, slots=True)
class CacheRankResult:
    """Top-K ranked item IDs and IEEE-754 float32 utility scores."""

    top_ids: Uint32Buffer
    top_scores: Float32Buffer


def _ranks_higher(score_a: float, id_a: int, score_b: float, id_b: int) -> bool:
    """Return True if candidate A strictly outranks candidate B (tie-break: lower ID)."""
    if score_a > score_b:
        return True
    if score_a < score_b:
        return False
    return id_a < id_b


def _topk_sift_down(
    idx: int,
    heap_len: int,
    heap_ids: Uint32Buffer,
    heap_scores: Float32Buffer,
) -> None:
    """Maintain bounded min-heap where root [0] holds the weakest retained item."""
    item_id = heap_ids[idx]
    item_score = heap_scores[idx]
    cur = idx
    half = heap_len >> 1
    while cur < half:
        left = (cur << 1) + 1
        right = left + 1
        weakest_idx = left
        weakest_id = heap_ids[left]
        weakest_score = heap_scores[left]
        if right < heap_len:
            right_id = heap_ids[right]
            right_score = heap_scores[right]
            if _ranks_higher(weakest_score, weakest_id, right_score, right_id):
                weakest_idx = right
                weakest_id = right_id
                weakest_score = right_score
        if not _ranks_higher(item_score, item_id, weakest_score, weakest_id):
            break
        heap_ids[cur] = weakest_id
        heap_scores[cur] = weakest_score
        cur = weakest_idx
    heap_ids[cur] = item_id
    heap_scores[cur] = item_score


def _topk_sift_up(
    idx: int,
    heap_ids: Uint32Buffer,
    heap_scores: Float32Buffer,
) -> None:
    """Sift newly appended element upward in bounded min-heap."""
    item_id = heap_ids[idx]
    item_score = heap_scores[idx]
    cur = idx
    while cur > 0:
        parent_idx = (cur - 1) >> 1
        parent_id = heap_ids[parent_idx]
        parent_score = heap_scores[parent_idx]
        if not _ranks_higher(parent_score, parent_id, item_score, item_id):
            break
        heap_ids[cur] = parent_id
        heap_scores[cur] = parent_score
        cur = parent_idx
    heap_ids[cur] = item_id
    heap_scores[cur] = item_score


def cache_rank(
    features_flat: Sequence[float] | Float32Buffer,
    n_items: int,
    dim: int,
    weights: Sequence[float] | Float32Buffer,
    cooc_row_ptr: Sequence[int] | Uint32Buffer,
    cooc_col_idx: Sequence[int] | Uint32Buffer,
    cooc_values: Sequence[float] | Float32Buffer,
    active_ids: Sequence[int] | Uint32Buffer,
    cooc_boost: float,
    top_k: int,
    workspace: RankWorkspace | None = None,
) -> Result[CacheRankResult]:
    """Rank items via contiguous dot product + sparse CSR co-occurrence boost in O(Nd + deg(A) + N log K)."""
    if (
        isinstance(n_items, bool)
        or isinstance(dim, bool)
        or isinstance(top_k, bool)
        or n_items < 0
        or dim < 0
        or top_k < 0
    ):
        return Result.failure(
            CoreErrorCode.ERR_INVALID_POLICY,
            "n_items, dim, and top_k must be non-negative integers.",
            "n_items",
        )
    if n_items > 0 and dim == 0:
        return Result.failure(
            CoreErrorCode.ERR_DIMENSION_MISMATCH,
            "Feature dimension dim must be >= 1 when n_items > 0.",
            "dim",
        )
    if not math.isfinite(cooc_boost) or cooc_boost < 0.0:
        return Result.failure(
            CoreErrorCode.ERR_INVALID_POLICY,
            "cooc_boost must be finite and >= 0.",
            "cooc_boost",
        )

    feat_buf, err = to_float32_buffer(features_flat, "features_flat")
    if err is not None or feat_buf is None:
        return Result.failure(
            err.code if err else CoreErrorCode.ERR_INVALID_METRIC_VALUE,
            err.message if err else "Invalid features_flat.",
            "features_flat",
        )
    weight_buf, err = to_float32_buffer(weights, "weights")
    if err is not None or weight_buf is None:
        return Result.failure(
            err.code if err else CoreErrorCode.ERR_INVALID_METRIC_VALUE,
            err.message if err else "Invalid weights.",
            "weights",
        )
    if len(feat_buf) != n_items * dim:
        return Result.failure(
            CoreErrorCode.ERR_DIMENSION_MISMATCH,
            f"features_flat length ({len(feat_buf)}) != n_items * dim ({n_items * dim}).",
            "features_flat",
        )
    if len(weight_buf) != dim:
        return Result.failure(
            CoreErrorCode.ERR_DIMENSION_MISMATCH,
            f"weights length ({len(weight_buf)}) != dim ({dim}).",
            "weights",
        )

    ptr_buf, err = to_uint32_buffer(cooc_row_ptr, "cooc_row_ptr")
    if err is not None or ptr_buf is None:
        return Result.failure(
            err.code if err else CoreErrorCode.ERR_INVALID_CSR_SHAPE,
            err.message if err else "Invalid cooc_row_ptr.",
            "cooc_row_ptr",
        )
    if len(ptr_buf) != n_items + 1:
        return Result.failure(
            CoreErrorCode.ERR_INVALID_CSR_SHAPE,
            f"cooc_row_ptr length ({len(ptr_buf)}) must equal n_items + 1 ({n_items + 1}).",
            "cooc_row_ptr",
        )

    col_buf, err = to_uint32_buffer(cooc_col_idx, "cooc_col_idx")
    if err is not None or col_buf is None:
        return Result.failure(
            err.code if err else CoreErrorCode.ERR_INVALID_CSR_SHAPE,
            err.message if err else "Invalid cooc_col_idx.",
            "cooc_col_idx",
        )
    csr_err = validate_csr_structure(ptr_buf, col_buf, n_cols=n_items, field_prefix="cooc")
    if csr_err is not None:
        return Result.failure(csr_err.code, csr_err.message, csr_err.field)

    val_buf, err = to_float32_buffer(
        cooc_values, "cooc_values", require_non_negative=True
    )
    if err is not None or val_buf is None:
        return Result.failure(
            err.code if err else CoreErrorCode.ERR_INVALID_METRIC_VALUE,
            err.message if err else "Invalid cooc_values.",
            "cooc_values",
        )
    if len(val_buf) != len(col_buf):
        return Result.failure(
            CoreErrorCode.ERR_DIMENSION_MISMATCH,
            "cooc_values length must equal cooc_col_idx length.",
            "cooc_values",
        )

    act_buf, err = to_uint32_buffer(active_ids, "active_ids")
    if err is not None or act_buf is None:
        return Result.failure(
            err.code if err else CoreErrorCode.ERR_NODE_OUT_OF_RANGE,
            err.message if err else "Invalid active_ids.",
            "active_ids",
        )
    for act_id in act_buf:
        if act_id >= n_items:
            return Result.failure(
                CoreErrorCode.ERR_NODE_OUT_OF_RANGE,
                f"Active ID {act_id} exceeds n_items={n_items}.",
                "active_ids",
            )

    if n_items == 0 or top_k == 0:
        return Result.success(
            CacheRankResult(top_ids=array("I"), top_scores=array("f"))
        )

    k_eff = top_k if top_k < n_items else n_items
    ws = workspace if workspace is not None else RankWorkspace(n_items, k_eff)
    ws.prepare(n_items, k_eff)
    scores = ws.scores
    active_bits = ws.active_bits

    # Phase 1: Unrolled contiguous dot product X * w -> float32 scores buffer
    if dim == 8:
        w0, w1, w2, w3, w4, w5, w6, w7 = (
            weight_buf[0],
            weight_buf[1],
            weight_buf[2],
            weight_buf[3],
            weight_buf[4],
            weight_buf[5],
            weight_buf[6],
            weight_buf[7],
        )
        base = 0
        for item_idx in range(n_items):
            scores[item_idx] = (
                feat_buf[base] * w0
                + feat_buf[base + 1] * w1
                + feat_buf[base + 2] * w2
                + feat_buf[base + 3] * w3
                + feat_buf[base + 4] * w4
                + feat_buf[base + 5] * w5
                + feat_buf[base + 6] * w6
                + feat_buf[base + 7] * w7
            )
            base += 8
    else:
        unroll_limit = dim - (dim & 3)
        for item_idx in range(n_items):
            row_offset = item_idx * dim
            acc = 0.0
            col = 0
            while col < unroll_limit:
                base = row_offset + col
                acc += (
                    feat_buf[base] * weight_buf[col]
                    + feat_buf[base + 1] * weight_buf[col + 1]
                    + feat_buf[base + 2] * weight_buf[col + 2]
                    + feat_buf[base + 3] * weight_buf[col + 3]
                )
                col += 4
            while col < dim:
                acc += feat_buf[row_offset + col] * weight_buf[col]
                col += 1
            scores[item_idx] = acc

    # Phase 2: Sparse CSR co-occurrence boost over unique active context items
    if cooc_boost > 0.0 and len(act_buf) > 0 and len(col_buf) > 0:
        # Round boost scalar identically to float32 boundary
        boost_f32 = array("f", [cooc_boost])[0]
        for act_id in act_buf:
            word = act_id >> 5
            mask = 1 << (act_id & 31)
            if (active_bits[word] & mask) != 0:
                continue
            active_bits[word] |= mask
            start = ptr_buf[act_id]
            end = ptr_buf[act_id + 1]
            for nz_idx in range(start, end):
                target_item = col_buf[nz_idx]
                scores[target_item] = (
                    scores[target_item] + boost_f32 * val_buf[nz_idx]
                )

    # Phase 3: Bounded Min-Heap selection of size k_eff in O(N log K)
    heap_ids = ws.heap_ids
    heap_scores = ws.heap_scores
    heap_len = 0

    for item_idx in range(n_items):
        sc = scores[item_idx]
        if heap_len < k_eff:
            heap_ids[heap_len] = item_idx
            heap_scores[heap_len] = sc
            _topk_sift_up(heap_len, heap_ids, heap_scores)
            heap_len += 1
        elif _ranks_higher(sc, item_idx, heap_scores[0], heap_ids[0]):
            heap_ids[0] = item_idx
            heap_scores[0] = sc
            _topk_sift_down(0, k_eff, heap_ids, heap_scores)

    out_ids: Uint32Buffer = array("I", [0]) * k_eff
    out_scores: Float32Buffer = array("f", [0.0]) * k_eff
    rem = k_eff
    while rem > 0:
        rem -= 1
        out_ids[rem] = heap_ids[0]
        out_scores[rem] = heap_scores[0]
        if rem > 0:
            heap_ids[0] = heap_ids[rem]
            heap_scores[0] = heap_scores[rem]
            _topk_sift_down(0, rem, heap_ids, heap_scores)

    return Result.success(
        CacheRankResult(top_ids=out_ids, top_scores=out_scores)
    )
