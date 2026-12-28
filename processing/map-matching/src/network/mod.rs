//! Zielnetz als gerichteter Graph. Knoten entstehen geometrisch aus Endpunkten,
//! die innerhalb der numerischen Toleranz übereinstimmen – es wird nichts repariert.

pub mod routing;
pub mod spatial;
pub mod topology;

use std::path::Path;

use anyhow::{Result, bail};
use geo::Coord;
use rustc_hash::FxHashMap;
use tracing::{info, warn};

use crate::config::Config;
use crate::geom::Polyline;
use crate::io;
use crate::model::DirEdge;
use spatial::SpatialIndex;
use topology::TopologyReport;

/// Eine (ungerichtete) Kante des Zielnetzes mit ihren Attributen.
#[derive(Debug, Clone)]
pub struct Edge {
    pub element_nr: String,
    /// `id` der Zeile in der PostGIS-Referenztabelle (nur bei `--pg`).
    pub db_id: Option<i64>,
    /// Zulässige Richtungen `[ri = 0, ri = 1]` für Kandidaten und Routing. Nur mit
    /// `network.respect_direction` aus `cost`/`reverse_cost` (< 0 = gesperrt), sonst beide.
    pub allowed: [bool; 2],
    pub beginnt_bei_vp: Option<String>,
    pub endet_bei_vp: Option<String>,
    pub strassenname: Option<String>,
    pub verkehrsrichtung: Option<String>,
    /// Netzattribute (Reihenfolge wie `NETZATTRIBUTE`), unverändert aus dem Netz durchgereicht.
    pub netzattribute: [Option<String>; NETZATTRIBUTE.len()],
    /// Normalisierter Straßenname für den Namens-Term der Emission.
    pub name_norm: String,
    pub line: Polyline,
    pub from: u32,
    pub to: u32,
}

impl Edge {
    pub fn length(&self) -> f64 {
        self.line.length()
    }
}

/// Netzattribute: Werte je Netzkante, die unverändert in jedes Teilsegment der Ausgabe (Datensatz B) kommen.
/// Ein neues Attribut braucht hier nur einen Eintrag (Python-Seite: helpers/netzattribut.py). Fehlt die Spalte
/// in der Eingabe (ältere Netze), bleibt der Wert leer.
pub const NETZATTRIBUTE: [&str; 5] =
    ["radverkehrsnetz", "routen_fernradweg", "hauptverkehrsstrasse", "kante_quelle", "netz_aenderung"];

/// Liest die Netzattribute aus `f.fields[first..]`.
fn netzattribute(fields: &[Option<String>], first: usize) -> [Option<String>; NETZATTRIBUTE.len()] {
    std::array::from_fn(|i| fields[first + i].clone())
}

#[derive(Debug)]
pub struct Network {
    pub edges: Vec<Edge>,
    pub nodes: Vec<Coord<f64>>,
    /// Ausgehende gerichtete Kanten je Knoten.
    pub out: Vec<Vec<DirEdge>>,
    /// Kanten je element_nr (einige element_nr sind im Zielnetz mehrfach vergeben).
    pub by_element: FxHashMap<String, Vec<u32>>,
    pub spatial: SpatialIndex,
    pub topology: TopologyReport,
}

/// Spaltenreihenfolge von `load_pg` (Feldliste und SELECT): source, target, element_nr, beginnt_bei_vp,
/// endet_bei_vp, strassenname, verkehrsrichtung, dann diese, danach die Netzattribute.
const PG_MATCH_KEY: usize = 7;
const PG_REF_ID: usize = 8;
const PG_COST: usize = 9;
const PG_REVERSE_COST: usize = 10;
const PG_NETZATTRIBUTE: usize = 11;

const NETWORK_FIELDS: [&str; 5] = ["element_nr", "beginnt_bei_vp", "endet_bei_vp", "strassenname", "verkehrsrichtung"];

