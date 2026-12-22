//! A small dense two-phase simplex for the alignment heuristic:
//! minimise c.v subject to A v = b, v >= 0.
//!
//! The programs are small (places + labels rows, a few hundred columns)
//! and solved rarely, so a plain tableau is enough. Dantzig's rule picks
//! the entering column; after many pivots it switches to Bland's rule,
//! which cannot cycle.

const EPS: f64 = 1e-9;

pub enum LpResult {
    Optimal(f64, Vec<f64>),
    Infeasible,
    /// Pivot limit reached; the caller keeps its weaker bound.
    Unknown,
}

pub struct Lp<'a> {
    pub rows: usize,
    pub cols: usize,
    /// Row-major `rows x cols`.
    pub a: &'a [f64],
    pub b: Vec<f64>,
    pub c: &'a [f64],
}

pub fn solve(lp: &Lp, max_pivots: usize) -> LpResult {
    let (m, n) = (lp.rows, lp.cols);
    // Tableau columns: n structural, m artificial, rhs.
    let w = n + m + 1;
    let mut t = vec![0.0f64; m * w];
    for i in 0..m {
        let sign = if lp.b[i] < 0.0 { -1.0 } else { 1.0 };
        for j in 0..n {
            t[i * w + j] = sign * lp.a[i * n + j];
        }
        t[i * w + n + i] = 1.0;
        t[i * w + w - 1] = sign * lp.b[i];
    }
    let mut basis: Vec<usize> = (n..n + m).collect();
    let mut pivots = 0usize;

    // Phase I: minimise the sum of artificials.
    let mut cost1 = vec![0.0; n + m];
    for v in cost1.iter_mut().skip(n) {
        *v = 1.0;
    }
    match run(&mut t, m, w, &mut basis, &cost1, n + m, &mut pivots, max_pivots) {
        Some(()) => {}
        None => return LpResult::Unknown,
    }
    let infeas: f64 = (0..m).filter(|&i| basis[i] >= n).map(|i| t[i * w + w - 1]).sum();
    if infeas > 1e-6 {
        return LpResult::Infeasible;
    }
    // Drive zero-level artificials out of the basis where possible.
    for i in 0..m {
        if basis[i] >= n {
            if let Some(j) = (0..n).find(|&j| t[i * w + j].abs() > EPS) {
                pivot(&mut t, m, w, i, j, n, &mut Vec::new());
                basis[i] = j;
            }
        }
    }
    // Phase II over structural columns only (artificials stay at zero).
    let mut cost2 = lp.c.to_vec();
    cost2.extend(std::iter::repeat(f64::INFINITY).take(m));
    match run(&mut t, m, w, &mut basis, &cost2, n, &mut pivots, max_pivots) {
        Some(()) => {}
        None => return LpResult::Unknown,
    }
    let mut x = vec![0.0; n];
    for i in 0..m {
        if basis[i] < n {
            x[basis[i]] = t[i * w + w - 1];
        }
    }
    let obj = (0..n).map(|j| lp.c[j] * x[j]).sum();
    LpResult::Optimal(obj, x)
}

/// Pivot on row `r`, column `c`. Columns `live..w - 1` are left alone:
/// after phase I nothing reads the artificial columns any more.
fn pivot(t: &mut [f64], m: usize, w: usize, r: usize, c: usize, live: usize, nz: &mut Vec<usize>) {
    let p = t[r * w + c];
    // Only the columns where the pivot row is not zero change in the other
    // rows (x - f * 0 is x), and the tableau is mostly zeros.
    nz.clear();
    for j in (0..live).chain(w - 1..w) {
        let v = &mut t[r * w + j];
        *v /= p;
        if *v != 0.0 {
            nz.push(j);
        }
    }
    let dense = live + 1 == w && nz.len() * 2 > w;
    for i in 0..m {
        if i == r {
            continue;
        }
        let f = t[i * w + c];
        if f.abs() > EPS {
            // Two disjoint rows of the tableau.
            let (row, piv) = if i < r {
                let (a, b) = t.split_at_mut(r * w);
                (&mut a[i * w..i * w + w], &b[..w])
            } else {
                let (a, b) = t.split_at_mut(i * w);
                (&mut b[..w], &a[r * w..r * w + w])
            };
            if dense {
                for (x, &y) in row.iter_mut().zip(piv) {
                    *x -= f * y;
                }
            } else {
                for &j in nz.iter() {
                    row[j] -= f * piv[j];
                }
            }
        }
    }
}

/// Simplex iterations for `cost` over the first `ncols` columns. Returns
/// None at the pivot limit.
#[allow(clippy::too_many_arguments)]
fn run(
    t: &mut [f64],
    m: usize,
    w: usize,
    basis: &mut [usize],
    cost: &[f64],
    ncols: usize,
    pivots: &mut usize,
    max_pivots: usize,
) -> Option<()> {
    let bland_after = max_pivots / 2;
    let mut in_basis = vec![false; ncols.max(basis.iter().copied().max().map_or(0, |b| b + 1))];
    for &b in basis.iter() {
        in_basis[b] = true;
    }
    let mut rc = vec![0.0f64; ncols];
    let mut nz: Vec<usize> = Vec::with_capacity(w);
    loop {
        // Reduced costs: c_j - c_B B^-1 A_j, each column summed over the
        // rows in order.
        rc.copy_from_slice(&cost[..ncols]);
        for i in 0..m {
            let cb = cost[basis[i]];
            if cb != 0.0 && cb.is_finite() {
                let row = &t[i * w..i * w + ncols];
                for (x, &a) in rc.iter_mut().zip(row) {
                    *x -= cb * a;
                }
            }
        }
        let mut enter = None;
        let mut best = -1e-7;
        for j in 0..ncols {
            if in_basis[j] {
                continue;
            }
            if rc[j] < best {
                enter = Some(j);
                if *pivots >= bland_after {
                    break;
                }
                best = rc[j];
            }
        }
        let Some(j) = enter else { return Some(()) };
        let mut leave = None;
        let mut ratio = f64::INFINITY;
        for i in 0..m {
            let a = t[i * w + j];
            if a > EPS {
                let r = t[i * w + w - 1] / a;
                if r < ratio - 1e-12 || (r <= ratio + 1e-12 && leave.is_some_and(|l: usize| basis[i] < basis[l])) {
                    ratio = r;
                    leave = Some(i);
                }
            }
        }
        // Unbounded cannot happen: costs are non-negative.
        let i = leave?;
        pivot(t, m, w, i, j, ncols, &mut nz);
        in_basis[basis[i]] = false;
        basis[i] = j;
        in_basis[j] = true;
        *pivots += 1;
        if *pivots > max_pivots {
            return None;
        }
    }
}
