//! Konfiguration (TOML) inkl. CLI-Overrides der Form `abschnitt.schluessel=wert`.

use std::collections::BTreeMap;
use std::path::{Path, PathBuf};

use anyhow::{Context, Result, anyhow, bail};
use serde::{Deserialize, Serialize};

#[derive(Debug, Clone, Deserialize, Serialize)]
pub struct Config {
    pub paths: PathsConfig,
    pub network: NetworkConfig,
    pub trace: TraceConfig,
    pub hmm: HmmConfig,
    pub assemble: AssembleConfig,
    pub rules: RulesConfig,
    pub eval: EvalConfig,
    #[serde(default)]
    pub postgres: PostgresConfig,
    /// Verzeichnis, gegen das `paths.root` aufgelöst wird (nicht Teil der TOML-Datei).
    #[serde(skip)]
    pub base_dir: PathBuf,
}

#[derive(Debug, Clone, Deserialize, Serialize)]
pub struct PathsConfig {
    pub root: PathBuf,
    pub network: PathBuf,
    pub districts: PathBuf,
    pub output_dir: PathBuf,
    pub reference: PathBuf,
    pub reference_secondary: PathBuf,
    #[serde(default)]
    pub manual_way_lists: Vec<PathBuf>,
    #[serde(default)]
    pub manual_element_lists: Vec<PathBuf>,
    pub tilda: Vec<TildaSourceConfig>,
    #[serde(default)]
    pub clip_regions: BTreeMap<String, PathBuf>,
}

#[derive(Debug, Clone, Deserialize, Serialize)]
pub struct TildaSourceConfig {
    pub data_source: String,
    pub path: PathBuf,
}

#[derive(Debug, Clone, Deserialize, Serialize)]
pub struct NetworkConfig {
    pub node_tolerance_m: f64,
    pub gap_report_m: f64,
    /// Fahrtrichtung des Referenznetzes beachten (nur `--pg`): `cost < 0` sperrt ri = 0,
    /// `reverse_cost < 0` sperrt ri = 1 für Kandidaten und Routing. Gespiegelte Intervalle von
    /// Zweirichtungswegen landen weiter in beiden Richtungen.
    #[serde(default)]
    pub respect_direction: bool,
    /// Topologie-Report des Referenznetzes beim Laden (Lücken, freie Enden, Komponenten). Für große Netze, die
    /// nicht das REN+ sind (z. B. ein Radnetz-Graph als Referenz), ohne Nutzen: dann `false`.
    #[serde(default = "default_true")]
    pub topology_report: bool,
}

fn default_true() -> bool {
    true
}

#[derive(Debug, Clone, Copy, Deserialize, Serialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum TraceStrategy {
    /// Jeder TILDA-Weg bildet eine eigene Trace.
    Single,
    /// Traces folgen der Topologie des TILDA-Routing-Netzes (`from_node`/`to_node`):
    /// Kanten derselben Datenquelle in erlaubter Fahrtrichtung, an Knoten möglichst geradeaus.
    Topology,
    /// Abschnitte zwischen Verzweigungen (Traces enden an jedem Knoten mit mehr als zwei Wegen) und dazu je
    /// Verzweigung eine Trace für jeden Übergang von einem ankommenden in einen abgehenden Abschnitt (gekürzt auf
    /// `kreuzung_m`); alle Traces erzeugen Intervalle.
    Kreuzungen,
}

