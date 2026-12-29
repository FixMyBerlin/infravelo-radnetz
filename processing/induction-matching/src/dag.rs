//! Kürzeste Wege: Kreis einer Fläche mit ihrer Umlaufzahl und Weg zwischen zwei Polen (Ketten, Kreuzungen), je Dijkstra; dazu die
//! Kreiskoordinate θ (harmonisch, mit Ankern).

use faer::linalg::solvers::Solve;
use faer::sparse::{SparseColMat, Triplet};
use faer::{Mat, Side};
use std::cmp::Ordering;
use std::collections::BinaryHeap;

/// Bogen: von, nach, Leiter, Umlaufzahl (Kreuzungen mit dem Strahl vom Profilpunkt, nur Flächen), längs a -> b, Kosten
#[derive(Clone, Copy)]
pub(crate) struct Bogen {
    pub von: usize,
    pub nach: usize,
    pub j: usize,
    pub kr: i32,
    pub ab: bool,
    pub kosten: f64,
}

#[derive(PartialEq)]
pub(crate) struct E(pub f64, pub usize);
impl Eq for E {}
impl PartialOrd for E {
    fn partial_cmp(&self, o: &Self) -> Option<Ordering> {
        Some(self.cmp(o))
    }
}
impl Ord for E {
    fn cmp(&self, o: &Self) -> Ordering {
        o.0.partial_cmp(&self.0).unwrap_or(Ordering::Equal).then(o.1.cmp(&self.1))
    }
}

/// Zahl der Nahtbögen (günstigste zuerst), von denen aus der Kreis gesucht wird
const N_NAHT: usize = 1000;

/// Günstigster Kreis mit Umlaufzahl s_poly. Ergebnis: Bogenindizes in Fahrtrichtung, beginnend mit dem Nahtbogen
pub(crate) fn kreis(n: usize, boegen: &[Bogen], s_poly: i32) -> Option<Vec<usize>> {
    const NW: usize = 7;
    const OFF: i32 = 3;
    let mut adj: Vec<Vec<usize>> = vec![vec![]; n];
    for (bi, b) in boegen.iter().enumerate() {
        adj[b.von].push(bi);
    }
    let mut naht: Vec<usize> = (0..boegen.len()).filter(|&bi| boegen[bi].kr == s_poly).collect();
    naht.sort_by(|a, b| boegen[*a].kosten.total_cmp(&boegen[*b].kosten).then(a.cmp(b)));
    naht.truncate(N_NAHT);
    let mut best: Option<(f64, Vec<usize>)> = None;
    for &b0 in &naht {
        let Bogen { von: u0, nach: v0, j: j0, kr: w0, kosten: c0, .. } = boegen[b0];
        let ns = n * NW;
        let mut dist = vec![f64::INFINITY; ns];
        let mut vorg = vec![(usize::MAX, usize::MAX); ns];
        let mut h = BinaryHeap::new();
        if w0 < -OFF || w0 > OFF {
            continue;
        }
        // Kosten sind >= 0 und die Nahtbögen aufsteigend: ab hier kann kein Kreis mehr günstiger werden
        let zu_teuer = |c: f64| best.as_ref().is_some_and(|b| c + c0 >= b.0);
        if zu_teuer(0.0) {
            break;
        }
        let s0 = v0 * NW + (w0 + OFF) as usize;
        let ziel = u0 * NW + (s_poly + OFF) as usize;
        let mut ende = None;
        dist[s0] = 0.0;
        h.push(E(0.0, s0));
        while let Some(E(du, x)) = h.pop() {
            if du > dist[x] {
                continue;
            }
            if zu_teuer(du) {
                break;
            }
            if x == ziel {
                ende = Some(x);
                break;
            }
            let (u, wu) = (x / NW, (x % NW) as i32 - OFF);
            for &bi in &adj[u] {
                let b = &boegen[bi];
                let wv = wu + b.kr;
                if b.j == j0 || wv < -OFF || wv > OFF {
                    continue;
                }
                let y = b.nach * NW + (wv + OFF) as usize;
                let cy = du + b.kosten;
                if cy < dist[y] {
                    dist[y] = cy;
                    vorg[y] = (x, bi);
                    h.push(E(cy, y));
                }
            }
        }
        let Some(ziel) = ende else { continue };
        let tot = dist[ziel] + c0;
        if best.as_ref().is_none_or(|b| tot < b.0) {
            let mut seq = vec![];
            let mut x = ziel;
            while vorg[x].0 != usize::MAX && seq.len() < ns + 2 {
                seq.push(vorg[x].1);
                x = vorg[x].0;
            }
            seq.reverse();
            let mut r = vec![b0];
            r.extend(seq);
            best = Some((tot, r));
        }
    }
    best.map(|b| b.1)
}

