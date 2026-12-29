//! Wege auf die RVN-Halbkanten verteilen: jeder Punkt gehört zur Stelle der Linie mit seinem θ, Schnitt am θ der RVN-Knoten.

use crate::geo::P2;

/// Zuordnung Netz -> RVN-Linie nach θ: jeder Punkt eines Wegs gehört zu genau einem Punkt der Linie. `von` = θ am Anfang jeder Halbkante,
/// aufsteigend; `u` = RVN-Meter je θ = 1; im Kreis zählt θ mod 1
pub(crate) struct Zuordnung {
    pub von: Vec<f64>,
    pub u: f64,
    pub kreis: bool,
}

/// Stück eines Leiters auf einer Halbkante: Anteile der Lauflänge und RVN-Meter ab Anfang der Halbkante an beiden Enden
#[derive(Clone, Copy, Debug)]
pub(crate) struct Anteil {
    pub a: f64,
    pub b: f64,
    pub sa: f64,
    pub sb: f64,
}

/// Ergebnis von --ind_trimm: weggelassene Teilstücke eines Wegs und die Lücken dafür (Halbkante, RVN-Meter sa bis sb)
pub(crate) struct Trimm {
    weg: std::collections::HashSet<(usize, u64)>,
    pub luecken: Vec<(usize, Anteil)>,
}

impl Trimm {
    /// Teilstück x des Glieds i weggelassen?
    pub fn weg(&self, i: usize, x: &Anteil) -> bool {
        self.weg.contains(&(i, x.a.to_bits()))
    }
}

/// Halbkante (Länge `ll`) an den Enden der Stücke geteilt: je Abschnitt (von, bis) die Stücke darauf mit ihren realen Metern (`len` = Länge des
/// Leiters). Mehrere, wo der Weg gegen θ zurückläuft, keins in Lücken; Grenzen unter 1 cm Abstand fallen zusammen
pub(crate) fn abschnitte_weg<T: Copy>(teile: &[(Anteil, f64, T)], ll: f64) -> Vec<(f64, f64, Vec<(T, f64)>)> {
    let spanne = |x: &Anteil| (x.sa.min(x.sb).clamp(0.0, ll), x.sa.max(x.sb).clamp(0.0, ll));
    let mut g: Vec<f64> = teile.iter().flat_map(|t| { let (a, b) = spanne(&t.0); [a, b] }).filter(|&s| s > 0.01 && s < ll - 0.01).collect();
    g.sort_by(f64::total_cmp);
    g.insert(0, 0.0);
    g.dedup_by(|b, a| *b - *a < 0.01);
    g.push(ll);
    g.windows(2)
        .map(|w| {
            let mitte = (w[0] + w[1]) / 2.0;
            let da = teile.iter().filter_map(|(x, len, t)| {
                let (a, b) = spanne(x);
                (a < mitte && b > mitte).then(|| (*t, (x.b - x.a) * len * (w[1] - w[0]) / (x.sb - x.sa).abs()))
            });
            (w[0], w[1], da.collect())
        })
        .collect()
}

/// Leere Meter am Kantenende, die die Nachverarbeitung von main mit dem Nachbarn füllt (map-matching/config/default.toml, end_fill_m)
const FUELL_ENDE: f64 = 8.0;

/// Meter der Linie, auf die sich ein Stück von `a` nach `b` in ihrer Richtung projiziert (0, wenn es zurückläuft)
pub(crate) fn projizierte_meter(a: P2, b: P2, linie: &[P2]) -> f64 {
    let kc = crate::geo::kum(linie);
    let s = |q| naechste(q, 0.0, f64::INFINITY, linie, &kc, false);
    (s(b) - s(a)).max(0.0)
}

