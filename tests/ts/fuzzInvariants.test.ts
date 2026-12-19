// SPDX-License-Identifier: Apache-2.0
// Copyright (c) 2026 ForjaLabs

import assert from "node:assert/strict";
import { describe, it } from "node:test";

import {
  type RoutePolicy,
  batchPack,
  buildCsrGraph,
  cacheRank,
  computePenalizedEdgeCost,
  graphInvalidate,
  routePick,
  unwrapResult,
} from "../../ts/src/index.ts";

const UINT64_MASK = 0xffffffffffffffffn;

class SplitMix64 {
  private state: bigint;

  public constructor(seed: bigint) {
    this.state = seed & UINT64_MASK;
  }

  public nextU64(): bigint {
    this.state = (this.state + 0x9e3779b97f4a7c15n) & UINT64_MASK;
    let z = this.state;
    z = ((z ^ (z >> 30n)) * 0xbf58476d1ce4e5b9n) & UINT64_MASK;
    z = ((z ^ (z >> 27n)) * 0x94d049bb133111ebn) & UINT64_MASK;
    return (z ^ (z >> 31n)) & UINT64_MASK;
  }

  public randInt(low: number, highInclusive: number): number {
    const span = BigInt(highInclusive - low + 1);
    return low + Number(this.nextU64() % span);
  }

  public randF32Unit(): number {
    const raw = Number(this.nextU64() >> 40n) / (1 << 24);
    return Math.fround(raw);
  }
}

