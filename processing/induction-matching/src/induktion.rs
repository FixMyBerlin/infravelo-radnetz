//! Flächen-Induktion (`--induktion`): je Fläche der RVN-Einbettung ein gleichmäßig verteilter Fluss, Strom im Band
//! um den Flächenrand auf dem Routinggraph, Lesart je RVN-Richtung (Fläche rechts der Richtung).
//!
//! - Knoten: Union-Find der Linienenden über die gewählten Verbindungen (`<topo>.lokal_topo` mit feld; Ende von A und
//!   Anfang von B), zusätzlich Enden <= `schnapp` m (Geometrie).
//! - Einbettung: Winkelordnung der ausgehenden Halbkanten je Knoten (Richtung 10 m in die Linie); Fläche rechts einer
//!   Halbkante: am Kopfknoten die gegen den Uhrzeigersinn nächste Halbkante nach der Gegenkante. Keine Planarität
//!   nötig: der Umlauf zerlegt alle Halbkanten; Überlappungen über die Windungszahl.
//! - Antrieb: Flussdichte = Windungszahl w des Umlaufs (im Uhrzeigersinn umlaufene Flächen w = -1). Eichung
//!   A_x = -S(x, y), A_y = 0 mit S(x, y) = Σ_c s_c·min(y, y_c) über die Schnitte c der Senkrechten bei x mit dem Umlauf
//!   (s_c = +1 für Randstücke nach -x, -1 nach +x); rot A = w. EMK eines Leiters = ∫ A_x dx (Abtastung).
//! - Netz: ganze Routingkanten als Leiter; in beide Richtungen befahrbar = ein freier Leiter (Widerstand je
//!   Stromrichtung), Einbahn = Diode (Gegenrichtung ×diode). Widerstand Länge·sqrt(faktor) (+ Wechselstrafe).
//! - Lösung je Fläche auf dem Band (Abstand <= band zum Umlauf), dünne Cholesky (faer), Diodeniteration; parallel.
//! - Lesart: dominanter Umlauf (Widest Path durch den stärksten Leiter), Zuordnung der Leiter zu den Halbkanten der
//!   Fläche (je Abtastpunkt nächste Halbkantenlinie mit Station 0..L, quer <= band, längs gerichtet; Mehrheit),
//!   Eckstücke abgeschnitten; Form je Richtung nach der v7-Bin-Regel (5-m-Bins, Rang, dann Abstand; GESCH vor BUS).

use crate::db;
use crate::geo::{hyp, kum, wkt_linie, P2};
use faer::linalg::solvers::Solve;
use faer::sparse::{SparseColMat, Triplet};
use faer::{Mat, Side};
use rayon::prelude::*;
use std::collections::{BinaryHeap, HashMap, HashSet};
use std::time::Instant;

pub struct IndPar {
    pub topo: String,
    pub band: f64,
    pub diode: f64,
    pub wechsel_m: f64,
    pub schnapp: f64,
    pub flag_q: f64,
    pub schritt: f64,
    pub lesart_gierig: bool,
    pub lesart_kosten: bool,
    /// Lesart je Richtung aus dem erhaltenen Flächenstrom (--ind_lesart fluss, Schritt 49)
    pub lesart_fluss: bool,
    /// Leitwert aus dem Kern der Flächenschleife statt Beleg (Schritt 50): σ in m (0 = aus), Parabel 1 - d²/(9σ²)
    pub kern_sigma: f64,
    /// Kerngewicht nur für Kanten mit routing_id
    pub kern_nur_rid: bool,
    /// Flussgebiet der Fläche endet hinter dem Straßenkorridor (äußerste Anlage + 1 m) statt an der RVN-Linie (Schritt 51)
    pub fluss_innen: bool,
    /// Schritt 58: Kern im Halbstreifen der Fläche flach (voll), außerhalb ab dem Streifenrand
    pub kern_streifen: bool,
    /// Vergleichsbasis HMM/Viterbi von main (element_nr, ri, fuehr); leer = kein Vergleich
    pub hmm_tab: String,
    /// Schritt 61: gemeinsame Wahl der Alternativen je Fläche (Strafe je Übergang ohne gemeinsame Stromschleife, 0 = aus)
    pub topo_gemeinsam: f64,
    /// Sackgassen-Halbkanten (Brücken) nicht im Flächenpolygon/Band/Stützleitern (Schritt 52; nur mit eigener Brückenlösung)
    pub ohne_sackgassen: bool,
    pub schnitt_m: bool,
    /// Schritt 57: topologischer Schnitt (Mittelachsen-Sektoren, Kreise mit Umlaufzahl 1, Alternativen)
    pub schnitt_topo: bool,
    pub topo_n: usize,
    pub topo_rest: f64,
    /// Schritt 62: Dreierfenster mit Sammelschienen statt Flächenlesart
    pub fenster3: bool,
    pub fenster_bus: f64,
    /// Schritt 62b: Dreierfenster mit induzierter Spannung längs der Linie, Schienen nur als Rückleiter
    pub fenster_emk: bool,
    /// Schritt 62c: Sammelschienen nach Station längs der Fensterlinie statt Radius um den Knotenpunkt
    pub fenster_station: bool,
    /// Schritt 62d: Richtung aus ihren zwei Fenstern an der Schnittfläche in der Mitte geklebt
    pub fenster_kleben: bool,
    /// Schritt 62e: ohne gemeinsamen Übergangsleiter an einem beliebigen gemeinsamen Knoten kleben
    pub fenster_treff: bool,
    /// Schritt 62f: nicht geklebte Richtungen über das vereinigte Fenster (Grenzwert der Schwarz-Iteration)
    pub fenster_schwarz: bool,
    /// Schritt 62g: Fensterfelder je Fläche gemischt (Gewicht sin² längs des Fensters), Weg aus dem gemischten Feld
    pub fenster_blend: bool,
    pub fenster_k: usize,
    /// Schritt 62h: gemischtes Feld je Fläche quellenfrei projizieren (Helmholtz-Hodge)
    pub fenster_proj: bool,
    /// Schritt 62i: Mischfeld je Fläche mit dem topologischen Schnitt lesen
    pub fenster_topo: bool,
    /// Schritt 62j: Fenster über Abschnitte von Knotenpunkt zu Knotenpunkt (Grad != 2)
    pub fenster_knoten: bool,
    pub fenster_max_m: f64,
    /// Schritt 62k: Abschnitte, Rückfall auf die Kantenfenster je Richtung
    pub fenster_rueckfall_kanten: bool,
    /// Schritt 63: Knotenring auf den gewählten Wegen
    pub knoten_ring: bool,
    pub ring_schiene_m: f64,
    /// Schritt 64: ein Feld je Fläche aus den Abschnittsfenstern, breiteste Wege
    pub feld_flaeche: bool,
    /// Schritt 65: Lückensuche mit dem weichen Feld (Durchgang 1) / Lücken aus Schema herausschneiden (Durchgang 2)
    pub luecken_finden: bool,
    pub luecken_aus: String,
    /// Schritt 64d: globale Lesart je Feld (ein Weg für alle Richtungen, kein Rückfall)
    pub feld_global: bool,
    /// Schritt 64e: geschichtete Wegsuche je Feld
    pub feld_schichten: bool,
    /// Schritt 64g: Korrektur der Flächenfelder je ganzes Feld mit isoliertem Rand
    pub feld_proj_ganz: bool,
    /// Schritt 64h: Flächenfelder aus geklebten Knotenpotentialen statt Strömen
    pub feld_spannung: bool,
    /// Schritt 64i: Flächenfelder aus Quartett-Fenstern (je Abschnitt ganz aus seinem Fenster über drei Abschnitte)
    pub feld_quartett: bool,
    /// Schritt 66: Netz in Einbahn-Spuren mit eigenen Knoten und Abbiegeverbindungen
    pub spuren: bool,
    pub spur_abbiegen: f64,
    /// Schritt 66b: Stummel (Brücken im Graphensinn) in der Fläche lesen statt getrennt (Linie/Schleife)
    pub spuren_stummel: bool,
    /// Schritt 67: Flächen nach Stummelzahl, Stummel und Stücke zwischen Stummelfüßen als Fenster, sonst Induktion
    pub stummel_teile: bool,
    /// Schritt 68: Wegwahl in der Zerlegung: 0 günstigster (Länge/Strom), 1 wahrscheinlichster (−ln Anteil), 2 stärkster Strom
    pub pfad_wahl: u8,
    /// Schritt 68b: Label-geführter Weg (Alternative passend zur Form aus dem Strom)
    pub pfad_label: bool,
    /// Schritt 68c: ohne passende Alternative Weg über die Leiter der Richtung mit Vorrang der Zielform suchen
    pub pfad_suche: bool,
    /// Schritt 69: Knotenmodus 0 Ring, 1 Mehrtor (Paarfeld je Abbiegen), 2 Randströme (ein Feld je Knotenpunkt), 3 Mehrtor + Überlagerung
    pub knoten_modus: u8,
    /// Schritt 70: Vergleich ohne Elektrik – k kürzeste Wege statt Lösung; Einzelabschnitte als Rahmen; Labels aus Alternativen
    pub kuerzeste: bool,
    pub abschnitt_einzeln: bool,
    pub alt_label: bool,
    /// Schritt 75: weiches Feld der Lückensuche ohne Kernbonus (nur Grundleitwert je Klasse)
    pub luecken_ohne_kern: bool,
    /// Schritt 78: Stummel ohne Fläche lösen; Stücke von Spitze zu Spitze, am Fuß feste Schiene = Flächenweg bis x m
    pub stummel_schiene: bool,
    pub stummel_schiene_m: f64,
    /// Schritt 76: weiches Feld der Lückensuche je Abschnitt (über Knoten mit zwei Linienenden verkettet) statt je Kante
    pub luecken_abschnitt: bool,
    /// Schritt 77: weiches Feld je Paar aufeinanderfolgender Abschnitte (über einen Knotenpunkt), Lücke wenn ein Paar nicht trägt
    pub luecken_paare: bool,
    /// Schritt 57: Richtungen ohne Stück aus einem Kreis lesen wie bisher (Zellen)
    pub topo_rueckfall: bool,
    pub schnitt_r: f64,
    pub kopplung_global: bool,
    pub durchschlag: bool,
    pub ds_max: f64,
    pub ds_umweg: f64,
    pub ds_f0: f64,
    pub ds_a: f64,
    pub ds_log: bool,
    pub ds_d0: f64,
    pub ds_r: f64,
    pub stuetz: f64,
    /// Außenfläche in Stücke von etwa x m Rand teilen (Rahmen um das Netz; 0 = aus)
    pub aussen_m: f64,
    /// Rahmenabstand (m) um die Netz-Hülle
    pub rahmen_m: f64,
    /// Brücken/Sackgassen (Gegenkante in derselben Fläche) über Linienfluss mit Fahrstreifen lesen
    pub linie: bool,
    /// Leitwert-Prior: "keine" (sqrt(faktor)), "typ" (Typfaktor je Form), "beleg" (Emissionsbeleg), "beide"
    pub prior: String,
    pub beleg_beta: f64,
    /// σ des Linienflusses (Brücken)
    pub linie_sigma: f64,
    /// Leitwert wie das Abschnittsfeld des Standards: (1 + β·Beleg/m)/m, Zusatzwege service ×1.5, Treppe/Baustelle ×3,
    /// gesperrt ×30 (statt Länge·sqrt(faktor))
    pub leitwert_std: bool,
    /// Lesart wie der Standard: je Halbkante und 5-m-Bin Vorwärtsstrom je Form über alle Leiter, Sieger nach v7-Regel
    /// unter den Formen mit >= weich_min des Vorwärtsstroms (Rang, dann Strom)
    pub lesart_strom: bool,
    pub weich_min: f64,
    /// --induktion_feld: nur Vorwärtsstrom in erlaubter Richtung weitergeben (keine Einbahn-Gegenrichtung)
    pub feld_regelkonform: bool,
    /// Flussstreifen längs jeder RVN-Linie (Straßenbreite je 5-m-Bin), Dichte λ relativ zur Flächendichte (0 = aus)
    pub streifen: f64,
    /// Brücken/Sackgassen wie Flächen: Fluss im Streifen um das Hin-und-zurück (Straßenbreite + 3 m), beide Richtungen
    /// gemeinsam gelöst, keine Seitenregel, keine Spuraufteilung (statt Linienfluss)
    pub bruecke_flaeche: bool,
    /// in Brücken-Teilflächen Zweirichtungskanten als zwei versetzte gerichtete Leiter
    pub bruecke_spuren: bool,
    /// Brücken-Teilflächen: feste Streifenbreite (m; 0 = Straßenbreite + 3 m)
    pub bruecke_breite: f64,
    /// Widerstandsfaktor für Verbindungs-/Fußwege (Keine, Sonstige Wege) im Standard-Leitwert (1 = aus)
    pub fuss_fak: f64,
    /// Widerstandsfaktor Straße (Misch) und übrige Formen (Fußwege, untypisiert) gegen Radinfra 1.0 (1 = aus)
    pub strasse_fak: f64,
    /// kurze Verbindungsstücke (< 30 m) zwischen zwei Radinfra-Knoten mit Radinfra-Widerstand
    pub kreuzung_rad: bool,
    /// weiches Querprofil im Leitwert: Abklinglänge (m, 0 = aus) und Gewinn
    pub quer_l: f64,
    pub quer_beta: f64,
    /// Sackgassen/Brücken über virtuelle Schleifen statt Linienfluss; Breite des Flussgebiets jenseits des Straßenrands
    pub schleife: bool,
    pub schleife_breite: f64,
    /// Belegtabelle (kante, vor, rvn_id, ri, bel); leer = abgleich_hbk1.kandidat
    pub beleg_tabelle: String,
    /// Stücke ohne routing_id (vom HMM nie beobachtet) bis zu dieser Länge erben Belegdichte (0 = aus)
    pub beleg_erben_m: f64,
    /// Abstandsverbindungen über Löcher längs RVN-Linien (nur im Löser, Form #luecke)
    pub radius_m: f64,
    pub lon: f64,
    pub lat: f64,
}

const RAD: [&str; 12] = [
    "Radfahrstreifen",
    "Radfahrstreifen mit Linienverkehr frei (Z237 mit Z1026-32)",
    "Bussonderfahrstreifen mit Radverkehr frei (Z245 mit Z1022\u{2010}10)",
    "Geschützter Radfahrstreifen",
    "Schutzstreifen",
    "Fahrradstraße /-zone (Z 244)",
    "Radweg",
    "Gemeinsamer Geh- und Radweg mit Z240",
    "Gehweg mit Zusatzzeichen \"Radverkehr frei\" (Z239 mit Z1022-10)",
    "Fußgängerzone \"Radverkehr frei\" (Z242 mit Z1022-10)",
    "Kreuzungsweg",
    "[TODO] Klärung notwendig",
];
const GESCH: &str = "Geschützter Radfahrstreifen";
const BUS: &str = "Bussonderfahrstreifen mit Radverkehr frei (Z245 mit Z1022\u{2010}10)";
const MISCH: &str = "Mischverkehr mit motorisiertem Verkehr";
const KREUZ: &str = "Kreuzungsweg";
const KEINE: &str = "Keine Radinfrastruktur vorhanden";

fn rang(f: &str) -> i32 {
    if RAD.contains(&f) {
        1
    } else if f == MISCH {
        2
    } else {
        3
    }
}

struct RLinie {
    rid: i64,
    enr: String,
    einbahn: bool,
    c: Vec<P2>,
}

/// Teilstück einer Linie zwischen den Stationen s0 < s1
fn teil_linie(c: &[P2], cm: &[f64], s0: f64, s1: f64) -> Vec<P2> {
    let at = |s: f64| -> P2 {
        let s = s.clamp(0.0, *cm.last().unwrap());
        let mut i = 0;
        while i + 1 < cm.len() && cm[i + 1] < s {
            i += 1;
        }
        if i + 1 >= c.len() {
            return *c.last().unwrap();
        }
        let l = (cm[i + 1] - cm[i]).max(1e-12);
        let t = ((s - cm[i]) / l).clamp(0.0, 1.0);
        [c[i][0] + t * (c[i + 1][0] - c[i][0]), c[i][1] + t * (c[i + 1][1] - c[i][1])]
    };
    let mut out = vec![at(s0)];
    for i in 0..c.len() {
        if cm[i] > s0 && cm[i] < s1 {
            out.push(c[i]);
        }
    }
    out.push(at(s1));
    out
}

struct Uf(Vec<usize>);
impl Uf {
    fn f(&mut self, mut x: usize) -> usize {
        while self.0[x] != x {
            self.0[x] = self.0[self.0[x]];
            x = self.0[x];
        }
        x
    }
    fn u(&mut self, a: usize, b: usize) {
        let (ra, rb) = (self.f(a), self.f(b));
        if ra != rb {
            self.0[ra] = rb;
        }
    }
}

/// Projektion: (Station, Abstand, Tangente) mit Verlängerung an den Enden
fn proj(p: P2, poly: &[P2], cum: &[f64]) -> (f64, f64, P2) {
    let ns = poly.len() - 1;
    let (mut bd, mut bk, mut bt, mut btc, mut bl) = (f64::INFINITY, 0usize, 0.0, 0.0, 1.0);
    for k in 0..ns {
        let (ax, ay) = (poly[k][0], poly[k][1]);
        let (abx, aby) = (poly[k + 1][0] - ax, poly[k + 1][1] - ay);
        let l2 = (abx * abx + aby * aby).max(1e-12);
        let t = ((p[0] - ax) * abx + (p[1] - ay) * aby) / l2;
        let tc = t.clamp(0.0, 1.0);
        let d = (p[0] - ax - tc * abx).hypot(p[1] - ay - tc * aby);
        if d < bd {
            bd = d;
            bk = k;
            bt = t;
            btc = tc;
            bl = l2.sqrt();
        }
    }
    let mut tt = btc;
    if (bk == 0 && bt < 0.0) || (bk == ns - 1 && bt > 1.0) {
        tt = bt;
    }
    let tv = [(poly[bk + 1][0] - poly[bk][0]) / bl, (poly[bk + 1][1] - poly[bk][1]) / bl];
    (cum[bk] + tt * bl, bd, tv)
}

/// Abtastung einer Linie in Stücke <= h: (Mittelpunkt, Vektor)
fn abtasten(c: &[P2], h: f64) -> Vec<(P2, P2)> {
    let mut out = vec![];
    for w in c.windows(2) {
        let l = hyp(w[0], w[1]);
        if l < 1e-9 {
            continue;
        }
        let n = ((l / h).ceil() as usize).max(1);
        let d = [(w[1][0] - w[0][0]) / n as f64, (w[1][1] - w[0][1]) / n as f64];
        for i in 0..n {
            let f = i as f64 + 0.5;
            out.push(([w[0][0] + f * d[0], w[0][1] + f * d[1]], d));
        }
    }
    out
}

fn wkt(c: &[P2]) -> String {
    let p: Vec<String> = c.iter().map(|q| format!("{:.2} {:.2}", q[0], q[1])).collect();
    format!("SRID=25833;LINESTRING({})", p.join(","))
}

/// Punkt im Polygon (Strahl nach +x, gerade/ungerade)
fn in_poly(q: P2, poly: &[P2]) -> bool {
    let mut innen = false;
    for w in poly.windows(2) {
        let (a, b) = (w[0], w[1]);
        if (a[1] > q[1]) != (b[1] > q[1]) && q[0] < a[0] + (q[1] - a[1]) / (b[1] - a[1]) * (b[0] - a[0]) {
            innen = !innen;
        }
    }
    innen
}

fn dist_seg(p: P2, a: P2, b: P2) -> f64 {
    let (abx, aby) = (b[0] - a[0], b[1] - a[1]);
    let l2 = (abx * abx + aby * aby).max(1e-12);
    let t = (((p[0] - a[0]) * abx + (p[1] - a[1]) * aby) / l2).clamp(0.0, 1.0);
    (p[0] - a[0] - t * abx).hypot(p[1] - a[1] - t * aby)
}

/// Leiter: Routingkante; a -> b ist die erlaubte (bzw. Geometrie-)Richtung
struct Leiter {
    kante: i64,
    a: usize,
    b: usize,
    c: Vec<P2>,
    len: f64,
    r_hin: f64,
    /// Widerstand der Gegenrichtung (None = Diode)
    r_rueck: Option<f64>,
    f_hin: String,
    f_rueck: String,
    /// a -> b entspricht der Geometrierichtung der Routingkante
    laengs: bool,
}

/// Typfaktor je Führungsform (wie --feld_typfaktor): GESCH 1.0, BUS 1.05, Radinfra 1.1, Misch 1.3, sonst 1.6
fn typfaktor(f: &str) -> f64 {
    if f == GESCH {
        1.0
    } else if f == BUS {
        1.05
    } else if RAD.contains(&f) {
        1.1
    } else if f == MISCH {
        1.3
    } else if f.starts_with('#') {
        1.0
    } else {
        1.6
    }
}

/// Projektion mit signiertem Querabstand (links positiv)
fn proj_s(p: P2, poly: &[P2], cum: &[f64]) -> (f64, f64, P2) {
    let (s, d, t) = proj(p, poly, cum);
    // Seite über das nächste Segment
    let mut bk = 0usize;
    let mut bd = f64::INFINITY;
    for k in 0..poly.len() - 1 {
        let dd = dist_seg(p, poly[k], poly[k + 1]);
        if dd < bd {
            bd = dd;
            bk = k;
        }
    }
    let cr = t[0] * (p[1] - poly[bk][1]) - t[1] * (p[0] - poly[bk][0]);
    (s, if cr >= 0.0 { d } else { -d }, t)
}

fn versatz_rechts(c: &[P2], off: f64) -> Vec<P2> {
    let mut out = vec![];
    for w in c.windows(2) {
        let l = hyp(w[0], w[1]);
        if l < 1e-9 {
            continue;
        }
        let r = [(w[1][1] - w[0][1]) / l, -(w[1][0] - w[0][0]) / l];
        out.push([w[0][0] + off * r[0], w[0][1] + off * r[1]]);
        out.push([w[1][0] + off * r[0], w[1][1] + off * r[1]]);
    }
    if out.is_empty() {
        out = c.to_vec();
    }
    out
}

/// S(x, y) = Σ_c s_c·min(y, y_c) über die Schnitte der Senkrechten bei x mit dem geschlossenen Polygon (Eichung
/// A_x = -S, rot A = Windungszahl); für kleine Polygone ohne Index
fn s_poly(q: P2, poly: &[P2], bb: &[f64; 4]) -> f64 {
    if q[0] < bb[0] || q[0] >= bb[2] || q[1] < bb[1] {
        return 0.0;
    }
    let mut s = 0.0;
    for w in poly.windows(2) {
        let (a, b) = (w[0], w[1]);
        if (b[0] - a[0]).abs() < 1e-12 {
            continue;
        }
        let (x0, x1) = (a[0].min(b[0]), a[0].max(b[0]));
        if q[0] < x0 || q[0] >= x1 {
            continue;
        }
        let t = (q[0] - a[0]) / (b[0] - a[0]);
        let yc = a[1] + t * (b[1] - a[1]);
        s += if b[0] < a[0] { 1.0 } else { -1.0 } * q[1].min(yc);
    }
    s
}

/// Knotenanalyse mit Serien-EMK und Dioden: I_j = g_j (V_a - V_b + eps_j); g je Stromrichtung (g_hin, g_rueck)
/// Schritt 70: k kürzeste Wege 0 -> 1 (Kosten 1/Leitwert je Richtung, Strafverfahren ×2 je Wiederholung), gewichtet
/// w ∝ exp(−10·(c/c0 − 1)), als "Fluss" (Summe 1) auf den Zweigen; Zweig m0 = Quelle (1 -> 0) trägt 1.
fn kuerzeste_fluss(n: usize, ia: &[usize], ib: &[usize], gh: &[f64], gr: &[f64], m0: usize, k: usize) -> Vec<f64> {
    let mut adj: Vec<Vec<(usize, usize, bool)>> = vec![vec![]; n];
    for j in 0..m0 {
        if ia[j] == ib[j] {
            continue;
        }
        adj[ia[j]].push((ib[j], j, true));
        adj[ib[j]].push((ia[j], j, false));
    }
    let kost = |j: usize, hin: bool| if hin { 1.0 / gh[j].max(1e-300) } else { 1.0 / gr[j].max(1e-300) };
    let mut fak = vec![1.0f64; m0];
    let mut strom = vec![0.0f64; ia.len()];
    let mut wege: Vec<(f64, Vec<(usize, bool)>)> = vec![];
    for _ in 0..k {
        let mut dist = vec![f64::INFINITY; n];
        let mut vor = vec![(usize::MAX, usize::MAX, true); n];
        let mut hp = BinaryHeap::new();
        dist[0] = 0.0;
        hp.push(Hk(0.0, 0.0, 0));
        while let Some(Hk(negd, _, u)) = hp.pop() {
            let du = -negd;
            if du > dist[u] {
                continue;
            }
            if u == 1 {
                break;
            }
            for &(v, j, hin) in &adj[u] {
                let c = du + kost(j, hin) * fak[j];
                if c < dist[v] {
                    dist[v] = c;
                    vor[v] = (u, j, hin);
                    hp.push(Hk(-c, 0.0, v));
                }
            }
        }
        if !dist[1].is_finite() {
            break;
        }
        let mut w = vec![];
        let mut x = 1usize;
        while x != 0 && w.len() <= n {
            let (u, j, hin) = vor[x];
            w.push((j, hin));
            x = u;
        }
        w.reverse();
        for &(j, _) in &w {
            fak[j] *= 2.0;
        }
        if wege.iter().any(|x| x.1 == w) {
            continue;
        }
        let c: f64 = w.iter().map(|&(j, hin)| kost(j, hin)).sum();
        wege.push((c, w));
    }
    if wege.is_empty() {
        return strom;
    }
    let c0 = wege.iter().map(|x| x.0).fold(f64::INFINITY, f64::min).max(1e-300);
    let gw: Vec<f64> = wege.iter().map(|x| (-10.0 * (x.0 / c0 - 1.0)).exp()).collect();
    let sg: f64 = gw.iter().sum();
    for (i, (_, w)) in wege.iter().enumerate() {
        for &(j, hin) in w {
            strom[j] += gw[i] / sg * if hin { 1.0 } else { -1.0 };
        }
    }
    strom[m0] = 1.0;
    strom
}

/// Schritt 73: k günstigste Kreise mit Umlaufzahl s_poly um einen Innenpunkt (Kosten 1/Leitwert je Richtung,
/// Strafverfahren ×2), logit-gewichtet, als Fluss auf den Zweigen. nk[j] = Kreuzungen des Zweigs a -> b mit dem Strahl.
fn kuerzeste_kreise(n: usize, ia: &[usize], ib: &[usize], gh: &[f64], gr: &[f64], nk: &[i32], s_poly: i32, k: usize) -> Vec<f64> {
    let m = ia.len();
    let mut strom = vec![0.0f64; m];
    let kreise = kuerzeste_kreise_liste(n, ia, ib, gh, gr, nk, s_poly, k);
    if kreise.is_empty() {
        return strom;
    }
    let c0 = kreise.iter().map(|x| x.0).fold(f64::INFINITY, f64::min).max(1e-300);
    let gw: Vec<f64> = kreise.iter().map(|x| (-10.0 * (x.0 / c0 - 1.0)).exp()).collect();
    let sg: f64 = gw.iter().sum();
    for (i, (_, w)) in kreise.iter().enumerate() {
        for &(j, hin) in w {
            strom[j] += gw[i] / sg * if hin { 1.0 } else { -1.0 };
        }
    }
    strom
}

/// Schritt 73 / 80: die k günstigsten Kreise als Liste (Kosten, Zweige (j, a -> b) in Umlaufreihenfolge)
fn kuerzeste_kreise_liste(n: usize, ia: &[usize], ib: &[usize], gh: &[f64], gr: &[f64], nk: &[i32], s_poly: i32, k: usize) -> Vec<(f64, Vec<(usize, bool)>)> {
    const NW: usize = 7;
    const OFF: i32 = 3;
    let m = ia.len();
    let mut adj: Vec<Vec<(usize, usize, bool)>> = vec![vec![]; n];
    for j in 0..m {
        if ia[j] == ib[j] {
            continue;
        }
        adj[ia[j]].push((ib[j], j, true));
        adj[ib[j]].push((ia[j], j, false));
    }
    let kost = |j: usize, hin: bool| if hin { 1.0 / gh[j].max(1e-300) } else { 1.0 / gr[j].max(1e-300) };
    let beitrag = |j: usize, hin: bool| if hin { nk[j] } else { -nk[j] };
    let mut fak = vec![1.0f64; m];
    let mut kreise: Vec<(f64, Vec<(usize, bool)>)> = vec![];
    for _ in 0..k {
        // Nahtkandidaten: Zweige mit Beitrag s_poly, die 6 günstigsten je Meter
        let mut naht: Vec<(usize, bool)> = (0..m).flat_map(|j| [(j, true), (j, false)]).filter(|&(j, h)| ia[j] != ib[j] && beitrag(j, h) == s_poly).collect();
        naht.sort_by(|a, b| (kost(a.0, a.1) * fak[a.0]).partial_cmp(&(kost(b.0, b.1) * fak[b.0])).unwrap());
        naht.truncate(6);
        let mut best: Option<(f64, Vec<(usize, bool)>)> = None;
        for &(j0, h0) in &naht {
            let (t0, k0) = if h0 { (ia[j0], ib[j0]) } else { (ib[j0], ia[j0]) };
            let ns = n * NW;
            let mut dist = vec![f64::INFINITY; ns];
            let mut vor = vec![(usize::MAX, usize::MAX, true); ns];
            let mut hp = BinaryHeap::new();
            let s0 = k0 * NW + (s_poly + OFF) as usize;
            let ziel = t0 * NW + (s_poly + OFF) as usize;
            if s0 == ziel {
                continue;
            }
            dist[s0] = 0.0;
            hp.push(Hk(0.0, 0.0, s0));
            while let Some(Hk(negd, _, x)) = hp.pop() {
                let du = -negd;
                if du > dist[x] {
                    continue;
                }
                if x == ziel {
                    break;
                }
                let (u, wu) = (x / NW, (x % NW) as i32 - OFF);
                for &(v, j, hin) in &adj[u] {
                    if j == j0 {
                        continue;
                    }
                    let wv = wu + beitrag(j, hin);
                    if wv < -OFF || wv > OFF {
                        continue;
                    }
                    let y = v * NW + (wv + OFF) as usize;
                    let c = du + kost(j, hin) * fak[j];
                    if c < dist[y] {
                        dist[y] = c;
                        vor[y] = (x, j, hin);
                        hp.push(Hk(-c, 0.0, y));
                    }
                }
            }
            if !dist[ziel].is_finite() {
                continue;
            }
            let tot = dist[ziel] + kost(j0, h0) * fak[j0];
            if best.as_ref().map(|b| tot < b.0).unwrap_or(true) {
                let mut seq = vec![(j0, h0)];
                let mut x = ziel;
                let mut rest = vec![];
                while vor[x].0 != usize::MAX && rest.len() <= ns {
                    rest.push((vor[x].1, vor[x].2));
                    x = vor[x].0;
                }
                rest.reverse();
                seq.extend(rest);
                best = Some((tot, seq));
            }
        }
        let w = match best {
            Some(b) => b.1,
            None => break,
        };
        for &(j, _) in &w {
            fak[j] *= 2.0;
        }
        if kreise.iter().any(|x| x.1 == w) {
            continue;
        }
        let c: f64 = w.iter().map(|&(j, h)| kost(j, h)).sum();
        kreise.push((c, w));
    }
    kreise
}

fn loese_netz(n: usize, ia: &[usize], ib: &[usize], eps: &[f64], g_hin: &[f64], g_rueck: &[f64]) -> Result<(Vec<f64>, usize), String> {
    loese_netz_v(n, ia, ib, eps, g_hin, g_rueck).map(|(s, i, _)| (s, i))
}

