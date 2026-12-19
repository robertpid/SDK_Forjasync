<!--
SPDX-License-Identifier: Apache-2.0
Copyright (c) 2026 ForjaLabs
-->

# Guía de Contribución — ForjaSync SDK

¡Gracias por contribuir a **ForjaSync**, el SDK de baja latencia liberado por **ForjaLabs** para impulsar a toda la comunidad de desarrolladores!

---

## Principios de Ingeniería No Negociables

1. **Cero Dependencias de Terceros en el Núcleo (`core`):** Nunca agregues librerías externas en `pyproject.toml` (`dependencies`) ni en `package.json` (`dependencies`).
2. **Paridad Semántica Multi-Lenguaje:** Cualquier cambio en los 4 primitivos canónicos (`graph_invalidate`, `route_pick`, `cache_rank`, `batch_pack`) DEBE reflejarse simultáneamente en:
   - `spec/golden_vectors/*.json`
   - `python/forjasync/core/`
   - `ts/src/core/`
   - `docs/API_REFERENCE.md`
3. **Estándares de Clean Code:**
   - **Python:** Estricto PEP 8 (`snake_case` para funciones/variables, `PascalCase` para clases), **100% de tipado estático**, uso exclusivo de `logging` (prohibido `print()`), captura de excepciones específicas y punto de entrada protegido con `if __name__ == "__main__":`.
   - **TypeScript:** Tipado estricto (`strict: true`, `noUncheckedIndexedAccess: true`, `erasableSyntaxOnly: true`) operando directamente sobre `TypedArray`.
4. **Encabezados SPDX:** Todo archivo de código o documentación debe incluir `SPDX-License-Identifier: Apache-2.0`.

---

## Flujo de Verificación Antes de Abrir un Pull Request

1. Ejecuta la suite completa de Python (unitarios, paridad y *fuzzing*):
   ```powershell
   $env:PYTHONPATH = "python"
   python -m unittest discover -s tests/python -p "test_*.py" -v
   ```
2. Ejecuta la suite completa de TypeScript (Node.js nativo):
   ```powershell
   node --test tests/ts/primitives.unit.test.ts tests/ts/goldenParity.test.ts tests/ts/fuzzInvariants.test.ts
   ```
3. Ejecuta ambos micro-benchmarks (`benchmarks/python/bench_primitives.py` y `benchmarks/ts/benchPrimitives.ts`) y verifica cada punto de [`docs/CODE_REVIEW_CHECKLIST.md`](docs/CODE_REVIEW_CHECKLIST.md).
4. Actualiza [`CHANGELOG.md`](CHANGELOG.md) siguiendo [Keep a Changelog](https://keepachangelog.com/es-ES/) y [SemVer 2.0.0](https://semver.org/lang/es/).

---

## Licencia de las Contribuciones

Al enviar una contribución a este repositorio, aceptas que quede licenciada bajo la **Licencia Apache, Versión 2.0** (Sección 5 de [`LICENSE`](LICENSE)).
