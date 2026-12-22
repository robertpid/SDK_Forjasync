<!--
SPDX-License-Identifier: Apache-2.0
Copyright (c) 2026 ForjaLabs
-->

# Declaración de Licencias de Terceros

## Núcleo Matemático y Adaptadores Oficiales (`forjasync` / `@forjalabs/forjasync`)

**Cero Dependencias de Terceros en Tiempo de Ejecución.**

Por diseño arquitectónico estricto, el núcleo de **ForjaSync** (`python/forjasync/core` y `ts/src/core`) y sus adaptadores ligeros (`python/forjasync/adapters` y `ts/src/adapters`) utilizan **exclusivamente primitivas nativas y la librería estándar de cada lenguaje**:

| Runtime Objetivo | Primitivas Permitidas | Dependencias Externas |
| :--- | :--- | :---: |
| **Python 3.11+** | `array`, `memoryview`, `math`, `typing`, `dataclasses`, `enum`, `logging`, `time` | **0 (Ninguna)** |
| **TypeScript / JavaScript (ES2022 / WASM-ready)** | `ArrayBuffer`, `Uint32Array`, `Float32Array`, `Uint8Array`, `Int32Array`, `TextEncoder`, `Math` | **0 (Ninguna)** |
| **Rust (`forjasync-core` y `forjasync-c`)** | `core`, `std` (`Vec`, slices, `Instant`) | **0 (Ninguna)** |

*(Nota: los crates de binding opcionales `rust/forjasync-py` y `rust/forjasync-wasm` utilizan únicamente `pyo3` y `wasm-bindgen` respectivamente para interoperabilidad FFI; el núcleo `forjasync-core` mantiene estrictamente 0 dependencias externas).*

No se empaqueta ni enlaza código de terceros, binarios externos, ORMs, librerías de grafos ni frameworks de álgebra lineal en las distribuciones de ForjaSync.

---

## Herramientas de Pruebas y Verificación

Todas las pruebas unitarias, verificaciones de paridad multi-lenguaje, pruebas de propiedades, *fuzzing* determinista y micro-benchmarks corren directamente sobre la librería estándar de Python (`unittest`, `tracemalloc`, `json`) y la librería estándar de Node.js (`node:test`, `node:assert/strict`, `node:perf_hooks`, `node:fs`).
