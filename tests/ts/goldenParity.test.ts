// SPDX-License-Identifier: Apache-2.0
// Copyright (c) 2026 ForjaLabs

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, it } from "node:test";
import { fileURLToPath } from "node:url";

import {
  batchPack,
  cacheRank,
  graphInvalidate,
  routePick,
} from "../../ts/src/index.ts";

const CURRENT_DIR = path.dirname(fileURLToPath(import.meta.url));
const GOLDEN_DIR = path.resolve(CURRENT_DIR, "../../spec/golden_vectors");

function loadCases<T>(filename: string): T[] {
  const raw = readFileSync(path.join(GOLDEN_DIR, filename), "utf-8");
  const parsed = JSON.parse(raw) as { cases: T[] };
  return parsed.cases;
}

describe("ForjaSync TypeScript Golden Vector Parity", () => {
  it("matches graph_invalidate_cases.json exactly", () => {
    interface GraphCase {
      name: string;
      input: {
        row_ptr: number[];
        col_idx: number[];
        dirty_roots: number[];
        max_depth: number;
      };
      expected: {
        ok: boolean;
        invalidated_ids?: number[];
        depth_reached?: number;
        visited_count?: number;
        error_code?: string;
      };
    }

    for (const c of loadCases<GraphCase>("graph_invalidate_cases.json")) {
      const res = graphInvalidate(
        c.input.row_ptr,
        c.input.col_idx,
        c.input.dirty_roots,
        c.input.max_depth,
      );
      assert.equal(res.ok, c.expected.ok, c.name);
      if (res.ok) {
        assert.deepEqual(
          Array.from(res.value.invalidatedIds),
          c.expected.invalidated_ids,
          c.name,
        );
        assert.equal(res.value.depthReached, c.expected.depth_reached, c.name);
        assert.equal(res.value.visitedCount, c.expected.visited_count, c.name);
      } else {
        assert.equal(res.error.code, c.expected.error_code, c.name);
      }
    }
  });

  it("matches route_pick_cases.json exactly", () => {
    interface RouteCase {
      name: string;
      input: {
        row_ptr: number[];
        col_idx: number[];
        edge_rtt_ms: number[];
        edge_jitter_ms: number[];
        edge_error_rate: number[];
        edge_alive_mask: number[];
        source_id: number;
        target_id: number;
        policy: {
          alpha: number;
          beta: number;
          gamma: number;
          max_error_rate: number;
          max_cost_budget: number;
        };
      };
      expected: {
        ok: boolean;
        reachable: boolean;
        fallback_offline: boolean;
        path_nodes: number[];
        total_cost?: number;
        expected_rtt_ms?: number;
        hop_count: number;
      };
    }

    for (const c of loadCases<RouteCase>("route_pick_cases.json")) {
      const p = c.input.policy;
      const res = routePick(
        c.input.row_ptr,
        c.input.col_idx,
        c.input.edge_rtt_ms,
        c.input.edge_jitter_ms,
        c.input.edge_error_rate,
        c.input.edge_alive_mask,
        c.input.source_id,
        c.input.target_id,
        {
          alpha: p.alpha,
          beta: p.beta,
          gamma: p.gamma,
          maxErrorRate: p.max_error_rate,
          maxCostBudget: p.max_cost_budget,
        },
      );
      assert.equal(res.ok, c.expected.ok, c.name);
      if (res.ok) {
        assert.equal(res.value.reachable, c.expected.reachable, c.name);
        assert.equal(
          res.value.fallbackOffline,
          c.expected.fallback_offline,
          c.name,
        );
        assert.deepEqual(
          Array.from(res.value.pathNodes),
          c.expected.path_nodes,
          c.name,
        );
        assert.equal(res.value.hopCount, c.expected.hop_count, c.name);
        if (c.expected.reachable && c.expected.total_cost !== undefined) {
          assert.ok(
            Math.abs(res.value.totalCost - c.expected.total_cost) < 1e-5,
            c.name,
          );
          assert.ok(
            Math.abs(
              res.value.expectedRttMs - (c.expected.expected_rtt_ms ?? 0),
            ) < 1e-5,
            c.name,
          );
        }
      }
    }
  });

  it("matches cache_rank_cases.json exactly", () => {
    interface RankCase {
      name: string;
      input: {
        features_flat: number[];
        n_items: number;
        dim: number;
        weights: number[];
        cooc_row_ptr: number[];
        cooc_col_idx: number[];
        cooc_values: number[];
        active_ids: number[];
        cooc_boost: number;
        top_k: number;
      };
      expected: {
        ok: boolean;
        top_ids: number[];
        top_scores: number[];
      };
    }

    for (const c of loadCases<RankCase>("cache_rank_cases.json")) {
      const res = cacheRank(
        c.input.features_flat,
        c.input.n_items,
        c.input.dim,
        c.input.weights,
        c.input.cooc_row_ptr,
        c.input.cooc_col_idx,
        c.input.cooc_values,
        c.input.active_ids,
        c.input.cooc_boost,
        c.input.top_k,
      );
      assert.equal(res.ok, c.expected.ok, c.name);
      if (res.ok) {
        assert.deepEqual(
          Array.from(res.value.topIds),
          c.expected.top_ids,
          c.name,
        );
        for (let i = 0; i < c.expected.top_scores.length; i += 1) {
          assert.ok(
            Math.abs(res.value.topScores[i]! - c.expected.top_scores[i]!) < 1e-5,
            c.name,
          );
        }
      }
    }
  });

  it("matches batch_pack_cases.json exactly", () => {
    interface BatchCase {
      name: string;
      input: {
        op_ids: number[];
        op_sizes_bytes: number[];
        op_priorities: number[];
        idempotency_keys: string[];
        dep_sources: number[];
        dep_targets: number[];
        max_batch_bytes: number;
        max_batch_ops: number;
      };
      expected: {
        ok: boolean;
        batches?: number[][];
        deduplicated_op_ids?: number[];
        quarantined_op_ids?: number[];
        error_code?: string;
      };
    }

    for (const c of loadCases<BatchCase>("batch_pack_cases.json")) {
      const res = batchPack(
        c.input.op_ids,
        c.input.op_sizes_bytes,
        c.input.op_priorities,
        c.input.idempotency_keys,
        c.input.dep_sources,
        c.input.dep_targets,
        c.input.max_batch_bytes,
        c.input.max_batch_ops,
      );
      assert.equal(res.ok, c.expected.ok, c.name);
      if (res.ok) {
        assert.deepEqual(
          res.value.batches.map((b) => Array.from(b)),
          c.expected.batches,
          c.name,
        );
        assert.deepEqual(
          Array.from(res.value.deduplicatedOpIds),
          c.expected.deduplicated_op_ids,
          c.name,
        );
        assert.deepEqual(
          Array.from(res.value.quarantinedOpIds),
          c.expected.quarantined_op_ids,
          c.name,
        );
      } else {
        assert.equal(res.error.code, c.expected.error_code, c.name);
      }
    }
  });
});