impl Network {
    /// Lädt das Zielnetz und baut Graph, räumlichen Index und Topologie-Report.
    /// `keep` filtert Kanten (z. B. für `--clip`). Mit `postgres.enabled` kommt das Netz aus
    /// der pgRouting-Tabelle `postgres.reference_edges` statt aus `path`.
    pub fn load(cfg: &Config, path: &Path, keep: impl Fn(&Polyline) -> bool) -> Result<Network> {
        if cfg.postgres.enabled {
            return Network::load_pg(cfg, keep);
        }
        let fields: Vec<&str> = NETWORK_FIELDS.iter().chain(NETZATTRIBUTE.iter()).copied().collect();
        let raw = io::read_lines(path, None, &fields)?;
        let mut edges = Vec::with_capacity(raw.len());
        let mut multipart = 0usize;
        for f in raw {
            let Some(element_nr) = f.fields[0].clone() else {
                warn!("Netz-Feature ohne element_nr übersprungen");
                continue;
            };
            if f.lines.len() > 1 {
                // Nicht zusammenhängende MultiLineStrings sind ein Topologiefehler: jeder Teil
                // bleibt eine eigene Kante; der Report weist sie aus.
                multipart += 1;
            }
            for line in &f.lines {
                let line = Polyline::from_linestring(line);
                if line.coords.len() < 2 || !keep(&line) {
                    continue;
                }
                edges.push(Edge {
                    db_id: None,
                    allowed: [true, true],
                    element_nr: element_nr.clone(),
                    beginnt_bei_vp: f.fields[1].clone(),
                    endet_bei_vp: f.fields[2].clone(),
                    strassenname: f.fields[3].clone(),
                    verkehrsrichtung: f.fields[4].clone(),
                    netzattribute: netzattribute(&f.fields, NETWORK_FIELDS.len()),
                    name_norm: crate::trace::normalize_name(f.fields[3].as_deref().unwrap_or("")),
                    line,
                    from: 0,
                    to: 0,
                });
            }
        }
        if edges.is_empty() {
            bail!("Zielnetz enthält nach dem Filtern keine Kanten: {}", path.display());
        }
        let net = Network::build(edges, cfg.network.node_tolerance_m, cfg.network.gap_report_m, multipart);
        info!(
            "Zielnetz geladen: {} Kanten, {} Knoten, {} Komponenten, {} Topologie-Auffälligkeiten",
            net.edges.len(),
            net.nodes.len(),
            net.topology.components,
            net.topology.issues.len()
        );
        Ok(net)
    }

    /// Lädt das Referenznetz aus der pgRouting-Tabelle `postgres.reference_edges`.
    /// Die Knoten kommen aus `source`/`target`, nicht aus den Koordinaten. Jede Zeile ist eine
    /// Kante (MultiLineStrings sind dort schon in Teile zerlegt). `reverse_cost` wird nicht
    /// ausgewertet: Gematcht wird gegen beide Richtungen, ob eine Richtung zulässig ist,
    /// entscheidet die Nachbearbeitung.
    fn load_pg(cfg: &Config, keep: impl Fn(&Polyline) -> bool) -> Result<Network> {
        let table = &cfg.postgres.reference_edges;
        let sql = format!(
            "SELECT id::text AS ref_id, source::text AS source, target::text AS target, element_nr, beginnt_bei_vp, endet_bei_vp, \
             strassenname, verkehrsrichtung, match_key, cost::text AS cost_txt, reverse_cost::text AS reverse_cost_txt, \
             {attrs}, geom FROM {table} ORDER BY id",
            attrs = NETZATTRIBUTE.join(", ")
        );
        let fields = ["source", "target", "element_nr", "beginnt_bei_vp", "endet_bei_vp", "strassenname", "verkehrsrichtung", "match_key", "ref_id", "cost_txt", "reverse_cost_txt"];
        let fields: Vec<&str> = fields.iter().chain(NETZATTRIBUTE.iter()).copied().collect();
        let raw = io::read_lines_sql(&cfg.postgres.conninfo()?, &sql, &fields)?;
        let mut edges = Vec::with_capacity(raw.len());
        let mut ends: Vec<(u64, u64)> = Vec::with_capacity(raw.len());
        for f in raw {
            let parse = |i: usize| f.fields[i].as_deref().and_then(|v| v.parse::<u64>().ok());
            let (Some(source), Some(target), Some(element_nr)) = (parse(0), parse(1), f.fields[2].clone()) else {
                warn!("{table}: Kante ohne source, target oder element_nr übersprungen");
                continue;
            };
            let [ls] = f.lines.as_slice() else {
                bail!("{table}: Kante {element_nr} ist kein einfacher LineString (MultiLineStrings vorher zerlegen)");
            };
            let line = Polyline::from_linestring(ls);
            if line.coords.len() < 2 || !keep(&line) {
                continue;
            }
            edges.push(Edge {
                db_id: f.fields[PG_REF_ID].as_deref().and_then(|v| v.parse().ok()),
                allowed: if cfg.network.respect_direction {
                    let open = |i: usize| f.fields[i].as_deref().and_then(|v| v.parse::<f64>().ok()).is_none_or(|c| c >= 0.0);
                    [open(PG_COST), open(PG_REVERSE_COST)]
                } else {
                    [true, true]
                },
                element_nr,
                beginnt_bei_vp: f.fields[3].clone(),
                endet_bei_vp: f.fields[4].clone(),
                strassenname: f.fields[5].clone(),
                verkehrsrichtung: f.fields[6].clone(),
                netzattribute: netzattribute(&f.fields, PG_NETZATTRIBUTE),
                name_norm: f.fields[PG_MATCH_KEY].clone().unwrap_or_default(),
                line,
                from: 0,
                to: 0,
            });
            ends.push((source, target));
        }
        if edges.is_empty() {
            bail!("{table} enthält nach dem Filtern keine Kanten");
        }
        // gap_report_m < 0: ohne Topologie-Report (network.topology_report = false)
        let gap = if cfg.network.topology_report { cfg.network.gap_report_m } else { -1.0 };
        let net = Network::build_with_nodes(edges, &ends, cfg.network.node_tolerance_m, gap);
        info!(
            "Referenznetz aus {table} geladen: {} Kanten, {} Knoten (source/target), {} Komponenten, {} Topologie-Auffälligkeiten",
            net.edges.len(),
            net.nodes.len(),
            net.topology.components,
            net.topology.issues.len()
        );
        Ok(net)
    }

