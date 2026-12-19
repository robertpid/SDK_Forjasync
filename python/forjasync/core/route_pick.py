# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 ForjaLabs
"""Primitive 2: Low-latency dynamic route selection via error-penalized Dijkstra."""

from __future__ import annotations

from array import array
from dataclasses import dataclass
import math
from typing import Sequence

from forjasync.core.buffers import (
    Float32Buffer,
    RouteWorkspace,
    Uint8Buffer,
    Uint32Buffer,
    to_float32_buffer,
    to_uint8_buffer,
    to_uint32_buffer,
)
from forjasync.core.csr import validate_csr_structure
from forjasync.core.errors import CoreError, CoreErrorCode, Result
from forjasync.core.heap import (
    COST_TIE_EPSILON,
    heap_pop_min,
    heap_push_or_decrease,
)

BARRIER_MAX_CLAMP: float = 0.9999


@dataclass(frozen=True, slots=True)
class RoutePolicy:
    """ Tunable routing objective weights and circuit-breaking thresholds."""

    alpha: float = 1.0
    beta: float = 0.5
    gamma: float = 100.0
    max_error_rate: float = 0.5
    max_cost_budget: float = 10_000.0


@dataclass(frozen=True, slots=True)
class RouteDecision:
    """Deterministic shortest-path decision or explicit offline fallback signal."""

    reachable: bool
    fallback_offline: bool
    path_nodes: Uint32Buffer
    total_cost: float
    expected_rtt_ms: float
    hop_count: int


def _validate_policy(policy: RoutePolicy) -> CoreError | None:
    """Ensure all RoutePolicy coefficients satisfy convexity and non-negativity."""
    for name, val in (
        ("alpha", policy.alpha),
        ("beta", policy.beta),
        ("gamma", policy.gamma),
    ):
        if not math.isfinite(val) or val < 0.0:
            return CoreError(
                code=CoreErrorCode.ERR_INVALID_POLICY,
                message=f"Policy weight {name} must be finite and >= 0.",
                field=f"policy.{name}",
            )
    if (
        not math.isfinite(policy.max_error_rate)
        or policy.max_error_rate <= 0.0
        or policy.max_error_rate > 1.0
    ):
        return CoreError(
            code=CoreErrorCode.ERR_INVALID_POLICY,
            message="policy.max_error_rate must lie in (0.0, 1.0].",
            field="policy.max_error_rate",
        )
    if not math.isfinite(policy.max_cost_budget) or policy.max_cost_budget <= 0.0:
        return CoreError(
            code=CoreErrorCode.ERR_INVALID_POLICY,
            message="policy.max_cost_budget must be finite and > 0.",
            field="policy.max_cost_budget",
        )
    return None


def compute_penalized_edge_cost(
    rtt_ms: float,
    jitter_ms: float,
    error_rate: float,
    policy: RoutePolicy,
) -> float:
    """Compute strictly non-negative edge cost with hyperbolic error-rate barrier."""
    clamped_err = error_rate if error_rate < BARRIER_MAX_CLAMP else BARRIER_MAX_CLAMP
    error_penalty = error_rate / (1.0 - clamped_err)
    return (
        policy.alpha * rtt_ms
        + policy.beta * jitter_ms
        + policy.gamma * error_penalty
    )


