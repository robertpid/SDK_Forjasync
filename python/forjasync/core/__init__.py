# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 ForjaLabs
"""Zero-dependency mathematical kernel exports for ForjaSync."""

from __future__ import annotations

from forjasync.core.batch_pack import BatchPackResult, batch_pack
from forjasync.core.buffers import (
    BatchWorkspace,
    GraphWorkspace,
    RankWorkspace,
    RouteWorkspace,
)
from forjasync.core.cache_rank import CacheRankResult, cache_rank
from forjasync.core.csr import CsrMatrix, build_csr_graph, validate_csr_structure
from forjasync.core.dual_spmv import (
    DualSpmvEngine,
    DualSpmvResult,
    execute_compiled_dual_into,
    execute_csr_baseline_into,
)
from forjasync.core.errors import (
    CoreError,
    CoreErrorCode,
    ForjaSyncCoreError,
    Result,
)
from forjasync.core.graph_invalidate import InvalidationResult, graph_invalidate
from forjasync.core.hashing import fnv1a_64, format_idempotency_key
from forjasync.core.memory_layouts import (
    CompiledDualLayout,
    DualEngineWorkspace,
    DualPartitionPlan,
    PartitionBlockLayout,
    compile_dual_layout,
)
from forjasync.core.partition_planner import (
    MemoryLatencyPolicy,
    compute_locality_permutation,
    plan_dual_partition,
)
from forjasync.core.route_pick import (
    RouteDecision,
    RoutePolicy,
    compute_penalized_edge_cost,
    route_pick,
)
from forjasync.core.telemetry import (
    ExecutionTelemetry,
    GuardrailPolicy,
    GuardrailVerdict,
    LatencyRingBuffer,
    StageTimings,
    TailGuardrail,
    TailStats,
    TelemetryHook,
)

__all__ = [
    "BatchPackResult",
    "BatchWorkspace",
    "CacheRankResult",
    "CompiledDualLayout",
    "CoreError",
    "CoreErrorCode",
    "CsrMatrix",
    "DualEngineWorkspace",
    "DualPartitionPlan",
    "DualSpmvEngine",
    "DualSpmvResult",
    "ExecutionTelemetry",
    "ForjaSyncCoreError",
    "GraphWorkspace",
    "GuardrailPolicy",
    "GuardrailVerdict",
    "InvalidationResult",
    "LatencyRingBuffer",
    "MemoryLatencyPolicy",
    "PartitionBlockLayout",
    "RankWorkspace",
    "Result",
    "RouteDecision",
    "RoutePolicy",
    "RouteWorkspace",
    "StageTimings",
    "TailGuardrail",
    "TailStats",
    "TelemetryHook",
    "batch_pack",
    "build_csr_graph",
    "cache_rank",
    "compile_dual_layout",
    "compute_locality_permutation",
    "compute_penalized_edge_cost",
    "execute_compiled_dual_into",
    "execute_csr_baseline_into",
    "fnv1a_64",
    "format_idempotency_key",
    "graph_invalidate",
    "plan_dual_partition",
    "route_pick",
    "validate_csr_structure",
]
