//! Komponente Induktions-Löser, Flächen: geschlossene Umläufe mit Induktion aus der Windungszahl.

use crate::geo::*;
use crate::induktion::*;
use crate::kontext::*;
use crate::netz::Leiter;
use faer::linalg::solvers::Solve;
use faer::sparse::{SparseColMat, Triplet};
use faer::{Mat, Side};
use std::collections::{HashMap, HashSet};
use std::time::Instant;

/// Induktion einer Teilfläche fi (Kreis ohne Brücken bzw. Stück der Außenfläche): Teilnetz im Band, EMF aus der
/// Windungszahl, Stützleiter, Dioden; Lesart über lesart::lies_flaeche
pub(crate) fn loese_flaeche(k: &Kontext, halb: &Halb, fi: usize, teil: &crate::topo::Teil) -> FlErg {
    let p = k.p;
    let bruecke = &k.tp.bruecke;
    let lin = &k.tp.lin;
    let dart_geom = |d: usize| -> Vec<P2> { k.tp.dart_geom(d) };
    let richtung = |d: usize| -> Option<(i64, i32)> { k.tp.richtung(d) };
    let netz = k.netz;
    let leiter = &k.netz.leiter;
    let mit_rid = &k.netz.mit_rid;
    let kn_xy = &k.netz.kn_xy;
    let zelle = k.netz.zelle;
    let band = k.p.band;
    let stuetz_z = k.stuetz_z;
    let tf = Instant::now();
    let zyk = &teil.darts;
    let mut poly: Vec<P2> = vec![];
    for &d in zyk.iter() {
        let g = dart_geom(d);
        if let Some(l) = poly.last() {
            if hyp(*l, g[0]) < 1e-9 {
                poly.extend_from_slice(&g[1..]);
                continue;
            }
        }
        poly.extend_from_slice(&g);
    }
    if let Some(sl) = &teil.schluss {
        poly.extend_from_slice(&sl[1..]);
    }
    if hyp(poly[0], *poly.last().unwrap()) > 1e-9 {
        poly.push(poly[0]);
    }
    let mut fl = 0.0;
    for w in poly.windows(2) {
        fl += w[0][0] * w[1][1] - w[1][0] * w[0][1];
    }
    fl *= 0.5;
    let umfang: f64 = zyk.iter().map(|&d| *kum(&lin[d / 2].c).last().unwrap()).sum();
    let mut e = FlErg {
        fi,
        flaeche: fl,
        umfang,
        n_knoten: 0,
        n_leiter: 0,
        engpass: 0.0,
        imax: 0.0,
        its: 0,
        zeit: 0.0,
        zu: HashMap::new(),
        zu_art: HashMap::new(),
        je: HashMap::new(),
        vk: HashMap::new(),
        ecken_m: 0.0,
        fehler: None,
        aussen: teil.aussen,
        umlauf_n: (0, 0),
        fluss: vec![],
        fluss_virt: vec![],
        alt: vec![],
    };
    if fl.abs() < 1.0 {
        e.fehler = Some("ohne Fläche".into());
        return e;
    }
    // Band: Leiter mit einem Abtastpunkt <= band vom Umlauf
    let mut kand: HashSet<u32> = HashSet::new();
    for w in poly.windows(2) {
        let (x0, x1) = (w[0][0].min(w[1][0]) - band, w[0][0].max(w[1][0]) + band);
        let (y0, y1) = (w[0][1].min(w[1][1]) - band, w[0][1].max(w[1][1]) + band);
        netz.sammle(x0, y0, x1, y1, &mut kand);
    }
    // Segmentgitter des Umlaufs für Abstandsprüfung
    let mut sg: HashMap<(i64, i64), Vec<usize>> = HashMap::new();
    for (j, w) in poly.windows(2).enumerate() {
        let (x0, x1) = (w[0][0].min(w[1][0]) - band, w[0][0].max(w[1][0]) + band);
        let (y0, y1) = (w[0][1].min(w[1][1]) - band, w[0][1].max(w[1][1]) + band);
        for gx in (x0 / zelle).floor() as i64..=(x1 / zelle).floor() as i64 {
            for gy in (y0 / zelle).floor() as i64..=(y1 / zelle).floor() as i64 {
                sg.entry((gx, gy)).or_default().push(j);
            }
        }
    }
    let nah = |q: P2| -> bool {
        if let Some(v) = sg.get(&((q[0] / zelle).floor() as i64, (q[1] / zelle).floor() as i64)) {
            for &j in v {
                if dist_seg(q, poly[j], poly[j + 1]) <= band {
                    return true;
                }
            }
        }
        false
    };
    let mut ls: Vec<usize> = kand
        .into_iter()
        .map(|k| k as usize)
        .filter(|&k| {
            let l = &leiter[k];
            l.c.iter().any(|&q| nah(q)) || abtasten(&l.c, 5.0).iter().any(|x| nah(x.0))
        })
        .collect();
    ls.sort_unstable();
    if ls.is_empty() {
        e.fehler = Some("kein Netz im Band".into());
        return e;
    }
    let mut lk: HashMap<usize, usize> = HashMap::new();
    for &k in &ls {
        for v in [leiter[k].a, leiter[k].b] {
            let n = lk.len();
            lk.entry(v).or_insert(n);
        }
    }
    let n = lk.len();
    let m0 = ls.len();
    // Stützleiter: je Halbkante der Fläche ein virtueller Leiter längs der RVN-Linie zwischen den nächsten
    // Bandknoten an ihren Enden, Widerstand Länge·stuetz; schließt den Umlauf über Netzlücken
    let mut virt: Vec<Leiter> = vec![];
    let mut virt_d: Vec<usize> = vec![];
    if p.stuetz > 0.0 {
        let ks = crate::netz::KnotenSuche::neu(kn_xy, lk.keys().copied(), zelle);
        let naechst = |q: P2| -> Option<usize> { ks.naechster(q, band) };
        for &d in zyk.iter() {
            let g = dart_geom(d);
            if let (Some(a), Some(b)) = (naechst(g[0]), naechst(*g.last().unwrap())) {
                if a == b {
                    continue;
                }
                let mut c = vec![kn_xy[a]];
                c.extend_from_slice(&g);
                c.push(kn_xy[b]);
                let len = (*kum(&c).last().unwrap()).max(0.5);
                virt_d.push(d);
                virt.push(Leiter {
                    kante: -1,
                    a,
                    b,
                    c,
                    len,
                    r_hin: len * p.stuetz,
                    r_rueck: Some(len * p.stuetz),
                    f_hin: "#stuetz".into(),
                    f_rueck: "#stuetz".into(),
                });
            }
        }
    }
    // Schlussleiter der Außenstücke: über den Rahmen zwischen den Bandknoten an den Stückenden
    if let Some(sl) = &teil.schluss {
        let mut best_a: Option<(f64, usize)> = None;
        let mut best_b: Option<(f64, usize)> = None;
        for &v in lk.keys() {
            let (da, db_) = (hyp(kn_xy[v], sl[0]), hyp(kn_xy[v], sl[sl.len() - 1]));
            if best_a.map(|b| da < b.0).unwrap_or(true) {
                best_a = Some((da, v));
            }
            if best_b.map(|b| db_ < b.0).unwrap_or(true) {
                best_b = Some((db_, v));
            }
        }
        if let (Some((_, a)), Some((_, b))) = (best_a, best_b) {
            if a != b {
                let mut c = vec![kn_xy[a]];
                c.extend_from_slice(sl);
                c.push(kn_xy[b]);
                let len = (*kum(&c).last().unwrap()).max(0.5);
                virt.push(Leiter {
                    kante: -2,
                    a,
                    b,
                    c,
                    len,
                    r_hin: len * 0.1,
                    r_rueck: Some(len * 0.1),
                    f_hin: "#rahmen".into(),
                    f_rueck: "#rahmen".into(),
                });
            }
        }
    }
    let lc = |j: usize| -> &Leiter {
        if j < m0 {
            &leiter[ls[j]]
        } else {
            &virt[j - m0]
        }
    };
    // reale Kante hinter einem Leiter und Stromrichtung relativ zu deren a -> b (virtuelle Leiter: keine)
    let m = m0 + virt.len();
    e.n_knoten = n;
    e.n_leiter = m0;
    // EMK: Senkrechten-Schnitte des Umlaufs, Eimer je 10 m in x
    // Dichte b = 1: rot A = w (Windungszahl des Umlaufs) treibt den Strom in Umlaufrichtung (Fläche rechts)
    let b_dichte = 1.0;
    let eimer = 10.0;
    let mut ex: HashMap<i64, Vec<usize>> = HashMap::new();
    for (j, w) in poly.windows(2).enumerate() {
        if (w[1][0] - w[0][0]).abs() < 1e-12 {
            continue;
        }
        let (x0, x1) = (w[0][0].min(w[1][0]), w[0][0].max(w[1][0]));
        for bx in (x0 / eimer).floor() as i64..=(x1 / eimer).floor() as i64 {
            ex.entry(bx).or_default().push(j);
        }
    }
    let s_fn = |q: P2| -> f64 {
        let mut s = 0.0;
        if let Some(v) = ex.get(&((q[0] / eimer).floor() as i64)) {
            for &j in v {
                let (a, b) = (poly[j], poly[j + 1]);
                let (x0, x1) = (a[0].min(b[0]), a[0].max(b[0]));
                // halboffen [x0, x1)
                if q[0] < x0 || q[0] >= x1 {
                    continue;
                }
                let t = (q[0] - a[0]) / (b[0] - a[0]);
                let yc = a[1] + t * (b[1] - a[1]);
                let sc = if b[0] < a[0] { 1.0 } else { -1.0 };
                s += sc * q[1].min(yc);
            }
        }
        s
    };
    // Halbstreifen der Linien dieser Fläche (ohne Brücken)
    let halbs: Vec<&(Vec<P2>, [f64; 4])> = zyk
        .iter()
        .filter(|&&d| !bruecke[d])
        .filter_map(|&d| halb[d / 2][d % 2].as_ref())
        .collect();
    let eps: Vec<f64> = (0..m)
        .map(|j| {
            let mut x = 0.0;
            for (q, dv) in abtasten(&lc(j).c, p.schritt) {
                let mut sv = b_dichte * s_fn(q);
                for (hp, hb) in &halbs {
                    sv -= b_dichte * s_poly(q, hp, hb);
                }
                x += -sv * dv[0];
            }
            x
        })
        .collect();
    let ia: Vec<usize> = (0..m).map(|j| lk[&lc(j).a]).collect();
    let ib: Vec<usize> = (0..m).map(|j| lk[&lc(j).b]).collect();
    let g_hin: Vec<f64> = (0..m).map(|j| 1.0 / lc(j).r_hin).collect();
    let g_rueck: Vec<f64> = (0..m)
        .map(|j| match lc(j).r_rueck {
            Some(r) => 1.0 / r,
            None => 1.0 / (lc(j).r_hin * p.diode),
        })
        .collect();
    let (mut g_hin, mut g_rueck) = (g_hin, g_rueck);
    {
        // Schritt 50: Leitwert = Typ/Länge · (1 + β·k̄), k̄ = längengewichteter Kern des Abstands zur Flächenschleife
        let r3 = 3.0 * p.kern_sigma;
        let abstand = |q: P2| -> f64 {
            let mut dmin = f64::INFINITY;
            if let Some(v) = sg.get(&((q[0] / zelle).floor() as i64, (q[1] / zelle).floor() as i64)) {
                for &jj in v {
                    dmin = dmin.min(dist_seg(q, poly[jj], poly[jj + 1]));
                }
            }
            dmin
        };
        for j in 0..m0 {
            if !mit_rid[ls[j]] {
                continue;
            }
            let f = netz.kern_faktor(ls[j], p.beleg_beta, r3, abstand);
            g_hin[j] *= f;
            g_rueck[j] *= f;
        }
    }
    let g_mittel = g_hin.iter().sum::<f64>() / m as f64;
    let mut g = g_hin.clone();
    let mut strom = vec![0.0; m];
    let mut its = 0;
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
            tr.push(Triplet {
                row: r,
                col: c,
                val: -g[j],
            });
            rhs[a] -= g[j] * eps[j];
            rhs[b] += g[j] * eps[j];
        }
        for (i, &dv) in diag.iter().enumerate() {
            tr.push(Triplet { row: i, col: i, val: dv });
        }
        let mat = match SparseColMat::<usize, f64>::try_new_from_triplets(n, n, &tr) {
            Ok(x) => x,
            Err(_) => {
                e.fehler = Some("Matrix".into());
                return e;
            }
        };
        let llt = match mat.sp_cholesky(Side::Lower) {
            Ok(x) => x,
            Err(_) => {
                e.fehler = Some("Cholesky".into());
                return e;
            }
        };
        let mut x = Mat::<f64>::from_fn(n, 1, |i, _| rhs[i]);
        llt.solve_in_place(x.as_mut());
        for j in 0..m {
            strom[j] = g[j] * (x[(ia[j], 0)] - x[(ib[j], 0)] + eps[j]);
        }
        let neu: Vec<f64> = (0..m).map(|j| if strom[j] >= 0.0 { g_hin[j] } else { g_rueck[j] }).collect();
        if neu == g {
            break;
        }
        g = neu;
    }
    e.its = its;
    e.imax = strom.iter().fold(0.0f64, |a, &b| a.max(b.abs()));
    {
        // Stützstrom je Richtung (Anteil am Höchststrom der Fläche)
        let mut sz = stuetz_z.lock().unwrap();
        for (t, &d) in virt_d.iter().enumerate() {
            let j = m0 + t;
            if j >= strom.len() || e.imax <= 0.0 {
                continue;
            }
            let dr = if strom[j] >= 0.0 { d } else { d ^ 1 };
            if let Some((rid, ri)) = richtung(dr) {
                sz.push(vec![
                    Some("flaeche".into()),
                    Some(rid.to_string()),
                    Some(ri.to_string()),
                    None,
                    None,
                    Some(format!("{:.4}", strom[j].abs() / e.imax)),
                    Some(format!("{:.1}", virt[t].len)),
                ]);
            }
        }
    }
    // Lesart der Fläche (Komponente lesart)
    {
        let lcs: Vec<&Leiter> = (0..m).map(|j| lc(j)).collect();
        let feld = crate::lesart::FlaechenFeld {
            strom: &strom,
            m,
            m0,
            lcs: &lcs,
            ia: &ia,
            ib: &ib,
            ls: &ls,
            lk: &lk,
            n,
            kn_xy,
            zyk,
            bruecke: &bruecke,
            poly: &poly,
            schluss: &teil.schluss,
            band,
            tf,
            dart_geom: &dart_geom,
            richtung: &richtung,
        };
        crate::lesart::lies_flaeche(&feld, &mut e, p);
    }
    e
}
