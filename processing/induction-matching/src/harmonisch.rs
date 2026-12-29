//! Harmonisches θ: Lage längs der RVN-Linie, harmonisch auf dem Leiternetz (Leitwert 1/Länge) mit der Linie als Rand. Flächen: θ =
//! Ringmeter / Umfang auf der Linie, Naht am Strahl vom Profilpunkt (Sprung 1 bei Ringmeter 0); Fenster und Knoten: θ = Station /
//! Länge auf einer eigenen θ-Kette längs der Linie. Knoten bis 1 m von der Linie sind fest.

use crate::geo::*;
use crate::netz::Leiter;
use std::sync::atomic::{AtomicUsize, Ordering::Relaxed};

/// Flächen mit harmonischem θ, Flächen ohne Lösung (kein θ), verankerte Knoten (Flächen), Fenster, Fenster mit
/// Rückfall, Knoten der θ-Ketten (Fenster), Stiche der θ-Ketten
pub(crate) static HARM_ZAEHLER: [AtomicUsize; 7] = [
    AtomicUsize::new(0),
    AtomicUsize::new(0),
    AtomicUsize::new(0),
    AtomicUsize::new(0),
    AtomicUsize::new(0),
    AtomicUsize::new(0),
    AtomicUsize::new(0),
];

/// Abstand, bis zu dem ein Knoten auf der Linie liegt und fest ist (m)
const HART_D: f64 = 1.0;

/// Kreuzungen des Segments a -> b mit dem Strahl von q nach +x (Vorzeichen wie `kreuz`)
fn kreuz_seg(a: P2, b: P2, q: P2) -> i32 {
    if (a[1] > q[1]) != (b[1] > q[1]) {
        let x = a[0] + (q[1] - a[1]) / (b[1] - a[1]) * (b[0] - a[0]);
        if x > q[0] {
            return if b[1] > a[1] { 1 } else { -1 };
        }
    }
    0
}

/// Fläche: Knotenpotential φ (θ = −φ mod 1, Zuwachs längs a -> b φa − φb + eps wie `dag::theta_anker`). Knotenlage aus
/// den Leiterenden (c[0] an ia, c[last] an ib). Ziel je Knoten mit Projektion R auf den Umlauf (Ringmeter s, Umfang U):
/// φ* = −s / U + (Kreuzungen des Umlaufs bis R + Kreuzungen R -> Knoten) / s_poly, so ist θ auf der Linie s / U mod 1 und der
/// Zuwachs längs jedes Leiters zwischen zwei Ankern ihr Ringmeterabstand / U. None = kein Anker oder Löser ohne Ergebnis.
#[allow(clippy::too_many_arguments)]
pub(crate) fn flaeche_phi<'c>(
    n: usize,
    ia: &[usize],
    ib: &[usize],
    c: &dyn Fn(usize) -> &'c [P2],
    len: &dyn Fn(usize) -> f64,
    eps: &[f64],
    poly: &[P2],
    pq: P2,
    s_poly: i32,
) -> Option<Vec<f64>> {
    let m = ia.len();
    if poly.len() < 3 || s_poly == 0 || eps.len() != m {
        return None;
    }
    let ri = RingIdx::new(poly);
    let u = ri.umfang;
    if u < 1.0 {
        return None;
    }
    // Kreuzungen des Umlaufs vor Segment i
    let mut kc = vec![0i32; poly.len()];
    for i in 1..poly.len() {
        kc[i] = kc[i - 1] + kreuz_seg(poly[i - 1], poly[i], pq);
    }
    let mut xy: Vec<Option<P2>> = vec![None; n];
    for j in 0..m {
        let cj = c(j);
        if cj.is_empty() {
            continue;
        }
        if xy[ia[j]].is_none() {
            xy[ia[j]] = Some(cj[0]);
        }
        if xy[ib[j]].is_none() {
            xy[ib[j]] = Some(cj[cj.len() - 1]);
        }
    }
    let g: Vec<f64> = (0..m).map(|j| 1.0 / len(j).max(0.1)).collect();
    let g_max = g.iter().copied().fold(0.0f64, f64::max).max(1e-12);
    let w_hart = 1e6 * g_max;
    let sp = s_poly as f64;
    let mut anker: Vec<(usize, f64, f64)> = vec![];
    for (v, q) in xy.iter().enumerate() {
        let Some(q) = *q else { continue };
        let (s, d, si, t) = ri.naechst(q);
        if d > HART_D || !d.is_finite() {
            continue;
        }
        let (a, b) = (poly[si], poly[si + 1]);
        let r = [a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1])];
        let cr = kc[si] + kreuz_seg(a, r, pq) + kreuz_seg(r, q, pq);
        anker.push((v, w_hart, -s / u + cr as f64 / sp));
    }
    if anker.is_empty() {
        HARM_ZAEHLER[1].fetch_add(1, Relaxed);
        return None;
    }
    let phi = crate::dag::theta_anker(n, ia, ib, &g, eps, &anker);
    if phi.is_some() {
        HARM_ZAEHLER[0].fetch_add(1, Relaxed);
        HARM_ZAEHLER[2].fetch_add(anker.len(), Relaxed);
    } else {
        HARM_ZAEHLER[1].fetch_add(1, Relaxed);
    }
    phi
}

