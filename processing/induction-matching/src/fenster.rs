//! Fenster: günstigster Weg zwischen den Sammelschienen an den Enden einer Kette von Abschnitten, auf die Abschnitte verteilt.

use crate::geo::*;
use crate::kontext::*;
use crate::lesart::{Anteil, Zuordnung};
use crate::suche::{Feld, Zweig, ALT_MIN};
use rayon::prelude::*;
use std::collections::{HashMap, HashSet};
use std::time::Instant;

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

/// Fenster über aufeinanderfolgende Abschnitte (Wegsuche je Fenster, Wege auf die Abschnitte verteilt);
/// mit zweit: zweiter Lauf der wartenden Stummelstücke mit festen Schienen
pub(crate) fn fenster_lauf(k: &Kontext, zweit: Option<&Vec<Zweit>>) -> FzErg {
    let p = k.p;
    let bruecke = &k.tp.bruecke;
    let faces = &k.tp.faces;
    let lin = &k.tp.lin;
    let nl = k.tp.nl;
    let dart_geom = |d: usize| -> Vec<P2> { k.tp.dart_geom(d) };
    let head = |d: usize| -> usize { k.tp.head(d) };
    let tail = |d: usize| -> usize { k.tp.tail(d) };
    let richtung = |d: usize| -> Option<(i64, i32)> { k.tp.richtung(d) };
    let flaeche_von = |zyk: &[usize]| -> f64 { k.tp.flaeche_von(zyk) };
    let netz = k.netz;
    let leiter = &k.netz.leiter;
    let kn_xy = &k.netz.kn_xy;
    let aufschub = k.aufschub;
    let mut fz: Wege = HashMap::new();
    let mut fz_alt: Vec<Alternative> = vec![];
    let tf3 = Instant::now();
    // Einheiten. Je Halbkante eine Einheit (Kennung = Halbkante; Umläufe ohne Knotenpunkt), Ketten von
    // Knotenpunkt zu Knotenpunkt (Grad != 2) im Umlauf mit Kennungen ab 2·nl.
    let mut einh: Vec<Vec<usize>> = (0..2 * nl).map(|d| vec![d]).collect();
    let mut umlauf_e: Vec<Vec<usize>> = vec![];
    {
        let mut grad: HashMap<usize, usize> = HashMap::new();
        for d in 0..2 * nl {
            *grad.entry(tail(d)).or_insert(0) += 1;
        }
        for f in faces {
            let k = f.len();
            // Start nach einem Knotenpunkt
            let st = (0..k).find(|&i| grad.get(&head(f[(i + k - 1) % k])).copied().unwrap_or(0) != 2);
            let st = match st {
                Some(x) => x,
                None => {
                    umlauf_e.push(f.clone());
                    continue;
                }
            };
            let mut seq = vec![];
            let mut cur: Vec<usize> = vec![];
            let mut cur_m = 0.0;
            for j in 0..k {
                let d = f[(st + j) % k];
                cur.push(d);
                cur_m += kum(&lin[d / 2].c).last().copied().unwrap_or(0.0);
                // Abschnittsende am Knotenpunkt, bei langen Ketten auch an einem Knoten mit Grad 2 ab fenster_max_m
                if grad.get(&head(d)).copied().unwrap_or(0) != 2 || cur_m >= p.fenster_max_m {
                    einh.push(std::mem::take(&mut cur));
                    seq.push(einh.len() - 1);
                    cur_m = 0.0;
                }
            }
            if !cur.is_empty() {
                einh.push(cur);
                seq.push(einh.len() - 1);
            }
            umlauf_e.push(seq);
        }
    }
    let ug = |u: usize| -> Vec<P2> {
        let mut g = dart_geom(einh[u][0]);
        for &d in &einh[u][1..] {
            let g_ = dart_geom(d);
            g.extend_from_slice(&g_[1..]);
        }
        g
    };
    let r_bus = p.fenster_bus;
    let band3 = p.band;
    // Fenster über aufeinanderfolgende Einheiten ds; sa / sc = feste Schienen (Netzknoten) an Anfang / Ende statt der Schiene nach Station
    let loese = |ds: &[usize], sa: Option<&HashSet<usize>>, sc: Option<&HashSet<usize>>| -> FenErg {
        let (d1, d2) = (ds[0], *ds.last().unwrap());
        let (g1, g2) = (ug(d1), ug(d2));
        let (pa, pc) = (g1[0], *g2.last().unwrap());
        if hyp(pa, pc) < r_bus {
            return FenErg::ohne(1);
        }
        let mut g12 = g1.clone();
        for &dm in &ds[1..] {
            let g_ = ug(dm);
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
            for &u in ds {
                for &d in &einh[u] {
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
        let darts: Vec<usize> = ds.iter().flat_map(|&u| einh[u].iter().copied()).collect();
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
    // ---- Stummel = Lauf von Brücken-Abschnitten im Umlauf; Fenster je Stummelstück bzw. Stück von
    //      Spitze zu Spitze (siehe unten), sonst Flächenweg. Zweiter Lauf (zweit): wartende Stücke mit festen Schienen.
    let ist_br = |u: usize| bruecke[einh[u][0]];
    let anf = |u: usize| tail(einh[u][0]);
    let end = |u: usize| head(*einh[u].last().unwrap());
    let mut jobs: Vec<(u8, Vec<usize>)> = vec![]; // (0 Stummel, 1 Stück Spitze-Spitze, 3 zweiter Lauf), Abschnitte
    let mut n_fl = [0usize; 3];
    let mut fl_klasse: HashMap<usize, u8> = HashMap::new();
    let mut busse: Vec<(Option<HashSet<usize>>, Option<HashSet<usize>>)> = vec![];
    let mut n_auf = 0usize;
    if let Some(z) = zweit {
        for (us_, a_, c_) in z {
            jobs.push((3, us_.clone()));
            busse.push((a_.clone(), c_.clone()));
        }
    } else {
        // Umlauf an jeder Sackgasse (Spitze = Wende) schneiden. Zwei oder mehr getrennte Stummel (Brückenläufe
        // mit Spitze) oder nur Brücken: ganzer Umlauf in Stücke von Spitze zu Spitze (Fenster). Sonst Flächenweg
        // der Fläche, Brückenläufe an den Spitzen geteilt; Stücke mit Ende am Fuß / Inselanschluss warten auf die Flächenwege.
        let mut auf = aufschub.lock().unwrap();
        for (fi_, seq) in umlauf_e.iter().enumerate() {
            let k = seq.len();
            if k == 0 {
                continue;
            }
            let wende = |i: usize| einh[seq[(i + 1) % k]][0] == (*einh[seq[i]].last().unwrap() ^ 1);
            let spitzen: Vec<usize> = (0..k).filter(|&i| wende(i)).collect();
            let alle_br = seq.iter().all(|&u| ist_br(u));
            let mut laeufe: Vec<Vec<usize>> = vec![];
            if let Some(st) = (0..k).find(|&i| ist_br(seq[i]) && !ist_br(seq[(i + k - 1) % k])) {
                let mut cur: Vec<usize> = vec![];
                for j in 0..k {
                    let i = (st + j) % k;
                    if ist_br(seq[i]) {
                        cur.push(i);
                    } else if !cur.is_empty() {
                        laeufe.push(std::mem::take(&mut cur));
                    }
                }
                if !cur.is_empty() {
                    laeufe.push(cur);
                }
            }
            let n_sp = laeufe.iter().filter(|l| l.iter().any(|&i| wende(i))).count();
            // Flächen mit mehreren Stummeln: innere Flächen wie mit einem (Flächenweg, Stummelstücke an den Spitzen geteilt, am Fuß mit
            // Schiene aus den Flächenwegen); Außenfläche, Flächen nur aus Brücken: Fenster Spitze–Spitze rund um den Umlauf
            let kl: u8 = if alle_br || n_sp >= 2 {
                if !alle_br && flaeche_von(&faces[fi_]) < 0.0 {
                    1
                } else {
                    2
                }
            } else {
                n_sp as u8
            };
            n_fl[kl as usize] += 1;
            for &u in seq {
                for &d in &einh[u] {
                    fl_klasse.insert(d, kl);
                }
            }
            if kl == 2 {
                let ns_ = spitzen.len();
                for j in 0..ns_ {
                    let s0 = (spitzen[j] + 1) % k;
                    let e0 = spitzen[(j + 1) % ns_];
                    let len = (e0 + k - s0) % k + 1;
                    jobs.push((1, (0..len).map(|t| seq[(s0 + t) % k]).collect()));
                    busse.push((None, None));
                }
            } else {
                for l in &laeufe {
                    let mut stuecke: Vec<Vec<usize>> = vec![];
                    let mut cur: Vec<usize> = vec![];
                    for &i in l {
                        cur.push(i);
                        if wende(i) {
                            stuecke.push(std::mem::take(&mut cur));
                        }
                    }
                    if !cur.is_empty() {
                        stuecke.push(cur);
                    }
                    let ns_ = stuecke.len();
                    for (si, sp) in stuecke.into_iter().enumerate() {
                        let us_: Vec<usize> = sp.iter().map(|&i| seq[i]).collect();
                        let a_ = if si == 0 { Some(anf(us_[0])) } else { None };
                        let c_ = if si + 1 == ns_ && !wende(*sp.last().unwrap()) {
                            Some(end(*us_.last().unwrap()))
                        } else {
                            None
                        };
                        if a_.is_none() && c_.is_none() {
                            jobs.push((0, us_));
                            busse.push((None, None));
                        } else {
                            auf.push((us_, a_, c_, fi_));
                            n_auf += 1;
                        }
                    }
                }
            }
        }
    }
    let erg_s: Vec<FenErg> = (0..jobs.len())
        .into_par_iter()
        .map(|i| loese(&jobs[i].1, busse[i].0.as_ref(), busse[i].1.as_ref()))
        .collect();
    let mut kand_d: HashMap<usize, Vec<(TeilWeg, f64)>> = HashMap::new();
    // Profilwege je Halbkante: der häufigste Weg über die Fenster, die die Halbkante enthalten
    let mut profil_d: HashMap<usize, Vec<(TeilWeg, usize)>> = HashMap::new();
    let mut n_ok = [[0usize; 2]; 4];
    // Lückenstücke der gewählten Fensterwege je Halbkante
    let mut gap_d: HashMap<usize, Vec<Vec<P2>>> = HashMap::new();
    for ((art, _), e) in jobs.iter().zip(&erg_s) {
        n_ok[*art as usize][if e.status == 0 && !(e.weg.is_empty() && e.alt.is_empty() && e.luecken.is_empty()) { 0 } else { 1 }] += 1;
        for (d, g) in &e.luecken {
            gap_d.entry(*d).or_default().push(g.clone());
        }
        for (d, l_) in &e.weg {
            let v = profil_d.entry(*d).or_default();
            match v.iter_mut().find(|x| x.0 == *l_) {
                Some(x) => x.1 += 1,
                None => v.push((l_.clone(), 1)),
            }
        }
        for (d, l_, w_) in &e.alt {
            let v = kand_d.entry(*d).or_default();
            match v.iter_mut().find(|x| x.0 == *l_) {
                Some(x) => x.1 += w_,
                None => v.push((l_.clone(), *w_)),
            }
        }
    }
    for (d, mut v) in kand_d {
        if richtung(d).is_none() || v.is_empty() {
            continue;
        }
        v.sort_by(|a, b| b.1.partial_cmp(&a.1).unwrap());
        let summe: f64 = v.iter().map(|x| x.1).sum();
        let gewaehlt = profil_d
            .get(&d)
            .and_then(|pv| pv.iter().max_by(|a, b| a.1.cmp(&b.1)).map(|x| x.0.clone()))
            .unwrap_or_else(|| {
                // ohne gewählten Fensterweg: Rückfall stärkste Alternative (Lücken des gewählten Wegs gelten dann nicht)
                gap_d.remove(&d);
                v[0].0.clone()
            });
        fz.insert(d, (gewaehlt, v.len()));
        for (rang, (liste, w_)) in v.iter().enumerate() {
            fz_alt.push((d, rang + 1, *w_, w_ / summe.max(1e-12), liste.clone()));
        }
    }
    // Lückenstücke: Halbkanten mit Lückenstücken, aber ohne Alternative: Weg aus dem gewählten Fensterweg (reale
    // Teile, sonst nur Lücken) als Rückfall, nur wenn die Richtung sonst keinen Weg hat (k.fenster_nur, nicht in fz); Lücken
    // je Halbkante mit Eintrag in fz festhalten (spätere Läufe überschreiben beides)
    {
        let mut n_neu = [0usize; 2];
        let mut ds_: Vec<usize> = gap_d.keys().copied().filter(|d| !fz.contains_key(d) && richtung(*d).is_some()).collect();
        // auch Fensterwege ganz auf realen Leitern (kein Lückenstück)
        let dazu: Vec<usize> =
            profil_d.keys().copied().filter(|d| !fz.contains_key(d) && !gap_d.contains_key(d) && richtung(*d).is_some()).collect();
        let n_real = dazu.len();
        ds_.extend(dazu);
        ds_.sort_unstable();
        let mut nur = k.fenster_nur.lock().unwrap();
        for d in ds_ {
            let gewaehlt = profil_d.get(&d).and_then(|pv| pv.iter().max_by(|a, b| a.1.cmp(&b.1)).map(|x| x.0.clone())).unwrap_or_default();
            n_neu[if gewaehlt.is_empty() { 0 } else { 1 }] += 1;
            nur.insert(d, (gewaehlt, gap_d.get(&d).cloned().unwrap_or_default()));
        }
        let mut fl = k.fenster_luecken.lock().unwrap();
        let mut n_l = [0usize; 2];
        for d in fz.keys() {
            match gap_d.get(d) {
                Some(g) => {
                    n_l[0] += 1;
                    n_l[1] += usize::from(fz[d].0.is_empty());
                    fl.insert(*d, g.clone());
                }
                None => {
                    fl.remove(d);
                }
            }
        }
        println!(
            "INDUKTION: Fensterlücken: {} Richtungen mit Lückenstücken ({} nur Lücke); ohne Alternative (Rückfall) {} nur Lücke, {} mit realem Teil (davon {} ohne Lücke)",
            n_l[0], n_l[1], n_neu[0], n_neu[1], n_real
        );
    }
    let n_weg = erg_s.iter().filter(|e| e.status == 0).count();
    println!("INDUKTION: Fensterweg: {} Fenster mit Weg, {} ohne", n_weg, erg_s.len() - n_weg);
    let mut n_ri = [[0usize; 2]; 3];
    for d in 0..2 * nl {
        if richtung(d).is_some() {
            let kl = fl_klasse.get(&d).copied().unwrap_or(0) as usize;
            n_ri[kl][if fz.contains_key(&d) { 0 } else { 1 }] += 1;
        }
    }
    if zweit.is_some() {
        let mut st_z = [0usize; 4];
        for e in &erg_s {
            st_z[e.status as usize] += 1;
        }
        println!(
            "INDUKTION: Stummelschiene, zweiter Lauf: {} Stücke, mit Weg {}, ohne Weg {} (Status 0/1/2/3: {:?}), Richtungen mit Weg {} ({:.1} s)",
            jobs.len(), n_ok[3][0], n_ok[3][1], st_z, fz.len(), tf3.elapsed().as_secs_f64()
        );
        return (fz, fz_alt);
    }
    println!(
        "INDUKTION: Stummelschiene: Umläufe 0 / 1 / >=2 Stummel (oder nur Brücken) {} / {} / {}; Fenster Spitze-Spitze im Stummel {} gelöst, {} ohne Weg; Fenster Spitze-Spitze über den Umlauf {} gelöst, {} ohne Weg; {} Stücke warten auf Flächenwege",
        n_fl[0], n_fl[1], n_fl[2], n_ok[0][0], n_ok[0][1], n_ok[1][0], n_ok[1][1], n_auf
    );
    println!(
        "INDUKTION: Stummelteile: RVN-Richtungen 0: Fläche {}, 1: Fenster {} Fläche {}, >1: Fenster {} Fläche {} ({:.1} s)",
        n_ri[0][0] + n_ri[0][1], n_ri[1][0], n_ri[1][1], n_ri[2][0], n_ri[2][1], tf3.elapsed().as_secs_f64()
    );
    (fz, fz_alt)
}
