# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 ForjaLabs
"""End-to-end mixed high-load workload simulation for ForjaSync."""

from __future__ import annotations

from array import array
import logging
import time

from forjasync import (
    EndpointTelemetryTracker,
    GraphWorkspace,
    OfflineSyncDispatcher,
    QueuedEnvelope,
    RankWorkspace,
    build_csr_graph,
    cache_rank,
    format_idempotency_key,
    graph_invalidate,
)

logger = logging.getLogger("forjasync.benchmarks.workload")


def run_mixed_workload_simulation() -> None:
    """Simulate burst item lookups, dependency invalidation, failover, and queue drain."""
    n_catalog = 5_000
    dim = 6

    dep_src = [i for i in range(4_000)]
    dep_dst = [(i * 3 + 7) % n_catalog for i in range(4_000)]
    dep_graph = build_csr_graph(n_catalog, dep_src, dep_dst).unwrap()
    graph_ws = GraphWorkspace(n_catalog)

    features = array("f", [((i * 17 + r * 31) % 100) / 100.0 for i in range(n_catalog) for r in range(dim)])
    weights = array("f", [0.4, 0.25, 0.15, 0.1, 0.05, 0.05])
    cooc_src = [i % n_catalog for i in range(25_000)]
    cooc_dst = [(i * 11 + 3) % n_catalog for i in range(25_000)]
    cooc_val = [0.25 for _ in range(25_000)]
    cooc_csr = build_csr_graph(n_catalog, cooc_src, cooc_dst, cooc_val).unwrap()
    assert cooc_csr.values is not None
    rank_ws = RankWorkspace(n_catalog, 16)

    mesh = build_csr_graph(6, [0, 0, 1, 2, 3, 4], [1, 2, 3, 4, 5, 5]).unwrap()
    tracker = EndpointTelemetryTracker(mesh, initial_rtt_ms=14.0, ewma_alpha=0.3)

    t_start = time.perf_counter()

    # 50 rapid interactive bursts (e.g., barcode scans or real-time API queries)
    total_invalidated = 0
    failover_switches = 0
    for step in range(50):
        active_context = array("I", [(step * 37) % n_catalog, (step * 53 + 1) % n_catalog])
        _ = cache_rank(
            features,
            n_catalog,
            dim,
            weights,
            cooc_csr.row_ptr,
            cooc_csr.col_idx,
            cooc_csr.values,
            active_context,
            3.0,
            16,
            workspace=rank_ws,
        ).unwrap()

        inv = graph_invalidate(
            dep_graph.row_ptr,
            dep_graph.col_idx,
            [active_context[0]],
            max_depth=3,
            workspace=graph_ws,
        ).unwrap()
        total_invalidated += inv.visited_count

        # Degrade primary link midway through burst
        primary_ok = step < 20
        tracker.record_observation(0, 15.0 if primary_ok else 180.0, succeeded=primary_ok)
        decision = tracker.select_route(0, 5).unwrap()
        if len(decision.path_nodes) > 1 and decision.path_nodes[1] == 2:
            failover_switches += 1

    # Reconnection drain of 1,500 queued offline operations (with 20% duplicate retries)
    dispatcher = OfflineSyncDispatcher(max_batch_bytes=8_192, max_batch_ops=25, initial_capacity=1_500)
    envelopes: list[QueuedEnvelope] = []
    for idx in range(1_500):
        logical_id = idx % 1_200
        idem = format_idempotency_key("workload", "node-01", "tx_sync", logical_id)
        deps = (idx - 1,) if (idx > 0 and idx % 5 != 0) else ()
        envelopes.append(
            QueuedEnvelope(
                op_id=50_000 + idx,
                size_bytes=256,
                priority=idx % 4,
                idempotency_key=idem,
                depends_on_positions=deps,
            )
        )
    batch_plan = dispatcher.plan_batches(envelopes).unwrap()
    elapsed_ms = (time.perf_counter() - t_start) * 1000.0

    logger.info(
        "Mixed workload completed in %.2f ms | bursts=50 | invalidated_nodes=%d | "
        "failover_decisions=%d | batches_emitted=%d | deduplicated_retries=%d",
        elapsed_ms,
        total_invalidated,
        failover_switches,
        len(batch_plan.batches),
        len(batch_plan.deduplicated_op_ids),
    )


def main() -> None:
    """Entry point for realistic multi-subsystem workload simulation."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    )
    run_mixed_workload_simulation()


if __name__ == "__main__":
    main()