/// Zuwachs des θ je Leiter in Richtung a -> b samt Naht, φa − φb + ε. Längs eines geschlossenen
/// Umlaufs hebt sich φ auf, die Summe ist seine Umlaufzahl um den Profilpunkt, bezogen auf die des Flächenumlaufs
pub(crate) fn zuwachs(phi: &[f64], naht: &[f64], ia: &[usize], ib: &[usize]) -> Vec<f64> {
    (0..ia.len()).map(|j| phi[ia[j]] - phi[ib[j]] + naht[j]).collect()
}

/// Fenster: θ je Knoten (0 an Pol 0, 1 an Pol 1). Eigene θ-Kette längs der Fensterlinie g12 (Stücke <= 10 m, Knoten hinter
/// n, Ziel Station / L, Leitwert 1/Länge), Stich (Leitwert 1/Länge, mindestens 0,5 m) von jeder Kreuzung (`kreuzung`, Grad
/// != 2 im ganzen Netz) zum nächsten Kettenknoten bis `band`; Kettenknoten und Knoten bis 1 m von g12 fest. Leiter 0..len_j.len() mit Leitwert 1/Länge (reale und Stütze).
#[allow(clippy::too_many_arguments)]
pub(crate) fn fenster_theta(
    n: usize,
    ia: &[usize],
    ib: &[usize],
    len_j: &dyn Fn(usize) -> f64,
    m0: usize,
    g12: &[P2],
    xy: &[Option<P2>],
    kreuzung: &[bool],
    band: f64,
) -> Option<Vec<f64>> {
    if n < 2 || g12.len() < 2 || xy.len() != n || kreuzung.len() != n {
        HARM_ZAEHLER[4].fetch_add(1, Relaxed);
        return None;
    }
    let cum = kum(g12);
    let ll = cum.last().copied().unwrap_or(0.0);
    if ll < 1.0 {
        HARM_ZAEHLER[4].fetch_add(1, Relaxed);
        return None;
    }
    let (mut a_, mut b_, mut g): (Vec<usize>, Vec<usize>, Vec<f64>) = (vec![], vec![], vec![]);
    for j in 0..m0 {
        a_.push(ia[j]);
        b_.push(ib[j]);
        g.push(1.0 / len_j(j).max(0.1));
    }
    // θ-Kette
    let nseg = ((ll / 10.0).ceil() as usize).max(1);
    let (xs, ys): (Vec<f64>, Vec<f64>) = (g12.iter().map(|q| q[0]).collect(), g12.iter().map(|q| q[1]).collect());
    let kette: Vec<(P2, f64)> = (0..=nseg)
        .map(|i| {
            let s = i as f64 * ll / nseg as f64;
            ([interp(s, &cum, &xs), interp(s, &cum, &ys)], s)
        })
        .collect();
    let nk = n + kette.len();
    for i in 1..kette.len() {
        a_.push(n + i - 1);
        b_.push(n + i);
        g.push(1.0 / (kette[i].1 - kette[i - 1].1).max(0.5));
    }
    let mut n_stich = 0usize;
    for v in 2..n {
        if !kreuzung[v] {
            continue;
        }
        let Some(q) = xy[v] else { continue };
        let best = kette
            .iter()
            .enumerate()
            .map(|(i, &(x, _))| (hyp(q, x), i))
            .min_by(|u, w| u.0.partial_cmp(&w.0).unwrap().then(u.1.cmp(&w.1)));
        if let Some((d, i)) = best {
            if d > band {
                continue;
            }
            a_.push(v);
            b_.push(n + i);
            g.push(1.0 / d.max(0.5));
            n_stich += 1;
        }
    }
    let g_max = g.iter().copied().fold(0.0f64, f64::max).max(1e-12);
    let w_hart = 1e6 * g_max;
    let mut anker: Vec<(usize, f64, f64)> = vec![(0, w_hart, 0.0), (1, w_hart, 1.0)];
    for (i, &(_, s)) in kette.iter().enumerate() {
        anker.push((n + i, w_hart, (s / ll).clamp(0.0, 1.0)));
    }
    for (v, q) in xy.iter().enumerate().skip(2) {
        let Some(q) = *q else { continue };
        let (s, d, _) = proj(q, g12, &cum);
        if d <= HART_D {
            anker.push((v, w_hart, (s / ll).clamp(0.0, 1.0)));
        }
    }
    let eps = vec![0.0; g.len()];
    match crate::dag::theta_anker(nk, &a_, &b_, &g, &eps, &anker) {
        Some(x) => {
            HARM_ZAEHLER[3].fetch_add(1, Relaxed);
            HARM_ZAEHLER[5].fetch_add(kette.len(), Relaxed);
            HARM_ZAEHLER[6].fetch_add(n_stich, Relaxed);
            Some(x[..n].iter().map(|t| t.clamp(0.0, 1.0)).collect())
        }
        None => {
            HARM_ZAEHLER[4].fetch_add(1, Relaxed);
            None
        }
    }
}

