// SPDX-License-Identifier: Apache-2.0
// Copyright (c) 2026 ForjaLabs

//! Dual CSR/Dense SpMV execution engine with zero-reallocation path and p99 guardrail.

use std::time::Instant;

use crate::csr::CsrMatrix;
use crate::errors::{CoreError, CoreErrorCode};
use crate::memory_layouts::{
    CompiledDualLayout, DualEngineWorkspace, DualPartitionPlan, compile_dual_layout,
};
use crate::partition_planner::{MemoryLatencyPolicy, plan_dual_partition};
use crate::telemetry::{
    ExecutionTelemetry, GuardrailPolicy, LatencyRingBuffer, StageTimings, TailGuardrail,
    TailStats,
};

/// Execute standard CSR SpMV y = A * x in-place into preallocated y_out.
pub fn execute_csr_baseline_into(matrix: &CsrMatrix, x_vec: &[f32], y_out: &mut [f32]) {
    let n_rows = matrix.n_rows;
    if let Some(vals) = &matrix.values {
        for row in 0..n_rows {
            let start = matrix.row_ptr[row] as usize;
            let end = matrix.row_ptr[row + 1] as usize;
            let mut acc = 0.0f32;
            for e_idx in start..end {
                acc += vals[e_idx] * x_vec[matrix.col_idx[e_idx] as usize];
            }
            y_out[row] = acc;
        }
    } else {
        for row in 0..n_rows {
            let start = matrix.row_ptr[row] as usize;
            let end = matrix.row_ptr[row + 1] as usize;
            let mut acc = 0.0f32;
            for e_idx in start..end {
                acc += x_vec[matrix.col_idx[e_idx] as usize];
            }
            y_out[row] = acc;
        }
    }
}

/// Execute hybrid dense-tile + sparse-CSR SpMV in-place with zero reallocations.
pub fn execute_compiled_dual_into(
    layout: &CompiledDualLayout,
    x_vec: &[f32],
    ws: &mut DualEngineWorkspace,
) {
    let n_nodes = layout.n_nodes;
    for orig_idx in 0..n_nodes {
        ws.perm_x[layout.perm[orig_idx] as usize] = x_vec[orig_idx];
    }

    for p_row in 0..n_nodes {
        if layout.row_is_dense[p_row] == 1 {
            let t_off = layout.row_dense_offset[p_row] as usize;
            let c_start = layout.row_dense_col_start[p_row] as usize;
            let width = layout.row_dense_width[p_row] as usize;
            let tile = &layout.dense_tiles_flat[t_off..t_off + width];
            let x_slice = &ws.perm_x[c_start..c_start + width];
            let mut acc = 0.0f32;
            for (t_val, x_val) in tile.iter().zip(x_slice.iter()) {
                acc += t_val * x_val;
            }
            ws.perm_y[p_row] = acc;
        } else {
            let start = layout.sparse_row_ptr[p_row] as usize;
            let end = layout.sparse_row_ptr[p_row + 1] as usize;
            let mut acc = 0.0f32;
            for e_idx in start..end {
                acc += layout.sparse_values[e_idx] * ws.perm_x[layout.sparse_col_idx[e_idx] as usize];
            }
            ws.perm_y[p_row] = acc;
        }
    }

    for p_row in 0..n_nodes {
        ws.y_out[layout.inv_perm[p_row] as usize] = ws.perm_y[p_row];
    }
}

/// Modular SpMV engine coupling DualPartitionPlan, CompiledDualLayout, and TailGuardrail.
pub struct DualSpmvEngine {
    matrix: CsrMatrix,
    plan: DualPartitionPlan,
    layout: CompiledDualLayout,
    workspace: DualEngineWorkspace,
    ring: LatencyRingBuffer,
    guardrail: TailGuardrail,
    dense_blocks: usize,
    sparse_blocks: usize,
    force_baseline: bool,
}

impl DualSpmvEngine {
    pub fn build(
        matrix: CsrMatrix,
        policy: Option<&MemoryLatencyPolicy>,
        guardrail_policy: Option<GuardrailPolicy>,
        baseline_stats: Option<TailStats>,
        ring_capacity: usize,
    ) -> Result<Self, CoreError> {
        let plan = plan_dual_partition(&matrix, policy)?;
        let layout = compile_dual_layout(&matrix, &plan)?;
        let dense_blocks = plan.blocks.iter().filter(|b| b.is_dense).count();
        let sparse_blocks = plan.blocks.len() - dense_blocks;
        let n_nodes = matrix.n_rows;

        Ok(Self {
            matrix,
            plan,
            layout,
            workspace: DualEngineWorkspace::new(n_nodes),
            ring: LatencyRingBuffer::new(ring_capacity),
            guardrail: TailGuardrail::new(guardrail_policy.unwrap_or_default(), baseline_stats),
            dense_blocks,
            sparse_blocks,
            force_baseline: false,
        })
    }