/// Projizierte Meter des Teils von `c`, der am besten längs der Linie läuft: `c` jeden Meter geteilt, zusammenhängender Teil mit der größten Summe
/// projizierte Meter − y · Meter Weg
pub(crate) fn laengs_meter(c: &[P2], linie: &[P2], y: f64) -> f64 {
    let kl = crate::geo::kum(linie);
    let len = *crate::geo::kum(c).last().unwrap();
    let n = len.ceil().max(1.0) as usize;
    let s = |i: usize| naechste(crate::knoten_netz::punkt_bei(c, i as f64 / n as f64), 0.0, f64::INFINITY, linie, &kl, false);
    let (mut best, mut m_best, mut summe, mut m) = (0.0, 0.0, 0.0, 0.0);
    let mut vor = s(0);
    for i in 1..=n {
        let jetzt = s(i);
        if summe <= 0.0 {
            (summe, m) = (0.0, 0.0);
        }
        summe += jetzt - vor - y * len / n as f64;
        m += jetzt - vor;
        if summe > best {
            (best, m_best) = (summe, m);
        }
        vor = jetzt;
    }
    m_best
}

/// --ind_plausibel y: Stücke am Ende der Halbkante (mit ihren projizierten Metern), die sich auf weniger als y ihrer Länge projizieren, laufen quer
/// und bekommen dort keine Meter. Sie bleiben, wo sonst mehr leer wäre, als main mit dem Nachbarn füllt, oder nichts übrig wäre; innen auf der
/// Kante immer (Seitenwechsel des Wegs, main füllt dort nicht)
pub(crate) fn plausibel<T: Copy>(teile: Vec<((Anteil, f64, T), f64)>, ll: f64, y: f64) -> Vec<(Anteil, f64, T)> {
    let quer: Vec<bool> = teile.iter().map(|(t, m)| *m < y * (t.0.b - t.0.a) * t.1).collect();
    let teile: Vec<(Anteil, f64, T)> = teile.into_iter().map(|t| t.0).collect();
    if !quer.contains(&true) || !quer.contains(&false) {
        return teile;
    }
    let rest: Vec<(Anteil, f64, T)> = teile.iter().zip(&quer).filter(|x| !x.1).map(|x| *x.0).collect();
    // leere Spannen, benachbarte zusammen
    let mut leer: Vec<(f64, f64)> = vec![];
    for (a, b, _) in abschnitte_weg(&rest, ll).into_iter().filter(|x| x.2.is_empty()) {
        match leer.last_mut() {
            Some(l) if a - l.1 < 1e-9 => l.1 = b,
            _ => leer.push((a, b)),
        }
    }
    leer.retain(|&(a, b)| b - a > FUELL_ENDE || a > 0.0 && b < ll);
    let bleibt = |x: &Anteil| leer.iter().any(|&(a, b)| x.sa.min(x.sb) < b - 0.01 && x.sa.max(x.sb) > a + 0.01);
    teile.into_iter().zip(quer).filter(|(t, q)| !q || bleibt(&t.0)).map(|x| x.0).collect()
}

/// Station der Linie (Meter `kc`) mit dem kleinsten Abstand zu q im Bereich s ± r; `kreis`: auch über Anfang und Ende hinweg
fn naechste(q: P2, s: f64, r: f64, linie: &[P2], kc: &[f64], kreis: bool) -> f64 {
    let u = kc[kc.len() - 1];
    let runde = if kreis { (s / u).floor() as i64 } else { 0 };
    let mut best = (f64::INFINITY, s);
    for k in if kreis { runde - 1..=runde + 1 } else { 0..=0 } {
        let ab = k as f64 * u;
        let (lo, hi) = ((s - r - ab).max(0.0), (s + r - ab).min(u));
        if lo > hi {
            continue;
        }
        let i0 = kc.partition_point(|&x| x <= lo).clamp(1, kc.len() - 1) - 1;
        for i in (i0..kc.len() - 1).take_while(|&i| kc[i] <= hi) {
            let (a, b, l) = (linie[i], linie[i + 1], kc[i + 1] - kc[i]);
            if l < 1e-9 {
                continue;
            }
            let t = (((q[0] - a[0]) * (b[0] - a[0]) + (q[1] - a[1]) * (b[1] - a[1])) / (l * l)).clamp(((lo - kc[i]) / l).max(0.0), ((hi - kc[i]) / l).min(1.0));
            let d = crate::geo::hyp(q, [a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1])]);
            let x = kc[i] + t * l + ab;
            // gleich weit (Außenseite einer Ecke): näher an der Station nach θ
            if d < best.0 - 1e-6 || d < best.0 + 1e-6 && (x - s).abs() < (best.1 - s).abs() {
                best = (d, x);
            }
        }
    }
    best.1
}

