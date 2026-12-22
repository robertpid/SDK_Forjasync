# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 ForjaLabs
"""Telemetry hooks, analytical cache-miss tracking, and p99 anti-case guardrail."""

from __future__ import annotations

from array import array
from dataclasses import dataclass
import math
from typing import Callable


@dataclass(frozen=True, slots=True)
class StageTimings:
    """Nanosecond breakdown across planner, layout compilation, and execution."""

    plan_ns: int
    layout_ns: int
    execute_ns: int
    total_ns: int


@dataclass(frozen=True, slots=True)
class ExecutionTelemetry:
    """Immutable telemetry snapshot emitted after SpMV / graph-block execution."""

    mode: str
    stage_timings: StageTimings
    estimated_cache_misses: int
    partition_cuts: int
    dense_blocks: int
    sparse_blocks: int
    memory_bytes_used: int
    guardrail_triggered: bool
    guardrail_reason: str = ""


TelemetryHook = Callable[[ExecutionTelemetry], None]


@dataclass(frozen=True, slots=True)
class TailStats:
    """Summary tail-latency statistics in nanoseconds."""

    count: int
    p50_ns: float
    p95_ns: float
    p99_ns: float
    mean_ns: float
    variance_ns2: float


class LatencyRingBuffer:
    """Fixed-capacity contiguous uint64 ring buffer for zero-allocation tail tracking."""

    __slots__ = ("_samples", "_scratch", "_capacity", "_count", "_cursor")

    def __init__(self, capacity: int = 256) -> None:
        cap = max(8, capacity)
        self._capacity: int = cap
        self._samples: array[int] = array("Q", [0]) * cap
        self._scratch: list[int] = [0] * cap
        self._count: int = 0
        self._cursor: int = 0

    def record(self, latency_ns: int) -> None:
        """Record a single nanosecond latency sample in O(1) without allocating."""
        val = 0 if latency_ns < 0 else latency_ns
        self._samples[self._cursor] = val
        self._cursor = (self._cursor + 1) % self._capacity
        if self._count < self._capacity:
            self._count += 1

    def reset(self) -> None:
        """Clear recorded samples in-place."""
        self._count = 0
        self._cursor = 0

    def summarize(self) -> TailStats:
        """Compute p50, p95, p99, mean, and variance over active samples."""
        n = self._count
        if n == 0:
            return TailStats(
                count=0,
                p50_ns=0.0,
                p95_ns=0.0,
                p99_ns=0.0,
                mean_ns=0.0,
                variance_ns2=0.0,
            )

        total = 0
        for idx in range(n):
            val = self._samples[idx]
            self._scratch[idx] = val
            total += val

        window = sorted(self._scratch[:n])
        mean = total / float(n)
        sq_diff_sum = 0.0
        for val in window:
            diff = val - mean
            sq_diff_sum += diff * diff
        variance = sq_diff_sum / float(n)

        return TailStats(
            count=n,
            p50_ns=float(window[min(n - 1, max(0, int(math.ceil(0.50 * n)) - 1))]),
            p95_ns=float(window[min(n - 1, max(0, int(math.ceil(0.95 * n)) - 1))]),
            p99_ns=float(window[min(n - 1, max(0, int(math.ceil(0.99 * n)) - 1))]),
            mean_ns=mean,
            variance_ns2=variance,
        )


@dataclass(frozen=True, slots=True)
class GuardrailPolicy:
    """Thresholds governing automatic fallback when p99 or variance regresses."""

    min_samples: int = 16
    max_p99_regression_ratio: float = 1.15
    max_variance_regression_ratio: float = 1.50
    min_baseline_p99_ns: float = 5_000.0


@dataclass(frozen=True, slots=True)
class GuardrailVerdict:
    """Outcome of comparing candidate tail-latency stats against baseline."""

    should_fallback: bool
    reason: str
    candidate_p99_ns: float
    baseline_p99_ns: float


class TailGuardrail:
    """Detects tail-latency or contention regressions and triggers baseline fallback."""

    __slots__ = ("_policy", "_baseline_stats", "_tripped", "_trip_reason")

    def __init__(
        self,
        policy: GuardrailPolicy | None = None,
        baseline_stats: TailStats | None = None,
    ) -> None:
        self._policy: GuardrailPolicy = policy if policy is not None else GuardrailPolicy()
        self._baseline_stats: TailStats | None = baseline_stats
        self._tripped: bool = False
        self._trip_reason: str = ""

    @property
    def is_tripped(self) -> bool:
        """Return True if the guardrail has already forced baseline fallback."""
        return self._tripped

    @property
    def trip_reason(self) -> str:
        """Return the human-readable reason for guardrail activation."""
        return self._trip_reason

    def set_baseline(self, baseline_stats: TailStats) -> None:
        """Register baseline TailStats for subsequent regression checks."""
        self._baseline_stats = baseline_stats

    def reset(self) -> None:
        """Reset guardrail state to re-enable candidate execution."""
        self._tripped = False
        self._trip_reason = ""

    def evaluate(self, candidate_stats: TailStats) -> GuardrailVerdict:
        """Evaluate candidate tail stats against baseline; trip deterministically on regression."""
        if self._tripped:
            base_p99 = self._baseline_stats.p99_ns if self._baseline_stats else 0.0
            return GuardrailVerdict(
                should_fallback=True,
                reason=self._trip_reason,
                candidate_p99_ns=candidate_stats.p99_ns,
                baseline_p99_ns=base_p99,
            )

        if (
            self._baseline_stats is None
            or candidate_stats.count < self._policy.min_samples
            or self._baseline_stats.count < self._policy.min_samples
        ):
            base_p99 = self._baseline_stats.p99_ns if self._baseline_stats else 0.0
            return GuardrailVerdict(
                should_fallback=False,
                reason="",
                candidate_p99_ns=candidate_stats.p99_ns,
                baseline_p99_ns=base_p99,
            )

        effective_base_p99 = max(
            self._baseline_stats.p99_ns, self._policy.min_baseline_p99_ns
        )
        p99_limit = effective_base_p99 * self._policy.max_p99_regression_ratio
        if candidate_stats.p99_ns > p99_limit:
            self._tripped = True
            self._trip_reason = (
                f"p99_regression: candidate={candidate_stats.p99_ns:.1f}ns > "
                f"limit={p99_limit:.1f}ns (baseline={self._baseline_stats.p99_ns:.1f}ns)"
            )
            return GuardrailVerdict(
                should_fallback=True,
                reason=self._trip_reason,
                candidate_p99_ns=candidate_stats.p99_ns,
                baseline_p99_ns=self._baseline_stats.p99_ns,
            )

        if self._baseline_stats.variance_ns2 > 0.0:
            var_limit = (
                max(self._baseline_stats.variance_ns2, 1_000_000.0)
                * self._policy.max_variance_regression_ratio
            )
            if (
                candidate_stats.variance_ns2 > var_limit
                and candidate_stats.p99_ns > effective_base_p99
            ):
                self._tripped = True
                self._trip_reason = (
                    f"variance_contention: candidate_var={candidate_stats.variance_ns2:.1f} > "
                    f"limit={var_limit:.1f}"
                )
                return GuardrailVerdict(
                    should_fallback=True,
                    reason=self._trip_reason,
                    candidate_p99_ns=candidate_stats.p99_ns,
                    baseline_p99_ns=self._baseline_stats.p99_ns,
                )

        return GuardrailVerdict(
            should_fallback=False,
            reason="",
            candidate_p99_ns=candidate_stats.p99_ns,
            baseline_p99_ns=self._baseline_stats.p99_ns,
        )
