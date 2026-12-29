//! Netz je Armpaar am Knoten für die Knotenrouten (knoten_route.rs): Verbindung vom Weg der Eingangsrichtung zum Weg der Ausgangsrichtung.
//!
//! 1. Knoten = RVN-Knoten der Topologie (Enden bis schnapp vereinigt) mit Grad > 2; Arme = alle anliegenden Linien.
//! 2. Schnitt je Arm im Abstand δ = min(--ind_knoten_delta, L/2) vom Knoten längs der RVN-Linie.
//! 3. θ-Schnitt je Ecke (Fläche zwischen zwei Armen am Knoten): die Ecke ist das θ-Intervall [θ(Schnitt Arm ein),
//!    θ(Schnitt Arm aus)] um θ(Knoten). Leiter der Ecke: reale Leiter der Fläche, deren θ-Spanne das Intervall trifft, an einem
//!    Punkt in der Fläche (Umlaufpolygon) oder höchstens 2 m von den beiden Armen. Endknoten im Intervall = innen, sonst Pol des
//!    näheren Schnitts (θ-Abstand). Rückfall (Brückenarm, ohne θ, Spanne >= 0,5): Senkrechte zum Arm im Schnittpunkt, Kreis band
//!    um den Knoten.
//!    Knoten mehrerer Ecken: nur Ecken, in deren Polygon (oder 2 m an deren Armen) er liegt; Pol vor innen; zwei Pole: der
//!    Schnittpunkt näher am Knoten gewinnt.
//! 4. Je Armpaar A -> C (C != A, Eingang A und Ausgang C als Richtungen vorhanden): Netz auf der Vereinigung der Ecken.
//!    Quelle = Knoten, an dem der gewählte Weg der Eingangsrichtung von A den Schnitt von A nach innen überquert; Senke =
//!    Knoten, an dem der Weg der Ausgangsrichtung von C den Schnitt von C nach außen überquert (ohne Weg / ohne Überquerung:
//!    ganze Schnittlinie). Übrige Polknoten fallen mit ihren Leitern weg.
//!
//! --ind_knoten_insel: Paare ohne verbundenes Feld ein zweites Mal mit den Armen zwischen A und C bis
//! δ2 = min(ERW_M, L/2) (Ring -> Ring am Kreisverkehr); --ind_knoten_pol_weg: Quelle bzw. Senke = alle Knoten
//! des eigenen Wegs jenseits des Schnitts statt nur der Knoten der Kreuzung.

use crate::ausgabe::Zeile;
use crate::geo::*;
use crate::flaeche::FlErg;
use crate::kontext::{Kontext, Wege};
use crate::netz::Leiter;
use rayon::prelude::*;
use std::collections::{HashMap, HashSet};
use std::time::Instant;

/// Klasse eines Knotens in einer Ecke: innen, Pol eines Arms (Index in aus[v]), frei (Rückfall: außerhalb des Kreises)
#[derive(Clone, Copy, PartialEq, Debug)]
pub(crate) enum Klasse {
    Innen,
    Pol(usize),
    Frei,
}

/// Daten einer Ecke x am Knoten v (zwischen den Armen x und x+1 von aus[v]) aus ihrer Fläche
pub(crate) struct Ecke {
    pub v: usize,
    pub x: usize,
    /// "theta" oder Grund des Rückfalls
    pub art: &'static str,
    /// Leiter (global) der Fläche
    pub leiter: Vec<usize>,
    /// (Netzknoten, Klasse, eigen = in der Fläche oder an den Armen der Ecke)
    pub knoten: Vec<(usize, Klasse, bool)>,
    /// --ind_knoten_insel: Leiter, die erst das bis zum Schnitt bei δ2 = min(ERW_M, L/2) erweiterte
    /// θ-Intervall trifft (nicht in `leiter`)
    pub leiter_x: Vec<usize>,
    /// --ind_knoten_insel: Klasse im erweiterten Intervall (Pol(x) = zwischen δ und δ2 am Arm x, Frei = jenseits δ2)
    pub knoten_x: Vec<(usize, Klasse, bool)>,
}

/// --ind_knoten_insel: so weit (m, höchstens halbe Armlänge) reicht das Feld an den Armen zwischen Eingang
/// und Ausgang eines nachgeholten Paars
pub(crate) const ERW_M: f64 = 100.0;

/// Arm x am Knoten v: Geometrie vom Knoten weg, kumulierte Länge, δ, Schnittpunkt, Tangente im Schnittpunkt (vom Knoten weg)
pub(crate) struct Arm {
    pub g: Vec<P2>,
    pub cm: Vec<f64>,
    pub delta: f64,
    schnitt: P2,
    t: P2,
    /// Schnittpunkt bei δ2 = min(ERW_M, L/2)
    schnitt2: P2,
}

