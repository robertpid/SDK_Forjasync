# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 ForjaLabs
"""Primitive 4: Deterministic idempotent deduplication, Kahn cycle isolation, and causal batching."""

from __future__ import annotations

from array import array
from dataclasses import dataclass
from typing import Sequence

from forjasync.core.buffers import (
    BatchWorkspace,
    Uint8Buffer,
    Uint32Buffer,
    to_uint8_buffer,
    to_uint32_buffer,
)
from forjasync.core.errors import CoreErrorCode, Result
from forjasync.core.hashing import fnv1a_64, to_canonical_key_bytes

MAX_PRIORITY_BUCKET: int = 7


@dataclass(frozen=True, slots=True)
class BatchPackResult:
    """Causally ordered batches, deduplicated operation IDs, and isolated cyclic IDs."""

    batches: tuple[Uint32Buffer, ...]
    deduplicated_op_ids: Uint32Buffer
    quarantined_op_ids: Uint32Buffer


def batch_pack(
    op_ids: Sequence[int] | Uint32Buffer,
    op_sizes_bytes: Sequence[int] | Uint32Buffer,
    op_priorities: Sequence[int] | bytes | bytearray | Uint8Buffer,
    idempotency_keys: Sequence[str | bytes | bytearray],
    dep_sources: Sequence[int] | Uint32Buffer,
    dep_targets: Sequence[int] | Uint32Buffer,
    max_batch_bytes: int,
    max_batch_ops: int,
    workspace: BatchWorkspace | None = None,
) -> Result[BatchPackResult]:
    """Deduplicate, topologically sort with 8-bucket Kahn O(M + E), quarantine cycles, and pack."""
    if (
        isinstance(max_batch_bytes, bool)
        or isinstance(max_batch_ops, bool)
        or not isinstance(max_batch_bytes, int)
        or not isinstance(max_batch_ops, int)
        or max_batch_bytes <= 0
        or max_batch_ops <= 0
    ):
        return Result.failure(
            CoreErrorCode.ERR_INVALID_POLICY,
            "max_batch_bytes and max_batch_ops must be positive integers.",
            "max_batch_bytes",
        )

    ids_buf, err = to_uint32_buffer(op_ids, "op_ids")
    if err is not None or ids_buf is None:
        return Result.failure(
            err.code if err else CoreErrorCode.ERR_INVALID_METRIC_VALUE,
            err.message if err else "Invalid op_ids.",
            "op_ids",
        )
    sizes_buf, err = to_uint32_buffer(op_sizes_bytes, "op_sizes_bytes")
    if err is not None or sizes_buf is None:
        return Result.failure(
            err.code if err else CoreErrorCode.ERR_INVALID_METRIC_VALUE,
            err.message if err else "Invalid op_sizes_bytes.",
            "op_sizes_bytes",
        )
    prio_buf, err = to_uint8_buffer(op_priorities, "op_priorities")
    if err is not None or prio_buf is None:
        return Result.failure(
            err.code if err else CoreErrorCode.ERR_INVALID_METRIC_VALUE,
            err.message if err else "Invalid op_priorities.",
            "op_priorities",
        )

    n_ops = len(ids_buf)
    if (
        len(sizes_buf) != n_ops
        or len(prio_buf) != n_ops
        or len(idempotency_keys) != n_ops
    ):
        return Result.failure(
            CoreErrorCode.ERR_DIMENSION_MISMATCH,
            "op_ids, op_sizes_bytes, op_priorities, and idempotency_keys must share length.",
            "idempotency_keys",
        )

    src_buf, err = to_uint32_buffer(dep_sources, "dep_sources")
    if err is not None or src_buf is None:
        return Result.failure(
            err.code if err else CoreErrorCode.ERR_INVALID_METRIC_VALUE,
            err.message if err else "Invalid dep_sources.",
            "dep_sources",
        )
    dst_buf, err = to_uint32_buffer(dep_targets, "dep_targets")
    if err is not None or dst_buf is None:
        return Result.failure(
            err.code if err else CoreErrorCode.ERR_INVALID_METRIC_VALUE,
            err.message if err else "Invalid dep_targets.",
            "dep_targets",
        )
    if len(src_buf) != len(dst_buf):
        return Result.failure(
            CoreErrorCode.ERR_DIMENSION_MISMATCH,
            "dep_sources and dep_targets must have equal length.",
            "dep_targets",
        )

    for idx in range(n_ops):
        if sizes_buf[idx] > max_batch_bytes:
            return Result.failure(
                CoreErrorCode.ERR_OVERSIZED_OPERATION,
                f"Operation at index {idx} ({sizes_buf[idx]} bytes) exceeds max_batch_bytes={max_batch_bytes}.",
                "op_sizes_bytes",
            )

    n_deps = len(src_buf)
    for edge_idx in range(n_deps):
        if src_buf[edge_idx] >= n_ops or dst_buf[edge_idx] >= n_ops:
            return Result.failure(
                CoreErrorCode.ERR_NODE_OUT_OF_RANGE,
                f"Dependency index ({src_buf[edge_idx]} -> {dst_buf[edge_idx]}) out of range [0, {n_ops}).",
                "dep_sources",
            )

    if n_ops == 0:
        return Result.success(
            BatchPackResult(
                batches=(),
                deduplicated_op_ids=array("I"),
                quarantined_op_ids=array("I"),
            )
        )

    ws = workspace if workspace is not None else BatchWorkspace(n_ops)
    ws.prepare(n_ops)
    remap = ws.remap

    # Phase 1: Canonical deduplication (fast UTF-8 str path + 64-bit FNV-1a binary/mixed path)
    canon_orig_idx: Uint32Buffer = array("I")
    dedup_ids: Uint32Buffer = array("I")
    all_str_keys = True
    for raw_k in idempotency_keys:
        if not isinstance(raw_k, str):
            all_str_keys = False
            break

    if all_str_keys:
        str_canon_map: dict[str, int] = {}
        for idx in range(n_ops):
            s_key = idempotency_keys[idx]
            assert isinstance(s_key, str)
            if len(s_key) == 0:
                return Result.failure(
                    CoreErrorCode.ERR_EMPTY_IDEMPOTENCY_KEY,
                    f"Empty Idempotency-Key at index {idx}.",
                    "idempotency_keys",
                )
            existing = str_canon_map.get(s_key)
            if existing is not None:
                remap[idx] = existing
                dedup_ids.append(ids_buf[idx])
            else:
                new_canon = len(canon_orig_idx)
                canon_orig_idx.append(idx)
                str_canon_map[s_key] = new_canon
                remap[idx] = new_canon
    else:
        hash_buckets: dict[int, list[tuple[bytes, int]]] = {}
        for idx in range(n_ops):
            raw_key = idempotency_keys[idx]
            if not isinstance(raw_key, (str, bytes, bytearray)):
                return Result.failure(
                    CoreErrorCode.ERR_EMPTY_IDEMPOTENCY_KEY,
                    "Idempotency key must be str or bytes.",
                    "idempotency_keys",
                )
            key_bytes = to_canonical_key_bytes(raw_key)
            if len(key_bytes) == 0:
                return Result.failure(
                    CoreErrorCode.ERR_EMPTY_IDEMPOTENCY_KEY,
                    f"Empty Idempotency-Key at index {idx}.",
                    "idempotency_keys",
                )
            digest = fnv1a_64(key_bytes)
            chain = hash_buckets.get(digest)
            matched_canon = -1
            if chain is not None:
                for existing_bytes, existing_canon in chain:
                    if existing_bytes == key_bytes:
                        matched_canon = existing_canon
                        break
            else:
                chain = []
                hash_buckets[digest] = chain

            if matched_canon >= 0:
                remap[idx] = matched_canon
                dedup_ids.append(ids_buf[idx])
            else:
                new_canon = len(canon_orig_idx)
                canon_orig_idx.append(idx)
                chain.append((key_bytes, new_canon))
                remap[idx] = new_canon

    n_canon = len(canon_orig_idx)
    in_degree = ws.in_degree

    # Remap edges onto canonical operations, preserving explicit self-loops and deduplicating parallel edges
    seen_edges: set[int] = set()
    canon_src: Uint32Buffer = array("I")
    canon_dst: Uint32Buffer = array("I")

    for edge_idx in range(n_deps):
        raw_u = src_buf[edge_idx]
        raw_v = dst_buf[edge_idx]
        u_c = remap[raw_u]
        v_c = remap[raw_v]
        if u_c == v_c and raw_u != raw_v:
            # Duplicate retry depending on its earlier canonical instance collapses cleanly
            continue
        packed_pair = (u_c << 32) | v_c
        if packed_pair in seen_edges:
            continue
        seen_edges.add(packed_pair)
        canon_src.append(u_c)
        canon_dst.append(v_c)
        in_degree[v_c] += 1

    # Build contiguous CSR over canonical dependency graph in O(U + E_c)
    n_canon_edges = len(canon_src)
    adj_ptr: Uint32Buffer = array("I", [0]) * (n_canon + 1)
    for edge_idx in range(n_canon_edges):
        adj_ptr[canon_src[edge_idx] + 1] += 1
    for c_idx in range(n_canon):
        adj_ptr[c_idx + 1] += adj_ptr[c_idx]

    write_pos: Uint32Buffer = array("I", adj_ptr[:n_canon])
    adj_col: Uint32Buffer = array("I", [0]) * n_canon_edges
    for edge_idx in range(n_canon_edges):
        u_c = canon_src[edge_idx]
        slot = write_pos[u_c]
        adj_col[slot] = canon_dst[edge_idx]
        write_pos[u_c] = slot + 1

    # Phase 2: 8-Bucket Priority Kahn Topological Sort in O(U + E_c)
    bucket_queues = ws.bucket_queues
    bucket_tails = ws.bucket_tails
    bucket_heads: Uint32Buffer = array("I", [0]) * 8
    queued_total = 0

    for c_idx in range(n_canon):
        if in_degree[c_idx] == 0:
            orig_i = canon_orig_idx[c_idx]
            prio = prio_buf[orig_i]
            if prio > MAX_PRIORITY_BUCKET:
                prio = MAX_PRIORITY_BUCKET
            tail = bucket_tails[prio]
            bucket_queues[prio][tail] = c_idx
            bucket_tails[prio] = tail + 1
            queued_total += 1

    topo_order = ws.topo_order
    topo_len = 0

    while queued_total > 0:
        chosen_bucket = 0
        while chosen_bucket <= MAX_PRIORITY_BUCKET:
            if bucket_heads[chosen_bucket] < bucket_tails[chosen_bucket]:
                break
            chosen_bucket += 1

        head_idx = bucket_heads[chosen_bucket]
        u_c = bucket_queues[chosen_bucket][head_idx]
        bucket_heads[chosen_bucket] = head_idx + 1
        queued_total -= 1

        topo_order[topo_len] = u_c
        topo_len += 1

        start = adj_ptr[u_c]
        end = adj_ptr[u_c + 1]
        for nz_idx in range(start, end):
            v_c = adj_col[nz_idx]
            rem_deg = in_degree[v_c] - 1
            in_degree[v_c] = rem_deg
            if rem_deg == 0:
                orig_v = canon_orig_idx[v_c]
                v_prio = prio_buf[orig_v]
                if v_prio > MAX_PRIORITY_BUCKET:
                    v_prio = MAX_PRIORITY_BUCKET
                v_tail = bucket_tails[v_prio]
                bucket_queues[v_prio][v_tail] = v_c
                bucket_tails[v_prio] = v_tail + 1
                queued_total += 1

    # Isolate cyclic or cycle-blocked operations without aborting healthy operations
    quarantined_ids: Uint32Buffer = array("I")
    if topo_len < n_canon:
        for c_idx in range(n_canon):
            if in_degree[c_idx] > 0:
                quarantined_ids.append(ids_buf[canon_orig_idx[c_idx]])

    # Phase 3: Causal sequential batch slicing respecting byte and count budgets
    batches: list[Uint32Buffer] = []
    current_batch: Uint32Buffer = array("I")
    current_bytes = 0

    for pos in range(topo_len):
        c_idx = topo_order[pos]
        orig_i = canon_orig_idx[c_idx]
        op_size = sizes_buf[orig_i]
        op_id = ids_buf[orig_i]

        if len(current_batch) > 0 and (
            len(current_batch) + 1 > max_batch_ops
            or current_bytes + op_size > max_batch_bytes
        ):
            batches.append(current_batch)
            current_batch = array("I")
            current_bytes = 0

        current_batch.append(op_id)
        current_bytes += op_size

    if len(current_batch) > 0:
        batches.append(current_batch)

    return Result.success(
        BatchPackResult(
            batches=tuple(batches),
            deduplicated_op_ids=dedup_ids,
            quarantined_op_ids=quarantined_ids,
        )
    )
