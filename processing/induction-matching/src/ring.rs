//! Komponente Zweipol-Löser, Knotenring: Ringschritte zwischen den Wegen an einem Knotenpunkt, Abbiegen.

use crate::geo::*;
use crate::induktion::*;
use crate::kontext::*;
use rayon::prelude::*;
use std::collections::{HashMap, HashSet};
use std::time::Instant;

/// Schritt 63/69: Knotenring auf den gewählten Wegen (rp); offene Ecken als Paarfeld
pub(crate) fn ring_lauf(k: &Kontext, rp: &HashMap<usize, (Vec<(usize, bool)>, usize)>) -> RingZ {
    let p = k.p;
    let aus = &k.tp.aus;
    let nk = k.tp.nk;
    let dart_geom = |d: usize| -> Vec<P2> { k.tp.dart_geom(d) };
    let richtung = |d: usize| -> Option<(i64, i32)> { k.tp.richtung(d) };
    let netz = k.netz;
    let leiter = &k.netz.leiter;
    let stuetz_z = k.stuetz_z;
    let mut ring_z: RingZ = (vec![], vec![], vec![], vec![]);
    let tr0 = Instant::now();
    let r_kern = 3.0 * p.kern_sigma;
    let dpoly_r = |q: P2, g: &[P2]| -> f64 { g.windows(2).map(|w| dist_seg(q, w[0], w[1])).fold(f64::INFINITY, f64::min) };
    let pfad_geom = |liste: &[(usize, bool)]| -> Vec<P2> {
        let mut c: Vec<P2> = vec![];
        for &(k, hin) in liste {
            let g: Vec<P2> = if hin {
                leiter[k].c.clone()
            } else {
                leiter[k].c.iter().rev().copied().collect()
            };
            if c.last().map(|x| hyp(*x, g[0]) < 1e-6).unwrap_or(false) {
                c.extend_from_slice(&g[1..]);
            } else {
                c.extend_from_slice(&g);
            }
        }
        c
    };
    // Schienenleiter: Anfang bzw. Ende eines Wegs bis schiene_m
    let schiene = |liste: &[(usize, bool)], vom_ende: bool| -> Vec<usize> {
        let mut out = vec![];
        let mut m = 0.0;
        let it: Box<dyn Iterator<Item = &(usize, bool)>> = if vom_ende {
            Box::new(liste.iter().rev())
        } else {
            Box::new(liste.iter())
        };
        for &(k, _) in it {
            out.push(k);
            m += leiter[k].len;
            if m >= p.ring_schiene_m {
                break;
            }
        }
        out
    };
    // Ergebnis eines Schritts: (Art, Lücke, Länge, Verbinder-Leiter, Alternativen)
    type RingErg = (String, f64, f64, Vec<(usize, bool)>, Vec<(Vec<(usize, bool)>, f64)>);
    let schritt = |i: usize, o: usize, pk: P2| -> RingErg {
        let (wi, wo) = match (rp.get(&i), rp.get(&o)) {
            (Some(a), Some(b)) if !a.0.is_empty() && !b.0.is_empty() => (&a.0, &b.0),
            _ => return ("ohne_pfad".into(), f64::NAN, 0.0, vec![], vec![]),
        };
        let (gi, go) = (pfad_geom(wi), pfad_geom(wo));
        let (pe, ps) = (*gi.last().unwrap(), go[0]);
        let luecke = hyp(pe, ps);
        let (sq, ss) = (schiene(wi, true), schiene(wo, false));
        let sq_set: HashSet<usize> = sq.iter().copied().collect();
        if luecke <= 0.5 || ss.iter().any(|k| sq_set.contains(k)) {
            return ("direkt".into(), luecke, 0.0, vec![], vec![]);
        }
        let rr = 50.0f64.max(0.75 * luecke + 40.0);
        // Knoten der Schienen
        let mut lk: HashMap<usize, usize> = HashMap::new();
        for &k in &sq {
            lk.insert(leiter[k].a, 0);
            lk.insert(leiter[k].b, 0);
        }
        for &k in &ss {
            lk.entry(leiter[k].a).or_insert(1);
            lk.entry(leiter[k].b).or_insert(1);
        }
        let (gl_i, gl_o) = (dart_geom(i), dart_geom(o));
        // Leiter im Kreis
        let mut kand: HashSet<u32> = HashSet::new();
        netz.sammle(pk[0] - rr, pk[1] - rr, pk[0] + rr, pk[1] + rr, &mut kand);
        let mut ls: Vec<usize> = kand
            .into_iter()
            .map(|k| k as usize)
            .filter(|&k| leiter[k].c.iter().any(|&q| hyp(q, pk) <= rr) || sq_set.contains(&k) || ss.contains(&k))
            .collect();
        ls.sort_unstable();
        let mut n = 2usize;
        let mut kn = |v: usize| -> usize {
            *lk.entry(v).or_insert_with(|| {
                n += 1;
                n - 1
            })
        };
        let (mut ia, mut ib, mut gh, mut gr) = netz.leiter_einbauen(&ls, &mut kn, p.diode, p.beleg_beta, r_kern, |q| {
            dpoly_r(q, &gl_i).min(dpoly_r(q, &gl_o))
        });
        let m0 = ia.len();
        if m0 == 0 {
            return ("kein_netz".into(), luecke, 0.0, vec![], vec![]);
        }
        // Stützleiter (--ind_ring_stuetz): Schiene 0 -> Knotenpunkt -> Schiene 1 längs der RVN, Widerstand Länge·stuetz
        let l_st = hyp(pe, pk) + hyp(pk, ps);
        let mit_st = p.ring_stuetz && p.stuetz > 0.0;
        if mit_st {
            ia.push(0);
            ib.push(1);
            gh.push(1.0 / (l_st.max(0.5) * p.stuetz));
            gr.push(1.0 / (l_st.max(0.5) * p.stuetz));
        }
        let m_st = ia.len();
        let zp = crate::zweipol::Zweipol {
            n,
            ia: &ia,
            ib: &ib,
            gh: &gh,
            gr: &gr,
        };
        let strom = match zp.loese() {
            Ok(x) => x,
            Err(_) => return ("fehler".into(), luecke, 0.0, vec![], vec![]),
        };
        let i_ges = strom[m_st].abs();
        if mit_st && i_ges > 1e-12 {
            if let (Some((ri_, rii)), Some((ro_, roi))) = (richtung(i), richtung(o)) {
                stuetz_z.lock().unwrap().push(vec![
                    Some("ring".into()),
                    Some(ri_.to_string()),
                    Some(rii.to_string()),
                    Some(ro_.to_string()),
                    Some(roi.to_string()),
                    Some(format!("{:.4}", strom[m0].abs() / i_ges)),
                    Some(format!("{:.1}", l_st)),
                ]);
            }
        }
        let zufluss = zp.zufluss(&strom, m0);
        if !(i_ges > 1e-12) || zufluss < 0.5 * i_ges {
            return ("kein_strom".into(), luecke, 0.0, vec![], vec![]);
        }
        let (mut rest, adj) = zp.rest_und_wege(&strom, i_ges, m0);
        let mut alts: Vec<(Vec<(usize, bool)>, f64)> = vec![];
        for (seq, w_) in zp.zerlege(&mut rest, &adj, i_ges, 5, |j| leiter[ls[j]].len, None) {
            alts.push((seq.iter().map(|&j| (ls[j], strom[j] > 0.0)).collect(), w_));
        }
        if alts.is_empty() {
            return ("kein_weg".into(), luecke, 0.0, vec![], vec![]);
        }
        alts.sort_by(|a, b| b.1.partial_cmp(&a.1).unwrap());
        let m: f64 = alts[0].0.iter().map(|&(k, _)| leiter[k].len).sum();
        ("verbunden".into(), luecke, m, alts[0].0.clone(), alts)
    };
    let ok = |a: &str| a == "verbunden" || a == "direkt";
    let rid_s = |d: usize| -> (Option<String>, Option<String>) {
        match richtung(d) {
            Some((r, ri)) => (Some(r.to_string()), Some(ri.to_string())),
            None => (None, None),
        }
    };
    let mls = |liste: &[(usize, bool)]| -> Option<String> {
        if liste.is_empty() {
            return None;
        }
        let teile: Vec<String> = liste
            .iter()
            .map(|&(k, hin)| {
                let c: Vec<P2> = if hin {
                    leiter[k].c.clone()
                } else {
                    leiter[k].c.iter().rev().copied().collect()
                };
                format!(
                    "({})",
                    c.iter()
                        .map(|q| format!("{:.2} {:.2}", q[0], q[1]))
                        .collect::<Vec<_>>()
                        .join(",")
                )
            })
            .collect();
        Some(format!("SRID=25833;MULTILINESTRING({})", teile.join(",")))
    };
    let knoten: Vec<usize> = (0..nk).filter(|&v| aus[v].len() > 2).collect();
    let ergebnisse: Vec<_> = knoten
        .par_iter()
        .map(|&v| {
            let es: Vec<usize> = aus[v].iter().map(|x| x.1).collect();
            let k = es.len();
            let pk = dart_geom(es[0])[0];
            // Ecken j: (i_j, o_j)
            let ecken: Vec<(usize, usize)> = (0..k).map(|j| (es[j] ^ 1, es[(j + 1) % k])).collect();
            let pfad_da = |d: usize| rp.get(&d).map(|x| !x.0.is_empty()).unwrap_or(false);
            let mut schritte: HashMap<(usize, usize), RingErg> = HashMap::new();
            let hole = |x: usize, y: usize, sch: &mut HashMap<(usize, usize), RingErg>| -> String {
                if let Some(e) = sch.get(&(x, y)) {
                    return e.0.clone();
                }
                let e = schritt(ecken[x].0, ecken[y].1, pk);
                let a = e.0.clone();
                sch.insert((x, y), e);
                a
            };
            let mut abbiegen: Vec<(usize, usize, String, String, Vec<(usize, bool)>)> = vec![];
            for a in 0..k {
                for b in 0..k {
                    let (i, o) = (ecken[a].0, ecken[b].1);
                    if o == (i ^ 1) {
                        continue; // Wende
                    }
                    if richtung(i).is_none() || richtung(o).is_none() {
                        continue;
                    }
                    if a == b {
                        // gleiche Ecke: Übergabe aus dem Kleben
                        let d_ = match (rp.get(&i), rp.get(&o)) {
                            (Some(x), Some(y)) if !x.0.is_empty() && !y.0.is_empty() => {
                                hyp(*pfad_geom(&x.0).last().unwrap(), pfad_geom(&y.0)[0])
                            }
                            _ => f64::NAN,
                        };
                        let st = if d_.is_nan() {
                            "luecke"
                        } else if d_ <= 0.5 {
                            "ecke_direkt"
                        } else {
                            "ecke_luecke"
                        };
                        if st == "ecke_luecke" {
                            // Schritt 69: offene Ecke (Wege derselben Fläche treffen sich nicht) -> Paarfeld
                            let e = schritt(i, o, pk);
                            if ok(&e.0) {
                                abbiegen.push((i, o, "ecke_paar".into(), format!("{:.1}", d_), e.3));
                                continue;
                            }
                        }
                        abbiegen.push((
                            i,
                            o,
                            st.into(),
                            if d_.is_nan() {
                                "ohne_pfad".into()
                            } else {
                                format!("{:.1}", d_)
                            },
                            vec![],
                        ));
                        continue;
                    }
                    // gegen den Uhrzeigersinn: a -> a+1 -> ... -> b
                    let mut gut = true;
                    let mut grund = String::new();
                    let mut x = a;
                    while x != b {
                        let y = (x + 1) % k;
                        let st = hole(x, y, &mut schritte);
                        if !ok(&st) {
                            gut = false;
                            grund = format!("ccw {}->{}: {}", x, y, st);
                            break;
                        }
                        x = y;
                    }
                    if gut {
                        let mut geo = vec![];
                        let mut x = a;
                        while x != b {
                            let y = (x + 1) % k;
                            geo.extend(schritte[&(x, y)].3.clone());
                            x = y;
                        }
                        abbiegen.push((i, o, "ccw".into(), String::new(), geo));
                        continue;
                    }
                    // im Uhrzeigersinn: a -> a-1 -> ... -> b
                    let mut gut2 = true;
                    let mut grund2 = String::new();
                    let mut x = a;
                    while x != b {
                        let y = (x + k - 1) % k;
                        let st = hole(x, y, &mut schritte);
                        if !ok(&st) {
                            gut2 = false;
                            grund2 = format!("cw {}->{}: {}", x, y, st);
                            break;
                        }
                        x = y;
                    }
                    if gut2 {
                        let mut geo = vec![];
                        let mut x = a;
                        while x != b {
                            let y = (x + k - 1) % k;
                            geo.extend(schritte[&(x, y)].3.clone());
                            x = y;
                        }
                        abbiegen.push((i, o, "cw".into(), grund.clone(), geo));
                        continue;
                    }
                    // Paar
                    let e = schritt(i, o, pk);
                    if ok(&e.0) {
                        abbiegen.push((i, o, "paar".into(), format!("{}; {}", grund, grund2), e.3));
                    } else {
                        abbiegen.push((i, o, "luecke".into(), format!("{}; {}; paar: {}", grund, grund2, e.0), vec![]));
                    }
                }
            }
            let ecken_ohne: Vec<(usize, usize, usize, bool, bool)> = ecken
                .iter()
                .enumerate()
                .filter(|(_, e)| !pfad_da(e.0) || !pfad_da(e.1))
                .map(|(j, e)| (j, e.0, e.1, pfad_da(e.0), pfad_da(e.1)))
                .collect();
            (v, pk, k, ecken, schritte, abbiegen, ecken_ohne)
        })
        .collect();
    let mut n_ab: HashMap<String, usize> = HashMap::new();
    let mut n_ring = (0usize, 0usize);
    for (v, pk, k, ecken, schritte, abbiegen, ecken_ohne) in &ergebnisse {
        for ((x, y), e) in schritte {
            let (ri_, rii) = rid_s(ecken[*x].0);
            let (ro_, roi) = rid_s(ecken[*y].1);
            let dir = if *y == (x + 1) % k { "ccw" } else { "cw" };
            ring_z.0.push(vec![
                Some(v.to_string()),
                Some(x.to_string()),
                Some(y.to_string()),
                Some(dir.into()),
                ri_,
                rii,
                ro_,
                roi,
                Some(e.0.clone()),
                if e.1.is_nan() { None } else { Some(format!("{:.1}", e.1)) },
                Some(format!("{:.1}", e.2)),
                Some(e.4.len().to_string()),
                mls(&e.3),
            ]);
        }
        let ring_ok = (0..*k).all(|x| schritte.get(&(x, (x + 1) % k)).map(|e| ok(&e.0)).unwrap_or(false));
        if ring_ok {
            n_ring.0 += 1
        } else {
            n_ring.1 += 1
        }
        let mut zahl: HashMap<&str, usize> = HashMap::new();
        for (i, o, st, grund, geo) in abbiegen {
            *n_ab.entry(st.clone()).or_insert(0) += 1;
            *zahl.entry(st.as_str()).or_insert(0) += 1;
            let (ri_, rii) = rid_s(*i);
            let (ro_, roi) = rid_s(*o);
            ring_z.1.push(vec![
                Some(v.to_string()),
                ri_,
                rii,
                ro_,
                roi,
                Some(st.clone()),
                if grund.is_empty() { None } else { Some(grund.clone()) },
                mls(geo),
            ]);
        }
        for (j, i, o, pi, po) in ecken_ohne {
            let (ri_, rii) = rid_s(*i);
            let (ro_, roi) = rid_s(*o);
            ring_z.3.push(vec![
                Some(v.to_string()),
                Some(j.to_string()),
                ri_,
                rii,
                ro_,
                roi,
                Some(pi.to_string()),
                Some(po.to_string()),
            ]);
        }
        let schritte_fehl = (0..*k)
            .filter(|&x| !schritte.get(&(x, (x + 1) % k)).map(|e| ok(&e.0)).unwrap_or(false))
            .count();
        ring_z.2.push(vec![
            Some(v.to_string()),
            Some(k.to_string()),
            Some(ecken_ohne.len().to_string()),
            Some(ring_ok.to_string()),
            Some(schritte_fehl.to_string()),
            Some(zahl.get("ecke_direkt").copied().unwrap_or(0).to_string()),
            Some(zahl.get("ccw").copied().unwrap_or(0).to_string()),
            Some(zahl.get("cw").copied().unwrap_or(0).to_string()),
            Some(zahl.get("paar").copied().unwrap_or(0).to_string()),
            Some((zahl.get("luecke").copied().unwrap_or(0) + zahl.get("ecke_luecke").copied().unwrap_or(0)).to_string()),
            Some(format!("SRID=25833;POINT({:.2} {:.2})", pk[0], pk[1])),
        ]);
    }
    let mut nv: Vec<_> = n_ab.into_iter().collect();
    nv.sort();
    println!(
        "INDUKTION: Knotenring {} Knotenpunkte (Ring vollständig {}, unvollständig {}), Abbiegen {:?} ({:.1} s)",
        knoten.len(),
        n_ring.0,
        n_ring.1,
        nv,
        tr0.elapsed().as_secs_f64()
    );
    ring_z
}
