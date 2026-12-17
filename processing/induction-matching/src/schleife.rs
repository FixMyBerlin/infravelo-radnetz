//! Komponente Induktions-Löser, Brückenschleifen: Sackgassen und Brücken über virtuelle Rückleiter.

use crate::geo::*;
use crate::induktion::*;
use crate::kontext::*;
use std::collections::{HashMap, HashSet};

/// Seitenbreiten je 5-m-Bin einer RVN-Linie: äußerste parallele Anlage rechts (dr) und links (dl), hat = Bin mit Anlage
pub(crate) fn breiten_von(k: &Kontext, i: usize) -> (Vec<f64>, Vec<f64>, Vec<bool>) {
    let lin = &k.tp.lin;
    let netz = k.netz;
    let leiter = &k.netz.leiter;
    let c = &lin[i].c;
    let cm = kum(c);
    let ll = *cm.last().unwrap();
    let nb = ((ll / 5.0).ceil() as usize).max(1);
    let (mut dr, mut dlm) = (vec![0.0f64; nb], vec![0.0f64; nb]);
    let mut hat = vec![false; nb];
    let mut kand: HashSet<u32> = HashSet::new();
    for w in c.windows(2) {
        let r = 25.0;
        let (x0, x1) = (w[0][0].min(w[1][0]) - r, w[0][0].max(w[1][0]) + r);
        let (y0, y1) = (w[0][1].min(w[1][1]) - r, w[0][1].max(w[1][1]) + r);
        netz.sammle(x0, y0, x1, y1, &mut kand);
    }
    for k in kand {
        let l = &leiter[k as usize];
        for (q, dv) in abtasten(&l.c, 2.5) {
            let (s_, d, t) = proj_s(q, c, &cm);
            if s_ < 0.0 || s_ >= ll || d.abs() > 25.0 {
                continue;
            }
            let lv = dv[0].hypot(dv[1]).max(1e-9);
            if ((t[0] * dv[0] + t[1] * dv[1]) / lv).abs() < 0.7 {
                continue;
            }
            let b = ((s_ / 5.0) as usize).min(nb - 1);
            hat[b] = true;
            if d < 0.0 {
                dr[b] = dr[b].max(-d);
            } else {
                dlm[b] = dlm[b].max(d);
            }
        }
    }
    (dr, dlm, hat)
}