/// nächste nicht fallende Folge (kleinste Quadrate mit Gewicht): fallende Nachbarn bekommen ihr Mittel
fn steigend(x: &[(f64, f64)]) -> Vec<f64> {
    let mut b: Vec<(f64, f64, usize)> = vec![];
    for &(v, w) in x {
        let mut n = (v, w, 1);
        while let Some(&l) = b.last().filter(|l| l.0 > n.0) {
            b.pop();
            n = ((l.0 * l.1 + n.0 * n.1) / (l.1 + n.1), l.1 + n.1, l.2 + n.2);
        }
        b.push(n);
    }
    b.into_iter().flat_map(|(v, _, n)| std::iter::repeat_n(v, n)).collect()
}

/// Teilstücke unter 1 cm (nur Rundung), Halbkanten mit unterbrochenem Stück (Weg kommt gegen θ über den Knoten zurück)
pub(crate) static ZAEHLER: [std::sync::atomic::AtomicUsize; 2] = [const { std::sync::atomic::AtomicUsize::new(0) }; 2];

impl Zuordnung {
    /// --ind_ablesen: Glieder (θ am Anfang und Ende, Länge) mit der Station der nächsten Stelle der Linie bis `r` m um die Station nach θ,
    /// längs des Wegs nie zurück. `punkte` = Anfang jedes Glieds und Ende des letzten, None = Pol (bleibt); `linie` von θ = 0 an, u m lang
    pub fn projiziert(&self, glieder: &[(f64, f64, f64)], punkte: &[Option<P2>], linie: &[P2], r: f64) -> Vec<(f64, f64, f64)> {
        let n = glieder.len();
        if n == 0 || r <= 0.0 {
            return glieder.to_vec();
        }
        let kc = crate::geo::kum(linie);
        let mut s: Vec<f64> = vec![glieder[0].0 * self.u];
        for g in glieder {
            s.push(s[s.len() - 1] + (g.1 - g.0) * self.u);
        }
        let umlauf = s[n] - s[0];
        let mut x: Vec<(f64, f64)> = s.iter().zip(punkte).map(|(&s, q)| q.map_or((s, 1e6), |q| (naechste(q, s, r, linie, &kc, self.kreis), 1.0))).collect();
        if self.kreis {
            // Umlauf dreimal, der mittlere zählt: Anfang und Ende passen zusammen
            x.pop();
            x = (-1..=1).flat_map(|k| x.iter().map(move |y| (y.0 + k as f64 * umlauf, y.1))).collect();
        }
        let v = steigend(&x);
        let v = if self.kreis { (n..=2 * n).map(|i| v[i]).collect() } else { v.into_iter().map(|y| y.clamp(0.0, self.u)).collect::<Vec<f64>>() };
        glieder.iter().enumerate().map(|(i, g)| (v[i] / self.u, v[i + 1] / self.u, g.2)).collect()
    }

    /// θ -> (Halbkante, Meter ab ihrem Anfang)
    pub fn stelle(&self, t: f64) -> (usize, f64) {
        let t = if self.kreis { t.rem_euclid(1.0) } else { t };
        match self.von.partition_point(|&v| v <= t) {
            0 if self.kreis => (self.von.len() - 1, (t + 1.0 - self.von[self.von.len() - 1]) * self.u),
            0 => (0, 0.0),
            k => (k - 1, (t - self.von[k - 1]) * self.u),
        }
    }

    /// Glied, dessen θ linear von ta nach tb läuft, an den Knoten geteilt
    pub fn teile(&self, ta: f64, tb: f64) -> Vec<(usize, Anteil)> {
        let (lo, hi) = (ta.min(tb), ta.max(tb));
        let runden = if self.kreis { lo.floor() as i64..=hi.floor() as i64 } else { 0..=0 };
        let mut f: Vec<f64> = runden.flat_map(|n| self.von.iter().map(move |g| g + n as f64)).filter(|&g| g > lo && g < hi).map(|g| (g - ta) / (tb - ta)).collect();
        f.extend([0.0, 1.0]);
        f.sort_by(f64::total_cmp);
        f.windows(2)
            .map(|w| {
                let (a, b) = (w[0], w[1]);
                let (k, s) = self.stelle(ta + (a + b) / 2.0 * (tb - ta));
                let h = (b - a) / 2.0 * (tb - ta) * self.u;
                (k, Anteil { a, b, sa: s - h, sb: s + h })
            })
            .collect()
    }

