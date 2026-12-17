//! Gemeinsamer Kontext eines Laufs für die Löser: Parameter, Topologie, Leiternetz, Diagnose-Sammler.

use crate::ausgabe::Zeile;
use crate::induktion::IndPar;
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
