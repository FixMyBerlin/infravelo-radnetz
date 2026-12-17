//! Komponente Zweipol-Löser, Fenster: Sammelschienen an den Enden einer Kette von Abschnitten, Wege dazwischen.

use crate::geo::*;
use crate::induktion::*;
use crate::kontext::*;
use rayon::prelude::*;
use std::collections::{HashMap, HashSet};
use std::time::Instant;

/// Schritt 62: Fenster über aufeinanderfolgende Abschnitte (Zweipol je Fenster, Wege auf die Abschnitte verteilt);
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
    let zelle = k.netz.zelle;
    let stuetz_z = k.stuetz_z;
    let fenster_fehl = k.fenster_fehl;
    let aufschub = k.aufschub;
    let mut fz: HashMap<usize, (Vec<(usize, bool)>, usize)> = HashMap::new();
    let mut fz_alt: Vec<(usize, usize, f64, f64, Vec<(usize, bool)>)> = vec![];
    let tf3 = Instant::now();
    // Schritt 62j: Einheiten. Je Halbkante eine Einheit (Kennung = Halbkante; Umläufe ohne Knotenpunkt), Ketten von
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
    let dpoly = |q: P2, g: &[P2]| -> f64 { g.windows(2).map(|w| dist_seg(q, w[0], w[1])).fold(f64::INFINITY, f64::min) };
    // je Fenster über aufeinanderfolgende Einheiten ds: Status, Stücke (Einheit, Leiter, Gewicht)
    type FenErg = (u8, Vec<(usize, Vec<(usize, bool)>, f64)>);
    // Schritt 78: sa / sc = feste Schienen (Netzknoten) an Anfang / Ende statt der Schiene nach Station
    let loese = |ds: &[usize], sa: Option<&HashSet<usize>>, sc: Option<&HashSet<usize>>| -> FenErg {
        let (d1, d2) = (ds[0], *ds.last().unwrap());
        let (g1, g2) = (ug(d1), ug(d2));
        let (pa, pc) = (g1[0], *g2.last().unwrap());
        if hyp(pa, pc) < r_bus {
            return (1u8, vec![]);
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
        let mut ls: Vec<usize> = kand
            .into_iter()
            .map(|k| k as usize)
            .filter(|&k| {
                let l = &leiter[k];
                l.c.iter().any(|&q| dpoly(q, &g12) <= band3) || abtasten(&l.c, 5.0).iter().any(|x| dpoly(x.0, &g12) <= band3)
            })
            .collect();
        ls.sort_unstable();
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
            // Schritt 62c: Schiene nach Station längs a -> b -> c (Anfangs-/Endbereich, auch davor/dahinter)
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
        let r3 = 3.0 * p.kern_sigma;
        let (mut ia, mut ib, mut gh, mut gr) =
            netz.leiter_einbauen(&ls, &mut knoten, p.diode, p.beleg_beta, r3, |q| dpoly(q, &g12));
        // Stützleiter (--ind_fenster_stuetz): je Halbkante des Fensters ein virtueller Leiter längs der RVN-Linie
        // zwischen den nächsten Netzknoten an ihren Enden (höchstens band), Widerstand Länge·stuetz; nie im Weg
        let m_real = ia.len();
        let mut v_len: Vec<f64> = vec![];
        let mut v_d: Vec<usize> = vec![];
        if p.fenster_stuetz && p.stuetz > 0.0 && m_real > 0 {
            let ks = crate::netz::KnotenSuche::neu(kn_xy, lk.keys().copied(), zelle);
            let naechst = |q: P2| -> Option<usize> { ks.naechster(q, band3) };
            for &u in ds {
                for &d in &einh[u] {
                    let g = dart_geom(d);
                    if let (Some(va), Some(vb)) = (naechst(g[0]), naechst(*g.last().unwrap())) {
                        let (a, b) = (lk[&va], lk[&vb]);
                        if a == b {
                            continue;
                        }
                        let len =
                            (hyp(kn_xy[va], g[0]) + kum(&g).last().copied().unwrap_or(0.0) + hyp(*g.last().unwrap(), kn_xy[vb]))
                                .max(0.5);
                        ia.push(a);
                        ib.push(b);
                        gh.push(1.0 / (len * p.stuetz));
                        gr.push(1.0 / (len * p.stuetz));
                        v_len.push(len);
                        v_d.push(d);
                    }
                }
            }
        }
        let len_j = |j: usize| -> f64 {
            if j < m_real {
                leiter[ls[j]].len
            } else {
                v_len[j - m_real]
            }
        };
        let m0 = ia.len();
        let quelle_da = ia.iter().chain(ib.iter()).any(|&x| x == 0);
        let senke_da = ia.iter().chain(ib.iter()).any(|&x| x == 1);
        if m0 == 0 || !quelle_da || !senke_da {
            return (2u8, vec![]);
        }
        let zp = crate::zweipol::Zweipol {
            n,
            ia: &ia,
            ib: &ib,
            gh: &gh,
            gr: &gr,
        };
        let strom = match zp.loese() {
            Ok(x) => x,
            Err(_) => return (3u8, vec![]),
        };
        let i_ges = strom[m0].abs();
        if !(i_ges > 1e-12) {
            return (2u8, vec![]);
        }
        if !v_d.is_empty() {
            let mut sz = stuetz_z.lock().unwrap();
            for (t, &d) in v_d.iter().enumerate() {
                let j = m_real + t;
                let dr = if strom[j] >= 0.0 { d } else { d ^ 1 };
                if let Some((rid, ri)) = richtung(dr) {
                    sz.push(vec![
                        Some("fenster".into()),
                        Some(rid.to_string()),
                        Some(ri.to_string()),
                        None,
                        None,
                        Some(format!("{:.4}", strom[j].abs() / i_ges)),
                        Some(format!("{:.1}", v_len[t])),
                    ]);
                }
            }
        }
        // Wege 0 -> 1 längs des Stroms
        let (mut rest, adj) = zp.rest_und_wege(&strom, i_ges, m0);
        let mut aus: Vec<(usize, Vec<(usize, bool)>, f64)> = vec![];
        // Weg 0 -> 1 auf die Abschnitte des Fensters verteilen (Komponente lesart)
        let fl = crate::lesart::FensterLesung {
            ds,
            ugs: ds.iter().map(|&u| ug(u)).collect(),
            ls: &ls,
            m_real,
            leiter,
            strom: &strom,
        };
        let verteile = |seq: &Vec<usize>, w_: f64| fl.verteile(seq, w_);
        // Profilweg (--ind_pfad_profil): je 5-m-Bin längs der Fensterlinie die Siegerform des Vorwärtsstroms (Regel wie
        // die Strom-Lesart), dann günstigster Weg 0 -> 1 auf dem vollen Strom mit Strafe je Meter abweichender Form;
        // Rückgabe mit Gewicht -1 (Kennung), wird gewählter Weg, nicht Alternative
        if p.pfad_profil {
            if let Some(seq) = fl.profilweg(&rest, &adj, i_ges, n, &g12, band3, &v_len, p.weich_min, p.profil_strafe) {
                aus.extend(verteile(&seq, -1.0));
            }
        }
        for (seq, w_) in zp.zerlege(&mut rest, &adj, i_ges, p.topo_n, |j| len_j(j), Some(1.0 - p.topo_rest)) {
            aus.extend(verteile(&seq, w_));
        }
        let zufluss1 = zp.zufluss(&strom, m0);
        if zufluss1 < 0.5 * i_ges {
            return (4u8, aus);
        }
        (0u8, aus)
    };
    // Weg einer Einheit auf ihre Halbkanten: je Abtastpunkt die nächste Halbkante, laufendes Maximum
    let auf_darts = |u: usize, liste: &Vec<(usize, bool)>| -> Vec<(usize, Vec<(usize, bool)>)> {
        let ds = &einh[u];
        if ds.len() == 1 {
            return vec![(ds[0], liste.clone())];
        }
        let gs: Vec<Vec<P2>> = ds.iter().map(|&d| dart_geom(d)).collect();
        let mut je: Vec<Vec<(usize, bool)>> = vec![vec![]; ds.len()];
        let mut stufe = 0usize;
        for &(k, hin) in liste {
            let c: Vec<P2> = if hin {
                leiter[k].c.clone()
            } else {
                leiter[k].c.iter().rev().copied().collect()
            };
            // je Leiter genau eine Halbkante: die mit den meisten Abtastpunkten (laufendes Maximum), damit sich
            // aufeinanderfolgende Halbkanten an einem Leiterende treffen
            let mut zahl: HashMap<usize, usize> = HashMap::new();
            for (q, _) in abtasten(&c, 5.0) {
                let (mut bj, mut bd) = (0usize, f64::INFINITY);
                for (j, g) in gs.iter().enumerate() {
                    let d_ = dpoly(q, g);
                    if d_ < bd {
                        bd = d_;
                        bj = j;
                    }
                }
                stufe = stufe.max(bj);
                *zahl.entry(stufe).or_insert(0) += 1;
            }
            let s_ = zahl
                .into_iter()
                .max_by(|a, b| a.1.cmp(&b.1).then(b.0.cmp(&a.0)))
                .map(|x| x.0)
                .unwrap_or(stufe);
            je[s_].push((k, hin));
        }
        ds.iter().copied().zip(je).filter(|x| !x.1.is_empty()).collect()
    };
    // ---- Schritt 67 / 78: Stummel = Lauf von Brücken-Abschnitten im Umlauf; Fenster je Stummelstück bzw. Stück von
    //      Spitze zu Spitze (siehe unten), sonst Induktion. Zweiter Lauf (zweit): wartende Stücke mit festen Schienen.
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
        // Schritt 78: Umlauf an jeder Sackgasse (Spitze = Wende) schneiden. Zwei oder mehr getrennte Stummel (Brückenläufe
        // mit Spitze) oder nur Brücken: ganzer Umlauf in Stücke von Spitze zu Spitze (Fenster). Sonst Induktion für die
        // Fläche, Brückenläufe an den Spitzen geteilt; Stücke mit Ende am Fuß / Inselanschluss warten auf die Flächenwege.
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
            // --ind_stummel_wie_einer: Flächen mit mehreren Stummeln wie mit einem (Flächeninduktion, Stummelstücke an
            // den Spitzen geteilt, am Fuß mit Schiene aus den Flächenwegen); nicht die Außenfläche, nicht nur Brücken
            let kl: u8 = if alle_br || n_sp >= 2 {
                if p.stummel_wie_einer && !alle_br && flaeche_von(&faces[fi_]) < 0.0 {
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
    {
        let mut ff = fenster_fehl.lock().unwrap();
        for ((art, us_), e) in jobs.iter().zip(&erg_s) {
            if e.0 == 0 && e.1.iter().any(|x| x.2 >= 0.0) {
                continue;
            }
            let mut g: Vec<P2> = vec![];
            let mut rids: Vec<String> = vec![];
            for &u in us_ {
                let gu = ug(u);
                if g.is_empty() {
                    g = gu;
                } else {
                    g.extend_from_slice(&gu[1..]);
                }
                for &d in &einh[u] {
                    let rs = lin[d / 2].rid.to_string();
                    if rids.last() != Some(&rs) {
                        rids.push(rs);
                    }
                }
            }
            let art_t = match art {
                0 => "stummel",
                1 => "spitze_spitze",
                _ => "zweiter_lauf",
            };
            let grund = match e.0 {
                0 => "kein_weg_stueck",
                1 => "enden_naeher_als_schiene",
                2 => "schienen_nicht_verbunden",
                3 => "loeser_fehler",
                _ => "zufluss_gering",
            };
            ff.push(vec![
                Some(art_t.to_string()),
                Some(e.0.to_string()),
                Some(grund.to_string()),
                Some(us_.len().to_string()),
                Some(format!("{:.1}", kum(&g).last().copied().unwrap_or(0.0))),
                Some(rids.join(",")),
                if g.len() >= 2 { Some(wkt(&g)) } else { None },
            ]);
        }
    }
    let mut kand3: HashMap<usize, Vec<(Vec<(usize, bool)>, f64)>> = HashMap::new();
    let mut profil_u: Vec<(usize, Vec<(usize, bool)>)> = vec![];
    let mut n_ok = [[0usize; 2]; 4];
    for ((art, _), e) in jobs.iter().zip(&erg_s) {
        n_ok[*art as usize][if e.0 == 0 && !e.1.is_empty() { 0 } else { 1 }] += 1;
        for (u, liste, w_) in e.1.clone() {
            if w_ < 0.0 {
                profil_u.push((u, liste));
                continue;
            }
            let v = kand3.entry(u).or_default();
            match v.iter_mut().find(|x| x.0 == liste) {
                Some(x) => x.1 += w_,
                None => v.push((liste, w_)),
            }
        }
    }
    let mut kand_d: HashMap<usize, Vec<(Vec<(usize, bool)>, f64)>> = HashMap::new();
    for (u, v) in kand3 {
        for (liste, w_) in v {
            for (d, l_) in auf_darts(u, &liste) {
                let e = kand_d.entry(d).or_default();
                match e.iter_mut().find(|x| x.0 == l_) {
                    Some(x) => x.1 += w_,
                    None => e.push((l_, w_)),
                }
            }
        }
    }
    // Profilwege je Halbkante: der häufigste Weg über die Fenster, die die Halbkante enthalten
    let mut profil_d: HashMap<usize, Vec<(Vec<(usize, bool)>, usize)>> = HashMap::new();
    for (u, liste) in &profil_u {
        for (d, l_) in auf_darts(*u, liste) {
            let e = profil_d.entry(d).or_default();
            match e.iter_mut().find(|x| x.0 == l_) {
                Some(x) => x.1 += 1,
                None => e.push((l_, 1)),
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
            .unwrap_or_else(|| v[0].0.clone());
        fz.insert(d, (gewaehlt, v.len()));
        for (rang, (liste, w_)) in v.iter().enumerate() {
            fz_alt.push((d, rang + 1, *w_, w_ / summe.max(1e-12), liste.clone()));
        }
    }
    let mut n_ri = [[0usize; 2]; 3];
    for d in 0..2 * nl {
        if richtung(d).is_some() {
            let kl = fl_klasse.get(&d).copied().unwrap_or(0) as usize;
            n_ri[kl][if fz.contains_key(&d) { 0 } else { 1 }] += 1;
        }
    }
    if zweit.is_some() {
        let mut st_z = [0usize; 5];
        for e in &erg_s {
            st_z[(e.0 as usize).min(4)] += 1;
        }
        println!(
            "INDUKTION: Stummelschiene, zweiter Lauf: {} Stücke, mit Weg {}, ohne Weg {} (Status 0/1/2/3/4: {:?}), Richtungen mit Weg {} ({:.1} s)",
            jobs.len(), n_ok[3][0], n_ok[3][1], st_z, fz.len(), tf3.elapsed().as_secs_f64()
        );
        return (fz, fz_alt);
    }
    println!(
        "INDUKTION: Stummelschiene: Umläufe 0 / 1 / >=2 Stummel (oder nur Brücken) {} / {} / {}; Fenster Spitze-Spitze im Stummel {} gelöst, {} ohne Weg; Fenster Spitze-Spitze über den Umlauf {} gelöst, {} ohne Weg; {} Stücke warten auf Flächenwege",
        n_fl[0], n_fl[1], n_fl[2], n_ok[0][0], n_ok[0][1], n_ok[1][0], n_ok[1][1], n_auf
    );
    println!(
        "INDUKTION: Stummelteile: RVN-Richtungen 0: Induktion {}, 1: Fenster {} Induktion {}, >1: Fenster {} Induktion {} ({:.1} s)",
        n_ri[0][0] + n_ri[0][1], n_ri[1][0], n_ri[1][1], n_ri[2][0], n_ri[2][1], tf3.elapsed().as_secs_f64()
    );
    (fz, fz_alt)
}
