// SPDX-License-Identifier: Apache-2.0
// Copyright (c) 2026 ForjaLabs

//! Stable C11 ABI exports for ForjaSync Core.

use core::slice;

use forjasync_core::{RoutePolicy, graph_invalidate, route_pick};

/// C-compatible status codes (0 = success, >0 = CoreErrorCode).
#[repr(u32)]
pub enum ForjaStatus {
    Ok = 0,
    NullPointer = 100,
    BufferTooSmall = 101,
}

/// Execute graph_invalidate writing invalidated IDs into caller-provided `out_ids`.
///
/// # Safety
/// Caller must ensure all non-null pointers are valid for their declared lengths.
#[no_mangle]
pub unsafe extern "C" fn forjasync_graph_invalidate(
    row_ptr: *const u32,
    row_ptr_len: usize,
    col_idx: *const u32,
    col_idx_len: usize,
    dirty_roots: *const u32,
    dirty_roots_len: usize,
    max_depth: u32,
    out_ids: *mut u32,
    out_capacity: usize,
    out_len: *mut usize,
) -> u32 {
    if row_ptr.is_null() || out_len.is_null() || (col_idx_len > 0 && col_idx.is_null()) {
        return ForjaStatus::NullPointer as u32;
    }
    if dirty_roots_len > 0 && dirty_roots.is_null() {
        return ForjaStatus::NullPointer as u32;
    }

    let r_ptr = slice::from_raw_parts(row_ptr, row_ptr_len);
    let c_idx = if col_idx_len == 0 {
        &[]
    } else {
        slice::from_raw_parts(col_idx, col_idx_len)
    };
    let roots = if dirty_roots_len == 0 {
        &[]
    } else {
        slice::from_raw_parts(dirty_roots, dirty_roots_len)
    };

    match graph_invalidate(r_ptr, c_idx, roots, max_depth, None) {
        Ok(res) => {
            *out_len = res.visited_count;
            if res.visited_count > out_capacity {
                return ForjaStatus::BufferTooSmall as u32;
            }
            if res.visited_count > 0 {
                if out_ids.is_null() {
                    return ForjaStatus::NullPointer as u32;
                }
                let dst = slice::from_raw_parts_mut(out_ids, res.visited_count);
                dst.copy_from_slice(&res.invalidated_ids);
            }
            ForjaStatus::Ok as u32
        }
        Err(err) => err.code as u32,
    }
}

/// Execute route_pick writing optimal path into `out_path`.
///
/// # Safety
/// Caller must ensure all edge slices have length `col_idx_len`.
#[no_mangle]
pub unsafe extern "C" fn forjasync_route_pick(
    row_ptr: *const u32,
    row_ptr_len: usize,
    col_idx: *const u32,
    col_idx_len: usize,
    edge_rtt_ms: *const f32,
    edge_jitter_ms: *const f32,
    edge_error_rate: *const f32,
    edge_alive_mask: *const u8,
    source_id: u32,
    target_id: u32,
    max_error_rate: f64,
    max_cost_budget: f64,
    out_path: *mut u32,
    out_capacity: usize,
    out_path_len: *mut usize,
    out_total_cost: *mut f64,
) -> u32 {
    if row_ptr.is_null() || out_path_len.is_null() || out_total_cost.is_null() {
        return ForjaStatus::NullPointer as u32;
    }
    if col_idx_len > 0
        && (col_idx.is_null()
            || edge_rtt_ms.is_null()
            || edge_jitter_ms.is_null()
            || edge_error_rate.is_null()
            || edge_alive_mask.is_null())
    {
        return ForjaStatus::NullPointer as u32;
    }

    let r_ptr = slice::from_raw_parts(row_ptr, row_ptr_len);
    let c_idx = if col_idx_len == 0 { &[] } else { slice::from_raw_parts(col_idx, col_idx_len) };
    let rtt = if col_idx_len == 0 { &[] } else { slice::from_raw_parts(edge_rtt_ms, col_idx_len) };
    let jit = if col_idx_len == 0 { &[] } else { slice::from_raw_parts(edge_jitter_ms, col_idx_len) };
    let err = if col_idx_len == 0 { &[] } else { slice::from_raw_parts(edge_error_rate, col_idx_len) };
    let alv = if col_idx_len == 0 { &[] } else { slice::from_raw_parts(edge_alive_mask, col_idx_len) };

    let policy = RoutePolicy {
        max_error_rate,
        max_cost_budget,
        ..RoutePolicy::default()
    };

    match route_pick(r_ptr, c_idx, rtt, jit, err, alv, source_id, target_id, Some(&policy), None) {
        Ok(decision) => {
            *out_total_cost = decision.total_cost;
            *out_path_len = decision.path_nodes.len();
            if decision.path_nodes.len() > out_capacity {
                return ForjaStatus::BufferTooSmall as u32;
            }
            if !decision.path_nodes.is_empty() {
                if out_path.is_null() {
                    return ForjaStatus::NullPointer as u32;
                }
                let dst = slice::from_raw_parts_mut(out_path, decision.path_nodes.len());
                dst.copy_from_slice(&decision.path_nodes);
            }
            ForjaStatus::Ok as u32
        }
        Err(e) => e.code as u32,
    }
}
