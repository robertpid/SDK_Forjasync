// SPDX-License-Identifier: Apache-2.0
// Copyright (c) 2026 ForjaLabs

import { type CoreError, CoreErrorCode } from "./errors.ts";

export const UINT32_MAX = 0xffffffff;
export const UINT8_MAX = 0xff;

export type Uint32Input = Uint32Array | readonly number[];
export type Uint8Input = Uint8Array | readonly number[];
export type Float32Input = Float32Array | readonly number[];

export function toUint32Array(
  input: Uint32Input,
  field: string,
): { buffer: Uint32Array | null; error: CoreError | null } {
  if (input instanceof Uint32Array) {
    return { buffer: input, error: null };
  }
  const out = new Uint32Array(input.length);
  for (let i = 0; i < input.length; i += 1) {
    const v = input[i];
    if (typeof v !== "number" || !Number.isInteger(v)) {
      return {
        buffer: null,
        error: {
          code: CoreErrorCode.ERR_INVALID_METRIC_VALUE,
          message: "Expected integer elements for Uint32Array.",
          field,
        },
      };
    }
    if (v < 0 || v > UINT32_MAX) {
      return {
        buffer: null,
        error: {
          code: CoreErrorCode.ERR_NODE_OUT_OF_RANGE,
          message: `Integer ${v} out of uint32 bounds.`,
          field,
        },
      };
    }
    out[i] = v;
  }
  return { buffer: out, error: null };
}

export function toUint8Array(
  input: Uint8Input,
  field: string,
): { buffer: Uint8Array | null; error: CoreError | null } {
  if (input instanceof Uint8Array) {
    return { buffer: input, error: null };
  }
  const out = new Uint8Array(input.length);
  for (let i = 0; i < input.length; i += 1) {
    const v = input[i];
    if (typeof v !== "number" || !Number.isInteger(v) || v < 0 || v > UINT8_MAX) {
      return {
        buffer: null,
        error: {
          code: CoreErrorCode.ERR_INVALID_METRIC_VALUE,
          message: "Expected integer elements in [0, 255] for Uint8Array.",
          field,
        },
      };
    }
    out[i] = v;
  }
  return { buffer: out, error: null };
}

export function toFloat32Array(
  input: Float32Input,
  field: string,
  requireNonNegative = false,
): { buffer: Float32Array | null; error: CoreError | null } {
  if (input instanceof Float32Array) {
    for (let i = 0; i < input.length; i += 1) {
      const val = input[i]!;
      if (!Number.isFinite(val)) {
        return {
          buffer: null,
          error: {
            code: CoreErrorCode.ERR_INVALID_METRIC_VALUE,
            message: "Non-finite Float32 value (NaN or Infinity) rejected.",
            field,
          },
        };
      }
      if (requireNonNegative && val < 0) {
        return {
          buffer: null,
          error: {
            code: CoreErrorCode.ERR_INVALID_METRIC_VALUE,
            message: "Negative Float32 metric value rejected.",
            field,
          },
        };
      }
    }
    return { buffer: input, error: null };
  }

  const out = new Float32Array(input.length);
  for (let i = 0; i < input.length; i += 1) {
    const v = input[i];
    if (typeof v !== "number" || !Number.isFinite(v)) {
      return {
        buffer: null,
        error: {
          code: CoreErrorCode.ERR_INVALID_METRIC_VALUE,
          message: "Non-finite numeric value rejected.",
          field,
        },
      };
    }
    if (requireNonNegative && v < 0) {
      return {
        buffer: null,
        error: {
          code: CoreErrorCode.ERR_INVALID_METRIC_VALUE,
          message: "Negative metric value rejected.",
          field,
        },
      };
    }
    out[i] = v;
    if (!Number.isFinite(out[i]!)) {
      return {
        buffer: null,
        error: {
          code: CoreErrorCode.ERR_INVALID_METRIC_VALUE,
          message: "Value overflowed Float32 range.",
          field,
        },
      };
    }
  }
  return { buffer: out, error: null };
}

export class GraphWorkspace {
  public queueNodes: Uint32Array;
  public queueDepths: Uint32Array;
  public visitedBits: Uint32Array;

  public constructor(initialCapacity = 256) {
    const cap = Math.max(1, initialCapacity);
    const words = (cap + 31) >>> 5;
    this.queueNodes = new Uint32Array(cap);
    this.queueDepths = new Uint32Array(cap);
    this.visitedBits = new Uint32Array(words);
  }

