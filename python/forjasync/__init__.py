# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 ForjaLabs
"""ForjaSync SDK by ForjaLabs — Universal Zero-Dependency Low-Latency Engine."""

from __future__ import annotations

from forjasync.adapters import (
    EndpointTelemetryTracker,
    OfflineSyncDispatcher,
    QueuedEnvelope,
)
from forjasync.core import (
    BatchPackResult,
    BatchWorkspace,
    CacheRankResult,
    CoreError,
    CoreErrorCode,
    CsrMatrix,
    ForjaSyncCoreError,
    GraphWorkspace,
    InvalidationResult,
    RankWorkspace,
    Result,
    RouteDecision,
    RoutePolicy,
    RouteWorkspace,
    batch_pack,
    build_csr_graph,
    cache_rank,
    compute_penalized_edge_cost,
    fnv1a_64,
    format_idempotency_key,
    graph_invalidate,
    route_pick,
    validate_csr_structure,
)

__version__ = "0.1.0"

__all__ = [
    "__version__",
    "BatchPackResult",
    "BatchWorkspace",
    "CacheRankResult",
    "CoreError",
    "CoreErrorCode",
    "CsrMatrix",
    "EndpointTelemetryTracker",
    "ForjaSyncCoreError",
    "GraphWorkspace",
    "InvalidationResult",
    "OfflineSyncDispatcher",
    "QueuedEnvelope",
    "RankWorkspace",
    "Result",
    "RouteDecision",
    "RoutePolicy",
    "RouteWorkspace",
    "batch_pack",
    "build_csr_graph",
    "cache_rank",
    "compute_penalized_edge_cost",
    "fnv1a_64",
    "format_idempotency_key",
    "graph_invalidate",
    "route_pick",
    "validate_csr_structure",
]
