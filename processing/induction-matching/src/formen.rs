//! Formen der Radinfrastruktur (Werte von fuehr) und ihr Rang für die Lesart.

pub(crate) const RAD: [&str; 12] = [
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
pub(crate) const GESCH: &str = "Geschützter Radfahrstreifen";
pub(crate) const BUS: &str = "Bussonderfahrstreifen mit Radverkehr frei (Z245 mit Z1022\u{2010}10)";
pub(crate) const MISCH: &str = "Mischverkehr mit motorisiertem Verkehr";
pub(crate) const KREUZ: &str = "Kreuzungsweg";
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
