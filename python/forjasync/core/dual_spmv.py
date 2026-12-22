# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 ForjaLabs
"""Dual CSR/Dense SpMV execution engine with zero-reallocation path and p99 guardrail."""

from __future__ import annotations

from array import array
from dataclasses import dataclass
import logging
import time
from typing import Sequence

from forjasync.core.buffers import Float32Buffer, to_float32_buffer
from forjasync.core.csr import CsrMatrix
from forjasync.core.errors import CoreErrorCode, Result
from forjasync.core.memory_layouts import (
    CompiledDualLayout,
    DualEngineWorkspace,
    DualPartitionPlan,
    compile_dual_layout,
)
from forjasync.core.partition_planner import MemoryLatencyPolicy, plan_dual_partition
from forjasync.core.telemetry import (
    ExecutionTelemetry,
    GuardrailPolicy,
    LatencyRingBuffer,
    StageTimings,
    TailGuardrail,
    TailStats,
    TelemetryHook,
)

logger = logging.getLogger("forjasync.core.dual_spmv")


@dataclass(frozen=True, slots=True)
class DualSpmvResult:
    """Output vector view and telemetry emitted by DualSpmvEngine.execute."""

    y_out: Float32Buffer
    telemetry: ExecutionTelemetry


def execute_csr_baseline_into(
    matrix: CsrMatrix,
    x_vec: Float32Buffer,
    y_out: Float32Buffer,
) -> None:
    """Execute standard CSR SpMV y = A * x in-place into preallocated y_out."""
    row_ptr = matrix.row_ptr
    col_idx = matrix.col_idx
    values = matrix.values
    n_rows = matrix.n_rows

    if values is None:
        for row in range(n_rows):
            acc = 0.0
            for e_idx in range(row_ptr[row], row_ptr[row + 1]):
                acc += x_vec[col_idx[e_idx]]
            y_out[row] = acc
    else:
        for row in range(n_rows):
            acc = 0.0
            for e_idx in range(row_ptr[row], row_ptr[row + 1]):
                acc += values[e_idx] * x_vec[col_idx[e_idx]]
            y_out[row] = acc


def execute_compiled_dual_into(
    layout: CompiledDualLayout,
    x_vec: Float32Buffer,
    workspace: DualEngineWorkspace,
) -> None:
    """Execute hybrid dense-tile + sparse-CSR SpMV in-place with zero reallocations."""
    n_nodes = layout.n_nodes
    perm = layout.perm
    inv_perm = layout.inv_perm
    perm_x = workspace.perm_x
    perm_y = workspace.perm_y
    y_out = workspace.y_out

    for orig_idx in range(n_nodes):
        perm_x[perm[orig_idx]] = x_vec[orig_idx]

    row_is_dense = layout.row_is_dense
    row_dense_offset = layout.row_dense_offset
    row_dense_col_start = layout.row_dense_col_start
    row_dense_width = layout.row_dense_width
    dense_tiles = layout.dense_tiles_flat
    sp_ptr = layout.sparse_row_ptr
    sp_col = layout.sparse_col_idx
    sp_val = layout.sparse_values

    for p_row in range(n_nodes):
        if row_is_dense[p_row] == 1:
            t_off = row_dense_offset[p_row]
            c_start = row_dense_col_start[p_row]
            width = row_dense_width[p_row]
            acc = 0.0
            for offset in range(width):
                acc += dense_tiles[t_off + offset] * perm_x[c_start + offset]
            perm_y[p_row] = acc
        else:
            acc = 0.0
            for e_idx in range(sp_ptr[p_row], sp_ptr[p_row + 1]):
                acc += sp_val[e_idx] * perm_x[sp_col[e_idx]]
            perm_y[p_row] = acc

    for p_row in range(n_nodes):
        y_out[inv_perm[p_row]] = perm_y[p_row]


