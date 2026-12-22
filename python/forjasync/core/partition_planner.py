# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 ForjaLabs
"""Memory-coupled dual partition planner (CSR vs aligned dense blocks) with L(G, pi, M)."""

from __future__ import annotations

from array import array
from dataclasses import dataclass
import math
import time

from forjasync.core.buffers import Uint8Buffer, Uint32Buffer
from forjasync.core.csr import CsrMatrix, validate_csr_structure
from forjasync.core.errors import CoreError, CoreErrorCode, Result
from forjasync.core.memory_layouts import DualPartitionPlan, PartitionBlockLayout

CACHE_LINE_FLOATS: int = 16  # 64-byte L1 cache line / 4-byte float32


@dataclass(frozen=True, slots=True)
class MemoryLatencyPolicy:
    """Parameters for L(G, pi, M) = base + cache_miss + sync_cut + variance_penalty."""

    memory_budget_bytes: int = 4 * 1024 * 1024
    block_size: int = 32
    base_op_cost_ns: float = 2.0
    cache_miss_penalty_ns: float = 18.0
    sync_cut_penalty_ns: float = 6.0
    variance_penalty_weight: float = 0.35
    enable_reordering: bool = True
    strict_memory_budget: bool = False


def _validate_policy(policy: MemoryLatencyPolicy) -> CoreError | None:
    """Verify non-negativity and valid bounds on MemoryLatencyPolicy."""
    if policy.memory_budget_bytes <= 0:
        return CoreError(
            code=CoreErrorCode.ERR_INVALID_POLICY,
            message="memory_budget_bytes must be > 0.",
            field="policy.memory_budget_bytes",
        )
    if policy.block_size <= 0:
        return CoreError(
            code=CoreErrorCode.ERR_INVALID_POLICY,
            message="block_size must be > 0.",
            field="policy.block_size",
        )
    for name, val in (
        ("base_op_cost_ns", policy.base_op_cost_ns),
        ("cache_miss_penalty_ns", policy.cache_miss_penalty_ns),
        ("sync_cut_penalty_ns", policy.sync_cut_penalty_ns),
        ("variance_penalty_weight", policy.variance_penalty_weight),
    ):
        if not math.isfinite(val) or val < 0.0:
            return CoreError(
                code=CoreErrorCode.ERR_INVALID_POLICY,
                message=f"Policy parameter {name} must be finite and >= 0.",
                field=f"policy.{name}",
            )
    return None


def compute_locality_permutation(
    matrix: CsrMatrix,
    enable_reordering: bool,
) -> tuple[Uint32Buffer, Uint32Buffer]:
    """Compute a deterministic bijective node permutation pi on [0, n_nodes).

    Uses connected-component BFS seeded from highest-degree hubs (tie-broken by
    ascending node ID) to pack strongly coupled subgraphs into contiguous blocks,
    reducing cache misses and cross-partition cuts without sacrificing determinism.
    """
    n_nodes = matrix.n_rows
    perm: Uint32Buffer = array("I", range(n_nodes))
    inv_perm: Uint32Buffer = array("I", range(n_nodes))

    if not enable_reordering or n_nodes <= 1:
        return perm, inv_perm

    row_ptr = matrix.row_ptr
    col_idx = matrix.col_idx
    degrees = [row_ptr[u + 1] - row_ptr[u] for u in range(n_nodes)]
    seeds = sorted(range(n_nodes), key=lambda u: (-degrees[u], u))

    visited: Uint8Buffer = array("B", [0]) * n_nodes
    queue: Uint32Buffer = array("I", [0]) * n_nodes
    order: Uint32Buffer = array("I", [0]) * n_nodes
    out_cursor = 0

    for seed in seeds:
        if visited[seed] == 1:
            continue
        visited[seed] = 1
        head = 0
        tail = 0
        queue[tail] = seed
        tail += 1

        while head < tail:
            u = queue[head]
            head += 1
            order[out_cursor] = u
            out_cursor += 1

            e_start = row_ptr[u]
            e_end = row_ptr[u + 1]
            # Sort neighbors deterministically by degree descending, then node ID
            if e_end - e_start > 1:
                neighbors = sorted(
                    (col_idx[e] for e in range(e_start, e_end)),
                    key=lambda v: (-degrees[v], v),
                )
                for v in neighbors:
                    if visited[v] == 0:
                        visited[v] = 1
                        queue[tail] = v
                        tail += 1
            elif e_end - e_start == 1:
                v = col_idx[e_start]
                if visited[v] == 0:
                    visited[v] = 1
                    queue[tail] = v
                    tail += 1

    for new_id in range(n_nodes):
        orig_id = order[new_id]
        perm[orig_id] = new_id
        inv_perm[new_id] = orig_id

    return perm, inv_perm


