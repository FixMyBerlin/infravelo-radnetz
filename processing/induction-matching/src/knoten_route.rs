//! Knotenroute je Armpaar A -> C: günstigster Weg auf dem Netz des Paars (knoten_netz.rs).
//!
//! - Von der Quelle (Knoten, an dem der Weg der Eingangsrichtung von A den Schnitt von A nach innen überquert; sonst die
//!   ganze Schnittlinie) zur Senke (Weg der Ausgangsrichtung von C, Schnitt von C nach außen).
//! - θ, Abstand und Kosten wie im Fenster, ohne Stütze; Linie = RVN von Schnitt A über den Knoten bis Schnitt C.
//! - Treffen sich die Wege von A und C zwischen den Schnitten schon, sind sie selbst die Verbindung.
//! - teil: `weg_ein` bis zum letzten Leiter des Wegs von A, `weg_aus` ab dem ersten Leiter des Wegs von C danach, dazwischen
//!   `route` (eigenes Stück). Ohne eigenes Stück berühren sich die Wege: status `beruehrt`.

use crate::ausgabe::Zeile;
use crate::geo::*;
use crate::kontext::{IndPar, Kontext, Weg};
use crate::netz::Leiter;
use crate::suche::{Feld, Zweig};
use std::collections::HashMap;

/// Zeile knoten_route eines Paars ohne Route (nr 0, ohne Leiter)
pub(crate) fn status_zeile(v: usize, ra: (i64, i32), rc: (i64, i32), status: &str, erw: bool) -> Zeile {
    vec![
        Some(v.to_string()),
        Some(ra.0.to_string()),
        Some(ra.1.to_string()),
        Some(rc.0.to_string()),
        Some(rc.1.to_string()),
        Some("0".into()),
        None,
        None,
        None,
        None,
        None,
        Some(status.into()),
        Some(if erw { "erweitert" } else { "basis" }.into()),
        None,
        None,
        None,
    ]
}

/// Netz des Armpaars A -> C: Pol 0 = Quelle, Pol 1 = Senke
pub(crate) struct Paar<'a> {
    pub k: &'a Kontext<'a>,
    pub v: usize,
    pub ra: (i64, i32),
    pub rc: (i64, i32),
    /// Arm (Geometrie vom Knoten weg, kumulierte Länge, δ)
    pub arm_a: (&'a [P2], &'a [f64], f64),
    pub arm_c: (&'a [P2], &'a [f64], f64),
    pub n: usize,
    pub ia: &'a [usize],
    pub ib: &'a [usize],
    /// Leiter (global) je Feldleiter
    pub kj: &'a [usize],
    /// gewählte Wege der Eingangsrichtung von A und der Ausgangsrichtung von C
    pub folge_a: &'a [(usize, bool)],
    pub folge_c: &'a [(usize, bool)],
    /// Knoten, an denen sie den Schnitt überqueren (None: Pol = ganze Schnittlinie)
    pub kreuzung: (Option<usize>, Option<usize>),
    /// Feld über die Arme dazwischen erweitert
    pub erw: bool,
}

/// Wegsuche von Pol 0 nach Pol 1 wie im Fenster (θ längs `linie`)
pub(crate) fn suche(leiter: &[Leiter], n: usize, ia: &[usize], ib: &[usize], kj: &[usize], linie: &[P2], p: &IndPar) -> Option<Weg> {
    let m = kj.len();
    let (mut xy, mut grad): (Vec<Option<P2>>, Vec<usize>) = (vec![None; n], vec![0; n]);
    for j in 0..m {
        let c = &leiter[kj[j]].c;
        for (v, q) in [(ia[j], c.first()), (ib[j], c.last())] {
            grad[v] += 1;
            if v > 1 {
                xy[v] = q.copied();
            }
        }
    }
    let kreuzung: Vec<bool> = grad.iter().map(|&g| g != 2).collect();
    let th = crate::harmonisch::fenster_theta(n, ia, ib, &|j| leiter[kj[j]].len, m, linie, &xy, &kreuzung, p.band)?;
    let ll = kum(linie).last().copied().unwrap_or(0.0).max(1.0);
    let d2 = crate::geometrie::abstand_fenster(leiter, kj, ia, ib, &th, linie);
    let z = (0..m)
        .map(|j| {
            let l = &leiter[kj[j]];
            let d = th[ib[j]] - th[ia[j]];
            Zweig { theta: (th[ia[j]], d), len: l.len, real: Some(l), d2: d2[j] }
        })
        .collect();
    let weg = Feld { n, ia, ib, z, umfang: ll, kreis: None }.weg(p)?;
    Some(weg.into_iter().map(|(j, ab)| (kj[j], ab)).collect())
}

