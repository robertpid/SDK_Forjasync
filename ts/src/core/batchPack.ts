// SPDX-License-Identifier: Apache-2.0
// Copyright (c) 2026 ForjaLabs

import {
  BatchWorkspace,
  type Uint8Input,
  type Uint32Input,
  toUint8Array,
  toUint32Array,
} from "./buffers.ts";
import {
  CoreErrorCode,
  type Result,
  errResult,
  okResult,
} from "./errors.ts";
import {
  areBytesEqual,
  fnv1a64,
  toCanonicalKeyBytes,
} from "./hashing.ts";

const MAX_PRIORITY_BUCKET = 7;

export interface BatchPackResult {
  readonly batches: readonly Uint32Array[];
  readonly deduplicatedOpIds: Uint32Array;
  readonly quarantinedOpIds: Uint32Array;
}

export function batchPack(
  opIds: Uint32Input,
  opSizesBytes: Uint32Input,
  opPriorities: Uint8Input,
  idempotencyKeys: readonly (string | Uint8Array)[],
  depSources: Uint32Input,
  depTargets: Uint32Input,
  maxBatchBytes: number,
  maxBatchOps: number,
  workspace?: BatchWorkspace,
): Result<BatchPackResult> {
  if (
    !Number.isInteger(maxBatchBytes) ||
    !Number.isInteger(maxBatchOps) ||
    maxBatchBytes <= 0 ||
    maxBatchOps <= 0
  ) {
    return errResult(
      CoreErrorCode.ERR_INVALID_POLICY,
      "maxBatchBytes and maxBatchOps must be positive integers.",
      "maxBatchBytes",
    );
  }

  const idsConv = toUint32Array(opIds, "opIds");
  if (idsConv.error || !idsConv.buffer) {
    return errResult(
      idsConv.error?.code ?? CoreErrorCode.ERR_INVALID_METRIC_VALUE,
      idsConv.error?.message ?? "Invalid opIds.",
      "opIds",
    );
  }
  const sizesConv = toUint32Array(opSizesBytes, "opSizesBytes");
  if (sizesConv.error || !sizesConv.buffer) {
    return errResult(
      sizesConv.error?.code ?? CoreErrorCode.ERR_INVALID_METRIC_VALUE,
      sizesConv.error?.message ?? "Invalid opSizesBytes.",
      "opSizesBytes",
    );
  }
  const prioConv = toUint8Array(opPriorities, "opPriorities");
  if (prioConv.error || !prioConv.buffer) {
    return errResult(
      prioConv.error?.code ?? CoreErrorCode.ERR_INVALID_METRIC_VALUE,
      prioConv.error?.message ?? "Invalid opPriorities.",
      "opPriorities",
    );
  }

  const idsBuf = idsConv.buffer;
  const sizesBuf = sizesConv.buffer;
  const prioBuf = prioConv.buffer;
  const nOps = idsBuf.length;

  if (
    sizesBuf.length !== nOps ||
    prioBuf.length !== nOps ||
    idempotencyKeys.length !== nOps
  ) {
    return errResult(
      CoreErrorCode.ERR_DIMENSION_MISMATCH,
      "opIds, opSizesBytes, opPriorities, and idempotencyKeys must share length.",
      "idempotencyKeys",
    );
  }

  const srcConv = toUint32Array(depSources, "depSources");
  if (srcConv.error || !srcConv.buffer) {
    return errResult(
      srcConv.error?.code ?? CoreErrorCode.ERR_INVALID_METRIC_VALUE,
      srcConv.error?.message ?? "Invalid depSources.",
      "depSources",
    );
  }
  const dstConv = toUint32Array(depTargets, "depTargets");
  if (dstConv.error || !dstConv.buffer) {
    return errResult(
      dstConv.error?.code ?? CoreErrorCode.ERR_INVALID_METRIC_VALUE,
      dstConv.error?.message ?? "Invalid depTargets.",
      "depTargets",
    );
  }
  const srcBuf = srcConv.buffer;
  const dstBuf = dstConv.buffer;
  if (srcBuf.length !== dstBuf.length) {
    return errResult(
      CoreErrorCode.ERR_DIMENSION_MISMATCH,
      "depSources and depTargets must share length.",
      "depTargets",
    );
  }

  for (let i = 0; i < nOps; i += 1) {
    if (sizesBuf[i]! > maxBatchBytes) {
      return errResult(
        CoreErrorCode.ERR_OVERSIZED_OPERATION,
        `Operation at index ${i} (${sizesBuf[i]} bytes) exceeds maxBatchBytes=${maxBatchBytes}.`,
        "opSizesBytes",
      );
    }
  }

  const nDeps = srcBuf.length;
  for (let e = 0; e < nDeps; e += 1) {
    if (srcBuf[e]! >= nOps || dstBuf[e]! >= nOps) {
      return errResult(
        CoreErrorCode.ERR_NODE_OUT_OF_RANGE,
        `Dependency index (${srcBuf[e]} -> ${dstBuf[e]}) outside [0, ${nOps}).`,
        "depSources",
      );
    }
  }

  if (nOps === 0) {
    return okResult({
      batches: [],
      deduplicatedOpIds: new Uint32Array(0),
      quarantinedOpIds: new Uint32Array(0),
    });
  }

  const ws = workspace ?? new BatchWorkspace(nOps);
  ws.prepare(nOps);
  const { remap, inDegree, topoOrder, bucketQueues, bucketTails } = ws;

  // Phase 1: Canonical deduplication (fast UTF-8 string path + 64-bit FNV-1a binary path)
  const stringCanonMap = new Map<string, number>();
  const hashBuckets = new Map<
    bigint,
    Array<{ bytes: Uint8Array; canon: number }>
  >();
  let hasBinaryKeys = false;
  for (let i = 0; i < nOps; i += 1) {
    if (idempotencyKeys[i] instanceof Uint8Array) {
      hasBinaryKeys = true;
      break;
    }
  }

  const canonOrigIdx: number[] = [];
  const dedupList: number[] = [];

  if (!hasBinaryKeys) {
    for (let i = 0; i < nOps; i += 1) {
      const rawKey = idempotencyKeys[i];
      if (typeof rawKey !== "string" || rawKey.length === 0) {
        return errResult(
          CoreErrorCode.ERR_EMPTY_IDEMPOTENCY_KEY,
          `Empty or invalid Idempotency-Key at index ${i}.`,
          "idempotencyKeys",
        );
      }
      const existing = stringCanonMap.get(rawKey);
      if (existing !== undefined) {
        remap[i] = existing;
        dedupList.push(idsBuf[i]!);
      } else {
        const newCanon = canonOrigIdx.length;
        canonOrigIdx.push(i);
        stringCanonMap.set(rawKey, newCanon);
        remap[i] = newCanon;
      }
    }
  } else {
    for (let i = 0; i < nOps; i += 1) {
      const rawKey = idempotencyKeys[i];
      if (typeof rawKey !== "string" && !(rawKey instanceof Uint8Array)) {
        return errResult(
          CoreErrorCode.ERR_EMPTY_IDEMPOTENCY_KEY,
          "Idempotency key must be string or Uint8Array.",
          "idempotencyKeys",
        );
      }
      const keyBytes = toCanonicalKeyBytes(rawKey);
      if (keyBytes.length === 0) {
        return errResult(
          CoreErrorCode.ERR_EMPTY_IDEMPOTENCY_KEY,
          `Empty Idempotency-Key at index ${i}.`,
          "idempotencyKeys",
        );
      }
      const digest = fnv1a64(keyBytes);
      let chain = hashBuckets.get(digest);
      let matchedCanon = -1;
      if (chain) {
        for (let c = 0; c < chain.length; c += 1) {
          const entry = chain[c]!;
          if (areBytesEqual(entry.bytes, keyBytes)) {
            matchedCanon = entry.canon;
            break;
          }
        }
      } else {
        chain = [];
        hashBuckets.set(digest, chain);
      }

      if (matchedCanon >= 0) {
        remap[i] = matchedCanon;
        dedupList.push(idsBuf[i]!);
      } else {
        const newCanon = canonOrigIdx.length;
        canonOrigIdx.push(i);
        chain.push({ bytes: keyBytes, canon: newCanon });
        remap[i] = newCanon;
      }
    }
  }

  const nCanon = canonOrigIdx.length;
  const seenEdges = new Set<number>();
  const canonSrc: number[] = [];
  const canonDst: number[] = [];

  for (let e = 0; e < nDeps; e += 1) {
    const rawU = srcBuf[e]!;
    const rawV = dstBuf[e]!;
    const uC = remap[rawU]!;
    const vC = remap[rawV]!;
    if (uC === vC && rawU !== rawV) {
      continue;
    }
    const packedPair = uC * nCanon + vC;
    if (seenEdges.has(packedPair)) {
      continue;
    }
    seenEdges.add(packedPair);
    canonSrc.push(uC);
    canonDst.push(vC);
    inDegree[vC]! += 1;
  }

  const nCanonEdges = canonSrc.length;
  const adjPtr = new Uint32Array(nCanon + 1);
  for (let e = 0; e < nCanonEdges; e += 1) {
    adjPtr[canonSrc[e]! + 1]! += 1;
  }
  for (let c = 0; c < nCanon; c += 1) {
    adjPtr[c + 1]! += adjPtr[c]!;
  }
  const writePos = adjPtr.slice(0, nCanon);
  const adjCol = new Uint32Array(nCanonEdges);
  for (let e = 0; e < nCanonEdges; e += 1) {
    const uC = canonSrc[e]!;
    const slot = writePos[uC]!;
    adjCol[slot] = canonDst[e]!;
    writePos[uC] = slot + 1;
  }

  // Phase 2: 8-Bucket Priority Kahn Topological Sort O(U + E_c)
  const bucketHeads = new Uint32Array(8);
  let queuedTotal = 0;

  for (let c = 0; c < nCanon; c += 1) {
    if (inDegree[c] === 0) {
      const origI = canonOrigIdx[c]!;
      let prio = prioBuf[origI]!;
      if (prio > MAX_PRIORITY_BUCKET) {
        prio = MAX_PRIORITY_BUCKET;
      }
      const tail = bucketTails[prio]!;
      bucketQueues[prio]![tail] = c;
      bucketTails[prio] = tail + 1;
      queuedTotal += 1;
    }
  }

  let topoLen = 0;
  while (queuedTotal > 0) {
    let chosenBucket = 0;
    while (chosenBucket <= MAX_PRIORITY_BUCKET) {
      if (bucketHeads[chosenBucket]! < bucketTails[chosenBucket]!) {
        break;
      }
      chosenBucket += 1;
    }
    const headIdx = bucketHeads[chosenBucket]!;
    const uC = bucketQueues[chosenBucket]![headIdx]!;
    bucketHeads[chosenBucket] = headIdx + 1;
    queuedTotal -= 1;

    topoOrder[topoLen] = uC;
    topoLen += 1;

    const start = adjPtr[uC]!;
    const end = adjPtr[uC + 1]!;
    for (let nz = start; nz < end; nz += 1) {
      const vC = adjCol[nz]!;
      const remDeg = inDegree[vC]! - 1;
      inDegree[vC] = remDeg;
      if (remDeg === 0) {
        const origV = canonOrigIdx[vC]!;
        let vPrio = prioBuf[origV]!;
        if (vPrio > MAX_PRIORITY_BUCKET) {
          vPrio = MAX_PRIORITY_BUCKET;
        }
        const vTail = bucketTails[vPrio]!;
        bucketQueues[vPrio]![vTail] = vC;
        bucketTails[vPrio] = vTail + 1;
        queuedTotal += 1;
      }
    }
  }

  const quarantinedList: number[] = [];
  if (topoLen < nCanon) {
    for (let c = 0; c < nCanon; c += 1) {
      if (inDegree[c]! > 0) {
        quarantinedList.push(idsBuf[canonOrigIdx[c]!]!);
      }
    }
  }

  // Phase 3: Causal sequential batch slicing
  const batches: Uint32Array[] = [];
  let currentIds: number[] = [];
  let currentBytes = 0;

  for (let pos = 0; pos < topoLen; pos += 1) {
    const c = topoOrder[pos]!;
    const origI = canonOrigIdx[c]!;
    const opSize = sizesBuf[origI]!;
    const opId = idsBuf[origI]!;

    if (
      currentIds.length > 0 &&
      (currentIds.length + 1 > maxBatchOps ||
        currentBytes + opSize > maxBatchBytes)
    ) {
      batches.push(new Uint32Array(currentIds));
      currentIds = [];
      currentBytes = 0;
    }
    currentIds.push(opId);
    currentBytes += opSize;
  }

  if (currentIds.length > 0) {
    batches.push(new Uint32Array(currentIds));
  }

  return okResult({
    batches,
    deduplicatedOpIds: new Uint32Array(dedupList),
    quarantinedOpIds: new Uint32Array(quarantinedList),
  });
}
