// SPDX-License-Identifier: Apache-2.0
// Copyright (c) 2026 ForjaLabs

const FNV1A_64_OFFSET_BASIS = 0xcbf29ce484222325n;
const FNV1A_64_PRIME = 0x100000001b3n;
const UINT64_MASK = 0xffffffffffffffffn;
const UTF8_ENCODER = new TextEncoder();

export function toCanonicalKeyBytes(rawKey: string | Uint8Array): Uint8Array {
  if (typeof rawKey === "string") {
    return UTF8_ENCODER.encode(rawKey);
  }
  return rawKey;
}

export function areBytesEqual(a: Uint8Array, b: Uint8Array): boolean {
  if (a.length !== b.length) {
    return false;
  }
  for (let i = 0; i < a.length; i += 1) {
    if (a[i] !== b[i]) {
      return false;
    }
  }
  return true;
}

export function fnv1a64(payload: string | Uint8Array): bigint {
  const raw = toCanonicalKeyBytes(payload);
  let digest = FNV1A_64_OFFSET_BASIS;
  for (let i = 0; i < raw.length; i += 1) {
    digest ^= BigInt(raw[i]!);
    digest = (digest * FNV1A_64_PRIME) & UINT64_MASK;
  }
  return digest;
}

export function formatIdempotencyKey(
  namespace: string,
  originId: string,
  operationKind: string,
  logicalSequence: string | number,
): string {
  const ns = namespace.trim();
  const seed = `${ns}|${originId.trim()}|${operationKind.trim()}|${logicalSequence}`;
  const fingerprint = fnv1a64(seed).toString(16).padStart(16, "0");
  return `fjs1:${ns}:${fingerprint}`;
}
