// SPDX-License-Identifier: Apache-2.0
// Copyright (c) 2026 ForjaLabs

//! Deterministic 64-bit FNV-1a hashing and canonical Idempotency-Key formatting.

const FNV1A_64_OFFSET_BASIS: u64 = 0xcbf2_9ce4_8422_2325;
const FNV1A_64_PRIME: u64 = 0x0100_0000_01b3;

/// Compute cross-platform deterministic 64-bit FNV-1a digest.
#[inline]
pub fn fnv1a_64(payload: &[u8]) -> u64 {
    let mut digest = FNV1A_64_OFFSET_BASIS;
    for &b in payload {
        digest ^= b as u64;
        digest = digest.wrapping_mul(FNV1A_64_PRIME);
    }
    digest
}

/// Build a canonical deterministic Idempotency-Key token with FNV-1a fingerprint.
pub fn format_idempotency_key(
    namespace: &str,
    origin_id: &str,
    operation_kind: &str,
    logical_sequence: &str,
) -> String {
    let ns = namespace.trim();
    let seed = format!(
        "{}|{}|{}|{}",
        ns,
        origin_id.trim(),
        operation_kind.trim(),
        logical_sequence
    );
    let fingerprint = fnv1a_64(seed.as_bytes());
    format!("fjs1:{ns}:{fingerprint:016x}")
}
