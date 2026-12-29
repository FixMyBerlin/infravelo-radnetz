//! Komponente netz: Grundnetz der Leiter aus dem Routinggraphen (Form je Fahrtrichtung, Einbahn, routing) mit Gitterindex. Flächen,
//! Fenster und Knoten bauen daraus ihr Teilnetz.

use crate::db;
use crate::geo::{hyp, kum, linie_teil, wkt_linie, P2};
use crate::formen::KEINE;
use crate::geo::abtasten;
use std::collections::{HashMap, HashSet};

/// Leiter: Routingkante (mit --ind_stich_m ein Stück davon); a -> b ist die erlaubte (bzw. Geometrie-)Richtung
#[derive(Clone)]
pub(crate) struct Leiter {
    pub kante: i64,
    pub a: usize,
    pub b: usize,
    pub c: Vec<P2>,
    pub len: f64,
    /// in beiden Richtungen erlaubt, sonst Einbahn a -> b
    pub beide: bool,
    pub f_hin: String,
    pub f_rueck: String,
    /// Klasse 1: Kante in TILDA routing (routing_id), auch Baustellen und Treppen (sql/20_graph.sql)
    pub routing: bool,
    /// Form hat Z237, 240 oder 241: [hin, rück]
    pub schild: [bool; 2],
    /// access_bicycle = use_sidepath: Fahrbahn neben einem Pflicht-Radweg
    pub nebenweg: bool,
    /// Radfahren nicht erlaubt: access_bicycle = no, dismount, private, oder ohne Angabe und road = footway… oder pedestrian (alles aus TILDA routing)
    pub ohne_zugang: bool,
}

/// access_bicycle, road und lifecycle aus TILDA routing; bei Baustelle oder Sperrung zählt das Verbot nicht
fn ohne_zugang(zugang: &str, road: &str, lifecycle: bool) -> bool {
    let verbot = ["no", "dismount", "private"].contains(&zugang);
    match zugang {
        z if z.is_empty() || verbot && lifecycle => road.starts_with("footway") || road == "pedestrian",
        _ => verbot,
    }
}

impl Leiter {
    /// Geometrie in Fahrtrichtung
    pub fn linie(&self, hin: bool) -> Vec<P2> {
        if hin { self.c.clone() } else { self.c.iter().rev().copied().collect() }
    }

    pub fn form(&self, hin: bool) -> &String {
        if hin { &self.f_hin } else { &self.f_rueck }
    }

    /// Fahrt gegen die Einbahn
    pub fn gegen(&self, hin: bool) -> bool {
        !hin && !self.beide
    }

    /// (von, nach) in Fahrtrichtung
    pub fn enden(&self, hin: bool) -> (usize, usize) {
        if hin { (self.a, self.b) } else { (self.b, self.a) }
    }
}

/// Leiter über `stich` m in gleich lange Stücke bis `stich` m geteilt (--ind_stich_m, 0 = nicht), Kante und Eigenschaften bleiben. Die Teilpunkte sind
/// neue Knoten ab `n`; zurück kommt die neue Knotenzahl
fn teilen(leiter: Vec<Leiter>, n: usize, stich: f64) -> (Vec<Leiter>, usize) {
    if stich <= 0.0 {
        return (leiter, n);
    }
    let (mut aus, mut n) = (vec![], n);
    for l in leiter {
        let kc = kum(&l.c);
        let total = *kc.last().unwrap();
        let k = (total / stich).ceil().max(1.0) as usize;
        if k == 1 {
            aus.push(l);
            continue;
        }
        let mut a = l.a;
        for i in 0..k {
            let b = if i + 1 == k { l.b } else { n + i };
            let c = linie_teil(&l.c, &kc, i as f64 * total / k as f64, (i + 1) as f64 * total / k as f64);
            aus.push(Leiter { a, b, len: total / k as f64, c, ..l.clone() });
            a = b;
        }
        n += k - 1;
    }
    (aus, n)
}

/// Grundnetz: Leiter, Knotenlage, Gitter der Leiter
pub(crate) struct Netz {
    pub leiter: Vec<Leiter>,
    pub kn_xy: Vec<P2>,
    /// Zelle -> Leiter, deren Stützpunkte oder Abtastpunkte (alle 5 m) in der Zelle liegen
    pub gitter: HashMap<(i64, i64), Vec<u32>>,
    pub zelle: f64,
    /// Knotengrad im ganzen Netz (Anzahl Leiterenden je Knoten); Teilpunkte aus --ind_stich_m 3, also Stich wie an einer Kreuzung
    pub grad: Vec<u32>,
}

