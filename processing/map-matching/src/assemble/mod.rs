//! Aufteilung der Kanten des Zielnetzes nach den gematchten Intervallen und Übernahme der
//! TILDA-Attribute. Ergebnis: je (element_nr, ri) eine lückenlose Folge von Teilsegmenten.

pub mod district;
pub mod rules;

use rayon::prelude::*;
use rustc_hash::FxHashMap;

use crate::config::AssembleConfig;
use crate::model::{AttrSchema, DirEdge, Interval, OutSegment, TildaWay};
use crate::network::Network;
use rules::RuleEngine;

const EPS: f64 = 1e-6;

/// Ein Stück, auf dem mehrere TILDA-Wege konkurrierten (Debug/QA).
#[derive(Debug, Clone)]
pub struct Conflict {
    pub dir: DirEdge,
    pub from: f64,
    pub to: f64,
    pub winner: u32,
    pub losers: Vec<u32>,
    pub rule: String,
}

#[derive(Debug, Default)]
pub struct AssembleOutput {
    pub segments: Vec<OutSegment>,
    pub conflicts: Vec<Conflict>,
}

#[derive(Debug, Clone)]
struct Piece {
    from: f64,
    to: f64,
    winner: Option<u32>,
    score: f64,
    rule: String,
    n: u32,
    /// Beitrag je Weg (Länge) – für die Wahl des repräsentativen Wegs beim Verschmelzen.
    contrib: Vec<(u32, f64)>,
}

impl Piece {
    fn len(&self) -> f64 {
        self.to - self.from
    }
}

pub struct Assembler<'a> {
    pub net: &'a Network,
    pub ways: &'a [TildaWay],
    pub schema: &'a AttrSchema,
    pub cfg: &'a AssembleConfig,
    pub rules: &'a RuleEngine,
}

