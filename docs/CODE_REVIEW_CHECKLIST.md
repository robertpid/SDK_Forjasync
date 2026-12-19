<!--
SPDX-License-Identifier: Apache-2.0
Copyright (c) 2026 ForjaLabs
-->

# Checklist de Code Review — Ingeniería de Baja Latencia ForjaLabs

Todo Pull Request que modifique `forjasync` (`python/`) o `@forjalabs/forjasync` (`ts/`) DEBE cumplir todos los puntos siguientes antes de aprobarse:

## 1. Cero Dependencias y Fronteras de Dominio
- [ ] **Cero imports de terceros** en `core` o `adapters` (`pyproject.toml` `dependencies = []`, `package.json` `"dependencies": {}`).
- [ ] **Agnosticismo preservado:** Cero nombres o reglas acopladas a un negocio específico dentro de `core/`.

## 2. Memoria Contigua y Ruta Caliente (*Hot-Path*)
- [ ] Almacenamiento plano contiguo (`array('I')`, `array('f')`, `Uint32Array`, `Float32Array`, `Uint8Array`).
- [ ] Cero recorridos recursivos sobre grafos (todo iterativo con colas planas + bitsets `uint32`).
- [ ] `Workspace` reutilizable soportado y reiniciado *in-place* sin fugas entre llamadas.
- [ ] Comparativa de benchmark sin regresiones $> 10\%$ en `p95` ni en memoria pico.

## 3. Determinismo, Seguridad y Errores Explícitos
- [ ] Cero estado global mutable oculto, relojes implícitos ni aleatoriedad sin semilla dentro de `core/`.
- [ ] Todas las entradas inválidas (`NaN`, `±Inf`, métricas negativas, índices fuera de rango, CSR corrupto) retornan `Result.failure(CoreErrorCode...)`.
- [ ] Desempates 100% deterministas y equivalentes entre Python y TypeScript.

## 4. Clean Code, Tipado Estricto y Paridad
- [ ] **Python:** PEP 8 estricto (`snake_case` / `PascalCase`), 100% anotaciones de tipo, cero `print()` (solo `logging`), excepciones específicas, `if __name__ == "__main__":` en scripts ejecutables.
- [ ] **TypeScript:** `strict: true`, `noUncheckedIndexedAccess: true`, `erasableSyntaxOnly: true`, cero `any`.
- [ ] Paridad verificada con `spec/golden_vectors/*.json` y suites de *fuzzing* `SplitMix64`.

## 5. Cumplimiento Legal y Versionado
- [ ] Encabezado `SPDX-License-Identifier: Apache-2.0` y `Copyright (c) 2026 ForjaLabs` en todos los archivos nuevos.
- [ ] `CHANGELOG.md` actualizado siguiendo SemVer.
