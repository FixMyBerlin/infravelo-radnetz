//! Fachliche Regel-Engine: Welcher TILDA-Weg bekommt ein Kantenstück?
//! Die Regeln stehen in der Konfiguration und lassen sich ohne Codeänderung verfeinern.

use crate::config::{AnchorRule, Predicate, PreferRule, RulesConfig, TierRule};
use crate::model::TildaWay;

#[derive(Debug, Clone)]
pub struct RuleEngine {
    prefer: Vec<PreferRule>,
    tiers: Vec<TierRule>,
    pub needs_anchor: Vec<AnchorRule>,
}

/// Ergebnis einer Auswahl.
#[derive(Debug, Clone, PartialEq)]
pub struct Choice {
    pub way: u32,
    pub score: f64,
    /// Welche Regel entschieden hat (für Debug/QA).
    pub rule: String,
}

impl RuleEngine {
    pub fn new(cfg: &RulesConfig) -> RuleEngine {
        let mut tiers = cfg.tiers.clone();
        tiers.sort_by_key(|t| t.rank);
        RuleEngine { prefer: cfg.prefer.clone(), tiers, needs_anchor: cfg.needs_anchor.clone() }
    }

    /// Rang und Name des ersten passenden Tiers (nicht passend: letzter Rang + 1).
    pub fn tier(&self, way: &TildaWay) -> (u32, &str) {
        self.tiers
            .iter()
            .find(|t| matches(&t.when, way))
            .map(|t| (t.rank, t.name.as_str()))
            .unwrap_or((u32::MAX, "ohne Tier"))
    }

    /// Wählt aus konkurrierenden (Weg, Güte)-Paaren den Gewinner.
    pub fn choose(&self, cands: &[(u32, f64)], ways: &[TildaWay]) -> Option<Choice> {
        if cands.is_empty() {
            return None;
        }
        if cands.len() == 1 {
            return Some(Choice { way: cands[0].0, score: cands[0].1, rule: "einziger Kandidat".into() });
        }
        let mut set: Vec<(u32, f64)> = cands.to_vec();
        let mut rule: Option<String> = None;
        for p in &self.prefer {
            let has_winner = set.iter().any(|(w, _)| matches(&p.winner, &ways[*w as usize]));
            let has_loser = set.iter().any(|(w, _)| matches(&p.loser, &ways[*w as usize]) && !matches(&p.winner, &ways[*w as usize]));
            if has_winner && has_loser {
                set.retain(|(w, _)| {
                    let way = &ways[*w as usize];
                    !(matches(&p.loser, way) && !matches(&p.winner, way))
                });
                rule = Some(format!("Vorrang: {}", p.name));
            }
        }
        let ranked: Vec<(u32, f64, u32, &str)> = set
            .iter()
            .map(|&(w, s)| {
                let (r, n) = self.tier(&ways[w as usize]);
                (w, s, r, n)
            })
            .collect();
        let best_rank = ranked.iter().map(|r| r.2).min()?;
        let distinct_ranks = ranked.iter().any(|r| r.2 != best_rank);
        let best = ranked
            .iter()
            .filter(|r| r.2 == best_rank)
            .max_by(|a, b| a.1.total_cmp(&b.1).then(b.0.cmp(&a.0)))?;
        let rule = rule.unwrap_or_else(|| {
            if distinct_ranks { format!("Rang: {}", best.3) } else { format!("HMM-Güte ({})", best.3) }
        });
        Some(Choice { way: best.0, score: best.1, rule })
    }
}

/// Prüft ein Prädikat (alle gesetzten Felder UND-verknüpft).
pub fn matches(p: &Predicate, way: &TildaWay) -> bool {
    if let Some(ds) = &p.data_source
        && !ds.iter().any(|d| d == &*way.data_source)
    {
        return false;
    }
    if let Some(f) = &p.fuehr
        && !f.iter().any(|v| v == &way.fuehr)
    {
        return false;
    }
    if let Some(c) = &p.category_prefix
        && !c.iter().any(|v| way.category.starts_with(v.as_str()))
    {
        return false;
    }
    if let Some(signs) = &p.traffic_sign_any
        && !signs.iter().any(|s| has_traffic_sign(&way.traffic_sign, s))
    {
        return false;
    }
    if let Some(signs) = &p.traffic_sign_none
        && signs.iter().any(|s| has_traffic_sign(&way.traffic_sign, s))
    {
        return false;
    }
    true
}

/// Prüft, ob ein OSM-`traffic_sign`-Wert (z. B. "DE:237,1022-10") ein Zeichen enthält.
/// Varianten derselben Familie sind gleich: "241" passt auf "241-31", nicht aber auf "2410".
/// Dieselbe Regel wie `has_traffic_sign` in `processing/helpers/traffic_signs.py`; beide Fassungen
/// werden gegen `processing/helpers/traffic_sign_cases.tsv` getestet.
pub fn has_traffic_sign(value: &str, sign: &str) -> bool {
    let target = sign_family(sign);
    value.split([',', ';']).any(|part| {
        let part = part.trim().trim_start_matches("DE:").trim_start_matches("de:");
        sign_family(part.split('[').next().unwrap_or("").trim()) == target
    })
}

/// Das Zeichen, zu dem eine Variante gehört (`SIGN_FAMILIES` in `traffic_signs.py`).
/// Ende-Zeichen (242.2, 244.2, 244.4, 325.2) gehören nicht zur Familie.
fn sign_family(id: &str) -> &str {
    match id {
        "241-30" | "241-31" => "241",
        "242.1" => "242",
        "244.1" | "244.3" => "244",
        "325.1" => "325",
        "394-50" => "394",
        _ => id,
    }
}