fn arm(k: &Kontext, d: usize) -> Arm {
    let g = k.tp.dart_geom(d);
    let cm = kum(&g);
    let l = *cm.last().unwrap();
    let delta = k.p.knoten_delta.min(0.5 * l);
    let xs: Vec<f64> = g.iter().map(|q| q[0]).collect();
    let ys: Vec<f64> = g.iter().map(|q| q[1]).collect();
    let schnitt = [interp(delta, &cm, &xs), interp(delta, &cm, &ys)];
    let (_, _, t) = proj(schnitt, &g, &cm);
    let d2 = ERW_M.min(0.5 * l);
    let schnitt2 = [interp(d2, &cm, &xs), interp(d2, &cm, &ys)];
    Arm { g, cm, delta, schnitt, t, schnitt2 }
}

/// Teil (Fläche) der Ecke x an v: Teil der Nicht-Brücken-Halbkante; Err ohne Teil
pub(crate) fn ecke_teil(k: &Kontext, v: usize, x: usize) -> Result<usize, &'static str> {
    let tp = k.tp;
    let es: Vec<usize> = tp.aus[v].iter().map(|a| a.1).collect();
    let kk = es.len();
    let (i, o) = (es[x] ^ 1, es[(x + 1) % kk]);
    let d = match (tp.bruecke[i], tp.bruecke[o]) {
        (true, true) => return Err("zwei_bruecken"),
        (_, false) => o,
        (false, true) => i,
    };
    let t = tp.teil_of[d];
    if t == usize::MAX {
        Err("ohne_teil")
    } else if !tp.bruecke[i] && !tp.bruecke[o] && tp.teil_of[i] != t {
        Err("teile_verschieden")
    } else {
        Ok(t)
    }
}

pub(crate) fn innen_poly(poly: &[P2], q: P2) -> bool {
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
}

/// Punkt bei Anteil f längs einer Linie
pub(crate) fn punkt_bei(c: &[P2], f: f64) -> P2 {
    let cm = kum(c);
    let l = *cm.last().unwrap();
    let xs: Vec<f64> = c.iter().map(|q| q[0]).collect();
    let ys: Vec<f64> = c.iter().map(|q| q[1]).collect();
    let s = f.clamp(0.0, 1.0) * l;
    [interp(s, &cm, &xs), interp(s, &cm, &ys)]
}

/// Gelöste Fläche für die Ecken (Ausschnitt aus loese_flaeche)
pub(crate) struct FlDaten<'a> {
    pub fi: usize,
    pub zyk: &'a [usize],
    pub m0: usize,
    pub ls: &'a [usize],
    pub ia: &'a [usize],
    pub ib: &'a [usize],
    pub lcs: &'a [&'a Leiter],
    pub poly: &'a [P2],
    /// θ der Fläche: φ je Teilnetzknoten, ε_t je Leiter (θ = −φ mod 1, Zuwachs a -> b = φa − φb + ε)
    pub theta: (&'a [f64], &'a [f64]),
}

