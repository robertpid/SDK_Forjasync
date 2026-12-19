# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 ForjaLabs
"""Deterministic unit tests and edge cases for Primitive 2: route_pick."""

from __future__ import annotations

import math
import unittest

from forjasync import (
    CoreErrorCode,
    EndpointTelemetryTracker,
    RoutePolicy,
    RouteWorkspace,
    build_csr_graph,
    route_pick,
)


class TestRoutePickUnit(unittest.TestCase):
    """Verify error-penalized Dijkstra routing, tie-breaking, and EWMA failover."""

    def test_source_equals_target_returns_zero_cost_immediately(self) -> None:
        csr = build_csr_graph(3, [0, 1], [1, 2]).unwrap()
        res = route_pick(
            csr.row_ptr,
            csr.col_idx,
            [10.0, 10.0],
            [1.0, 1.0],
            [0.0, 0.0],
            [1, 1],
            source_id=1,
            target_id=1,
        ).unwrap()
        self.assertTrue(res.reachable)
        self.assertFalse(res.fallback_offline)
        self.assertEqual(list(res.path_nodes), [1])
        self.assertEqual(res.total_cost, 0.0)
        self.assertEqual(res.hop_count, 0)

    def test_equal_cost_tie_breaks_by_fewer_hops_then_lower_node_id(self) -> None:
        # Path A (1 hop): 0 -> 3 with cost 20
        # Path B (2 hops): 0 -> 1 -> 3 with cost 10 + 10 = 20
        csr = build_csr_graph(4, [0, 0, 1], [3, 1, 3]).unwrap()
        policy = RoutePolicy(alpha=1.0, beta=0.0, gamma=0.0, max_error_rate=0.9, max_cost_budget=100.0)
        res = route_pick(
            csr.row_ptr,
            csr.col_idx,
            [20.0, 10.0, 10.0],
            [0.0, 0.0, 0.0],
            [0.0, 0.0, 0.0],
            [1, 1, 1],
            source_id=0,
            target_id=3,
            policy=policy,
        ).unwrap()
        self.assertEqual(list(res.path_nodes), [0, 3])
        self.assertEqual(res.hop_count, 1)

    def test_budget_exceeded_triggers_clean_offline_fallback(self) -> None:
        csr = build_csr_graph(2, [0], [1]).unwrap()
        strict_policy = RoutePolicy(alpha=1.0, beta=0.0, gamma=0.0, max_error_rate=0.5, max_cost_budget=15.0)
        res = route_pick(
            csr.row_ptr,
            csr.col_idx,
            [25.0],
            [0.0],
            [0.0],
            [1],
            0,
            1,
            policy=strict_policy,
        ).unwrap()
        self.assertFalse(res.reachable)
        self.assertTrue(res.fallback_offline)
        self.assertTrue(math.isinf(res.total_cost))

    def test_nan_negative_and_invalid_error_rates_rejected(self) -> None:
        csr = build_csr_graph(2, [0], [1]).unwrap()
        ws = RouteWorkspace(4)

        nan_res = route_pick(csr.row_ptr, csr.col_idx, [math.nan], [0.0], [0.0], [1], 0, 1, workspace=ws)
        self.assertFalse(nan_res.ok)
        assert nan_res.error is not None
        self.assertEqual(nan_res.error.code, CoreErrorCode.ERR_INVALID_METRIC_VALUE)

        neg_res = route_pick(csr.row_ptr, csr.col_idx, [-5.0], [0.0], [0.0], [1], 0, 1, workspace=ws)
        self.assertFalse(neg_res.ok)
        assert neg_res.error is not None
        self.assertEqual(neg_res.error.code, CoreErrorCode.ERR_INVALID_METRIC_VALUE)

        over_err = route_pick(csr.row_ptr, csr.col_idx, [5.0], [0.0], [1.2], [1], 0, 1, workspace=ws)
        self.assertFalse(over_err.ok)
        assert over_err.error is not None
        self.assertEqual(over_err.error.code, CoreErrorCode.ERR_INVALID_METRIC_VALUE)

    def test_telemetry_tracker_adapter_automatically_fails_over_on_errors(self) -> None:
        # 0 -> 1 -> 3 (primary), 0 -> 2 -> 3 (secondary)
        topology = build_csr_graph(4, [0, 0, 1, 2], [1, 2, 3, 3]).unwrap()
        tracker = EndpointTelemetryTracker(topology, initial_rtt_ms=15.0, ewma_alpha=0.5)
        tracker.record_observation(edge_index=1, sample_rtt_ms=25.0, succeeded=True)

        initial_route = tracker.select_route(0, 3).unwrap()
        self.assertEqual(list(initial_route.path_nodes), [0, 1, 3])

        # Inject consecutive failures on primary link (edge 0: 0 -> 1)
        for _ in range(4):
            tracker.record_observation(edge_index=0, sample_rtt_ms=120.0, succeeded=False)

        failover_route = tracker.select_route(0, 3).unwrap()
        self.assertEqual(list(failover_route.path_nodes), [0, 2, 3])


if __name__ == "__main__":
    unittest.main()