#[cfg(test)]
mod tests {
    use std::sync::Arc;

    use geo::Coord;

    use super::*;
    use crate::geom::Polyline;

    fn way(idx: u32, source: &str, fuehr: &str, sign: &str) -> TildaWay {
        TildaWay {
            db_id: None,
            idx,
            data_source: Arc::from(source),
            tilda_id: format!("way/{idx}"),
            line: Polyline::new(vec![Coord { x: 0.0, y: 0.0 }, Coord { x: 1.0, y: 0.0 }]),
            attrs: vec![],
            oneway: true,
            dual_carriageway: false,
            from_node: None,
            to_node: None,
            fuehr: fuehr.into(),
            fuehr_by_direction: None,
            category: String::new(),
            traffic_sign: sign.into(),
            name_norm: String::new(),
            maxspeed_conditional: None,
        }
    }

    fn engine() -> RuleEngine {
        let text = std::fs::read_to_string(concat!(env!("CARGO_MANIFEST_DIR"), "/config/default.toml")).unwrap();
        let v: toml::Value = toml::from_str(&text).unwrap();
        let rules: RulesConfig = v["rules"].clone().try_into().unwrap();
        RuleEngine::new(&rules)
    }

    #[test]
    fn rva_beats_mixed_traffic_beats_paths() {
        let e = engine();
        let ways = vec![
            way(0, "paths", "Sonstige Wege (Gehwege, Wege durch Grünflächen, Plätze)", ""),
            way(1, "streets", "Mischverkehr mit motorisiertem Verkehr", ""),
            way(2, "bikelanes", "Schutzstreifen", ""),
        ];
        assert_eq!(e.choose(&[(0, 0.0), (1, -1.0), (2, -5.0)], &ways).unwrap().way, 2);
        assert_eq!(e.choose(&[(0, 0.0), (1, -3.0)], &ways).unwrap().way, 1);
    }

    #[test]
    fn bus_lane_beats_unsigned_sidewalk_cycleway_only() {
        let e = engine();
        let ways = vec![
            way(0, "bikelanes", "Radweg", "none"),
            way(1, "bikelanes", "Bussonderfahrstreifen mit Radverkehr frei (Z245 mit Z1022‐10)", "DE:245,1022-10"),
            way(2, "bikelanes", "Radweg", "DE:237"),
        ];
        let c = e.choose(&[(0, 0.0), (1, -2.0)], &ways).unwrap();
        assert_eq!(c.way, 1);
        assert!(c.rule.starts_with("Vorrang"));
        // beschilderter Radweg: kein Vorrang, HMM-Güte entscheidet
        assert_eq!(e.choose(&[(2, 0.0), (1, -2.0)], &ways).unwrap().way, 2);
    }

    #[test]
    fn unsigned_shared_path_is_ranked_as_cycleway() {
        let e = engine();
        let mut ways = vec![
            way(0, "bikelanes", "Sonstige Wege (Gehwege, Wege durch Grünflächen, Plätze)", "none"),
            way(1, "streets", "Mischverkehr mit motorisiertem Verkehr", ""),
            way(2, "bikelanes", "Bussonderfahrstreifen mit Radverkehr frei (Z245 mit Z1022‐10)", "DE:245,1022-10"),
        ];
        ways[0].category = "footAndCyclewayShared_adjoining".into();
        assert_eq!(e.choose(&[(0, -5.0), (1, 0.0)], &ways).unwrap().way, 0);
        assert_eq!(e.choose(&[(0, 0.0), (2, -5.0)], &ways).unwrap().way, 2);
    }

    #[test]
    fn link_loses_to_carriageway_crossing_and_cycleway() {
        let e = engine();
        let mut ways = vec![
            way(0, "bikelanes", "Radweg", ""), // Verbindungsstück mit der Führung seiner Quelle
            way(1, "streets", "Mischverkehr mit motorisiertem Verkehr", ""),
            way(2, "paths", "Kreuzungsweg", ""),
            way(3, "bikelanes", "Radweg", ""),
            way(4, "paths", "Sonstige Wege (Gehwege, Wege durch Grünflächen, Plätze)", ""),
        ];
        ways[0].category = "cyclewayLink".into();
        ways[3].category = "cycleway_adjoining".into();
        for other in 1..=3 {
            assert_eq!(e.choose(&[(0, 0.0), (other, -5.0)], &ways).unwrap().way, other);
        }
        assert_eq!(e.choose(&[(0, -5.0), (4, 0.0)], &ways).unwrap().way, 0);
        assert_eq!(e.choose(&[(0, 0.0)], &ways).unwrap().way, 0);
    }

    #[test]
    fn signed_variant_or_direction_keeps_the_cycleway() {
        let e = engine();
        for sign in ["DE:241", "DE:241-30", "DE:241-31", "none;DE:240;none"] {
            let ways = vec![
                way(0, "bikelanes", "Radweg", sign),
                way(1, "bikelanes", "Bussonderfahrstreifen mit Radverkehr frei (Z245 mit Z1022‐10)", "DE:245,1022-10"),
            ];
            assert_eq!(e.choose(&[(0, 0.0), (1, -2.0)], &ways).unwrap().way, 0, "{sign}");
        }
    }

    #[test]
    fn traffic_sign_shared_cases() {
        let cases = include_str!("../../../helpers/traffic_sign_cases.tsv");
        let mut n = 0;
        for line in cases.lines().filter(|l| !l.starts_with('#')) {
            let [value, sign, expected] = line.split('\t').collect::<Vec<_>>()[..] else { panic!("{line}") };
            assert_eq!(has_traffic_sign(value, sign), expected == "yes", "{line}");
            n += 1;
        }
        assert!(n > 40);
    }
}