/// Ecken der Fläche fi an Knoten mit Grad > 2
pub(crate) fn ecken_flaeche(k: &Kontext, f: &FlDaten) -> Vec<Ecke> {
    let tp = k.tp;
    let leiter = &k.netz.leiter;
    let kn = &k.netz.kn_xy;
    let mut knoten: Vec<usize> = f.zyk.iter().flat_map(|&d| [tp.head(d), tp.tail(d)]).filter(|&v| tp.aus[v].len() > 2).collect();
    knoten.sort_unstable();
    knoten.dedup();
    let m = f.lcs.len();
    // θ an einem Punkt: nächster Leiter der Fläche (auch Stütz- und Rahmenleiter), linear längs des Leiters
    let theta_pkt = |q: P2, phi: &[f64], eps: &[f64]| -> Option<f64> {
        let mut best: (f64, usize, f64) = (f64::INFINITY, usize::MAX, 0.0);
        for j in 0..m {
            if f.ia[j] == f.ib[j] {
                continue;
            }
            let c = &f.lcs[j].c;
            let cm = kum(c);
            let l = cm.last().copied().unwrap_or(0.0).max(1e-9);
            for (si, w) in c.windows(2).enumerate() {
                let dd = dist_seg(q, w[0], w[1]);
                if dd < best.0 {
                    let sl = hyp(w[0], w[1]);
                    let t = if sl > 1e-9 {
                        (((q[0] - w[0][0]) * (w[1][0] - w[0][0]) + (q[1] - w[0][1]) * (w[1][1] - w[0][1])) / (sl * sl)).clamp(0.0, 1.0)
                    } else {
                        0.0
                    };
                    best = (dd, j, (cm[si] + t * sl) / l);
                }
            }
        }
        let (_, j, fr) = best;
        if j == usize::MAX {
            return None;
        }
        let d_ab = phi[f.ia[j]] - phi[f.ib[j]] + eps[j];
        Some((-phi[f.ia[j]] + fr * d_ab).rem_euclid(1.0))
    };
    let mut out = vec![];
    for v in knoten {
        let es: Vec<usize> = tp.aus[v].iter().map(|a| a.1).collect();
        let kk = es.len();
        for x in 0..kk {
            if ecke_teil(k, v, x) != Ok(f.fi) {
                continue;
            }
            let xb = (x + 1) % kk;
            let (aa, ab) = (arm(k, es[x]), arm(k, es[xb]));
            let pv = aa.g[0];
            let bruecke = tp.bruecke[es[x]] || tp.bruecke[es[xb]];
            let eigen = |q: P2| -> bool {
                innen_poly(f.poly, q) || dpoly(q, &aa.g) <= 2.0 || dpoly(q, &ab.g) <= 2.0
            };
            // θ-Intervall
            let mut art: &'static str = "theta";
            let mut tw: Option<(f64, f64)> = None;
            if bruecke {
                art = "geo_bruecke";
            } else {
                let (phi, eps) = f.theta;
                match (theta_pkt(aa.schnitt, phi, eps), theta_pkt(pv, phi, eps), theta_pkt(ab.schnitt, phi, eps)) {
                    (Some(ta), Some(tv), Some(tb)) => {
                        let w = (tv - ta).rem_euclid(1.0) + (tb - tv).rem_euclid(1.0);
                        if w < 0.5 && w > 1e-9 {
                            tw = Some((ta, w));
                        } else {
                            art = "geo_spanne";
                        }
                    }
                    _ => art = "geo_ohne_theta",
                }
            }
            let mut ls_out: Vec<usize> = vec![];
            let mut kn_out: HashMap<usize, (Klasse, bool)> = HashMap::new();
            let mut lx_out: Vec<usize> = vec![];
            let mut knx_out: HashMap<usize, (Klasse, bool)> = HashMap::new();
            match tw {
                Some((ta, w)) => {
                    let (phi, eps) = f.theta;
                    // Leiter, die das θ-Intervall [t0, t0 + w] an einem eigenen Punkt treffen: (Leiter, θ der Enden ab t0)
                    let treffer = |t0: f64, w: f64| -> Vec<(usize, f64, f64)> {
                        let mut aus = vec![];
                        for j in 0..f.m0 {
                            let (a, b) = (f.ia[j], f.ib[j]);
                            let d = phi[a] - phi[b] + eps[j];
                            if a == b || d.abs() > 0.5 {
                                continue;
                            }
                            let ua = ((-phi[a]).rem_euclid(1.0) - t0).rem_euclid(1.0);
                            let ub = ua + d;
                            let (lo0, hi0) = (ua.min(ub), ua.max(ub));
                            let sel = [-1.0, 0.0, 1.0].into_iter().any(|kz: f64| {
                                let (lo, hi) = (lo0.max(kz), hi0.min(kz + w));
                                let fm = if d.abs() > 1e-12 { (0.5 * (lo + hi) - ua) / d } else { 0.5 };
                                lo <= hi && eigen(punkt_bei(&f.lcs[j].c, fm))
                            });
                            if sel {
                                aus.push((f.ls[j], ua, ub.rem_euclid(1.0)));
                            }
                        }
                        aus
                    };
                    let kl_u = |u: f64| -> Klasse {
                        if u <= w {
                            Klasse::Innen
                        } else if 1.0 - u < u - w {
                            Klasse::Pol(x)
                        } else {
                            Klasse::Pol(xb)
                        }
                    };
                    for (kl, ua, ub) in treffer(ta, w) {
                        ls_out.push(kl);
                        for (nk, u) in [(leiter[kl].a, ua), (leiter[kl].b, ub)] {
                            kn_out.entry(nk).or_insert_with(|| (kl_u(u), eigen(kn[nk])));
                        }
                    }
                    // erweitertes Intervall [θ(δ2 am Arm x), θ(δ2 am Arm xb)] für nachgeholte Paare
                    if k.p.knoten_insel {
                        if let (Some(ta2), Some(tb2)) = (theta_pkt(aa.schnitt2, phi, eps), theta_pkt(ab.schnitt2, phi, eps)) {
                            let ea = (ta - ta2).rem_euclid(1.0);
                            let eb = (tb2 - (ta + w)).rem_euclid(1.0);
                            let (ea, eb) = (if ea < 0.25 { ea } else { 0.0 }, if eb < 0.25 { eb } else { 0.0 });
                            let w2 = ea + w + eb;
                            if w2 < 0.5 {
                                let basis: HashSet<usize> = ls_out.iter().copied().collect();
                                let kl_u2 = |u: f64| -> Klasse {
                                    if u < ea {
                                        Klasse::Pol(x)
                                    } else if u <= ea + w {
                                        Klasse::Innen
                                    } else if u <= w2 {
                                        Klasse::Pol(xb)
                                    } else {
                                        Klasse::Frei
                                    }
                                };
                                for (kl, ua, ub) in treffer(ta2, w2) {
                                    if !basis.contains(&kl) {
                                        lx_out.push(kl);
                                    }
                                    for (nk, u) in [(leiter[kl].a, ua), (leiter[kl].b, ub)] {
                                        knx_out.entry(nk).or_insert_with(|| (kl_u2(u), eigen(kn[nk])));
                                    }
                                }
                            }
                        }
                    }
                }
                None => {
                    let r = k.p.band;
                    let jenseits = |q: P2, am: &Arm| -> f64 { (q[0] - am.schnitt[0]) * am.t[0] + (q[1] - am.schnitt[1]) * am.t[1] };
                    let region = |q: P2| -> bool { hyp(q, pv) <= r && jenseits(q, &aa) <= 0.0 && jenseits(q, &ab) <= 0.0 };
                    let klasse = |q: P2| -> Klasse {
                        if region(q) {
                            return Klasse::Innen;
                        }
                        let (ja, jb) = (jenseits(q, &aa), jenseits(q, &ab));
                        if ja > 0.0 || jb > 0.0 {
                            if ja >= jb {
                                Klasse::Pol(x)
                            } else {
                                Klasse::Pol(xb)
                            }
                        } else {
                            Klasse::Frei
                        }
                    };
                    for j in 0..f.m0 {
                        let c = &f.lcs[j].c;
                        if f.ia[j] == f.ib[j] {
                            continue;
                        }
                        // grobe Vorauswahl: Leiter in Reichweite
                        if dpoly(pv, c) > r {
                            continue;
                        }
                        let sel = abtasten(c, 2.5).iter().any(|(q, _)| region(*q) && eigen(*q));
                        if !sel {
                            continue;
                        }
                        let kl = f.ls[j];
                        ls_out.push(kl);
                        for nk in [leiter[kl].a, leiter[kl].b] {
                            kn_out.entry(nk).or_insert_with(|| (klasse(kn[nk]), eigen(kn[nk])));
                        }
                    }
                }
            }
            let mut knoten_v: Vec<(usize, Klasse, bool)> = kn_out.into_iter().map(|(n, (c, e))| (n, c, e)).collect();
            knoten_v.sort_unstable_by_key(|x| x.0);
            let mut knoten_x: Vec<(usize, Klasse, bool)> = knx_out.into_iter().map(|(n, (c, e))| (n, c, e)).collect();
            knoten_x.sort_unstable_by_key(|x| x.0);
            out.push(Ecke { v, x, art, leiter: ls_out, knoten: knoten_v, leiter_x: lx_out, knoten_x });
        }
    }
    out
}

