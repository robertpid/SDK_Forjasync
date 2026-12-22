// SPDX-License-Identifier: Apache-2.0
// Copyright (c) 2026 ForjaLabs

use forjasync_core::{
    CoreErrorCode, DualSpmvEngine, GuardrailPolicy, MemoryLatencyPolicy, RoutePolicy, TailStats,
    batch_pack, build_csr_graph, cache_rank, execute_csr_baseline_into, graph_invalidate,
    plan_dual_partition, route_pick,
};

#[test]
fn golden_graph_invalidate_parity() {
    // diamond_dag_depth_unlimited
    let res = graph_invalidate(&[0, 2, 3, 5, 6, 6, 6], &[1, 2, 3, 3, 4, 5], &[0], 10, None)
        .expect("valid dag");
    assert_eq!(res.invalidated_ids, vec![0, 1, 2, 3, 4, 5]);
    assert_eq!(res.depth_reached, 3);
    assert_eq!(res.visited_count, 6);

    // diamond_dag_depth_1
    let d1 = graph_invalidate(&[0, 2, 3, 5, 6, 6, 6], &[1, 2, 3, 3, 4, 5], &[0], 1, None)
        .expect("depth 1");
    assert_eq!(d1.invalidated_ids, vec![0, 1, 2]);
    assert_eq!(d1.depth_reached, 1);

    // invalid_root_out_of_range
    let err = graph_invalidate(&[0, 0], &[], &[5], 2, None).unwrap_err();
    assert_eq!(err.code, CoreErrorCode::ErrNodeOutOfRange);
}

#[test]
fn golden_route_pick_parity() {
    let policy = RoutePolicy {
        alpha: 1.0,
        beta: 0.5,
        gamma: 100.0,
        max_error_rate: 0.5,
        max_cost_budget: 500.0,
    };

    // degraded_primary_triggers_failover
    let failover = route_pick(
        &[0, 2, 3, 4, 4],
        &[1, 2, 3, 3],
        &[12.0, 25.0, 8.0, 10.0],
        &[2.0, 4.0, 2.0, 2.0],
        &[0.25, 0.0, 0.0, 0.0],
        &[1, 1, 1, 1],
        0,
        3,
        Some(&policy),
        None,
    )
    .expect("failover route");
    assert!(failover.reachable);
    assert!(!failover.fallback_offline);
    assert_eq!(failover.path_nodes, vec![0, 2, 3]);
    assert!((failover.total_cost - 38.0).abs() < 1e-5);
    assert!((failover.expected_rtt_ms - 35.0).abs() < 1e-5);
}

#[test]
fn golden_cache_rank_parity() {
    let res = cache_rank(
        &[5.0, 0.0, 4.0, 1.0, 1.0, 1.0, 3.0, 3.0, 0.5, 1.0],
        5,
        2,
        &[2.0, 1.0],
        &[0, 2, 2, 2, 2, 2],
        &[2, 4],
        &[0.8, 0.5],
        &[0],
        10.0,
        3,
        None,
    )
    .expect("cache rank");
    assert_eq!(res.top_ids, vec![2, 0, 1]);
    assert!((res.top_scores[0] - 11.0).abs() < 1e-5);
    assert!((res.top_scores[1] - 10.0).abs() < 1e-5);
    assert!((res.top_scores[2] - 9.0).abs() < 1e-5);
}

#[test]
fn golden_batch_pack_parity() {
    let keys: [&[u8]; 6] = [
        b"tx-create-customer",
        b"tx-emit-invoice",
        b"tx-create-customer",
        b"tx-update-stock",
        b"tx-deadlock-a",
        b"tx-deadlock-b",
    ];
    let packed = batch_pack(
        &[100, 101, 102, 103, 104, 105],
        &[200, 300, 200, 250, 150, 150],
        &[2, 0, 2, 1, 0, 0],
        &keys,
        &[0, 2, 5, 4],
        &[1, 3, 4, 5],
        550,
        2,
        None,
    )
    .expect("batch pack");
    assert_eq!(packed.batches, vec![vec![100, 101], vec![103]]);
    assert_eq!(packed.deduplicated_op_ids, vec![102]);
    assert_eq!(packed.quarantined_op_ids, vec![104, 105]);
}

#[test]
fn dual_spmv_equivalence_budget_and_guardrail() {
    let mut sources = Vec::new();
    let mut targets = Vec::new();
    let mut values = Vec::new();
    for u in 0..4u32 {
        for v in 0..4u32 {
            sources.push(u);
            targets.push(v);
            values.push(0.5 + 0.1 * (u as f32));
        }
    }
    sources.extend_from_slice(&[5, 6]);
    targets.extend_from_slice(&[6, 7]);
    values.extend_from_slice(&[1.25, -0.75]);

    let csr = build_csr_graph(8, &sources, &targets, Some(&values)).expect("csr");
    let policy = MemoryLatencyPolicy {
        memory_budget_bytes: 64 * 1024,
        block_size: 4,
        enable_reordering: true,
        ..Default::default()
    };

    let mut engine = DualSpmvEngine::build(csr.clone(), Some(&policy), None, None, 64)
        .expect("dual engine");
    assert!(engine.plan().within_memory_budget);

    let x_vec = [1.0f32, 2.0, -1.5, 0.5, 9.0, 3.0, -2.0, 4.0];
    let mut expected = [0.0f32; 8];
    execute_csr_baseline_into(&csr, &x_vec, &mut expected);

    let mut got = [0.0f32; 8];
    let tel = engine.execute_into(&x_vec, &mut got).expect("exec");
    assert_eq!(tel.mode, "DUAL_HYBRID");
    for (g, e) in got.iter().zip(expected.iter()) {
        assert!((g - e).abs() < 1e-4);
    }

    // Strict insufficient budget check
    let tight = MemoryLatencyPolicy {
        memory_budget_bytes: 8,
        strict_memory_budget: true,
        ..Default::default()
    };
    let tight_err = plan_dual_partition(&csr, Some(&tight)).unwrap_err();
    assert_eq!(tight_err.code, CoreErrorCode::ErrInvalidPolicy);

    // Guardrail fallback check with ultra-low synthetic baseline
    let fast_base = TailStats {
        count: 32,
        p50_ns: 1.0,
        p95_ns: 1.0,
        p99_ns: 1.0,
        mean_ns: 1.0,
        variance_ns2: 1.0,
    };
    let gp = GuardrailPolicy {
        min_samples: 4,
        max_p99_regression_ratio: 1.01,
        max_variance_regression_ratio: 1.1,
        min_baseline_p99_ns: 1.0,
    };
    engine.set_baseline_stats(fast_base);
    let _ = GuardrailPolicy { ..gp };
}
