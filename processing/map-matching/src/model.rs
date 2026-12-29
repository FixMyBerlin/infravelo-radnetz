//! Kerntypen, die zwischen den Verarbeitungsschritten ausgetauscht werden.

use std::sync::Arc;

use geo::Coord;
use rustc_hash::FxHashMap;
use serde::Serialize;

use crate::geom::{Polyline, angle_diff, reverse_heading};

/// Gerichtete Kante des Zielnetzes: `ri = 0` Digitalisierungsrichtung, `ri = 1` Gegenrichtung.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, PartialOrd, Ord, Serialize)]
pub struct DirEdge {
    pub edge: u32,
    pub ri: u8,
}

impl DirEdge {
    pub fn new(edge: u32, ri: u8) -> DirEdge {
        DirEdge { edge, ri }
    }

    pub fn reversed(self) -> DirEdge {
        DirEdge { edge: self.edge, ri: 1 - self.ri }
    }
}

/// Schema der übernommenen Attribute (Name -> Spaltenindex in `TildaWay::attrs`).
#[derive(Debug, Clone)]
pub struct AttrSchema {
    pub names: Vec<String>,
    index: FxHashMap<String, usize>,
}

impl AttrSchema {
    pub fn new(names: &[String]) -> AttrSchema {
        let index = names.iter().enumerate().map(|(i, n)| (n.clone(), i)).collect();
        AttrSchema { names: names.to_vec(), index }
    }

    pub fn idx(&self, name: &str) -> Option<usize> {
        self.index.get(name).copied()
    }
}

/// Ein TILDA-Weg (ein OSM-Way bzw. eine TILDA-Teilgeometrie) mit Attributen.
#[derive(Debug, Clone)]
pub struct TildaWay {
    pub idx: u32,
    /// `id` der Zeile in der PostGIS-Eingangstabelle (nur bei `--pg`).
    pub db_id: Option<i64>,
    pub data_source: Arc<str>,
    pub tilda_id: String,
    pub line: Polyline,
    /// Werte in der Reihenfolge von `AttrSchema::names`.
    pub attrs: Vec<Option<String>>,
    /// `verkehrsri == Einrichtungsverkehr`: gilt nur in Digitalisierungsrichtung.
    pub oneway: bool,
    /// `tilda_oneway == yes_dual_carriageway`.
    pub dual_carriageway: bool,
    pub fuehr: String,
    /// `fuehr` in Linienrichtung und dagegen (`fuehr_forward`, `fuehr_backward`), wenn die beiden sich unterscheiden:
    /// gemeinsamer Geh- und Radweg mit Z240 nur in einer Richtung. `fuehr` gilt dann für die Auswahlregeln.
    pub fuehr_by_direction: Option<[String; 2]>,
    pub category: String,
    /// `traffic_sign`, `traffic_sign:forward` und `traffic_sign:backward`, mit `;` verbunden.
    pub traffic_sign: String,
    /// Normalisierter Straßenname (leer, wenn unbekannt).
    pub name_norm: String,
    /// Zweites Tempo des Wegs aus TILDA (`maxspeed_conditional*`), siehe `ConditionalMaxspeed`.
    pub maxspeed_conditional: Option<ConditionalMaxspeed>,
    /// Knoten am Anfang/Ende im TILDA-Routing-Netz (nur bei vorverarbeiteten Routing-Daten).
    pub from_node: Option<u64>,
    pub to_node: Option<u64>,
}

impl TildaWay {
    /// Fährt man auf `edge` in Richtung `ri` in Linienrichtung des Wegs? Die Fahrtrichtung ist die Richtung der Kante
    /// (`ri = 0`) bzw. ihre Gegenrichtung (`ri = 1`); sie gilt als vorwärts, wenn sie bei `mid` (Meter auf der Kante)
    /// mit der Linienrichtung des Wegs übereinstimmt. Bei Zweirichtungswegen ist das nicht aus dem Matching ablesbar,
    /// deshalb werden die Geometrien verglichen.
    pub fn travels_forward(&self, edge: &Polyline, ri: u8, mid: f64) -> bool {
        let edge_heading = edge.heading_at(mid, 2.0);
        let travel = if ri == 0 { edge_heading } else { reverse_heading(edge_heading) };
        angle_diff(travel, self.line.project(edge.point_at(mid)).heading) < std::f64::consts::FRAC_PI_2
    }

    /// `fuehr` in der Fahrtrichtung `ri` auf `edge` (siehe `travels_forward`).
    pub fn fuehr_on(&self, edge: &Polyline, ri: u8, mid: f64) -> &str {
        match &self.fuehr_by_direction {
            Some([forward, backward]) => {
                if self.travels_forward(edge, ri, mid) { forward } else { backward }
            }
            None => &self.fuehr,
        }
    }

