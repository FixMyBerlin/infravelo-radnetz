//! Komponente topo: Topologie des RVN ohne Leiter. RVN-Linien, Knoten (Union-Find der Enden bis schnapp), Halbkanten
//! mit Winkelordnung, Flächen (Umläufe), Übergänge, Brücken, Kreise ohne Brücken, Teile (Außenfläche am Rahmen
//! geteilt), Umlauftest (blockierte Teile), Ketten blockierter Richtungen, Teil je Halbkante.

use crate::db;
use crate::geo::{kum, wkt_linie, P2};
use crate::kontext::IndPar;
use std::collections::{HashMap, HashSet};
use std::time::Instant;

pub(crate) struct RLinie {
    pub rid: i64,
    pub enr: String,
    pub einbahn: bool,
    pub c: Vec<P2>,
}

struct Uf(Vec<usize>);
impl Uf {
    fn f(&mut self, mut x: usize) -> usize {
        while self.0[x] != x {
            self.0[x] = self.0[self.0[x]];
            x = self.0[x];
        }
        x
    }
    fn u(&mut self, a: usize, b: usize) {
        let (ra, rb) = (self.f(a), self.f(b));
        if ra != rb {
            self.0[ra] = rb;
        }
    }
}

/// Umlauf an jedem Knoten teilen, den er mehrfach durchläuft: Schleifen von innen nach außen, dann der Rest
fn teile_am_knoten(zyk: &[usize], tail: impl Fn(usize) -> usize, head: impl Fn(usize) -> usize) -> Vec<Vec<usize>> {
    let (mut aus, mut offen): (Vec<Vec<usize>>, Vec<usize>) = (vec![], vec![]);
    for &d in zyk {
        offen.push(d);
        if let Some(i) = offen.iter().position(|&x| tail(x) == head(d)) {
            aus.push(offen.split_off(i));
        }
    }
    if !offen.is_empty() {
        aus.push(offen);
    }
    aus
}

/// Umlauf ohne seine Brücken in geschlossene Kreise zerlegen: erst den Anschluss verfolgen (Nachfolger = nächste Halbkante im Umlauf, die am
/// Kopf beginnt; ohne diesen Schritt enthielten Kreise Sprünge über weggelassene Brücken), dann an doppelt durchlaufenen Knoten teilen
fn kreise_ohne_bruecken(bleib: &[usize], tail: impl Fn(usize) -> usize + Copy, head: impl Fn(usize) -> usize + Copy) -> Vec<Vec<usize>> {
    let kb = bleib.len();
    let mut besucht = vec![false; kb];
    let mut aus = vec![];
    for i0 in 0..kb {
        let (mut i, mut z) = (i0, vec![]);
        while !besucht[i] {
            besucht[i] = true;
            z.push(bleib[i]);
            match (1..=kb).map(|t| (i + t) % kb).find(|&j| tail(bleib[j]) == head(bleib[i])) {
                Some(j) => i = j,
                None => break,
            }
        }
        if !z.is_empty() {
            aus.extend(teile_am_knoten(&z, tail, head));
        }
    }
    aus
}

/// Teil: Kreis ohne Brücken bzw. Stück der Außenfläche
pub(crate) struct Teil {
    pub darts: Vec<usize>,
    /// Schlussweg vom Kopf der letzten zum Schwanz der ersten Halbkante über den Rahmen (Außenstücke)
    pub schluss: Option<Vec<P2>>,
    pub aussen: bool,
    pub orig: usize,
}