class DualSpmvEngine:
    """Modular SpMV engine coupling DualPartitionPlan, CompiledDualLayout, and TailGuardrail."""

    __slots__ = (
        "_matrix",
        "_plan",
        "_layout",
        "_workspace",
        "_ring",
        "_guardrail",
        "_dense_blocks",
        "_sparse_blocks",
        "_force_baseline",
    )

    def __init__(
        self,
        matrix: CsrMatrix,
        plan: DualPartitionPlan,
        layout: CompiledDualLayout,
        guardrail_policy: GuardrailPolicy | None = None,
        baseline_stats: TailStats | None = None,
        ring_capacity: int = 256,
    ) -> None:
        self._matrix: CsrMatrix = matrix
        self._plan: DualPartitionPlan = plan
        self._layout: CompiledDualLayout = layout
        self._workspace: DualEngineWorkspace = DualEngineWorkspace(matrix.n_rows)
        self._ring: LatencyRingBuffer = LatencyRingBuffer(ring_capacity)
        self._guardrail: TailGuardrail = TailGuardrail(
            policy=guardrail_policy,
            baseline_stats=baseline_stats,
        )
        self._dense_blocks: int = sum(1 for b in plan.blocks if b.is_dense)
        self._sparse_blocks: int = len(plan.blocks) - self._dense_blocks
        self._force_baseline: bool = False

    @classmethod
    def build(
        cls,
        matrix: CsrMatrix,
        policy: MemoryLatencyPolicy | None = None,
        guardrail_policy: GuardrailPolicy | None = None,
        baseline_stats: TailStats | None = None,
        ring_capacity: int = 256,
    ) -> Result[DualSpmvEngine]:
        """Plan dual partition, compile contiguous layout, and construct DualSpmvEngine."""
        plan_res = plan_dual_partition(matrix, policy=policy)
        if not plan_res.ok or plan_res.value is None:
            err = plan_res.error
            assert err is not None
            return Result.failure(err.code, err.message, err.field)

        layout_res = compile_dual_layout(matrix, plan_res.value)
        if not layout_res.ok or layout_res.value is None:
            err = layout_res.error
            assert err is not None
            return Result.failure(err.code, err.message, err.field)

        return Result.success(
            cls(
                matrix=matrix,
                plan=plan_res.value,
                layout=layout_res.value,
                guardrail_policy=guardrail_policy,
                baseline_stats=baseline_stats,
                ring_capacity=ring_capacity,
            )
        )

    @property
    def plan(self) -> DualPartitionPlan:
        """Return the immutable DualPartitionPlan."""
        return self._plan

    @property
    def layout(self) -> CompiledDualLayout:
        """Return the compiled contiguous layout."""
        return self._layout

    @property
    def active_mode(self) -> str:
        """Return 'BASELINE_FALLBACK' if guardrail tripped/forced, else 'DUAL_HYBRID'."""
        if self._force_baseline or self._guardrail.is_tripped:
            return "BASELINE_FALLBACK"
        return "DUAL_HYBRID"

    def set_baseline_stats(self, baseline_stats: TailStats) -> None:
        """Attach measured baseline TailStats to enable online p99 guardrail checks."""
        self._guardrail.set_baseline(baseline_stats)

    def rollback_to_baseline(self) -> None:
        """Manually force fallback to unmodified baseline CSR execution."""
        self._force_baseline = True

    def reset_guardrail(self) -> None:
        """Reset guardrail and sample buffer to re-evaluate dual hybrid mode."""
        self._force_baseline = False
        self._guardrail.reset()
        self._ring.reset()

    def summarize_latency(self) -> TailStats:
        """Return current p50/p95/p99/variance summary from the preallocated ring."""
        return self._ring.summarize()

    def execute(
        self,
        x_vec: Sequence[float] | Float32Buffer,
        telemetry_hook: TelemetryHook | None = None,
    ) -> Result[DualSpmvResult]:
        """Run deterministic SpMV in-place with zero hot-path reallocations."""
        x_buf, err = to_float32_buffer(x_vec, "x_vec")
        if err is not None or x_buf is None:
            return Result.failure(
                err.code if err else CoreErrorCode.ERR_INVALID_METRIC_VALUE,
                err.message if err else "Invalid x_vec.",
                "x_vec",
            )
        if len(x_buf) != self._matrix.n_cols:
            return Result.failure(
                CoreErrorCode.ERR_DIMENSION_MISMATCH,
                f"x_vec length ({len(x_buf)}) != n_cols ({self._matrix.n_cols}).",
                "x_vec",
            )

        n_nodes = self._matrix.n_rows
        self._workspace.prepare(n_nodes)

        # Execute baseline CSR directly if guardrail tripped or if plan has 0 dense blocks & no cost gain
        no_dual_gain = (
            self._dense_blocks == 0
            and self._plan.estimated_latency_ns >= self._plan.baseline_latency_ns
        )
        use_baseline = self._force_baseline or self._guardrail.is_tripped or no_dual_gain
        t_exec_0 = time.perf_counter_ns()
        if use_baseline:
            execute_csr_baseline_into(self._matrix, x_buf, self._workspace.y_out)
        else:
            execute_compiled_dual_into(self._layout, x_buf, self._workspace)
        exec_ns = time.perf_counter_ns() - t_exec_0

        self._ring.record(exec_ns)

        guardrail_triggered = self._guardrail.is_tripped
        guardrail_reason = self._guardrail.trip_reason
        if not use_baseline:
            verdict = self._guardrail.evaluate(self._ring.summarize())
            if verdict.should_fallback:
                guardrail_triggered = True
                guardrail_reason = verdict.reason
                logger.warning(
                    "DualSpmvEngine guardrail triggered fallback to baseline CSR: %s",
                    guardrail_reason,
                )

        mode = "BASELINE_FALLBACK" if (use_baseline or guardrail_triggered) else "DUAL_HYBRID"
        timings = StageTimings(
            plan_ns=self._plan.plan_time_ns,
            layout_ns=self._layout.compile_time_ns,
            execute_ns=exec_ns,
            total_ns=self._plan.plan_time_ns + self._layout.compile_time_ns + exec_ns,
        )
        telemetry = ExecutionTelemetry(
            mode=mode,
            stage_timings=timings,
            estimated_cache_misses=self._plan.estimated_cache_misses,
            partition_cuts=self._plan.partition_cuts,
            dense_blocks=self._dense_blocks if mode == "DUAL_HYBRID" else 0,
            sparse_blocks=self._sparse_blocks if mode == "DUAL_HYBRID" else len(self._plan.blocks),
            memory_bytes_used=(
                self._layout.total_memory_bytes
                if mode == "DUAL_HYBRID"
                else (len(self._matrix.row_ptr) + len(self._matrix.col_idx)) * 4
            ),
            guardrail_triggered=guardrail_triggered,
            guardrail_reason=guardrail_reason,
        )
        if telemetry_hook is not None:
            telemetry_hook(telemetry)

        return Result.success(
            DualSpmvResult(
                y_out=self._workspace.y_out[:n_nodes] if n_nodes < 0 else array("f", self._workspace.y_out[:n_nodes]),
                telemetry=telemetry,
            )
        )