#[derive(Debug, Clone, Deserialize, Serialize)]
pub struct TraceConfig {
    pub strategy: TraceStrategy,
    pub sample_interval_m: f64,
    pub heading_window_m: f64,
    /// `topology`: maximale Richtungsänderung an einem Knoten (Grad).
    #[serde(default = "default_max_turn_deg")]
    pub max_turn_deg: f64,
    /// `topology`: Länge, über die der Kurs an Kantenenden bestimmt wird (m).
    #[serde(default = "default_end_heading_m")]
    pub end_heading_m: f64,
    /// `topology`: Kontext je Trace (m): Anlauf vor dem ersten und Auslauf nach dem letzten Weg aus benachbarten Wegen
    /// anderer Traces; stützt nur das Matching, erzeugt keine Intervalle. 0 = aus.
    #[serde(default)]
    pub context_m: f64,
    /// `topology`: Beginnt eine Trace an einem Knoten mit genau einem ankommenden Weg, wird dieser auch über
    /// `max_turn_deg` hinaus ihr Anlauf (jeder abgehende Zweig bekommt den Zulauf als Kontext).
    #[serde(default)]
    pub context_alle_zweige: bool,
    /// `topology`: Hat ein Knoten außer dem ankommenden Weg genau eine Fortsetzung (Knick, keine Abzweigung), setzt
    /// die Trace sie auch über `max_turn_deg` hinaus fort; der Winkel entscheidet dann nur an Abzweigungen.
    #[serde(default)]
    pub knick_ohne_abzweig: bool,
    /// `kreuzungen`: Länge je Seite einer Übergangs-Trace (m, ganze Wege bis mindestens zu dieser Länge vor und nach
    /// dem Knoten); 0 = ganze Abschnitte.
    #[serde(default)]
    pub kreuzung_m: f64,
}

fn default_max_turn_deg() -> f64 {
    45.0
}

fn default_end_heading_m() -> f64 {
    10.0
}

#[derive(Debug, Clone, Deserialize, Serialize)]
pub struct HmmConfig {
    pub candidate_radius_m: f64,
    pub max_candidates: usize,
    pub sigma_distance_m: f64,
    pub heading_kappa: f64,
    pub side_penalty: f64,
    pub side_min_distance_m: f64,
    pub name_mismatch_penalty: f64,
    pub null_log_emission: f64,
    pub null_switch_penalty: f64,
    pub beta_m: f64,
    pub backward_tolerance_m: f64,
    pub route_limit_factor: f64,
    pub route_limit_extra_m: f64,
}

#[derive(Debug, Clone, Deserialize, Serialize)]
pub struct AssembleConfig {
    pub min_segment_length_m: f64,
    pub gap_fill_m: f64,
    pub end_fill_m: f64,
    pub no_infra_fuehr: String,
    pub merge_attributes: Vec<String>,
    pub transfer_attributes: Vec<String>,
}

#[derive(Debug, Clone, Default, Deserialize, Serialize)]
pub struct Predicate {
    pub data_source: Option<Vec<String>>,
    pub fuehr: Option<Vec<String>>,
    pub category_prefix: Option<Vec<String>>,
    pub traffic_sign_any: Option<Vec<String>>,
    pub traffic_sign_none: Option<Vec<String>>,
}

#[derive(Debug, Clone, Deserialize, Serialize)]
pub struct PreferRule {
    pub name: String,
    pub winner: Predicate,
    pub loser: Predicate,
}

#[derive(Debug, Clone, Deserialize, Serialize)]
pub struct TierRule {
    pub name: String,
    pub rank: u32,
    pub when: Predicate,
}

#[derive(Debug, Clone, Deserialize, Serialize)]
pub struct RulesConfig {
    #[serde(default)]
    pub prefer: Vec<PreferRule>,
    pub tiers: Vec<TierRule>,
    #[serde(default)]
    pub needs_anchor: Vec<AnchorRule>,
}

/// Ein Stück, dessen Gewinner `way` erfüllt, zählt nur, wenn ein Nachbar auf der Kante `anchor`
/// erfüllt. Aneinanderhängende Stücke mit `way` zählen als eine Gruppe. Ohne Anschluss übernimmt
/// die Gruppe den gematchten Nachbarn (bei zweien den längeren), sonst bleibt sie ohne Match.
#[derive(Debug, Clone, Deserialize, Serialize)]
pub struct AnchorRule {
    pub name: String,
    pub way: Predicate,
    pub anchor: Predicate,
}