/// Profilpunkt einer Fläche: Rasterpunkt (24 × 24) im Umlauf mit dem größten Abstand zum Rand (Abstand, Punkt)
pub(crate) fn profilpunkt(poly: &[P2]) -> Option<(f64, P2)> {
    let mut bbp = [f64::INFINITY, f64::INFINITY, f64::NEG_INFINITY, f64::NEG_INFINITY];
    for q in poly {
        bbp = [bbp[0].min(q[0]), bbp[1].min(q[1]), bbp[2].max(q[0]), bbp[3].max(q[1])];
    }
    let innen_p = |q: P2| -> bool {
        let mut c = false;
        for w in poly.windows(2) {
            if (w[0][1] > q[1]) != (w[1][1] > q[1]) {
                let x = w[0][0] + (q[1] - w[0][1]) / (w[1][1] - w[0][1]) * (w[1][0] - w[0][0]);
                if x > q[0] {
                    c = !c;
                }
            }
        }
        c
    };
    let seg_d = |q: P2, a: P2, b: P2| -> f64 {
        let (abx, aby) = (b[0] - a[0], b[1] - a[1]);
        let l2 = (abx * abx + aby * aby).max(1e-12);
        let t = (((q[0] - a[0]) * abx + (q[1] - a[1]) * aby) / l2).clamp(0.0, 1.0);
        (q[0] - a[0] - t * abx).hypot(q[1] - a[1] - t * aby)
    };
    let rand_d = |q: P2| -> f64 { poly.windows(2).map(|w| seg_d(q, w[0], w[1])).fold(f64::INFINITY, f64::min) };
    let mut pz: Option<(f64, P2)> = None;
    let ng = 24;
    for gx in 0..ng {
        for gy in 0..ng {
            let q = [
                bbp[0] + (gx as f64 + 0.5) / ng as f64 * (bbp[2] - bbp[0]),
                bbp[1] + (gy as f64 + 0.5) / ng as f64 * (bbp[3] - bbp[1]),
            ];
            if innen_p(q) {
                let d = rand_d(q);
                if pz.map(|b| d > b.0).unwrap_or(true) {
                    pz = Some((d, q));
                }
            }
        }
    }
    pz
}

/// Kreuzungen einer Linie mit dem Strahl von q nach +x (Vorzeichen nach Laufrichtung)
pub(crate) fn kreuzungen(c: &[P2], q: P2) -> i32 {
    let mut s_ = 0;
    for w in c.windows(2) {
        if (w[0][1] > q[1]) != (w[1][1] > q[1]) {
            let x = w[0][0] + (q[1] - w[0][1]) / (w[1][1] - w[0][1]) * (w[1][0] - w[0][0]);
            if x > q[0] {
                s_ += if w[1][1] > w[0][1] { 1 } else { -1 };
            }
        }
    }
    s_
}

