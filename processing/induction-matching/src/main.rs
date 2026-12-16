//! Induktion + Stummelauflösung: RVN-Richtungen per Flächeninduktion auf den TILDA-Routinggraphen.
//! Alle Verfahrensparameter sind fest (Stand Schritt 80 von circuit-stummel-schiene, Lauf k_induktion: Stummelschiene, HMM-Lesart aus); einstellbar sind nur
//! Schemas, Vergleichstabelle und Gebiet.

mod db;
mod geo;
mod hmm;
mod induktion;

use clap::Parser;

#[derive(Parser, Debug)]
#[command(about = "Induktion + Stummelauflösung: RVN auf den TILDA-Routinggraphen")]
struct Args {
    /// Ausgabeschema (wird neu angelegt)
    #[arg(long)]
    schema: String,
    /// Schema des RVN (reference_edges)
    #[arg(long, default_value = "abgleich_matching_rvn2026_korr")]
    ref_schema: String,
    /// Schema des Routinggraphen (g, aus sql/graph.sql)
    #[arg(long, default_value = "abgleich_graph_rvn2026")]
    graph_schema: String,
    /// Vergleichstabelle HMM/Viterbi (element_nr, ri, fuehr); leer = kein Vergleich
    #[arg(long, default_value = "abgleich_hmm.richtung")]
    hmm_tab: String,
    /// Gebiet: Radius in m um lon/lat (0 = ganzes RVN)
    #[arg(long, default_value_t = 0.0)]
    radius_m: f64,
    #[arg(long, default_value_t = 13.383535)]
    lon: f64,
    #[arg(long, default_value_t = 52.493659)]
    lat: f64,
}

fn ind_par(a: &Args) -> induktion::IndPar {
    induktion::IndPar {
        hmm_par: crate::hmm::HmmPar {
            schritt: 5.0,
            radius: 30.0,
            max_kand: 8,
            sigma: 10.0,
            kappa: 3.0,
            null_log: -4.5,
            null_wechsel: 2.0,
            beta: 4.0,
            sprung_m: 30.0,
            ohne_richtung: false,
        },
        topo: "rvn".to_string(),
        band: 60.0,
        diode: 10.0,
        wechsel_m: 0.0,
        schnapp: 0.01,
        flag_q: 0.05,
        schritt: 2.0,
        lesart_gierig: false,
        lesart_kosten: false,
        lesart_fluss: true,
        kern_sigma: 10.0,
        kern_nur_rid: true,
        fluss_innen: true,
        ohne_sackgassen: false,
        schnitt_m: false,
        schnitt_topo: true,
        topo_n: 8,
        topo_rest: 0.05,
        fenster3: true,
        fenster_bus: 15.0,
        fenster_emk: false,
        fenster_station: true,
        fenster_kleben: false,
        fenster_treff: false,
        fenster_schwarz: false,
        fenster_blend: false,
        fenster_k: 2,
        fenster_proj: false,
        fenster_topo: false,
        fenster_knoten: true,
        fenster_max_m: 150.0,
        fenster_rueckfall_kanten: false,
        knoten_ring: true,
        ring_schiene_m: 40.0,
        feld_flaeche: false,
        luecken_finden: false,
        luecken_aus: "".to_string(),
        feld_global: false,
        feld_schichten: false,
        feld_proj_ganz: false,
        feld_spannung: false,
        feld_quartett: false,
        spuren: false,
        spur_abbiegen: 1.0,
        spuren_stummel: false,
        stummel_teile: true,
        pfad_label: false,
        pfad_suche: false,
        kuerzeste: false,
        abschnitt_einzeln: false,
        alt_label: true,
        luecken_ohne_kern: false,
        stummel_schiene: true,
        stummel_schiene_m: 40.0,
        hmm_lesart: "".to_string(),
        hmm_linien: false,
        luecken_abschnitt: false,
        luecken_paare: false,
        topo_rueckfall: true,
        schnitt_r: 100.0,
        kopplung_global: false,
        durchschlag: false,
        ds_max: 25.0,
        ds_umweg: 5.0,
        ds_f0: 0.3,
        ds_a: 0.01,
        ds_log: false,
        ds_d0: 10.0,
        ds_r: 10.0,
        kern_streifen: false,
        hmm_tab: a.hmm_tab.clone(),
        topo_gemeinsam: 0.0,
        stuetz: 10.0,
        aussen_m: 3000.0,
        rahmen_m: 2000.0,
        linie: true,
        prior: "typmal".to_string(),
        beleg_beta: 10.0,
        linie_sigma: 30.0,
        leitwert_std: true,
        lesart_strom: true,
        weich_min: 0.2,
        feld_regelkonform: true,
        streifen: 0.0,
        bruecke_flaeche: false,
        bruecke_spuren: true,
        bruecke_breite: 0.0,
        fuss_fak: 1.0,
        strasse_fak: 2.0,
        kreuzung_rad: false,
        quer_l: 0.0,
        quer_beta: 10.0,
        schleife: true,
        schleife_breite: 30.0,
        beleg_erben_m: 0.0,
        radius_m: a.radius_m,
        lon: a.lon,
        lat: a.lat,
        knoten_modus: 0,
        pfad_wahl: 0,
        beleg_tabelle: String::new(),
    }
}

fn main() {
    let a = Args::parse();
    db::schemas_setzen(&a.ref_schema, &a.graph_schema);
    induktion::lauf(&a.schema, &ind_par(&a), true);
}
