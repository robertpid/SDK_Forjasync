// SPDX-License-Identifier: Apache-2.0
// Copyright (c) 2026 ForjaLabs

export const VERSION = "0.1.0";

export {
  CoreErrorCode,
  ForjaSyncCoreError,
  errResult,
  okResult,
  unwrapResult,
  type CoreError,
  type Result,
} from "./core/errors.ts";

export {
  BatchWorkspace,
  GraphWorkspace,
  RankWorkspace,
  RouteWorkspace,
  toFloat32Array,
  toUint8Array,
  toUint32Array,
  type Float32Input,
  type Uint8Input,
  type Uint32Input,
} from "./core/buffers.ts";

export {
  buildCsrGraph,
  validateCsrStructure,
  type CsrMatrix,
} from "./core/csr.ts";

export {
  fnv1a64,
  formatIdempotencyKey,
  toCanonicalKeyBytes,
} from "./core/hashing.ts";

export {
  graphInvalidate,
  graphInvalidate as graph_invalidate,
  type InvalidationResult,
} from "./core/graphInvalidate.ts";

export {
  DEFAULT_ROUTE_POLICY,
  computePenalizedEdgeCost,
  routePick,
  routePick as route_pick,
  type RouteDecision,
  type RoutePolicy,
} from "./core/routePick.ts";

export {
  cacheRank,
  cacheRank as cache_rank,
  type CacheRankResult,
} from "./core/cacheRank.ts";

export {
  batchPack,
  batchPack as batch_pack,
  type BatchPackResult,
} from "./core/batchPack.ts";

export { L1CacheController } from "./adapters/l1CacheController.ts";
export {
  OfflineQueueController,
  type OfflineEnvelope,
} from "./adapters/offlineQueueController.ts";