    /// Ineffiziente Ränder an der Stütze (suche::trimmen) des Wegs, seine Glieder dafür an den RVN-Knoten geteilt; real je Glied
    pub fn trimmen(&self, glieder: &[(f64, f64, f64)], real: impl Fn(usize) -> bool, q: f64, mit_stich: bool) -> Trimm {
        let t: Vec<(usize, Anteil, f64)> = if q > 0.0 { glieder.iter().enumerate().flat_map(|(i, g)| self.teile(g.0, g.1).into_iter().map(move |(_, x)| (i, x, g.2))).collect() } else { vec![] };
        let weg = crate::suche::trimmen(&t.iter().map(|&(i, x, l)| (x.sb - x.sa, (x.b - x.a) * l, real(i))).collect::<Vec<_>>(), self.kreis, q, mit_stich);
        let theta = |j: usize| {
            let ((ta, tb, _), x) = (glieder[t[j].0], &t[j].1);
            (ta + x.a * (tb - ta), ta + x.b * (tb - ta))
        };
        let luecken = crate::suche::spannen(&weg, theta).into_iter().flat_map(|(a, b)| self.teile(a, b)).collect();
        Trimm { weg: t.iter().zip(&weg).filter(|x| *x.1).map(|(x, _)| (x.0, x.1.a.to_bits())).collect(), luecken }
    }

