//! Komponente lesart: aus einem gelösten Strom Wege, Alternativen und Labels je RVN-Richtung lesen.
//! Hier zunächst die Lesregel der Führungsform (Siegerform je 5-m-Bin, Label einer Richtung).

use crate::geo::kum;
use crate::geo::P2;
use crate::formen::{rang, BUS, GESCH, KREUZ};
use crate::geo::{abtasten, dist_seg, proj, proj_s, Hk};
use crate::induktion::FlErg;
use crate::kontext::IndPar;
use crate::netz::Leiter;
use std::collections::BinaryHeap;
use std::collections::HashMap;
use std::time::Instant;

/// Vorwärtsstrom je Form in einem 5-m-Bin
pub(crate) type Bin = HashMap<String, f64>;

/// Siegerform eines Bins: nur Formen mit mindestens weich_min des Vorwärtsstroms; Geschützter Radfahrstreifen schlägt
/// Bussonderfahrstreifen; dann Rang (Radinfrastruktur vor Mischverkehr vor übrigen), dann Strom. None ohne Strom.
pub(crate) fn sieger(je: &Bin, weich_min: f64) -> Option<String> {
    let ges: f64 = je.values().sum();
    if ges <= 0.0 {
        return None;
    }
    let mut kand: Vec<(&String, f64)> = je.iter().map(|(f, &w)| (f, w)).filter(|x| x.1 >= weich_min * ges).collect();
    if kand.iter().any(|x| x.0 == GESCH) {
        kand.retain(|x| x.0 != BUS);
    }
    kand.iter()
        .min_by(|x, y| rang(x.0).cmp(&rang(y.0)).then(y.1.partial_cmp(&x.1).unwrap()))
        .map(|x| x.0.clone())
}

/// Label einer Richtung: die Form, die die meisten Bins gewinnt; Kreuzungsweg nur, wenn es nichts anderes gibt.
/// None, wenn kein Bin einen Sieger hat.
pub(crate) fn label(bins: &[Bin], weich_min: f64) -> Option<String> {
    let mut fo: Vec<(String, f64)> = vec![];
    for je in bins {
        if let Some(w) = sieger(je, weich_min) {
            if let Some(x) = fo.iter_mut().find(|x| x.0 == w) {
                x.1 += 1.0;
            } else {
                fo.push((w, 1.0));
            }
        }
    }
    fo.sort_by(|a, b| b.1.partial_cmp(&a.1).unwrap());
    fo.iter().find(|x| x.0 != KREUZ).or(fo.first()).map(|x| x.0.clone())
}

/// Abstand eines Punkts zu einer Polylinie
pub(crate) fn dpoly(q: P2, g: &[P2]) -> f64 {
    g.windows(2).map(|w| dist_seg(q, w[0], w[1])).fold(f64::INFINITY, f64::min)
}

/// Gelöstes Fenster für die Lesart: Abschnitte (Einheiten) mit ihrer Geometrie, Leiter (reale zuerst, dann virtuelle)
/// und Strom je Leiter
pub(crate) struct FensterLesung<'a> {
    pub ds: &'a [usize],
    pub ugs: Vec<Vec<P2>>,
    pub ls: &'a [usize],
    pub m_real: usize,
    pub leiter: &'a [Leiter],
    pub strom: &'a [f64],
}

impl<'a> FensterLesung<'a> {
    /// Weg 0 -> 1 (Leiterindizes) auf die Abschnitte verteilen: (Einheit, Leiter mit Richtung, Gewicht). Nur reale
    /// Leiter. Über mehr als zwei Abschnitte: monotone Zuordnung der Abtastpunkte (DP), je Leiter der Abschnitt mit den
    /// meisten Punkten; sonst Schnitt beim ersten Punkt, der näher am zweiten Abschnitt liegt.
    pub fn verteile(&self, seq: &[usize], w: f64) -> Vec<(usize, Vec<(usize, bool)>, f64)> {
        let (d1, d2) = (self.ds[0], *self.ds.last().unwrap());
        let (g1, g2) = (&self.ugs[0], self.ugs.last().unwrap());
        let mut out: Vec<(usize, Vec<(usize, bool)>, f64)> = vec![];
        let seq: &Vec<usize> = &seq.iter().copied().filter(|&j| j < self.m_real).collect();
        if seq.is_empty() {
            return out;
        }
        // Schritt 67: Fenster über viele Abschnitte -> monotone Zuordnung der Abtastpunkte zu den Abschnitten (DP)
        if self.ds.len() > 2 {
            let nu = self.ds.len();
            let mut proben: Vec<(usize, P2)> = vec![];
            for (ix, &j) in seq.iter().enumerate() {
                let k = self.ls[j];
                let c: Vec<P2> = if self.strom[j] > 0.0 {
                    self.leiter[k].c.clone()
                } else {
                    self.leiter[k].c.iter().rev().copied().collect()
                };
                for (q, _) in abtasten(&c, 5.0) {
                    proben.push((ix, q));
                }
            }
            let ns = proben.len();
            if ns > 0 {
                let mut kost = vec![0.0f64; nu];
                let mut von: Vec<Vec<usize>> = vec![vec![0usize; nu]; ns];
                for i in 0..ns {
                    let dv: Vec<f64> = self.ugs.iter().map(|g| dpoly(proben[i].1, g)).collect();
                    if i == 0 {
                        kost = dv;
                    } else {
                        let (mut bv, mut bj) = (f64::INFINITY, 0usize);
                        let mut neu = vec![0.0f64; nu];
                        for j in 0..nu {
                            if kost[j] < bv {
                                bv = kost[j];
                                bj = j;
                            }
                            neu[j] = dv[j] + bv;
                            von[i][j] = bj;
                        }
                        kost = neu;
                    }
                }
                let mut j = (0..nu).min_by(|a, b| kost[*a].partial_cmp(&kost[*b]).unwrap()).unwrap_or(0);
                let mut zu_ = vec![0usize; ns];
                for i in (0..ns).rev() {
                    zu_[i] = j;
                    j = von[i][j];
                }
                // je Leiter der Abschnitt mit den meisten Abtastpunkten
                let mut je_u: Vec<Vec<(usize, bool)>> = vec![vec![]; nu];
                let mut i = 0usize;
                for (ix, &jl) in seq.iter().enumerate() {
                    let mut zahl: HashMap<usize, usize> = HashMap::new();
                    while i < ns && proben[i].0 == ix {
                        *zahl.entry(zu_[i]).or_insert(0) += 1;
                        i += 1;
                    }
                    if let Some(u_) = zahl.into_iter().max_by(|a, b| a.1.cmp(&b.1).then(b.0.cmp(&a.0))).map(|x| x.0) {
                        je_u[u_].push((self.ls[jl], self.strom[jl] > 0.0));
                    }
                }
                for (ui, l_) in je_u.into_iter().enumerate() {
                    if !l_.is_empty() {
                        out.push((self.ds[ui], l_, w));
                    }
                }
            }
            return out;
        }
        // Schnitt bei b: nächste Halbkante, laufendes Maximum
        let (mut l1, mut l2): (Vec<(usize, bool)>, Vec<(usize, bool)>) = (vec![], vec![]);
        let mut stufe = 0u8;
        for &j in seq.iter() {
            let k = self.ls[j];
            let hin = self.strom[j] > 0.0;
            let c: Vec<P2> = if hin {
                self.leiter[k].c.clone()
            } else {
                self.leiter[k].c.iter().rev().copied().collect()
            };
            let (mut in1, mut in2) = (false, false);
            for (q, _) in abtasten(&c, 5.0) {
                if stufe == 0 && dpoly(q, g2) < dpoly(q, g1) {
                    stufe = 1;
                }
                if stufe == 0 {
                    in1 = true
                } else {
                    in2 = true
                }
            }
            if in1 {
                l1.push((k, hin));
            }
            if in2 {
                l2.push((k, hin));
            }
        }
        if !l1.is_empty() {
            out.push((d1, l1, w));
        }
        if !l2.is_empty() {
            out.push((d2, l2, w));
        }
        out
    }

