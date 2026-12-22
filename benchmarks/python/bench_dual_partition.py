# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 ForjaLabs
"""Reproducible benchmark for Dual Partition (CSR vs Dense) and p99 Guardrail."""

from __future__ import annotations

from array import array
from dataclasses import dataclass
import gc
import logging
import math
import time
import tracemalloc

from forjasync import (
    CsrMatrix,
    DualSpmvEngine,
    GuardrailPolicy,
    LatencyRingBuffer,
    MemoryLatencyPolicy,
    TailStats,
    build_csr_graph,
    execute_csr_baseline_into,
)

logger = logging.getLogger("forjasync.benchmarks.dual_partition")

FIXED_SEED: int = 20261221
UINT64_MASK: int = 0xFFFFFFFFFFFFFFFF


class SplitMix64:
    """Deterministic 64-bit PRNG for reproducible synthetic graph generation."""

    __slots__ = ("_state",)

    def __init__(self, seed: int) -> None:
        self._state: int = seed & UINT64_MASK

    def next_u64(self) -> int:
        self._state = (self._state + 0x9E3779B97F4A7C15) & UINT64_MASK
        z = self._state
        z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & UINT64_MASK
        z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & UINT64_MASK
        return (z ^ (z >> 31)) & UINT64_MASK

    def rand_int(self, low: int, high_inclusive: int) -> int:
        return low + (self.next_u64() % (high_inclusive - low + 1))

    def rand_f32(self) -> float:
        return (self.next_u64() >> 40) / float(1 << 24)


@dataclass(frozen=True, slots=True)
class DualBenchReport:
    """Comparative metrics between Baseline CSR and Dual Hybrid SpMV."""

    scenario: str
    baseline_stats: TailStats
    dual_stats: TailStats
    baseline_peak_kb: float
    dual_peak_kb: float
    dense_blocks: int
    sparse_blocks: int
    partition_cuts: int
    estimated_cache_misses: int
    guardrail_mode: str


def build_hub_plus_long_tail_graph(n_nodes: int, seed: int) -> CsrMatrix:
    """Generate unbalanced degree graph: dense local hubs + sparse long-tail nodes."""
    rng = SplitMix64(seed)
    sources: list[int] = []
    targets: list[int] = []
    values: list[float] = []

    # 3 dense hub clusters (16 nodes each, high intra-cluster density)
    for cluster_idx in range(3):
        base = cluster_idx * 32
        for u in range(base, min(n_nodes, base + 16)):
            for v in range(base, min(n_nodes, base + 16)):
                if rng.rand_int(0, 9) < 8:
                    sources.append(u)
                    targets.append(v)
                    values.append(0.1 + rng.rand_f32())

    # Long tail: sparse random degree 1..2 on non-hub nodes (48..n_nodes-1)
    for u in range(96, n_nodes):
        deg = rng.rand_int(1, 2)
        for _ in range(deg):
            v = rng.rand_int(96, n_nodes - 1)
            sources.append(u)
            targets.append(v)
            values.append(0.05 + rng.rand_f32() * 0.5)

    return build_csr_graph(n_nodes, sources, targets, values).unwrap()


def build_random_scattered_anticase_graph(n_nodes: int, seed: int) -> CsrMatrix:
    """Generate uniform scattered random graph where dense blocks waste memory/cache."""
    rng = SplitMix64(seed)
    sources: list[int] = []
    targets: list[int] = []
    values: list[float] = []
    for u in range(n_nodes):
        for _ in range(4):
            sources.append(u)
            targets.append(rng.rand_int(0, n_nodes - 1))
            values.append(0.1 + rng.rand_f32())
    return build_csr_graph(n_nodes, sources, targets, values).unwrap()


def _measure_baseline_csr(
    matrix: CsrMatrix,
    x_vec: array[float],
    warmup: int,
    runs: int,
) -> tuple[TailStats, float]:
    """Measure baseline CSR SpMV latency distribution and peak allocation."""
    y_out = array("f", [0.0]) * matrix.n_rows
    for _ in range(warmup):
        execute_csr_baseline_into(matrix, x_vec, y_out)

    tracemalloc.start()
    execute_csr_baseline_into(matrix, x_vec, y_out)
    _, peak_bytes = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    ring = LatencyRingBuffer(runs)
    gc_enabled = gc.isenabled()
    gc.collect()
    gc.disable()
    try:
        for _ in range(runs):
            t0 = time.perf_counter_ns()
            execute_csr_baseline_into(matrix, x_vec, y_out)
            ring.record(time.perf_counter_ns() - t0)
    finally:
        if gc_enabled:
            gc.enable()
    return ring.summarize(), peak_bytes / 1024.0