/// Route l (Leiter, Fahrt a -> b) an den Wegen von A und C schneiden. Das eigene Stück endet am ersten Knoten
/// der Route auf dem Weg von C und beginnt am letzten Knoten davor (oder dort) auf dem Weg von A; davor und danach steht der
/// Weg selbst (vom Anfang der Route bis zum Schnitt bzw. vom Schnitt bis zum Ende der Route), leer, wenn der Schnitt weiter
/// außen liegt als Anfang bzw. Ende der Route. Ohne Weg (None, Pol = Schnittlinie) oder bei einem abgerissenen Wegstück
/// (Stütze) bleibt die Seite wie bisher (alt = Grenzen des eigenen Stücks nach Leitern). Ergebnis: Leiter, Grenzen des
/// eigenen Stücks.
fn am_weg_schneiden(
    l: &[(usize, bool)],
    alt: (usize, usize),
    folge_a: Option<&[(usize, bool)]>,
    folge_c: Option<&[(usize, bool)]>,
    enden: impl Fn(&(usize, bool)) -> (usize, usize),
) -> (Weg, usize, usize) {
    // Knotenfolge (Knoten i = Anfang des Leiters i, zuletzt das Ende)
    let kn = |f: &[(usize, bool)]| -> Vec<usize> { f.iter().map(|x| enden(x).0).chain(f.last().map(|x| enden(x).1)).collect() };
    let ganz = |f: &[(usize, bool)]| f.windows(2).all(|w| enden(&w[0]).1 == enden(&w[1]).0);
    let nl = kn(l);
    let mut i1 = alt.1;
    let mut nach: Weg = l[i1..].to_vec();
    if let Some(f) = folge_c {
        let nf = kn(f);
        if let Some((i, p)) = (0..nl.len()).find_map(|i| nf.iter().position(|&n| n == nl[i]).map(|p| (i, p))) {
            let v = nf[p..].iter().position(|&n| n == nl[nl.len() - 1]).map(|q| &f[p..p + q]).unwrap_or(&[]);
            if ganz(v) {
                (i1, nach) = (i, v.to_vec());
            }
        }
    }
    let mut i0 = alt.0.min(i1);
    let mut vor: Weg = l[..i0].to_vec();
    if let Some(f) = folge_a {
        let nf = kn(f);
        if let Some((i, p)) = (0..=i1).rev().find_map(|i| nf.iter().rposition(|&n| n == nl[i]).map(|p| (i, p))) {
            let v = nf[..=p].iter().rposition(|&n| n == nl[0]).map(|q| &f[q..p]).unwrap_or(&[]);
            if ganz(v) {
                (i0, vor) = (i, v.to_vec());
            }
        }
    }
    let (a, b) = (vor.len(), vor.len() + i1 - i0);
    vor.extend_from_slice(&l[i0..i1]);
    vor.extend(nach);
    (vor, a, b)
}

