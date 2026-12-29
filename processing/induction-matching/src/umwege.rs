//! Alternativen als Umwege vom fertigen Weg (--ind_alt_umweg x): jeder Leiter aus TILDA routing neben dem Weg (erlaubte Richtung, höchstens
//! --ind_alt_abstand vom RVN), der mit höchstens x zusätzlichen Metern befahrbar ist. Zusätzliche Meter = Hinweg + Leiter + Rückweg − ersetztes Stück des Wegs.
//! Mit L = Weglänge bis zum Knoten sind das A(von) + Länge + B(nach): A = kleinstes L + Hinweg, B = kleinster Rückweg − L, je eine Suche.

use crate::dag::E;
use crate::suche::{AltWeg, Feld};
use std::collections::{BTreeMap, BinaryHeap, HashSet};

pub(crate) type Glied = (usize, bool);
/// Umweg: Stelle des Wegs am Anfang und am Ende, zusätzliche Kosten, Glieder
pub(crate) type Umweg = (usize, usize, f64, Vec<Glied>);
/// Umlaufzustände je Knoten: −OFF bis OFF
const OFF: i32 = 3;
const NW: usize = 7;

/// kürzeste Wege von (vor) bzw. zu allen Stellen des Wegs: je Zustand Wert, Leiter davor bzw. danach, Stelle am Weg
struct Baum {
    d: Vec<f64>,
    ueber: Vec<Option<Glied>>,
    stelle: Vec<i64>,
}