/// wie loese_netz, zusätzlich die Knotenpotentiale der letzten Iteration
fn loese_netz_v(n: usize, ia: &[usize], ib: &[usize], eps: &[f64], g_hin: &[f64], g_rueck: &[f64]) -> Result<(Vec<f64>, usize, Vec<f64>), String> {
    let m = ia.len();
    let g_mittel = g_hin.iter().sum::<f64>() / m.max(1) as f64;
    let mut g = g_hin.to_vec();
    let mut strom = vec![0.0; m];
    let mut its = 0;
    let mut pot = vec![0.0; n];
    for it in 0..12 {
        its = it + 1;
        let mut diag = vec![1e-7 * g_mittel; n];
        let mut tr: Vec<Triplet<usize, usize, f64>> = Vec::with_capacity(m + n);
        let mut rhs = vec![0.0; n];
        for j in 0..m {
            let (a, b) = (ia[j], ib[j]);
            if a == b {
                continue;
            }
            diag[a] += g[j];
            diag[b] += g[j];
            let (r, c) = if a > b { (a, b) } else { (b, a) };
            tr.push(Triplet { row: r, col: c, val: -g[j] });
            rhs[a] -= g[j] * eps[j];
            rhs[b] += g[j] * eps[j];
        }
        for (i, &dv) in diag.iter().enumerate() {
            tr.push(Triplet { row: i, col: i, val: dv });
        }
        let mat = SparseColMat::<usize, f64>::try_new_from_triplets(n, n, &tr).map_err(|_| "Matrix".to_string())?;
        let mut x = Mat::<f64>::from_fn(n, 1, |i, _| rhs[i]);
        // Schritt 75: faer-AMD stürzt bei manchen Netzen ab (Index außerhalb) -> dichte Cholesky-Zerlegung als Rückfall
        let duenn = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| -> Result<Mat<f64>, String> {
            let llt = mat.sp_cholesky(Side::Lower).map_err(|_| "Cholesky".to_string())?;
            let mut y = x.clone();
            llt.solve_in_place(y.as_mut());
            Ok(y)
        }));
        match duenn {
            Ok(Ok(y)) => x = y,
            Ok(Err(e)) => return Err(e),
            Err(_) => {
                if n > 5000 {
                    return Err("Cholesky (Absturz, Netz zu groß für dicht)".to_string());
                }
                let dicht = mat.to_dense();
                let llt = dicht.llt(Side::Lower).map_err(|_| "Cholesky dicht".to_string())?;
                x = llt.solve(&x);
            }
        }
        for j in 0..m {
            strom[j] = g[j] * (x[(ia[j], 0)] - x[(ib[j], 0)] + eps[j]);
        }
        for i in 0..n {
            pot[i] = x[(i, 0)];
        }
        let neu: Vec<f64> = (0..m).map(|j| if strom[j] >= 0.0 { g_hin[j] } else { g_rueck[j] }).collect();
        if neu == g {
            break;
        }
        g = neu;
    }
    Ok((strom, its, pot))
}

/// Schritt 62h: Helmholtz-Hodge-Projektion. Gegebener Kantenstrom f (Vorzeichen a -> b) mit Quellen/Senken (Divergenz);
/// Korrekturpotential psi aus L psi = -div f (L = Laplace mit Leitwerten g), Korrektur g (psi_a - psi_b). Ergebnis ist
/// quellenfrei und unter allen quellenfreien Feldern dem gegebenen am nächsten (gewichtet mit 1/g).
fn projiziere(n: usize, ia: &[usize], ib: &[usize], g: &[f64], f: &[f64]) -> Result<Vec<f64>, String> {
    let m = ia.len();
    let mut div = vec![0.0; n];
    for j in 0..m {
        div[ia[j]] += f[j];
        div[ib[j]] -= f[j];
    }
    let g_mittel = g.iter().sum::<f64>() / m.max(1) as f64;
    let mut diag = vec![1e-9 * g_mittel; n];
    let mut tr: Vec<Triplet<usize, usize, f64>> = Vec::with_capacity(m + n);
    for j in 0..m {
        let (a, b) = (ia[j], ib[j]);
        if a == b {
            continue;
        }
        diag[a] += g[j];
        diag[b] += g[j];
        let (r, c) = if a > b { (a, b) } else { (b, a) };
        tr.push(Triplet { row: r, col: c, val: -g[j] });
    }
    for (i, &dv) in diag.iter().enumerate() {
        tr.push(Triplet { row: i, col: i, val: dv });
    }
    let mat = SparseColMat::<usize, f64>::try_new_from_triplets(n, n, &tr).map_err(|_| "Matrix".to_string())?;
    let llt = mat.sp_cholesky(Side::Lower).map_err(|_| "Cholesky".to_string())?;
    let mut x = Mat::<f64>::from_fn(n, 1, |i, _| -div[i]);
    llt.solve_in_place(x.as_mut());
    Ok((0..m).map(|j| f[j] + g[j] * (x[(ia[j], 0)] - x[(ib[j], 0)])).collect())
}

#[derive(PartialEq, PartialOrd)]
struct Hk(f64, f64, usize);
impl Eq for Hk {}
impl Ord for Hk {
    fn cmp(&self, o: &Self) -> std::cmp::Ordering {
        // Max-Heap: größerer Engpass zuerst, dann kürzer
        self.0.partial_cmp(&o.0).unwrap_or(std::cmp::Ordering::Equal).then(o.1.partial_cmp(&self.1).unwrap_or(std::cmp::Ordering::Equal))
    }
}

struct FlErg {
    fi: usize,
    flaeche: f64,
    umfang: f64,
    n_knoten: usize,
    n_leiter: usize,
    engpass: f64,
    imax: f64,
    its: usize,
    zeit: f64,
    /// je Halbkante: Liste (Leiter-Index global, Strom > 0 = a->b) in Umlaufreihenfolge, Läufe
    zu: HashMap<usize, (Vec<(usize, bool)>, usize)>,
    /// je Halbkante und Bin: Vorwärtsstrom je Form (Lesart wie der Standard)
    je: HashMap<usize, Vec<HashMap<String, f64>>>,
    /// wie je, aber auf alle RVN-Richtungen nach Gegeninduktivität (Schritt 54), Halbkante beliebiger Fläche
    je_glob: HashMap<usize, Vec<HashMap<String, f64>>>,
    /// Durchschlag: Kandidaten, gezündete Lücken (Abstand, Geometrie), Runden, nicht konvergiert
    ds_kand: usize,
    ds_an: Vec<(f64, Vec<P2>)>,
    ds_offen: bool,
    /// wie je, Summe Strom·Querabstand (Diagnose IND_DUMP)
    jd: HashMap<usize, Vec<HashMap<String, f64>>>,
    /// je Halbkante: Vorwärtsstrom je Leiter (max über die Abtastpunkte) und Stromrichtung (hin = a -> b)
    vk: HashMap<usize, HashMap<usize, (bool, f64)>>,
    ecken_m: f64,
    fehler: Option<String>,
    aussen: bool,
    /// Diagnose (IND_DEBUG_FLAECHE): (Kante, Strom, EMK, Geometrie)
    strom_z: Vec<Vec<Option<String>>>,
    /// Richtungen mit Abschnitt aus dem Flächenumlauf (--ind_lesart fluss) / mit eigener Suche
    umlauf_n: (usize, usize),
    /// Flächenstrom je realem Leiter (global, vorzeichenbehaftet a -> b) und virtuelle Leiter (a, b, Strom a -> b, Länge)
    fluss: Vec<(usize, f64)>,
    fluss_virt: Vec<(usize, usize, f64, f64)>,
    /// Schritt 57: Alternativen je Halbkante (Halbkante, Rang, Gewicht, Anteil, Leiter)
    alt: Vec<(usize, usize, f64, f64, Vec<(usize, bool)>)>,
}

/// Vorwärtsstrom-Kanten je RVN-Richtung: (Routingkante, Strom längs der Kantengeometrie, Anteil am Maximum)
pub type Stroeme = HashMap<(i64, i32), Vec<(i64, bool, f64)>>;

