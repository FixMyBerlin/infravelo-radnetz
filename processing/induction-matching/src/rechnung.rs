//! Rechnung je Weg (--ind_rechnung): warum er gewählt ist oder nicht. Für jeden Weg aus TILDA routing neben dem gewählten (erlaubte Richtung, höchstens
//! --ind_alt_abstand vom RVN) der günstigste Umweg darüber mit den Kosten der Wegsuche, gegen das Stück, das er ersetzt. Beide Seiten nach Posten:
//! Länge, Abstand, Klasse, Aufpreis neben einem besseren Typ. Der gewählte Weg ist der günstigste, `mehr` also nie negativ. An einem
//! gewählten Weg steht der günstigste Umweg an ihm vorbei. Ändert am Ergebnis nichts.

use crate::ausgabe::Zeile;
use crate::formen::{FEHLT, OHNE_SCHILD};
use crate::kontext::IndPar;
use crate::lesart::Zuordnung;
use crate::suche::{Feld, Posten};
use crate::umwege::{Glied, Umweg};
use std::collections::{HashMap, HashSet};

/// Rechnung eines Wegs auf einer Halbkante
pub(crate) struct Rechnung {
    pub d: usize,
    /// aus einem Fenster, sonst aus einer Fläche
    pub fenster: bool,
    pub kante: i64,
    /// Spalten ab `fuehr`
    pub spalten: Zeile,
}

/// Name eines Glieds in der Rechnung
fn name(f: &Feld, (j, hin): Glied) -> String {
    match f.z[j].real {
        None => "Lücke".into(),
        Some(l) if !l.routing => "OSM außerhalb von TILDA routing".into(),
        Some(l) if l.gegen(hin) => "gegen die Einbahn".into(),
        Some(l) => match l.form(hin).as_str() {
            FEHLT => "Verbindungsstück".into(),
            OHNE_SCHILD => format!("{OHNE_SCHILD} (Sonstige Wege)"),
            s if l.nebenweg => format!("{s}, Radweg daneben (use_sidepath)"),
            s => s.into(),
        },
    }
}

/// aufeinanderfolgende Glieder mit gleichem Namen zusammen: Name, Meter, mittlerer Abstand, Posten
pub(crate) fn teile(f: &Feld, c: &[Glied], k: &[[Posten; 2]]) -> Vec<(String, f64, Posten)> {
    let mut aus: Vec<(String, f64, Posten)> = vec![];
    for &g in c {
        let (n, x, l) = (name(f, g), k[g.0][usize::from(!g.1)], f.z[g.0].len);
        let a = l * f.z[g.0].d2.sqrt();
        match aus.last_mut().filter(|t| t.0 == n) {
            Some(t) => {
                t.1 += a;
                (0..4).for_each(|i| t.2[i] += x[i]);
            }
            None => aus.push((n, a, x)),
        }
    }
    aus.iter_mut().for_each(|t| t.1 /= t.2[0].max(1e-9));
    aus
}

fn json(t: &[(String, f64, Posten)]) -> String {
    let z: Vec<String> = t
        .iter()
        .map(|(n, a, x)| {
            format!(
                "{{\"form\":\"{}\",\"abstand_m\":{:.1},\"laenge\":{:.2},\"abstand\":{:.2},\"klasse\":{:.2},\"aufpreis\":{:.2}}}",
                n.replace('"', "\\\""), a, x[0], x[1], x[2], x[3]
            )
        })
        .collect();
    format!("[{}]", z.join(","))
}

