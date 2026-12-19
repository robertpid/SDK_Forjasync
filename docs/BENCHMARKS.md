<!--
SPDX-License-Identifier: Apache-2.0
Copyright (c) 2026 ForjaLabs
-->

# Benchmarks & Reproducibility Guide — ForjaSync SDK

## 1. Methodology

To ensure trustworthy, decision-grade latency numbers without synthetic cheating:
1. **Deterministic Datasets:** Every benchmark uses an embedded `SplitMix64` PRNG with fixed seeds (`1001`, `2002`, `3003`) so datasets are identical across Python, TypeScript, and future WASM/Rust targets.
2. **Warmup Separation:** JIT/interpreter caches and `Workspace` buffers are warmed up prior to timed iterations.
3. **Percentile Distribution (`p50`, `p95`, `p99`):** Measured using monotonic nanosecond timers (`time.perf_counter_ns()` in Python, `performance.now()` in Node.js).
4. **Memory Attribution:** Python benchmarks trace exact peak dynamic heap bytes allocated during a hot-path invocation using `tracemalloc`.

---

## 2. Reproducing Locally

```powershell
# 1. Python Core Micro-Benchmarks
$env:PYTHONPATH = "python"
python benchmarks/python/bench_primitives.py

# 2. Python Mixed Multi-Subsystem Workload Simulation
python benchmarks/python/bench_workload_simulation.py

# 3. TypeScript / V8 TypedArray Micro-Benchmarks
node benchmarks/ts/benchPrimitives.ts
```

---

## 3. Recorded Baseline Results (`v0.1.0`)

**Environment:** Windows x86_64 · Node.js `v24.22.1` (V8 TypedArrays) · CPython `3.14.7` (100% pure Python stdlib `array`, zero C extensions).

### TypeScript / V8 (`@forjalabs/forjasync`)

| Workload | `p50` | `p95` | `p99` | Throughput |
| :--- | :---: | :---: | :---: | :---: |
| `graphInvalidate` ($V=10\,000, E=35\,000, D=3$) | `0.0739 ms` | `0.1011 ms` | `0.1182 ms` | `12,946.5 ops/s` |
| `routePick` ($V=64, E=256$) | `0.0107 ms` | `0.0214 ms` | `0.0280 ms` | `78,621.3 ops/s` |
| `cacheRank` ($N=10\,000, d=8, \text{nnz}=100\,000, K=32$) | `0.8290 ms` | `1.0250 ms` | `1.2141 ms` | `1,143.7 ops/s` |
| `batchPack` ($M=1\,000$ ops, 15% dedup, 1 cycle) | `0.2031 ms` | `0.3320 ms` | `0.5129 ms` | `4,535.7 ops/s` |

### Python Pure Standard Library (`forjasync`)

| Workload | `p50` | `p95` | `p99` | Throughput | Hot-Path Peak Alloc (`tracemalloc`) |
| :--- | :---: | :---: | :---: | :---: | :---: |
| `graph_invalidate` ($V=10\,000, E=35\,000, D=3$) | `1.405 ms` | `2.380 ms` | `3.743 ms` | `635.2 ops/s` | **`1.31 KB`** |
| `route_pick` ($V=64, E=256$) | `0.340 ms` | `0.624 ms` | `0.871 ms` | `2,692.7 ops/s` | **`0.46 KB`** |
| `cache_rank` ($N=10\,000, d=8, \text{nnz}=100\,000, K=32$) | `14.511 ms` | `16.206 ms` | `18.241 ms` | `68.1 ops/s` | **`0.55 KB`** |
| `batch_pack` ($M=1\,000$ ops, 15% dedup, 1 cycle) | `2.660 ms` | `3.703 ms` | `4.007 ms` | `366.2 ops/s` | `126.23 KB` |

---

## 4. Recording New Results

When submitting performance improvements via PR:
1. Run both harnesses 3 consecutive times on an idle machine.
2. Report median `p50`, `p95`, `p99`, and `peak_mem` alongside CPU model, OS, Python version, and Node version in the PR description.
3. Any regression $> 10\%$ on `p95` or hot-path memory allocation blocks merge until justified or resolved.
