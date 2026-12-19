// SPDX-License-Identifier: Apache-2.0
// Copyright (c) 2026 ForjaLabs

import {
  type Float32Input,
  type Uint32Input,
  toFloat32Array,
  toUint32Array,
} from "./buffers.ts";
import {
  type CoreError,
  CoreErrorCode,
  type Result,
  errResult,
  okResult,
} from "./errors.ts";

export interface CsrMatrix {
  readonly nRows: number;
  readonly nCols: number;
  readonly rowPtr: Uint32Array;
  readonly colIdx: Uint32Array;
  readonly values: Float32Array | null;
}

export function validateCsrStructure(
  rowPtr: Uint32Array,
  colIdx: Uint32Array,
  nCols?: number,
  fieldPrefix = "",
): CoreError | null {
  const prefix = fieldPrefix ? `${fieldPrefix}.` : "";
  if (rowPtr.length === 0) {
    return {
      code: CoreErrorCode.ERR_INVALID_CSR_SHAPE,
      message: "CSR rowPtr must have length >= 1.",
      field: `${prefix}rowPtr`,
    };
  }
  if (rowPtr[0] !== 0) {
    return {
      code: CoreErrorCode.ERR_INVALID_CSR_SHAPE,
      message: `CSR rowPtr[0] must equal 0, got ${rowPtr[0]}.`,
      field: `${prefix}rowPtr`,
    };
  }
  const nRows = rowPtr.length - 1;
  const effectiveCols = nCols === undefined ? nRows : nCols;
  let prev = 0;
  for (let i = 1; i < rowPtr.length; i += 1) {
    const curr = rowPtr[i]!;
    if (curr < prev) {
      return {
        code: CoreErrorCode.ERR_INVALID_CSR_SHAPE,
        message: `CSR rowPtr not monotonic at index ${i} (${curr} < ${prev}).`,
        field: `${prefix}rowPtr`,
      };
    }
    prev = curr;
  }
  if (prev !== colIdx.length) {
    return {
      code: CoreErrorCode.ERR_INVALID_CSR_SHAPE,
      message: `CSR rowPtr[last] (${prev}) != colIdx.length (${colIdx.length}).`,
      field: `${prefix}colIdx`,
    };
  }
  for (let e = 0; e < colIdx.length; e += 1) {
    const target = colIdx[e]!;
    if (target >= effectiveCols) {
      return {
        code: CoreErrorCode.ERR_NODE_OUT_OF_RANGE,
        message: `CSR column target ${target} >= nCols=${effectiveCols}.`,
        field: `${prefix}colIdx`,
      };
    }
  }
  return null;
}

export function buildCsrGraph(
  nNodes: number,
  sources: Uint32Input,
  targets: Uint32Input,
  edgeValues?: Float32Input,
): Result<CsrMatrix> {
  if (!Number.isInteger(nNodes) || nNodes < 0) {
    return errResult(
      CoreErrorCode.ERR_INVALID_CSR_SHAPE,
      "nNodes must be a non-negative integer.",
      "nNodes",
    );
  }
  const srcConv = toUint32Array(sources, "sources");
  if (srcConv.error || !srcConv.buffer) {
    return errResult(
      srcConv.error?.code ?? CoreErrorCode.ERR_INVALID_METRIC_VALUE,
      srcConv.error?.message ?? "Invalid sources.",
      "sources",
    );
  }
  const dstConv = toUint32Array(targets, "targets");
  if (dstConv.error || !dstConv.buffer) {
    return errResult(
      dstConv.error?.code ?? CoreErrorCode.ERR_INVALID_METRIC_VALUE,
      dstConv.error?.message ?? "Invalid targets.",
      "targets",
    );
  }
  const srcBuf = srcConv.buffer;
  const dstBuf = dstConv.buffer;
  if (srcBuf.length !== dstBuf.length) {
    return errResult(
      CoreErrorCode.ERR_DIMENSION_MISMATCH,
      "sources and targets must have identical length.",
      "targets",
    );
  }

  let valBuf: Float32Array | null = null;
  if (edgeValues !== undefined) {
    const valConv = toFloat32Array(edgeValues, "edgeValues");
    if (valConv.error || !valConv.buffer) {
      return errResult(
        valConv.error?.code ?? CoreErrorCode.ERR_INVALID_METRIC_VALUE,
        valConv.error?.message ?? "Invalid edgeValues.",
        "edgeValues",
      );
    }
    if (valConv.buffer.length !== srcBuf.length) {
      return errResult(
        CoreErrorCode.ERR_DIMENSION_MISMATCH,
        "edgeValues length must match sources length.",
        "edgeValues",
      );
    }
    valBuf = valConv.buffer;
  }

  const nEdges = srcBuf.length;
  const rowPtr = new Uint32Array(nNodes + 1);
  for (let i = 0; i < nEdges; i += 1) {
    const u = srcBuf[i]!;
    const v = dstBuf[i]!;
    if (u >= nNodes || v >= nNodes) {
      return errResult(
        CoreErrorCode.ERR_NODE_OUT_OF_RANGE,
        `Edge (${u} -> ${v}) exceeds nNodes=${nNodes}.`,
        "sources",
      );
    }
    rowPtr[u + 1]! += 1;
  }
  for (let u = 0; u < nNodes; u += 1) {
    rowPtr[u + 1]! += rowPtr[u]!;
  }

  const writeCursor = rowPtr.slice(0, nNodes);
  const colIdx = new Uint32Array(nEdges);
  const sortedVals = valBuf ? new Float32Array(nEdges) : null;

  for (let i = 0; i < nEdges; i += 1) {
    const u = srcBuf[i]!;
    const slot = writeCursor[u]!;
    colIdx[slot] = dstBuf[i]!;
    if (sortedVals && valBuf) {
      sortedVals[slot] = valBuf[i]!;
    }
    writeCursor[u] = slot + 1;
  }

  return okResult({
    nRows: nNodes,
    nCols: nNodes,
    rowPtr,
    colIdx,
    values: sortedVals,
  });
}