def route_pick(
    row_ptr: Sequence[int] | Uint32Buffer,
    col_idx: Sequence[int] | Uint32Buffer,
    edge_rtt_ms: Sequence[float] | Float32Buffer,
    edge_jitter_ms: Sequence[float] | Float32Buffer,
    edge_error_rate: Sequence[float] | Float32Buffer,
    edge_alive_mask: Sequence[int] | bytes | bytearray | Uint8Buffer,
    source_id: int,
    target_id: int,
    policy: RoutePolicy | None = None,
    workspace: RouteWorkspace | None = None,
) -> Result[RouteDecision]:
    """Select minimum-cost reliable route in O((V + E) log V) using flat indexed heap."""
    active_policy = policy if policy is not None else RoutePolicy()
    pol_err = _validate_policy(active_policy)
    if pol_err is not None:
        return Result.failure(pol_err.code, pol_err.message, pol_err.field)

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

    n_nodes = len(ptr_buf) - 1
    n_edges = len(col_buf)
    if (
        isinstance(source_id, bool)
        or isinstance(target_id, bool)
        or source_id < 0
        or source_id >= n_nodes
        or target_id < 0
        or target_id >= n_nodes
    ):
        return Result.failure(
            CoreErrorCode.ERR_NODE_OUT_OF_RANGE,
            f"source_id={source_id} or target_id={target_id} outside [0, {n_nodes}).",
            "source_id",
        )

    rtt_buf, err = to_float32_buffer(edge_rtt_ms, "edge_rtt_ms", require_non_negative=True)
    if err is not None or rtt_buf is None:
        return Result.failure(
            err.code if err else CoreErrorCode.ERR_INVALID_METRIC_VALUE,
            err.message if err else "Invalid edge_rtt_ms.",
            "edge_rtt_ms",
        )
    jit_buf, err = to_float32_buffer(
        edge_jitter_ms, "edge_jitter_ms", require_non_negative=True
    )
    if err is not None or jit_buf is None:
        return Result.failure(
            err.code if err else CoreErrorCode.ERR_INVALID_METRIC_VALUE,
            err.message if err else "Invalid edge_jitter_ms.",
            "edge_jitter_ms",
        )
    err_buf, err = to_float32_buffer(
        edge_error_rate, "edge_error_rate", require_non_negative=True
    )
    if err is not None or err_buf is None:
        return Result.failure(
            err.code if err else CoreErrorCode.ERR_INVALID_METRIC_VALUE,
            err.message if err else "Invalid edge_error_rate.",
            "edge_error_rate",
        )
    alive_buf, err = to_uint8_buffer(edge_alive_mask, "edge_alive_mask")
    if err is not None or alive_buf is None:
        return Result.failure(
            err.code if err else CoreErrorCode.ERR_INVALID_METRIC_VALUE,
            err.message if err else "Invalid edge_alive_mask.",
            "edge_alive_mask",
        )

    if (
        len(rtt_buf) != n_edges
        or len(jit_buf) != n_edges
        or len(err_buf) != n_edges
        or len(alive_buf) != n_edges
    ):
        return Result.failure(
            CoreErrorCode.ERR_DIMENSION_MISMATCH,
            f"All edge telemetry buffers must match n_edges={n_edges}.",
            "edge_metrics",
        )

    for rate in err_buf:
        if rate > 1.0:
            return Result.failure(
                CoreErrorCode.ERR_INVALID_METRIC_VALUE,
                f"edge_error_rate value {rate} exceeds 1.0.",
                "edge_error_rate",
            )

    if source_id == target_id:
        return Result.success(
            RouteDecision(
                reachable=True,
                fallback_offline=False,
                path_nodes=array("I", [source_id]),
                total_cost=0.0,
                expected_rtt_ms=0.0,
                hop_count=0,
            )
        )

    ws = workspace if workspace is not None else RouteWorkspace(n_nodes)
    ws.prepare(n_nodes)

    dist = ws.dist
    rtt_acc = ws.rtt_acc
    hops = ws.hops
    parent = ws.parent
    settled = ws.settled_bits
    heap_nodes = ws.heap_nodes
    heap_pos = ws.heap_pos

    dist[source_id] = 0.0
    rtt_acc[source_id] = 0.0
    hops[source_id] = 0
    parent[source_id] = source_id

    heap_size = heap_push_or_decrease(
        source_id, 0, heap_nodes, heap_pos, dist, hops, parent
    )
    max_err_cutoff = active_policy.max_error_rate

    while heap_size > 0:
        u, heap_size = heap_pop_min(
            heap_size, heap_nodes, heap_pos, dist, hops, parent
        )
        if u == target_id:
            break

        settled[u >> 5] |= 1 << (u & 31)
        u_dist = dist[u]
        if u_dist > active_policy.max_cost_budget:
            break

        u_rtt = rtt_acc[u]
        u_hops = hops[u]
        edge_start = ptr_buf[u]
        edge_end = ptr_buf[u + 1]

        for edge_idx in range(edge_start, edge_end):
            if alive_buf[edge_idx] == 0:
                continue
            err_rate = err_buf[edge_idx]
            if err_rate >= max_err_cutoff:
                continue

            v = col_buf[edge_idx]
            if (settled[v >> 5] & (1 << (v & 31))) != 0:
                continue

            step_rtt = rtt_buf[edge_idx]
            step_cost = compute_penalized_edge_cost(
                step_rtt, jit_buf[edge_idx], err_rate, active_policy
            )
            cand_dist = u_dist + step_cost
            cand_hops = u_hops + 1

            curr_dist = dist[v]
            improves = False
            if cand_dist + COST_TIE_EPSILON < curr_dist:
                improves = True
            elif abs(cand_dist - curr_dist) <= COST_TIE_EPSILON:
                if cand_hops < hops[v] or (cand_hops == hops[v] and u < parent[v]):
                    improves = True

            if improves:
                dist[v] = cand_dist
                rtt_acc[v] = u_rtt + step_rtt
                hops[v] = cand_hops
                parent[v] = u
                heap_size = heap_push_or_decrease(
                    v, heap_size, heap_nodes, heap_pos, dist, hops, parent
                )

    final_cost = dist[target_id]
    if not math.isfinite(final_cost) or final_cost > active_policy.max_cost_budget:
        return Result.success(
            RouteDecision(
                reachable=False,
                fallback_offline=True,
                path_nodes=array("I"),
                total_cost=math.inf,
                expected_rtt_ms=math.inf,
                hop_count=0,
            )
        )

    total_hops = hops[target_id]
    path = array("I", [0]) * (total_hops + 1)
    cursor = target_id
    for write_pos in range(total_hops, -1, -1):
        path[write_pos] = cursor
        cursor = parent[cursor]

    return Result.success(
        RouteDecision(
            reachable=True,
            fallback_offline=False,
            path_nodes=path,
            total_cost=final_cost,
            expected_rtt_ms=rtt_acc[target_id],
            hop_count=total_hops,
        )
    )
