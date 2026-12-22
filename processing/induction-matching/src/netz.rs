//! Komponente netz: Grundnetz der Leiter aus dem Routinggraphen (Form und Widerstand je Fahrtrichtung, Kante mit
//! routing_id), Gitterindex, Leitwerte und Kernbonus nahe einer Bezugslinie. Die Löser (Fläche, Fenster, Ring,
//! Brückenschleife) bauen daraus ihr Teilnetz.

use crate::db;
use crate::geo::{hyp, kum, wkt_linie, P2};
use crate::formen::{KEINE, RAD};
use crate::geo::abtasten;
use std::collections::{HashMap, HashSet};

/// Leiter: Routingkante; a -> b ist die erlaubte (bzw. Geometrie-)Richtung
pub(crate) struct Leiter {
    pub kante: i64,
    pub a: usize,
    pub b: usize,
    pub c: Vec<P2>,
    pub len: f64,
    pub r_hin: f64,
    /// Widerstand der Gegenrichtung (None = Diode)
    pub r_rueck: Option<f64>,
    pub f_hin: String,
    pub f_rueck: String,
}

/// Grundnetz: Leiter, je Leiter Kante mit routing_id (nur diese erhalten den Kern), Knotenlage, Gitter der Leiter
pub(crate) struct Netz {
    pub leiter: Vec<Leiter>,
    pub mit_rid: Vec<bool>,
    pub kn_xy: Vec<P2>,
    /// Zelle -> Leiter, deren Stützpunkte oder Abtastpunkte (alle 5 m) in der Zelle liegen
    pub gitter: HashMap<(i64, i64), Vec<u32>>,
    pub zelle: f64,
}

impl Netz {
    /// Grundnetz aus dem Routinggraphen (db::graph_tab). Widerstand je Meter: Radinfrastruktur 1, übrige Formen
    /// strasse_fak; Zusatzwege #service 1,5, #treppe 3, #baustelle 3, #gesperrt 30 (beide Richtungen)
    pub fn laden(strasse_fak: f64) -> Netz {
        let mut kn_id: HashMap<i64, usize> = HashMap::new();
        let mut leiter: Vec<Leiter> = vec![];
        // je Leiter: Kante mit routing_id (nur diese erhalten den Kern im Leitwert)
        let mut mit_rid: Vec<bool> = vec![];
        for r in db::lesen(&format!(
            "SELECT g.id, g.source, g.target, coalesce(g.faktor0::text, ''), coalesce(g.faktor1::text, ''), coalesce(g.fuehr0, ''),
                    coalesce(g.fuehr1, ''), coalesce(g.herkunft, ''), coalesce(g.highway, ''), ST_AsText(g.geom), coalesce(g.zusatz, ''),
                    (g.routing_id IS NOT NULL)::text
             FROM {} g WHERE g.len > 0",
            db::graph_tab()
        )) {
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
            if r[3].is_empty() && r[4].is_empty() {
                // nicht routbar: Zusatzweg (beide Richtungen)
                let (kl, fx) = match r[10].as_str() {
                    "service" => ("#service", 1.5),
                    "treppe" => ("#treppe", 3.0),
                    "baustelle" => ("#baustelle", 3.0),
                    _ => ("#gesperrt", 30.0),
                };
                mit_rid.push(r[11] == "true");
                leiter.push(Leiter {
                    kante: r[0].parse().unwrap(),
                    a: ia,
                    b: ib,
                    c,
                    len,
                    r_hin: len * fx,
                    r_rueck: Some(len * fx),
                    f_hin: kl.into(),
                    f_rueck: kl.into(),
                });
                continue;
            }
            let name = |f: &str| if f.is_empty() { KEINE.to_string() } else { f.to_string() };
            let (f0, f1) = (&r[3], &r[4]);
            let (fh, fr) = (name(&r[5]), name(&r[6]));
            // Standard-Leitwert: Radinfra Länge, Straße (Misch) und übrige Formen Länge · strasse_fak
            let rr = |form: &str| {
                let fk = if RAD.contains(&form) { 1.0 } else { 1.0f64.max(strasse_fak) };
                len * fk
            };
            if !f0.is_empty() {
                mit_rid.push(r[11] == "true");
                leiter.push(Leiter {
                    kante: r[0].parse().unwrap(),
                    a: ia,
                    b: ib,
                    c,
                    len,
                    r_hin: rr(&fh),
                    r_rueck: if f1.is_empty() { None } else { Some(rr(&fr)) },
                    f_hin: fh,
                    f_rueck: fr,
                });
            } else {
                mit_rid.push(r[11] == "true");
                leiter.push(Leiter {
                    kante: r[0].parse().unwrap(),
                    a: ib,
                    b: ia,
                    c: c.iter().rev().copied().collect(),
                    len,
                    r_hin: rr(&fr),
                    r_rueck: None,
                    f_hin: fr,
                    f_rueck: fh,
                });
            }
        }
        let mut kn_xy = vec![[0.0, 0.0]; kn_id.len()];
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
        Netz { leiter, mit_rid, kn_xy, gitter, zelle }
    }

    /// Leiter ls ins Teilnetz: Knoten über `knoten` (Netzknoten -> Teilnetzknoten, in der Reihenfolge a, b je Leiter),
    /// Leitwerte (hin, rück) mit Diode und Kernbonus zur Bezugslinie `abstand`
    pub fn leiter_einbauen(
        &self,
        ls: &[usize],
        mut knoten: impl FnMut(usize) -> usize,
        diode: f64,
        beta: f64,
        r3: f64,
        abstand: impl Fn(P2) -> f64,
    ) -> (Vec<usize>, Vec<usize>, Vec<f64>, Vec<f64>) {
        let (mut ia, mut ib, mut gh, mut gr) = (vec![], vec![], vec![], vec![]);
        for &k in ls {
            let l = &self.leiter[k];
            let (a, b) = (knoten(l.a), knoten(l.b));
            let (mut h, mut r) = self.leitwerte(k, diode);
            let f = self.kern_faktor(k, beta, r3, &abstand);
            h *= f;
            r *= f;
            ia.push(a);
            ib.push(b);
            gh.push(h);
            gr.push(r);
        }
        (ia, ib, gh, gr)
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

    /// Leitwerte (hin, rück) eines Leiters; Diode: rückwärts 1 / (r_hin · diode)
    pub fn leitwerte(&self, k: usize, diode: f64) -> (f64, f64) {
        let l = &self.leiter[k];
        let h = 1.0 / l.r_hin;
        let r = match l.r_rueck {
            Some(x) => 1.0 / x,
            None => 1.0 / (l.r_hin * diode),
        };
        (h, r)
    }

    /// Kernbonus eines Leiters: 1 + β · längengewichteter Kern 1 − d²/r3² (d < r3, sonst 0) des Abstands d zur
    /// Bezugslinie, Abtastung alle 2 m; 1, wenn die Kante keine routing_id hat
    pub fn kern_faktor(&self, k: usize, beta: f64, r3: f64, abstand: impl Fn(P2) -> f64) -> f64 {
        if !self.mit_rid[k] {
            return 1.0;
        }
        let (mut sw, mut sl) = (0.0, 0.0);
        for (q, dv) in abtasten(&self.leiter[k].c, 2.0) {
            let lv = dv[0].hypot(dv[1]);
            let d = abstand(q);
            sl += lv;
            sw += lv * if d >= r3 { 0.0 } else { 1.0 - d * d / (r3 * r3) };
        }
        1.0 + beta * sw / sl.max(1e-9)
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
