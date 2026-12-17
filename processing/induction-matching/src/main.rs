//! Induktion + Stummelauflösung: RVN-Richtungen per Flächeninduktion auf den TILDA-Routinggraphen.
//! Alle Verfahrensparameter sind fest (Stand Schritt 80 von circuit-stummel-schiene, Lauf k_induktion: Stummelschiene); einstellbar sind nur
//! Schemas, Vergleichstabelle und Gebiet.

mod ausgabe;
mod db;
mod fenster;
mod flaeche;
mod formen;
mod geo;
mod induktion;
mod kontext;
mod lesart;
mod netz;
mod plan;
mod ring;
mod schleife;
mod topo;
mod zweipol;

use clap::Parser;

#[derive(Parser, Debug)]
#[command(about = "Induktion + Stummelauflösung: RVN auf den TILDA-Routinggraphen", rename_all = "snake_case")]
struct Args {
    /// Ausgabeschema (wird neu angelegt)
    #[arg(long)]
    schema: String,
    /// Schema des RVN (reference_edges)
    #[arg(long, default_value = "abgleich_matching_rvn2026_korr")]
    ref_schema: String,
    /// Schema des Routinggraphen (g, aus sql/20_graph.sql)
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
    /// Ketten blockierter Richtungen (Umlauftest) als Fenster mit den Wegen der angrenzenden Lösungen als Schienen
    #[arg(long, default_value_t = true, action = clap::ArgAction::Set)]
    ind_umlauf_fenster: bool,
    /// Flächen mit mehreren Stummeln wie Flächen mit einem lösen (außer Außenfläche)
    #[arg(long, default_value_t = false, action = clap::ArgAction::Set)]
    ind_stummel_wie_einer: bool,
    /// Ohne virtuelle Brückenschleifen: jede innere Fläche (auch mit mehreren Stummeln) per Induktion, danach Stummel,
    /// Sackgassen und Brücken nur als Zweipol mit Schienen aus den Flächenwegen; ohne Zweipol-Weg kein Weg
    #[arg(long, default_value_t = false, action = clap::ArgAction::Set)]
    ind_bruecke_zweipol: bool,
    /// Sehnen der Außenfläche auflösen: Linien, die auf einem Kreis liegen, aber wegen einer Kreuzung ohne Knoten beidseitig an
    /// der Außenfläche liegen; je Kreuzung der kürzere Abschnitt aus den Flächen genommen (eigener Umlauf, Zweipol Fuß -> Fuß)
    #[arg(long, default_value_t = false, action = clap::ArgAction::Set)]
    ind_aussen_sehnen: bool,
    /// Profilweg je Fläche (Kreis nach der Siegerform je Bin) als gewählter Weg
    #[arg(long, default_value_t = false, action = clap::ArgAction::Set)]
    ind_pfad_profil: bool,
    /// Profilweg: Strafe je Meter abweichender Form (in Metern des stärksten Strangs)
    #[arg(long, default_value_t = 30.0)]
    ind_profil_strafe: f64,
    /// Stützleiter auch in Fenstern (Stummel, Spitze–Spitze, Ketten)
    #[arg(long, default_value_t = true, action = clap::ArgAction::Set)]
    ind_fenster_stuetz: bool,
    /// Stützleiter auch in den Brückenschleifen
    #[arg(long, default_value_t = true, action = clap::ArgAction::Set)]
    ind_bruecke_stuetz: bool,
    /// Stützleiter auch im Knotenring (Schiene -> Knotenpunkt -> Schiene)
    #[arg(long, default_value_t = false, action = clap::ArgAction::Set)]
    ind_ring_stuetz: bool,
}

fn ind_par(a: &Args) -> kontext::IndPar {
    kontext::IndPar {
        band: 60.0,
        diode: 10.0,
        schnapp: 0.01,
        flag_q: 0.05,
        schritt: 2.0,
        kern_sigma: 10.0,
        topo_n: 8,
        topo_rest: 0.05,
        fenster_bus: 15.0,
        fenster_max_m: 150.0,
        ring_schiene_m: 40.0,
        stummel_schiene_m: 40.0,
        umlauf_fenster: a.ind_umlauf_fenster,
        stummel_wie_einer: a.ind_stummel_wie_einer,
        bruecke_zweipol: a.ind_bruecke_zweipol,
        aussen_sehnen: a.ind_aussen_sehnen,
        pfad_profil: a.ind_pfad_profil,
        profil_strafe: a.ind_profil_strafe,
        fenster_stuetz: a.ind_fenster_stuetz,
        bruecke_stuetz: a.ind_bruecke_stuetz,
        ring_stuetz: a.ind_ring_stuetz,
        hmm_tab: a.hmm_tab.clone(),
        stuetz: 10.0,
        aussen_m: 3000.0,
        rahmen_m: 2000.0,
        beleg_beta: 10.0,
        weich_min: 0.2,
        strasse_fak: 2.0,
        schleife_breite: 30.0,
        radius_m: a.radius_m,
        lon: a.lon,
        lat: a.lat,
    }
}

fn main() {
    let a = Args::parse();
    db::schemas_setzen(&a.ref_schema, &a.graph_schema);
    plan::lauf(&a.schema, &ind_par(&a));
}
