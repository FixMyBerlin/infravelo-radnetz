//! Wegsuche: der günstigste Weg durch ein Netz mit harmonischem θ, für Flächen (Kreis), Fenster und Knoten (Weg von Pol 0 nach Pol 1).
//!
//! Kosten eines Leiters in Metern = Länge + m · (Preis der Klasse + Aufpreis neben einem besseren Typ + Mittel d² / 2σ²), m = θ-Fortschritt in
//! RVN-Metern, d = Abstand zur RVN-Linie (geometrie.rs). Preise (--ind_klassen) und Aufpreis (--ind_bonus) in Metern je Meter Fortschritt.
//! Rückschritt kostet |m|.
//! Alternativen dazu in umwege.rs.

use crate::dag::Bogen;
use crate::formen::{rang, FEHLT, MISCH};
use crate::kontext::IndPar;
use crate::netz::Leiter;

pub(crate) struct Zweig<'a> {
    /// θ an a, Zuwachs a -> b
    pub theta: (f64, f64),
    pub len: f64,
    /// None = Stütze, Rahmen
    pub real: Option<&'a Leiter>,
    /// Mittel des quadrierten Abstands (m²) zur RVN-Linie
    pub d2: f64,
}

/// Netz einer Suche. `umfang` = RVN-Meter je θ = 1 (Umlauf bzw. Linie)
pub(crate) struct Feld<'a> {
    pub n: usize,
    pub ia: &'a [usize],
    pub ib: &'a [usize],
    pub z: Vec<Zweig<'a>>,
    pub umfang: f64,
    /// Fläche: Kreuzungen je Leiter a -> b mit dem Strahl vom Profilpunkt und Umlaufzahl des Kreises; None = Weg von Knoten 0 nach 1
    pub kreis: Option<(Vec<i32>, i32)>,
}

/// (Leiter, längs a -> b, Gewicht seines Stücks); Gewicht 1 auf dem besten Weg
pub(crate) type AltWeg = Vec<(usize, bool, f64)>;

impl Feld<'_> {
    fn intervalle(&self) -> usize {
        ((self.umfang / 5.0).round() as usize).max(if self.kreis.is_some() { 8 } else { 1 })
    }

    /// Anfangs- und Endknoten eines Glieds in Fahrtrichtung
    pub(crate) fn enden(&self, (j, ab): (usize, bool)) -> (usize, usize) {
        if ab { (self.ia[j], self.ib[j]) } else { (self.ib[j], self.ia[j]) }
    }

    /// Kreuzungen mit dem Schnitt des Kreises in Fahrtrichtung
    pub(crate) fn kreuz(&self, (j, ab): (usize, bool)) -> i32 {
        self.kreis.as_ref().map_or(0, |k| if ab { k.0[j] } else { -k.0[j] })
    }

    pub(crate) fn posten(&self, p: &IndPar) -> Vec<[Posten; 2]> {
        self.posten_mit(p, p.bonus)
    }

    fn posten_mit(&self, p: &IndPar, bonus: f64) -> Vec<[Posten; 2]> {
        posten(&self.z, self.intervalle(), self.umfang, self.kreis.is_some(), p, bonus)
    }

    fn boegen(&self, p: &IndPar, bonus: f64) -> Vec<Bogen> {
        let k = self.posten_mit(p, bonus);
        let mut b = Vec::with_capacity(2 * k.len());
        for j in (0..self.z.len()).filter(|&j| self.ia[j] != self.ib[j]) {
            let kr = self.kreis.as_ref().map_or(0, |x| x.0[j]);
            b.push(Bogen { von: self.ia[j], nach: self.ib[j], j, kr, ab: true, kosten: k[j][0].iter().sum() });
            b.push(Bogen { von: self.ib[j], nach: self.ia[j], j, kr: -kr, ab: false, kosten: k[j][1].iter().sum() });
        }
        b
    }

    /// gewählter Weg bzw. Kreis (Leiter, längs a -> b) in Fahrtrichtung
    pub fn weg(&self, p: &IndPar) -> Option<Vec<(usize, bool)>> {
        self.weg_mit(p, p.bonus)
    }

    fn weg_mit(&self, p: &IndPar, bonus: f64) -> Option<Vec<(usize, bool)>> {
        let b = self.boegen(p, bonus);
        let w = match &self.kreis {
            Some((_, s_poly)) => crate::dag::kreis(self.n, &b, *s_poly),
            None => crate::dag::weg(self.n, &b, 0, 1),
        }?;
        Some(w.into_iter().map(|i| (b[i].j, b[i].ab)).collect())
    }
}