/// Eingang aus PostGIS statt aus Dateien: zwei Kantentabellen im pgRouting-Format
/// (siehe graph-interface/ im Repo-Root). Bezirke und Zuschnitte bleiben Dateien aus `[paths]`.
#[derive(Debug, Clone, Deserialize, Serialize)]
pub struct PostgresConfig {
    pub enabled: bool,
    /// Umgebungsvariable mit der libpq-Verbindung (`host=… port=… dbname=… user=…`).
    pub conninfo_env: String,
    /// Referenznetz: id, source, target, cost, reverse_cost, geom, match_key, element_nr, …
    pub reference_edges: String,
    /// Eingangsnetz: id, source, target, cost, reverse_cost, geom, match_key, trace_group, input_ref, attrs (jsonb)
    pub input_edges: String,
    /// Zwischenergebnis nach dem Matching (Stufe 6): Intervalle je gerichteter Referenzkante
    /// (`schema.tabelle`). `run --pg` schreibt sie, `assemble --pg` liest sie.
    #[serde(default = "default_intervals_table")]
    pub intervals: String,
    /// `run --pg`: nur die Intervalle schreiben, ohne Aufteilung, Ausgabedatei und Debug-Ebenen.
    #[serde(default)]
    pub intervals_only: bool,
}

fn default_intervals_table() -> String {
    "matching.intervals".into()
}

impl Default for PostgresConfig {
    fn default() -> Self {
        PostgresConfig {
            enabled: false,
            conninfo_env: "MATCHING_PG".into(),
            reference_edges: "matching.reference_edges".into(),
            input_edges: "matching.input_edges".into(),
            intervals: default_intervals_table(),
            intervals_only: false,
        }
    }
}

impl PostgresConfig {
    /// `schema.tabelle` der Intervalle, aufgeteilt.
    pub fn intervals_table(&self) -> Result<(&str, &str)> {
        self.intervals
            .split_once('.')
            .ok_or_else(|| anyhow!("postgres.intervals muss die Form schema.tabelle haben: {}", self.intervals))
    }

    pub fn conninfo(&self) -> Result<String> {
        std::env::var(&self.conninfo_env).with_context(|| {
            format!("postgres.enabled: Umgebungsvariable {} fehlt (libpq-Verbindung, z. B. \"host=127.0.0.1 port=5432 dbname=… user=…\")", self.conninfo_env)
        })
    }
}

#[derive(Debug, Clone, Deserialize, Serialize)]
pub struct EvalConfig {
    pub attributes: Vec<String>,
    pub max_projection_distance_m: f64,
}

impl Config {
    /// Lädt die TOML-Datei, wendet die Overrides (`a.b=wert`) an und danach das Ausgabeschema
    /// `assemble.schema` (siehe `apply_schema`).
    pub fn load(path: &Path, overrides: &[String]) -> Result<Config> {
        let text = std::fs::read_to_string(path)
            .with_context(|| format!("Konfiguration nicht lesbar: {}", path.display()))?;
        let mut value: toml::Value = toml::from_str(&text)
            .with_context(|| format!("Konfiguration fehlerhaft: {}", path.display()))?;
        for ov in overrides {
            apply_override(&mut value, ov)?;
        }
        apply_schema(&mut value)?;
        let mut cfg: Config = value
            .try_into()
            .context("Konfiguration passt nicht zum erwarteten Schema")?;
        let dir = path.parent().filter(|p| !p.as_os_str().is_empty()).unwrap_or(Path::new("."));
        cfg.base_dir = dir.canonicalize().unwrap_or_else(|_| dir.to_path_buf());
        cfg.validate()?;
        Ok(cfg)
    }

    /// Wendet Overrides auf eine bereits geladene Konfiguration an (für das Tuning).
    pub fn with_overrides(&self, overrides: &[String]) -> Result<Config> {
        let mut value = toml::Value::try_from(self)?;
        for ov in overrides {
            apply_override(&mut value, ov)?;
        }
        let mut cfg: Config = value.try_into()?;
        cfg.base_dir = self.base_dir.clone();
        cfg.validate()?;
        Ok(cfg)
    }

    /// Absoluter Pfad relativ zu `paths.root`.
    pub fn resolve(&self, rel: &Path) -> PathBuf {
        if rel.is_absolute() {
            return rel.to_path_buf();
        }
        let root = self.base_dir.join(&self.paths.root);
        root.canonicalize().unwrap_or(root).join(rel)
    }

    pub fn output_dir(&self) -> PathBuf {
        self.resolve(&self.paths.output_dir)
    }