/// Alle Knoten: Route je Armpaar (Zeilen der Tabelle knoten_route)
pub(crate) fn routen(k: &Kontext, erg: &[FlErg], wege: &Wege) -> Vec<Zeile> {
    let t0 = Instant::now();
    let tp = k.tp;
    let mut je_v: HashMap<usize, Vec<&Ecke>> = HashMap::new();
    for e in erg {
        for ec in &e.knoten_ecken {
            je_v.entry(ec.v).or_default().push(ec);
        }
    }
    let knoten: Vec<usize> = (0..tp.nk).filter(|&v| tp.aus[v].len() > 2).collect();
    let res: Vec<(HashMap<&'static str, usize>, Vec<Zeile>)> = knoten
        .par_iter()
        .map(|&v| {
            let leer = vec![];
            knoten_lauf(k, v, je_v.get(&v).unwrap_or(&leer), wege)
        })
        .collect();
    let mut route = vec![];
    let mut z: HashMap<&'static str, usize> = HashMap::new();
    for (zz, rz) in res {
        route.extend(rz);
        for (a, b) in zz {
            if a == "leiter_max" {
                let x = z.entry(a).or_insert(0);
                *x = (*x).max(b);
            } else {
                *z.entry(a).or_insert(0) += b;
            }
        }
    }
    let arme: usize = knoten.iter().map(|&v| tp.aus[v].len()).sum();
    let mut zs: Vec<(&&str, &usize)> = z.iter().collect();
    zs.sort();
    println!(
        "INDUKTION: Knotenrouten: {} Knoten, {} Arme ({:.1} s); {}",
        knoten.len(),
        arme,
        t0.elapsed().as_secs_f64(),
        zs.iter().map(|(a, b)| format!("{} {}", a, b)).collect::<Vec<_>>().join(", ")
    );
    route
}

/// Lage eines Wegknotens zum Schnitt des eigenen Arms
#[derive(Clone, Copy, PartialEq, Debug)]
enum Lage {
    /// jenseits des Schnitts und im Feld: Pol des Arms
    Pol,
    /// nicht im Feld (weiter außen): der Weg läuft weiter, der Knoten zählt nicht
    Aussen,
    /// innen, frei oder Pol eines anderen Arms: ab hier gehört der Weg nicht mehr zur Außenseite
    Halt,
}

/// --ind_knoten_pol_weg: Polknoten eines Arms = Knoten seines Wegs jenseits des Schnitts, ab der Kreuzung
/// (Leiter i des Wegs) längs des Wegs nach außen, bis der Weg abreißt (Stütze) oder wieder hereinkommt. Der erste Knoten ist
/// der einzelne Pol ohne Schalter. ein: Weg zum Knoten (außen = rückwärts), sonst Weg vom Knoten weg.
fn pol_knoten(weg: &[(usize, usize)], i: usize, ein: bool, lage: impl Fn(usize) -> Lage) -> Vec<usize> {
    let mut out = vec![if ein { weg[i].0 } else { weg[i].1 }];
    let mut j = i;
    let mut n = out[0];
    loop {
        let m = if ein {
            if j == 0 || weg[j - 1].1 != n {
                break;
            }
            j -= 1;
            weg[j].0
        } else {
            if j + 1 == weg.len() || weg[j + 1].0 != n {
                break;
            }
            j += 1;
            weg[j].1
        };
        match lage(m) {
            Lage::Pol if !out.contains(&m) => out.push(m),
            Lage::Pol | Lage::Aussen => {}
            Lage::Halt => break,
        }
        n = m;
    }
    out
}

/// Pole eines Paars, wenn beide Seiten zusammenzufallen drohen. q, s = Polknoten von A und C (erster = einzelner
/// Pol ohne Schalter, leer = ganze Schnittlinie), ka, kc = alle Knoten der Wege von A und C, leiter = Endknoten der Leiter des
/// Felds, linie_a, linie_c = Knoten auf der Schnittlinie (nur ohne Wegpol). Some(Grund): das Paar behält die einzelnen Pole.
fn pole_konflikt(
    q: &[usize],
    s: &[usize],
    ka: &HashSet<usize>,
    kc: &HashSet<usize>,
    mut leiter: impl Iterator<Item = (usize, usize)>,
    linie_a: impl Fn(usize) -> bool,
    linie_c: impl Fn(usize) -> bool,
) -> Option<&'static str> {
    if q.iter().skip(1).any(|n| kc.contains(n) || s.contains(n)) || s.iter().skip(1).any(|n| ka.contains(n) || q.contains(n)) {
        return Some("knoten");
    }
    let in_a = |n: usize| if q.is_empty() { linie_a(n) } else { q.contains(&n) };
    let in_c = |n: usize| if s.is_empty() { linie_c(n) } else { s.contains(&n) };
    leiter.any(|(u, w)| in_a(u) && in_c(w) || in_a(w) && in_c(u)).then_some("leiter")
}

