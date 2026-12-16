//! HMM als Bausteine (Port von hmm_osm.py, Abschnitte 1-2): Beobachtungen auf den TILDA-Routing-Wegen, Emission gegen die
//! RVN-Richtungen (Zustände) und Viterbi als austauschbarer Dekoder.
//!
//! - `laeufe`: Ketten aus Kanten derselben routing_id (an Verzweigungen getrennt), je erlaubter Fahrtrichtung.
//! - `emission`: alle `schritt` m eine Beobachtung; Kandidaten = RVN-Richtungen im Umkreis `radius` mit passender
//!   Richtung (cos > 0); Emission -d^2/(2 sigma^2) + kappa (cos - 1); höchstens `max_kand` je Beobachtung.
//! - `viterbi`: Übergang in derselben Richtung -|Strecke Linie - Strecke Weg| / beta (rückwärts höchstens 3 m);
//!   Wechsel A -> B nach Regel `Wechsel` (geo: Luftlinie Ende A -> Anfang B <= sprung_m wie bisher; topo: nur
//!   Nachbarn aus der eigenen Topologie; oder: beides); Null-Zustand mit null_log / null_wechsel.

use crate::geo::{hyp, interp, kum, Gitter, P2};
use rayon::prelude::*;
use std::collections::{HashMap, HashSet};

/// Kante des Routinggraphen mit Geometrie (für Beobachtungen)
pub struct RohKante {
    pub id: i64,
    pub s: i64,
    pub t: i64,
    pub vor: bool,
    pub rueck: bool,
    pub rid: String,
    pub c: Vec<P2>,
}

pub struct HmmPar {
    pub schritt: f64,
    pub radius: f64,
    pub max_kand: usize,
    pub sigma: f64,
    pub kappa: f64,
    pub null_log: f64,
    pub null_wechsel: f64,
    pub beta: f64,
    pub sprung_m: f64,
    /// Fahrtrichtung ganz ignorieren (kein cos-Filter, kein Winkelterm; nur Diagnose/Beleg)
    pub ohne_richtung: bool,
}

/// Linie (Zustand) für das HMM: Punkte, Stationierung, Länge
pub struct HmmLinie<'a> {
    pub c: &'a [P2],
    pub cum: &'a [f64],
    pub len: f64,
}

/// Kandidat einer Beobachtung: (Linie, Station auf der Linie, Abstand, Emission)
pub type Kand = (u32, f64, f64, f64);

pub struct Beob {
    pub kante: usize,
    pub vor: bool,
    /// Station ab Kantenanfang (Geometrierichtung)
    pub kpos: f64,
    /// Lage entlang des Laufs
    pub wp: f64,
    pub kand: Vec<Kand>,
}

pub struct Lauf {
    pub beob: Vec<Beob>,
}

