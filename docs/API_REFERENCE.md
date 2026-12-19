<!--
SPDX-License-Identifier: Apache-2.0
Copyright (c) 2026 ForjaLabs
-->

# API Reference — ForjaSync SDK (`v0.1.0`)

All four core primitives are pure, deterministic, free of global mutable state, and return an explicit `Result<T>` (`ok: bool`, `value`, `error`) in both Python (`forjasync`) and TypeScript (`@forjalabs/forjasync`).

---

## 1. `graph_invalidate` / `graphInvalidate`

### Signatures
- **Python:**
  ```python
  def graph_invalidate(
      row_ptr: Sequence[int] | array[int],
      col_idx: Sequence[int] | array[int],
      dirty_roots: Sequence[int] | array[int],
      max_depth: int,
      workspace: GraphWorkspace | None = None,
  ) -> Result[InvalidationResult]
  ```
- **TypeScript:**
  ```ts
  function graphInvalidate(
    rowPtr: Uint32Input,
    colIdx: Uint32Input,
    dirtyRoots: Uint32Input,
    maxDepth: number,
    workspace?: GraphWorkspace,
  ): Result<InvalidationResult>
  ```

### Preconditions & Postconditions
- **Preconditions:** `row_ptr` is monotonic with `row_ptr[0] == 0` and `row_ptr[V] == len(col_idx)`; every index in `col_idx` and `dirty_roots` lies in `[0, V)`; `max_depth >= 0`.
- **Postconditions:** `invalidated_ids` contains each reachable node within `<= max_depth` hops **at most once**, ordered by BFS level and first-seen root order. Safe on cyclic graphs.
- **Complexity:** Time $O(V_{\text{visited}} + E_{\text{visited}}) \subseteq O(V + E)$ · Auxiliary Space $O(V)$ ($O(1)$ new allocations when reusing `GraphWorkspace`).

---

## 2. `route_pick` / `routePick`

### Signatures
- **Python:**
  ```python
  def route_pick(
      row_ptr: Sequence[int] | array[int],
      col_idx: Sequence[int] | array[int],
      edge_rtt_ms: Sequence[float] | array[float],
      edge_jitter_ms: Sequence[float] | array[float],
      edge_error_rate: Sequence[float] | array[float],
      edge_alive_mask: Sequence[int] | bytes | bytearray | array[int],
      source_id: int,
      target_id: int,
      policy: RoutePolicy | None = None,
      workspace: RouteWorkspace | None = None,
  ) -> Result[RouteDecision]
  ```
- **TypeScript:**
  ```ts
  function routePick(
    rowPtr: Uint32Input,
    colIdx: Uint32Input,
    edgeRttMs: Float32Input,
    edgeJitterMs: Float32Input,
    edgeErrorRate: Float32Input,
    edgeAliveMask: Uint8Input,
    sourceId: number,
    targetId: number,
    policy?: RoutePolicy,
    workspace?: RouteWorkspace,
  ): Result<RouteDecision>
  ```

### Preconditions & Postconditions
- **Preconditions:** Valid CSR topology; `0 <= source_id, target_id < V`; all telemetry arrays have length `E = len(col_idx)`; `rtt >= 0`, `jitter >= 0`, `0 <= error_rate <= 1` finite; `policy` has `alpha, beta, gamma >= 0`, `0 < max_error_rate <= 1`, `max_cost_budget > 0`.
- **Postconditions:** If a valid path with `edge_alive_mask[e] != 0`, `edge_error_rate[e] < policy.max_error_rate`, and `total_cost <= policy.max_cost_budget` exists, returns `reachable=True, fallback_offline=False` and optimal `path_nodes` from `source_id` to `target_id` (ties broken by fewer hops, then lower predecessor node ID). Otherwise returns `reachable=False, fallback_offline=True`.
- **Complexity:** Time $O((V + E) \log V)$ with early target exit · Space $O(V)$.

---

## 3. `cache_rank` / `cacheRank`