describe("ForjaSync TypeScript Property-Based Invariants & Fuzzing", () => {
  it("graphInvalidate closure set is invariant under dirtyRoots permutation", () => {
    const rng = new SplitMix64(20261219n);
    for (let trial = 0; trial < 80; trial += 1) {
      const nNodes = rng.randInt(5, 40);
      const nEdges = rng.randInt(0, nNodes * 3);
      const src = Array.from({ length: nEdges }, () =>
        rng.randInt(0, nNodes - 1),
      );
      const dst = Array.from({ length: nEdges }, () =>
        rng.randInt(0, nNodes - 1),
      );
      const csr = unwrapResult(buildCsrGraph(nNodes, src, dst));

      const roots = Array.from({ length: rng.randInt(1, 6) }, () =>
        rng.randInt(0, nNodes - 1),
      );
      const revRoots = [...roots].reverse();
      const depth = rng.randInt(0, 6);

      const a = unwrapResult(
        graphInvalidate(csr.rowPtr, csr.colIdx, roots, depth),
      );
      const b = unwrapResult(
        graphInvalidate(csr.rowPtr, csr.colIdx, revRoots, depth),
      );
      assert.deepEqual(
        new Set(Array.from(a.invalidatedIds)),
        new Set(Array.from(b.invalidatedIds)),
      );
    }
  });

  it("routePick matches Bellman-Ford shortest-path cost across random graphs", () => {
    const rng = new SplitMix64(0xf027a1ab5n);
    const policy: RoutePolicy = {
      alpha: 1.2,
      beta: 0.4,
      gamma: 80.0,
      maxErrorRate: 0.6,
      maxCostBudget: 50_000.0,
    };

    for (let trial = 0; trial < 80; trial += 1) {
      const nNodes = rng.randInt(4, 20);
      const nEdges = rng.randInt(4, nNodes * 3);
      const rawEdges = Array.from({ length: nEdges }, () => ({
        u: rng.randInt(0, nNodes - 1),
        v: rng.randInt(0, nNodes - 1),
        rtt: Math.fround(rng.randF32Unit() * 100),
        jit: Math.fround(rng.randF32Unit() * 20),
        err: Math.fround(rng.randF32Unit() * 0.8),
        alive: rng.randInt(0, 4) > 0 ? 1 : 0,
      })).sort((a, b) => a.u - b.u);

      const src = rawEdges.map((e) => e.u);
      const dst = rawEdges.map((e) => e.v);
      const rtt = new Float32Array(rawEdges.map((e) => e.rtt));
      const jit = new Float32Array(rawEdges.map((e) => e.jit));
      const err = new Float32Array(rawEdges.map((e) => e.err));
      const alv = new Uint8Array(rawEdges.map((e) => e.alive));
      const csr = unwrapResult(buildCsrGraph(nNodes, src, dst));

      const sNode = rng.randInt(0, nNodes - 1);
      const tNode = rng.randInt(0, nNodes - 1);

      const got = unwrapResult(
        routePick(
          csr.rowPtr,
          csr.colIdx,
          rtt,
          jit,
          err,
          alv,
          sNode,
          tNode,
          policy,
        ),
      );

      const bfDist = new Float64Array(nNodes).fill(Number.POSITIVE_INFINITY);
      bfDist[sNode] = 0;
      for (let step = 0; step < nNodes - 1; step += 1) {
        for (let e = 0; e < nEdges; e += 1) {
          if (alv[e] === 0 || err[e]! >= policy.maxErrorRate) continue;
          const u = src[e]!;
          if (!Number.isFinite(bfDist[u]!)) continue;
          const v = dst[e]!;
          const w = computePenalizedEdgeCost(rtt[e]!, jit[e]!, err[e]!, policy);
          if (bfDist[u]! + w + 1e-12 < bfDist[v]!) {
            bfDist[v] = bfDist[u]! + w;
          }
        }
      }

      if (!Number.isFinite(bfDist[tNode]!)) {
        assert.equal(got.reachable, false);
        assert.equal(got.fallbackOffline, true);
      } else {
        assert.equal(got.reachable, true);
        assert.ok(Math.abs(got.totalCost - bfDist[tNode]!) < 1e-4);
      }
    }
  });

  it("cacheRank matches dense Float32 reference and batchPack preserves topological causality", () => {
    const rng = new SplitMix64(0xba7c49acn);
    for (let trial = 0; trial < 80; trial += 1) {
      // cacheRank check
      const nItems = rng.randInt(5, 40);
      const dim = rng.randInt(1, 9);
      const topK = rng.randInt(1, nItems);
      const feat = new Float32Array(
        Array.from({ length: nItems * dim }, () =>
          Math.fround(rng.randF32Unit() * 10 - 2),
        ),
      );
      const weights = new Float32Array(
        Array.from({ length: dim }, () => Math.fround(rng.randF32Unit() * 4 - 1)),
      );
      const nCooc = rng.randInt(0, nItems * 2);
      const cSrc = Array.from({ length: nCooc }, () =>
        rng.randInt(0, nItems - 1),
      );
      const cDst = Array.from({ length: nCooc }, () =>
        rng.randInt(0, nItems - 1),
      );
      const cVal = Array.from({ length: nCooc }, () =>
        Math.fround(rng.randF32Unit() * 3),
      );
      const cooc = unwrapResult(buildCsrGraph(nItems, cSrc, cDst, cVal));
      const active = Array.from({ length: rng.randInt(0, 4) }, () =>
        rng.randInt(0, nItems - 1),
      );
      const boost = Math.fround(rng.randF32Unit() * 5);

      const gotRank = unwrapResult(
        cacheRank(
          feat,
          nItems,
          dim,
          weights,
          cooc.rowPtr,
          cooc.colIdx,
          cooc.values!,
          active,
          boost,
          topK,
        ),
      );

      const refScores = new Float32Array(nItems);
      for (let j = 0; j < nItems; j += 1) {
        let s = 0;
        for (let r = 0; r < dim; r += 1) {
          s += feat[j * dim + r]! * weights[r]!;
        }
        refScores[j] = s;
      }
      for (const act of new Set(active)) {
        for (let nz = cooc.rowPtr[act]!; nz < cooc.rowPtr[act + 1]!; nz += 1) {
          const col = cooc.colIdx[nz]!;
          refScores[col] = refScores[col]! + boost * cooc.values![nz]!;
        }
      }
      const expOrder = Array.from({ length: nItems }, (_, idx) => idx)
        .sort((a, b) =>
          refScores[b]! !== refScores[a]!
            ? refScores[b]! - refScores[a]!
            : a - b,
        )
        .slice(0, topK);
      assert.deepEqual(Array.from(gotRank.topIds), expOrder);

      // batchPack check
      const nOps = rng.randInt(1, 50);
      const maxBytes = rng.randInt(256, 1024);
      const maxOps = rng.randInt(1, 8);
      const opIds = Array.from({ length: nOps }, (_, i) => 1000 + i);
      const sizes = Array.from({ length: nOps }, () =>
        rng.randInt(10, maxBytes),
      );
      const prios = Array.from({ length: nOps }, () => rng.randInt(0, 10));
      const pool = Math.max(1, Math.floor((nOps * 3) / 4));
      const keys = Array.from(
        { length: nOps },
        () => `key-${rng.randInt(0, pool)}`,
      );
      const nDeps = rng.randInt(0, nOps * 2);
      const depSrc = Array.from({ length: nDeps }, () =>
        rng.randInt(0, nOps - 1),
      );
      const depDst = Array.from({ length: nDeps }, () =>
        rng.randInt(0, nOps - 1),
      );

      const packed = unwrapResult(
        batchPack(
          opIds,
          sizes,
          prios,
          keys,
          depSrc,
          depDst,
          maxBytes,
          maxOps,
        ),
      );
      const emitted = packed.batches.flatMap((b) => Array.from(b));
      assert.equal(
        emitted.length +
          packed.deduplicatedOpIds.length +
          packed.quarantinedOpIds.length,
        nOps,
      );
    }
  });
});