impl Feld<'_> {
    /// --ind_alt_bonus: dieselbe Suche mit höherem Bonus; wo ein anderer Weg gewinnt, ist er eine Alternative. Gewicht 1 auf dem gewählten Weg,
    /// sonst Bonus der Vorgabe / Bonus, mit dem er gewinnt. Der gewählte Weg zuerst
    pub(crate) fn bonus_alternativen(&self, weg: &[(usize, bool)], p: &IndPar) -> Vec<AltWeg> {
        let auf: std::collections::HashSet<(usize, bool)> = weg.iter().copied().collect();
        let mut aus: Vec<AltWeg> = vec![weg.iter().map(|&(j, ab)| (j, ab, 1.0)).collect()];
        for &b in p.alt_bonus.iter().filter(|&&b| b > p.bonus) {
            if let Some(w) = self.weg_mit(p, b) {
                aus.push(w.into_iter().map(|g| (g.0, g.1, if auf.contains(&g) { 1.0 } else { p.bonus / b })).collect());
            }
        }
        aus
    }

    /// Alternativen zum gewählten Weg, nach --ind_alt_bonus oder als Umwege
    pub(crate) fn alternativen(&self, weg: &[(usize, bool)], p: &IndPar) -> Vec<AltWeg> {
        if p.alt_bonus.is_empty() { self.umweg_alternativen(weg, p.alt_umweg, p.alt_abstand) } else { self.bonus_alternativen(weg, p) }
    }
}

/// Grenzen der kk gleichen θ-Intervalle
pub(crate) struct Stufen {
    g: Vec<f64>,
    kreis: bool,
}

impl Stufen {
    pub(crate) fn neu(kk: usize, kreis: bool) -> Self {
        Stufen { g: (0..=kk).map(|k| k as f64 / kk as f64).collect(), kreis }
    }

    fn zahl(&self) -> usize {
        self.g.len() - 1
    }

    fn index(&self, x: f64) -> usize {
        self.g.partition_point(|&g| g <= x).clamp(1, self.zahl()) - 1
    }

    /// überdeckte Intervalle einer Spanne ab t0 mit Zuwachs d: (Intervall, Anteil an der Spanne)
    pub(crate) fn ueber(&self, t0: f64, d: f64) -> Vec<(usize, f64)> {
        let (lo, hi) = if d >= 0.0 { (t0, t0 + d) } else { (t0 + d, t0) };
        let (lo, hi) = if self.kreis {
            let v = lo.floor();
            (lo - v, (hi - v).min(lo - v + 1.0))
        } else {
            (lo.clamp(0.0, 1.0), hi.clamp(0.0, 1.0))
        };
        if hi - lo <= 1e-12 {
            return vec![(self.index(lo), 1.0)];
        }
        let mut aus = vec![];
        let (mut k, mut um) = (self.index(lo), 0.0);
        loop {
            let (a, b) = (self.g[k] + um, self.g[k + 1] + um);
            let w = b.min(hi) - a.max(lo);
            if w > 1e-12 {
                aus.push((k, w / (hi - lo)));
            }
            if b >= hi - 1e-12 {
                break;
            }
            k += 1;
            if k == self.zahl() {
                if !self.kreis {
                    break;
                }
                (k, um) = (0, um + 1.0);
            }
        }
        if aus.is_empty() {
            aus.push((self.index(lo), 1.0));
        }
        aus
    }
}

