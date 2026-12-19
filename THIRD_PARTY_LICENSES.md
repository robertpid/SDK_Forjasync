<!--
SPDX-License-Identifier: Apache-2.0
Copyright (c) 2026 ForjaLabs
-->

# Third-Party Licenses Declaration

## Core Mathematical Kernel & Runtime Adapters (`forjasync` / `@forjalabs/forjasync`)

**Zero Third-Party Runtime Dependencies.**

By strict architectural design, the **ForjaSync** core (`python/forjasync/core` and `ts/src/core`) and official lightweight adapters (`python/forjasync/adapters` and `ts/src/adapters`) depend **exclusively on native language primitives and standard libraries**:

| Target Runtime | Allowed Primitives | External Runtime Dependencies |
| :--- | :--- | :---: |
| **Python 3.11+** | `array`, `memoryview`, `math`, `typing`, `dataclasses`, `enum`, `logging`, `time` | **0 (None)** |
| **TypeScript / JavaScript (ES2022 / WASM-ready)** | `ArrayBuffer`, `Uint32Array`, `Float32Array`, `Uint8Array`, `Int32Array`, `TextEncoder`, `Math` | **0 (None)** |

No third-party source code, vendored binaries, ORMs, graph libraries, or linear algebra frameworks are bundled or linked into the ForjaSync runtime distribution.

---

## Development & Verification Tooling

All unit tests, golden-vector cross-language parity checks, property-based invariants, deterministic fuzzing suites, and micro-benchmarks execute directly on the Python Standard Library (`unittest`, `tracemalloc`, `json`, `statistics`) and the Node.js Standard Library (`node:test`, `node:assert/strict`, `node:perf_hooks`, `node:fs`).

If optional static type-checkers or build tools (e.g., `mypy`, `typescript`) are invoked by contributors in local development environments, they remain strictly development-time tools and are never distributed with ForjaSync artifacts.
