// SPDX-License-Identifier: Apache-2.0
// Copyright (c) 2026 ForjaLabs

//! Compressed Sparse Row (CSR) validation and O(V + E) contiguous construction.

use crate::errors::{CoreError, CoreErrorCode};

/// Contiguous Compressed Sparse Row graph or sparse matrix.
#[derive(Debug, Clone, PartialEq)]
pub struct CsrMatrix {
    pub n_rows: usize,
    pub n_cols: usize,
    pub row_ptr: Vec<u32>,
    pub col_idx: Vec<u32>,
    pub values: Option<Vec<f32>>,
}

/// Validate CSR monotonic offsets and column bounds in O(V + E).
pub fn validate_csr_structure(
    row_ptr: &[u32],
    col_idx: &[u32],
    n_cols: Option<usize>,
    field_prefix: &str,
) -> Result<(), CoreError> {
    if row_ptr.is_empty() {
        return Err(CoreError::new(
            CoreErrorCode::ErrInvalidCsrShape,
            "CSR row_ptr must contain at least 1 element (n_rows + 1).",
            if field_prefix.is_empty() {
                "row_ptr"
            } else {
                "cooc.row_ptr"
            },
        ));
    }
    if row_ptr[0] != 0 {
        return Err(CoreError::new(
            CoreErrorCode::ErrInvalidCsrShape,
            format!("CSR row_ptr[0] must equal 0, got {}.", row_ptr[0]),
            if field_prefix.is_empty() {
                "row_ptr"
            } else {
                "cooc.row_ptr"
            },
        ));
    }

    let n_rows = row_ptr.len() - 1;
    let effective_cols = n_cols.unwrap_or(n_rows);
    let mut prev = 0u32;
    for (idx, &curr) in row_ptr.iter().enumerate().skip(1) {
        if curr < prev {
            return Err(CoreError::new(
                CoreErrorCode::ErrInvalidCsrShape,
                format!(
                    "CSR row_ptr is not monotonic at index {idx} ({curr} < {prev})."
                ),
                if field_prefix.is_empty() {
                    "row_ptr"
                } else {
                    "cooc.row_ptr"
                },
            ));
        }
        prev = curr;
    }

    if prev as usize != col_idx.len() {
        return Err(CoreError::new(
            CoreErrorCode::ErrInvalidCsrShape,
            format!(
                "CSR row_ptr[last] ({prev}) does not match col_idx.len() ({}).",
                col_idx.len()
            ),
            if field_prefix.is_empty() {
                "col_idx"
            } else {
                "cooc.col_idx"
            },
        ));
    }

    for &target in col_idx {
        if (target as usize) >= effective_cols {
            return Err(CoreError::new(
                CoreErrorCode::ErrNodeOutOfRange,
                format!("CSR target index {target} out of bounds for n_cols={effective_cols}."),
                if field_prefix.is_empty() {
                    "col_idx"
                } else {
                    "cooc.col_idx"
                },
            ));
        }
    }
    Ok(())
}

/// Build a contiguous CSR graph from flat edge lists via O(V + E) counting sort.
pub fn build_csr_graph(
    n_nodes: usize,
    sources: &[u32],
    targets: &[u32],
    edge_values: Option<&[f32]>,
) -> Result<CsrMatrix, CoreError> {
    if sources.len() != targets.len() {
        return Err(CoreError::new(
            CoreErrorCode::ErrDimensionMismatch,
            "sources and targets must have identical length.",
            "targets",
        ));
    }
    if let Some(vals) = edge_values {
        if vals.len() != sources.len() {
            return Err(CoreError::new(
                CoreErrorCode::ErrDimensionMismatch,
                "edge_values length must match sources length.",
                "edge_values",
            ));
        }
        for &v in vals {
            if !v.is_finite() {
                return Err(CoreError::new(
                    CoreErrorCode::ErrInvalidMetricValue,
                    "Non-finite edge value rejected.",
                    "edge_values",
                ));
            }
        }
    }

    let n_edges = sources.len();
    let mut row_ptr = vec![0u32; n_nodes + 1];
    for i in 0..n_edges {
        let u = sources[i] as usize;
        let v = targets[i] as usize;
        if u >= n_nodes || v >= n_nodes {
            return Err(CoreError::new(
                CoreErrorCode::ErrNodeOutOfRange,
                format!("Edge ({u} -> {v}) exceeds n_nodes={n_nodes}."),
                "sources",
            ));
        }
        row_ptr[u + 1] += 1;
    }

    for node_id in 0..n_nodes {
        row_ptr[node_id + 1] += row_ptr[node_id];
    }

    let mut write_cursor = row_ptr[..n_nodes].to_vec();
    let mut col_idx = vec![0u32; n_edges];
    let mut sorted_vals = edge_values.map(|_| vec![0.0f32; n_edges]);

    for i in 0..n_edges {
        let u = sources[i] as usize;
        let slot = write_cursor[u] as usize;
        col_idx[slot] = targets[i];
        if let (Some(dst_v), Some(src_v)) = (sorted_vals.as_mut(), edge_values) {
            dst_v[slot] = src_v[i];
        }
        write_cursor[u] = (slot + 1) as u32;
    }

    Ok(CsrMatrix {
        n_rows: n_nodes,
        n_cols: n_nodes,
        row_ptr,
        col_idx,
        values: sorted_vals,
    })
}
