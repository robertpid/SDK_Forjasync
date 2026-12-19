# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 ForjaLabs
"""Contiguous EWMA link telemetry tracker feeding zero-allocation route_pick."""

from __future__ import annotations

from array import array
import logging
import math

from forjasync.core.buffers import (
    Float32Buffer,
    RouteWorkspace,
    Uint8Buffer,
)
from forjasync.core.csr import CsrMatrix
from forjasync.core.errors import Result
from forjasync.core.route_pick import RouteDecision, RoutePolicy, route_pick

logger = logging.getLogger("forjasync.adapters.telemetry_tracker")


class EndpointTelemetryTracker:
    """Maintains contiguous EWMA RTT, jitter, and error-rate buffers over a CSR topology."""

    __slots__ = (
        "_topology",
        "_policy",
        "_ewma_alpha",
        "_edge_rtt_ms",
        "_edge_jitter_ms",
        "_edge_error_rate",
        "_edge_alive_mask",
        "_workspace",
    )

    def __init__(
        self,
        topology: CsrMatrix,
        initial_rtt_ms: float = 20.0,
        ewma_alpha: float = 0.25,
        policy: RoutePolicy | None = None,
    ) -> None:
        if not math.isfinite(ewma_alpha) or ewma_alpha <= 0.0 or ewma_alpha > 1.0:
            raise ValueError("ewma_alpha must lie in (0.0, 1.0].")
        if not math.isfinite(initial_rtt_ms) or initial_rtt_ms < 0.0:
            raise ValueError("initial_rtt_ms must be finite and >= 0.")

        n_edges = len(topology.col_idx)
        self._topology: CsrMatrix = topology
        self._policy: RoutePolicy = policy if policy is not None else RoutePolicy()
        self._ewma_alpha: float = ewma_alpha
        self._edge_rtt_ms: Float32Buffer = array("f", [initial_rtt_ms]) * n_edges
        self._edge_jitter_ms: Float32Buffer = array("f", [0.0]) * n_edges
        self._edge_error_rate: Float32Buffer = array("f", [0.0]) * n_edges
        self._edge_alive_mask: Uint8Buffer = array("B", [1]) * n_edges
        self._workspace: RouteWorkspace = RouteWorkspace(topology.n_rows)

    def record_observation(
        self,
        edge_index: int,
        sample_rtt_ms: float,
        succeeded: bool,
    ) -> None:
        """Update EWMA RTT, jitter, and error rate for edge_index in O(1) in-place."""
        n_edges = len(self._edge_rtt_ms)
        if edge_index < 0 or edge_index >= n_edges:
            raise IndexError(f"edge_index {edge_index} outside [0, {n_edges}).")
        if not math.isfinite(sample_rtt_ms) or sample_rtt_ms < 0.0:
            raise ValueError("sample_rtt_ms must be finite and >= 0.")

        alpha = self._ewma_alpha
        keep = 1.0 - alpha

        prev_rtt = self._edge_rtt_ms[edge_index]
        abs_delta = abs(sample_rtt_ms - prev_rtt)
        self._edge_rtt_ms[edge_index] = keep * prev_rtt + alpha * sample_rtt_ms
        self._edge_jitter_ms[edge_index] = (
            keep * self._edge_jitter_ms[edge_index] + alpha * abs_delta
        )

        err_sample = 0.0 if succeeded else 1.0
        self._edge_error_rate[edge_index] = (
            keep * self._edge_error_rate[edge_index] + alpha * err_sample
        )

    def set_edge_alive(self, edge_index: int, is_alive: bool) -> None:
        """Toggle circuit availability flag for edge_index in O(1)."""
        n_edges = len(self._edge_alive_mask)
        if edge_index < 0 or edge_index >= n_edges:
            raise IndexError(f"edge_index {edge_index} outside [0, {n_edges}).")
        self._edge_alive_mask[edge_index] = 1 if is_alive else 0
        if not is_alive:
            logger.info("Edge %d marked offline in telemetry tracker.", edge_index)

    def select_route(self, source_id: int, target_id: int) -> Result[RouteDecision]:
        """Compute lowest-cost reliable path reusing preallocated RouteWorkspace."""
        return route_pick(
            row_ptr=self._topology.row_ptr,
            col_idx=self._topology.col_idx,
            edge_rtt_ms=self._edge_rtt_ms,
            edge_jitter_ms=self._edge_jitter_ms,
            edge_error_rate=self._edge_error_rate,
            edge_alive_mask=self._edge_alive_mask,
            source_id=source_id,
            target_id=target_id,
            policy=self._policy,
            workspace=self._workspace,
        )