/// Pol 0 und Pol 1 über die Leiter verbunden (ohne Richtung)?
fn pole_zusammen(n: usize, ia: &[usize], ib: &[usize]) -> bool {
    let mut adj: Vec<Vec<usize>> = vec![vec![]; n];
    for (&a, &b) in ia.iter().zip(ib) {
        adj[a].push(b);
        adj[b].push(a);
    }
    let mut seen = vec![false; n];
    let mut st = vec![0usize];
    seen[0] = true;
    while let Some(x) = st.pop() {
        if x == 1 {
            return true;
        }
        for &y in &adj[x] {
            if !seen[y] {
                seen[y] = true;
                st.push(y);
            }
        }
    }
    false
}

fn knoten_lauf(k: &Kontext, v: usize, ecken: &[&Ecke], wege: &Wege) -> (HashMap<&'static str, usize>, Vec<Zeile>) {
    let tp = k.tp;
    let leiter = &k.netz.leiter;
    let kn = &k.netz.kn_xy;
    let mut z: HashMap<&'static str, usize> = HashMap::new();
    let es: Vec<usize> = tp.aus[v].iter().map(|a| a.1).collect();
    let kk = es.len();
    let arme: Vec<Arm> = es.iter().map(|&d| arm(k, d)).collect();
    // Ecken ohne Daten
    let da: HashSet<usize> = ecken.iter().map(|e| e.x).collect();
    *z.entry("ecken").or_insert(0) += kk;
    for x in 0..kk {
        if !da.contains(&x) {
            *z.entry(match ecke_teil(k, v, x) {
                Err(g) => g,
                Ok(_) => "ecke_ohne_loesung",
            })
            .or_insert(0) += 1;
        }
    }
    for e in ecken {
        *z.entry(match e.art {
            "theta" => "ecke_theta",
            "geo_bruecke" => "ecke_geo_bruecke",
            "geo_spanne" => "ecke_geo_spanne",
            _ => "ecke_geo_ohne_theta",
        })
        .or_insert(0) += 1;
    }
    // Leiter des Knotenbereichs; Knotenklassen: eigene Ecken zuerst; Pol vor innen; zwei Pole -> Schnittpunkt näher am Knoten
    let sammle = |je: &dyn Fn(&Ecke) -> &Vec<usize>| -> Vec<usize> {
        let mut l: Vec<usize> = ecken.iter().flat_map(|e| je(e).iter().copied()).collect();
        l.sort_unstable();
        l.dedup();
        l
    };
    let klassen = |je: &dyn Fn(&Ecke) -> &Vec<(usize, Klasse, bool)>| -> HashMap<usize, Klasse> {
        let mut roh: HashMap<usize, Vec<(Klasse, bool)>> = HashMap::new();
        for e in ecken {
            for &(n, c, eg) in je(e) {
                roh.entry(n).or_default().push((c, eg));
            }
        }
        roh.into_iter()
            .map(|(n, l)| {
                let eigene = l.iter().any(|x| x.1);
                let l2: Vec<Klasse> = l.iter().filter(|x| x.1 || !eigene).map(|x| x.0).collect();
                let mut pole: Vec<usize> = l2.iter().filter_map(|c| if let Klasse::Pol(a) = c { Some(*a) } else { None }).collect();
                pole.sort_unstable();
                let q = kn[n];
                let c = match pole.iter().min_by(|&&a, &&b| hyp(q, arme[a].schnitt).total_cmp(&hyp(q, arme[b].schnitt))) {
                    Some(&a) => Klasse::Pol(a),
                    None if l2.contains(&Klasse::Innen) => Klasse::Innen,
                    None => Klasse::Frei,
                };
                (n, c)
            })
            .collect()
    };
    let kls = sammle(&|e| &e.leiter);
    let klasse = klassen(&|e| &e.knoten);
    *z.entry("leiter").or_insert(0) += kls.len();
    *z.entry("leiter_max").or_insert(0) = kls.len();
    // Pole aus den gewählten Wegen: Quelle von Arm x = Knoten, an dem der Weg der Eingangsrichtung (es[x]^1) den Schnitt
    // von x zuletzt nach innen überquert (Anfangsknoten des Leiters Pol(x) -> nicht Pol(x)); Senke = Knoten, an dem der Weg
    // der Ausgangsrichtung (es[x]) den Schnitt zuerst nach außen überquert. None = Rückfall auf die ganze Schnittlinie.
    let pol_x = |n: usize, x: usize| klasse.get(&n).copied() == Some(Klasse::Pol(x));
    let mut quelle: Vec<Option<usize>> = vec![None; kk];
    let mut senke: Vec<Option<usize>> = vec![None; kk];
    // --ind_knoten_pol_weg: Weg je Arm als Knotenfolge und Leiter der Kreuzung
    let pol_weg = k.p.knoten_pol_weg;
    let mut weg_kn: [Vec<Vec<(usize, usize)>>; 2] = [vec![vec![]; kk], vec![vec![]; kk]];
    let mut kreuz: [Vec<Option<usize>>; 2] = [vec![None; kk], vec![None; kk]];
    for x in 0..kk {
        for (ein, d) in [(true, es[x] ^ 1), (false, es[x])] {
            if tp.richtung(d).is_none() {
                continue;
            }
            let weg: Vec<(usize, usize)> = wege
                .get(&d)
                .map(|w| {
                    w.0.iter()
                        .filter(|x| x.0 < leiter.len())
                        .map(|&(kl, hin)| leiter[kl].enden(hin))
                        .collect()
                })
                .unwrap_or_default();
            let i_k = if ein {
                weg.iter().rposition(|&(u, w)| pol_x(u, x) && !pol_x(w, x))
            } else {
                weg.iter().position(|&(u, w)| !pol_x(u, x) && pol_x(w, x))
            };
            let gefunden = i_k.map(|i| if ein { weg[i].0 } else { weg[i].1 });
            let grund = if gefunden.is_some() {
                "pol_weg"
            } else if weg.is_empty() {
                "pol_linie_ohne_weg"
            } else {
                "pol_linie_ohne_kreuzung"
            };
            *z.entry(grund).or_insert(0) += 1;
            if ein {
                quelle[x] = gefunden;
            } else {
                senke[x] = gefunden;
            }
            kreuz[!ein as usize][x] = i_k;
            weg_kn[!ein as usize][x] = weg;
        }
    }
    // --ind_knoten_insel: Leiter und Knotenklassen des erweiterten Felds (Arme bis δ2), nur für Paare ohne Feld
    let mut kls_x = sammle(&|e| &e.leiter_x);
    kls_x.retain(|kl| kls.binary_search(kl).is_err());
    let klasse_x = klassen(&|e| &e.knoten_x);
    // Polknoten je Arm (0 = Quelle, 1 = Senke) im Grundfeld und im erweiterten Feld; ohne Schalter der einzelne Knoten
    // der Kreuzung, leer = ganze Schnittlinie
    let pole_von = |lage: &dyn Fn(usize, usize) -> Lage| -> [Vec<Vec<usize>>; 2] {
        [0, 1].map(|s| {
            (0..kk)
                .map(|x| match (pol_weg, kreuz[s][x]) {
                    (true, Some(i)) => pol_knoten(&weg_kn[s][x], i, s == 0, |n| lage(n, x)),
                    _ => [&quelle, &senke][s][x].into_iter().collect(),
                })
                .collect()
        })
    };
    let pole_g = pole_von(&|n, x| match klasse.get(&n) {
        Some(Klasse::Pol(y)) if *y == x => Lage::Pol,
        None => Lage::Aussen,
        _ => Lage::Halt,
    });
    let pole_x = pole_von(&|n, x| match (klasse.get(&n), klasse_x.get(&n)) {
        (Some(Klasse::Pol(y)), _) | (None, Some(Klasse::Pol(y))) if *y == x => Lage::Pol,
        (None, None) | (None, Some(Klasse::Frei)) => Lage::Aussen,
        _ => Lage::Halt,
    });
    let weg_menge: [Vec<HashSet<usize>>; 2] = [0, 1].map(|s| weg_kn[s].iter().map(|w| w.iter().flat_map(|&(u, v)| [u, v]).collect()).collect());
    // Kreisverkehr: Ecke, deren Teil keine RVN-Richtung hat (Insel eines Einbahnrings); Paar am Ring = Arme dieser Ecke
    let insel_ecke: Vec<bool> = (0..kk)
        .map(|x| match ecke_teil(k, v, x) {
            Ok(t) => tp.teile[t].darts.iter().all(|&d| tp.richtung(d).is_none()),
            Err(_) => false,
        })
        .collect();
    let kv_knoten = insel_ecke.iter().any(|&b| b);
    let mut route_z: Vec<Zeile> = vec![];
    for a in 0..kk {
        for c in 0..kk {
            if a == c {
                continue;
            }
            if tp.richtung(es[a] ^ 1).is_none() || tp.richtung(es[c]).is_none() {
                *z.entry("paar_einbahn").or_insert(0) += 1;
                continue;
            }
            *z.entry("paare").or_insert(0) += 1;
            let ring = (c + 1) % kk == a && insel_ecke[c] || (a + 1) % kk == c && insel_ecke[a];
            if kv_knoten {
                *z.entry("kv_paare").or_insert(0) += 1;
            }
            if ring {
                *z.entry("kv_ring_paare").or_insert(0) += 1;
            }
            // Teilnetz: Pol 0 = Quelle (Wegknoten oder ganze Schnittlinie A), Pol 1 = Senke; übrige Polknoten fallen weg.
            // erw: Polknoten der Arme dazwischen bis δ2 bleiben, dazu die Leiter des erweiterten Felds
            // Polknoten des Paars; fallen beide Seiten zusammen (Knoten auf beiden Wegen, Leiter von Pol zu Pol),
            // bleiben die einzelnen Knoten
            let pole_paar = |erw: bool| -> (&[usize], &[usize], Option<&'static str>) {
                let p = if erw { &pole_x } else { &pole_g };
                let (q, s) = (&p[0][a][..], &p[1][c][..]);
                if q.len() <= 1 && s.len() <= 1 {
                    return (q, s, None);
                }
                let leer: Vec<usize> = vec![];
                let enden = kls.iter().chain(if erw { &kls_x } else { &leer }).map(|&kl| (leiter[kl].a, leiter[kl].b));
                match pole_konflikt(q, s, &weg_menge[0][a], &weg_menge[1][c], enden, |n| pol_x(n, a), |n| pol_x(n, c)) {
                    None => (q, s, None),
                    g => (&q[..q.len().min(1)], &s[..s.len().min(1)], g),
                }
            };
            let baue = |erw: bool| {
                let (qs, ss, _) = pole_paar(erw);
                // Polknoten: im Weg jenseits des Schnitts, ohne Wegpol die ganze Schnittlinie
                let in_q = |nk: usize| qs.is_empty() || qs.contains(&nk);
                let in_s = |nk: usize| ss.is_empty() || ss.contains(&nk);
                let mut idx: HashMap<usize, usize> = HashMap::new();
                let mut n = 2usize;
                let mut ia = vec![];
                let mut ib = vec![];
                let mut kj = vec![];
                let (mut an_a, mut an_c) = (false, false);
                let leer: Vec<usize> = vec![];
                for &kl in kls.iter().chain(if erw { &kls_x } else { &leer }) {
                    let lt = &leiter[kl];
                    let mut ende = |nk: usize| -> Option<usize> {
                        let mut innen = || {
                            Some(*idx.entry(nk).or_insert_with(|| {
                                n += 1;
                                n - 1
                            }))
                        };
                        match klasse.get(&nk).copied() {
                            Some(Klasse::Pol(x)) if x == a && in_q(nk) => Some(0),
                            Some(Klasse::Pol(x)) if x == c && in_s(nk) => Some(1),
                            Some(Klasse::Pol(x)) if erw && x != a && x != c => match klasse_x.get(&nk).copied() {
                                Some(Klasse::Pol(y)) if y != a && y != c => innen(),
                                Some(Klasse::Innen) => innen(),
                                _ => None,
                            },
                            Some(Klasse::Pol(_)) => None,
                            Some(_) => innen(),
                            None if !erw => innen(),
                            None => match klasse_x.get(&nk).copied() {
                                Some(Klasse::Pol(y)) if y == a => in_q(nk).then_some(0),
                                Some(Klasse::Pol(y)) if y == c => in_s(nk).then_some(1),
                                Some(Klasse::Pol(_)) | Some(Klasse::Innen) => innen(),
                                _ => None,
                            },
                        }
                    };
                    let (Some(u), Some(w)) = (ende(lt.a), ende(lt.b)) else { continue };
                    if u == w {
                        continue;
                    }
                    an_a |= u == 0 || w == 0;
                    an_c |= u == 1 || w == 1;
                    ia.push(u);
                    ib.push(w);
                    kj.push(kl);
                }
                (n, ia, ib, kj, an_a && an_c)
            };
            let mut erw = false;
            let (mut n, mut ia, mut ib, mut kj, mut verbunden) = baue(false);
            // Pole über Leiter des Felds verbunden
            let mut zus = verbunden && pole_zusammen(n, &ia, &ib);
            if !zus && !kls_x.is_empty() {
                let x = baue(true);
                let zx = x.4 && pole_zusammen(x.0, &x.1, &x.2);
                *z.entry(if zx { "paar_erw" } else { "paar_erw_ohne" }).or_insert(0) += 1;
                if zx {
                    (n, ia, ib, kj, verbunden) = x;
                    zus = true;
                    erw = true;
                }
            }
            if pol_weg {
                let (q, s, g) = pole_paar(erw);
                if q.len() > 1 || s.len() > 1 {
                    *z.entry("pol_weg_mehr_knoten").or_insert(0) += 1;
                }
                if let Some(g) = g {
                    let t = match (g, zus) {
                        ("knoten", true) => "pol_weg_einzeln_knoten",
                        ("knoten", false) => "pol_weg_einzeln_knoten_ohne_feld",
                        (_, true) => "pol_weg_einzeln_leiter",
                        (_, false) => "pol_weg_einzeln_leiter_ohne_feld",
                    };
                    *z.entry(t).or_insert(0) += 1;
                }
            }
            let (ra, rc) = (tp.richtung(es[a] ^ 1).unwrap(), tp.richtung(es[c]).unwrap());
            if !zus {
                let (zaehler, st) = if verbunden { ("paar_pole_getrennt", "pole_getrennt") } else { ("paar_pol_leer", "pol_leer") };
                *z.entry(zaehler).or_insert(0) += 1;
                route_z.push(crate::knoten_route::status_zeile(v, ra, rc, st, erw));
                continue;
            }
            // Kreisverkehr: Paare, deren Pole über Leiter verbunden sind
            if kv_knoten {
                *z.entry("kv_paare_verbunden").or_insert(0) += 1;
            }
            if ring {
                *z.entry("kv_ring_paare_verbunden").or_insert(0) += 1;
            }
            crate::knoten_route::Paar {
                k,
                v,
                ra,
                rc,
                arm_a: (&arme[a].g, &arme[a].cm, arme[a].delta),
                arm_c: (&arme[c].g, &arme[c].cm, arme[c].delta),
                n,
                ia: &ia,
                ib: &ib,
                kj: &kj,
                folge_a: wege.get(&(es[a] ^ 1)).map(|w| &w.0[..]).unwrap_or(&[]),
                folge_c: wege.get(&es[c]).map(|w| &w.0[..]).unwrap_or(&[]),
                kreuzung: (quelle[a], senke[c]),
                erw,
            }
            .route(&mut route_z, &mut z);
        }
    }
    (z, route_z)
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Lage je Knoten: 1xx = Pol, 2xx = außerhalb des Felds, sonst innen
    fn lage(n: usize) -> Lage {
        match n / 100 {
            1 => Lage::Pol,
            2 => Lage::Aussen,
            _ => Lage::Halt,
        }
    }

    #[test]
    fn pol_weg_senke() {
        // Tor: 1 -> 101 (Kreuzung) -> 102 -> 200 (nicht im Feld) -> 103 -> 2 (kommt herein) -> 104 (anderswo, zählt nicht)
        let weg = [(1, 101), (101, 102), (102, 200), (200, 103), (103, 2), (2, 104)];
        assert_eq!(pol_knoten(&weg, 0, false, lage), vec![101, 102, 103]);
        // abgerissener Weg (Stütze): nur bis zum Riss
        assert_eq!(pol_knoten(&[(1, 101), (102, 103)], 0, false, lage), vec![101]);
    }

    #[test]
    fn pol_weg_quelle() {
        // Eingang: 104 und 2 liegen vor dem Wiedereintritt, 101 ist die Kreuzung nach innen
        let weg = [(104, 2), (2, 103), (103, 102), (102, 101), (101, 1), (1, 3)];
        assert_eq!(pol_knoten(&weg, 4, true, lage), vec![101, 102, 103]);
    }

    #[test]
    fn pol_konflikt() {
        let m = |v: &[usize]| v.iter().copied().collect::<HashSet<usize>>();
        let (ka, kc) = (m(&[101, 102, 1]), m(&[1, 111, 112]));
        let k = |l: &[(usize, usize)], ka: &HashSet<usize>, q: &[usize]| pole_konflikt(q, &[111, 112], ka, &kc, l.iter().copied(), |n| n == 105, |_| false);
        // getrennt
        assert_eq!(k(&[(101, 1), (1, 111), (111, 112)], &ka, &[101, 102]), None);
        // Leiter über beide Schnitte
        assert_eq!(k(&[(112, 102)], &ka, &[101, 102]), Some("leiter"));
        // Senkenknoten auch auf dem Weg von A
        assert_eq!(k(&[], &m(&[101, 102, 1, 112]), &[101, 102]), Some("knoten"));
        // Quelle = ganze Schnittlinie
        assert_eq!(k(&[(105, 112)], &ka, &[]), Some("leiter"));
    }
}
