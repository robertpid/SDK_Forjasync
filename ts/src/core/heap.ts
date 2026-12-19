// SPDX-License-Identifier: Apache-2.0
// Copyright (c) 2026 ForjaLabs

export const COST_TIE_EPSILON = 1e-12;

export function isNodeHigherPriority(
  nodeA: number,
  nodeB: number,
  dist: Float64Array,
  hops: Uint32Array,
  parent: Int32Array,
): boolean {
  const costA = dist[nodeA]!;
  const costB = dist[nodeB]!;
  if (costA + COST_TIE_EPSILON < costB) {
    return true;
  }
  if (costB + COST_TIE_EPSILON < costA) {
    return false;
  }
  const hopsA = hops[nodeA]!;
  const hopsB = hops[nodeB]!;
  if (hopsA !== hopsB) {
    return hopsA < hopsB;
  }
  const parA = parent[nodeA]!;
  const parB = parent[nodeB]!;
  if (parA !== parB) {
    return parA < parB;
  }
  return nodeA < nodeB;
}

export function heapSiftUp(
  idx: number,
  heapNodes: Uint32Array,
  heapPos: Int32Array,
  dist: Float64Array,
  hops: Uint32Array,
  parent: Int32Array,
): void {
  const node = heapNodes[idx]!;
  let cur = idx;
  while (cur > 0) {
    const parentIdx = (cur - 1) >>> 1;
    const parentNode = heapNodes[parentIdx]!;
    if (!isNodeHigherPriority(node, parentNode, dist, hops, parent)) {
      break;
    }
    heapNodes[cur] = parentNode;
    heapPos[parentNode] = cur;
    cur = parentIdx;
  }
  heapNodes[cur] = node;
  heapPos[node] = cur;
}

export function heapSiftDown(
  idx: number,
  heapSize: number,
  heapNodes: Uint32Array,
  heapPos: Int32Array,
  dist: Float64Array,
  hops: Uint32Array,
  parent: Int32Array,
): void {
  const node = heapNodes[idx]!;
  let cur = idx;
  const half = heapSize >>> 1;
  while (cur < half) {
    const left = (cur << 1) + 1;
    const right = left + 1;
    let bestChild = left;
    let bestNode = heapNodes[left]!;
    if (right < heapSize) {
      const rightNode = heapNodes[right]!;
      if (isNodeHigherPriority(rightNode, bestNode, dist, hops, parent)) {
        bestChild = right;
        bestNode = rightNode;
      }
    }
    if (!isNodeHigherPriority(bestNode, node, dist, hops, parent)) {
      break;
    }
    heapNodes[cur] = bestNode;
    heapPos[bestNode] = cur;
    cur = bestChild;
  }
  heapNodes[cur] = node;
  heapPos[node] = cur;
}

export function heapPushOrDecrease(
  node: number,
  heapSize: number,
  heapNodes: Uint32Array,
  heapPos: Int32Array,
  dist: Float64Array,
  hops: Uint32Array,
  parent: Int32Array,
): number {
  const existingIdx = heapPos[node]!;
  if (existingIdx >= 0) {
    heapSiftUp(existingIdx, heapNodes, heapPos, dist, hops, parent);
    return heapSize;
  }
  heapNodes[heapSize] = node;
  heapPos[node] = heapSize;
  heapSiftUp(heapSize, heapNodes, heapPos, dist, hops, parent);
  return heapSize + 1;
}

export function heapPopMin(
  heapSize: number,
  heapNodes: Uint32Array,
  heapPos: Int32Array,
  dist: Float64Array,
  hops: Uint32Array,
  parent: Int32Array,
): { node: number; newSize: number } {
  const topNode = heapNodes[0]!;
  heapPos[topNode] = -1;
  const newSize = heapSize - 1;
  if (newSize > 0) {
    const lastNode = heapNodes[newSize]!;
    heapNodes[0] = lastNode;
    heapPos[lastNode] = 0;
    heapSiftDown(0, newSize, heapNodes, heapPos, dist, hops, parent);
  }
  return { node: topNode, newSize };
}
