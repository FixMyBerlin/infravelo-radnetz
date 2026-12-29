//! Komponente ausgabe: Tabellen eines Laufs anlegen und schreiben, HMM-Vergleich.

use crate::db;

/// Zeile einer Ausgabetabelle (Spalten als Text, NULL = None)
pub(crate) type Zeile = Vec<Option<String>>;

/// Ergebnis eines Laufs, Tabelle für Tabelle
pub(crate) struct Ausgabe {
    pub pfad: Vec<Zeile>,
    /// Lücken als gerade Linie von Weg zu Weg (sprung.rs)
    pub sprung: Vec<Zeile>,
    pub flaeche: Vec<Zeile>,
    pub richtung: Vec<Zeile>,
    pub alternative: Vec<Zeile>,
    /// Abschnitte: Siegerabschnitte je Richtung
    pub abschnitt: Vec<Zeile>,
    /// Knotenrouten
    pub knoten_route: Vec<Zeile>,
    /// Alternativen je Leiter
    pub alternative_leiter: Vec<Zeile>,
    /// Rechnung je Weg (--ind_rechnung)
    pub rechnung: Option<Vec<Zeile>>,
}

/// Schema neu anlegen, alle Tabellen schreiben
pub(crate) fn schreiben(schema: &str, a: &Ausgabe) {
    let sch = format!("\"{}\"", schema);
    db::ausfuehren(&[
        format!("DROP SCHEMA IF EXISTS {} CASCADE", sch),
        format!("CREATE SCHEMA {}", sch),
        format!("CREATE TABLE {}.pfad (rvn_id bigint, ri int, regel text, kante bigint, fuehr text, m numeric, gegen boolean, geom geometry(LineString, 25833))", sch),
        format!("CREATE TABLE {}.sprung (id int, rvn text, m_rvn numeric, m numeric, geom geometry(LineString, 25833))", sch),
        format!(
            "CREATE TABLE {}.flaeche (id int, orig int, flaeche numeric, n_halbkanten int, n_rvn int, umfang numeric, n_knoten int, n_leiter int,
             zeit_s numeric, flag text, geom geometry(LineString, 25833))",
            sch
        ),
        format!(
            "CREATE TABLE {}.richtung (rvn_id bigint, ri int, flaeche int, laeufe int, m numeric, l numeric, bin_anteil numeric, fuehr text, flag text, quelle text, lesart text)",
            sch
        ),
        format!("CREATE TABLE {}.alternative (rvn_id bigint, ri int, rang int, gewicht numeric, anteil numeric, m numeric, hauptform text, geom geometry(MultiLineString, 25833))", sch),
    ]);
    db::schreiben(&format!("{}.pfad", sch), &a.pfad);
    db::schreiben(&format!("{}.sprung", sch), &a.sprung);
    db::schreiben(&format!("{}.flaeche", sch), &a.flaeche);
    db::schreiben(&format!("{}.richtung", sch), &a.richtung);
    db::schreiben(&format!("{}.alternative", sch), &a.alternative);
    if !a.abschnitt.is_empty() {
        db::ausfuehren(&[format!(
            "CREATE TABLE {}.abschnitt (rvn_id bigint, element_nr text, ri int, von numeric, bis numeric, fuehr text, objekt text,
             kante bigint, regel text, geom geometry(LineString, 25833))",
            sch
        )]);
        db::schreiben(&format!("{}.abschnitt", sch), &a.abschnitt);
    }
    {
        // auch leer anlegen (Datensatz A und Karte fragen nach den Tabellen)
        db::ausfuehren(&[
            format!(
                "CREATE TABLE {}.knoten_route (knoten int, rvn_ein bigint, ri_ein int, rvn_aus bigint, ri_aus int, nr int,
                 kante bigint, hin boolean, fuehr text, m numeric, teil text, status text, feld text, pol text,
                 gegen_einbahn boolean, geom geometry(LineString, 25833))",
                sch
            ),
            format!(
                "CREATE TABLE {}.alternative_leiter (rvn_id bigint, ri int, rang int, kante bigint, anteil numeric,
                 geom geometry(LineString, 25833))",
                sch
            ),
        ]);
        db::schreiben(&format!("{}.knoten_route", sch), &a.knoten_route);
        db::schreiben(&format!("{}.alternative_leiter", sch), &a.alternative_leiter);
    }
    if let Some(r) = &a.rechnung {
        db::ausfuehren(&[format!(
            "CREATE TABLE {}.rechnung (rvn_id bigint, ri int, kante bigint, fuehr text, gewaehlt boolean, mehr numeric, ohne text, eigen jsonb, weg jsonb, umweg jsonb,
             kanten_weg bigint[], kanten_umweg bigint[], geom geometry(MultiLineString, 25833))",
            sch
        )]);
        db::schreiben(&format!("{}.rechnung", sch), r);
    }
}

/// Vergleich je Richtung mit dem HMM/Viterbi von main: gleich gesamt und ohne die HMM-Richtungen
/// "Kreuzungsweg (Konvertiert)" (Verarbeitungsregel von main, kein Matching-Unterschied). Schreibt <sch>.hmm.
pub(crate) fn hmm_vergleich(sch: &str, hmm_tab: &str) {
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