    /// Baut den Graphen aus bereits geladenen Kanten (auch für Tests).
    /// Knoten: Endpunkte innerhalb `tolerance` (transitiv), an einer Stelle mit mehreren Knoten-IDs je ID einer (`separate_levels`).
    pub fn build(mut edges: Vec<Edge>, tolerance: f64, gap_report_m: f64, multipart: usize) -> Network {
        let endpoints: Vec<Coord<f64>> = edges.iter().flat_map(|e| [e.line.start(), e.line.end()]).collect();
        let (mut node_of, mut nodes) = cluster_points(&endpoints, tolerance);
        separate_levels(&edges, &mut node_of, &mut nodes);
        for (i, e) in edges.iter_mut().enumerate() {
            e.from = node_of[2 * i];
            e.to = node_of[2 * i + 1];
        }
        Network::finish(edges, nodes, tolerance, gap_report_m, multipart)
    }

    /// Baut den Graphen mit vorgegebener Topologie (`source`/`target` je Kante, beliebige IDs).
    /// Die Knoten werden in der Reihenfolge ihres ersten Auftretens nummeriert (wie `cluster_points`),
    /// die Lage ist das erste Kantenende, das den Knoten nennt.
    pub fn build_with_nodes(mut edges: Vec<Edge>, ends: &[(u64, u64)], tolerance: f64, gap_report_m: f64) -> Network {
        let mut index: FxHashMap<u64, u32> = FxHashMap::default();
        let mut nodes: Vec<Coord<f64>> = Vec::new();
        for (e, &(source, target)) in edges.iter_mut().zip(ends) {
            for (id, at, slot) in [(source, e.line.start(), 0), (target, e.line.end(), 1)] {
                let n = *index.entry(id).or_insert_with(|| {
                    nodes.push(at);
                    (nodes.len() - 1) as u32
                });
                if slot == 0 { e.from = n } else { e.to = n }
            }
        }
        Network::finish(edges, nodes, tolerance, gap_report_m, 0)
    }

    fn finish(edges: Vec<Edge>, nodes: Vec<Coord<f64>>, tolerance: f64, gap_report_m: f64, multipart: usize) -> Network {
        let mut out = vec![Vec::new(); nodes.len()];
        for (i, e) in edges.iter().enumerate() {
            let i = i as u32;
            if e.allowed[0] {
                out[e.from as usize].push(DirEdge::new(i, 0));
            }
            if e.allowed[1] {
                out[e.to as usize].push(DirEdge::new(i, 1));
            }
        }
        let mut by_element: FxHashMap<String, Vec<u32>> = FxHashMap::default();
        for (i, e) in edges.iter().enumerate() {
            by_element.entry(e.element_nr.clone()).or_default().push(i as u32);
        }
        let duplicated = by_element.values().filter(|v| v.len() > 1).count();
        if duplicated > 0 {
            warn!("{duplicated} element_nr sind im Zielnetz mehrfach vergeben (werden als getrennte Kanten geführt)");
        }
        let spatial = SpatialIndex::build(&edges);
        let mut net = Network { edges, nodes, out, by_element, spatial, topology: TopologyReport::default() };
        if gap_report_m >= 0.0 {
            net.topology = topology::analyze(&net, tolerance, gap_report_m, multipart);
        }
        net
    }

