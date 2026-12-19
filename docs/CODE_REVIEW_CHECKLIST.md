<!--
SPDX-License-Identifier: Apache-2.0
Copyright (c) 2026 ForjaLabs
-->

# ForjaLabs Low-Latency Code Review Checklist

Every pull request modifying `forjasync` (`python/`) or `@forjalabs/forjasync` (`ts/`) MUST pass all items below before approval:

## 1. Zero-Dependency & Boundary Discipline
- [ ] **Zero third-party imports** in `core` or `adapters` (`pyproject.toml` `dependencies = []`, `package.json` `"dependencies": {}`).
- [ ] **Domain agnosticism preserved:** No business-specific identifiers (e.g., tax schemas, vendor names, UI terms) inside `core/`.

## 2. Memory Layout & Low-Latency Hot Path
- [ ] Contiguous flat storage used everywhere (`array('I')`, `array('f')`, `Uint32Array`, `Float32Array`, `Uint8Array`).
- [ ] No recursive graph traversals (all traversals iterative over preallocated queues + `uint32` bitsets).
- [ ] Reusable `Workspace` supported and zeroed in-place without leaking previous call state.
- [ ] Benchmark comparison attached showing no `> 10%` regression in `p95` latency or `peak_mem`.

## 3. Determinism, Safety & Error Handling
- [ ] Zero hidden mutable global state, wall-clock calls, or unseeded randomness inside `core/`.
- [ ] All invalid inputs (`NaN`, `±Inf`, negative metrics, out-of-bounds indices, malformed CSR) return explicit `Result.failure(CoreErrorCode...)` rather than crashing unpredictably.
- [ ] Tie-breaking rules are 100% deterministic across platforms.

## 4. Clean Code, Static Typing & Parity
- [ ] **Python:** Strict PEP 8 (`snake_case` functions/variables, `PascalCase` classes), 100% type hints, zero `print()` statements (`logging` module only), specific exception clauses, `if __name__ == "__main__":` on executable scripts.
- [ ] **TypeScript:** `strict: true`, `noUncheckedIndexedAccess: true`, `erasableSyntaxOnly: true`, zero `any`.
- [ ] Cross-language parity verified against `spec/golden_vectors/*.json` and SplitMix64 property/fuzz suites.

## 5. Legal & Versioning
- [ ] `SPDX-License-Identifier: Apache-2.0` and `Copyright (c) 2026 ForjaLabs` header present on all new files.
- [ ] `CHANGELOG.md` updated following Semantic Versioning (`SemVer`).