    /// Profilweg 0 -> 1: je 5-m-Bin längs der Fensterlinie g12 die Siegerform des Vorwärtsstroms (Lesregel wie das
    /// Label), dann günstigster Weg auf dem vollen Strom mit Kosten Länge · i_ges / Strom + strafe · Meter, auf denen die
    /// Form des Leiters nicht der Siegerform seines Bins entspricht (Sonderleiter `#…` und virtuelle Leiter ganz).
    /// `rest`/`adj` wie aus Zweipol::rest_und_wege (alle Leiter, reale und virtuelle), v_len Länge der virtuellen Leiter.
    #[allow(clippy::too_many_arguments)]
    pub fn profilweg(
        &self,
        rest: &[f64],
        adj: &[Vec<(usize, usize)>],
        i_ges: f64,
        n: usize,
        g12: &[P2],
        band: f64,
        v_len: &[f64],
        weich_min: f64,
        strafe: f64,
    ) -> Option<Vec<usize>> {
        let m_real = self.m_real;
        let m0 = m_real + v_len.len();
        let len_j = |j: usize| -> f64 {
            if j < m_real {
                self.leiter[self.ls[j]].len
            } else {
                v_len[j - m_real]
            }
        };
        let cm12 = kum(g12);
        let ll12 = *cm12.last().unwrap();
        let nb = ((ll12 / 5.0).ceil() as usize).max(1);
        let mut bins: Vec<HashMap<String, f64>> = vec![HashMap::new(); nb];
        let mut zuord: Vec<Vec<(usize, bool, f64)>> = vec![vec![]; m0];
        for j in 0..m_real {
            if rest[j] <= 0.0 {
                continue;
            }
            let k = self.ls[j];
            let hin = self.strom[j] > 0.0;
            let f = if hin { &self.leiter[k].f_hin } else { &self.leiter[k].f_rueck };
            let sonder = f.starts_with('#');
            let c: Vec<P2> = if hin {
                self.leiter[k].c.clone()
            } else {
                self.leiter[k].c.iter().rev().copied().collect()
            };
            for (q, v) in abtasten(&c, 5.0) {
                let lv = v[0].hypot(v[1]);
                let (s_, dd, t) = proj(q, g12, &cm12);
                let fwd = (v[0] * t[0] + v[1] * t[1]) / lv.max(1e-9);
                if dd > band || s_ < 0.0 || s_ >= ll12 || fwd <= 0.0 {
                    continue;
                }
                let b = ((s_ / 5.0).floor() as usize).min(nb - 1);
                zuord[j].push((b, sonder, lv));
                if !sonder {
                    *bins[b].entry(f.clone()).or_insert(0.0) += self.strom[j].abs() * fwd * lv / 5.0;
                }
            }
        }
        let sieger_b: Vec<Option<String>> = bins.iter().map(|je| sieger(je, weich_min)).collect();
        let straf: Vec<f64> = (0..m0)
            .map(|j| {
                if j >= m_real {
                    return v_len[j - m_real];
                }
                let k = self.ls[j];
                let f = if self.strom[j] > 0.0 {
                    &self.leiter[k].f_hin
                } else {
                    &self.leiter[k].f_rueck
                };
                zuord[j]
                    .iter()
                    .filter(|(b, sonder, _)| match &sieger_b[*b] {
                        Some(sf) => *sonder || sf != f,
                        None => false,
                    })
                    .map(|x| x.2)
                    .sum()
            })
            .collect();
        let mut dist = vec![f64::INFINITY; n];
        let mut vor = vec![(usize::MAX, usize::MAX); n];
        let mut hp = BinaryHeap::new();
        dist[0] = 0.0;
        hp.push(Hk(0.0, 0.0, 0));
        while let Some(Hk(negd, _, u)) = hp.pop() {
            let du = -negd;
            if du > dist[u] {
                continue;
            }
            if u == 1 {
                break;
            }
            for &(v, j) in &adj[u] {
                if rest[j] <= 1e-9 * i_ges {
                    continue;
                }
                let c = du + len_j(j).max(0.1) * i_ges / rest[j] + strafe * straf[j];
                if c < dist[v] {
                    dist[v] = c;
                    vor[v] = (u, j);
                    hp.push(Hk(-c, 0.0, v));
                }
            }
        }
        if !dist[1].is_finite() {
            return None;
        }
        let mut seq = vec![];
        let mut x = 1;
        while x != 0 && seq.len() <= n {
            let (u, j) = vor[x];
            seq.push(j);
            x = u;
        }
        seq.reverse();
        Some(seq)
    }
}

