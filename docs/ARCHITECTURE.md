<!--
SPDX-License-Identifier: Apache-2.0
Copyright (c) 2026 ForjaLabs
-->

# Arquitectura y Fundamentos Matemáticos — ForjaSync SDK

## 1. Decisiones de Arquitectura (ADRs)

### ADR-001: Cero Dependencias Externas en `core`
- **Contexto:** Las librerías externas de grafos o cálculo numérico añaden decenas de megabytes, riesgo de seguridad, arranque lento e incompatibilidad con navegadores/WASM.
- **Decisión:** Implementar todos los kernels matemáticos exclusivamente sobre arreglos contiguos nativos (`array`/`memoryview` en Python; `Uint32Array`/`Float32Array`/`Uint8Array` en TypeScript).
- **Consecuencia:** Cero superficie de ataque en dependencias, determinismo multi-lenguaje y peso mínimo para web/PWA.

### ADR-002: Representación Unificada CSR y Bitsets `uint32`
- **Contexto:** Las listas de adyacencia basadas en objetos/diccionarios fragmentan el heap y destruyen la localidad espacial en caché L1/L2 del CPU.
- **Decisión:** Representar grafos dirigidos y matrices de co-ocurrencia en formato **CSR (*Compressed Sparse Row*)** mediante tres arreglos planos (`row_ptr`, `col_idx`, `values`) y conjuntos de visitados en bitsets `uint32` (32 banderas por entero).
- **Consecuencia:** Uso de memoria $32\times$ menor para estados visitados y recorridos secuenciales amigables con el prefetcher del CPU.

### ADR-003: Scratchpads `Workspace` Explícitos (Sin Estado Global Oculto)
- **Contexto:** La seguridad entre hilos y el determinismo prohíben buffers globales mutables ocultos, pero asignar arreglos en cada llamada dispara el Garbage Collector.
- **Decisión:** Cada primitivo es puro y acepta un `Workspace` opcional propiedad del llamador (`GraphWorkspace`, `RouteWorkspace`, `RankWorkspace`, `BatchWorkspace`) que se reinicia *in-place*.
- **Consecuencia:** Ejecución reentrante y determinista con allocaciones casi nulas en rutas calientes.

### ADR-004: Barrera Hiperbólica de Tasa de Error en `route_pick`
- **Contexto:** Sumar linealmente la tasa de error a la latencia subestima caídas severas, mientras que pesos negativos rompen Dijkstra.
- **Decisión:** Definir el costo estrictamente no negativo por arista:
  $$w(e) = \alpha \cdot \text{rtt}_e + \beta \cdot \text{jitter}_e + \gamma \cdot \frac{\varepsilon_e}{1 - \min(\varepsilon_e, 0.9999)}$$
  podando en $O(1)$ cualquier enlace con $\text{alive}_e = 0$ o $\varepsilon_e \ge \varepsilon_{\max}$.
- **Consecuencia:** Mantiene $w(e) \ge 0$ para Dijkstra $O((V+E)\log V)$ desviando tráfico antes de que un endpoint colapse.

### ADR-005: Ordenamiento Topológico Kahn en 8 Buckets y Cuarentena de Ciclos
- **Contexto:** Un heap general toma $O(M \log M)$, y abortar toda una cola offline por un solo ciclo detiene operaciones sanas de la tienda.
- **Decisión:** Mapear prioridades `uint8` a 8 colas FIFO planas (`0..7`) logrando tiempo lineal $O(M + E_q)$, y aislar cualquier subgrafo residual con `in_degree > 0` dentro de `quarantined_op_ids`.
- **Consecuencia:** Las operaciones sanas siempre avanzan y los deadlocks quedan aislados con precisión quirúrgica.

---

## 2. Diagrama de Memoria Contigua

```text
Matriz Dispersa / Grafo Dirigido CSR (N filas, nnz elementos):
  row_ptr [ uint32 x (N + 1) ] : [ 0 | 2 | 3 | 5 | ... | nnz ]
                                    \___/   \___/
                                    fila 0  rango fila 2 en col_idx y values
  col_idx [ uint32 x nnz     ] : [ 1 | 4 | 2 | 0 | 3 | ... ]
  values  [ float32 x nnz    ] : [0.8|0.5|0.9|0.2|0.7| ... ]

Bitset Empaquetado (N entidades -> ceil(N / 32) palabras uint32):
  indice_palabra = id >> 5
  mascara_bit    = 1 << (id & 31)
```

---

## 3. Modelo Matemático de `cache_rank`