    fn validate(&self) -> Result<()> {
        let h = &self.hmm;
        if h.sigma_distance_m <= 0.0 || h.beta_m <= 0.0 || h.candidate_radius_m <= 0.0 {
            bail!("hmm.sigma_distance_m, hmm.beta_m und hmm.candidate_radius_m müssen > 0 sein");
        }
        if h.max_candidates == 0 {
            bail!("hmm.max_candidates muss >= 1 sein");
        }
        if self.trace.sample_interval_m <= 0.0 {
            bail!("trace.sample_interval_m muss > 0 sein");
        }
        if self.rules.tiers.is_empty() {
            bail!("rules.tiers darf nicht leer sein");
        }
        Ok(())
    }
}

/// Schlüssel aus `[assemble]`, die ein Ausgabeschema `[schemas.*]` setzen darf.
const SCHEMA_KEYS: [&str; 2] = ["transfer_attributes", "merge_attributes"];

/// Wählt das Ausgabeschema `[schemas.<assemble.schema>]`: dessen Werte ersetzen die gleichnamigen in `[assemble]`
/// (nur `SCHEMA_KEYS`). Entfernt `assemble.schema` und `[schemas]` aus dem Baum. Ohne `assemble.schema` gilt
/// `[assemble]`. Jedes Schema wird geprüft, auch wenn ein anderes gewählt ist. Weil das Schema nach den Overrides
/// wirkt, ersetzt es auch ein `--set assemble.transfer_attributes=…`.
fn apply_schema(root: &mut toml::Value) -> Result<()> {
    let table = root.as_table_mut().ok_or_else(|| anyhow!("Konfiguration ist keine Tabelle"))?;
    if table.contains_key("netze") {
        bail!("[netze.*] gibt es nicht mehr (Zielnetz ist immer das REN+); das Ausgabeschema wählt assemble.schema");
    }
    let schemas = match table.remove("schemas") {
        Some(toml::Value::Table(t)) => t,
        Some(_) => bail!("[schemas] muss eine Tabelle sein"),
        None => toml::Table::new(),
    };
    for (name, values) in &schemas {
        let values = values.as_table().ok_or_else(|| anyhow!("[schemas.{name}] muss eine Tabelle sein"))?;
        if let Some(key) = values.keys().find(|k| !SCHEMA_KEYS.contains(&k.as_str())) {
            bail!("[schemas.{name}]: unbekannter Schlüssel '{key}' (erlaubt: {})", SCHEMA_KEYS.join(", "));
        }
    }
    let assemble = table
        .get_mut("assemble")
        .and_then(|v| v.as_table_mut())
        .ok_or_else(|| anyhow!("Abschnitt [assemble] fehlt"))?;
    let schema = match assemble.remove("schema") {
        Some(toml::Value::String(s)) => s,
        Some(_) => bail!("assemble.schema muss ein Text sein"),
        None => return Ok(()),
    };
    let values = schemas.get(&schema).and_then(|v| v.as_table()).ok_or_else(|| {
        anyhow!("assemble.schema: unbekanntes Schema '{schema}' (verfügbar: {})", schemas.keys().cloned().collect::<Vec<_>>().join(", "))
    })?;
    for (key, v) in values {
        assemble.insert(key.clone(), v.clone());
    }
    Ok(())
}

