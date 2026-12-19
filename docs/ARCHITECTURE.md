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
