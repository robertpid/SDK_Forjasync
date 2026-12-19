# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 ForjaLabs
"""Deterministic unit tests and edge cases for Primitive 3: cache_rank."""

from __future__ import annotations

import unittest

from forjasync import CoreErrorCode, RankWorkspace, cache_rank


class TestCacheRankUnit(unittest.TestCase):
    """Verify contiguous dot product, sparse CSR co-occurrence boost, and Top-K selection."""

    def test_non_multiple_of_four_dimension_and_duplicate_active_ids(self) -> None:
        # dim = 5 tests both the 4-wide unrolled loop and scalar tail
        features = [
            1.0, 0.0, 2.0, 1.0, 0.5,  # item 0: 1 + 0 + 2 + 1 + 0.5 = 4.5
            0.0, 1.0, 0.0, 1.0, 1.0,  # item 1: 0 + 1 + 0 + 1 + 1.0 = 3.0
            2.0, 2.0, 0.0, 0.0, 0.0,  # item 2: 2 + 2 + 0 + 0 + 0.0 = 4.0
        ]
        weights = [1.0, 1.0, 1.0, 1.0, 1.0]
        # item 0 boosts item 1 by 0.5 * 4.0 = +2.0 -> 5.0 (only applied once despite duplicate active_ids!)
        cooc_ptr = [0, 1, 1, 1]
        cooc_col = [1]
        cooc_val = [0.5]

        ws = RankWorkspace(initial_items=2, initial_k=1)
        res = cache_rank(
            features_flat=features,
            n_items=3,
            dim=5,
            weights=weights,
            cooc_row_ptr=cooc_ptr,
            cooc_col_idx=cooc_col,
            cooc_values=cooc_val,
            active_ids=[0, 0, 0],
            cooc_boost=4.0,
            top_k=10,
            workspace=ws,
        ).unwrap()

        self.assertEqual(list(res.top_ids), [1, 0, 2])
        self.assertAlmostEqual(res.top_scores[0], 5.0, places=5)
        self.assertAlmostEqual(res.top_scores[1], 4.5, places=5)
        self.assertAlmostEqual(res.top_scores[2], 4.0, places=5)

    def test_zero_items_or_zero_topk_returns_empty_buffers(self) -> None:
        empty_k = cache_rank([1.0, 2.0], 1, 2, [1.0, 1.0], [0, 0], [], [], [], 1.0, 0).unwrap()
        self.assertEqual(len(empty_k.top_ids), 0)

        empty_n = cache_rank([], 0, 2, [1.0, 1.0], [0], [], [], [], 1.0, 5).unwrap()
        self.assertEqual(len(empty_n.top_ids), 0)

    def test_negative_cooccurrence_or_mismatched_dimensions_rejected(self) -> None:
        bad_dim = cache_rank([1.0, 2.0, 3.0], 2, 2, [1.0, 1.0], [0, 0, 0], [], [], [], 1.0, 1)
        self.assertFalse(bad_dim.ok)
        assert bad_dim.error is not None
        self.assertEqual(bad_dim.error.code, CoreErrorCode.ERR_DIMENSION_MISMATCH)

        neg_cooc = cache_rank(
            [1.0, 1.0, 1.0, 1.0],
            2,
            2,
            [1.0, 1.0],
            [0, 1, 1],
            [1],
            [-0.2],
            [0],
            1.0,
            2,
        )
        self.assertFalse(neg_cooc.ok)
        assert neg_cooc.error is not None
        self.assertEqual(neg_cooc.error.code, CoreErrorCode.ERR_INVALID_METRIC_VALUE)


if __name__ == "__main__":
    unittest.main()
