// SPDX-License-Identifier: Apache-2.0
// Copyright (c) 2026 ForjaLabs

import {
  type Float32Input,
  RouteWorkspace,
  type Uint8Input,
  type Uint32Input,
  toFloat32Array,
  toUint8Array,
  toUint32Array,
} from "./buffers.ts";
import { validateCsrStructure } from "./csr.ts";
import {
  type CoreError,
  CoreErrorCode,
  type Result,
  errResult,
  okResult,
} from "./errors.ts";
import {
  COST_TIE_EPSILON,
  heapPopMin,
  heapPushOrDecrease,
} from "./heap.ts";

const BARRIER_MAX_CLAMP = 0.9999;

export interface RoutePolicy {
  readonly alpha: number;
  readonly beta: number;
  readonly gamma: number;
  readonly maxErrorRate: number;
  readonly maxCostBudget: number;
}

export const DEFAULT_ROUTE_POLICY: RoutePolicy = {
  alpha: 1.0,
  beta: 0.5,
  gamma: 100.0,
  maxErrorRate: 0.5,
  maxCostBudget: 10_000.0,
};

export interface RouteDecision {
  readonly reachable: boolean;
  readonly fallbackOffline: boolean;
  readonly pathNodes: Uint32Array;
  readonly totalCost: number;
  readonly expectedRttMs: number;
  readonly hopCount: number;
}

function validatePolicy(policy: RoutePolicy): CoreError | null {
  if (!Number.isFinite(policy.alpha) || policy.alpha < 0) {
    return {
      code: CoreErrorCode.ERR_INVALID_POLICY,
      message: "policy.alpha must be finite and >= 0.",
      field: "policy.alpha",
    };
  }
  if (!Number.isFinite(policy.beta) || policy.beta < 0) {
    return {
      code: CoreErrorCode.ERR_INVALID_POLICY,
      message: "policy.beta must be finite and >= 0.",
      field: "policy.beta",
    };
  }
  if (!Number.isFinite(policy.gamma) || policy.gamma < 0) {
    return {
      code: CoreErrorCode.ERR_INVALID_POLICY,
      message: "policy.gamma must be finite and >= 0.",
      field: "policy.gamma",
    };
  }
  if (
    !Number.isFinite(policy.maxErrorRate) ||
    policy.maxErrorRate <= 0 ||
    policy.maxErrorRate > 1
  ) {
    return {
      code: CoreErrorCode.ERR_INVALID_POLICY,
      message: "policy.maxErrorRate must lie in (0.0, 1.0].",
      field: "policy.maxErrorRate",
    };
  }
  if (!Number.isFinite(policy.maxCostBudget) || policy.maxCostBudget <= 0) {
    return {
      code: CoreErrorCode.ERR_INVALID_POLICY,
      message: "policy.maxCostBudget must be finite and > 0.",
      field: "policy.maxCostBudget",
    };
  }
  return null;
}

export function computePenalizedEdgeCost(
  rttMs: number,
  jitterMs: number,
  errorRate: number,
  policy: RoutePolicy,
): number {
  const clamped = errorRate < BARRIER_MAX_CLAMP ? errorRate : BARRIER_MAX_CLAMP;
  const penalty = errorRate / (1.0 - clamped);
  return policy.alpha * rttMs + policy.beta * jitterMs + policy.gamma * penalty;
}

