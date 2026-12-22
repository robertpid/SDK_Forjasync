// SPDX-License-Identifier: Apache-2.0
// Copyright (c) 2026 ForjaLabs

//! Canonical deterministic error codes and error descriptors for ForjaSync.

use core::fmt;

/// Cross-language canonical error codes emitted by all ForjaSync primitives.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
#[repr(u32)]
pub enum CoreErrorCode {
    ErrInvalidCsrShape = 1,
    ErrNodeOutOfRange = 2,
    ErrDimensionMismatch = 3,
    ErrInvalidMetricValue = 4,
    ErrInvalidPolicy = 5,
    ErrOversizedOperation = 6,
    ErrEmptyIdempotencyKey = 7,
}

impl CoreErrorCode {
    /// Return the exact canonical string identifier matching Python and TypeScript.
    pub const fn as_str(self) -> &'static str {
        match self {
            Self::ErrInvalidCsrShape => "ERR_INVALID_CSR_SHAPE",
            Self::ErrNodeOutOfRange => "ERR_NODE_OUT_OF_RANGE",
            Self::ErrDimensionMismatch => "ERR_DIMENSION_MISMATCH",
            Self::ErrInvalidMetricValue => "ERR_INVALID_METRIC_VALUE",
            Self::ErrInvalidPolicy => "ERR_INVALID_POLICY",
            Self::ErrOversizedOperation => "ERR_OVERSIZED_OPERATION",
            Self::ErrEmptyIdempotencyKey => "ERR_EMPTY_IDEMPOTENCY_KEY",
        }
    }
}

/// Deterministic domain or validation failure payload.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct CoreError {
    pub code: CoreErrorCode,
    pub message: String,
    pub field: &'static str,
}

impl CoreError {
    pub fn new(code: CoreErrorCode, message: impl Into<String>, field: &'static str) -> Self {
        Self {
            code,
            message: message.into(),
            field,
        }
    }
}

impl fmt::Display for CoreError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        if self.field.is_empty() {
            write!(f, "[{}] {}", self.code.as_str(), self.message)
        } else {
            write!(
                f,
                "[{}] {} (field={})",
                self.code.as_str(),
                self.message,
                self.field
            )
        }
    }
}

impl std::error::Error for CoreError {}
