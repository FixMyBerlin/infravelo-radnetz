//! Komponente lesart: aus einem gelösten Strom Wege, Alternativen und Labels je RVN-Richtung lesen.
//! Hier zunächst die Lesregel der Führungsform (Siegerform je 5-m-Bin, Label einer Richtung).

use crate::geo::P2;
use crate::induktion::{abtasten, dist_seg, rang, BUS, GESCH, KREUZ};
use crate::netz::Leiter;
use std::collections::HashMap;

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
}