impl Feld<'_> {
    fn baum(&self, start: &[(usize, f64, i64)], netz: &[Vec<Glied>], vor: bool, kost: &[[f64; 2]]) -> Baum {
        let ns = self.n * NW;
        let mut b = Baum { d: vec![f64::INFINITY; ns], ueber: vec![None; ns], stelle: vec![0; ns] };
        for &(s, d, i) in start {
            if d < b.d[s] {
                (b.d[s], b.stelle[s]) = (d, i);
            }
        }
        let mut h: BinaryHeap<E> = start.iter().map(|x| E(b.d[x.0], x.0)).collect();
        while let Some(E(d, s)) = h.pop() {
            if d > b.d[s] {
                continue;
            }
            for &g in &netz[s / NW] {
                let w = (s % NW) as i32 - OFF + if vor { self.kreuz(g) } else { -self.kreuz(g) };
                if !(-OFF..=OFF).contains(&w) {
                    continue;
                }
                let (von, nach) = self.enden(g);
                let t = (if vor { nach } else { von }) * NW + (w + OFF) as usize;
                let dt = d + kost[g.0][usize::from(!g.1)];
                if dt < b.d[t] - 1e-9 {
                    (b.d[t], b.ueber[t], b.stelle[t]) = (dt, Some(g), b.stelle[s]);
                    h.push(E(dt, t));
                }
            }
        }
        b
    }

    /// Umwege (von, bis, zusätzliche Meter, Glieder), Stellen = Glieder des Wegs davor; im Kreis reicht `bis` über das Ende hinaus.
    /// Je Leiter der kürzeste, höchstens `abstand` Meter vom RVN (0 = ohne Grenze), gleiche einmal; Hin- und Rückweg über denselben Leiter (Sackgasse) gilt nicht
    pub(crate) fn umwege(&self, weg: &[Glied], x: f64, abstand: f64) -> Vec<Umweg> {
        let auf: HashSet<usize> = weg.iter().map(|g| g.0).collect();
        let frei: Vec<Glied> = (0..self.z.len())
            .filter(|&j| self.ia[j] != self.ib[j] && !auf.contains(&j) && (abstand <= 0.0 || self.z[j].d2 <= abstand * abstand))
            .filter_map(|j| self.z[j].real.filter(|l| l.routing).map(|l| (j, l)))
            .flat_map(|(j, l)| [true, false].into_iter().filter(|&ab| !l.gegen(ab)).map(move |ab| (j, ab)))
            .collect();
        let laenge: Vec<[f64; 2]> = self.z.iter().map(|z| [z.len; 2]).collect();
        let mut alle: BTreeMap<(usize, usize, Vec<Glied>), f64> = BTreeMap::new();
        for (_, (i, k, m, c)) in self.umwege_ueber(weg, &frei, &frei, x, &laenge) {
            alle.insert((i, k, c), m);
        }
        alle.into_iter().map(|((i, k, c), m)| (i, k, m, c)).collect()
    }

    /// je Ziel und Umlaufzustand der günstigste Umweg über dieses Glied im Netz der freien Glieder, höchstens x zusätzliche Kosten
    pub(crate) fn umwege_ueber(&self, weg: &[Glied], frei: &[Glied], ziele: &[Glied], x: f64, kost: &[[f64; 2]]) -> Vec<(Glied, Umweg)> {
        let n = weg.len();
        let preis = |g: Glied| kost[g.0][usize::from(!g.1)];
        let (mut aus, mut ein) = (vec![vec![]; self.n], vec![vec![]; self.n]);
        for &g in frei {
            let (a, b) = self.enden(g);
            aus[a].push(g);
            ein[b].push(g);
        }
        // Stellen des Wegs: Zustand, Länge bis dorthin; im Kreis auch die Runde davor und danach
        let ganz: f64 = weg.iter().map(|&g| preis(g)).sum();
        let mut stellen: Vec<(usize, f64, i64)> = vec![];
        for r in if let Some(k) = &self.kreis { (-1..=1).map(|r| (r, r as i32 * k.1)).collect() } else { vec![(0i64, 0)] } {
            let (mut l, mut w) = (r.0 as f64 * ganz, r.1);
            for i in 0..=n {
                let v = if i < n { self.enden(weg[i]).0 } else { self.enden(weg[n - 1]).1 };
                if (-OFF..=OFF).contains(&w) && (i < n || self.kreis.is_none()) {
                    stellen.push((v * NW + (w + OFF) as usize, l, r.0 * n as i64 + i as i64));
                }
                if i < n {
                    l += preis(weg[i]);
                    w += self.kreuz(weg[i]);
                }
            }
        }
        let a = self.baum(&stellen, &aus, true, kost);
        let zurueck: Vec<_> = stellen.iter().map(|s| (s.0, -s.1, s.2)).collect();
        let b = self.baum(&zurueck, &ein, false, kost);
        let mut alle = vec![];
        for &g in ziele {
            let (u, v) = self.enden(g);
            for w in -OFF..=OFF {
                let w2 = w + self.kreuz(g);
                if !(-OFF..=OFF).contains(&w2) {
                    continue;
                }
                let (mut s, mut t) = (u * NW + (w + OFF) as usize, v * NW + (w2 + OFF) as usize);
                let mehr = a.d[s] + preis(g) + b.d[t];
                let (i, k) = (a.stelle[s], b.stelle[t]);
                if !mehr.is_finite() || !(mehr <= x + 1e-6) || !(0..n as i64).contains(&i) || k <= i || k - i >= n as i64 && self.kreis.is_some() {
                    continue;
                }
                let mut c = vec![g];
                while let Some(e) = a.ueber[s] {
                    c.push(e);
                    s = self.enden(e).0 * NW + ((s % NW) as i32 - self.kreuz(e)) as usize;
                }
                c.reverse();
                while let Some(e) = b.ueber[t] {
                    c.push(e);
                    t = self.enden(e).1 * NW + ((t % NW) as i32 + self.kreuz(e)) as usize;
                }
                let mut da = HashSet::new();
                if c.iter().all(|e| da.insert(e.0)) {
                    alle.push((g, (i as usize, k as usize, mehr, c)));
                }
            }
        }
        alle
    }

    /// Umwege in ganze Wege eingesetzt: jeder Weg bekommt so viele, wie ohne Überschneidung passen. Gewicht 1 auf dem Weg, exp(−mehr / x) auf dem
    /// Umweg; der Weg selbst zuerst
    pub fn umweg_alternativen(&self, weg: &[Glied], x: f64, abstand: f64) -> Vec<AltWeg> {
        let n = weg.len();
        let haupt: AltWeg = weg.iter().map(|&(j, ab)| (j, ab, 1.0)).collect();
        let mut reihen: Vec<Vec<Umweg>> = vec![];
        for u in self.umwege(weg, x, abstand) {
            match reihen.iter_mut().find(|r| r.last().is_some_and(|l| l.1 <= u.0) && (u.1 <= n || u.1 - n <= r[0].0)) {
                Some(r) => r.push(u),
                None => reihen.push(vec![u]),
            }
        }
        let mut aus = vec![haupt.clone()];
        for r in reihen {
            // ein Umweg über das Ende des Kreises ersetzt auch den Anfang des Wegs
            let ab = r.last().map_or(0, |u| u.1.saturating_sub(n));
            let (mut w, mut p): (AltWeg, usize) = (vec![], ab);
            for (i, k, mehr, c) in r {
                w.extend(&haupt[p..i]);
                w.extend(c.into_iter().map(|(j, hin)| (j, hin, (-mehr.max(0.0) / x).exp())));
                p = k;
            }
            w.extend(haupt.get(p..).unwrap_or_default());
            aus.push(w);
        }
        aus
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::formen::MISCH;
    use crate::netz::Leiter;
    use crate::suche::Zweig;

    fn l() -> Leiter {
        Leiter { kante: 1, a: 0, b: 0, c: vec![[0.0, 0.0], [1.0, 0.0]], len: 0.0, beide: true, f_hin: MISCH.into(), f_rueck: MISCH.into(), routing: true, schild: [false; 2], nebenweg: false, ohne_zugang: false }
    }

    fn feld<T>(g: &[(usize, usize, f64)], art: &[(usize, Leiter)], kreis: Option<Vec<i32>>, f: impl Fn(&Feld) -> T) -> T {
        let (ia, ib): (Vec<usize>, Vec<usize>) = g.iter().map(|g| (g.0, g.1)).unzip();
        let le: Vec<Leiter> = (0..g.len()).map(|j| art.iter().find(|a| a.0 == j).map_or(l(), |a| a.1.clone())).collect();
        let z = g.iter().zip(&le).map(|(g, l)| Zweig { theta: (0.0, 0.0), len: g.2, real: Some(l), d2: 0.0 }).collect();
        f(&Feld { n: 10, ia: &ia, ib: &ib, z, umfang: 100.0, kreis: kreis.map(|k| (k, 1)) })
    }

    /// Weg 0-2-3-1 (20, 60, 20 m); Parallelweg 2-4-5-3 mit 10 + 60 + 15 m (25 m mehr); Sackgasse 3-6 (5 m)
    const G: [(usize, usize, f64); 7] = [(0, 2, 20.0), (2, 3, 60.0), (3, 1, 20.0), (2, 4, 10.0), (4, 5, 60.0), (5, 3, 15.0), (3, 6, 5.0)];
    const W: [Glied; 3] = [(0, true), (1, true), (2, true)];

    #[test]
    fn umweg_von_hand() {
        let u = |x: f64| feld(&G, &[], None, |f| f.umwege(&W, x, 30.0));
        assert_eq!(u(25.0), vec![(1, 2, 25.0, vec![(3, true), (4, true), (5, true)])]);
        assert!(u(24.9).is_empty());
        // gegen die Einbahn, außerhalb von routing
        let ein = Leiter { beide: false, ..l() };
        let g = { let mut g = G; g[4] = (5, 4, 60.0); g };
        assert!(feld(&g, &[(4, ein)], None, |f| f.umwege(&W, 25.0, 30.0)).is_empty());
        assert!(feld(&G, &[(4, Leiter { routing: false, ..l() })], None, |f| f.umwege(&W, 25.0, 30.0)).is_empty());
    }

    /// Parallelweg 32 m vom RVN: nur ohne Grenze oder mit einer weiteren
    #[test]
    fn abstand_von_hand() {
        let u = |g: f64| {
            feld(&G, &[], None, |f| {
                let z = f.z.iter().enumerate().map(|(j, x)| Zweig { d2: if j == 4 { 32.0 * 32.0 } else { 0.0 }, theta: x.theta, len: x.len, real: x.real }).collect();
                Feld { n: f.n, ia: f.ia, ib: f.ib, z, umfang: f.umfang, kreis: None }.umwege(&W, 25.0, g).len()
            })
        };
        assert_eq!([30.0, 35.0, 0.0].map(u), [0, 1, 1]);
    }

    /// zwei Umwege nacheinander kommen in denselben Weg, ein dritter daneben in den nächsten
    #[test]
    fn eingesetzt() {
        let g = [(0, 2, 20.0), (2, 3, 60.0), (3, 1, 20.0), (0, 2, 22.0), (3, 1, 21.0), (0, 2, 24.0)];
        let a = feld(&g, &[], None, |f| f.umweg_alternativen(&W, 10.0, 30.0));
        let j: Vec<Vec<usize>> = a.iter().map(|w| w.iter().map(|x| x.0).collect()).collect();
        assert_eq!(j, vec![vec![0, 1, 2], vec![3, 1, 4], vec![5, 1, 2]]);
        assert!((a[1][0].2 - (-0.2f64).exp()).abs() < 1e-9 && a[1][1].2 == 1.0);
    }

    /// Umlauf 0-1-2-3 zu je 25 m: Abkürzung über das Ende (3 nach 1) mit der Naht gilt, ohne sie (andere Seite des Profilpunkts) nicht
    #[test]
    fn umlauf() {
        let g = [(0, 1, 25.0), (1, 2, 25.0), (2, 3, 25.0), (3, 0, 25.0), (3, 1, 55.0)];
        let w: Vec<Glied> = (0..4).map(|j| (j, true)).collect();
        let u = |kr: i32| feld(&g, &[(4, Leiter { beide: false, ..l() })], Some(vec![1, 0, 0, 0, kr]), |f| (f.umwege(&w, 10.0, 30.0), f.umweg_alternativen(&w, 10.0, 30.0)));
        let (a, b) = u(1);
        assert_eq!(a, vec![(3, 5, 5.0, vec![(4, true)])]);
        assert_eq!(b[1].iter().map(|x| x.0).collect::<Vec<_>>(), vec![1, 2, 4]);
        assert!(u(0).0.is_empty());
    }
}
