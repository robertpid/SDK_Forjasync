<!--
SPDX-License-Identifier: Apache-2.0
Copyright (c) 2026 ForjaLabs
-->

# Documento de Requisitos de Producto (PRD) — ForjaSync SDK

## 1. Resumen Ejecutivo

**ForjaSync** es el SDK abierto de ingeniería de baja latencia de **ForjaLabs**. Nació de la necesidad real de programar y optimizar software directamente desde un teléfono celular, buscando el máximo rendimiento en cada operación para lograr un objetivo claro: **hacer que cualquier aplicación sea rápida, ligera y verdaderamente accesible**, incluso en dispositivos modestos (3–4 GB de RAM) y redes móviles inestables.

Por ello, **ForjaSync está diseñado como un motor 100% universal y agnóstico de dominio**, listo para potenciar cualquier app moderna (PWAs, SaaS, POS, E-commerce, Fintech, Agentes IA o IoT) sin dependencias pesadas.

---

## 2. Problemas Universales que Resuelve

1. **Invalidación de Caché "Todo o Nada" (*Cache Stampedes*):** Borrar toda la caché cuando cambia un dato puntual satura la base de datos. `graph_invalidate` calcula el cierre transitivo exacto de dependencias afectadas en microsegundos.
2. **Timeouts Estáticos y Reintentos Ciegos:** Esperar `5–10 s` a que falle una API degradada congela al usuario. `route_pick` evalúa rutas combinando RTT, jitter y una barrera hiperbólica de tasa de error para cambiar a un respaldo *antes* del colapso o activar modo offline de inmediato.
3. **Lecturas Lentas y Pausas de *Garbage Collection* (GC):** Los grafos de objetos JSON congelan equipos modestos. `cache_rank` puntúa en buffers contiguos `Float32` y predice ítems relacionados con matrices dispersas CSR para pre-cargar la caché L1.
4. **Corrupción, Duplicados y Deadlocks en Colas Offline:** Reenviar operaciones fuera de orden rompe integridad referencial o duplica transacciones. `batch_pack` deduplica mediante `Idempotency-Key`, ordena causalmente en tiempo lineal, aísla ciclos sin frenar operaciones sanas y empaqueta bajo límites estrictos de bytes.

---

## 3. Métricas Objetivo y Presupuestos de Memoria (SLOs)

| Dimensión | Objetivo TypedArray / WASM (PWA / Node / Edge) | Objetivo Python Puro Stdlib (Backend / Workers) |
| :--- | :---: | :---: |
| **`graph_invalidate` (`p99`, $V=10\text{k}, E=35\text{k}, D=3$)** | $\le 0.25\text{ ms}$ | $\le 4.0\text{ ms}$ |
| **`route_pick` (`p99`, $V=64, E=256$)** | $\le 0.10\text{ ms}$ | $\le 1.2\text{ ms}$ |
| **`cache_rank` (`p99`, $N=10\text{k}, d=8, \text{nnz}=100\text{k}, K=32$)** | $\le 1.80\text{ ms}$ | $\le 20.0\text{ ms}$ |
| **`batch_pack` (`p99`, $M=1\text{k}$ ops)** | $\le 1.50\text{ ms}$ | $\le 5.0\text{ ms}$ |
| **Allocaciones Dinámicas en Hot-Path (con `Workspace`)** | Casi cero (solo buffer de salida) | $< 2\text{ KB}$ (`graph_invalidate`, `route_pick`, `cache_rank`) |
| **Huella Total en RAM ($10\text{k}$ entidades activas)** | $< 4.0\text{ MB}$ RAM | $< 4.0\text{ MB}$ RAM |

---

## 4. Fuera de Alcance

- **Transporte HTTP o Drivers de Base de Datos:** El núcleo `core` nunca abre sockets ni depende de ORMs o drivers de disco.
- **Lógica Específica de Proveedores:** Firma XML UBL de SUNAT o formatos propietarios de webhooks viven en la aplicación consumidora.
- **Entrenamiento Pesado de ML:** `cache_rank` consume pesos y conteos dispersos ligeros sin cargar frameworks pesados de machine learning.