impl Assembler<'_> {
    pub fn run(&self, intervals: &[Interval]) -> AssembleOutput {
        let mut by_edge: Vec<Vec<Interval>> = vec![Vec::new(); self.net.edges.len()];
        for iv in intervals {
            by_edge[iv.dir.edge as usize].push(*iv);
        }
        let parts: Vec<(Vec<OutSegment>, Vec<Conflict>)> = by_edge
            .par_iter()
            .enumerate()
            .map(|(e, ivs)| self.edge(e as u32, ivs))
            .collect();
        let mut out = AssembleOutput::default();
        for (segs, conflicts) in parts {
            out.segments.extend(segs);
            out.conflicts.extend(conflicts);
        }
        out
    }

    /// Beide Richtungen einer Kante werden immer ausgegeben (Anforderung des Kunden: zu jeder
    /// `element_nr` gibt es `ri=0` und `ri=1`). Eine Richtung ohne Match, etwa die Gegenrichtung
    /// einer Einbahnstraße, besteht aus einem Stück ohne Gewinner und bekommt später
    /// „Keine Radinfrastruktur vorhanden“.
    fn edge(&self, edge: u32, ivs: &[Interval]) -> (Vec<OutSegment>, Vec<Conflict>) {
        let mut conflicts = Vec::new();
        let dirs: Vec<Vec<OutSegment>> = (0..2u8)
            .map(|ri| {
                let d = DirEdge::new(edge, ri);
                let own: Vec<&Interval> = ivs.iter().filter(|i| i.dir == d).collect();
                self.direction(d, &own, &mut conflicts)
            })
            .collect();
        (dirs.concat(), conflicts)
    }

    /// Baut die Teilsegmente einer gerichteten Kante.
    fn direction(&self, dir: DirEdge, ivs: &[&Interval], conflicts: &mut Vec<Conflict>) -> Vec<OutSegment> {
        let len = self.net.dir_len(dir);
        let mut bps: Vec<f64> = vec![0.0, len];
        for iv in ivs {
            bps.push(iv.from.clamp(0.0, len));
            bps.push(iv.to.clamp(0.0, len));
        }
        bps.sort_by(f64::total_cmp);
        bps.dedup_by(|a, b| (*a - *b).abs() < EPS);

        let mut pieces: Vec<Piece> = Vec::with_capacity(bps.len());
        for w in bps.windows(2) {
            let (a, b) = (w[0], w[1]);
            if b - a < EPS {
                continue;
            }
            let mut cands: FxHashMap<u32, f64> = FxHashMap::default();
            for iv in ivs.iter().filter(|i| i.from <= a + EPS && i.to >= b - EPS) {
                let e = cands.entry(iv.way).or_insert(f64::NEG_INFINITY);
                *e = e.max(iv.score);
            }
            let mut cand_list: Vec<(u32, f64)> = cands.into_iter().collect();
            cand_list.sort_by_key(|c| c.0);
            let choice = self.rules.choose(&cand_list, self.ways);
            let piece = match choice {
                Some(c) => {
                    if cand_list.len() > 1 {
                        conflicts.push(Conflict {
                            dir,
                            from: a,
                            to: b,
                            winner: c.way,
                            losers: cand_list.iter().map(|x| x.0).filter(|w| *w != c.way).collect(),
                            rule: c.rule.clone(),
                        });
                    }
                    Piece { from: a, to: b, winner: Some(c.way), score: c.score, rule: c.rule, n: cand_list.len() as u32, contrib: vec![(c.way, b - a)] }
                }
                None => Piece { from: a, to: b, winner: None, score: f64::NAN, rule: "kein Match".into(), n: 0, contrib: vec![] },
            };
            pieces.push(piece);
        }
        merge_adjacent(&mut pieces, |p, q| p.winner == q.winner);
        self.fill_gaps(&mut pieces);
        merge_adjacent(&mut pieces, |p, q| p.winner == q.winner);
        absorb_small(&mut pieces, self.cfg.min_segment_length_m);
        // Nach dem Zuschlagen kurzer Stücke: Ein Anschluss zählt nur, wenn er die Stücke unter
        // min_segment_length_m überstanden hat.
        for rule in &self.rules.needs_anchor {
            apply_anchor_rule(
                &mut pieces,
                |w| rules::matches(&rule.way, &self.ways[w as usize]),
                |w| rules::matches(&rule.anchor, &self.ways[w as usize]),
                &rule.name,
            );
        }
        merge_adjacent(&mut pieces, |p, q| p.winner == q.winner);
        merge_adjacent(&mut pieces, |p, q| self.attr_key(dir, p) == self.attr_key(dir, q));

        pieces
            .into_iter()
            .map(|p| {
                let mut ways: Vec<(u32, f64)> = p.contrib.clone();
                ways.sort_by(|a, b| b.1.total_cmp(&a.1).then(a.0.cmp(&b.0)));
                let winner = p.winner.map(|_| ways[0].0);
                let mut ids: Vec<u32> = ways.iter().map(|w| w.0).collect();
                ids.sort_unstable();
                OutSegment { dir, from: p.from, to: p.to, winner, ways: ids, rule: p.rule, score: p.score, n_candidates: p.n }
            })
            .collect()
    }

    /// Schließt kurze unbelegte Lücken zwischen gleichen Nachbarn und an Kantenenden.
    fn fill_gaps(&self, pieces: &mut [Piece]) {
        let n = pieces.len();
        for i in 0..n {
            if pieces[i].winner.is_some() {
                continue;
            }
            let len = pieces[i].len();
            let prev = (i > 0).then(|| pieces[i - 1].clone());
            let next = (i + 1 < n).then(|| pieces[i + 1].clone());
            let fill = match (&prev, &next) {
                (Some(p), Some(q)) if p.winner.is_some() && p.winner == q.winner && len <= self.cfg.gap_fill_m => Some(p.clone()),
                (None, Some(q)) if q.winner.is_some() && len <= self.cfg.end_fill_m => Some(q.clone()),
                (Some(p), None) if p.winner.is_some() && len <= self.cfg.end_fill_m => Some(p.clone()),
                _ => None,
            };
            if let Some(src) = fill {
                let piece = &mut pieces[i];
                piece.winner = src.winner;
                piece.score = src.score;
                piece.rule = format!("{} (Lücke geschlossen)", src.rule);
                piece.n = src.n;
                piece.contrib = vec![(src.winner.unwrap(), len)];
            }
        }
    }

    /// Schlüssel für das Verschmelzen: Werte der `merge_attributes` des Gewinners.
    /// `fuehr` zählt in Fahrtrichtung, wenn der Weg je Richtung eine andere hat.
    fn attr_key(&self, dir: DirEdge, piece: &Piece) -> Option<Vec<Option<String>>> {
        piece.winner.map(|w| {
            let way = &self.ways[w as usize];
            let value = |a: &String| {
                if a == "fuehr" && way.fuehr_by_direction.is_some() {
                    let edge = &self.net.edges[dir.edge as usize].line;
                    return Some(way.fuehr_on(edge, dir.ri, 0.5 * (piece.from + piece.to)).to_string());
                }
                way.attr(self.schema, a).map(str::to_string)
            };
            self.cfg.merge_attributes.iter().map(value).collect()
        })
    }
}

