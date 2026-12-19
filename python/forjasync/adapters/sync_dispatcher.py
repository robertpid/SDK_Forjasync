# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 ForjaLabs
"""Universal offline/async queue dispatcher backed by ForjaSync batch_pack."""

from __future__ import annotations

from array import array
from dataclasses import dataclass
import logging
from typing import Sequence

from forjasync.core.batch_pack import BatchPackResult, batch_pack
from forjasync.core.buffers import BatchWorkspace, Uint8Buffer, Uint32Buffer
from forjasync.core.errors import Result

logger = logging.getLogger("forjasync.adapters.sync_dispatcher")


@dataclass(frozen=True, slots=True)
class QueuedEnvelope:
    """Domain-agnostic transactional operation envelope for sync batching."""

    op_id: int
    size_bytes: int
    priority: int
    idempotency_key: str
    depends_on_positions: tuple[int, ...] = ()


class OfflineSyncDispatcher:
    """Packs queued envelopes into deterministic, idempotent, cycle-safe batches."""

    __slots__ = ("_max_batch_bytes", "_max_batch_ops", "_workspace")

    def __init__(
        self,
        max_batch_bytes: int = 65_536,
        max_batch_ops: int = 64,
        initial_capacity: int = 256,
    ) -> None:
        self._max_batch_bytes: int = max_batch_bytes
        self._max_batch_ops: int = max_batch_ops
        self._workspace: BatchWorkspace = BatchWorkspace(initial_capacity)

    def plan_batches(
        self,
        envelopes: Sequence[QueuedEnvelope],
    ) -> Result[BatchPackResult]:
        """Pack envelopes into causally ordered batches using reusable BatchWorkspace."""
        op_ids: Uint32Buffer = array("I")
        sizes: Uint32Buffer = array("I")
        priorities: Uint8Buffer = array("B")
        keys: list[str] = []
        dep_sources: Uint32Buffer = array("I")
        dep_targets: Uint32Buffer = array("I")

        for target_pos, env in enumerate(envelopes):
            op_ids.append(env.op_id)
            sizes.append(env.size_bytes)
            priorities.append(env.priority)
            keys.append(env.idempotency_key)
            for prerequisite_pos in env.depends_on_positions:
                dep_sources.append(prerequisite_pos)
                dep_targets.append(target_pos)

        outcome = batch_pack(
            op_ids=op_ids,
            op_sizes_bytes=sizes,
            op_priorities=priorities,
            idempotency_keys=keys,
            dep_sources=dep_sources,
            dep_targets=dep_targets,
            max_batch_bytes=self._max_batch_bytes,
            max_batch_ops=self._max_batch_ops,
            workspace=self._workspace,
        )

        if outcome.ok and outcome.value is not None:
            plan = outcome.value
            if len(plan.quarantined_op_ids) > 0:
                logger.error(
                    "Quarantined %d cyclic/deadlocked operations during batch_pack.",
                    len(plan.quarantined_op_ids),
                )
        elif outcome.error is not None:
            logger.error(
                "batch_pack validation failed [%s]: %s",
                outcome.error.code.value,
                outcome.error.message,
            )

        return outcome