/// Weg von A ab dem Schnittknoten `kreuzung.0` nach innen und Weg von C bis `kreuzung.1` treffen
/// sich schon an einem Knoten, lückenlos über reale Leiter. Ergebnis: die Leiterfolge über den Treffpunkt mit der kleinsten Länge und die
/// Zahl der Leiter von A; None = nicht verbunden
fn verbunden(fa: &[(usize, bool)], fc: &[(usize, bool)], kreuzung: (Option<usize>, Option<usize>), enden: impl Fn(&(usize, bool)) -> Option<(usize, usize)>, len: impl Fn(usize) -> f64) -> Option<(Weg, usize)> {
    let (qa, qc) = (kreuzung.0?, kreuzung.1?);
    // Knoten mit Länge und Zahl der Leiter ab dem Schnitt; an der Stütze oder einem Sprung ist Schluss
    let lauf = |f: &mut dyn Iterator<Item = &(usize, bool)>, start: usize, vor: bool| -> Vec<(usize, f64, usize)> {
        let mut aus = vec![(start, 0.0, 0)];
        for x in f {
            let Some((a, b)) = enden(x) else { break };
            let (von, nach) = if vor { (a, b) } else { (b, a) };
            let &(n, l, i) = aus.last().unwrap();
            if von != n {
                break;
            }
            aus.push((nach, l + len(x.0), i + 1));
        }
        aus
    };
    let ia = fa.iter().rposition(|x| enden(x).is_some_and(|e| e.0 == qa)).unwrap_or(fa.len());
    let ic = fc.iter().position(|x| enden(x).is_some_and(|e| e.1 == qc)).map(|i| i + 1).unwrap_or(0);
    let (la, lc) = (lauf(&mut fa[ia..].iter(), qa, true), lauf(&mut fc[..ic].iter().rev(), qc, false));
    let mut best: Option<(f64, usize, usize)> = None;
    for x in &la {
        for y in lc.iter().filter(|y| y.0 == x.0) {
            if best.is_none_or(|b| x.1 + y.1 < b.0) {
                best = Some((x.1 + y.1, x.2, y.2));
            }
        }
    }
    let (_, na, nc) = best?;
    let mut l = fa[ia..ia + na].to_vec();
    l.extend_from_slice(&fc[ic - nc..ic]);
    Some((l, na))
}

/// Wegstücke vor und nach dem eigenen Stück (i0..i1) am Schnitt kürzen, d. h. am Knoten, an dem der Weg von A bzw. C ihn
/// überquert (`kreuzung`); liegt er nicht auf dem Wegstück, bleibt die Seite
fn bis_kreuzung(l: &[(usize, bool)], i0: usize, i1: usize, kreuzung: (Option<usize>, Option<usize>), enden: impl Fn(&(usize, bool)) -> (usize, usize)) -> (Weg, usize, usize) {
    let ab = kreuzung.0.and_then(|n| (0..i0).rev().find(|&i| enden(&l[i]).0 == n)).unwrap_or(0);
    let bis = kreuzung.1.and_then(|n| (i1..l.len()).find(|&i| enden(&l[i]).1 == n)).map(|i| i + 1).unwrap_or(l.len());
    (l[ab..bis].to_vec(), i0 - ab, i1 - ab)
}

impl<'a> Paar<'a> {
    /// RVN-Linie von Schnitt A über den Knoten bis Schnitt C
    fn linie(&self) -> Vec<P2> {
        let (ga, ca, da) = self.arm_a;
        let (gc, cc, dc) = self.arm_c;
        let mut l: Vec<P2> = linie_teil(ga, ca, 0.0, da).into_iter().rev().collect();
        let tc = linie_teil(gc, cc, 0.0, dc);
        l.extend(tc.into_iter().skip(1));
        l
    }

    /// Anschluss der Route an die Wege: Route in sich zusammenhängend, Anfang auf dem Weg von A, Ende auf dem Weg
    /// von C, weg_ein und weg_aus zusammenhängende Stücke dieser Wege. Nur Zähler.
    fn anschluss(&self, l: &[(usize, bool)], i0: usize, i1: usize, z: &mut HashMap<&'static str, usize>) {
        let leiter = &self.k.netz.leiter;
        let enden = |&(kl, hin): &(usize, bool)| leiter[kl].enden(hin);
        let real = |x: &&(usize, bool)| x.0 < leiter.len();
        let spruenge = l.windows(2).filter(|w| enden(&w[0]).1 != enden(&w[1]).0).count();
        let (Some(erster), Some(letzter)) = (l.first(), l.last()) else {
            // die Wege berühren sich in einem Knoten, ohne gemeinsames Stück
            *z.entry("route_nur_knoten").or_insert(0) += 1;
            return;
        };
        let (start, ende) = (enden(erster).0, enden(letzter).1);
        let auf = |f: &[(usize, bool)], n: usize| f.iter().filter(real).any(|x| enden(x).0 == n || enden(x).1 == n);
        let (auf_a, auf_c) = (auf(self.folge_a, start), auf(self.folge_c, ende));
        let stueck = |f: &[(usize, bool)], t: &[(usize, bool)]| t.is_empty() || f.windows(t.len()).any(|w| w == t);
        let (ein_ok, aus_ok) = (stueck(self.folge_a, &l[..i0]), stueck(self.folge_c, &l[i1..]));
        for (name, x) in [
            ("route_sprung", spruenge > 0),
            ("route_anfang_neben_weg", self.kreuzung.0.is_some() && !auf_a),
            ("route_ende_neben_weg", self.kreuzung.1.is_some() && !auf_c),
            ("route_weg_ein_fremd", !ein_ok),
            ("route_weg_aus_fremd", !aus_ok),
        ] {
            if x {
                *z.entry(name).or_insert(0) += 1;
            }
        }
    }