/// Regel `needs_anchor` (config `[[rules.needs_anchor]]`): Aneinanderhängende Stücke, deren Gewinner
/// `is_way` erfüllt, bilden eine Gruppe. Erfüllt ein Nachbar der Gruppe `is_anchor`, bleibt sie.
/// Sonst übernimmt sie den gematchten Nachbarn, bei zweien den längeren (wie `absorb_small`), und
/// ohne gematchten Nachbarn bleibt sie ohne Match. Entschieden wird auf den Stücken vor der Regel,
/// damit eine Gruppe nicht von einer anderen abhängt.
fn apply_anchor_rule(
    pieces: &mut [Piece],
    is_way: impl Fn(u32) -> bool,
    is_anchor: impl Fn(u32) -> bool,
    name: &str,
) {
    let hits = |p: &Piece, f: &dyn Fn(u32) -> bool| p.winner.is_some_and(f);
    let before = pieces.to_vec();
    let n = before.len();
    let mut i = 0;
    while i < n {
        if !hits(&before[i], &is_way) {
            i += 1;
            continue;
        }
        let mut j = i;
        while j + 1 < n && hits(&before[j + 1], &is_way) {
            j += 1;
        }
        let prev = (i > 0).then(|| &before[i - 1]);
        let next = (j + 1 < n).then(|| &before[j + 1]);
        let anchored = [prev, next].into_iter().flatten().any(|p| hits(p, &is_anchor));
        if !anchored {
            let src = match (prev.filter(|p| p.winner.is_some()), next.filter(|p| p.winner.is_some())) {
                (Some(p), Some(q)) => Some(if p.len() >= q.len() { p } else { q }),
                (p, q) => p.or(q),
            };
            for piece in &mut pieces[i..=j] {
                let len = piece.len();
                match src {
                    Some(s) => {
                        piece.winner = s.winner;
                        piece.score = s.score;
                        piece.n = s.n;
                        piece.contrib = vec![(s.winner.unwrap(), len)];
                        piece.rule = format!("{name}, vom Nachbarn übernommen");
                    }
                    None => {
                        piece.winner = None;
                        piece.score = f64::NAN;
                        piece.contrib = vec![];
                        piece.rule = format!("{name}, kein Match");
                    }
                }
            }
        }
        i = j + 1;
    }
}

/// Verschmilzt benachbarte Stücke, für die `same` gilt.
fn merge_adjacent(pieces: &mut Vec<Piece>, same: impl Fn(&Piece, &Piece) -> bool) {
    let mut out: Vec<Piece> = Vec::with_capacity(pieces.len());
    for p in pieces.drain(..) {
        if let Some(last) = out.last_mut()
            && same(last, &p)
        {
            join(last, p);
            continue;
        }
        out.push(p);
    }
    *pieces = out;
}

fn join(into: &mut Piece, p: Piece) {
    let (l1, l2) = (into.len(), p.len());
    if into.score.is_finite() && p.score.is_finite() {
        into.score = (into.score * l1 + p.score * l2) / (l1 + l2);
    } else if p.score.is_finite() {
        into.score = p.score;
    }
    into.to = p.to;
    into.n = into.n.max(p.n);
    if into.rule != p.rule && l2 > l1 {
        into.rule = p.rule;
    }
    for (w, l) in p.contrib {
        match into.contrib.iter_mut().find(|c| c.0 == w) {
            Some(c) => c.1 += l,
            None => into.contrib.push((w, l)),
        }
    }
}