### Signatures
- **Python:**
  ```python
  def cache_rank(
      features_flat: Sequence[float] | array[float],
      n_items: int,
      dim: int,
      weights: Sequence[float] | array[float],
      cooc_row_ptr: Sequence[int] | array[int],
      cooc_col_idx: Sequence[int] | array[int],
      cooc_values: Sequence[float] | array[float],
      active_ids: Sequence[int] | array[int],
      cooc_boost: float,
      top_k: int,
      workspace: RankWorkspace | None = None,
  ) -> Result[CacheRankResult]
  ```
- **TypeScript:**
  ```ts
  function cacheRank(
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
  ): Result<CacheRankResult>
  ```

### Preconditions & Postconditions
- **Preconditions:** `len(features_flat) == n_items * dim`, `len(weights) == dim`, `len(cooc_row_ptr) == n_items + 1`, `cooc_values >= 0` finite, `cooc_boost >= 0` finite, `active_ids` in `[0, n_items)`.
- **Postconditions:** Returns `min(top_k, n_items)` items sorted strictly descending by `Float32` score, breaking exact ties by ascending `item_id`. Duplicate entries in `active_ids` are deduplicated automatically.
- **Complexity:** Time $O(N \cdot d + \sum_{i \in A}\deg(i) + N \log K)$ · Space $O(N + K)$.

---

## 4. `batch_pack` / `batchPack`

### Signatures
- **Python:**
  ```python
  def batch_pack(
      op_ids: Sequence[int] | array[int],
      op_sizes_bytes: Sequence[int] | array[int],
      op_priorities: Sequence[int] | bytes | bytearray | array[int],
      idempotency_keys: Sequence[str | bytes | bytearray],
      dep_sources: Sequence[int] | array[int],
      dep_targets: Sequence[int] | array[int],
      max_batch_bytes: int,
      max_batch_ops: int,
      workspace: BatchWorkspace | None = None,
  ) -> Result[BatchPackResult]
  ```
- **TypeScript:**
  ```ts
  function batchPack(
    opIds: Uint32Input,
    opSizesBytes: Uint32Input,
    opPriorities: Uint8Input,
    idempotencyKeys: readonly (string | Uint8Array)[],
    depSources: Uint32Input,
    depTargets: Uint32Input,
    maxBatchBytes: number,
    maxBatchOps: number,
    workspace?: BatchWorkspace,
  ): Result<BatchPackResult>
  ```

### Preconditions & Postconditions
- **Preconditions:** `op_ids`, `op_sizes_bytes`, `op_priorities`, and `idempotency_keys` have identical length $M$; non-empty keys; `op_sizes_bytes[i] <= max_batch_bytes`; `dep_sources` and `dep_targets` contain 0-based queue positions in `[0, M)`.
- **Postconditions:** Every input `op_id` appears in **exactly one** of `batches`, `deduplicated_op_ids`, or `quarantined_op_ids`. Every batch satisfies `len(batch) <= max_batch_ops` and `sum(bytes) <= max_batch_bytes`. For every causal edge `u -> v` among non-quarantined operations, `canon(u)` strictly precedes `canon(v)` in global batch emission order.
- **Complexity:** Time $O(M \cdot L_{\text{key}} + M + E_q)$ · Space $O(M + E_q)$.

---

## 5. Canonical Error Codes (`CoreErrorCode`)

| Code | Trigger Condition |
| :--- | :--- |
| `ERR_INVALID_CSR_SHAPE` | Empty `row_ptr`, `row_ptr[0] != 0`, non-monotonic offsets, or `row_ptr[-1] != len(col_idx)`. |
| `ERR_NODE_OUT_OF_RANGE` | Node, item, root, or dependency index outside `[0, N)` or `uint32` bounds. |
| `ERR_DIMENSION_MISMATCH` | Buffer lengths inconsistent with declared `n_items * dim`, `n_edges`, or queue length `M`. |
| `ERR_INVALID_METRIC_VALUE` | `NaN`, `±Inf`, negative RTT/jitter/co-occurrence, or `error_rate > 1.0`. |
| `ERR_INVALID_POLICY` | Non-positive batch budgets, invalid `max_error_rate`, or negative policy coefficients. |
| `ERR_OVERSIZED_OPERATION` | Single operation `op_sizes_bytes[i] > max_batch_bytes`. |
| `ERR_EMPTY_IDEMPOTENCY_KEY` | Empty string/byte slice supplied as `Idempotency-Key`. |
