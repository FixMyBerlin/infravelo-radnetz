//! Kreuzungen: je RVN-Knoten und Armpaar A -> C eine kurze Kette mit zwei festen Enden, vom Weg der ankommenden Richtung A zum Weg der
//! abgehenden Richtung C. Haben die Wege nahe am Knoten schon einen Netzknoten gemeinsam, sind sie verbunden. Sonst dieselbe Wegsuche wie
//! in den Ketten, ohne Stütze: Linie = RVN von --ind_knoten_delta vor bis hinter dem Knoten, Netz = alle Leiter im Band darum.

use crate::ausgabe::Zeile;
use crate::geo::*;
use crate::kontext::*;
use crate::suche::{Feld, Zweig};
use rayon::prelude::*;
use std::collections::{BTreeMap, HashMap, HashSet};

/// Günstigster Weg von den Netzknoten `von` zu den Netzknoten `nach` längs `linie`
fn verbindung(k: &Kontext, linie: &[P2], von: &HashSet<usize>, nach: &HashSet<usize>) -> Option<Weg> {
    let leiter = &k.netz.leiter;
    let ls = k.netz.im_band(linie, k.p.band);
    let mut nr: HashMap<usize, usize> = HashMap::new();
    let mut xy: Vec<Option<P2>> = vec![None; 2];
    let mut kreuzung = vec![false; 2];
    let mut knoten = |v: usize| -> usize {
        if von.contains(&v) {
            return 0;
        }
        if nach.contains(&v) {
            return 1;
        }
        *nr.entry(v).or_insert_with(|| {
            xy.push(Some(k.netz.kn_xy[v]));
            kreuzung.push(k.netz.grad[v] != 2);
            xy.len() - 1
        })
    };
    let (ia, ib): (Vec<usize>, Vec<usize>) = ls.iter().map(|&l| (knoten(leiter[l].a), knoten(leiter[l].b))).unzip();
    let n = xy.len();
    let th = crate::harmonisch::fenster_theta(n, &ia, &ib, &|j| leiter[ls[j]].len, ls.len(), linie, &xy, &kreuzung, k.p.band)?;
    let d2 = crate::geometrie::abstand_fenster(leiter, &ls, &ia, &ib, &th, linie);
    let umfang = kum(linie).last().copied().unwrap_or(0.0).max(1.0);
    // jeder Meter kostet seine Klasse: Fortschritt = eigene Länge statt Spanne längs der Linie, sonst zahlt ein kurzes Stück für die ganze Linie
    let z = (0..ls.len())
        .map(|j| {
            let l = &leiter[ls[j]];
            Zweig { theta: (th[ia[j]], (l.len / umfang).copysign(th[ib[j]] - th[ia[j]])), len: l.len, real: Some(l), d2: d2[j] }
        })
        .collect();
    let weg = Feld { n, ia: &ia, ib: &ib, z, umfang, kreis: None }.weg(k.p)?;
    Some(weg.into_iter().map(|(j, ab)| (ls[j], ab)).collect())
}

/// Tabelle knoten_route: je Armpaar die Leiter der Verbindung, sonst eine Zeile mit dem Status (beruehrt, ohne_weg, kein_weg)
pub(crate) fn routen(k: &Kontext, wege: &Wege) -> Vec<Zeile> {
    let (tp, leiter) = (k.tp, &k.netz.leiter);
    // Arm: Linie vom Knoten weg bis zum Schnitt
    let arm = |d: usize| -> Vec<P2> {
        let g = tp.dart_geom(d);
        let c = kum(&g);
        linie_teil(&g, &c, 0.0, k.p.knoten_delta.min(c.last().unwrap() / 2.0))
    };
    // Netzknoten des Wegs einer Richtung höchstens anschluss_m vom Arm
    let nahe = |d: usize, arm: &[P2]| -> HashSet<usize> {
        let w = wege.get(&d).map(|w| &w.0.l[..]).unwrap_or_default();
        w.iter().flat_map(|&(l, _)| [leiter[l].a, leiter[l].b]).filter(|&v| dpoly(k.netz.kn_xy[v], arm) <= k.p.anschluss_m).collect()
    };
    let je_knoten: Vec<Vec<(&'static str, Vec<Zeile>)>> = (0..tp.nk)
        .into_par_iter()
        .filter(|&v| tp.aus[v].len() > 2)
        .map(|v| {
            let arme: Vec<(usize, Vec<P2>)> = tp.aus[v].iter().map(|&(_, d)| (d, arm(d))).collect();
            let ein: Vec<_> = arme.iter().filter_map(|(d, g)| tp.richtung(d ^ 1).map(|r| (r, d, g, nahe(d ^ 1, g)))).collect();
            let aus: Vec<_> = arme.iter().filter_map(|(d, g)| tp.richtung(*d).map(|r| (r, d, g, nahe(*d, g)))).collect();
            let mut z = vec![];
            for (ra, a, ga, na) in &ein {
                for (rc, _, gc, nc) in aus.iter().filter(|c| c.1 != *a) {
                    let linie: Vec<P2> = ga.iter().rev().copied().chain(gc.iter().skip(1).copied()).collect();
                    let (status, weg) = if na.is_empty() || nc.is_empty() {
                        ("ohne_weg", vec![])
                    } else if !na.is_disjoint(nc) {
                        ("beruehrt", vec![])
                    } else {
                        verbindung(k, &linie, na, nc).map_or(("kein_weg", vec![]), |w| ("route", w))
                    };
                    let kopf = [v.to_string(), ra.0.to_string(), ra.1.to_string(), rc.0.to_string(), rc.1.to_string()].map(Some).to_vec();
                    let zeile = |nr: usize, x: [Option<String>; 6]| -> Zeile { [kopf.clone(), vec![Some(nr.to_string())], x.to_vec()].concat() };
                    let mut zeilen: Vec<Zeile> = weg
                        .iter()
                        .enumerate()
                        .map(|(i, &(l, hin))| {
                            let x = &leiter[l];
                            zeile(i + 1, [Some(x.kante.to_string()), Some(x.form(hin).clone()), Some(format!("{:.2}", x.len)), Some(status.into()), Some(x.gegen(hin).to_string()), Some(wkt(&x.linie(hin)))])
                        })
                        .collect();
                    if zeilen.is_empty() {
                        zeilen.push(zeile(0, [None, None, None, Some(status.into()), None, None]));
                    }
                    z.push((status, zeilen));
                }
            }
            z
        })
        .collect();
    let mut n: BTreeMap<&str, usize> = BTreeMap::new();
    je_knoten.iter().flatten().for_each(|x| *n.entry(x.0).or_default() += 1);
    println!("INDUKTION: Kreuzungen: {} Knoten, Armpaare {:?}", je_knoten.len(), n);
    je_knoten.into_iter().flatten().flat_map(|x| x.1).collect()
}