/// Schlägt Stücke unter `min_len` dem längeren Nachbarn zu.
fn absorb_small(pieces: &mut Vec<Piece>, min_len: f64) {
    while pieces.len() > 1 {
        let Some((i, _)) = pieces
            .iter()
            .enumerate()
            .filter(|(_, p)| p.len() < min_len)
            .min_by(|a, b| a.1.len().total_cmp(&b.1.len()))
        else {
            break;
        };
        let target = match (i.checked_sub(1), (i + 1 < pieces.len()).then_some(i + 1)) {
            (Some(p), Some(n)) => {
                if pieces[p].len() >= pieces[n].len() { p } else { n }
            }
            (Some(p), None) => p,
            (None, Some(n)) => n,
            (None, None) => break,
        };
        let small = pieces.remove(i);
        let t = if target > i { target - 1 } else { target };
        let tp = &mut pieces[t];
        tp.from = tp.from.min(small.from);
        tp.to = tp.to.max(small.to);
        if let Some(w) = tp.winner {
            match tp.contrib.iter_mut().find(|c| c.0 == w) {
                Some(c) => c.1 += small.len(),
                None => tp.contrib.push((w, small.len())),
            }
        }
        // Nach dem Zuschlagen können gleiche Nachbarn entstehen.
        merge_adjacent(pieces, |p, q| p.winner == q.winner);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn piece(from: f64, to: f64, w: Option<u32>) -> Piece {
        Piece { from, to, winner: w, score: 0.0, rule: String::new(), n: 1, contrib: w.map(|w| vec![(w, to - from)]).unwrap_or_default() }
    }

    // Wege 1 und 2: Gehwegquerungen, 5: Sonstiger Weg, 7: Mischverkehr, 8: Radweg.
    fn anchor(p: &mut Vec<Piece>) {
        apply_anchor_rule(p, |w| w == 1 || w == 2, |w| w == 5, "Gehwegquerung ohne Anschluss");
        merge_adjacent(p, |a, b| a.winner == b.winner);
    }

    #[test]
    fn crossing_next_to_a_path_stays() {
        let mut p = vec![piece(0.0, 50.0, Some(5)), piece(50.0, 58.0, Some(1)), piece(58.0, 100.0, Some(7))];
        anchor(&mut p);
        assert_eq!(p.iter().map(|x| x.winner).collect::<Vec<_>>(), vec![Some(5), Some(1), Some(7)]);
    }

    #[test]
    fn crossing_in_mixed_traffic_takes_the_carriageway() {
        let mut p = vec![piece(0.0, 85.0, Some(7)), piece(85.0, 91.5, Some(1)), piece(91.5, 102.6, Some(2))];
        anchor(&mut p);
        assert_eq!(p.len(), 1);
        assert_eq!((p[0].from, p[0].to, p[0].winner), (0.0, 102.6, Some(7)));
        assert!(p[0].contrib.iter().all(|c| c.0 == 7));
    }

    #[test]
    fn crossing_between_two_neighbours_takes_the_longer_matched_one() {
        let mut p = vec![piece(0.0, 30.0, Some(7)), piece(30.0, 40.0, Some(1)), piece(40.0, 100.0, Some(8))];
        anchor(&mut p);
        assert_eq!(p.iter().map(|x| x.winner).collect::<Vec<_>>(), vec![Some(7), Some(8)]);
        assert_eq!(p[1].from, 30.0);
        let mut p = vec![piece(0.0, 80.0, None), piece(80.0, 90.0, Some(1)), piece(90.0, 100.0, Some(8))];
        anchor(&mut p);
        assert_eq!(p.iter().map(|x| x.winner).collect::<Vec<_>>(), vec![None, Some(8)]);
    }

    #[test]
    fn crossing_without_matched_neighbour_has_no_match() {
        let mut p = vec![piece(0.0, 80.0, None), piece(80.0, 90.0, Some(1))];
        anchor(&mut p);
        assert_eq!(p.iter().map(|x| x.winner).collect::<Vec<_>>(), vec![None]);
        let mut p = vec![piece(0.0, 12.0, Some(1))];
        anchor(&mut p);
        assert_eq!(p[0].winner, None);
    }

    #[test]
    fn small_pieces_are_absorbed_and_coverage_is_complete() {
        let mut p = vec![piece(0.0, 40.0, Some(1)), piece(40.0, 41.5, Some(2)), piece(41.5, 100.0, Some(1))];
        absorb_small(&mut p, 3.0);
        assert_eq!(p.len(), 1);
        assert_eq!((p[0].from, p[0].to, p[0].winner), (0.0, 100.0, Some(1)));
    }
}