def _measure_dual_engine(
    engine: DualSpmvEngine,
    x_vec: array[float],
    warmup: int,
    runs: int,
) -> tuple[TailStats, float]:
    """Measure DualSpmvEngine hot-path latency distribution and peak allocation."""
    for _ in range(warmup):
        engine.execute(x_vec).unwrap()

    tracemalloc.start()
    engine.execute(x_vec).unwrap()
    _, peak_bytes = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    ring = LatencyRingBuffer(runs)
    gc_enabled = gc.isenabled()
    gc.collect()
    gc.disable()
    try:
        for _ in range(runs):
            t0 = time.perf_counter_ns()
            engine.execute(x_vec).unwrap()
            ring.record(time.perf_counter_ns() - t0)
    finally:
        if gc_enabled:
            gc.enable()
    return ring.summarize(), peak_bytes / 1024.0


def run_benchmark_scenario(
    scenario_name: str,
    matrix: CsrMatrix,
    policy: MemoryLatencyPolicy,
    guardrail_policy: GuardrailPolicy | None = None,
    runs: int = 200,
) -> DualBenchReport:
    """Execute baseline vs DualSpmvEngine comparison for a given matrix."""
    rng = SplitMix64(FIXED_SEED + 7)
    x_vec = array("f", [rng.rand_f32() for _ in range(matrix.n_cols)])

    base_stats, base_kb = _measure_baseline_csr(matrix, x_vec, warmup=20, runs=runs)
    engine = DualSpmvEngine.build(
        matrix,
        policy=policy,
        guardrail_policy=guardrail_policy,
        baseline_stats=base_stats,
        ring_capacity=runs,
    ).unwrap()
    dual_stats, dual_kb = _measure_dual_engine(engine, x_vec, warmup=20, runs=runs)

    dense_cnt = sum(1 for b in engine.plan.blocks if b.is_dense)
    sparse_cnt = len(engine.plan.blocks) - dense_cnt

    return DualBenchReport(
        scenario=scenario_name,
        baseline_stats=base_stats,
        dual_stats=dual_stats,
        baseline_peak_kb=base_kb,
        dual_peak_kb=dual_kb,
        dense_blocks=dense_cnt,
        sparse_blocks=sparse_cnt,
        partition_cuts=engine.plan.partition_cuts,
        estimated_cache_misses=engine.plan.estimated_cache_misses,
        guardrail_mode=engine.active_mode,
    )


def main() -> None:
    """Run reproducible dual-partition validation benchmarks with fixed seed."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    )
    logger.info("Running Dual-Partition & Guardrail Validation Suite (seed=%d)...", FIXED_SEED)

    hub_graph = build_hub_plus_long_tail_graph(n_nodes=512, seed=FIXED_SEED)
    anticase_graph = build_random_scattered_anticase_graph(n_nodes=512, seed=FIXED_SEED + 1)

    reports = [
        run_benchmark_scenario(
            scenario_name="1. Hubs + Long Tail (M=256KB, Reorder=ON)",
            matrix=hub_graph,
            policy=MemoryLatencyPolicy(
                memory_budget_bytes=256 * 1024,
                block_size=16,
                enable_reordering=True,
            ),
        ),
        run_benchmark_scenario(
            scenario_name="2. Random Scattered Anti-Case (Guardrail Active)",
            matrix=anticase_graph,
            policy=MemoryLatencyPolicy(
                memory_budget_bytes=256 * 1024,
                block_size=16,
                enable_reordering=True,
            ),
            guardrail_policy=GuardrailPolicy(
                min_samples=16,
                max_p99_regression_ratio=1.10,
                max_variance_regression_ratio=1.35,
            ),
        ),
    ]

    for rep in reports:
        b = rep.baseline_stats
        d = rep.dual_stats
        b_std = math.sqrt(b.variance_ns2) / 1000.0
        d_std = math.sqrt(d.variance_ns2) / 1000.0
        logger.info(
            "%s | mode=%s | dense_blocks=%d sparse_blocks=%d | cuts=%d est_misses=%d",
            rep.scenario,
            rep.guardrail_mode,
            rep.dense_blocks,
            rep.sparse_blocks,
            rep.partition_cuts,
            rep.estimated_cache_misses,
        )
        logger.info(
            "  Baseline CSR : p50=%7.2fus p95=%7.2fus p99=%7.2fus std=%6.2fus peak=%.2fKB",
            b.p50_ns / 1000.0,
            b.p95_ns / 1000.0,
            b.p99_ns / 1000.0,
            b_std,
            rep.baseline_peak_kb,
        )
        logger.info(
            "  Dual Hybrid  : p50=%7.2fus p95=%7.2fus p99=%7.2fus std=%6.2fus peak=%.2fKB",
            d.p50_ns / 1000.0,
            d.p95_ns / 1000.0,
            d.p99_ns / 1000.0,
            d_std,
            rep.dual_peak_kb,
        )


if __name__ == "__main__":
    main()
