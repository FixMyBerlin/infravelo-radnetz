//! Flächen-Induktion mit Stummelauflösung: je Fläche der RVN-Einbettung ein gleichmäßig verteilter Fluss, Strom im Band
//! um den Flächenrand auf dem Routinggraph, Lesart je RVN-Richtung (Fläche rechts der Richtung).
//!
//! - Knoten: Union-Find der RVN-Linienenden <= `schnapp` m (Geometrie); Übergänge je gemeinsamem Endpunkt.
//! - Einbettung: Winkelordnung der ausgehenden Halbkanten je Knoten (Richtung 10 m in die Linie); Fläche rechts einer
//!   Halbkante: am Kopfknoten die gegen den Uhrzeigersinn nächste Halbkante nach der Gegenkante. Keine Planarität
//!   nötig: der Umlauf zerlegt alle Halbkanten; Überlappungen über die Windungszahl. Umläufe ohne Brücken in Kreise
//!   zerlegt (Schritt 78, Stummelschiene).
//! - Antrieb: Flussdichte = Windungszahl w des Umlaufs (im Uhrzeigersinn umlaufene Flächen w = -1). Eichung
//!   A_x = -S(x, y), A_y = 0 mit S(x, y) = Σ_c s_c·min(y, y_c) über die Schnitte c der Senkrechten bei x mit dem Umlauf
//!   (s_c = +1 für Randstücke nach -x, -1 nach +x); rot A = w. EMK eines Leiters = ∫ A_x dx (Abtastung).
//! - Netz: ganze Routingkanten als Leiter; in beide Richtungen befahrbar = ein freier Leiter (Widerstand je
//!   Stromrichtung), Einbahn = Diode (Gegenrichtung ×diode). Widerstand Länge (Radinfra) bzw. Länge·strasse_fak,
//!   Leitwert ×(1 + β·Kern) nahe der RVN-Linie.
//! - Lösung je Fläche auf dem Band (Abstand <= band zum Umlauf), dünne Cholesky (faer), Diodeniteration; parallel.
//! - Lesart: topologischer Schnitt (Kreise mit Umlaufzahl 1, an den Sektorgrenzen geschnitten), Rückfall Zellen-Lesart;
//!   Stummel und Stücke von Spitze zu Spitze über Fenster mit Sammelschienen; Brücken über virtuelle Schleifen; Form je
//!   Richtung aus dem Vorwärtsstrom je 5-m-Bin (Rang, dann Strom; GESCH vor BUS).

use crate::formen::*;
use crate::geo::*;
use crate::induktion::*;
use crate::kontext::*;
use rayon::prelude::*;
use std::collections::{BinaryHeap, HashMap, HashSet};
use std::time::Instant;

