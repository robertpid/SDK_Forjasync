<!--
SPDX-License-Identifier: Apache-2.0
Copyright (c) 2026 ForjaLabs
-->

# Referencia de API — ForjaSync SDK (`v0.1.0`)

Los cuatro primitivos del núcleo son puros, deterministas, libres de estado global oculto y devuelven un contenedor explícito `Result<T>` (`ok`, `value`, `error`) tanto en Python (`forjasync`) como en TypeScript (`@forjalabs/forjasync`).

---

## 1. `graph_invalidate` / `graphInvalidate`

### Firmas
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

### Precondiciones, Postcondiciones y Complejidad
- **Precondiciones:** `row_ptr` monótono con `row_ptr[0] == 0` y `row_ptr[V] == len(col_idx)`; todos los índices en `[0, V)`; `max_depth >= 0`.
- **Postcondiciones:** `invalidated_ids` devuelve cada nodo alcanzable dentro de `<= max_depth` saltos **una sola vez**, en orden BFS determinista. Inmune a ciclos.
- **Complejidad:** Tiempo $O(V_{\text{visitados}} + E_{\text{visitadas}}) \subseteq O(V + E)$ · Espacio auxiliar $O(V)$ ($O(1)$ allocs nuevas reutilizando `GraphWorkspace`).

---

## 2. `route_pick` / `routePick`

### Firmas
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

### Precondiciones, Postcondiciones y Complejidad
- **Precondiciones:** CSR válido; `0 <= source_id, target_id < V`; buffers de telemetría de longitud `E`; `rtt >= 0`, `jitter >= 0`, `0 <= error_rate <= 1` finitos; `policy` con coeficientes no negativos y `max_cost_budget > 0`.
- **Postcondiciones:** Retorna la ruta óptima (`reachable=True, fallback_offline=False`) desempatando por menor número de saltos y menor ID predecesor; si no existe ruta dentro del presupuesto, retorna `reachable=False, fallback_offline=True`.
- **Complejidad:** Tiempo $O((V + E) \log V)$ con parada temprana en destino · Espacio $O(V)$.

---

## 3. `cache_rank` / `cacheRank`

### Firmas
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

### Precondiciones, Postcondiciones y Complejidad
- **Precondiciones:** `len(features_flat) == n_items * dim`, `len(weights) == dim`, `len(cooc_row_ptr) == n_items + 1`, `cooc_values >= 0` finitos, `cooc_boost >= 0` finito, `active_ids` en `[0, n_items)`.
- **Postcondiciones:** Retorna los `min(top_k, n_items)` ítems ordenados estrictamente de mayor a menor puntuación `Float32`, desempatando por menor `item_id`. Deduplica automáticamente `active_ids`.
- **Complejidad:** Tiempo $O(N \cdot d + \sum_{i \in A}\deg(i) + N \log K)$ · Espacio $O(N + K)$.

---

## 4. `batch_pack` / `batchPack`

### Firmas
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

### Precondiciones, Postcondiciones y Complejidad
- **Precondiciones:** `op_ids`, `op_sizes_bytes`, `op_priorities` e `idempotency_keys` con igual longitud $M$; claves no vacías; `op_sizes_bytes[i] <= max_batch_bytes`; índices en `dep_sources`/`dep_targets` dentro de `[0, M)`.
- **Postcondiciones:** Conservación exacta: cada `op_id` aparece en exactamente uno de `batches`, `deduplicated_op_ids` o `quarantined_op_ids`. Cada lote respeta `max_batch_ops` y `max_batch_bytes`, preservando causalidad topológica estricta.
- **Complejidad:** Tiempo $O(M \cdot L_{\text{key}} + M + E_q)$ · Espacio $O(M + E_q)$.

---

## 5. Códigos de Error Canónicos (`CoreErrorCode`)

| Código | Causa |
| :--- | :--- |
| `ERR_INVALID_CSR_SHAPE` | `row_ptr` vacío, no inicia en 0, no es monótono o `row_ptr[-1] != len(col_idx)`. |
| `ERR_NODE_OUT_OF_RANGE` | Índice de nodo, ítem, raíz o dependencia fuera de `[0, N)` o rango `uint32`. |
| `ERR_DIMENSION_MISMATCH` | Longitudes inconsistentes con `n_items * dim`, `n_edges` o tamaño de cola $M$. |
| `ERR_INVALID_METRIC_VALUE` | Valores `NaN`, `±Inf`, RTT/jitter/co-ocurrencia negativos o `error_rate > 1.0`. |
| `ERR_INVALID_POLICY` | Límites de lote `<= 0`, `max_error_rate` inválido o pesos negativos. |
| `ERR_OVERSIZED_OPERATION` | Una operación individual excede `max_batch_bytes`. |
| `ERR_EMPTY_IDEMPOTENCY_KEY` | Clave `Idempotency-Key` vacía. |
