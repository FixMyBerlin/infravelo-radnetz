//! Komponente Induktions-Löser, Kern: Knotenanalyse mit Serien-EMK und Dioden (dünne Cholesky, dichter Rückfall),
//! Ergebnis einer Fläche.

use faer::linalg::solvers::Solve;
use faer::sparse::{SparseColMat, Triplet};
use faer::{Mat, Side};
use std::collections::HashMap;

/// Knotenanalyse mit Serien-EMK und Dioden: I_j = g_j (V_a - V_b + eps_j); g je Stromrichtung (g_hin, g_rueck)
pub(crate) fn loese_netz(n: usize, ia: &[usize], ib: &[usize], eps: &[f64], g_hin: &[f64], g_rueck: &[f64]) -> Result<(Vec<f64>, usize), String> {
    loese_netz_v(n, ia, ib, eps, g_hin, g_rueck).map(|(s, i, _)| (s, i))
}

/// wie loese_netz, zusätzlich die Knotenpotentiale der letzten Iteration
pub(crate) fn loese_netz_v(n: usize, ia: &[usize], ib: &[usize], eps: &[f64], g_hin: &[f64], g_rueck: &[f64]) -> Result<(Vec<f64>, usize, Vec<f64>), String> {
    let m = ia.len();
    let g_mittel = g_hin.iter().sum::<f64>() / m.max(1) as f64;
    let mut g = g_hin.to_vec();
    let mut strom = vec![0.0; m];
    let mut its = 0;
    let mut pot = vec![0.0; n];
    for it in 0..12 {
        its = it + 1;
        let mut diag = vec![1e-7 * g_mittel; n];
        let mut tr: Vec<Triplet<usize, usize, f64>> = Vec::with_capacity(m + n);
        let mut rhs = vec![0.0; n];
        for j in 0..m {
            let (a, b) = (ia[j], ib[j]);
            if a == b {
                continue;
            }
            diag[a] += g[j];
            diag[b] += g[j];
            let (r, c) = if a > b { (a, b) } else { (b, a) };
            tr.push(Triplet { row: r, col: c, val: -g[j] });
            rhs[a] -= g[j] * eps[j];
            rhs[b] += g[j] * eps[j];
        }
        for (i, &dv) in diag.iter().enumerate() {
            tr.push(Triplet { row: i, col: i, val: dv });
        }
        let mat = SparseColMat::<usize, f64>::try_new_from_triplets(n, n, &tr).map_err(|_| "Matrix".to_string())?;
        let mut x = Mat::<f64>::from_fn(n, 1, |i, _| rhs[i]);
        // Schritt 75: faer-AMD stürzt bei manchen Netzen ab (Index außerhalb) -> dichte Cholesky-Zerlegung als Rückfall
        let duenn = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| -> Result<Mat<f64>, String> {
            let llt = mat.sp_cholesky(Side::Lower).map_err(|_| "Cholesky".to_string())?;
            let mut y = x.clone();
            llt.solve_in_place(y.as_mut());
            Ok(y)
        }));
        match duenn {
            Ok(Ok(y)) => x = y,
            Ok(Err(e)) => return Err(e),
            Err(_) => {
                if n > 5000 {
                    return Err("Cholesky (Absturz, Netz zu groß für dicht)".to_string());
                }
                let dicht = mat.to_dense();
                let llt = dicht.llt(Side::Lower).map_err(|_| "Cholesky dicht".to_string())?;
                x = llt.solve(&x);
            }
        }
        for j in 0..m {
            strom[j] = g[j] * (x[(ia[j], 0)] - x[(ib[j], 0)] + eps[j]);
        }
        for i in 0..n {
            pot[i] = x[(i, 0)];
        }
        let neu: Vec<f64> = (0..m).map(|j| if strom[j] >= 0.0 { g_hin[j] } else { g_rueck[j] }).collect();
        if neu == g {
            break;
        }
        g = neu;
    }
    Ok((strom, its, pot))
}

pub(crate) struct FlErg {
    pub(crate) fi: usize,
    pub(crate) flaeche: f64,
    pub(crate) umfang: f64,
    pub(crate) n_knoten: usize,
    pub(crate) n_leiter: usize,
    pub(crate) engpass: f64,
    pub(crate) imax: f64,
    pub(crate) its: usize,
    pub(crate) zeit: f64,
    /// je Halbkante: Liste (Leiter-Index global, Strom > 0 = a->b) in Umlaufreihenfolge, Läufe
    pub(crate) zu: HashMap<usize, (Vec<(usize, bool)>, usize)>,
    /// Lesart des Wegs je Halbkante (Diagnose): profil, kreis, zelle
    pub(crate) zu_art: HashMap<usize, &'static str>,
    /// je Halbkante und Bin: Vorwärtsstrom je Form (Lesart wie der Standard)
    pub(crate) je: HashMap<usize, Vec<HashMap<String, f64>>>,
    /// je Halbkante: Vorwärtsstrom je Leiter (max über die Abtastpunkte) und Stromrichtung (hin = a -> b)
    pub(crate) vk: HashMap<usize, HashMap<usize, (bool, f64)>>,
    pub(crate) ecken_m: f64,
    pub(crate) fehler: Option<String>,
    pub(crate) aussen: bool,
    /// Richtungen mit Abschnitt aus dem Flächenumlauf / mit eigener Suche
    pub(crate) umlauf_n: (usize, usize),
    /// Flächenstrom je realem Leiter (global, vorzeichenbehaftet a -> b) und virtuelle Leiter (a, b, Strom a -> b, Länge)
    pub(crate) fluss: Vec<(usize, f64)>,
    pub(crate) fluss_virt: Vec<(usize, usize, f64, f64)>,
    /// Schritt 57: Alternativen je Halbkante (Halbkante, Rang, Gewicht, Anteil, Leiter)
    pub(crate) alt: Vec<(usize, usize, f64, f64, Vec<(usize, bool)>)>,
}