/// Gelöste Fläche für die Lesart: Strom je Leiter (reale 0..m0, dann virtuelle), Leiter, Teilnetz-Knoten, Umlauf
pub(crate) struct FlaechenFeld<'a> {
    pub strom: &'a [f64],
    pub m: usize,
    pub m0: usize,
    pub lcs: &'a [&'a Leiter],
    pub ia: &'a [usize],
    pub ib: &'a [usize],
    pub ls: &'a [usize],
    pub lk: &'a HashMap<usize, usize>,
    pub n: usize,
    pub kn_xy: &'a [P2],
    pub zyk: &'a [usize],
    pub bruecke: &'a [bool],
    pub poly: &'a [P2],
    pub schluss: &'a Option<Vec<P2>>,
    pub band: f64,
    pub tf: Instant,
    pub dart_geom: &'a dyn Fn(usize) -> Vec<P2>,
    pub richtung: &'a dyn Fn(usize) -> Option<(i64, i32)>,
}

/// Lesart einer gelösten Fläche: Vorwärtsstrom je Halbkante und Bin (Label), Profilzuordnung, topologischer Schnitt
/// (Kreise, Profilkreis, Stücke je Seite, Alternativen), Zellen-Lesart als Rückfall; schreibt in e.
pub(crate) fn lies_flaeche(f: &FlaechenFeld, e: &mut FlErg, p: &IndPar) {
    let (strom, m, m0, ls, lk, n, kn_xy, zyk, bruecke, poly, schluss, band, tf) = (
        f.strom, f.m, f.m0, f.ls, f.lk, f.n, f.kn_xy, f.zyk, f.bruecke, f.poly, f.schluss, f.band, f.tf,
    );
    let (ia, ib) = (f.ia, f.ib);
    let dart_geom = f.dart_geom;
    let richtung = f.richtung;
    let lc = |j: usize| -> &Leiter { f.lcs[j] };
    let real = |j: usize, st: f64| -> Option<(usize, bool)> {
        if j < m0 {
            Some((ls[j], st >= 0.0))
        } else {
            None
        }
    };
    // Halbkanten der Fläche für die Zuordnung
    let dl: Vec<(usize, Vec<P2>, Vec<f64>, [f64; 4])> = zyk
        .iter()
        .filter(|&&d| !bruecke[d])
        .map(|&d| {
            let g = dart_geom(d);
            let cm = kum(&g);
            let mut bb = [f64::INFINITY, f64::INFINITY, f64::NEG_INFINITY, f64::NEG_INFINITY];
            for q in &g {
                bb = [bb[0].min(q[0]), bb[1].min(q[1]), bb[2].max(q[0]), bb[3].max(q[1])];
            }
            (d, g, cm, [bb[0] - band, bb[1] - band, bb[2] + band, bb[3] + band])
        })
        .collect();
    // Profilweg: je Leiter die Abtastpunkte mit (Halbkante, Bin, Sonderleiter, Meter)
    let mut zuord: Vec<Vec<(usize, usize, bool, f64)>> = if p.pfad_profil { vec![vec![]; m] } else { vec![] };
    {
        // Vorwärtsstrom je Halbkante, Bin und Form über alle realen Leiter (nächste Halbkantenlinie je Abtastpunkt)
        for j in 0..m {
            if strom[j].abs() < 1e-12 {
                continue;
            }
            let (kg, hin_g) = match real(j, strom[j]) {
                Some(x) => x,
                None => continue,
            };
            let l = lc(j);
            let hin = strom[j] >= 0.0;
            let f = if hin { &l.f_hin } else { &l.f_rueck };
            let sonder = f.starts_with('#');
            let c: Vec<P2> = if hin {
                l.c.clone()
            } else {
                l.c.iter().rev().copied().collect()
            };
            for (q, v) in abtasten(&c, 5.0) {
                let lv = v[0].hypot(v[1]);
                let mut best: Option<(f64, usize, f64, f64)> = None;
                for (di, (_, g, cm, bb)) in dl.iter().enumerate() {
                    if q[0] < bb[0] || q[0] > bb[2] || q[1] < bb[1] || q[1] > bb[3] {
                        continue;
                    }
                    let (s_, dd, t) = proj(q, g, cm);
                    if dd > band || s_ < 0.0 || s_ >= *cm.last().unwrap() {
                        continue;
                    }
                    if best.map(|b| dd < b.0).unwrap_or(true) {
                        best = Some((dd, di, s_, (v[0] * t[0] + v[1] * t[1]) / lv.max(1e-9)));
                    }
                }
                if let Some((_, di, s_, fwd)) = best {
                    if fwd <= 0.0 {
                        continue;
                    }
                    let d = dl[di].0;
                    let ent = e.vk.entry(d).or_default().entry(kg).or_insert((hin_g, 0.0));
                    ent.1 = ent.1.max(strom[j].abs() * fwd);
                    let nb = ((*dl[di].2.last().unwrap() / 5.0).ceil() as usize).max(1);
                    if p.pfad_profil {
                        zuord[j].push((d, ((s_ / 5.0).floor() as usize).min(nb - 1), sonder, lv));
                    }
                    if sonder {
                        continue;
                    }
                    let v_ = e.je.entry(d).or_insert_with(|| vec![HashMap::new(); nb]);
                    let b = ((s_ / 5.0).floor() as usize).min(nb - 1);
                    let w_ = strom[j].abs() * fwd * lv / 5.0;
                    *v_[b].entry(f.clone()).or_insert(0.0) += w_;
                }
            }
        }
    }
    let straf_m: Vec<f64> = if p.pfad_profil {
        let sieger: HashMap<usize, Vec<Option<String>>> =
            e.je.iter()
                .map(|(&d, bins)| {
                    let w: Vec<Option<String>> = bins.iter().map(|je| crate::lesart::sieger(je, p.weich_min)).collect();
                    (d, w)
                })
                .collect();
        (0..m)
            .map(|j| {
                let l = lc(j);
                let f = if strom[j] >= 0.0 { &l.f_hin } else { &l.f_rueck };
                zuord[j]
                    .iter()
                    .filter(
                        |(d, b, sonder, _)| match sieger.get(d).and_then(|w| w.get(*b)).cloned().flatten() {
                            Some(sf) => *sonder || &sf != f,
                            None => false,
                        },
                    )
                    .map(|x| x.3)
                    .sum()
            })
            .collect()
    } else {
        vec![]
    };
    // Schritt 49: Lesart je Richtung aus dem erhaltenen Flächenstrom. Leiter nach Stromvorzeichen gerichtet
    // (Kirchhoff gilt je Knoten); Zelle eines Knotens = nächste Halbkante der Fläche (Brücken-Teilflächen:
    // Seite rechts der Halbkante). Weg je Richtung vom Eintritt aus einer Nachbarzelle (erste Hälfte) bis
    // zum Austritt in eine Nachbarzelle (zweite Hälfte), Kosten Länge·Imax/|I|; später Eintritt bzw.
    // früher Austritt kostet die fehlenden Meter. Der Austrittsleiter gehört zum Weg, damit sich
    // aufeinanderfolgende Richtungen im Übergabeknoten treffen.
    let imax = e.imax.max(1e-12);
    for j in 0..m {
        if strom[j] == 0.0 {
            continue;
        }
        match real(j, strom[j]) {
            Some((k, hin)) => e.fluss.push((k, if hin { strom[j].abs() } else { -strom[j].abs() })),
            None => e.fluss_virt.push((lc(j).a, lc(j).b, strom[j], lc(j).len)),
        }
    }
    let mut loc_xy = vec![[0.0f64, 0.0]; n];
    for (&v, &i) in lk {
        loc_xy[i] = kn_xy[v];
    }
    let zelle_k: Vec<Option<usize>> = (0..n)
        .map(|i| {
            let q = loc_xy[i];
            let mut best: Option<(f64, usize)> = None;
            for (di, (_, g, cm, bb)) in dl.iter().enumerate() {
                if q[0] < bb[0] || q[0] > bb[2] || q[1] < bb[1] || q[1] > bb[3] {
                    continue;
                }
                let ll = *cm.last().unwrap();
                let (s_, dd, _) = proj_s(q, g, cm);
                let aus = if s_ < 0.0 {
                    -s_
                } else if s_ > ll {
                    s_ - ll
                } else {
                    0.0
                };
                let key = dd.abs().hypot(aus);
                if best.map(|b| key < b.0).unwrap_or(true) {
                    best = Some((key, di));
                }
            }
            best.map(|b| b.1)
        })
        .collect();
    let pfeil: Vec<Option<(usize, usize)>> = (0..m)
        .map(|j| {
            if strom[j].abs() < 1e-9 * imax || ia[j] == ib[j] {
                None
            } else if strom[j] > 0.0 {
                Some((ia[j], ib[j]))
            } else {
                Some((ib[j], ia[j]))
            }
        })
        .collect();
    let mut adj_f: Vec<Vec<(usize, usize)>> = vec![vec![]; n];
    for j in 0..m {
        if let Some((u, v)) = pfeil[j] {
            adj_f[u].push((v, j));
        }
    }
    let kost = |j: usize| -> f64 { lc(j).len.max(0.1) * imax / strom[j].abs() };
    // Schritt 57 mit Rückfall: Richtungen aus den Kreisen, nach der Zellen-Lesart eingesetzt
    let topo_zu: HashMap<usize, (Vec<(usize, bool)>, usize)> = {
        // Schritt 57: topologischer Schnitt. Sektoren = Mittelachsen-Zerlegung der Fläche (jeder Punkt gehört
        // zur nächsten Seite: Halbkanten in Umlaufreihenfolge, dahinter der Rahmen). Der Strom wird gierig in
        // Kreise mit Umlaufzahl 1 zerlegt (günstigster Kreis auf dem Reststrom, Kosten Länge·Imax/I_rest,
        // Gewicht = Engpass, abziehen, wiederholen). Jeder Kreis wird an seinen Netto-Übergängen zwischen den
        // Sektoren geschnitten (Aufstieg mit laufendem Maximum: Rückschritte bleiben im aktuellen Stück).
        // Je Richtung: Alternativen = verschiedene Stücke, Gewicht = Summe der Kreisgewichte; gewählt das schwerste.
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
        let kreuz = |c: &[P2], q: P2| -> i32 {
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
        };
        // Seiten in Umlaufreihenfolge (Rahmen ohne Ausgabe)
        let mut seiten: Vec<(Option<usize>, Vec<P2>, [f64; 4])> =
            dl.iter().map(|(d, g, _, bb)| (Some(*d), g.clone(), *bb)).collect();
        if let Some(sl) = &schluss {
            seiten.push((
                None,
                sl.clone(),
                [f64::NEG_INFINITY, f64::NEG_INFINITY, f64::INFINITY, f64::INFINITY],
            ));
        }
        let ks = seiten.len();
        let sektor = |q: P2| -> usize {
            let mut best = (f64::INFINITY, 0usize);
            for (k, (_, g, _)) in seiten.iter().enumerate() {
                for w in g.windows(2) {
                    let d = seg_d(q, w[0], w[1]);
                    if d < best.0 {
                        best = (d, k);
                    }
                }
            }
            best.1
        };
        let eps_r = 1e-6 * imax;
        let mut rest: Vec<f64> = (0..m)
            .map(|j| if pfeil[j].is_some() { strom[j].abs() } else { 0.0 })
            .collect();
        let mut zyklen: Vec<(f64, Vec<usize>)> = vec![];
        let mut profil_zi: Option<usize> = None;
        if let (Some((_, pq)), true) = (pz, ks >= 2) {
            let s_poly_ = kreuz(&poly, pq);
            if s_poly_ != 0 {
                let nk: Vec<i32> = (0..m)
                    .map(|j| match pfeil[j] {
                        Some(_) => kreuz(&lc(j).c, pq) * if strom[j] > 0.0 { 1 } else { -1 },
                        None => 0,
                    })
                    .collect();
                let fluss_strahl = |r_: &[f64]| -> f64 { (0..m).map(|j| (nk[j] * s_poly_) as f64 * r_[j]).sum::<f64>() };
                let phi0 = fluss_strahl(&rest);
                const NW: usize = 7;
                const OFF: i32 = 3;
                // Profilkreis (--ind_pfad_profil): günstigster Kreis mit Umlaufzahl 1 auf dem vollen Strom,
                // Kosten Länge·Imax/|I| + profil_strafe·Strafmeter; Gewicht 0, nur als gewählter Weg
                if p.pfad_profil {
                    let voll: Vec<f64> = rest.clone();
                    let kost_p = |j: usize| lc(j).len.max(0.1) * imax / voll[j] + p.profil_strafe * straf_m[j];
                    let mut naht: Vec<usize> = (0..m).filter(|&j| nk[j] == s_poly_ && voll[j] > eps_r).collect();
                    naht.sort_by(|a, b| kost_p(*a).partial_cmp(&kost_p(*b)).unwrap());
                    naht.truncate(12);
                    let mut best: Option<(f64, Vec<usize>)> = None;
                    for &j0 in &naht {
                        let (t0, h0) = pfeil[j0].unwrap();
                        let ns = n * NW;
                        let mut dist = vec![f64::INFINITY; ns];
                        let mut vor = vec![(usize::MAX, usize::MAX); ns];
                        let mut h = BinaryHeap::new();
                        let s0 = h0 * NW + (nk[j0] + OFF) as usize;
                        let ziel = t0 * NW + (s_poly_ + OFF) as usize;
                        dist[s0] = 0.0;
                        h.push(Hk(0.0, 0.0, s0));
                        while let Some(Hk(negd, _, x)) = h.pop() {
                            let du = -negd;
                            if du > dist[x] {
                                continue;
                            }
                            if x == ziel {
                                break;
                            }
                            let (u, wu) = (x / NW, (x % NW) as i32 - OFF);
                            for &(v, j) in &adj_f[u] {
                                if j == j0 || voll[j] <= eps_r {
                                    continue;
                                }
                                let wv = wu + nk[j];
                                if wv < -OFF || wv > OFF {
                                    continue;
                                }
                                let y = v * NW + (wv + OFF) as usize;
                                let c = du + kost_p(j);
                                if c < dist[y] {
                                    dist[y] = c;
                                    vor[y] = (x, j);
                                    h.push(Hk(-c, 0.0, y));
                                }
                            }
                        }
                        if !dist[ziel].is_finite() {
                            continue;
                        }
                        let tot = dist[ziel] + kost_p(j0);
                        if best.as_ref().map(|b| tot < b.0).unwrap_or(true) {
                            let mut seq = vec![];
                            let mut x = ziel;
                            while vor[x].0 != usize::MAX && seq.len() < ns + 2 {
                                seq.push(vor[x].1);
                                x = vor[x].0;
                            }
                            seq.reverse();
                            let mut r = vec![j0];
                            r.extend(seq);
                            best = Some((tot, r));
                        }
                    }
                    if let Some((_, r)) = best {
                        profil_zi = Some(zyklen.len());
                        zyklen.push((0.0, r));
                    }
                }
                for _ in 0..p.topo_n {
                    let mut naht: Vec<usize> = (0..m).filter(|&j| nk[j] == s_poly_ && rest[j] > eps_r).collect();
                    naht.sort_by(|a, b| rest[*b].partial_cmp(&rest[*a]).unwrap());
                    naht.truncate(6);
                    let mut best: Option<(f64, Vec<usize>)> = None;
                    for &j0 in &naht {
                        let (t0, h0) = pfeil[j0].unwrap();
                        let ns = n * NW;
                        let mut dist = vec![f64::INFINITY; ns];
                        let mut vor = vec![(usize::MAX, usize::MAX); ns];
                        let mut h = BinaryHeap::new();
                        let s0 = h0 * NW + (nk[j0] + OFF) as usize;
                        let ziel = t0 * NW + (s_poly_ + OFF) as usize;
                        dist[s0] = 0.0;
                        h.push(Hk(0.0, 0.0, s0));
                        while let Some(Hk(negd, _, x)) = h.pop() {
                            let du = -negd;
                            if du > dist[x] {
                                continue;
                            }
                            if x == ziel {
                                break;
                            }
                            let (u, wu) = (x / NW, (x % NW) as i32 - OFF);
                            for &(v, j) in &adj_f[u] {
                                if j == j0 || rest[j] <= eps_r {
                                    continue;
                                }
                                let wv = wu + nk[j];
                                if wv < -OFF || wv > OFF {
                                    continue;
                                }
                                let y = v * NW + (wv + OFF) as usize;
                                let c = du + lc(j).len.max(0.1) * imax / rest[j];
                                if c < dist[y] {
                                    dist[y] = c;
                                    vor[y] = (x, j);
                                    h.push(Hk(-c, 0.0, y));
                                }
                            }
                        }
                        if !dist[ziel].is_finite() {
                            continue;
                        }
                        let tot = dist[ziel] + lc(j0).len.max(0.1) * imax / rest[j0];
                        if best.as_ref().map(|b| tot < b.0).unwrap_or(true) {
                            let mut seq = vec![];
                            let mut x = ziel;
                            while vor[x].0 != usize::MAX && seq.len() < ns + 2 {
                                seq.push(vor[x].1);
                                x = vor[x].0;
                            }
                            seq.reverse();
                            let mut r = vec![j0];
                            r.extend(seq);
                            best = Some((tot, r));
                        }
                    }
                    let r = match best {
                        Some(b) => b.1,
                        None => break,
                    };
                    let b = r.iter().map(|&j| rest[j]).fold(f64::INFINITY, f64::min);
                    for &j in &r {
                        rest[j] = (rest[j] - b).max(0.0);
                    }
                    zyklen.push((b, r));
                    if fluss_strahl(&rest) < p.topo_rest * phi0 {
                        break;
                    }
                }
            }
        }
        // Schnitt je Kreis: Stücke je Seite (ein Kreis, der einen Sektor überspringt, gibt dieser Seite nichts)
        let mut alt_k: HashMap<usize, Vec<(Vec<(usize, bool)>, f64, Vec<usize>)>> = HashMap::new();
        for (zi, (w_z, r)) in zyklen.iter().enumerate() {
            let mut sm: Vec<(usize, usize)> = vec![];
            for (t, &j) in r.iter().enumerate() {
                let l = lc(j);
                let c: Vec<P2> = if strom[j] >= 0.0 {
                    l.c.clone()
                } else {
                    l.c.iter().rev().copied().collect()
                };
                for (q, _) in abtasten(&c, 5.0) {
                    sm.push((sektor(q), t));
                }
            }
            let ns_ = sm.len();
            if ns_ == 0 {
                continue;
            }
            let s0 = (0..ns_).find(|&i| sm[i].0 != sm[(i + ns_ - 1) % ns_].0).unwrap_or(0);
            let z0 = sm[s0].0;
            let (mut lift, mut maxl, mut zp) = (0i64, 0i64, z0);
            let mut stuecke: Vec<(i64, Vec<usize>)> = vec![];
            for i in 0..ns_ {
                let (z, t) = sm[(s0 + i) % ns_];
                let mut dz = ((z + ks - zp) % ks) as i64;
                if dz > ks as i64 / 2 {
                    dz -= ks as i64;
                }
                lift += dz;
                zp = z;
                maxl = maxl.max(lift);
                match stuecke.last_mut() {
                    Some((lv, ts)) if *lv == maxl => {
                        if ts.last() != Some(&t) {
                            ts.push(t);
                        }
                    }
                    _ => {
                        // Übergangsleiter gehört zu beiden Stücken
                        let mut ts = vec![];
                        if let Some((_, alt_ts)) = stuecke.last() {
                            if alt_ts.last() == Some(&t) {
                                ts.push(t);
                            }
                        }
                        if ts.is_empty() {
                            ts.push(t);
                        }
                        stuecke.push((maxl, ts));
                    }
                }
            }
            // Stufen >= ks gehören zur Seite der Stufe - ks (vor deren Anfang)
            let mut je_seite: HashMap<usize, Vec<usize>> = HashMap::new();
            let mut spaet: Vec<(usize, Vec<usize>)> = vec![];
            for (lv, ts) in stuecke {
                let k = ((z0 as i64 + lv).rem_euclid(ks as i64)) as usize;
                if lv >= ks as i64 {
                    spaet.push((k, ts));
                } else {
                    je_seite.entry(k).or_default().extend(ts);
                }
            }
            for (k, mut ts) in spaet {
                ts.extend(je_seite.remove(&k).unwrap_or_default());
                je_seite.insert(k, ts);
            }
            for (k, ts) in je_seite {
                let d = match seiten[k].0 {
                    Some(d) => d,
                    None => continue,
                };
                if richtung(d).is_none() {
                    continue;
                }
                let liste: Vec<(usize, bool)> = ts.iter().filter_map(|&t| real(r[t], strom[r[t]])).collect();
                if liste.is_empty() {
                    continue;
                }
                let v = alt_k.entry(k).or_default();
                match v.iter_mut().find(|x| x.0 == liste) {
                    Some(x) => {
                        x.1 += w_z;
                        x.2.push(zi);
                    }
                    None => v.push((liste, *w_z, vec![zi])),
                }
            }
        }
        let (mut n_mit, mut n_ohne) = (0usize, 0usize);
        let mut eng_min = f64::INFINITY;
        for (k, s) in seiten.iter().enumerate() {
            let d = match s.0 {
                Some(d) => d,
                None => continue,
            };
            if richtung(d).is_none() {
                continue;
            }
            match alt_k.get_mut(&k) {
                Some(v) if !v.is_empty() => {
                    v.sort_by(|a, b| b.1.partial_cmp(&a.1).unwrap());
                    let summe: f64 = v.iter().map(|x| x.1).sum();
                    n_mit += 1;
                    eng_min = eng_min.min(v[0].1);
                    let (gewaehlt, art_) = match profil_zi.and_then(|pz_| v.iter().find(|x| x.2.contains(&pz_))) {
                        Some(x) => (x.0.clone(), "profil"),
                        None => (v[0].0.clone(), "kreis"),
                    };
                    e.zu_art.insert(d, art_);
                    e.zu.insert(d, (gewaehlt, v.len()));
                    for (rang, (liste, w_, _)) in v.iter().enumerate() {
                        e.alt.push((d, rang + 1, *w_, w_ / summe.max(1e-12), liste.clone()));
                    }
                }
                _ => n_ohne += 1,
            }
        }
        e.umlauf_n = (n_mit, n_ohne);
        e.engpass = if eng_min.is_finite() { eng_min } else { 0.0 };
        e.zeit = tf.elapsed().as_secs_f64();
        // Rückfall je Richtung: Seiten ohne Kreis-Stück liest die Zellen-Lesart unten
        std::mem::take(&mut e.zu)
    };
    // Umlauf durch alle Zellen der Fläche in Umlaufreihenfolge (leere Zellen übersprungen): innerhalb
    // einer Zelle deren Leiter, zwischen Zellen nur Übergänge aus der zweiten Hälfte der einen in die
    // erste Hälfte der nächsten; günstigster Weg (Länge·Imax/|I|), dann am Endübergang geschlossen.
    // Jede Richtung erhält ihren Abschnitt -> aufeinanderfolgende Richtungen treffen sich.
    let nd = dl.len();
    let mut belegt = vec![false; nd];
    for z in zelle_k.iter().flatten() {
        belegt[*z] = true;
    }
    let voll: Vec<usize> = (0..nd).filter(|&k| belegt[k]).collect();
    let mut rang_z = vec![usize::MAX; nd];
    for (r, &k) in voll.iter().enumerate() {
        rang_z[k] = r;
    }
    let nv = voll.len();
    // Übergang j: aus Zelle za in eine der nächsten drei belegten Zellen zb (Sprung über höchstens zwei)
    let uebergang = |j: usize| -> Option<(usize, usize)> {
        let (u, v) = pfeil[j]?;
        let (za, zb) = (zelle_k[u]?, zelle_k[v]?);
        if za == zb || nv < 2 {
            return None;
        }
        let schritt = (rang_z[zb] + nv - rang_z[za]) % nv;
        if schritt == 0 || schritt > 3.min(nv - 1) {
            return None;
        }
        Some((za, zb))
    };
    let mut umlauf: Option<Vec<usize>> = None;
    if nv >= 2 {
        // Schnitt: Zellgrenze mit dem stärksten Übergang; Zelle 0 = Zelle dahinter
        let mut best_j: Option<usize> = None;
        for j in 0..m {
            if uebergang(j).is_some() && best_j.map(|b| strom[j].abs() > strom[b].abs()).unwrap_or(true) {
                best_j = Some(j);
            }
        }
        if let Some(bj) = best_j {
            let (_, z_erst) = uebergang(bj).unwrap();
            let rel = |z: usize| (rang_z[z] + nv - rang_z[z_erst]) % nv;
            // Ringlauf ab Startknoten(en) in z_erst bis zu einem Übergang z_letzt -> z_erst (feste: nur j_fest)
            let lauf_ring = |starts: &[usize], j_fest: Option<usize>| -> Option<Vec<usize>> {
                let mut dist = vec![f64::INFINITY; n];
                let mut vor = vec![(usize::MAX, usize::MAX); n];
                let mut h = BinaryHeap::new();
                for &v0 in starts {
                    dist[v0] = 0.0;
                    h.push(Hk(0.0, 0.0, v0));
                }
                let mut ziel: Option<(f64, usize, usize)> = None;
                while let Some(Hk(negd, _, u)) = h.pop() {
                    let du = -negd;
                    if du > dist[u] {
                        continue;
                    }
                    if ziel.map(|z| du >= z.0).unwrap_or(false) {
                        break;
                    }
                    let zu_ = zelle_k[u].unwrap();
                    for &(v, j) in &adj_f[u] {
                        let c = du + kost(j);
                        let zv = match zelle_k[v] {
                            Some(z) => z,
                            None => continue,
                        };
                        if zv == zu_ {
                            if c < dist[v] {
                                dist[v] = c;
                                vor[v] = (u, j);
                                h.push(Hk(-c, 0.0, v));
                            }
                        } else if let Some((za, zb)) = uebergang(j) {
                            if rel(zb) <= rel(za) && zb != z_erst {
                                continue;
                            }
                            if zb == z_erst {
                                if j_fest.map(|f| f == j).unwrap_or(true) && ziel.map(|z| c < z.0).unwrap_or(true) {
                                    ziel = Some((c, u, j));
                                }
                            } else if c < dist[v] {
                                dist[v] = c;
                                vor[v] = (u, j);
                                h.push(Hk(-c, 0.0, v));
                            }
                        }
                    }
                }
                let (_, u_end, j_end) = ziel?;
                let mut seq = vec![j_end];
                let mut v = u_end;
                let mut guard = 0;
                while vor[v].0 != usize::MAX && guard < m + 2 {
                    seq.push(vor[v].1);
                    v = vor[v].0;
                    guard += 1;
                }
                seq.reverse();
                Some(seq)
            };
            let starts: Vec<usize> = (0..m)
                .filter(|&j| uebergang(j).map(|x| x.1 == z_erst).unwrap_or(false))
                .map(|j| pfeil[j].unwrap().1)
                .collect();
            if let Some(r1) = lauf_ring(&starts, None) {
                let j_end = *r1.last().unwrap();
                let v_end = pfeil[j_end].unwrap().1;
                umlauf = lauf_ring(&[v_end], Some(j_end)).or(Some(r1));
            }
        }
    }
    // Abschnitt je Zelle: Leiter nach der Zelle ihres Anfangsknotens (Übergang gehört zur abgebenden Zelle)
    let mut abschnitt: HashMap<usize, Vec<usize>> = HashMap::new();
    if let Some(r) = &umlauf {
        for &j in r {
            if let Some(z) = zelle_k[pfeil[j].unwrap().0] {
                abschnitt.entry(z).or_default().push(j);
            }
        }
    }
    let mut n_umlauf = 0usize;
    let mut n_suche = 0usize;
    let mut eng_min = f64::INFINITY;
    for (di, (d, g, cm, _)) in dl.iter().enumerate() {
        if richtung(*d).is_none() {
            continue;
        }
        let ll = *cm.last().unwrap();
        let st = |i: usize| -> f64 { proj(loc_xy[i], g, cm).0 };
        let in_z = |i: usize| zelle_k[i] == Some(di);
        // Suche: start = Some(Knoten) oder freier Eintritt; ende = Some(Austrittsleiter) oder freier Austritt
        let suche = |start: Option<usize>, ende: Option<usize>| -> Option<Vec<usize>> {
            let mut dist = vec![f64::INFINITY; n];
            let mut vor = vec![(usize::MAX, usize::MAX); n];
            let mut h = BinaryHeap::new();
            match start {
                Some(v0) => {
                    dist[v0] = 0.0;
                    h.push(Hk(0.0, 0.0, v0));
                }
                None => {
                    for j in 0..m {
                        if let Some((u, v)) = pfeil[j] {
                            if !in_z(u) && in_z(v) {
                                let s0 = st(v);
                                if s0 <= 0.5 * ll && s0.max(0.0) < dist[v] {
                                    dist[v] = s0.max(0.0);
                                    h.push(Hk(-dist[v], 0.0, v));
                                }
                            }
                        }
                    }
                }
            }
            let ziel_u = ende.map(|j| pfeil[j].unwrap().0);
            let mut ziel: Option<(f64, usize, usize)> = None;
            while let Some(Hk(negd, _, u)) = h.pop() {
                let du = -negd;
                if du > dist[u] {
                    continue;
                }
                if ziel.map(|z| du >= z.0).unwrap_or(false) {
                    break;
                }
                if Some(u) == ziel_u {
                    ziel = Some((du, u, ende.unwrap()));
                    break;
                }
                for &(v, j) in &adj_f[u] {
                    let c = du + kost(j);
                    if in_z(v) {
                        if c < dist[v] {
                            dist[v] = c;
                            vor[v] = (u, j);
                            h.push(Hk(-c, 0.0, v));
                        }
                    } else if ende.is_none() {
                        let s1 = st(v);
                        if s1 >= 0.5 * ll {
                            let cz = c + (ll - s1).max(0.0);
                            if ziel.map(|z| cz < z.0).unwrap_or(true) {
                                ziel = Some((cz, u, j));
                            }
                        }
                    }
                }
            }
            let (_, u_end, j_end) = ziel?;
            let mut seq = vec![j_end];
            let mut v = u_end;
            let mut guard = 0;
            while vor[v].0 != usize::MAX && guard < m + 2 {
                seq.push(vor[v].1);
                v = vor[v].0;
                guard += 1;
            }
            seq.reverse();
            Some(seq)
        };
        let seq = match abschnitt.get(&di) {
            Some(a_) if !a_.is_empty() => {
                n_umlauf += 1;
                Some(a_.clone())
            }
            _ => {
                n_suche += 1;
                suche(None, None)
            }
        };
        if let Some(seq) = seq {
            eng_min = eng_min.min(seq.iter().map(|&j| strom[j].abs()).fold(f64::INFINITY, f64::min));
            let liste: Vec<(usize, bool)> = seq.iter().filter_map(|&j| real(j, strom[j])).collect();
            if !liste.is_empty() {
                e.zu.insert(*d, (liste, 1));
                e.zu_art.entry(*d).or_insert("zelle");
            }
        }
    }
    e.umlauf_n = (n_umlauf, n_suche);
    {
        let tz = topo_zu;
        let n_t = tz.len();
        for (d, v) in tz {
            e.zu.insert(d, v);
        }
        e.umlauf_n = (n_t, e.zu.len().saturating_sub(n_t));
    }
    e.engpass = if eng_min.is_finite() { eng_min } else { 0.0 };
    e.zeit = tf.elapsed().as_secs_f64();
}

