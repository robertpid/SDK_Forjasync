/* SPDX-License-Identifier: Apache-2.0 */
/* Copyright (c) 2026 ForjaLabs */

#ifndef FORJASYNC_H
#define FORJASYNC_H

#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

uint32_t forjasync_graph_invalidate(
    const uint32_t* row_ptr,
    size_t row_ptr_len,
    const uint32_t* col_idx,
    size_t col_idx_len,
    const uint32_t* dirty_roots,
    size_t dirty_roots_len,
    uint32_t max_depth,
    uint32_t* out_ids,
    size_t out_capacity,
    size_t* out_len
);

uint32_t forjasync_route_pick(
    const uint32_t* row_ptr,
    size_t row_ptr_len,
    const uint32_t* col_idx,
    size_t col_idx_len,
    const float* edge_rtt_ms,
    const float* edge_jitter_ms,
    const float* edge_error_rate,
    const uint8_t* edge_alive_mask,
    uint32_t source_id,
    uint32_t target_id,
    double max_error_rate,
    double max_cost_budget,
    uint32_t* out_path,
    size_t out_capacity,
    size_t* out_path_len,
    double* out_total_cost
);

#ifdef __cplusplus
}
#endif

#endif /* FORJASYNC_H */