    /// Aus `fuehr_forward` und `fuehr_backward`; ohne beide Werte gilt `fuehr` in beiden Richtungen.
    pub fn directional_fuehr(forward: Option<String>, backward: Option<String>) -> Option<[String; 2]> {
        Some([forward.filter(|v| !v.is_empty())?, backward.filter(|v| !v.is_empty())?])
    }
}

/// Zweites Tempo eines Wegs aus TILDA: `maxspeed_conditional` mit `maxspeed_conditional_category` und
/// `maxspeed_conditional_direction`. `tilda_maxspeed` ist das Tempo werktags tagsüber.
#[derive(Debug, Clone, PartialEq)]
pub struct ConditionalMaxspeed {
    /// Tempo in km/h; leer heißt: dann gilt kein Tempolimit.
    pub speed: Option<String>,
    /// Wann es gilt: `night`, `night_and_weekend`, `weekend`, `day`, `direction`, `weather`, `vehicle`, `other`, `invalid`.
    pub category: String,
    /// `Some(true)`: nur in Linienrichtung des Wegs, `Some(false)`: nur dagegen, `None`: in beiden Richtungen.
    pub forward: Option<bool>,
}

impl ConditionalMaxspeed {
    /// Aus den drei Feldern des Wegs; ohne Kategorie gibt es kein zweites Tempo.
    pub fn from_fields(speed: Option<String>, category: Option<String>, direction: Option<&str>) -> Option<ConditionalMaxspeed> {
        let forward = match direction {
            Some("forward") => Some(true),
            Some("backward") => Some(false),
            _ => None,
        };
        category.map(|category| ConditionalMaxspeed { speed, category, forward })
    }
}

impl TildaWay {
    pub fn attr<'a>(&'a self, schema: &AttrSchema, name: &str) -> Option<&'a str> {
        schema.idx(name).and_then(|i| self.attrs[i].as_deref())
    }
}

/// Eine Beobachtung entlang einer Trace.
#[derive(Debug, Clone, Copy, Serialize)]
pub struct Observation {
    #[serde(skip)]
    pub p: Coord<f64>,
    /// Kurs in Richtung der Trace (Radiant).
    pub heading: f64,
    /// Index des TILDA-Wegs.
    pub way: u32,
    /// Position entlang der gesamten Trace (m).
    pub trace_s: f64,
    /// Kontext-Beobachtung (Anlauf/Auslauf auf dem Weg einer anderen Trace): zählt im Viterbi, erzeugt aber keine
    /// Intervalle, Verbindungsstücke, Brüche oder Statistik.
    pub kontext: bool,
}

/// Eine Trace: Folge von Beobachtungen über einen oder mehrere TILDA-Wege.
#[derive(Debug, Clone)]
pub struct Trace {
    pub id: u32,
    /// Eigene Wege (Eigentümer dieser Trace), in Fahrtrichtung.
    pub ways: Vec<u32>,
    /// Kontext-Wege (Anlauf und Auslauf aus anderen Traces), in Fahrtrichtung.
    pub kontext_ways: Vec<u32>,
    pub obs: Vec<Observation>,
}

/// Ein Kandidat (Zustand) für eine Beobachtung.
#[derive(Debug, Clone, Copy, Serialize)]
pub struct Candidate {
    pub dir: DirEdge,
    /// Position entlang der gerichteten Kante (m, in Fahrtrichtung).
    pub s: f64,
    pub dist: f64,
    pub log_emission: f64,
}

/// Einem TILDA-Weg zugeordnetes Stück einer gerichteten Kante.
/// Positionen `from < to` beziehen sich immer auf die Digitalisierungsrichtung der Kante.
#[derive(Debug, Clone, Copy, Serialize)]
pub struct Interval {
    pub dir: DirEdge,
    pub from: f64,
    pub to: f64,
    pub way: u32,
    /// Mittlere log-Emission der beteiligten Beobachtungen (Güte des Matches).
    pub score: f64,
    pub n_obs: u32,
    /// true, wenn das Intervall aus einem Zweirichtungs-Weg gespiegelt wurde.
    pub mirrored: bool,
}

/// Ein Teilsegment der Ausgabe.
#[derive(Debug, Clone)]
pub struct OutSegment {
    pub dir: DirEdge,
    pub from: f64,
    pub to: f64,
    /// Gewinnender TILDA-Weg (None = keine Radinfrastruktur).
    pub winner: Option<u32>,
    /// Alle TILDA-Wege, die zu diesem (verschmolzenen) Teilsegment beigetragen haben.
    pub ways: Vec<u32>,
    pub rule: String,
    pub score: f64,
    /// Anzahl konkurrierender TILDA-Wege auf dem Stück.
    pub n_candidates: u32,
}

impl OutSegment {
    pub fn len(&self) -> f64 {
        self.to - self.from
    }
}
