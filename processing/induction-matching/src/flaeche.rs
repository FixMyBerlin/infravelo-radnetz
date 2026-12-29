//! Flächen: günstigster geschlossener Weg um die Fläche (Umlaufzahl 1) im Band um ihren Rand, an den Seiten geschnitten.

use crate::geo::*;
use crate::kontext::*;
use crate::lesart::Zuordnung;
use crate::netz::Leiter;
use crate::suche::{Feld, Zweig, ALT_MIN};
use std::collections::{HashMap, HashSet};
use std::time::Instant;

pub(crate) struct FlErg {
    pub fi: usize,
    pub flaeche: f64,
    pub umfang: f64,
    pub n_knoten: usize,
    pub n_leiter: usize,
    pub zeit: f64,
    /// gewählter Weg je Halbkante in Umlaufreihenfolge
    pub zu: Wege,
    /// Lückenstücke des Wegs je Halbkante (Geometrie längs der Stütze)
    pub luecken: HashMap<usize, Vec<Vec<P2>>>,
    pub fehler: Option<String>,
    pub aussen: bool,
    /// Richtungen mit Stück des Kreises / ohne
    pub umlauf_n: (usize, usize),
    pub alt: Vec<Alternative>,
    /// Ecken dieser Fläche an Knoten mit Grad > 2
    pub knoten_ecken: Vec<crate::knoten_netz::Ecke>,
}

