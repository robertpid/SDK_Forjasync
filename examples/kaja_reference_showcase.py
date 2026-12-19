# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 ForjaLabs
"""Reference integration showcase: Connecting ForjaSync's universal core to a real app (Kaja POS)."""

from __future__ import annotations

import logging

from forjasync import (
    EndpointTelemetryTracker,
    OfflineSyncDispatcher,
    QueuedEnvelope,
    build_csr_graph,
    cache_rank,
    format_idempotency_key,
    graph_invalidate,
)

logger = logging.getLogger("forjasync.examples.kaja_showcase")


def demonstrate_selective_invalidation() -> None:
    """Show how changing a base item invalidates only dependent combos and AI catalogs."""
    # Nodes: 0=Flour_1kg, 1=Oil_1L, 2=Bakery_Combo, 3=Wholesale_Tier, 4=WhatsApp_Catalog, 5=Beverage_Pack
    catalog_deps = build_csr_graph(
        n_nodes=6,
        sources=[0, 0, 1, 2],
        targets=[2, 3, 2, 4],
    ).unwrap()
    plan = graph_invalidate(
        catalog_deps.row_ptr, catalog_deps.col_idx, dirty_roots=[0], max_depth=3
    ).unwrap()
    logger.info(
        "1. graph_invalidate -> Modified node 0 invalidated exact dependent nodes %s (Beverage_Pack=5 untouched).",
        list(plan.invalidated_ids),
    )


def demonstrate_predictive_l1_prefetch() -> None:
    """Show how scanning a product prefetches co-occurring items in microseconds."""
    # 4 items, 3 features: [recency, scan_velocity, offline_criticality]
    features_flat = [
        0.9, 0.8, 1.0,  # Item 0: Cement bag
        0.4, 0.3, 0.5,  # Item 1: Paint bucket
        0.5, 0.4, 0.8,  # Item 2: Construction sand (co-occurs strongly with Cement!)
        0.3, 0.2, 0.4,  # Item 3: Rebar 1/2" (co-occurs with Cement!)
    ]
    cooc = build_csr_graph(
        n_nodes=4,
        sources=[0, 0],
        targets=[2, 3],
        edge_values=[0.92, 0.85],
    ).unwrap()
    assert cooc.values is not None

    ranked = cache_rank(
        features_flat=features_flat,
        n_items=4,
        dim=3,
        weights=[0.5, 0.3, 0.2],
        cooc_row_ptr=cooc.row_ptr,
        cooc_col_idx=cooc.col_idx,
        cooc_values=cooc.values,
        active_ids=[0],
        cooc_boost=1.5,
        top_k=3,
    ).unwrap()
    logger.info(
        "2. cache_rank -> Active scan [0] promoted L1 Top-3 items %s with scores %s.",
        list(ranked.top_ids),
        [round(sc, 3) for sc in ranked.top_scores],
    )


def demonstrate_resilient_gateway_routing() -> None:
    """Show automatic failover when primary tax/API gateway degrades."""
    # 0=App_Client, 1=Primary_Gateway, 2=Backup_Gateway, 3=Upstream_Authority
    topology = build_csr_graph(4, [0, 0, 1, 2], [1, 2, 3, 3]).unwrap()
    tracker = EndpointTelemetryTracker(topology, initial_rtt_ms=18.0, ewma_alpha=0.5)
    tracker.record_observation(edge_index=1, sample_rtt_ms=28.0, succeeded=True)

    # Simulate sudden outage/errors on primary link (edge 0)
    for _ in range(3):
        tracker.record_observation(edge_index=0, sample_rtt_ms=220.0, succeeded=False)

    route = tracker.select_route(source_id=0, target_id=3).unwrap()
    logger.info(
        "3. route_pick -> Degraded primary bypassed automatically; selected path %s (expected RTT=%.1f ms).",
        list(route.path_nodes),
        route.expected_rtt_ms,
    )


def demonstrate_idempotent_offline_sync() -> None:
    """Show deduplication, priority ordering, and deadlock quarantine on reconnection."""
    dispatcher = OfflineSyncDispatcher(max_batch_bytes=1_024, max_batch_ops=2)
    dup_customer_key = format_idempotency_key("kaja", "pos-01", "create_customer", 101)

    envelopes = [
        QueuedEnvelope(10, 220, priority=1, idempotency_key=dup_customer_key),
        QueuedEnvelope(
            11,
            340,
            priority=0,
            idempotency_key=format_idempotency_key("kaja", "pos-01", "emit_invoice", 102),
            depends_on_positions=(0,),
        ),
        QueuedEnvelope(12, 220, priority=1, idempotency_key=dup_customer_key),
        QueuedEnvelope(
            13,
            180,
            priority=3,
            idempotency_key=format_idempotency_key("kaja", "pos-01", "send_whatsapp", 103),
            depends_on_positions=(1,),
        ),
    ]
    packed = dispatcher.plan_batches(envelopes).unwrap()
    logger.info(
        "4. batch_pack -> Ordered batches=%s | deduplicated_retries=%s | quarantined=%s.",
        [list(b) for b in packed.batches],
        list(packed.deduplicated_op_ids),
        list(packed.quarantined_op_ids),
    )


def main() -> None:
    """Run all four universal primitive demonstrations."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(message)s",
    )
    logger.info("=== ForjaSync SDK by ForjaLabs — Reference Application Showcase ===")
    demonstrate_selective_invalidation()
    demonstrate_predictive_l1_prefetch()
    demonstrate_resilient_gateway_routing()
    demonstrate_idempotent_offline_sync()


if __name__ == "__main__":
    main()