    /// Route suchen und Zeilen anhängen, Zähler in z
    pub fn route(&self, zeilen: &mut Vec<Zeile>, z: &mut HashMap<&'static str, usize>) {
        let leiter = &self.k.netz.leiter;
        let p = self.k.p;
        if self.erw {
            *z.entry("route_feld_erweitert").or_insert(0) += 1;
        }
        let real = |&(kl, hin): &(usize, bool)| (kl < leiter.len()).then(|| leiter[kl].enden(hin));
        let schon = verbunden(self.folge_a, self.folge_c, self.kreuzung, real, |kl| leiter[kl].len);
        if let Some((l, na)) = schon {
            *z.entry("route_schon_verbunden").or_insert(0) += 1;
            self.zeilen(&l, na, na, zeilen, z);
            return;
        }
        let Some(mut l) = suche(leiter, self.n, self.ia, self.ib, self.kj, &self.linie(), p).filter(|x| !x.is_empty()) else {
            *z.entry("route_kein_weg").or_insert(0) += 1;
            zeilen.push(status_zeile(self.v, self.ra, self.rc, "kein_weg", self.erw));
            return;
        };
        // eigenes Stück zwischen dem letzten Leiter des Wegs von A und dem ersten des Wegs von C danach
        let mut i0 = l.iter().rposition(|x| self.folge_a.iter().any(|y| y.0 == x.0)).map(|i| i + 1).unwrap_or(0);
        let mut i1 = (i0..l.len()).find(|&i| self.folge_c.iter().any(|y| y.0 == l[i].0)).unwrap_or(l.len());
        // beginnt oder endet die Route an einem anderen Knoten als der Kreuzung (nur mit --ind_knoten_pol_weg),
        // am Knoten schneiden, an dem sie den Weg von A verlässt bzw. den Weg von C erreicht
        let enden = |&(kl, hin): &(usize, bool)| leiter[kl].enden(hin);
        let (start, ende) = (enden(&l[0]).0, enden(&l[l.len() - 1]).1);
        let versetzt = (self.kreuzung.0.is_some_and(|n| n != start), self.kreuzung.1.is_some_and(|n| n != ende));
        for (name, x) in [("route_anfang_versetzt", versetzt.0), ("route_ende_versetzt", versetzt.1)] {
            if x {
                *z.entry(name).or_insert(0) += 1;
            }
        }
        if versetzt.0 || versetzt.1 {
            let real = |f: &[(usize, bool)]| -> Weg { f.iter().filter(|x| x.0 < leiter.len()).copied().collect() };
            let (fa, fc) = (real(self.folge_a), real(self.folge_c));
            let neu = am_weg_schneiden(&l, (i0, i1), self.kreuzung.0.is_some().then_some(&fa[..]), self.kreuzung.1.is_some().then_some(&fc[..]), enden);
            if neu.0 != l {
                *z.entry("route_neu_geschnitten").or_insert(0) += 1;
            }
            (l, i0, i1) = neu;
        }
        (l, i0, i1) = bis_kreuzung(&l, i0, i1, self.kreuzung, enden);
        self.zeilen(&l, i0, i1, zeilen, z);
    }