/// Teilfläche fi (Kreis ohne Brücken bzw. Stück der Außenfläche): Netz im Band mit Stütze längs der RVN-Linie, θ, Wegsuche
pub(crate) fn loese_flaeche(k: &Kontext, fi: usize, teil: &crate::topo::Teil) -> FlErg {
    let p = k.p;
    let bruecke = &k.tp.bruecke;
    let lin = &k.tp.lin;
    let dart_geom = |d: usize| -> Vec<P2> { k.tp.dart_geom(d) };
    let netz = k.netz;
    let leiter = &k.netz.leiter;
    let kn_xy = &k.netz.kn_xy;
    let zelle = k.netz.zelle;
    let band = k.p.band;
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
        zeit: 0.0,
        zu: HashMap::new(),
        luecken: HashMap::new(),
        fehler: None,
        aussen: teil.aussen,
        umlauf_n: (0, 0),
        alt: vec![],
        knoten_ecken: vec![],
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
    let ls: Vec<usize> = kand
        .into_iter()
        .map(|k| k as usize)
        .filter(|&k| {
            let l = &leiter[k];
            l.c.iter().any(|&q| nah(q)) || abtasten(&l.c, 5.0).iter().any(|x| nah(x.0))
        })
        .collect();
    let ls = netz.ganze(ls);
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
    let m0 = ls.len();
    // Stütze: je Halbkante der Fläche virtuelle Leiter längs der RVN-Linie zwischen den nächsten Bandknoten an ihren Enden; schließt
    // den Umlauf über Netzlücken
    let leiter_v = |kante: i64, a: usize, b: usize, c: Vec<P2>, len: f64| {
        let f = if kante == -1 { "#stuetz" } else { "#rahmen" }.to_string();
        Leiter { kante, a, b, c, len, beide: true, f_hin: f.clone(), f_rueck: f, routing: false, schild: [false; 2], nebenweg: false, ohne_zugang: false }
    };
    let mut virt: Vec<Leiter> = vec![];
    // neue Teilpunkte (Knoten-Id ab kn_xy.len()) und alle Teilpunkte (Lage, Knoten)
    let mut neu_xy: Vec<P2> = vec![];
    let mut knick: Vec<(P2, usize)> = vec![];
    {
        let ks = crate::netz::KnotenSuche::neu(kn_xy, lk.keys().copied(), zelle);
        let naechst = |q: P2| -> Option<usize> { ks.naechster(q, band) };
        // Stützring: Seitenende ohne Bandknoten in band -> eigener Ringknoten am RVN-Endpunkt (von beiden
        // anliegenden Seiten geteilt), damit der Stützring der Fläche geschlossen bleibt
        let mut ring_kn: HashMap<(i64, i64), usize> = HashMap::new();
        let basis_n = kn_xy.len();
        for &d in zyk.iter() {
            let g = dart_geom(d);
            let mut ende = |q: P2| -> Option<usize> {
                if let Some(v) = naechst(q) {
                    return Some(v);
                }
                let key = ((q[0] * 100.0).round() as i64, (q[1] * 100.0).round() as i64);
                Some(*ring_kn.entry(key).or_insert_with(|| {
                    neu_xy.push(q);
                    basis_n + neu_xy.len() - 1
                }))
            };
            let (ea, eb) = (ende(g[0]), ende(*g.last().unwrap()));
            let xy = |i: usize| -> P2 { if i < basis_n { kn_xy[i] } else { neu_xy[i - basis_n] } };
            if let (Some(a), Some(b)) = (ea, eb) {
                if a == b {
                    continue;
                }
                let mut c = vec![xy(a)];
                c.extend_from_slice(&g);
                c.push(xy(b));
                // alle 10 m ein Teilpunkt (neuer Knoten), Stücke als eigene Stützleiter
                let kc = kum(&c);
                let total = *kc.last().unwrap();
                let nseg = ((total / 10.0).ceil() as usize).max(1);
                let mut vor = a;
                knick.push((xy(a), a));
                for i in 1..=nseg {
                    let (s0, s1) = ((i - 1) as f64 * total / nseg as f64, i as f64 * total / nseg as f64);
                    let stueck = linie_teil(&c, &kc, s0, s1);
                    let nach = if i == nseg {
                        b
                    } else {
                        neu_xy.push(*stueck.last().unwrap());
                        kn_xy.len() + neu_xy.len() - 1
                    };
                    knick.push((*stueck.last().unwrap(), nach));
                    let len = (s1 - s0).max(0.5);
                    virt.push(leiter_v(-1, vor, nach, stueck, len));
                    vor = nach;
                }
            }
        }
    }
    // jede echte Kreuzung (Grad != 2 im ganzen Netz) unter den Bandknoten per Stich an den nächsten Teilpunkt (höchstens band entfernt)
    if !knick.is_empty() {
        let mut kn: Vec<usize> = lk.keys().copied().filter(|&v| netz.grad[v] != 2).collect();
        kn.sort_unstable();
        for v in kn {
            let q = kn_xy[v];
            let best = knick
                .iter()
                .map(|&(x, id)| (hyp(q, x), x, id))
                .min_by(|u, w| u.0.partial_cmp(&w.0).unwrap().then(u.2.cmp(&w.2)));
            if let Some((dd, x, id)) = best {
                if id == v || dd > band {
                    continue;
                }
                virt.push(leiter_v(-1, v, id, vec![q, x], dd.max(0.5)));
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
                virt.push(leiter_v(-2, a, b, c, len));
            }
        }
    }
    // neue Teilpunkte als Knoten der Fläche (Nummern hinter dem Grundnetz)
    let basis = kn_xy.len();
    for i in 0..neu_xy.len() {
        let nn = lk.len();
        lk.insert(basis + i, nn);
    }
    let n = lk.len();
    let lcs: Vec<&Leiter> = ls.iter().map(|&k| &leiter[k]).chain(virt.iter()).collect();
    let m = lcs.len();
    e.n_knoten = n;
    e.n_leiter = m0;
    let ia: Vec<usize> = lcs.iter().map(|l| lk[&l.a]).collect();
    let ib: Vec<usize> = lcs.iter().map(|l| lk[&l.b]).collect();
    // harmonisches θ (nur Geometrie): Knotenpotential φ und Naht je Leiter
    let Some((Some(phi), naht)) = crate::harmonisch::flaeche_harm(n, m, &lcs, &ia, &ib, &poly) else {
        e.fehler = Some("ohne θ".into());
        return e;
    };
    // Seiten in Umlaufreihenfolge (Halbkante, Ringmeter ihrer Enden), danach der Rahmen (ohne Ausgabe)
    let ring: Vec<(usize, f64, f64)> = {
        let (mut s, mut vor): (f64, Option<P2>) = (0.0, None);
        zyk.iter()
            .map(|&d| {
                let g = dart_geom(d);
                s += vor.map_or(0.0, |v| hyp(v, g[0]));
                let a = s;
                s += kum(&g).last().unwrap();
                vor = g.last().copied();
                (d, a, s)
            })
            .collect()
    };
    let ring: Vec<(usize, f64, f64)> = ring.into_iter().filter(|x| !bruecke[x.0]).collect();
    let n_seiten = ring.len() + usize::from(teil.schluss.is_some());
    let pq = crate::harmonisch::profilpunkt(&poly).unwrap().1;
    let s_poly = crate::harmonisch::kreuzungen(&poly, pq);
    if n_seiten >= 2 {
        let d2 = crate::geometrie::abstand_flaeche(m0, m, &lcs, &ia, &ib, &phi, &naht, &poly);
        let dth = crate::harmonisch::zuwachs(&phi, &naht, &ia, &ib);
        let u: f64 = poly.windows(2).map(|w| hyp(w[0], w[1])).sum();
        let z = (0..m)
            .map(|j| {
                let l = lcs[j];
                let d2 = if j < m0 { d2[j] } else { 0.0 };
                Zweig { theta: ((-phi[ia[j]]).rem_euclid(1.0), dth[j]), len: l.len, real: (j < m0).then_some(l), d2 }
            })
            .collect();
        let kreuz = lcs.iter().map(|l| crate::harmonisch::kreuzungen(&l.c, pq)).collect();
        let feld = Feld { n, ia: &ia, ib: &ib, z, umfang: u, kreis: Some((kreuz, s_poly)) };
        let kreis = feld.weg(p);
        let alt = kreis.as_ref().map_or(vec![], |w| feld.alternativen(w, p));
        // je Seite die Alternativen (Stück, Gewicht); der gewählte Kreis zuerst, mit Gewicht 0 bis eine Alternative ihn wiederholt.
        // Gewicht einer Alternative auf einer Seite = kleinstes ihrer Leiter; dieselbe Seite aus mehreren Kreisen zählt einmal
        let mut je_seite: HashMap<usize, Vec<(TeilWeg, f64)>> = HashMap::new();
        let mut gewaehlt: HashMap<usize, TeilWeg> = HashMap::new();
        let kreise = kreis.iter().map(|w| w.iter().map(|&(j, ab)| (j, ab, 0.0)).collect::<Vec<_>>()).chain(alt);
        // θ am Anfang jeder Seite
        let rahmen = teil.schluss.is_some().then(|| ring.last().unwrap().2);
        let zu = Zuordnung { von: ring.iter().map(|r| r.1).chain(rahmen).map(|s| s / u).collect(), u, kreis: true };
        if let Some(w) = kreis.as_ref().filter(|_| p.rechnung) {
            let darts: Vec<Option<usize>> = ring.iter().map(|r| k.tp.richtung(r.0).map(|_| r.0)).collect();
            k.rechnungen.lock().unwrap().extend(crate::rechnung::rechnungen(&feld, w, &zu, &darts, false, p));
        }
        for (i, w) in kreise.enumerate() {
            let linien: Vec<Vec<P2>> = w.iter().map(|&(j, ab, _)| lcs[j].linie(ab)).collect();
            let gl: Vec<(f64, f64, f64)> = w
                .iter()
                .map(|&(j, ab, _)| {
                    let (t, dt) = if ab { (-phi[ia[j]], dth[j]) } else { (-phi[ib[j]], -dth[j]) };
                    (t, t + dt, lcs[j].len)
                })
                .collect();
            let punkte: Vec<Option<P2>> = linien.iter().map(|l| l.first().copied()).chain(linien.last().map(|l| l.last().copied())).collect();
            let gl = zu.projiziert(&gl, &punkte, &poly, p.ablesen);
            // --ind_trimm: ineffiziente Ränder an der Stütze werden Lücken längs der RVN-Linie
            let trimm = zu.trimmen(&gl, |i| w[i].0 < m0, p.trimm, p.trimm_stich);
            if i == 0 {
                for (s, x) in &trimm.luecken {
                    if let Some(d) = ring.get(*s).map(|r| r.0).filter(|&d| k.tp.richtung(d).is_some()) {
                        let c = dart_geom(d);
                        e.luecken.entry(d).or_default().push(linie_teil(&c, &kum(&c), x.sa, x.sb));
                    }
                }
            }
            for (s, st) in zu.weg(&gl).into_iter().enumerate().filter(|x| !x.1.is_empty()) {
                let Some(d) = ring.get(s).map(|r| r.0).filter(|&d| k.tp.richtung(d).is_some()) else { continue };
                if i == 0 {
                    // Stücke auf der Stütze als Lückenstücke
                    for (t, x) in st.iter().filter(|x| lcs[w[x.0].0].kante == -1 && !trimm.weg(x.0, &x.1)) {
                        let kc = kum(&linien[*t]);
                        let l = kc.last().unwrap();
                        e.luecken.entry(d).or_default().push(linie_teil(&linien[*t], &kc, x.a * l, x.b * l));
                    }
                }
                let liste: TeilWeg = st.iter().filter(|x| w[x.0].0 < m0 && !trimm.weg(x.0, &x.1)).map(|x| ((ls[w[x.0].0], w[x.0].1), x.1)).collect();
                let g = st.iter().map(|x| w[x.0].2).fold(1.0, f64::min);
                if i == 0 {
                    // Seite nur auf der Stütze: Weg aus ihren Lückenstücken
                    if liste.is_empty() && !e.luecken.contains_key(&d) {
                        continue;
                    }
                    gewaehlt.insert(s, liste.clone());
                } else if liste.is_empty() || g < ALT_MIN {
                    continue;
                }
                let v = je_seite.entry(s).or_default();
                match v.iter_mut().find(|x| x.0 == liste) {
                    Some(x) => x.1 = x.1.max(g),
                    None => v.push((liste, g)),
                }
            }
        }
        for (s, mut v) in je_seite {
            let d = ring[s].0;
            v.sort_by(|a, b| b.1.total_cmp(&a.1));
            let summe: f64 = v.iter().map(|x| x.1).sum();
            if let Some(w) = gewaehlt.remove(&s) {
                e.zu.insert(d, (w, v.len()));
            }
            // Alternative ohne realen Leiter hat keine Geometrie
            for (rang, (liste, g)) in v.into_iter().enumerate().filter(|x| !x.1.0.is_empty()) {
                e.alt.push((d, rang + 1, g, g / summe.max(1e-12), liste));
            }
        }
        let n_ri = ring.iter().filter(|r| k.tp.richtung(r.0).is_some()).count();
        e.umlauf_n = (e.zu.len(), n_ri - e.zu.len());
    }
    e.zeit = tf.elapsed().as_secs_f64();
    let fd = crate::knoten_netz::FlDaten { fi, zyk, m0, ls: &ls, ia: &ia, ib: &ib, lcs: &lcs, poly: &poly, theta: (&phi, &naht) };
    e.knoten_ecken = crate::knoten_netz::ecken_flaeche(k, &fd);
    e
}