/// Setzt `a.b.c=wert` in einem TOML-Baum. Der Wert wird als TOML-Literal
/// interpretiert (Zahl, Bool, String in Anführungszeichen, Array); schlägt das
/// fehl, wird er als String übernommen.
fn apply_override(root: &mut toml::Value, ov: &str) -> Result<()> {
    let (key, raw) = ov
        .split_once('=')
        .ok_or_else(|| anyhow!("Override '{ov}' hat nicht die Form schluessel=wert"))?;
    let parsed: toml::Value = toml::from_str::<toml::Table>(&format!("v = {raw}"))
        .ok()
        .and_then(|mut t| t.remove("v"))
        .unwrap_or_else(|| toml::Value::String(raw.to_string()));
    let parts: Vec<&str> = key.trim().split('.').collect();
    let mut cur = root;
    for (i, part) in parts.iter().enumerate() {
        let table = cur
            .as_table_mut()
            .ok_or_else(|| anyhow!("Override '{ov}': '{part}' liegt nicht in einer Tabelle"))?;
        if i + 1 == parts.len() {
            if !table.contains_key(*part) {
                bail!("Override '{ov}': unbekannter Schlüssel '{key}'");
            }
            table.insert((*part).to_string(), parsed);
            return Ok(());
        }
        cur = table
            .get_mut(*part)
            .ok_or_else(|| anyhow!("Override '{ov}': unbekannter Abschnitt '{part}'"))?;
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn override_sets_number_and_rejects_unknown_key() {
        let mut v: toml::Value = toml::from_str("[hmm]\nbeta_m = 4.0\n").unwrap();
        apply_override(&mut v, "hmm.beta_m=6.5").unwrap();
        assert_eq!(v["hmm"]["beta_m"].as_float(), Some(6.5));
        assert!(apply_override(&mut v, "hmm.unbekannt=1").is_err());
    }

    #[test]
    fn schema_replaces_assemble_values() {
        let text = "[paths]\nnetwork = \"a\"\n[assemble]\nschema = \"infravelo\"\ntransfer_attributes = [\"fuehr\"]\ngap_fill_m = 6.0\n\
                    [schemas.infravelo]\n[schemas.tilda]\ntransfer_attributes = [\"tilda_category\"]\n";
        let mut v: toml::Value = toml::from_str(text).unwrap();
        apply_schema(&mut v).unwrap();
        assert_eq!(v["assemble"]["transfer_attributes"][0].as_str(), Some("fuehr"));
        assert!(v["assemble"].get("schema").is_none());
        assert!(v.get("schemas").is_none());

        let mut v: toml::Value = toml::from_str(text).unwrap();
        apply_override(&mut v, "assemble.schema=\"tilda\"").unwrap();
        apply_schema(&mut v).unwrap();
        assert_eq!(v["assemble"]["transfer_attributes"][0].as_str(), Some("tilda_category"));
        assert_eq!(v["assemble"]["gap_fill_m"].as_float(), Some(6.0));

        // Ohne assemble.schema gilt [assemble]
        let mut v: toml::Value = toml::from_str("[assemble]\ntransfer_attributes = [\"fuehr\"]\n").unwrap();
        apply_schema(&mut v).unwrap();
        assert_eq!(v["assemble"]["transfer_attributes"][0].as_str(), Some("fuehr"));

        // Alte Konfiguration mit [netze.*]
        let mut v: toml::Value = toml::from_str(&format!("{text}[netze.ren]\n")).unwrap();
        assert!(apply_schema(&mut v).is_err());

        // Unbekanntes Schema, falscher Schlüssel in irgendeinem Schema
        let mut v: toml::Value = toml::from_str(text).unwrap();
        apply_override(&mut v, "assemble.schema=\"gibt-es-nicht\"").unwrap();
        assert!(apply_schema(&mut v).is_err());
        let falsch = format!("{text}[schemas.s]\ngap_fill_m = 1.0\n");
        let mut v: toml::Value = toml::from_str(&falsch).unwrap();
        assert!(apply_schema(&mut v).is_err());
    }

    #[test]
    fn default_config_tilda_schema_keeps_matching_rules() {
        let path = Path::new(concat!(env!("CARGO_MANIFEST_DIR"), "/config/default.toml"));
        let ren = Config::load(path, &[]).unwrap();
        assert!(ren.assemble.transfer_attributes.iter().any(|a| a == "fuehr"));
        let cfg = Config::load(path, &["assemble.schema=\"tilda\"".into()]).unwrap();
        assert!(!cfg.assemble.transfer_attributes.iter().any(|a| a == "fuehr"));
        assert!(cfg.assemble.transfer_attributes.iter().any(|a| a == "routing_category"));
        assert_eq!(cfg.rules.tiers.len(), ren.rules.tiers.len());
    }

    #[test]
    fn default_config_is_ren() {
        let path = Path::new(concat!(env!("CARGO_MANIFEST_DIR"), "/config/default.toml"));
        let cfg = Config::load(path, &[]).unwrap();
        assert_eq!(cfg.paths.network, PathBuf::from("output/ren/ren_netz_details_combined.fgb"));
        assert_eq!(cfg.paths.output_dir, PathBuf::from("output/map-matching-ren"));
        assert!(cfg.paths.tilda.iter().all(|t| t.path.starts_with("output/TILDA-routing-ren")));
        let set = Config::load(path, &["paths.output_dir=\"x\"".into()]).unwrap();
        assert_eq!(set.paths.output_dir, PathBuf::from("x"));
    }
}