/// Kreiskoordinate θ (harmonisch): lineares Netz (Leitwerte g) mit Sprung eps je Leiter (Naht: Kreuzungen mit dem
/// Strahl / Umlaufzahl, Summe über den Umlauf 1) und Ankern (Knoten, Gewicht w, Ziel t): Minimum von
/// Σ g (φa − φb + eps)² + Σ w (φ − t)² (dünne Cholesky). Zuwachs längs Leiter a -> b δ = φa − φb + eps, θ(Knoten) = −φ mod 1.
pub(crate) fn theta_anker(n: usize, ia: &[usize], ib: &[usize], g: &[f64], eps: &[f64], anker: &[(usize, f64, f64)]) -> Option<Vec<f64>> {
    let m = g.len();
    let g_mittel = g.iter().sum::<f64>() / (m.max(1)) as f64;
    let mut diag = vec![1e-7 * g_mittel; n];
    let mut rhs = vec![0.0; n];
    let mut tr: Vec<Triplet<usize, usize, f64>> = Vec::with_capacity(m + n);
    for j in 0..m {
        let (a, b) = (ia[j], ib[j]);
        if a == b || !(g[j] > 0.0) {
            continue;
        }
        diag[a] += g[j];
        diag[b] += g[j];
        rhs[a] -= g[j] * eps[j];
        rhs[b] += g[j] * eps[j];
        let (r, c) = if a > b { (a, b) } else { (b, a) };
        tr.push(Triplet { row: r, col: c, val: -g[j] });
    }
    for &(v, w, t) in anker {
        if v < n && w > 0.0 {
            diag[v] += w;
            rhs[v] += w * t;
        }
    }
    for (i, &dv) in diag.iter().enumerate() {
        tr.push(Triplet { row: i, col: i, val: dv });
    }
    let mat = SparseColMat::<usize, f64>::try_new_from_triplets(n, n, &tr).ok()?;
    let llt = mat.sp_cholesky(Side::Lower).ok()?;
    let mut x = Mat::<f64>::from_fn(n, 1, |i, _| rhs[i]);
    llt.solve_in_place(x.as_mut());
    let v: Vec<f64> = (0..n).map(|i| x[(i, 0)]).collect();
    if v.iter().all(|x| x.is_finite()) { Some(v) } else { None }
}

/// Günstigster Weg s -> t. Ergebnis: Bogenindizes in Fahrtrichtung; None ohne Weg
pub(crate) fn weg(n: usize, boegen: &[Bogen], s: usize, t: usize) -> Option<Vec<usize>> {
    let mut adj: Vec<Vec<usize>> = vec![vec![]; n];
    for (bi, b) in boegen.iter().enumerate() {
        adj[b.von].push(bi);
    }
    let mut dist = vec![f64::INFINITY; n];
    let mut vorg = vec![(usize::MAX, usize::MAX); n];
    let mut ende = None;
    let mut h = BinaryHeap::new();
    dist[s] = 0.0;
    h.push(E(0.0, s));
    while let Some(E(du, x)) = h.pop() {
        if du > dist[x] {
            continue;
        }
        if x == t {
            ende = Some(x);
            break;
        }
        for &bi in &adj[x] {
            let b = &boegen[bi];
            let (y, cy) = (b.nach, du + b.kosten);
            if cy < dist[y] {
                dist[y] = cy;
                vorg[y] = (x, bi);
                h.push(E(cy, y));
            }
        }
    }
    let mut x = ende?;
    let mut seq = vec![];
    while x != s && seq.len() <= n {
        let (u, bi) = vorg[x];
        if u == usize::MAX {
            return None;
        }
        seq.push(bi);
        x = u;
    }
    seq.reverse();
    Some(seq)
}