/// Ketten je routing_id (wie `ketten` in hmm_osm.py), dann Läufe je erlaubter Richtung
pub fn laeufe(e: &[RohKante]) -> Vec<Vec<(usize, bool)>> {
    let mut je_weg: Vec<(String, Vec<usize>)> = vec![];
    let mut wpos: HashMap<&str, usize> = HashMap::new();
    for (i, k) in e.iter().enumerate() {
        if k.rid.is_empty() {
            continue;
        }
        let j = *wpos.entry(&k.rid).or_insert_with(|| {
            je_weg.push((k.rid.clone(), vec![]));
            je_weg.len() - 1
        });
        je_weg[j].1.push(i);
    }
    let mut out = vec![];
    for (_, kanten) in &je_weg {
        // Inzidenz in Einfügereihenfolge
        let mut inz: Vec<(i64, Vec<usize>)> = vec![];
        let mut ipos: HashMap<i64, usize> = HashMap::new();
        for &i in kanten {
            for v in [e[i].s, e[i].t] {
                let j = *ipos.entry(v).or_insert_with(|| {
                    inz.push((v, vec![]));
                    inz.len() - 1
                });
                inz[j].1.push(i);
            }
        }
        let grad = |v: i64| inz[ipos[&v]].1.len();
        let mut frei: HashSet<usize> = kanten.iter().copied().collect();
        let mut starts: Vec<i64> = inz.iter().filter(|(_, l)| l.len() != 2).map(|(v, _)| *v).collect();
        starts.extend(inz.iter().map(|(v, _)| *v));
        let mut ketten: Vec<Vec<(usize, bool)>> = vec![];
        for v0 in starts {
            for &i0 in &inz[ipos[&v0]].1 {
                if !frei.contains(&i0) {
                    continue;
                }
                let (mut v, mut i, mut k) = (v0, Some(i0), vec![]);
                while let Some(ii) = i {
                    if !frei.contains(&ii) {
                        break;
                    }
                    frei.remove(&ii);
                    let vor = e[ii].s == v;
                    k.push((ii, vor));
                    v = if vor { e[ii].t } else { e[ii].s };
                    i = if grad(v) == 2 { inz[ipos[&v]].1.iter().copied().find(|j| frei.contains(j)) } else { None };
                }
                ketten.push(k);
            }
        }
        for k in ketten {
            let rueckwaerts: Vec<(usize, bool)> = k.iter().rev().map(|&(i, v)| (i, !v)).collect();
            for richtung in [k.clone(), rueckwaerts] {
                let mut lauf = vec![];
                for (i, v) in richtung {
                    if if v { e[i].vor } else { e[i].rueck } {
                        lauf.push((i, v));
                    } else if !lauf.is_empty() {
                        out.push(std::mem::take(&mut lauf));
                    }
                }
                if !lauf.is_empty() {
                    out.push(lauf);
                }
            }
        }
    }
    out
}

/// Projektion mit Abschneiden (wie `projektion` in hmm_osm.py): (Abstand, Station, Richtung des Segments)
fn projektion(p: P2, poly: &[P2], cum: &[f64]) -> (f64, f64, P2) {
    let (mut bd, mut bk, mut bt, mut bl2) = (f64::INFINITY, 0usize, 0.0, 1.0);
    for k in 0..poly.len() - 1 {
        let (ax, ay) = (poly[k][0], poly[k][1]);
        let (abx, aby) = (poly[k + 1][0] - ax, poly[k + 1][1] - ay);
        let l2 = (abx * abx + aby * aby).max(1e-12);
        let t = (((p[0] - ax) * abx + (p[1] - ay) * aby) / l2).max(0.0).min(1.0);
        let (qx, qy) = (ax + t * abx, ay + t * aby);
        let d = ((p[0] - qx) * (p[0] - qx) + (p[1] - qy) * (p[1] - qy)).sqrt();
        if d < bd {
            bd = d;
            bk = k;
            bt = t;
            bl2 = l2;
        }
    }
    let l = bl2.sqrt();
    let ab = [poly[bk + 1][0] - poly[bk][0], poly[bk + 1][1] - poly[bk][1]];
    (bd, cum[bk] + bt * l, [ab[0] / l, ab[1] / l])
}

/// Beobachtungen und Kandidaten je Lauf (parallel); Läufe ohne jeden Kandidaten sind leer (wie `continue` im Python)
pub fn emission(e: &[RohKante], laeufe: &[Vec<(usize, bool)>], linien: &[HmmLinie], p: &HmmPar) -> Vec<Lauf> {
    emission_n(e, laeufe, linien, p, &HashSet::new())
}

