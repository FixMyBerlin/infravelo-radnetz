//! Komponente lesart: aus einem gelösten Strom Wege, Alternativen und Labels je RVN-Richtung lesen.
//! Hier zunächst die Lesregel der Führungsform (Siegerform je 5-m-Bin, Label einer Richtung).

use crate::induktion::{rang, BUS, GESCH, KREUZ};
use std::collections::HashMap;

/// Vorwärtsstrom je Form in einem 5-m-Bin
pub(crate) type Bin = HashMap<String, f64>;

/// Siegerform eines Bins: nur Formen mit mindestens weich_min des Vorwärtsstroms; Geschützter Radfahrstreifen schlägt
/// Bussonderfahrstreifen; dann Rang (Radinfrastruktur vor Mischverkehr vor übrigen), dann Strom. None ohne Strom.
pub(crate) fn sieger(je: &Bin, weich_min: f64) -> Option<String> {
    let ges: f64 = je.values().sum();
    if ges <= 0.0 {
        return None;
    }
    let mut kand: Vec<(&String, f64)> = je.iter().map(|(f, &w)| (f, w)).filter(|x| x.1 >= weich_min * ges).collect();
    if kand.iter().any(|x| x.0 == GESCH) {
        kand.retain(|x| x.0 != BUS);
    }
    kand.iter()
        .min_by(|x, y| rang(x.0).cmp(&rang(y.0)).then(y.1.partial_cmp(&x.1).unwrap()))
        .map(|x| x.0.clone())
}

/// Label einer Richtung: die Form, die die meisten Bins gewinnt; Kreuzungsweg nur, wenn es nichts anderes gibt.
/// None, wenn kein Bin einen Sieger hat.
pub(crate) fn label(bins: &[Bin], weich_min: f64) -> Option<String> {
    let mut fo: Vec<(String, f64)> = vec![];
    for je in bins {
        if let Some(w) = sieger(je, weich_min) {
            if let Some(x) = fo.iter_mut().find(|x| x.0 == w) {
                x.1 += 1.0;
            } else {
                fo.push((w, 1.0));
            }
        }
    }
    fo.sort_by(|a, b| b.1.partial_cmp(&a.1).unwrap());
    fo.iter().find(|x| x.0 != KREUZ).or(fo.first()).map(|x| x.0.clone())
}