/// Geometrie einer Halbkante (d = 2i längs der Linie, 2i+1 gegen)
pub(crate) fn dart_geom_von(lin: &[RLinie], d: usize) -> Vec<P2> {
    let c = &lin[d / 2].c;
    if d % 2 == 0 {
        c.clone()
    } else {
        c.iter().rev().copied().collect()
    }
}
pub(crate) fn tail_von(tok_k: &[usize], d: usize) -> usize {
    let i = d / 2;
    if d % 2 == 0 {
        tok_k[2 * i]
    } else {
        tok_k[2 * i + 1]
    }
}
pub(crate) fn head_von(tok_k: &[usize], d: usize) -> usize {
    let i = d / 2;
    if d % 2 == 0 {
        tok_k[2 * i + 1]
    } else {
        tok_k[2 * i]
    }
}
/// RVN-Richtung einer Halbkante (rid, ri); Einbahn: nur ri 0 längs der Geometrie
pub(crate) fn richtung_von(lin: &[RLinie], d: usize) -> Option<(i64, i32)> {
    let l = &lin[d / 2];
    let ri = (d % 2) as i32;
    if l.einbahn && ri == 1 {
        None
    } else {
        Some((l.rid, ri))
    }
}
/// Vorzeichenbehaftete Fläche eines Umlaufs (gegen den Uhrzeigersinn positiv)
pub(crate) fn flaeche_von_(lin: &[RLinie], zyk: &[usize]) -> f64 {
    let mut poly: Vec<P2> = vec![];
    for &d in zyk {
        poly.extend(dart_geom_von(lin, d));
    }
    let mut fl = 0.0;
    for i in 0..poly.len() {
        let (a, b) = (poly[i], poly[(i + 1) % poly.len()]);
        fl += a[0] * b[1] - b[0] * a[1];
    }
    0.5 * fl
}

/// Graph-Brücken (Tarjan, iterativ) über die Knoten der Linienenden: je Linie, ob es keinen Weg außen herum gibt
/// Umlauf in Ketten: längste Folgen von Halbkanten mit `dabei`, geschnitten an jeder Spitze (Wende auf die Gegenkante) und jedem Sprung
fn ketten_im_umlauf(z: &[usize], dabei: impl Fn(usize) -> bool, tail: impl Fn(usize) -> usize, head: impl Fn(usize) -> usize) -> Vec<Vec<usize>> {
    let k = z.len();
    let schnitt = |i: usize| {
        let (d, e) = (z[i], z[(i + 1) % k]);
        !dabei(d) || !dabei(e) || e == d ^ 1 || head(d) != tail(e)
    };
    let st = (0..k).find(|&i| schnitt(i)).map_or(0, |i| i + 1);
    let mut ks = vec![];
    let mut cur = vec![];
    for i in (st..st + k).map(|i| i % k) {
        if dabei(z[i]) {
            cur.push(z[i]);
        }
        if schnitt(i) && !cur.is_empty() {
            ks.push(std::mem::take(&mut cur));
        }
    }
    if !cur.is_empty() {
        ks.push(cur);
    }
    ks
}

pub(crate) fn graph_bruecken(nk: usize, nl: usize, tok_k: &[usize]) -> Vec<bool> {
    let mut adj: Vec<Vec<(usize, usize)>> = vec![vec![]; nk];
    for i in 0..nl {
        let (a, b) = (tok_k[2 * i], tok_k[2 * i + 1]);
        adj[a].push((b, i));
        adj[b].push((a, i));
    }
    let mut ein = vec![usize::MAX; nk];
    let mut low = vec![0usize; nk];
    let mut br = vec![false; nl];
    let mut zeit = 0usize;
    for s in 0..nk {
        if ein[s] != usize::MAX {
            continue;
        }
        // Stapel: (Knoten, Linie zum Vater, nächster Nachbar-Index)
        let mut st: Vec<(usize, usize, usize)> = vec![(s, usize::MAX, 0)];
        ein[s] = zeit;
        low[s] = zeit;
        zeit += 1;
        while let Some(&mut (v, pl, ref mut k)) = st.last_mut() {
            if *k < adj[v].len() {
                let (w, li) = adj[v][*k];
                *k += 1;
                if li == pl {
                    continue;
                }
                if ein[w] == usize::MAX {
                    ein[w] = zeit;
                    low[w] = zeit;
                    zeit += 1;
                    st.push((w, li, 0));
                } else {
                    low[v] = low[v].min(ein[w]);
                }
            } else {
                st.pop();
                if let Some(&(u, _, _)) = st.last() {
                    low[u] = low[u].min(low[v]);
                    if low[v] > ein[u] {
                        br[pl] = true;
                    }
                }
            }
        }
    }
    br
}

