# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 ForjaLabs
"""Contiguous typed buffer conversions and reusable zero-allocation Workspaces."""

from __future__ import annotations

from array import array
import math
from typing import Sequence

from forjasync.core.errors import CoreError, CoreErrorCode

UINT32_MAX: int = 0xFFFFFFFF
UINT8_MAX: int = 0xFF

Uint32Buffer = array[int]
Int32Buffer = array[int]
Float32Buffer = array[float]
Float64Buffer = array[float]
Uint8Buffer = array[int]


def to_uint32_buffer(
    raw_values: Sequence[int] | array[int],
    field_name: str,
) -> tuple[Uint32Buffer | None, CoreError | None]:
    """Convert or reuse a contiguous uint32 buffer ('I') with strict bounds checks."""
    if isinstance(raw_values, array) and raw_values.typecode == "I":
        return raw_values, None

    buf: Uint32Buffer = array("I")
    for item in raw_values:
        if isinstance(item, bool) or not isinstance(item, int):
            return None, CoreError(
                code=CoreErrorCode.ERR_INVALID_METRIC_VALUE,
                message="Expected integer elements for uint32 buffer.",
                field=field_name,
            )
        if item < 0 or item > UINT32_MAX:
            return None, CoreError(
                code=CoreErrorCode.ERR_NODE_OUT_OF_RANGE,
                message=f"Integer {item} out of uint32 range [0, {UINT32_MAX}].",
                field=field_name,
            )
        buf.append(item)
    return buf, None


def to_uint8_buffer(
    raw_values: Sequence[int] | bytes | bytearray | array[int],
    field_name: str,
) -> tuple[Uint8Buffer | None, CoreError | None]:
    """Convert or reuse a contiguous uint8 buffer ('B') with strict bounds checks."""
    if isinstance(raw_values, array) and raw_values.typecode == "B":
        return raw_values, None
    if isinstance(raw_values, (bytes, bytearray)):
        buf_bytes: Uint8Buffer = array("B")
        buf_bytes.frombytes(raw_values)
        return buf_bytes, None

    buf: Uint8Buffer = array("B")
    for item in raw_values:
        if isinstance(item, bool) or not isinstance(item, int):
            return None, CoreError(
                code=CoreErrorCode.ERR_INVALID_METRIC_VALUE,
                message="Expected integer elements for uint8 buffer.",
                field=field_name,
            )
        if item < 0 or item > UINT8_MAX:
            return None, CoreError(
                code=CoreErrorCode.ERR_INVALID_METRIC_VALUE,
                message=f"Integer {item} out of uint8 range [0, 255].",
                field=field_name,
            )
        buf.append(item)
    return buf, None


def to_float32_buffer(
    raw_values: Sequence[float | int] | array[float],
    field_name: str,
    require_non_negative: bool = False,
) -> tuple[Float32Buffer | None, CoreError | None]:
    """Convert or validate a contiguous IEEE-754 float32 buffer ('f')."""
    if isinstance(raw_values, array) and raw_values.typecode == "f":
        if len(raw_values) > 0:
            # IEEE-754 guarantee: float64 sum of float32 elements is finite iff all elements are finite
            if not math.isfinite(sum(raw_values)):
                return None, CoreError(
                    code=CoreErrorCode.ERR_INVALID_METRIC_VALUE,
                    message="Non-finite float32 value (NaN or Inf) rejected.",
                    field=field_name,
                )
            if require_non_negative and min(raw_values) < 0.0:
                return None, CoreError(
                    code=CoreErrorCode.ERR_INVALID_METRIC_VALUE,
                    message="Negative float32 metric rejected.",
                    field=field_name,
                )
        return raw_values, None

    buf: Float32Buffer = array("f")
    for raw_item in raw_values:
        if isinstance(raw_item, bool) or not isinstance(raw_item, (int, float)):
            return None, CoreError(
                code=CoreErrorCode.ERR_INVALID_METRIC_VALUE,
                message="Expected numeric elements for float32 buffer.",
                field=field_name,
            )
        fval = float(raw_item)
        if not math.isfinite(fval):
            return None, CoreError(
                code=CoreErrorCode.ERR_INVALID_METRIC_VALUE,
                message="Non-finite numeric value (NaN or Inf) rejected.",
                field=field_name,
            )
        if require_non_negative and fval < 0.0:
            return None, CoreError(
                code=CoreErrorCode.ERR_INVALID_METRIC_VALUE,
                message="Negative metric value rejected.",
                field=field_name,
            )
        buf.append(fval)
        if not math.isfinite(buf[-1]):
            return None, CoreError(
                code=CoreErrorCode.ERR_INVALID_METRIC_VALUE,
                message="Numeric value overflowed float32 range.",
                field=field_name,
            )
    return buf, None


class GraphWorkspace:
    """Preallocated contiguous scratchpad for zero-allocation BFS traversal."""

    __slots__ = ("queue_nodes", "queue_depths", "visited_bits")

    def __init__(self, initial_capacity: int = 256) -> None:
        cap = max(1, initial_capacity)
        words = (cap + 31) >> 5
        self.queue_nodes: Uint32Buffer = array("I", [0]) * cap
        self.queue_depths: Uint32Buffer = array("I", [0]) * cap
        self.visited_bits: Uint32Buffer = array("I", [0]) * words

    def prepare(self, n_nodes: int) -> None:
        """Ensure buffer capacity for n_nodes and zero-reset visited bitset in-place."""
        if len(self.queue_nodes) < n_nodes:
            grow = n_nodes - len(self.queue_nodes)
            self.queue_nodes.extend(array("I", [0]) * grow)
            self.queue_depths.extend(array("I", [0]) * grow)

        needed_words = (max(1, n_nodes) + 31) >> 5
        if len(self.visited_bits) < needed_words:
            self.visited_bits.extend(
                array("I", [0]) * (needed_words - len(self.visited_bits))
            )
        for word_idx in range(needed_words):
            self.visited_bits[word_idx] = 0