  public prepare(nNodes: number): void {
    if (this.queueNodes.length < nNodes) {
      this.queueNodes = new Uint32Array(nNodes);
      this.queueDepths = new Uint32Array(nNodes);
    }
    const words = (Math.max(1, nNodes) + 31) >>> 5;
    if (this.visitedBits.length < words) {
      this.visitedBits = new Uint32Array(words);
    } else {
      this.visitedBits.fill(0, 0, words);
    }
  }
}

export class RouteWorkspace {
  public dist: Float64Array;
  public rttAcc: Float64Array;
  public hops: Uint32Array;
  public parent: Int32Array;
  public settledBits: Uint32Array;
  public heapNodes: Uint32Array;
  public heapPos: Int32Array;

  public constructor(initialCapacity = 64) {
    const cap = Math.max(1, initialCapacity);
    const words = (cap + 31) >>> 5;
    this.dist = new Float64Array(cap);
    this.rttAcc = new Float64Array(cap);
    this.hops = new Uint32Array(cap);
    this.parent = new Int32Array(cap);
    this.settledBits = new Uint32Array(words);
    this.heapNodes = new Uint32Array(cap);
    this.heapPos = new Int32Array(cap);
  }

  public prepare(nNodes: number): void {
    if (this.dist.length < nNodes) {
      this.dist = new Float64Array(nNodes);
      this.rttAcc = new Float64Array(nNodes);
      this.hops = new Uint32Array(nNodes);
      this.parent = new Int32Array(nNodes);
      this.heapNodes = new Uint32Array(nNodes);
      this.heapPos = new Int32Array(nNodes);
    }
    const words = (Math.max(1, nNodes) + 31) >>> 5;
    if (this.settledBits.length < words) {
      this.settledBits = new Uint32Array(words);
    } else {
      this.settledBits.fill(0, 0, words);
    }
    this.dist.fill(Number.POSITIVE_INFINITY, 0, nNodes);
    this.rttAcc.fill(Number.POSITIVE_INFINITY, 0, nNodes);
    this.hops.fill(UINT32_MAX, 0, nNodes);
    this.parent.fill(-1, 0, nNodes);
    this.heapPos.fill(-1, 0, nNodes);
  }
}

export class RankWorkspace {
  public scores: Float32Array;
  public activeBits: Uint32Array;
  public heapIds: Uint32Array;
  public heapScores: Float32Array;

  public constructor(initialItems = 256, initialK = 32) {
    const cap = Math.max(1, initialItems);
    const kCap = Math.max(1, initialK);
    const words = (cap + 31) >>> 5;
    this.scores = new Float32Array(cap);
    this.activeBits = new Uint32Array(words);
    this.heapIds = new Uint32Array(kCap);
    this.heapScores = new Float32Array(kCap);
  }

  public prepare(nItems: number, topK: number): void {
    if (this.scores.length < nItems) {
      this.scores = new Float32Array(nItems);
    }
    const words = (Math.max(1, nItems) + 31) >>> 5;
    if (this.activeBits.length < words) {
      this.activeBits = new Uint32Array(words);
    } else {
      this.activeBits.fill(0, 0, words);
    }
    const kCap = Math.max(1, topK);
    if (this.heapIds.length < kCap) {
      this.heapIds = new Uint32Array(kCap);
      this.heapScores = new Float32Array(kCap);
    }
  }
}

export class BatchWorkspace {
  public remap: Uint32Array;
  public inDegree: Uint32Array;
  public topoOrder: Uint32Array;
  public bucketQueues: Uint32Array[];
  public bucketTails: Uint32Array;

  public constructor(initialOps = 256) {
    const cap = Math.max(1, initialOps);
    this.remap = new Uint32Array(cap);
    this.inDegree = new Uint32Array(cap);
    this.topoOrder = new Uint32Array(cap);
    this.bucketQueues = Array.from({ length: 8 }, () => new Uint32Array(cap));
    this.bucketTails = new Uint32Array(8);
  }

  public prepare(nOps: number): void {
    const cap = Math.max(1, nOps);
    if (this.remap.length < cap) {
      this.remap = new Uint32Array(cap);
      this.inDegree = new Uint32Array(cap);
      this.topoOrder = new Uint32Array(cap);
      this.bucketQueues = Array.from({ length: 8 }, () => new Uint32Array(cap));
    } else {
      this.inDegree.fill(0, 0, nOps);
    }
    this.bucketTails.fill(0);
  }
}