/// günstigster Umweg über jeden freien Leiter; None = kein Weg hindurch (Sackgasse)
pub(crate) fn umwege(f: &Feld, weg: &[Glied], k: &[[Posten; 2]], abstand: f64) -> Vec<(Glied, Option<Umweg>)> {
    let auf: HashSet<usize> = weg.iter().map(|g| g.0).collect();
    let frei: Vec<Glied> = (0..f.z.len()).filter(|&j| f.ia[j] != f.ib[j] && !auf.contains(&j)).flat_map(|j| [(j, true), (j, false)]).collect();
    let ziele: Vec<Glied> = frei
        .iter()
        .copied()
        .filter(|&(j, hin)| f.z[j].real.is_some_and(|l| l.routing && !l.gegen(hin)) && (abstand <= 0.0 || f.z[j].d2 <= abstand * abstand))
        .collect();
    let kost: Vec<[f64; 2]> = k.iter().map(|x| x.map(|p| p.iter().sum())).collect();
    let mut best: HashMap<usize, (Glied, Umweg)> = HashMap::new();
    for (g, u) in f.umwege_ueber(weg, &frei, &ziele, f64::INFINITY, &kost) {
        if best.get(&g.0).is_none_or(|b| u.2 < b.1.2) {
            best.insert(g.0, (g, u));
        }
    }
    let mut da = HashSet::new();
    ziele
        .iter()
        .filter(|g| da.insert(g.0))
        .map(|&g| match best.remove(&g.0) {
            Some((h, u)) => (h, Some(u)),
            // ohne Umweg: Richtung mit Fortschritt längs des RVN, soweit erlaubt
            None => (*ziele.iter().find(|h| h.0 == g.0 && h.1 == (f.z[g.0].theta.1 >= 0.0)).unwrap_or(&g), None),
        })
        .collect()
}

