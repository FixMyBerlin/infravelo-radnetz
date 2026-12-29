//! RVN-Richtungen auf den TILDA-Routinggraphen: kürzester Weg je Fläche und Fenster in der Lage θ längs der RVN-Linie.
//! Feste Verfahrensparameter in `ind_par`; einstellbar sind Schemas, Vergleichstabelle, Gebiet und die Schalter unten
//! (README „Schalter“).

mod abschnitt;
mod ausgabe;
mod dag;
mod db;
mod fenster;
mod flaeche;
mod formen;
mod geo;
mod geometrie;
mod harmonisch;
mod knoten_netz;
mod knoten_route;
mod kontext;
mod lesart;
mod netz;
mod plan;
mod rechnung;
mod sprung;
mod suche;
mod topo;
mod umwege;

use clap::Parser;

#[derive(Parser, Debug)]
#[command(about = "RVN auf den TILDA-Routinggraphen: kürzeste Wege längs θ", rename_all = "snake_case")]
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
    /// Stiche zur Stütze nicht nur an Kreuzungen: Wege in Stücke bis x m teilen, jeder Teilpunkt zählt wie eine Kreuzung (0 = aus)
    #[arg(long, default_value_t = 25.0)]
    ind_stich_m: f64,
    /// Abstand vom RVN in den Kosten, Mittel von d² / 2σ² über die Proben des Leiters: σ in m
    #[arg(long, default_value_t = 15.0)]
    ind_geo_sigma: f64,
    /// Kosten eines Leiters in Metern = Länge + m · (Preis der Klasse + Mittel d² / 2σ²), m = Fortschritt längs des RVN. Preis je Meter für
    /// Radinfrastruktur, Straße, Weg mit Radzugang, Weg ohne Radzugang (auch Fahrbahn mit use_sidepath), gegen die Einbahn, OSM außerhalb von
    /// TILDA routing, Stütze
    #[arg(long, value_delimiter = ',', default_value = "0,1,2,3,3,3,4")]
    ind_klassen: Vec<f64>,
    /// Wege an der Stütze: Rand neben einem Stützstück, der samt Stich davor unter q θ-Metern je realem Meter bleibt, wird Lücke (0 = aus)
    #[arg(long, default_value_t = 0.5)]
    ind_trimm: f64,
    /// beim Trimmen zählt der Stich davor zur Länge des Stücks mit; false = ein Stück wird nur Lücke, wenn es selbst kaum vorankommt
    #[arg(long, default_value_t = true, action = clap::ArgAction::Set)]
    ind_trimm_stich: bool,
    /// Stufe der Stütze zählt auf ihre tatsächliche Länge, mindestens auf den Fortschritt: ein Quersprung kostet je Meter so viel wie eine Lücke
    #[arg(long, default_value_t = true, action = clap::ArgAction::Set)]
    ind_stuetze_laenge: bool,
    /// Bonus je Meter Fortschritt für den besten Typ an jeder Stelle θ: Klasse, in der Radinfrastruktur die Vorrangregeln von main (Geschützter vor
    /// Busspur, Busspur vor Radweg ohne Schild). Gerechnet als Aufpreis für alle, neben denen ein besserer Weg liegt (0 = aus)
    #[arg(long, default_value_t = 1.0)]
    ind_bonus: f64,
    /// dabei verglichen mit Wegen bis so viele Meter vom RVN
    #[arg(long, default_value_t = 30.0)]
    ind_bonus_bis: f64,
    /// Alternativen als Umwege vom fertigen Weg (umwege.rs): alle Wege aus TILDA routing mit höchstens so vielen zusätzlichen Metern
    #[arg(long, default_value_t = 25.0)]
    ind_alt_umweg: f64,
    /// Alternativen aus --ind_alt_umweg höchstens so viele Meter vom RVN entfernt (0 = ohne Grenze)
    #[arg(long, default_value_t = 30.0)]
    ind_alt_abstand: f64,
    /// Alternativen aus der Wegsuche selbst: dieselbe Suche mit jedem dieser höheren Boni; wo ein anderer Weg gewinnt, ist er eine Alternative.
    /// Leer = Umwege (--ind_alt_umweg)
    #[arg(long, value_delimiter = ',')]
    ind_alt_bonus: Vec<f64>,
    /// Tabelle rechnung schreiben (rechnung.rs): je Weg neben dem gewählten die Kosten beider Seiten nach Posten; ändert am Ergebnis nichts
    #[arg(long, default_value_t = false, action = clap::ArgAction::Set)]
    ind_rechnung: bool,
    /// Plausibilität der Projektion: Stücke des Wegs am Ende einer RVN-Kante, die sich auf weniger als diesen Anteil ihrer Länge auf die RVN-Kante projizieren, bekommen dort
    /// keine Meter; main füllt sie mit dem Nachbarn (0 = aus)
    #[arg(long, default_value_t = 0.5)]
    ind_plausibel: f64,
    /// Netzkante für --ind_plausibel teilen: sie behält ihre Meter, wenn ein zusammenhängender Teil auf mindestens so viele Meter längs projiziert (0 = nur Anfang und Ende)
    #[arg(long, default_value_t = 3.0)]
    ind_plausibel_teil: f64,
    /// Station des Wegs = nächste Stelle der RVN-Linie bis so viel m um die Station nach θ, auch die Grenze am RVN-Knoten (0 = aus, nach θ)
    #[arg(long, default_value_t = 30.0)]
    ind_ablesen: f64,
    /// Abstand des Knotenschnitts vom Knoten längs des Arms in m (höchstens halbe Armlänge)
    #[arg(long, default_value_t = 25.0)]
    ind_knoten_delta: f64,
    /// Armpaare ohne Feld (Pol leer, z. B. Ring -> Ring am Kreisverkehr) ein zweites Mal mit Feld über die
    /// Arme dazwischen bis 100 m (höchstens halbe Armlänge) statt bis zum Schnitt δ
    #[arg(long, default_value_t = true, action = clap::ArgAction::Set)]
    ind_knoten_insel: bool,
    /// Pol eines Armpaars = alle Knoten des eigenen Wegs jenseits des Schnitts (längs des Wegs mit der Kreuzung
    /// verbunden) statt nur der Knoten der Kreuzung
    #[arg(long, default_value_t = true, action = clap::ArgAction::Set)]
    ind_knoten_pol_weg: bool,
}