Dada la matriz contigua $\mathbf{X} \in \mathbb{R}^{N \times d}$ (`Float32`), pesos $\mathbf{w} \in \mathbb{R}^d$, matriz dispersa no negativa CSR $\mathbf{C} \in \mathbb{R}_+^{N \times N}$, conjunto activo deduplicado $A$ y escalar $\lambda \ge 0$:

$$u_j = \operatorname{f32}\!\left(\sum_{r=0}^{d-1} X_{j,r} w_r\right) \oplus_{\text{f32}} \sum_{i \in A} \lambda C_{i,j}$$

La extracción Top-$K$ utiliza un Min-Heap plano acotado de capacidad $K_{\text{eff}} = \min(K, N)$ con orden total estricto:

$$(u_a, a) \succ (u_b, b) \iff (u_a > u_b) \lor (u_a = u_b \land a < b)$$

logrando selección exacta en $O(N d + \sum_{i \in A}\deg(i) + N \log K)$ sin ordenar los $N$ elementos completos.

---

## 4. Partición Dual (Grafo + Bloque Matricial) y Modelo de Latencia Acoplado a Memoria (`DualSpmvEngine`)

Para operaciones tipo SpMV ($y = A x$) sobre grafos dirigidos $G=(V,E)$ con distribución de grado desbalanceada (*hubs* densos + cola larga dispersa), el SDK incorpora cuatro módulos desacoplados:

1. **Planner / Particionador (`partition_planner.py`):** Evalúa el costo acoplado a memoria:
   $$L(G, \pi, M) = \text{base\_op} + \text{cache\_miss\_penalty} + \text{sync\_cut\_penalty} + \text{variance\_penalty}$$
   y resuelve la selección binaria por bloque $z_i \in \{0, 1\}$ ($0=\text{CSR}$, $1=\text{Bloque Denso Alineado}$) sujeta al presupuesto estricto de memoria:
   $$\sum_i \left( z_i \cdot m_{\text{dense}, i} + (1 - z_i) \cdot m_{\text{sparse}, i} \right) \le M$$
2. **Layouts de Memoria (`memory_layouts.py`):** Compila `CompiledDualLayout` separando tiles densos contiguos `Float32` y filas CSR dispersas ordenadas, junto con `DualEngineWorkspace` preasignado (sin reallocaciones en el camino crítico).
3. **Motor de Ejecución (`dual_spmv.py`):** `DualSpmvEngine` ejecuta SpMV híbrido o fallback CSR determinista manteniendo invariante el resultado exacto.
4. **Telemetría y Guardrail de Cola (`telemetry.py`):** `LatencyRingBuffer` + `TailGuardrail` miden `p50`/`p95`/`p99` y varianza en $O(1)$ por llamada; si un reordenamiento o cambio de representación empeora `p99` o dispara contención frente al baseline, **revierte automáticamente a `BASELINE_FALLBACK`**.

### Casos de Uso (Cuándo SÍ usar) y Casos de No Uso (Cuándo NO usar)

| Criterio | Cuándo SÍ usar (`DualSpmvEngine` / Partición Dual) | Cuándo NO usar (usar CSR Baseline directo) |
| :--- | :--- | :--- |
| **Topología del grafo** | Grafos con **hubs densos locales** + cola larga dispersa (ej. recomendaciones por categoría, clusters de co-ocurrencia, comunidades). | Grafos **uniformemente dispersos y aleatorios** sin estructura modular (el span de columnas vuelve inútil el bloque denso). |
| **Frecuencia de ejecución** | **Ejecuciones iterativas repetidas** ($y = A^k x$, PageRank, propagación de afinidad) donde el costo de compilar $\pi$ y el layout se amortiza en decenas/cientos de iteraciones. | **Consultas de una sola vez (*one-shot*)** sobre grafos que mutan en cada llamada (el costo de planificar supera el ahorro de ejecución). |
| **Presupuesto de RAM $M$** | Dispositivos con presupuesto $M$ suficiente para alojar al menos los bloques hub en formato denso alineado. | Entornos con RAM tan ajustada que $M < \sum m_{\text{sparse}}$ (en ese caso, el planner mantiene $z_i=0$ y no hay ganancia frente a CSR puro). |
| **Runtime de ejecución** | Runtimes con fuerte penalización por indirección de punteros o vectorización SIMD/WASM, o cuando el **Guardrail de `p99`** valida ganancia empírica real sobre el baseline. | Bucles en Python puro de una sola pasada donde el costo de permutar `x`/`y` supera la penalización de cache miss (en este caso, `TailGuardrail` detecta la regresión y hace fallback automático). |
