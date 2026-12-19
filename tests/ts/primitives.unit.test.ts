// SPDX-License-Identifier: Apache-2.0
// Copyright (c) 2026 ForjaLabs

import assert from "node:assert/strict";
import { describe, it } from "node:test";

import {
  CoreErrorCode,
  ForjaSyncCoreError,
  GraphWorkspace,
  L1CacheController,
  OfflineQueueController,
  batchPack,
  buildCsrGraph,
  cacheRank,
  formatIdempotencyKey,
  graphInvalidate,
  routePick,
  unwrapResult,
} from "../../ts/src/index.ts";

describe("ForjaSync TypeScript Unit Primitives & Adapters", () => {
  it("graphInvalidate handles cycles, depth=0, workspace reuse, and validation", () => {
    const csr = unwrapResult(buildCsrGraph(4, [0, 1, 2, 2], [1, 2, 0, 3]));
    const ws = new GraphWorkspace(2);

    const d0 = unwrapResult(
      graphInvalidate(csr.rowPtr, csr.colIdx, [2, 0, 2], 0, ws),
    );
    assert.deepEqual(Array.from(d0.invalidatedIds), [2, 0]);
    assert.equal(d0.depthReached, 0);

    const full = unwrapResult(
      graphInvalidate(csr.rowPtr, csr.colIdx, [0], 10, ws),
    );
    assert.deepEqual(Array.from(full.invalidatedIds), [0, 1, 2, 3]);
    assert.equal(full.depthReached, 3);

    const bad = graphInvalidate([1, 1], [0], [0], 1);
    assert.equal(bad.ok, false);
    assert.equal(bad.error?.code, CoreErrorCode.ERR_INVALID_CSR_SHAPE);
    assert.throws(() => unwrapResult(bad), ForjaSyncCoreError);
  });

  it("routePick handles tie-breaking, budget offline fallback, and NaN rejection", () => {
    const csr = unwrapResult(buildCsrGraph(4, [0, 0, 1], [3, 1, 3]));
    const res = unwrapResult(
      routePick(
        csr.rowPtr,
        csr.colIdx,
        [20, 10, 10],
        [0, 0, 0],
        [0, 0, 0],
        [1, 1, 1],
        0,
        3,
        {
          alpha: 1,
          beta: 0,
          gamma: 0,
          maxErrorRate: 0.5,
          maxCostBudget: 100,
        },
      ),
    );
    assert.deepEqual(Array.from(res.pathNodes), [0, 3]);
    assert.equal(res.hopCount, 1);

    const overBudget = unwrapResult(
      routePick(
        csr.rowPtr,
        csr.colIdx,
        [20, 10, 10],
        [0, 0, 0],
        [0, 0, 0],
        [1, 1, 1],
        0,
        3,
        {
          alpha: 1,
          beta: 0,
          gamma: 0,
          maxErrorRate: 0.5,
          maxCostBudget: 5,
        },
      ),
    );
    assert.equal(overBudget.reachable, false);
    assert.equal(overBudget.fallbackOffline, true);

    const nanErr = routePick(
      csr.rowPtr,
      csr.colIdx,
      [Number.NaN, 10, 10],
      [0, 0, 0],
      [0, 0, 0],
      [1, 1, 1],
      0,
      3,
    );
    assert.equal(nanErr.ok, false);
    assert.equal(nanErr.error?.code, CoreErrorCode.ERR_INVALID_METRIC_VALUE);
  });

  it("cacheRank & L1CacheController compute dot product + sparse CSR boost", () => {
    const cooc = unwrapResult(buildCsrGraph(3, [0], [1], [0.5]));
    const controller = new L1CacheController(
      3,
      5,
      new Float32Array([1, 1, 1, 1, 1]),
      cooc,
    );
    controller.updateItemFeatures(0, [1, 0, 2, 1, 0.5]); // 4.5
    controller.updateItemFeatures(1, [0, 1, 0, 1, 1.0]); // 3.0 + 4.0*0.5 = 5.0
    controller.updateItemFeatures(2, [2, 2, 0, 0, 0.0]); // 4.0

    const ranked = unwrapResult(controller.recommendTopK([0, 0], 4.0, 3));
    assert.deepEqual(Array.from(ranked.topIds), [1, 0, 2]);
    assert.equal(ranked.topScores[0], 5.0);

    const empty = unwrapResult(
      cacheRank([1, 2], 1, 2, [1, 1], [0, 0], [], [], [], 1.0, 0),
    );
    assert.equal(empty.topIds.length, 0);
  });

  it("batchPack & OfflineQueueController deduplicate, sort priorities, and isolate cycles", () => {
    const key = formatIdempotencyKey("forjalabs", "node-a", "sync_tx", 99);
    const deduped = unwrapResult(
      batchPack(
        [10, 11, 12],
        [100, 100, 100],
        [1, 0, 2],
        [key, key, key],
        [0, 1],
        [1, 2],
        512,
        8,
      ),
    );
    assert.deepEqual(
      deduped.batches.map((b) => Array.from(b)),
      [[10]],
    );
    assert.deepEqual(Array.from(deduped.deduplicatedOpIds), [11, 12]);

    const queueCtrl = new OfflineQueueController(400, 2);
    const packed = unwrapResult(
      queueCtrl.packQueue([
        {
          opId: 1,
          sizeBytes: 200,
          priority: 3,
          idempotencyKey: "wa-notify",
          dependsOnPositions: [1],
        },
        {
          opId: 2,
          sizeBytes: 250,
          priority: 0,
          idempotencyKey: "sunat-invoice",
        },
        {
          opId: 3,
          sizeBytes: 180,
          priority: 1,
          idempotencyKey: "kardex-deduct",
          dependsOnPositions: [1],
        },
      ]),
    );
    assert.deepEqual(
      packed.batches.map((b) => Array.from(b)),
      [[2], [3, 1]],
    );
  });
});
