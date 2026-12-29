//! Formen der Radinfrastruktur (Werte von fuehr), ihr Rang und die Form einer Richtung aus ihrem Weg.

use std::collections::HashMap;

pub(crate) const RAD: [&str; 13] = [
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
    OHNE_SCHILD,
];
pub(crate) const GESCH: &str = "Geschützter Radfahrstreifen";
pub(crate) const BUS: &str = "Bussonderfahrstreifen mit Radverkehr frei (Z245 mit Z1022\u{2010}10)";
pub(crate) const LINIE: &str = "Radfahrstreifen mit Linienverkehr frei (Z237 mit Z1026-32)";
pub(crate) const RADWEG: &str = "Radweg";
/// gemeinsamer Geh- und Radweg mit traffic_sign = none: wie im HMM Radinfrastruktur, heißt aber in der Ausgabe SONST (nur im Graphen so, sql/20_graph.sql)
pub(crate) const OHNE_SCHILD: &str = "Gemeinsamer Geh- und Radweg ohne Schild";
pub(crate) const SONST: &str = "Sonstige Wege (Gehwege, Wege durch Grünflächen, Plätze)";
pub(crate) const MISCH: &str = "Mischverkehr mit motorisiertem Verkehr";
pub(crate) const KREUZ: &str = "Kreuzungsweg";
/// vor allem Verbindungsstücke (cyclewayLink)
pub(crate) const FEHLT: &str = "[TODO] Führung fehlt";
pub(crate) const KEINE: &str = "Keine Radinfrastruktur vorhanden";

pub(crate) fn rang(f: &str) -> i32 {
    if RAD.contains(&f) {
        1
    } else if f == MISCH {
        2
    } else {
        3
    }
}

/// Vorrang aus main (map-matching/config/default.toml, rules.prefer): (besser, schlechter, nur ohne Z237/240/241). Sonst sind Radformen gleich gut
const VORRANG: [(&str, &str, bool); 5] =
    [(GESCH, BUS, false), (BUS, RADWEG, true), (LINIE, RADWEG, true), (BUS, OHNE_SCHILD, false), (LINIE, OHNE_SCHILD, false)];

/// Form a (mit Schild?) geht in main der Form b vor
pub(crate) fn besser(a: (&str, bool), b: (&str, bool)) -> bool {
    VORRANG.iter().any(|v| v.0 == a.0 && v.1 == b.0 && !(v.2 && b.1))
}

/// Meter des Wegs je Form in einem Abschnitt der Halbkante
pub(crate) type Bin = HashMap<String, f64>;

/// Siegerform eines Abschnitts: nur Formen mit mindestens weich_min der Meter; Geschützter Radfahrstreifen schlägt
/// Bussonderfahrstreifen; dann Rang (Radinfrastruktur vor Mischverkehr vor übrigen), dann Meter. None ohne Weg.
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

/// Label einer Richtung: die Form, die die meisten RVN-Meter gewinnt (Abschnitte mit Länge); Kreuzungsweg nur, wenn es nichts anderes gibt.
/// None, wenn kein Abschnitt einen Sieger hat.
pub(crate) fn label(bins: &[(f64, Bin)], weich_min: f64) -> Option<String> {
    let mut fo: Vec<(String, f64)> = vec![];
    for (m, je) in bins {
        if let Some(w) = sieger(je, weich_min) {
            if let Some(x) = fo.iter_mut().find(|x| x.0 == w) {
                x.1 += m;
            } else {
                fo.push((w, *m));
            }
        }
    }
    fo.sort_by(|a, b| b.1.partial_cmp(&a.1).unwrap());
    fo.iter().find(|x| x.0 != KREUZ).or(fo.first()).map(|x| x.0.clone())
}