impl Netz {
    /// Grundnetz aus dem Routinggraphen (db::graph_tab). Zusatzwege (#service, #treppe, #gesperrt) in beiden
    /// Richtungen (Form der Gegenrichtung wie hin, wenn der Graph keine hat), auch Querungen mit oneway = implicit_yes
    pub fn laden(stich: f64) -> Netz {
        let mut kn_id: HashMap<i64, usize> = HashMap::new();
        let mut leiter: Vec<Leiter> = vec![];
        for r in db::lesen(&format!(
            // zeichen = Objekte mit Z237, 240 oder 241; imp = TILDA-Querungen mit oneway = implicit_yes
            "WITH zeichen AS MATERIALIZED (SELECT DISTINCT input_ref o FROM bikegraph.input_edges
                  WHERE attrs->>'tilda_traffic_sign' ~ '(^|[^0-9])(237|240|241)'),
                  imp AS MATERIALIZED (SELECT DISTINCT 'way/' || b.osm_id o FROM public.bikelanes b
                  WHERE b.tags->>'category' = 'crossing' AND b.tags->>'oneway' = 'implicit_yes')
             SELECT g.id, g.source, g.target, coalesce(g.faktor0::text, ''), coalesce(g.faktor1::text, ''), coalesce(g.fuehr0, ''),
                    coalesce(g.fuehr1, ''), coalesce(g.zugang, ''), coalesce(g.highway, ''), ST_AsText(g.geom), coalesce(g.zusatz, ''),
                    (g.routing_id IS NOT NULL)::text, (g.objekt0 IN (SELECT o FROM imp) OR g.objekt1 IN (SELECT o FROM imp))::text,
                    coalesce(g.objekt0 IN (SELECT o FROM zeichen), false)::text, coalesce(g.objekt1 IN (SELECT o FROM zeichen), false)::text,
                    (g.lifecycle IS NOT NULL)::text
             FROM {} g WHERE g.len > 0 ORDER BY g.id",
            db::graph_tab()
        )) {
            let implizit = r[12] == "true";
            let c = wkt_linie(&r[9]);
            if c.len() < 2 {
                continue;
            }
            let (s, t): (i64, i64) = (r[1].parse().unwrap(), r[2].parse().unwrap());
            let n = kn_id.len();
            let ia = *kn_id.entry(s).or_insert(n);
            let n = kn_id.len();
            let ib = *kn_id.entry(t).or_insert(n);
            let len = (*kum(&c).last().unwrap()).max(0.5);
            let (kante, routing) = (r[0].parse().unwrap(), r[11] == "true");
            if r[3].is_empty() && r[4].is_empty() {
                // nicht routbar: Zusatzweg (beide Richtungen)
                let kl = match r[10].as_str() {
                    "service" => "#service",
                    "treppe" => "#treppe",
                    _ => "#gesperrt",
                };
                leiter.push(Leiter { kante, a: ia, b: ib, c, len, beide: true, f_hin: kl.into(), f_rueck: kl.into(), routing, schild: [false; 2], nebenweg: false, ohne_zugang: false });
                continue;
            }
            let name = |f: &str| if f.is_empty() { KEINE.to_string() } else { f.to_string() };
            let (vor, rueck) = (!r[3].is_empty(), !r[4].is_empty());
            let (fh, fr) = (name(&r[5]), name(&r[6]));
            let (zh, zr) = (r[13] == "true", r[14] == "true");
            let (nebenweg, ohne_zugang) = (routing && r[7] == "use_sidepath", routing && ohne_zugang(&r[7], &r[8], r[15] == "true"));
            leiter.push(if vor {
                Leiter { kante, a: ia, b: ib, c, len, beide: rueck || implizit, f_rueck: if !rueck && implizit { fh.clone() } else { fr }, f_hin: fh, routing, schild: [zh, if !rueck && implizit { zh } else { zr }], nebenweg, ohne_zugang }
            } else {
                // nur gegen die Geometrie: umdrehen
                let c = c.into_iter().rev().collect();
                Leiter { kante, a: ib, b: ia, c, len, beide: implizit, f_rueck: if implizit { fr.clone() } else { fh }, f_hin: fr, routing, schild: [zr, if implizit { zr } else { zh }], nebenweg, ohne_zugang }
            });
        }
        let (leiter, n_kn) = teilen(leiter, kn_id.len(), stich);
        let mut kn_xy = vec![[0.0, 0.0]; n_kn];
        for l in &leiter {
            kn_xy[l.a] = l.c[0];
            kn_xy[l.b] = *l.c.last().unwrap();
        }
        // Gitter der Leiter (Abtastpunkte alle 5 m), Zelle 50 m
        let zelle = 50.0;
        let mut gitter: HashMap<(i64, i64), Vec<u32>> = HashMap::new();
        for (k, l) in leiter.iter().enumerate() {
            let mut zs: HashSet<(i64, i64)> = HashSet::new();
            for q in l.c.iter().copied().chain(abtasten(&l.c, 5.0).into_iter().map(|x| x.0)) {
                zs.insert(((q[0] / zelle).floor() as i64, (q[1] / zelle).floor() as i64));
            }
            for z in zs {
                gitter.entry(z).or_default().push(k as u32);
            }
        }
        let mut grad = vec![0u32; kn_xy.len()];
        for l in &leiter {
            grad[l.a] += 1;
            grad[l.b] += 1;
        }
        grad[kn_id.len()..].fill(3);
        Netz { leiter, kn_xy, gitter, zelle, grad }
    }

    /// Leiter mit einem Punkt höchstens `band` von der Linie, Wege ganz
    pub fn im_band(&self, linie: &[P2], band: f64) -> Vec<usize> {
        let mut bb = [f64::INFINITY, f64::INFINITY, f64::NEG_INFINITY, f64::NEG_INFINITY];
        for q in linie {
            bb = [bb[0].min(q[0]), bb[1].min(q[1]), bb[2].max(q[0]), bb[3].max(q[1])];
        }
        let mut kand: HashSet<u32> = HashSet::new();
        self.sammle(bb[0] - band, bb[1] - band, bb[2] + band, bb[3] + band, &mut kand);
        let nah = |l: &Leiter| l.c.iter().any(|&q| crate::geo::dpoly(q, linie) <= band) || abtasten(&l.c, 5.0).iter().any(|x| crate::geo::dpoly(x.0, linie) <= band);
        self.ganze(kand.into_iter().map(|k| k as usize).filter(|&k| nah(&self.leiter[k])).collect())
    }

    /// Auswahl aufsteigend ohne Doppelte
    pub fn ganze(&self, mut ls: Vec<usize>) -> Vec<usize> {
        ls.sort_unstable();
        ls.dedup();
        ls
    }

    /// Leiter aller Gitterzellen, die das Rechteck [x0, x1] × [y0, y1] berühren, in die Menge
    pub fn sammle(&self, x0: f64, y0: f64, x1: f64, y1: f64, menge: &mut HashSet<u32>) {
        for gx in (x0 / self.zelle).floor() as i64..=(x1 / self.zelle).floor() as i64 {
            for gy in (y0 / self.zelle).floor() as i64..=(y1 / self.zelle).floor() as i64 {
                if let Some(v) = self.gitter.get(&(gx, gy)) {
                    menge.extend(v.iter().copied());
                }
            }
        }
    }
}

