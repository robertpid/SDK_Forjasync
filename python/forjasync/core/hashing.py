# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 ForjaLabs
"""Deterministic 64-bit FNV-1a hashing and canonical Idempotency-Key generation."""

from __future__ import annotations

FNV1A_64_OFFSET_BASIS: int = 0xCBF29CE484222325
FNV1A_64_PRIME: int = 0x100000001B3
UINT64_MASK: int = 0xFFFFFFFFFFFFFFFF


def to_canonical_key_bytes(raw_key: str | bytes | bytearray | memoryview) -> bytes:
    """Normalize a string or binary idempotency key to immutable UTF-8 bytes."""
    if isinstance(raw_key, str):
        return raw_key.encode("utf-8")
    if isinstance(raw_key, bytes):
        return raw_key
    return bytes(raw_key)


def fnv1a_64(payload: str | bytes | bytearray | memoryview) -> int:
    """Compute cross-platform deterministic 64-bit FNV-1a hash (independent of PYTHONHASHSEED)."""
    raw = to_canonical_key_bytes(payload)
    digest = FNV1A_64_OFFSET_BASIS
    for byte_val in raw:
        digest ^= byte_val
        digest = (digest * FNV1A_64_PRIME) & UINT64_MASK
    return digest


def format_idempotency_key(
    namespace: str,
    origin_id: str,
    operation_kind: str,
    logical_sequence: str | int,
) -> str:
    """Build a canonical deterministic Idempotency-Key token with FNV-1a fingerprint."""
    canonical_seed = f"{namespace.strip()}|{origin_id.strip()}|{operation_kind.strip()}|{logical_sequence}"
    fingerprint = fnv1a_64(canonical_seed)
    return f"fjs1:{namespace.strip()}:{fingerprint:016x}"