/// Harmonisches θ einer Fläche, nur aus der Geometrie: Knotenpotential φ und Naht ε je Leiter am Strahl vom
/// Profilpunkt. Außen None: kein Profilpunkt oder Umlaufzahl 0; innen None: kein Anker oder Löser ohne Ergebnis
pub(crate) type FlHarm = (Option<Vec<f64>>, Vec<f64>);
pub(crate) fn flaeche_harm(n: usize, m: usize, lcs: &[&Leiter], ia: &[usize], ib: &[usize], poly: &[P2]) -> Option<FlHarm> {
    let (_, pq) = profilpunkt(poly)?;
    let s_poly = kreuzungen(poly, pq);
    if s_poly == 0 {
        return None;
    }
    let eps: Vec<f64> = (0..m).map(|j| kreuzungen(&lcs[j].c, pq) as f64 / s_poly as f64).collect();
    let cf = |j: usize| -> &[P2] { &lcs[j].c[..] };
    let lf = |j: usize| -> f64 { lcs[j].len };
    let phi = flaeche_phi(n, ia, ib, &cf, &lf, &eps, poly, pq, s_poly);
    Some((phi, eps))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn leiter(a: usize, b: usize, c: &[P2]) -> Leiter {
        Leiter {
            kante: 1,
            a,
            b,
            c: c.to_vec(),
            len: *kum(c).last().unwrap(),
            beide: true,
            routing: true, schild: [false; 2], nebenweg: false, ohne_zugang: false,
            f_hin: String::new(),
            f_rueck: String::new(),
        }
    }

    /// Quadrat 100 m im Uhrzeigersinn (Knoten 0..3), Seite 0 -> 1 doppelt, innerer Ring 20 m um die Mitte
    /// (Knoten 4..7, ein Verbinder 0 -> 4), kleiner Umlauf 0 -> 8 -> 9 neben der Mitte
    fn netz() -> (Vec<P2>, Vec<Leiter>) {
        let q: [P2; 10] = [
            [0.0, 0.0], [0.0, 100.0], [100.0, 100.0], [100.0, 0.0],
            [40.0, 40.0], [40.0, 60.0], [60.0, 60.0], [60.0, 40.0],
            [20.0, 10.0], [10.0, 20.0],
        ];
        let k = |a: usize, b: usize| leiter(a, b, &[q[a], q[b]]);
        let ls = vec![
            k(0, 1), k(1, 2), k(3, 2), k(3, 0),
            leiter(0, 1, &[q[0], [5.0, 50.0], q[1]]),
            k(4, 5), k(5, 6), k(6, 7), k(7, 4),
            k(0, 4),
            k(0, 8), k(8, 9), k(9, 0),
        ];
        (vec![q[0], q[1], q[2], q[3], q[0]], ls)
    }

    fn felder() -> (Vec<f64>, Vec<f64>) {
        let (poly, ls) = netz();
        let lcs: Vec<&Leiter> = ls.iter().collect();
        let (ia, ib): (Vec<usize>, Vec<usize>) = (ls.iter().map(|l| l.a).collect(), ls.iter().map(|l| l.b).collect());
        let (phi, naht) = flaeche_harm(10, ls.len(), &lcs, &ia, &ib, &poly).unwrap();
        (zuwachs(&phi.unwrap(), &naht, &ia, &ib), naht)
    }

    /// Summe der Zuwächse längs eines Umlaufs (Leiter, längs a -> b) = seine Umlaufzahl um den Profilpunkt
    #[test]
    fn summe_ist_umlaufzahl() {
        let (eps, naht) = felder();
        let umlauf = |e: &[f64], z: &[(usize, bool)]| z.iter().map(|&(j, ab)| if ab { e[j] } else { -e[j] }).sum::<f64>();
        let aussen = [(0, true), (1, true), (2, false), (3, true)];
        let zurueck = [(3, false), (2, true), (1, false), (0, false)];
        let innen = [(5, true), (6, true), (7, true), (8, true)];
        let faelle: [(&[(usize, bool)], f64); 6] = [
            (&aussen, 1.0),
            (&zurueck, -1.0),
            (&innen, 1.0),
            // zwischen den beiden Leitern der Seite, neben der Mitte: 0
            (&[(0, true), (4, false)], 0.0),
            (&[(10, true), (11, true), (12, true)], 0.0),
            // einmal außen, einmal innen: 2
            (&[(0, true), (1, true), (2, false), (3, true), (9, true), (5, true), (6, true), (7, true), (8, true), (9, false)], 2.0),
        ];
        for (z, soll) in faelle {
            assert!((umlauf(&eps, z) - soll).abs() < 1e-9, "θ {:?}", z);
            assert!((umlauf(&naht, z) - soll).abs() < 1e-9, "Naht {:?}", z);
        }
        // Zuwachs längs der Linie = Meter / Umfang (Rand hart)
        for (j, soll) in [(0, 0.25), (1, 0.25), (2, -0.25), (3, 0.25)] {
            assert!((eps[j] - soll).abs() < 1e-4, "{} {}", j, eps[j]);
        }
    }
}
