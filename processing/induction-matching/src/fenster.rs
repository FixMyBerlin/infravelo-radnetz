//! Fenster: günstigster Weg zwischen den Sammelschienen an den Enden einer Kette von Abschnitten, auf die Abschnitte verteilt.

use crate::geo::*;
use crate::kontext::*;
use crate::lesart::{Anteil, Zuordnung};
use crate::suche::{Feld, Zweig, ALT_MIN};
use rayon::prelude::*;
use std::collections::{HashMap, HashSet};

/// Ergebnis eines Fensters: gewählter Weg und Alternativen (mit Gewicht) je Halbkante, Lückenstücke des Wegs (Halbkante, Geometrie in
/// Fahrtrichtung). Status 0 = Weg, 1 = Enden näher als die Schiene, 2 = Schienen nicht verbunden, 3 = ohne θ
struct FenErg {
    status: u8,
    weg: Vec<(usize, TeilWeg)>,
    alt: Vec<(usize, TeilWeg, f64)>,
    luecken: Vec<(usize, Vec<P2>)>,
}

impl FenErg {
    fn ohne(status: u8) -> Self {
        FenErg { status, weg: vec![], alt: vec![], luecken: vec![] }
    }
}

/// Je Kette ein Fenster (Wegsuche, Weg auf die Halbkanten verteilt)
pub(crate) fn fenster_lauf(k: &Kontext, ketten: &[Kette]) -> FzErg {
    let p = k.p;
    let dart_geom = |d: usize| -> Vec<P2> { k.tp.dart_geom(d) };
    let richtung = |d: usize| -> Option<(i64, i32)> { k.tp.richtung(d) };
    let netz = k.netz;
    let leiter = &k.netz.leiter;
    let kn_xy = &k.netz.kn_xy;
    let r_bus = p.fenster_bus;
    let band3 = p.band;
    // Fenster über aufeinanderfolgende Halbkanten ds; sa / sc = feste Schienen (Netzknoten) an Anfang / Ende statt der Schiene nach Station
    let loese = |ds: &[usize], sa: Option<&HashSet<usize>>, sc: Option<&HashSet<usize>>| -> FenErg {
        let (d1, d2) = (ds[0], *ds.last().unwrap());
        let (g1, g2) = (dart_geom(d1), dart_geom(d2));
        let (pa, pc) = (g1[0], *g2.last().unwrap());
        let mut g12 = g1.clone();
        for &dm in &ds[1..] {
            let g_ = dart_geom(dm);
            g12.extend_from_slice(&g_[1..]);
        }
        let mut bb = [f64::INFINITY, f64::INFINITY, f64::NEG_INFINITY, f64::NEG_INFINITY];
        for q in &g12 {
            bb = [bb[0].min(q[0]), bb[1].min(q[1]), bb[2].max(q[0]), bb[3].max(q[1])];
        }
        let mut kand: HashSet<u32> = HashSet::new();
        netz.sammle(bb[0] - band3, bb[1] - band3, bb[2] + band3, bb[3] + band3, &mut kand);
        let ls: Vec<usize> = kand
            .into_iter()
            .map(|k| k as usize)
            .filter(|&k| {
                let l = &leiter[k];
                l.c.iter().any(|&q| dpoly(q, &g12) <= band3) || abtasten(&l.c, 5.0).iter().any(|x| dpoly(x.0, &g12) <= band3)
            })
            .collect();
        let ls = netz.ganze(ls);
        let cm12_ = kum(&g12);
        let (len_d1, len_d2) = (
            kum(&g1).last().copied().unwrap_or(0.0),
            kum(&g2).last().copied().unwrap_or(0.0),
        );
        let l12_ = cm12_.last().copied().unwrap_or(0.0);
        // Anfang und Ende an derselben Stelle: Lage längs der Linie nicht eindeutig
        if hyp(pa, pc) < r_bus.min(l12_ / 2.0) {
            return FenErg::ohne(1);
        }
        let mut lk: HashMap<usize, usize> = HashMap::new();
        let mut n = 2usize;
        let mut knoten = |v: usize| -> usize {
            if let Some(&i) = lk.get(&v) {
                return i;
            }
            if sa.map(|x| x.contains(&v)).unwrap_or(false) {
                lk.insert(v, 0);
                return 0;
            }
            if sc.map(|x| x.contains(&v)).unwrap_or(false) {
                lk.insert(v, 1);
                return 1;
            }
            let q = kn_xy[v];
            // Schiene nach Station längs a -> b -> c (Anfangs-/Endbereich, auch davor/dahinter)
            let s_ = proj(q, &g12, &cm12_).0;
            let i = if s_ <= r_bus.min(len_d1 / 3.0) {
                0
            } else if s_ >= l12_ - r_bus.min(len_d2 / 3.0) {
                1
            } else {
                n += 1;
                n - 1
            };
            // feste Schiene an diesem Ende: Station zählt dort nicht
            let i = if (i == 0 && sa.is_some()) || (i == 1 && sc.is_some()) {
                n += 1;
                n - 1
            } else {
                i
            };
            lk.insert(v, i);
            i
        };
        let (mut ia, mut ib) = (vec![], vec![]);
        for &k in &ls {
            ia.push(knoten(leiter[k].a));
            ib.push(knoten(leiter[k].b));
        }
        let m_real = ia.len();
        // Stütze: je Leiter Länge, Halbkante und RVN-Linienstück in Fensterrichtung (Lückengeometrie, None = Stich)
        let mut stuetze: Vec<(f64, usize, Option<Vec<P2>>)> = vec![];
        // Lage der Teilpunkte der Stützkette (Knoten, Lage)
        let mut kette_xy: Vec<(usize, P2)> = vec![];
        if m_real > 0 {
            // Kette längs der Fensterlinie: je Halbkante Stücke von ~10 m, Teilpunkte als neue Knoten (an den
            // Halbkantengrenzen geteilt); Stich vom ersten Teilpunkt an den nächsten Knoten von Pol 0, vom letzten an den
            // nächsten von Pol 1; jede echte Kreuzung (Grad != 2) im Band per Stich an den nächsten Teilpunkt (höchstens band)
            let mut punkte: Vec<(P2, usize, usize)> = vec![]; // (Lage, Knoten, Halbkante)
            let mut erst: Option<usize> = None;
            let mut vor = usize::MAX;
            for &d in ds {
                let g = dart_geom(d);
                let kc = kum(&g);
                let total = kc.last().copied().unwrap_or(0.0);
                if vor == usize::MAX {
                    n += 1;
                    vor = n - 1;
                    erst = Some(vor);
                    punkte.push((g[0], vor, d));
                }
                let nseg = ((total / 10.0).ceil() as usize).max(1);
                for i in 1..=nseg {
                    let (s0, s1) = ((i - 1) as f64 * total / nseg as f64, i as f64 * total / nseg as f64);
                    let stueck = linie_teil(&g, &kc, s0, s1);
                    n += 1;
                    let nach = n - 1;
                    punkte.push((*stueck.last().unwrap(), nach, d));
                    let len = (s1 - s0).max(0.5);
                    ia.push(vor);
                    ib.push(nach);
                    stuetze.push((len, d, Some(stueck)));
                    vor = nach;
                }
            }
            kette_xy.extend(punkte.iter().map(|&(q, id, _)| (id, q)));
            let mut stich = |a: usize, b: usize, qa: P2, qb: P2, d: usize| {
                ia.push(a);
                ib.push(b);
                stuetze.push((hyp(qa, qb).max(0.5), d, None));
            };
            // Pole: nächster Knoten mit Index 0 bzw. 1 (bei gleichem Abstand kleinere Knotennummer)
            let pol_nah = |pol: usize, q: P2| -> Option<usize> {
                lk.iter()
                    .filter(|x| *x.1 == pol)
                    .map(|x| (hyp(kn_xy[*x.0], q), *x.0))
                    .min_by(|a, b| a.0.partial_cmp(&b.0).unwrap().then(a.1.cmp(&b.1)))
                    .map(|x| x.1)
            };
            if let (Some(e0), Some(l_)) = (erst, punkte.last().copied()) {
                let p0 = punkte[0];
                // ohne feste Schiene beginnt und endet die Stütze selbst in der Schiene
                if sa.is_none() {
                    stich(0, e0, p0.0, p0.0, p0.2);
                } else if let Some(v) = pol_nah(0, p0.0) {
                    stich(0, e0, kn_xy[v], p0.0, p0.2);
                }
                if sc.is_none() {
                    stich(l_.1, 1, l_.0, l_.0, l_.2);
                } else if let Some(v) = pol_nah(1, l_.0) {
                    stich(l_.1, 1, l_.0, kn_xy[v], l_.2);
                }
            }
            let mut kn: Vec<usize> = lk.keys().copied().filter(|&v| netz.grad[v] != 2).collect();
            kn.sort_unstable();
            for v in kn {
                let q = kn_xy[v];
                let best = punkte
                    .iter()
                    .map(|&(x, id, d)| (hyp(q, x), x, id, d))
                    .min_by(|u, w| u.0.partial_cmp(&w.0).unwrap().then(u.2.cmp(&w.2)));
                if let Some((dd, x, id, d)) = best {
                    if dd > band3 {
                        continue;
                    }
                    stich(lk[&v], id, q, x, d);
                }
            }
        }
        let len_j = |j: usize| -> f64 {
            if j < m_real {
                leiter[ls[j]].len
            } else {
                stuetze[j - m_real].0
            }
        };
        let m0 = ia.len();
        let quelle_da = ia.iter().chain(ib.iter()).any(|&x| x == 0);
        let senke_da = ia.iter().chain(ib.iter()).any(|&x| x == 1);
        if m0 == 0 || !quelle_da || !senke_da {
            return FenErg::ohne(2);
        }
        // harmonisches θ: Lage je Knoten (Pole ohne) und Kreuzung (Grad != 2 im ganzen Netz)
        let harm_kn: (Vec<Option<P2>>, Vec<bool>) = {
            let mut xy: Vec<Option<P2>> = vec![None; n];
            let mut kr = vec![false; n];
            for (&v, &i) in lk.iter() {
                if i >= 2 && i < n {
                    xy[i] = Some(kn_xy[v]);
                    kr[i] = netz.grad[v] != 2;
                }
            }
            for &(i, q) in &kette_xy {
                if i >= 2 && i < n {
                    xy[i] = Some(q);
                }
            }
            (xy, kr)
        };
        let Some(th) = crate::harmonisch::fenster_theta(n, &ia, &ib, &len_j, m0, &g12, &harm_kn.0, &harm_kn.1, p.band) else {
            return FenErg::ohne(3);
        };
        let d2 = crate::geometrie::abstand_fenster(leiter, &ls, &ia, &ib, &th, &g12);
        let z = (0..m0)
            .map(|j| {
                let d = th[ib[j]] - th[ia[j]];
                let l = (j < m_real).then(|| &leiter[ls[j]]);
                Zweig { theta: (th[ia[j]], d), len: len_j(j), real: l, d2: if j < m_real { d2[j] } else { 0.0 } }
            })
            .collect();
        let feld = Feld { n, ia: &ia, ib: &ib, z, umfang: l12_.max(1.0), kreis: None };
        let Some(weg) = feld.weg(p) else { return FenErg::ohne(2) };
        let alt = feld.alternativen(&weg, p);
        let darts = ds;
        let mut s = 0.0;
        let von: Vec<f64> = darts.iter().map(|&d| { let a = s; s += kum(&dart_geom(d)).last().unwrap(); a / l12_ }).collect();
        let zu = Zuordnung { von, u: l12_, kreis: false };
        if p.rechnung {
            let seiten: Vec<Option<usize>> = darts.iter().map(|&d| richtung(d).map(|_| d)).collect();
            k.rechnungen.lock().unwrap().extend(crate::rechnung::rechnungen(&feld, &weg, &zu, &seiten, true, p));
        }
        // --ind_trimm: ineffiziente Ränder an der Stütze werden Lücken längs der RVN-Linie
        let glieder = |w: &[(usize, bool, f64)]| -> Vec<(f64, f64, f64)> {
            let gl: Vec<(f64, f64, f64)> = w.iter().map(|&(j, ab, _)| if ab { (th[ia[j]], th[ib[j]], len_j(j)) } else { (th[ib[j]], th[ia[j]], len_j(j)) }).collect();
            let kn = w.iter().map(|&(j, ab, _)| if ab { ia[j] } else { ib[j] }).chain(w.last().map(|&(j, ab, _)| if ab { ib[j] } else { ia[j] }));
            zu.projiziert(&gl, &kn.map(|v| harm_kn.0[v]).collect::<Vec<_>>(), &g12, p.ablesen)
        };
        let weg_g: Vec<(usize, bool, f64)> = weg.iter().map(|&(j, ab)| (j, ab, 1.0)).collect();
        let gl = glieder(&weg_g);
        let trimm = zu.trimmen(&gl, |i| weg_g[i].0 < m_real, p.trimm, p.trimm_stich);
        // Glied überwiegend weggelassen
        let fort: Vec<bool> = gl.iter().enumerate().map(|(i, g)| zu.teile(g.0, g.1).iter().any(|x| x.1.b - x.1.a > 0.5 && trimm.weg(i, &x.1))).collect();
        // Lückenstücke: Stützstücke des Wegs (ohne Stiche) in Fahrtrichtung; aufeinanderfolgende Stücke derselben Halbkante und Richtung
        // zu einer Linie verbunden
        let mut luecken: Vec<(usize, Vec<P2>)> = vec![];
        let mut letzt: Option<(usize, bool)> = None; // (Halbkante, vorwärts)
        for (&(j, vorw), _) in weg.iter().zip(&fort).filter(|x| !x.1) {
            let Some((_, d, Some(g))) = j.checked_sub(m_real).map(|t| &stuetze[t]) else {
                letzt = None;
                continue;
            };
            let c: Vec<P2> = if vorw { g.clone() } else { g.iter().rev().copied().collect() };
            if letzt == Some((*d, vorw)) {
                luecken.last_mut().unwrap().1.extend_from_slice(&c[1..]);
            } else {
                luecken.push((*d, c));
                letzt = Some((*d, vorw));
            }
        }
        for (s, x) in &trimm.luecken {
            let c = dart_geom(darts[*s]);
            luecken.push((darts[*s], linie_teil(&c, &kum(&c), x.sa, x.sb)));
        }
        // reale Leiter des Wegs je Halbkante: (Leiter mit Richtung, Anteil, Gewicht)
        let je = |w: &[(usize, bool, f64)]| -> Vec<(usize, Vec<((usize, bool), Anteil, f64)>)> {
            let gl = glieder(w);
            let trimm = zu.trimmen(&gl, |i| w[i].0 < m_real, p.trimm, p.trimm_stich);
            darts
                .iter()
                .zip(zu.weg(&gl))
                .map(|(&d, v)| (d, v.into_iter().filter(|x| w[x.0].0 < m_real && !trimm.weg(x.0, &x.1)).map(|(i, x)| ((ls[w[i].0], w[i].1), x, w[i].2)).collect::<Vec<_>>()))
                .filter(|x| !x.1.is_empty())
                .collect()
        };
        let mut alt_e: Vec<(usize, TeilWeg, f64)> = vec![];
        for (d, v) in alt.iter().flat_map(|a| je(a)) {
            let w_ = v.iter().map(|x| x.2).fold(1.0, f64::min);
            let l: TeilWeg = v.into_iter().map(|x| (x.0, x.1)).collect();
            if w_ >= ALT_MIN && !alt_e.iter().any(|x| x.0 == d && x.1 == l) {
                alt_e.push((d, l, w_));
            }
        }
        let mut weg: Vec<(usize, TeilWeg)> = je(&weg_g).into_iter().map(|(d, v)| (d, v.into_iter().map(|x| (x.0, x.1)).collect())).collect();
        // ganz weggelassene Halbkante: leerer Weg, sonst gälte ihre stärkste Alternative
        for (s, v) in zu.weg(&gl).into_iter().enumerate() {
            if v.iter().any(|x| trimm.weg(x.0, &x.1)) && !weg.iter().any(|x| x.0 == darts[s]) {
                weg.push((darts[s], TeilWeg::default()));
            }
        }
        // eine Alternative ersetzt nie eine Lücke des gewählten Wegs
        alt_e.retain(|x| weg.iter().any(|w| w.0 == x.0 && !w.1.is_empty()));
        FenErg { status: 0, weg, alt: alt_e, luecken }
    };
    let erg: Vec<FenErg> = ketten.par_iter().map(|(ds, a, c)| loese(ds, a.as_ref(), c.as_ref())).collect();
    let mut aus = FzErg::default();
    for e in erg {
        aus.status[e.status as usize] += 1;
        for (d, g) in e.luecken.into_iter().filter(|x| richtung(x.0).is_some()) {
            aus.wege.entry(d).or_default();
            aus.luecken.entry(d).or_default().push(g);
        }
        aus.wege.extend(e.weg.into_iter().map(|(d, w)| (d, (w, 0))));
        let mut alt: HashMap<usize, Vec<(TeilWeg, f64)>> = HashMap::new();
        for (d, w, g) in e.alt {
            alt.entry(d).or_default().push((w, g));
        }
        for (d, mut v) in alt {
            v.sort_by(|a, b| b.1.total_cmp(&a.1));
            let summe: f64 = v.iter().map(|x| x.1).sum();
            aus.wege.get_mut(&d).unwrap().1 = v.len();
            aus.alt.extend(v.into_iter().enumerate().map(|(r, (w, g))| (d, r + 1, g, g / summe.max(1e-12), w)));
        }
    }
    aus
}
