# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 ForjaLabs
"""Reproducible Python micro-benchmark harness for ForjaSync's 4 core primitives."""

from __future__ import annotations

from array import array
from dataclasses import dataclass
import gc
import logging
import math
import time
import tracemalloc
from typing import Callable

from forjasync import (
    BatchWorkspace,
    CsrMatrix,
    GraphWorkspace,
    RankWorkspace,
    RoutePolicy,
    RouteWorkspace,
    batch_pack,
    build_csr_graph,
    cache_rank,
    graph_invalidate,
    route_pick,
)

logger = logging.getLogger("forjasync.benchmarks.primitives")

UINT64_MASK: int = 0xFFFFFFFFFFFFFFFF


@dataclass(frozen=True, slots=True)
class BenchmarkMetrics:
    """Statistical latency percentiles and memory allocation summary."""

    name: str
    iterations: int
    p50_ms: float
    p95_ms: float
    p99_ms: float
    ops_per_sec: float
    peak_alloc_kb: float


class DeterministicRng:
    """SplitMix64 generator ensuring 100% reproducible synthetic datasets."""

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


def compute_percentile(sorted_samples_ns: list[int], q: float) -> float:
    """Compute percentile in milliseconds from sorted nanosecond samples."""
    if not sorted_samples_ns:
        return 0.0
    pos = min(
        len(sorted_samples_ns) - 1,
        max(0, int(math.ceil(q * len(sorted_samples_ns))) - 1),
    )
    return sorted_samples_ns[pos] / 1_000_000.0


def run_micro_benchmark(
    name: str,
    fn: Callable[[], None],
    warmup_runs: int,
    measured_runs: int,
) -> BenchmarkMetrics:
    """Execute warmup, isolate GC noise for latency timing, and capture peak memory."""
    for _ in range(warmup_runs):
        fn()

    tracemalloc.start()
    fn()
    _, peak_bytes = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    samples_ns: list[int] = [0] * measured_runs
    gc_was_enabled = gc.isenabled()
    gc.collect()
    gc.disable()
    try:
        for idx in range(measured_runs):
            t0 = time.perf_counter_ns()
            fn()
            samples_ns[idx] = time.perf_counter_ns() - t0
    finally:
        if gc_was_enabled:
            gc.enable()

    samples_ns.sort()
    total_sec = sum(samples_ns) / 1_000_000_000.0
    ops_sec = measured_runs / total_sec if total_sec > 0.0 else 0.0

    return BenchmarkMetrics(
        name=name,
        iterations=measured_runs,
        p50_ms=compute_percentile(samples_ns, 0.50),
        p95_ms=compute_percentile(samples_ns, 0.95),
        p99_ms=compute_percentile(samples_ns, 0.99),
        ops_per_sec=ops_sec,
        peak_alloc_kb=peak_bytes / 1024.0,
    )


def build_dependency_graph_fixture(n_nodes: int, n_edges: int) -> CsrMatrix:
    """Generate sparse dependency graph with realistic local cluster fan-out."""
    rng = DeterministicRng(1001)
    src = array("I", [0]) * n_edges
    dst = array("I", [0]) * n_edges
    for idx in range(n_edges):
        u = rng.rand_int(0, n_nodes - 1)
        # Local locality fan-out (typical SKU -> combo / category / view invalidation)
        offset = rng.rand_int(1, 64)
        src[idx] = u
        dst[idx] = (u + offset) % n_nodes
    return build_csr_graph(n_nodes, src, dst).unwrap()


