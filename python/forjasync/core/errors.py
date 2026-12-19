# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 ForjaLabs
"""Deterministic error codes, typed exceptions, and explicit Result container."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Generic, TypeVar

T = TypeVar("T")


class CoreErrorCode(str, Enum):
    """Canonical cross-language error codes emitted by ForjaSync primitives."""

    ERR_INVALID_CSR_SHAPE = "ERR_INVALID_CSR_SHAPE"
    ERR_NODE_OUT_OF_RANGE = "ERR_NODE_OUT_OF_RANGE"
    ERR_DIMENSION_MISMATCH = "ERR_DIMENSION_MISMATCH"
    ERR_INVALID_METRIC_VALUE = "ERR_INVALID_METRIC_VALUE"
    ERR_INVALID_POLICY = "ERR_INVALID_POLICY"
    ERR_OVERSIZED_OPERATION = "ERR_OVERSIZED_OPERATION"
    ERR_EMPTY_IDEMPOTENCY_KEY = "ERR_EMPTY_IDEMPOTENCY_KEY"


@dataclass(frozen=True, slots=True)
class CoreError:
    """Immutable descriptor of a deterministic domain or validation failure."""

    code: CoreErrorCode
    message: str
    field: str = ""


class ForjaSyncCoreError(ValueError):
    """Specific exception raised when unwrapping a failed ForjaSync Result."""

    def __init__(self, error: CoreError) -> None:
        self.error: CoreError = error
        detail = f"[{error.code.value}] {error.message}"
        if error.field:
            detail = f"{detail} (field={error.field})"
        super().__init__(detail)


@dataclass(frozen=True, slots=True)
class Result(Generic[T]):
    """Explicit zero-overhead outcome container avoiding hidden control flow."""

    ok: bool
    value: T | None = None
    error: CoreError | None = None

    @staticmethod
    def success( result_value: T ) -> Result[T]:
        """Construct a successful Result wrapping result_value."""
        return Result(ok=True, value=result_value, error=None)

    @staticmethod
    def failure(
        code: CoreErrorCode,
        message: str,
        field: str = "",
    ) -> Result[T]:
        """Construct a failed Result with a typed CoreErrorCode."""
        return Result(
            ok=False,
            value=None,
            error=CoreError(code=code, message=message, field=field),
        )

    def unwrap(self) -> T:
        """Return the inner value or raise ForjaSyncCoreError explicitly."""
        if not self.ok or self.value is None:
            err = self.error or CoreError(
                code=CoreErrorCode.ERR_INVALID_METRIC_VALUE,
                message="Unwrapped failed Result without error payload.",
            )
            raise ForjaSyncCoreError(err)
        return self.value