pub fn lauf(schema: &str, p: &IndPar) {
    let t_ges = Instant::now();
    let sch = format!("\"{}\"", schema);
    // ---- Topologie des RVN (Komponente topo)
    let tp = crate::topo::baue(p, t_ges);
    let (lin, lidx, nl, face_of, faces, bruecke, teile, teil_of, topo) =
        (&tp.lin, &tp.lidx, tp.nl, &tp.face_of, &tp.faces, &tp.bruecke, &tp.teile, &tp.teil_of, &tp.topo);
    let (umlauf_z, blockiert_teil, ketten, in_kette) = (tp.umlauf_z.clone(), &tp.blockiert_teil, &tp.ketten, &tp.in_kette);
    let dart_geom = |d: usize| -> Vec<P2> { tp.dart_geom(d) };
    let tail = |d: usize| -> usize { tp.tail(d) };
    let head = |d: usize| -> usize { tp.head(d) };
    let richtung = |d: usize| -> Option<(i64, i32)> { tp.richtung(d) };
    let laenge_d = |d: usize| tp.laenge_d(d);
    // ---- Routingnetz (Komponente netz: Grundnetz, Gitter, Leitwerte, Kern)
    let t0 = Instant::now();
    let netz = crate::netz::Netz::laden(p.strasse_fak);
    let leiter = &netz.leiter;
    let kn_xy = &netz.kn_xy;
    println!("INDUKTION: Netz {} Leiter, {} Knoten ({:.1} s)", leiter.len(), kn_xy.len(), t0.elapsed().as_secs_f64());
    // ---- Schritt 62: Fenster. Über aufeinanderfolgende Abschnitte a -> b -> c: Netz im Band um sie, Sammelschiene an a
    //      (Quelle) und an c (Senke), ideale Quelle, Dioden. Strom in Wege a -> c zerlegt (günstigster Weg auf dem
    //      Reststrom, Gewicht = Engpass / Gesamtstrom), jeder Weg auf die Abschnitte verteilt. Je Halbkante gleiche Stücke
    //      zusammengefasst, Rang 1 = schwerstes. Ergebnis: Weg je Halbkante (Leiter, Zahl der Alternativen), Alternativen.
    // Schritt 78 (Stummelschiene): Stummelstücke mit Ende an einem Stummelfuß / Inselanschluss warten auf die
    //      Flächenwege (Einheiten, Fuß am Anfang, Fuß am Ende, Umlauf); zweiter Lauf mit festen Schienen
    let aufschub: std::sync::Mutex<Vec<Aufschub>> = std::sync::Mutex::new(vec![]);
    // Fenster ohne Weg (Diagnose -> <schema>.fenster_ohne_weg): Art, Status, Abschnitte, Länge, RVN-Linien, Geometrie
    let fenster_fehl: std::sync::Mutex<Vec<Vec<Option<String>>>> = std::sync::Mutex::new(vec![]);
    // Strom über Stützleiter (Diagnose, Lückensignal -> <schema>.stuetz_strom): Art, RVN-Linie, Richtung, (Ring: abgehende
    // Linie und Richtung), Anteil am Gesamtstrom der Lösung, Länge
    let stuetz_z: std::sync::Mutex<Vec<Vec<Option<String>>>> = std::sync::Mutex::new(vec![]);
    let k = crate::kontext::Kontext {
        p,
        tp: &tp,
        netz: &netz,
        stuetz_z: &stuetz_z,
        fenster_fehl: &fenster_fehl,
        aufschub: &aufschub,
    };
    let fenster_lauf = |zweit: Option<&Vec<Zweit>>| -> FzErg { crate::fenster::fenster_lauf(&k, zweit) };
    let (fz, fz_alt) = fenster_lauf(None);
    // ---- Schritt 63: Knotenring auf den gewählten Wegen. Je Knotenpunkt (Grad > 2) die Ecken der
    //      Flächen gegen den Uhrzeigersinn: Ecke j = (i_j -> o_j) mit i_j = e_j umgekehrt, o_j = e_{j+1}. Ringschritt
    //      c_x -> c_y: Fenster um den Knotenpunkt (Radius max(50, 0.75·Lücke + 40)), Schiene Quelle = letzte schiene_m des
    //      Rang-1-Wegs von i_x, Schiene Senke = erste schiene_m des Wegs von o_y, ideale Quelle, Dioden, Leitwert wie die
    //      Fenster (Kern zu den beiden RVN-Linien). Verbinder = stärkster Weg Quelle -> Senke, bis 5 Alternativen.
    //      Abbiegen i_a -> o_b: gegen den Uhrzeigersinn über alle Ringschritte, sonst im Uhrzeigersinn, sonst Paar.
    // Schritt 69: Ring als Funktion der gewählten Wege (rp), nach der Lesart auf den Endwegen; offene Ecken als Paarfeld.
    let ring_lauf = |rp: &HashMap<usize, (Vec<(usize, bool)>, usize)>| -> RingZ { crate::ring::ring_lauf(&k, rp) };

    // Seitenbreiten je 5-m-Bin einer RVN-Linie: äußerste parallele Anlage rechts (dr) und links (dl), hat = Bin mit Anlage
    let breiten_von = |i: usize| -> (Vec<f64>, Vec<f64>, Vec<bool>) { crate::schleife::breiten_von(&k, i) };
    // Schritt 51: Halbstreifen je Halbkante auf der Flächenseite (RVN-Linie bis äußerste parallele Anlage + 1 m,
    // 3..26 m); gleiche Umlaufrichtung wie die Fläche (Inneres rechts), ihr Fluss wird von der Fläche abgezogen
    let halb: Vec<[Option<(Vec<P2>, [f64; 4])>; 2]> = (0..nl)
        .into_par_iter()
        .map(|i| {
            let (dr, dlm, _) = breiten_von(i);
            let mach = |c: &[P2], w: &[f64]| -> Option<(Vec<P2>, [f64; 4])> {
                let cm = kum(c);
                let ll = *cm.last().unwrap();
                if ll < 1.0 {
                    return None;
                }
                let nb = w.len();
                let xs: Vec<f64> = c.iter().map(|q| q[0]).collect();
                let ys: Vec<f64> = c.iter().map(|q| q[1]).collect();
                let mut stat: Vec<f64> = vec![0.0];
                for b in 0..nb {
                    stat.push(((b as f64 + 0.5) * 5.0).min(ll));
                }
                stat.push(ll);
                let mut aussen: Vec<P2> = vec![];
                for (j, &st) in stat.iter().enumerate() {
                    let b = if j == 0 { 0 } else { (j - 1).min(nb - 1) };
                    let h = (w[b] + 1.0).clamp(3.0, 26.0);
                    let q = [crate::geo::interp(st, &cm, &xs), crate::geo::interp(st, &cm, &ys)];
                    let (_, _, t) = proj(q, c, &cm);
                    aussen.push([q[0] + h * t[1], q[1] - h * t[0]]);
                }
                let mut poly: Vec<P2> = c.to_vec();
                poly.extend(aussen.iter().rev().copied());
                poly.push(c[0]);
                let mut bb = [f64::INFINITY, f64::INFINITY, f64::NEG_INFINITY, f64::NEG_INFINITY];
                for q in &poly {
                    bb = [bb[0].min(q[0]), bb[1].min(q[1]), bb[2].max(q[0]), bb[3].max(q[1])];
                }
                Some((poly, bb))
            };
            let c = &lin[i].c;
            let rev: Vec<P2> = c.iter().rev().copied().collect();
            let wl: Vec<f64> = dlm.iter().rev().copied().collect();
            [mach(c, &dr), mach(&rev, &wl)]
        })
        .collect();
    // Brücken (Sackgassen) werden über virtuelle Schleifen gelesen
    let lin_br: Vec<bool> = bruecke.clone();

    // ---- je Fläche
    let t0 = Instant::now();
    let erg: Vec<FlErg> = teile.par_iter().enumerate().map(|(fi, teil)| crate::flaeche::loese_flaeche(&k, &halb, fi, teil)).collect();
    let t_fl = t0.elapsed().as_secs_f64();
    println!("INDUKTION: {} Flächen gelöst ({:.1} s)", erg.len(), t_fl);
    // ---- Schritt 78: wartende Stummelstücke mit festen Schienen. Schiene an einem Fuß / Inselanschluss v = Netzknoten der
    //      Wege der Nicht-Brücken-Halbkanten des Umlaufs mit Kopf oder Schwanz v, höchstens stummel_schiene_m von v. Ohne Weg in
    //      Reichweite keine Schiene (Stück bleibt ohne Weg; kein Rückfall auf eine Schiene am Knoten).
    // Ketten ohne Schiene an einem Ende: kein Fenster, ihre Richtungen behalten den Weg aus dem eigenen Umlauf
    let mut kette_ohne_schiene: HashSet<usize> = HashSet::new();
    let (fz, fz_alt) = {
        let mut fz = fz;
        let mut fz_alt = fz_alt;
        let auf = std::mem::take(&mut *aufschub.lock().unwrap());
        let schiene_bei = |fi_: usize, v: usize| -> Option<HashSet<usize>> {
            let mut s_: HashSet<usize> = HashSet::new();
            for &d in &faces[fi_] {
                if bruecke[d] || (head(d) != v && tail(d) != v) {
                    continue;
                }
                let g = dart_geom(d);
                let pv = if head(d) == v { *g.last().unwrap() } else { g[0] };
                let weg = fz.get(&d).or_else(|| erg.get(teil_of[d]).and_then(|e| e.zu.get(&d)));
                if let Some((liste, _)) = weg {
                    for &(k, _) in liste {
                        for w in [leiter[k].a, leiter[k].b] {
                            if hyp(kn_xy[w], pv) <= p.stummel_schiene_m {
                                s_.insert(w);
                            }
                        }
                    }
                }
            }
            if s_.is_empty() { None } else { Some(s_) }
        };
        // Schiene an Knoten v: Netzknoten der Wege aller Richtungen mit Kopf oder Schwanz v, die nicht in einer Kette
        // liegen und nicht aus einem blockierten Umlauf stammen, höchstens stummel_schiene_m von v
        let schiene_nb = |v: usize| -> Option<HashSet<usize>> {
            let mut s_: HashSet<usize> = HashSet::new();
            for d in 0..2 * nl {
                if (head(d) != v && tail(d) != v) || richtung(d).is_none() || in_kette.contains(&d) {
                    continue;
                }
                let weg = fz.get(&d).or_else(|| {
                    if bruecke[d] || blockiert_teil.contains(&teil_of[d]) { None } else { erg.get(teil_of[d]).and_then(|e| e.zu.get(&d)) }
                });
                let g = dart_geom(d);
                let pv = if head(d) == v { *g.last().unwrap() } else { g[0] };
                if let Some((liste, _)) = weg {
                    for &(k, _) in liste {
                        for w in [leiter[k].a, leiter[k].b] {
                            if hyp(kn_xy[w], pv) <= p.stummel_schiene_m {
                                s_.insert(w);
                            }
                        }
                    }
                }
            }
            if s_.is_empty() { None } else { Some(s_) }
        };
        let mut z: Vec<Zweit> = vec![];
        let mut n_ohne_schiene = 0usize;
        // --ind_bruecke_zweipol: Schiene am Fuß 1. aus der eigenen Fläche, 2. aus den Wegen aller Richtungen am Fuß (jede Fläche),
        // 3. Sammelschiene am Fuß (keine feste Schiene -> Fenster nimmt die Netzknoten bis fenster_bus um das Ende)
        let mut n_fuss = [0usize; 3];
        for (us_, a_, c_, fi_) in &auf {
            if p.bruecke_zweipol {
                let mut fuss = |v: Option<usize>| -> Option<HashSet<usize>> {
                    let v = v?;
                    if let Some(s_) = schiene_bei(*fi_, v) {
                        n_fuss[0] += 1;
                        return Some(s_);
                    }
                    if let Some(s_) = schiene_nb(v) {
                        n_fuss[1] += 1;
                        return Some(s_);
                    }
                    n_fuss[2] += 1;
                    None
                };
                let (sa, sc) = (fuss(*a_), fuss(*c_));
                z.push((us_.clone(), sa, sc));
                continue;
            }
            let sa = a_.and_then(|v| schiene_bei(*fi_, v));
            let sc = c_.and_then(|v| schiene_bei(*fi_, v));
            if (a_.is_some() && sa.is_none()) || (c_.is_some() && sc.is_none()) {
                n_ohne_schiene += 1;
                continue;
            }
            z.push((us_.clone(), sa, sc));
        }
        if p.bruecke_zweipol {
            println!(
                "INDUKTION: Stummelschiene: {} wartende Stücke; Füße mit Schiene aus der eigenen Fläche {}, aus Nachbarwegen {}, Sammelschiene {}",
                auf.len(),
                n_fuss[0],
                n_fuss[1],
                n_fuss[2]
            );
        } else {
            println!("INDUKTION: Stummelschiene: {} wartende Stücke, {} ohne Flächenweg in {} m (ohne Weg)", auf.len(), n_ohne_schiene, p.stummel_schiene_m);
        }
        if !ketten.is_empty() {
            let (mut n_k, mut n_f, mut n_ohne) = (0usize, 0usize, 0usize);
            for kette in ketten {
                let sa = schiene_nb(tail(kette[0]));
                let sc = schiene_nb(head(*kette.last().unwrap()));
                n_k += 1;
                if sa.is_none() || sc.is_none() {
                    n_ohne += 1;
                    kette_ohne_schiene.extend(kette.iter().copied());
                    continue;
                }
                // lange Ketten in Fenster bis fenster_max_m; Schienen nur an den Kettenenden, innen Schiene nach Station
                let mut stuecke: Vec<Vec<usize>> = vec![];
                let mut cur: Vec<usize> = vec![];
                let mut m = 0.0;
                for &d in kette {
                    cur.push(d);
                    m += laenge_d(d);
                    if m >= p.fenster_max_m {
                        stuecke.push(std::mem::take(&mut cur));
                        m = 0.0;
                    }
                }
                if !cur.is_empty() {
                    stuecke.push(cur);
                }
                let ns_ = stuecke.len();
                for (i, st) in stuecke.into_iter().enumerate() {
                    let a_ = if i == 0 { sa.clone() } else { None };
                    let c_ = if i + 1 == ns_ { sc.clone() } else { None };
                    z.push((st, a_, c_));
                    n_f += 1;
                }
            }
            println!(
                "INDUKTION: Umlauffenster: {} Ketten ({} Richtungen) -> {} Fenster, {} Ketten ohne Weg in {} m an einem Ende",
                n_k,
                in_kette.len(),
                n_f,
                n_ohne,
                p.stummel_schiene_m
            );
        }
        let (fz2, fz_alt2) = fenster_lauf(Some(&z));
        let neu: HashSet<usize> = fz2.keys().copied().collect();
        fz_alt.retain(|x| !neu.contains(&x.0));
        fz_alt.extend(fz_alt2);
        fz.extend(fz2);
        (fz, fz_alt)
    };
    let (a_, b_) = erg.iter().fold((0, 0), |s_, e| (s_.0 + e.umlauf_n.0, s_.1 + e.umlauf_n.1));
    println!("INDUKTION: Lesart fluss: {} Richtungen aus dem Flächenumlauf, {} mit eigener Suche", a_, b_);

    // ---- Brücken-Kanten (Sackgassen) über virtuelle Schleifen
    let t0 = Instant::now();
    // ---- Virtuelle Schleifen an Sackgassen/Brücken: je Richtung eigene Lösung.
    //      Flussgebiet rechts der Fahrtrichtung zwischen Straßenrand (Seitenbreite + 1 m) und Rand + Breite; virtueller
    //      Rückleiter vom Endknoten über den äußeren Rand zum Startknoten (nur im Löser, nie in Ausgaben). Im Korridor
    //      kein Fluss: alle Anlagen der Straße (beide Seiten) gleich angetrieben, Leitwert entscheidet, keine Seitenregel.
    let schleife_feld = |i: usize| -> (Vec<((i64, i32), Vec<(usize, bool)>, usize)>, Option<String>, LJe) { crate::schleife::schleife_feld(&k, i) };
    // --ind_bruecke_zweipol: keine virtuellen Schleifen; Brücken-Richtungen nur aus den Zweipol-Fenstern
    let br_lin: Vec<usize> = if p.bruecke_zweipol { vec![] } else { (0..nl).filter(|&i| lin_br[2 * i]).collect() };
    let lin_erg: Vec<(Vec<((i64, i32), Vec<(usize, bool)>, usize)>, Option<String>, LJe)> =
        br_lin.par_iter().map(|&i| schleife_feld(i)).collect();
    let mut lin_je: HashMap<(i64, i32), Vec<HashMap<String, f64>>> = HashMap::new();
    let mut lin_vk: HashMap<(i64, i32), HashMap<usize, (bool, f64)>> = HashMap::new();
    let mut lin_zu: HashMap<(i64, i32), (Vec<(usize, bool)>, usize)> = HashMap::new();
    let mut lin_fehler: HashMap<i64, String> = HashMap::new();
    for (&i, (v, f, je)) in br_lin.iter().zip(lin_erg) {
        for (key, b, vk) in je {
            lin_je.insert(key, b);
            lin_vk.insert(key, vk);
        }
        for (key, liste, n_l) in v {
            lin_zu.insert(key, (liste, n_l));
        }
        if let Some(f) = f {
            lin_fehler.insert(lin[i].rid, f);
        }
    }
    println!("INDUKTION: {} Brücken-Linien über virtuelle Schleifen ({:.1} s)", br_lin.len(), t0.elapsed().as_secs_f64());

    // ---- Lesart je RVN-Richtung
    let mut endwahl: HashMap<usize, (Vec<(usize, bool)>, usize)> = HashMap::new();
    // Schritt 70: Labels aus allen Alternativen (Fensterrichtungen), gewichtet mit ihrem Anteil, Lesregel wie Strom-Labels
    let mut alt_fz: HashMap<usize, Vec<(f64, &Vec<(usize, bool)>)>> = HashMap::new();
    for a in &fz_alt {
        alt_fz.entry(a.0).or_default().push((a.3, &a.4));
    }
    let alt_bins = |d: usize| -> Option<Vec<HashMap<String, f64>>> {
        let alts = alt_fz.get(&d)?;
        let g = dart_geom(d);
        let cm = kum(&g);
        let ll = *cm.last().unwrap();
        let nb = ((ll / 5.0).ceil() as usize).max(1);
        let mut bins: Vec<HashMap<String, f64>> = vec![HashMap::new(); nb];
        for (w, liste) in alts {
            for &(k, hin) in liste.iter() {
                let lt = &leiter[k];
                let f = if hin { &lt.f_hin } else { &lt.f_rueck };
                if f.starts_with('#') {
                    continue;
                }
                let c: Vec<P2> = if hin { lt.c.clone() } else { lt.c.iter().rev().copied().collect() };
                for (q, v) in abtasten(&c, 5.0) {
                    let (s_, dd, t) = proj(q, &g, &cm);
                    let lv = v[0].hypot(v[1]);
                    if dd > p.band || s_ < 0.0 || s_ >= ll || v[0] * t[0] + v[1] * t[1] <= 0.0 {
                        continue;
                    }
                    let b = ((s_ / 5.0).floor() as usize).min(nb - 1);
                    *bins[b].entry(f.clone()).or_insert(0.0) += w * lv / 5.0;
                }
            }
        }
        Some(bins)
    };
    let mut ergebnis_z: Vec<Vec<Option<String>>> = vec![];
    let mut pfad_z: Vec<Vec<Option<String>>> = vec![];
    let mut diag_z: Vec<Vec<Option<String>>> = vec![];
    let mut enden: HashMap<(i64, i32), (P2, P2)> = HashMap::new();
    let q_von = |e: &FlErg| if e.flaeche.abs() > 0.0 { e.engpass * e.umfang / e.flaeche.abs() } else { 0.0 };
    for d in 0..2 * nl {
        let (rid, ri) = match richtung(d) {
            Some(x) => x,
            None => continue,
        };
        let l = &lin[d / 2];
        let fe = &erg[teil_of[d]];
        let geom = dart_geom(d);
        let cm = kum(&geom);
        let ll = *cm.last().unwrap();
        let nb = ((ll / 5.0).ceil() as usize).max(1);
        let quelle = fz.get(&d).or(if in_kette.contains(&d) && !kette_ohne_schiene.contains(&d) {
            None
        } else if lin_br[d] {
            lin_zu.get(&(rid, ri))
        } else {
            fe.zu.get(&d)
        });
        if let Some(q) = quelle {
            endwahl.insert(d, q.clone());
        }
        let (fuehr, rueck, m_pfad, gegen_m, n_laeufe, bins_belegt) = match quelle {
            None => (None, true, 0.0, 0.0, 0usize, 0usize),
            Some((v, n_l)) => {
                // v7-Bins: je Bin (Rang, Abstand, Form)
                let mut sieger: Vec<Option<(i32, f64, String)>> = vec![None; nb];
                let mut hat_g = vec![false; nb];
                let mut zeilen: Vec<(usize, i32, f64, String)> = vec![];
                let (mut mp, mut gm) = (0.0, 0.0);
                let mut erst: Option<P2> = None;
                let mut letzt: Option<P2> = None;
                for &(k, hin) in v {
                    let lt = &leiter[k];
                    let c: Vec<P2> = if hin { lt.c.clone() } else { lt.c.iter().rev().copied().collect() };
                    let f = if hin { lt.f_hin.clone() } else { lt.f_rueck.clone() };
                    let gegen = !hin && lt.r_rueck.is_none();
                    mp += lt.len;
                    if gegen {
                        gm += lt.len;
                    }
                    if erst.is_none() {
                        erst = Some(c[0]);
                    }
                    letzt = Some(*c.last().unwrap());
                    pfad_z.push(vec![
                        Some(rid.to_string()),
                        Some(ri.to_string()),
                        Some("v7".into()),
                        Some(lt.kante.to_string()),
                        Some(f.clone()),
                        Some(format!("{:.1}", lt.len)),
                        Some(gegen.to_string()),
                        Some(wkt(&c)),
                    ]);
                    if f.starts_with('#') {
                        continue;
                    }
                    let rk = rang(&f);
                    for (q, _) in abtasten(&c, 2.5) {
                        let (s, dd, _) = proj(q, &geom, &cm);
                        if s < 0.0 || s >= ll {
                            continue;
                        }
                        let b = ((s / 5.0).floor() as usize).min(nb - 1);
                        if f == GESCH {
                            hat_g[b] = true;
                        }
                        zeilen.push((b, rk, dd, f.clone()));
                    }
                }
                for (b, rk, dd, f) in zeilen {
                    if f == BUS && hat_g[b] {
                        continue;
                    }
                    let neu = match &sieger[b] {
                        None => true,
                        Some((r0, d0, _)) => (rk, dd) < (*r0, *d0),
                    };
                    if neu {
                        sieger[b] = Some((rk, dd, f));
                    }
                }
                let mut fo: Vec<(String, f64)> = vec![];
                let mut belegt = 0;
                for s in sieger.iter().flatten() {
                    belegt += 1;
                    if let Some(x) = fo.iter_mut().find(|x| x.0 == s.2) {
                        x.1 += 1.0;
                    } else {
                        fo.push((s.2.clone(), 1.0));
                    }
                }
                fo.sort_by(|a, b| b.1.partial_cmp(&a.1).unwrap());
                let haupt = fo.iter().find(|x| x.0 != KREUZ).or(fo.first()).map(|x| x.0.clone());
                if let (Some(a), Some(b)) = (erst, letzt) {
                    enden.insert((rid, ri), (a, b));
                }
                let rk = haupt.is_none();
                (haupt, rk, mp, gm, *n_l, belegt)
            }
        };
        // Lesart wie der Standard: Form aus dem Vorwärtsstrom je Bin (Sieger: >= weich_min, GESCH vor BUS, Rang, Strom)
        let je_q = if lin_br[d] {
            lin_je.get(&(rid, ri))
        } else {
            fe.je.get(&d)
        };
        let ab_owned: Option<Vec<HashMap<String, f64>>> = if fz.contains_key(&d) { alt_bins(d) } else { None };
        let je_q = if ab_owned.is_some() {
            ab_owned.as_ref()
        } else {
            je_q.filter(|b| b.iter().any(|x| !x.is_empty())).filter(|_| !fz.contains_key(&d))
        };
        // Form aus dem Vorwärtsstrom je Bin (Sieger: >= weich_min, GESCH vor BUS, Rang, Strom)
        let (fuehr, rueck) = match je_q {
            Some(bins) => match crate::lesart::label(bins, p.weich_min) {
                Some(x) => (Some(x), false),
                None => (fuehr, rueck),
            },
            None if !fz.contains_key(&d) => (None, true),
            _ => (fuehr, rueck),
        };
        let flag = if lin_br[d] {
            lin_fehler.get(&rid).cloned().unwrap_or_else(|| "linie".into())
        } else if fe.fehler.is_some() {
            fe.fehler.clone().unwrap()
        } else if !fe.aussen && q_von(fe) < p.flag_q {
            "schwach".into()
        } else {
            "".into()
        };
        ergebnis_z.push(vec![
            Some(rid.to_string()),
            Some(l.enr.clone()),
            Some(ri.to_string()),
            fuehr.clone(),
            Some(rueck.to_string()),
            Some(format!("{:.1}", m_pfad)),
            Some(format!("{:.1}", m_pfad)),
            Some("0".into()),
            Some(format!("{:.1}", gegen_m)),
            Some(format!("{:.1}", (ll - 5.0 * bins_belegt as f64).max(0.0))),
            Some("0".into()),
            Some("0".into()),
            Some("0".into()),
            Some(if rueck { "0" } else { "1" }.into()),
        ]);
        diag_z.push(vec![
            Some(rid.to_string()),
            Some(ri.to_string()),
            Some(teil_of[d].to_string()),
            Some(n_laeufe.to_string()),
            Some(format!("{:.1}", m_pfad)),
            Some(format!("{:.1}", ll)),
            Some(format!("{:.3}", bins_belegt as f64 / nb as f64)),
            fuehr,
            if flag.is_empty() { None } else { Some(flag) },
            Some(
                if fz.contains_key(&d) {
                    if in_kette.contains(&d) { "kette" } else { "fenster" }
                } else if in_kette.contains(&d) && !kette_ohne_schiene.contains(&d) {
                    "ohne"
                } else if lin_br[d] {
                    if lin_zu.contains_key(&(rid, ri)) { "linie" } else { "ohne" }
                } else if fe.zu.contains_key(&d) {
                    "flaeche"
                } else {
                    "ohne"
                }
                .to_string(),
            ),
            if fz.contains_key(&d) || lin_br[d] { None } else { fe.zu_art.get(&d).map(|x| x.to_string()) },
        ]);
    }
    // Flächen-Tabelle
    let mut fl_z: Vec<Vec<Option<String>>> = vec![];
    let mut n_schwach = 0;
    let mut n_fehler = 0;
    for (fe, teil) in erg.iter().zip(teile) {
        let zyk = &teil.darts;
        let q = q_von(fe);
        let flag = if let Some(f) = &fe.fehler {
            n_fehler += 1;
            f.clone()
        } else if fe.aussen && teil.schluss.is_some() {
            "aussen".into()
        } else if q < p.flag_q {
            n_schwach += 1;
            "schwach".into()
        } else {
            "".into()
        };
        let mut poly: Vec<P2> = vec![];
        for &d in zyk {
            poly.extend(dart_geom(d));
        }
        let n_rvn = zyk.iter().filter(|&&d| richtung(d).is_some()).count();
        fl_z.push(vec![
            Some(fe.fi.to_string()),
            Some(teil.orig.to_string()),
            Some(format!("{:.0}", fe.flaeche)),
            Some(zyk.len().to_string()),
            Some(n_rvn.to_string()),
            Some(format!("{:.0}", fe.umfang)),
            Some(fe.n_knoten.to_string()),
            Some(fe.n_leiter.to_string()),
            Some(format!("{:.4}", fe.engpass)),
            Some(format!("{:.4}", fe.imax)),
            Some(format!("{:.4}", q)),
            Some(fe.its.to_string()),
            Some(format!("{:.3}", fe.zeit)),
            Some(format!("{:.1}", fe.ecken_m)),
            if flag.is_empty() { None } else { Some(flag) },
            if poly.len() >= 2 { Some(wkt(&poly)) } else { None },
        ]);
    }
    // Gesamtstrom (Schritt 49b): Summe der Flächenströme je Leiter; Kirchhoff gilt für die Summe, weil jede
    // Flächenlösung ihn erfüllt. Lücken an Übergängen werden längs des Gesamtstroms verbunden (Kosten Länge/|I|).
    let mut ges: HashMap<usize, f64> = HashMap::new();
    let mut ges_virt: Vec<(usize, usize, f64, f64)> = vec![];
    for e in &erg {
        for &(k, i) in &e.fluss {
            *ges.entry(k).or_insert(0.0) += i;
        }
        ges_virt.extend(e.fluss_virt.iter().copied());
    }
    // Kanten des Gesamtstroms: (nach, Kosten, Leiter global oder usize::MAX für virtuell, Länge)
    let mut adj_g: HashMap<usize, Vec<(usize, f64, usize, f64)>> = HashMap::new();
    let i_max_g = ges.values().fold(0.0f64, |a, &b| a.max(b.abs())).max(1e-12);
    for (&k, &i) in &ges {
        if i.abs() < 1e-9 * i_max_g {
            continue;
        }
        let l = &leiter[k];
        let (u, v) = if i > 0.0 { (l.a, l.b) } else { (l.b, l.a) };
        adj_g.entry(u).or_default().push((v, l.len.max(0.1) / i.abs(), k, l.len));
    }
    for &(a, b, i, len) in &ges_virt {
        if i.abs() < 1e-9 * i_max_g || a == b {
            continue;
        }
        let (u, v) = if i > 0.0 { (a, b) } else { (b, a) };
        adj_g.entry(u).or_default().push((v, len.max(0.1) / i.abs(), usize::MAX, len));
    }
    let mut kn_pos: HashMap<(i64, i64), usize> = HashMap::new();
    for (i, q) in kn_xy.iter().enumerate() {
        kn_pos.insert(((q[0] * 100.0).round() as i64, (q[1] * 100.0).round() as i64), i);
    }
    let knoten_bei = |q: P2| kn_pos.get(&((q[0] * 100.0).round() as i64, (q[1] * 100.0).round() as i64)).copied();
    // Verbinder von Knoten s nach t längs des Gesamtstroms, nur Knoten im Kreis um die Mitte
    let verbinder = |s0: usize, t0: usize, mitte: P2, r: f64| -> Option<(Vec<(usize, usize, usize)>, f64)> {
        let mut dist: HashMap<usize, f64> = HashMap::new();
        let mut vor: HashMap<usize, (usize, usize)> = HashMap::new();
        let mut h = BinaryHeap::new();
        dist.insert(s0, 0.0);
        h.push(Hk(0.0, 0.0, s0));
        while let Some(Hk(negd, _, u)) = h.pop() {
            let du = -negd;
            if du > *dist.get(&u).unwrap_or(&f64::INFINITY) {
                continue;
            }
            if u == t0 {
                let mut seq = vec![];
                let mut v = t0;
                let mut lm = 0.0;
                while v != s0 {
                    let (w, k) = vor[&v];
                    seq.push((w, v, k));
                    lm += if k == usize::MAX { hyp(kn_xy[w], kn_xy[v]) } else { leiter[k].len };
                    v = w;
                }
                seq.reverse();
                return Some((seq, lm));
            }
            for &(v, c, k, _) in adj_g.get(&u).map(|x| x.as_slice()).unwrap_or(&[]) {
                if hyp(kn_xy[v], mitte) > r {
                    continue;
                }
                let nd_ = du + c;
                if nd_ < *dist.get(&v).unwrap_or(&f64::INFINITY) {
                    dist.insert(v, nd_);
                    vor.insert(v, (u, k));
                    h.push(Hk(-nd_, 0.0, v));
                }
            }
        }
        None
    };
    let mut n_verb = (0usize, 0usize, 0usize);
    // Zusammenhang je gewählter Verbindung
    let mut verb_z: Vec<Vec<Option<String>>> = vec![];
    for &(ra, ia, rb, ib) in topo {
        let (ea, eb) = (enden.get(&(ra, ia)), enden.get(&(rb, ib)));
        let mut verb_m: Option<String> = None;
        let mut verb_geom: Option<String> = None;
        let (luecke, art) = match (ea, eb) {
            (Some(a), Some(b)) => {
                let l = hyp(a.1, b.0);
                let mut art = if l <= 0.5 { "direkt" } else { "luecke" };
                if l > 0.5 {
                    n_verb.0 += 1;
                    if let (Some(s0), Some(t0)) = (knoten_bei(a.1), knoten_bei(b.0)) {
                        let mitte = [(a.1[0] + b.0[0]) / 2.0, (a.1[1] + b.0[1]) / 2.0];
                        if let Some((seq, lm)) = verbinder(s0, t0, mitte, 0.75 * l + 40.0) {
                            let mut c: Vec<P2> = vec![];
                            let mut virt = false;
                            for &(w, v, k) in &seq {
                                let g: Vec<P2> = if k == usize::MAX {
                                    virt = true;
                                    vec![kn_xy[w], kn_xy[v]]
                                } else if leiter[k].a == w {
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
                            art = if virt { "strom_virt" } else { "strom" };
                            if virt { n_verb.2 += 1 } else { n_verb.1 += 1 }
                            verb_m = Some(format!("{:.1}", lm));
                            if c.len() >= 2 {
                                verb_geom = Some(wkt(&c));
                            }
                        }
                    }
                }
                (Some(format!("{:.1}", l)), art)
            }
            _ => (None, "ohne"),
        };
        let gleich = match (lidx.get(&ra), lidx.get(&rb)) {
            (Some(&a), Some(&b)) => face_of[2 * a + ia as usize] == face_of[2 * b + ib as usize],
            _ => false,
        };
        verb_z.push(vec![
            Some(ra.to_string()),
            Some(ia.to_string()),
            Some(rb.to_string()),
            Some(ib.to_string()),
            Some(art.into()),
            luecke,
            Some(gleich.to_string()),
            verb_m,
            verb_geom,
        ]);
    }
    println!(
        "INDUKTION: Übergänge mit Lücke {}: über den Gesamtstrom verbunden {} (davon mit virtuellem Leiter {}), ohne Verbinder {}",
        n_verb.0,
        n_verb.1 + n_verb.2,
        n_verb.2,
        n_verb.0 - n_verb.1 - n_verb.2
    );
    // Schritt 57: Alternativen je Richtung (Rang 1 = gewählter Weg)
    let mut alt_z: Vec<Vec<Option<String>>> = vec![];
    let alt_quelle: Vec<&(usize, usize, f64, f64, Vec<(usize, bool)>)> =
        fz_alt.iter().chain(erg.iter().flat_map(|e| e.alt.iter()).filter(|x| !fz.contains_key(&x.0))).collect();
    {
        for (d, rang, w_, anteil, liste) in alt_quelle {
            let (rid, ri) = match richtung(*d) {
                Some(x) => x,
                None => continue,
            };
            let mut teile_w: Vec<String> = vec![];
            let mut fm: HashMap<String, f64> = HashMap::new();
            let mut lm = 0.0;
            for &(k, hin) in liste {
                let lt = &leiter[k];
                let c: Vec<P2> = if hin { lt.c.clone() } else { lt.c.iter().rev().copied().collect() };
                let pk: Vec<String> = c.iter().map(|q| format!("{:.2} {:.2}", q[0], q[1])).collect();
                teile_w.push(format!("({})", pk.join(",")));
                *fm.entry(if hin { lt.f_hin.clone() } else { lt.f_rueck.clone() }).or_insert(0.0) += lt.len;
                lm += lt.len;
            }
            let haupt = fm.into_iter().max_by(|a, b| a.1.partial_cmp(&b.1).unwrap()).map(|x| x.0);
            alt_z.push(vec![
                Some(rid.to_string()),
                Some(ri.to_string()),
                Some(rang.to_string()),
                Some(format!("{:.4}", w_)),
                Some(format!("{:.3}", anteil)),
                Some(format!("{:.1}", lm)),
                haupt,
                Some(format!("SRID=25833;MULTILINESTRING({})", teile_w.join(","))),
            ]);
        }
    }
    // ---- Ausgabe (Komponente ausgabe)
    let ring_z = ring_lauf(&endwahl);
    let ausgabe = crate::ausgabe::Ausgabe {
        ergebnis: ergebnis_z,
        pfad: pfad_z,
        flaeche: fl_z,
        richtung: diag_z,
        verbindung: verb_z,
        alternative: alt_z,
        ring: ring_z,
        stuetz_strom: std::mem::take(&mut *stuetz_z.lock().unwrap()),
        fenster_ohne_weg: std::mem::take(&mut *fenster_fehl.lock().unwrap()),
        umlauf_blockiert: umlauf_z,
    };
    crate::ausgabe::schreiben(schema, &ausgabe);
    let (ergebnis_z, umlauf_z) = (&ausgabe.ergebnis, &ausgabe.umlauf_blockiert);
    println!(
        "INDUKTION: Umlauftest: {} blockierte Teile, {} Richtungen ohne eigenen Umlauf",
        umlauf_z.iter().filter_map(|z| z[0].clone()).collect::<HashSet<_>>().len(),
        umlauf_z.iter().filter(|z| z[8].as_deref() == Some("frei")).count()
    );
    let n_rueck = ergebnis_z.iter().filter(|z| z[4].as_deref() == Some("true")).count();
    let zeiten: Vec<f64> = erg.iter().map(|e| e.zeit).collect();
    let tmax = zeiten.iter().cloned().fold(0.0, f64::max);
    println!(
        "INDUKTION: {} Richtungen, ohne Pfad {}, Flächen {} (schwach {}, Fehler {}), Flächenzeit max {:.2} s, gesamt {:.1} s",
        ergebnis_z.len(),
        n_rueck,
        teile.len(),
        n_schwach,
        n_fehler,
        tmax,
        t_ges.elapsed().as_secs_f64()
    );
    if !p.hmm_tab.is_empty() {
        crate::ausgabe::hmm_vergleich(&sch, &p.hmm_tab);
    }
}

