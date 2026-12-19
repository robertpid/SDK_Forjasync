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
from forjasync.core.errors import (
    CoreError,
    CoreErrorCode,
    ForjaSyncCoreError,
    Result,
)
from forjasync.core.graph_invalidate import InvalidationResult, graph_invalidate
from forjasync.core.hashing import fnv1a_64, format_idempotency_key
from forjasync.core.route_pick import (
    RouteDecision,
    RoutePolicy,
    compute_penalized_edge_cost,
    route_pick,
)

__all__ = [
    "BatchPackResult",
    "BatchWorkspace",
    "CacheRankResult",
    "CoreError",
    "CoreErrorCode",
    "CsrMatrix",
    "ForjaSyncCoreError",
    "GraphWorkspace",
    "InvalidationResult",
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
