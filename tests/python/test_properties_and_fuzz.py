# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 ForjaLabs
"""Property-based mathematical invariants and deterministic SplitMix64 fuzzing."""

from __future__ import annotations

from array import array
import math
import unittest

from forjasync import (
    RoutePolicy,
    batch_pack,
    build_csr_graph,
    cache_rank,
    compute_penalized_edge_cost,
    graph_invalidate,
    route_pick,
)

UINT64_MASK: int = 0xFFFFFFFFFFFFFFFF


class SplitMix64:
    """Zero-dependency deterministic 64-bit PRNG for reproducible fuzz testing."""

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
        span = high_inclusive - low + 1
        return low + (self.next_u64() % span)

    def rand_f32_unit(self) -> float:
        raw = (self.next_u64() >> 40) / float(1 << 24)
        return array("f", [raw])[0]


def _bellman_ford_reference(
    n_nodes: int,
    sources: list[int],
    targets: list[int],
    rtt: list[float],
    jitter: list[float],
    err_rate: list[float],
    alive: list[int],
    source_id: int,
    target_id: int,
    policy: RoutePolicy,
) -> float:
    """Exact O(V * E) Bellman-Ford oracle for route_pick optimality verification."""
    dist = [math.inf] * n_nodes
    dist[source_id] = 0.0
    rtt_f32 = array("f", rtt)
    jit_f32 = array("f", jitter)
    err_f32 = array("f", err_rate)

    for _ in range(n_nodes - 1):
        changed = False
        for idx, u in enumerate(sources):
            if alive[idx] == 0 or err_f32[idx] >= policy.max_error_rate:
                continue
            if math.isinf(dist[u]):
                continue
            v = targets[idx]
            w = compute_penalized_edge_cost(
                rtt_f32[idx], jit_f32[idx], err_f32[idx], policy
            )
            if dist[u] + w + 1e-12 < dist[v]:
                dist[v] = dist[u] + w
                changed = True
        if not changed:
            break
    return dist[target_id]


