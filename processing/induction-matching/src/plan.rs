//! Ablauf: Topologie des RVN, Fenster, Flächen, wartende Fenster, Lesart je RVN-Richtung, Knotenrouten, Ausgabe.
//!
//! - Knoten: Union-Find der RVN-Linienenden <= `schnapp` m (Geometrie).
//! - Einbettung: Winkelordnung der ausgehenden Halbkanten je Knoten (Richtung 10 m in die Linie); Fläche rechts einer
//!   Halbkante: am Kopfknoten die gegen den Uhrzeigersinn nächste Halbkante nach der Gegenkante. Keine Planarität
//!   nötig: der Umlauf zerlegt alle Halbkanten. Umläufe ohne Brücken in Kreise zerlegt.
//! - Netz: ganze Routingkanten als Leiter, im Band (Abstand <= band) um Umlauf bzw. Fensterlinie, dazu die Stütze längs der RVN-Linie.
//! - Weg: Lage θ längs der RVN-Linie (harmonisch.rs), Abstand zur RVN-Linie (geometrie.rs), Wegsuche (suche.rs).
//! - Lesart: Flächenkreis an den Sektorgrenzen geschnitten; Stummel, Stücke von Spitze zu Spitze und Brücken über Fenster; Form je
//!   Richtung aus den Metern des Wegs je Abschnitt (Rang, dann Meter; GESCH vor BUS).

use crate::ausgabe::Zeile;
use crate::formen::{label, sieger, KEINE};
use crate::geo::*;
use crate::flaeche::FlErg;
use crate::kontext::*;
use rayon::prelude::*;
use std::collections::{HashMap, HashSet};
use std::time::Instant;