export function routePick(
  rowPtr: Uint32Input,
  colIdx: Uint32Input,
  edgeRttMs: Float32Input,
  edgeJitterMs: Float32Input,
  edgeErrorRate: Float32Input,
  edgeAliveMask: Uint8Input,
  sourceId: number,
  targetId: number,
  policy: RoutePolicy = DEFAULT_ROUTE_POLICY,
  workspace?: RouteWorkspace,
): Result<RouteDecision> {
  const polErr = validatePolicy(policy);
  if (polErr) {
    return errResult(polErr.code, polErr.message, polErr.field);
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

  const nNodes = ptrBuf.length - 1;
  const nEdges = colBuf.length;
  if (
    !Number.isInteger(sourceId) ||
    !Number.isInteger(targetId) ||
    sourceId < 0 ||
    sourceId >= nNodes ||
    targetId < 0 ||
    targetId >= nNodes
  ) {
    return errResult(
      CoreErrorCode.ERR_NODE_OUT_OF_RANGE,
      `sourceId=${sourceId} or targetId=${targetId} outside [0, ${nNodes}).`,
      "sourceId",
    );
  }

  const rttConv = toFloat32Array(edgeRttMs, "edgeRttMs", true);
  if (rttConv.error || !rttConv.buffer) {
    return errResult(
      rttConv.error?.code ?? CoreErrorCode.ERR_INVALID_METRIC_VALUE,
      rttConv.error?.message ?? "Invalid edgeRttMs.",
      "edgeRttMs",
    );
  }
  const jitConv = toFloat32Array(edgeJitterMs, "edgeJitterMs", true);
  if (jitConv.error || !jitConv.buffer) {
    return errResult(
      jitConv.error?.code ?? CoreErrorCode.ERR_INVALID_METRIC_VALUE,
      jitConv.error?.message ?? "Invalid edgeJitterMs.",
      "edgeJitterMs",
    );
  }
  const errConv = toFloat32Array(edgeErrorRate, "edgeErrorRate", true);
  if (errConv.error || !errConv.buffer) {
    return errResult(
      errConv.error?.code ?? CoreErrorCode.ERR_INVALID_METRIC_VALUE,
      errConv.error?.message ?? "Invalid edgeErrorRate.",
      "edgeErrorRate",
    );
  }
  const aliveConv = toUint8Array(edgeAliveMask, "edgeAliveMask");
  if (aliveConv.error || !aliveConv.buffer) {
    return errResult(
      aliveConv.error?.code ?? CoreErrorCode.ERR_INVALID_METRIC_VALUE,
      aliveConv.error?.message ?? "Invalid edgeAliveMask.",
      "edgeAliveMask",
    );
  }

  const rttBuf = rttConv.buffer;
  const jitBuf = jitConv.buffer;
  const errBuf = errConv.buffer;
  const aliveBuf = aliveConv.buffer;

  if (
    rttBuf.length !== nEdges ||
    jitBuf.length !== nEdges ||
    errBuf.length !== nEdges ||
    aliveBuf.length !== nEdges
  ) {
    return errResult(
      CoreErrorCode.ERR_DIMENSION_MISMATCH,
      `All edge telemetry arrays must match nEdges=${nEdges}.`,
      "edgeMetrics",
    );
  }

  for (let e = 0; e < nEdges; e += 1) {
    if (errBuf[e]! > 1.0) {
      return errResult(
        CoreErrorCode.ERR_INVALID_METRIC_VALUE,
        `edgeErrorRate[${e}] (${errBuf[e]}) exceeds 1.0.`,
        "edgeErrorRate",
      );
    }
  }

  if (sourceId === targetId) {
    return okResult({
      reachable: true,
      fallbackOffline: false,
      pathNodes: new Uint32Array([sourceId]),
      totalCost: 0.0,
      expectedRttMs: 0.0,
      hopCount: 0,
    });
  }

  const ws = workspace ?? new RouteWorkspace(nNodes);
  ws.prepare(nNodes);

  const { dist, rttAcc, hops, parent, settledBits, heapNodes, heapPos } = ws;
  dist[sourceId] = 0.0;
  rttAcc[sourceId] = 0.0;
  hops[sourceId] = 0;
  parent[sourceId] = sourceId;

  let heapSize = heapPushOrDecrease(
    sourceId,
    0,
    heapNodes,
    heapPos,
    dist,
    hops,
    parent,
  );
  const maxErrCutoff = policy.maxErrorRate;

  while (heapSize > 0) {
    const popped = heapPopMin(heapSize, heapNodes, heapPos, dist, hops, parent);
    const u = popped.node;
    heapSize = popped.newSize;

    if (u === targetId) {
      break;
    }

    settledBits[u >>> 5]! |= 1 << (u & 31);
    const uDist = dist[u]!;
    if (uDist > policy.maxCostBudget) {
      break;
    }

    const uRtt = rttAcc[u]!;
    const uHops = hops[u]!;
    const start = ptrBuf[u]!;
    const end = ptrBuf[u + 1]!;

    for (let e = start; e < end; e += 1) {
      if (aliveBuf[e] === 0) {
        continue;
      }
      const errRate = errBuf[e]!;
      if (errRate >= maxErrCutoff) {
        continue;
      }
      const v = colBuf[e]!;
      if ((settledBits[v >>> 5]! & (1 << (v & 31))) !== 0) {
        continue;
      }

      const stepRtt = rttBuf[e]!;
      const stepCost = computePenalizedEdgeCost(
        stepRtt,
        jitBuf[e]!,
        errRate,
        policy,
      );
      const candDist = uDist + stepCost;
      const candHops = uHops + 1;
      const currDist = dist[v]!;

      let improves = false;
      if (candDist + COST_TIE_EPSILON < currDist) {
        improves = true;
      } else if (Math.abs(candDist - currDist) <= COST_TIE_EPSILON) {
        if (candHops < hops[v]! || (candHops === hops[v]! && u < parent[v]!)) {
          improves = true;
        }
      }

      if (improves) {
        dist[v] = candDist;
        rttAcc[v] = uRtt + stepRtt;
        hops[v] = candHops;
        parent[v] = u;
        heapSize = heapPushOrDecrease(
          v,
          heapSize,
          heapNodes,
          heapPos,
          dist,
          hops,
          parent,
        );
      }
    }
  }

  const finalCost = dist[targetId]!;
  if (!Number.isFinite(finalCost) || finalCost > policy.maxCostBudget) {
    return okResult({
      reachable: false,
      fallbackOffline: true,
      pathNodes: new Uint32Array(0),
      totalCost: Number.POSITIVE_INFINITY,
      expectedRttMs: Number.POSITIVE_INFINITY,
      hopCount: 0,
    });
  }

  const totalHops = hops[targetId]!;
  const path = new Uint32Array(totalHops + 1);
  let cursor = targetId;
  for (let writePos = totalHops; writePos >= 0; writePos -= 1) {
    path[writePos] = cursor;
    cursor = parent[cursor]!;
  }

  return okResult({
    reachable: true,
    fallbackOffline: false,
    pathNodes: path,
    totalCost: finalCost,
    expectedRttMs: rttAcc[targetId]!,
    hopCount: totalHops,
  });
}
