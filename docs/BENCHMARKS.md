<!--
SPDX-License-Identifier: Apache-2.0
Copyright (c) 2026 ForjaLabs
-->

# Guía de Benchmarks y Reproducibilidad — ForjaSync SDK

## 1. Metodología

Para ofrecer métricas rigurosas y verificables por cualquier desarrollador:
1. **Datasets Deterministas:** Todo benchmark usa un generador `SplitMix64` integrado con semillas fijas (`1001`, `2002`, `3003`), generando exactamente la misma carga en Python y TypeScript.
2. **Calentamiento (*Warmup*):** Se ejecutan iteraciones previas para estabilizar JIT y `Workspace` antes de cronometrar.
3. **Percentiles (`p50`, `p95`, `p99`):** Medidos con relojes monotónicos de alta resolución (`time.perf_counter_ns()` en Python y `performance.now()` en Node.js).
4. **Trazabilidad de Memoria:** En Python se mide la allocación pico exacta durante el *hot-path* con `tracemalloc`.

---

## 2. Cómo Reproducirlos Localmente

```powershell
# 1. Micro-benchmarks del núcleo Python
$env:PYTHONPATH = "python"
python benchmarks/python/bench_primitives.py

# 2. Simulación de carga mixta (ráfagas + failover + reconexión offline)
python benchmarks/python/bench_workload_simulation.py

# 3. Micro-benchmarks del núcleo TypeScript / V8 TypedArray
node benchmarks/ts/benchPrimitives.ts
```

---

## 3. Resultados Base Registrados (`v0.1.0`)

**Entorno:** Windows x86_64 · Node.js `v24.22.1` (V8 TypedArrays) · CPython `3.14.7` (100% Python estándar `array`, cero extensiones C).

### TypeScript / V8 (`@forjalabs/forjasync`)

| Escenario | `p50` | `p95` | `p99` | Throughput |
| :--- | :---: | :---: | :---: | :---: |
| `graphInvalidate` ($V=10\,000, E=35\,000, D=3$) | `0.0739 ms` | `0.1011 ms` | `0.1182 ms` | `12,946.5 ops/s` |
| `routePick` ($V=64, E=256$) | `0.0107 ms` | `0.0214 ms` | `0.0280 ms` | `78,621.3 ops/s` |
| `cacheRank` ($N=10\,000, d=8, \text{nnz}=100\,000, K=32$) | `0.8290 ms` | `1.0250 ms` | `1.2141 ms` | `1,143.7 ops/s` |
| `batchPack` ($M=1\,000$ ops, 15% dedup, 1 ciclo) | `0.2031 ms` | `0.3320 ms` | `0.5129 ms` | `4,535.7 ops/s` |

### Python Librería Estándar Pura (`forjasync`)

| Escenario | `p50` | `p95` | `p99` | Throughput | Alloc Pico (`tracemalloc`) |
| :--- | :---: | :---: | :---: | :---: | :---: |
| `graph_invalidate` ($V=10\,000, E=35\,000, D=3$) | `1.405 ms` | `2.380 ms` | `3.743 ms` | `635.2 ops/s` | **`1.31 KB`** |
| `route_pick` ($V=64, E=256$) | `0.340 ms` | `0.624 ms` | `0.871 ms` | `2,692.7 ops/s` | **`0.46 KB`** |
| `cache_rank` ($N=10\,000, d=8, \text{nnz}=100\,000, K=32$) | `14.511 ms` | `16.206 ms` | `18.241 ms` | `68.1 ops/s` | **`0.55 KB`** |
| `batch_pack` ($M=1\,000$ ops, 15% dedup, 1 ciclo) | `2.660 ms` | `3.703 ms` | `4.007 ms` | `366.2 ops/s` | `126.23 KB` |

---

## 4. Registro de Nuevos Resultados en PRs

Al proponer optimizaciones mediante Pull Request:
1. Ejecuta ambos arneses 3 veces consecutivas en equipo sin carga de fondo.
2. Adjunta la mediana de `p50`, `p95`, `p99` y `peak_mem` junto con CPU, SO y versiones de Python/Node.
3. Cualquier regresión mayor al `10%` en `p95` o en allocación pico bloquea el merge hasta resolverse.