    pub fn dir_len(&self, d: DirEdge) -> f64 {
        self.edges[d.edge as usize].length()
    }

    /// Startknoten einer gerichteten Kante.
    pub fn dir_from(&self, d: DirEdge) -> u32 {
        let e = &self.edges[d.edge as usize];
        if d.ri == 0 { e.from } else { e.to }
    }

    /// Endknoten einer gerichteten Kante.
    pub fn dir_to(&self, d: DirEdge) -> u32 {
        let e = &self.edges[d.edge as usize];
        if d.ri == 0 { e.to } else { e.from }
    }

    /// Umrechnung einer Position in Fahrtrichtung in eine Position in Digitalisierungsrichtung.
    pub fn to_base(&self, d: DirEdge, s: f64) -> f64 {
        if d.ri == 0 { s } else { self.dir_len(d) - s }
    }

    /// Anzahl Kanten, die an einem Knoten enden oder beginnen.
    pub fn degree(&self, node: u32) -> usize {
        self.out[node as usize].len()
    }
}

/// Trennt Knoten, die an derselben Stelle liegen, aber verschiedene Knoten-IDs haben (`beginnt_bei_vp`/`endet_bei_vp`): In der
/// App Netzanpassungen bekommen die Kanten unter einer Brücke einen eigenen virtuellen Knoten dort, wo der obere liegt.
///
/// Welches Ende einer Kante an ihrem Knoten liegt, sagt die Lage, nicht die Spalte: Eine gedrehte Kante (Richtung G) behält
/// ihre VP-Spalten. Eine Knoten-ID liegt an dem Punkt, an dem die meisten ihrer Kanten zusammentreffen. Bei Gleichstand mehrerer
/// Kanten (beide Fahrbahnen führen zum selben Nachbarn) scheiden die Punkte aus, an denen ein Nachbar liegt; bleibt mehr als
/// einer, ist die Lage offen und die ID trennt nichts, ebenso bei nur einer Kante (Sackgasse). Liegen mehrere IDs am selben Punkt,
/// behält die mit den meisten Kanten den Knoten, jede weitere bekommt einen eigenen.
fn separate_levels(edges: &[Edge], node_of: &mut [u32], nodes: &mut Vec<Coord<f64>>) {
    let mut edges_of: FxHashMap<&str, Vec<usize>> = FxHashMap::default();
    for (i, e) in edges.iter().enumerate() {
        let (a, b) = (e.beginnt_bei_vp.as_deref(), e.endet_bei_vp.as_deref());
        for vp in [a, b.filter(|_| a != b)].into_iter().flatten() {
            edges_of.entry(vp).or_default().push(i);
        }
    }
    let mut place_of: FxHashMap<&str, (u32, usize)> = FxHashMap::default();
    let mut tied: Vec<(&str, usize, Vec<u32>)> = Vec::new();
    for (&vp, list) in &edges_of {
        let mut count: FxHashMap<u32, usize> = FxHashMap::default();
        for &i in list {
            let (a, b) = (node_of[2 * i], node_of[2 * i + 1]);
            for n in [Some(a), (a != b).then_some(b)].into_iter().flatten() {
                *count.entry(n).or_default() += 1;
            }
        }
        let best = count.values().copied().max().unwrap_or_default();
        let at: Vec<u32> = count.iter().filter(|(_, c)| **c == best).map(|(n, _)| *n).collect();
        if let [n] = at[..] {
            place_of.insert(vp, (n, best));
        } else if best > 1 {
            tied.push((vp, best, at));
        }
    }
    let mut settled = Vec::new();
    for (vp, best, mut at) in tied {
        for &i in &edges_of[vp] {
            for other in [&edges[i].beginnt_bei_vp, &edges[i].endet_bei_vp].into_iter().flatten().filter(|o| *o != vp) {
                if let Some((n, _)) = place_of.get(other.as_str()) {
                    at.retain(|a| a != n);
                }
            }
        }
        if let [n] = at[..] {
            settled.push((vp, (n, best)));
        } else {
            warn!("Knoten {vp}: Lage nach seinen {best} Kanten offen, wird nicht von anderen Knoten getrennt");
        }
    }
    place_of.extend(settled);
    let mut at_node: FxHashMap<u32, Vec<(usize, &str)>> = FxHashMap::default();
    for (vp, (n, best)) in place_of {
        at_node.entry(n).or_default().push((best, vp));
    }
    let mut shared: Vec<_> = at_node.into_iter().filter(|(_, vps)| vps.len() > 1).collect();
    shared.sort_unstable();
    for (at, mut vps) in shared {
        vps.sort_unstable_by(|a, b| b.cmp(a));
        let above = vps[0].1;
        for &(_, vp) in &vps[1..] {
            nodes.push(nodes[at as usize]);
            let new = (nodes.len() - 1) as u32;
            for &i in &edges_of[vp] {
                for n in &mut node_of[2 * i..2 * i + 2] {
                    if *n == at {
                        *n = new;
                    }
                }
            }
            info!("Knoten {vp} und {above} liegen an derselben Stelle und sind nicht verbunden");
        }
    }
}