    pub fn plan(&self) -> &DualPartitionPlan {
        &self.plan
    }

    pub fn active_mode(&self) -> &'static str {
        if self.force_baseline || self.guardrail.is_tripped() {
            "BASELINE_FALLBACK"
        } else {
            "DUAL_HYBRID"
        }
    }

    pub fn set_baseline_stats(&mut self, stats: TailStats) {
        self.guardrail.set_baseline(stats);
    }

    pub fn rollback_to_baseline(&mut self) {
        self.force_baseline = true;
    }

    pub fn reset_guardrail(&mut self) {
        self.force_baseline = false;
        self.guardrail.reset();
        self.ring.reset();
    }

    pub fn summarize_latency(&mut self) -> TailStats {
        self.ring.summarize()
    }

    /// Execute deterministic SpMV into caller-owned y_out slice (zero allocations).
    pub fn execute_into(
        &mut self,
        x_vec: &[f32],
        y_out: &mut [f32],
    ) -> Result<ExecutionTelemetry, CoreError> {
        for &v in x_vec {
            if !v.is_finite() {
                return Err(CoreError::new(
                    CoreErrorCode::ErrInvalidMetricValue,
                    "Non-finite value in x_vec rejected.",
                    "x_vec",
                ));
            }
        }
        if x_vec.len() != self.matrix.n_cols {
            return Err(CoreError::new(
                CoreErrorCode::ErrDimensionMismatch,
                format!("x_vec length ({}) != n_cols ({}).", x_vec.len(), self.matrix.n_cols),
                "x_vec",
            ));
        }
        if y_out.len() != self.matrix.n_rows {
            return Err(CoreError::new(
                CoreErrorCode::ErrDimensionMismatch,
                format!("y_out length ({}) != n_rows ({}).", y_out.len(), self.matrix.n_rows),
                "y_out",
            ));
        }

        let n_nodes = self.matrix.n_rows;
        self.workspace.prepare(n_nodes);

        let no_dual_gain = self.dense_blocks == 0
            && self.plan.estimated_latency_ns >= self.plan.baseline_latency_ns;
        let use_baseline = self.force_baseline || self.guardrail.is_tripped() || no_dual_gain;

        let t0 = Instant::now();
        if use_baseline {
            execute_csr_baseline_into(&self.matrix, x_vec, y_out);
        } else {
            execute_compiled_dual_into(&self.layout, x_vec, &mut self.workspace);
            y_out.copy_from_slice(&self.workspace.y_out[..n_nodes]);
        }
        let exec_ns = t0.elapsed().as_nanos() as u64;

        self.ring.record(exec_ns);
        let mut guardrail_triggered = self.guardrail.is_tripped();
        let mut guardrail_reason = self.guardrail.trip_reason().to_string();

        if !use_baseline {
            let stats = self.ring.summarize();
            let verdict = self.guardrail.evaluate(&stats);
            if verdict.should_fallback {
                guardrail_triggered = true;
                guardrail_reason = verdict.reason;
            }
        }

        let mode = if use_baseline || guardrail_triggered {
            "BASELINE_FALLBACK"
        } else {
            "DUAL_HYBRID"
        };

        Ok(ExecutionTelemetry {
            mode,
            stage_timings: StageTimings {
                plan_ns: self.plan.plan_time_ns,
                layout_ns: self.layout.compile_time_ns,
                execute_ns: exec_ns,
                total_ns: self.plan.plan_time_ns + self.layout.compile_time_ns + exec_ns,
            },
            estimated_cache_misses: self.plan.estimated_cache_misses,
            partition_cuts: self.plan.partition_cuts,
            dense_blocks: if mode == "DUAL_HYBRID" {
                self.dense_blocks
            } else {
                0
            },
            sparse_blocks: if mode == "DUAL_HYBRID" {
                self.sparse_blocks
            } else {
                self.plan.blocks.len()
            },
            memory_bytes_used: if mode == "DUAL_HYBRID" {
                self.layout.total_memory_bytes
            } else {
                (self.matrix.row_ptr.len() + self.matrix.col_idx.len()) * 4
            },
            guardrail_triggered,
            guardrail_reason,
        })
    }
}
