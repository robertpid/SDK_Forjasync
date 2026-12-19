// SPDX-License-Identifier: Apache-2.0
// Copyright (c) 2026 ForjaLabs

import {
  GraphWorkspace,
  type Uint32Input,
  toUint32Array,
} from "./buffers.ts";
import { validateCsrStructure } from "./csr.ts";
import {
  CoreErrorCode,
  type Result,
  errResult,
  okResult,
} from "./errors.ts";

export interface InvalidationResult {
  readonly invalidatedIds: Uint32Array;
  readonly depthReached: number;
  readonly visitedCount: number;
}

export function graphInvalidate(
  rowPtr: Uint32Input,
  colIdx: Uint32Input,
  dirtyRoots: Uint32Input,
  maxDepth: number,
  workspace?: GraphWorkspace,
): Result<InvalidationResult> {
  if (!Number.isInteger(maxDepth) || maxDepth < 0) {
    return errResult(
      CoreErrorCode.ERR_INVALID_POLICY,
      "maxDepth must be a non-negative integer.",
      "maxDepth",
    );
  }

  const ptrConv = toUint32Array(rowPtr, "rowPtr");
  if (ptrConv.error || !ptrConv.buffer) {
    return errResult(
      ptrConv.error?.code ?? CoreErrorCode.ERR_INVALID_CSR_SHAPE,
      ptrConv.error?.message ?? "Invalid rowPtr.",
      "rowPtr",
    );
  }
  const colConv = toUint32Array(colIdx, "colIdx");
  if (colConv.error || !colConv.buffer) {
    return errResult(
      colConv.error?.code ?? CoreErrorCode.ERR_INVALID_CSR_SHAPE,
      colConv.error?.message ?? "Invalid colIdx.",
      "colIdx",
    );
  }
  const ptrBuf = ptrConv.buffer;
  const colBuf = colConv.buffer;

  const csrErr = validateCsrStructure(ptrBuf, colBuf);
  if (csrErr) {
    return errResult(csrErr.code, csrErr.message, csrErr.field);
  }

  const rootsConv = toUint32Array(dirtyRoots, "dirtyRoots");
  if (rootsConv.error || !rootsConv.buffer) {
    return errResult(
      rootsConv.error?.code ?? CoreErrorCode.ERR_NODE_OUT_OF_RANGE,
      rootsConv.error?.message ?? "Invalid dirtyRoots.",
      "dirtyRoots",
    );
  }
  const rootsBuf = rootsConv.buffer;
  const nNodes = ptrBuf.length - 1;

  for (let i = 0; i < rootsBuf.length; i += 1) {
    const r = rootsBuf[i]!;
    if (r >= nNodes) {
      return errResult(
        CoreErrorCode.ERR_NODE_OUT_OF_RANGE,
        `Root node ${r} exceeds graph node count ${nNodes}.`,
        "dirtyRoots",
      );
    }
  }

  if (rootsBuf.length === 0 || nNodes === 0) {
    return okResult({
      invalidatedIds: new Uint32Array(0),
      depthReached: 0,
      visitedCount: 0,
    });
  }

  const ws = workspace ?? new GraphWorkspace(nNodes);
  ws.prepare(nNodes);
  const qNodes = ws.queueNodes;
  const qDepths = ws.queueDepths;
  const visited = ws.visitedBits;

  let head = 0;
  let tail = 0;
  for (let i = 0; i < rootsBuf.length; i += 1) {
    const rootId = rootsBuf[i]!;
    const word = rootId >>> 5;
    const mask = 1 << (rootId & 31);
    if ((visited[word]! & mask) === 0) {
      visited[word]! |= mask;
      qNodes[tail] = rootId;
      qDepths[tail] = 0;
      tail += 1;
    }
  }

  let depthReached = 0;
  while (head < tail) {
    const currNode = qNodes[head]!;
    const currDepth = qDepths[head]!;
    head += 1;

    if (currDepth >= maxDepth) {
      continue;
    }
    const nextDepth = currDepth + 1;
    const edgeStart = ptrBuf[currNode]!;
    const edgeEnd = ptrBuf[currNode + 1]!;
    for (let e = edgeStart; e < edgeEnd; e += 1) {
      const neighbor = colBuf[e]!;
      const word = neighbor >>> 5;
      const mask = 1 << (neighbor & 31);
      if ((visited[word]! & mask) === 0) {
        visited[word]! |= mask;
        qNodes[tail] = neighbor;
        qDepths[tail] = nextDepth;
        tail += 1;
        if (nextDepth > depthReached) {
          depthReached = nextDepth;
        }
      }
    }
  }

  return okResult({
    invalidatedIds: qNodes.slice(0, tail),
    depthReached,
    visitedCount: tail,
  });
}