/// Kreuzen sich zwei Linien (echte Schnitte zweier Segmente, nicht nur Berührung an Enden)?
pub(crate) fn kreuzen(a: &[P2], b: &[P2]) -> bool {
    let bb = |c: &[P2]| {
        c.iter().fold([f64::INFINITY, f64::INFINITY, f64::NEG_INFINITY, f64::NEG_INFINITY], |m, q| {
            [m[0].min(q[0]), m[1].min(q[1]), m[2].max(q[0]), m[3].max(q[1])]
        })
    };
    let (ba, bb_) = (bb(a), bb(b));
    if ba[2] < bb_[0] || bb_[2] < ba[0] || ba[3] < bb_[1] || bb_[3] < ba[1] {
        return false;
    }
    let x = |o: P2, p: P2, q: P2| (p[0] - o[0]) * (q[1] - o[1]) - (p[1] - o[1]) * (q[0] - o[0]);
    for s in a.windows(2) {
        for t in b.windows(2) {
            let (d1, d2, d3, d4) = (x(t[0], t[1], s[0]), x(t[0], t[1], s[1]), x(s[0], s[1], t[0]), x(s[0], s[1], t[1]));
            if d1 * d2 < 0.0 && d3 * d4 < 0.0 {
                return true;
            }
        }
    }
    false
}

/// Rahmen um das Netz (Hülle + rahmen_m); Rahmenpunkt eines Randpunkts = Strahl vom Schwerpunkt
pub(crate) struct Rahmen {
    pub zentrum: P2,
    pub bx0: f64,
    pub by0: f64,
    pub bx1: f64,
    pub by1: f64,
}

impl Rahmen {
    pub fn punkt(&self, q: P2) -> P2 {
        let (zentrum, bx0, by0, bx1, by1) = (self.zentrum, self.bx0, self.by0, self.bx1, self.by1);
        let d = [q[0] - zentrum[0], q[1] - zentrum[1]];
        let mut t = f64::INFINITY;
        if d[0] > 1e-9 {
            t = t.min((bx1 - zentrum[0]) / d[0]);
        }
        if d[0] < -1e-9 {
            t = t.min((bx0 - zentrum[0]) / d[0]);
        }
        if d[1] > 1e-9 {
            t = t.min((by1 - zentrum[1]) / d[1]);
        }
        if d[1] < -1e-9 {
            t = t.min((by0 - zentrum[1]) / d[1]);
        }
        if !t.is_finite() {
            return [bx1, q[1]];
        }
        [zentrum[0] + t * d[0], zentrum[1] + t * d[1]]
    }
}

/// Topologie des RVN
pub(crate) struct Topologie {
    pub lin: Vec<RLinie>,
    pub nl: usize,
    pub tok_k: Vec<usize>,
    /// Knotenzahl und je Knoten die ausgehenden Halbkanten (Winkel, Halbkante) in Winkelordnung
    pub nk: usize,
    pub aus: Vec<Vec<(f64, usize)>>,
    pub faces: Vec<Vec<usize>>,
    pub bruecke: Vec<bool>,
    pub teile: Vec<Teil>,
    pub teil_of: Vec<usize>,
    pub ketten: Vec<Vec<usize>>,
    pub in_kette: HashSet<usize>,
}

impl Topologie {
    pub fn dart_geom(&self, d: usize) -> Vec<P2> {
        dart_geom_von(&self.lin, d)
    }
    pub fn tail(&self, d: usize) -> usize {
        tail_von(&self.tok_k, d)
    }
    pub fn head(&self, d: usize) -> usize {
        head_von(&self.tok_k, d)
    }
    pub fn richtung(&self, d: usize) -> Option<(i64, i32)> {
        richtung_von(&self.lin, d)
    }
    pub fn laenge_d(&self, d: usize) -> f64 {
        *kum(&self.lin[d / 2].c).last().unwrap()
    }
}