/// Virtuelle Schleife an einer Sackgasse/Brücke (RVN-Linie i): je Richtung eigene Induktion im Flussgebiet rechts der
/// Fahrtrichtung, virtueller Rückleiter; Wege, Fehler, Vorwärtsstrom je Bin
pub(crate) fn schleife_feld(k: &Kontext, i: usize) -> (Vec<((i64, i32), Vec<(usize, bool)>, usize)>, Option<String>, LJe) {
    let p = k.p;
    let lin = &k.tp.lin;
    let netz = k.netz;
    let leiter = &k.netz.leiter;
    let stuetz_z = k.stuetz_z;
    let breiten_von = |i: usize| -> (Vec<f64>, Vec<f64>, Vec<bool>) { crate::schleife::breiten_von(k, i) };
    let l = &lin[i];
    let (dr0, dl0, _) = breiten_von(i);
    let mut out = vec![];
    let mut je_out: LJe = vec![];
    let mut fehler: Option<String> = None;
    for ri in [0i32, 1] {
        if ri == 1 && l.einbahn {
            continue;
        }
        let (c, hr, hl): (Vec<P2>, Vec<f64>, Vec<f64>) = if ri == 0 {
            (l.c.clone(), dr0.clone(), dl0.clone())
        } else {
            (
                l.c.iter().rev().copied().collect(),
                dl0.iter().rev().copied().collect(),
                dr0.iter().rev().copied().collect(),
            )
        };
        let cm = kum(&c);
        let ll = *cm.last().unwrap();
        let nb = hr.len();
        let bin = |s_: f64| ((s_.clamp(0.0, ll) / 5.0) as usize).min(nb - 1);
        let rand_r = |b: usize| hr[b].clamp(3.0, 25.0) + 1.0;
        let rand_l = |b: usize| hl[b].clamp(3.0, 25.0) + 1.0;
        let bw = p.schleife_breite;
        // Flussgebiet: innen (Straßenrand rechts) vorwärts, außen zurück -> Umlauf mit Gebiet rechts
        let xs: Vec<f64> = c.iter().map(|q| q[0]).collect();
        let ys: Vec<f64> = c.iter().map(|q| q[1]).collect();
        let mut stat: Vec<f64> = vec![0.0];
        for b in 0..nb {
            stat.push(((b as f64 + 0.5) * 5.0).min(ll));
        }
        stat.push(ll);
        let (mut innen, mut aussen) = (vec![], vec![]);
        for (j, &st) in stat.iter().enumerate() {
            let b = if j == 0 { 0 } else { (j - 1).min(nb - 1) };
            let q = [crate::geo::interp(st, &cm, &xs), crate::geo::interp(st, &cm, &ys)];
            let (_, _, t) = proj(q, &c, &cm);
            let rn = [t[1], -t[0]];
            innen.push([q[0] + rand_r(b) * rn[0], q[1] + rand_r(b) * rn[1]]);
            aussen.push([q[0] + (rand_r(b) + bw) * rn[0], q[1] + (rand_r(b) + bw) * rn[1]]);
        }
        let mut poly: Vec<P2> = innen.clone();
        poly.extend(aussen.iter().rev().copied());
        poly.push(poly[0]);
        let mut bb = [f64::INFINITY, f64::INFINITY, f64::NEG_INFINITY, f64::NEG_INFINITY];
        for q in &poly {
            bb = [bb[0].min(q[0]), bb[1].min(q[1]), bb[2].max(q[0]), bb[3].max(q[1])];
        }
        // Leiter im Korridor und im Flussgebiet
        let mut kand: HashSet<u32> = HashSet::new();
        let r = 26.0 + bw + 10.0;
        for w in c.windows(2) {
            let (x0, x1) = (w[0][0].min(w[1][0]) - r, w[0][0].max(w[1][0]) + r);
            let (y0, y1) = (w[0][1].min(w[1][1]) - r, w[0][1].max(w[1][1]) + r);
            netz.sammle(x0, y0, x1, y1, &mut kand);
        }
        let ok_pt = |q: P2| {
            let (s_, d, _) = proj_s(q, &c, &cm);
            if s_ < -10.0 || s_ > ll + 10.0 {
                return false;
            }
            let b = bin(s_);
            if d < 0.0 {
                -d <= rand_r(b) + bw
            } else {
                d <= rand_l(b) + 2.0
            }
        };
        let mut ls: Vec<usize> = kand
            .into_iter()
            .map(|k| k as usize)
            .filter(|&k| leiter[k].c.iter().any(|&q| ok_pt(q)) || abtasten(&leiter[k].c, 5.0).iter().any(|x| ok_pt(x.0)))
            .collect();
        ls.sort_unstable();
        if ls.is_empty() {
            fehler = Some("Schleife: kein Netz".into());
            continue;
        }
        let mut lk: HashMap<usize, usize> = HashMap::new();
        let mut pos: Vec<P2> = vec![];
        for &k in &ls {
            let lt = &leiter[k];
            for (v, q) in [(lt.a, lt.c[0]), (lt.b, *lt.c.last().unwrap())] {
                if !lk.contains_key(&v) {
                    lk.insert(v, pos.len());
                    pos.push(q);
                }
            }
        }
        let n = pos.len();
        let naechst = |q: P2| {
            (0..n)
                .min_by(|&x, &y| hyp(pos[x], q).partial_cmp(&hyp(pos[y], q)).unwrap())
                .unwrap()
        };
        let (k_start, k_ende) = (naechst(c[0]), naechst(*c.last().unwrap()));
        if k_start == k_ende {
            fehler = Some("Schleife: Start = Ende".into());
            continue;
        }
        let key = (l.rid, ri);
        let emk = |g: &[P2]| -> f64 {
            let mut x = 0.0;
            for (q, dv) in abtasten(g, p.schritt) {
                x += -s_poly(q, &poly, &bb) * dv[0];
            }
            x
        };
        let mut ia: Vec<usize> = vec![];
        let mut ib: Vec<usize> = vec![];
        let mut eps: Vec<f64> = vec![];
        let mut g_hin: Vec<f64> = vec![];
        let mut g_rueck: Vec<f64> = vec![];
        for &k in &ls {
            let lt = &leiter[k];
            ia.push(lk[&lt.a]);
            ib.push(lk[&lt.b]);
            eps.push(emk(&lt.c));
            // Schritt 50: Kern des Abstands zur Linie der Sackgasse
            let (mut gh, mut gr) = netz.leitwerte(k, p.diode);
            let f = netz.kern_faktor(k, p.beleg_beta, 3.0 * p.kern_sigma, |q| proj(q, &c, &cm).1);
            gh *= f;
            gr *= f;
            g_hin.push(gh);
            g_rueck.push(gr);
        }
        // virtueller Rückleiter Ende -> außen zurück -> Start
        let m0 = ls.len();
        let mut vg: Vec<P2> = vec![pos[k_ende]];
        vg.extend(aussen.iter().rev().copied());
        vg.push(pos[k_start]);
        ia.push(k_ende);
        ib.push(k_start);
        eps.push(emk(&vg));
        g_hin.push(1.0);
        g_rueck.push(1.0);
        // Stützleiter (--ind_bruecke_stuetz): längs der Linie Start -> Ende, Widerstand Länge·stuetz; nie im Weg
        let j_st = if p.bruecke_stuetz && p.stuetz > 0.0 && k_start != k_ende {
            ia.push(k_start);
            ib.push(k_ende);
            eps.push(0.0);
            g_hin.push(1.0 / (ll.max(0.5) * p.stuetz));
            g_rueck.push(1.0 / (ll.max(0.5) * p.stuetz));
            Some(ia.len() - 1)
        } else {
            None
        };
        let strom = match loese_netz(n, &ia, &ib, &eps, &g_hin, &g_rueck) {
            Ok((x, _)) => x,
            Err(e) => {
                fehler = Some(format!("Schleife: {}", e));
                continue;
            }
        };
        if let Some(js) = j_st {
            let i_r = strom[m0].abs();
            if i_r > 0.0 {
                stuetz_z.lock().unwrap().push(vec![
                    Some("bruecke".into()),
                    Some(key.0.to_string()),
                    Some(key.1.to_string()),
                    None,
                    None,
                    Some(format!("{:.4}", (strom[js].abs() / i_r).min(1.0))),
                    Some(format!("{:.1}", ll)),
                ]);
            }
        }
        // Lesart der Brückenschleife (Komponente lesart)
        let bf = crate::lesart::BrueckenFeld {
            strom: &strom,
            ia: &ia,
            ib: &ib,
            m0,
            ls: &ls,
            leiter,
            c: &c,
            cm: &cm,
            ll,
            n,
            nb,
            k_start,
            k_ende,
            bin: &bin,
            ok_pt: &ok_pt,
        };
        let (je, vk, weg) = crate::lesart::lies_bruecke(&bf);
        je_out.push((key, je, vk));
        match weg {
            Some(liste) => out.push((key, liste, 1)),
            None => {
                fehler = Some("Schleife: kein Weg".into());
                continue;
            }
        }
    }
    (out, fehler, je_out)
}
