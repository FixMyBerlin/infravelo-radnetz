//! Komponente ausgabe: Tabellen eines Laufs anlegen und schreiben (Schema des Laufs und <schema>_v7), HMM-Vergleich.

use crate::db;

/// Zeile einer Ausgabetabelle (Spalten als Text, NULL = None)
pub(crate) type Zeile = Vec<Option<String>>;

/// Ergebnis eines Laufs, Tabelle für Tabelle
pub(crate) struct Ausgabe {
    pub ergebnis: Vec<Zeile>,
    pub pfad: Vec<Zeile>,
    pub flaeche: Vec<Zeile>,
    pub richtung: Vec<Zeile>,
    pub verbindung: Vec<Zeile>,
    pub alternative: Vec<Zeile>,
    /// Knotenring: ring_schritt, ring_abbiegen, ring_knoten, ring_ecke_ohne_pfad
    pub ring: (Vec<Zeile>, Vec<Zeile>, Vec<Zeile>, Vec<Zeile>),
    pub stuetz_strom: Vec<Zeile>,
    pub fenster_ohne_weg: Vec<Zeile>,
    pub umlauf_blockiert: Vec<Zeile>,
}

/// Schemas <schema> und <schema>_v7 neu anlegen, alle Tabellen schreiben
pub(crate) fn schreiben(schema: &str, a: &Ausgabe) {
    let sch = format!("\"{}\"", schema);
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
            "CREATE TABLE {}.richtung (rvn_id bigint, ri int, flaeche int, laeufe int, m numeric, l numeric, bin_anteil numeric, fuehr text, flag text, quelle text, lesart text)",
            sch
        ),
        format!("CREATE TABLE {}.alternative (rvn_id bigint, ri int, rang int, gewicht numeric, anteil numeric, m numeric, hauptform text, geom geometry(MultiLineString, 25833))", sch),
        format!("CREATE TABLE {}.verbindung (rvn_a bigint, ri_a int, rvn_b bigint, ri_b int, art text, luecke_m numeric, gleiche_flaeche boolean, strom_m numeric, geom geometry(LineString, 25833))", sch),
    ]);
    db::schreiben(&format!("{}.ergebnis", sr), &a.ergebnis);
    db::schreiben(&format!("{}.pfad", sch), &a.pfad);
    db::schreiben(&format!("{}.flaeche", sch), &a.flaeche);
    db::schreiben(&format!("{}.richtung", sch), &a.richtung);
    db::schreiben(&format!("{}.verbindung", sch), &a.verbindung);
    db::schreiben(&format!("{}.alternative", sch), &a.alternative);
    {
        // Feldabdeckung: Tabelle bleibt leer (nur im Kantenfenster ohne Stummelteile gefüllt, entfernt)
        let z: Vec<Vec<Option<String>>> = vec![];
        db::ausfuehren(&[format!(
            "CREATE TABLE {}.feld_abdeckung (rvn_id bigint, ri int, bins int, bins_feld int, max_anteil numeric)",
            sch
        )]);
        db::schreiben(&format!("{}.feld_abdeckung", sch), &z);
    }
    {
        db::ausfuehren(&[
            format!("CREATE TABLE {}.ring_schritt (knoten bigint, von_ecke int, nach_ecke int, richtung text, rvn_i bigint, ri_i int, rvn_o bigint, ri_o int, art text, luecke_m numeric, m numeric, n_alt int, geom geometry(MultiLineString, 25833))", sch),
            format!("CREATE TABLE {}.ring_abbiegen (knoten bigint, rvn_i bigint, ri_i int, rvn_o bigint, ri_o int, loesung text, grund text, geom geometry(MultiLineString, 25833))", sch),
            format!("CREATE TABLE {}.ring_knoten (knoten bigint, grad int, ecken_ohne_pfad int, ring_vollstaendig boolean, schritte_fehlen int, ecke_direkt int, ccw int, cw int, paar int, luecke int, geom geometry(Point, 25833))", sch),
            format!("CREATE TABLE {}.ring_ecke_ohne_pfad (knoten bigint, ecke int, rvn_i bigint, ri_i int, rvn_o bigint, ri_o int, pfad_i boolean, pfad_o boolean)", sch),
        ]);
        db::schreiben(&format!("{}.ring_schritt", sch), &a.ring.0);
        db::schreiben(&format!("{}.ring_abbiegen", sch), &a.ring.1);
        db::schreiben(&format!("{}.ring_knoten", sch), &a.ring.2);
        db::schreiben(&format!("{}.ring_ecke_ohne_pfad", sch), &a.ring.3);
        db::ausfuehren(&[format!("CREATE TABLE {}.knoten_feld (knoten bigint, rvn_i bigint, ri_i int, rvn_o bigint, ri_o int, wert numeric, geom geometry(MultiLineString, 25833))", sch)]);
        // Knotenfeld: Tabelle bleibt leer (nur in den entfernten Knotenmodi Mehrtor/Randströme gefüllt)
        let z: Vec<Vec<Option<String>>> = vec![];
        db::schreiben(&format!("{}.knoten_feld", sch), &z);
    }
    {
        let z = &a.stuetz_strom;
        db::ausfuehren(&[format!(
            "CREATE TABLE {}.stuetz_strom (art text, rvn_id bigint, ri int, rvn_o bigint, ri_o int, anteil numeric, m numeric)",
            sch
        )]);
        db::schreiben(&format!("{}.stuetz_strom", sch), z);
    }
    {
        let z = &a.fenster_ohne_weg;
        db::ausfuehren(&[format!(
            "CREATE TABLE {}.fenster_ohne_weg (art text, status int, grund text, n_abschnitte int, m numeric, rvn_ids text,
             geom geometry(LineString, 25833))",
            sch
        )]);
        db::schreiben(&format!("{}.fenster_ohne_weg", sch), z);
    }
    db::ausfuehren(&[format!(
        "CREATE TABLE {}.umlauf_blockiert (flaeche int, orig int, aussen boolean, n_halbkanten int, n_frei int, n_gesperrt int,
         rvn_id bigint, ri int, art text, geom geometry(LineString, 25833))",
        sch
    )]);
    db::schreiben(&format!("{}.umlauf_blockiert", sch), &a.umlauf_blockiert);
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
