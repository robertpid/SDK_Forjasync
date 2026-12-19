<!--
SPDX-License-Identifier: Apache-2.0
Copyright (c) 2026 ForjaLabs
-->

# Architecture & Mathematical Foundations — ForjaSync SDK

## 1. Architectural Decision Records (ADRs)

### ADR-001: Zero External Dependencies in `core`
- **Context:** Third-party graph or numerical libraries add tens of megabytes, supply-chain risk, cold-start latency, and browser/WASM incompatibility.
- **Decision:** Implement all graph, heap, hashing, and sparse linear algebra kernels exclusively over native contiguous buffers (`array` / `memoryview` in Python; `Uint32Array` / `Float32Array` / `Uint8Array` in TypeScript).
- **Consequence:** Zero supply-chain surface, deterministic cross-language behavior, and `< 15 KB` bundle footprint for web/PWA builds.

### ADR-002: Unified Compressed Sparse Row (CSR) & `uint32` Bitsets
- **Context:** Pointer-based adjacency lists (`dict[int, list[int]]` or `Node` objects) fragment heap memory and degrade CPU L1/L2 cache locality.
- **Decision:** Represent both dependency/routing graphs and item co-occurrence matrices in contiguous CSR format (`row_ptr: uint32[N+1]`, `col_idx: uint32[nnz]`, `values: float32[nnz]`), paired with packed `uint32` bitsets (`32` boolean flags per 4-byte word).
- **Consequence:** $32\times$ smaller visited tracking and sequential memory prefetcher efficiency.

### ADR-003: Explicit `Workspace` Scratchpads (No Hidden Global State)
- **Context:** Thread safety and determinism forbid hidden module-level mutable buffers, yet allocating scratch arrays per call triggers GC pauses.
- **Decision:** Every primitive is pure with respect to its inputs and accepts an optional caller-owned `Workspace` (`GraphWorkspace`, `RouteWorkspace`, `RankWorkspace`, `BatchWorkspace`) that resets in-place.
- **Consequence:** Deterministic re-entrancy with near-zero hot-path allocations.

### ADR-004: Hyperbolic Error-Rate Barrier in `route_pick`
- **Context:** Linearly adding error rate to RTT underestimates catastrophic link degradation as error rate approaches $100\%$, while negative edge weights would invalidate Dijkstra's algorithm.
- **Decision:** Define strictly non-negative edge cost:
  $$w(e) = \alpha \cdot \text{rtt}_e + \beta \cdot \text{jitter}_e + \gamma \cdot \frac{\varepsilon_e}{1 - \min(\varepsilon_e, 0.9999)}$$
  with hard pruning when $\text{alive}_e = 0$ or $\varepsilon_e \ge \varepsilon_{\max}$.
- **Consequence:** Preserves $w(e) \ge 0$ for $O((V+E)\log V)$ Dijkstra while smoothly diverting traffic away from degrading upstreams before full outage.

### ADR-005: 8-Bucket Priority Kahn Topological Sort & Cycle Quarantine
- **Context:** Standard priority-queue Kahn requires $O(M \log M)$ heap operations, and throwing an exception on a single cyclic dependency blocks unrelated healthy operations in an offline queue.
- **Decision:** Map `uint8` operation priorities into 8 flat FIFO buckets (`0..7`) for strictly linear $O(M + E_q)$ priority topological sorting, and isolate any residual `in_degree > 0` subgraph into `quarantined_op_ids`.
- **Consequence:** Healthy operations always make forward progress; deadlocks are reported deterministically for targeted remediation.

---

## 2. Contiguous Memory Layout Diagram

```text
CSR Matrix / Directed Graph (N rows, nnz non-zeros):
  row_ptr [ uint32 x (N + 1) ] : [ 0 | 2 | 3 | 5 | ... | nnz ]
                                    \___/   \___/
                                    row 0   row 2 slice in col_idx & values
  col_idx [ uint32 x nnz     ] : [ 1 | 4 | 2 | 0 | 3 | ... ]
  values  [ float32 x nnz    ] : [0.8|0.5|0.9|0.2|0.7| ... ]

Packed Bitset (N entities -> ceil(N / 32) uint32 words):
  word_index = entity_id >> 5
  bit_mask   = 1 << (entity_id & 31)
```

---

## 3. Mathematical Formulation of `cache_rank`

Given a contiguous row-major feature matrix $\mathbf{X} \in \mathbb{R}^{N \times d}$ (`Float32`), policy weight vector $\mathbf{w} \in \mathbb{R}^d$ (`Float32`), non-negative sparse CSR co-occurrence matrix $\mathbf{C} \in \mathbb{R}_+^{N \times N}$, deduplicated active context set $A \subset \{0, \dots, N-1\}$, and scalar boost $\lambda \ge 0$:

$$u_j = \operatorname{f32}\!\left(\sum_{r=0}^{d-1} X_{j,r} w_r\right) \oplus_{\text{f32}} \sum_{i \in A} \lambda C_{i,j}$$

Top-$K$ extraction maintains a flat bounded Min-Heap of capacity $K_{\text{eff}} = \min(K, N)$ where the root stores the weakest retained candidate under the strict total order:

$$(u_a, a) \succ (u_b, b) \iff (u_a > u_b) \lor (u_a = u_b \land a < b)$$

yielding exact deterministic Top-$K$ selection in $O(N d + \sum_{i \in A}\deg(i) + N \log K)$ time without sorting all $N$ items.
