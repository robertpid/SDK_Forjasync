// SPDX-License-Identifier: Apache-2.0
// Copyright (c) 2026 ForjaLabs

//! Telemetry hooks, analytical cache-miss tracking, and p99 anti-case guardrail.

/// Nanosecond breakdown across planner, layout compilation, and execution.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct StageTimings {
    pub plan_ns: u64,
    pub layout_ns: u64,
    pub execute_ns: u64,
    pub total_ns: u64,
}

/// Telemetry snapshot emitted after SpMV / graph-block execution.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ExecutionTelemetry {
    pub mode: &'static str,
    pub stage_timings: StageTimings,
    pub estimated_cache_misses: usize,
    pub partition_cuts: usize,
    pub dense_blocks: usize,
    pub sparse_blocks: usize,
    pub memory_bytes_used: usize,
    pub guardrail_triggered: bool,
    pub guardrail_reason: String,
}

/// Summary tail-latency statistics in nanoseconds.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct TailStats {
    pub count: usize,
    pub p50_ns: f64,
    pub p95_ns: f64,
    pub p99_ns: f64,
    pub mean_ns: f64,
    pub variance_ns2: f64,
}

/// Fixed-capacity contiguous u64 ring buffer for zero-allocation tail tracking.
#[derive(Debug, Clone)]
pub struct LatencyRingBuffer {
    samples: Vec<u64>,
    scratch: Vec<u64>,
    capacity: usize,
    count: usize,
    cursor: usize,
}

impl LatencyRingBuffer {
    pub fn new(capacity: usize) -> Self {
        let cap = capacity.max(8);
        Self {
            samples: vec![0; cap],
            scratch: vec![0; cap],
            capacity: cap,
            count: 0,
            cursor: 0,
        }
    }

    #[inline]
    pub fn record(&mut self, latency_ns: u64) {
        self.samples[self.cursor] = latency_ns;
        self.cursor = (self.cursor + 1) % self.capacity;
        if self.count < self.capacity {
            self.count += 1;
        }
    }

    pub fn reset(&mut self) {
        self.count = 0;
        self.cursor = 0;
    }

    pub fn summarize(&mut self) -> TailStats {
        let n = self.count;
        if n == 0 {
            return TailStats {
                count: 0,
                p50_ns: 0.0,
                p95_ns: 0.0,
                p99_ns: 0.0,
                mean_ns: 0.0,
                variance_ns2: 0.0,
            };
        }

        let mut total = 0u128;
        for idx in 0..n {
            let v = self.samples[idx];
            self.scratch[idx] = v;
            total += v as u128;
        }

        let window = &mut self.scratch[..n];
        window.sort_unstable();
        let mean = (total as f64) / (n as f64);
        let mut sq_diff_sum = 0.0f64;
        for &val in window.iter() {
            let diff = (val as f64) - mean;
            sq_diff_sum += diff * diff;
        }

        let idx_for = |q: f64| -> usize {
            ((q * (n as f64)).ceil() as usize)
                .saturating_sub(1)
                .min(n - 1)
        };

        TailStats {
            count: n,
            p50_ns: window[idx_for(0.50)] as f64,
            p95_ns: window[idx_for(0.95)] as f64,
            p99_ns: window[idx_for(0.99)] as f64,
            mean_ns: mean,
            variance_ns2: sq_diff_sum / (n as f64),
        }
    }
}

/// Thresholds governing automatic fallback when p99 or variance regresses.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct GuardrailPolicy {
    pub min_samples: usize,
    pub max_p99_regression_ratio: f64,
    pub max_variance_regression_ratio: f64,
    pub min_baseline_p99_ns: f64,
}

impl Default for GuardrailPolicy {
    fn default() -> Self {
        Self {
            min_samples: 16,
            max_p99_regression_ratio: 1.15,
            max_variance_regression_ratio: 1.50,
            min_baseline_p99_ns: 5_000.0,
        }
    }
}

/// Outcome of comparing candidate tail-latency stats against baseline.
#[derive(Debug, Clone, PartialEq)]
pub struct GuardrailVerdict {
    pub should_fallback: bool,
    pub reason: String,
    pub candidate_p99_ns: f64,
    pub baseline_p99_ns: f64,
}

/// Detects tail-latency or contention regressions and triggers baseline fallback.
#[derive(Debug, Clone)]
pub struct TailGuardrail {
    policy: GuardrailPolicy,
    baseline_stats: Option<TailStats>,
    tripped: bool,
    trip_reason: String,
}

impl TailGuardrail {
    pub fn new(policy: GuardrailPolicy, baseline_stats: Option<TailStats>) -> Self {
        Self {
            policy,
            baseline_stats,
            tripped: false,
            trip_reason: String::new(),
        }
    }

    pub fn is_tripped(&self) -> bool {
        self.tripped
    }

    pub fn trip_reason(&self) -> &str {
        &self.trip_reason
    }

    pub fn set_baseline(&mut self, baseline_stats: TailStats) {
        self.baseline_stats = Some(baseline_stats);
    }

    pub fn reset(&mut self) {
        self.tripped = false;
        self.trip_reason.clear();
    }

    pub fn evaluate(&mut self, candidate: &TailStats) -> GuardrailVerdict {
        if self.tripped {
            return GuardrailVerdict {
                should_fallback: true,
                reason: self.trip_reason.clone(),
                candidate_p99_ns: candidate.p99_ns,
                baseline_p99_ns: self.baseline_stats.map_or(0.0, |b| b.p99_ns),
            };
        }

        let Some(base) = self.baseline_stats else {
            return GuardrailVerdict {
                should_fallback: false,
                reason: String::new(),
                candidate_p99_ns: candidate.p99_ns,
                baseline_p99_ns: 0.0,
            };
        };

        if candidate.count < self.policy.min_samples || base.count < self.policy.min_samples {
            return GuardrailVerdict {
                should_fallback: false,
                reason: String::new(),
                candidate_p99_ns: candidate.p99_ns,
                baseline_p99_ns: base.p99_ns,
            };
        }

        let effective_base_p99 = base.p99_ns.max(self.policy.min_baseline_p99_ns);
        let p99_limit = effective_base_p99 * self.policy.max_p99_regression_ratio;
        if candidate.p99_ns > p99_limit {
            self.tripped = true;
            self.trip_reason = format!(
                "p99_regression: candidate={:.1}ns > limit={:.1}ns (baseline={:.1}ns)",
                candidate.p99_ns, p99_limit, base.p99_ns
            );
            return GuardrailVerdict {
                should_fallback: true,
                reason: self.trip_reason.clone(),
                candidate_p99_ns: candidate.p99_ns,
                baseline_p99_ns: base.p99_ns,
            };
        }

        if base.variance_ns2 > 0.0 {
            let var_limit =
                base.variance_ns2.max(1_000_000.0) * self.policy.max_variance_regression_ratio;
            if candidate.variance_ns2 > var_limit && candidate.p99_ns > effective_base_p99 {
                self.tripped = true;
                self.trip_reason = format!(
                    "variance_contention: candidate_var={:.1} > limit={:.1}",
                    candidate.variance_ns2, var_limit
                );
                return GuardrailVerdict {
                    should_fallback: true,
                    reason: self.trip_reason.clone(),
                    candidate_p99_ns: candidate.p99_ns,
                    baseline_p99_ns: base.p99_ns,
                };
            }
        }

        GuardrailVerdict {
            should_fallback: false,
            reason: String::new(),
            candidate_p99_ns: candidate.p99_ns,
            baseline_p99_ns: base.p99_ns,
        }
    }
}