class RouteWorkspace:
    """Preallocated contiguous scratchpad for Dijkstra shortest-path routing."""

    __slots__ = (
        "dist",
        "rtt_acc",
        "hops",
        "parent",
        "settled_bits",
        "heap_nodes",
        "heap_pos",
    )

    def __init__(self, initial_capacity: int = 64) -> None:
        cap = max(1, initial_capacity)
        words = (cap + 31) >> 5
        self.dist: Float64Buffer = array("d", [math.inf]) * cap
        self.rtt_acc: Float64Buffer = array("d", [math.inf]) * cap
        self.hops: Uint32Buffer = array("I", [UINT32_MAX]) * cap
        self.parent: Int32Buffer = array("i", [-1]) * cap
        self.settled_bits: Uint32Buffer = array("I", [0]) * words
        self.heap_nodes: Uint32Buffer = array("I", [0]) * cap
        self.heap_pos: Int32Buffer = array("i", [-1]) * cap

    def prepare(self, n_nodes: int) -> None:
        """Resize if required and reset node states in-place."""
        if len(self.dist) < n_nodes:
            grow = n_nodes - len(self.dist)
            self.dist.extend(array("d", [math.inf]) * grow)
            self.rtt_acc.extend(array("d", [math.inf]) * grow)
            self.hops.extend(array("I", [UINT32_MAX]) * grow)
            self.parent.extend(array("i", [-1]) * grow)
            self.heap_nodes.extend(array("I", [0]) * grow)
            self.heap_pos.extend(array("i", [-1]) * grow)

        words = (max(1, n_nodes) + 31) >> 5
        if len(self.settled_bits) < words:
            self.settled_bits.extend(array("I", [0]) * (words - len(self.settled_bits)))

        for idx in range(n_nodes):
            self.dist[idx] = math.inf
            self.rtt_acc[idx] = math.inf
            self.hops[idx] = UINT32_MAX
            self.parent[idx] = -1
            self.heap_pos[idx] = -1
        for word_idx in range(words):
            self.settled_bits[word_idx] = 0


class RankWorkspace:
    """Preallocated contiguous scratchpad for L1 vector scoring and Top-K heap."""

    __slots__ = ("scores", "active_bits", "heap_ids", "heap_scores")

    def __init__(self, initial_items: int = 256, initial_k: int = 32) -> None:
        cap = max(1, initial_items)
        k_cap = max(1, initial_k)
        words = (cap + 31) >> 5
        self.scores: Float32Buffer = array("f", [0.0]) * cap
        self.active_bits: Uint32Buffer = array("I", [0]) * words
        self.heap_ids: Uint32Buffer = array("I", [0]) * k_cap
        self.heap_scores: Float32Buffer = array("f", [0.0]) * k_cap

    def prepare(self, n_items: int, top_k: int) -> None:
        """Ensure contiguous capacities and clear bitset words."""
        if len(self.scores) < n_items:
            self.scores.extend(array("f", [0.0]) * (n_items - len(self.scores)))
        words = (max(1, n_items) + 31) >> 5
        if len(self.active_bits) < words:
            self.active_bits.extend(array("I", [0]) * (words - len(self.active_bits)))
        for word_idx in range(words):
            self.active_bits[word_idx] = 0

        k_cap = max(1, top_k)
        if len(self.heap_ids) < k_cap:
            grow_k = k_cap - len(self.heap_ids)
            self.heap_ids.extend(array("I", [0]) * grow_k)
            self.heap_scores.extend(array("f", [0.0]) * grow_k)


class BatchWorkspace:
    """Preallocated contiguous scratchpad for topological batch packing."""

    __slots__ = ("remap", "in_degree", "topo_order", "bucket_queues", "bucket_tails")

    def __init__(self, initial_ops: int = 256) -> None:
        cap = max(1, initial_ops)
        self.remap: Uint32Buffer = array("I", [0]) * cap
        self.in_degree: Uint32Buffer = array("I", [0]) * cap
        self.topo_order: Uint32Buffer = array("I", [0]) * cap
        self.bucket_queues: tuple[Uint32Buffer, ...] = tuple(
            array("I", [0]) * cap for _ in range(8)
        )
        self.bucket_tails: Uint32Buffer = array("I", [0]) * 8

    def prepare(self, n_ops: int) -> None:
        """Ensure buffer capacities and zero-reset degrees and bucket pointers."""
        cap = max(1, n_ops)
        if len(self.remap) < cap:
            grow = cap - len(self.remap)
            self.remap.extend(array("I", [0]) * grow)
            self.in_degree.extend(array("I", [0]) * grow)
            self.topo_order.extend(array("I", [0]) * grow)
            for bucket in self.bucket_queues:
                bucket.extend(array("I", [0]) * grow)
        for idx in range(n_ops):
            self.in_degree[idx] = 0
        for bucket_idx in range(8):
            self.bucket_tails[bucket_idx] = 0
