# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 ForjaLabs
"""Cross-language Golden Vector parity verification for ForjaSync Python."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
import unittest

from forjasync import (
    RoutePolicy,
    batch_pack,
    cache_rank,
    graph_invalidate,
    route_pick,
)

GOLDEN_DIR: Path = Path(__file__).resolve().parents[2] / "spec" / "golden_vectors"


def _load_cases(filename: str) -> list[dict[str, Any]]:
    payload = json.loads((GOLDEN_DIR / filename).read_text(encoding="utf-8"))
    cases: list[dict[str, Any]] = payload["cases"]
    return cases


class TestGoldenParityPython(unittest.TestCase):
    """Ensure Python core matches canonical multi-language Golden Vectors bit-for-bit."""

    def test_graph_invalidate_golden_vectors(self) -> None:
        for case in _load_cases("graph_invalidate_cases.json"):
            inp = case["input"]
            exp = case["expected"]
            res = graph_invalidate(
                inp["row_ptr"], inp["col_idx"], inp["dirty_roots"], inp["max_depth"]
            )
            self.assertEqual(res.ok, exp["ok"], msg=case["name"])
            if exp["ok"]:
                val = res.unwrap()
                self.assertEqual(list(val.invalidated_ids), exp["invalidated_ids"])
                self.assertEqual(val.depth_reached, exp["depth_reached"])
                self.assertEqual(val.visited_count, exp["visited_count"])
            else:
                assert res.error is not None
                self.assertEqual(res.error.code.value, exp["error_code"])

    def test_route_pick_golden_vectors(self) -> None:
        for case in _load_cases("route_pick_cases.json"):
            inp = case["input"]
            exp = case["expected"]
            pol_raw = inp["policy"]
            policy = RoutePolicy(
                alpha=pol_raw["alpha"],
                beta=pol_raw["beta"],
                gamma=pol_raw["gamma"],
                max_error_rate=pol_raw["max_error_rate"],
                max_cost_budget=pol_raw["max_cost_budget"],
            )
            res = route_pick(
                inp["row_ptr"],
                inp["col_idx"],
                inp["edge_rtt_ms"],
                inp["edge_jitter_ms"],
                inp["edge_error_rate"],
                inp["edge_alive_mask"],
                inp["source_id"],
                inp["target_id"],
                policy=policy,
            )
            self.assertEqual(res.ok, exp["ok"], msg=case["name"])
            val = res.unwrap()
            self.assertEqual(val.reachable, exp["reachable"])
            self.assertEqual(val.fallback_offline, exp["fallback_offline"])
            self.assertEqual(list(val.path_nodes), exp["path_nodes"])
            self.assertEqual(val.hop_count, exp["hop_count"])
            if exp["reachable"]:
                self.assertAlmostEqual(val.total_cost, exp["total_cost"], places=5)
                self.assertAlmostEqual(
                    val.expected_rtt_ms, exp["expected_rtt_ms"], places=5
                )

    def test_cache_rank_golden_vectors(self) -> None:
        for case in _load_cases("cache_rank_cases.json"):
            inp = case["input"]
            exp = case["expected"]
            res = cache_rank(
                inp["features_flat"],
                inp["n_items"],
                inp["dim"],
                inp["weights"],
                inp["cooc_row_ptr"],
                inp["cooc_col_idx"],
                inp["cooc_values"],
                inp["active_ids"],
                inp["cooc_boost"],
                inp["top_k"],
            )
            self.assertEqual(res.ok, exp["ok"], msg=case["name"])
            val = res.unwrap()
            self.assertEqual(list(val.top_ids), exp["top_ids"])
            for got_sc, exp_sc in zip(val.top_scores, exp["top_scores"]):
                self.assertAlmostEqual(got_sc, exp_sc, places=5)

    def test_batch_pack_golden_vectors(self) -> None:
        for case in _load_cases("batch_pack_cases.json"):
            inp = case["input"]
            exp = case["expected"]
            res = batch_pack(
                inp["op_ids"],
                inp["op_sizes_bytes"],
                inp["op_priorities"],
                inp["idempotency_keys"],
                inp["dep_sources"],
                inp["dep_targets"],
                inp["max_batch_bytes"],
                inp["max_batch_ops"],
            )
            self.assertEqual(res.ok, exp["ok"], msg=case["name"])
            if exp["ok"]:
                val = res.unwrap()
                self.assertEqual([list(b) for b in val.batches], exp["batches"])
                self.assertEqual(
                    list(val.deduplicated_op_ids), exp["deduplicated_op_ids"]
                )
                self.assertEqual(
                    list(val.quarantined_op_ids), exp["quarantined_op_ids"]
                )
            else:
                assert res.error is not None
                self.assertEqual(res.error.code.value, exp["error_code"])


if __name__ == "__main__":
    unittest.main()
