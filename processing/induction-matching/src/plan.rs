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
    let (ketten, in_kette) = (&tp.ketten, &tp.in_kette);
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
    let rechnungen = std::sync::Mutex::new(vec![]);
    let k = crate::kontext::Kontext {
        p,
        tp: &tp,
        netz: &netz,
        rechnungen: &rechnungen,
    };
    // ---- je Fläche
    let t0 = Instant::now();
    let erg: Vec<FlErg> = teile.par_iter().enumerate().map(|(fi, teil)| crate::flaeche::loese_flaeche(&k, fi, teil)).collect();
    let t_fl = t0.elapsed().as_secs_f64();
    println!("INDUKTION: {} Flächen gelöst ({:.1} s)", erg.len(), t_fl);
    // ---- Ketten: je Ende frei (Sackgasse), bereit (Nachbar gelöst) oder wartend. Nachbarn am Anfang = im RVN ankommende Richtungen,
    //      am Ende = abgehende, ohne die Gegenkante; gibt es keine, die der anderen Art. Reihenfolge: ohne wartendes Ende zuerst; warten
    //      alle, die mit den wenigsten wartenden Enden (dann die kürzeste), ihr wartendes Ende gilt als frei.
    let t0 = Instant::now();
    let mut fz = FzErg::default();
    let nachbarn = |kette: &[usize], anfang: bool| -> Vec<usize> {
        let (d0, v) = if anfang { (kette[0], tail(kette[0])) } else { let d = *kette.last().unwrap(); (d, head(d)) };
        let andere = |an: bool| -> Vec<usize> {
            (0..2 * nl).filter(|&d| (if an { head(d) } else { tail(d) }) == v && d != d0 && d != d0 ^ 1 && richtung(d).is_some()).collect()
        };
        let x = andere(anfang);
        if x.is_empty() { andere(!anfang) } else { x }
    };
    let enden: Vec<[Vec<usize>; 2]> = ketten.par_iter().map(|k| [nachbarn(k, true), nachbarn(k, false)]).collect();
    let mut offen: Vec<usize> = (0..ketten.len()).collect();
    let mut geloest: HashSet<usize> = HashSet::new();
    let (mut runden, mut n_frei, mut n_an, mut n_gezwungen) = (0, 0, 0, 0);
    while !offen.is_empty() {
        let wartend = |i: usize| enden[i].iter().filter(|e| e.iter().any(|d| in_kette.contains(d) && !geloest.contains(d))).count();
        let laenge = |i: usize| ketten[i].iter().map(|&d| laenge_d(d)).sum::<f64>();
        let mut jetzt: Vec<usize> = offen.iter().copied().filter(|&i| wartend(i) == 0).collect();
        if jetzt.is_empty() {
            jetzt = offen.iter().copied().min_by(|&a, &b| wartend(a).cmp(&wartend(b)).then(laenge(a).total_cmp(&laenge(b))).then(a.cmp(&b))).into_iter().collect();
            n_gezwungen += 1;
        }
        // Netzknoten der Nachbarwege höchstens anschluss_m vom Kettenende
        let anschluss = |i: usize, e: usize| -> Option<HashSet<usize>> {
            let g = dart_geom(if e == 0 { ketten[i][0] } else { *ketten[i].last().unwrap() });
            let q = if e == 0 { g[0] } else { *g.last().unwrap() };
            let s: HashSet<usize> = enden[i][e]
                .iter()
                .filter_map(|d| if in_kette.contains(d) { fz.wege.get(d) } else { erg[teil_of[*d]].zu.get(d) })
                .flat_map(|w| w.0.iter().flat_map(|&(l, _)| [leiter[l].a, leiter[l].b]))
                .filter(|&w| hyp(kn_xy[w], q) <= p.stummel_schiene_m)
                .collect();
            (!s.is_empty()).then_some(s)
        };
        let jobs: Vec<Kette> = jetzt.iter().map(|&i| (ketten[i].clone(), anschluss(i, 0), anschluss(i, 1))).collect();
        for x in jobs.iter().flat_map(|j| [&j.1, &j.2]) {
            if x.is_some() { n_an += 1 } else { n_frei += 1 }
        }
        let e = crate::fenster::fenster_lauf(&k, &jobs);
        fz.wege.extend(e.wege);
        fz.luecken.extend(e.luecken);
        fz.alt.extend(e.alt);
        (0..4).for_each(|i| fz.status[i] += e.status[i]);
        geloest.extend(jetzt.iter().flat_map(|&i| ketten[i].iter().copied()));
        offen.retain(|i| !jetzt.contains(i));
        runden += 1;
    }
    println!(
        "INDUKTION: {} Ketten ({} Richtungen) in {} Runden, {} davon mit wartendem Ende gestartet; Enden mit Anschluss {}, frei {}; Status 0/1/2/3 {:?} ({:.1} s)",
        ketten.len(), in_kette.len(), runden, n_gezwungen, n_an, n_frei, fz.status, t0.elapsed().as_secs_f64()
    );
    let FzErg { wege: fz, luecken: fz_luecken, alt: fz_alt, .. } = fz;
    let (a_, b_) = erg.iter().fold((0, 0), |s_, e| (s_.0 + e.umlauf_n.0, s_.1 + e.umlauf_n.1));
    println!("INDUKTION: Lesart: {} Richtungen aus dem Flächenkreis, {} ohne Stück", a_, b_);

    // ---- Lesart je RVN-Richtung
    // Alternativen der Ausgabe
    let alt_aus: Vec<&Alternative> = fz_alt.iter().chain(erg.iter().flat_map(|e| e.alt.iter()).filter(|x| !in_kette.contains(&x.0))).collect();
    let mut sprung_z: Vec<Zeile> = vec![];
    let mut n_rueck = 0;
    let mut pfad_z: Vec<Zeile> = vec![];
    // Abschnitte: TILDA-Objekt je Kante und Leiterrichtung, Abschnittszeilen
    let objekte = crate::abschnitt::objekte_laden();
    let mut abschnitt_z: Vec<Zeile> = vec![];
    let mut diag_z: Vec<Zeile> = vec![];
    // Weg einer Richtung: Kette, sonst Fläche
    let quelle_von = |d: usize| -> Option<&(TeilWeg, usize)> { if in_kette.contains(&d) { fz.get(&d) } else { erg[teil_of[d]].zu.get(&d) } };
    // Lückenstücke (Stütze des Flächenkreises bzw. der Kette) einer Richtung mit Weg
    let luecken_von = |d: usize| -> Vec<Vec<P2>> { if in_kette.contains(&d) { fz_luecken.get(&d) } else { erg[teil_of[d]].luecken.get(&d) }.cloned().unwrap_or_default() };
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
                match (quelle.is_some(), in_kette.contains(&d), bruecke[d]) {
                    (false, ..) => "ohne",
                    (_, false, _) => "flaeche",
                    (.., true) => "fenster",
                    _ => "kette",
                }
                .to_string(),
            ),
            (quelle.is_some() && !in_kette.contains(&d)).then(|| "profil".to_string()),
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
            let Some((rid, ri)) = richtung(r.d).filter(|_| r.fenster == in_kette.contains(&r.d)) else { continue };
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
