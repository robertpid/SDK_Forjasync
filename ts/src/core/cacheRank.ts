// SPDX-License-Identifier: Apache-2.0
// Copyright (c) 2026 ForjaLabs

import {
  type Float32Input,
  RankWorkspace,
  type Uint32Input,
  toFloat32Array,
  toUint32Array,
} from "./buffers.ts";
import { validateCsrStructure } from "./csr.ts";
import {
  CoreErrorCode,
  type Result,
  errResult,
  okResult,
} from "./errors.ts";

export interface CacheRankResult {
  readonly topIds: Uint32Array;
  readonly topScores: Float32Array;
}

function ranksHigher(
  scoreA: number,
  idA: number,
  scoreB: number,
  idB: number,
): boolean {
  if (scoreA > scoreB) {
    return true;
  }
  if (scoreA < scoreB) {
    return false;
  }
  return idA < idB;
}

function topkSiftDown(
  idx: number,
  heapLen: number,
  heapIds: Uint32Array,
  heapScores: Float32Array,
): void {
  const itemId = heapIds[idx]!;
  const itemScore = heapScores[idx]!;
  let cur = idx;
  const half = heapLen >>> 1;
  while (cur < half) {
    const left = (cur << 1) + 1;
    const right = left + 1;
    let weakestIdx = left;
    let weakestId = heapIds[left]!;
    let weakestScore = heapScores[left]!;
    if (right < heapLen) {
      const rightId = heapIds[right]!;
      const rightScore = heapScores[right]!;
      if (ranksHigher(weakestScore, weakestId, rightScore, rightId)) {
        weakestIdx = right;
        weakestId = rightId;
        weakestScore = rightScore;
      }
    }
    if (!ranksHigher(itemScore, itemId, weakestScore, weakestId)) {
      break;
    }
    heapIds[cur] = weakestId;
    heapScores[cur] = weakestScore;
    cur = weakestIdx;
  }
  heapIds[cur] = itemId;
  heapScores[cur] = itemScore;
}

function topkSiftUp(
  idx: number,
  heapIds: Uint32Array,
  heapScores: Float32Array,
): void {
  const itemId = heapIds[idx]!;
  const itemScore = heapScores[idx]!;
  let cur = idx;
  while (cur > 0) {
    const parentIdx = (cur - 1) >>> 1;
    const parentId = heapIds[parentIdx]!;
    const parentScore = heapScores[parentIdx]!;
    if (!ranksHigher(parentScore, parentId, itemScore, itemId)) {
      break;
    }
    heapIds[cur] = parentId;
    heapScores[cur] = parentScore;
    cur = parentIdx;
  }
  heapIds[cur] = itemId;
  heapScores[cur] = itemScore;
}