/// Wege an der Stütze (--ind_trimm q): je Glied (Fortschritt in RVN-Metern, Länge, real) in Fahrtrichtung, ob es Lücke wird. Neben jedem
/// Stützstück der längste Rand realer Glieder, der samt Stich davor unter q Metern Fortschritt je Meter bleibt, höchstens bis zur nächsten
/// Stütze; der Stich fällt mit weg. Stich = Stützstücke, deren Fortschritt nicht ihrer Länge gleicht.
/// mit_stich false: der Stich zählt nicht mit, nur Glieder, die selbst unter q bleiben
pub(crate) fn trimmen(g: &[(f64, f64, bool)], kreis: bool, q: f64, mit_stich: bool) -> Vec<bool> {
    let n = g.len();
    let mut weg = vec![false; n];
    let schritt = |i: usize, vor: bool| match (i, vor) {
        (i, true) if i + 1 < n => Some(i + 1),
        (_, true) => kreis.then_some(0),
        (0, false) => kreis.then_some(n - 1),
        (i, false) => Some(i - 1),
    };
    let stich = |i: usize| !g[i].2 && (g[i].0 / g[i].1.max(0.01) - 1.0).abs() >= 0.1;
    // Glieder ab i (ohne i), solange ja gilt
    let lauf = |i: usize, vor: bool, ja: &dyn Fn(usize) -> bool| {
        std::iter::successors(schritt(i, vor), |&j| schritt(j, vor)).take(n - 1).take_while(|&j| ja(j)).collect::<Vec<_>>()
    };
    for i in (0..n).filter(|&i| q > 0.0 && !g[i].2) {
        for vor in [true, false] {
            let rand = lauf(i, vor, &|j| g[j].2);
            let davor: Vec<usize> = if stich(i) { [vec![i], lauf(i, !vor, &stich)].concat() } else { vec![] };
            let (mut m, mut l) = davor.iter().filter(|_| mit_stich).fold((0.0, 0.0), |s, &j| (s.0 + g[j].0, s.1 + g[j].1));
            let mut bis = 0;
            for (t, &j) in rand.iter().enumerate() {
                (m, l) = (m + g[j].0, l + g[j].1);
                if m < q * l {
                    bis = t + 1;
                }
            }
            if bis > 0 {
                // ganz bis zur nächsten Stütze: auch deren Stich
                let danach = if bis == rand.len() { lauf(rand[bis - 1], vor, &stich) } else { vec![] };
                davor.iter().chain(&rand[..bis]).chain(&danach).for_each(|&j| weg[j] = true);
            }
        }
    }
    weg
}

/// Läufe weggelassener Glieder als Spannen (θ am Anfang, θ am Ende)
pub(crate) fn spannen(weg: &[bool], theta: impl Fn(usize) -> (f64, f64)) -> Vec<(f64, f64)> {
    let mut aus: Vec<(f64, f64)> = vec![];
    let mut dt = 0.0;
    for i in (0..weg.len()).filter(|&i| weg[i]) {
        let (a, b) = theta(i);
        if i > 0 && weg[i - 1] {
            dt += b - a;
            let l = aus.last_mut().unwrap();
            l.1 = l.0 + dt;
        } else {
            dt = b - a;
            aus.push((a, b));
        }
    }
    aus.retain(|x| x.1 - x.0 > 1e-9);
    aus
}

/// Preis der Klasse (--ind_klassen): Radinfrastruktur, Straße, Weg mit Radzugang, Weg ohne Radzugang (auch Fahrbahn mit use_sidepath),
/// gegen die Einbahn, OSM außerhalb von TILDA routing, Stütze; Verbindungsstück (FEHLT) zwischen Straße und Weg wie im HMM
fn preis(l: &Leiter, hin: bool, k: &[f64; 7]) -> f64 {
    let f = l.form(hin);
    if !l.routing {
        k[5]
    } else if l.gegen(hin) {
        k[4]
    } else if f == FEHLT {
        (k[1] + k[2]) / 2.0
    } else if rang(f) == 1 {
        k[0]
    } else if l.ohne_zugang || l.nebenweg {
        k[3]
    } else if f == MISCH {
        k[1]
    } else {
        k[2]
    }
}

/// Rangstufe wie im HMM: Radinfrastruktur 0, Mischverkehr 1, Verbindungsstück 1,5, Sonstige und Fahrbahn mit use_sidepath oder Radverbot
/// (bicycle = no, dismount, private) 2
fn stufe(l: &Leiter, hin: bool) -> f64 {
    let f = l.form(hin);
    if f == FEHLT {
        1.5
    } else if (l.nebenweg || l.ohne_zugang) && f == MISCH {
        2.0
    } else {
        f64::from(rang(f) - 1)
    }
}

/// mindestens so viel Fortschritt je Meter Länge, damit ein Weg für --ind_bonus als Vergleich zählt
const KAND_Q: f64 = 0.7;

