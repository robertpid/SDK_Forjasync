<!--
SPDX-License-Identifier: Apache-2.0
Copyright (c) 2026 ForjaLabs
-->

# Changelog

All notable changes to **ForjaSync SDK** by **ForjaLabs** are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.1.0] - 2026-12-19

### Added
- **Zero-Dependency Contiguous Mathematical Core** in Python (`forjasync.core`) and TypeScript/WASM-ready (`@forjalabs/forjasync`):
  - `graph_invalidate` / `graphInvalidate`: Bounded iterative CSR BFS with packed `uint32` bitsets and reusable `GraphWorkspace`.
  - `route_pick` / `routePick`: Flat indexed binary min-heap Dijkstra with convex hyperbolic error-rate barrier, deterministic tie-breaking, and automatic offline fallback signal.
  - `cache_rank` / `cacheRank`: Unrolled contiguous `Float32` dot-product scoring + sparse CSR co-occurrence prefetch boost + bounded Top-$K$ min-heap selection.
  - `batch_pack` / `batchPack`: Canonical `Idempotency-Key` deduplication (64-bit FNV-1a + exact byte match), $O(M + E_q)$ 8-bucket priority Kahn topological sorting, surgical cycle/deadlock quarantine, and byte/count-bounded causal batch packing.
- **Lightweight Universal Adapters:**
  - Python: `EndpointTelemetryTracker` (EWMA RTT/jitter/error router) and `OfflineSyncDispatcher`.
  - TypeScript: `L1CacheController` and `OfflineQueueController`.
- **Cross-Language Test & Benchmark Harness:**
  - Canonical Golden Vectors under `spec/golden_vectors/*.json`.
  - Deterministic unit, golden-parity, and `SplitMix64` property/fuzz test suites (Bellman-Ford oracle, dense Float32 oracle, causal partition invariants).
  - Reproducible Python and TypeScript micro-benchmark suites + Kaja reference application showcase (`examples/kaja_reference_showcase.py`).
- **Documentation & Apache-2.0 Legal Compliance:**
  - `LICENSE` (Apache-2.0), `NOTICE`, `THIRD_PARTY_LICENSES.md`, `README.md`, `docs/PRD.md`, `docs/ARCHITECTURE.md`, `docs/API_REFERENCE.md`, `docs/BENCHMARKS.md`, `docs/CODE_REVIEW_CHECKLIST.md`, `CONTRIBUTING.md`, `CODE_OF_CONDUCT.md`, and `SECURITY.md`.