def _evaluate_order_metrics(
    matrix: CsrMatrix,
    perm: Uint32Buffer,
    inv_perm: Uint32Buffer,
    policy: MemoryLatencyPolicy,
) -> tuple[list[PartitionBlockLayout], int, int, float]:
    """Evaluate L(G, pi, M) per block: base ops, cache misses, cuts, and degree variance."""
    n_nodes = matrix.n_rows
    if n_nodes == 0:
        return [], 0, 0, 0.0

    row_ptr = matrix.row_ptr
    col_idx = matrix.col_idx
    block_size = policy.block_size
    n_blocks = (n_nodes + block_size - 1) // block_size

    block_nnz: list[int] = [0] * n_blocks
    block_cuts: list[int] = [0] * n_blocks
    block_misses_sparse: list[int] = [0] * n_blocks
    block_misses_dense: list[int] = [0] * n_blocks
    block_col_min: list[int] = [n_nodes] * n_blocks
    block_col_max: list[int] = [0] * n_blocks

    total_nnz = len(col_idx)
    mean_nnz_per_block = total_nnz / float(max(1, n_blocks))

    for p_row in range(n_nodes):
        b_id = p_row // block_size
        orig_row = inv_perm[p_row]
        e_start = row_ptr[orig_row]
        e_end = row_ptr[orig_row + 1]
        deg = e_end - e_start
        block_nnz[b_id] += deg

        if deg == 0:
            continue

        prev_col = -CACHE_LINE_FLOATS - 1
        for e_idx in range(e_start, e_end):
            p_col = perm[col_idx[e_idx]]
            if p_col < block_col_min[b_id]:
                block_col_min[b_id] = p_col
            if p_col > block_col_max[b_id]:
                block_col_max[b_id] = p_col
            if (p_col // block_size) != b_id:
                block_cuts[b_id] += 1
            if abs(p_col - prev_col) >= CACHE_LINE_FLOATS:
                block_misses_sparse[b_id] += 1
            prev_col = p_col

    layouts: list[PartitionBlockLayout] = []
    total_cuts = 0
    total_misses_sparse = 0
    total_sparse_cost = 0.0

    for b_id in range(n_blocks):
        r_start = b_id * block_size
        r_end = min(n_nodes, r_start + block_size)
        n_rows_b = r_end - r_start
        nnz_b = block_nnz[b_id]
        cuts_b = block_cuts[b_id]
        misses_s = block_misses_sparse[b_id]

        if nnz_b == 0:
            c_min = 0
            c_span = 0
            misses_d = 0
        else:
            c_min = block_col_min[b_id]
            c_span = block_col_max[b_id] - c_min + 1
            # Sequential streaming over contiguous float32 dense tile
            misses_d = max(1, (n_rows_b * c_span + CACHE_LINE_FLOATS - 1) // CACHE_LINE_FLOATS)

        block_misses_dense[b_id] = misses_d
        m_sparse = n_rows_b * 4 + nnz_b * 8  # row_ptr entry + (col_idx, value)
        m_dense = n_rows_b * c_span * 4      # contiguous float32 tile

        # Variance/tail penalty: penalizes unbalanced hub blocks with high cut fan-out
        imbalance = max(0.0, float(nnz_b) - mean_nnz_per_block)
        var_pen = policy.variance_penalty_weight * imbalance

        # Sparse CSR cost: base MACs + indirect column cache misses + sync cuts + variance
        sparse_cost = (
            policy.base_op_cost_ns * float(nnz_b)
            + policy.cache_miss_penalty_ns * float(misses_s)
            + policy.sync_cut_penalty_ns * float(cuts_b)
            + var_pen
        )
        # Dense aligned tile cost: contiguous sequential MACs (lower per-op overhead, no indirection)
        dense_ops = n_rows_b * c_span
        dense_cost = (
            0.55 * policy.base_op_cost_ns * float(dense_ops)
            + policy.cache_miss_penalty_ns * float(misses_d)
            + 0.25 * policy.sync_cut_penalty_ns * float(cuts_b)
        )

        total_cuts += cuts_b
        total_misses_sparse += misses_s
        total_sparse_cost += sparse_cost

        layouts.append(
            PartitionBlockLayout(
                block_id=b_id,
                row_start=r_start,
                row_end=r_end,
                col_min=c_min,
                col_span=c_span,
                nnz=nnz_b,
                is_dense=False,
                m_sparse_bytes=m_sparse,
                m_dense_bytes=m_dense,
                estimated_cache_misses=misses_s,
                partition_cuts=cuts_b,
                sparse_cost_ns=sparse_cost,
                dense_cost_ns=dense_cost,
            )
        )

    return layouts, total_cuts, total_misses_sparse, total_sparse_cost


def plan_dual_partition(
    matrix: CsrMatrix,
    policy: MemoryLatencyPolicy | None = None,
) -> Result[DualPartitionPlan]:
    """Solve z_i in {0, 1} per block under budget M, minimizing L(G, pi, M)."""
    t0 = time.perf_counter_ns()
    active_policy = policy if policy is not None else MemoryLatencyPolicy()
    pol_err = _validate_policy(active_policy)
    if pol_err is not None:
        return Result.failure(pol_err.code, pol_err.message, pol_err.field)

    csr_err = validate_csr_structure(matrix.row_ptr, matrix.col_idx, n_cols=matrix.n_cols)
    if csr_err is not None:
        return Result.failure(csr_err.code, csr_err.message, csr_err.field)

    n_nodes = matrix.n_rows
    if n_nodes == 0:
        return Result.success(
            DualPartitionPlan(
                n_nodes=0,
                block_size=active_policy.block_size,
                perm=array("I"),
                inv_perm=array("I"),
                blocks=(),
                dense_mask=array("B"),
                total_memory_bytes=0,
                memory_budget_bytes=active_policy.memory_budget_bytes,
                within_memory_budget=True,
                partition_cuts=0,
                estimated_cache_misses=0,
                estimated_latency_ns=0.0,
                baseline_latency_ns=0.0,
                plan_time_ns=time.perf_counter_ns() - t0,
            )
        )

    id_perm: Uint32Buffer = array("I", range(n_nodes))
    _, _, _, baseline_cost = _evaluate_order_metrics(
        matrix, id_perm, id_perm, active_policy
    )

    perm, inv_perm = compute_locality_permutation(
        matrix, active_policy.enable_reordering
    )
    candidate_blocks, total_cuts, _, _ = _evaluate_order_metrics(
        matrix, perm, inv_perm, active_policy
    )

    # Solve 0-1 constrained selection z_i in {0, 1} subject to sum(mem_i) <= M
    base_sparse_bytes = sum(b.m_sparse_bytes for b in candidate_blocks) + 4
    used_bytes = base_sparse_bytes
    within_budget = used_bytes <= active_policy.memory_budget_bytes

    if not within_budget and active_policy.strict_memory_budget:
        return Result.failure(
            CoreErrorCode.ERR_INVALID_POLICY,
            (
                f"Baseline sparse memory ({base_sparse_bytes} B) exceeds strict "
                f"memory_budget_bytes ({active_policy.memory_budget_bytes} B)."
            ),
            "policy.memory_budget_bytes",
        )

    dense_mask: Uint8Buffer = array("B", [0]) * len(candidate_blocks)
    if within_budget:
        # Rank beneficial dense promotions by latency reduction per extra byte
        candidates: list[tuple[float, int]] = []
        for b in candidate_blocks:
            if b.nnz == 0 or b.col_span == 0:
                continue
            delta_l = b.sparse_cost_ns - b.dense_cost_ns
            if delta_l <= 0.0:
                continue
            delta_m = b.m_dense_bytes - b.m_sparse_bytes
            if delta_m <= 0:
                # Strictly saves both latency and memory: promote immediately
                dense_mask[b.block_id] = 1
                used_bytes += delta_m
            else:
                efficiency = delta_l / float(delta_m)
                candidates.append((efficiency, -b.block_id))

        candidates.sort(reverse=True)
        for _, neg_id in candidates:
            b_id = -neg_id
            b = candidate_blocks[b_id]
            delta_m = b.m_dense_bytes - b.m_sparse_bytes
            if used_bytes + delta_m <= active_policy.memory_budget_bytes:
                dense_mask[b_id] = 1
                used_bytes += delta_m

    final_blocks: list[PartitionBlockLayout] = []
    final_misses = 0
    final_latency_ns = 0.0

    for b in candidate_blocks:
        promote = dense_mask[b.block_id] == 1
        misses = (
            max(1, ((b.row_end - b.row_start) * b.col_span + CACHE_LINE_FLOATS - 1) // CACHE_LINE_FLOATS)
            if promote and b.col_span > 0
            else b.estimated_cache_misses
        )
        final_misses += misses
        final_latency_ns += b.dense_cost_ns if promote else b.sparse_cost_ns
        final_blocks.append(
            PartitionBlockLayout(
                block_id=b.block_id,
                row_start=b.row_start,
                row_end=b.row_end,
                col_min=b.col_min,
                col_span=b.col_span,
                nnz=b.nnz,
                is_dense=promote,
                m_sparse_bytes=b.m_sparse_bytes,
                m_dense_bytes=b.m_dense_bytes,
                estimated_cache_misses=misses,
                partition_cuts=b.partition_cuts,
                sparse_cost_ns=b.sparse_cost_ns,
                dense_cost_ns=b.dense_cost_ns,
            )
        )

    return Result.success(
        DualPartitionPlan(
            n_nodes=n_nodes,
            block_size=active_policy.block_size,
            perm=perm,
            inv_perm=inv_perm,
            blocks=tuple(final_blocks),
            dense_mask=dense_mask,
            total_memory_bytes=used_bytes,
            memory_budget_bytes=active_policy.memory_budget_bytes,
            within_memory_budget=within_budget,
            partition_cuts=total_cuts,
            estimated_cache_misses=final_misses,
            estimated_latency_ns=final_latency_ns,
            baseline_latency_ns=baseline_cost,
            plan_time_ns=time.perf_counter_ns() - t0,
        )
    )