/// Gelöste Brückenschleife für die Lesart: Strom je Leiter (reale 0..m0), Linie der Richtung (c, kumuliert cm, Länge
/// ll), Bins, Start- und Endknoten, Punkttest des Flussgebiets
pub(crate) struct BrueckenFeld<'a> {
    pub strom: &'a [f64],
    pub ia: &'a [usize],
    pub ib: &'a [usize],
    pub m0: usize,
    pub ls: &'a [usize],
    pub leiter: &'a [Leiter],
    pub c: &'a [P2],
    pub cm: &'a [f64],
    pub ll: f64,
    pub n: usize,
    pub nb: usize,
    pub k_start: usize,
    pub k_ende: usize,
    pub bin: &'a dyn Fn(f64) -> usize,
    pub ok_pt: &'a dyn Fn(P2) -> bool,
}

/// Lesart einer Brückenschleife: Vorwärtsstrom je Bin und Form längs der Fahrtrichtung (beide Seiten), Strom je Leiter,
/// dominanter Weg Start -> Ende über die Stromrichtung (Kosten Länge / Strom); None ohne Weg
#[allow(clippy::type_complexity)]
pub(crate) fn lies_bruecke(f: &BrueckenFeld) -> (Vec<Bin>, HashMap<usize, (bool, f64)>, Option<Vec<(usize, bool)>>) {
    let (strom, ia, ib, m0, ls, leiter, c, cm, ll, n, nb, k_start, k_ende) = (
        f.strom, f.ia, f.ib, f.m0, f.ls, f.leiter, f.c, f.cm, f.ll, f.n, f.nb, f.k_start, f.k_ende,
    );
    let bin = f.bin;
    let ok_pt = f.ok_pt;
    // Vorwärtsstrom je Bin und Form längs der Fahrtrichtung, beide Seiten
    let mut je: Vec<HashMap<String, f64>> = vec![HashMap::new(); nb];
    let mut vk: HashMap<usize, (bool, f64)> = HashMap::new();
    for j in 0..m0 {
        if strom[j].abs() < 1e-12 {
            continue;
        }
        let lt = &leiter[ls[j]];
        let hin = strom[j] >= 0.0;
        let f = if hin { &lt.f_hin } else { &lt.f_rueck };
        let sonder = f.starts_with('#');
        let sg = strom[j].signum();
        for (q, dv) in abtasten(&lt.c, 5.0) {
            let (s_, _, t) = proj_s(q, &c, &cm);
            if s_ < 0.0 || s_ >= ll || !ok_pt(q) {
                continue;
            }
            let lv = dv[0].hypot(dv[1]).max(1e-9);
            let fl = sg * (t[0] * dv[0] + t[1] * dv[1]) / lv;
            if fl <= 0.0 {
                continue;
            }
            let e = vk.entry(ls[j]).or_insert((hin, 0.0));
            e.1 = e.1.max(strom[j].abs() * fl);
            if !sonder {
                *je[bin(s_)].entry(f.clone()).or_insert(0.0) += strom[j].abs() * fl * lv / 5.0;
            }
        }
    }
    // dominanter Weg Start -> Ende über die Stromrichtung (Kosten Länge / Strom)
    let mut adj: Vec<Vec<(usize, usize)>> = vec![vec![]; n];
    for j in 0..m0 {
        if strom[j].abs() < 1e-12 || ia[j] == ib[j] {
            continue;
        }
        let (u, v) = if strom[j] > 0.0 { (ia[j], ib[j]) } else { (ib[j], ia[j]) };
        adj[u].push((v, j));
    }
    let mut dist = vec![f64::INFINITY; n];
    let mut vor = vec![(usize::MAX, usize::MAX); n];
    dist[k_start] = 0.0;
    let mut h = BinaryHeap::new();
    h.push(Hk(0.0, 0.0, k_start));
    while let Some(Hk(negd, _, u)) = h.pop() {
        let du = -negd;
        if du > dist[u] {
            continue;
        }
        if u == k_ende {
            break;
        }
        for &(v, j) in &adj[u] {
            let cst = du + leiter[ls[j]].len / strom[j].abs().max(1e-12);
            if cst < dist[v] {
                dist[v] = cst;
                vor[v] = (u, j);
                h.push(Hk(-cst, 0.0, v));
            }
        }
    }
    if !dist[k_ende].is_finite() {
        return (je, vk, None);
    }
    let mut liste: Vec<(usize, bool)> = vec![];
    let mut v = k_ende;
    let mut guard = 0;
    while v != k_start && guard < m0 + 2 {
        let (u, j) = vor[v];
        liste.push((ls[j], strom[j] >= 0.0));
        v = u;
        guard += 1;
    }
    liste.reverse();
    (je, vk, Some(liste))
}