    /// Route `l` mit eigenem Stück i0..i1 ausgeben
    fn zeilen(&self, l: &[(usize, bool)], i0: usize, i1: usize, zeilen: &mut Vec<Zeile>, z: &mut HashMap<&'static str, usize>) {
        let leiter = &self.k.netz.leiter;
        let status = if i1 > i0 { "route" } else { "beruehrt" };
        let gegen = l.iter().any(|&(kl, hin)| leiter[kl].gegen(hin));
        let pol = format!("{}/{}", if self.kreuzung.0.is_some() { "weg" } else { "linie" }, if self.kreuzung.1.is_some() { "weg" } else { "linie" });
        *z.entry(if status == "route" { "route_eigen" } else { "route_beruehrt" }).or_insert(0) += 1;
        if gegen {
            *z.entry("route_gegen_einbahn").or_insert(0) += 1;
        }
        if self.kreuzung.0.is_some() && self.kreuzung.1.is_some() {
            *z.entry("route_pole_weg").or_insert(0) += 1;
            if status == "route" {
                *z.entry("route_luecke_geschlossen").or_insert(0) += 1;
            }
        }
        self.anschluss(l, i0, i1, z);
        if l.is_empty() {
            zeilen.push(status_zeile(self.v, self.ra, self.rc, status, self.erw));
        }
        let mut eigen_m = 0.0;
        for (i, &(kl, hin)) in l.iter().enumerate() {
            let lt = &leiter[kl];
            let teil = if i < i0 {
                "weg_ein"
            } else if i < i1 {
                eigen_m += lt.len;
                "route"
            } else {
                "weg_aus"
            };
            zeilen.push(vec![
                Some(self.v.to_string()),
                Some(self.ra.0.to_string()),
                Some(self.ra.1.to_string()),
                Some(self.rc.0.to_string()),
                Some(self.rc.1.to_string()),
                Some((i + 1).to_string()),
                Some(lt.kante.to_string()),
                Some(hin.to_string()),
                Some(lt.form(hin).clone()),
                Some(format!("{:.2}", lt.len)),
                Some(teil.into()),
                Some(status.into()),
                Some(if self.erw { "erweitert" } else { "basis" }.into()),
                Some(pol.clone()),
                Some(lt.gegen(hin).to_string()),
                Some(wkt(&lt.linie(hin))),
            ]);
        }
        *z.entry("route_eigen_m").or_insert(0) += eigen_m.round() as usize;
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Weg A 1-2-3-4, Weg C 5-3-6-7, Schnitte bei 2 und 6: verbunden an 3; mit Stütze auf dem Weg von A nicht, ohne gemeinsamen Knoten nicht
    #[test]
    fn wege_schon_verbunden() {
        let f = |k: &[usize]| -> Vec<(usize, bool)> { k.iter().map(|&k| (k, true)).collect() };
        let e = |x: &(usize, bool)| (x.0 < 1000).then_some((x.0 / 100, x.0 % 100));
        let (a, c) = (f(&[102, 203, 304]), f(&[503, 306, 607]));
        assert_eq!(verbunden(&a, &c, (Some(2), Some(6)), e, |_| 1.0), Some((f(&[203, 306]), 1)));
        assert_eq!(verbunden(&f(&[102, 1203, 304]), &c, (Some(2), Some(6)), e, |_| 1.0), None);
        assert_eq!(verbunden(&a, &f(&[508, 806]), (Some(2), Some(6)), e, |_| 1.0), None);
        assert_eq!(verbunden(&a, &c, (None, Some(6)), e, |_| 1.0), None);
        // gemeinsamer Schnittknoten: nichts dazwischen
        assert_eq!(verbunden(&a, &f(&[802]), (Some(2), Some(2)), e, |_| 1.0), Some((vec![], 0)));
    }

    /// Weg 1-2-3, eigenes Stück 3-4, Weg 4-5-6-7: Schnitt bei 2 und 5
    #[test]
    fn route_endet_am_schnitt() {
        let l: Vec<(usize, bool)> = [102, 203, 304, 405, 506, 607].iter().map(|&k| (k, true)).collect();
        let e = |x: &(usize, bool)| (x.0 / 100, x.0 % 100);
        assert_eq!(bis_kreuzung(&l, 2, 3, (Some(2), Some(5)), e), (l[1..4].to_vec(), 1, 2));
        assert_eq!(bis_kreuzung(&l, 2, 3, (None, Some(9)), e), (l.clone(), 2, 3));
    }

    /// Kreuzung mit zwei Wegen von (0, 0) nach (100, 0): Straße auf der Linie, Radweg 8 m daneben und zurück. Der Rang entscheidet für den
    /// Radweg; liegt er 60 m daneben, für die Straße
    #[test]
    fn rang_gegen_abstand() {
        use clap::Parser;
        let l = |a: usize, b: usize, c: Vec<P2>, f: &str| Leiter { a, b, len: kum(&c).last().copied().unwrap(), c, beide: true, f_hin: f.into(), f_rueck: f.into(), kante: 1, routing: true, schild: [false; 2], nebenweg: false, ohne_zugang: false };
        let p = crate::ind_par(&crate::Args::parse_from(["test", "--schema", "t"]));
        for (y, weg) in [(8.0, vec![(0, true), (2, true), (4, true)]), (60.0, vec![(0, true), (1, true), (4, true)])] {
            let ls = [
                l(0, 2, vec![[0.0, 0.0], [10.0, 0.0]], crate::formen::MISCH),
                l(2, 3, vec![[10.0, 0.0], [90.0, 0.0]], crate::formen::MISCH),
                l(2, 3, vec![[10.0, 0.0], [15.0, y], [85.0, y], [90.0, 0.0]], "Radweg"),
                l(1, 3, vec![[100.0, 0.0], [90.0, 0.0]], crate::formen::MISCH),
                l(3, 1, vec![[90.0, 0.0], [100.0, 0.0]], "Radweg"),
            ];
            let (ia, ib): (Vec<usize>, Vec<usize>) = ls.iter().map(|x| (x.a, x.b)).unzip();
            let r = suche(&ls, 4, &ia, &ib, &[0, 1, 2, 3, 4], &[[0.0, 0.0], [100.0, 0.0]], &p).unwrap();
            assert_eq!(r, weg, "{}", y);
        }
    }

    /// Leiter = Anfang * 100 + Ende (Fahrt a -> b), rückwärts Ende -> Anfang
    fn enden(x: &(usize, bool)) -> (usize, usize) {
        if x.1 { (x.0 / 100, x.0 % 100) } else { (x.0 % 100, x.0 / 100) }
    }
    fn v(l: &[usize]) -> Vec<(usize, bool)> {
        l.iter().map(|&x| (x, true)).collect()
    }

    #[test]
    fn schnitt_an_den_wegen() {
        let (a, c) = (v(&[1011, 1112, 1213]), v(&[2021, 2122, 2223]));
        // Route folgt A bis 11, eigenes Stück 11 -> 30 -> 21, folgt C bis 22
        let r = am_weg_schneiden(&v(&[1011, 1130, 3021, 2122]), (1, 3), Some(&a), Some(&c), enden);
        assert_eq!(r, (v(&[1011, 1130, 3021, 2122]), 1, 3));
        // Senke 21 weiter vorn am Weg von C: Route erreicht C schon bei 22 und liefe 21 -> 22 rückwärts
        let r = am_weg_schneiden(&[(1122, true), (2122, false)], (0, 1), Some(&a), Some(&c), enden);
        assert_eq!(r, (v(&[1122]), 0, 1));
        // Route verlässt den Weg von A und kommt zurück: davor steht der Weg selbst
        let r = am_weg_schneiden(&v(&[1040, 4012, 1221]), (0, 3), Some(&a), Some(&c), enden);
        assert_eq!(r, (v(&[1011, 1112, 1221]), 2, 3));
        // Weg von A liegt am Anfang schon auf dem Weg von C und liefe ihn erst zurück: nur der Weg von C
        let r = am_weg_schneiden(&v(&[2012, 1230, 3022]), (1, 3), Some(&v(&[2012])), Some(&c), enden);
        assert_eq!(r, (v(&[2021, 2122]), 0, 0));
        // Seite A ohne Wegpol: wie bisher
        let r = am_weg_schneiden(&v(&[1040, 4012, 1221]), (0, 3), None, Some(&c), enden);
        assert_eq!(r, (v(&[1040, 4012, 1221]), 0, 3));
    }
}