fn ind_par(a: &Args) -> kontext::IndPar {
    kontext::IndPar {
        band: 60.0,
        stich_m: a.ind_stich_m,
        schnapp: 0.01,
        hmm_tab: a.hmm_tab.clone(),
        fenster_bus: 15.0,
        fenster_max_m: 150.0,
        stummel_schiene_m: 40.0,
        aussen_m: 3000.0,
        rahmen_m: 2000.0,
        weich_min: 0.2,
        geo_sigma: a.ind_geo_sigma,
        klassen: a.ind_klassen[..].try_into().expect("--ind_klassen: sieben Werte"),
        ablesen: a.ind_ablesen,
        trimm: a.ind_trimm,
        trimm_stich: a.ind_trimm_stich,
        stuetze_laenge: a.ind_stuetze_laenge,
        bonus: a.ind_bonus,
        bonus_bis: a.ind_bonus_bis,
        alt_umweg: a.ind_alt_umweg,
        alt_abstand: a.ind_alt_abstand,
        alt_bonus: a.ind_alt_bonus.clone(),
        rechnung: a.ind_rechnung,
        plausibel: a.ind_plausibel,
        plausibel_teil: a.ind_plausibel_teil,
        knoten_delta: a.ind_knoten_delta,
        knoten_insel: a.ind_knoten_insel,
        knoten_pol_weg: a.ind_knoten_pol_weg,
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
