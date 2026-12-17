//! Gemeinsamer Kontext eines Laufs für die Löser: Parameter, Topologie, Leiternetz, Diagnose-Sammler.

use crate::ausgabe::Zeile;
use crate::netz::Netz;
use crate::topo::Topologie;
use std::collections::{HashMap, HashSet};
use std::sync::Mutex;

/// Ergebnis der Fenster: Weg je Halbkante (Leiter, Zahl der Alternativen) und Alternativen
/// (Halbkante, Rang, Gewicht, Anteil, Leiter)
pub(crate) type FzErg = (
    HashMap<usize, (Vec<(usize, bool)>, usize)>,
    Vec<(usize, usize, f64, f64, Vec<(usize, bool)>)>,
);
/// Wartendes Stummelstück: Einheiten, Fuß am Anfang, Fuß am Ende, Umlauf
pub(crate) type Aufschub = (Vec<usize>, Option<usize>, Option<usize>, usize);
/// Zweiter Fensterlauf mit festen Schienen: Einheiten, Schiene am Anfang, Schiene am Ende
pub(crate) type Zweit = (Vec<usize>, Option<HashSet<usize>>, Option<HashSet<usize>>);
/// Knotenring: ring_schritt, ring_abbiegen, ring_knoten, ring_ecke_ohne_pfad
pub(crate) type RingZ = (Vec<Zeile>, Vec<Zeile>, Vec<Zeile>, Vec<Zeile>);

/// Brückenschleife je Richtung: Vorwärtsstrom je Bin und Form, Strom je Leiter
pub(crate) type LJe = Vec<((i64, i32), Vec<HashMap<String, f64>>, HashMap<usize, (bool, f64)>)>;
/// Halbkanten-Geometrie je RVN-Linie und Seite (Linie, Hülle)
pub(crate) type Halb = Vec<[Option<(Vec<crate::geo::P2>, [f64; 4])>; 2]>;

pub(crate) struct Kontext<'a> {
    pub p: &'a IndPar,
    pub tp: &'a Topologie,
    pub netz: &'a Netz,
    /// Strom über Stützleiter (-> <schema>.stuetz_strom)
    pub stuetz_z: &'a Mutex<Vec<Zeile>>,
    /// Fenster ohne Weg (-> <schema>.fenster_ohne_weg)
    pub fenster_fehl: &'a Mutex<Vec<Zeile>>,
    /// Wartende Stummelstücke für den zweiten Fensterlauf
    pub aufschub: &'a Mutex<Vec<Aufschub>>,
}

/// Verfahrensparameter (fest in main.rs, nur hmm_tab und Gebiet einstellbar)
pub struct IndPar {
    /// Band (m) um Umlauf bzw. Fensterlinie: Leiter im Netz der Lösung
    pub band: f64,
    /// Widerstandsfaktor der Einbahn-Gegenrichtung (Diode)
    pub diode: f64,
    /// Fangradius (m) für gemeinsame Linienenden der RVN
    pub schnapp: f64,
    /// Fläche "schwach", wenn Engpass · Umfang / Fläche darunter liegt
    pub flag_q: f64,
    /// Abtastschritt (m) der EMK
    pub schritt: f64,
    /// Leitwert aus dem Kern der Flächenschleife (Schritt 50): σ in m, Parabel 1 - d²/(9σ²)
    pub kern_sigma: f64,
    /// Gewinn des Kerns im Leitwert: 1 + beleg_beta · Kern
    pub beleg_beta: f64,
    /// Vergleichsbasis HMM/Viterbi von main (element_nr, ri, fuehr); leer = kein Vergleich
    pub hmm_tab: String,
    /// Schritt 57: höchstens topo_n Kreise / Wege je Zerlegung, Ende bei Reststrom < topo_rest
    pub topo_n: usize,
    pub topo_rest: f64,
    /// Schritt 62: Schienenradius (m) der Fenster, Abschnittslänge höchstens fenster_max_m
    pub fenster_bus: f64,
    pub fenster_max_m: f64,
    /// Schritt 63: Schienenlänge (m) der Ringschritte
    pub ring_schiene_m: f64,
    /// Schritt 78: Stummelschiene am Fuß = Flächenweg bis x m
    pub stummel_schiene_m: f64,
    /// Ketten blockierter Richtungen (Umlauftest) als Fenster mit den Wegen der angrenzenden Lösungen als Schienen
    pub umlauf_fenster: bool,
    /// Flächen mit mehreren Stummeln wie Flächen mit einem lösen (außer Außenfläche)
    pub stummel_wie_einer: bool,
    /// --ind_bruecke_zweipol: keine virtuellen Brückenschleifen; innere Flächen per Induktion, Brücken als Zweipol
    pub bruecke_zweipol: bool,
    /// --ind_aussen_sehnen: Sehnen der Außenfläche an Kreuzungen ohne Knoten auflösen (kürzerer Abschnitt raus)
    pub aussen_sehnen: bool,
    /// Profilweg: je Fläche ein Kreis mit Umlaufzahl 1 auf dem vollen Strom, Kosten Länge·Imax/|I| + profil_strafe je
    /// Meter, auf dem die Form des Leiters nicht der Siegerform des Bins (Strom-Lesart) entspricht; sein Stück wird der Weg
    pub pfad_profil: bool,
    /// Stützleiter (Widerstand Länge·stuetz) auch in Fenstern, Brückenschleifen und (wahlweise) im Knotenring
    pub fenster_stuetz: bool,
    pub bruecke_stuetz: bool,
    pub ring_stuetz: bool,
    pub profil_strafe: f64,
    /// Stützleiter längs der RVN-Linie: Widerstand Länge · stuetz
    pub stuetz: f64,
    /// Außenfläche in Stücke von etwa x m Rand teilen (Rahmen um das Netz; 0 = aus)
    pub aussen_m: f64,
    /// Rahmenabstand (m) um die Netz-Hülle
    pub rahmen_m: f64,
    /// Lesart: Formen mit >= weich_min des Vorwärtsstroms je Bin (Rang, dann Strom)
    pub weich_min: f64,
    /// Widerstandsfaktor Straße (Misch) und übrige Formen (Fußwege, untypisiert) gegen Radinfra 1.0
    pub strasse_fak: f64,
    /// Sackgassen/Brücken über virtuelle Schleifen: Breite des Flussgebiets jenseits des Straßenrands
    pub schleife_breite: f64,
    /// Gebiet: Radius (m) um lon/lat (0 = ganzes RVN)
    pub radius_m: f64,
    pub lon: f64,
    pub lat: f64,
}