class TestPropertiesAndFuzz(unittest.TestCase):
    """Verify mathematical invariants across hundreds of randomized trials."""

    def test_property_graph_invalidate_root_permutation_invariance(self) -> None:
        rng = SplitMix64(20261219)
        for _ in range(100):
            n_nodes = rng.rand_int(5, 45)
            n_edges = rng.rand_int(0, n_nodes * 3)
            src = [rng.rand_int(0, n_nodes - 1) for _ in range(n_edges)]
            dst = [rng.rand_int(0, n_nodes - 1) for _ in range(n_edges)]
            csr = build_csr_graph(n_nodes, src, dst).unwrap()

            roots = [rng.rand_int(0, n_nodes - 1) for _ in range(rng.rand_int(1, 6))]
            reversed_roots = list(reversed(roots))
            max_depth = rng.rand_int(0, 6)

            res_a = graph_invalidate(csr.row_ptr, csr.col_idx, roots, max_depth).unwrap()
            res_b = graph_invalidate(
                csr.row_ptr, csr.col_idx, reversed_roots, max_depth
            ).unwrap()

            # Reachable closure set must be strictly invariant under root permutation
            self.assertEqual(set(res_a.invalidated_ids), set(res_b.invalidated_ids))
            self.assertEqual(res_a.visited_count, len(set(res_a.invalidated_ids)))

    def test_property_route_pick_matches_bellman_ford_oracle(self) -> None:
        rng = SplitMix64(0xF027A1AB5)
        policy = RoutePolicy(
            alpha=1.2,
            beta=0.4,
            gamma=80.0,
            max_error_rate=0.6,
            max_cost_budget=50_000.0,
        )
        for _ in range(100):
            n_nodes = rng.rand_int(4, 22)
            n_edges = rng.rand_int(4, n_nodes * 3)
            sources = [rng.rand_int(0, n_nodes - 1) for _ in range(n_edges)]
            targets = [rng.rand_int(0, n_nodes - 1) for _ in range(n_edges)]
            rtt = [rng.rand_f32_unit() * 100.0 for _ in range(n_edges)]
            jitter = [rng.rand_f32_unit() * 20.0 for _ in range(n_edges)]
            err_rate = [rng.rand_f32_unit() * 0.8 for _ in range(n_edges)]
            alive = [1 if rng.rand_int(0, 4) > 0 else 0 for _ in range(n_edges)]

            # Build aligned CSR and permuted edge metrics
            order = sorted(range(n_edges), key=lambda e: sources[e])
            s_sorted = [sources[e] for e in order]
            t_sorted = [targets[e] for e in order]
            rtt_s = [rtt[e] for e in order]
            jit_s = [jitter[e] for e in order]
            err_s = [err_rate[e] for e in order]
            alv_s = [alive[e] for e in order]
            csr = build_csr_graph(n_nodes, s_sorted, t_sorted).unwrap()

            src_node = rng.rand_int(0, n_nodes - 1)
            dst_node = rng.rand_int(0, n_nodes - 1)

            got = route_pick(
                csr.row_ptr,
                csr.col_idx,
                rtt_s,
                jit_s,
                err_s,
                alv_s,
                src_node,
                dst_node,
                policy=policy,
            ).unwrap()
            oracle_cost = _bellman_ford_reference(
                n_nodes,
                s_sorted,
                t_sorted,
                rtt_s,
                jit_s,
                err_s,
                alv_s,
                src_node,
                dst_node,
                policy,
            )

            if math.isinf(oracle_cost):
                self.assertFalse(got.reachable)
                self.assertTrue(got.fallback_offline)
            else:
                self.assertTrue(got.reachable)
                self.assertAlmostEqual(got.total_cost, oracle_cost, places=4)
                self.assertEqual(got.path_nodes[0], src_node)
                self.assertEqual(got.path_nodes[-1], dst_node)

    def test_property_cache_rank_matches_dense_reference(self) -> None:
        rng = SplitMix64(0xCA5E2A4C)
        for _ in range(80):
            n_items = rng.rand_int(5, 50)
            dim = rng.rand_int(1, 11)
            top_k = rng.rand_int(1, n_items)
            features = array(
                "f", [rng.rand_f32_unit() * 10.0 - 2.0 for _ in range(n_items * dim)]
            )
            weights = array(
                "f", [rng.rand_f32_unit() * 4.0 - 1.0 for _ in range(dim)]
            )

            n_cooc = rng.rand_int(0, n_items * 2)
            c_src = [rng.rand_int(0, n_items - 1) for _ in range(n_cooc)]
            c_dst = [rng.rand_int(0, n_items - 1) for _ in range(n_cooc)]
            c_val = [rng.rand_f32_unit() * 3.0 for _ in range(n_cooc)]
            cooc = build_csr_graph(n_items, c_src, c_dst, c_val).unwrap()
            assert cooc.values is not None

            active = [rng.rand_int(0, n_items - 1) for _ in range(rng.rand_int(0, 5))]
            boost = array("f", [rng.rand_f32_unit() * 5.0])[0]

            got = cache_rank(
                features,
                n_items,
                dim,
                weights,
                cooc.row_ptr,
                cooc.col_idx,
                cooc.values,
                active,
                boost,
                top_k,
            ).unwrap()

            ref_scores = array("f", [0.0]) * n_items
            for j in range(n_items):
                s = 0.0
                for r in range(dim):
                    s += features[j * dim + r] * weights[r]
                ref_scores[j] = s
            for act in dict.fromkeys(active):
                for nz in range(cooc.row_ptr[act], cooc.row_ptr[act + 1]):
                    col = cooc.col_idx[nz]
                    ref_scores[col] = ref_scores[col] + boost * cooc.values[nz]

            expected_order = sorted(
                range(n_items), key=lambda idx: (-ref_scores[idx], idx)
            )[:top_k]
            self.assertEqual(list(got.top_ids), expected_order)

    def test_fuzz_batch_pack_causal_partition_and_budget_invariants(self) -> None:
        rng = SplitMix64(0xBA7C49AC)
        for _ in range(120):
            n_ops = rng.rand_int(1, 60)
            max_bytes = rng.rand_int(256, 1024)
            max_ops = rng.rand_int(1, 10)

            op_ids = [1000 + i for i in range(n_ops)]
            sizes = [rng.rand_int(10, max_bytes) for _ in range(n_ops)]
            prios = [rng.rand_int(0, 12) for _ in range(n_ops)]
            key_pool_size = max(1, (n_ops * 3) // 4)
            keys = [f"idem-key-{rng.rand_int(0, key_pool_size)}" for _ in range(n_ops)]

            n_deps = rng.rand_int(0, n_ops * 2)
            dep_src = [rng.rand_int(0, n_ops - 1) for _ in range(n_deps)]
            dep_dst = [rng.rand_int(0, n_ops - 1) for _ in range(n_deps)]

            plan = batch_pack(
                op_ids,
                sizes,
                prios,
                keys,
                dep_src,
                dep_dst,
                max_bytes,
                max_ops,
            ).unwrap()

            emitted = [oid for b in plan.batches for oid in b]
            dedup = list(plan.deduplicated_op_ids)
            quarantined = list(plan.quarantined_op_ids)

            # Invariant 1: Exact conservation of all input operation IDs
            self.assertEqual(len(emitted) + len(dedup) + len(quarantined), n_ops)
            self.assertEqual(set(emitted) | set(dedup) | set(quarantined), set(op_ids))

            # Invariant 2: Every batch obeys max_ops and max_bytes budgets
            id_to_size = dict(zip(op_ids, sizes))
            for batch in plan.batches:
                self.assertGreater(len(batch), 0)
                self.assertLessEqual(len(batch), max_ops)
                self.assertLessEqual(sum(id_to_size[oid] for oid in batch), max_bytes)

            # Invariant 3: Strict topological causality for all emitted operations
            first_key_owner: dict[str, int] = {}
            for idx, k in enumerate(keys):
                if k not in first_key_owner:
                    first_key_owner[k] = op_ids[idx]

            emitted_pos = {oid: pos for pos, oid in enumerate(emitted)}
            quarantined_set = set(quarantined)
            for u_idx, v_idx in zip(dep_src, dep_dst):
                u_canon_id = first_key_owner[keys[u_idx]]
                v_canon_id = first_key_owner[keys[v_idx]]
                if u_canon_id == v_canon_id and u_idx != v_idx:
                    continue
                if v_canon_id in emitted_pos:
                    # A healthy emitted operation can NEVER depend on a quarantined operation
                    self.assertNotIn(u_canon_id, quarantined_set)
                    self.assertLess(emitted_pos[u_canon_id], emitted_pos[v_canon_id])


if __name__ == "__main__":
    unittest.main()