/// schreiben = false: nur rechnen und die Vorwärtsstrom-Kanten je Richtung zurückgeben (für --induktion_feld)
pub fn lauf(schema: &str, p: &IndPar, schreiben: bool) -> Stroeme {
    let t_ges = Instant::now();
    let sch = format!("\"{}\"", schema);
    // ---- RVN-Linien
    let punkt = format!("ST_Transform(ST_SetSRID(ST_MakePoint({}, {}), 4326), 25833)", p.lon, p.lat);
    let filt = if p.radius_m > 0.0 { format!("ST_DWithin(r.geom, {}, {})", punkt, p.radius_m) } else { "true".into() };
    let mut lin: Vec<RLinie> = vec![];
    for r in db::lesen(&format!(
        "SELECT r.id, r.element_nr, coalesce(r.verkehrsrichtung, 'B') IN ('R', 'G'), ST_AsText(r.geom)
         FROM {} r WHERE ST_Length(r.geom) > 0 AND {} ORDER BY r.id",
        db::ref_tab(),
        filt
    )) {
        let c = wkt_linie(&r[3]);
        if c.len() < 2 {
            continue;
        }
        lin.push(RLinie { rid: r[0].parse().unwrap(), enr: r[1].clone(), einbahn: r[2] == "t", c });
    }
    let mut lidx: HashMap<i64, usize> = HashMap::new();
    for (i, l) in lin.iter().enumerate() {
        lidx.entry(l.rid).or_insert(i);
    }
    let nl = lin.len();
    // ---- Topologie: Union-Find der Enden (Token 2i = Geometrie-Anfang, 2i+1 = Ende)
    // Topologie der RVN wie gegeben (gemeinsame Endpunkte, Fangradius schnapp)
    let mut topo: Vec<(i64, i32, i64, i32)> = vec![];
    let mut uf = Uf((0..2 * nl).collect());
    let tok_xy = |t: usize| -> P2 {
        let c = &lin[t / 2].c;
        if t % 2 == 0 {
            c[0]
        } else {
            c[c.len() - 1]
        }
    };
    if p.schnapp > 0.0 {
        let g = crate::geo::Gitter::neu((0..2 * nl).map(tok_xy).collect(), p.schnapp.max(1.0));
        for t in 0..2 * nl {
            for u in g.kugel(tok_xy(t), p.schnapp) {
                uf.u(t, u);
            }
        }
    }
    let mut knoten_id: HashMap<usize, usize> = HashMap::new();
    let mut tok_k = vec![0usize; 2 * nl];
    let mut kxy_s: Vec<(P2, usize)> = vec![];
    for t in 0..2 * nl {
        let r = uf.f(t);
        let n = knoten_id.len();
        let k = *knoten_id.entry(r).or_insert(n);
        if k == kxy_s.len() {
            kxy_s.push(([0.0, 0.0], 0));
        }
        let q = tok_xy(t);
        kxy_s[k].0[0] += q[0];
        kxy_s[k].0[1] += q[1];
        kxy_s[k].1 += 1;
        tok_k[t] = k;
    }
    let nk = kxy_s.len();
    // ---- Halbkanten: d = 2i (längs Geometrie), 2i+1 (gegen); Schwanz/Kopf, Winkel am Schwanz
    let dart_geom = |d: usize| -> Vec<P2> {
        let c = &lin[d / 2].c;
        if d % 2 == 0 {
            c.clone()
        } else {
            c.iter().rev().copied().collect()
        }
    };
    let tail = |d: usize| -> usize { let i = d / 2; if d % 2 == 0 { tok_k[2 * i] } else { tok_k[2 * i + 1] } };
    let head = |d: usize| -> usize { let i = d / 2; if d % 2 == 0 { tok_k[2 * i + 1] } else { tok_k[2 * i] } };
    let mut aus: Vec<Vec<(f64, usize)>> = vec![vec![]; nk];
    for d in 0..2 * nl {
        let g = dart_geom(d);
        let cm = kum(&g);
        let t = 10.0f64.min(*cm.last().unwrap());
        let xs: Vec<f64> = g.iter().map(|q| q[0]).collect();
        let ys: Vec<f64> = g.iter().map(|q| q[1]).collect();
        let q = [crate::geo::interp(t, &cm, &xs), crate::geo::interp(t, &cm, &ys)];
        aus[tail(d)].push(((q[1] - g[0][1]).atan2(q[0] - g[0][0]), d));
    }
    for v in aus.iter_mut() {
        v.sort_by(|a, b| a.0.partial_cmp(&b.0).unwrap().then(a.1.cmp(&b.1)));
    }
    let pos_in: HashMap<usize, usize> = aus.iter().flat_map(|v| v.iter().enumerate().map(|(j, &(_, d))| (d, j))).collect();
    let naechste = |d: usize| -> usize {
        let v = head(d);
        let tw = d ^ 1;
        let l = &aus[v];
        l[(pos_in[&tw] + 1) % l.len()].1
    };
    let mut face_of = vec![usize::MAX; 2 * nl];
    let mut faces: Vec<Vec<usize>> = vec![];
    for d0 in 0..2 * nl {
        if face_of[d0] != usize::MAX {
            continue;
        }
        let fi = faces.len();
        let mut z = vec![];
        let mut d = d0;
        while face_of[d] == usize::MAX {
            face_of[d] = fi;
            z.push(d);
            d = naechste(d);
        }
        faces.push(z);
    }
    // RVN-Richtung je Halbkante: (rid, ri) falls vorhanden (Einbahn: nur ri 0 längs der Geometrie)
    let richtung = |d: usize| -> Option<(i64, i32)> {
        let l = &lin[d / 2];
        let ri = (d % 2) as i32;
        if l.einbahn && ri == 1 {
            None
        } else {
            Some((l.rid, ri))
        }
    };
    {
        // Übergänge je gemeinsamem Endpunkt: ankommende Richtung -> abgehende Richtung (ohne Wende auf derselben Linie)
        let mut ab: HashMap<usize, Vec<usize>> = HashMap::new();
        for d in 0..2 * nl {
            if richtung(d).is_some() {
                ab.entry(tail(d)).or_default().push(d);
            }
        }
        for da in 0..2 * nl {
            let (ra, ia) = match richtung(da) {
                Some(x) => x,
                None => continue,
            };
            for &db_ in ab.get(&head(da)).map(|v| v.as_slice()).unwrap_or(&[]) {
                if db_ / 2 != da / 2 {
                    let (rb, ib) = richtung(db_).unwrap();
                    topo.push((ra, ia, rb, ib));
                }
            }
        }
    }
    let n_topo = topo.len();
    println!(
        "INDUKTION: {} Linien, {} Verbindungen (feld) genutzt, {} Knoten, {} Halbkanten, {} Flächen ({:.1} s)",
        nl,
        n_topo,
        nk,
        2 * nl,
        faces.len(),
        t_ges.elapsed().as_secs_f64()
    );
    // ---- Brücken (Gegenkante in derselben Fläche) und Teilflächen (Außenfläche am Rahmen geteilt)
    let bruecke: Vec<bool> = (0..2 * nl).map(|d| p.linie && face_of[d] == face_of[d ^ 1]).collect();
    let flaeche_von = |zyk: &[usize]| -> f64 {
        let mut poly: Vec<P2> = vec![];
        for &d in zyk {
            poly.extend(dart_geom(d));
        }
        let mut fl = 0.0;
        for i in 0..poly.len() {
            let (a, b) = (poly[i], poly[(i + 1) % poly.len()]);
            fl += a[0] * b[1] - b[0] * a[1];
        }
        0.5 * fl
    };
    let laenge_d = |d: usize| *kum(&lin[d / 2].c).last().unwrap();
    // Rahmen: Hülle (bbox) aller Linien + rahmen_m; Rahmenpunkt eines Randpunkts = Strahl vom Schwerpunkt
    let (mut bx0, mut by0, mut bx1, mut by1) = (f64::INFINITY, f64::INFINITY, f64::NEG_INFINITY, f64::NEG_INFINITY);
    let (mut sx, mut sy, mut sn) = (0.0f64, 0.0f64, 0.0f64);
    for l in &lin {
        for q in &l.c {
            bx0 = bx0.min(q[0]);
            by0 = by0.min(q[1]);
            bx1 = bx1.max(q[0]);
            by1 = by1.max(q[1]);
            sx += q[0];
            sy += q[1];
            sn += 1.0;
        }
    }
    let (bx0, by0, bx1, by1) = (bx0 - p.rahmen_m, by0 - p.rahmen_m, bx1 + p.rahmen_m, by1 + p.rahmen_m);
    let zentrum = [sx / sn.max(1.0), sy / sn.max(1.0)];
    let rahmen = |q: P2| -> P2 {
        let d = [q[0] - zentrum[0], q[1] - zentrum[1]];
        let mut t = f64::INFINITY;
        if d[0] > 1e-9 {
            t = t.min((bx1 - zentrum[0]) / d[0]);
        }
        if d[0] < -1e-9 {
            t = t.min((bx0 - zentrum[0]) / d[0]);
        }
        if d[1] > 1e-9 {
            t = t.min((by1 - zentrum[1]) / d[1]);
        }
        if d[1] < -1e-9 {
            t = t.min((by0 - zentrum[1]) / d[1]);
        }
        if !t.is_finite() {
            return [bx1, q[1]];
        }
        [zentrum[0] + t * d[0], zentrum[1] + t * d[1]]
    };
    struct Teil {
        darts: Vec<usize>,
        /// Schlussweg vom Kopf der letzten zum Schwanz der ersten Halbkante über den Rahmen (Außenstücke)
        schluss: Option<Vec<P2>>,
        aussen: bool,
        orig: usize,
        /// fest vorgegebenes Flusspolygon (Brücken-Teilflächen)
        poly_fest: Option<Vec<P2>>,
    }
    let mut teile: Vec<Teil> = vec![];
    let mut n_aussen = 0;
    // Schritt 78 (--ind_stummel_schiene): Umlauf ohne Brücken in Kreise zerlegen (Außenkreis, Inselringe); je Kreis eine
    // eigene Induktion. Nachfolger einer Halbkante = nächste verbleibende Halbkante im Umlauf, die an ihrem Kopf beginnt.
    let mut kreise: Vec<(usize, Vec<usize>)> = vec![];
    let mut n_inselringe = 0usize;
    for (fi, zyk) in faces.iter().enumerate() {
        let bleib: Vec<usize> = zyk.iter().copied().filter(|&d| !bruecke[d]).collect();
        if bleib.len() == zyk.len() || bleib.is_empty() {
            kreise.push((fi, zyk.clone()));
            continue;
        }
        let kb = bleib.len();
        let mut besucht = vec![false; kb];
        let mut n_k = 0;
        for i0 in 0..kb {
            if besucht[i0] {
                continue;
            }
            let mut z = vec![];
            let mut i = i0;
            while !besucht[i] {
                besucht[i] = true;
                z.push(bleib[i]);
                let h = head(bleib[i]);
                let nx = (1..=kb).map(|t| (i + t) % kb).find(|&j| tail(bleib[j]) == h);
                match nx {
                    Some(j) => i = j,
                    None => break,
                }
            }
            kreise.push((fi, z));
            n_k += 1;
        }
        n_inselringe += n_k - 1;
    }
    {
        println!("INDUKTION: Stummelschiene: {} Umläufe -> {} Kreise ohne Brücken ({} zusätzliche Kreise, Inselringe)", faces.len(), kreise.len(), n_inselringe);
    }
    for (fi, zyk) in kreise.iter().map(|(f, z)| (*f, z)) {
        let fl = flaeche_von(zyk);
        let umfang: f64 = zyk.iter().map(|&d| laenge_d(d)).sum();
        if p.aussen_m > 0.0 && fl > 0.0 && umfang > 2.0 * p.aussen_m {
            n_aussen += 1;
            // Stücke von etwa aussen_m Rand; Schnitt nur an Halbkanten-Grenzen
            let mut stueck: Vec<usize> = vec![];
            let mut acc = 0.0;
            let mut stuecke: Vec<Vec<usize>> = vec![];
            for &d in zyk {
                stueck.push(d);
                acc += laenge_d(d);
                if acc >= p.aussen_m {
                    stuecke.push(std::mem::take(&mut stueck));
                    acc = 0.0;
                }
            }
            if !stueck.is_empty() {
                if let Some(l) = stuecke.last_mut() {
                    l.extend(stueck);
                } else {
                    stuecke.push(stueck);
                }
            }
            for st in stuecke {
                let anf = dart_geom(st[0])[0];
                let g_end = dart_geom(*st.last().unwrap());
                let ende = *g_end.last().unwrap();
                let schluss = vec![ende, rahmen(ende), rahmen(anf), anf];
                teile.push(Teil { darts: st, schluss: Some(schluss), aussen: true, orig: fi, poly_fest: None });
            }
        } else {
            teile.push(Teil { darts: zyk.clone(), schluss: None, aussen: fl > 0.0, orig: fi, poly_fest: None });
        }
    }
    let mut teil_of = vec![usize::MAX; 2 * nl];
    for (ti, t) in teile.iter().enumerate() {
        for &d in &t.darts {
            teil_of[d] = ti;
        }
    }
    // Brücken ohne eigenen Teil (Schritt 78): Teil eines Kreises ihres Umlaufs (nur für die Lesart, ohne Weg dort)
    for (fi, zyk) in faces.iter().enumerate() {
        if let Some(t0) = teile.iter().position(|t| t.orig == fi) {
            for &d in zyk {
                if teil_of[d] == usize::MAX {
                    teil_of[d] = t0;
                }
            }
        }
    }
    println!(
        "INDUKTION: {} Teilflächen ({} Außenflächen am Rahmen geteilt), {} Brücken-Halbkanten",
        teile.len(),
        n_aussen,
        bruecke.iter().filter(|&&b| b).count()
    );

    // ---- Routingnetz
    let t0 = Instant::now();
    let mut kn_id: HashMap<i64, usize> = HashMap::new();
    let mut leiter: Vec<Leiter> = vec![];
    // je Leiter: Kante mit routing_id (für --ind_kern_nur_rid)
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
                laengs: true,
            });
            continue;
        }
        let name = |f: &str| if f.is_empty() { KEINE.to_string() } else { f.to_string() };
        let (f0, f1) = (&r[3], &r[4]);
        let (fh, fr) = (name(&r[5]), name(&r[6]));
        // Standard-Leitwert: Radinfra Länge, Straße (Misch) und übrige Formen Länge · strasse_fak
        let rr = |form: &str| {
            let fk = if RAD.contains(&form) { 1.0 } else { 1.0f64.max(p.strasse_fak) };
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
                laengs: true,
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
                laengs: false,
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
    println!("INDUKTION: Netz {} Leiter, {} Knoten ({:.1} s)", leiter.len(), kn_id.len(), t0.elapsed().as_secs_f64());
    // ---- Schritt 62: Fenster. Über aufeinanderfolgende Abschnitte a -> b -> c: Netz im Band um sie, Sammelschiene an a
    //      (Quelle) und an c (Senke), ideale Quelle, Dioden. Strom in Wege a -> c zerlegt (günstigster Weg auf dem
    //      Reststrom, Gewicht = Engpass / Gesamtstrom), jeder Weg auf die Abschnitte verteilt. Je Halbkante gleiche Stücke
    //      zusammengefasst, Rang 1 = schwerstes. Ergebnis: Weg je Halbkante (Leiter, Zahl der Alternativen), Alternativen.
    type FzErg = (HashMap<usize, (Vec<(usize, bool)>, usize)>, Vec<(usize, usize, f64, f64, Vec<(usize, bool)>)>);
    // Schritt 78 (--ind_stummel_schiene): Stummelstücke mit Ende an einem Stummelfuß / Inselanschluss warten auf die
    //      Flächenwege (Einheiten, Fuß am Anfang, Fuß am Ende, Umlauf); zweiter Lauf mit festen Schienen
    type Aufschub = (Vec<usize>, Option<usize>, Option<usize>, usize);
    type Zweit = (Vec<usize>, Option<HashSet<usize>>, Option<HashSet<usize>>);
    let aufschub: std::sync::Mutex<Vec<Aufschub>> = std::sync::Mutex::new(vec![]);
    let fenster_lauf = |zweit: Option<&Vec<Zweit>>| -> FzErg {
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
            for f in &faces {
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
                for gx in ((bb[0] - band3) / zelle).floor() as i64..=((bb[2] + band3) / zelle).floor() as i64 {
                    for gy in ((bb[1] - band3) / zelle).floor() as i64..=((bb[3] + band3) / zelle).floor() as i64 {
                        if let Some(v) = gitter.get(&(gx, gy)) {
                            kand.extend(v.iter().copied());
                        }
                    }
                }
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
                let (len_d1, len_d2) = (kum(&g1).last().copied().unwrap_or(0.0), kum(&g2).last().copied().unwrap_or(0.0));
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
                let (mut ia, mut ib, mut eps, mut gh, mut gr) = (vec![], vec![], vec![], vec![], vec![]);
                let r3 = 3.0 * p.kern_sigma;
                for &k in &ls {
                    let l = &leiter[k];
                    let (a, b) = (knoten(l.a), knoten(l.b));
                    let mut h = 1.0 / l.r_hin;
                    let mut r = match l.r_rueck {
                        Some(x) => 1.0 / x,
                        None => 1.0 / (l.r_hin * p.diode),
                    };
                    if p.kern_sigma > 0.0 && !(p.kern_nur_rid && !mit_rid[k]) {
                        let (mut sw, mut sl) = (0.0, 0.0);
                        for (q, dv) in abtasten(&l.c, 2.0) {
                            let lv = dv[0].hypot(dv[1]);
                            let d_ = dpoly(q, &g12);
                            sl += lv;
                            sw += lv * if d_ >= r3 { 0.0 } else { 1.0 - d_ * d_ / (r3 * r3) };
                        }
                        let f = 1.0 + p.beleg_beta * sw / sl.max(1e-9);
                        h *= f;
                        r *= f;
                    }
                    ia.push(a);
                    ib.push(b);
                    eps.push(0.0);
                    gh.push(h);
                    gr.push(r);
                }
                let m0 = ia.len();
                let quelle_da = ia.iter().chain(ib.iter()).any(|&x| x == 0);
                let senke_da = ia.iter().chain(ib.iter()).any(|&x| x == 1);
                if m0 == 0 || !quelle_da || !senke_da {
                    return (2u8, vec![]);
                }
                let gmax = gh.iter().chain(gr.iter()).fold(0.0f64, |x, &y| x.max(y));
                ia.push(1);
                ib.push(0);
                eps.push(1.0);
                gh.push(1e4 * gmax);
                gr.push(1e4 * gmax);
                let strom = match loese_netz(n, &ia, &ib, &eps, &gh, &gr) {
                    Ok((x, _)) => x,
                    Err(_) => return (3u8, vec![]),
                };
                let i_ges = strom[m0].abs();
                if !(i_ges > 1e-12) {
                    return (2u8, vec![]);
                }
                // Wege 0 -> 1 längs des Stroms
                let mut rest: Vec<f64> = (0..m0).map(|j| if ia[j] != ib[j] && strom[j].abs() > 1e-9 * i_ges { strom[j].abs() } else { 0.0 }).collect();
                let mut adj: Vec<Vec<(usize, usize)>> = vec![vec![]; n];
                for j in 0..m0 {
                    if rest[j] > 0.0 {
                        let (u, v) = if strom[j] > 0.0 { (ia[j], ib[j]) } else { (ib[j], ia[j]) };
                        adj[u].push((v, j));
                    }
                }
                let mut aus: Vec<(usize, Vec<(usize, bool)>, f64)> = vec![];
                let mut summe = 0.0;
                for _ in 0..p.topo_n {
                    let mut dist = vec![f64::INFINITY; n];
                    let mut vor = vec![(usize::MAX, usize::MAX); n];
                    let mut hp = BinaryHeap::new();
                    dist[0] = 0.0;
                    hp.push(Hk(0.0, 0.0, 0));
                    while let Some(Hk(negd, _, u)) = hp.pop() {
                        let du = -negd;
                        if du > dist[u] {
                            continue;
                        }
                        if u == 1 {
                            break;
                        }
                        for &(v, j) in &adj[u] {
                            if rest[j] <= 1e-9 * i_ges {
                                continue;
                            }
                            let c = du + leiter[ls[j]].len.max(0.1) * i_ges / rest[j];
                            if c < dist[v] {
                                dist[v] = c;
                                vor[v] = (u, j);
                                hp.push(Hk(-c, 0.0, v));
                            }
                        }
                    }
                    if !dist[1].is_finite() {
                        break;
                    }
                    let mut seq = vec![];
                    let mut x = 1;
                    while x != 0 && seq.len() <= n {
                        let (u, j) = vor[x];
                        seq.push(j);
                        x = u;
                    }
                    seq.reverse();
                    let bott = seq.iter().map(|&j| rest[j]).fold(f64::INFINITY, f64::min);
                    for &j in &seq {
                        rest[j] = (rest[j] - bott).max(0.0);
                    }
                    let w_ = bott / i_ges;
                    summe += w_;
                    // Schritt 67: Fenster über viele Abschnitte -> monotone Zuordnung der Abtastpunkte zu den Abschnitten (DP)
                    if ds.len() > 2 {
                        let ugs_: Vec<Vec<P2>> = ds.iter().map(|&u| ug(u)).collect();
                        let nu = ds.len();
                        let mut proben: Vec<(usize, P2)> = vec![];
                        for (ix, &j) in seq.iter().enumerate() {
                            let k = ls[j];
                            let c: Vec<P2> = if strom[j] > 0.0 { leiter[k].c.clone() } else { leiter[k].c.iter().rev().copied().collect() };
                            for (q, _) in abtasten(&c, 5.0) {
                                proben.push((ix, q));
                            }
                        }
                        let ns = proben.len();
                        if ns > 0 {
                            let mut kost = vec![0.0f64; nu];
                            let mut von: Vec<Vec<usize>> = vec![vec![0usize; nu]; ns];
                            for i in 0..ns {
                                let dv: Vec<f64> = ugs_.iter().map(|g| dpoly(proben[i].1, g)).collect();
                                if i == 0 {
                                    kost = dv;
                                } else {
                                    let (mut bv, mut bj) = (f64::INFINITY, 0usize);
                                    let mut neu = vec![0.0f64; nu];
                                    for j in 0..nu {
                                        if kost[j] < bv {
                                            bv = kost[j];
                                            bj = j;
                                        }
                                        neu[j] = dv[j] + bv;
                                        von[i][j] = bj;
                                    }
                                    kost = neu;
                                }
                            }
                            let mut j = (0..nu).min_by(|a, b| kost[*a].partial_cmp(&kost[*b]).unwrap()).unwrap_or(0);
                            let mut zu_ = vec![0usize; ns];
                            for i in (0..ns).rev() {
                                zu_[i] = j;
                                j = von[i][j];
                            }
                            // je Leiter der Abschnitt mit den meisten Abtastpunkten
                            let mut je_u: Vec<Vec<(usize, bool)>> = vec![vec![]; nu];
                            let mut i = 0usize;
                            for (ix, &jl) in seq.iter().enumerate() {
                                let mut zahl: HashMap<usize, usize> = HashMap::new();
                                while i < ns && proben[i].0 == ix {
                                    *zahl.entry(zu_[i]).or_insert(0) += 1;
                                    i += 1;
                                }
                                if let Some(u_) = zahl.into_iter().max_by(|a, b| a.1.cmp(&b.1).then(b.0.cmp(&a.0))).map(|x| x.0) {
                                    je_u[u_].push((ls[jl], strom[jl] > 0.0));
                                }
                            }
                            for (ui, l_) in je_u.into_iter().enumerate() {
                                if !l_.is_empty() {
                                    aus.push((ds[ui], l_, w_));
                                }
                            }
                        }
                        if summe >= 1.0 - p.topo_rest {
                            break;
                        }
                        continue;
                    }
                    // Schnitt bei b: nächste Halbkante, laufendes Maximum
                    let (mut l1, mut l2): (Vec<(usize, bool)>, Vec<(usize, bool)>) = (vec![], vec![]);
                    let mut stufe = 0u8;
                    for &j in &seq {
                        let k = ls[j];
                        let hin = strom[j] > 0.0;
                        let c: Vec<P2> = if hin { leiter[k].c.clone() } else { leiter[k].c.iter().rev().copied().collect() };
                        let (mut in1, mut in2) = (false, false);
                        for (q, _) in abtasten(&c, 5.0) {
                            if stufe == 0 && dpoly(q, &g2) < dpoly(q, &g1) {
                                stufe = 1;
                            }
                            if stufe == 0 { in1 = true } else { in2 = true }
                        }
                        if in1 {
                            l1.push((k, hin));
                        }
                        if in2 {
                            l2.push((k, hin));
                        }
                    }
                    if !l1.is_empty() {
                        aus.push((d1, l1, w_));
                    }
                    if !l2.is_empty() {
                        aus.push((d2, l2, w_));
                    }
                    if summe >= 1.0 - p.topo_rest {
                        break;
                    }
                }
                let zufluss1: f64 = (0..m0).filter(|&j| ib[j] == 1 && ia[j] != 1).map(|j| strom[j]).sum::<f64>()
                    - (0..m0).filter(|&j| ia[j] == 1 && ib[j] != 1).map(|j| strom[j]).sum::<f64>();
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
                let c: Vec<P2> = if hin { leiter[k].c.clone() } else { leiter[k].c.iter().rev().copied().collect() };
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
                let s_ = zahl.into_iter().max_by(|a, b| a.1.cmp(&b.1).then(b.0.cmp(&a.0))).map(|x| x.0).unwrap_or(stufe);
                je[s_].push((k, hin));
            }
            ds.iter().copied().zip(je).filter(|x| !x.1.is_empty()).collect()
        };
        // ---- Schritt 67: Flächen nach Stummelzahl (--ind_stummel_teile). Stummel = Lauf von Brücken-Abschnitten im Umlauf.
        //      0 -> Induktion; 1 -> Induktion ohne Stummel, Stummel je Richtung eigenes Fenster (an den Spitzen geteilt);
        //      > 1 -> zusätzlich je Stück zwischen zwei Stummelfüßen ein Fenster (Schienen an den Füßen). Geschlossene
        //      Stücke (Anfang = Ende) und gescheiterte Fenster -> Induktion.
        let ist_br = |u: usize| bruecke[einh[u][0]];
        let anf = |u: usize| tail(einh[u][0]);
        let end = |u: usize| head(*einh[u].last().unwrap());
        let mut jobs: Vec<(u8, Vec<usize>)> = vec![]; // (0 Stummel, 1 Stück), Abschnitte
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
                let kl: u8 = if alle_br || n_sp >= 2 { 2 } else { n_sp as u8 };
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
                            let c_ = if si + 1 == ns_ && !wende(*sp.last().unwrap()) { Some(end(*us_.last().unwrap())) } else { None };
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
        let erg_s: Vec<FenErg> = (0..jobs.len()).into_par_iter().map(|i| loese(&jobs[i].1, busse[i].0.as_ref(), busse[i].1.as_ref())).collect();
        let mut kand3: HashMap<usize, Vec<(Vec<(usize, bool)>, f64)>> = HashMap::new();
        let mut n_ok = [[0usize; 2]; 4];
        for ((art, _), e) in jobs.iter().zip(&erg_s) {
            n_ok[*art as usize][if e.0 == 0 && !e.1.is_empty() { 0 } else { 1 }] += 1;
            for (u, liste, w_) in e.1.clone() {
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
        for (d, mut v) in kand_d {
            if richtung(d).is_none() || v.is_empty() {
                continue;
            }
            v.sort_by(|a, b| b.1.partial_cmp(&a.1).unwrap());
            let summe: f64 = v.iter().map(|x| x.1).sum();
            fz.insert(d, (v[0].0.clone(), v.len()));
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
    };
    let (fz, fz_alt) = fenster_lauf(None);
    // ---- Schritt 63: Knotenring auf den gewählten Wegen (--ind_knoten_ring). Je Knotenpunkt (Grad > 2) die Ecken der
    //      Flächen gegen den Uhrzeigersinn: Ecke j = (i_j -> o_j) mit i_j = e_j umgekehrt, o_j = e_{j+1}. Ringschritt
    //      c_x -> c_y: Fenster um den Knotenpunkt (Radius max(50, 0.75·Lücke + 40)), Schiene Quelle = letzte schiene_m des
    //      Rang-1-Wegs von i_x, Schiene Senke = erste schiene_m des Wegs von o_y, ideale Quelle, Dioden, Leitwert wie die
    //      Fenster (Kern zu den beiden RVN-Linien). Verbinder = stärkster Weg Quelle -> Senke, bis 5 Alternativen.
    //      Abbiegen i_a -> o_b: gegen den Uhrzeigersinn über alle Ringschritte, sonst im Uhrzeigersinn, sonst Paar.
    // Schritt 69: Ring als Funktion der gewählten Wege (rp); mit --ind_stummel_teile nach der Lesart auf den Endwegen.
    //      Knotenmodus 0 Ring (gegen/im Uhrzeigersinn, Paar), 1 jedes Abbiegen als eigenes Paarfeld (Mehrtor), 2 ein Feld je
    //      Knotenpunkt mit Stromeinspeisung an allen Toren (Randströme), 3 wie 1 + Überlagerung aller Abbiegefelder.
    type RingZ = (Vec<Vec<Option<String>>>, Vec<Vec<Option<String>>>, Vec<Vec<Option<String>>>, Vec<Vec<Option<String>>>, Vec<Vec<Option<String>>>);
    let ring_lauf = |rp: &HashMap<usize, (Vec<(usize, bool)>, usize)>| -> RingZ {
        let mut ring_z: RingZ = (vec![], vec![], vec![], vec![], vec![]);
        let tr0 = Instant::now();
        let r_kern = 3.0 * p.kern_sigma;
        let dpoly_r = |q: P2, g: &[P2]| -> f64 { g.windows(2).map(|w| dist_seg(q, w[0], w[1])).fold(f64::INFINITY, f64::min) };
        let pfad_geom = |liste: &[(usize, bool)]| -> Vec<P2> {
            let mut c: Vec<P2> = vec![];
            for &(k, hin) in liste {
                let g: Vec<P2> = if hin { leiter[k].c.clone() } else { leiter[k].c.iter().rev().copied().collect() };
                if c.last().map(|x| hyp(*x, g[0]) < 1e-6).unwrap_or(false) {
                    c.extend_from_slice(&g[1..]);
                } else {
                    c.extend_from_slice(&g);
                }
            }
            c
        };
        // Schienenleiter: Anfang bzw. Ende eines Wegs bis schiene_m
        let schiene = |liste: &[(usize, bool)], vom_ende: bool| -> Vec<usize> {
            let mut out = vec![];
            let mut m = 0.0;
            let it: Box<dyn Iterator<Item = &(usize, bool)>> = if vom_ende { Box::new(liste.iter().rev()) } else { Box::new(liste.iter()) };
            for &(k, _) in it {
                out.push(k);
                m += leiter[k].len;
                if m >= p.ring_schiene_m {
                    break;
                }
            }
            out
        };
        // Ergebnis eines Schritts: (Art, Lücke, Länge, Gesamt-/Netzstrom-Verhältnis, Verbinder-Leiter, Alternativen)
        type RingErg = (String, f64, f64, Vec<(usize, bool)>, Vec<(Vec<(usize, bool)>, f64)>, f64, Vec<(usize, f64)>);
        let schritt = |i: usize, o: usize, pk: P2| -> RingErg {
            let (wi, wo) = match (rp.get(&i), rp.get(&o)) {
                (Some(a), Some(b)) if !a.0.is_empty() && !b.0.is_empty() => (&a.0, &b.0),
                _ => return ("ohne_pfad".into(), f64::NAN, 0.0, vec![], vec![], f64::NAN, vec![]),
            };
            let (gi, go) = (pfad_geom(wi), pfad_geom(wo));
            let (pe, ps) = (*gi.last().unwrap(), go[0]);
            let luecke = hyp(pe, ps);
            let (sq, ss) = (schiene(wi, true), schiene(wo, false));
            let sq_set: HashSet<usize> = sq.iter().copied().collect();
            if luecke <= 0.5 || ss.iter().any(|k| sq_set.contains(k)) {
                return ("direkt".into(), luecke, 0.0, vec![], vec![], f64::INFINITY, vec![]);
            }
            let rr = 50.0f64.max(0.75 * luecke + 40.0);
            // Knoten der Schienen
            let mut lk: HashMap<usize, usize> = HashMap::new();
            for &k in &sq {
                lk.insert(leiter[k].a, 0);
                lk.insert(leiter[k].b, 0);
            }
            for &k in &ss {
                lk.entry(leiter[k].a).or_insert(1);
                lk.entry(leiter[k].b).or_insert(1);
            }
            let (gl_i, gl_o) = (dart_geom(i), dart_geom(o));
            // Leiter im Kreis
            let mut kand: HashSet<u32> = HashSet::new();
            for gx in ((pk[0] - rr) / zelle).floor() as i64..=((pk[0] + rr) / zelle).floor() as i64 {
                for gy in ((pk[1] - rr) / zelle).floor() as i64..=((pk[1] + rr) / zelle).floor() as i64 {
                    if let Some(v) = gitter.get(&(gx, gy)) {
                        kand.extend(v.iter().copied());
                    }
                }
            }
            let mut ls: Vec<usize> = kand.into_iter().map(|k| k as usize).filter(|&k| leiter[k].c.iter().any(|&q| hyp(q, pk) <= rr) || sq_set.contains(&k) || ss.contains(&k)).collect();
            ls.sort_unstable();
            let mut n = 2usize;
            let (mut ia, mut ib, mut eps, mut gh, mut gr) = (vec![], vec![], vec![], vec![], vec![]);
            for &k in &ls {
                let l = &leiter[k];
                let mut kn = |v: usize| -> usize {
                    *lk.entry(v).or_insert_with(|| {
                        n += 1;
                        n - 1
                    })
                };
                let (a, b) = (kn(l.a), kn(l.b));
                let mut h = 1.0 / l.r_hin;
                let mut r = match l.r_rueck {
                    Some(x) => 1.0 / x,
                    None => 1.0 / (l.r_hin * p.diode),
                };
                if p.kern_sigma > 0.0 && !(p.kern_nur_rid && !mit_rid[k]) {
                    let (mut sw, mut sl) = (0.0, 0.0);
                    for (q, dv) in abtasten(&l.c, 2.0) {
                        let lv = dv[0].hypot(dv[1]);
                        let d_ = dpoly_r(q, &gl_i).min(dpoly_r(q, &gl_o));
                        sl += lv;
                        sw += lv * if d_ >= r_kern { 0.0 } else { 1.0 - d_ * d_ / (r_kern * r_kern) };
                    }
                    let f = 1.0 + p.beleg_beta * sw / sl.max(1e-9);
                    h *= f;
                    r *= f;
                }
                ia.push(a);
                ib.push(b);
                eps.push(0.0);
                gh.push(h);
                gr.push(r);
            }
            let m0 = ia.len();
            if m0 == 0 {
                return ("kein_netz".into(), luecke, 0.0, vec![], vec![], f64::NAN, vec![]);
            }
            let gmax = gh.iter().chain(gr.iter()).fold(0.0f64, |x, &y| x.max(y));
            ia.push(1);
            ib.push(0);
            eps.push(1.0);
            gh.push(1e4 * gmax);
            gr.push(1e4 * gmax);
            let strom = if p.kuerzeste {
                kuerzeste_fluss(n, &ia, &ib, &gh, &gr, m0, 5)
            } else {
                match loese_netz(n, &ia, &ib, &eps, &gh, &gr) {
                    Ok((x, _)) => x,
                    Err(_) => return ("fehler".into(), luecke, 0.0, vec![], vec![], f64::NAN, vec![]),
                }
            };
            let i_ges = strom[m0].abs();
            let zufluss: f64 = (0..m0).filter(|&j| ib[j] == 1 && ia[j] != 1).map(|j| strom[j]).sum::<f64>()
                - (0..m0).filter(|&j| ia[j] == 1 && ib[j] != 1).map(|j| strom[j]).sum::<f64>();
            if !(i_ges > 1e-12) || zufluss < 0.5 * i_ges {
                return ("kein_strom".into(), luecke, 0.0, vec![], vec![], f64::NAN, vec![]);
            }
            let mut rest: Vec<f64> = (0..m0).map(|j| if ia[j] != ib[j] && strom[j].abs() > 1e-9 * i_ges { strom[j].abs() } else { 0.0 }).collect();
            let mut adj: Vec<Vec<(usize, usize)>> = vec![vec![]; n];
            for j in 0..m0 {
                if rest[j] > 0.0 {
                    let (u, v) = if strom[j] > 0.0 { (ia[j], ib[j]) } else { (ib[j], ia[j]) };
                    adj[u].push((v, j));
                }
            }
            let mut alts: Vec<(Vec<(usize, bool)>, f64)> = vec![];
            for _ in 0..5 {
                let mut dist = vec![f64::INFINITY; n];
                let mut vor = vec![(usize::MAX, usize::MAX); n];
                let mut hp = BinaryHeap::new();
                dist[0] = 0.0;
                hp.push(Hk(0.0, 0.0, 0));
                while let Some(Hk(negd, _, u)) = hp.pop() {
                    let du = -negd;
                    if du > dist[u] {
                        continue;
                    }
                    if u == 1 {
                        break;
                    }
                    for &(v, j) in &adj[u] {
                        if rest[j] <= 1e-9 * i_ges {
                            continue;
                        }
                        let c = du + leiter[ls[j]].len.max(0.1) * i_ges / rest[j];
                        if c < dist[v] {
                            dist[v] = c;
                            vor[v] = (u, j);
                            hp.push(Hk(-c, 0.0, v));
                        }
                    }
                }
                if !dist[1].is_finite() {
                    break;
                }
                let mut seq = vec![];
                let mut x = 1;
                while x != 0 && seq.len() <= n {
                    let (u, j) = vor[x];
                    seq.push(j);
                    x = u;
                }
                seq.reverse();
                let bott = seq.iter().map(|&j| rest[j]).fold(f64::INFINITY, f64::min);
                for &j in &seq {
                    rest[j] = (rest[j] - bott).max(0.0);
                }
                alts.push((seq.iter().map(|&j| (ls[j], strom[j] > 0.0)).collect(), bott / i_ges));
            }
            if alts.is_empty() {
                return ("kein_weg".into(), luecke, 0.0, vec![], vec![], f64::NAN, vec![]);
            }
            alts.sort_by(|a, b| b.1.partial_cmp(&a.1).unwrap());
            let m: f64 = alts[0].0.iter().map(|&(k, _)| leiter[k].len).sum();
            let feld: Vec<(usize, f64)> = if p.knoten_modus == 3 { (0..m0).filter(|&j| strom[j].abs() > 1e-3 * i_ges).map(|j| (ls[j], strom[j] / i_ges)).collect() } else { vec![] };
            ("verbunden".into(), luecke, m, alts[0].0.clone(), alts, i_ges, feld)
        };
        let ok = |a: &str| a == "verbunden" || a == "direkt";
        // Knotenmodus 2: ein Feld je Knotenpunkt. Tore: Ende der Wege der ankommenden Richtungen (letzte schiene_m) und
        // Anfang der Wege der abgehenden (erste schiene_m); schwache Quellen aus einem Sternpunkt speisen je Eingangstor
        // etwa 1 ein und ziehen sie an den Ausgangstoren ab (Strom stellt sich frei ein, KCL im ganzen Feld). Zerlegung je
        // Eingangstor in Wege zu einem Ausgangstor; Abbiegen verbunden ab 5 % des Eingangsstroms.
        let rand_feld = |ecken: &Vec<(usize, usize)>, pk: P2| -> Vec<(usize, usize, String, String, Vec<(usize, bool)>)> {
            let mut out: Vec<(usize, usize, String, String, Vec<(usize, bool)>)> = vec![];
            let ins: Vec<usize> = ecken.iter().map(|e| e.0).filter(|&d| richtung(d).is_some()).collect();
            let outs: Vec<usize> = ecken.iter().map(|e| e.1).filter(|&d| richtung(d).is_some()).collect();
            let weg = |d: usize| rp.get(&d).filter(|x| !x.0.is_empty()).map(|x| x.0.clone());
            let ein: Vec<(usize, Vec<usize>)> = ins.iter().filter_map(|&d| weg(d).map(|w| (d, schiene(&w, true)))).collect();
            let ab: Vec<(usize, Vec<usize>)> = outs.iter().filter_map(|&d| weg(d).map(|w| (d, schiene(&w, false)))).collect();
            let alle_luecke = |grund: &str, out: &mut Vec<(usize, usize, String, String, Vec<(usize, bool)>)>| {
                for &i in &ins {
                    for &o in &outs {
                        if o != (i ^ 1) {
                            out.push((i, o, "luecke".into(), grund.into(), vec![]));
                        }
                    }
                }
            };
            if ein.is_empty() || ab.is_empty() {
                alle_luecke("ohne_pfad", &mut out);
                return out;
            }
            let (nin, nout) = (ein.len(), ab.len());
            // direkte Übergänge (gemeinsamer Schienenleiter oder Enden < 0.5 m)
            let mut direkt: HashSet<(usize, usize)> = HashSet::new();
            for (i, si) in &ein {
                let wi = weg(*i).unwrap();
                let pe = *pfad_geom(&wi).last().unwrap();
                for (o, so) in &ab {
                    let wo = weg(*o).unwrap();
                    if hyp(pe, pfad_geom(&wo)[0]) <= 0.5 || so.iter().any(|k| si.contains(k)) {
                        direkt.insert((*i, *o));
                    }
                }
            }
            let mut lk: HashMap<usize, usize> = HashMap::new();
            let mut tor_k: HashSet<usize> = HashSet::new();
            for (t, (_, sch)) in ein.iter().enumerate() {
                for &kk in sch {
                    tor_k.insert(kk);
                    lk.entry(leiter[kk].a).or_insert(1 + t);
                    lk.entry(leiter[kk].b).or_insert(1 + t);
                }
            }
            for (t, (_, sch)) in ab.iter().enumerate() {
                for &kk in sch {
                    tor_k.insert(kk);
                    lk.entry(leiter[kk].a).or_insert(1 + nin + t);
                    lk.entry(leiter[kk].b).or_insert(1 + nin + t);
                }
            }
            let rr = 60.0f64;
            let mut kand: HashSet<u32> = HashSet::new();
            for gx in ((pk[0] - rr) / zelle).floor() as i64..=((pk[0] + rr) / zelle).floor() as i64 {
                for gy in ((pk[1] - rr) / zelle).floor() as i64..=((pk[1] + rr) / zelle).floor() as i64 {
                    if let Some(v) = gitter.get(&(gx, gy)) {
                        kand.extend(v.iter().copied());
                    }
                }
            }
            let mut ls: Vec<usize> = kand.into_iter().map(|k| k as usize).filter(|&k| leiter[k].c.iter().any(|&q| hyp(q, pk) <= rr) || tor_k.contains(&k)).collect();
            for &k in &tor_k {
                if !ls.contains(&k) {
                    ls.push(k);
                }
            }
            ls.sort_unstable();
            let arme: Vec<Vec<P2>> = ins.iter().map(|&d| dart_geom(d)).collect();
            let mut n = 1 + nin + nout;
            let (mut ia, mut ib, mut eps, mut gh, mut gr) = (vec![], vec![], vec![], vec![], vec![]);
            for &k in &ls {
                let l = &leiter[k];
                let mut kn = |v: usize| -> usize {
                    *lk.entry(v).or_insert_with(|| {
                        n += 1;
                        n - 1
                    })
                };
                let (a, b) = (kn(l.a), kn(l.b));
                let mut h = 1.0 / l.r_hin;
                let mut r = match l.r_rueck {
                    Some(x) => 1.0 / x,
                    None => 1.0 / (l.r_hin * p.diode),
                };
                if p.kern_sigma > 0.0 && !(p.kern_nur_rid && !mit_rid[k]) {
                    let (mut sw, mut sl) = (0.0, 0.0);
                    for (q, dv) in abtasten(&l.c, 2.0) {
                        let lv = dv[0].hypot(dv[1]);
                        let d_ = arme.iter().map(|g| dpoly_r(q, g)).fold(f64::INFINITY, f64::min);
                        sl += lv;
                        sw += lv * if d_ >= r_kern { 0.0 } else { 1.0 - d_ * d_ / (r_kern * r_kern) };
                    }
                    let f = 1.0 + p.beleg_beta * sw / sl.max(1e-9);
                    h *= f;
                    r *= f;
                }
                ia.push(a);
                ib.push(b);
                eps.push(0.0);
                gh.push(h);
                gr.push(r);
            }
            let m0 = ia.len();
            if m0 == 0 {
                alle_luecke("kein_netz", &mut out);
                return out;
            }
            let gmin = gh.iter().copied().filter(|x| *x > 0.0).fold(f64::INFINITY, f64::min);
            let gs = 1e-4 * gmin;
            let e_q = 1.0 / gs;
            for t in 0..nin {
                ia.push(0);
                ib.push(1 + t);
                eps.push(e_q);
                gh.push(gs);
                gr.push(gs);
            }
            for t in 0..nout {
                ia.push(1 + nin + t);
                ib.push(0);
                eps.push(e_q);
                gh.push(gs);
                gr.push(gs);
            }
            let strom = match loese_netz(n, &ia, &ib, &eps, &gh, &gr) {
                Ok((x, _)) => x,
                Err(_) => {
                    alle_luecke("fehler", &mut out);
                    return out;
                }
            };
            let mut rest: Vec<f64> = (0..m0).map(|j| if ia[j] != ib[j] { strom[j].abs() } else { 0.0 }).collect();
            let mut adj: Vec<Vec<(usize, usize)>> = vec![vec![]; n];
            for j in 0..m0 {
                if rest[j] > 0.0 {
                    let (u, v) = if strom[j] > 0.0 { (ia[j], ib[j]) } else { (ib[j], ia[j]) };
                    adj[u].push((v, j));
                }
            }
            // je Eingangstor: Wege zu Ausgangstoren
            let mut fluss: HashMap<(usize, usize), (f64, Vec<(usize, bool)>, f64)> = HashMap::new();
            let mut i_ein: Vec<f64> = vec![0.0; nin];
            let mut wende = 0.0;
            for t in 0..nin {
                let i_t = strom[m0 + t].abs();
                i_ein[t] = i_t;
                if i_t <= 0.0 {
                    continue;
                }
                let mut verteilt = 0.0;
                for _ in 0..12 {
                    let src = 1 + t;
                    let mut dist = vec![f64::INFINITY; n];
                    let mut vor = vec![(usize::MAX, usize::MAX); n];
                    let mut hp = BinaryHeap::new();
                    dist[src] = 0.0;
                    hp.push(Hk(0.0, 0.0, src));
                    let mut ziel = usize::MAX;
                    while let Some(Hk(negd, _, u)) = hp.pop() {
                        let du = -negd;
                        if du > dist[u] {
                            continue;
                        }
                        if u > nin && u <= nin + nout {
                            ziel = u;
                            break;
                        }
                        for &(v, j) in &adj[u] {
                            if rest[j] <= 1e-9 * i_t {
                                continue;
                            }
                            let c = du + leiter[ls[j]].len.max(0.1) * i_t / rest[j];
                            if c < dist[v] {
                                dist[v] = c;
                                vor[v] = (u, j);
                                hp.push(Hk(-c, 0.0, v));
                            }
                        }
                    }
                    if ziel == usize::MAX {
                        break;
                    }
                    let mut seq = vec![];
                    let mut x = ziel;
                    while x != src && seq.len() <= n {
                        let (u, j) = vor[x];
                        seq.push(j);
                        x = u;
                    }
                    seq.reverse();
                    let bott = seq.iter().map(|&j| rest[j]).fold(f64::INFINITY, f64::min).min(i_t - verteilt);
                    if !(bott > 0.0) {
                        break;
                    }
                    for &j in &seq {
                        rest[j] = (rest[j] - bott).max(0.0);
                    }
                    verteilt += bott;
                    let (i, o) = (ein[t].0, ab[ziel - 1 - nin].0);
                    if o == (i ^ 1) {
                        wende += bott;
                    }
                    let e = fluss.entry((i, o)).or_insert((0.0, vec![], 0.0));
                    e.0 += bott;
                    if bott > e.2 {
                        e.2 = bott;
                        e.1 = seq.iter().map(|&j| (ls[j], strom[j] > 0.0)).collect();
                    }
                    if verteilt >= 0.95 * i_t {
                        break;
                    }
                }
            }
            let ges_ein: f64 = i_ein.iter().sum();
            for &i in &ins {
                for &o in &outs {
                    if o == (i ^ 1) {
                        continue;
                    }
                    let ti = ein.iter().position(|x| x.0 == i);
                    let tio = ab.iter().position(|x| x.0 == o);
                    if ti.is_none() || tio.is_none() {
                        out.push((i, o, "luecke".into(), "ohne_pfad".into(), vec![]));
                        continue;
                    }
                    if direkt.contains(&(i, o)) {
                        out.push((i, o, "ecke_direkt".into(), String::new(), vec![]));
                        continue;
                    }
                    let a_ = fluss.get(&(i, o)).map(|x| x.0).unwrap_or(0.0) / i_ein[ti.unwrap()].max(1e-300);
                    if a_ >= 0.05 {
                        out.push((i, o, "feld".into(), format!("{:.0} %; Wenden {:.0} %", 100.0 * a_, 100.0 * wende / ges_ein.max(1e-300)), fluss[&(i, o)].1.clone()));
                    } else {
                        out.push((i, o, "luecke".into(), format!("anteil {:.1} %", 100.0 * a_), vec![]));
                    }
                }
            }
            out
        };
        let rid_s = |d: usize| -> (Option<String>, Option<String>) {
            match richtung(d) {
                Some((r, ri)) => (Some(r.to_string()), Some(ri.to_string())),
                None => (None, None),
            }
        };
        let mls = |liste: &[(usize, bool)]| -> Option<String> {
            if liste.is_empty() {
                return None;
            }
            let teile: Vec<String> = liste
                .iter()
                .map(|&(k, hin)| {
                    let c: Vec<P2> = if hin { leiter[k].c.clone() } else { leiter[k].c.iter().rev().copied().collect() };
                    format!("({})", c.iter().map(|q| format!("{:.2} {:.2}", q[0], q[1])).collect::<Vec<_>>().join(","))
                })
                .collect();
            Some(format!("SRID=25833;MULTILINESTRING({})", teile.join(",")))
        };
        let knoten: Vec<usize> = (0..nk).filter(|&v| aus[v].len() > 2).collect();
        let ergebnisse: Vec<_> = knoten
            .par_iter()
            .map(|&v| {
                let es: Vec<usize> = aus[v].iter().map(|x| x.1).collect();
                let k = es.len();
                let pk = dart_geom(es[0])[0];
                // Ecken j: (i_j, o_j)
                let ecken: Vec<(usize, usize)> = (0..k).map(|j| (es[j] ^ 1, es[(j + 1) % k])).collect();
                let pfad_da = |d: usize| rp.get(&d).map(|x| !x.0.is_empty()).unwrap_or(false);
                let mut schritte: HashMap<(usize, usize), RingErg> = HashMap::new();
                let mut hole = |x: usize, y: usize, sch: &mut HashMap<(usize, usize), RingErg>| -> String {
                    if let Some(e) = sch.get(&(x, y)) {
                        return e.0.clone();
                    }
                    let e = schritt(ecken[x].0, ecken[y].1, pk);
                    let a = e.0.clone();
                    sch.insert((x, y), e);
                    a
                };
                let mut abbiegen: Vec<(usize, usize, String, String, Vec<(usize, bool)>)> = vec![];
                let mut leitw: Vec<(usize, usize, f64)> = vec![];
                let mut kfeld: HashMap<usize, f64> = HashMap::new();
                if p.knoten_modus == 1 || p.knoten_modus == 3 {
                    // jedes Abbiegen ein eigenes Paarfeld (Tor = letzte Meter von i, erste Meter von o)
                    for a in 0..k {
                        for b in 0..k {
                            let (i, o) = (ecken[a].0, ecken[b].1);
                            if o == (i ^ 1) || richtung(i).is_none() || richtung(o).is_none() {
                                continue;
                            }
                            let e = schritt(i, o, pk);
                            leitw.push((i, o, e.5));
                            for &(kk, f) in &e.6 {
                                *kfeld.entry(kk).or_insert(0.0) += f;
                            }
                            let st = if e.0 == "direkt" { "ecke_direkt".to_string() } else if ok(&e.0) { "paar".to_string() } else { "luecke".to_string() };
                            abbiegen.push((i, o, st, if ok(&e.0) { String::new() } else { e.0.clone() }, e.3));
                        }
                    }
                } else if p.knoten_modus == 2 {
                    abbiegen = rand_feld(&ecken, pk);
                }
                for a in 0..if p.knoten_modus == 0 { k } else { 0 } {
                    for b in 0..k {
                        let (i, o) = (ecken[a].0, ecken[b].1);
                        if o == (i ^ 1) {
                            continue; // Wende
                        }
                        if richtung(i).is_none() || richtung(o).is_none() {
                            continue;
                        }
                        if a == b {
                            // gleiche Ecke: Übergabe aus dem Kleben
                            let d_ = match (rp.get(&i), rp.get(&o)) {
                                (Some(x), Some(y)) if !x.0.is_empty() && !y.0.is_empty() => hyp(*pfad_geom(&x.0).last().unwrap(), pfad_geom(&y.0)[0]),
                                _ => f64::NAN,
                            };
                            let st = if d_.is_nan() { "luecke" } else if d_ <= 0.5 { "ecke_direkt" } else { "ecke_luecke" };
                            if st == "ecke_luecke" && p.stummel_teile {
                                // Schritt 69: offene Ecke (Wege derselben Fläche treffen sich nicht) -> Paarfeld
                                let e = schritt(i, o, pk);
                                if ok(&e.0) {
                                    abbiegen.push((i, o, "ecke_paar".into(), format!("{:.1}", d_), e.3));
                                    continue;
                                }
                            }
                            abbiegen.push((i, o, st.into(), if d_.is_nan() { "ohne_pfad".into() } else { format!("{:.1}", d_) }, vec![]));
                            continue;
                        }
                        // gegen den Uhrzeigersinn: a -> a+1 -> ... -> b
                        let mut gut = true;
                        let mut grund = String::new();
                        let mut x = a;
                        while x != b {
                            let y = (x + 1) % k;
                            let st = hole(x, y, &mut schritte);
                            if !ok(&st) {
                                gut = false;
                                grund = format!("ccw {}->{}: {}", x, y, st);
                                break;
                            }
                            x = y;
                        }
                        if gut {
                            let mut geo = vec![];
                            let mut x = a;
                            while x != b {
                                let y = (x + 1) % k;
                                geo.extend(schritte[&(x, y)].3.clone());
                                x = y;
                            }
                            abbiegen.push((i, o, "ccw".into(), String::new(), geo));
                            continue;
                        }
                        // im Uhrzeigersinn: a -> a-1 -> ... -> b
                        let mut gut2 = true;
                        let mut grund2 = String::new();
                        let mut x = a;
                        while x != b {
                            let y = (x + k - 1) % k;
                            let st = hole(x, y, &mut schritte);
                            if !ok(&st) {
                                gut2 = false;
                                grund2 = format!("cw {}->{}: {}", x, y, st);
                                break;
                            }
                            x = y;
                        }
                        if gut2 {
                            let mut geo = vec![];
                            let mut x = a;
                            while x != b {
                                let y = (x + k - 1) % k;
                                geo.extend(schritte[&(x, y)].3.clone());
                                x = y;
                            }
                            abbiegen.push((i, o, "cw".into(), grund.clone(), geo));
                            continue;
                        }
                        // Paar
                        let e = schritt(i, o, pk);
                        if ok(&e.0) {
                            abbiegen.push((i, o, "paar".into(), format!("{}; {}", grund, grund2), e.3));
                        } else {
                            abbiegen.push((i, o, "luecke".into(), format!("{}; {}; paar: {}", grund, grund2, e.0), vec![]));
                        }
                    }
                }
                let ecken_ohne: Vec<(usize, usize, usize, bool, bool)> =
                    ecken.iter().enumerate().filter(|(_, e)| !pfad_da(e.0) || !pfad_da(e.1)).map(|(j, e)| (j, e.0, e.1, pfad_da(e.0), pfad_da(e.1))).collect();
                (v, pk, k, ecken, schritte, abbiegen, ecken_ohne, leitw, kfeld)
            })
            .collect();
        let mut n_ab: HashMap<String, usize> = HashMap::new();
        let mut n_ring = (0usize, 0usize);
        for (v, pk, k, ecken, schritte, abbiegen, ecken_ohne, leitw, kfeld) in &ergebnisse {
            for (i, o, g_) in leitw {
                let (ri_, rii) = rid_s(*i);
                let (ro_, roi) = rid_s(*o);
                ring_z.4.push(vec![Some(v.to_string()), ri_, rii, ro_, roi, if g_.is_finite() { Some(format!("{:.6}", g_)) } else { None }, None]);
            }
            for (kk, f) in kfeld {
                ring_z.4.push(vec![Some(v.to_string()), None, None, None, None, Some(format!("{:.6}", f)), mls(&[(*kk, *f >= 0.0)])]);
            }
            for ((x, y), e) in schritte {
                let (ri_, rii) = rid_s(ecken[*x].0);
                let (ro_, roi) = rid_s(ecken[*y].1);
                let dir = if *y == (x + 1) % k { "ccw" } else { "cw" };
                ring_z.0.push(vec![
                    Some(v.to_string()), Some(x.to_string()), Some(y.to_string()), Some(dir.into()), ri_, rii, ro_, roi, Some(e.0.clone()),
                    if e.1.is_nan() { None } else { Some(format!("{:.1}", e.1)) },
                    Some(format!("{:.1}", e.2)), Some(e.4.len().to_string()), mls(&e.3),
                ]);
            }
            let ring_ok = (0..*k).all(|x| schritte.get(&(x, (x + 1) % k)).map(|e| ok(&e.0)).unwrap_or(false));
            if ring_ok { n_ring.0 += 1 } else { n_ring.1 += 1 }
            let mut zahl: HashMap<&str, usize> = HashMap::new();
            for (i, o, st, grund, geo) in abbiegen {
                *n_ab.entry(st.clone()).or_insert(0) += 1;
                *zahl.entry(st.as_str()).or_insert(0) += 1;
                let (ri_, rii) = rid_s(*i);
                let (ro_, roi) = rid_s(*o);
                ring_z.1.push(vec![Some(v.to_string()), ri_, rii, ro_, roi, Some(st.clone()), if grund.is_empty() { None } else { Some(grund.clone()) }, mls(geo)]);
            }
            for (j, i, o, pi, po) in ecken_ohne {
                let (ri_, rii) = rid_s(*i);
                let (ro_, roi) = rid_s(*o);
                ring_z.3.push(vec![Some(v.to_string()), Some(j.to_string()), ri_, rii, ro_, roi, Some(pi.to_string()), Some(po.to_string())]);
            }
            let schritte_fehl = (0..*k).filter(|&x| !schritte.get(&(x, (x + 1) % k)).map(|e| ok(&e.0)).unwrap_or(false)).count();
            ring_z.2.push(vec![
                Some(v.to_string()), Some(k.to_string()), Some(ecken_ohne.len().to_string()), Some(ring_ok.to_string()), Some(schritte_fehl.to_string()),
                Some(zahl.get("ecke_direkt").copied().unwrap_or(0).to_string()), Some(zahl.get("ccw").copied().unwrap_or(0).to_string()),
                Some(zahl.get("cw").copied().unwrap_or(0).to_string()), Some(zahl.get("paar").copied().unwrap_or(0).to_string()),
                Some((zahl.get("luecke").copied().unwrap_or(0) + zahl.get("ecke_luecke").copied().unwrap_or(0)).to_string()),
                Some(format!("SRID=25833;POINT({:.2} {:.2})", pk[0], pk[1])),
            ]);
        }
        let mut nv: Vec<_> = n_ab.into_iter().collect();
        nv.sort();
        println!(
            "INDUKTION: Knotenring {} Knotenpunkte (Ring vollständig {}, unvollständig {}), Abbiegen {:?} ({:.1} s)",
            knoten.len(), n_ring.0, n_ring.1, nv, tr0.elapsed().as_secs_f64()
        );
        ring_z
    };
    let mut ring_z: RingZ = if p.knoten_ring && !p.stummel_teile { ring_lauf(&fz) } else { (vec![], vec![], vec![], vec![], vec![]) };

    let mut fz = fz;
    // Flussstreifen je RVN-Linie: Breite je 5-m-Bin = äußerste parallele Anlagen (|cos| >= 0.7, <= 25 m) rechts + links,
    // 6..40 m, mittig auf der Linie; Polygon rechts vorwärts, links zurück (Windungszahl +1: Ri 0 rechts vorwärts,
    // Ri 1 links rückwärts – gleichsinnig mit den Flächen rechts der beiden Richtungen)
    // Seitenbreiten je 5-m-Bin einer RVN-Linie: äußerste parallele Anlage rechts (dr) und links (dl), hat = Bin mit Anlage
    let breiten_von = |i: usize| -> (Vec<f64>, Vec<f64>, Vec<bool>) {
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
                    for gx in (x0 / zelle).floor() as i64..=(x1 / zelle).floor() as i64 {
                        for gy in (y0 / zelle).floor() as i64..=(y1 / zelle).floor() as i64 {
                            if let Some(v) = gitter.get(&(gx, gy)) {
                                kand.extend(v.iter().copied());
                            }
                        }
                    }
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
    };
    let streifen_von = |i: usize, rand: f64| -> Option<(Vec<P2>, [f64; 4])> {
            {
                let c = &lin[i].c;
                let cm = kum(c);
                let ll = *cm.last().unwrap();
                let (dr, dlm, hat) = breiten_von(i);
                let nb = dr.len();
                // rand < 0: feste Gesamtbreite -rand statt Straßenbreite
                let wb: Vec<f64> = if rand < 0.0 {
                    vec![-rand; nb]
                } else {
                    (0..nb).map(|b| if hat[b] { (dr[b] + dlm[b]).clamp(6.0, 40.0) } else { 6.0 }).collect()
                };
                let xs: Vec<f64> = c.iter().map(|q| q[0]).collect();
                let ys: Vec<f64> = c.iter().map(|q| q[1]).collect();
                let mut stat: Vec<f64> = vec![0.0];
                for b in 0..nb {
                    stat.push(((b as f64 + 0.5) * 5.0).min(ll));
                }
                stat.push(ll);
                let mut rechts = vec![];
                let mut links = vec![];
                for (j, &st) in stat.iter().enumerate() {
                    let b = if j == 0 { 0 } else { (j - 1).min(nb - 1) };
                    let h = wb[b] / 2.0 + rand.max(0.0);
                    let q = [crate::geo::interp(st, &cm, &xs), crate::geo::interp(st, &cm, &ys)];
                    let (_, _, t) = proj(q, c, &cm);
                    let nrm = [-t[1], t[0]];
                    rechts.push([q[0] - h * nrm[0], q[1] - h * nrm[1]]);
                    links.push([q[0] + h * nrm[0], q[1] + h * nrm[1]]);
                }
                let mut poly = rechts;
                poly.extend(links.into_iter().rev());
                poly.push(poly[0]);
                let mut bb = [f64::INFINITY, f64::INFINITY, f64::NEG_INFINITY, f64::NEG_INFINITY];
                for q in &poly {
                    bb = [bb[0].min(q[0]), bb[1].min(q[1]), bb[2].max(q[0]), bb[3].max(q[1])];
                }
                Some((poly, bb))
            }
    };
    // Seitenbreiten je Linie für das weiche Querprofil im Leitwert
    let breiten: Vec<(Vec<f64>, Vec<f64>, Vec<bool>)> =
        if p.quer_l > 0.0 { (0..nl).into_par_iter().map(|i| breiten_von(i)).collect() } else { vec![] };
    // Schritt 51: Halbstreifen je Halbkante auf der Flächenseite (RVN-Linie bis äußerste parallele Anlage + 1 m,
    // 3..26 m); gleiche Umlaufrichtung wie die Fläche (Inneres rechts), ihr Fluss wird von der Fläche abgezogen
    let halb: Vec<[Option<(Vec<P2>, [f64; 4])>; 2]> = if p.fluss_innen {
        (0..nl)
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
            .collect()
    } else {
        vec![]
    };
    let streifen: Vec<Option<(Vec<P2>, [f64; 4])>> =
        if p.streifen != 0.0 { (0..nl).into_par_iter().map(|i| streifen_von(i, 0.0)).collect() } else { vec![] };
    // Diagnose: Streifenpolygone je RVN-Linie (bei IND_DEBUG_FLAECHE) -> <schema>.streifen
    let streifen_z: Vec<Vec<Option<String>>> = if std::env::var("IND_DEBUG_FLAECHE").is_ok() {
        streifen
            .iter()
            .enumerate()
            .filter_map(|(i, x)| {
                let (poly, _) = x.as_ref()?;
                let pk: Vec<String> = poly.iter().map(|q| format!("{:.2} {:.2}", q[0], q[1])).collect();
                Some(vec![Some(lin[i].rid.to_string()), Some(format!("SRID=25833;POLYGON(({}))", pk.join(",")))])
            })
            .collect()
    } else {
        vec![]
    };
    // Brücken-Teilflächen: je Brücken-Linie ein Teil mit beiden Halbkanten und dem Streifen (+3 m) als Flusspolygon
    let mut teile = teile;
    let mut teil_of = teil_of;
    let mut ist_bteil: Vec<bool> = vec![false; teile.len()];
    if p.bruecke_flaeche {
        let bl: Vec<usize> = (0..nl).filter(|&i| bruecke[2 * i]).collect();
        let polys: Vec<Option<(Vec<P2>, [f64; 4])>> = bl.par_iter().map(|&i| streifen_von(i, if p.bruecke_breite > 0.0 { -p.bruecke_breite } else { 3.0 })).collect();
        for (&i, pg) in bl.iter().zip(polys) {
            if let Some((pg, _)) = pg {
                let ti = teile.len();
                let orig = teile[teil_of[2 * i]].orig;
                teile.push(Teil { darts: vec![2 * i, 2 * i + 1], schluss: None, aussen: false, orig, poly_fest: Some(pg) });
                ist_bteil.push(true);
                teil_of[2 * i] = ti;
                teil_of[2 * i + 1] = ti;
            }
        }
        println!("INDUKTION: {} Brücken-Teilflächen (Streifen)", teile.len() - ist_bteil.iter().filter(|&&b| !b).count());
    }
    // Linienfluss nur noch für Brücken ohne eigene Teilfläche
    let lin_br: Vec<bool> = (0..2 * nl).map(|d| bruecke[d] && !p.spuren_stummel && !(p.bruecke_flaeche && ist_bteil[teil_of[d]])).collect();

    // Schritt 54: alle RVN-Richtungen (Halbkanten mit Richtung) für die Kopplung des Flächenstroms
    let rr_g = p.schnitt_r;
    let darts_alle: Vec<(usize, Vec<P2>, Vec<f64>, [f64; 4], Vec<(P2, P2)>)> = if p.kopplung_global {
        let ungerichtet = std::env::var("IND_KOPPLUNG_UNGERICHTET").is_ok();
        (0..2 * nl)
            .filter(|&d| richtung(d).is_some() || (ungerichtet && richtung(d ^ 1).is_some()))
            .map(|d| {
                let g = dart_geom(d);
                let cm = kum(&g);
                let mut bb = [f64::INFINITY, f64::INFINITY, f64::NEG_INFINITY, f64::NEG_INFINITY];
                for q in &g {
                    bb = [bb[0].min(q[0]), bb[1].min(q[1]), bb[2].max(q[0]), bb[3].max(q[1])];
                }
                let st = abtasten(&g, 5.0);
                (d, g, cm, [bb[0] - rr_g, bb[1] - rr_g, bb[2] + rr_g, bb[3] + rr_g], st)
            })
            .collect()
    } else {
        vec![]
    };

    // ---- je Fläche
    let t0 = Instant::now();
    let band = p.band;
    let erg: Vec<FlErg> = teile
        .par_iter()
        .enumerate()
        .map(|(fi, teil)| {
            let tf = Instant::now();
            let zyk = &teil.darts;
            let mut poly: Vec<P2> = vec![];
            let nur_sg = zyk.iter().all(|&d| bruecke[d]);
            let weg_sg = |d: usize| p.ohne_sackgassen && teil.poly_fest.is_none() && !nur_sg && bruecke[d];
            for &d in zyk.iter().filter(|_| teil.poly_fest.is_none()).filter(|&&d| !weg_sg(d)) {
                let g = dart_geom(d);
                if let Some(l) = poly.last() {
                    if hyp(*l, g[0]) < 1e-9 {
                        poly.extend_from_slice(&g[1..]);
                        continue;
                    }
                }
                poly.extend_from_slice(&g);
            }
            if let Some(sl) = &teil.schluss {
                poly.extend_from_slice(&sl[1..]);
            }
            if let Some(pf) = &teil.poly_fest {
                poly = pf.clone();
            }
            if hyp(poly[0], *poly.last().unwrap()) > 1e-9 {
                poly.push(poly[0]);
            }
            let mut fl = 0.0;
            for w in poly.windows(2) {
                fl += w[0][0] * w[1][1] - w[1][0] * w[0][1];
            }
            fl *= 0.5;
            let umfang: f64 = zyk.iter().map(|&d| *kum(&lin[d / 2].c).last().unwrap()).sum();
            let mut e = FlErg {
                fi,
                flaeche: fl,
                umfang,
                n_knoten: 0,
                n_leiter: 0,
                engpass: 0.0,
                imax: 0.0,
                its: 0,
                zeit: 0.0,
                zu: HashMap::new(),
                je: HashMap::new(),
                jd: HashMap::new(),
                vk: HashMap::new(),
                je_glob: HashMap::new(),
                ds_kand: 0,
                ds_an: vec![],
                ds_offen: false,
                ecken_m: 0.0,
                fehler: None,
                aussen: teil.aussen,
                strom_z: vec![],
                umlauf_n: (0, 0),
                fluss: vec![],
                fluss_virt: vec![],
                alt: vec![],
            };
            if fl.abs() < 1.0 {
                e.fehler = Some("ohne Fläche".into());
                return e;
            }
            // Band: Leiter mit einem Abtastpunkt <= band vom Umlauf
            let mut kand: HashSet<u32> = HashSet::new();
            for w in poly.windows(2) {
                let (x0, x1) = (w[0][0].min(w[1][0]) - band, w[0][0].max(w[1][0]) + band);
                let (y0, y1) = (w[0][1].min(w[1][1]) - band, w[0][1].max(w[1][1]) + band);
                for gx in (x0 / zelle).floor() as i64..=(x1 / zelle).floor() as i64 {
                    for gy in (y0 / zelle).floor() as i64..=(y1 / zelle).floor() as i64 {
                        if let Some(v) = gitter.get(&(gx, gy)) {
                            kand.extend(v.iter().copied());
                        }
                    }
                }
            }
            // Segmentgitter des Umlaufs für Abstandsprüfung
            let mut sg: HashMap<(i64, i64), Vec<usize>> = HashMap::new();
            for (j, w) in poly.windows(2).enumerate() {
                let (x0, x1) = (w[0][0].min(w[1][0]) - band, w[0][0].max(w[1][0]) + band);
                let (y0, y1) = (w[0][1].min(w[1][1]) - band, w[0][1].max(w[1][1]) + band);
                for gx in (x0 / zelle).floor() as i64..=(x1 / zelle).floor() as i64 {
                    for gy in (y0 / zelle).floor() as i64..=(y1 / zelle).floor() as i64 {
                        sg.entry((gx, gy)).or_default().push(j);
                    }
                }
            }
            let nah = |q: P2| -> bool {
                if let Some(v) = sg.get(&((q[0] / zelle).floor() as i64, (q[1] / zelle).floor() as i64)) {
                    for &j in v {
                        if dist_seg(q, poly[j], poly[j + 1]) <= band {
                            return true;
                        }
                    }
                }
                false
            };
            let mut ls: Vec<usize> = kand
                .into_iter()
                .map(|k| k as usize)
                .filter(|&k| {
                    let l = &leiter[k];
                    l.c.iter().any(|&q| nah(q)) || abtasten(&l.c, 5.0).iter().any(|x| nah(x.0))
                })
                .collect();
            ls.sort_unstable();
            if ls.is_empty() {
                e.fehler = Some("kein Netz im Band".into());
                return e;
            }
            let mut lk: HashMap<usize, usize> = HashMap::new();
            for &k in &ls {
                for v in [leiter[k].a, leiter[k].b] {
                    let n = lk.len();
                    lk.entry(v).or_insert(n);
                }
            }
            let n = lk.len();
            // Brücken-Teilflächen: Zweirichtungskanten als zwei gerichtete Leiter, 1.5 m rechts der Fahrtrichtung
            // versetzt (ohne Versatz umschlösse ein Hin-und-zurück auf derselben Linie keinen Fluss); keine Seitenregel
            let mut split: Vec<usize> = vec![];
            if teil.poly_fest.is_some() && p.bruecke_spuren {
                let (a_, b_): (Vec<usize>, Vec<usize>) = ls.iter().partition(|&&k| leiter[k].r_rueck.is_some());
                split = a_;
                ls = b_;
            }
            let m0 = ls.len();
            // Stützleiter: je Halbkante der Fläche ein virtueller Leiter längs der RVN-Linie zwischen den nächsten
            // Bandknoten an ihren Enden, Widerstand Länge·stuetz; schließt den Umlauf über Netzlücken
            let mut virt: Vec<Leiter> = vec![];
            if p.stuetz > 0.0 {
                let mut kg: HashMap<(i64, i64), Vec<usize>> = HashMap::new();
                for &v in lk.keys() {
                    let q = kn_xy[v];
                    kg.entry(((q[0] / zelle).floor() as i64, (q[1] / zelle).floor() as i64)).or_default().push(v);
                }
                let naechst = |q: P2| -> Option<usize> {
                    let (cx, cy) = ((q[0] / zelle).floor() as i64, (q[1] / zelle).floor() as i64);
                    let mut best: Option<(f64, usize)> = None;
                    for gx in cx - 1..=cx + 1 {
                        for gy in cy - 1..=cy + 1 {
                            if let Some(v) = kg.get(&(gx, gy)) {
                                for &k in v {
                                    let d = hyp(kn_xy[k], q);
                                    if d <= band && best.map(|b| d < b.0).unwrap_or(true) {
                                        best = Some((d, k));
                                    }
                                }
                            }
                        }
                    }
                    best.map(|b| b.1)
                };
                for &d in zyk.iter().filter(|&&d| !weg_sg(d)) {
                    let g = dart_geom(d);
                    if let (Some(a), Some(b)) = (naechst(g[0]), naechst(*g.last().unwrap())) {
                        if a == b {
                            continue;
                        }
                        let mut c = vec![kn_xy[a]];
                        c.extend_from_slice(&g);
                        c.push(kn_xy[b]);
                        let len = (*kum(&c).last().unwrap()).max(0.5);
                        virt.push(Leiter {
                            kante: -1,
                            a,
                            b,
                            c,
                            len,
                            r_hin: len * p.stuetz,
                            r_rueck: Some(len * p.stuetz),
                            f_hin: "#stuetz".into(),
                            f_rueck: "#stuetz".into(),
                            laengs: true,
                        });
                    }
                }
            }
            // Schlussleiter der Außenstücke: über den Rahmen zwischen den Bandknoten an den Stückenden
            if let Some(sl) = &teil.schluss {
                let mut best_a: Option<(f64, usize)> = None;
                let mut best_b: Option<(f64, usize)> = None;
                for &v in lk.keys() {
                    let (da, db_) = (hyp(kn_xy[v], sl[0]), hyp(kn_xy[v], sl[sl.len() - 1]));
                    if best_a.map(|b| da < b.0).unwrap_or(true) {
                        best_a = Some((da, v));
                    }
                    if best_b.map(|b| db_ < b.0).unwrap_or(true) {
                        best_b = Some((db_, v));
                    }
                }
                if let (Some((_, a)), Some((_, b))) = (best_a, best_b) {
                    if a != b {
                        let mut c = vec![kn_xy[a]];
                        c.extend_from_slice(sl);
                        c.push(kn_xy[b]);
                        let len = (*kum(&c).last().unwrap()).max(0.5);
                        virt.push(Leiter {
                            kante: -2,
                            a,
                            b,
                            c,
                            len,
                            r_hin: len * 0.1,
                            r_rueck: Some(len * 0.1),
                            f_hin: "#rahmen".into(),
                            f_rueck: "#rahmen".into(),
                            laengs: true,
                        });
                    }
                }
            }
            // Schritt 55: Durchschlag-Kandidaten: je Bandknoten der nächste Bandknoten <= ds_max, den das reale Netz
            // nicht innerhalb ds_umweg · Abstand erreicht; virtueller Leiter Knoten -> Knoten (gerade), zunächst aus
            let ds_von = virt.len();
            if p.durchschlag {
                let mut nb_: Vec<Vec<(usize, f64)>> = vec![vec![]; n];
                let mut glob_: Vec<usize> = vec![0; n];
                for (&v, &i) in &lk {
                    glob_[i] = v;
                }
                for &k in &ls {
                    let (a, b) = (lk[&leiter[k].a], lk[&leiter[k].b]);
                    if a != b {
                        nb_[a].push((b, leiter[k].len));
                        nb_[b].push((a, leiter[k].len));
                    }
                }
                let dz = p.ds_max.max(1.0);
                let mut kg: HashMap<(i64, i64), Vec<usize>> = HashMap::new();
                for i in 0..n {
                    let q = kn_xy[glob_[i]];
                    kg.entry(((q[0] / dz).floor() as i64, (q[1] / dz).floor() as i64)).or_default().push(i);
                }
                let mut paare: HashSet<(usize, usize)> = HashSet::new();
                let reich = p.ds_umweg * p.ds_max;
                let mut dist = vec![f64::INFINITY; n];
                let mut besucht: Vec<usize> = vec![];
                for u in 0..n {
                    let qu = kn_xy[glob_[u]];
                    // Netzabstände ab u bis reich
                    for &x in &besucht {
                        dist[x] = f64::INFINITY;
                    }
                    besucht.clear();
                    dist[u] = 0.0;
                    besucht.push(u);
                    let mut h = BinaryHeap::new();
                    h.push(Hk(0.0, 0.0, u));
                    while let Some(Hk(negd, _, x)) = h.pop() {
                        let dx = -negd;
                        if dx > dist[x] || dx > reich {
                            continue;
                        }
                        for &(y, l) in &nb_[x] {
                            let c = dx + l;
                            if c < dist[y] && c <= reich {
                                if dist[y].is_infinite() {
                                    besucht.push(y);
                                }
                                dist[y] = c;
                                h.push(Hk(-c, 0.0, y));
                            }
                        }
                    }
                    let (cx, cy) = ((qu[0] / dz).floor() as i64, (qu[1] / dz).floor() as i64);
                    let mut best: Option<(f64, usize)> = None;
                    for gx in cx - 1..=cx + 1 {
                        for gy in cy - 1..=cy + 1 {
                            if let Some(v) = kg.get(&(gx, gy)) {
                                for &w in v {
                                    if w == u {
                                        continue;
                                    }
                                    let d = hyp(kn_xy[glob_[w]], qu);
                                    if d > p.ds_max || d < 0.5 || dist[w] <= p.ds_umweg * d {
                                        continue;
                                    }
                                    if best.map(|b| d < b.0).unwrap_or(true) {
                                        best = Some((d, w));
                                    }
                                }
                            }
                        }
                    }
                    if let Some((_, w)) = best {
                        paare.insert((u.min(w), u.max(w)));
                    }
                }
                let mut paare: Vec<(usize, usize)> = paare.into_iter().collect();
                paare.sort_unstable();
                for (u, w) in paare {
                    let (a, b) = (glob_[u], glob_[w]);
                    let c = vec![kn_xy[a], kn_xy[b]];
                    let len = hyp(c[0], c[1]).max(0.5);
                    virt.push(Leiter {
                        kante: -3,
                        a,
                        b,
                        c,
                        len,
                        r_hin: len * p.ds_r * 1000.0,
                        r_rueck: Some(len * p.ds_r * 1000.0),
                        f_hin: "#durchschlag".into(),
                        f_rueck: "#durchschlag".into(),
                        laengs: true,
                    });
                }
            }
            let ds_bis = virt.len();
            e.ds_kand = ds_bis - ds_von;
            let mut virt_real: Vec<Option<(usize, bool)>> = vec![None; virt.len()];
            for &k in &split {
                let lt = &leiter[k];
                let rev: Vec<P2> = lt.c.iter().rev().copied().collect();
                virt.push(Leiter {
                    kante: lt.kante,
                    a: lt.a,
                    b: lt.b,
                    c: versatz_rechts(&lt.c, 1.5),
                    len: lt.len,
                    r_hin: lt.r_hin,
                    r_rueck: None,
                    f_hin: lt.f_hin.clone(),
                    f_rueck: lt.f_rueck.clone(),
                    laengs: lt.laengs,
                });
                virt_real.push(Some((k, true)));
                virt.push(Leiter {
                    kante: lt.kante,
                    a: lt.b,
                    b: lt.a,
                    c: versatz_rechts(&rev, 1.5),
                    len: lt.len,
                    r_hin: lt.r_rueck.unwrap(),
                    r_rueck: None,
                    f_hin: lt.f_rueck.clone(),
                    f_rueck: lt.f_hin.clone(),
                    laengs: !lt.laengs,
                });
                virt_real.push(Some((k, false)));
            }
            let lc = |j: usize| -> &Leiter { if j < m0 { &leiter[ls[j]] } else { &virt[j - m0] } };
            // reale Kante hinter einem Leiter und Stromrichtung relativ zu deren a -> b
            let real = |j: usize, st: f64| -> Option<(usize, bool)> {
                if j < m0 {
                    Some((ls[j], st >= 0.0))
                } else {
                    virt_real[j - m0].map(|(k, h)| (k, if st >= 0.0 { h } else { !h }))
                }
            };
            let m = m0 + virt.len();
            e.n_knoten = n;
            e.n_leiter = m0;
            // EMK: Senkrechten-Schnitte des Umlaufs, Eimer je 10 m in x
            // Dichte b = 1: rot A = w (Windungszahl des Umlaufs) treibt den Strom in Umlaufrichtung (Fläche rechts)
            let b_dichte = 1.0;
            let eimer = 10.0;
            let mut ex: HashMap<i64, Vec<usize>> = HashMap::new();
            for (j, w) in poly.windows(2).enumerate() {
                if (w[1][0] - w[0][0]).abs() < 1e-12 {
                    continue;
                }
                let (x0, x1) = (w[0][0].min(w[1][0]), w[0][0].max(w[1][0]));
                for bx in (x0 / eimer).floor() as i64..=(x1 / eimer).floor() as i64 {
                    ex.entry(bx).or_default().push(j);
                }
            }
            let s_fn = |q: P2| -> f64 {
                let mut s = 0.0;
                if let Some(v) = ex.get(&((q[0] / eimer).floor() as i64)) {
                    for &j in v {
                        let (a, b) = (poly[j], poly[j + 1]);
                        let (x0, x1) = (a[0].min(b[0]), a[0].max(b[0]));
                        // halboffen [x0, x1)
                        if q[0] < x0 || q[0] >= x1 {
                            continue;
                        }
                        let t = (q[0] - a[0]) / (b[0] - a[0]);
                        let yc = a[1] + t * (b[1] - a[1]);
                        let sc = if b[0] < a[0] { 1.0 } else { -1.0 };
                        s += sc * q[1].min(yc);
                    }
                }
                s
            };
            // Streifen der Linien dieser Fläche (ohne Brücken), Dichte λ
            let mut st_idx: Vec<usize> = zyk.iter().filter(|&&d| !bruecke[d]).map(|&d| d / 2).collect();
            st_idx.sort_unstable();
            st_idx.dedup();
            let strs: Vec<&(Vec<P2>, [f64; 4])> =
                if streifen.is_empty() { vec![] } else { st_idx.iter().filter_map(|&i| streifen[i].as_ref()).collect() };
            let halbs: Vec<&(Vec<P2>, [f64; 4])> = if halb.is_empty() {
                vec![]
            } else {
                zyk.iter().filter(|&&d| !bruecke[d]).filter_map(|&d| halb[d / 2][d % 2].as_ref()).collect()
            };
            let eps: Vec<f64> = (0..m)
                .map(|j| {
                    let mut x = 0.0;
                    for (q, dv) in abtasten(&lc(j).c, p.schritt) {
                        let mut sv = b_dichte * s_fn(q);
                        for (hp, hb) in &halbs {
                            sv -= b_dichte * s_poly(q, hp, hb);
                        }
                        for (sp, bb) in &strs {
                            sv += p.streifen * s_poly(q, sp, bb);
                        }
                        x += -sv * dv[0];
                    }
                    x
                })
                .collect();
            let ia: Vec<usize> = (0..m).map(|j| lk[&lc(j).a]).collect();
            let ib: Vec<usize> = (0..m).map(|j| lk[&lc(j).b]).collect();
            let g_hin: Vec<f64> = (0..m).map(|j| 1.0 / lc(j).r_hin).collect();
            let g_rueck: Vec<f64> = (0..m)
                .map(|j| match lc(j).r_rueck {
                    Some(r) => 1.0 / r,
                    None => 1.0 / (lc(j).r_hin * p.diode),
                })
                .collect();
            let (mut g_hin, mut g_rueck) = (g_hin, g_rueck);
            if p.kern_sigma > 0.0 {
                // Schritt 50: Leitwert = Typ/Länge · (1 + β·k̄), k̄ = längengewichteter Kern des Abstands zur Flächenschleife
                let r3 = 3.0 * p.kern_sigma;
                let kern = |q: P2| -> f64 {
                    let mut dmin = f64::INFINITY;
                    if let Some(v) = sg.get(&((q[0] / zelle).floor() as i64, (q[1] / zelle).floor() as i64)) {
                        for &jj in v {
                            dmin = dmin.min(dist_seg(q, poly[jj], poly[jj + 1]));
                        }
                    }
                    if p.kern_streifen {
                        // Schritt 58: im Halbstreifen der Fläche (RVN-Linie bis äußerste parallele Anlage + 1 m) voller
                        // Kern, außerhalb Abstand zum Streifenrand
                        for (hp, hb) in &halbs {
                            if q[0] < hb[0] - r3 || q[0] > hb[2] + r3 || q[1] < hb[1] - r3 || q[1] > hb[3] + r3 {
                                continue;
                            }
                            if q[0] >= hb[0] && q[0] <= hb[2] && q[1] >= hb[1] && q[1] <= hb[3] && in_poly(q, hp) {
                                return 1.0;
                            }
                            for w in hp.windows(2) {
                                dmin = dmin.min(dist_seg(q, w[0], w[1]));
                            }
                        }
                    }
                    if dmin >= r3 { 0.0 } else { 1.0 - dmin * dmin / (r3 * r3) }
                };
                for j in 0..m0 {
                    let k_ = ls[j];
                    if p.kern_nur_rid && !mit_rid[k_] {
                        continue;
                    }
                    let l = lc(j);
                    let (mut sw, mut sl) = (0.0, 0.0);
                    for (q, dv) in abtasten(&l.c, 2.0) {
                        let lv = dv[0].hypot(dv[1]);
                        sl += lv;
                        sw += kern(q) * lv;
                    }
                    let f = 1.0 + p.beleg_beta * sw / sl.max(1e-9);
                    g_hin[j] *= f;
                    g_rueck[j] *= f;
                }
            }
            if p.quer_l > 0.0 {
                // weiches Querprofil: w = 1 bis zur Seitenbreite (mind. 3 m, höchstens 25 m), dann exp(-(d - Breite)/l),
                // über die Enden der Linie hinaus mit dem Längsabstand; je Leiter längengewichtet, Maximum über die
                // Linien der Fläche; Leitwertfaktor = max(Belegfaktor, 1 + beta·w)
                let reich = 25.0 + 5.0 * p.quer_l;
                let lq: Vec<(usize, Vec<f64>, [f64; 4])> = st_idx
                    .iter()
                    .map(|&i| {
                        let c = &lin[i].c;
                        let mut bb = [f64::INFINITY, f64::INFINITY, f64::NEG_INFINITY, f64::NEG_INFINITY];
                        for q in c {
                            bb = [bb[0].min(q[0]), bb[1].min(q[1]), bb[2].max(q[0]), bb[3].max(q[1])];
                        }
                        (i, kum(c), [bb[0] - reich, bb[1] - reich, bb[2] + reich, bb[3] + reich])
                    })
                    .collect();
                for j in 0..m0 {
                    let l = lc(j);
                    let (mut sw, mut sl) = (0.0, 0.0);
                    for (q, dv) in abtasten(&l.c, 5.0) {
                        let lv = dv[0].hypot(dv[1]);
                        sl += lv;
                        let mut w = 0.0f64;
                        for (i, cm, bb) in &lq {
                            if q[0] < bb[0] || q[0] > bb[2] || q[1] < bb[1] || q[1] > bb[3] {
                                continue;
                            }
                            let ll = *cm.last().unwrap();
                            let (s_, d, _) = proj_s(q, &lin[*i].c, cm);
                            let (dr, dl, _) = &breiten[*i];
                            let b = ((s_.clamp(0.0, ll) / 5.0) as usize).min(dr.len() - 1);
                            let h = (if d < 0.0 { dr[b] } else { dl[b] }).clamp(3.0, 25.0);
                            let aus = if s_ < 0.0 { -s_ } else if s_ > ll { s_ - ll } else { 0.0 };
                            let dd = (d.abs() - h).max(0.0).hypot(aus);
                            w = w.max((-dd / p.quer_l).exp());
                        }
                        sw += w * lv;
                    }
                    let f = 1.0 + p.quer_beta * sw / sl.max(1e-9);
                    let b_hin = 1.0 / l.r_hin;
                    if f * b_hin > g_hin[j] {
                        g_hin[j] = f * b_hin;
                    }
                    let b_rueck = match l.r_rueck {
                        Some(r) => 1.0 / r,
                        None => 1.0 / (l.r_hin * p.diode),
                    };
                    if f * b_rueck > g_rueck[j] {
                        g_rueck[j] = f * b_rueck;
                    }
                }
            }
            let g_mittel = g_hin.iter().sum::<f64>() / m as f64;
            let mut g = g_hin.clone();
            let mut strom = vec![0.0; m];
            let mut its = 0;
            let emk_fl = fl.abs().max(1e-9);
            let mut ds_an = vec![false; ds_bis - ds_von];
            let max_it = if p.durchschlag { 12 + (ds_bis - ds_von).min(40) } else { 12 };
            let mut konvergiert = false;
            for it in 0..max_it {
                its = it + 1;
                let mut diag = vec![1e-7 * g_mittel; n];
                let mut tr: Vec<Triplet<usize, usize, f64>> = Vec::with_capacity(m + n);
                let mut rhs = vec![0.0; n];
                for j in 0..m {
                    let (a, b) = (ia[j], ib[j]);
                    if a == b {
                        continue;
                    }
                    diag[a] += g[j];
                    diag[b] += g[j];
                    let (r, c) = if a > b { (a, b) } else { (b, a) };
                    tr.push(Triplet { row: r, col: c, val: -g[j] });
                    rhs[a] -= g[j] * eps[j];
                    rhs[b] += g[j] * eps[j];
                }
                for (i, &dv) in diag.iter().enumerate() {
                    tr.push(Triplet { row: i, col: i, val: dv });
                }
                let mat = match SparseColMat::<usize, f64>::try_new_from_triplets(n, n, &tr) {
                    Ok(x) => x,
                    Err(_) => {
                        e.fehler = Some("Matrix".into());
                        return e;
                    }
                };
                let llt = match mat.sp_cholesky(Side::Lower) {
                    Ok(x) => x,
                    Err(_) => {
                        e.fehler = Some("Cholesky".into());
                        return e;
                    }
                };
                let mut x = Mat::<f64>::from_fn(n, 1, |i, _| rhs[i]);
                llt.solve_in_place(x.as_mut());
                for j in 0..m {
                    strom[j] = g[j] * (x[(ia[j], 0)] - x[(ib[j], 0)] + eps[j]);
                }
                // Durchschlag: stärkste Lücke über der Schwelle zündet (bleibt an)
                let mut zuend = false;
                if p.durchschlag {
                    let mut best: Option<(f64, usize)> = None;
                    for (t, an) in ds_an.iter().enumerate() {
                        if *an {
                            continue;
                        }
                        let j = m0 + ds_von + t;
                        let d = lc(j).len;
                        let v = (x[(ia[j], 0)] - x[(ib[j], 0)] + eps[j]).abs();
                        let schwelle = if p.ds_log { p.ds_f0 + p.ds_a * (1.0 + d / p.ds_d0).ln() } else { p.ds_f0 + p.ds_a * d } * emk_fl;
                        if v > schwelle && best.map(|b| v / schwelle > b.0).unwrap_or(true) {
                            best = Some((v / schwelle, t));
                        }
                    }
                    if let Some((_, t)) = best {
                        ds_an[t] = true;
                        let j = m0 + ds_von + t;
                        g_hin[j] = 1.0 / (lc(j).len * p.ds_r);
                        g_rueck[j] = g_hin[j];
                        zuend = true;
                    }
                }
                if p.durchschlag && std::env::var("IND_DS_TOP").map(|v| v == fi.to_string()).unwrap_or(false) {
                    let mut l_: Vec<(f64, f64, f64, P2, P2)> = ds_an
                        .iter()
                        .enumerate()
                        .map(|(t, _)| {
                            let j = m0 + ds_von + t;
                            let d = lc(j).len;
                            let v = (x[(ia[j], 0)] - x[(ib[j], 0)] + eps[j]).abs();
                            let schwelle = if p.ds_log { p.ds_f0 + p.ds_a * (1.0 + d / p.ds_d0).ln() } else { p.ds_f0 + p.ds_a * d } * emk_fl;
                            (v / schwelle, v / emk_fl, d, lc(j).c[0], lc(j).c[1])
                        })
                        .collect();
                    l_.sort_by(|a, b| b.0.partial_cmp(&a.0).unwrap());
                    for z in l_.iter().take(8) {
                        eprintln!("DS_TOP it {} v/schwelle {:.3} v/emk {:.3} d {:.1} a {:.0},{:.0} b {:.0},{:.0}", it, z.0, z.1, z.2, z.3[0], z.3[1], z.4[0], z.4[1]);
                    }
                }
                let neu: Vec<f64> = (0..m).map(|j| if strom[j] >= 0.0 { g_hin[j] } else { g_rueck[j] }).collect();
                if neu == g && !zuend {
                    konvergiert = true;
                    break;
                }
                g = neu;
            }
            e.its = its;
            if p.durchschlag {
                e.ds_offen = !konvergiert;
                for (t, an) in ds_an.iter().enumerate() {
                    if *an {
                        let l = lc(m0 + ds_von + t);
                        e.ds_an.push((l.len, l.c.clone()));
                    }
                }
            }
            if p.kuerzeste && p.stummel_teile {
                // Schritt 73: statt des Flächenstroms die günstigsten Kreise um die Fläche (Innenpunkt wie im Schnitt)
                let mut bbp = [f64::INFINITY, f64::INFINITY, f64::NEG_INFINITY, f64::NEG_INFINITY];
                for q in &poly {
                    bbp = [bbp[0].min(q[0]), bbp[1].min(q[1]), bbp[2].max(q[0]), bbp[3].max(q[1])];
                }
                let innen_p = |q: P2| -> bool {
                    let mut c = false;
                    for w in poly.windows(2) {
                        if (w[0][1] > q[1]) != (w[1][1] > q[1]) {
                            let x = w[0][0] + (q[1] - w[0][1]) / (w[1][1] - w[0][1]) * (w[1][0] - w[0][0]);
                            if x > q[0] {
                                c = !c;
                            }
                        }
                    }
                    c
                };
                let rand_d = |q: P2| -> f64 { poly.windows(2).map(|w| dist_seg(q, w[0], w[1])).fold(f64::INFINITY, f64::min) };
                let mut pz: Option<(f64, P2)> = None;
                for gx in 0..24 {
                    for gy in 0..24 {
                        let q = [bbp[0] + (gx as f64 + 0.5) / 24.0 * (bbp[2] - bbp[0]), bbp[1] + (gy as f64 + 0.5) / 24.0 * (bbp[3] - bbp[1])];
                        if innen_p(q) {
                            let d = rand_d(q);
                            if pz.map(|b| d > b.0).unwrap_or(true) {
                                pz = Some((d, q));
                            }
                        }
                    }
                }
                let kreuz = |c: &[P2], q: P2| -> i32 {
                    let mut s_ = 0;
                    for w in c.windows(2) {
                        if (w[0][1] > q[1]) != (w[1][1] > q[1]) {
                            let x = w[0][0] + (q[1] - w[0][1]) / (w[1][1] - w[0][1]) * (w[1][0] - w[0][0]);
                            if x > q[0] {
                                s_ += if w[1][1] > w[0][1] { 1 } else { -1 };
                            }
                        }
                    }
                    s_
                };
                if let Some((_, pq)) = pz {
                    let s_poly_ = kreuz(&poly, pq);
                    if s_poly_ != 0 {
                        let nk: Vec<i32> = (0..m).map(|j| kreuz(&lc(j).c, pq)).collect();
                        let neu = kuerzeste_kreise(n, &ia, &ib, &g_hin, &g_rueck, &nk, s_poly_.signum(), 5);
                        if neu.iter().any(|x| *x != 0.0) {
                            strom = neu;
                        }
                    }
                }
            }
            e.imax = strom.iter().fold(0.0f64, |a, &b| a.max(b.abs()));
            // IND_DEBUG_FLAECHE: eine oder mehrere Flächen (Komma-getrennt)
            let dbg_fl = std::env::var("IND_DEBUG_FLAECHE")
                .map(|x| x.split(',').filter_map(|y| y.trim().parse::<usize>().ok()).any(|y| y == fi))
                .unwrap_or(false);
            if dbg_fl {
                for j in 0..m {
                    let l = lc(j);
                    e.strom_z.push(vec![
                        Some(fi.to_string()),
                        Some(l.kante.to_string()),
                        Some(l.laengs.to_string()),
                        Some(format!("{:.5}", strom[j])),
                        Some(format!("{:.3}", eps[j])),
                        Some(format!("{:.6}", g_hin[j])),
                        Some(format!("{:.6}", g_rueck[j])),
                        Some(format!("{:.2}", l.len)),
                        Some((j >= m0).to_string()),
                        Some(wkt(&l.c)),
                    ]);
                }
            }
            if let Ok(dk) = std::env::var("IND_DEBUG_KANTEN") {
                // Diagnose: Strom und EMK ausgewählter Kanten
                let ks: Vec<i64> = dk.split(',').filter_map(|x| x.parse().ok()).collect();
                for j in 0..m {
                    if ks.contains(&lc(j).kante) {
                        println!("DEBUG Fläche {} Kante {} I {:.4} eps {:.2} r {:.1}", fi, lc(j).kante, strom[j], eps[j], lc(j).r_hin);
                    }
                }
            }
            // Halbkanten der Fläche für die Zuordnung
            let dl: Vec<(usize, Vec<P2>, Vec<f64>, [f64; 4])> = zyk
                .iter()
                .filter(|&&d| !bruecke[d] || teil.poly_fest.is_some() || p.spuren_stummel)
                .map(|&d| {
                    let g = dart_geom(d);
                    let cm = kum(&g);
                    let mut bb = [f64::INFINITY, f64::INFINITY, f64::NEG_INFINITY, f64::NEG_INFINITY];
                    for q in &g {
                        bb = [bb[0].min(q[0]), bb[1].min(q[1]), bb[2].max(q[0]), bb[3].max(q[1])];
                    }
                    (d, g, cm, [bb[0] - band, bb[1] - band, bb[2] + band, bb[3] + band])
                })
                .collect();
            let zuordnen = |j: usize| -> Option<usize> {
                if j >= m0 {
                    return None;
                }
                let l = lc(j);
                let c: Vec<P2> = if strom[j] >= 0.0 { l.c.clone() } else { l.c.iter().rev().copied().collect() };
                let st = abtasten(&c, 5.0);
                let mut anteil: HashMap<usize, f64> = HashMap::new();
                let mut ges = 0.0;
                for (q, v) in &st {
                    let lv = v[0].hypot(v[1]);
                    ges += lv;
                    let mut best: Option<(f64, usize)> = None;
                    for (di, (_, g, cm, bb)) in dl.iter().enumerate() {
                        if q[0] < bb[0] || q[0] > bb[2] || q[1] < bb[1] || q[1] > bb[3] {
                            continue;
                        }
                        let (s, dd, t) = proj(*q, g, cm);
                        if dd > band || s < 0.0 || s > *cm.last().unwrap() || v[0] * t[0] + v[1] * t[1] < 0.5 * lv {
                            continue;
                        }
                        if best.map(|b| dd < b.0).unwrap_or(true) {
                            best = Some((dd, di));
                        }
                    }
                    if let Some((_, di)) = best {
                        *anteil.entry(di).or_insert(0.0) += lv;
                    }
                }
                anteil.into_iter().filter(|x| x.1 > 0.5 * ges).max_by(|a, b| a.1.partial_cmp(&b.1).unwrap()).map(|x| x.0)
            };
            if p.kopplung_global {
                // Schritt 54: jeder reale Leiter des Flächenstroms zur RVN-Richtung (beliebiger Fläche), die er am
                // stärksten antreibt: Kopplung Σ (v_t · v_d) / max(r, 5 m), r < schnitt_r, nur positiv. Bins wie
                // die Lesart strom (Abtastpunkt auf diese Richtung projiziert, Band, Station in [0, L), vorwärts).
                let mut bbf = [f64::INFINITY, f64::INFINITY, f64::NEG_INFINITY, f64::NEG_INFINITY];
                for j in 0..m {
                    for q in &lc(j).c {
                        bbf = [bbf[0].min(q[0]), bbf[1].min(q[1]), bbf[2].max(q[0]), bbf[3].max(q[1])];
                    }
                }
                let kand: Vec<usize> = (0..darts_alle.len())
                    .filter(|&i| {
                        let bb = &darts_alle[i].3;
                        !(bb[2] < bbf[0] || bb[0] > bbf[2] || bb[3] < bbf[1] || bb[1] > bbf[3])
                    })
                    .collect();
                for j in 0..m {
                    if strom[j].abs() < 1e-12 {
                        continue;
                    }
                    if real(j, strom[j]).is_none() {
                        continue;
                    }
                    let l = lc(j);
                    let hin = strom[j] >= 0.0;
                    let f = if hin { &l.f_hin } else { &l.f_rueck };
                    if f.starts_with('#') {
                        continue;
                    }
                    let c: Vec<P2> = if hin { l.c.clone() } else { l.c.iter().rev().copied().collect() };
                    let st = abtasten(&c, 5.0);
                    let mut bbj = [f64::INFINITY, f64::INFINITY, f64::NEG_INFINITY, f64::NEG_INFINITY];
                    for q in &c {
                        bbj = [bbj[0].min(q[0]), bbj[1].min(q[1]), bbj[2].max(q[0]), bbj[3].max(q[1])];
                    }
                    let pro_punkt = std::env::var("IND_KOPPLUNG_PUNKT").is_ok();
                    // Gruppen von Abtastpunkten: je Punkt einzeln oder der ganze Leiter
                    let gruppen: Vec<Vec<usize>> = if pro_punkt { (0..st.len()).map(|x| vec![x]).collect() } else { vec![(0..st.len()).collect()] };
                    for gr in gruppen {
                        let mut bbg = [f64::INFINITY, f64::INFINITY, f64::NEG_INFINITY, f64::NEG_INFINITY];
                        for &x in &gr {
                            let q = st[x].0;
                            bbg = [bbg[0].min(q[0]), bbg[1].min(q[1]), bbg[2].max(q[0]), bbg[3].max(q[1])];
                        }
                        let _ = bbj;
                        let mut best: Option<(f64, usize)> = None;
                        for &i in &kand {
                            let (_, _, _, bb, sa) = &darts_alle[i];
                            if bb[2] < bbg[0] || bb[0] > bbg[2] || bb[3] < bbg[1] || bb[1] > bbg[3] {
                                continue;
                            }
                            let mut acc = 0.0;
                            for &x in &gr {
                                let (q, v) = st[x];
                                for (qs, vs) in sa {
                                    let r_ = (q[0] - qs[0]).hypot(q[1] - qs[1]);
                                    if r_ < rr_g {
                                        acc += (v[0] * vs[0] + v[1] * vs[1]) / r_.max(5.0);
                                    }
                                }
                            }
                            if acc > 0.0 && best.map(|b| acc > b.0).unwrap_or(true) {
                                best = Some((acc, i));
                            }
                        }
                        let i = match best {
                            Some(b) => b.1,
                            None => continue,
                        };
                        let (d0, g, cm, _, _) = &darts_alle[i];
                        // ungerichtet: Gegenrichtung einer Einbahn zählt für deren einzige Richtung (Station gespiegelt)
                        let gegen = richtung(*d0).is_none();
                        let d = if gegen { *d0 ^ 1 } else { *d0 };
                        let ll = *cm.last().unwrap();
                        let nb = ((ll / 5.0).ceil() as usize).max(1);
                        for &x in &gr {
                            let (q, v) = st[x];
                            let lv = v[0].hypot(v[1]);
                            let (s0, dd, t) = proj(q, g, cm);
                            if dd > band || s0 < 0.0 || s0 >= ll {
                                continue;
                            }
                            let fwd = (v[0] * t[0] + v[1] * t[1]) / lv.max(1e-9);
                            if fwd <= 0.0 {
                                continue;
                            }
                            let s_ = if gegen { (ll - s0).clamp(0.0, ll - 1e-6) } else { s0 };
                            let v_ = e.je_glob.entry(d).or_insert_with(|| vec![HashMap::new(); nb]);
                            let b = ((s_ / 5.0).floor() as usize).min(nb - 1);
                            *v_[b].entry(f.clone()).or_insert(0.0) += strom[j].abs() * fwd * lv / 5.0;
                        }
                    }
                }
            }
            {
                // Vorwärtsstrom je Halbkante, Bin und Form über alle realen Leiter (nächste Halbkantenlinie je Abtastpunkt)
                for j in 0..m {
                    if strom[j].abs() < 1e-12 {
                        continue;
                    }
                    let (kg, hin_g) = match real(j, strom[j]) {
                        Some(x) => x,
                        None => continue,
                    };
                    let l = lc(j);
                    let hin = strom[j] >= 0.0;
                    let f = if hin { &l.f_hin } else { &l.f_rueck };
                    let sonder = f.starts_with('#');
                    let c: Vec<P2> = if hin { l.c.clone() } else { l.c.iter().rev().copied().collect() };
                    for (q, v) in abtasten(&c, 5.0) {
                        let lv = v[0].hypot(v[1]);
                        let mut best: Option<(f64, usize, f64, f64)> = None;
                        for (di, (_, g, cm, bb)) in dl.iter().enumerate() {
                            if q[0] < bb[0] || q[0] > bb[2] || q[1] < bb[1] || q[1] > bb[3] {
                                continue;
                            }
                            let (s_, dd, t) = proj(q, g, cm);
                            if dd > band || s_ < 0.0 || s_ >= *cm.last().unwrap() {
                                continue;
                            }
                            if best.map(|b| dd < b.0).unwrap_or(true) {
                                best = Some((dd, di, s_, (v[0] * t[0] + v[1] * t[1]) / lv.max(1e-9)));
                            }
                        }
                        if let Some((dd0, di, s_, fwd)) = best {
                            if fwd <= 0.0 {
                                continue;
                            }
                            let d = dl[di].0;
                            let ent = e.vk.entry(d).or_default().entry(kg).or_insert((hin_g, 0.0));
                            ent.1 = ent.1.max(strom[j].abs() * fwd);
                            if sonder {
                                continue;
                            }
                            let nb = ((*dl[di].2.last().unwrap() / 5.0).ceil() as usize).max(1);
                            let v_ = e.je.entry(d).or_insert_with(|| vec![HashMap::new(); nb]);
                            let b = ((s_ / 5.0).floor() as usize).min(nb - 1);
                            let w_ = strom[j].abs() * fwd * lv / 5.0;
                            *v_[b].entry(f.clone()).or_insert(0.0) += w_;
                            let vd = e.jd.entry(d).or_insert_with(|| vec![HashMap::new(); nb]);
                            *vd[b].entry(f.clone()).or_insert(0.0) += w_ * dd0;
                        }
                    }
                }
            }
            if p.lesart_fluss {
                // Schritt 49: Lesart je Richtung aus dem erhaltenen Flächenstrom. Leiter nach Stromvorzeichen gerichtet
                // (Kirchhoff gilt je Knoten); Zelle eines Knotens = nächste Halbkante der Fläche (Brücken-Teilflächen:
                // Seite rechts der Halbkante). Weg je Richtung vom Eintritt aus einer Nachbarzelle (erste Hälfte) bis
                // zum Austritt in eine Nachbarzelle (zweite Hälfte), Kosten Länge·Imax/|I|; später Eintritt bzw.
                // früher Austritt kostet die fehlenden Meter. Der Austrittsleiter gehört zum Weg, damit sich
                // aufeinanderfolgende Richtungen im Übergabeknoten treffen.
                let imax = e.imax.max(1e-12);
                for j in 0..m {
                    if strom[j] == 0.0 {
                        continue;
                    }
                    match real(j, strom[j]) {
                        Some((k, hin)) => e.fluss.push((k, if hin { strom[j].abs() } else { -strom[j].abs() })),
                        None => e.fluss_virt.push((lc(j).a, lc(j).b, strom[j], lc(j).len)),
                    }
                }
                let mut loc_xy = vec![[0.0f64, 0.0]; n];
                for (&v, &i) in &lk {
                    loc_xy[i] = kn_xy[v];
                }
                let fest = teil.poly_fest.is_some();
                let zelle_k: Vec<Option<usize>> = (0..n)
                    .map(|i| {
                        let q = loc_xy[i];
                        let mut best: Option<(f64, usize)> = None;
                        for (di, (_, g, cm, bb)) in dl.iter().enumerate() {
                            if q[0] < bb[0] || q[0] > bb[2] || q[1] < bb[1] || q[1] > bb[3] {
                                continue;
                            }
                            let ll = *cm.last().unwrap();
                            let (s_, dd, _) = proj_s(q, g, cm);
                            let aus = if s_ < 0.0 { -s_ } else if s_ > ll { s_ - ll } else { 0.0 };
                            let mut key = dd.abs().hypot(aus);
                            if fest && dd > 0.0 {
                                key += 1e4;
                            }
                            if best.map(|b| key < b.0).unwrap_or(true) {
                                best = Some((key, di));
                            }
                        }
                        best.map(|b| b.1)
                    })
                    .collect();
                let pfeil: Vec<Option<(usize, usize)>> = (0..m)
                    .map(|j| {
                        if strom[j].abs() < 1e-9 * imax || ia[j] == ib[j] {
                            None
                        } else if strom[j] > 0.0 {
                            Some((ia[j], ib[j]))
                        } else {
                            Some((ib[j], ia[j]))
                        }
                    })
                    .collect();
                let mut adj_f: Vec<Vec<(usize, usize)>> = vec![vec![]; n];
                for j in 0..m {
                    if let Some((u, v)) = pfeil[j] {
                        adj_f[u].push((v, j));
                    }
                }
                let kost = |j: usize| -> f64 { lc(j).len.max(0.1) * imax / strom[j].abs() };
                // Schritt 57 mit Rückfall: Richtungen aus den Kreisen, nach der Zellen-Lesart eingesetzt
                let mut topo_zu: Option<HashMap<usize, (Vec<(usize, bool)>, usize)>> = None;
                if p.schnitt_topo {
                    // Schritt 57: topologischer Schnitt. Sektoren = Mittelachsen-Zerlegung der Fläche (jeder Punkt gehört
                    // zur nächsten Seite: Halbkanten in Umlaufreihenfolge, dahinter der Rahmen). Der Strom wird gierig in
                    // Kreise mit Umlaufzahl 1 zerlegt (günstigster Kreis auf dem Reststrom, Kosten Länge·Imax/I_rest,
                    // Gewicht = Engpass, abziehen, wiederholen). Jeder Kreis wird an seinen Netto-Übergängen zwischen den
                    // Sektoren geschnitten (Aufstieg mit laufendem Maximum: Rückschritte bleiben im aktuellen Stück).
                    // Je Richtung: Alternativen = verschiedene Stücke, Gewicht = Summe der Kreisgewichte; gewählt das schwerste.
                    let mut bbp = [f64::INFINITY, f64::INFINITY, f64::NEG_INFINITY, f64::NEG_INFINITY];
                    for q in &poly {
                        bbp = [bbp[0].min(q[0]), bbp[1].min(q[1]), bbp[2].max(q[0]), bbp[3].max(q[1])];
                    }
                    let innen_p = |q: P2| -> bool {
                        let mut c = false;
                        for w in poly.windows(2) {
                            if (w[0][1] > q[1]) != (w[1][1] > q[1]) {
                                let x = w[0][0] + (q[1] - w[0][1]) / (w[1][1] - w[0][1]) * (w[1][0] - w[0][0]);
                                if x > q[0] {
                                    c = !c;
                                }
                            }
                        }
                        c
                    };
                    let seg_d = |q: P2, a: P2, b: P2| -> f64 {
                        let (abx, aby) = (b[0] - a[0], b[1] - a[1]);
                        let l2 = (abx * abx + aby * aby).max(1e-12);
                        let t = (((q[0] - a[0]) * abx + (q[1] - a[1]) * aby) / l2).clamp(0.0, 1.0);
                        (q[0] - a[0] - t * abx).hypot(q[1] - a[1] - t * aby)
                    };
                    let rand_d = |q: P2| -> f64 { poly.windows(2).map(|w| seg_d(q, w[0], w[1])).fold(f64::INFINITY, f64::min) };
                    let mut pz: Option<(f64, P2)> = None;
                    let ng = 24;
                    for gx in 0..ng {
                        for gy in 0..ng {
                            let q = [
                                bbp[0] + (gx as f64 + 0.5) / ng as f64 * (bbp[2] - bbp[0]),
                                bbp[1] + (gy as f64 + 0.5) / ng as f64 * (bbp[3] - bbp[1]),
                            ];
                            if innen_p(q) {
                                let d = rand_d(q);
                                if pz.map(|b| d > b.0).unwrap_or(true) {
                                    pz = Some((d, q));
                                }
                            }
                        }
                    }
                    let kreuz = |c: &[P2], q: P2| -> i32 {
                        let mut s_ = 0;
                        for w in c.windows(2) {
                            if (w[0][1] > q[1]) != (w[1][1] > q[1]) {
                                let x = w[0][0] + (q[1] - w[0][1]) / (w[1][1] - w[0][1]) * (w[1][0] - w[0][0]);
                                if x > q[0] {
                                    s_ += if w[1][1] > w[0][1] { 1 } else { -1 };
                                }
                            }
                        }
                        s_
                    };
                    // Seiten in Umlaufreihenfolge (Rahmen ohne Ausgabe)
                    let mut seiten: Vec<(Option<usize>, Vec<P2>, [f64; 4])> = dl.iter().map(|(d, g, _, bb)| (Some(*d), g.clone(), *bb)).collect();
                    if let Some(sl) = &teil.schluss {
                        seiten.push((None, sl.clone(), [f64::NEG_INFINITY, f64::NEG_INFINITY, f64::INFINITY, f64::INFINITY]));
                    }
                    let ks = seiten.len();
                    let sektor = |q: P2, v: P2| -> usize {
                        let mut best = (f64::INFINITY, 0usize);
                        for (k, (_, g, _)) in seiten.iter().enumerate() {
                            for w in g.windows(2) {
                                let mut d = seg_d(q, w[0], w[1]);
                                if p.spuren && v[0] * (w[1][0] - w[0][0]) + v[1] * (w[1][1] - w[0][1]) < 0.0 {
                                    d += 0.5;
                                }
                                if d < best.0 {
                                    best = (d, k);
                                }
                            }
                        }
                        best.1
                    };
                    let eps_r = 1e-6 * imax;
                    let mut rest: Vec<f64> = (0..m).map(|j| if pfeil[j].is_some() { strom[j].abs() } else { 0.0 }).collect();
                    let mut zyklen: Vec<(f64, Vec<usize>)> = vec![];
                    let mut phi0 = 0.0;
                    if let (Some((_, pq)), true) = (pz, ks >= 2) {
                        let s_poly_ = kreuz(&poly, pq);
                        if s_poly_ != 0 {
                            let nk: Vec<i32> = (0..m)
                                .map(|j| match pfeil[j] {
                                    Some(_) => kreuz(&lc(j).c, pq) * if strom[j] > 0.0 { 1 } else { -1 },
                                    None => 0,
                                })
                                .collect();
                            let fluss_strahl = |r_: &[f64]| -> f64 { (0..m).map(|j| (nk[j] * s_poly_) as f64 * r_[j]).sum::<f64>() };
                            phi0 = fluss_strahl(&rest);
                            const NW: usize = 7;
                            const OFF: i32 = 3;
                            for _ in 0..p.topo_n {
                                let aus_f: Vec<f64> = adj_f.iter().map(|a| a.iter().filter(|x| rest[x.1] > eps_r).map(|x| rest[x.1]).sum::<f64>()).collect();
                                let mut naht: Vec<usize> = (0..m).filter(|&j| nk[j] == s_poly_ && rest[j] > eps_r).collect();
                                naht.sort_by(|a, b| rest[*b].partial_cmp(&rest[*a]).unwrap());
                                naht.truncate(6);
                                let mut best: Option<(f64, Vec<usize>)> = None;
                                for &j0 in &naht {
                                    let (t0, h0) = pfeil[j0].unwrap();
                                    let ns = n * NW;
                                    let mut dist = vec![f64::INFINITY; ns];
                                    let mut vor = vec![(usize::MAX, usize::MAX); ns];
                                    let mut h = BinaryHeap::new();
                                    let s0 = h0 * NW + (nk[j0] + OFF) as usize;
                                    let ziel = t0 * NW + (s_poly_ + OFF) as usize;
                                    dist[s0] = 0.0;
                                    h.push(Hk(0.0, 0.0, s0));
                                    if p.pfad_wahl == 2 {
                                        h.clear();
                                        let mut x = s0;
                                        let mut bes: HashSet<usize> = HashSet::new();
                                        bes.insert(s0);
                                        while x != ziel {
                                            let (u, wu) = (x / NW, (x % NW) as i32 - OFF);
                                            let mut bj: Option<(usize, usize)> = None;
                                            for &(v, j) in &adj_f[u] {
                                                if j == j0 || rest[j] <= eps_r {
                                                    continue;
                                                }
                                                let wv = wu + nk[j];
                                                if wv < -OFF || wv > OFF {
                                                    continue;
                                                }
                                                let y = v * NW + (wv + OFF) as usize;
                                                if bes.contains(&y) {
                                                    continue;
                                                }
                                                if bj.map(|b| rest[j] > rest[b.1]).unwrap_or(true) {
                                                    bj = Some((y, j));
                                                }
                                            }
                                            match bj {
                                                Some((y, j)) => {
                                                    vor[y] = (x, j);
                                                    dist[y] = dist[x] + 1.0;
                                                    bes.insert(y);
                                                    x = y;
                                                }
                                                None => break,
                                            }
                                        }
                                    }
                                    while let Some(Hk(negd, _, x)) = h.pop() {
                                        let du = -negd;
                                        if du > dist[x] {
                                            continue;
                                        }
                                        if x == ziel {
                                            break;
                                        }
                                        let (u, wu) = (x / NW, (x % NW) as i32 - OFF);
                                        for &(v, j) in &adj_f[u] {
                                            if j == j0 || rest[j] <= eps_r {
                                                continue;
                                            }
                                            let wv = wu + nk[j];
                                            if wv < -OFF || wv > OFF {
                                                continue;
                                            }
                                            let y = v * NW + (wv + OFF) as usize;
                                            let c = du + if p.pfad_wahl == 1 {
                                                -(rest[j] / aus_f[u].max(1e-300)).min(1.0).ln() + 1e-6 * lc(j).len
                                            } else {
                                                lc(j).len.max(0.1) * imax / rest[j]
                                            };
                                            if c < dist[y] {
                                                dist[y] = c;
                                                vor[y] = (x, j);
                                                h.push(Hk(-c, 0.0, y));
                                            }
                                        }
                                    }
                                    if !dist[ziel].is_finite() {
                                        continue;
                                    }
                                    let tot = match p.pfad_wahl {
                                        1 => dist[ziel] - (rest[j0] / aus_f[pfeil[j0].unwrap().0].max(1e-300)).min(1.0).ln(),
                                        2 => -rest[j0],
                                        _ => dist[ziel] + lc(j0).len.max(0.1) * imax / rest[j0],
                                    };
                                    if best.as_ref().map(|b| tot < b.0).unwrap_or(true) {
                                        let mut seq = vec![];
                                        let mut x = ziel;
                                        while vor[x].0 != usize::MAX && seq.len() < ns + 2 {
                                            seq.push(vor[x].1);
                                            x = vor[x].0;
                                        }
                                        seq.reverse();
                                        let mut r = vec![j0];
                                        r.extend(seq);
                                        best = Some((tot, r));
                                    }
                                }
                                let r = match best {
                                    Some(b) => b.1,
                                    None => break,
                                };
                                let b = r.iter().map(|&j| rest[j]).fold(f64::INFINITY, f64::min);
                                for &j in &r {
                                    rest[j] = (rest[j] - b).max(0.0);
                                }
                                zyklen.push((b, r));
                                if fluss_strahl(&rest) < p.topo_rest * phi0 {
                                    break;
                                }
                            }
                        }
                    }
                    let sprung_fuellen = std::env::var("IND_TOPO_SPRUNG").is_ok();
                    // Schnitt je Kreis: Stücke je Seite (ein Kreis, der einen Sektor überspringt, gibt dieser Seite nichts)
                    let mut alt_k: HashMap<usize, Vec<(Vec<(usize, bool)>, f64, Vec<usize>)>> = HashMap::new();
                    for (zi, (w_z, r)) in zyklen.iter().enumerate() {
                        let mut sm: Vec<(usize, usize)> = vec![];
                        for (t, &j) in r.iter().enumerate() {
                            let l = lc(j);
                            let c: Vec<P2> = if strom[j] >= 0.0 { l.c.clone() } else { l.c.iter().rev().copied().collect() };
                            for (q, v) in abtasten(&c, 5.0) {
                                sm.push((sektor(q, v), t));
                            }
                        }
                        let ns_ = sm.len();
                        if ns_ == 0 {
                            continue;
                        }
                        let s0 = (0..ns_).find(|&i| sm[i].0 != sm[(i + ns_ - 1) % ns_].0).unwrap_or(0);
                        let z0 = sm[s0].0;
                        let (mut lift, mut maxl, mut zp) = (0i64, 0i64, z0);
                        let mut stuecke: Vec<(i64, Vec<usize>)> = vec![];
                        for i in 0..ns_ {
                            let (z, t) = sm[(s0 + i) % ns_];
                            let mut dz = ((z + ks - zp) % ks) as i64;
                            if dz > ks as i64 / 2 {
                                dz -= ks as i64;
                            }
                            lift += dz;
                            zp = z;
                            // übersprungene Sektoren (Sprung über die Mittelachse): der Leiter am Sprung gehört auch zu
                            // ihnen (Schnitt bis zur Mitte verlängert)
                            if lift > maxl + 1 && sprung_fuellen {
                                for lv in maxl + 1..lift {
                                    stuecke.push((lv, vec![t]));
                                }
                            }
                            maxl = maxl.max(lift);
                            match stuecke.last_mut() {
                                Some((lv, ts)) if *lv == maxl => {
                                    if ts.last() != Some(&t) {
                                        ts.push(t);
                                    }
                                }
                                _ => {
                                    // Übergangsleiter gehört zu beiden Stücken
                                    let mut ts = vec![];
                                    if let Some((_, alt_ts)) = stuecke.last() {
                                        if alt_ts.last() == Some(&t) {
                                            ts.push(t);
                                        }
                                    }
                                    if ts.is_empty() {
                                        ts.push(t);
                                    }
                                    stuecke.push((maxl, ts));
                                }
                            }
                        }
                        // Stufen >= ks gehören zur Seite der Stufe - ks (vor deren Anfang)
                        let mut je_seite: HashMap<usize, Vec<usize>> = HashMap::new();
                        let mut spaet: Vec<(usize, Vec<usize>)> = vec![];
                        for (lv, ts) in stuecke {
                            let k = ((z0 as i64 + lv).rem_euclid(ks as i64)) as usize;
                            if lv >= ks as i64 {
                                spaet.push((k, ts));
                            } else {
                                je_seite.entry(k).or_default().extend(ts);
                            }
                        }
                        for (k, mut ts) in spaet {
                            ts.extend(je_seite.remove(&k).unwrap_or_default());
                            je_seite.insert(k, ts);
                        }
                        for (k, ts) in je_seite {
                            let d = match seiten[k].0 {
                                Some(d) => d,
                                None => continue,
                            };
                            if richtung(d).is_none() {
                                continue;
                            }
                            let liste: Vec<(usize, bool)> = ts.iter().filter_map(|&t| real(r[t], strom[r[t]])).collect();
                            if liste.is_empty() {
                                continue;
                            }
                            let v = alt_k.entry(k).or_default();
                            match v.iter_mut().find(|x| x.0 == liste) {
                                Some(x) => {
                                    x.1 += w_z;
                                    x.2.push(zi);
                                }
                                None => v.push((liste, *w_z, vec![zi])),
                            }
                        }
                    }
                    // Schritt 61: gemeinsame Wahl je Fläche. Seiten in Umlaufreihenfolge; je Seite eine Alternative,
                    // Ziel = Summe Gewicht/Gesamtgewicht - Strafe je Übergang zwischen Nachbarseiten ohne gemeinsame
                    // Stromschleife. Seiten ohne Alternative (Rahmen, ohne Richtung) trennen die Kette; ohne Trennung
                    // ist die Kette ein Kreis (erste Wahl festhalten, alle durchprobieren).
                    let mut wahl: HashMap<usize, usize> = HashMap::new();
                    if p.topo_gemeinsam > 0.0 {
                        for v in alt_k.values_mut() {
                            v.sort_by(|a, b| b.1.partial_cmp(&a.1).unwrap());
                        }
                        let w_ges: f64 = zyklen.iter().map(|z| z.0).sum::<f64>().max(1e-12);
                        let hat = |k: usize| -> bool {
                            seiten[k].0.map(|d| richtung(d).is_some()).unwrap_or(false) && alt_k.get(&k).map(|v| !v.is_empty()).unwrap_or(false)
                        };
                        let teilt = |a: &Vec<usize>, b: &Vec<usize>| a.iter().any(|x| b.contains(x));
                        let lam = p.topo_gemeinsam;
                        // lineare Kette über die Seiten ks_[..]; erste Wahl optional festgehalten; Rückgabe (Wert, Wahlen)
                        let kette = |ks_: &[usize], fest0: Option<usize>, schluss: Option<usize>| -> (f64, Vec<usize>) {
                            let mut best: Vec<Vec<(f64, usize)>> = vec![];
                            for (pos, &k) in ks_.iter().enumerate() {
                                let v = &alt_k[&k];
                                let mut zeile = vec![(f64::NEG_INFINITY, 0usize); v.len()];
                                for (j, a) in v.iter().enumerate() {
                                    if pos == 0 {
                                        if fest0.map(|f| f == j).unwrap_or(true) {
                                            zeile[j] = (a.1 / w_ges, 0);
                                        }
                                        continue;
                                    }
                                    let vp = &alt_k[&ks_[pos - 1]];
                                    for (i, b) in vp.iter().enumerate() {
                                        let prev = best[pos - 1][i].0;
                                        if prev == f64::NEG_INFINITY {
                                            continue;
                                        }
                                        let mut x = prev + a.1 / w_ges - if teilt(&b.2, &a.2) { 0.0 } else { lam };
                                        if pos == ks_.len() - 1 {
                                            if let Some(f) = schluss {
                                                if !teilt(&a.2, &alt_k[&ks_[0]][f].2) {
                                                    x -= lam;
                                                }
                                            }
                                        }
                                        if x > zeile[j].0 {
                                            zeile[j] = (x, i);
                                        }
                                    }
                                }
                                best.push(zeile);
                            }
                            let n = ks_.len();
                            let (mut j, mut wert) = (0usize, f64::NEG_INFINITY);
                            for (jj, x) in best[n - 1].iter().enumerate() {
                                if x.0 > wert {
                                    wert = x.0;
                                    j = jj;
                                }
                            }
                            let mut w = vec![0usize; n];
                            for pos in (0..n).rev() {
                                w[pos] = j;
                                j = best[pos][j].1;
                            }
                            if n == 1 {
                                if let Some(f) = schluss {
                                    w[0] = f;
                                }
                            }
                            (wert, w)
                        };
                        let alle: Vec<bool> = (0..ks).map(|k| hat(k)).collect();
                        if alle.iter().all(|&x| x) && ks > 1 {
                            let ks_: Vec<usize> = (0..ks).collect();
                            let mut bestw: Option<(f64, Vec<usize>)> = None;
                            for f in 0..alt_k[&0].len() {
                                let r = kette(&ks_, Some(f), Some(f));
                                if bestw.as_ref().map(|b| r.0 > b.0).unwrap_or(true) {
                                    bestw = Some(r);
                                }
                            }
                            if let Some((_, w)) = bestw {
                                for (pos, &k) in ks_.iter().enumerate() {
                                    wahl.insert(k, w[pos]);
                                }
                            }
                        } else if alle.iter().any(|&x| x) {
                            // an einer Trennung beginnen, Läufe aufeinanderfolgender Seiten mit Alternativen
                            let start = (0..ks).find(|&k| !alle[k]).unwrap();
                            let mut lauf: Vec<usize> = vec![];
                            for o in 1..=ks {
                                let k = (start + o) % ks;
                                if alle[k] {
                                    lauf.push(k);
                                }
                                if (!alle[k] || o == ks) && !lauf.is_empty() {
                                    let (_, w) = kette(&lauf, None, None);
                                    for (pos, &kk) in lauf.iter().enumerate() {
                                        wahl.insert(kk, w[pos]);
                                    }
                                    lauf.clear();
                                }
                            }
                        }
                    }
                    if std::env::var("IND_GEMEINSAM_DBG").is_ok() {
                        // Nachbarpaare (k, k+1) mit Alternativen: teilen Rang 1 bzw. die Wahl eine Stromschleife?
                        let mut sv = alt_k.clone();
                        for v in sv.values_mut() {
                            v.sort_by(|a, b| b.1.partial_cmp(&a.1).unwrap());
                        }
                        let (mut paare, mut r1, mut gw) = (0, 0, 0);
                        for k in 0..ks {
                            let k2 = (k + 1) % ks;
                            if ks < 2 || (k2 == 0 && teil.schluss.is_some()) {
                                continue;
                            }
                            let (Some(a), Some(b)) = (sv.get(&k), sv.get(&k2)) else { continue };
                            if a.is_empty() || b.is_empty() {
                                continue;
                            }
                            paare += 1;
                            if a[0].2.iter().any(|x| b[0].2.contains(x)) {
                                r1 += 1;
                            }
                            let ja = wahl.get(&k).copied().unwrap_or(0).min(a.len() - 1);
                            let jb = wahl.get(&k2).copied().unwrap_or(0).min(b.len() - 1);
                            if a[ja].2.iter().any(|x| b[jb].2.contains(x)) {
                                gw += 1;
                            }
                        }
                        eprintln!("GEMEINSAM fl {} paare {} rang1_teilt {} wahl_teilt {} schleifen {}", fi, paare, r1, gw, zyklen.len());
                    }
                    let (mut n_mit, mut n_ohne) = (0usize, 0usize);
                    let mut eng_min = f64::INFINITY;
                    for (k, s) in seiten.iter().enumerate() {
                        let d = match s.0 {
                            Some(d) => d,
                            None => continue,
                        };
                        if richtung(d).is_none() {
                            continue;
                        }
                        match alt_k.get_mut(&k) {
                            Some(v) if !v.is_empty() => {
                                v.sort_by(|a, b| b.1.partial_cmp(&a.1).unwrap());
                                if let Some(&j) = wahl.get(&k) {
                                    if j > 0 && j < v.len() {
                                        let x = v.remove(j);
                                        v.insert(0, x);
                                    }
                                }
                                let summe: f64 = v.iter().map(|x| x.1).sum();
                                n_mit += 1;
                                eng_min = eng_min.min(v[0].1);
                                e.zu.insert(d, (v[0].0.clone(), v.len()));
                                for (rang, (liste, w_, _)) in v.iter().enumerate() {
                                    e.alt.push((d, rang + 1, *w_, w_ / summe.max(1e-12), liste.clone()));
                                }
                            }
                            _ => n_ohne += 1,
                        }
                    }
                    if std::env::var("IND_TOPO_DBG").is_ok() {
                        let ws: Vec<String> = zyklen.iter().map(|z| format!("{:.3}", z.0)).collect();
                        eprintln!(
                            "TOPO fl {} seiten {} innen {} phi0 {:.3} kreise {} gewichte [{}] mit {} ohne {}",
                            fi, ks, pz.is_some(), phi0, zyklen.len(), ws.join(","), n_mit, n_ohne
                        );
                    }
                    e.umlauf_n = (n_mit, n_ohne);
                    e.engpass = if eng_min.is_finite() { eng_min } else { 0.0 };
                    e.zeit = tf.elapsed().as_secs_f64();
                    if !p.topo_rueckfall {
                        return e;
                    }
                    // Rückfall je Richtung: Seiten ohne Kreis-Stück liest die Zellen-Lesart unten
                    topo_zu = Some(std::mem::take(&mut e.zu));
                }
                if p.schnitt_m {
                    // Schritt 53: Umlauf = günstigster Kreis längs des Stroms, der einen Strahl aus dem Inneren genau
                    // einmal in Umlaufrichtung kreuzt (geht also genau einmal um die Fläche). Schnitt auf die
                    // Halbkanten nach Gegeninduktivität: Kopplung Leiter t / Seite k = |I_t| · Σ (v_t · v_k) / max(r, 5 m)
                    // (r < schnitt_r), dann zusammenhängende Stücke in Umlaufreihenfolge mit größter Summe.
                    // Keine Zellen, keine Ersatzsuche.
                    let mut bbp = [f64::INFINITY, f64::INFINITY, f64::NEG_INFINITY, f64::NEG_INFINITY];
                    for q in &poly {
                        bbp = [bbp[0].min(q[0]), bbp[1].min(q[1]), bbp[2].max(q[0]), bbp[3].max(q[1])];
                    }
                    let innen_p = |q: P2| -> bool {
                        let mut c = false;
                        for w in poly.windows(2) {
                            if (w[0][1] > q[1]) != (w[1][1] > q[1]) {
                                let x = w[0][0] + (q[1] - w[0][1]) / (w[1][1] - w[0][1]) * (w[1][0] - w[0][0]);
                                if x > q[0] {
                                    c = !c;
                                }
                            }
                        }
                        c
                    };
                    let rand_d = |q: P2| -> f64 {
                        let mut d = f64::INFINITY;
                        for w in poly.windows(2) {
                            let (abx, aby) = (w[1][0] - w[0][0], w[1][1] - w[0][1]);
                            let l2 = (abx * abx + aby * aby).max(1e-12);
                            let t = (((q[0] - w[0][0]) * abx + (q[1] - w[0][1]) * aby) / l2).clamp(0.0, 1.0);
                            d = d.min((q[0] - w[0][0] - t * abx).hypot(q[1] - w[0][1] - t * aby));
                        }
                        d
                    };
                    // innerer Punkt: Rasterpunkt mit größtem Randabstand
                    let mut pz: Option<(f64, P2)> = None;
                    let ng = 24;
                    for gx in 0..ng {
                        for gy in 0..ng {
                            let q = [
                                bbp[0] + (gx as f64 + 0.5) / ng as f64 * (bbp[2] - bbp[0]),
                                bbp[1] + (gy as f64 + 0.5) / ng as f64 * (bbp[3] - bbp[1]),
                            ];
                            if innen_p(q) {
                                let d = rand_d(q);
                                if pz.map(|b| d > b.0).unwrap_or(true) {
                                    pz = Some((d, q));
                                }
                            }
                        }
                    }
                    // Strahl nach +x: vorzeichenbehaftete Kreuzungen einer Linie
                    let kreuz = |c: &[P2], q: P2| -> i32 {
                        let mut s_ = 0;
                        for w in c.windows(2) {
                            if (w[0][1] > q[1]) != (w[1][1] > q[1]) {
                                let x = w[0][0] + (q[1] - w[0][1]) / (w[1][1] - w[0][1]) * (w[1][0] - w[0][0]);
                                if x > q[0] {
                                    s_ += if w[1][1] > w[0][1] { 1 } else { -1 };
                                }
                            }
                        }
                        s_
                    };
                    let mut umlauf_m: Option<Vec<usize>> = None;
                    if let Some((_, pq)) = pz {
                        let s_poly_ = kreuz(&poly, pq);
                        let nk: Vec<i32> = (0..m)
                            .map(|j| match pfeil[j] {
                                Some(_) => kreuz(&lc(j).c, pq) * if strom[j] > 0.0 { 1 } else { -1 },
                                None => 0,
                            })
                            .collect();
                        let mut best: Option<(f64, usize, Vec<usize>)> = None;
                        let mut naht: Vec<usize> = (0..m).filter(|&j| s_poly_ != 0 && nk[j] == s_poly_).collect();
                        naht.sort_by(|a, b| strom[*b].abs().partial_cmp(&strom[*a].abs()).unwrap());
                        naht.truncate(12);
                        // Zustände (Knoten, Netto-Kreuzungen) mit Kreuzungen in -3..=3; Kreis = j0 + Weg Kopf -> Schwanz
                        // mit Gesamtkreuzung s_poly (genau ein Umlauf)
                        const NW: usize = 7;
                        const OFF: i32 = 3;
                        for &j0 in &naht {
                            let (t0, h0) = pfeil[j0].unwrap();
                            let w0 = nk[j0];
                            let ziel_w = s_poly_;
                            let ns = n * NW;
                            let mut dist = vec![f64::INFINITY; ns];
                            let mut vor = vec![(usize::MAX, usize::MAX); ns];
                            let mut h = BinaryHeap::new();
                            let s0 = h0 * NW + (w0 + OFF) as usize;
                            let ziel = t0 * NW + (ziel_w + OFF) as usize;
                            dist[s0] = 0.0;
                            h.push(Hk(0.0, 0.0, s0));
                            while let Some(Hk(negd, _, x)) = h.pop() {
                                let du = -negd;
                                if du > dist[x] {
                                    continue;
                                }
                                if x == ziel {
                                    break;
                                }
                                let (u, wu) = (x / NW, (x % NW) as i32 - OFF);
                                for &(v, j) in &adj_f[u] {
                                    if j == j0 {
                                        continue;
                                    }
                                    let wv = wu + nk[j];
                                    if wv < -OFF || wv > OFF {
                                        continue;
                                    }
                                    let y = v * NW + (wv + OFF) as usize;
                                    let c = du + kost(j);
                                    if c < dist[y] {
                                        dist[y] = c;
                                        vor[y] = (x, j);
                                        h.push(Hk(-c, 0.0, y));
                                    }
                                }
                            }
                            if !dist[ziel].is_finite() {
                                continue;
                            }
                            let tot = dist[ziel] + kost(j0);
                            if best.as_ref().map(|b| tot < b.0).unwrap_or(true) {
                                let mut seq = vec![];
                                let mut x = ziel;
                                while vor[x].0 != usize::MAX && seq.len() < ns + 2 {
                                    seq.push(vor[x].1);
                                    x = vor[x].0;
                                }
                                seq.reverse();
                                let mut r = vec![j0];
                                r.extend(seq);
                                best = Some((tot, j0, r));
                            }
                        }
                        if std::env::var("IND_SCHNITT_DBG").is_ok() {
                            let n_pos = (0..m).filter(|&j| nk[j] > 0).count();
                            let n_neg = (0..m).filter(|&j| nk[j] < 0).count();
                            let n_naht_real = naht.iter().filter(|&&j| real(j, strom[j]).is_some()).count();
                            eprintln!(
                                "SCHNITT_UMLAUF fl {} s_poly {} kreuz_pos {} kreuz_neg {} naht {} (real {}) gefunden {} kosten {:.0} leiter {}",
                                fi, s_poly_, n_pos, n_neg, naht.len(), n_naht_real, best.is_some(),
                                best.as_ref().map(|b| b.0).unwrap_or(0.0), best.as_ref().map(|b| b.2.len()).unwrap_or(0)
                            );
                        }
                        umlauf_m = best.map(|b| b.2);
                    }
                    // Seiten: Halbkanten in Umlaufreihenfolge, dahinter der Rahmen der Außenstücke (ohne Ausgabe)
                    let mut seiten: Vec<(Option<usize>, Vec<(P2, P2)>, [f64; 4])> = dl
                        .iter()
                        .map(|(d, g, _, _)| (Some(*d), abtasten(g, 5.0), [0.0; 4]))
                        .collect();
                    if let Some(sl) = &teil.schluss {
                        seiten.push((None, abtasten(sl, 5.0), [0.0; 4]));
                    }
                    let rr = p.schnitt_r;
                    for s in seiten.iter_mut() {
                        let mut bb = [f64::INFINITY, f64::INFINITY, f64::NEG_INFINITY, f64::NEG_INFINITY];
                        for (q, _) in &s.1 {
                            bb = [bb[0].min(q[0]), bb[1].min(q[1]), bb[2].max(q[0]), bb[3].max(q[1])];
                        }
                        s.2 = [bb[0] - rr, bb[1] - rr, bb[2] + rr, bb[3] + rr];
                    }
                    let ks = seiten.len();
                    let mut n_mit = 0usize;
                    let mut n_ohne = 0usize;
                    let mut eng_min = f64::INFINITY;
                    if let (Some(r), true) = (&umlauf_m, ks > 0) {
                        let lt = r.len();
                        // Kopplung w[t][k]
                        let w: Vec<Vec<f64>> = r
                            .iter()
                            .map(|&j| {
                                let l = lc(j);
                                let c: Vec<P2> = if strom[j] >= 0.0 { l.c.clone() } else { l.c.iter().rev().copied().collect() };
                                let st = abtasten(&c, 5.0);
                                let ia_ = strom[j].abs();
                                seiten
                                    .iter()
                                    .map(|(_, sa, bb)| {
                                        let mut acc = 0.0;
                                        for (q, v) in &st {
                                            if q[0] < bb[0] || q[0] > bb[2] || q[1] < bb[1] || q[1] > bb[3] {
                                                continue;
                                            }
                                            for (qs, vs) in sa {
                                                let r_ = (q[0] - qs[0]).hypot(q[1] - qs[1]);
                                                if r_ < rr {
                                                    acc += (v[0] * vs[0] + v[1] * vs[1]) / r_.max(5.0);
                                                }
                                            }
                                        }
                                        ia_ * acc
                                    })
                                    .collect()
                            })
                            .collect();
                        // Start: Seite k0 = längste Halbkante, Umlauf ab dem Leiter mit der stärksten Kopplung an k0;
                        // Seiten k0, k0+1, …, k0-1 und am Ende nochmals k0 (dessen Anfang)
                        let k0 = (0..ks)
                            .max_by(|a, b| seiten[*a].1.len().cmp(&seiten[*b].1.len()))
                            .unwrap();
                        let p0 = (0..lt).max_by(|a, b| w[*a][k0].partial_cmp(&w[*b][k0]).unwrap()).unwrap();
                        let kk = ks + 1;
                        let seite = |k: usize| (k0 + k) % ks;
                        let ninf = f64::NEG_INFINITY;
                        let mut f = vec![vec![ninf; kk]; lt];
                        let mut von = vec![vec![usize::MAX; kk]; lt];
                        f[0][0] = w[p0][k0];
                        for t in 1..lt {
                            let tt = (p0 + t) % lt;
                            let (mut bm, mut bk) = (ninf, usize::MAX);
                            for k in 0..kk {
                                if f[t - 1][k] > bm {
                                    bm = f[t - 1][k];
                                    bk = k;
                                }
                                if bm > ninf {
                                    f[t][k] = bm + w[tt][seite(k)];
                                    von[t][k] = bk;
                                }
                            }
                        }
                        let mut k_end = 0;
                        for k in 0..kk {
                            if f[lt - 1][k] > f[lt - 1][k_end] {
                                k_end = k;
                            }
                        }
                        let mut zuord = vec![0usize; lt];
                        let mut k = k_end;
                        for t in (0..lt).rev() {
                            zuord[(p0 + t) % lt] = seite(k);
                            if t > 0 {
                                k = von[t][k];
                            }
                        }
                        // Stücke je Seite in Umlaufreihenfolge (Anfang von k0 am Ende des Umlaufs vorn anhängen)
                        let mut stueck: Vec<Vec<usize>> = vec![vec![]; ks];
                        let mut kopf: Vec<usize> = vec![];
                        let mut im_kopf = true;
                        for t in 0..lt {
                            let tt = (p0 + t) % lt;
                            let z = zuord[tt];
                            if z != k0 {
                                im_kopf = false;
                            }
                            if z == k0 && !im_kopf {
                                kopf.push(r[tt]);
                            } else {
                                stueck[z].push(r[tt]);
                            }
                        }
                        if std::env::var("IND_SCHNITT_FL").map(|v| v == fi.to_string()).unwrap_or(false) {
                            for t in 0..lt {
                                let j = r[t];
                                let z = zuord[t];
                                let sk = seiten[z].0.and_then(|d| richtung(d)).map(|(a, b)| format!("{}/{}", a, b)).unwrap_or("-".into());
                                let ws: Vec<String> = (0..ks).map(|k| format!("{:.0}", w[t][k])).collect();
                                eprintln!("SCHNITT_LEITER\t{}\t{}\t{}\t{}\t{:.3}\t{}\t{}", fi, t, sk, real(j, strom[j]).is_some(), strom[j].abs(), ws.join(","), wkt(&lc(j).c));
                            }
                            let sn: Vec<String> = seiten.iter().map(|s| s.0.and_then(|d| richtung(d)).map(|(a, b)| format!("{}/{}", a, b)).unwrap_or("rahmen".into())).collect();
                            eprintln!("SCHNITT_SEITEN {} k0 {} p0 {} | {}", fi, k0, p0, sn.join(" "));
                        }
                        kopf.extend(stueck[k0].drain(..));
                        stueck[k0] = kopf;
                        if std::env::var("IND_SCHNITT_DBG").is_ok() {
                            for (k, s) in seiten.iter().enumerate() {
                                if let Some(d) = s.0 {
                                    if let Some((rid, ri)) = richtung(d) {
                                        let lm: f64 = stueck[k].iter().map(|&j| lc(j).len).sum();
                                        let real_m: f64 = stueck[k].iter().filter(|&&j| real(j, strom[j]).is_some()).map(|&j| lc(j).len).sum();
                                        eprintln!("SCHNITT fl {} rid {} ri {} seite_m {:.0} stueck_m {:.0} real_m {:.0}", fi, rid, ri, 5.0 * s.1.len() as f64, lm, real_m);
                                    }
                                }
                            }
                        }
                        for (k, s) in seiten.iter().enumerate() {
                            let d = match s.0 {
                                Some(d) => d,
                                None => continue,
                            };
                            if richtung(d).is_none() {
                                continue;
                            }
                            let liste: Vec<(usize, bool)> = stueck[k].iter().filter_map(|&j| real(j, strom[j])).collect();
                            if liste.is_empty() {
                                n_ohne += 1;
                            } else {
                                n_mit += 1;
                                eng_min = eng_min.min(stueck[k].iter().map(|&j| strom[j].abs()).fold(f64::INFINITY, f64::min));
                                e.zu.insert(d, (liste, 1));
                            }
                        }
                    } else {
                        n_ohne = dl.iter().filter(|x| richtung(x.0).is_some()).count();
                        if std::env::var("IND_SCHNITT_DBG").is_ok() {
                            eprintln!("SCHNITT_OHNE_UMLAUF fl {} innen_punkt {}", fi, pz.is_some());
                        }
                    }
                    e.umlauf_n = (n_mit, n_ohne);
                    e.engpass = if eng_min.is_finite() { eng_min } else { 0.0 };
                    e.zeit = tf.elapsed().as_secs_f64();
                    return e;
                }
                let st_von = |di: usize, i: usize| -> f64 { proj(loc_xy[i], &dl[di].1, &dl[di].2).0 };
                let ll_von = |di: usize| -> f64 { *dl[di].2.last().unwrap() };
                // Umlauf durch alle Zellen der Fläche in Umlaufreihenfolge (leere Zellen übersprungen): innerhalb
                // einer Zelle deren Leiter, zwischen Zellen nur Übergänge aus der zweiten Hälfte der einen in die
                // erste Hälfte der nächsten; günstigster Weg (Länge·Imax/|I|), dann am Endübergang geschlossen.
                // Jede Richtung erhält ihren Abschnitt -> aufeinanderfolgende Richtungen treffen sich.
                let nd = dl.len();
                let mut belegt = vec![false; nd];
                for z in zelle_k.iter().flatten() {
                    belegt[*z] = true;
                }
                let voll: Vec<usize> = (0..nd).filter(|&k| belegt[k]).collect();
                let mut rang_z = vec![usize::MAX; nd];
                for (r, &k) in voll.iter().enumerate() {
                    rang_z[k] = r;
                }
                let nv = voll.len();
                // Übergang j: aus Zelle za in eine der nächsten drei belegten Zellen zb (Sprung über höchstens zwei)
                let uebergang = |j: usize| -> Option<(usize, usize)> {
                    let (u, v) = pfeil[j]?;
                    let (za, zb) = (zelle_k[u]?, zelle_k[v]?);
                    if za == zb || nv < 2 {
                        return None;
                    }
                    let schritt = (rang_z[zb] + nv - rang_z[za]) % nv;
                    if schritt == 0 || schritt > 3.min(nv - 1) {
                        return None;
                    }
                    Some((za, zb))
                };
                let mut umlauf: Option<Vec<usize>> = None;
                if std::env::var("IND_RING_DBG").is_ok() && nv >= 2 {
                    // Diagnose: Paare ohne Übergang; Übergänge ohne Hälftenregel; Sprünge über eine Zelle
                    let mut paar = vec![0usize; nd];
                    let mut paar_roh = vec![0usize; nd];
                    let mut sprung = 0usize;
                    let mut rueck = 0usize;
                    for j in 0..m {
                        if let Some((u, v)) = pfeil[j] {
                            if let (Some(za), Some(zb)) = (zelle_k[u], zelle_k[v]) {
                                if za == zb {
                                    continue;
                                }
                                let (ra, rb) = (rang_z[za], rang_z[zb]);
                                if (ra + 1) % nv == rb {
                                    paar_roh[za] += 1;
                                    if uebergang(j).is_some() {
                                        paar[za] += 1;
                                    }
                                } else if (rb + 1) % nv == ra {
                                    rueck += 1;
                                } else {
                                    sprung += 1;
                                }
                            }
                        }
                    }
                    let ohne: Vec<usize> = voll.iter().copied().filter(|&k| paar[k] == 0).collect();
                    let ohne_roh = voll.iter().filter(|&&k| paar_roh[k] == 0).count();
                    let kurz = ohne.iter().filter(|&&k| ll_von(k) < 20.0).count();
                    eprintln!("RING_DBG fl {} nd {} nv {} paare_ohne {} (ohne_roh {}, davon kurz<20m {}) rueck {} sprung {}", fi, nd, nv, ohne.len(), ohne_roh, kurz, rueck, sprung);
                }
                if nv >= 2 {
                    // Schnitt: Zellgrenze mit dem stärksten Übergang; Zelle 0 = Zelle dahinter
                    let mut best_j: Option<usize> = None;
                    for j in 0..m {
                        if uebergang(j).is_some() && best_j.map(|b| strom[j].abs() > strom[b].abs()).unwrap_or(true) {
                            best_j = Some(j);
                        }
                    }
                    if let Some(bj) = best_j {
                        let (_, z_erst) = uebergang(bj).unwrap();
                        let rel = |z: usize| (rang_z[z] + nv - rang_z[z_erst]) % nv;
                        // Ringlauf ab Startknoten(en) in z_erst bis zu einem Übergang z_letzt -> z_erst (feste: nur j_fest)
                        let lauf_ring = |starts: &[usize], j_fest: Option<usize>| -> Option<Vec<usize>> {
                            let mut dist = vec![f64::INFINITY; n];
                            let mut vor = vec![(usize::MAX, usize::MAX); n];
                            let mut h = BinaryHeap::new();
                            for &v0 in starts {
                                dist[v0] = 0.0;
                                h.push(Hk(0.0, 0.0, v0));
                            }
                            let mut ziel: Option<(f64, usize, usize)> = None;
                            while let Some(Hk(negd, _, u)) = h.pop() {
                                let du = -negd;
                                if du > dist[u] {
                                    continue;
                                }
                                if ziel.map(|z| du >= z.0).unwrap_or(false) {
                                    break;
                                }
                                let zu_ = zelle_k[u].unwrap();
                                for &(v, j) in &adj_f[u] {
                                    let c = du + kost(j);
                                    let zv = match zelle_k[v] {
                                        Some(z) => z,
                                        None => continue,
                                    };
                                    if zv == zu_ {
                                        if c < dist[v] {
                                            dist[v] = c;
                                            vor[v] = (u, j);
                                            h.push(Hk(-c, 0.0, v));
                                        }
                                    } else if let Some((za, zb)) = uebergang(j) {
                                        if rel(zb) <= rel(za) && zb != z_erst {
                                            continue;
                                        }
                                        if zb == z_erst {
                                            if j_fest.map(|f| f == j).unwrap_or(true) && ziel.map(|z| c < z.0).unwrap_or(true) {
                                                ziel = Some((c, u, j));
                                            }
                                        } else if c < dist[v] {
                                            dist[v] = c;
                                            vor[v] = (u, j);
                                            h.push(Hk(-c, 0.0, v));
                                        }
                                    }
                                }
                            }
                            let (_, u_end, j_end) = ziel?;
                            let mut seq = vec![j_end];
                            let mut v = u_end;
                            let mut guard = 0;
                            while vor[v].0 != usize::MAX && guard < m + 2 {
                                seq.push(vor[v].1);
                                v = vor[v].0;
                                guard += 1;
                            }
                            seq.reverse();
                            Some(seq)
                        };
                        let starts: Vec<usize> = (0..m)
                            .filter(|&j| uebergang(j).map(|x| x.1 == z_erst).unwrap_or(false))
                            .map(|j| pfeil[j].unwrap().1)
                            .collect();
                        if let Some(r1) = lauf_ring(&starts, None) {
                            let j_end = *r1.last().unwrap();
                            let v_end = pfeil[j_end].unwrap().1;
                            umlauf = lauf_ring(&[v_end], Some(j_end)).or(Some(r1));
                        }
                    }
                }
                // Abschnitt je Zelle: Leiter nach der Zelle ihres Anfangsknotens (Übergang gehört zur abgebenden Zelle)
                let mut abschnitt: HashMap<usize, Vec<usize>> = HashMap::new();
                if let Some(r) = &umlauf {
                    for &j in r {
                        if let Some(z) = zelle_k[pfeil[j].unwrap().0] {
                            abschnitt.entry(z).or_default().push(j);
                        }
                    }
                }
                let mut n_umlauf = 0usize;
                let mut n_suche = 0usize;
                let mut eng_min = f64::INFINITY;
                for (di, (d, g, cm, _)) in dl.iter().enumerate() {
                    if richtung(*d).is_none() {
                        continue;
                    }
                    let ll = *cm.last().unwrap();
                    let st = |i: usize| -> f64 { proj(loc_xy[i], g, cm).0 };
                    let in_z = |i: usize| zelle_k[i] == Some(di);
                    // Suche: start = Some(Knoten) oder freier Eintritt; ende = Some(Austrittsleiter) oder freier Austritt
                    let suche = |start: Option<usize>, ende: Option<usize>| -> Option<Vec<usize>> {
                        let mut dist = vec![f64::INFINITY; n];
                        let mut vor = vec![(usize::MAX, usize::MAX); n];
                        let mut h = BinaryHeap::new();
                        match start {
                            Some(v0) => {
                                dist[v0] = 0.0;
                                h.push(Hk(0.0, 0.0, v0));
                            }
                            None => {
                                for j in 0..m {
                                    if let Some((u, v)) = pfeil[j] {
                                        if !in_z(u) && in_z(v) {
                                            let s0 = st(v);
                                            if s0 <= 0.5 * ll && s0.max(0.0) < dist[v] {
                                                dist[v] = s0.max(0.0);
                                                h.push(Hk(-dist[v], 0.0, v));
                                            }
                                        }
                                    }
                                }
                            }
                        }
                        let ziel_u = ende.map(|j| pfeil[j].unwrap().0);
                        let mut ziel: Option<(f64, usize, usize)> = None;
                        while let Some(Hk(negd, _, u)) = h.pop() {
                            let du = -negd;
                            if du > dist[u] {
                                continue;
                            }
                            if ziel.map(|z| du >= z.0).unwrap_or(false) {
                                break;
                            }
                            if Some(u) == ziel_u {
                                ziel = Some((du, u, ende.unwrap()));
                                break;
                            }
                            for &(v, j) in &adj_f[u] {
                                let c = du + kost(j);
                                if in_z(v) {
                                    if c < dist[v] {
                                        dist[v] = c;
                                        vor[v] = (u, j);
                                        h.push(Hk(-c, 0.0, v));
                                    }
                                } else if ende.is_none() {
                                    let s1 = st(v);
                                    if s1 >= 0.5 * ll {
                                        let cz = c + (ll - s1).max(0.0);
                                        if ziel.map(|z| cz < z.0).unwrap_or(true) {
                                            ziel = Some((cz, u, j));
                                        }
                                    }
                                }
                            }
                        }
                        let (_, u_end, j_end) = ziel?;
                        let mut seq = vec![j_end];
                        let mut v = u_end;
                        let mut guard = 0;
                        while vor[v].0 != usize::MAX && guard < m + 2 {
                            seq.push(vor[v].1);
                            v = vor[v].0;
                            guard += 1;
                        }
                        seq.reverse();
                        Some(seq)
                    };
                    let seq = match abschnitt.get(&di) {
                        Some(a_) if !a_.is_empty() => {
                            n_umlauf += 1;
                            Some(a_.clone())
                        }
                        _ => {
                            n_suche += 1;
                            suche(None, None)
                        }
                    };
                    if seq.is_none() && std::env::var("IND_FLUSS_DBG").is_ok() {
                        // Diagnose: warum kein Weg (Knoten in der Zelle, Eintritte/Austritte gesamt und in der richtigen Hälfte)
                        let nk_z = (0..n).filter(|&i| in_z(i)).count();
                        let (mut ein, mut ein_ok, mut aus, mut aus_ok, mut innen) = (0, 0, 0, 0, 0);
                        for j in 0..m {
                            if let Some((u, v)) = pfeil[j] {
                                match (in_z(u), in_z(v)) {
                                    (false, true) => {
                                        ein += 1;
                                        if st(v) <= 0.5 * ll {
                                            ein_ok += 1;
                                        }
                                    }
                                    (true, false) => {
                                        aus += 1;
                                        if st(v) >= 0.5 * ll {
                                            aus_ok += 1;
                                        }
                                    }
                                    (true, true) => innen += 1,
                                    _ => {}
                                }
                            }
                        }
                        let (rid, ri) = richtung(*d).unwrap();
                        eprintln!(
                            "FLUSS_OHNE {} {} l {:.0} knoten {} innen {} ein {} ein_ok {} aus {} aus_ok {} umlauf {}",
                            rid, ri, ll, nk_z, innen, ein, ein_ok, aus, aus_ok, umlauf.is_some()
                        );
                    }
                    if let Some(seq) = seq {
                        eng_min = eng_min.min(seq.iter().map(|&j| strom[j].abs()).fold(f64::INFINITY, f64::min));
                        let liste: Vec<(usize, bool)> = seq.iter().filter_map(|&j| real(j, strom[j])).collect();
                        if liste.is_empty() && std::env::var("IND_FLUSS_DBG").is_ok() {
                            let (rid, ri) = richtung(*d).unwrap();
                            let arten: Vec<String> = seq.iter().map(|&j| format!("{}:{:.0}m", lc(j).f_hin, lc(j).len)).collect();
                            eprintln!("FLUSS_NUR_VIRTUELL {} {} aus_umlauf {} | {}", rid, ri, abschnitt.contains_key(&di), arten.join(" "));
                        }
                        if !liste.is_empty() {
                            e.zu.insert(*d, (liste, 1));
                        }
                    }
                }
                e.umlauf_n = (n_umlauf, n_suche);
                if let Some(tz) = topo_zu {
                    let n_t = tz.len();
                    for (d, v) in tz {
                        e.zu.insert(d, v);
                    }
                    e.umlauf_n = (n_t, e.zu.len().saturating_sub(n_t));
                }
                e.engpass = if eng_min.is_finite() { eng_min } else { 0.0 };
                e.zeit = tf.elapsed().as_secs_f64();
                return e;
            }
            // dominanter Umlauf: Widest Path vom Kopf zum Schwanz des Startleiters
            let mut adj: Vec<Vec<(usize, usize)>> = vec![vec![]; n];
            for j in 0..m {
                if strom[j].abs() < 1e-12 || ia[j] == ib[j] {
                    continue;
                }
                let (u, v) = if strom[j] > 0.0 { (ia[j], ib[j]) } else { (ib[j], ia[j]) };
                adj[u].push((v, j));
            }
            let mut ord: Vec<usize> = (0..m).collect();
            ord.sort_by(|&x, &y| strom[y].abs().partial_cmp(&strom[x].abs()).unwrap());
            let mut gefunden: Option<(Vec<usize>, f64, Vec<Option<usize>>)> = None;
            for &seed in ord.iter().take(200) {
                if strom[seed].abs() < 1e-9 {
                    break;
                }
                let z0 = zuordnen(seed);
                if z0.is_none() {
                    continue;
                }
                let (kopf, schw) = if strom[seed] > 0.0 { (ib[seed], ia[seed]) } else { (ia[seed], ib[seed]) };
                // dominanter Weg: je Knoten der stärkste noch unbenutzte Abfluss; Schleifen werden abgeschnitten
                // (Widest Path entscheidet hinter dem globalen Engpass nur noch nach Länge und nimmt dann Umwege)
                if p.lesart_kosten {
                    // dominanter Weg als kürzester Weg mit Kosten Länge/|I| (starke Ströme billig, schwache Querungen teuer)
                    let mut dist = vec![f64::INFINITY; n];
                    let mut vor = vec![(usize::MAX, usize::MAX); n];
                    dist[kopf] = 0.0;
                    let mut h = BinaryHeap::new();
                    h.push(Hk(0.0, 0.0, kopf));
                    while let Some(Hk(negd, _, u)) = h.pop() {
                        let du = -negd;
                        if du > dist[u] {
                            continue;
                        }
                        if u == schw {
                            break;
                        }
                        for &(v, j) in &adj[u] {
                            if j == seed {
                                continue;
                            }
                            let c = du + lc(j).len / strom[j].abs().max(1e-12);
                            if c < dist[v] {
                                dist[v] = c;
                                vor[v] = (u, j);
                                h.push(Hk(-c, 0.0, v));
                            }
                        }
                    }
                    if dist[schw].is_finite() {
                        let mut seq = vec![];
                        let mut v = schw;
                        let mut guard = 0;
                        while v != kopf && guard < m + 2 {
                            let (u, j) = vor[v];
                            seq.push(j);
                            v = u;
                            guard += 1;
                        }
                        seq.push(seed);
                        seq.reverse();
                        let eng = seq.iter().map(|&j| strom[j].abs()).fold(f64::INFINITY, f64::min);
                        let zu: Vec<Option<usize>> = seq.iter().map(|&j| if j == seed { z0 } else { zuordnen(j) }).collect();
                        gefunden = Some((seq, eng, zu));
                        break;
                    }
                } else if p.lesart_gierig {
                    let mut used = vec![false; m];
                    used[seed] = true;
                    let mut kn_st = vec![kopf];
                    let mut le_st: Vec<usize> = vec![];
                    let mut pos: HashMap<usize, usize> = HashMap::new();
                    pos.insert(kopf, 0);
                    let mut u = kopf;
                    let mut schritte = 0;
                    while u != schw && schritte < 4 * m + 10 {
                        schritte += 1;
                        let nxt = adj[u]
                            .iter()
                            .filter(|x| !used[x.1])
                            .max_by(|x, y| strom[x.1].abs().partial_cmp(&strom[y.1].abs()).unwrap())
                            .copied();
                        match nxt {
                            None => {
                                if le_st.is_empty() {
                                    break;
                                }
                                le_st.pop();
                                let v = kn_st.pop().unwrap();
                                pos.remove(&v);
                                u = *kn_st.last().unwrap();
                            }
                            Some((v, j)) => {
                                used[j] = true;
                                if let Some(&pv) = pos.get(&v) {
                                    for w in kn_st.drain(pv + 1..) {
                                        pos.remove(&w);
                                    }
                                    le_st.truncate(pv);
                                    u = v;
                                    continue;
                                }
                                le_st.push(j);
                                kn_st.push(v);
                                pos.insert(v, kn_st.len() - 1);
                                u = v;
                            }
                        }
                    }
                    if u == schw {
                        let mut seq = vec![seed];
                        seq.extend(le_st);
                        let eng = seq.iter().map(|&j| strom[j].abs()).fold(f64::INFINITY, f64::min);
                        let zu: Vec<Option<usize>> = seq.iter().map(|&j| if j == seed { z0 } else { zuordnen(j) }).collect();
                        gefunden = Some((seq, eng, zu));
                        break;
                    }
                }
                let mut best = vec![(f64::NEG_INFINITY, f64::INFINITY); n];
                let mut vor = vec![(usize::MAX, usize::MAX); n];
                best[kopf] = (f64::INFINITY, 0.0);
                let mut h = BinaryHeap::new();
                h.push(Hk(f64::INFINITY, 0.0, kopf));
                while let Some(Hk(nb, ln, u)) = h.pop() {
                    if nb < best[u].0 || (nb == best[u].0 && ln > best[u].1) {
                        continue;
                    }
                    if u == schw {
                        break;
                    }
                    for &(v, j) in &adj[u] {
                        if j == seed {
                            continue;
                        }
                        let b2 = nb.min(strom[j].abs());
                        let l2 = ln + lc(j).len;
                        if b2 > best[v].0 * (1.0 + 1e-9) || ((b2 - best[v].0).abs() <= 1e-9 * best[v].0.abs() && l2 < best[v].1) {
                            best[v] = (b2, l2);
                            vor[v] = (u, j);
                            h.push(Hk(b2, l2, v));
                        }
                    }
                }
                if vor[schw].0 == usize::MAX && schw != kopf {
                    continue;
                }
                let mut seq = vec![];
                let mut v = schw;
                let mut guard = 0;
                while v != kopf && guard < m + 2 {
                    let (u, j) = vor[v];
                    seq.push(j);
                    v = u;
                    guard += 1;
                }
                seq.push(seed);
                seq.reverse(); // seed, dann Weg vom Kopf zum Schwanz
                let zu: Vec<Option<usize>> = seq.iter().map(|&j| if j == seed { z0 } else { zuordnen(j) }).collect();
                gefunden = Some((seq, best[schw].0.min(strom[seed].abs()), zu));
                break;
            }
            let (seq, engpass, zu) = match gefunden {
                Some(x) => x,
                None => {
                    e.fehler = Some("kein Umlauf".into());
                    e.zeit = tf.elapsed().as_secs_f64();
                    return e;
                }
            };
            e.engpass = engpass;
            // Rotation: Beginn an einem Wechsel der Zuordnung
            let nseq = seq.len();
            let start = (0..nseq).find(|&i| zu[i] != zu[(i + nseq - 1) % nseq]).unwrap_or(0);
            let mut laeufe: HashMap<usize, usize> = HashMap::new();
            let mut liste: HashMap<usize, Vec<(usize, bool)>> = HashMap::new();
            let mut vorher: Option<usize> = None;
            for t in 0..nseq {
                let i = (start + t) % nseq;
                let j = seq[i];
                match zu[i] {
                    Some(di) => {
                        let d = dl[di].0;
                        if vorher != Some(di) {
                            *laeufe.entry(d).or_insert(0) += 1;
                        }
                        liste.entry(d).or_default().push((ls[j], strom[j] >= 0.0));
                        vorher = Some(di);
                    }
                    None => {
                        let l = lc(j).len;
                        e.ecken_m += l;
                        // kurze Eckstücke (< 10 m) unterbrechen einen Lauf nicht
                        if l >= 10.0 {
                            vorher = None;
                        }
                    }
                }
            }
            for (d, v) in liste {
                let n_l = laeufe.get(&d).copied().unwrap_or(1);
                e.zu.insert(d, (v, n_l));
            }
            e.zeit = tf.elapsed().as_secs_f64();
            e
        })
        .collect();
    let t_fl = t0.elapsed().as_secs_f64();
    println!("INDUKTION: {} Flächen gelöst ({:.1} s)", erg.len(), t_fl);
    // ---- Schritt 78: wartende Stummelstücke mit festen Schienen. Schiene an einem Fuß / Inselanschluss v = Netzknoten der
    //      Wege der Nicht-Brücken-Halbkanten des Umlaufs mit Kopf oder Schwanz v, höchstens stummel_schiene_m von v. Ohne Weg in
    //      Reichweite keine Schiene (Stück bleibt ohne Weg; kein Rückfall auf eine Schiene am Knoten).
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
        let mut z: Vec<Zweit> = vec![];
        let mut n_ohne_schiene = 0usize;
        for (us_, a_, c_, fi_) in &auf {
            let sa = a_.and_then(|v| schiene_bei(*fi_, v));
            let sc = c_.and_then(|v| schiene_bei(*fi_, v));
            if (a_.is_some() && sa.is_none()) || (c_.is_some() && sc.is_none()) {
                n_ohne_schiene += 1;
                continue;
            }
            z.push((us_.clone(), sa, sc));
        }
        println!("INDUKTION: Stummelschiene: {} wartende Stücke, {} ohne Flächenweg in {} m (ohne Weg)", auf.len(), n_ohne_schiene, p.stummel_schiene_m);
        let (fz2, fz_alt2) = fenster_lauf(Some(&z));
        let neu: HashSet<usize> = fz2.keys().copied().collect();
        fz_alt.retain(|x| !neu.contains(&x.0));
        fz_alt.extend(fz_alt2);
        fz.extend(fz2);
        (fz, fz_alt)
    };
    if p.lesart_fluss {
        let (a_, b_) = erg.iter().fold((0, 0), |s_, e| (s_.0 + e.umlauf_n.0, s_.1 + e.umlauf_n.1));
        println!("INDUKTION: Lesart fluss: {} Richtungen aus dem Flächenumlauf, {} mit eigener Suche", a_, b_);
    }

    // ---- Linienfluss für Brücken-Kanten: Vektorpotential längs der Linie (vorwärts rechts, zurück links,
    //      Gauß σ 15 m, Station 0..L), Fahrstreifen-Aufteilung (1.5 m rechts der Fahrtrichtung), Dioden
    let t0 = Instant::now();
    type LJe = Vec<((i64, i32), Vec<HashMap<String, f64>>, HashMap<usize, (bool, f64)>)>;
    let linie_feld = |i: usize| -> (Vec<((i64, i32), Vec<(usize, bool)>, usize)>, Option<String>, LJe) {
        let l = &lin[i];
        let c = &l.c;
        let cm = kum(c);
        let ll = *cm.last().unwrap();
        let (wq, wl, sigma) = (60.0, 40.0, p.linie_sigma);
        let mut kand: HashSet<u32> = HashSet::new();
        for w in c.windows(2) {
            let r = wq + wl;
            let (x0, x1) = (w[0][0].min(w[1][0]) - r, w[0][0].max(w[1][0]) + r);
            let (y0, y1) = (w[0][1].min(w[1][1]) - r, w[0][1].max(w[1][1]) + r);
            for gx in (x0 / zelle).floor() as i64..=(x1 / zelle).floor() as i64 {
                for gy in (y0 / zelle).floor() as i64..=(y1 / zelle).floor() as i64 {
                    if let Some(v) = gitter.get(&(gx, gy)) {
                        kand.extend(v.iter().copied());
                    }
                }
            }
        }
        let ok_pt = |q: P2| {
            let (s_, d, _) = proj(q, c, &cm);
            d <= wq && s_ >= -wl && s_ <= ll + wl
        };
        let mut ls: Vec<usize> = kand
            .into_iter()
            .map(|k| k as usize)
            .filter(|&k| leiter[k].c.iter().any(|&q| ok_pt(q)) || abtasten(&leiter[k].c, 5.0).iter().any(|x| ok_pt(x.0)))
            .collect();
        ls.sort_unstable();
        if ls.is_empty() {
            return (vec![], Some("Linie: kein Netz".into()), vec![]);
        }
        // Teilleiter: (Kante global, hin = a->b, Geometrie, a, b, r)
        let mut subs: Vec<(usize, bool, Vec<P2>, usize, usize, f64)> = vec![];
        for &k in &ls {
            let lt = &leiter[k];
            match lt.r_rueck {
                Some(rr) => {
                    let rev: Vec<P2> = lt.c.iter().rev().copied().collect();
                    subs.push((k, true, versatz_rechts(&lt.c, 1.5), lt.a, lt.b, lt.r_hin));
                    subs.push((k, false, versatz_rechts(&rev, 1.5), lt.b, lt.a, rr));
                }
                None => subs.push((k, true, lt.c.clone(), lt.a, lt.b, lt.r_hin)),
            }
        }
        let mut lk: HashMap<usize, usize> = HashMap::new();
        for sb in &subs {
            for v in [sb.3, sb.4] {
                let n = lk.len();
                lk.entry(v).or_insert(n);
            }
        }
        let n = lk.len();
        let m = subs.len();
        let mut eps = vec![0.0; m];
        let mut seite = vec![0.0; m];
        let mut prog = vec![0.0; m];
        let mut s_mid = vec![0.0; m];
        for (j, sb) in subs.iter().enumerate() {
            let (mut e_, mut sw, mut sd, mut pr, mut ss) = (0.0f64, 0.0f64, 0.0f64, 0.0f64, 0.0f64);
            for (q, dv) in abtasten(&sb.2, 2.0) {
                let (s_, d, t) = proj_s(q, c, &cm);
                let lv = dv[0].hypot(dv[1]);
                let tl = t[0] * dv[0] + t[1] * dv[1];
                if (0.0..=ll).contains(&s_) {
                    let w = (-d * d / (2.0 * sigma * sigma)).exp();
                    e_ += if d < 0.0 { w } else { -w } * tl;
                }
                sw += lv;
                sd += d * lv;
                pr += tl;
                ss += s_ * lv;
            }
            eps[j] = e_;
            seite[j] = sd / sw.max(1e-9);
            prog[j] = pr / sw.max(1e-9);
            s_mid[j] = ss / sw.max(1e-9);
        }
        let ia: Vec<usize> = subs.iter().map(|sb| lk[&sb.3]).collect();
        let ib: Vec<usize> = subs.iter().map(|sb| lk[&sb.4]).collect();
        let g_hin: Vec<f64> = subs.iter().map(|sb| 1.0 / sb.5).collect();
        let g_rueck: Vec<f64> = subs.iter().map(|sb| 1.0 / (sb.5 * p.diode)).collect();
        let strom = match loese_netz(n, &ia, &ib, &eps, &g_hin, &g_rueck) {
            Ok((x, _)) => x,
            Err(e) => return (vec![], Some(format!("Linie: {}", e)), vec![]),
        };
        let fprog = |j: usize| prog[j] * strom[j].signum();
        let rechts = |j: usize| seite[j] < 0.0;
        // Vorwärtsstrom je Bin und Form (Lesart wie der Standard): Ri 0 rechts vorwärts, Ri 1 links rückwärts
        let nb = ((ll / 5.0).ceil() as usize).max(1);
        let mut je0: Vec<HashMap<String, f64>> = vec![HashMap::new(); nb];
        let mut je1: Vec<HashMap<String, f64>> = vec![HashMap::new(); nb];
        let mut vk0: HashMap<usize, (bool, f64)> = HashMap::new();
        let mut vk1: HashMap<usize, (bool, f64)> = HashMap::new();
        {
            for (j, sb) in subs.iter().enumerate() {
                if strom[j].abs() < 1e-12 {
                    continue;
                }
                let lt = &leiter[sb.0];
                let hin = if strom[j] >= 0.0 { sb.1 } else { !sb.1 };
                let f = if hin { &lt.f_hin } else { &lt.f_rueck };
                let sonder = f.starts_with('#');
                let sg = strom[j].signum();
                for (q, dv) in abtasten(&sb.2, 5.0) {
                    let (s_, d, t) = proj_s(q, c, &cm);
                    if s_ < 0.0 || s_ >= ll {
                        continue;
                    }
                    let lv = dv[0].hypot(dv[1]).max(1e-9);
                    let fl = sg * (t[0] * dv[0] + t[1] * dv[1]) / lv;
                    let w = strom[j].abs() * fl.abs() * lv / 5.0;
                    if d < 0.0 && fl > 0.0 {
                        let e = vk0.entry(sb.0).or_insert((hin, 0.0));
                        e.1 = e.1.max(strom[j].abs() * fl.abs());
                        if !sonder {
                            let b = ((s_ / 5.0).floor() as usize).min(nb - 1);
                            *je0[b].entry(f.clone()).or_insert(0.0) += w;
                        }
                    } else if d > 0.0 && fl < 0.0 {
                        let e = vk1.entry(sb.0).or_insert((hin, 0.0));
                        e.1 = e.1.max(strom[j].abs() * fl.abs());
                        if !sonder {
                            let b = (((ll - s_) / 5.0).floor() as usize).min(nb - 1);
                            *je1[b].entry(f.clone()).or_insert(0.0) += w;
                        }
                    }
                }
            }
        }
        let mut je_out: LJe = vec![((l.rid, 0), je0, vk0)];
        if !l.einbahn {
            je_out.push(((l.rid, 1), je1, vk1));
        }
        let mut kand_s: Vec<usize> =
            (0..m).filter(|&j| rechts(j) && fprog(j) > 0.5 && s_mid[j] >= 0.25 * ll && s_mid[j] <= 0.75 * ll).collect();
        if kand_s.is_empty() {
            kand_s = (0..m).filter(|&j| rechts(j) && fprog(j) > 0.3 && s_mid[j] >= 0.0 && s_mid[j] <= ll).collect();
        }
        let seed = match kand_s.into_iter().max_by(|&x, &y| strom[x].abs().partial_cmp(&strom[y].abs()).unwrap()) {
            Some(x) => x,
            None => return (vec![], Some("Linie: kein Startleiter".into()), je_out),
        };
        let mut adj: Vec<Vec<(usize, usize)>> = vec![vec![]; n];
        for j in 0..m {
            if strom[j].abs() < 1e-12 || ia[j] == ib[j] {
                continue;
            }
            let (u, v) = if strom[j] > 0.0 { (ia[j], ib[j]) } else { (ib[j], ia[j]) };
            adj[u].push((v, j));
        }
        let (kopf, schw) = if strom[seed] > 0.0 { (ib[seed], ia[seed]) } else { (ia[seed], ib[seed]) };
        let mut dist = vec![f64::INFINITY; n];
        let mut vor = vec![(usize::MAX, usize::MAX); n];
        dist[kopf] = 0.0;
        let mut h = BinaryHeap::new();
        h.push(Hk(0.0, 0.0, kopf));
        while let Some(Hk(negd, _, u)) = h.pop() {
            let du = -negd;
            if du > dist[u] {
                continue;
            }
            if u == schw {
                break;
            }
            for &(v, j) in &adj[u] {
                if j == seed {
                    continue;
                }
                let cst = du + leiter[subs[j].0].len / strom[j].abs().max(1e-12);
                if cst < dist[v] {
                    dist[v] = cst;
                    vor[v] = (u, j);
                    h.push(Hk(-cst, 0.0, v));
                }
            }
        }
        if !dist[schw].is_finite() {
            return (vec![], Some("Linie: kein Umlauf".into()), je_out);
        }
        let mut seq = vec![];
        let mut v = schw;
        let mut guard = 0;
        while v != kopf && guard < m + 2 {
            let (u, j) = vor[v];
            seq.push(j);
            v = u;
            guard += 1;
        }
        seq.push(seed);
        seq.reverse();
        let mut out = vec![];
        for (ri, soll) in [(0i32, 'F'), (1i32, 'B')] {
            if ri == 1 && l.einbahn {
                continue;
            }
            let mut liste: Vec<(usize, bool)> = vec![];
            let mut laeufe = 0;
            let mut vorher = false;
            for &j in &seq {
                let lab = if rechts(j) && fprog(j) > 0.3 {
                    'F'
                } else if !rechts(j) && fprog(j) < -0.3 {
                    'B'
                } else {
                    'T'
                };
                if lab == soll {
                    if !vorher {
                        laeufe += 1;
                    }
                    let hin = if strom[j] >= 0.0 { subs[j].1 } else { !subs[j].1 };
                    liste.push((subs[j].0, hin));
                    vorher = true;
                } else if leiter[subs[j].0].len >= 10.0 {
                    vorher = false;
                }
            }
            if !liste.is_empty() {
                out.push(((l.rid, ri), liste, laeufe));
            }
        }
        (out, None, je_out)
    };
    // ---- Virtuelle Schleifen an Sackgassen/Brücken (--ind_schleife, statt Linienfluss): je Richtung eigene Lösung.
    //      Flussgebiet rechts der Fahrtrichtung zwischen Straßenrand (Seitenbreite + 1 m) und Rand + Breite; virtueller
    //      Rückleiter vom Endknoten über den äußeren Rand zum Startknoten (nur im Löser, nie in Ausgaben). Im Korridor
    //      kein Fluss: alle Anlagen der Straße (beide Seiten) gleich angetrieben, Leitwert entscheidet, keine Seitenregel.
    let schleife_feld = |i: usize| -> (Vec<((i64, i32), Vec<(usize, bool)>, usize)>, Option<String>, LJe) {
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
                (l.c.iter().rev().copied().collect(), dl0.iter().rev().copied().collect(), dr0.iter().rev().copied().collect())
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
                for gx in (x0 / zelle).floor() as i64..=(x1 / zelle).floor() as i64 {
                    for gy in (y0 / zelle).floor() as i64..=(y1 / zelle).floor() as i64 {
                        if let Some(v) = gitter.get(&(gx, gy)) {
                            kand.extend(v.iter().copied());
                        }
                    }
                }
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
            let naechst = |q: P2| (0..n).min_by(|&x, &y| hyp(pos[x], q).partial_cmp(&hyp(pos[y], q)).unwrap()).unwrap();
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
                let mut gh = 1.0 / lt.r_hin;
                let mut gr = match lt.r_rueck {
                    Some(rr) => 1.0 / rr,
                    None => 1.0 / (lt.r_hin * p.diode),
                };
                if p.kern_sigma > 0.0 && !(p.kern_nur_rid && !mit_rid[k]) {
                    // Schritt 50: Kern des Abstands zur Linie der Sackgasse
                    let r3 = 3.0 * p.kern_sigma;
                    let (mut sw, mut sl) = (0.0, 0.0);
                    for (q, dv) in abtasten(&lt.c, 2.0) {
                        let lv = dv[0].hypot(dv[1]);
                        let d = proj(q, &c, &cm).1;
                        sl += lv;
                        if d < r3 {
                            sw += (1.0 - d * d / (r3 * r3)) * lv;
                        }
                    }
                    let f = 1.0 + p.beleg_beta * sw / sl.max(1e-9);
                    gh *= f;
                    gr *= f;
                }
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
            let strom = match loese_netz(n, &ia, &ib, &eps, &g_hin, &g_rueck) {
                Ok((x, _)) => x,
                Err(e) => {
                    fehler = Some(format!("Schleife: {}", e));
                    continue;
                }
            };
            if std::env::var("IND_DEBUG_SCHLEIFE").is_ok() {
                println!("DEBUG Schleife {}/{}: n {} m {} I_virt {:.4} emk_virt {:.1}", key.0, key.1, n, m0, strom[m0], eps[m0]);
            }
            // Vorwärtsstrom je Bin und Form längs der Fahrtrichtung, beide Seiten
            let mut je: Vec<HashMap<String, f64>> = vec![HashMap::new(); nb];
            let mut vk: HashMap<usize, (bool, f64)> = HashMap::new();
            for j in 0..m0 {
                if strom[j].abs() < 1e-12 {
                    continue;
                }
                let lt = &leiter[ls[j]];
                let hin = strom[j] >= 0.0;
                let f = if hin { &lt.f_hin } else { &lt.f_rueck };
                let sonder = f.starts_with('#');
                let sg = strom[j].signum();
                for (q, dv) in abtasten(&lt.c, 5.0) {
                    let (s_, _, t) = proj_s(q, &c, &cm);
                    if s_ < 0.0 || s_ >= ll || !ok_pt(q) {
                        continue;
                    }
                    let lv = dv[0].hypot(dv[1]).max(1e-9);
                    let fl = sg * (t[0] * dv[0] + t[1] * dv[1]) / lv;
                    if fl <= 0.0 {
                        continue;
                    }
                    let e = vk.entry(ls[j]).or_insert((hin, 0.0));
                    e.1 = e.1.max(strom[j].abs() * fl);
                    if !sonder {
                        *je[bin(s_)].entry(f.clone()).or_insert(0.0) += strom[j].abs() * fl * lv / 5.0;
                    }
                }
            }
            je_out.push((key, je, vk));
            // dominanter Weg Start -> Ende über die Stromrichtung (Kosten Länge / Strom)
            let mut adj: Vec<Vec<(usize, usize)>> = vec![vec![]; n];
            for j in 0..m0 {
                if strom[j].abs() < 1e-12 || ia[j] == ib[j] {
                    continue;
                }
                let (u, v) = if strom[j] > 0.0 { (ia[j], ib[j]) } else { (ib[j], ia[j]) };
                adj[u].push((v, j));
            }
            let mut dist = vec![f64::INFINITY; n];
            let mut vor = vec![(usize::MAX, usize::MAX); n];
            dist[k_start] = 0.0;
            let mut h = BinaryHeap::new();
            h.push(Hk(0.0, 0.0, k_start));
            while let Some(Hk(negd, _, u)) = h.pop() {
                let du = -negd;
                if du > dist[u] {
                    continue;
                }
                if u == k_ende {
                    break;
                }
                for &(v, j) in &adj[u] {
                    let cst = du + leiter[ls[j]].len / strom[j].abs().max(1e-12);
                    if cst < dist[v] {
                        dist[v] = cst;
                        vor[v] = (u, j);
                        h.push(Hk(-cst, 0.0, v));
                    }
                }
            }
            if !dist[k_ende].is_finite() {
                fehler = Some("Schleife: kein Weg".into());
                continue;
            }
            let mut liste: Vec<(usize, bool)> = vec![];
            let mut v = k_ende;
            let mut guard = 0;
            while v != k_start && guard < m0 + 2 {
                let (u, j) = vor[v];
                liste.push((ls[j], strom[j] >= 0.0));
                v = u;
                guard += 1;
            }
            liste.reverse();
            out.push((key, liste, 1));
        }
        (out, fehler, je_out)
    };
    let br_lin: Vec<usize> = (0..nl).filter(|&i| lin_br[2 * i]).collect();
    let lin_erg: Vec<(Vec<((i64, i32), Vec<(usize, bool)>, usize)>, Option<String>, LJe)> =
        br_lin.par_iter().map(|&i| if p.schleife { schleife_feld(i) } else { linie_feld(i) }).collect();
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
    println!("INDUKTION: {} Brücken-Linien über Linienfluss ({:.1} s)", br_lin.len(), t0.elapsed().as_secs_f64());
    if p.durchschlag {
        let kand: usize = erg.iter().map(|e| e.ds_kand).sum();
        let an: Vec<&(f64, Vec<P2>)> = erg.iter().flat_map(|e| e.ds_an.iter()).collect();
        let offen = erg.iter().filter(|e| e.ds_offen).count();
        let fl_an = erg.iter().filter(|e| !e.ds_an.is_empty()).count();
        let mut ls_: Vec<f64> = an.iter().map(|x| x.0).collect();
        ls_.sort_by(|a, b| a.partial_cmp(b).unwrap());
        let q = |f: f64| if ls_.is_empty() { 0.0 } else { ls_[((ls_.len() - 1) as f64 * f) as usize] };
        println!(
            "INDUKTION: Durchschlag: {} Kandidaten, {} gezündet in {} Flächen (Länge Median {:.1} m, 90 % {:.1} m, max {:.1} m), nicht konvergiert {} Flächen, Runden max {}",
            kand, an.len(), fl_an, q(0.5), q(0.9), q(1.0), offen, erg.iter().map(|e| e.its).max().unwrap_or(0)
        );
        if std::env::var("IND_DS_DBG").is_ok() {
            for e in &erg {
                for (d, c) in &e.ds_an {
                    eprintln!("DURCHSCHLAG\t{}\t{:.1}\t{}", e.fi, d, wkt(c));
                }
            }
        }
    }
    // Schritt 54: Bins aller Flächen je RVN-Richtung summieren
    let mut g_je: HashMap<usize, Vec<HashMap<String, f64>>> = HashMap::new();
    if p.kopplung_global {
        let (mut eigen, mut fremd) = (0.0f64, 0.0f64);
        for fe in &erg {
            for (&d, bins) in &fe.je_glob {
                let tot: f64 = bins.iter().map(|b| b.values().sum::<f64>()).sum();
                if teil_of[d] == fe.fi {
                    eigen += tot;
                } else {
                    fremd += tot;
                }
                let z = g_je.entry(d).or_insert_with(|| vec![HashMap::new(); bins.len()]);
                for (b, m_) in bins.iter().enumerate() {
                    for (f, &w) in m_ {
                        *z[b].entry(f.clone()).or_insert(0.0) += w;
                    }
                }
            }
        }
        println!(
            "INDUKTION: Kopplung global: {} Richtungen mit Bins, Anteil aus der eigenen Fläche {:.1} %, aus anderen Flächen {:.1} %",
            g_je.len(), 100.0 * eigen / (eigen + fremd).max(1e-12), 100.0 * fremd / (eigen + fremd).max(1e-12)
        );
    }

    // ---- Vorwärtsstrom-Kanten je RVN-Richtung (für die Pipeline: --induktion_feld)
    let mut stroeme: Stroeme = HashMap::new();
    for d in 0..2 * nl {
        let key = match richtung(d) {
            Some(x) => x,
            None => continue,
        };
        let vk = if lin_br[d] { lin_vk.get(&key) } else { erg[teil_of[d]].vk.get(&d) };
        if let Some(vk) = vk {
            let mx = vk.values().map(|x| x.1).fold(0.0f64, f64::max);
            if mx > 0.0 {
                stroeme.insert(
                    key,
                    vk.iter()
                        .filter(|(&k, &(hin, _))| !p.feld_regelkonform || hin || leiter[k].r_rueck.is_some())
                        .map(|(&k, &(hin, w))| (leiter[k].kante, hin == leiter[k].laengs, w / mx))
                        .filter(|x| x.2 >= 1e-3)
                        .collect(),
                );
            }
        }
    }
    let mut dump_z: Option<Vec<Vec<Option<String>>>> = None;
    if let Ok(dump) = std::env::var("IND_DUMP") {
        // Diagnose: Vorwärtsstrom je Bin und Form (mit mittlerem Querabstand) je Richtung -> <schema>.bins
        let wahl: Option<HashSet<(i64, i32)>> = if dump == "alle" {
            None
        } else {
            Some(
                dump.split(',')
                    .filter_map(|x| {
                        let mut it = x.split('/');
                        Some((it.next()?.parse().ok()?, it.next()?.parse().ok()?))
                    })
                    .collect(),
            )
        };
        let mut z: Vec<Vec<Option<String>>> = vec![];
        for d in 0..2 * nl {
            let key = match richtung(d) {
                Some(x) => x,
                None => continue,
            };
            if wahl.as_ref().map(|w| !w.contains(&key)).unwrap_or(false) {
                continue;
            }
            let (je, jd) = if lin_br[d] {
                (lin_je.get(&key), None)
            } else {
                (erg[teil_of[d]].je.get(&d), erg[teil_of[d]].jd.get(&d))
            };
            if let Some(je) = je {
                for (b, m) in je.iter().enumerate() {
                    for (f, &w) in m {
                        let dm = jd.and_then(|x| x[b].get(f)).map(|x| x / w.max(1e-12));
                        z.push(vec![
                            Some(key.0.to_string()),
                            Some(key.1.to_string()),
                            Some(b.to_string()),
                            Some(f.clone()),
                            Some(format!("{:.6}", w)),
                            dm.map(|x| format!("{:.2}", x)),
                            Some(bruecke[d].to_string()),
                        ]);
                    }
                }
            }
        }
        dump_z = Some(z);
    }
    let dump_schreiben = |z: &Option<Vec<Vec<Option<String>>>>| {
        if let Some(z) = z {
            let sch_d = format!("\"{}\"", schema);
            db::ausfuehren(&[
                format!("CREATE SCHEMA IF NOT EXISTS {}", sch_d),
                format!("DROP TABLE IF EXISTS {}.bins", sch_d),
                format!("CREATE TABLE {}.bins (rvn_id bigint, ri int, bin int, fuehr text, w numeric, d_mittel numeric, bruecke boolean)", sch_d),
            ]);
            db::schreiben(&format!("{}.bins", sch_d), z);
            println!("INDUKTION: Bin-Diagnose {} Zeilen", z.len());
        }
    };
    if !schreiben {
        dump_schreiben(&dump_z);
        println!("INDUKTION: Vorwärtsstrom für {} Richtungen ({:.1} s)", stroeme.len(), t_ges.elapsed().as_secs_f64());
        return stroeme;
    }
    // ---- Lesart je RVN-Richtung
    // ---- Schritt 68b: Label-geführter Weg (--ind_pfad_label). Form aus dem Vorwärtsstrom je Bin wie die Strom-Labels;
    //      dann unter den Alternativen der Richtung (Rangfolge) die erste, deren Länge zu >= 50 % auf Leitern dieser Form
    //      liegt; sonst Rang 1. Das Label kommt danach wie immer aus dem gewählten Weg.
    let strom_label = |bins: &Vec<HashMap<String, f64>>| -> Option<String> {
        let mut fo: Vec<(String, f64)> = vec![];
        for je in bins {
            let ges: f64 = je.values().sum();
            if ges <= 0.0 {
                continue;
            }
            let mut kand: Vec<(&String, f64)> = je.iter().map(|(f, &w)| (f, w)).filter(|x| x.1 >= p.weich_min * ges).collect();
            if kand.iter().any(|x| x.0 == GESCH) {
                kand.retain(|x| x.0 != BUS);
            }
            if let Some(w) = kand.iter().min_by(|x, y| rang(x.0).cmp(&rang(y.0)).then(y.1.partial_cmp(&x.1).unwrap())) {
                if let Some(x) = fo.iter_mut().find(|x| &x.0 == w.0) {
                    x.1 += 1.0;
                } else {
                    fo.push((w.0.clone(), 1.0));
                }
            }
        }
        fo.sort_by(|a, b| b.1.partial_cmp(&a.1).unwrap());
        fo.iter().find(|x| x.0 != KREUZ).or(fo.first()).map(|x| x.0.clone())
    };
    let mut alt_je: HashMap<usize, Vec<(usize, Vec<(usize, bool)>)>> = HashMap::new();
    if p.pfad_label {
        for e in &erg {
            for a in &e.alt {
                alt_je.entry(a.0).or_default().push((a.1, a.4.clone()));
            }
        }
        for v in alt_je.values_mut() {
            v.sort_by_key(|x| x.0);
        }
    }
    let mut endwahl: HashMap<usize, (Vec<(usize, bool)>, usize)> = HashMap::new();
    // Schritt 70: Labels aus allen Alternativen (Fensterrichtungen), gewichtet mit ihrem Anteil, Lesregel wie Strom-Labels
    let mut alt_fz: HashMap<usize, Vec<(f64, &Vec<(usize, bool)>)>> = HashMap::new();
    if p.alt_label {
        for a in &fz_alt {
            alt_fz.entry(a.0).or_default().push((a.3, &a.4));
        }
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
    let mut n_pl = [0usize; 6]; // ohne Label/Alternativen, Rang 1 passt, andere Alternative, keine passt, gesucht gefunden, gesucht ohne Weg
    // Schritt 68c: Suche über die Leiter der Richtung (Vorwärtsstrom, fe.vk) längs des Stroms, Kosten Länge · Imax / I,
    // ×4 außerhalb der Zielform; Start/Ende = Leiterknoten nächst Anfang/Ende des Rang-1-Wegs (sonst der Richtung)
    let suche_form = |vk: &HashMap<usize, (bool, f64)>, z: &str, pa: P2, pe: P2| -> Option<Vec<(usize, bool)>> {
        let imx = vk.values().map(|x| x.1).fold(0.0f64, f64::max);
        if imx <= 0.0 {
            return None;
        }
        let mut adj: HashMap<usize, Vec<(usize, usize, bool, f64)>> = HashMap::new();
        let mut kn: HashSet<usize> = HashSet::new();
        for (&k, &(hin, i)) in vk {
            if i <= 1e-6 * imx {
                continue;
            }
            let l = &leiter[k];
            let (u, v) = if hin { (l.a, l.b) } else { (l.b, l.a) };
            let f = if hin { &l.f_hin } else { &l.f_rueck };
            let c = l.len.max(0.1) * (imx / i).min(100.0) * if f == z { 1.0 } else { 4.0 };
            adj.entry(u).or_default().push((v, k, hin, c));
            kn.insert(u);
            kn.insert(v);
        }
        let naechst = |q: P2| kn.iter().copied().min_by(|a, b| hyp(kn_xy[*a], q).partial_cmp(&hyp(kn_xy[*b], q)).unwrap());
        let (s0, z0) = (naechst(pa)?, naechst(pe)?);
        if s0 == z0 {
            return None;
        }
        let mut dist: HashMap<usize, f64> = HashMap::new();
        let mut vor: HashMap<usize, (usize, usize, bool)> = HashMap::new();
        let mut hp = BinaryHeap::new();
        dist.insert(s0, 0.0);
        hp.push(Hk(0.0, 0.0, s0));
        while let Some(Hk(negd, _, u)) = hp.pop() {
            let du = -negd;
            if du > dist.get(&u).copied().unwrap_or(f64::INFINITY) {
                continue;
            }
            if u == z0 {
                break;
            }
            for &(v, k, hin, c) in adj.get(&u).map(|x| x.as_slice()).unwrap_or(&[]) {
                if du + c < dist.get(&v).copied().unwrap_or(f64::INFINITY) {
                    dist.insert(v, du + c);
                    vor.insert(v, (u, k, hin));
                    hp.push(Hk(-(du + c), 0.0, v));
                }
            }
        }
        if !dist.contains_key(&z0) {
            return None;
        }
        let mut seq = vec![];
        let mut x = z0;
        while let Some(&(u, k, hin)) = vor.get(&x) {
            seq.push((k, hin));
            x = u;
            if seq.len() > vk.len() + 1 {
                return None;
            }
        }
        seq.reverse();
        Some(seq)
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
        let mut gefuehrt: Option<(Vec<(usize, bool)>, usize)> = None;
        if p.pfad_label && !lin_br[d] && !(p.stummel_teile && fz.contains_key(&d)) && !(p.fenster3 && !p.stummel_teile) {
            let ziel = fe.je.get(&d).filter(|b| b.iter().any(|x| !x.is_empty())).and_then(|b| strom_label(b));
            let suchen = |z: &str| -> Option<Vec<(usize, bool)>> {
                let vk = fe.vk.get(&d)?;
                let g = dart_geom(d);
                let (mut pa, mut pe) = (g[0], *g.last().unwrap());
                if let Some((v, _)) = fe.zu.get(&d) {
                    if let (Some(f0), Some(f1)) = (v.first(), v.last()) {
                        let l0 = &leiter[f0.0];
                        let l1 = &leiter[f1.0];
                        pa = if f0.1 { kn_xy[l0.a] } else { kn_xy[l0.b] };
                        pe = if f1.1 { kn_xy[l1.b] } else { kn_xy[l1.a] };
                    }
                }
                suche_form(vk, z, pa, pe)
            };
            let n_alt = fe.zu.get(&d).map(|x| x.1).unwrap_or(1);
            match (ziel, alt_je.get(&d)) {
                (Some(z), alts) if p.pfad_suche && alts.map(|a| a.iter().all(|x| {
                    let (mut a_, mut g_) = (0.0, 0.0);
                    for &(k, hin) in &x.1 {
                        let lt = &leiter[k];
                        g_ += lt.len;
                        if (if hin { &lt.f_hin } else { &lt.f_rueck }) == &z {
                            a_ += lt.len;
                        }
                    }
                    g_ <= 0.0 || a_ / g_ < 0.5
                })).unwrap_or(true) => match suchen(&z) {
                    Some(w) => {
                        if std::env::var("IND_SUCHE_DBG").is_ok() {
                            let (mut a_, mut g_) = (0.0, 0.0);
                            let mut fs: HashMap<String, f64> = HashMap::new();
                            for &(k, hin) in &w {
                                let lt = &leiter[k];
                                g_ += lt.len;
                                let f = if hin { &lt.f_hin } else { &lt.f_rueck };
                                *fs.entry(f.chars().take(14).collect()).or_insert(0.0) += lt.len;
                                if f == &z {
                                    a_ += lt.len;
                                }
                            }
                            let vk = fe.vk.get(&d).unwrap();
                            let zl: f64 = vk.iter().filter(|(k, (hin, _))| (if *hin { &leiter[**k].f_hin } else { &leiter[**k].f_rueck }) == &z).map(|(k, _)| leiter[*k].len).sum();
                            eprintln!("SUCHE\t{}\t{}\t{}\tweg {:.0} m, Ziel {:.0} %\tZiel-Leiter in vk {:.0} m\t{:?}", rid, ri, z, g_, 100.0 * a_ / g_.max(1e-9), zl, fs.iter().map(|(f, m)| format!("{} {:.0}", f, m)).collect::<Vec<_>>());
                        }
                        n_pl[4] += 1;
                        gefuehrt = Some((w, n_alt));
                    }
                    None => n_pl[5] += 1,
                },
                (Some(z), Some(alts)) if !alts.is_empty() => {
                    let anteil = |v: &Vec<(usize, bool)>| -> f64 {
                        let (mut a, mut g) = (0.0, 0.0);
                        for &(k, hin) in v {
                            let lt = &leiter[k];
                            g += lt.len;
                            if (if hin { &lt.f_hin } else { &lt.f_rueck }) == &z {
                                a += lt.len;
                            }
                        }
                        if g > 0.0 { a / g } else { 0.0 }
                    };
                    match alts.iter().position(|x| anteil(&x.1) >= 0.5) {
                        Some(0) => n_pl[1] += 1,
                        Some(i) => {
                            n_pl[2] += 1;
                            gefuehrt = Some((alts[i].1.clone(), fe.zu.get(&d).map(|x| x.1).unwrap_or(1)));
                        }
                        None => n_pl[3] += 1,
                    }
                }
                _ => n_pl[0] += 1,
            }
        }
        let quelle = if gefuehrt.is_some() {
            gefuehrt.as_ref()
        } else if p.stummel_teile {
            fz.get(&d).or(if lin_br[d] { lin_zu.get(&(rid, ri)) } else { fe.zu.get(&d) })
        } else if p.fenster3 {
            fz.get(&d)
        } else if lin_br[d] {
            lin_zu.get(&(rid, ri))
        } else {
            fe.zu.get(&d)
        };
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
        let je_q = if p.kopplung_global && !(lin_br[d] && std::env::var("IND_KOPPLUNG_SG_SCHLEIFE").is_ok()) {
            g_je.get(&d).filter(|b| b.iter().any(|x| !x.is_empty())).or(if lin_br[d] { lin_je.get(&(rid, ri)) } else { None })
        } else if lin_br[d] {
            lin_je.get(&(rid, ri))
        } else {
            fe.je.get(&d)
        };
        let ab_owned: Option<Vec<HashMap<String, f64>>> = if p.alt_label && fz.contains_key(&d) { alt_bins(d) } else { None };
        let je_q = if ab_owned.is_some() {
            ab_owned.as_ref()
        } else {
            je_q.filter(|b| b.iter().any(|x| !x.is_empty())).filter(|_| !(p.stummel_teile && fz.contains_key(&d)))
        };
        // Schritt 80: HMM-Lesart -> Form aus dem Weg (v7-Bins), nicht aus dem Strom
        let (fuehr, rueck) = match (p.lesart_strom, je_q) {
            (true, Some(bins)) => {
                let mut fo: Vec<(String, f64)> = vec![];
                for je in bins {
                    let ges: f64 = je.values().sum();
                    if ges <= 0.0 {
                        continue;
                    }
                    let mut kand: Vec<(&String, f64)> = je.iter().map(|(f, &w)| (f, w)).filter(|x| x.1 >= p.weich_min * ges).collect();
                    if kand.iter().any(|x| x.0 == GESCH) {
                        kand.retain(|x| x.0 != BUS);
                    }
                    if let Some(w) = kand.iter().min_by(|x, y| rang(x.0).cmp(&rang(y.0)).then(y.1.partial_cmp(&x.1).unwrap())) {
                        if let Some(x) = fo.iter_mut().find(|x| &x.0 == w.0) {
                            x.1 += 1.0;
                        } else {
                            fo.push((w.0.clone(), 1.0));
                        }
                    }
                }
                fo.sort_by(|a, b| b.1.partial_cmp(&a.1).unwrap());
                match fo.iter().find(|x| x.0 != KREUZ).or(fo.first()) {
                    Some(x) => (Some(x.0.clone()), false),
                    None => (fuehr, rueck),
                }
            }
            (true, None) if !(p.stummel_teile && fz.contains_key(&d)) => (None, true),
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
        ]);
    }
    // Flächen-Tabelle
    let mut fl_z: Vec<Vec<Option<String>>> = vec![];
    let mut n_schwach = 0;
    let mut n_fehler = 0;
    for (fe, teil) in erg.iter().zip(&teile) {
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
    for &(ra, ia, rb, ib) in &topo {
        let (ea, eb) = (enden.get(&(ra, ia)), enden.get(&(rb, ib)));
        let mut verb_m: Option<String> = None;
        let mut verb_geom: Option<String> = None;
        let (luecke, art) = match (ea, eb) {
            (Some(a), Some(b)) => {
                let l = hyp(a.1, b.0);
                let mut art = if l <= 0.5 { "direkt" } else { "luecke" };
                if l > 0.5 && p.lesart_fluss {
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
    if p.lesart_fluss {
        println!(
            "INDUKTION: Übergänge mit Lücke {}: über den Gesamtstrom verbunden {} (davon mit virtuellem Leiter {}), ohne Verbinder {}",
            n_verb.0,
            n_verb.1 + n_verb.2,
            n_verb.2,
            n_verb.0 - n_verb.1 - n_verb.2
        );
    }
    // Schritt 57: Alternativen je Richtung (Rang 1 = gewählter Weg)
    let mut alt_z: Vec<Vec<Option<String>>> = vec![];
    let alt_quelle: Vec<&(usize, usize, f64, f64, Vec<(usize, bool)>)> =
        if p.stummel_teile {
            fz_alt.iter().chain(erg.iter().flat_map(|e| e.alt.iter()).filter(|x| !fz.contains_key(&x.0))).collect()
        } else if p.fenster3 {
            fz_alt.iter().collect()
        } else {
            erg.iter().flat_map(|e| e.alt.iter()).collect()
        };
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
    let sr = format!("\"{}_v7\"", schema);
    db::ausfuehren(&[
        format!("DROP SCHEMA IF EXISTS {} CASCADE", sr),
        format!("CREATE SCHEMA {}", sr),
        format!(
            "CREATE TABLE {}.ergebnis (rvn_id bigint, element_nr text, ri int, fuehr text, rueckfall boolean, m numeric,
             m_gesamt numeric, ohne_m numeric, schieben_m numeric, luecke_m numeric, bruecke_m numeric, zone_m numeric,
             topo_m numeric, pfade int)",
            sr
        ),
        format!("DROP SCHEMA IF EXISTS {} CASCADE", sch),
        format!("CREATE SCHEMA {}", sch),
        format!("CREATE TABLE {}.pfad (rvn_id bigint, ri int, regel text, kante bigint, fuehr text, m numeric, gegen boolean, geom geometry(LineString, 25833))", sch),
        format!(
            "CREATE TABLE {}.flaeche (id int, orig int, flaeche numeric, n_halbkanten int, n_rvn int, umfang numeric, n_knoten int, n_leiter int,
             engpass numeric, i_max numeric, q numeric, diode_it int, zeit_s numeric, ecken_m numeric, flag text, geom geometry(LineString, 25833))",
            sch
        ),
        format!(
            "CREATE TABLE {}.richtung (rvn_id bigint, ri int, flaeche int, laeufe int, m numeric, l numeric, bin_anteil numeric, fuehr text, flag text)",
            sch
        ),
        format!("CREATE TABLE {}.alternative (rvn_id bigint, ri int, rang int, gewicht numeric, anteil numeric, m numeric, hauptform text, geom geometry(MultiLineString, 25833))", sch),
        format!("CREATE TABLE {}.verbindung (rvn_a bigint, ri_a int, rvn_b bigint, ri_b int, art text, luecke_m numeric, gleiche_flaeche boolean, strom_m numeric, geom geometry(LineString, 25833))", sch),
    ]);
    if p.knoten_ring && p.stummel_teile {
        ring_z = ring_lauf(&endwahl);
    }
    if p.pfad_label {
        println!(
            "INDUKTION: Label-geführter Weg: ohne Label/Alternativen {}, Rang 1 passt {}, andere Alternative {}, keine passt {}, gesucht: gefunden {}, ohne Weg {}",
            n_pl[0], n_pl[1], n_pl[2], n_pl[3], n_pl[4], n_pl[5]
        );
    }
    db::schreiben(&format!("{}.ergebnis", sr), &ergebnis_z);
    db::schreiben(&format!("{}.pfad", sch), &pfad_z);
    db::schreiben(&format!("{}.flaeche", sch), &fl_z);
    db::schreiben(&format!("{}.richtung", sch), &diag_z);
    db::schreiben(&format!("{}.verbindung", sch), &verb_z);
    db::schreiben(&format!("{}.alternative", sch), &alt_z);
    {
        // Feldabdeckung: Tabelle bleibt leer (nur im Kantenfenster ohne Stummelteile gefüllt, entfernt)
        let z: Vec<Vec<Option<String>>> = vec![];
        db::ausfuehren(&[format!("CREATE TABLE {}.feld_abdeckung (rvn_id bigint, ri int, bins int, bins_feld int, max_anteil numeric)", sch)]);
        db::schreiben(&format!("{}.feld_abdeckung", sch), &z);
    }
    if p.knoten_ring {
        db::ausfuehren(&[
            format!("CREATE TABLE {}.ring_schritt (knoten bigint, von_ecke int, nach_ecke int, richtung text, rvn_i bigint, ri_i int, rvn_o bigint, ri_o int, art text, luecke_m numeric, m numeric, n_alt int, geom geometry(MultiLineString, 25833))", sch),
            format!("CREATE TABLE {}.ring_abbiegen (knoten bigint, rvn_i bigint, ri_i int, rvn_o bigint, ri_o int, loesung text, grund text, geom geometry(MultiLineString, 25833))", sch),
            format!("CREATE TABLE {}.ring_knoten (knoten bigint, grad int, ecken_ohne_pfad int, ring_vollstaendig boolean, schritte_fehlen int, ecke_direkt int, ccw int, cw int, paar int, luecke int, geom geometry(Point, 25833))", sch),
            format!("CREATE TABLE {}.ring_ecke_ohne_pfad (knoten bigint, ecke int, rvn_i bigint, ri_i int, rvn_o bigint, ri_o int, pfad_i boolean, pfad_o boolean)", sch),
        ]);
        db::schreiben(&format!("{}.ring_schritt", sch), &ring_z.0);
        db::schreiben(&format!("{}.ring_abbiegen", sch), &ring_z.1);
        db::schreiben(&format!("{}.ring_knoten", sch), &ring_z.2);
        db::schreiben(&format!("{}.ring_ecke_ohne_pfad", sch), &ring_z.3);
        db::ausfuehren(&[format!("CREATE TABLE {}.knoten_feld (knoten bigint, rvn_i bigint, ri_i int, rvn_o bigint, ri_o int, wert numeric, geom geometry(MultiLineString, 25833))", sch)]);
        db::schreiben(&format!("{}.knoten_feld", sch), &ring_z.4);
    }
    let strom_z: Vec<Vec<Option<String>>> = erg.iter().flat_map(|e| e.strom_z.iter().cloned()).collect();
    if !strom_z.is_empty() {
        db::ausfuehren(&[format!("CREATE TABLE {}.strom (flaeche int, kante bigint, laengs boolean, strom numeric, emk numeric, g_hin numeric, g_rueck numeric, len numeric, stuetz boolean, geom geometry(LineString, 25833))", sch)]);
        db::schreiben(&format!("{}.strom", sch), &strom_z);
    }
    if !streifen_z.is_empty() {
        db::ausfuehren(&[format!("CREATE TABLE {}.streifen (rvn_id bigint, geom geometry(Polygon, 25833))", sch)]);
        db::schreiben(&format!("{}.streifen", sch), &streifen_z);
    }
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
        hmm_vergleich(&sch, &p.hmm_tab);
    }
    dump_schreiben(&dump_z);
    stroeme
}

/// Vergleich je Richtung mit dem HMM/Viterbi von main: gleich gesamt und ohne die HMM-Richtungen
/// "Kreuzungsweg (Konvertiert)" (Verarbeitungsregel von main, kein Matching-Unterschied). Schreibt <sch>.hmm.
fn hmm_vergleich(sch: &str, hmm_tab: &str) {
    db::ausfuehren(&[format!(
        "CREATE TABLE {sch}.hmm AS SELECT r.rvn_id, r.ri, e.element_nr, r.fuehr, h.fuehr AS hmm, r.fuehr IS NOT DISTINCT FROM h.fuehr AS gleich
         FROM {sch}.richtung r JOIN {ref} e ON e.id = r.rvn_id LEFT JOIN {hmm_tab} h ON h.element_nr = e.element_nr AND h.ri = r.ri",
        ref = db::ref_tab()
    )]);
    let z = db::lesen(&format!(
        "SELECT count(*), count(*) FILTER (WHERE gleich), count(*) FILTER (WHERE hmm IS DISTINCT FROM 'Kreuzungsweg (Konvertiert)'),
                count(*) FILTER (WHERE gleich AND hmm IS DISTINCT FROM 'Kreuzungsweg (Konvertiert)'), count(*) FILTER (WHERE hmm IS NULL)
         FROM {sch}.hmm"
    ));
    if let Some(r) = z.first() {
        println!(
            "HMM-VERGLEICH ({}): gleich {}/{}; ohne HMM-Konvertiert {}/{}; ohne HMM-Wert {}",
            hmm_tab, r[1], r[0], r[3], r[2], r[4]
        );
    }
}

/// Belegvererbung: das HMM beobachtet nur Wege mit routing_id. Ketten von Stücken ohne routing_id (Verbindungen,
/// Fahrbahnstücke) zwischen belegten Stücken erben je Durchlaufrichtung und RVN-Richtung die Belegdichte
/// min(vorwärts, rückwärts): vorwärts = stärkste Dichte, die über ankommende Bögen in die Kette hineinläuft,
/// rückwärts = stärkste Dichte der abgehenden Bögen am anderen Kettenende. Kette insgesamt höchstens `max_m` lang
/// (Abstand vorwärts + rückwärts − eigene Länge). Beleg = Dichte · Länge, nur wenn mehr als der eigene.
fn beleg_erben(beleg: &mut HashMap<(i64, bool), Vec<(i64, i32, f64)>>, max_m: f64) {
    let t0 = Instant::now();
    // (id, source, target, len, ohne routing_id)
    let mut kanten: Vec<(i64, i64, i64, f64, bool)> = vec![];
    for r in db::lesen(&format!("SELECT id, source, target, len, routing_id IS NULL FROM {} WHERE len > 0", db::graph_tab())) {
        kanten.push((r[0].parse().unwrap(), r[1].parse().unwrap(), r[2].parse().unwrap(), r[3].parse().unwrap(), r[4] == "t"));
    }
    let info: HashMap<i64, (i64, i64, f64, bool)> = kanten.iter().map(|k| (k.0, (k.1, k.2, k.3.max(0.5), k.4))).collect();
    // Bogen (kante, vor): Eintritts- und Austrittsknoten
    let ein = |a: (i64, bool)| -> i64 { let k = info[&a.0]; if a.1 { k.0 } else { k.1 } };
    let aus = |a: (i64, bool)| -> i64 { let k = info[&a.0]; if a.1 { k.1 } else { k.0 } };
    let mut an: HashMap<i64, Vec<(i64, bool)>> = HashMap::new();
    let mut ab: HashMap<i64, Vec<(i64, bool)>> = HashMap::new();
    for k in &kanten {
        for vor in [true, false] {
            an.entry(aus((k.0, vor))).or_default().push((k.0, vor));
            ab.entry(ein((k.0, vor))).or_default().push((k.0, vor));
        }
    }
    let ziele: Vec<(i64, bool)> = kanten.iter().filter(|k| k.4 && k.3 <= max_m).flat_map(|k| [(k.0, true), (k.0, false)]).collect();
    // Dichte belegter Bögen (mit routing_id)
    let dichte = |a: (i64, bool)| -> Vec<((i64, i32), f64)> {
        beleg.get(&a).map(|v| v.iter().map(|x| ((x.0, x.1), x.2 / info[&a.0].2)).collect()).unwrap_or_default()
    };
    // fw[a][key] = (Dichte, Abstand vom Kettenanfang bis Ende von a); bw analog vom Kettenende bis Anfang von a
    type Feld = HashMap<(i64, bool), HashMap<(i64, i32), (f64, f64)>>;
    let ausbreiten = |vorwaerts: bool| -> Feld {
        let mut f: Feld = HashMap::new();
        for _ in 0..20 {
            let mut geaendert = false;
            for &a in &ziele {
                let len = info[&a.0].2;
                let knoten = if vorwaerts { ein(a) } else { aus(a) };
                let nb = if vorwaerts { an.get(&knoten) } else { ab.get(&knoten) };
                let mut neu: HashMap<(i64, i32), (f64, f64)> = HashMap::new();
                for &b in nb.into_iter().flatten() {
                    if b.0 == a.0 {
                        continue;
                    }
                    let mut nimm = |key: (i64, i32), d: f64, dist: f64| {
                        if dist > max_m || d <= 0.0 {
                            return;
                        }
                        let e = neu.entry(key).or_insert((0.0, f64::INFINITY));
                        if d > e.0 || (d == e.0 && dist < e.1) {
                            *e = (d, dist);
                        }
                    };
                    if info[&b.0].3 {
                        // Kettenstück: weiterreichen
                        if let Some(m) = f.get(&b) {
                            for (key, &(d, dist)) in m {
                                nimm(*key, d, dist + len);
                            }
                        }
                    } else {
                        for (key, d) in dichte(b) {
                            nimm(key, d, len);
                        }
                    }
                }
                if !neu.is_empty() && f.get(&a) != Some(&neu) {
                    f.insert(a, neu);
                    geaendert = true;
                }
            }
            if !geaendert {
                break;
            }
        }
        f
    };
    let fw = ausbreiten(true);
    let bw = ausbreiten(false);
    let mut neu: Vec<((i64, bool), (i64, i32), f64)> = vec![];
    for (a, mf) in &fw {
        let Some(mb) = bw.get(a) else { continue };
        let len = info[&a.0].2;
        let eigen = beleg.get(a);
        for (key, &(df, sf)) in mf {
            if let Some(&(db_, sb)) = mb.get(key) {
                if sf + sb - len > max_m {
                    continue;
                }
                let b = df.min(db_) * len;
                let alt = eigen.and_then(|v| v.iter().find(|x| (x.0, x.1) == *key)).map(|x| x.2).unwrap_or(0.0);
                if b > alt * 1.0001 + 1e-9 {
                    neu.push((*a, *key, b));
                }
            }
        }
    }
    let n_neu = neu.len();
    for (a, key, b) in neu {
        let v = beleg.entry(a).or_default();
        match v.iter_mut().find(|x| (x.0, x.1) == key) {
            Some(x) => x.2 = b,
            None => v.push((key.0, key.1, b)),
        }
    }
    println!("BELEG_ERBEN: Ketten ohne routing_id bis {} m, {} Belegeinträge gesetzt ({:.1} s)", max_m, n_neu, t0.elapsed().as_secs_f64());
}
