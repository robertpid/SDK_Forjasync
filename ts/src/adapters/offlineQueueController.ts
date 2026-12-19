// SPDX-License-Identifier: Apache-2.0
// Copyright (c) 2026 ForjaLabs

import { type BatchPackResult, batchPack } from "../core/batchPack.ts";
import { BatchWorkspace } from "../core/buffers.ts";
import type { Result } from "../core/errors.ts";

export interface OfflineEnvelope {
  readonly opId: number;
  readonly sizeBytes: number;
  readonly priority: number;
  readonly idempotencyKey: string;
  readonly dependsOnPositions?: readonly number[];
}

export class OfflineQueueController {
  private readonly maxBatchBytes: number;
  private readonly maxBatchOps: number;
  private readonly workspace: BatchWorkspace;

  public constructor(
    maxBatchBytes = 65_536,
    maxBatchOps = 64,
    initialCapacity = 256,
  ) {
    this.maxBatchBytes = maxBatchBytes;
    this.maxBatchOps = maxBatchOps;
    this.workspace = new BatchWorkspace(initialCapacity);
  }

  public packQueue(
    envelopes: readonly OfflineEnvelope[],
  ): Result<BatchPackResult> {
    const n = envelopes.length;
    const opIds = new Uint32Array(n);
    const sizes = new Uint32Array(n);
    const priorities = new Uint8Array(n);
    const keys: string[] = new Array<string>(n);
    const depSrc: number[] = [];
    const depDst: number[] = [];

    for (let pos = 0; pos < n; pos += 1) {
      const env = envelopes[pos]!;
      opIds[pos] = env.opId;
      sizes[pos] = env.sizeBytes;
      priorities[pos] = env.priority;
      keys[pos] = env.idempotencyKey;
      if (env.dependsOnPositions) {
        for (let k = 0; k < env.dependsOnPositions.length; k += 1) {
          depSrc.push(env.dependsOnPositions[k]!);
          depDst.push(pos);
        }
      }
    }

    return batchPack(
      opIds,
      sizes,
      priorities,
      keys,
      depSrc,
      depDst,
      this.maxBatchBytes,
      this.maxBatchOps,
      this.workspace,
    );
  }
}
