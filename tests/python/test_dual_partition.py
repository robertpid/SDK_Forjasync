# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 ForjaLabs
"""Deterministic unit tests for Dual Partition (CSR vs Dense) and p99 Guardrail."""

from __future__ import annotations

from array import array
import unittest

from forjasync import (
    CoreErrorCode,
    DualSpmvEngine,
    ExecutionTelemetry,
    GuardrailPolicy,
    MemoryLatencyPolicy,
    TailStats,
    build_csr_graph,
    execute_csr_baseline_into,
    plan_dual_partition,
)


class TestDualPartitionAndGuardrail(unittest.TestCase):
    """Verify mathematical equivalence, budget M enforcement, edge cases, and guardrail."""

    def test_disconnected_graph_and_extreme_hub_exact_equivalence(self) -> None:
        # Component 0: dense 4-node hub/clique (0..3)
        # Component 1: isolated node (4)
        # Component 2: chain (5 -> 6 -> 7)
        sources: list[int] = []
        targets: list[int] = []
        values: list[float] = []
        for u in range(4):
            for v in range(4):
                sources.append(u)
                targets.append(v)
                values.append(0.5 + 0.1 * u + 0.05 * v)
        sources.extend([5, 6])
        targets.extend([6, 7])
        values.extend([1.25, -0.75])

        csr = build_csr_graph(8, sources, targets, values).unwrap()
        policy = MemoryLatencyPolicy(
            memory_budget_bytes=64 * 1024,
            block_size=4,
            enable_reordering=True,
        )
        engine = DualSpmvEngine.build(csr, policy=policy).unwrap()
        self.assertTrue(engine.plan.within_memory_budget)
        self.assertLessEqual(engine.plan.total_memory_bytes, policy.memory_budget_bytes)
        self.assertGreaterEqual(
            sum(1 for b in engine.plan.blocks if b.is_dense), 1
        )

        x_vec = array("f", [1.0, 2.0, -1.5, 0.5, 9.0, 3.0, -2.0, 4.0])
        expected = array("f", [0.0]) * 8
        execute_csr_baseline_into(csr, x_vec, expected)

        events: list[ExecutionTelemetry] = []
        res = engine.execute(x_vec, telemetry_hook=events.append).unwrap()
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].mode, "DUAL_HYBRID")
        for got_v, exp_v in zip(res.y_out, expected):
            self.assertAlmostEqual(got_v, exp_v, places=4)

    def test_memory_budget_constraint_and_insufficient_m_handling(self) -> None:
        sources = [u for u in range(16) for _ in range(16)]
        targets = [v for _ in range(16) for v in range(16)]
        values = [0.25] * (16 * 16)
        csr = build_csr_graph(16, sources, targets, values).unwrap()

        # Tight budget: smaller than all-sparse bytes -> strict mode rejects deterministically
        strict_policy = MemoryLatencyPolicy(
            memory_budget_bytes=128,
            block_size=8,
            strict_memory_budget=True,
        )
        rejected = plan_dual_partition(csr, policy=strict_policy)
        self.assertFalse(rejected.ok)
        assert rejected.error is not None
        self.assertEqual(rejected.error.code, CoreErrorCode.ERR_INVALID_POLICY)

        # Non-strict mode with insufficient M keeps z_i = 0 (all sparse) safely
        graceful_policy = MemoryLatencyPolicy(
            memory_budget_bytes=128,
            block_size=8,
            strict_memory_budget=False,
        )
        graceful = plan_dual_partition(csr, policy=graceful_policy).unwrap()
        self.assertFalse(graceful.within_memory_budget)
        self.assertTrue(all(not b.is_dense for b in graceful.blocks))

    def test_empty_graph_and_invalid_vector_dimension_rejected(self) -> None:
        empty_csr = build_csr_graph(0, [], []).unwrap()
        engine = DualSpmvEngine.build(empty_csr).unwrap()
        out = engine.execute([]).unwrap()
        self.assertEqual(len(out.y_out), 0)

        non_empty = build_csr_graph(3, [0, 1], [1, 2], [1.0, 2.0]).unwrap()
        eng2 = DualSpmvEngine.build(non_empty).unwrap()
        bad_dim = eng2.execute([1.0, 2.0])
        self.assertFalse(bad_dim.ok)
        assert bad_dim.error is not None
        self.assertEqual(bad_dim.error.code, CoreErrorCode.ERR_DIMENSION_MISMATCH)

    def test_guardrail_trips_on_p99_regression_and_falls_back_to_baseline(self) -> None:
        csr = build_csr_graph(6, [0, 1, 2, 3, 4], [1, 2, 3, 4, 5], [1.0] * 5).unwrap()
        # Synthetic ultra-low baseline p99 so real Python execution trips the p99 guardrail
        synthetic_fast_baseline = TailStats(
            count=32,
            p50_ns=50.0,
            p95_ns=80.0,
            p99_ns=100.0,
            mean_ns=60.0,
            variance_ns2=100.0,
        )
        guardrail_policy = GuardrailPolicy(
            min_samples=8,
            max_p99_regression_ratio=1.05,
            max_variance_regression_ratio=1.2,
            min_baseline_p99_ns=100.0,
        )
        engine = DualSpmvEngine.build(
            csr,
            guardrail_policy=guardrail_policy,
            baseline_stats=synthetic_fast_baseline,
        ).unwrap()

        x_vec = array("f", [1.0, 2.0, 3.0, 4.0, 5.0, 6.0])
        last_tel: ExecutionTelemetry | None = None
        for _ in range(10):
            res = engine.execute(x_vec).unwrap()
            last_tel = res.telemetry

        assert last_tel is not None
        self.assertTrue(last_tel.guardrail_triggered)
        self.assertEqual(engine.active_mode, "BASELINE_FALLBACK")
        self.assertIn("p99_regression", last_tel.guardrail_reason)

        # Verify output remains mathematically exact after fallback
        expected = array("f", [0.0]) * 6
        execute_csr_baseline_into(csr, x_vec, expected)
        post_fallback = engine.execute(x_vec).unwrap()
        for got_v, exp_v in zip(post_fallback.y_out, expected):
            self.assertAlmostEqual(got_v, exp_v, places=5)

        engine.reset_guardrail()
        self.assertEqual(engine.active_mode, "DUAL_HYBRID")


if __name__ == "__main__":
    unittest.main()