/// --ind_bonus: Anteil jedes Leiters je Richtung, neben dem ein besserer Weg liegt. Besser = kleinere Stufe oder in derselben Stufe Vorrang nach
/// main (formen::besser). Verglichen wird je θ-Intervall mit Wegen aus TILDA routing in erlaubter Richtung, höchstens `bis` Meter vom RVN
/// und mit mindestens KAND_Q Fortschritt je Meter. Ein Aufpreis darauf wirkt wie ein gleich großer Bonus für den besten Typ, bleibt aber positiv
fn geschlagen(z: &[Zweig], ueb: &[Vec<(usize, f64)>], kk: usize, umfang: f64, bis: f64) -> Vec<[f64; 2]> {
    let mut je: Vec<Vec<(f64, &str, bool)>> = vec![vec![]; kk];
    for (x, u) in z.iter().zip(ueb) {
        let hin = x.theta.1 >= 0.0;
        let Some(l) = x.real.filter(|l| l.routing && !l.gegen(hin) && x.d2 <= bis * bis) else { continue };
        if x.theta.1.abs() * umfang < KAND_Q * x.len.max(1e-9) {
            continue;
        }
        let e = (stufe(l, hin), l.form(hin).as_str(), l.schild[usize::from(!hin)]);
        u.iter().filter(|a| !je[a.0].contains(&e)).map(|a| a.0).collect::<Vec<_>>().into_iter().for_each(|k| je[k].push(e));
    }
    z.iter()
        .zip(ueb)
        .map(|(x, u)| {
            [true, false].map(|hin| {
                let ich = x.real.filter(|l| l.routing && !l.gegen(hin)).map(|l| (stufe(l, hin), l.form(hin).as_str(), l.schild[usize::from(!hin)]));
                let da = |k: usize| je[k].iter().any(|c| ich.is_none_or(|i| c.0 < i.0 || c.0 == i.0 && crate::formen::besser((c.1, c.2), (i.1, i.2))));
                let ges: f64 = u.iter().map(|a| a.1).sum();
                if ges > 0.0 { u.iter().filter(|a| da(a.0)).map(|a| a.1).sum::<f64>() / ges } else { 0.0 }
            })
        })
        .collect()
}

/// Kosten eines Leiters in Metern: Länge, Abstand, Klasse, Aufpreis neben einem besseren Typ
pub(crate) type Posten = [f64; 4];

/// Posten je Leiter a -> b und b -> a
fn posten(z: &[Zweig], kk: usize, umfang: f64, kreis: bool, p: &IndPar, bonus: f64) -> Vec<[Posten; 2]> {
    let st = Stufen::neu(kk, kreis);
    let meter = |x: &Zweig| x.theta.1.abs() * umfang;
    let ueb: Vec<Vec<(usize, f64)>> = z.iter().map(|x| st.ueber(x.theta.0, x.theta.1).into_iter().map(|(k, w)| (k, w * meter(x))).collect()).collect();
    let schlechter = if bonus > 0.0 { geschlagen(z, &ueb, kk, umfang, p.bonus_bis) } else { vec![[0.0; 2]; z.len()] };
    z.iter()
        .zip(&schlechter)
        .map(|(x, s)| {
            [true, false].map(|hin| {
                let klasse = x.real.map_or(p.klassen[6], |l| preis(l, hin, &p.klassen));
                let abstand = if x.real.is_some() { x.d2 / (2.0 * p.geo_sigma * p.geo_sigma) } else { 0.0 };
                let m = if x.real.is_none() && p.stuetze_laenge { x.len.max(meter(x)) } else { meter(x) };
                [x.len, m * abstand, m * klasse, m * bonus * s[usize::from(!hin)]]
            })
        })
        .collect()
}

/// kleinstes Gewicht einer Alternative gegen den besten Weg auf ihrem Stück
pub(crate) const ALT_MIN: f64 = 0.05;

#[cfg(test)]
mod tests {
    use super::*;
    use crate::formen::{BUS, GESCH};

    use clap::Parser;

    fn kosten(z: &[Zweig], kk: usize, umfang: f64, kreis: bool, p: &IndPar) -> Vec<[f64; 2]> {
        posten(z, kk, umfang, kreis, p, p.bonus).iter().map(|x| x.map(|k| k.iter().sum())).collect()
    }

    fn par(a: &[&str]) -> IndPar {
        crate::ind_par(&crate::Args::parse_from([&["test", "--schema", "t"], a].concat()))
    }

