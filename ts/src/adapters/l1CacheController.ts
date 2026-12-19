// SPDX-License-Identifier: Apache-2.0
// Copyright (c) 2026 ForjaLabs

import { RankWorkspace } from "../core/buffers.ts";
import { type CacheRankResult, cacheRank } from "../core/cacheRank.ts";
import type { CsrMatrix } from "../core/csr.ts";
import type { Result } from "../core/errors.ts";

export class L1CacheController {
  private readonly nItems: number;
  private readonly dim: number;
  private readonly featuresFlat: Float32Array;
  private readonly weights: Float32Array;
  private readonly cooccurrence: CsrMatrix;
  private readonly workspace: RankWorkspace;

  public constructor(
    nItems: number,
    dim: number,
    weights: Float32Array,
    cooccurrence: CsrMatrix,
    maxTopK = 64,
  ) {
    this.nItems = nItems;
    this.dim = dim;
    this.featuresFlat = new Float32Array(nItems * dim);
    this.weights = new Float32Array(weights);
    this.cooccurrence = cooccurrence;
    this.workspace = new RankWorkspace(nItems, maxTopK);
  }

  public updateItemFeatures(itemId: number, featureRow: ArrayLike<number>): void {
    if (itemId < 0 || itemId >= this.nItems || featureRow.length !== this.dim) {
      throw new RangeError("Invalid itemId or featureRow dimension.");
    }
    const offset = itemId * this.dim;
    for (let r = 0; r < this.dim; r += 1) {
      this.featuresFlat[offset + r] = featureRow[r]!;
    }
  }

  public recommendTopK(
    activeIds: Uint32Array | readonly number[],
    coocBoost: number,
    topK: number,
  ): Result<CacheRankResult> {
    return cacheRank(
      this.featuresFlat,
      this.nItems,
      this.dim,
      this.weights,
      this.cooccurrence.rowPtr,
      this.cooccurrence.colIdx,
      this.cooccurrence.values ?? new Float32Array(0),
      activeIds,
      coocBoost,
      topK,
      this.workspace,
    );
  }
}
