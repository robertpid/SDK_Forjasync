// SPDX-License-Identifier: Apache-2.0
// Copyright (c) 2026 ForjaLabs

//! ForjaSync Core — Universal Zero-Dependency Low-Latency Mathematical Kernel.

pub mod batch_pack;
pub mod cache_rank;
pub mod csr;
pub mod dual_spmv;
pub mod errors;
pub mod graph_invalidate;
pub mod hashing;
pub mod heap;
pub mod memory_layouts;
pub mod partition_planner;
pub mod route_pick;
pub mod telemetry;

pub use batch_pack::{BatchPackResult, BatchWorkspace, batch_pack};
pub use cache_rank::{CacheRankResult, RankWorkspace, cache_rank};
pub use csr::{CsrMatrix, build_csr_graph, validate_csr_structure};
pub use dual_spmv::{DualSpmvEngine, execute_compiled_dual_into, execute_csr_baseline_into};
pub use errors::{CoreError, CoreErrorCode};
pub use graph_invalidate::{GraphWorkspace, InvalidationResult, graph_invalidate};
pub use hashing::{fnv1a_64, format_idempotency_key};
pub use memory_layouts::{
    CompiledDualLayout, DualEngineWorkspace, DualPartitionPlan, PartitionBlockLayout,
    compile_dual_layout,
};
pub use partition_planner::{
    MemoryLatencyPolicy, compute_locality_permutation, plan_dual_partition,
};
pub use route_pick::{
    RouteDecision, RoutePolicy, RouteWorkspace, compute_penalized_edge_cost, route_pick,
};
pub use telemetry::{
    ExecutionTelemetry, GuardrailPolicy, GuardrailVerdict, LatencyRingBuffer, StageTimings,
    TailGuardrail, TailStats,
};