export function cacheRank(
  featuresFlat: Float32Input,
  nItems: number,
  dim: number,
  weights: Float32Input,
  coocRowPtr: Uint32Input,
  coocColIdx: Uint32Input,
  coocValues: Float32Input,
  activeIds: Uint32Input,
  coocBoost: number,
  topK: number,
  workspace?: RankWorkspace,
): Result<CacheRankResult> {
  if (
    !Number.isInteger(nItems) ||
    !Number.isInteger(dim) ||
    !Number.isInteger(topK) ||
    nItems < 0 ||
    dim < 0 ||
    topK < 0
  ) {
    return errResult(
      CoreErrorCode.ERR_INVALID_POLICY,
      "nItems, dim, and topK must be non-negative integers.",
      "nItems",
    );
  }
  if (nItems > 0 && dim === 0) {
    return errResult(
      CoreErrorCode.ERR_DIMENSION_MISMATCH,
      "dim must be >= 1 when nItems > 0.",
      "dim",
    );
  }
  if (!Number.isFinite(coocBoost) || coocBoost < 0) {
    return errResult(
      CoreErrorCode.ERR_INVALID_POLICY,
      "coocBoost must be finite and >= 0.",
      "coocBoost",
    );
  }

  const featConv = toFloat32Array(featuresFlat, "featuresFlat");
  if (featConv.error || !featConv.buffer) {
    return errResult(
      featConv.error?.code ?? CoreErrorCode.ERR_INVALID_METRIC_VALUE,
      featConv.error?.message ?? "Invalid featuresFlat.",
      "featuresFlat",
    );
  }
  const weightConv = toFloat32Array(weights, "weights");
  if (weightConv.error || !weightConv.buffer) {
    return errResult(
      weightConv.error?.code ?? CoreErrorCode.ERR_INVALID_METRIC_VALUE,
      weightConv.error?.message ?? "Invalid weights.",
      "weights",
    );
  }
  const featBuf = featConv.buffer;
  const weightBuf = weightConv.buffer;

  if (featBuf.length !== nItems * dim) {
    return errResult(
      CoreErrorCode.ERR_DIMENSION_MISMATCH,
      `featuresFlat length (${featBuf.length}) != nItems * dim (${nItems * dim}).`,
      "featuresFlat",
    );
  }
  if (weightBuf.length !== dim) {
    return errResult(
      CoreErrorCode.ERR_DIMENSION_MISMATCH,
      `weights length (${weightBuf.length}) != dim (${dim}).`,
      "weights",
    );
  }

  const ptrConv = toUint32Array(coocRowPtr, "coocRowPtr");
  if (ptrConv.error || !ptrConv.buffer) {
    return errResult(
      ptrConv.error?.code ?? CoreErrorCode.ERR_INVALID_CSR_SHAPE,
      ptrConv.error?.message ?? "Invalid coocRowPtr.",
      "coocRowPtr",
    );
  }
  const ptrBuf = ptrConv.buffer;
  if (ptrBuf.length !== nItems + 1) {
    return errResult(
      CoreErrorCode.ERR_INVALID_CSR_SHAPE,
      `coocRowPtr length (${ptrBuf.length}) != nItems + 1 (${nItems + 1}).`,
      "coocRowPtr",
    );
  }

  const colConv = toUint32Array(coocColIdx, "coocColIdx");
  if (colConv.error || !colConv.buffer) {
    return errResult(
      colConv.error?.code ?? CoreErrorCode.ERR_INVALID_CSR_SHAPE,
      colConv.error?.message ?? "Invalid coocColIdx.",
      "coocColIdx",
    );
  }
  const colBuf = colConv.buffer;
  const csrErr = validateCsrStructure(ptrBuf, colBuf, nItems, "cooc");
  if (csrErr) {
    return errResult(csrErr.code, csrErr.message, csrErr.field);
  }

  const valConv = toFloat32Array(coocValues, "coocValues", true);
  if (valConv.error || !valConv.buffer) {
    return errResult(
      valConv.error?.code ?? CoreErrorCode.ERR_INVALID_METRIC_VALUE,
      valConv.error?.message ?? "Invalid coocValues.",
      "coocValues",
    );
  }
  const valBuf = valConv.buffer;
  if (valBuf.length !== colBuf.length) {
    return errResult(
      CoreErrorCode.ERR_DIMENSION_MISMATCH,
      "coocValues length must match coocColIdx length.",
      "coocValues",
    );
  }

  const actConv = toUint32Array(activeIds, "activeIds");
  if (actConv.error || !actConv.buffer) {
    return errResult(
      actConv.error?.code ?? CoreErrorCode.ERR_NODE_OUT_OF_RANGE,
      actConv.error?.message ?? "Invalid activeIds.",
      "activeIds",
    );
  }
  const actBuf = actConv.buffer;
  for (let i = 0; i < actBuf.length; i += 1) {
    if (actBuf[i]! >= nItems) {
      return errResult(
        CoreErrorCode.ERR_NODE_OUT_OF_RANGE,
        `Active ID ${actBuf[i]} exceeds nItems=${nItems}.`,
        "activeIds",
      );
    }
  }

  if (nItems === 0 || topK === 0) {
    return okResult({
      topIds: new Uint32Array(0),
      topScores: new Float32Array(0),
    });
  }

  const kEff = topK < nItems ? topK : nItems;
  const ws = workspace ?? new RankWorkspace(nItems, kEff);
  ws.prepare(nItems, kEff);
  const { scores, activeBits, heapIds, heapScores } = ws;

  // Phase 1: Unrolled contiguous dot product X * w -> Float32Array scores
  const unrollLimit = dim - (dim & 3);
  for (let itemIdx = 0; itemIdx < nItems; itemIdx += 1) {
    const rowOffset = itemIdx * dim;
    let acc = 0.0;
    let col = 0;
    while (col < unrollLimit) {
      const base = rowOffset + col;
      acc +=
        featBuf[base]! * weightBuf[col]! +
        featBuf[base + 1]! * weightBuf[col + 1]! +
        featBuf[base + 2]! * weightBuf[col + 2]! +
        featBuf[base + 3]! * weightBuf[col + 3]!;
      col += 4;
    }
    while (col < dim) {
      acc += featBuf[rowOffset + col]! * weightBuf[col]!;
      col += 1;
    }
    scores[itemIdx] = acc;
  }

  // Phase 2: Sparse CSR co-occurrence boost over unique active context IDs
  if (coocBoost > 0 && actBuf.length > 0 && colBuf.length > 0) {
    const boostF32 = Math.fround(coocBoost);
    for (let i = 0; i < actBuf.length; i += 1) {
      const actId = actBuf[i]!;
      const word = actId >>> 5;
      const mask = 1 << (actId & 31);
      if ((activeBits[word]! & mask) !== 0) {
        continue;
      }
      activeBits[word]! |= mask;
      const start = ptrBuf[actId]!;
      const end = ptrBuf[actId + 1]!;
      for (let nz = start; nz < end; nz += 1) {
        const targetItem = colBuf[nz]!;
        scores[targetItem] = scores[targetItem]! + boostF32 * valBuf[nz]!;
      }
    }
  }

  // Phase 3: Bounded Min-Heap selection of size kEff
  let heapLen = 0;
  for (let itemIdx = 0; itemIdx < nItems; itemIdx += 1) {
    const sc = scores[itemIdx]!;
    if (heapLen < kEff) {
      heapIds[heapLen] = itemIdx;
      heapScores[heapLen] = sc;
      topkSiftUp(heapLen, heapIds, heapScores);
      heapLen += 1;
    } else if (ranksHigher(sc, itemIdx, heapScores[0]!, heapIds[0]!)) {
      heapIds[0] = itemIdx;
      heapScores[0] = sc;
      topkSiftDown(0, kEff, heapIds, heapScores);
    }
  }

  const outIds = new Uint32Array(kEff);
  const outScores = new Float32Array(kEff);
  let rem = kEff;
  while (rem > 0) {
    rem -= 1;
    outIds[rem] = heapIds[0]!;
    outScores[rem] = heapScores[0]!;
    if (rem > 0) {
      heapIds[0] = heapIds[rem]!;
      heapScores[0] = heapScores[rem]!;
      topkSiftDown(0, rem, heapIds, heapScores);
    }
  }

  return okResult({
    topIds: outIds,
    topScores: outScores,
  });
}
