<!--
SPDX-License-Identifier: Apache-2.0
Copyright (c) 2026 ForjaLabs
-->

# ForjaSync SDK — Motor Universal de Baja Latencia

<p align="left">
  <img src="https://img.shields.io/badge/ForjaLabs-Official%20SDK-0ea5e9?style=for-the-badge&logo=lightning&logoColor=white" alt="ForjaLabs Official SDK" />
  <img src="https://img.shields.io/badge/Rust-Compiled%20Core-DEA584?style=for-the-badge&logo=rust&logoColor=black" alt="Rust Compiled Core" />
  <img src="https://img.shields.io/badge/Python-3.11%2B-3776AB?style=for-the-badge&logo=python&logoColor=white" alt="Python 3.11+" />
  <img src="https://img.shields.io/badge/TypeScript-5.x%20%2F%20Node%2022%2B-3178C6?style=for-the-badge&logo=typescript&logoColor=white" alt="TypeScript" />
  <img src="https://img.shields.io/badge/WebAssembly-Ready-654FF0?style=for-the-badge&logo=webassembly&logoColor=white" alt="WASM Ready" />
  <img src="https://img.shields.io/badge/C11-ABI%20Header-A8B9CC?style=for-the-badge&logo=c&logoColor=black" alt="C11 ABI" />
  <img src="https://img.shields.io/badge/Dependencies-0%20Zero--Dep-10b981?style=for-the-badge" alt="Zero Dependencies" />
  <img src="https://img.shields.io/badge/License-Apache%202.0-f59e0b?style=for-the-badge&logo=apache&logoColor=white" alt="Apache 2.0 License" />
  <img src="https://img.shields.io/badge/Version-v0.2.0-6366f1?style=for-the-badge" alt="Version v0.2.0" />
</p>

**ForjaSync** es un SDK matemático de ingeniería de sistemas diseñado por **ForjaLabs** para multiplicar la velocidad, reducir drásticamente el consumo de RAM/Garbage Collection y blindar la resiliencia offline y de red de **cualquier aplicación** (SaaS, POS, E-commerce, Fintech, Agentes IA, PWAs, IoT o APIs de alto tráfico).

> **La historia detrás de ForjaSync:** Este SDK nació de una experiencia muy real: aprender a programar desde un teléfono celular, donde cada megabyte de memoria, cada ciclo de CPU y cada conexión inestable obligan a exprimir el rendimiento al máximo. De esa restricción nació la misión de **ForjaLabs**: crear un motor ligero, sin dependencias pesadas y de grado industrial para que **todas las aplicaciones puedan ser rápidas, fluidas y verdaderamente accesibles para cualquier persona**, sin exigir dispositivos costosos ni redes perfectas.

---

## Índice de Navegación Rápida

Usa este índice para saltar directamente a la sección que necesitas:

1. [¿Cuánto rendimiento ganas con ForjaSync?](#cuanto-rendimiento-ganas)
2. [¿Cómo funciona por dentro? (Arquitectura y Base Matemática)](#como-funciona)
3. [Los 4 Primitivos Universales](#los-4-primitivos)
4. [Cómo instalarlo y empezar en 2 minutos](#como-instalarlo)
5. [Guía de uso paso a paso — Python](#guia-python)
6. [Guía de uso paso a paso — TypeScript / Web / PWA](#guia-typescript)
7. [Modo Ultra-Rápido: Reutilización de `Workspace` (Zero-GC)](#modo-workspace)
8. [Uso de Adaptadores Listos para Producción](#adaptadores-produccion)
9. [Cómo ejecutar Tests, Fuzzing y Benchmarks](#tests-y-benchmarks)
10. [Documentación Técnica y Licencia](#documentacion-y-licencia)

---

<a id="cuanto-rendimiento-ganas"></a>
## 1. ¿Cuánto rendimiento ganas con ForjaSync?

La mayoría de aplicaciones lentas no fallan por falta de servidor, sino por cuatro cuellos de botella clásicos: limpiar toda la caché cuando cambia un solo dato, esperar timeouts fijos en APIs degradadas, crear miles de objetos temporales que congelan el *Garbage Collector* (GC) y reenviar colas offline desordenadas o duplicadas.

<p align="center">
  <img src="docs/assets/forjasync_performance_chart.svg" alt="Gráfico comparativo de latencia y memoria de ForjaSync SDK" width="100%" />
</p>

### Impacto práctico: Enfoque Tradicional vs. ForjaSync

| Escenario en Producción | Enfoque Tradicional | Con ForjaSync SDK | Ganancia Real |
| :--- | :--- | :--- | :--- |
| **Invalidar caché tras un cambio** ($10\,000$ entidades) | Borra toda la caché (*Cache Stampede*) o recorre objetos/diccionarios en `15–80 ms`. | `graph_invalidate` sobre CSR + Bitset `uint32`. | **`0.074 ms` (`74 µs`)** en TS/V8 (**100x–500x más rápido**) y **`1.31 KB`** de RAM pico en Python. |
| **Elegir endpoint sano ante caídas** ($64$ nodos / gateways) | Espera timeout estático (`3,000–10,000 ms`) antes de intentar respaldo. | `route_pick` con Dijkstra + barrera de tasa de error. | **`0.011 ms` (`11 µs`)** en TS/V8: desvía tráfico *antes* del colapso o activa modo offline al instante. |
| **Priorizar caché L1 y pre-cargar ítems** ($10\,000$ ítems, $100\text{k}$ relaciones) | Consultas repetidas a BD/IndexedDB (`40–200 ms`) o `sort()` completo sobre objetos. | `cache_rank` (`Float32` dot + CSR + Min-Heap Top-$K$). | **`0.829 ms`** en TS/V8 (**sub-milisegundo**) con **`0.55 KB`** de allocación pico en Python. |
| **Empaquetar cola offline al reconectar** ($1\,000$ operaciones) | Reintentos duplicados, errores de orden y bloqueos totales si hay un ciclo. | `batch_pack` (FNV-1a + Kahn 8 buckets + cuarentena). | **`0.203 ms`** en TS/V8 / **`2.66 ms`** en Python; **0 duplicados** y **0 bloqueos por deadlocks**. |
| **Huella total de memoria en cliente/worker** | `40–150 MB` con grafos de objetos JSON + librerías pesadas. | Buffers contiguos planos `Float32` / `Uint32`. | **`< 4 MB` de RAM total** y **0 dependencias de terceros**. |

### Resultados Reales Medidos (`v0.1.0`)

Mediciones reproducibles en un solo hilo reutilizando `Workspace` (consulta el detalle completo en [`docs/BENCHMARKS.md`](docs/BENCHMARKS.md)):

| Primitivo y Escala Simulada | TypeScript / V8 `p50` | TypeScript / V8 `p99` | Throughput TS/V8 | Python Puro `p50` | Alloc Pico Python |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **`graph_invalidate`** ($V=10\text{k}, E=35\text{k}, D=3$) | **`0.074 ms`** | `0.118 ms` | `12,946 ops/s` | `1.405 ms` | **`1.31 KB`** |
| **`route_pick`** ($V=64, E=256$) | **`0.011 ms`** | `0.028 ms` | `78,621 ops/s` | `0.340 ms` | **`0.46 KB`** |
| **`cache_rank`** ($N=10\text{k}, d=8, \text{nnz}=100\text{k}, K=32$) | **`0.829 ms`** | `1.214 ms` | `1,143 ops/s` | `14.511 ms` | **`0.55 KB`** |
| **`batch_pack`** ($M=1\text{k}$ ops, 15% dedup, 1 ciclo) | **`0.203 ms`** | `0.513 ms` | `4,535 ops/s` | `2.660 ms` | `126.23 KB` |

*(Puedes reproducir exactamente estas cifras en tu máquina con los comandos de la [Sección 9](#tests-y-benchmarks)).*

---

<a id="como-funciona"></a>
## 2. ¿Cómo funciona por dentro? (Arquitectura y Base Matemática)

ForjaSync logra latencias de microsegundos en lenguajes de alto nivel (Python y TypeScript) aplicando **cuatro principios de ingeniería de sistemas de bajo nivel**:

1. **Memoria Contigua (Cero Grafos de Objetos):** En lugar de crear miles de diccionarios o clases `Node`/`Edge` dispersos en RAM, todo grafo y matriz dispersa se almacena en formato **CSR (*Compressed Sparse Row*)** usando únicamente 3 arreglos planos contiguos (`row_ptr`, `col_idx`, `values`) sobre `array('I')`/`array('f')` en Python y `Uint32Array`/`Float32Array` en TypeScript. Esto aprovecha al máximo la caché L1/L2 del procesador.
2. **Bitsets Compactos (`uint32`):** Para rastrear nodos visitados o activos se empaquetan **32 banderas por cada entero de 32 bits** (`idx >> 5` y `1 << (idx & 31)`), consumiendo **32 veces menos RAM** que un `Set` tradicional.
3. **Cero Recursión y Cero Estado Global Oculto:** Todos los recorridos son iterativos con colas planas (inmunes a *stack overflow* y ciclos infinitos) y funciones puras con salidas explícitas `Result<T>` (sin excepciones sorpresa ni estado global oculto).
4. **Arquitectura N-Capas Desacoplada:**

```text
+-------------------------------------------------------------------------+
| Capa 4: Tu Aplicación (SaaS, PWA, E-commerce, Fintech, IA, Kaja POS)    |
+-------------------------------------------------------------------------+
                                    |
+-------------------------------------------------------------------------+
| Capa 3: Adaptadores Ligeros Opcionales                                  |
| Python: EndpointTelemetryTracker, OfflineSyncDispatcher                 |
| TypeScript: L1CacheController, OfflineQueueController                   |
+-------------------------------------------------------------------------+
                                    |
+-------------------------------------------------------------------------+
| Capa 2: Contrato Universal de 4 Primitivos Puros (Paridad PY <-> TS)    |
| graph_invalidate()  |  route_pick()  |  cache_rank()  |  batch_pack()   |
+-------------------------------------------------------------------------+
                                    |
+-------------------------------------------------------------------------+
| Capa 1: Kernel Matemático Zero-Dep de ForjaLabs                         |
| Grafos CSR | Bitsets uint32 | Min-Heap Plano | SpMV Float32 | FNV-1a    |
+-------------------------------------------------------------------------+
```

---

<a id="los-4-primitivos"></a>
## 3. Los 4 Primitivos Universales

| Primitivo | Algoritmo y Complejidad | ¿Para qué sirve en tu app? |
| :--- | :--- | :--- |
| **`graph_invalidate`** | BFS iterativo acotado sobre CSR + bitset · $O(V_{\text{alc}} + E_{\text{alc}})$ | Si cambia un precio, permiso o entidad padre, devuelve **exactamente** los IDs dependientes que debes invalidar hasta profundidad `max_depth`, sin borrar el resto de la caché. |
| **`route_pick`** | Dijkstra con Binary Min-Heap plano + barrera hiperbólica de error · $O((V + E)\log V)$ | Calcula la ruta de menor costo combinando RTT, jitter y tasa de error. Si un proveedor/API empieza a fallar, desvía automáticamente al respaldo o señala `fallback_offline=True`. |
| **`cache_rank`** | Producto punto desenrollado `Float32` + impulso CSR + Min-Heap Top-$K$ · $O(Nd + \deg(A) + N\log K)$ | Puntúa todo tu catálogo en RAM y pre-carga los $K$ elementos que el usuario probablemente necesitará a continuación según lo que acaba de tocar/escanear. |
| **`batch_pack`** | Deduplicación FNV-1a 64-bit + Kahn en 8 buckets de prioridad + packing · $O(M \cdot L_{\text{key}} + M + E_q)$ | Toma una cola offline con reintentos duplicados, prioridades y dependencias; elimina duplicados por `Idempotency-Key`, ordena causalmente, **aísla ciclos en cuarentena** sin frenar las ops sanas y arma lotes exactos bajo límite de bytes. |
| **`DualSpmvEngine`** *(Nuevo)* | Partición dual CSR/Denso $z_i \in \{0,1\}$ bajo presupuesto $M$ + Guardrail `p99` | Optimiza operaciones SpMV sobre grafos con *hubs* + cola larga controlando memoria máxima $M$ y revirtiendo automáticamente al baseline CSR si `p99` o la varianza empeoran. |

### ¿Cuándo SÍ usar y cuándo NO usar la Partición Dual (`DualSpmvEngine`)?

- **Cuándo SÍ usar:** Grafos con *hubs* densos locales y cola larga cuando ejecutas múltiples iteraciones sobre la misma topología (ej. propagación de scores, PageRank local, motores híbridos) bajo un presupuesto estricto de RAM $M$ y con monitoreo de `p99`.
- **Cuándo NO usar:** Grafos puramente aleatorios/dispersos sin clusters, grafos que cambian en cada petición (*one-shot*), o ejecución en Python puro de una sola pasada donde el costo de permutar vectores supera al ahorro de caché (en ese escenario, el `TailGuardrail` incluido detecta la regresión y hace fallback automático al CSR baseline).

---

<a id="como-instalarlo"></a>
## 4. Cómo instalarlo y empezar en 2 minutos

ForjaSync **no requiere instalar ninguna librería de terceros** para funcionar.

### Opción A — Python (`3.11+`)
Desde la raíz del repositorio puedes instalarlo en modo editable o añadir `python/` a tu `PYTHONPATH`:

```powershell
# Uso inmediato sin instalación (PowerShell)
$env:PYTHONPATH = "c:\Users\Home\SDK_Forjasync\python"

# O instalación local editable en tu entorno virtual
pip install -e .
```

### Opción B — TypeScript / Node.js (`22.6+` / PWA / Vite / Next.js)
Importa directamente desde `ts/src/index.ts` (compatible con ejecución nativa en Node 22/24, bundlers modernos y WebAssembly):

```ts
import {
  buildCsrGraph,
  graphInvalidate,
  routePick,
  cacheRank,
  batchPack,
  unwrapResult,
} from "./ts/src/index.ts";
```

### Opción C — Rust Compilado (`forjasync-core` · 0 dependencias) y C11 / PyO3 / WASM
Compila el núcleo nativo de código máquina directamente sin descargar ninguna dependencia externa:

```powershell
# Compilar, pasar pruebas de paridad y linter estricto en Rust
cargo test --workspace
cargo clippy --workspace -- -D warnings
cargo build --release --workspace
```

* **Librería C/C++/Go:** genera `forjasync_c.dll` / `libforjasync_c.a` junto con la cabecera [`rust/forjasync-c/include/forjasync.h`](rust/forjasync-c/include/forjasync.h).
* **Bindings opcionales incluidos:** `rust/forjasync-py` (`PyO3` para wheels nativos de Python) y `rust/forjasync-wasm` (`wasm-bindgen` para PWA / Edge).

---

<a id="guia-python"></a>
## 5. Guía de uso paso a paso — Python

Todas las funciones devuelven un objeto `Result` explícito: puedes revisar `res.ok` / `res.error` o extraer el valor con `.unwrap()`.

### 5.1 Invalidación selectiva de caché (`graph_invalidate`)
```python
from forjasync import build_csr_graph, graph_invalidate

# Grafo de dependencias:
# 0 (Insumo) -> 2 (Combo) y 3 (Lista Mayorista); 2 (Combo) -> 4 (Catálogo Web); 5 (Independiente)
grafo = build_csr_graph(n_nodes=6, sources=[0, 0, 1, 2], targets=[2, 3, 2, 4]).unwrap()

# Cambió el nodo 0 -> invalidamos hasta 3 saltos de profundidad
plan = graph_invalidate(grafo.row_ptr, grafo.col_idx, dirty_roots=[0], max_depth=3).unwrap()
# list(plan.invalidated_ids) == [0, 2, 3, 4]  -> El nodo 5 sigue vivo en caché L1
```

### 5.2 Ruteo inteligente con failover automático (`route_pick`)
```python
from forjasync import RoutePolicy, build_csr_graph, route_pick

# 0=Tu App -> 1=API Primaria -> 3=Servicio Destino
# 0=Tu App -> 2=API Respaldo -> 3=Servicio Destino
red = build_csr_graph(4, sources=[0, 0, 1, 2], targets=[1, 2, 3, 3]).unwrap()

decision = route_pick(
    row_ptr=red.row_ptr,
    col_idx=red.col_idx,
    edge_rtt_ms=[12.0, 25.0, 8.0, 10.0],
    edge_jitter_ms=[2.0, 4.0, 2.0, 2.0],
    edge_error_rate=[0.25, 0.0, 0.0, 0.0],  # Enlace primario degradado (25% de error)
    edge_alive_mask=[1, 1, 1, 1],
    source_id=0,
    target_id=3,
    policy=RoutePolicy(alpha=1.0, beta=0.5, gamma=100.0, max_error_rate=0.5),
).unwrap()

# decision.reachable == True
# list(decision.path_nodes) == [0, 2, 3]  -> Failover automático al respaldo
# Si todas las rutas mueren -> decision.fallback_offline == True
```

### 5.3 Scoring L1 y *prefetch* predictivo (`cache_rank`)
```python
from forjasync import build_csr_graph, cache_rank

# 4 ítems con 3 métricas normalizadas: [recencia, frecuencia, criticidad]
features = [
    0.9, 0.8, 1.0,  # Ítem 0 (actualmente seleccionado/escaneado)
    0.4, 0.3, 0.5,  # Ítem 1
    0.5, 0.4, 0.8,  # Ítem 2 (suele usarse junto al ítem 0)
    0.3, 0.2, 0.4,  # Ítem 3 (suele usarse junto al ítem 0)
]
cooc = build_csr_graph(4, sources=[0, 0], targets=[2, 3], edge_values=[0.92, 0.85]).unwrap()

top = cache_rank(
    features_flat=features,
    n_items=4,
    dim=3,
    weights=[0.5, 0.3, 0.2],
    cooc_row_ptr=cooc.row_ptr,
    cooc_col_idx=cooc.col_idx,
    cooc_values=cooc.values or [],
    active_ids=[0],
    cooc_boost=1.5,
    top_k=3,
).unwrap()
# list(top.top_ids) == [2, 3, 0] -> Pre-carga en L1 los ítems 2 y 3 al instante
```

### 5.4 Empaquetado offline idempotente y anti-deadlock (`batch_pack`)
```python
from forjasync import batch_pack, format_idempotency_key

k_cliente = format_idempotency_key("mi-app", "caja-01", "crear_cliente", 101)
k_boleta = format_idempotency_key("mi-app", "caja-01", "emitir_boleta", 102)

plan = batch_pack(
    op_ids=[100, 101, 102],
    op_sizes_bytes=[200, 300, 200],
    op_priorities=[1, 0, 1],                  # 0 = máxima urgencia, 7 = mínima
    idempotency_keys=[k_cliente, k_boleta, k_cliente],  # 102 es un reintento duplicado de 100
    dep_sources=[0],                          # Índice 0 debe ejecutarse antes que índice 1
    dep_targets=[1],
    max_batch_bytes=1024,
    max_batch_ops=8,
).unwrap()
# [list(b) for b in plan.batches] == [[100, 101]]
# list(plan.deduplicated_op_ids) == [102]
# list(plan.quarantined_op_ids) == []  (si hubiera un ciclo A<->B, se aísla aquí sin frenar la cola)
```

---

<a id="guia-typescript"></a>
## 6. Guía de uso paso a paso — TypeScript / Web / PWA

El contrato en TypeScript usa exactamente la misma matemática y acepta tanto arreglos normales como `Uint32Array` / `Float32Array` (para máximo rendimiento sin copias):

```ts
import {
  DEFAULT_ROUTE_POLICY,
  batchPack,
  buildCsrGraph,
  cacheRank,
  formatIdempotencyKey,
  graphInvalidate,
  routePick,
  unwrapResult,
} from "@forjalabs/forjasync";

// 1. Invalidación selectiva
const deps = unwrapResult(buildCsrGraph(5, [0, 1, 2], [1, 2, 3]));
const inv = unwrapResult(graphInvalidate(deps.rowPtr, deps.colIdx, [0], 2));
// Array.from(inv.invalidatedIds) -> [0, 1, 2]

// 2. Ruteo dinámico
const mesh = unwrapResult(buildCsrGraph(3, [0, 0, 1], [1, 2, 2]));
const route = unwrapResult(
  routePick(
    mesh.rowPtr,
    mesh.colIdx,
    new Float32Array([15, 40, 10]),
    new Float32Array([2, 3, 1]),
    new Float32Array([0.0, 0.0, 0.0]),
    new Uint8Array([1, 1, 1]),
    0,
    2,
    DEFAULT_ROUTE_POLICY,
  ),
);

// 3. Prefetch L1
const cooc = unwrapResult(buildCsrGraph(3, [0], [2], [0.9]));
const ranked = unwrapResult(
  cacheRank(
    new Float32Array([0.8, 0.5, 0.6, 0.4, 0.3, 0.9]),
    3,
    2,
    new Float32Array([0.7, 0.3]),
    cooc.rowPtr,
    cooc.colIdx,
    cooc.values!,
    new Uint32Array([0]),
    1.5,
    2,
  ),
);

// 4. Empaquetado offline
const key1 = formatIdempotencyKey("mi-pwa", "movil-7", "venta", 55);
const packed = unwrapResult(
  batchPack([10, 11], [256, 256], [0, 0], [key1, key1], [], [], 1024, 10),
);
// packed.batches -> [Uint32Array [10]], packed.deduplicatedOpIds -> Uint32Array [11]
```

---

<a id="modo-workspace"></a>
## 7. Modo Ultra-Rápido: Reutilización de `Workspace` (Zero-GC)

Si llamas a ForjaSync dentro de un bucle caliente (por ejemplo, cada escaneo de código de barras o cada petición HTTP en FastAPI), crea el `Workspace` **una sola vez** y pásalo en cada llamada para evitar crear buffers temporales en el *heap*:

```python
from array import array
from forjasync import GraphWorkspace, build_csr_graph, graph_invalidate

grafo = build_csr_graph(10_000, sources=[0, 1, 2], targets=[1, 2, 3]).unwrap()
workspace_fijo = GraphWorkspace(initial_capacity=10_000)
raices = array("I", [0])

# Cada llamada reutiliza el mismo bloque de memoria in-place (~1.3 KB pico)
for _ in range(1_000):
    resultado = graph_invalidate(
        grafo.row_ptr, grafo.col_idx, raices, max_depth=4, workspace=workspace_fijo
    ).unwrap()
```

Los 4 scratchpads disponibles son: `GraphWorkspace`, `RouteWorkspace`, `RankWorkspace` y `BatchWorkspace` (con los mismos nombres en Python y TypeScript).

---

<a id="adaptadores-produccion"></a>
## 8. Uso de Adaptadores Listos para Producción

Si no quieres gestionar buffers manualmente, usa los adaptadores ligeros incluidos:

* **Python — `EndpointTelemetryTracker`:** Registra automáticamente RTT, jitter y tasa de error con media móvil exponencial (EWMA) y elige la mejor ruta al instante.
  ```python
  from forjasync import EndpointTelemetryTracker, build_csr_graph

  topologia = build_csr_graph(4, [0, 0, 1, 2], [1, 2, 3, 3]).unwrap()
  tracker = EndpointTelemetryTracker(topologia, initial_rtt_ms=15.0, ewma_alpha=0.3)

  # Tras cada llamada HTTP a un proveedor, registra el resultado en O(1):
  tracker.record_observation(edge_index=0, sample_rtt_ms=210.0, succeeded=False)
  mejor_ruta = tracker.select_route(source_id=0, target_id=3).unwrap()
  ```
* **Python — `OfflineSyncDispatcher`:** Recibe objetos `QueuedEnvelope` y retorna lotes ordenados, deduplicados y con ciclos aislados.
* **TypeScript — `L1CacheController` y `OfflineQueueController`:** Listos para conectar directamente con el estado de una PWA, React, Vue o Electron.
* **Ejemplo completo integrado:** Revisa [`examples/kaja_reference_showcase.py`](examples/kaja_reference_showcase.py) para ver los 4 primitivos operando juntos en un flujo real.

---

<a id="tests-y-benchmarks"></a>
## 9. Cómo ejecutar Tests, Fuzzing y Benchmarks

Toda la verificación corre directamente sobre la librería estándar de Python y Node.js (0 dependencias):

```powershell
# 1. Suite completa en Python (Unitarios + Paridad Golden Vectors + Fuzzing SplitMix64)
$env:PYTHONPATH = "python"
python -m unittest discover -s tests/python -p "test_*.py" -v

# 2. Suite completa en TypeScript (Node.js Test Runner nativo)
node --test tests/ts/primitives.unit.test.ts tests/ts/goldenParity.test.ts tests/ts/fuzzInvariants.test.ts

# 3. Suite completa en Rust (0 dependencias, paridad + DualSpmvEngine + Clippy)
cargo test --workspace
cargo clippy --workspace -- -D warnings

# 4. Micro-benchmarks reproducibles (p50 / p95 / p99 + memoria tracemalloc)
python benchmarks/python/bench_primitives.py
python benchmarks/python/bench_dual_partition.py
python benchmarks/python/bench_workload_simulation.py
node benchmarks/ts/benchPrimitives.ts

# 5. Showcase de referencia (los 4 primitivos en acción)
python examples/kaja_reference_showcase.py
```

---

<a id="documentacion-y-licencia"></a>
## 10. Documentación Técnica y Licencia

| Documento | Contenido |
| :--- | :--- |
| [`docs/PRD.md`](docs/PRD.md) | Alcance de producto, problemas universales y objetivos SLO (`p50/p95/p99` y RAM). |
| [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) | Decisiones de arquitectura (ADRs), layout CSR/Bitsets y demostraciones matemáticas. |
| [`docs/API_REFERENCE.md`](docs/API_REFERENCE.md) | Firmas exactas PY/TS, precondiciones, postcondiciones, errores `CoreErrorCode` y `O(...)`. |
| [`docs/BENCHMARKS.md`](docs/BENCHMARKS.md) | Metodología de medición y tabla histórica de benchmarks. |
| [`docs/CODE_REVIEW_CHECKLIST.md`](docs/CODE_REVIEW_CHECKLIST.md) | Estándares de revisión de código de baja latencia de ForjaLabs. |
| [`CONTRIBUTING.md`](CONTRIBUTING.md) · [`SECURITY.md`](SECURITY.md) · [`CHANGELOG.md`](CHANGELOG.md) | Guía para contribuidores, garantías de seguridad y control de versiones SemVer. |

### Licencia
Distribuido bajo la **Licencia Apache 2.0** ([`LICENSE`](LICENSE)).  
Copyright © 2026 **ForjaLabs** — Cualquier desarrollador o empresa puede usar ForjaSync libremente en proyectos abiertos o comerciales conservando los avisos en [`NOTICE`](NOTICE). Ver certificación de cero dependencias en [`THIRD_PARTY_LICENSES.md`](THIRD_PARTY_LICENSES.md).

---

### Star History

<a href="https://star-history.com/#robertpid/SDK_Forjasync&Date">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://api.star-history.com/svg?repos=robertpid/SDK_Forjasync&type=Date&theme=dark" />
    <source media="(prefers-color-scheme: light)" srcset="https://api.star-history.com/svg?repos=robertpid/SDK_Forjasync&type=Date" />
    <img alt="Star History Chart" src="https://api.star-history.com/svg?repos=robertpid/SDK_Forjasync&type=Date" />
  </picture>
</a>
