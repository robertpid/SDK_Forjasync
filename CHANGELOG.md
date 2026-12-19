<!--
SPDX-License-Identifier: Apache-2.0
Copyright (c) 2026 ForjaLabs
-->

# Registro de Cambios (Changelog)

Todos los cambios relevantes en **ForjaSync SDK** de **ForjaLabs** se documentan en este archivo.

El formato sigue [Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/) y el proyecto adhiere a [Versionado Semántico (SemVer 2.0.0)](https://semver.org/lang/es/).

## [0.1.0] - 2026-12-19

### Agregado
- **Núcleo Matemático Contiguo con Cero Dependencias** en Python (`forjasync.core`) y TypeScript/WASM-ready (`@forjalabs/forjasync`):
  - `graph_invalidate` / `graphInvalidate`: BFS iterativo acotado sobre CSR con bitsets `uint32` y `GraphWorkspace` reutilizable.
  - `route_pick` / `routePick`: Dijkstra con Binary Min-Heap plano indexado, barrera hiperbólica de tasa de error, desempate determinista y señal automática `fallback_offline`.
  - `cache_rank` / `cacheRank`: Producto punto contiguo `Float32` desenrollado + impulso disperso CSR de co-ocurrencia + selección Top-$K$ con Min-Heap acotado.
  - `batch_pack` / `batchPack`: Deduplicación canónica por `Idempotency-Key` (FNV-1a 64 bits + verificación exacta), ordenamiento topológico Kahn en 8 buckets de prioridad $O(M + E_q)$, cuarentena quirúrgica de ciclos y empaquetado causal por bytes y cantidad.
- **Adaptadores Ligeros Universales:**
  - Python: `EndpointTelemetryTracker` (ruteo con media móvil EWMA) y `OfflineSyncDispatcher`.
  - TypeScript: `L1CacheController` y `OfflineQueueController`.
- **Arnés de Pruebas y Benchmarks Multi-Lenguaje:**
  - Vectores dorados canónicos en `spec/golden_vectors/*.json`.
  - Suites deterministas unitarias, de paridad y *fuzzing* con `SplitMix64` (oráculo Bellman-Ford, referencia densa `Float32` e invariantes causales).
  - Micro-benchmarks reproducibles en Python y TypeScript + *showcase* de referencia ([`examples/kaja_reference_showcase.py`](examples/kaja_reference_showcase.py)).
- **Documentación Completa en Español y Cumplimiento Legal `Apache-2.0`:**
  - `LICENSE`, `NOTICE`, `THIRD_PARTY_LICENSES.md`, `README.md` con gráfico visual y badges, `docs/PRD.md`, `docs/ARCHITECTURE.md`, `docs/API_REFERENCE.md`, `docs/BENCHMARKS.md`, `docs/CODE_REVIEW_CHECKLIST.md`, `CONTRIBUTING.md`, `CODE_OF_CONDUCT.md` y `SECURITY.md`.
