// SPDX-License-Identifier: Apache-2.0
// Copyright (c) 2026 ForjaLabs

import { performance } from "node:perf_hooks";

import {
  BatchWorkspace,
  DEFAULT_ROUTE_POLICY,
  GraphWorkspace,
  RankWorkspace,
  RouteWorkspace,
  batchPack,
  buildCsrGraph,
  cacheRank,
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

  public randF32(): number {
    return Math.fround(Number(this.nextU64() >> 40n) / (1 << 24));
  }
}

interface BenchSummary {
  readonly name: string;
  readonly p50Ms: number;
  readonly p95Ms: number;
  readonly p99Ms: number;
  readonly opsPerSec: number;
}

function percentile(sortedMs: readonly number[], q: number): number {
  const idx = Math.min(
    sortedMs.length - 1,
    Math.max(0, Math.ceil(q * sortedMs.length) - 1),
  );
  return sortedMs[idx]!;
}

function runBench(
  name: string,
  fn: () => void,
  warmup: number,
  iterations: number,
): BenchSummary {
  for (let i = 0; i < warmup; i += 1) {
    fn();
  }
  const samples: number[] = new Array<number>(iterations);
  for (let i = 0; i < iterations; i += 1) {
    const t0 = performance.now();
    fn();
    samples[i] = performance.now() - t0;
  }
  samples.sort((a, b) => a - b);
  const totalSec = samples.reduce((acc, v) => acc + v, 0) / 1000.0;
  return {
    name,
    p50Ms: percentile(samples, 0.5),
    p95Ms: percentile(samples, 0.95),
    p99Ms: percentile(samples, 0.99),
    opsPerSec: totalSec > 0 ? iterations / totalSec : 0,
  };
}

function main(): void {
  const results: BenchSummary[] = [];

  // 1. graphInvalidate (V=10k, E=35k, depth=3)
  const rngG = new SplitMix64(1001n);
  const gSrc = new Uint32Array(35_000);
  const gDst = new Uint32Array(35_000);
  for (let i = 0; i < 35_000; i += 1) {
    const u = rngG.randInt(0, 9_999);
    gSrc[i] = u;
    gDst[i] = (u + rngG.randInt(1, 64)) % 10_000;
  }
  const depCsr = unwrapResult(buildCsrGraph(10_000, gSrc, gDst));
  const roots = new Uint32Array([42, 512, 4096]);
  const graphWs = new GraphWorkspace(10_000);
  results.push(
    runBench(
      "graphInvalidate (V=10k, E=35k, depth=3)",
      () => {
        unwrapResult(
          graphInvalidate(depCsr.rowPtr, depCsr.colIdx, roots, 3, graphWs),
        );
      },
      50,
      500,
    ),
  );

  // 2. routePick (V=64, E=256)
  const rngR = new SplitMix64(2002n);
  const rSrc = Array.from({ length: 256 }, () => rngR.randInt(0, 62));
  const rDst = rSrc.map((u) => Math.min(63, u + rngR.randInt(1, 8)));
  const routeCsr = unwrapResult(buildCsrGraph(64, rSrc, rDst));
  const rtt = new Float32Array(
    Array.from({ length: 256 }, () => 5 + rngR.randF32() * 40),
  );
  const jit = new Float32Array(
    Array.from({ length: 256 }, () => 1 + rngR.randF32() * 5),
  );
  const err = new Float32Array(
    Array.from({ length: 256 }, () => rngR.randF32() * 0.15),
  );
  const alive = new Uint8Array(256).fill(1);
  const routeWs = new RouteWorkspace(64);
  results.push(
    runBench(
      "routePick (V=64, E=256)",
      () => {
        unwrapResult(
          routePick(
            routeCsr.rowPtr,
            routeCsr.colIdx,
            rtt,
            jit,
            err,
            alive,
            0,
            63,
            DEFAULT_ROUTE_POLICY,
            routeWs,
          ),
        );
      },
      100,
      1000,
    ),
  );

  // 3. cacheRank (N=10k, d=8, nnz=100k, K=32)
  const rngC = new SplitMix64(3003n);
  const nItems = 10_000;
  const dim = 8;
  const features = new Float32Array(nItems * dim);
  for (let i = 0; i < features.length; i += 1) {
    features[i] = rngC.randF32();
  }
  const weights = new Float32Array([0.35, 0.25, 0.15, 0.1, 0.05, 0.04, 0.03, 0.03]);
  const cSrc = new Uint32Array(100_000);
  const cDst = new Uint32Array(100_000);
  const cVal = new Float32Array(100_000);
  for (let i = 0; i < 100_000; i += 1) {
    cSrc[i] = Math.floor(i / 10);
    cDst[i] = (i * 7 + 13) % nItems;
    cVal[i] = 0.1 + (i % 9) * 0.05;
  }
  const cooc = unwrapResult(buildCsrGraph(nItems, cSrc, cDst, cVal));
  const active = new Uint32Array([12, 88, 501, 2048]);
  const rankWs = new RankWorkspace(nItems, 32);
  results.push(
    runBench(
      "cacheRank (N=10k, d=8, nnz=100k, K=32)",
      () => {
        unwrapResult(
          cacheRank(
            features,
            nItems,
            dim,
            weights,
            cooc.rowPtr,
            cooc.colIdx,
            cooc.values!,
            active,
            2.5,
            32,
            rankWs,
          ),
        );
      },
      25,
      200,
    ),
  );

  // 4. batchPack (M=1,000 ops, 15% duplicates, 1 cycle)
  const mOps = 1_000;
  const opIds = new Uint32Array(Array.from({ length: mOps }, (_, i) => 10_000 + i));
  const sizes = new Uint32Array(
    Array.from({ length: mOps }, (_, i) => 180 + (i % 7) * 40),
  );
  const prios = new Uint8Array(Array.from({ length: mOps }, (_, i) => i % 6));
  const keys = Array.from(
    { length: mOps },
    (_, i) => `fjs1:bench:op-${String(i % 850).padStart(4, "0")}`,
  );
  const bSrc = new Uint32Array(802);
  const bDst = new Uint32Array(802);
  for (let i = 0; i < 800; i += 1) {
    bSrc[i] = i;
    bDst[i] = i + 1;
  }
  bSrc[800] = 848;
  bDst[800] = 849;
  bSrc[801] = 849;
  bDst[801] = 848;
  const batchWs = new BatchWorkspace(mOps);
  results.push(
    runBench(
      "batchPack (M=1k ops, 15% dedup, 1 cycle)",
      () => {
        unwrapResult(
          batchPack(
            opIds,
            sizes,
            prios,
            keys,
            bSrc,
            bDst,
            16_384,
            32,
            batchWs,
          ),
        );
      },
      25,
      200,
    ),
  );

  process.stdout.write(
    "ForjaSync TypeScript/V8 Micro-Benchmark Suite (Zero-Dep TypedArray Core)\n",
  );
  for (const r of results) {
    process.stdout.write(
      `${r.name.padEnd(44)} | p50=${r.p50Ms.toFixed(4)} ms | p95=${r.p95Ms.toFixed(4)} ms | p99=${r.p99Ms.toFixed(4)} ms | ${r.opsPerSec.toFixed(1).padStart(10)} ops/s\n`,
    );
  }
}

main();
