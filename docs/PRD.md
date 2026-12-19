<!--
SPDX-License-Identifier: Apache-2.0
Copyright (c) 2026 ForjaLabs
-->

# Product Requirements Document (PRD) — ForjaSync SDK

## 1. Executive Summary

**ForjaSync** is **ForjaLabs'** flagship open-source low-latency and deterministic systems SDK. While inspired by and battle-tested against the demanding real-world constraints of **Kaja** (high-speed POS barcode scanning, multi-tier inventory dependencies, variable-latency SUNAT electronic invoicing gateways, WhatsApp AI assistants, and offline-first store queues on 3–4 GB RAM devices), **ForjaSync is architected as a 100% domain-agnostic, universal engine** usable by any application worldwide.

---

## 2. Core Problems Solved

1. **Coarse Cache Invalidation ("Cache Stampedes"):** Most applications flush entire cache namespaces when an upstream entity changes, causing latency spikes and database overload. `graph_invalidate` computes exact bounded transitive invalidation closures in microseconds.
2. **Static Network Timeouts & Blind Retries:** Waiting 5–10 seconds for a degraded upstream gateway freezes user-facing workflows. `route_pick` continuously scores multi-hop routes using RTT, jitter, and a hyperbolic error-rate barrier to fail over *before* total outage—or signal immediate offline fallback when cost budgets are exceeded.
3. **Cold Reads & Garbage Collection Pauses on Constrained Devices:** Object-heavy caches trigger frequent GC pauses on mid-range mobile devices and high-throughput workers. `cache_rank` ranks items in contiguous `Float32` buffers and boosts co-occurring items via sparse CSR matrices for predictive L1 prefetching.
4. **Offline/Async Queue Corruption, Duplicates & Deadlocks:** Reconnecting clients often replay duplicated mutations out of causal order or stall indefinitely when cyclic dependencies occur. `batch_pack` deduplicates by canonical `Idempotency-Key`, enforces priority-aware topological order in linear time, isolates cyclic deadlocks without halting healthy operations, and packs byte-bounded batches.

---

## 3. Target Metrics & Memory Budgets (SLOs)

| Metric Dimension | TypedArray / WASM Target (PWA / Node / Edge) | Pure Python Stdlib Target (Backend / Workers) |
| :--- | :--- | :--- |
| **`graph_invalidate` (`p99`, $V=10\text{k}, E=35\text{k}, D=3$)** | $\le 0.25\text{ ms}$ | $\le 4.0\text{ ms}$ |
| **`route_pick` (`p99`, $V=64, E=256$)** | $\le 0.10\text{ ms}$ | $\le 1.2\text{ ms}$ |
| **`cache_rank` (`p99`, $N=10\text{k}, d=8, \text{nnz}=100\text{k}, K=32$)** | $\le 1.80\text{ ms}$ | $\le 20.0\text{ ms}$ |
| **`batch_pack` (`p99`, $M=1\text{k}$ ops)** | $\le 1.50\text{ ms}$ | $\le 5.0\text{ ms}$ |
| **Hot-Path Dynamic Allocations (with `Workspace`)** | Near-zero (`O(K)` / output slice only) | $< 2\text{ KB}$ (`graph_invalidate`, `route_pick`, `cache_rank`) |
| **Total Resident Footprint ($10\text{k}$ active entities)** | $< 4.0\text{ MB}$ RAM | $< 4.0\text{ MB}$ RAM |

---

## 4. Non-Goals (Out of Scope)

- **Network I/O or Storage Drivers:** ForjaSync never opens sockets, executes HTTP calls, or binds to SQL/NoSQL drivers inside `core`.
- **Vendor-Specific Payloads:** Tax XML signing, payment gateway schemas, or messaging webhook formats remain strictly in the host application's domain layer.
- **Heavy Offline ML Training:** Co-occurrence matrices and feature weights are consumed as compact numerical inputs without embedding deep-learning frameworks.
