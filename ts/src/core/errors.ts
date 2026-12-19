// SPDX-License-Identifier: Apache-2.0
// Copyright (c) 2026 ForjaLabs

export const CoreErrorCode = {
  ERR_INVALID_CSR_SHAPE: "ERR_INVALID_CSR_SHAPE",
  ERR_NODE_OUT_OF_RANGE: "ERR_NODE_OUT_OF_RANGE",
  ERR_DIMENSION_MISMATCH: "ERR_DIMENSION_MISMATCH",
  ERR_INVALID_METRIC_VALUE: "ERR_INVALID_METRIC_VALUE",
  ERR_INVALID_POLICY: "ERR_INVALID_POLICY",
  ERR_OVERSIZED_OPERATION: "ERR_OVERSIZED_OPERATION",
  ERR_EMPTY_IDEMPOTENCY_KEY: "ERR_EMPTY_IDEMPOTENCY_KEY",
} as const;

export type CoreErrorCode = (typeof CoreErrorCode)[keyof typeof CoreErrorCode];

export interface CoreError {
  readonly code: CoreErrorCode;
  readonly message: string;
  readonly field: string;
}

export class ForjaSyncCoreError extends Error {
  public readonly error: CoreError;

  public constructor(error: CoreError) {
    const suffix = error.field ? ` (field=${error.field})` : "";
    super(`[${error.code}] ${error.message}${suffix}`);
    this.name = "ForjaSyncCoreError";
    this.error = error;
  }
}

export type Result<T> =
  | { readonly ok: true; readonly value: T; readonly error: null }
  | { readonly ok: false; readonly value: null; readonly error: CoreError };

export function okResult<T>(value: T): Result<T> {
  return { ok: true, value, error: null };
}

export function errResult<T>(
  code: CoreErrorCode,
  message: string,
  field = "",
): Result<T> {
  return {
    ok: false,
    value: null,
    error: { code, message, field },
  };
}

export function unwrapResult<T>(res: Result<T>): T {
  if (!res.ok) {
    throw new ForjaSyncCoreError(res.error);
  }
  return res.value;
}
