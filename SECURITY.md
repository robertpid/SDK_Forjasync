<!--
SPDX-License-Identifier: Apache-2.0
Copyright (c) 2026 ForjaLabs
-->

# Política de Seguridad — ForjaSync SDK

## Garantías de Seguridad Arquitectónica

**ForjaSync** está diseñado desde cero por **ForjaLabs** para reducir al mínimo la superficie de ataque en rutas críticas de producción:

1. **Cero Dependencias de Terceros en Tiempo de Ejecución:** Ni `forjasync` (Python) ni `@forjalabs/forjasync` (TypeScript) dependen de paquetes externos, eliminando ataques de cadena de suministro (*supply-chain attacks*) en el núcleo.
2. **Ejecución Iterativa Acotada (Resiliencia contra DoS):**
   - `graph_invalidate` emplea colas iterativas planas y bitsets `uint32` (cero recursión $\to$ inmune a desbordamientos de pila y ciclos infinitos).
   - `batch_pack` aísla dependencias cíclicas en `quarantined_op_ids` en tiempo lineal $O(M + E_q)$ sin congelar procesos ni provocar tormentas de reintentos.
   - Todos los índices CSR, longitudes de buffer, valores `NaN`/`Inf` y rangos `uint32` se validan estrictamente antes de cualquier recorrido.
3. **Idempotencia Determinista:** `fnv1a_64` y `format_idempotency_key` son independientes de semillas aleatorias del proceso (`PYTHONHASHSEED`), evitando divergencias entre servidores distribuidos. *(Nota: FNV-1a es un hash no criptográfico diseñado para deduplicación determinista con verificación exacta de bytes; no debe usarse para contraseñas ni firmas criptográficas).*

---

## Versiones con Soporte

| Versión | Soporte Activo |
| :--- | :---: |
| `0.1.x` | Sí |

---

## Cómo Reportar una Vulnerabilidad

Por favor, **no abras un issue público** en GitHub si sospechas de una vulnerabilidad de seguridad o denegación de servicio.

Envía un reporte privado al equipo de seguridad de **ForjaLabs** a `security@forjalabs.com` incluyendo:
- Primitivo o adaptador afectado y runtime (`Python` o `TypeScript`).
- Caso mínimo reproducible determinista (ej. arreglos CSR o payload de cola).
- Impacto observado (consumo anormal de memoria, acceso fuera de rango o ruptura de invariante).

Acusamos recibo en menos de **48 horas** y nuestro objetivo es publicar un parche verificado y aviso de seguridad en menos de **7 días**.