pub fn lauf(schema: &str, p: &IndPar) {
    let t_ges = Instant::now();
    let sch = format!("\"{}\"", schema);
    // ---- Topologie des RVN (Komponente topo)
    let tp = crate::topo::baue(p, t_ges);
    let (lin, nl, faces, bruecke, teile, teil_of) =
        (&tp.lin, tp.nl, &tp.faces, &tp.bruecke, &tp.teile, &tp.teil_of);
    let (blockiert_teil, ketten, in_kette) = (&tp.blockiert_teil, &tp.ketten, &tp.in_kette);
    let dart_geom = |d: usize| -> Vec<P2> { tp.dart_geom(d) };
    let tail = |d: usize| -> usize { tp.tail(d) };
    let head = |d: usize| -> usize { tp.head(d) };
    let richtung = |d: usize| -> Option<(i64, i32)> { tp.richtung(d) };
    let laenge_d = |d: usize| tp.laenge_d(d);
    // ---- Routingnetz (Komponente netz: Grundnetz, Gitter)
    let t0 = Instant::now();
    let netz = crate::netz::Netz::laden(p.stich_m);
    let leiter = &netz.leiter;
    let kn_xy = &netz.kn_xy;
    println!("INDUKTION: Netz {} Leiter, {} Knoten ({:.1} s)", leiter.len(), kn_xy.len(), t0.elapsed().as_secs_f64());
    // ---- Fenster: Netz im Band um aufeinanderfolgende Abschnitte a -> b -> c, Schiene an a und an c, günstigster Weg a -> c und
    //      Alternativen, jeder Weg auf die Abschnitte verteilt. Ergebnis: Weg je Halbkante (Leiter, Zahl der Alternativen), Alternativen.
    // Stummelstücke mit Ende an einem Stummelfuß / Inselanschluss warten auf die Flächenwege (Einheiten, Fuß am Anfang, Fuß am Ende,
    //      Umlauf); zweiter Lauf mit festen Schienen
    let aufschub: std::sync::Mutex<Vec<Aufschub>> = std::sync::Mutex::new(vec![]);
    let fenster_luecken: std::sync::Mutex<HashMap<usize, Vec<Vec<P2>>>> = std::sync::Mutex::new(HashMap::new());
    let fenster_nur: std::sync::Mutex<HashMap<usize, (TeilWeg, Vec<Vec<P2>>)>> = std::sync::Mutex::new(HashMap::new());
    let rechnungen = std::sync::Mutex::new(vec![]);
    let k = crate::kontext::Kontext {
        p,
        tp: &tp,
        netz: &netz,
        aufschub: &aufschub,
        fenster_luecken: &fenster_luecken,
        fenster_nur: &fenster_nur,
        rechnungen: &rechnungen,
    };
    let fenster_lauf = |zweit: Option<&Vec<Zweit>>| -> FzErg { crate::fenster::fenster_lauf(&k, zweit) };
    let (fz, fz_alt) = fenster_lauf(None);
    // ---- je Fläche
    let t0 = Instant::now();
    let erg: Vec<FlErg> = teile.par_iter().enumerate().map(|(fi, teil)| crate::flaeche::loese_flaeche(&k, fi, teil)).collect();
    let t_fl = t0.elapsed().as_secs_f64();
    println!("INDUKTION: {} Flächen gelöst ({:.1} s)", erg.len(), t_fl);
    // ---- wartende Stummelstücke mit festen Schienen. Schiene an einem Fuß / Inselanschluss v = Netzknoten der
    //      Wege der Nicht-Brücken-Halbkanten des Umlaufs mit Kopf oder Schwanz v, höchstens stummel_schiene_m von v. Ohne Weg in
    //      Reichweite keine Schiene (Stück bleibt ohne Weg; kein Rückfall auf eine Schiene am Knoten).
    // Ketten ohne Schiene an einem Ende: kein Fenster, ihre Richtungen behalten den Weg aus dem eigenen Umlauf
    let mut kette_ohne_schiene: HashSet<usize> = HashSet::new();
    let (fz, fz_alt) = {
        let mut fz = fz;
        let mut fz_alt = fz_alt;
        let auf = std::mem::take(&mut *aufschub.lock().unwrap());
        // Schiene genau aus dem Ausgabeweg (Fenster- oder Kettenweg, sonst Flächenweg; Kettenrichtung mit Schiene, aber ohne
        // Kettenweg: keine Schiene); Kettenfenster laufen vor den wartenden Stücken
        let schiene_bei = |fz: &Wege, kos: &HashSet<usize>, fi_: usize, v: usize| -> Option<HashSet<usize>> {
            let mut s_: HashSet<usize> = HashSet::new();
            for &d in &faces[fi_] {
                if bruecke[d] || (head(d) != v && tail(d) != v) {
                    continue;
                }
                let g = dart_geom(d);
                let pv = if head(d) == v { *g.last().unwrap() } else { g[0] };
                let weg = fz.get(&d).or_else(|| {
                    if in_kette.contains(&d) && !kos.contains(&d) { None } else { erg.get(teil_of[d]).and_then(|e| e.zu.get(&d)) }
                });
                if let Some((liste, _)) = weg {
                    for &(k, _) in liste.iter() {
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
        // ketten_fertig: Kettenrichtungen zählen erst nach dem Kettenschritt (dann ist fz ihr Ausgabeweg)
        // ohne: Richtungen, deren Weg nicht als Schiene zählt
        let schiene_nb = |fz: &Wege, ketten_fertig: bool, v: usize, ohne: &[usize]| -> Option<HashSet<usize>> {
            let mut s_: HashSet<usize> = HashSet::new();
            for d in 0..2 * nl {
                if (head(d) != v && tail(d) != v) || richtung(d).is_none() || ohne.contains(&d) || (in_kette.contains(&d) && !(ketten_fertig && fz.contains_key(&d))) {
                    continue;
                }
                let weg = fz.get(&d).or_else(|| {
                    if bruecke[d] || blockiert_teil.contains(&teil_of[d]) { None } else { erg.get(teil_of[d]).and_then(|e| e.zu.get(&d)) }
                });
                let g = dart_geom(d);
                let pv = if head(d) == v { *g.last().unwrap() } else { g[0] };
                if let Some((liste, _)) = weg {
                    for &(k, _) in liste.iter() {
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
        let ketten_jobs = |fz_: &Wege, kos: &mut HashSet<usize>| -> Vec<Zweit> {
            let mut z: Vec<Zweit> = vec![];
            let (mut n_k, mut n_f, mut n_ohne) = (0usize, 0usize, 0usize);
            for kette in ketten {
                // Kettenschienen: der Weg der Gegenrichtung liegt auf derselben Straße und reicht bei kurzen Ketten von
                // beiden Enden bis zur Mitte; nur ohne andere Schiene zählt er
                let gegen: Vec<usize> = kette.iter().map(|d| d ^ 1).collect();
                let schiene = |v: usize| schiene_nb(fz_, false, v, &gegen).or_else(|| schiene_nb(fz_, false, v, &[]));
                let sa = schiene(tail(kette[0]));
                let sc = schiene(head(*kette.last().unwrap()));
                n_k += 1;
                if sa.is_none() || sc.is_none() {
                    n_ohne += 1;
                    kos.extend(kette.iter().copied());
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
            z
        };
        // Kettenfenster direkt nach den Flächen, ihre Wege gehen in fz ein, bevor die wartenden Stücke ihre Schienen lesen
        if !ketten.is_empty() {
            let zk = ketten_jobs(&fz, &mut kette_ohne_schiene);
            let (fz2, fz_alt2) = fenster_lauf(Some(&zk));
            println!("INDUKTION: Ketten zuerst: {} Fenster, Richtungen mit Weg {}", zk.len(), fz2.len());
            let neu: HashSet<usize> = fz2.keys().copied().collect();
            fz_alt.retain(|x| !neu.contains(&x.0));
            fz_alt.extend(fz_alt2);
            fz.extend(fz2);
        }
        let mut z: Vec<Zweit> = vec![];
        // Schiene am Fuß 1. aus der eigenen Fläche, 2. aus den Wegen aller Richtungen am Fuß (jede Fläche),
        // 3. Sammelschiene am Fuß (keine feste Schiene -> Fenster nimmt die Netzknoten bis fenster_bus um das Ende)
        let mut n_fuss = [0usize; 3];
        for (us_, a_, c_, fi_) in &auf {
            let mut fuss = |v: Option<usize>| -> Option<HashSet<usize>> {
                let v = v?;
                let (i, s_) = if let Some(s_) = schiene_bei(&fz, &kette_ohne_schiene, *fi_, v) {
                    (0, Some(s_))
                } else if let Some(s_) = schiene_nb(&fz, true, v, &[]) {
                    (1, Some(s_))
                } else {
                    (2, None)
                };
                n_fuss[i] += 1;
                s_
            };
            let (sa, sc) = (fuss(*a_), fuss(*c_));
            z.push((us_.clone(), sa, sc));
        }
        println!(
            "INDUKTION: Stummelschiene: {} wartende Stücke; Füße mit Schiene aus der eigenen Fläche {}, aus Nachbarwegen {}, Sammelschiene {}",
            auf.len(),
            n_fuss[0],
            n_fuss[1],
            n_fuss[2]
        );
        let (fz2, fz_alt2) = fenster_lauf(Some(&z));
        let neu: HashSet<usize> = fz2.keys().copied().collect();
        fz_alt.retain(|x| !neu.contains(&x.0));
        fz_alt.extend(fz_alt2);
        fz.extend(fz2);
        (fz, fz_alt)
    };
    let (a_, b_) = erg.iter().fold((0, 0), |s_, e| (s_.0 + e.umlauf_n.0, s_.1 + e.umlauf_n.1));
    println!("INDUKTION: Lesart: {} Richtungen aus dem Flächenkreis, {} ohne Stück", a_, b_);

    // ---- Lesart je RVN-Richtung
    // Alternativen der Ausgabe
    let alt_aus: Vec<&Alternative> = fz_alt.iter().chain(erg.iter().flat_map(|e| e.alt.iter()).filter(|x| !fz.contains_key(&x.0))).collect();
    let mut sprung_z: Vec<Zeile> = vec![];
    let mut n_rueck = 0;
    let mut pfad_z: Vec<Zeile> = vec![];
    // Abschnitte: TILDA-Objekt je Kante und Leiterrichtung, Abschnittszeilen
    let objekte = crate::abschnitt::objekte_laden();
    let mut abschnitt_z: Vec<Zeile> = vec![];
    let mut diag_z: Vec<Zeile> = vec![];
    // Lückenstücke: gewählter Fensterweg von Halbkanten ohne Alternative, nur für Richtungen ohne anderen Weg
    let nur_q: Wege =
        fenster_nur.lock().unwrap().iter().map(|(d, (l, _))| (*d, (l.clone(), 0usize))).collect();
    // Weg einer Richtung: Fenster, sonst Fläche (nicht für Brücken und Kettenrichtungen mit Schienen), sonst der Rückfall des Fensters
    let quelle_von = |d: usize| -> Option<&(TeilWeg, usize)> {
        let flaeche = || if bruecke[d] || in_kette.contains(&d) && !kette_ohne_schiene.contains(&d) { None } else { erg[teil_of[d]].zu.get(&d) };
        fz.get(&d).or_else(flaeche).or_else(|| nur_q.get(&d))
    };
    let aus_nur = |d: usize| !fz.contains_key(&d) && quelle_von(d).is_some_and(|q| nur_q.get(&d).is_some_and(|x| std::ptr::eq(q, x)));
    // Lückenstücke (Stütze des Flächenkreises bzw. des Fensterwegs) einer Richtung mit Weg
    let luecken_von = |d: usize| -> Vec<Vec<P2>> {
        if fz.contains_key(&d) {
            return fenster_luecken.lock().unwrap().get(&d).cloned().unwrap_or_default();
        }
        let mut gs = if bruecke[d] { vec![] } else { erg[teil_of[d]].luecken.get(&d).cloned().unwrap_or_default() };
        if aus_nur(d) {
            gs.extend(fenster_nur.lock().unwrap().get(&d).into_iter().flat_map(|x| x.1.iter().cloned()));
        }
        gs
    };
    // ---- Sprünge (sprung.rs): Lücken von Weg zu Weg
    let wege: Wege = (0..2 * nl).filter(|&d| richtung(d).is_some()).filter_map(|d| quelle_von(d).map(|q| (d, q.clone()))).collect();
    let luecken: HashMap<usize, Vec<Vec<P2>>> = wege.keys().map(|&d| (d, luecken_von(d))).collect();
    for f in faces {
        let umlauf = f.iter().map(|&d| wege.get(&d).map(|w| crate::sprung::Seite { d, linie: dart_geom(d), weg: w.0.clone(), luecken: luecken[&d].clone() })).collect();
        let linie = |k: usize, hin: bool| leiter[k].linie(hin);
        for s in crate::sprung::stuecke(umlauf, &|k, hin| { let c = linie(k, hin); (c[0], *c.last().unwrap()) }) {
            for x in crate::sprung::spruenge(&s, &linie) {
                let rvn = x.seiten.iter().filter_map(|&d| richtung(d)).map(|(r, i)| format!("{}/{}", r, i)).collect::<Vec<_>>().join(",");
                sprung_z.push(vec![Some((sprung_z.len() + 1).to_string()), Some(rvn), Some(format!("{:.1}", x.m_rvn)), Some(format!("{:.1}", kum(&x.linie).last().unwrap())), Some(wkt(&x.linie))]);
            }
        }
    }
    let z = |i: usize| crate::lesart::ZAEHLER[i].load(std::sync::atomic::Ordering::Relaxed);
    println!("INDUKTION: Verteilen nach θ: Teilstücke unter 1 cm {}, Halbkanten mit unterbrochenem Stück {} (Wege und Alternativen)", z(0), z(1));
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
        let quelle = wege.get(&d);
        let (mut m_pfad, mut m_belegt) = (0.0, 0.0);
        if let Some((v, _)) = quelle {
            // Lückenstücke als eigene Wegzeilen ohne Leiter
            for g in &luecken[&d] {
                pfad_z.push(vec![
                    Some(rid.to_string()),
                    Some(ri.to_string()),
                    Some("luecke".into()),
                    None,
                    Some(KEINE.to_string()),
                    Some(format!("{:.1}", *kum(g).last().unwrap())),
                    Some("false".into()),
                    Some(wkt(g)),
                ]);
            }
            let mut belegt = vec![];
            for (&(k, hin), x) in v.iter().zip(&v.teil) {
                let lt = &leiter[k];
                let c = lt.linie(hin);
                let kc = kum(&c);
                let c = linie_teil(&c, &kc, x.a * kc.last().unwrap(), x.b * kc.last().unwrap());
                let l_c = *kum(&c).last().unwrap();
                let gegen = lt.gegen(hin);
                // Stück gegen die Einbahn
                let f = if gegen { "#einbahn_gegen" } else { lt.form(hin) };
                m_pfad += l_c;
                pfad_z.push(vec![
                    Some(rid.to_string()),
                    Some(ri.to_string()),
                    Some("v7".into()),
                    Some(lt.kante.to_string()),
                    Some(f.to_string()),
                    Some(format!("{:.1}", l_c)),
                    Some(gegen.to_string()),
                    Some(wkt(&c)),
                ]);
                if f.starts_with('#') {
                    continue;
                }
                belegt.push((*x, lt.len, ()));
            }
            m_belegt = crate::lesart::abschnitte_weg(&belegt, ll).iter().filter(|x| !x.2.is_empty()).map(|x| x.1 - x.0).sum();
        }
        let n_laeufe = quelle.map_or(0, |q| q.1);
        // Form je Richtung und je Abschnitt zwischen zwei Wechseln des Wegs aus seinen Metern
        // Stück gegen die Einbahn (wie pfad.gegen) ohne Form und Objekt des Wegs, wie Straßen
        // gegen die Einbahn
        let keine = KEINE.to_string();
        let gegen_l = |k: usize, hin: bool| leiter[k].gegen(hin);
        let form_l = |k: usize, hin: bool| -> &String { if gegen_l(k, hin) { &keine } else { leiter[k].form(hin) } };
        let teile_w: Vec<(crate::lesart::Anteil, f64, (usize, bool))> = quelle
            .map(|q| &q.0)
            .into_iter()
            .flat_map(|w| w.iter().zip(&w.teil))
            .filter(|x| !form_l(x.0.0, x.0.1).starts_with('#'))
            .map(|(&(k, hin), x)| (*x, leiter[k].len, (k, hin)))
            .collect();
        let teile_w = if p.plausibel > 0.0 {
            let m = |x: &crate::lesart::Anteil, (k, hin): (usize, bool)| {
                let c = leiter[k].linie(hin);
                let kc = kum(&c);
                let c = linie_teil(&c, &kc, x.a * kc.last().unwrap(), x.b * kc.last().unwrap());
                // Kurve mit einem Teil, der längs läuft: gilt als Längsstück
                if p.plausibel_teil > 0.0 && crate::lesart::laengs_meter(&c, &geom, p.plausibel) >= p.plausibel_teil {
                    return f64::INFINITY;
                }
                crate::lesart::projizierte_meter(c[0], c[c.len() - 1], &geom)
            };
            crate::lesart::plausibel(teile_w.into_iter().map(|t| (t, m(&t.0, t.2))).collect(), ll, p.plausibel)
        } else {
            teile_w
        };
        // je Abschnitt: von, bis, Weg-Leiter ((Leiter, Richtung), Meter)
        let weg_b = crate::lesart::abschnitte_weg(&teile_w, ll);
        let bins: Vec<(f64, HashMap<String, f64>)> = weg_b
            .iter()
            .map(|(von, bis, w)| {
                let mut je: HashMap<String, f64> = HashMap::new();
                for &((k, hin), m) in w {
                    *je.entry(form_l(k, hin).clone()).or_insert(0.0) += m;
                }
                (bis - von, je)
            })
            .collect();
        let fuehr = label(&bins, p.weich_min);
        {
            let sieger_b: Vec<(f64, f64, Option<(String, Option<String>, i64)>)> = bins
                .iter()
                .zip(&weg_b)
                .map(|((_, je), (von, bis, w))| (*von, *bis, (|| {
                    let f = sieger(je, p.weich_min)?;
                    let mut m: HashMap<(usize, bool), f64> = HashMap::new();
                    for &((k, hin), l) in w.iter().filter(|x| form_l(x.0.0, x.0.1) == &f) {
                        *m.entry((k, hin)).or_insert(0.0) += l;
                    }
                    let (k, hin) = m.into_iter().max_by(|a, b| a.1.total_cmp(&b.1).then(b.0.cmp(&a.0)))?.0;
                    let ka = leiter[k].kante;
                    let o = objekte.get(&ka).filter(|_| !gegen_l(k, hin)).and_then(|x| if hin { x.0.clone() } else { x.1.clone() });
                    Some((f, o, ka))
                })()))
                .collect();
            let xs: Vec<f64> = geom.iter().map(|q| q[0]).collect();
            let ys: Vec<f64> = geom.iter().map(|q| q[1]).collect();
            for s in crate::abschnitt::abschnitte(&sieger_b) {
                let mut g: Vec<P2> = vec![[interp(s.von, &cm, &xs), interp(s.von, &cm, &ys)]];
                for (i, &c_) in cm.iter().enumerate() {
                    if c_ > s.von && c_ < s.bis {
                        g.push(geom[i]);
                    }
                }
                g.push([interp(s.bis, &cm, &xs), interp(s.bis, &cm, &ys)]);
                let obj = s.obj.filter(|o| !o.starts_with("kante:"));
                abschnitt_z.push(vec![
                    Some(rid.to_string()),
                    Some(l.enr.clone()),
                    Some(ri.to_string()),
                    Some(format!("{:.2}", s.von)),
                    Some(format!("{:.2}", s.bis)),
                    s.form.clone(),
                    obj,
                    s.kante.filter(|&k| k >= 0).map(|k| k.to_string()),
                    Some(s.regel.to_string()),
                    Some(wkt(&g)),
                ]);
            }
        }
        let flag = if bruecke[d] { Some("linie".to_string()) } else { fe.fehler.clone() };
        n_rueck += usize::from(fuehr.is_none());
        diag_z.push(vec![
            Some(rid.to_string()),
            Some(ri.to_string()),
            Some(teil_of[d].to_string()),
            Some(n_laeufe.to_string()),
            Some(format!("{:.1}", m_pfad)),
            Some(format!("{:.1}", ll)),
            Some(format!("{:.3}", m_belegt / ll.max(1e-9))),
            fuehr,
            flag,
            Some(
                if fz.contains_key(&d) {
                    if in_kette.contains(&d) { "kette" } else { "fenster" }
                } else if aus_nur(d) {
                    "fenster"
                } else if in_kette.contains(&d) && !kette_ohne_schiene.contains(&d) {
                    "ohne"
                } else if bruecke[d] {
                    "ohne"
                } else if fe.zu.contains_key(&d) {
                    "flaeche"
                } else {
                    "ohne"
                }
                .to_string(),
            ),
            (!fz.contains_key(&d) && !bruecke[d] && fe.zu.contains_key(&d)).then(|| "profil".to_string()),
        ]);
    }
    // Flächen-Tabelle
    let mut fl_z: Vec<Zeile> = vec![];
    let mut n_fehler = 0;
    for (fe, teil) in erg.iter().zip(teile) {
        let zyk = &teil.darts;
        let flag = if let Some(f) = &fe.fehler {
            n_fehler += 1;
            f.clone()
        } else if fe.aussen && teil.schluss.is_some() {
            "aussen".into()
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
            Some(format!("{:.3}", fe.zeit)),
            if flag.is_empty() { None } else { Some(flag) },
            if poly.len() >= 2 { Some(wkt(&poly)) } else { None },
        ]);
    }
    // Alternativen je Richtung
    let mut alt_z: Vec<Zeile> = vec![];
    // dieselben Alternativen je Leiter, Linie in Fahrtrichtung (Eingang von Datensatz A,
    // sql/63)
    let mut alt_leiter_z: Vec<Zeile> = vec![];
    {
        for (d, rang, w_, anteil, liste) in &alt_aus {
            let (rid, ri) = match richtung(*d) {
                Some(x) => x,
                None => continue,
            };
            let mut teile_w: Vec<String> = vec![];
            let mut fm: HashMap<String, f64> = HashMap::new();
            let mut lm = 0.0;
            for &(k, hin) in liste.iter() {
                let lt = &leiter[k];
                let pk: Vec<String> = lt.linie(hin).iter().map(|q| format!("{:.2} {:.2}", q[0], q[1])).collect();
                teile_w.push(format!("({})", pk.join(",")));
                alt_leiter_z.push(vec![
                    Some(rid.to_string()),
                    Some(ri.to_string()),
                    Some(rang.to_string()),
                    Some(lt.kante.to_string()),
                    Some(format!("{:.3}", anteil)),
                    Some(format!("SRID=25833;LINESTRING({})", pk.join(","))),
                ]);
                *fm.entry(lt.form(hin).clone()).or_insert(0.0) += lt.len;
                lm += lt.len;
            }
            let haupt = fm.into_iter().max_by(|a, b| a.1.partial_cmp(&b.1).unwrap()).map(|x| x.0);
            alt_z.push(vec![
                Some(rid.to_string()),
                Some(ri.to_string()),
                Some(rang.to_string()),
                Some(format!("{:.8}", w_)),
                Some(format!("{:.3}", anteil)),
                Some(format!("{:.1}", lm)),
                haupt,
                Some(format!("SRID=25833;MULTILINESTRING({})", teile_w.join(","))),
            ]);
        }
    }
    // ---- Rechnungen aus der Suche, die für die Richtung gilt; bei mehreren Läufen die letzte
    let rechnung_z: Vec<Zeile> = {
        let mut je: std::collections::BTreeMap<(i64, i32, i64, Option<String>), Zeile> = Default::default();
        for r in std::mem::take(&mut *rechnungen.lock().unwrap()) {
            let Some((rid, ri)) = richtung(r.d).filter(|_| r.fenster == (fz.contains_key(&r.d) || aus_nur(r.d))) else { continue };
            let kopf = [rid.to_string(), ri.to_string(), r.kante.to_string()].map(Some);
            let geom = r.spalten.last().cloned().flatten();
            je.insert((rid, ri, r.kante, geom), kopf.into_iter().chain(r.spalten).collect());
        }
        je.into_values().collect()
    };
    // ---- Knotenrouten je Armpaar
    let knoten_route_z = crate::knoten_netz::routen(&k, &erg, &wege);
    // ---- Ausgabe (Komponente ausgabe)
    let ausgabe = crate::ausgabe::Ausgabe {
        pfad: pfad_z,
        sprung: sprung_z,
        flaeche: fl_z,
        richtung: diag_z,
        alternative: alt_z,
        abschnitt: abschnitt_z,
        knoten_route: knoten_route_z,
        alternative_leiter: alt_leiter_z,
        rechnung: p.rechnung.then_some(rechnung_z),
    };
    crate::ausgabe::schreiben(schema, &ausgabe);
    let zeiten: Vec<f64> = erg.iter().map(|e| e.zeit).collect();
    let tmax = zeiten.iter().cloned().fold(0.0, f64::max);
    println!(
        "INDUKTION: {} Richtungen, ohne Pfad {}, Flächen {} (Fehler {}), Flächenzeit max {:.2} s, gesamt {:.1} s",
        ausgabe.richtung.len(),
        n_rueck,
        teile.len(),
        n_fehler,
        tmax,
        t_ges.elapsed().as_secs_f64()
    );
    {
        use std::sync::atomic::Ordering::Relaxed;
        let z: Vec<usize> = crate::harmonisch::HARM_ZAEHLER.iter().map(|x| x.load(Relaxed)).collect();
        println!(
            "INDUKTION: harmonisch: Flächen {}, ohne Lösung {}, verankerte Knoten {}; Fenster {}, Rückfall {}, Kettenknoten {}, Stiche {}",
            z[0], z[1], z[2], z[3], z[4], z[5], z[6]
        );
    }
    if !p.hmm_tab.is_empty() {
        if crate::db::lesen(&format!("SELECT to_regclass('{}') IS NOT NULL", p.hmm_tab)).first().is_some_and(|r| r[0] == "t") {
            crate::ausgabe::hmm_vergleich(&sch, &p.hmm_tab);
        } else {
            println!("HMM-VERGLEICH: {} fehlt, kein Vergleich (induction.sh hmm)", p.hmm_tab);
        }
    }
}