    /// Weg (θ am Anfang und Ende, Länge je Glied, in Fahrtrichtung) -> je Halbkante ihre Glieder in Fahrtrichtung
    pub fn weg(&self, glieder: &[(f64, f64, f64)]) -> Vec<Vec<(usize, Anteil)>> {
        use std::sync::atomic::Ordering::Relaxed;
        let mut je: Vec<Vec<(usize, Anteil)>> = vec![vec![]; self.von.len()];
        for (i, &(ta, tb, l)) in glieder.iter().enumerate() {
            for (k, x) in self.teile(ta, tb) {
                if (x.b - x.a) * l < 0.01 {
                    ZAEHLER[0].fetch_add(1, Relaxed);
                } else {
                    je[k].push((i, x));
                }
            }
        }
        for v in je.iter_mut().filter(|v| !v.is_empty()) {
            let bruch = |x: &[(usize, Anteil)]| x[1].0 > x[0].0 + 1;
            // im Kreis: Halbkante über den Beginn des Kreises, der Teil am Ende kommt zuerst
            if self.kreis && v[0].0 == 0 && v[v.len() - 1].0 + 1 == glieder.len() {
                if let Some(i) = v.windows(2).rposition(bruch) {
                    v.rotate_left(i + 1);
                }
            }
            if v.windows(2).any(bruch) {
                ZAEHLER[1].fetch_add(1, Relaxed);
            }
        }
        je
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn steigend_von_hand() {
        assert_eq!(steigend(&[(1.0, 1.0), (4.0, 1.0), (2.0, 1.0), (5.0, 1.0)]), [1.0, 3.0, 3.0, 5.0]);
    }

    /// Weg 10 m neben gerader Linie, θ 12 m zu weit: die Station kommt aus der Lage, Pole bleiben. Im Quadrat (Kreis) ebenso über den Nullpunkt
    #[test]
    fn projiziert_von_hand() {
        let z = Zuordnung { von: vec![0.0, 0.5], u: 100.0, kreis: false };
        let gl = [(0.0, 0.42, 30.0), (0.42, 0.62, 20.0), (0.62, 1.0, 50.0)];
        let w = z.projiziert(&gl, &[None, Some([30.0, 10.0]), Some([50.0, 10.0]), None], &[[0.0, 0.0], [60.0, 0.0], [100.0, 0.0]], 30.0);
        for (a, b) in w.iter().zip([(0.0, 0.3), (0.3, 0.5), (0.5, 1.0)]) {
            assert!((a.0 - b.0).abs() < 1e-9 && (a.1 - b.1).abs() < 1e-9, "{w:?}");
        }
        assert_eq!(z.weg(&w).iter().map(|v| v.len()).collect::<Vec<_>>(), [2, 1]);
        let q = [[0.0, 0.0], [100.0, 0.0], [100.0, 100.0], [0.0, 100.0], [0.0, 0.0]];
        let z = Zuordnung { von: vec![0.0, 0.25, 0.5, 0.75], u: 400.0, kreis: true };
        // Start 20 m vor dem Nullpunkt (θ 0,97 statt 0,95), dann 50 m auf der ersten Seite
        let p = [[5.0, 20.0], [50.0, 5.0], [95.0, 50.0], [50.0, 95.0], [5.0, 20.0]].map(Some);
        let w = z.projiziert(&[(0.97, 1.1, 60.0), (0.1, 0.36, 60.0), (0.36, 0.6, 60.0), (0.6, 0.97, 90.0)], &p, &q, 30.0);
        let soll = [(0.95, 1.125), (1.125, 1.375), (1.375, 1.625), (1.625, 1.95)];
        assert!(w.iter().zip(soll).all(|(a, b)| (a.0 - b.0).abs() < 1e-9 && (a.1 - b.1).abs() < 1e-9), "{w:?}");
    }

    /// Kante 38 m wie 770/0: 32 m längs, dann 3,4 m quer für 6 m: quer fällt weg. Bei 10 m für das Querstück bleibt es, ebenso ein Längsstück am Ende,
    /// ein Querstück innen und eine Kante nur aus Querstücken
    #[test]
    fn plausibel_von_hand() {
        let linie = [[0.0, 0.0], [38.0, 0.0]];
        assert!((projizierte_meter([32.0, 1.0], [32.4, 4.4], &linie) - 0.4).abs() < 1e-9);
        assert_eq!(projizierte_meter([32.0, 1.0], [30.0, 4.4], &linie), 0.0);
        let x = |sa: f64, sb: f64| Anteil { a: 0.0, b: 1.0, sa, sb };
        let f = |t: &[(f64, f64, f64, f64)]| -> Vec<usize> { plausibel(t.iter().enumerate().map(|(i, &(sa, sb, len, m))| ((x(sa, sb), len, i), m)).collect(), 38.0, 0.7).iter().map(|t| t.2).collect() };
        assert_eq!(f(&[(0.0, 32.0, 32.0, 32.0), (32.0, 38.0, 3.4, 0.4)]), [0]);
        assert_eq!(f(&[(0.0, 28.0, 28.0, 28.0), (28.0, 38.0, 3.4, 0.4)]), [0, 1]);
        assert_eq!(f(&[(0.0, 32.0, 32.0, 32.0), (32.0, 38.0, 6.0, 5.0)]), [0, 1]);
        assert_eq!(f(&[(0.0, 15.0, 15.0, 15.0), (15.0, 20.0, 9.0, 1.0), (20.0, 38.0, 18.0, 18.0)]), [0, 1, 2]);
        assert_eq!(f(&[(0.0, 38.0, 50.0, 3.0)]), [0]);
    }

    /// 5 m längs, 6 m quer: 5 m längs; Haken 5 m vor, 2 m quer, 5 m zurück: Anfang und Ende gleich, trotzdem 5 m längs; nur quer: 0
    #[test]
    fn laengs_von_hand() {
        let linie = [[0.0, 0.0], [38.0, 0.0]];
        assert!((laengs_meter(&[[10.0, 1.0], [15.0, 1.0], [15.0, 7.0]], &linie, 0.5) - 5.0).abs() < 0.01);
        assert!((laengs_meter(&[[10.0, 1.0], [15.0, 1.0], [15.0, 3.0], [10.0, 3.0]], &linie, 0.5) - 5.0).abs() < 0.01);
        assert_eq!(laengs_meter(&[[10.0, 1.0], [10.0, 7.0]], &linie, 0.5), 0.0);
    }

    /// Zwei Stücke mit Grenze bei 49,4 m, das zweite läuft von 80 auf 70 m zurück, Lücke ab 90 m
    #[test]
    fn genaue_grenzen() {
        let x = |sa: f64, sb: f64| Anteil { a: 0.0, b: 1.0, sa, sb };
        let v = abschnitte_weg(&[(x(0.0, 49.4), 50.0, 'a'), (x(49.400001, 80.0), 30.6, 'b'), (x(80.0, 70.0), 20.0, 'c'), (x(70.0, 90.0), 20.0, 'd')], 100.0);
        let k: Vec<(f64, f64, String)> = v.iter().map(|(a, b, t)| ((a * 10.0).round() / 10.0, (b * 10.0).round() / 10.0, t.iter().map(|x| x.0).collect())).collect();
        let s = |a: f64, b: f64, t: &str| (a, b, t.to_string());
        assert_eq!(k, [s(0.0, 49.4, "a"), s(49.4, 70.0, "b"), s(70.0, 80.0, "bcd"), s(80.0, 90.0, "d"), s(90.0, 100.0, "")]);
        assert!((v[2].2[1].1 - 20.0).abs() < 1e-6);
    }

    /// Zwei Halbkanten zu 50 m; Glied 0 (20 m für 20 m θ) und Glied 1 (60 m real für 40 m θ) über den Knoten, dann Stütze: bei q 0,7 fällt nur
    /// Glied 1 weg, geteilt am Knoten, mit einer Lücke je Halbkante
    #[test]
    fn trimmen_am_knoten() {
        let z = Zuordnung { von: vec![0.0, 0.5], u: 100.0, kreis: false };
        let gl = [(0.0, 0.2, 20.0), (0.2, 0.6, 60.0), (0.6, 1.0, 40.0)];
        let t = z.trimmen(&gl, |i| i < 2, 0.7, true);
        let w: Vec<Vec<bool>> = z.weg(&gl).iter().map(|v| v.iter().map(|x| t.weg(x.0, &x.1)).collect()).collect();
        assert_eq!(w, [vec![false, true], vec![true, false]]);
        let l: Vec<(usize, f64, f64)> = t.luecken.iter().map(|x| (x.0, x.1.sa.round(), x.1.sb.round())).collect();
        assert_eq!(l, [(0, 20.0, 50.0), (1, 0.0, 10.0)]);
        assert!(z.trimmen(&gl, |i| i < 2, 0.0, true).luecken.is_empty());
    }

    /// Drei Halbkanten je 100 m: ein Glied über alle drei; Querstück; Glied gegen θ; im Kreis über den Nullpunkt
    #[test]
    fn zuordnung_von_hand() {
        let z = |kreis| Zuordnung { von: vec![0.0, 1.0 / 3.0, 2.0 / 3.0], u: 300.0, kreis };
        let nah = |x: &(usize, Anteil), k: usize, a: f64, b: f64, sa: f64, sb: f64| {
            assert!(x.0 == k && (x.1.a - a).abs() < 1e-9 && (x.1.b - b).abs() < 1e-9 && (x.1.sa - sa).abs() < 1e-6 && (x.1.sb - sb).abs() < 1e-6, "{:?}", x);
        };
        let t = z(false).teile(0.2, 0.7); // 60 m bis 210 m
        assert_eq!(t.len(), 3);
        nah(&t[0], 0, 0.0, 4.0 / 15.0, 60.0, 100.0);
        nah(&t[1], 1, 4.0 / 15.0, 14.0 / 15.0, 0.0, 100.0);
        nah(&t[2], 2, 14.0 / 15.0, 1.0, 0.0, 10.0);
        nah(&z(false).teile(0.5, 0.5)[0], 1, 0.0, 1.0, 50.0, 50.0);
        nah(&z(false).teile(0.4, 0.3)[0], 1, 0.0, 2.0 / 3.0, 20.0, 0.0);
        nah(&z(false).teile(0.4, 0.3)[1], 0, 2.0 / 3.0, 1.0, 100.0, 90.0);
        let t = z(true).teile(0.9, 1.1);
        nah(&t[0], 2, 0.0, 0.5, 70.0, 100.0);
        nah(&t[1], 0, 0.5, 1.0, 0.0, 30.0);
        // Kreis, der auf Halbkante 2 beginnt: deren Ende des Kreises zuerst
        let w = z(true).weg(&[(0.9, 1.1, 60.0), (0.1, 0.6, 150.0), (0.6, 0.9, 90.0)]);
        assert_eq!(w[2].iter().map(|x| x.0).collect::<Vec<_>>(), [2, 0]);
        assert_eq!(w[0].iter().map(|x| x.0).collect::<Vec<_>>(), [0, 1]);
    }
}