    fn z(d: f64, len: f64) -> Zweig<'static> {
        Zweig { theta: (0.0, d), len, real: None, d2: 0.0 }
    }

    fn leiter(f: &str, beide: bool) -> Leiter {
        Leiter { a: 0, b: 0, c: vec![], len: 0.0, beide, f_hin: f.into(), f_rueck: f.into(), kante: 1, routing: true, schild: [false; 2], nebenweg: false, ohne_zugang: false }
    }

    /// Radweg mit Umweg gegen Straße über 100 m: 1 je m Mischverkehr, also bis 100 m Umweg der Radweg
    #[test]
    fn umweg_gegen_form() {
        let (rad, misch) = (leiter("Radweg", true), leiter(crate::formen::MISCH, true));
        for (len, soll) in [(199.0, 0), (201.0, 1)] {
            let z = vec![Zweig { real: Some(&rad), ..z(1.0, len) }, Zweig { real: Some(&misch), ..z(1.0, 100.0) }];
            assert_eq!(Feld { n: 2, ia: &[0, 0], ib: &[1, 1], z, umfang: 100.0, kreis: None }.weg(&par(&["--ind_bonus", "0"])), Some(vec![(soll, true)]));
        }
    }

    /// Bonus 0,5 bis 40 m, 100 m RVN: Radweg in 32 m (100 + 227,6) schlägt die Fahrbahn in 22 m (100 + 100 + 107,6 + 50) nur mit Bonus;
    /// Busspur neben Geschütztem zahlt 50, der Geschützte nicht, jenseits der Grenze keiner
    #[test]
    fn bonus_von_hand() {
        let (rad, misch, bus, gesch) = (leiter("Radweg", true), leiter(MISCH, true), leiter(BUS, true), leiter(GESCH, true));
        let r = |l, d: f64| Zweig { real: Some(l), d2: d * d, ..z(1.0, 100.0) };
        let k = |z: &[Zweig], b: &str| kosten(z, 20, 100.0, false, &par(&["--ind_bonus", b, "--ind_bonus_bis", "40"])).iter().map(|k| k[0]).collect::<Vec<f64>>();
        let (o, m) = (k(&[r(&rad, 32.0), r(&misch, 22.0)], "0"), k(&[r(&rad, 32.0), r(&misch, 22.0)], "0.5"));
        assert!(o[0] > o[1] && m[0] < m[1] && m[0] == o[0] && (m[1] - o[1] - 50.0).abs() < 1e-6, "{o:?} {m:?}");
        let (o, m) = (k(&[r(&bus, 0.0), r(&gesch, 10.0)], "0"), k(&[r(&bus, 0.0), r(&gesch, 10.0)], "0.5"));
        assert!((m[0] - o[0] - 50.0).abs() < 1e-6 && m[1] == o[1], "{o:?} {m:?}");
        assert_eq!(k(&[r(&bus, 0.0), r(&gesch, 41.0)], "0"), k(&[r(&bus, 0.0), r(&gesch, 41.0)], "0.5"));
    }

    #[test]
    fn klassen_von_hand() {
        let k = ["--ind_klassen", "0,1,1.5,3,4,5,7", "--ind_bonus", "0"];
        let w = || leiter("Sonstige Wege", true);
        let faelle = [
            (Leiter { ohne_zugang: true, ..leiter("Radweg", true) }, 0.0),
            (leiter(FEHLT, true), 1.25),
            (leiter(MISCH, true), 1.0),
            (w(), 1.5),
            (Leiter { ohne_zugang: true, ..w() }, 3.0),
            (Leiter { nebenweg: true, ..leiter(MISCH, true) }, 3.0),
            (Leiter { routing: false, ..w() }, 5.0),
        ];
        for (l, soll) in &faelle {
            let x = kosten(&[Zweig { real: Some(l), ..z(1.0, 100.0) }, z(1.0, 100.0)], 20, 100.0, false, &par(&k));
            assert!((x[0][0] - 100.0 * (1.0 + soll)).abs() < 1e-6 && (x[1][0] - 800.0).abs() < 1e-6, "{soll} {x:?}");
        }
        let e = leiter(MISCH, false);
        let x = kosten(&[Zweig { real: Some(&e), ..z(1.0, 100.0) }], 20, 100.0, false, &par(&k));
        assert!((x[0][0] - 200.0).abs() < 1e-6 && (x[0][1] - 500.0).abs() < 1e-6, "{x:?}");
    }

    /// Stütze 10 m längs, 10 m Quersprung, 10 m über eine Ecke mit 30 m Fortschritt: nach Fortschritt 50, 10, 130, mit --ind_stuetze_laenge
    /// 50, 50, 130 (die Ecke wird nicht billiger); ein Radweg quer bleibt bei seiner Länge
    #[test]
    fn sprung_nach_laenge() {
        let rad = leiter("Radweg", true);
        for (an, soll) in [("false", [50.0, 10.0, 130.0, 10.0]), ("true", [50.0, 50.0, 130.0, 10.0])] {
            let p = par(&["--ind_bonus", "0", "--ind_stuetze_laenge", an]);
            let x = kosten(&[z(0.1, 10.0), z(0.0, 10.0), z(0.3, 10.0), Zweig { real: Some(&rad), ..z(0.0, 10.0) }], 20, 100.0, false, &p);
            assert!((0..4).all(|i| (x[i][0] - soll[i]).abs() < 1e-6), "{x:?}");
        }
    }

    /// RVN 17: Richtung 1 Stütze, Stich 47 m für 19 m, Parallelstraße 51 m für 53 m: (19 + 53) / (47 + 51) = 0,73, unter 0,75 fällt sie mit
    /// dem Stich weg. Richtung 0: Gehweg 100 m effizient, 10 m für 5 m an der Stütze: 105 / 110 bleibt, nur der letzte Teil fällt weg
    #[test]
    fn rand_an_der_stuetze() {
        let g = [(10.0, 10.0, false), (19.0, 47.0, false), (53.0, 51.0, true)];
        assert_eq!(trimmen(&g, false, 0.75, true), [false, true, true]);
        assert_eq!(trimmen(&g, false, 0.7, true), [false; 3]);
        // ohne den Stich bleibt die Parallelstraße, sie kommt selbst voran
        assert_eq!(trimmen(&g, false, 0.75, false), [false; 3]);
        let g = [(100.0, 100.0, true), (5.0, 10.0, true), (9.0, 9.0, false)];
        assert_eq!(trimmen(&g, false, 0.6, false), [false, true, false]);
        assert_eq!(trimmen(&g, false, 0.6, true), [false, true, false]);
        // im Kreis grenzt das erste Glied an die Stütze am Ende
        let g = [(5.0, 10.0, true), (100.0, 100.0, true), (9.0, 9.0, false)];
        assert_eq!((trimmen(&g, true, 0.6, true), trimmen(&g, false, 0.6, true)), (vec![true, false, false], vec![false; 3]));
        // rückwärts laufender Stich: eine Spanne vom Anfang bis zum Ende
        let t = [(0.1, 0.2), (0.2, 0.15), (0.15, 0.4)];
        let s = spannen(&[true; 3], |i| t[i]);
        assert!(s.len() == 1 && (s[0].0 - 0.1).abs() + (s[0].1 - 0.4).abs() < 1e-9);
    }

    /// Intervalle im Kreis über die Naht: 0,9 bis 1,1 von 10 Intervallen
    #[test]
    fn stufen_ueber_die_naht() {
        let u = Stufen::neu(10, true).ueber(0.9, 0.2);
        assert_eq!(u.iter().map(|x| x.0).collect::<Vec<_>>(), vec![9, 0]);
        assert!(u.iter().all(|x| (x.1 - 0.5).abs() < 1e-9));
    }

    /// Busspur 100 m auf der Linie, daneben Geschützter 100 m, 25 m entfernt (d² / 450 = 1,39): gewinnt erst mit Bonus über 1,39
    #[test]
    fn alternative_mit_hoeherem_bonus() {
        let (bus, ge) = (leiter(BUS, true), leiter(GESCH, true));
        let z = || vec![Zweig { theta: (0.0, 1.0), len: 100.0, real: Some(&bus), d2: 0.0 }, Zweig { theta: (0.0, 1.0), len: 100.0, real: Some(&ge), d2: 625.0 }];
        let f = Feld { n: 2, ia: &[0, 0], ib: &[1, 1], z: z(), umfang: 100.0, kreis: None };
        let p = par(&["--ind_alt_bonus", "1.25,2"]);
        let w = f.weg(&p).unwrap();
        assert_eq!(w, vec![(0, true)]);
        assert_eq!(f.alternativen(&w, &p), vec![vec![(0, true, 1.0)], vec![(0, true, 1.0)], vec![(1, true, 0.5)]]);
    }
}