/// Topologie aus dem RVN (db::ref_tab, Gebiet und Parameter aus p)
pub(crate) fn baue(p: &IndPar, t_ges: Instant) -> Topologie {
    // ---- RVN-Linien
    let punkt = format!("ST_Transform(ST_SetSRID(ST_MakePoint({}, {}), 4326), 25833)", p.lon, p.lat);
    let filt = if p.radius_m > 0.0 {
        format!("ST_DWithin(r.geom, {}, {})", punkt, p.radius_m)
    } else {
        "true".into()
    };
    let mut lin: Vec<RLinie> = vec![];
    for r in db::lesen(&format!(
        "SELECT r.id, r.element_nr, coalesce(r.verkehrsrichtung, 'B') IN ('R', 'G'), ST_AsText(r.geom)
         FROM {} r WHERE ST_Length(r.geom) > 0 AND {} ORDER BY r.id",
        db::ref_tab(),
        filt
    )) {
        let c = wkt_linie(&r[3]);
        if c.len() < 2 {
            continue;
        }
        lin.push(RLinie {
            rid: r[0].parse().unwrap(),
            enr: r[1].clone(),
            einbahn: r[2] == "t",
            c,
        });
    }
    let nl = lin.len();
    // ---- Topologie: Union-Find der Enden (Token 2i = Geometrie-Anfang, 2i+1 = Ende)
    // Topologie der RVN wie gegeben (gemeinsame Endpunkte, Fangradius schnapp)
    let mut uf = Uf((0..2 * nl).collect());
    let tok_xy = |t: usize| -> P2 {
        let c = &lin[t / 2].c;
        if t % 2 == 0 {
            c[0]
        } else {
            c[c.len() - 1]
        }
    };
    if p.schnapp > 0.0 {
        let g = crate::geo::Gitter::neu((0..2 * nl).map(tok_xy).collect(), p.schnapp.max(1.0));
        for t in 0..2 * nl {
            for u in g.kugel(tok_xy(t), p.schnapp) {
                uf.u(t, u);
            }
        }
    }
    let mut knoten_id: HashMap<usize, usize> = HashMap::new();
    let mut tok_k = vec![0usize; 2 * nl];
    let mut kxy_s: Vec<(P2, usize)> = vec![];
    for t in 0..2 * nl {
        let r = uf.f(t);
        let n = knoten_id.len();
        let k = *knoten_id.entry(r).or_insert(n);
        if k == kxy_s.len() {
            kxy_s.push(([0.0, 0.0], 0));
        }
        let q = tok_xy(t);
        kxy_s[k].0[0] += q[0];
        kxy_s[k].0[1] += q[1];
        kxy_s[k].1 += 1;
        tok_k[t] = k;
    }
    let nk = kxy_s.len();
    // ---- Halbkanten: d = 2i (längs Geometrie), 2i+1 (gegen); Schwanz/Kopf, Winkel am Schwanz
    let dart_geom = |d: usize| -> Vec<P2> { dart_geom_von(&lin, d) };
    let tail = |d: usize| -> usize { tail_von(&tok_k, d) };
    let head = |d: usize| -> usize { head_von(&tok_k, d) };
    let mut aus: Vec<Vec<(f64, usize)>> = vec![vec![]; nk];
    for d in 0..2 * nl {
        let g = dart_geom(d);
        let cm = kum(&g);
        let t = 10.0f64.min(*cm.last().unwrap());
        let xs: Vec<f64> = g.iter().map(|q| q[0]).collect();
        let ys: Vec<f64> = g.iter().map(|q| q[1]).collect();
        let q = [crate::geo::interp(t, &cm, &xs), crate::geo::interp(t, &cm, &ys)];
        aus[tail(d)].push(((q[1] - g[0][1]).atan2(q[0] - g[0][0]), d));
    }
    for v in aus.iter_mut() {
        v.sort_by(|a, b| a.0.partial_cmp(&b.0).unwrap().then(a.1.cmp(&b.1)));
    }
    let pos_in: HashMap<usize, usize> = aus
        .iter()
        .flat_map(|v| v.iter().enumerate().map(|(j, &(_, d))| (d, j)))
        .collect();
    let naechste = |d: usize| -> usize {
        let v = head(d);
        let tw = d ^ 1;
        let l = &aus[v];
        l[(pos_in[&tw] + 1) % l.len()].1
    };
    // Flächen: Umläufe mit rechtester Abbiegung; Linien in `raus` gehören nicht dazu (Winkelordnung ohne sie)
    let umlaeufe = |raus: &HashSet<usize>| -> (Vec<usize>, Vec<Vec<usize>>) {
        let naechste_ohne = |d: usize| -> usize {
            let l = &aus[head(d)];
            let mut j = pos_in[&(d ^ 1)];
            loop {
                j = (j + 1) % l.len();
                if !raus.contains(&(l[j].1 / 2)) || l[j].1 == (d ^ 1) {
                    return l[j].1;
                }
            }
        };
        let mut face_of = vec![usize::MAX; 2 * nl];
        let mut faces: Vec<Vec<usize>> = vec![];
        for d0 in 0..2 * nl {
            if face_of[d0] != usize::MAX || raus.contains(&(d0 / 2)) {
                continue;
            }
            let fi = faces.len();
            let mut z = vec![];
            let mut d = d0;
            while face_of[d] == usize::MAX {
                face_of[d] = fi;
                z.push(d);
                d = if raus.is_empty() { naechste(d) } else { naechste_ohne(d) };
            }
            faces.push(z);
        }
        (face_of, faces)
    };
    let mut raus: HashSet<usize> = HashSet::new();
    let (mut face_of, mut faces) = umlaeufe(&raus);
    {
        // Graph-Brücken (Tarjan, iterativ): Linie ohne Weg außen herum
        let gbr = graph_bruecken(nk, nl, &tok_k);
        let grad = |v: usize| aus[v].len();
        // Abschnitt einer Linie: über Knoten vom Grad 2 bis zum nächsten Knoten mit Grad != 2
        let abschnitt = |i: usize| -> Vec<usize> {
            let mut t = vec![i];
            for start in [tail(2 * i), head(2 * i)] {
                let (mut v, mut vor) = (start, i);
                while grad(v) == 2 {
                    let nx = aus[v].iter().map(|x| x.1 / 2).find(|&j| j != vor);
                    let Some(nx) = nx else { break };
                    if t.contains(&nx) {
                        break;
                    }
                    t.push(nx);
                    vor = nx;
                    v = if tail(2 * nx) == v { head(2 * nx) } else { tail(2 * nx) };
                }
            }
            t
        };
        let mut n_kr = 0usize;
        let mut protokoll: Vec<String> = vec![];
        for _runde in 0..5 {
            // Sehnen der Außenfläche: beide Halbkanten in einem Umlauf mit positiver Fläche, aber keine Graph-Brücke
            let positiv: Vec<bool> = faces.iter().map(|f| flaeche_von_(&lin, f) > 0.0).collect();
            let sehne: Vec<usize> = (0..nl)
                .filter(|&i| !raus.contains(&i) && !gbr[i] && face_of[2 * i] == face_of[2 * i + 1] && positiv[face_of[2 * i]])
                .collect();
            if sehne.is_empty() {
                break;
            }
            // Kreuzungen ohne Knoten einer Sehne mit einer anderen Linie
            let mut paare: Vec<(usize, usize)> = vec![];
            for &i in &sehne {
                for j in 0..nl {
                    if j == i || raus.contains(&j) {
                        continue;
                    }
                    let (a1, a2, b1, b2) = (tail(2 * i), head(2 * i), tail(2 * j), head(2 * j));
                    if a1 == b1 || a1 == b2 || a2 == b1 || a2 == b2 {
                        continue;
                    }
                    if kreuzen(&lin[i].c, &lin[j].c) {
                        paare.push((i.min(j), i.max(j)));
                    }
                }
            }
            paare.sort_unstable();
            paare.dedup();
            let mut neu = false;
            for (i, j) in paare {
                if raus.contains(&i) || raus.contains(&j) {
                    continue;
                }
                let (si, sj) = (abschnitt(i), abschnitt(j));
                let m = |s: &Vec<usize>| -> f64 { s.iter().map(|&k| *kum(&lin[k].c).last().unwrap()).sum() };
                let (mi, mj) = (m(&si), m(&sj));
                let weg = if mi < mj || (mi == mj && si.iter().min() < sj.iter().min()) { &si } else { &sj };
                n_kr += 1;
                protokoll.push(format!(
                    "{} x {}: raus {} ({} Linien, {:.0} m; bleibt {:.0} m)",
                    lin[i].enr,
                    lin[j].enr,
                    lin[weg[0]].enr,
                    weg.len(),
                    mi.min(mj),
                    mi.max(mj)
                ));
                raus.extend(weg.iter().copied());
                neu = true;
            }
            if !neu {
                break;
            }
            let x = umlaeufe(&raus);
            face_of = x.0;
            faces = x.1;
        }
        // je herausgenommenem Abschnitt ein eigener Umlauf hin und zurück (nur Brücken -> Fenster Fuß -> Fuß)
        let mut erledigt: HashSet<usize> = HashSet::new();
        let mut raus_l: Vec<usize> = raus.iter().copied().collect();
        raus_l.sort_unstable();
        for i in raus_l {
            if erledigt.contains(&i) {
                continue;
            }
            let ab: Vec<usize> = abschnitt(i).into_iter().filter(|k| raus.contains(k)).collect();
            erledigt.extend(ab.iter().copied());
            // Halbkanten des Abschnitts in Reihenfolge: ab einem Ende (Knoten, der nur einmal unter den Enden vorkommt)
            let mut zahl: HashMap<usize, usize> = HashMap::new();
            for &k in &ab {
                *zahl.entry(tail(2 * k)).or_insert(0) += 1;
                *zahl.entry(head(2 * k)).or_insert(0) += 1;
            }
            let k0 = *ab.iter().find(|&&k| zahl[&tail(2 * k)] == 1 || zahl[&head(2 * k)] == 1).unwrap_or(&ab[0]);
            let mut d = if zahl[&tail(2 * k0)] == 1 { 2 * k0 } else { 2 * k0 + 1 };
            let mut hin = vec![d];
            let mut rest: Vec<usize> = ab.iter().copied().filter(|&k| k != k0).collect();
            while let Some(pos) = rest.iter().position(|&k| tail(2 * k) == head(d) || head(2 * k) == head(d)) {
                let k = rest.remove(pos);
                d = if tail(2 * k) == head(d) { 2 * k } else { 2 * k + 1 };
                hin.push(d);
            }
            let fi = faces.len();
            let mut z = hin.clone();
            z.extend(hin.iter().rev().map(|&d| d ^ 1));
            for &d in &z {
                face_of[d] = fi;
            }
            faces.push(z);
        }
        println!(
            "INDUKTION: Außenflächen-Sehnen: {} Kreuzungen ohne Knoten aufgelöst, {} Linien aus den Flächen genommen",
            n_kr,
            raus.len()
        );
        for z in &protokoll {
            println!("INDUKTION:   {}", z);
        }
    }
    // RVN-Richtung je Halbkante: (rid, ri) falls vorhanden (Einbahn: nur ri 0 längs der Geometrie)
    let richtung = |d: usize| -> Option<(i64, i32)> { richtung_von(&lin, d) };
    println!(
        "INDUKTION: {} Linien, {} Knoten, {} Halbkanten, {} Flächen ({:.1} s)",
        nl,
        nk,
        2 * nl,
        faces.len(),
        t_ges.elapsed().as_secs_f64()
    );
    // ---- Brücken (Gegenkante in derselben Fläche) und Teilflächen (Außenfläche am Rahmen geteilt)
    let bruecke: Vec<bool> = (0..2 * nl).map(|d| face_of[d] == face_of[d ^ 1]).collect();
    let flaeche_von = |zyk: &[usize]| -> f64 { flaeche_von_(&lin, zyk) };
    let laenge_d = |d: usize| *kum(&lin[d / 2].c).last().unwrap();
    // Rahmen: Hülle (bbox) aller Linien + rahmen_m; Rahmenpunkt eines Randpunkts = Strahl vom Schwerpunkt
    let (mut bx0, mut by0, mut bx1, mut by1) = (f64::INFINITY, f64::INFINITY, f64::NEG_INFINITY, f64::NEG_INFINITY);
    let (mut sx, mut sy, mut sn) = (0.0f64, 0.0f64, 0.0f64);
    for l in &lin {
        for q in &l.c {
            bx0 = bx0.min(q[0]);
            by0 = by0.min(q[1]);
            bx1 = bx1.max(q[0]);
            by1 = by1.max(q[1]);
            sx += q[0];
            sy += q[1];
            sn += 1.0;
        }
    }
    let (bx0, by0, bx1, by1) = (bx0 - p.rahmen_m, by0 - p.rahmen_m, bx1 + p.rahmen_m, by1 + p.rahmen_m);
    let zentrum = [sx / sn.max(1.0), sy / sn.max(1.0)];
    let rahmen_s = Rahmen {
        zentrum,
        bx0,
        by0,
        bx1,
        by1,
    };
    let rahmen = |q: P2| -> P2 { rahmen_s.punkt(q) };
    let mut teile: Vec<Teil> = vec![];
    let mut n_aussen = 0;
    // Umlauf in Kreise zerlegen, je Kreis eine eigene Wegsuche: Außenkreis und Inseln. Eine Insel hängt über eine Brücke (Tegel-Ring) oder
    // nur an einem Knoten (RVN 4760) am Rand; ihre Außenseite läuft von selbst gegen den Außenkreis. Umlauf nur aus Brücken: unverändert.
    let mut kreise: Vec<(usize, Vec<usize>)> = vec![];
    let mut n_inselringe = 0usize;
    for (fi, zyk) in faces.iter().enumerate() {
        let bleib: Vec<usize> = zyk.iter().copied().filter(|&d| !bruecke[d]).collect();
        let teile = if bleib.is_empty() { vec![zyk.clone()] } else { kreise_ohne_bruecken(&bleib, tail, head) };
        n_inselringe += teile.len() - 1;
        kreise.extend(teile.into_iter().map(|z| (fi, z)));
    }
    {
        println!(
            "INDUKTION: Stummelschiene: {} Umläufe -> {} Kreise ohne Brücken ({} zusätzliche Kreise, Inselringe)",
            faces.len(),
            kreise.len(),
            n_inselringe
        );
    }
    for (fi, zyk) in kreise.iter().map(|(f, z)| (*f, z)) {
        let fl = flaeche_von(zyk);
        let umfang: f64 = zyk.iter().map(|&d| laenge_d(d)).sum();
        if p.aussen_m > 0.0 && fl > 0.0 && umfang > 2.0 * p.aussen_m {
            n_aussen += 1;
            // Stücke von etwa aussen_m Rand; Schnitt nur an Halbkanten-Grenzen
            let mut stueck: Vec<usize> = vec![];
            let mut acc = 0.0;
            let mut stuecke: Vec<Vec<usize>> = vec![];
            for &d in zyk {
                stueck.push(d);
                acc += laenge_d(d);
                if acc >= p.aussen_m {
                    stuecke.push(std::mem::take(&mut stueck));
                    acc = 0.0;
                }
            }
            if !stueck.is_empty() {
                if let Some(l) = stuecke.last_mut() {
                    l.extend(stueck);
                } else {
                    stuecke.push(stueck);
                }
            }
            for st in stuecke {
                let anf = dart_geom(st[0])[0];
                let g_end = dart_geom(*st.last().unwrap());
                let ende = *g_end.last().unwrap();
                let schluss = vec![ende, rahmen(ende), rahmen(anf), anf];
                teile.push(Teil {
                    darts: st,
                    schluss: Some(schluss),
                    aussen: true,
                    orig: fi,
                });
            }
        } else {
            teile.push(Teil {
                darts: zyk.clone(),
                schluss: None,
                aussen: fl > 0.0,
                orig: fi,
            });
        }
    }
    // ---- Ketten: erlaubte Halbkanten, die kein Ring löst. Geschnitten, wo man nicht weiterkommt: gesperrte Halbkante, Spitze (Wende), Fuß.
    //      Kein Ring: ein Umlauf mit einer Halbkante gegen eine Einbahn (blockiert); Brücken; der Außenrand mit mehreren Spitzen (außen liegt
    //      keine Fläche, die Kette läuft dort von Spitze zu Spitze)
    let offen: Vec<bool> = faces.iter().map(|f| flaeche_von(f) > 0.0 && (0..f.len()).filter(|&i| f[(i + 1) % f.len()] == f[i] ^ 1).count() > 1).collect();
    let mut ketten: Vec<Vec<usize>> = teile
        .iter()
        .filter(|t| !offen[t.orig] && t.darts.iter().any(|&d| richtung(d).is_none()))
        .flat_map(|t| ketten_im_umlauf(&t.darts, |d| richtung(d).is_some() && !bruecke[d], tail, head))
        .chain(faces.iter().zip(&offen).flat_map(|(f, &o)| ketten_im_umlauf(f, |d| richtung(d).is_some() && (o || bruecke[d]), tail, head)))
        .collect();
    ketten.sort();
    let in_kette: HashSet<usize> = ketten.iter().flatten().copied().collect();
    let mut teil_of = vec![usize::MAX; 2 * nl];
    for (ti, t) in teile.iter().enumerate() {
        for &d in &t.darts {
            teil_of[d] = ti;
        }
    }
    // Brücken ohne eigenen Teil: Teil eines Kreises ihres Umlaufs (nur für die Lesart, ohne Weg dort)
    for (fi, zyk) in faces.iter().enumerate() {
        if let Some(t0) = teile.iter().position(|t| t.orig == fi) {
            for &d in zyk {
                if teil_of[d] == usize::MAX {
                    teil_of[d] = t0;
                }
            }
        }
    }
    println!(
        "INDUKTION: {} Teilflächen ({} Außenflächen am Rahmen geteilt), {} Brücken-Halbkanten",
        teile.len(),
        n_aussen,
        bruecke.iter().filter(|&&b| b).count()
    );
    Topologie {
        lin,
        nl,
        tok_k,
        nk,
        aus,
        faces,
        bruecke,
        teile,
        teil_of,
        ketten,
        in_kette,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Kreis über Knoten 0 1 2 3, an Knoten 2 hängt die Schleife 2 4 5: zwei Kreise; ohne Berührpunkt bleibt der Kreis, auch bei jedem Anfang
    #[test]
    fn umlauf_am_beruehrpunkt() {
        let k = [(0, 1), (1, 2), (2, 4), (4, 5), (5, 2), (2, 3), (3, 0)];
        let teile = |z: &[usize]| {
            let mut t: Vec<Vec<usize>> = teile_am_knoten(z, |d| k[d].0, |d| k[d].1);
            t.iter_mut().for_each(|x| x.sort_unstable());
            t.sort();
            t
        };
        for i in 0..7 {
            assert_eq!(teile(&(0..7).map(|j| (i + j) % 7).collect::<Vec<_>>()), [vec![0, 1, 5, 6], vec![2, 3, 4]]);
        }
        assert_eq!(teile(&[0, 1, 5, 6]), [vec![0, 1, 5, 6]]);
    }

    /// Y in einer Fläche: Fuß -> Spitze A, A -> B, B -> Fuß; eine gesperrte Halbkante teilt einen Ring; freier Kreis bleibt eine Kette.
    /// Halbkanten 2i / 2i+1: 0 Fuß-Gabel, 1 Gabel-A, 2 Gabel-B
    #[test]
    fn ketten_von_hand() {
        let k = [(0, 1), (1, 0), (1, 2), (2, 1), (1, 3), (3, 1)];
        let y = |z: &[usize], dabei: &dyn Fn(usize) -> bool| ketten_im_umlauf(z, dabei, |d| k[d].0, |d| k[d].1);
        assert_eq!(y(&[0, 2, 3, 4, 5, 1], &|_| true), [vec![3, 4], vec![5, 1], vec![0, 2]]);
        assert_eq!(y(&[0, 2, 3, 4, 5, 1], &|d| d != 4), [vec![3], vec![5, 1], vec![0, 2]]);
        let r = |z: &[usize], zu: usize| ketten_im_umlauf(z, |d| d != zu, |d| d / 2, |d| (d / 2 + 1) % 4);
        assert_eq!(r(&[0, 2, 4, 6], 2), [vec![4, 6, 0]]);
        assert_eq!(r(&[0, 2, 4, 6], 9), [vec![0, 2, 4, 6]]);
    }

    /// Dieselbe Insel 4 5 6, einmal an Knoten 2, einmal über die Brücke 2 - 4 (weggelassen): beide Male Außenkreis und Insel; gekreuzte
    /// Brücken (1 - 4, 2 - 3 im Umlauf weggelassen) ergeben einen geschlossenen Kreis statt zweier Stücke mit Sprung
    #[test]
    fn inseln_ohne_schalter() {
        let kreise = |k: &[(usize, usize)]| {
            let z: Vec<usize> = (0..k.len()).collect();
            let v = kreise_ohne_bruecken(&z, |d| k[d].0, |d| k[d].1);
            assert!(v.iter().all(|z| (0..z.len()).all(|i| k[z[i]].1 == k[z[(i + 1) % z.len()]].0)), "Sprung");
            let mut n: Vec<usize> = v.iter().map(|z| z.len()).collect();
            n.sort();
            n
        };
        assert_eq!(kreise(&[(0, 1), (1, 2), (2, 5), (5, 6), (6, 2), (2, 3), (3, 0)]), [3, 4]);
        assert_eq!(kreise(&[(0, 1), (1, 2), (4, 5), (5, 6), (6, 4), (2, 3), (3, 0)]), [3, 4]);
        assert_eq!(kreise(&[(1, 2), (3, 1), (4, 3), (2, 4)]), [4]);
    }
}
