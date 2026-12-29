//! Gemeinsamer Kontext eines Laufs: Parameter, Topologie, Leiternetz, Sammler der Fenster.

use crate::geo::P2;
use crate::netz::Netz;
use crate::topo::Topologie;
use std::collections::{HashMap, HashSet};
use std::sync::Mutex;

/// Weg über reale Leiter: (Leiter, Fahrt a -> b)
pub(crate) type Weg = Vec<(usize, bool)>;
/// Weg einer Halbkante: je Leiter das Teilstück, das nach θ zu ihr gehört. Gleich ist er bei gleichen Leitern
#[derive(Clone, Default)]
pub(crate) struct TeilWeg {
    pub l: Weg,
    pub teil: Vec<crate::lesart::Anteil>,
}

impl std::ops::Deref for TeilWeg {
    type Target = Weg;
    fn deref(&self) -> &Weg {
        &self.l
    }
}

impl PartialEq for TeilWeg {
    fn eq(&self, o: &Self) -> bool {
        self.l == o.l
    }
}

impl FromIterator<((usize, bool), crate::lesart::Anteil)> for TeilWeg {
    fn from_iter<I: IntoIterator<Item = ((usize, bool), crate::lesart::Anteil)>>(i: I) -> Self {
        let (l, teil) = i.into_iter().unzip();
        TeilWeg { l, teil }
    }
}

/// gewählter Weg je Halbkante und Zahl der Alternativen
pub(crate) type Wege = HashMap<usize, (TeilWeg, usize)>;
/// Alternative: Halbkante, Rang, Gewicht, Anteil, Leiter
pub(crate) type Alternative = (usize, usize, f64, f64, TeilWeg);
/// Ergebnis der Fenster
pub(crate) type FzErg = (Wege, Vec<Alternative>);
/// Wartendes Stummelstück: Einheiten, Fuß am Anfang, Fuß am Ende, Umlauf
pub(crate) type Aufschub = (Vec<usize>, Option<usize>, Option<usize>, usize);
/// Zweiter Fensterlauf mit festen Schienen: Einheiten, Schiene am Anfang, Schiene am Ende
pub(crate) type Zweit = (Vec<usize>, Option<HashSet<usize>>, Option<HashSet<usize>>);

pub(crate) struct Kontext<'a> {
    pub p: &'a IndPar,
    pub tp: &'a Topologie,
    pub netz: &'a Netz,
    /// Wartende Stummelstücke für den zweiten Fensterlauf
    pub aufschub: &'a Mutex<Vec<Aufschub>>,
    /// Lückenstücke des gewählten Fensterwegs je Halbkante (gilt zusammen mit dem Eintrag in fz)
    pub fenster_luecken: &'a Mutex<HashMap<usize, Vec<Vec<P2>>>>,
    /// gewählter Fensterweg von Halbkanten ohne Alternative (reale Leiter, Lückenstücke); nur, wenn die Richtung sonst keinen hat
    pub fenster_nur: &'a Mutex<HashMap<usize, (TeilWeg, Vec<Vec<P2>>)>>,
    /// Rechnungen je Weg (--ind_rechnung)
    pub rechnungen: &'a Mutex<Vec<crate::rechnung::Rechnung>>,
}

/// Verfahrensparameter (main.rs `ind_par`: fest oder aus den Schaltern)
pub struct IndPar {
    /// Band (m) um Umlauf bzw. Fensterlinie: Leiter im Netz
    pub band: f64,
    /// Wege alle x m geteilt, jeder Teilpunkt mit Stich zur Stütze (0 = nur Kreuzungen)
    pub stich_m: f64,
    /// Fangradius (m) für gemeinsame Linienenden der RVN
    pub schnapp: f64,
    /// Vergleichsbasis HMM/Viterbi von main (element_nr, ri, fuehr); leer = kein Vergleich
    pub hmm_tab: String,
    /// Schienenradius (m) der Fenster, Abschnittslänge höchstens fenster_max_m
    pub fenster_bus: f64,
    pub fenster_max_m: f64,
    /// Stummelschiene am Fuß = Flächenweg bis x m
    pub stummel_schiene_m: f64,
    /// Außenfläche in Stücke von etwa x m Rand teilen (Rahmen um das Netz; 0 = aus)
    pub aussen_m: f64,
    /// Rahmenabstand (m) um die Netz-Hülle
    pub rahmen_m: f64,
    /// Form je Abschnitt: nur Formen mit mindestens diesem Anteil der Meter
    pub weich_min: f64,
    /// σ des Abstands (geometrie.rs)
    pub geo_sigma: f64,
    /// Preis je Klasse in Metern je Meter Fortschritt (suche::preis)
    pub klassen: [f64; 7],
    pub ablesen: f64,
    pub trimm: f64,
    /// Trimmen rechnet den Stich davor mit an
    pub trimm_stich: bool,
    /// Stufe der Stütze auf ihre Länge, mindestens auf den Fortschritt
    pub stuetze_laenge: bool,
    /// Bonus je Meter Fortschritt für den besten Typ je θ (suche::geschlagen), 0 = aus
    pub bonus: f64,
    /// verglichen mit Wegen bis so viele Meter vom RVN
    pub bonus_bis: f64,
    /// Alternativen als Umwege mit höchstens so vielen zusätzlichen Metern (umwege.rs)
    pub alt_umweg: f64,
    /// Alternativen als Umwege höchstens so weit vom RVN (Wurzel des mittleren d²), 0 = ohne Grenze
    pub alt_abstand: f64,
    /// Alternativen aus derselben Suche mit diesen höheren Boni statt als Umwege (leer = Umwege)
    pub alt_bonus: Vec<f64>,
    /// --ind_rechnung: Tabelle rechnung schreiben
    pub rechnung: bool,
    /// kleinster Anteil projizierter Meter je Meter Weg (lesart::plausibel), 0 = aus
    pub plausibel: f64,
    /// Meter längs, ab denen ein Teil der Netzkante sie hält (lesart::laengs_meter), 0 = aus
    pub plausibel_teil: f64,
    /// --ind_knoten_*: Knotenrouten
    pub knoten_delta: f64,
    pub knoten_insel: bool,
    pub knoten_pol_weg: bool,
    /// Gebiet: Radius (m) um lon/lat (0 = ganzes RVN)
    pub radius_m: f64,
    pub lon: f64,
    pub lat: f64,
}
