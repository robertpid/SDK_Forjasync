<!--
SPDX-License-Identifier: Apache-2.0
Copyright (c) 2026 ForjaLabs
-->

# Contributing to ForjaSync

Thank you for contributing to **ForjaSync**, open-sourced by **ForjaLabs** to bring low-latency systems engineering to every developer.

---

## Engineering Principles

1. **Zero Runtime Dependencies in Core:** Never add external packages to `pyproject.toml` `dependencies` or `package.json` `dependencies`.
2. **Cross-Language Semantic Parity:** Any behavioral change to one of the 4 canonical primitives (`graph_invalidate`, `route_pick`, `cache_rank`, `batch_pack`) MUST be reflected in:
   - `spec/golden_vectors/*.json`
   - `python/forjasync/core/`
   - `ts/src/core/`
   - `docs/API_REFERENCE.md`
3. **Clean Code Standards:**
   - **Python:** Follow PEP 8 (`snake_case` for functions/variables, `PascalCase` for classes), annotate 100% of function signatures, use `logging` instead of `print()`, catch specific exceptions, and guard entrypoints with `if __name__ == "__main__":`.
   - **TypeScript:** Maintain strict typing (`noUncheckedIndexedAccess: true`, `erasableSyntaxOnly: true`) and operate directly on `TypedArray` views.
4. **SPDX Headers:** Every source and documentation file must carry `SPDX-License-Identifier: Apache-2.0`.

---

## Verification Workflow Before Submitting a PR

1. Run the Python unit, golden-parity, and property/fuzz suite:
   ```powershell
   $env:PYTHONPATH = "python"
   python -m unittest discover -s tests/python -p "test_*.py" -v
   ```
2. Run the TypeScript unit, golden-parity, and property/fuzz suite:
   ```powershell
   node --test tests/ts/primitives.unit.test.ts tests/ts/goldenParity.test.ts tests/ts/fuzzInvariants.test.ts
   ```
3. Run both micro-benchmark suites (`benchmarks/python/bench_primitives.py` and `benchmarks/ts/benchPrimitives.ts`) and verify against [`docs/CODE_REVIEW_CHECKLIST.md`](docs/CODE_REVIEW_CHECKLIST.md).
4. Update [`CHANGELOG.md`](CHANGELOG.md) under `[Unreleased]` following [Keep a Changelog](https://keepachangelog.com/) and [SemVer 2.0.0](https://semver.org/).

---

## Licensing of Contributions

By submitting a contribution, you agree that your contribution is licensed under the **Apache License, Version 2.0** (Section 5 of [`LICENSE`](LICENSE)).