/// alle Rechnungen eines Netzes; `darts` = Halbkante je Seite der Zuordnung (None = ohne Ausgabe)
pub(crate) fn rechnungen(f: &Feld, weg: &[Glied], zu: &Zuordnung, darts: &[Option<usize>], fenster: bool, p: &IndPar) -> Vec<Rechnung> {
    let k = f.posten(p);
    let n = weg.len();
    let neben = umwege(f, weg, &k, p.alt_abstand);
    let real = |g: Glied| f.z[g.0].real.filter(|l| l.kante >= 0);
    // Umwege nach Kosten, je Glied des Wegs der erste, der daran vorbeiführt
    let mut nach: Vec<usize> = (0..neben.len()).filter(|&i| neben[i].1.is_some()).collect();
    nach.sort_by(|&a, &b| neben[a].1.as_ref().unwrap().2.total_cmp(&neben[b].1.as_ref().unwrap().2).then(a.cmp(&b)));
    let mut gegner: Vec<Option<usize>> = vec![None; n];
    for &u in &nach {
        let x = neben[u].1.as_ref().unwrap();
        for i in x.0..x.1 {
            gegner[i % n].get_or_insert(u);
        }
    }
    let alle = weg.iter().zip(&gegner).map(|(&g, &u)| (g, true, u.and_then(|u| neben[u].1.as_ref()))).chain(neben.iter().map(|x| (x.0, false, x.1.as_ref())));
    // Stücke desselben Wegs mit derselben Rechnung zusammen
    let mut plaetze: HashMap<(usize, i64, bool, String), usize> = HashMap::new();
    let mut gruppen: Vec<(usize, bool, Vec<Glied>, Option<&Umweg>)> = vec![];
    for (g, gewaehlt, u) in alle {
        let Some(l) = real(g) else { continue };
        let (t, dt) = f.z[g.0].theta;
        let Some(&(s, _)) = zu.teile(t, t + dt).iter().max_by(|a, b| (a.1.b - a.1.a).total_cmp(&(b.1.b - b.1.a))) else { continue };
        let Some(d) = darts.get(s).copied().flatten() else { continue };
        let wie = u.map_or(String::new(), |u| format!("{} {} {:.6} {:?}", u.0, u.1, u.2, u.3.first()));
        let nr = *plaetze.entry((d, l.kante as i64, g.1, wie)).or_insert(gruppen.len());
        if nr == gruppen.len() {
            gruppen.push((d, gewaehlt, vec![], u));
        }
        gruppen[nr].2.push(g);
    }
    gruppen
        .into_iter()
        .map(|(d, gewaehlt, c, u)| {
            let kanten = |c: &[Glied]| {
                let mut da = HashSet::new();
                let v: Vec<String> = c.iter().filter_map(|&g| real(g)).filter(|l| da.insert(l.kante)).map(|l| l.kante.to_string()).collect();
                format!("{{{}}}", v.join(","))
            };
            let ersetzt: Option<Vec<Glied>> = u.map(|u| (u.0..u.1).map(|i| weg[i % n]).collect());
            let linien: Vec<String> = c
                .iter()
                .map(|&g| format!("({})", real(g).unwrap().linie(g.1).iter().map(|q| format!("{:.2} {:.2}", q[0], q[1])).collect::<Vec<_>>().join(",")))
                .collect();
            let l = real(c[0]).unwrap();
            Rechnung {
                d,
                fenster,
                kante: l.kante as i64,
                spalten: vec![
                    Some(l.form(c[0].1).to_string()),
                    Some(gewaehlt.to_string()),
                    u.map(|u| format!("{:.3}", u.2)),
                    // warum es keinen Umweg gibt
                    match u {
                        Some(_) => None,
                        None if gewaehlt => Some("kein anderer Weg daneben".into()),
                        None if f.z[c[0].0].theta.1 * if c[0].1 { 1.0 } else { -1.0 } < 0.0 => Some("führt entgegen der Fahrtrichtung".into()),
                        None => Some("kein Weg hindurch (Seitenstraße, Sackgasse)".into()),
                    },
                    Some(json(&teile(f, &c, &k))),
                    ersetzt.as_ref().map(|e| json(&teile(f, e, &k))),
                    u.map(|u| json(&teile(f, &u.3, &k))),
                    ersetzt.as_ref().map(|e| kanten(e)),
                    u.map(|u| kanten(&u.3)),
                    Some(format!("SRID=25833;MULTILINESTRING({})", linien.join(","))),
                ],
            }
        })
        .collect()
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::netz::Leiter;
    use crate::suche::Zweig;
    use clap::Parser;

    /// Radweg 0-2-3-1 (20, 60, 20 m), daneben 2-4-3 (30 + 40 m), 10 m vom RVN, Sackgasse 3-5
    #[test]
    fn von_hand() {
        let p = crate::ind_par(&crate::Args::parse_from(["test", "--schema", "t", "--ind_bonus", "0"]));
        let g = [(0, 2, 20.0, 0.0), (2, 3, 60.0, 0.0), (3, 1, 20.0, 0.0), (2, 4, 30.0, 100.0), (4, 3, 40.0, 100.0), (3, 5, 5.0, 0.0)];
        let l = |k: usize| Leiter {
            kante: k as _, a: 0, b: 0, c: vec![[0.0, 0.0], [1.0, 0.0]], len: 0.0, beide: true, f_hin: "Radweg".into(), f_rueck: "Radweg".into(),
            routing: true, schild: [false; 2], nebenweg: false, ohne_zugang: false,
        };
        let le: Vec<Leiter> = (0..g.len()).map(l).collect();
        let th = [(0.0, 0.2), (0.2, 0.6), (0.8, 0.2), (0.2, 0.3), (0.5, 0.3), (0.8, 0.0)];
        let z = (0..g.len()).map(|j| Zweig { theta: th[j], len: g[j].2, real: Some(&le[j]), d2: g[j].3 }).collect();
        let (ia, ib): (Vec<usize>, Vec<usize>) = g.iter().map(|x| (x.0, x.1)).unzip();
        let f = Feld { n: 6, ia: &ia, ib: &ib, z, umfang: 100.0, kreis: None };
        let weg = f.weg(&p).unwrap();
        assert_eq!(weg, vec![(0, true), (1, true), (2, true)]);
        let k = f.posten(&p);
        let u = umwege(&f, &weg, &k, 30.0);
        assert_eq!(u.iter().map(|x| x.0 .0).collect::<Vec<_>>(), vec![3, 4, 5]);
        // 70 m statt 60 m, dazu 60 m Fortschritt zu 100 / 450
        let x = u[0].1.as_ref().unwrap();
        assert!((x.0, x.1) == (1, 2) && (x.2 - (10.0 + 60.0 * 100.0 / 450.0)).abs() < 1e-9, "{x:?}");
        assert!(u[2].1.is_none());
        let t = teile(&f, &x.3, &k);
        assert!(t.len() == 1 && (t[0].1 - 10.0).abs() < 1e-9 && (t[0].2[0] - 70.0).abs() < 1e-9 && (t[0].2[1] - 60.0 * 100.0 / 450.0).abs() < 1e-9, "{t:?}");
    }
}