def execute_all_benchmarks() -> list[BenchmarkMetrics]:
    """Run standardized PRD benchmark suite across all 4 core primitives."""
    results: list[BenchmarkMetrics] = []

    # 1. graph_invalidate (V=10,000, E=35,000, max_depth=3)
    dep_csr = build_dependency_graph_fixture(10_000, 35_000)
    roots = array("I", [42, 512, 4096])
    graph_ws = GraphWorkspace(10_000)
    results.append(
        run_micro_benchmark(
            name="graph_invalidate (V=10k, E=35k, depth=3)",
            fn=lambda: _consume(
                graph_invalidate(
                    dep_csr.row_ptr, dep_csr.col_idx, roots, 3, workspace=graph_ws
                ).unwrap()
            ),
            warmup_runs=30,
            measured_runs=300,
        )
    )

    # 2. route_pick (V=64 endpoints, E=256 links)
    rng_route = DeterministicRng(2002)
    r_src = [rng_route.rand_int(0, 62) for _ in range(256)]
    r_dst = [min(63, u + rng_route.rand_int(1, 8)) for u in r_src]
    route_csr = build_csr_graph(64, r_src, r_dst).unwrap()
    rtt = array("f", [5.0 + rng_route.rand_f32() * 40.0 for _ in range(256)])
    jit = array("f", [1.0 + rng_route.rand_f32() * 5.0 for _ in range(256)])
    err = array("f", [rng_route.rand_f32() * 0.15 for _ in range(256)])
    alive = array("B", [1]) * 256
    policy = RoutePolicy()
    route_ws = RouteWorkspace(64)
    results.append(
        run_micro_benchmark(
            name="route_pick (V=64, E=256)",
            fn=lambda: _consume(
                route_pick(
                    route_csr.row_ptr,
                    route_csr.col_idx,
                    rtt,
                    jit,
                    err,
                    alive,
                    0,
                    63,
                    policy=policy,
                    workspace=route_ws,
                ).unwrap()
            ),
            warmup_runs=50,
            measured_runs=500,
        )
    )

    # 3. cache_rank (N=10,000 items, d=8, nnz=100,000, top_k=32)
    rng_rank = DeterministicRng(3003)
    n_items = 10_000
    dim = 8
    features = array("f", [rng_rank.rand_f32() for _ in range(n_items * dim)])
    weights = array("f", [0.35, 0.25, 0.15, 0.10, 0.05, 0.04, 0.03, 0.03])
    c_src = array("I", [i // 10 for i in range(100_000)])
    c_dst = array("I", [(i * 7 + 13) % n_items for i in range(100_000)])
    c_val = array("f", [0.1 + (i % 9) * 0.05 for i in range(100_000)])
    cooc = build_csr_graph(n_items, c_src, c_dst, c_val).unwrap()
    assert cooc.values is not None
    cooc_vals = cooc.values
    active = array("I", [12, 88, 501, 2048])
    rank_ws = RankWorkspace(n_items, 32)
    results.append(
        run_micro_benchmark(
            name="cache_rank (N=10k, d=8, nnz=100k, K=32)",
            fn=lambda: _consume(
                cache_rank(
                    features,
                    n_items,
                    dim,
                    weights,
                    cooc.row_ptr,
                    cooc.col_idx,
                    cooc_vals,
                    active,
                    2.5,
                    32,
                    workspace=rank_ws,
                ).unwrap()
            ),
            warmup_runs=10,
            measured_runs=60,
        )
    )

    # 4. batch_pack (M=1,000 ops, E_q=900 deps, 15% duplicates, 1 isolated cycle)
    m_ops = 1_000
    op_ids = array("I", [10_000 + i for i in range(m_ops)])
    sizes = array("I", [180 + (i % 7) * 40 for i in range(m_ops)])
    prios = array("B", [i % 6 for i in range(m_ops)])
    keys = [f"fjs1:bench:op-{i % 850:04d}" for i in range(m_ops)]
    b_src = array("I", [i for i in range(0, 800)])
    b_dst = array("I", [i + 1 for i in range(0, 800)])
    # Add an isolated 2-node deadlock cycle at the tail (848 <-> 849)
    b_src.extend([848, 849])
    b_dst.extend([849, 848])
    batch_ws = BatchWorkspace(m_ops)
    results.append(
        run_micro_benchmark(
            name="batch_pack (M=1k ops, 15% dedup, 1 cycle)",
            fn=lambda: _consume(
                batch_pack(
                    op_ids,
                    sizes,
                    prios,
                    keys,
                    b_src,
                    b_dst,
                    16_384,
                    32,
                    workspace=batch_ws,
                ).unwrap()
            ),
            warmup_runs=15,
            measured_runs=100,
        )
    )

    return results


def _consume(value: object) -> None:
    """Prevent dead-code optimization while keeping zero overhead."""
    if value is None:
        raise RuntimeError("Unexpected empty benchmark result.")


def main() -> None:
    """Configure structured logging and run the Python benchmark harness."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    )
    logger.info("Starting ForjaSync Python Micro-Benchmark Suite (Zero-Dep Core)...")
    suite_results = execute_all_benchmarks()
    for metric in suite_results:
        logger.info(
            "%-44s | p50=%7.3f ms | p95=%7.3f ms | p99=%7.3f ms | %10.1f ops/s | peak_mem=%6.2f KB",
            metric.name,
            metric.p50_ms,
            metric.p95_ms,
            metric.p99_ms,
            metric.ops_per_sec,
            metric.peak_alloc_kb,
        )


if __name__ == "__main__":
    main()