/// Emission mit Nachhol-Linien: für diese Linien zählt die Ausrichtung unabhängig von der Fahrtrichtung (|cos|) und sie
/// fallen nicht unter die Begrenzung auf max_kand Kandidaten je Beobachtung (für Richtungen ohne jeden Kandidaten)
pub fn emission_n(e: &[RohKante], laeufe: &[Vec<(usize, bool)>], linien: &[HmmLinie], p: &HmmPar, nachhol: &HashSet<u32>) -> Vec<Lauf> {
    // Linienpunkte etwa alle 2 m für die Umkreissuche
    let mut lp: Vec<P2> = vec![];
    let mut li: Vec<u32> = vec![];
    for (s, l) in linien.iter().enumerate() {
        let n = ((l.len / 2.0).ceil() as usize + 1).max(2);
        let xs: Vec<f64> = l.c.iter().map(|q| q[0]).collect();
        let ys: Vec<f64> = l.c.iter().map(|q| q[1]).collect();
        for k in 0..n {
            let pos = if k == n - 1 { l.len } else { k as f64 * (l.len / (n - 1) as f64) };
            lp.push([interp(pos, l.cum, &xs), interp(pos, l.cum, &ys)]);
            li.push(s as u32);
        }
    }
    let gitter = Gitter::neu(lp, p.radius.max(10.0));
    laeufe
        .par_iter()
        .map(|lauf| {
            let mut pts: Vec<P2> = vec![];
            let mut info: Vec<(usize, bool, f64, f64)> = vec![]; // (Kante, vor, kpos, wp)
            let mut basis = 0.0;
            for &(i, v) in lauf {
                let c: Vec<P2> = if v { e[i].c.clone() } else { e[i].c.iter().rev().copied().collect() };
                let cm = kum(&c);
                let lk = *cm.last().unwrap();
                let n = ((lk / p.schritt).round_ties_even() as usize).max(1);
                let xs: Vec<f64> = c.iter().map(|q| q[0]).collect();
                let ys: Vec<f64> = c.iter().map(|q| q[1]).collect();
                for k in 0..n {
                    let pos = (k as f64 + 0.5) * lk / n as f64;
                    pts.push([interp(pos, &cm, &xs), interp(pos, &cm, &ys)]);
                    info.push((i, v, if v { pos } else { lk - pos }, basis + pos));
                }
                basis += lk;
            }
            let no = pts.len();
            // Richtung wie np.gradient, normiert
            let mut dp: Vec<P2> = vec![[1.0, 0.0]; no];
            if no > 1 {
                for o in 0..no {
                    let d = if o == 0 {
                        [pts[1][0] - pts[0][0], pts[1][1] - pts[0][1]]
                    } else if o == no - 1 {
                        [pts[o][0] - pts[o - 1][0], pts[o][1] - pts[o - 1][1]]
                    } else {
                        [(pts[o + 1][0] - pts[o - 1][0]) / 2.0, (pts[o + 1][1] - pts[o - 1][1]) / 2.0]
                    };
                    let n_ = d[0].hypot(d[1]).max(1e-9);
                    dp[o] = [d[0] / n_, d[1] / n_];
                }
            }
            let mut beob = Vec::with_capacity(no);
            let mut irgendwas = false;
            for o in 0..no {
                let mut ss: Vec<u32> = gitter.kugel(pts[o], p.radius).into_iter().map(|q| li[q]).collect();
                ss.sort_unstable();
                ss.dedup();
                let mut rows: Vec<Kand> = vec![];
                let mut extra: Vec<Kand> = vec![];
                for s in ss {
                    irgendwas = true;
                    let l = &linien[s as usize];
                    let (d, pos, r) = projektion(pts[o], l.c, l.cum);
                    if d > p.radius {
                        continue;
                    }
                    let nh = nachhol.contains(&s);
                    let cosw = r[0] * dp[o][0] + r[1] * dp[o][1];
                    let cosw = if p.ohne_richtung {
                        1.0
                    } else if nh {
                        cosw.abs()
                    } else {
                        cosw
                    };
                    if cosw <= 0.0 {
                        continue;
                    }
                    let em = -d * d / (2.0 * p.sigma * p.sigma) + p.kappa * (cosw - 1.0);
                    if nh {
                        extra.push((s, pos, d, em));
                    } else {
                        rows.push((s, pos, d, em));
                    }
                }
                rows.sort_by(|a, b| b.3.partial_cmp(&a.3).unwrap()); // stabil
                rows.truncate(p.max_kand);
                rows.extend(extra);
                let (i, v, kpos, wp) = info[o];
                beob.push(Beob { kante: i, vor: v, kpos, wp, kand: rows });
            }
            if !irgendwas {
                return Lauf { beob: vec![] };
            }
            Lauf { beob }
        })
        .collect()
}