/// Fasst Punkte zusammen, die (transitiv) höchstens `tol` voneinander entfernt sind.
/// Rückgabe: Knotenindex je Punkt und Knotenkoordinaten (erster Punkt des Clusters).
pub fn cluster_points(points: &[Coord<f64>], tol: f64) -> (Vec<u32>, Vec<Coord<f64>>) {
    let cell = tol.max(1e-6);
    let key = |c: Coord<f64>| ((c.x / cell).floor() as i64, (c.y / cell).floor() as i64);
    let mut grid: FxHashMap<(i64, i64), Vec<usize>> = FxHashMap::default();
    for (i, p) in points.iter().enumerate() {
        grid.entry(key(*p)).or_default().push(i);
    }
    let mut parent: Vec<usize> = (0..points.len()).collect();
    fn find(p: &mut [usize], mut a: usize) -> usize {
        while p[a] != a {
            p[a] = p[p[a]];
            a = p[a];
        }
        a
    }
    for (i, p) in points.iter().enumerate() {
        let (kx, ky) = key(*p);
        for dx in -1..=1 {
            for dy in -1..=1 {
                if let Some(list) = grid.get(&(kx + dx, ky + dy)) {
                    for &j in list {
                        if j > i && crate::geom::dist(*p, points[j]) <= tol {
                            let (a, b) = (find(&mut parent, i), find(&mut parent, j));
                            if a != b {
                                parent[b] = a;
                            }
                        }
                    }
                }
            }
        }
    }
    let mut node_of = vec![0u32; points.len()];
    let mut root_node: FxHashMap<usize, u32> = FxHashMap::default();
    let mut nodes = Vec::new();
    for i in 0..points.len() {
        let r = find(&mut parent, i);
        let n = *root_node.entry(r).or_insert_with(|| {
            nodes.push(points[r]);
            (nodes.len() - 1) as u32
        });
        node_of[i] = n;
    }
    (node_of, nodes)
}

#[cfg(test)]
pub(crate) mod test_util {
    use super::*;

    /// Baut ein Testnetz aus Polylinien (element_nr = "e{i}").
    pub fn network(lines: &[&[(f64, f64)]]) -> Network {
        let edges = lines
            .iter()
            .enumerate()
            .map(|(i, l)| Edge {
                db_id: None,
                allowed: [true, true],
                element_nr: format!("e{i}"),
                beginnt_bei_vp: None,
                endet_bei_vp: None,
                strassenname: Some("Teststraße".into()),
                verkehrsrichtung: None,
                netzattribute: Default::default(),
                name_norm: "teststraße".into(),
                line: Polyline::new(l.iter().map(|&(x, y)| Coord { x, y }).collect()),
                from: 0,
                to: 0,
            })
            .collect();
        Network::build(edges, 0.01, 10.0, 0)
    }
}

#[cfg(test)]
mod tests {
    use super::test_util::network;

