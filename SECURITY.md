<!--
SPDX-License-Identifier: Apache-2.0
Copyright (c) 2026 ForjaLabs
-->

# Security Policy — ForjaSync SDK

## Architectural Security Guarantees

ForjaSync is designed from first principles to minimize attack surface in critical production paths:

1. **Zero Supply-Chain Runtime Dependencies:** Neither `forjasync` (Python) nor `@forjalabs/forjasync` (TypeScript) depends on third-party runtime libraries, eliminating transitive dependency hijacking in `core`.
2. **Bounded Iterative Execution (DoS Resilience):**
   - `graph_invalidate` uses flat iterative queues and packed bitsets (zero recursion -> immune to stack-overflow attacks and cyclic dependency infinite loops).
   - `batch_pack` isolates cyclic dependencies into `quarantined_op_ids` in linear $O(M + E_q)$ time rather than hanging or entering retry storms.
   - All CSR offsets, array lengths, `NaN`/`Inf` floats, and `uint32` bounds are strictly validated prior to traversal.
3. **Deterministic Idempotency:** `fnv1a_64` and `format_idempotency_key` do not rely on randomized process hash seeds (`PYTHONHASHSEED`), preventing replay mismatches across distributed workers. *(Note: FNV-1a is a non-cryptographic hash designed for deterministic deduplication accompanied by exact byte-equality collision verification; do not use it for password hashing or cryptographic signatures.)*

---

## Supported Versions

| Version | Supported |
| :--- | :---: |
| `0.1.x` | Yes |

---

## Reporting a Vulnerability

Please **do not** open a public GitHub issue for suspected security or denial-of-service vulnerabilities.

Report vulnerabilities privately to **ForjaLabs Security** at `security@forjalabs.com` including:
- Affected primitive/adapter and runtime (`Python` or `TypeScript`).
- Minimal deterministic reproduction input (e.g., CSR arrays or queue payload).
- Impact assessment (memory exhaustion, out-of-bounds access, or invariant violation).

We acknowledge reports within **48 hours** and aim to release a verified patch and advisory within **7 days**.