/// Nächster Knoten einer Knotenmenge zu einem Punkt, höchstens r entfernt. Gitter mit Zelle `zelle`; gesucht werden so
/// viele Zellringe, wie r verlangt (ceil(r / zelle)), also vollständig bis r. Gleicher Abstand: kleinere Knotennummer.
pub(crate) struct KnotenSuche<'a> {
    kn_xy: &'a [P2],
    zelle: f64,
    gitter: HashMap<(i64, i64), Vec<usize>>,
}

impl<'a> KnotenSuche<'a> {
    pub fn neu(kn_xy: &'a [P2], knoten: impl Iterator<Item = usize>, zelle: f64) -> KnotenSuche<'a> {
        let mut gitter: HashMap<(i64, i64), Vec<usize>> = HashMap::new();
        for v in knoten {
            let q = kn_xy[v];
            gitter.entry(((q[0] / zelle).floor() as i64, (q[1] / zelle).floor() as i64)).or_default().push(v);
        }
        KnotenSuche { kn_xy, zelle, gitter }
    }

    pub fn naechster(&self, q: P2, r: f64) -> Option<usize> {
        let (cx, cy) = ((q[0] / self.zelle).floor() as i64, (q[1] / self.zelle).floor() as i64);
        let ringe = (r / self.zelle).ceil().max(1.0) as i64;
        let mut best: Option<(f64, usize)> = None;
        for gx in cx - ringe..=cx + ringe {
            for gy in cy - ringe..=cy + ringe {
                if let Some(v) = self.gitter.get(&(gx, gy)) {
                    for &k in v {
                        let d = hyp(self.kn_xy[k], q);
                        if d <= r && best.map(|b| d < b.0 || (d == b.0 && k < b.1)).unwrap_or(true) {
                            best = Some((d, k));
                        }
                    }
                }
            }
        }
        best.map(|b| b.1)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::suche::{Feld, Zweig};
    use clap::Parser;

    fn weg(c: Vec<P2>) -> Leiter {
        let len = *kum(&c).last().unwrap();
        Leiter { kante: 7, a: 0, b: 1, c, len, beide: false, f_hin: "Radweg".into(), f_rueck: KEINE.into(), routing: true, schild: [true, false], nebenweg: false, ohne_zugang: false }
    }

    #[test]
    fn ohne_zugang_von_hand() {
        for (z, road, lc, soll) in [
            ("no", "residential", false, true),
            ("no", "residential", true, false),
            ("no", "footway", true, true),
            ("yes", "footway", false, false),
            ("yes", "footway", true, false),
            ("", "path", false, false),
        ] {
            assert_eq!(ohne_zugang(z, road, lc), soll, "{z} {road} {lc}");
        }
    }

    /// 60 m mit Ecke bei 40 m: drei Stücke zu 20 m, zusammen die alte Linie, gleiche Kante; 25 m und Schalter aus bleiben ganz
    #[test]
    fn teilen_von_hand() {
        let l = weg(vec![[0.0, 0.0], [30.0, 0.0], [30.0, 30.0]]);
        let (t, n) = teilen(vec![l.clone(), weg(vec![[0.0, 0.0], [25.0, 0.0]])], 2, 25.0);
        assert_eq!((t.len(), n), (4, 4));
        assert_eq!(t.iter().map(|x| (x.a, x.b)).collect::<Vec<_>>(), [(0, 2), (2, 3), (3, 1), (0, 1)]);
        assert!(t.iter().all(|x| x.kante == 7 && !x.beide && x.schild == [true, false]));
        assert!(t[..3].iter().all(|x| (x.len - 20.0).abs() < 1e-9 && (kum(&x.c).last().unwrap() - 20.0).abs() < 1e-9));
        assert!(t[1].c.contains(&[30.0, 0.0]) && hyp(t[1].c[2], t[2].c[0]) < 1e-9);
        let (t, n) = teilen(vec![l], 2, 0.0);
        assert_eq!((t.len(), n), (1, 2));
    }

    /// RVN 4161: die Linie biegt nach 300 m ab, der Weg läuft 10 m daneben 200 m weiter, ohne Knoten. Meter auf der Stütze: ohne Teilpunkte
    /// die ganze Linie, mit 25 m nur das Stück hinter der Ecke
    #[test]
    fn weg_ueber_die_ecke_hinaus() {
        let p = crate::ind_par(&crate::Args::parse_from(["test", "--schema", "t"]));
        let stuetze_m = |stich: f64| -> f64 {
            // Weg 2 -> 3, Pol 0 am Anfang der Linie, Pol 1 40 m hinter der Ecke
            let (ls, mut n) = teilen(vec![Leiter { a: 0, b: 2, ..weg(vec![[0.0, 10.0], [500.0, 10.0]]) }], 3, stich);
            let linie: Vec<P2> = vec![[0.0, 0.0], [300.0, 0.0], [300.0, -40.0]];
            let kc = kum(&linie);
            let mut xy = vec![None; n];
            for l in &ls {
                xy[l.b] = l.c.last().copied();
            }
            let kr0: Vec<bool> = (0..n).map(|v| v >= 2).collect();
            let (mut ia, mut ib): (Vec<usize>, Vec<usize>) = ls.iter().map(|l| (l.a, l.b)).unzip();
            let mut len: Vec<f64> = ls.iter().map(|l| l.len).collect();
            let mut kette = vec![([0.0, 0.0], 0)];
            for i in 1..=34 {
                let c = linie_teil(&linie, &kc, (i - 1) as f64 * 10.0, i as f64 * 10.0);
                let v = if i == 34 { 1 } else { n += 1; n - 1 };
                (ia.push(kette[i - 1].1), ib.push(v), len.push(10.0));
                kette.push((*c.last().unwrap(), v));
            }
            for (v, q) in xy.clone().into_iter().enumerate().filter_map(|(v, q)| Some((v, q?))) {
                let k = kette.iter().min_by(|a, b| hyp(a.0, q).total_cmp(&hyp(b.0, q))).unwrap();
                if hyp(k.0, q) <= p.band {
                    (ia.push(v), ib.push(k.1), len.push(hyp(k.0, q)));
                }
            }
            xy.resize(n, None);
            kette.iter().filter(|x| x.1 > 1).for_each(|x| xy[x.1] = Some(x.0));
            let kr: Vec<bool> = (0..n).map(|v| kr0.get(v) == Some(&true)).collect();
            let m = ia.len();
            let th = crate::harmonisch::fenster_theta(n, &ia, &ib, &|j| len[j], m, &linie, &xy, &kr, p.band).unwrap();
            let z = (0..m).map(|j| Zweig { theta: (th[ia[j]], th[ib[j]] - th[ia[j]]), len: len[j], real: ls.get(j), d2: if j < ls.len() { 100.0 } else { 0.0 } }).collect();
            let w = Feld { n, ia: &ia, ib: &ib, z, umfang: 340.0, kreis: None }.weg(&p).unwrap();
            w.iter().filter(|x| x.0 >= ls.len()).map(|x| len[x.0]).sum()
        };
        assert!((stuetze_m(0.0) - 340.0).abs() < 1e-6, "{}", stuetze_m(0.0));
        assert!(stuetze_m(25.0) < 75.0, "{}", stuetze_m(25.0));
    }
}