    #[test]
    fn explicit_nodes_match_geometric_nodes_and_override_geometry() {
        use super::Network;
        // gleiche Topologie wie geometrisch: identische Knotennummern
        let geo = network(&[&[(0.0, 0.0), (10.0, 0.0)], &[(10.0, 0.0), (20.0, 0.0)]]);
        let ids = Network::build_with_nodes(geo.edges.clone(), &[(70, 71), (71, 72)], 0.01, 10.0);
        assert_eq!((ids.edges[0].from, ids.edges[0].to, ids.edges[1].to), (geo.edges[0].from, geo.edges[0].to, geo.edges[1].to));
        assert_eq!(ids.nodes.len(), 3);
        // source/target bestimmen die Verbindung, nicht die Koordinaten
        let apart = network(&[&[(0.0, 0.0), (10.0, 0.0)], &[(10.5, 0.0), (20.0, 0.0)]]);
        assert_eq!(apart.topology.components, 2);
        let joined = Network::build_with_nodes(apart.edges.clone(), &[(1, 2), (2, 3)], 0.01, 10.0);
        assert_eq!(joined.edges[0].to, joined.edges[1].from);
        assert_eq!(joined.topology.components, 1);
    }

    #[test]
    fn two_node_ids_at_one_place_are_two_nodes() {
        use super::Network;
        // Vier Kanten an (0, 0): West-Ost unten, Süd-Nord oben. Die Ost-Kante ist gedreht (VP-Spalten bleiben).
        let named = |vps: [(&str, &str); 4]| {
            let mut edges =
                network(&[&[(-9.0, 0.0), (0.0, 0.0)], &[(9.0, 0.0), (0.0, 0.0)], &[(0.0, -9.0), (0.0, 0.0)], &[(0.0, 0.0), (0.0, 9.0)]]).edges;
            for (e, (a, b)) in edges.iter_mut().zip(vps) {
                (e.beginnt_bei_vp, e.endet_bei_vp) = (Some(a.into()), Some(b.into()));
            }
            Network::build(edges, 0.01, 10.0, 0)
        };
        let joined = named([("1", "5"), ("5", "2"), ("3", "5"), ("5", "4")]);
        assert_eq!((joined.nodes.len(), joined.topology.components), (5, 1));
        let net = named([("1", "0098"), ("0098", "2"), ("3", "5"), ("5", "4")]);
        assert_eq!((net.nodes.len(), net.topology.components), (6, 2));
        assert_eq!(net.edges[0].to, net.edges[1].to);
        assert_eq!(net.edges[2].to, net.edges[3].from);
        assert_ne!(net.edges[0].to, net.edges[2].to);
        assert_eq!(net.nodes[net.edges[0].to as usize], net.nodes[net.edges[2].to as usize]);
        assert_eq!(net.degree(net.edges[0].to), 2);
    }

    #[test]
    fn two_carriageways_below_to_one_neighbour_are_separated() {
        use super::Network;
        // Unten führen beide Kanten von 0098 nach 2; dort geht es weiter. Oben 3-5-4.
        let mut edges = network(&[
            &[(0.0, 0.0), (4.0, 1.0), (9.0, 0.0)],
            &[(9.0, 0.0), (4.0, -1.0), (0.0, 0.0)],
            &[(9.0, 0.0), (20.0, 0.0)],
            &[(0.0, -9.0), (0.0, 0.0)],
            &[(0.0, 0.0), (0.0, 9.0)],
        ])
        .edges;
        for (e, (a, b)) in edges.iter_mut().zip([("0098", "2"), ("2", "0098"), ("2", "6"), ("3", "5"), ("5", "4")]) {
            (e.beginnt_bei_vp, e.endet_bei_vp) = (Some(a.into()), Some(b.into()));
        }
        let net = Network::build(edges, 0.01, 10.0, 0);
        assert_eq!(net.topology.components, 2);
        assert_eq!(net.edges[0].from, net.edges[1].to);
        assert_ne!(net.edges[0].from, net.edges[3].to);
    }

    #[test]
    fn nodes_are_merged_within_tolerance_only() {
        let net = network(&[&[(0.0, 0.0), (10.0, 0.0)], &[(10.004, 0.0), (20.0, 0.0)], &[(20.5, 0.0), (30.0, 0.0)]]);
        assert_eq!(net.edges[0].to, net.edges[1].from);
        assert_ne!(net.edges[1].to, net.edges[2].from);
        assert_eq!(net.topology.components, 2);
    }
}