/// Regel für den Wechsel zwischen zwei RVN-Richtungen
pub enum Wechsel<'a> {
    Geo,
    Topo(&'a HashSet<(usize, usize)>),
    Oder(&'a HashSet<(usize, usize)>),
}

/// Viterbi je Lauf: gewählter Kandidatenindex je Beobachtung (None = Null-Zustand)
pub fn viterbi(lauf: &Lauf, linien: &[HmmLinie], p: &HmmPar, w: &Wechsel) -> Vec<Option<usize>> {
    let no = lauf.beob.len();
    if no == 0 {
        return vec![];
    }
    let em_voll = |o: usize| -> Vec<f64> {
        let mut v: Vec<f64> = lauf.beob[o].kand.iter().map(|k| k.3).collect();
        v.push(p.null_log);
        v
    };
    let mut v_ = em_voll(0);
    let mut zurueck: Vec<Vec<usize>> = Vec::with_capacity(no);
    for o in 1..no {
        let (ka, kb) = (&lauf.beob[o - 1].kand, &lauf.beob[o].kand);
        let dt = lauf.beob[o].wp - lauf.beob[o - 1].wp;
        let grenze = dt * 3.0 + 40.0;
        let (na, nb) = (ka.len(), kb.len());
        let emo = em_voll(o);
        let mut neu = vec![f64::NEG_INFINITY; nb + 1];
        let mut arg = vec![0usize; nb + 1];
        for j in 0..=nb {
            // Spalte j: bestes i (erstes Maximum wie numpy argmax)
            let (mut best, mut bi) = (f64::NEG_INFINITY, 0usize);
            let mut gesetzt = false;
            for i in 0..=na {
                let t = if i < na && j < nb {
                    let (sa, pa) = (ka[i].0 as usize, ka[i].1);
                    let (sb, pb) = (kb[j].0 as usize, kb[j].1);
                    if sa == sb {
                        let d = pb - pa;
                        if d >= -3.0 && d <= grenze {
                            -(d - dt).abs() / p.beta
                        } else {
                            f64::NEG_INFINITY
                        }
                    } else {
                        let la = &linien[sa];
                        let gap = hyp(la.c[la.c.len() - 1], linien[sb].c[0]);
                        let erlaubt = match w {
                            Wechsel::Geo => gap <= p.sprung_m,
                            Wechsel::Topo(t) => t.contains(&(sa, sb)),
                            Wechsel::Oder(t) => gap <= p.sprung_m || t.contains(&(sa, sb)),
                        };
                        let d = (la.len - pa) + gap + pb;
                        if erlaubt && d <= grenze {
                            -(d - dt).abs() / p.beta
                        } else {
                            f64::NEG_INFINITY
                        }
                    }
                } else if i < na || j < nb {
                    -p.null_wechsel
                } else {
                    0.0
                };
                let x = v_[i] + t;
                if !gesetzt || x > best {
                    best = x;
                    bi = i;
                    gesetzt = true;
                }
            }
            neu[j] = best + emo[j];
            arg[j] = bi;
        }
        zurueck.push(arg);
        v_ = if neu.iter().any(|x| x.is_finite()) { neu } else { emo };
    }
    let mut j = 0usize;
    for (k, x) in v_.iter().enumerate() {
        if *x > v_[j] {
            j = k;
        }
    }
    let mut pfad = vec![j];
    for arg in zurueck.iter().rev() {
        j = arg[j];
        pfad.push(j);
    }
    pfad.reverse();
    pfad.into_iter().enumerate().map(|(o, j)| if j < lauf.beob[o].kand.len() { Some(j) } else { None }).collect()
}
