# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 ForjaLabs
"""Deterministic unit tests and edge cases for Primitive 1: graph_invalidate."""

from __future__ import annotations

import unittest

from forjasync import (
    CoreErrorCode,
    ForjaSyncCoreError,
    GraphWorkspace,
    build_csr_graph,
    graph_invalidate,
)


class TestGraphInvalidateUnit(unittest.TestCase):
    """Verify bounded CSR BFS invalidation across DAGs, cycles, and malformed inputs."""

    def test_depth_zero_returns_unique_roots_in_first_seen_order(self) -> None:
        csr = build_csr_graph(4, [0, 1, 2], [1, 2, 3]).unwrap()
        res = graph_invalidate(csr.row_ptr, csr.col_idx, [2, 0, 2, 0], max_depth=0).unwrap()
        self.assertEqual(list(res.invalidated_ids), [2, 0])
        self.assertEqual(res.depth_reached, 0)
        self.assertEqual(res.visited_count, 2)

    def test_cycle_and_self_loop_terminate_without_revisiting(self) -> None:
        csr = build_csr_graph(4, [0, 1, 2, 2, 3], [1, 2, 0, 3, 3]).unwrap()
        res = graph_invalidate(csr.row_ptr, csr.col_idx, [0], max_depth=100).unwrap()
        self.assertEqual(list(res.invalidated_ids), [0, 1, 2, 3])
        self.assertEqual(res.depth_reached, 3)
        self.assertEqual(res.visited_count, 4)

    def test_workspace_reuse_across_disjoint_calls_has_no_state_leakage(self) -> None:
        csr = build_csr_graph(6, [0, 1, 3, 4], [1, 2, 4, 5]).unwrap()
        shared_ws = GraphWorkspace(initial_capacity=2)

        first = graph_invalidate(csr.row_ptr, csr.col_idx, [0], 5, workspace=shared_ws).unwrap()
        second = graph_invalidate(csr.row_ptr, csr.col_idx, [3], 1, workspace=shared_ws).unwrap()

        self.assertEqual(list(first.invalidated_ids), [0, 1, 2])
        self.assertEqual(list(second.invalidated_ids), [3, 4])
        self.assertEqual(second.depth_reached, 1)

    def test_empty_roots_and_empty_graph(self) -> None:
        empty_csr = build_csr_graph(0, [], []).unwrap()
        res = graph_invalidate(empty_csr.row_ptr, empty_csr.col_idx, [], 3).unwrap()
        self.assertEqual(list(res.invalidated_ids), [])
        self.assertEqual(res.visited_count, 0)

    def test_malformed_csr_and_out_of_bounds_rejected_deterministically(self) -> None:
        bad_start = graph_invalidate([1, 1], [0], [0], 2)
        self.assertFalse(bad_start.ok)
        assert bad_start.error is not None
        self.assertEqual(bad_start.error.code, CoreErrorCode.ERR_INVALID_CSR_SHAPE)

        non_monotonic = graph_invalidate([0, 2, 1], [0, 1], [0], 2)
        self.assertFalse(non_monotonic.ok)
        assert non_monotonic.error is not None
        self.assertEqual(non_monotonic.error.code, CoreErrorCode.ERR_INVALID_CSR_SHAPE)

        neg_depth = graph_invalidate([0, 0], [], [], -1)
        self.assertFalse(neg_depth.ok)
        assert neg_depth.error is not None
        self.assertEqual(neg_depth.error.code, CoreErrorCode.ERR_INVALID_POLICY)

        with self.assertRaises(ForjaSyncCoreError):
            neg_depth.unwrap()


if __name__ == "__main__":
    unittest.main()
