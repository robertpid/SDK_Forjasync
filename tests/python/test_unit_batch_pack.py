# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 ForjaLabs
"""Deterministic unit tests and edge cases for Primitive 4: batch_pack."""

from __future__ import annotations

import unittest

from forjasync import (
    CoreErrorCode,
    OfflineSyncDispatcher,
    QueuedEnvelope,
    batch_pack,
    format_idempotency_key,
)


class TestBatchPackUnit(unittest.TestCase):
    """Verify FNV-1a deduplication, 8-bucket Kahn topological sort, and cycle quarantine."""

    def test_all_duplicates_collapse_into_single_operation(self) -> None:
        key = format_idempotency_key("kaja-pos", "term-01", "emit_receipt", 42)
        res = batch_pack(
            op_ids=[10, 11, 12],
            op_sizes_bytes=[128, 128, 128],
            op_priorities=[1, 0, 2],
            idempotency_keys=[key, key, key],
            dep_sources=[0, 1],
            dep_targets=[1, 2],
            max_batch_bytes=512,
            max_batch_ops=8,
        ).unwrap()

        self.assertEqual([list(b) for b in res.batches], [[10]])
        self.assertEqual(list(res.deduplicated_op_ids), [11, 12])
        self.assertEqual(list(res.quarantined_op_ids), [])

    def test_explicit_self_loop_and_downstream_dependent_are_quarantined_cleanly(self) -> None:
        # op 0: healthy; op 1: self-loop (1 -> 1); op 2: depends on op 1 (1 -> 2)
        res = batch_pack(
            op_ids=[500, 501, 502],
            op_sizes_bytes=[100, 100, 100],
            op_priorities=[1, 0, 0],
            idempotency_keys=["k-healthy", "k-self-loop", "k-blocked"],
            dep_sources=[1, 1],
            dep_targets=[1, 2],
            max_batch_bytes=1024,
            max_batch_ops=10,
        ).unwrap()

        self.assertEqual([list(b) for b in res.batches], [[500]])
        self.assertEqual(list(res.quarantined_op_ids), [501, 502])

    def test_empty_idempotency_key_rejected(self) -> None:
        bad = batch_pack(
            op_ids=[1],
            op_sizes_bytes=[64],
            op_priorities=[0],
            idempotency_keys=[""],
            dep_sources=[],
            dep_targets=[],
            max_batch_bytes=256,
            max_batch_ops=4,
        )
        self.assertFalse(bad.ok)
        assert bad.error is not None
        self.assertEqual(bad.error.code, CoreErrorCode.ERR_EMPTY_IDEMPOTENCY_KEY)

    def test_offline_sync_dispatcher_adapter_orders_priorities_and_splits_batches(self) -> None:
        dispatcher = OfflineSyncDispatcher(max_batch_bytes=400, max_batch_ops=2)
        envelopes = [
            QueuedEnvelope(op_id=1, size_bytes=200, priority=3, idempotency_key="wa-notify", depends_on_positions=(1,)),
            QueuedEnvelope(op_id=2, size_bytes=250, priority=0, idempotency_key="sunat-invoice"),
            QueuedEnvelope(op_id=3, size_bytes=180, priority=1, idempotency_key="kardex-deduct", depends_on_positions=(1,)),
        ]
        plan = dispatcher.plan_batches(envelopes).unwrap()
        # op 2 (prio 0) must run first; op 3 (prio 1) runs before op 1 (prio 3)
        # Batch 0 holds op 2 (250B) alone because 250 + 180 = 430 > 400B; Batch 1 holds [3, 1] (380B <= 400B)
        self.assertEqual([list(b) for b in plan.batches], [[2], [3, 1]])


if __name__ == "__main__":
    unittest.main()
